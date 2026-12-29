"""Behaviour of the kill switch on the in-memory estate (see adapters/fakes.py:demo_estate).

These assert outcomes callers would see (``FakeWorkspace.can_call``), not just which steps ran.
"""

import pytest

from ug_agent_kill_switch.adapters.fakes import CODING_GROUP, PRICING_SP, STORE_OPS_SP, S
from ug_agent_kill_switch.domains.models import (
    ActionType,
    InvalidRequest,
    KillLevel,
    KillScope,
    NotAuthorized,
    ResourceKind,
    ResourceRef,
    StepStatus,
)
from ug_agent_kill_switch.settings import Settings
from ug_agent_kill_switch.wiring import build

K = ResourceKind
STORE_MS = ResourceRef(K.MODEL_SERVICE, f"{S}.store_assistant_model")
CODE_MS = ResourceRef(K.MODEL_SERVICE, f"{S}.coding_agent_model")
PARTNER_MS = ResourceRef(K.MODEL_SERVICE, f"{S}.partner_model")
MPS = ResourceRef(K.MODEL_PROVIDER_SERVICE, f"{S}.partner_llm_provider")
MCP = ResourceRef(K.MCP_SERVICE, f"{S}.ticketing_mcp")
OSS = ResourceRef(K.FOUNDATION_MODEL, "system.ai.gpt-oss-120b")
APP = ResourceRef(K.APP, "store-copilot")


def kill(c, agent, scope, reason="incident drill"):
    plan = c.planner.for_agent(agent, scope)
    return plan, c.killer.execute(plan, "sec@acme.com", reason)


# ------------------------------------------------------------------ catalog


def test_registry_and_manifest_merge(container):
    agents = {a.name: a for a in container.catalog.agents()}
    assert set(agents) == {"store_ops_agent", "pricing_agent", "claude_code", "store_copilot_app"}
    store = agents["store_ops_agent"]
    assert store.source == "registry+manifest"
    assert store.principals == [STORE_OPS_SP]
    assert STORE_MS in store.resources


def test_closure_follows_dependencies(container):
    planner = container.catalog.planner()
    agent = next(a for a in planner.agents if a.name == "pricing_agent")
    closure = planner.closure(agent)
    assert MPS in closure  # pricing -> partner_model -> partner_llm_provider
    assert OSS in closure  # pricing -> store_assistant_model -> gpt-oss


def test_all_agents_start_live(container):
    assert {s.agent.name: s.state for s in container.catalog.statuses()} == {
        "store_ops_agent": "LIVE", "pricing_agent": "LIVE", "claude_code": "LIVE", "store_copilot_app": "LIVE"}


# ------------------------------------------------------------------ agent scope


def test_agent_scope_cuts_agent_but_spares_sharers(container):
    ws = container.fake
    assert ws.can_call(STORE_OPS_SP, STORE_MS) and ws.can_call(PRICING_SP, STORE_MS)
    plan, record = kill(container, "store_ops_agent", KillScope.AGENT)

    assert record.status == "ACTIVE"
    # The shared model service is not suspended; a deny policy cuts only the store ops agent.
    assert not ws.resources[STORE_MS].suspended
    assert not ws.can_call(STORE_OPS_SP, STORE_MS)
    assert ws.can_call(PRICING_SP, STORE_MS)
    # Shared MCP (also used by claude_code): store ops cut, coding agents still work.
    assert not ws.can_call(STORE_OPS_SP, MCP)
    assert ws.can_call("dev1@acme.com", MCP)
    # Its identity is shared with store_copilot_app, so an AGENT kill leaves it enabled.
    assert not ws.resources[ResourceRef(K.SERVICE_PRINCIPAL, STORE_OPS_SP)].disabled
    assert plan.blast_radius[STORE_MS.key] == ["pricing_agent"]


def test_agent_scope_on_registered_agent_marks_suspend_unenforced(container):
    plan, _ = kill(container, "pricing_agent", KillScope.AGENT)
    suspend = next(s for s in plan.steps if s.resource.kind is K.AGENT_SERVICE and s.action is ActionType.SUSPEND)
    assert suspend.enforced is False
    # ...so the planner also revokes the agent service's direct grants.
    assert any(s.resource.kind is K.AGENT_SERVICE and s.action is ActionType.REVOKE for s in plan.steps)


