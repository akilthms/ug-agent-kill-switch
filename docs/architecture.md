# Agent kill switch on Databricks: reference architecture

An agent on Databricks is not one thing you can unplug. It is a graph: an identity, an app or
endpoint that fronts it, an entry in the Unity Gateway agent registry, the MCP tools and Unity
Catalog connections it calls, the model services it sends prompts to, and the foundation models or
external providers behind those. A kill switch has to be able to cut that graph at any level,
for one agent without breaking the others, and put it all back afterwards.

This project does that with the platform's own controls. It adds no proxy in the request path.

## The six levels

| Level | What it is | Switches | Effect |
| --- | --- | --- | --- |
| L1 Foundation model | `system.ai.*` model, or an external model provider service (BYOK) | Suspend, `REVOKE EXECUTE`, deny policy | Suspending a provider fails every model service routed through it, fallbacks included |
| L2 Model service | The governed endpoint agents and coding agents call | Suspend, `REVOKE EXECUTE ON MODEL SERVICE`, deny policy | HTTP 400 `administratively suspended`, or a policy block |
| L3 Tools and connections | MCP services, and the UC connections behind MCP and agent services | Suspend MCP, `REVOKE EXECUTE ON MCP SERVICE`, `REVOKE USE CONNECTION ON CONNECTION`, deny policy | `tools/list` and `tools/call` rejected; no direct connection use |
| L4 Agent registry | Unity Gateway agent service | Suspend (recorded only, Beta), `REVOKE EXECUTE ON AGENT SERVICE` | Registry shows Suspended; callers lose access |
| L5 Application | Databricks App or Model Serving endpoint | Stop app, revoke `CAN_USE` / `CAN_QUERY` | App serves nothing |
| L6 Identity | The agent's service principal | Disable (SCIM `active=false`) | Every token the agent holds stops working |

Coding agents (Claude Code, Codex, Cursor) sit across L2 and L3: they reach models through a model
service and tools through MCP services, as a developer group or a service principal. The switch
treats a coding agent as an agent with those resources and principals.

## Three mechanisms, and when each is right

**Suspend** is Unity Gateway's native kill (`PATCH .../<service>?update_mask=suspended`). It blocks
new requests for every caller, keeps grants and configuration, and is fully reversible. Use it
when the resource itself is the problem. It applies to model, model provider, and MCP services;
agent service suspension is only recorded today.

**Revoke** is a Unity Catalog `REVOKE`. It removes a direct grant. It cannot remove access a
principal inherits from a catalog or schema grant, or holds through a group.

**Deny policy** closes that gap. The switch attaches a Unity Gateway service policy, in ENFORCE
mode at rank 1, that calls one SQL function returning `DENY`, scoped to the agent's principals.
It blocks them whatever their grants, and every other caller of the same service keeps working.
This is what makes a surgical kill possible on a shared model service.

All three were verified on a live workspace (28 Dec 2026, with Unity Gateway service policies enabled): a suspended model
service returned `400 The model service is administratively suspended.`; a deny policy returned a
`200` with `finish_reason: content_filter` and `databricks_service_policy.reason` set to the kill
switch message; revokes and restores round-tripped through the permissions API.

## Kill scopes

A kill of one agent is planned at one of three scopes.

**Principal.** Cut only the agent's identities everywhere in its graph: revoke their direct grants
and attach deny policies. No resource is suspended. Use when the agent's credentials or behaviour
are the problem and everything it uses is fine.

**Agent (default).** Switch off what only this agent uses (suspend, stop, disable) and cut the
agent's identities from what it shares. Foundation models and providers are never suspended at
this scope, because they serve the whole metastore, not just the agents the switch knows about.

**Global.** Switch off every resource in the graph for every caller. Use when a shared dependency
is itself compromised, such as a provider key leak or a poisoned MCP server. The plan lists every
other agent that will break.

Every plan is a dry run first. It lists each switch, broadest level first, with the exact SQL or
REST statement, the blast radius on other agents, and warnings the operator must read.

## Components

