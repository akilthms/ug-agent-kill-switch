"""What the kill switch needs from the outside world. Interfaces only, one per capability."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from ug_agent_kill_switch.domains.models import Agent, KillRecord, Resource, ResourceRef


class ResourceInventory(Protocol):
    """Reads the current state of every resource the kill switch can act on."""

    def list_resources(self, include: Iterable[ResourceRef] = (), fresh: bool = False) -> list[Resource]:
        """Resources in scope plus ``include`` and everything they depend on. ``fresh`` skips any cache."""
        ...

    def get(self, ref: ResourceRef) -> Resource | None: ...


class AgentSource(Protocol):
    """Supplies agent definitions: the Unity Gateway agent registry, or a manifest."""

    def list_agents(self) -> list[Agent]: ...


class AccessControl(Protocol):
    """Grants and revokes a use privilege on a resource."""

    def revoke(self, ref: ResourceRef, principals: tuple[str, ...], privilege: str) -> None: ...

    def grant(self, ref: ResourceRef, principals: tuple[str, ...], privilege: str) -> None: ...


class ServiceSwitch(Protocol):
    """Unity Gateway administrative suspension."""

    def suspend(self, ref: ResourceRef) -> None: ...

    def resume(self, ref: ResourceRef) -> None: ...


class PolicyEnforcer(Protocol):
    """Attaches and drops the deny-all service policy."""

    def attach_deny(self, ref: ResourceRef, policy_name: str, principals: tuple[str, ...]) -> None: ...

    def drop(self, ref: ResourceRef, policy_name: str) -> None: ...


class AppSwitch(Protocol):
    def stop(self, name: str) -> None: ...

    def start(self, name: str) -> None: ...


class IdentitySwitch(Protocol):
    def disable(self, application_id: str) -> None: ...

    def enable(self, application_id: str) -> None: ...


class KillLedger(Protocol):
    """Durable record of every kill and restore, for audit and for undo."""

    def save(self, record: KillRecord) -> None: ...

    def get(self, record_id: str) -> KillRecord | None: ...

    def list(self, limit: int = 50) -> list[KillRecord]: ...
