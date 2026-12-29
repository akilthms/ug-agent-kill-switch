"""In-memory adapters. They talk to nothing, and still fulfil the ports, so services run unchanged
against them in tests and in the app's offline demo mode (``KS_BACKEND=memory``).

All of them share one :class:`FakeWorkspace`, the way the real adapters share one workspace.
A deny policy or a revoke changes that shared state, so the fake gateway's ``call`` can answer
whether a principal would get through, which is what the tests assert.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable
from dataclasses import dataclass, field

from ug_agent_kill_switch.domains.models import (
    ENFORCED_SUSPEND_KINDS,
    USE_PRIVILEGE,
    Agent,
    AgentKind,
    Grant,
    KillRecord,
    Resource,
    ResourceKind,
    ResourceRef,
)
from ug_agent_kill_switch.ports.ports import (
    AccessControl,
    AgentSource,
    AppSwitch,
    IdentitySwitch,
    KillLedger,
    PolicyEnforcer,
    ResourceInventory,
    ServiceSwitch,
)


@dataclass
class FakeWorkspace:
    resources: dict[ResourceRef, Resource] = field(default_factory=dict)
    policies: dict[tuple[ResourceRef, str], tuple[str, ...]] = field(default_factory=dict)
    groups: dict[str, set[str]] = field(default_factory=dict)  # group -> members
    fail_on: set[tuple[str, str]] = field(default_factory=set)  # (operation, resource key) to fail
    calls: list[str] = field(default_factory=list)

    def add(self, res: Resource) -> Resource:
        self.resources[res.ref] = res
        return res

    def check(self, op: str, ref: ResourceRef) -> Resource:
        self.calls.append(f"{op} {ref.key}")
        if (op, ref.key) in self.fail_on:
            raise RuntimeError(f"Simulated failure: {op} on {ref.key}")
        if ref not in self.resources:
            raise LookupError(f"{ref.key} does not exist")
        return self.resources[ref]

    # -------------------------------------------------- gateway simulation used by tests

    def identities(self, principal: str) -> set[str]:
        return {principal, "account users"} | {g for g, m in self.groups.items() if principal in m}

    def can_call(self, principal: str, ref: ResourceRef) -> bool:
        """Would ``principal`` get a response from ``ref`` (and everything it routes through)?"""
        res = self.resources.get(ref)
        if res is None or res.is_off:
            return False
        ids = self.identities(principal)
        for (pref, _), targets in self.policies.items():
            if pref == ref and ids & set(targets):
                return False
        if res.ref.kind is ResourceKind.SERVICE_PRINCIPAL:
            return not res.disabled
        priv = USE_PRIVILEGE.get(res.ref.kind)
        if priv and principal != res.owner and not any(
            g.principal in ids and g.privilege == priv for g in res.grants
        ):
            return False
        # Dependencies run with the owner's privileges (definer's rights): only their on/off state matters.
        return all(self._dep_ok(d) for d in res.depends_on)

    def _dep_ok(self, ref: ResourceRef) -> bool:
        res = self.resources.get(ref)
        if res is None:
            return True
        if ref.kind in ENFORCED_SUSPEND_KINDS and res.suspended:
            return False
        if ref.kind is ResourceKind.SERVICE_PRINCIPAL and res.disabled:
            return False
        return all(self._dep_ok(d) for d in res.depends_on)


class InMemoryInventory(ResourceInventory):
    def __init__(self, ws: FakeWorkspace) -> None:
        self._ws = ws

    def list_resources(self, include: Iterable[ResourceRef] = (), fresh: bool = False) -> list[Resource]:
        out = []
        for res in self._ws.resources.values():
            r = copy.deepcopy(res)
            r.kill_policies = [name for (ref, name) in self._ws.policies if ref == res.ref]
            out.append(r)
        return out

    def get(self, ref: ResourceRef) -> Resource | None:
        return next((r for r in self.list_resources() if r.ref == ref), None)


class InMemoryAgentSource(AgentSource):
    def __init__(self, agents: list[Agent]) -> None:
        self._agents = agents

    def list_agents(self) -> list[Agent]:
        return copy.deepcopy(self._agents)


class InMemoryAccessControl(AccessControl):
    def __init__(self, ws: FakeWorkspace) -> None:
        self._ws = ws

    def revoke(self, ref: ResourceRef, principals: tuple[str, ...], privilege: str) -> None:
        res = self._ws.check("revoke", ref)
        res.grants = [g for g in res.grants
                      if not (g.is_direct and g.principal in principals and g.privilege == privilege)]

    def grant(self, ref: ResourceRef, principals: tuple[str, ...], privilege: str) -> None:
        res = self._ws.check("grant", ref)
        for p in principals:
            if not any(g.is_direct and g.principal == p and g.privilege == privilege for g in res.grants):
                res.grants.append(Grant(p, privilege))


class InMemoryServiceSwitch(ServiceSwitch):
    def __init__(self, ws: FakeWorkspace) -> None:
        self._ws = ws

    def suspend(self, ref: ResourceRef) -> None:
        self._ws.check("suspend", ref).suspended = True

    def resume(self, ref: ResourceRef) -> None:
        self._ws.check("resume", ref).suspended = False


class InMemoryPolicyEnforcer(PolicyEnforcer):
    def __init__(self, ws: FakeWorkspace) -> None:
        self._ws = ws

    def attach_deny(self, ref: ResourceRef, policy_name: str, principals: tuple[str, ...]) -> None:
        self._ws.check("attach_deny", ref)
        self._ws.policies[(ref, policy_name)] = principals

    def drop(self, ref: ResourceRef, policy_name: str) -> None:
        self._ws.check("drop_policy", ref)
        self._ws.policies.pop((ref, policy_name), None)


class InMemoryAppSwitch(AppSwitch):
    def __init__(self, ws: FakeWorkspace) -> None:
        self._ws = ws

    def stop(self, name: str) -> None:
        self._ws.check("stop", ResourceRef(ResourceKind.APP, name)).stopped = True

    def start(self, name: str) -> None:
        self._ws.check("start", ResourceRef(ResourceKind.APP, name)).stopped = False


class InMemoryIdentitySwitch(IdentitySwitch):
    def __init__(self, ws: FakeWorkspace) -> None:
        self._ws = ws

    def disable(self, application_id: str) -> None:
        self._ws.check("disable", ResourceRef(ResourceKind.SERVICE_PRINCIPAL, application_id)).disabled = True

    def enable(self, application_id: str) -> None:
        self._ws.check("enable", ResourceRef(ResourceKind.SERVICE_PRINCIPAL, application_id)).disabled = False


class InMemoryKillLedger(KillLedger):
    def __init__(self) -> None:
        self._records: dict[str, KillRecord] = {}

    def save(self, record: KillRecord) -> None:
        self._records[record.id] = copy.deepcopy(record)

    def get(self, record_id: str) -> KillRecord | None:
        r = self._records.get(record_id)
        return copy.deepcopy(r) if r else None

    def list(self, limit: int = 50) -> list[KillRecord]:
        return sorted((copy.deepcopy(r) for r in self._records.values()),
                      key=lambda r: r.created_at, reverse=True)[:limit]


# =============================================================================== demo estate

S = "acme.ai_platform"
STORE_OPS_SP = "5f1c2a9e-0000-4000-8000-00000000a001"
PRICING_SP = "5f1c2a9e-0000-4000-8000-00000000a002"
CODING_GROUP = "coding-agent-users"


def _r(kind: ResourceKind, name: str) -> ResourceRef:
    return ResourceRef(kind, name)


def demo_estate() -> tuple[FakeWorkspace, list[Agent], list[Agent]]:
    """A small, realistic estate: two registered agents, a coding agent, and an app.

    Returns the workspace, the registry agents, and the manifest agents. ``pricing_agent`` and
    ``store_ops_agent`` share the ``store_assistant`` model service and the ``gpt-oss`` foundation
    model, so they exercise blast-radius rules.
    """
    K = ResourceKind
    ws = FakeWorkspace(groups={CODING_GROUP: {"dev1@acme.com", "dev2@acme.com"}})
    owner = "ai-platform@acme.com"
    inherited = Grant("data-science", "EXECUTE", inherited_from="CATALOG acme")
    fm_oss = ws.add(Resource(_r(K.FOUNDATION_MODEL, "system.ai.gpt-oss-120b"), owner="System user",
                             comment="Databricks-hosted open-weight model",
                             grants=[Grant("account users", "EXECUTE", "SCHEMA system.ai")]))
    fm_claude = ws.add(Resource(_r(K.FOUNDATION_MODEL, "system.ai.databricks-claude-sonnet-4-5"),
                                owner="System user", comment="Databricks-hosted Claude",
                                grants=[Grant("account users", "EXECUTE", "SCHEMA system.ai")]))
    mps = ws.add(Resource(_r(K.MODEL_PROVIDER_SERVICE, f"{S}.partner_llm_provider"), owner=owner,
                          comment="External BYOK provider", grants=[Grant(owner, "EXECUTE")]))
    ms_store = ws.add(Resource(_r(K.MODEL_SERVICE, f"{S}.store_assistant_model"), owner=owner,
                               comment="Shared app-tier model service", depends_on=[fm_oss.ref],
                               grants=[Grant(STORE_OPS_SP, "EXECUTE"), Grant(PRICING_SP, "EXECUTE"), inherited]))
    ms_code = ws.add(Resource(_r(K.MODEL_SERVICE, f"{S}.coding_agent_model"), owner=owner,
                              comment="Model service Claude Code and Codex route through",
                              depends_on=[fm_claude.ref], grants=[Grant(CODING_GROUP, "EXECUTE")]))
    ms_partner = ws.add(Resource(_r(K.MODEL_SERVICE, f"{S}.partner_model"), owner=owner,
                                 comment="Routes to the external provider", depends_on=[mps.ref],
                                 grants=[Grant(PRICING_SP, "EXECUTE")]))
    conn_tickets = ws.add(Resource(_r(K.CONNECTION, f"{S}.ticketing_mcp_conn"), owner=owner,
                                   grants=[Grant(STORE_OPS_SP, "USE CONNECTION")]))
    mcp = ws.add(Resource(_r(K.MCP_SERVICE, f"{S}.ticketing_mcp"), owner=owner, comment="Ticketing tools",
                          depends_on=[conn_tickets.ref], grants=[Grant(STORE_OPS_SP, "EXECUTE"),
                                                                 Grant(CODING_GROUP, "EXECUTE")]))
    conn_store = ws.add(Resource(_r(K.CONNECTION, f"{S}.store_ops_agent_conn"), owner=owner,
                                 grants=[Grant("store-managers", "USE CONNECTION")]))
    conn_pricing = ws.add(Resource(_r(K.CONNECTION, f"{S}.pricing_agent_conn"), owner=owner,
                                   grants=[Grant("merchandising", "USE CONNECTION")]))
    as_store = ws.add(Resource(_r(K.AGENT_SERVICE, f"{S}.store_ops_agent"), owner=owner,
                               comment="Store Ops agent: pricing and stock", depends_on=[conn_store.ref],
                               grants=[Grant("store-managers", "EXECUTE")]))
    as_pricing = ws.add(Resource(_r(K.AGENT_SERVICE, f"{S}.pricing_agent"), owner=owner,
                                 comment="Pricing agent: markdown recommendations", depends_on=[conn_pricing.ref],
                                 grants=[Grant("merchandising", "EXECUTE")]))
    sp_store = ws.add(Resource(_r(K.SERVICE_PRINCIPAL, STORE_OPS_SP), comment="store-ops-agent-sp"))
    sp_pricing = ws.add(Resource(_r(K.SERVICE_PRINCIPAL, PRICING_SP), comment="pricing-agent-sp"))
    app = ws.add(Resource(_r(K.APP, "store-copilot"), owner=owner, comment="Store associate copilot (Databricks App)",
                          depends_on=[sp_store.ref], grants=[Grant("store-associates", "CAN_USE")]))

    registry = [
        Agent("store_ops_agent", AgentKind.REGISTERED_AGENT, as_store.comment or "", as_store.ref, source="registry"),
        Agent("pricing_agent", AgentKind.REGISTERED_AGENT, as_pricing.comment or "", as_pricing.ref,
              source="registry"),
    ]
    manifest = [
        Agent("store_ops_agent", AgentKind.REGISTERED_AGENT, principals=[STORE_OPS_SP],
              resources=[ms_store.ref, mcp.ref, sp_store.ref], owner_team="Store Operations"),
        Agent("pricing_agent", AgentKind.REGISTERED_AGENT, principals=[PRICING_SP],
              resources=[ms_store.ref, ms_partner.ref, sp_pricing.ref], owner_team="Merchandising"),
        Agent("claude_code", AgentKind.CODING_AGENT, "Claude Code and Codex for the engineering org",
              principals=[CODING_GROUP], resources=[ms_code.ref, mcp.ref], owner_team="Developer Platform"),
        Agent("store_copilot_app", AgentKind.APPLICATION, "Store associate copilot", root=app.ref,
              principals=[STORE_OPS_SP], resources=[as_store.ref], owner_team="Store Operations"),
    ]
    return ws, registry, manifest
