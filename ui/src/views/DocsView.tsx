import { useState } from "react";
import type { Overview } from "../api";
import { Code, Lvl } from "../components/common";

const LEVELS = [
  { l: 1, name: "Foundation model", what: "system.ai model or external provider (BYOK)", how: "Suspend the provider so every routed model service fails; REVOKE EXECUTE." },
  { l: 2, name: "Model service", what: "Governed endpoint that agents and coding agents call", how: "Suspend; REVOKE EXECUTE ON MODEL SERVICE; deny-all service policy." },
  { l: 3, name: "Tools and connections", what: "MCP services and UC connections", how: "Suspend the MCP service; REVOKE USE CONNECTION ON CONNECTION." },
  { l: 4, name: "Agent registry", what: "Unity Gateway agent service", how: "Suspend (recorded only, Beta) and REVOKE EXECUTE ON AGENT SERVICE." },
  { l: 5, name: "Application", what: "Databricks App or serving endpoint", how: "Stop the app; revoke CAN_USE or CAN_QUERY." },
  { l: 6, name: "Identity", what: "Service principal the agent runs as", how: "Disable the principal (SCIM active=false). Every token it holds stops working." },
];

type Sample = { what: string; kill: string; restore: string };

/** Statements the planner renders, shown with sample names. SP principals are application ids. */
const SAMPLES: Record<number, { title: string; items: Sample[] }> = {
  1: { title: "Foundation model", items: [
    { what: "Revoke one caller from a Databricks-hosted foundation model",
      kill: "REVOKE EXECUTE ON MODEL SERVICE system.ai.`databricks-claude-sonnet-4-5` FROM `coding-agent-users`;",
      restore: "GRANT EXECUTE ON MODEL SERVICE system.ai.`databricks-claude-sonnet-4-5` TO `coding-agent-users`;" },
    { what: "Suspend an external provider (BYOK): every model service routed through it fails",
      kill: 'PATCH /api/2.1/unity-catalog/model-provider-services/main.ai.openai_prod?update_mask=suspended\n{"suspended": true}',
      restore: 'PATCH /api/2.1/unity-catalog/model-provider-services/main.ai.openai_prod?update_mask=suspended\n{"suspended": false}' },
  ] },
  2: { title: "Model service", items: [
    { what: "Revoke an agent identity from a model service",
      kill: "REVOKE EXECUTE ON MODEL SERVICE main.ai.store_assistant_model FROM `<sp-application-id>`;",
      restore: "GRANT EXECUTE ON MODEL SERVICE main.ai.store_assistant_model TO `<sp-application-id>`;" },
    { what: "Suspend the model service for every caller",
      kill: 'PATCH /api/2.1/unity-catalog/model-services/main.ai.store_assistant_model?update_mask=suspended\n{"suspended": true}',
      restore: 'PATCH /api/2.1/unity-catalog/model-services/main.ai.store_assistant_model?update_mask=suspended\n{"suspended": false}' },
  ] },
  3: { title: "Tools and connections", items: [
    { what: "Revoke an agent from an MCP service",
      kill: "REVOKE EXECUTE ON MCP SERVICE main.ai.ticketing_mcp FROM `<sp-application-id>`;",
      restore: "GRANT EXECUTE ON MCP SERVICE main.ai.ticketing_mcp TO `<sp-application-id>`;" },
    { what: "Revoke the UC connection behind a tool, so the credential cannot be used",
      kill: "REVOKE USE CONNECTION ON CONNECTION main.ai.ticketing_mcp_conn FROM `<sp-application-id>`;",
      restore: "GRANT USE CONNECTION ON CONNECTION main.ai.ticketing_mcp_conn TO `<sp-application-id>`;" },
    { what: "Suspend the MCP service for every caller",
      kill: 'PATCH /api/2.1/unity-catalog/mcp-services/main.ai.ticketing_mcp?update_mask=suspended\n{"suspended": true}',
      restore: 'PATCH /api/2.1/unity-catalog/mcp-services/main.ai.ticketing_mcp?update_mask=suspended\n{"suspended": false}' },
  ] },
  4: { title: "Agent registry", items: [
    { what: "Revoke callers from a registered agent service",
      kill: "REVOKE EXECUTE ON AGENT SERVICE main.ai.store_ops_agent FROM `store-managers`;",
      restore: "GRANT EXECUTE ON AGENT SERVICE main.ai.store_ops_agent TO `store-managers`;" },
    { what: "Suspend the agent service (recorded only while in Beta)",
      kill: 'PATCH /api/2.1/unity-catalog/agent-services/main.ai.store_ops_agent?update_mask=suspended\n{"suspended": true}',
      restore: 'PATCH /api/2.1/unity-catalog/agent-services/main.ai.store_ops_agent?update_mask=suspended\n{"suspended": false}' },
  ] },
  5: { title: "Application", items: [
    { what: "Stop the Databricks App that fronts the agent",
      kill: "POST /api/2.0/apps/store-copilot/stop", restore: "POST /api/2.0/apps/store-copilot/start" },
    { what: "Remove a group's access to the app",
      kill: 'PATCH /api/2.0/permissions/apps/store-copilot\n# rewrite the ACL without CAN_USE for store-associates',
      restore: 'PATCH /api/2.0/permissions/apps/store-copilot\n{"access_control_list": [{"group_name": "store-associates", "permission_level": "CAN_USE"}]}' },
  ] },
  6: { title: "Identity", items: [
    { what: "Disable the service principal the agent runs as; every token it holds stops working",
      kill: 'PATCH /api/2.0/preview/scim/v2/ServicePrincipals/<sp-id>\n{"Operations": [{"op": "replace", "path": "active", "value": false}]}',
      restore: 'PATCH /api/2.0/preview/scim/v2/ServicePrincipals/<sp-id>\n{"Operations": [{"op": "replace", "path": "active", "value": true}]}' },
  ] },
};