```
                      ┌────────────────────────── Databricks App ──────────────────────────┐
 operator ──browser──▶│  React UI (ui/)  ──▶  FastAPI (api/)  ──▶  services/  ──▶ ports/   │
 runbook  ──ks CLI──▶ │                       domains/ planner: graph, scope, blast radius │
                      │                       adapters/databricks.py ── REST ─┐            │
                      └───────────────────────────────────────────────────────┼────────────┘
                                                                              ▼
   Unity Gateway: agent-services · model-services · model-provider-services · mcp-services · policies
   Unity Catalog: permissions · effective-permissions · connections · functions · Delta ledger table
   Workspace:     apps (stop/start, ACL) · serving-endpoints (ACL) · SCIM service principals
```

* **Agent catalog.** Registered agents come from the Unity Gateway agent registry in the governed
  schemas. `assets/agents.yaml` adds what the registry cannot hold: each agent's principals, the
  model and MCP services it calls, and agents that are not agent services (coding agents, apps).
  Dependencies are then discovered: model service to provider or foundation model, MCP and agent
  service to connection, app to serving endpoint and service principal.
* **Planner** (`src/ug_agent_kill_switch/domains/planner.py`). Pure rules: graph closure, which
  resources are shared, which switch fits each kind and scope, the statements, the warnings.
* **Executor** (`services/kill_switch.py`). Throws each switch, records each outcome, and keeps
  going past a failed step, because a half-done kill is worse than a complete one with one error.
* **Ledger.** A Delta table (`kill_switch_ledger`) holds who killed what, why, and exactly what
  changed, so **restore** can reverse it step by step. Suspend and resume are also logged by the
  platform in `system.access.audit` (`suspendModelService`, `resumeMcpService`, and so on).

## Identity and permissions

Unity Catalog REST APIs cannot run on a user's token inside Databricks Apps (`unity-catalog` is not
an allowed `user_api_scope`), so the app acts as its own service principal. Operators are gated
twice: `CAN_USE` on the app, and the optional `KS_OPERATORS` allow-list. Every action records the
operator's email from the Apps proxy header, which is trusted only inside Databricks Apps (outside
it, the configured local operator is recorded). The CLI records the authenticated workspace user.
The API serves the UI from the same origin and enables no CORS.

The app identity needs:

| Grant | Why |
| --- | --- |
| `MANAGE` (plus `USE CATALOG`, `USE SCHEMA`) on each governed schema | suspend, revoke, attach policies on services and connections in it |
| `EXECUTE` on the deny function | attach the deny policy |
| `USE SCHEMA`, `CREATE TABLE` on the ledger schema; `CAN_USE` on the warehouse | the ledger |
| `CAN_MANAGE` on apps it may stop | L5 |
| Workspace admin, or Service Principal Manager on each agent SP | L6 |
| `MANAGE` on `system.ai`, or metastore admin | only to suspend or revoke a Databricks-hosted foundation model |

`uv run ks ops setup` creates the deny function and grants the UC privileges.

## Limits

* Changes apply in up to about two minutes (MCP suspension in about 30 seconds). Requests already
  running finish.
* Agent service suspension is recorded, not enforced (Beta). The switch also revokes the agent
  service and cuts its dependencies, which is what actually stops it.
* Model services call their destinations with the **owner's** privileges. Revoking one caller on a
  provider does nothing to calls that go through a model service; cut the caller at the model
  service. Revoking the model service owner's `EXECUTE` on a provider breaks that model service for
  everyone.
* Suspension only affects traffic through Unity Gateway. A client that calls a provider, MCP
  server, or agent endpoint directly is not affected: revoke the UC connection and rotate the
  provider credential.
* Service policies are a Beta preview that a workspace admin enables.
* A deny policy names principals. If the agent's identity is unknown, use Agent or Global scope.

## Alternatives considered

* **A proxy in front of every agent.** Rejected: it adds a hop and a new failure point to every
  request, and coding agents and external clients route around it. Unity Gateway already is that
  control plane.
* **Revoke only.** Rejected as the sole mechanism: inherited and group grants survive it. Kept as
  the granular L1 to L4 switch.
* **Delete resources.** Rejected: not reversible, loses configuration and grants. Every switch here
  has an exact inverse.
* **Rate limit to zero.** Workable on model services, but suspension does the same job natively,
  is visible in the UI, and is audited as a suspension.
