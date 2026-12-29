// Presentation helpers only: labels and display names. No decisions are made here.
import type { Action } from "../api";

export const ACTION_LABEL: Record<Action, string> = {
  REVOKE: "Revoke",
  SUSPEND: "Suspend",
  DENY_POLICY: "Deny policy",
  STOP_APP: "Stop app",
  DISABLE_PRINCIPAL: "Disable identity",
};

export const ACTION_VERB: Record<Action, string> = {
  REVOKE: "Revoke access to",
  SUSPEND: "Suspend",
  DENY_POLICY: "Block callers of",
  STOP_APP: "Stop",
  DISABLE_PRINCIPAL: "Disable",
};

export const ACTION_HELP: Record<Action, string> = {
  REVOKE: "Remove the use privilege from principals. Leave empty to revoke from every direct grantee.",
  SUSPEND: "Unity Gateway administrative suspension. Reversible; grants are untouched.",
  DENY_POLICY: "Attach a deny-all service policy for principals. Beats catalog, schema and group grants.",
  STOP_APP: "Stop the app's compute. Every user loses it.",
  DISABLE_PRINCIPAL: "Deactivate the service principal in this workspace. Every token it holds stops working.",
};

export const AGENT_KIND: Record<string, string> = {
  REGISTERED_AGENT: "Registered agent",
  CODING_AGENT: "Coding agent",
  APPLICATION: "Application",
};

export const RESOURCE_KIND: Record<string, string> = {
  FOUNDATION_MODEL: "Foundation model",
  MODEL_PROVIDER_SERVICE: "Model provider",
  MODEL_SERVICE: "Model service",
  MCP_SERVICE: "MCP service",
  CONNECTION: "UC connection",
  AGENT_SERVICE: "Agent service",
  APP: "Databricks App",
  SERVING_ENDPOINT: "Serving endpoint",
  SERVICE_PRINCIPAL: "Service principal",
};

export const LEVEL_NAME: Record<number, string> = {
  1: "Foundation model", 2: "Model service", 3: "Tools and connections",
  4: "Agent registry", 5: "Application", 6: "Identity",
};

export const STATE_LABEL: Record<string, string> = {
  LIVE: "Live", KILLED: "Killed", DEGRADED: "Degraded", ON: "On", OFF: "Off", RESTRICTED: "Restricted",
  ACTIVE: "In force", PARTIAL: "Partial", PARTIALLY_RESTORED: "Partly restored", FAILED: "Failed", RESTORED: "Restored", SUCCEEDED: "Done",
  RESTORE_FAILED: "Restore failed", PLANNED: "Planned", SKIPPED: "Skipped",
};

export function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

/** Last dotted segment, so long securable names stay readable in tight cells. */
export function leaf(name: string) {
  return name.split(".").pop() ?? name;
}

export function keyName(key: string) {
  return key.slice(key.indexOf(":") + 1);
}

export function keyKind(key: string) {
  return key.slice(0, key.indexOf(":"));
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Show a service principal's display name in place of its application id where we know it. */
export function principalLabel(p: string, names: Record<string, string | null> | undefined) {
  if (UUID.test(p)) return names?.[p] || `${p.slice(0, 8)}…`;
  return p;
}

export function when(iso: string) {
  const d = new Date(iso);
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function stamp(iso: string) {
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