function policySamples(fn: string): Sample[] {
  return [
    { what: "One-time setup: the deny-all function every kill switch policy calls",
      kill: `CREATE OR REPLACE FUNCTION ${fn}(event VARIANT)\nRETURNS VARIANT\nLANGUAGE SQL\nRETURN to_variant_object(named_struct(\n  'result', 'DENY',\n  'reason', 'Blocked by the agent kill switch. Contact the AI platform team.'));`,
      restore: `-- Keep the function; restore only removes the policy.` },
    { what: "Block one caller on a shared model service, whatever its catalog, schema or group grants. The name ends in a short hash of the blocked principals, so overlapping kills get separate policies",
      kill: `POST /api/2.1/unity-catalog/policies\n{\n  "name": "kill_switch_store_assistant_model_<hash>",\n  "policy_type": "POLICY_TYPE_SERVICE",\n  "on_securable_type": "MODEL_SERVICE",\n  "on_securable_fullname": "main.ai.store_assistant_model",\n  "for_securable_type": "MODEL_SERVICE",\n  "to_principals": ["<sp-application-id>"],\n  "service": {\n    "custom": {"sql_function": {"function_name": "functions/${fn}"}},\n    "phases": ["PRE_CALL", "POST_CALL"],\n    "mode": "ENFORCE",\n    "rank": 1\n  }\n}`,
      restore: "DELETE /api/2.1/unity-catalog/policies/MODEL_SERVICE/main.ai.store_assistant_model/kill_switch_store_assistant_model_<hash>" },
  ];
}

function Statements({ fn }: { fn: string }) {
  const [pick, setPick] = useState<number | "POLICY">(2);
  const [mode, setMode] = useState<"kill" | "restore">("kill");
  const items = pick === "POLICY" ? policySamples(fn) : SAMPLES[pick].items;
  return (
    <section aria-labelledby="d-sql">
      <h2 id="d-sql">Sample statements</h2>
      <p style={{ marginBottom: 14 }}>The exact statements the kill switch runs at each level, with sample names. Every kill
        plan shows these for the real resources before anything runs, and the ledger keeps the undo for each one.</p>
      <div className="toolbar" style={{ paddingTop: 0 }}>
        <div className="seg" role="group" aria-label="Level">
          {[1, 2, 3, 4, 5, 6].map((l) => (
            <button key={l} aria-pressed={pick === l} onClick={() => setPick(l)} title={SAMPLES[l].title}><Lvl level={l} /></button>
          ))}
          <button aria-pressed={pick === "POLICY"} onClick={() => setPick("POLICY")}>Deny policy</button>
        </div>
        <div className="seg" role="group" aria-label="Kill or restore">
          <button aria-pressed={mode === "kill"} onClick={() => setMode("kill")}>Kill</button>
          <button aria-pressed={mode === "restore"} onClick={() => setMode("restore")}>Restore</button>
        </div>
        <span className="grow" />
        <span className="faint" style={{ fontSize: "var(--fs-sm)" }}>{pick === "POLICY" ? "Service policy" : `L${pick} ${SAMPLES[pick].title}`}</span>
      </div>
      <div style={{ display: "grid", gap: 14 }}>
        {items.map((it) => (
          <div key={it.what} style={{ display: "grid", gap: 6 }}>
            <span style={{ fontWeight: 600, fontSize: "var(--fs-sm)" }}>{it.what}</span>
            <Code text={mode === "kill" ? it.kill : it.restore} />
          </div>
        ))}
      </div>
      <p className="faint" style={{ fontSize: "var(--fs-xs)", marginTop: 10 }}>
        SQL runs on a SQL warehouse or in a notebook; the REST calls go to the workspace with an admin or owner token.
        Service principals are named by application id in SQL.
      </p>
    </section>
  );
}

