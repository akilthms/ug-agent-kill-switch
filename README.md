# UG Agent Kill Switch

Contain a misbehaving or compromised AI agent on Databricks in one action, at exactly the level the
incident needs, without deleting anything, and put it back exactly as it was.

The kill switch is a Databricks App (React + FastAPI) and a CLI over the same services. It adds no
proxy to the request path: it acts through Unity Gateway and Unity Catalog's own controls
(`REVOKE`, service suspension, deny-all service policies, app stop, and service principal disable).
It works for any workspace and any agent that reaches models and tools through Unity Gateway,
including coding agents such as Claude Code, Codex and Cursor.

![The agent drawer: the kill switch with three scopes above the agent's dependency graph](docs/images/kill-switch.png)

* [Technical writeup](docs/ug-agent-kill-switch-writeup.html): one self-contained page with an
  interactive dependency graph and every statement (download it and open it in a browser)
* [Demo video](docs/demo/ug-agent-kill-switch-demo.mp4): a two-minute narrated walkthrough
* [Reference architecture](docs/architecture.md) and [incident runbook](docs/runbook.md)

## How it works

An agent is a graph, not one thing you can unplug: an identity, an entry in the Unity Gateway agent
registry, the MCP tools and UC connections it calls, the model services it sends prompts to, and the
foundation models or providers behind them. The switch can cut that graph at six levels, most
granular first:

| Level | Resource | Switches |
| --- | --- | --- |
| L1 Foundation model | `system.ai` model or external model provider | Suspend, `REVOKE EXECUTE`, deny policy |
| L2 Model service | Governed model endpoint | Suspend, `REVOKE EXECUTE`, deny policy |
| L3 Tools and connections | MCP services and UC connections | Suspend, `REVOKE EXECUTE`, `REVOKE USE CONNECTION` |
| L4 Agent registry | Unity Gateway agent service | `REVOKE EXECUTE` (suspension is recorded only, Beta) |
| L5 Application | Databricks App or serving endpoint | Stop app, revoke `CAN_USE` / `CAN_QUERY` |
| L6 Identity | The agent's service principal | Disable (SCIM `active=false`) |

A kill of one agent runs at one of three scopes: `PRINCIPAL` cuts only the agent's identities,
`AGENT` switches off what the agent alone uses and cuts it from what it shares, and `GLOBAL` switches
off its whole graph for every caller. Every kill is planned as a dry run first, recorded in a ledger,
and reversible step by step.

## Quickstart

### 1. Try it offline (no workspace needed)

The `memory` backend runs the whole app on a built-in demo estate of four agents, with real kill and
restore flows against in-memory fakes. You need [uv](https://docs.astral.sh/uv/) and Node 20 or later.

```bash
git clone https://github.com/akilthms/ug-agent-kill-switch.git && cd ug-agent-kill-switch
```

```bash
uv sync --dev && (cd ui && npm ci && npm run build)
```

```bash
KS_BACKEND=memory uv run uvicorn ug_agent_kill_switch.api.main:app --app-dir src --port 8000
```

Open http://localhost:8000, open an agent, and press **Kill agent**. The CLI uses the same estate:

```bash
KS_BACKEND=memory uv run ks plan claude_code --scope AGENT
```

### 2. Run it on your workspace

Prerequisites:

* Unity Gateway enabled, with the agents' model services, MCP services, agent services and UC
  connections in one or more `catalog.schema` locations.
* Unity Gateway service policies (Beta) enabled by a workspace admin. Without them the switch still
  suspends and revokes, but cannot block one caller on a shared service.
* A SQL warehouse, and a [Databricks CLI profile](https://docs.databricks.com/dev-tools/cli/profiles.html)
  for someone who can grant `MANAGE` on the governed schemas.

Steps:

1. Copy `.env.example` to `.env` and set `KS_PROFILE`, `KS_SCOPES` (the governed `catalog.schema`
   list), `KS_WAREHOUSE_ID` and, before production use, `KS_OPERATORS` (see Security below).
2. Copy `assets/agents.yaml` to `assets/agents.local.yaml` and describe your agents: their service
   principal application ids, the resources they call, and any coding agents or apps the registry
   does not hold. Registered agent services are discovered automatically.
3. Dry-run a plan. Nothing changes; the plan lists every statement and the other agents it affects:

```bash
uv run ks plan <agent-name> --scope AGENT
```

4. Deploy the app, grant its identity once, then smoke-test every route:

```bash
uv run ks ops deploy --skip-smoke
```

```bash
uv run ks ops setup
```

```bash
uv run ks ops smoke
```

`ks ops setup` creates the deny-all policy function and gives the app's service principal `MANAGE`
on the governed schemas. Level 6 (disabling an agent's service principal) also needs a workspace
admin to make the app's service principal a workspace admin or Service Principal Manager.

The bundle also deploys `ks-demo-store-copilot`, a small stand-in app that makes the application
level easy to demonstrate. To skip it, delete `resources/demo_app.yml` before deploying.

## Security

* The app acts as its own service principal, because Unity Catalog REST APIs cannot run on a user's
  token inside Databricks Apps. Give it only the grants listed in
  [docs/architecture.md](docs/architecture.md#identity-and-permissions).
* Anyone with `CAN_USE` on the app can kill and restore unless you set an operator allow-list. Set
  `KS_OPERATORS` (comma-separated emails) in `.env` for the CLI and in
  `resources/kill_switch_app.yml` for the app.
* Every kill and restore is recorded with the operator's email, the reason and every statement run,
  in a Delta table in the first governed schema.

## Development

```bash
uv run pytest
```

```bash
uv run ruff check src tests
```

```
assets/agents.yaml          agent manifest (sample): principals, dependencies, coding agents, apps
src/ug_agent_kill_switch/
  domains/                  entities and the planner (scopes, blast radius, statements)
  ports/ports.py            one Protocol per capability
  adapters/databricks.py    Unity Gateway, Unity Catalog, Apps and SCIM REST adapters
  adapters/fakes.py         in-memory adapters and the demo estate
  adapters/ledger.py        Delta-table and JSON-file kill ledgers
  services/kill_switch.py   catalog, plan, execute, restore and ledger services
  api/                      FastAPI routes, schemas, error mapping
  cli/                      the `ks` CLI, and `ks ops` setup, deploy and smoke
ui/                         React + Vite presentation layer
resources/                  bundle resources: the kill switch app and the demo app
demo_app/                   stand-in agent front end for the application level
```

## Status and support

This is a reference implementation, provided as is, without warranty or official Databricks
support. The Unity Gateway APIs it uses are in preview and may change. Always run `ks plan` against
your workspace before relying on a kill, and test restore in a non-production workspace first.
Questions and issues: contact your Databricks account team.
