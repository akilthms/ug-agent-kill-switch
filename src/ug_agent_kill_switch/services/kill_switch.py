"""Application services. Each orchestrates ports to produce one outcome; none performs I/O itself."""

from __future__ import annotations

import logging
import uuid

from ug_agent_kill_switch.domains import statements
from ug_agent_kill_switch.domains.catalog import merge_agents
from ug_agent_kill_switch.domains.models import (
    ActionType,
    Agent,
    InvalidRequest,
    KillPlan,
    KillRecord,
    KillScope,
    KillStep,
    NotAuthorized,
    NotFound,
    Resource,
    ResourceKind,
    ResourceRef,
    StepOutcome,
    StepStatus,
    is_application_id,
    utcnow,
)
from ug_agent_kill_switch.domains.planner import KillPlanner
from ug_agent_kill_switch.domains.status import AgentStatus, agent_status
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

log = logging.getLogger(__name__)
_RESOURCE_WIDE = frozenset({ActionType.SUSPEND, ActionType.STOP_APP, ActionType.DISABLE_PRINCIPAL})


class CatalogService:
    """Builds the merged agent catalog and the planner over current resource state."""

    def __init__(self, inventory: ResourceInventory, sources: list[AgentSource], ledger: KillLedger,
                 deny_function: str) -> None:
        self._inventory = inventory
        self._sources = sources
        self._ledger = ledger
        self._deny_function = deny_function

    @property
    def deny_function(self) -> str:
        return self._deny_function

    def agents(self) -> list[Agent]:
        registry: list[Agent] = []
        manifest: list[Agent] = []
        for source in self._sources:
            for a in source.list_agents():
                (registry if a.source == "registry" else manifest).append(a)
        return merge_agents(registry, manifest)

    def agent(self, name: str) -> Agent:
        for a in self.agents():
            if a.name == name:
                return a
        raise NotFound(f"Agent '{name}' not found.")

    def resources(self, fresh: bool = False, agents: list[Agent] | None = None) -> dict[ResourceRef, Resource]:
        agents = self.agents() if agents is None else agents
        include = [ref for a in agents for ref in a.all_refs()]
        return {r.ref: r for r in self._inventory.list_resources(include, fresh=fresh)}

    def planner(self, fresh: bool = False) -> KillPlanner:
        agents = self.agents()
        return KillPlanner(resources=self.resources(fresh, agents), agents=agents, deny_function=self._deny_function)

    def statuses(self, fresh: bool = False) -> list[AgentStatus]:
        planner = self.planner(fresh)
        records = self._ledger.list(limit=500)
        return [agent_status(a, planner.closure(a), planner.resources, records) for a in planner.agents]

    def principal_names(self, statuses: list[AgentStatus]) -> dict[str, str]:
        """Display names for every service principal an agent runs as or depends on.

        Principals that are not in the agent's resource graph (a coding agent's stand-in identity,
        say) are looked up one by one, so the UI never has to show a bare application id.
        """
        names = {r.ref.name: r.comment for st in statuses for r in st.resources
                 if r.ref.kind is ResourceKind.SERVICE_PRINCIPAL and r.comment}
        for p in {p for st in statuses for p in st.agent.principals}:
            if p in names or not is_application_id(p):
                continue
            found = self._inventory.get(ResourceRef(ResourceKind.SERVICE_PRINCIPAL, p))
            if found and found.comment:
                names[p] = found.comment
        return names

    def status(self, name: str, fresh: bool = False) -> AgentStatus:
        for s in self.statuses(fresh):
            if s.agent.name == name:
                return s
        raise NotFound(f"Agent '{name}' not found.")


class PlanKillService:
    """Dry run: what a kill would do, with SQL/REST equivalents and blast radius. Changes nothing."""

    def __init__(self, catalog: CatalogService) -> None:
        self._catalog = catalog

    def for_agent(self, name: str, scope: KillScope) -> KillPlan:
        planner = self._catalog.planner(fresh=True)
        agent = next((a for a in planner.agents if a.name == name), None)
        if agent is None:
            raise NotFound(f"Agent '{name}' not found.")
        return planner.plan_agent(agent, scope)

    def for_resource(self, ref: ResourceRef, action: ActionType, principals: tuple[str, ...] = ()) -> KillPlan:
        return self._catalog.planner(fresh=True).plan_resource(ref, action, principals)


