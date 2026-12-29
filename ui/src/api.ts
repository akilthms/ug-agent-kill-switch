// Typed client for the FastAPI backend. Presentation only: every decision is made server-side.

export type Scope = "PRINCIPAL" | "AGENT" | "GLOBAL";
export type Action = "REVOKE" | "SUSPEND" | "DENY_POLICY" | "STOP_APP" | "DISABLE_PRINCIPAL";

export interface Grant { principal: string; privilege: string; from?: string }

export interface Resource {
  key: string; kind: string; name: string; level: number; level_label: string;
  owner: string | null; comment: string | null; state: "ON" | "OFF" | "RESTRICTED";
  suspended: boolean; depends_on: string[]; direct_grants: Grant[]; inherited_grants: Grant[];
  kill_policies: string[]; actions: Action[];
}

export interface Agent {
  name: string; kind: string; description: string; owner_team: string; source: string;
  root: string | null; principals: string[]; state: "LIVE" | "KILLED" | "DEGRADED";
  off: string[]; active_kill_ids: string[]; resources: Resource[];
}

export interface Step {
  resource: string; kind: string; name: string; level: number; level_label: string; action: Action;
  principals: string[]; privilege: string | null; statement: string; rationale: string; enforced: boolean;
}

export interface Plan {
  agent: string | null; scope: Scope | null; steps: Step[]; warnings: string[];
  blast_radius: Record<string, string[]>;
}

export interface Outcome extends Omit<Step, "kind" | "name" | "level" | "level_label"> {
  status: string; message: string;
}

export interface KillRecord {
  id: string; operator: string; reason: string; agent: string | null; scope: Scope | null;
  created_at: string; restored_at: string | null; restored_by: string | null; status: string;
  warnings: string[]; outcomes: Outcome[];
}

export interface Overview {
  backend: string; host: string | null; scopes: string[]; operator: string; deny_function: string;
  levels: { level: number; label: string }[]; agent_counts: Record<string, number>; agents: number;
  principal_names: Record<string, string | null>;
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  // Read text first: a proxy error page is not JSON, and its text is the useful message.
  const text = await res.text();
  let data: unknown = null;
  try { data = text ? JSON.parse(text) : null; } catch { /* not JSON */ }
  if (!res.ok) {
    const msg = (data as { message?: string } | null)?.message ?? (text.slice(0, 300) || res.statusText);
    throw new Error(`${res.status}: ${msg}`);
  }
  return data as T;
}

export const api = {
  overview: () => call<Overview>("GET", "/api/overview"),
  agents: () => call<Agent[]>("GET", "/api/agents"),
  resources: () => call<Resource[]>("GET", "/api/resources"),
  ledger: () => call<KillRecord[]>("GET", "/api/ledger"),
  planAgent: (name: string, scope: Scope) => call<Plan>("POST", `/api/agents/${encodeURIComponent(name)}/plan`, { scope }),
  killAgent: (name: string, scope: Scope, reason: string, confirm: string) =>
    call<KillRecord>("POST", `/api/agents/${encodeURIComponent(name)}/kill`, { scope, reason, confirm }),
  planResource: (resource: string, action: Action, principals: string[]) =>
    call<Plan>("POST", "/api/resources/plan", { resource, action, principals }),
  killResource: (resource: string, action: Action, principals: string[], reason: string) =>
    call<KillRecord>("POST", "/api/resources/kill", { resource, action, principals, reason }),
  restore: (id: string) => call<KillRecord>("POST", `/api/ledger/${id}/restore`),
};
