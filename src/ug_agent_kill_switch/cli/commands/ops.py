"""Developer operations: one-time setup, deploy one app, smoke-test every route.

These are repo tooling, not part of the kill switch's own logic, so they call the Databricks CLI
and SDK directly.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request

import typer
from rich.console import Console

from ug_agent_kill_switch.domains.statements import deny_function_sql, quote_name, quote_principal
from ug_agent_kill_switch.settings import PROJECT_ROOT, get_settings

app = typer.Typer(no_args_is_help=True)
console = Console()
APP_NAME = "ug-agent-kill-switch"


def _profile(profile: str | None) -> str:
    return profile or get_settings().profile or os.environ.get("DATABRICKS_CONFIG_PROFILE", "DEFAULT")


def _run(cmd: list[str], cwd=PROJECT_ROOT, capture: bool = False) -> str:
    console.print(f"[dim]$ {' '.join(cmd)[:160]}[/]")
    res = subprocess.run(cmd, cwd=cwd, text=True, capture_output=capture, check=False)
    if res.returncode != 0:
        if capture:
            console.print(res.stdout[-2000:], res.stderr[-2000:])
        raise typer.Exit(res.returncode)
    return res.stdout if capture else ""


def _sql(profile: str, warehouse: str, statement: str, optional: bool = False) -> None:
    body = json.dumps({"warehouse_id": warehouse, "statement": statement, "wait_timeout": "50s"})
    out = json.loads(_run(["databricks", "api", "post", "/api/2.0/sql/statements", "-p", profile, "--json", body],
                          capture=True))
    state = out.get("status", {}).get("state")
    if state != "SUCCEEDED":
        msg = out.get("status", {}).get("error", {}).get("message")
        if optional:
            console.print(f"[yellow]skipped (grant it if the app lacks it):[/] {statement}\n  {msg}")
            return
        console.print(f"[red]SQL {state}:[/] {msg}")
        raise typer.Exit(1)


@app.command()
def setup(profile: str = typer.Option(None, "-p", "--profile"),
          warehouse: str = typer.Option(None, "--warehouse", help="SQL warehouse id; defaults to KS_WAREHOUSE_ID."),
          app_sp: str = typer.Option(None, "--app-sp", help="Kill switch app service principal application id. "
                                                            "Defaults to the deployed app's.")) -> None:
    """Create the deny-all policy function, and give the app identity MANAGE on the governed schemas."""
    s, p = get_settings(), _profile(profile)
    wh = warehouse or s.warehouse_id
    if not wh:
        console.print("[red]Pass --warehouse or set KS_WAREHOUSE_ID.[/]")
        raise typer.Exit(1)
    _sql(p, wh, deny_function_sql(s.deny_function))
    console.print(f"[green]deny function ready:[/] {s.deny_function}")
    if not app_sp:
        info = json.loads(_run(["databricks", "apps", "get", APP_NAME, "-p", p, "-o", "json"], capture=True))
        app_sp = info["service_principal_client_id"]
    cat = quote_name(s.deny_function.split(".")[0])
    sch = quote_name(".".join(s.deny_function.split(".")[:2]))
    who = quote_principal(app_sp)
    for catalog in dict.fromkeys([cat, *(quote_name(sc.split(".")[0]) for sc in s.scope_list)]):
        _sql(p, wh, f"GRANT USE CATALOG ON CATALOG {catalog} TO {who}", optional=True)
    _sql(p, wh, f"GRANT EXECUTE ON FUNCTION {quote_name(s.deny_function)} TO {who}")
    _sql(p, wh, f"GRANT USE SCHEMA, CREATE TABLE ON SCHEMA {sch} TO {who}")
    for scope in s.scope_list:
        _sql(p, wh, f"GRANT MANAGE, USE SCHEMA, EXECUTE ON SCHEMA {quote_name(scope)} TO {who}")
    console.print(f"[green]app identity {app_sp} can manage:[/] {', '.join(s.scope_list)}")
    console.print("[yellow]Also needed, by a workspace admin:[/] CAN_MANAGE on any app the switch stops, and "
                  "workspace admin (or Service Principal Manager) on agent service principals it disables.")


@app.command()
def build_ui() -> None:
    """Build the React UI into ui/dist (the FastAPI app serves it)."""
    ui = PROJECT_ROOT / "ui"
    if not (ui / "node_modules").exists():
        _run(["npm", "ci"], cwd=ui)
    _run(["npm", "run", "build"], cwd=ui)


@app.command()
def deploy(profile: str = typer.Option(None, "-p", "--profile"), target: str = typer.Option("dev", "-t"),
           app_name: str = typer.Option(None, "--app", help="Redeploy only this app (bundle resource key)."),
           skip_ui: bool = typer.Option(False, "--skip-ui"), skip_smoke: bool = typer.Option(False)) -> None:
    """Build the UI, deploy the bundle, (re)start the app(s), then smoke-test."""
    p = _profile(profile)
    s = get_settings()
    if not s.warehouse_id:
        console.print("[red]Set KS_WAREHOUSE_ID in .env (the kill ledger's SQL warehouse).[/]")
        raise typer.Exit(1)
    if not skip_ui:
        build_ui()
    _run(["uv", "export", "--frozen", "--no-dev", "--no-hashes", "--no-emit-project", "-o", "requirements.txt", "-q"])
    bundle_vars = [f"--var=scopes={s.scopes}", f"--var=warehouse_id={s.warehouse_id}"]
    _run(["databricks", "bundle", "deploy", "-t", target, "-p", p, *bundle_vars])
    demo = (PROJECT_ROOT / "resources" / "demo_app.yml").exists()
    keys = [app_name] if app_name else ["kill_switch_app", *(["demo_store_copilot"] if demo else [])]
    for key in keys:
        _run(["databricks", "bundle", "run", key, "-t", target, "-p", p, *bundle_vars])
    if not skip_smoke:
        smoke(profile=p, url=None)


def _token(profile: str) -> str:
    out = json.loads(_run(["databricks", "auth", "token", "-p", profile, "-o", "json"], capture=True))
    return out["access_token"]


def _call(method: str, url: str, token: str, body: dict | None = None) -> tuple[int, str]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read().decode()[:300]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300]


@app.command()
def smoke(profile: str = typer.Option(None, "-p", "--profile"), url: str = typer.Option(None, "--url")) -> None:
    """Call every read route (and a dry-run plan) on the deployed app with your OAuth token."""
    p = _profile(profile)
    if not url:
        info = json.loads(_run(["databricks", "apps", "get", APP_NAME, "-p", p, "-o", "json"], capture=True))
        url = info["url"].rstrip("/")
    token = _token(p)
    checks: list[tuple[str, str, dict | None]] = [("GET", "/api/health", None), ("GET", "/api/overview", None),
                                                  ("GET", "/api/agents", None), ("GET", "/api/resources", None),
                                                  ("GET", "/api/ledger", None), ("GET", "/", None)]
    failed = 0
    for _ in range(3):
        status, _ = _call("GET", url + "/api/health", token)
        if status == 200:
            break
        time.sleep(10)
    agents = []
    for method, path, body in checks:
        status, text = _call(method, url + path, token, body)
        ok = 200 <= status < 300
        failed += not ok
        console.print(f"{'[green]PASS' if ok else '[red]FAIL'}[/] {status} {method} {path}" + ("" if ok else f"  {text}"))
    try:
        agents = [a["name"] for a in json.loads(_full(url + "/api/agents", token))]
    except (urllib.error.URLError, ValueError):
        agents = []
    for name in agents:
        status, text = _call("POST", url + f"/api/agents/{name}/plan", token, {"scope": "AGENT"})
        ok = status == 200
        failed += not ok
        console.print(f"{'[green]PASS' if ok else '[red]FAIL'}[/] {status} POST /api/agents/{name}/plan"
                      + ("" if ok else f"  {text}"))
    if failed:
        console.print(f"[red]{failed} route(s) failed.[/]")
        raise typer.Exit(1)
    console.print(f"[green]All routes 2xx.[/] {url}")


def _full(url: str, token: str) -> str:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode()
