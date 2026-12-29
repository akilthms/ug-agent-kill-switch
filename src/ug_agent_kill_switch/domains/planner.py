"""Kill planning: decide which switches to throw. Pure business rules, no I/O.

Two entry points:

* :meth:`KillPlanner.plan_agent` builds a full kill for one agent at a chosen scope, across every
  level of its dependency graph, and reports the blast radius on agents that share a dependency.
* :meth:`KillPlanner.plan_resource` builds a single, granular switch on one resource, for operators
  who want to act at exactly one level (for example revoke one foundation model from one group).
"""

from __future__ import annotations

from dataclasses import dataclass

from ug_agent_kill_switch.domains import statements
from ug_agent_kill_switch.domains.models import (
    ENFORCED_SUSPEND_KINDS,
    POLICY_KINDS,
    RECORDED_ONLY_SUSPEND_KINDS,
    USE_PRIVILEGE,
    ActionType,
    Agent,
    InvalidRequest,
    KillPlan,
    KillScope,
    KillStep,
    NotFound,
    Resource,
    ResourceKind,
    ResourceRef,
)

ALLOWED_ACTIONS: dict[ResourceKind, tuple[ActionType, ...]] = {
    ResourceKind.FOUNDATION_MODEL: (ActionType.REVOKE, ActionType.DENY_POLICY, ActionType.SUSPEND),
    ResourceKind.MODEL_PROVIDER_SERVICE: (ActionType.REVOKE, ActionType.DENY_POLICY, ActionType.SUSPEND),
    ResourceKind.MODEL_SERVICE: (ActionType.REVOKE, ActionType.DENY_POLICY, ActionType.SUSPEND),
    ResourceKind.MCP_SERVICE: (ActionType.REVOKE, ActionType.DENY_POLICY, ActionType.SUSPEND),
    ResourceKind.CONNECTION: (ActionType.REVOKE,),
    ResourceKind.AGENT_SERVICE: (ActionType.REVOKE, ActionType.SUSPEND),
    ResourceKind.APP: (ActionType.STOP_APP, ActionType.REVOKE),
    ResourceKind.SERVING_ENDPOINT: (ActionType.REVOKE,),
    ResourceKind.SERVICE_PRINCIPAL: (ActionType.DISABLE_PRINCIPAL,),
}