def test_steps_run_broadest_level_first(container):
    plan = container.planner.for_agent("store_copilot_app", KillScope.AGENT)
    levels = [s.level.value for s in plan.steps]
    assert levels == sorted(levels, reverse=True)
    assert plan.steps[0].level is KillLevel.IDENTITY or plan.steps[0].level is KillLevel.APPLICATION


def test_app_kill_stops_the_app(container):
    kill(container, "store_copilot_app", KillScope.GLOBAL)
    assert container.fake.resources[APP].stopped


# ------------------------------------------------------------------ principal and global scope


def test_principal_scope_changes_no_shared_state(container):
    ws = container.fake
    plan, _ = kill(container, "claude_code", KillScope.PRINCIPAL)
    assert not any(s.action is ActionType.SUSPEND for s in plan.steps)
    assert not ws.can_call("dev1@acme.com", CODE_MS)  # group member cut via deny policy on the group
    assert ws.can_call(STORE_OPS_SP, MCP)  # other MCP callers fine


def test_principal_scope_without_principals_is_rejected(container):
    container.fake.resources  # noqa: B018
    agents = container.catalog._sources[1]._agents  # manifest source
    next(a for a in agents if a.name == "claude_code").principals = []
    with pytest.raises(InvalidRequest):
        container.planner.for_agent("claude_code", KillScope.PRINCIPAL)


def test_global_scope_suspends_shared_and_warns(container):
    ws = container.fake
    plan, _ = kill(container, "pricing_agent", KillScope.GLOBAL)
    assert ws.resources[STORE_MS].suspended
    assert ws.resources[MPS].suspended
    assert not ws.can_call(STORE_OPS_SP, STORE_MS)  # collateral, by design
    assert any("store_ops_agent" in w for w in plan.warnings)


def test_inherited_grant_is_beaten_by_deny_policy(container):
    """data-science has EXECUTE from a catalog grant. A revoke cannot touch it; a deny policy can."""
    ws = container.fake
    assert ws.can_call("data-science", STORE_MS)
    plan = container.planner.for_resource(STORE_MS, ActionType.DENY_POLICY, ("data-science",))
    container.killer.execute(plan, "sec@acme.com", "lock out data science")
    assert not ws.can_call("data-science", STORE_MS)
    assert ws.can_call(STORE_OPS_SP, STORE_MS)


# ------------------------------------------------------------------ granular levels


def test_foundation_model_suspend_breaks_routed_model_services(container):
    ws = container.fake
    plan = container.planner.for_resource(MPS, ActionType.SUSPEND)
    container.killer.execute(plan, "sec@acme.com", "provider breach")
    assert not ws.can_call(PRICING_SP, PARTNER_MS)  # model service routes through suspended provider
    assert ws.can_call(PRICING_SP, STORE_MS)


def test_revoke_on_resource_defaults_to_all_direct_grants(container):
    plan = container.planner.for_resource(CODE_MS, ActionType.REVOKE)
    assert plan.steps[0].principals == (CODING_GROUP,)
    assert plan.steps[0].statement == (
        f"REVOKE EXECUTE ON MODEL SERVICE {S}.coding_agent_model FROM `{CODING_GROUP}`;")


def test_connection_revoke_statement(container):
    conn = ResourceRef(K.CONNECTION, f"{S}.ticketing_mcp_conn")
    plan = container.planner.for_resource(conn, ActionType.REVOKE)
    assert plan.steps[0].statement == f"REVOKE USE CONNECTION ON CONNECTION {S}.ticketing_mcp_conn FROM `{STORE_OPS_SP}`;"
    container.killer.execute(plan, "sec@acme.com", "rotate creds")
    assert not container.fake.can_call(STORE_OPS_SP, conn)


def test_foundation_model_name_is_quoted(container):
    plan = container.planner.for_resource(OSS, ActionType.REVOKE, ("account users",))
    assert "system.ai.`gpt-oss-120b`" in plan.steps[0].statement


def test_disallowed_action_rejected(container):
    with pytest.raises(InvalidRequest):
        container.planner.for_resource(APP, ActionType.SUSPEND)


# ------------------------------------------------------------------ restore, ledger, failures


