"""Agent status rules. Pure Python."""

from __future__ import annotations

from dataclasses import dataclass, field

from ug_agent_kill_switch.domains.models import Agent, KillRecord, Resource, ResourceRef


@dataclass
class AgentStatus:
    agent: Agent
    state: str  # LIVE, KILLED, DEGRADED
    resources: list[Resource] = field(default_factory=list)
    off: list[str] = field(default_factory=list)  # resource keys switched off for everyone
    active_kill_ids: list[str] = field(default_factory=list)


def agent_status(agent: Agent, closure: list[ResourceRef], resources: dict[ResourceRef, Resource],
                 records: list[KillRecord]) -> AgentStatus:
    """KILLED: an unrestored kill targets this agent. DEGRADED: something it depends on is off for
    everyone (killed elsewhere or by hand). LIVE: neither."""
    present = [resources[r] for r in closure if r in resources]
    off = [r.ref.key for r in present if r.is_off or r.kill_policies]
    active = [k.id for k in records if k.agent == agent.name and k.restored_at is None and k.restorable]
    state = "KILLED" if active else ("DEGRADED" if off else "LIVE")
    return AgentStatus(agent=agent, state=state, resources=present, off=off, active_kill_ids=active)