@dataclass
class KillPlanner:
    """Domain service. ``resources`` is the current state of every known resource, keyed by ref."""

    resources: dict[ResourceRef, Resource]
    agents: list[Agent]
    deny_function: str

    # ---------------------------------------------------------------- graph

    def closure(self, agent: Agent, stop_at: frozenset[ResourceRef] = frozenset()) -> list[ResourceRef]:
        """Every resource the agent reaches, directly or through dependencies, in discovery order.
        ``stop_at`` resources are not entered (used to ignore paths that run through another agent)."""
        seen: list[ResourceRef] = []
        stack = list(reversed([r for r in agent.all_refs() if r not in stop_at]))
        while stack:
            ref = stack.pop()
            if ref in seen or ref in stop_at:
                continue
            seen.append(ref)
            res = self.resources.get(ref)
            if res:
                stack.extend(reversed([d for d in res.depends_on if d not in seen]))
        return seen

    def sharers(self, ref: ResourceRef, agent: Agent) -> list[str]:
        """Other agents that use ``ref`` on their own, not merely by calling ``agent``.

        An app that fronts a registered agent reaches that agent's dependencies only through it, so
        killing the agent does not count those as shared (the app appears in the blast radius of the
        agent's root instead)."""
        stop = frozenset({agent.root}) if agent.root else frozenset()
        return [a.name for a in self.agents if a.name != agent.name and ref in self.closure(a, stop)]

    def dependents(self, ref: ResourceRef, agent: Agent) -> list[str]:
        """Every other agent whose graph contains ``ref`` by any path (for blast-radius reporting)."""
        return [a.name for a in self.agents if a.name != agent.name and ref in self.closure(a)]

    # ---------------------------------------------------------------- agent kill

    def plan_agent(self, agent: Agent, scope: KillScope) -> KillPlan:
        plan = KillPlan(agent=agent.name, scope=scope, steps=[])
        refs = self.closure(agent)
        principals = tuple(agent.principals)
        if scope is KillScope.PRINCIPAL and not principals:
            raise InvalidRequest(
                f"Agent '{agent.name}' declares no principals, so a principal-scoped kill has nothing to cut. "
                "Add the agent's service principal or group to the manifest, or use scope AGENT or GLOBAL."
            )
        for ref in refs:
            res = self.resources.get(ref)
            if res is None and ref.kind in _ROUTED_KINDS and ref not in agent.resources:
                continue  # an unlisted model behind a model service; the model-service step covers it
            if res is None:
                plan.warnings.append(f"{ref.key} is not visible to the kill switch; it was skipped. "
                                     "Grant the kill switch identity MANAGE on it.")
                continue
            shared_with = self.sharers(ref, agent)
            affected = self.dependents(ref, agent)
            if affected:
                plan.blast_radius[ref.key] = affected
            # Providers and foundation models serve the whole metastore, not just known agents, so
            # an AGENT-scoped kill never suspends them: only GLOBAL scope or a direct resource kill does.
            exclusive = not shared_with and ref.kind not in _ROUTED_KINDS
            if scope is KillScope.GLOBAL or (scope is KillScope.AGENT and exclusive):
                self._switch_off(res, plan, affected)
            elif ref.kind in _ROUTED_KINDS and ref not in agent.resources:
                continue  # reached only through a model service; the model-service step cuts it
            elif ref.kind is ResourceKind.CONNECTION and ref not in agent.resources and not any(
                    g.is_direct and g.principal in principals for g in res.grants):
                continue  # reached only through an MCP or agent service, which is cut at its own level
            else:
                self._cut_principals(res, principals, plan, scope, shared_with)
        if scope is KillScope.AGENT and any(s.action in (ActionType.SUSPEND, ActionType.STOP_APP,
                                                         ActionType.DISABLE_PRINCIPAL) for s in plan.steps):
            plan.warnings.append("Agent scope switches off resources no other declared agent uses. A workload "
                                 "that is not in the agent catalog would also lose them; check before you arm.")
        plan.steps.sort(key=lambda s: -s.level.value)
        self._dedupe(plan)
        if plan.is_empty:
            plan.warnings.append("Nothing to do: every resource in this agent's graph is already off.")
        return plan

    def _switch_off(self, res: Resource, plan: KillPlan, shared_with: list[str]) -> None:
        """Turn the resource off for every caller."""
        ref, kind = res.ref, res.ref.kind
        if shared_with:
            plan.warnings.append(f"Switching off {ref.name} also affects: {', '.join(shared_with)}.")
        if kind in ENFORCED_SUSPEND_KINDS:
            if res.suspended:
                return
            if kind is ResourceKind.FOUNDATION_MODEL:
                plan.warnings.append(f"Suspending {ref.name} needs metastore admin or MANAGE on system.ai, "
                                     "and blocks it for every user in the metastore.")
            plan.steps.append(self._step(ref, ActionType.SUSPEND, rationale=_SUSPEND_WHY[kind]))
            return
        if kind in RECORDED_ONLY_SUSPEND_KINDS:
            if not res.suspended:
                plan.steps.append(self._step(
                    ref, ActionType.SUSPEND, enforced=False,
                    rationale="Marks the agent Suspended in the Unity Gateway registry. Unity Gateway only "
                              "records this for agent services (Beta); the revoke and dependency steps "
                              "do the blocking."))
            self._revoke_all_direct(res, plan)
            return
        if kind is ResourceKind.CONNECTION or kind is ResourceKind.SERVING_ENDPOINT:
            self._revoke_all_direct(res, plan)
            inherited = sorted({g.principal for g in res.grants if not g.is_direct
                                and g.privilege == USE_PRIVILEGE[kind]})
            if inherited:
                plan.warnings.append(f"{ref.name}: {', '.join(inherited)} keep {USE_PRIVILEGE[kind]} through a "
                                     "parent grant, which a revoke on the connection cannot remove.")
            return
        if kind is ResourceKind.APP:
            if not res.stopped:
                plan.steps.append(self._step(ref, ActionType.STOP_APP,
                                             rationale="Stops the app's compute, so it serves no requests."))
            return
        if kind is ResourceKind.SERVICE_PRINCIPAL and not res.disabled:
            plan.steps.append(self._step(
                ref, ActionType.DISABLE_PRINCIPAL,
                rationale="Deactivates the agent's identity in the workspace, so none of its tokens work."))

    def _cut_principals(self, res: Resource, principals: tuple[str, ...], plan: KillPlan,
                        scope: KillScope = KillScope.PRINCIPAL, shared_with: list[str] | None = None) -> None:
        """Cut only the agent's identities; every other caller keeps working."""
        ref, kind = res.ref, res.ref.kind
        if not principals:
            plan.warnings.append(f"{ref.name} is shared and the agent declares no principals, so it was left on. "
                                 "Declare the agent's principals, or use GLOBAL scope.")
            return
        if kind is ResourceKind.SERVICE_PRINCIPAL:
            if ref.name not in principals or res.disabled:
                return
            if shared_with and scope is not KillScope.PRINCIPAL:
                # An identity another agent also runs as is only disabled when the operator asks for
                # an identity kill (PRINCIPAL) or everything (GLOBAL), never as a side effect.
                plan.warnings.append(f"Identity {res.comment or ref.name} is also used by {', '.join(shared_with)}, "
                                     "so it stays enabled. Use PRINCIPAL scope to disable it as well.")
                return
            plan.steps.append(self._step(ref, ActionType.DISABLE_PRINCIPAL,
                                         rationale="Deactivates the agent's own identity."))
            if shared_with:
                plan.warnings.append(f"Disabling {res.comment or ref.name} also stops {', '.join(shared_with)}.")
            return
        if kind is ResourceKind.APP:
            return  # an app is the agent's front door, not something its principals call
        priv = USE_PRIVILEGE.get(kind)
        direct = sorted({g.principal for g in res.grants if g.is_direct and g.privilege == priv
                         and g.principal in principals})
        if direct:
            plan.steps.append(self._step(ref, ActionType.REVOKE, principals=tuple(direct), privilege=priv,
                                         rationale="Removes the agent's direct grant."))
        if kind in POLICY_KINDS:
            if statements.policy_name(ref, principals) not in res.kill_policies:
                plan.steps.append(self._step(
                    ref, ActionType.DENY_POLICY, principals=principals,
                    rationale="A deny-all service policy for the agent's principals. Blocks them even when "
                              "access comes from a catalog grant or a group, which a revoke cannot reach."))
            if kind in (ResourceKind.MODEL_PROVIDER_SERVICE, ResourceKind.FOUNDATION_MODEL):
                plan.warnings.append(f"{ref.name}: model services call their destinations with the model "
                                     "service owner's privileges, so this step only stops the agent calling "
                                     "the model directly. The model-service step cuts its routed traffic.")
        elif not direct:
            inherited = sorted({g.principal for g in res.grants if g.privilege == priv and not g.is_direct})
            plan.warnings.append(f"{ref.name}: the agent has no direct {priv} grant to revoke"
                                 + (f" (inherited by {', '.join(inherited)})" if inherited else "")
                                 + ", and this kind takes no service policy. Use GLOBAL scope to cut it for all.")

    def _revoke_all_direct(self, res: Resource, plan: KillPlan) -> None:
        grants = res.direct_use_grants()
        if grants:
            plan.steps.append(self._step(res.ref, ActionType.REVOKE,
                                         principals=tuple(sorted({g.principal for g in grants})),
                                         privilege=USE_PRIVILEGE[res.ref.kind],
                                         rationale="Removes every direct grant, so no caller can use it."))

    # ---------------------------------------------------------------- single resource

    def plan_resource(self, ref: ResourceRef, action: ActionType, principals: tuple[str, ...] = ()) -> KillPlan:
        res = self.resources.get(ref)
        if res is None:
            raise NotFound(f"{ref.key} not found or not visible to the kill switch.")
        if action not in ALLOWED_ACTIONS[ref.kind]:
            allowed = ", ".join(a.value for a in ALLOWED_ACTIONS[ref.kind])
            raise InvalidRequest(f"{action.value} does not apply to {ref.kind.value}. Allowed: {allowed}.")
        plan = KillPlan(agent=None, scope=None, steps=[])
        if action is ActionType.REVOKE:
            if not principals:
                grants = res.direct_use_grants()
                principals = tuple(sorted({g.principal for g in grants}))
            if not principals:
                raise InvalidRequest(f"{ref.name} has no direct grants to revoke.")
            plan.steps.append(self._step(ref, action, principals=principals, privilege=USE_PRIVILEGE[ref.kind]))
        elif action is ActionType.DENY_POLICY:
            if not principals:
                principals = ("account users",)
            plan.steps.append(self._step(ref, action, principals=principals))
        elif action is ActionType.SUSPEND:
            plan.steps.append(self._step(ref, action, enforced=ref.kind not in RECORDED_ONLY_SUSPEND_KINDS))
        else:
            plan.steps.append(self._step(ref, action))
        for agent in self.agents:
            if ref in self.closure(agent):
                plan.blast_radius.setdefault(ref.key, []).append(agent.name)
        return plan

    # ---------------------------------------------------------------- helpers

    def _step(self, ref: ResourceRef, action: ActionType, principals: tuple[str, ...] = (),
              privilege: str | None = None, rationale: str = "", enforced: bool = True) -> KillStep:
        return KillStep(
            resource=ref,
            action=action,
            principals=principals,
            privilege=privilege,
            statement=statements.render(ref, action, principals, privilege, self.deny_function),
            rationale=rationale,
            enforced=enforced,
        )

    @staticmethod
    def _dedupe(plan: KillPlan) -> None:
        seen: set[tuple] = set()
        unique = []
        for s in plan.steps:
            key = (s.resource, s.action, s.principals)
            if key not in seen:
                seen.add(key)
                unique.append(s)
        plan.steps = unique
        plan.warnings = list(dict.fromkeys(plan.warnings))


_ROUTED_KINDS = frozenset({ResourceKind.FOUNDATION_MODEL, ResourceKind.MODEL_PROVIDER_SERVICE})

_SUSPEND_WHY = {
    ResourceKind.FOUNDATION_MODEL: "Suspends the foundation model service; every model service routed to it fails.",
    ResourceKind.MODEL_PROVIDER_SERVICE: "Suspends the external provider. Every model service that routes "
                                         "through it, including as a fallback, rejects new requests.",
    ResourceKind.MODEL_SERVICE: "Suspends the model service; Unity Gateway rejects new requests with HTTP 400.",
    ResourceKind.MCP_SERVICE: "Suspends the MCP service, including tools/list and tools/call.",
}