class Switchboard:
    """Bundles the outbound switch ports so the kill and restore services share one seam."""

    def __init__(self, access: AccessControl, services: ServiceSwitch, policies: PolicyEnforcer,
                 apps: AppSwitch, identities: IdentitySwitch) -> None:
        self.access = access
        self.services = services
        self.policies = policies
        self.apps = apps
        self.identities = identities


class ExecuteKillService:
    """Throws every switch in a plan, records each outcome, and keeps going past a failed step.

    A kill switch must do as much as it can: one failed revoke must not leave the suspend undone.
    """

    def __init__(self, switches: Switchboard, ledger: KillLedger, operators: frozenset[str]) -> None:
        self._s = switches
        self._ledger = ledger
        self._operators = operators

    def execute(self, plan: KillPlan, operator: str, reason: str) -> KillRecord:
        _authorize(operator, self._operators)
        if not reason.strip():
            raise InvalidRequest("A reason is required; it goes in the audit ledger.")
        record = KillRecord(id=uuid.uuid4().hex[:12], operator=operator, reason=reason.strip(), agent=plan.agent,
                            scope=plan.scope, created_at=utcnow(), outcomes=[], warnings=list(plan.warnings))
        ledger_error: str | None = None
        for step in plan.steps:
            record.outcomes.append(self._run(step))
            # Persist after every step, so a crash mid-kill is still auditable. A ledger failure must
            # never stop the kill itself: keep throwing switches and report the ledger problem.
            if ledger_error is None:  # after one failure, stop paying the ledger timeout on every step
                ledger_error = self._save(record)
        ledger_error = self._save(record)  # the final save decides whether the record is in the ledger
        if ledger_error:
            record.warnings.append(f"The kill ran, but the ledger could not record it ({ledger_error}). "
                                   f"Keep this record id ({record.id}) and its steps: restore needs them.")
            log.error("kill %s not recorded in the ledger: %s", record.id, ledger_error)
        return record

    def _save(self, record: KillRecord) -> str | None:
        try:
            self._ledger.save(record)
            return None
        except Exception as exc:  # noqa: BLE001
            return _short(exc)

    def _run(self, step: KillStep) -> StepOutcome:
        ref = step.resource
        try:
            undo: dict = {}
            if step.action is ActionType.REVOKE:
                self._s.access.revoke(ref, step.principals, step.privilege or "")
                undo = {"principals": list(step.principals), "privilege": step.privilege}
            elif step.action is ActionType.SUSPEND:
                self._s.services.suspend(ref)
            elif step.action is ActionType.DENY_POLICY:
                name = statements.policy_name(ref, step.principals)
                self._s.policies.attach_deny(ref, name, step.principals)
                undo = {"policy_name": name}
            elif step.action is ActionType.STOP_APP:
                self._s.apps.stop(ref.name)
            elif step.action is ActionType.DISABLE_PRINCIPAL:
                self._s.identities.disable(ref.name)
            msg = "Done." if step.enforced else "Recorded; Unity Gateway does not enforce this for agent services."
            return StepOutcome(step=step, status=StepStatus.SUCCEEDED, message=msg, undo=undo)
        except Exception as exc:  # noqa: BLE001 - every failure is recorded, never raised mid-kill
            return StepOutcome(step=step, status=StepStatus.FAILED, message=_short(exc))