def test_restore_puts_everything_back(container):
    ws = container.fake
    _, record = kill(container, "store_ops_agent", KillScope.AGENT)
    assert container.catalog.status("store_ops_agent").state == "KILLED"
    restored = container.restorer.execute(record.id, "sec@acme.com")
    assert restored.status == "RESTORED"
    assert all(o.status is StepStatus.RESTORED for o in restored.outcomes)
    assert ws.can_call(STORE_OPS_SP, STORE_MS)
    assert ws.can_call(STORE_OPS_SP, MCP)
    assert not ws.policies
    assert container.catalog.status("store_ops_agent").state == "LIVE"


def test_restore_is_idempotent(container):
    _, record = kill(container, "claude_code", KillScope.AGENT)
    container.restorer.execute(record.id, "sec@acme.com")
    again = container.restorer.execute(record.id, "sec@acme.com")
    assert again.status == "RESTORED"


def test_failed_step_does_not_stop_the_kill(container):
    ws = container.fake
    ws.fail_on.add(("suspend", CODE_MS.key))
    _, record = kill(container, "claude_code", KillScope.AGENT)
    assert record.status == "PARTIAL"
    statuses = {o.step.resource.key: o.status for o in record.outcomes}
    assert statuses[CODE_MS.key] is StepStatus.FAILED
    assert any(s is StepStatus.SUCCEEDED for s in statuses.values())


def test_ledger_keeps_operator_and_reason(container):
    _, record = kill(container, "claude_code", KillScope.PRINCIPAL, reason="leaked token")
    saved = container.ledger.get(record.id)
    assert saved.operator == "sec@acme.com" and saved.reason == "leaked token"


def test_reason_is_required(container):
    plan = container.planner.for_agent("claude_code", KillScope.AGENT)
    with pytest.raises(InvalidRequest):
        container.killer.execute(plan, "sec@acme.com", "  ")


def test_operator_allow_list():
    c = build(Settings(backend="memory", operators="sec@acme.com"))
    plan = c.planner.for_agent("claude_code", KillScope.AGENT)
    with pytest.raises(NotAuthorized):
        c.killer.execute(plan, "intern@acme.com", "oops")
    assert c.killer.execute(plan, "SEC@acme.com", "drill").status == "ACTIVE"


def test_second_kill_of_killed_agent_is_noop(container):
    kill(container, "claude_code", KillScope.AGENT)
    plan = container.planner.for_agent("claude_code", KillScope.AGENT)
    assert all(s.action is not ActionType.SUSPEND for s in plan.steps)


def test_agent_scope_never_suspends_foundation_models_or_providers(container):
    for name in ("claude_code", "pricing_agent", "store_ops_agent"):
        plan = container.planner.for_agent(name, KillScope.AGENT)
        assert not [s for s in plan.steps if s.resource.kind in (K.FOUNDATION_MODEL, K.MODEL_PROVIDER_SERVICE)], name


def test_app_fronting_an_agent_does_not_make_its_dependencies_shared(container):
    """store_copilot_app calls store_ops_agent; killing the agent still switches off its own registry entry."""
    plan = container.planner.for_agent("store_ops_agent", KillScope.AGENT)
    root = ResourceRef(K.AGENT_SERVICE, f"{S}.store_ops_agent")
    assert any(s.resource == root and s.action is ActionType.SUSPEND for s in plan.steps)
    assert "store_copilot_app" in plan.blast_radius[root.key]


def test_restore_retries_failed_restores(container):
    ws = container.fake
    _, record = kill(container, "claude_code", KillScope.AGENT)
    ws.fail_on.add(("resume", CODE_MS.key))
    first = container.restorer.execute(record.id, "sec@acme.com")
    assert first.restored_at is None
    ws.fail_on.clear()
    second = container.restorer.execute(record.id, "sec@acme.com")
    assert second.status == "RESTORED" and not ws.resources[CODE_MS].suspended


def test_shared_identity_not_disabled_at_agent_scope(container):
    """store_copilot_app also runs as the Store Ops SP, so an AGENT kill keeps that identity enabled."""
    sp = ResourceRef(K.SERVICE_PRINCIPAL, STORE_OPS_SP)
    plan = container.planner.for_agent("store_ops_agent", KillScope.AGENT)
    assert not any(s.resource == sp for s in plan.steps)
    assert any("stays enabled" in w for w in plan.warnings)
    plan = container.planner.for_agent("store_ops_agent", KillScope.PRINCIPAL)
    assert any(s.resource == sp and s.action is ActionType.DISABLE_PRINCIPAL for s in plan.steps)


