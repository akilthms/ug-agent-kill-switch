"""Pydantic request/response schemas, and their mapping from domain objects."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ug_agent_kill_switch.domains.catalog import record_to_dict
from ug_agent_kill_switch.domains.models import (
    ActionType,
    KillLevel,
    KillPlan,
    KillRecord,
    KillScope,
    Resource,
    ResourceRef,
)
from ug_agent_kill_switch.domains.planner import ALLOWED_ACTIONS
from ug_agent_kill_switch.domains.status import AgentStatus


class ResourceOut(BaseModel):
    key: str
    kind: str
    name: str
    level: int
    level_label: str
    owner: str | None
    comment: str | None
    state: str  # ON, OFF, KILLED_FOR_SOME
    suspended: bool
    depends_on: list[str]
    direct_grants: list[dict]
    inherited_grants: list[dict]
    kill_policies: list[str]
    actions: list[str]

    @classmethod
    def of(cls, r: Resource) -> ResourceOut:
        state = "OFF" if r.is_off else ("RESTRICTED" if r.kill_policies else "ON")
        return cls(
            key=r.ref.key, kind=r.ref.kind.value, name=r.ref.name, level=r.ref.level.value,
            level_label=r.ref.level.label, owner=r.owner, comment=r.comment, state=state, suspended=r.suspended,
            depends_on=[d.key for d in r.depends_on],
            direct_grants=[{"principal": g.principal, "privilege": g.privilege} for g in r.grants if g.is_direct],
            inherited_grants=[{"principal": g.principal, "privilege": g.privilege, "from": g.inherited_from}
                              for g in r.grants if not g.is_direct],
            kill_policies=r.kill_policies,
            actions=[a.value for a in ALLOWED_ACTIONS[r.ref.kind]],
        )


class AgentOut(BaseModel):
    name: str
    kind: str
    description: str
    owner_team: str
    source: str
    root: str | None
    principals: list[str]
    state: str
    off: list[str]
    active_kill_ids: list[str]
    resources: list[ResourceOut]

    @classmethod
    def of(cls, s: AgentStatus) -> AgentOut:
        a = s.agent
        return cls(name=a.name, kind=a.kind.value, description=a.description, owner_team=a.owner_team,
                   source=a.source, root=a.root.key if a.root else None, principals=a.principals, state=s.state,
                   off=s.off, active_kill_ids=s.active_kill_ids,
                   resources=[ResourceOut.of(r) for r in sorted(s.resources, key=lambda r: -r.ref.level.value)])


class StepOut(BaseModel):
    resource: str
    kind: str
    name: str
    level: int
    level_label: str
    action: str
    principals: list[str]
    privilege: str | None
    statement: str
    rationale: str
    enforced: bool


class PlanOut(BaseModel):
    agent: str | None
    scope: str | None
    steps: list[StepOut]
    warnings: list[str]
    blast_radius: dict[str, list[str]]

    @classmethod
    def of(cls, p: KillPlan) -> PlanOut:
        return cls(
            agent=p.agent, scope=p.scope.value if p.scope else None, warnings=p.warnings,
            blast_radius=p.blast_radius,
            steps=[StepOut(resource=s.resource.key, kind=s.resource.kind.value, name=s.resource.name,
                           level=s.level.value, level_label=s.level.label, action=s.action.value,
                           principals=list(s.principals), privilege=s.privilege, statement=s.statement,
                           rationale=s.rationale, enforced=s.enforced) for s in p.steps],
        )


class RecordOut(BaseModel):
    data: dict

    @classmethod
    def of(cls, r: KillRecord) -> dict:
        return record_to_dict(r)


class AgentPlanIn(BaseModel):
    scope: KillScope = KillScope.AGENT


class AgentKillIn(AgentPlanIn):
    reason: str = Field(min_length=1, max_length=2000)
    confirm: str = Field(description="Must equal the agent name; guards against a misclick.")


class ResourcePlanIn(BaseModel):
    resource: str = Field(description="KIND:name, for example MODEL_SERVICE:main.ai.chat")
    action: ActionType
    principals: list[str] = []

    def ref(self) -> ResourceRef:
        return ResourceRef.parse(self.resource)


class ResourceKillIn(ResourcePlanIn):
    reason: str = Field(min_length=1, max_length=2000)


LEVELS = [{"level": lvl.value, "label": lvl.label} for lvl in KillLevel]
