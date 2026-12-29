"""HTTP contract: routes, JSON errors, confirmation guard, operator header."""

import pytest
from fastapi.testclient import TestClient

from ug_agent_kill_switch.api.dependencies import get_container
from ug_agent_kill_switch.api.main import app


@pytest.fixture
def client(container):
    app.dependency_overrides[get_container] = lambda: container
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_overview(client):
    body = client.get("/api/overview").json()
    assert body["backend"] == "memory" and body["agents"] == 4
    assert next(lvl["label"] for lvl in body["levels"]) == "Foundation model"


def test_agents_and_resources(client):
    agents = client.get("/api/agents").json()
    assert {a["name"] for a in agents} >= {"claude_code", "store_ops_agent"}
    res = client.get("/api/resources").json()
    assert any(r["kind"] == "FOUNDATION_MODEL" for r in res)


def test_plan_then_kill_then_restore(client, monkeypatch):
    monkeypatch.setenv("DATABRICKS_APP_NAME", "ug-agent-kill-switch")  # the proxy's header is trusted only in Apps
    plan = client.post("/api/agents/claude_code/plan", json={"scope": "AGENT"}).json()
    assert plan["steps"] and all("statement" in s for s in plan["steps"])

    r = client.post("/api/agents/claude_code/kill", json={"scope": "AGENT", "reason": "drill", "confirm": "nope"},
                    headers={"X-Forwarded-Email": "sec@acme.com"})
    assert r.status_code == 400 and "confirm" in r.json()["message"]

    r = client.post("/api/agents/claude_code/kill", json={"scope": "AGENT", "reason": "drill", "confirm": "claude_code"},
                    headers={"X-Forwarded-Email": "sec@acme.com"})
    assert r.status_code == 200, r.text
    record = r.json()
    assert record["operator"] == "sec@acme.com" and record["status"] == "ACTIVE"
    assert client.get("/api/agents/claude_code").json()["state"] == "KILLED"

    assert client.get("/api/ledger").json()[0]["id"] == record["id"]
    restored = client.post(f"/api/ledger/{record['id']}/restore", headers={"X-Forwarded-Email": "sec@acme.com"}).json()
    assert restored["status"] == "RESTORED"
    assert client.get("/api/agents/claude_code").json()["state"] == "LIVE"


def test_resource_kill(client):
    r = client.post("/api/resources/kill", json={
        "resource": "MCP_SERVICE:acme.ai_platform.ticketing_mcp", "action": "SUSPEND", "reason": "tool abuse"})
    assert r.status_code == 200, r.text
    assert r.json()["outcomes"][0]["status"] == "SUCCEEDED"


def test_errors_are_json(client):
    assert client.get("/api/agents/missing").json()["error"] == "NotFound"
    r = client.post("/api/resources/plan", json={"resource": "APP:store-copilot", "action": "SUSPEND"})
    assert r.status_code == 400 and "Allowed" in r.json()["message"]
    r = client.post("/api/agents/claude_code/kill", json={"scope": "AGENT"})
    assert r.status_code == 422 and r.json()["error"] == "InvalidRequest"


def test_forwarded_email_is_ignored_outside_databricks_apps(client, monkeypatch):
    monkeypatch.delenv("DATABRICKS_APP_NAME", raising=False)
    r = client.post("/api/agents/claude_code/kill", json={"scope": "AGENT", "reason": "drill", "confirm": "claude_code"},
                    headers={"X-Forwarded-Email": "ceo@acme.com"})
    assert r.status_code == 200 and r.json()["operator"] != "ceo@acme.com"


def test_unexpected_errors_do_not_leak_details(client, container, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("secret internal detail\nstack line two")
    monkeypatch.setattr(container.catalog, "statuses", boom)
    r = TestClient(app, raise_server_exceptions=False).get("/api/agents")
    assert r.status_code == 500 and r.json()["error"] == "InternalError"
    assert "stack line two" not in r.json()["message"] and "error id" in r.json()["message"]
