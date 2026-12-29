"""Agent catalog rules: merge agent sources, and encode ledger records. Pure Python."""

from __future__ import annotations

from datetime import datetime

from ug_agent_kill_switch.domains.models import (
    ActionType,
    Agent,
    AgentKind,
    KillRecord,
    KillScope,
    KillStep,
    ResourceRef,
    StepOutcome,
    StepStatus,
)


def merge_agents(registry: list[Agent], manifest: list[Agent]) -> list[Agent]:
    """The registry is the source of truth for what exists; the manifest adds what it cannot model.

    A manifest entry matches a registry agent by name or by root resource. When it matches, its
    principals, extra resources, kind, and description are layered on. Unmatched manifest entries
    (coding agents, apps, anything not registered) are added as they are.
    """
    merged: dict[str, Agent] = {a.name: a for a in registry}
    by_root = {a.root: a for a in registry if a.root}
    for m in manifest:
        target = merged.get(m.name) or (by_root.get(m.root) if m.root else None)
        if target is None:
            merged[m.name] = m
            continue
        target.principals = list(dict.fromkeys([*target.principals, *m.principals]))
        target.resources = list(dict.fromkeys([*target.resources, *m.resources]))
        if m.description:
            target.description = m.description
        if m.owner_team:
            target.owner_team = m.owner_team
        if m.kind is not AgentKind.REGISTERED_AGENT:
            target.kind = m.kind
        target.source = "registry+manifest"
    return sorted(merged.values(), key=lambda a: (a.kind.value, a.name))


# ---------------------------------------------------------------- ledger codec


def record_to_dict(r: KillRecord) -> dict:
    return {
        "id": r.id,
        "operator": r.operator,
        "reason": r.reason,
        "agent": r.agent,
        "scope": r.scope.value if r.scope else None,
        "created_at": r.created_at.isoformat(),
        "restored_at": r.restored_at.isoformat() if r.restored_at else None,
        "restored_by": r.restored_by,
        "warnings": r.warnings,
        "status": r.status,
        "outcomes": [
            {
                "resource": o.step.resource.key,
                "action": o.step.action.value,
                "principals": list(o.step.principals),
                "privilege": o.step.privilege,
                "statement": o.step.statement,
                "rationale": o.step.rationale,
                "enforced": o.step.enforced,
                "status": o.status.value,
                "message": o.message,
                "undo": o.undo,
            }
            for o in r.outcomes
        ],
    }


def record_from_dict(d: dict) -> KillRecord:
    outcomes = [
        StepOutcome(
            step=KillStep(
                resource=ResourceRef.parse(o["resource"]),
                action=ActionType(o["action"]),
                principals=tuple(o.get("principals") or ()),
                privilege=o.get("privilege"),
                statement=o.get("statement", ""),
                rationale=o.get("rationale", ""),
                enforced=o.get("enforced", True),
            ),
            status=StepStatus(o["status"]),
            message=o.get("message", ""),
            undo=o.get("undo") or {},
        )
        for o in d.get("outcomes", [])
    ]
    return KillRecord(
        id=d["id"],
        operator=d["operator"],
        reason=d.get("reason", ""),
        agent=d.get("agent"),
        scope=KillScope(d["scope"]) if d.get("scope") else None,
        created_at=datetime.fromisoformat(d["created_at"]),
        outcomes=outcomes,
        warnings=d.get("warnings", []),
        restored_at=datetime.fromisoformat(d["restored_at"]) if d.get("restored_at") else None,
        restored_by=d.get("restored_by"),
    )