class RestoreService:
    """Reverses every succeeded step of a kill, newest first, and marks the record restored.

    Kills can overlap: two agents can share a model service or an identity. A step is only undone
    when no other kill still in force covers that resource; otherwise it is kept in place, and the
    record stays open until it is restored again after the other kill.
    """

    def __init__(self, switches: Switchboard, ledger: KillLedger, operators: frozenset[str],
                 catalog: CatalogService | None = None) -> None:
        self._s = switches
        self._ledger = ledger
        self._operators = operators
        self._catalog = catalog

    def _in_force(self, record: KillRecord) -> list[tuple[KillRecord, frozenset[ResourceRef]]]:
        """Other open kills, each with every resource it switched off or depends on staying off."""
        others = [r for r in self._ledger.list(500) if r.id != record.id and not r.restored_at and r.touched]
        if not others:
            return []
        agents: dict[str, frozenset[ResourceRef]] = {}
        try:
            planner = self._catalog.planner() if self._catalog else None
            for a in planner.agents if planner else []:
                agents[a.name] = frozenset(planner.closure(a)) | frozenset(a.all_refs())
        except Exception:  # noqa: BLE001 - fall back to what each kill recorded
            agents = {}
        return [(r, r.touched | agents.get(r.agent or "", frozenset())) for r in others]

    @staticmethod
    def _holds(other: KillRecord, graph: frozenset[ResourceRef], o: StepOutcome) -> bool:
        """Does another open kill still need this step in place?

        Yes when it threw the very same switch, or when this step switches a resource off for every
        caller and the other kill's agent depends on that resource. A step that only cut this kill's
        own principals (a revoke or deny policy) never blocks another kill's restore.
        """
        same = any(x.step.resource == o.step.resource and x.step.action is o.step.action
                   and set(x.step.principals) == set(o.step.principals) for x in other.restorable)
        return same or (o.step.action in _RESOURCE_WIDE and o.step.resource in graph)

    def execute(self, record_id: str, operator: str) -> KillRecord:
        _authorize(operator, self._operators)
        record = self._ledger.get(record_id)
        if record is None:
            raise NotFound(f"Kill record '{record_id}' not found.")
        if record.restored_at:
            return record
        failed = False
        in_force = self._in_force(record)
        for outcome in reversed(record.restorable):
            holder = next((r for r, graph in in_force if self._holds(r, graph, outcome)), None)
            if holder is not None:
                failed = True
                outcome.status = StepStatus.SUCCEEDED
                outcome.message = (f"Kept in place: kill {holder.id}" + (f" ({holder.agent})" if holder.agent else "")
                                   + " is still in force and depends on it. Restore that kill, then this one again.")
                continue
            try:
                self._undo(outcome)
                outcome.status = StepStatus.RESTORED
                outcome.message = "Restored."
            except Exception as exc:  # noqa: BLE001
                failed = True
                outcome.status = StepStatus.RESTORE_FAILED
                outcome.message = f"Restore failed: {_short(exc)}"
        if not failed:
            record.restored_at = utcnow()
            record.restored_by = operator
        self._ledger.save(record)
        return record

    def _undo(self, o: StepOutcome) -> None:
        ref, step = o.step.resource, o.step
        if step.action is ActionType.REVOKE:
            self._s.access.grant(ref, tuple(o.undo.get("principals", step.principals)),
                                 o.undo.get("privilege") or step.privilege or "")
        elif step.action is ActionType.SUSPEND:
            self._s.services.resume(ref)
        elif step.action is ActionType.DENY_POLICY:
            self._s.policies.drop(ref, o.undo.get("policy_name") or statements.policy_name(ref, step.principals))
        elif step.action is ActionType.STOP_APP:
            self._s.apps.start(ref.name)
        elif step.action is ActionType.DISABLE_PRINCIPAL:
            self._s.identities.enable(ref.name)


class LedgerService:
    def __init__(self, ledger: KillLedger) -> None:
        self._ledger = ledger

    def list(self, limit: int = 50) -> list[KillRecord]:
        return self._ledger.list(limit)

    def get(self, record_id: str) -> KillRecord:
        r = self._ledger.get(record_id)
        if r is None:
            raise NotFound(f"Kill record '{record_id}' not found.")
        return r


def _authorize(operator: str, operators: frozenset[str]) -> None:
    """Empty allow-list means any caller the app lets in (app permissions are the outer gate)."""
    if operators and operator.lower() not in operators:
        raise NotAuthorized(f"{operator} is not a kill switch operator.")


def _short(exc: Exception) -> str:
    text = str(exc).strip().splitlines()
    return (text[0] if text else exc.__class__.__name__)[:400]


__all__ = [
    "CatalogService",
    "ExecuteKillService",
    "LedgerService",
    "PlanKillService",
    "RestoreService",
    "Switchboard",
]
