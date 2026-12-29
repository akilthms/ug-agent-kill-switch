# Kill switch runbook

For the on-call responder. Every command has a GUI equivalent in the app.

## 1. Decide the scope

| Situation | Scope |
| --- | --- |
| One agent misbehaving, its dependencies are fine (prompt injection, runaway loop, leaked agent token) | `PRINCIPAL` |
| One agent must stop completely | `AGENT` (default) |
| A shared dependency is compromised (provider key leak, poisoned MCP server) | `GLOBAL`, or a single-resource kill at that level |

## 2. Dry run, then kill

```bash
uv run ks plan store_ops_agent --scope AGENT
```

```bash
uv run ks kill store_ops_agent --scope AGENT --reason "INC-4821 prompt injection"
```

GUI: **Agents** in the side navigation. Filter the table by state, kind, team or dependency
level (press `/` to search) and open the agent's row. The drawer opens on the **Kill switch**
section: pick **Cut identity**, **Kill agent** or **Kill everywhere** (each shows its switch count),
read the plan and the warnings, give a reason, and type the agent name.
The result panel counts down the roughly two minutes Unity Gateway needs to enforce the change,
and its **Restore** button undoes the kill in place.

At `AGENT` scope a service principal that another agent also runs as stays enabled (the plan says
so); use `PRINCIPAL` scope to disable it too.

## 3. Act at exactly one level

```bash
uv run ks kill-resource MODEL_PROVIDER_SERVICE:main.ai.openai_prod --action SUSPEND --reason "key leak"
```

```bash
uv run ks kill-resource MODEL_SERVICE:main.ai.chat --action DENY_POLICY --principal <sp-application-id> --reason "..."
```

```bash
uv run ks kill-resource CONNECTION:main.ai.github_conn --action REVOKE --reason "token rotation"
```

GUI: **Resources**, filter by level (L1 to L6), open the resource's row, pick the switch, and
choose the principals for a revoke or deny policy.

## 4. Confirm it took effect

Wait up to two minutes, then call the service. A suspended model service answers
`400 The model service is administratively suspended.`; a denied caller gets a `200` whose
`databricks_service_policy.reason` is the kill switch message. `uv run ks agents` shows `KILLED`.

## 5. Things the switch cannot stop

Requests already in flight finish. Traffic that bypasses Unity Gateway (direct calls to a provider,
MCP server, or agent endpoint with its own credentials) needs the provider credential rotated.

## 6. Restore

```bash
uv run ks ledger
```

```bash
uv run ks restore <record-id>
```

Restore reverses every switch the kill threw, newest first: re-grants, resumes, drops the deny
policy, starts the app, re-enables the principal. A step that fails to restore stays retryable.

Kills can overlap, for example two agents that share a model service. Restore never undoes a
switch that another kill still in force depends on: that step is kept in place, the record stays open
(shown as **In force** or **Partly restored**), and you restore it again once the other kill is
restored.

## If the app itself is down

Every plan step carries its SQL or REST statement (`ks plan ... --json`). Run them by hand, for
example:

```sql
REVOKE EXECUTE ON MODEL SERVICE main.ai.chat FROM `<principal>`;
```

```bash
databricks api patch "/api/2.1/unity-catalog/model-services/main.ai.chat?update_mask=suspended" --json '{"suspended": true}'
```