export function DocsView({ overview }: { overview: Overview | null }) {
  return (
    <div className="docs">
      <section>
        <p className="lede">Every agent is a graph of Unity Catalog securables and workspace objects. The kill switch throws
          the right switch at each level, records exactly what it changed, and can put every change back.</p>
      </section>

      <section aria-labelledby="d-levels">
        <h2 id="d-levels">Six levels, granular to broad</h2>
        <div className="ladder">
          {LEVELS.map((x) => (
            <div key={x.l}>
              <Lvl level={x.l} />
              <div><strong>{x.name}</strong><div className="what">{x.what}</div></div>
              <span className="muted" style={{ fontSize: "var(--fs-sm)" }}>{x.how}</span>
            </div>
          ))}
        </div>
      </section>

      <section aria-labelledby="d-mech">
        <h2 id="d-mech">Three mechanisms</h2>
        <div className="mech">
          <div><span className="tag act SUSPEND">Suspend</span>
            <p>Native Unity Gateway kill. Blocks new requests within about two minutes and keeps grants and config. Suspending a model provider fails every model service routed through it.</p></div>
          <div><span className="tag act REVOKE">Revoke</span>
            <p>Removes a direct grant. It cannot remove access inherited from a catalog or schema grant, or held through a group.</p></div>
          <div><span className="tag act DENY_POLICY">Deny policy</span>
            <p>An ENFORCE service policy at rank 1 calling <span className="mono">{overview?.deny_function ?? "kill_switch_deny_all"}</span> for chosen principals. It blocks them whatever their grants, so a shared service keeps working for everyone else.</p></div>
        </div>
      </section>

      <Statements fn={overview?.deny_function ?? "main.ai.kill_switch_deny_all"} />

      <section aria-labelledby="d-scope">
        <h2 id="d-scope">Three scopes</h2>
        <div className="ladder">
          <div><span /><strong>Principal</strong><span className="muted">Revoke the agent identity's direct grants and attach deny policies for it on every dependency. Nothing shared changes.</span></div>
          <div><span /><strong>Agent</strong><span className="muted">Switch off resources only this agent uses; cut its identity from shared ones. Foundation models and providers are never suspended at this scope.</span></div>
          <div><span /><strong>Global</strong><span className="muted">Switch off every resource in the graph for every caller.</span></div>
        </div>
      </section>

      <section aria-labelledby="d-limits">
        <h2 id="d-limits">Known limits</h2>
        <ul className="limits">
          <li>Requests already running finish. Changes take up to about two minutes to apply.</li>
          <li>Agent service suspension is recorded, not enforced (Beta). The switch also revokes the agent service and cuts its dependencies.</li>
          <li>Model services call destinations with the owner's privileges, so cut a single caller at the model service, not the provider.</li>
          <li>Clients that call a provider, MCP server, or agent directly (outside Unity Gateway) are not affected; revoke the UC connection and rotate the provider key.</li>
          <li>Disabling an identity needs the kill switch's own service principal to be a workspace admin.</li>
        </ul>
      </section>

      {overview && (
        <section aria-labelledby="d-env">
          <h2 id="d-env">This deployment</h2>
          <dl className="kv">
            <dt>Backend</dt><dd className="mono">{overview.backend}</dd>
            {overview.host && <><dt>Workspace</dt><dd className="mono">{overview.host}</dd></>}
            <dt>Governed schemas</dt><dd className="mono">{overview.scopes.join(", ")}</dd>
            <dt>Deny function</dt><dd className="mono">{overview.deny_function}</dd>
          </dl>
        </section>
      )}
    </div>
  );
}