def test_principal_names_cover_identities_outside_the_graph() -> None:
    """An agent principal that is not one of its resources still gets a display name."""
    from ug_agent_kill_switch.adapters import fakes
    from ug_agent_kill_switch.domains.models import Agent, AgentKind, Resource, ResourceKind, ResourceRef
    from ug_agent_kill_switch.services.kill_switch import CatalogService

    ws, registry, manifest = fakes.demo_estate()
    stand_in = "5f1c2a9e-0000-4000-8000-00000000a0ff"
    ws.add(Resource(ResourceRef(ResourceKind.SERVICE_PRINCIPAL, stand_in), comment="ks-demo-claude-code"))
    manifest = [a for a in manifest if a.name != "claude_code"] + [
        Agent("claude_code", AgentKind.CODING_AGENT, principals=[stand_in, CODING_GROUP])]
    catalog = CatalogService(fakes.InMemoryInventory(ws),
                             [fakes.InMemoryAgentSource(registry), fakes.InMemoryAgentSource(manifest)],
                             fakes.InMemoryKillLedger(), "f")
    names = catalog.principal_names(catalog.statuses())
    assert names[stand_in] == "ks-demo-claude-code"
    assert names[STORE_OPS_SP] == "store-ops-agent-sp"
    assert CODING_GROUP not in names


# ------------------------------------------------------------------ overlapping kills and ledger faults


def test_overlapping_kills_get_separate_deny_policies(container):
    kill(container, "store_ops_agent", KillScope.PRINCIPAL)
    plan = container.planner.for_agent("pricing_agent", KillScope.PRINCIPAL)
    assert any(s.action is ActionType.DENY_POLICY and s.resource == STORE_MS for s in plan.steps)
    container.killer.execute(plan, "sec@acme.com", "second incident")
    names = {name for (ref, name) in container.fake.policies if ref == STORE_MS}
    assert len(names) == 2


def test_restore_keeps_what_another_open_kill_depends_on(container):
    ws = container.fake
    _, first = kill(container, "pricing_agent", KillScope.GLOBAL)      # suspends the shared model service
    _, second = kill(container, "store_ops_agent", KillScope.PRINCIPAL)
    restored = container.restorer.execute(first.id, "sec@acme.com")
    assert restored.status == "PARTIALLY_RESTORED" and restored.restored_at is None
    held = [o for o in restored.outcomes if o.step.resource == STORE_MS and o.status is StepStatus.SUCCEEDED]
    assert held and "still in force" in held[0].message
    assert not ws.can_call(STORE_OPS_SP, STORE_MS)
    container.restorer.execute(second.id, "sec@acme.com")
    assert container.restorer.execute(first.id, "sec@acme.com").status == "RESTORED"
    assert container.catalog.status("store_ops_agent").state == "LIVE"
    assert container.catalog.status("pricing_agent").state == "LIVE"


class _BrokenLedger:
    def __init__(self, inner):
        self._inner = inner

    def save(self, record):
        raise RuntimeError("warehouse is stopped")

    def get(self, record_id):
        return self._inner.get(record_id)

    def list(self, limit=50):
        return self._inner.list(limit)


def test_ledger_failure_does_not_stop_the_kill(container):
    container.killer._ledger = _BrokenLedger(container.killer._ledger)
    plan, record = kill(container, "claude_code", KillScope.AGENT)
    assert len(record.outcomes) == len(plan.steps)
    assert all(o.status is StepStatus.SUCCEEDED for o in record.outcomes)
    assert any("ledger could not record" in w for w in record.warnings)


def test_cli_renders_every_record_status(container):
    from ug_agent_kill_switch.cli import cli

    _, first = kill(container, "pricing_agent", KillScope.GLOBAL)
    kill(container, "store_ops_agent", KillScope.PRINCIPAL)
    partial = container.restorer.execute(first.id, "sec@acme.com")
    assert partial.status == "PARTIALLY_RESTORED"
    cli._show_record(partial)  # must not raise a Rich markup error
