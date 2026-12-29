"""Core entities for the agent kill switch. Pure Python: no frameworks, no SDKs.

Vocabulary
----------
* A **resource** is one thing an agent depends on that the platform can switch off: a foundation
  model, a model provider service, a model service, an MCP service, a UC connection, an agent
  service in the Unity Gateway agent registry, a Databricks App, a serving endpoint, or the
  service principal the agent runs as.
* An **agent** is a named bundle of resources plus the principals the agent acts as. Agents come
  from the Unity Gateway agent registry (agent services) and from a manifest for things the
  registry does not model, such as coding agents and apps.
* A **kill level** is where in the stack a switch acts, from the most granular (one foundation
  model) to the broadest (the agent's identity).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum


class ResourceKind(str, Enum):
    """Every kind of thing the kill switch can act on."""

    FOUNDATION_MODEL = "FOUNDATION_MODEL"  # system.ai model service (Databricks-hosted)
    MODEL_PROVIDER_SERVICE = "MODEL_PROVIDER_SERVICE"  # external provider (BYOK)
    MODEL_SERVICE = "MODEL_SERVICE"
    MCP_SERVICE = "MCP_SERVICE"
    CONNECTION = "CONNECTION"
    AGENT_SERVICE = "AGENT_SERVICE"  # Unity Gateway agent registry entry
    APP = "APP"  # Databricks App
    SERVING_ENDPOINT = "SERVING_ENDPOINT"  # Model Serving endpoint (agent or legacy model)
    SERVICE_PRINCIPAL = "SERVICE_PRINCIPAL"  # identity the agent runs as


class KillLevel(int, Enum):
    """Where a switch acts, ordered from most granular (1) to broadest (6)."""

    FOUNDATION_MODEL = 1
    MODEL_SERVICE = 2
    TOOLS = 3  # MCP services and the UC connections behind them
    AGENT = 4  # registered agent services
    APPLICATION = 5  # apps, serving endpoints
    IDENTITY = 6  # the principal itself

    @property
    def label(self) -> str:
        return {
            KillLevel.FOUNDATION_MODEL: "Foundation model",
            KillLevel.MODEL_SERVICE: "Model service",
            KillLevel.TOOLS: "Tools and connections",
            KillLevel.AGENT: "Agent registry",
            KillLevel.APPLICATION: "Application",
            KillLevel.IDENTITY: "Identity",
        }[self]


LEVEL_OF_KIND: dict[ResourceKind, KillLevel] = {
    ResourceKind.FOUNDATION_MODEL: KillLevel.FOUNDATION_MODEL,
    ResourceKind.MODEL_PROVIDER_SERVICE: KillLevel.FOUNDATION_MODEL,
    ResourceKind.MODEL_SERVICE: KillLevel.MODEL_SERVICE,
    ResourceKind.MCP_SERVICE: KillLevel.TOOLS,
    ResourceKind.CONNECTION: KillLevel.TOOLS,
    ResourceKind.AGENT_SERVICE: KillLevel.AGENT,
    ResourceKind.APP: KillLevel.APPLICATION,
    ResourceKind.SERVING_ENDPOINT: KillLevel.APPLICATION,
    ResourceKind.SERVICE_PRINCIPAL: KillLevel.IDENTITY,
}

# The privilege that lets a caller *use* each resource kind. Revoking it is the "revoke" switch.
USE_PRIVILEGE: dict[ResourceKind, str] = {
    ResourceKind.FOUNDATION_MODEL: "EXECUTE",
    ResourceKind.MODEL_PROVIDER_SERVICE: "EXECUTE",
    ResourceKind.MODEL_SERVICE: "EXECUTE",
    ResourceKind.MCP_SERVICE: "EXECUTE",
    ResourceKind.AGENT_SERVICE: "EXECUTE",
    ResourceKind.CONNECTION: "USE CONNECTION",
    ResourceKind.APP: "CAN_USE",
    ResourceKind.SERVING_ENDPOINT: "CAN_QUERY",
}

# Kinds that Unity Gateway can suspend and that enforce the suspension on requests.
ENFORCED_SUSPEND_KINDS = frozenset(
    {
        ResourceKind.FOUNDATION_MODEL,
        ResourceKind.MODEL_PROVIDER_SERVICE,
        ResourceKind.MODEL_SERVICE,
        ResourceKind.MCP_SERVICE,
    }
)
# Agent services accept a suspend, but Unity Gateway only records it (Beta); requests still flow.
RECORDED_ONLY_SUSPEND_KINDS = frozenset({ResourceKind.AGENT_SERVICE})
# Kinds a Unity Gateway service policy can be attached to.
POLICY_KINDS = frozenset(
    {
        ResourceKind.FOUNDATION_MODEL,
        ResourceKind.MODEL_PROVIDER_SERVICE,
        ResourceKind.MODEL_SERVICE,
        ResourceKind.MCP_SERVICE,
    }
)
# Kinds whose grants live in Unity Catalog (vs workspace ACLs for apps and endpoints).
UC_KINDS = frozenset(
    {
        ResourceKind.FOUNDATION_MODEL,
        ResourceKind.MODEL_PROVIDER_SERVICE,
        ResourceKind.MODEL_SERVICE,
        ResourceKind.MCP_SERVICE,
        ResourceKind.CONNECTION,
        ResourceKind.AGENT_SERVICE,
    }
)


class ActionType(str, Enum):
    """A single switch. Every action has an inverse, so every kill can be restored."""

    REVOKE = "REVOKE"  # remove a principal's use privilege on the resource
    SUSPEND = "SUSPEND"  # Unity Gateway administrative suspension
    DENY_POLICY = "DENY_POLICY"  # attach a deny-all service policy for given principals
    STOP_APP = "STOP_APP"
    DISABLE_PRINCIPAL = "DISABLE_PRINCIPAL"

    @property
    def inverse_label(self) -> str:
        return {
            ActionType.REVOKE: "GRANT",
            ActionType.SUSPEND: "RESUME",
            ActionType.DENY_POLICY: "DROP POLICY",
            ActionType.STOP_APP: "START APP",
            ActionType.DISABLE_PRINCIPAL: "ENABLE PRINCIPAL",
        }[self]


class KillScope(str, Enum):
    """How wide an agent kill reaches.

    * ``PRINCIPAL``: cut only the agent's own identities, everywhere in its dependency graph.
      Other callers of shared services keep working. Surgical.
    * ``AGENT``: switch off what only this agent uses, and cut the agent's identities from what
      it shares with other agents. The default.
    * ``GLOBAL``: switch off every resource in the graph for every caller. Use when a shared
      dependency itself is compromised. Largest blast radius.
    """

    PRINCIPAL = "PRINCIPAL"
    AGENT = "AGENT"
    GLOBAL = "GLOBAL"


class AgentKind(str, Enum):
    REGISTERED_AGENT = "REGISTERED_AGENT"  # agent service in the Unity Gateway registry
    CODING_AGENT = "CODING_AGENT"  # Claude Code, Codex, Cursor routed through a model service
    APPLICATION = "APPLICATION"  # Databricks App or serving endpoint fronting an agent


class StepStatus(str, Enum):
    PLANNED = "PLANNED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    RESTORED = "RESTORED"
    RESTORE_FAILED = "RESTORE_FAILED"


@dataclass(frozen=True)
class ResourceRef:
    kind: ResourceKind
    name: str  # three-part UC name, app name, endpoint name, or SP application id

    @property
    def key(self) -> str:
        return f"{self.kind.value}:{self.name}"

    @property
    def level(self) -> KillLevel:
        return LEVEL_OF_KIND[self.kind]

    @classmethod
    def parse(cls, key: str) -> ResourceRef:
        kind, _, name = key.partition(":")
        return cls(ResourceKind(kind), name)


@dataclass(frozen=True)
class Grant:
    principal: str
    privilege: str
    inherited_from: str | None = None  # e.g. "CATALOG main"; None for a direct grant

    @property
    def is_direct(self) -> bool:
        return self.inherited_from is None


@dataclass
class Resource:
    ref: ResourceRef
    owner: str | None = None
    comment: str | None = None
    suspended: bool = False
    stopped: bool = False  # apps
    disabled: bool = False  # service principals
    depends_on: list[ResourceRef] = field(default_factory=list)
    grants: list[Grant] = field(default_factory=list)
    kill_policies: list[str] = field(default_factory=list)  # names of active kill-switch policies

    @property
    def is_off(self) -> bool:
        """True when this resource is switched off for every caller."""
        if self.ref.kind in ENFORCED_SUSPEND_KINDS:
            return self.suspended
        if self.ref.kind is ResourceKind.APP:
            return self.stopped
        if self.ref.kind is ResourceKind.SERVICE_PRINCIPAL:
            return self.disabled
        return False

    def principals_with_use(self) -> set[str]:
        priv = USE_PRIVILEGE.get(self.ref.kind)
        return {g.principal for g in self.grants if g.privilege in (priv, "ALL_PRIVILEGES", "ALL PRIVILEGES")}

    def direct_use_grants(self) -> list[Grant]:
        priv = USE_PRIVILEGE.get(self.ref.kind)
        return [g for g in self.grants if g.is_direct and g.privilege == priv and g.principal != self.owner]


@dataclass
class Agent:
    """An agent and everything it needs to run."""

    name: str
    kind: AgentKind
    description: str = ""
    root: ResourceRef | None = None  # registry entry, app, or endpoint that *is* the agent
    principals: list[str] = field(default_factory=list)  # identities the agent acts as
    resources: list[ResourceRef] = field(default_factory=list)  # direct dependencies
    source: str = "manifest"  # "registry" or "manifest"
    owner_team: str = ""

    def all_refs(self) -> list[ResourceRef]:
        refs: list[ResourceRef] = []
        if self.root:
            refs.append(self.root)
        refs.extend(r for r in self.resources if r not in refs)
        return refs


@dataclass(frozen=True)
class KillStep:
    """One switch to throw, with the exact statement an operator could run by hand."""

    resource: ResourceRef
    action: ActionType
    principals: tuple[str, ...] = ()  # REVOKE / DENY_POLICY targets
    privilege: str | None = None  # REVOKE
    statement: str = ""  # SQL or REST equivalent, for review and runbooks
    rationale: str = ""
    enforced: bool = True  # False when the platform records but does not block (agent service suspend)

    @property
    def level(self) -> KillLevel:
        return self.resource.level


@dataclass
class KillPlan:
    agent: str | None
    scope: KillScope | None
    steps: list[KillStep]
    warnings: list[str] = field(default_factory=list)
    blast_radius: dict[str, list[str]] = field(default_factory=dict)  # resource key -> other agents

    @property
    def is_empty(self) -> bool:
        return not self.steps


@dataclass
class StepOutcome:
    step: KillStep
    status: StepStatus
    message: str = ""
    # What the step changed, so restore can put it back exactly (e.g. the grants that were revoked).
    undo: dict = field(default_factory=dict)


@dataclass
class KillRecord:
    """The ledger entry for one executed kill. Restoring it reverses every succeeded step."""

    id: str
    operator: str
    reason: str
    agent: str | None
    scope: KillScope | None
    created_at: datetime
    outcomes: list[StepOutcome]
    warnings: list[str] = field(default_factory=list)
    restored_at: datetime | None = None
    restored_by: str | None = None

    @property
    def status(self) -> str:
        if self.restored_at:
            return "RESTORED"
        statuses = {o.status for o in self.outcomes}
        if StepStatus.RESTORED in statuses:
            return "PARTIALLY_RESTORED"  # some steps restored; others failed to restore or are still held
        if StepStatus.FAILED in statuses and StepStatus.SUCCEEDED in statuses:
            return "PARTIAL"
        if StepStatus.FAILED in statuses:
            return "FAILED"
        return "ACTIVE"

    @property
    def touched(self) -> frozenset[ResourceRef]:
        """Resources this kill switched off or cut, and has not yet put back."""
        return frozenset(o.step.resource for o in self.restorable)

    @property
    def restorable(self) -> list[StepOutcome]:
        return [o for o in self.outcomes if o.status in (StepStatus.SUCCEEDED, StepStatus.RESTORE_FAILED)]


def utcnow() -> datetime:
    return datetime.now(UTC)


class KillSwitchError(Exception):
    """Base for domain errors the API maps to HTTP statuses."""


class NotFound(KillSwitchError):
    pass


class NotAuthorized(KillSwitchError):
    pass


class InvalidRequest(KillSwitchError):
    pass


_APPLICATION_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


def is_application_id(principal: str) -> bool:
    """True for a service principal application id; group and user names are not."""
    return bool(_APPLICATION_ID.match(principal))
