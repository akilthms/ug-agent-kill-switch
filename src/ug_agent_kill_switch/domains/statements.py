"""Render each kill step as the statement an operator would run by hand.

The kill switch executes through REST APIs (so it needs no SQL warehouse), but every step carries
its SQL or REST equivalent. Operators review these in the plan, and runbooks reuse them verbatim
when the app itself is unavailable.
"""

from __future__ import annotations

import hashlib

from ug_agent_kill_switch.domains.models import ActionType, ResourceKind, ResourceRef

SQL_SECURABLE: dict[ResourceKind, str] = {
    ResourceKind.FOUNDATION_MODEL: "MODEL SERVICE",
    ResourceKind.MODEL_PROVIDER_SERVICE: "MODEL PROVIDER SERVICE",
    ResourceKind.MODEL_SERVICE: "MODEL SERVICE",
    ResourceKind.MCP_SERVICE: "MCP SERVICE",
    ResourceKind.AGENT_SERVICE: "AGENT SERVICE",
    ResourceKind.CONNECTION: "CONNECTION",
}

REST_COLLECTION: dict[ResourceKind, str] = {
    ResourceKind.FOUNDATION_MODEL: "model-services",
    ResourceKind.MODEL_PROVIDER_SERVICE: "model-provider-services",
    ResourceKind.MODEL_SERVICE: "model-services",
    ResourceKind.MCP_SERVICE: "mcp-services",
    ResourceKind.AGENT_SERVICE: "agent-services",
}

POLICY_SECURABLE_TYPE: dict[ResourceKind, str] = {
    ResourceKind.FOUNDATION_MODEL: "MODEL_SERVICE",
    ResourceKind.MODEL_PROVIDER_SERVICE: "MODEL_PROVIDER_SERVICE",
    ResourceKind.MODEL_SERVICE: "MODEL_SERVICE",
    ResourceKind.MCP_SERVICE: "MCP_SERVICE",
}


def quote_principal(principal: str) -> str:
    return "`" + principal.replace("`", "``") + "`"


def quote_name(name: str) -> str:
    """Quote each part of a dotted UC name that is not a plain identifier (e.g. ``gpt-oss-120b``)."""
    parts = []
    for part in name.split("."):
        plain = part.replace("_", "").isalnum() and not part[:1].isdigit()
        parts.append(part if plain else quote_principal(part))
    return ".".join(parts)


def policy_name(ref: ResourceRef, principals: tuple[str, ...] = ()) -> str:
    """Deterministic per resource and principal set: restore can find the policy, a repeated kill is
    idempotent, and two kills that block different principals on one service get separate policies."""
    leaf = ref.name.split(".")[-1]
    safe = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in leaf)
    if not principals:
        return f"kill_switch_{safe}"[:120]
    digest = hashlib.sha256(",".join(sorted(principals)).encode()).hexdigest()[:8]
    return f"kill_switch_{safe[:100]}_{digest}"


def render(ref: ResourceRef, action: ActionType, principals: tuple[str, ...], privilege: str | None,
           deny_function: str) -> str:
    kind = ref.kind
    if action is ActionType.REVOKE:
        if kind in SQL_SECURABLE:
            who = ", ".join(quote_principal(p) for p in principals)
            return f"REVOKE {privilege} ON {SQL_SECURABLE[kind]} {quote_name(ref.name)} FROM {who};"
        if kind is ResourceKind.APP:
            return f"PATCH /api/2.0/permissions/apps/{ref.name}  # remove {privilege} for {', '.join(principals)}"
        if kind is ResourceKind.SERVING_ENDPOINT:
            return (f"PUT /api/2.0/permissions/serving-endpoints/<id of {ref.name}>  "
                    f"# drop {privilege} for {', '.join(principals)}")
    if action is ActionType.SUSPEND:
        return (f"PATCH /api/2.1/unity-catalog/{REST_COLLECTION[kind]}/{ref.name}?update_mask=suspended "
                '{"suspended": true}')
    if action is ActionType.DENY_POLICY:
        who = ", ".join(principals)
        return (f"POST /api/2.1/unity-catalog/policies  # {policy_name(ref, principals)}: ENFORCE {deny_function} "
                f"on {POLICY_SECURABLE_TYPE[kind]} {ref.name} for [{who}]")
    if action is ActionType.STOP_APP:
        return f"POST /api/2.0/apps/{ref.name}/stop"
    if action is ActionType.DISABLE_PRINCIPAL:
        return (f"PATCH /api/2.0/preview/scim/v2/ServicePrincipals/<id of {ref.name}> "
                '{"Operations":[{"op":"replace","path":"active","value":false}]}')
    raise ValueError(f"No statement for {action.value} on {kind.value}")


def deny_function_sql(function_name: str) -> str:
    """The one-time setup statement for the deny-all policy function."""
    return (
        f"CREATE OR REPLACE FUNCTION {function_name}(event VARIANT)\n"
        "RETURNS VARIANT\n"
        "LANGUAGE SQL\n"
        "COMMENT 'Agent kill switch: denies every request it is attached to.'\n"
        "RETURN to_variant_object(named_struct(\n"
        "  'result', 'DENY',\n"
        "  'reason', 'Blocked by the agent kill switch. Contact the AI platform team.'));"
    )
