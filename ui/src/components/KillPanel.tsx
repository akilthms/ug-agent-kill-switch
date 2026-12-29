import { useEffect, useState } from "react";
import { api, type Agent, type KillRecord, type Plan, type Scope } from "../api";
import { plural, principalLabel } from "../lib/format";
import { IconAlert, IconLock, IconUnlock } from "../lib/icons";
import { DangerZone, ErrorBanner } from "./common";
import { Steps, Warnings } from "./PlanSteps";
import { RecordResult } from "./RecordResult";

type Names = Record<string, string | null> | undefined;

const SCOPES: { id: Scope; label: string; body: (who: string) => string }[] = [
  { id: "PRINCIPAL", label: "Cut identity", body: (who) => `Cut only ${who}, everywhere it reaches. Shared services keep running.` },
  { id: "AGENT", label: "Kill agent", body: () => "Switch off what only this agent uses; cut its identity from what it shares." },
  { id: "GLOBAL", label: "Kill everywhere", body: () => "Switch off every resource in the graph for every caller." },
];

/** Kill switch launcher: one button per scope with its live switch count; picking one opens that plan
 *  and the arm step inline. The planner on the server decides every step; this only presents it. */
export function KillLauncher({ agent, names, onKilled }: { agent: Agent; names: Names; onKilled: () => void }) {
  const [plans, setPlans] = useState<Partial<Record<Scope, Plan>>>({});
  const [planError, setPlanError] = useState<string | null>(null);
  const [scope, setScope] = useState<Scope | null>(null);
  const [record, setRecord] = useState<KillRecord | null>(null);
  const sig = `${agent.state}|${agent.off.join(",")}`;

  useEffect(() => {
    let live = true;
    setPlanError(null);
    Promise.all(SCOPES.map((s) => (s.id === "PRINCIPAL" && !agent.principals.length
      ? Promise.resolve([s.id, null] as const)
      : api.planAgent(agent.name, s.id).then((p) => [s.id, p] as const))))
      .then((rows) => { if (live) setPlans(Object.fromEntries(rows.filter(([, p]) => p))); })
      .catch((e) => { if (live) setPlanError((e as Error).message); });
    return () => { live = false; };
  }, [agent.name, agent.principals.length, sig]);

  const who = agent.principals.length ? principalLabel(agent.principals[0], names) : "this agent's identity";

  return (
    <section className="launcher" aria-labelledby="ks-launch">
      <h3 id="ks-launch"><IconAlert size={16} className="caution" />Kill switch</h3>
      <p className="lead">Pick how far to cut. You review the plan and arm it before anything changes.</p>
      <div className="launch" role="group" aria-label="Kill scope">
        {SCOPES.map((s) => {
          const plan = plans[s.id];
          const noIdentity = s.id === "PRINCIPAL" && !agent.principals.length;
          const others = plan ? new Set(Object.values(plan.blast_radius).flat()).size : 0;
          const disabled = noIdentity || (!!plan && plan.steps.length === 0);
          return (
            <button key={s.id} className="lbtn" aria-pressed={scope === s.id} disabled={disabled}
              onClick={() => { setRecord(null); setScope(scope === s.id ? null : s.id); }}>
              <strong><IconAlert size={15} className="caution" />{s.label}</strong>
              <span>{noIdentity ? "This agent has no identity of its own." : s.body(who)}</span>
              <span className="n">
                {noIdentity ? "Not available" : !plan ? (planError ? "Plan unavailable" : "Planning")
                  : plan.steps.length === 0 ? "Already off"
                  : `${plural(plan.steps.length, "switch", "switches")}${others ? ` · affects ${others} more` : ""}`}
              </span>
            </button>
          );
        })}
      </div>
      {planError && <ErrorBanner message={planError} />}
      {record && <RecordResult record={record} names={names} fresh onChanged={(r) => { setRecord(r); onKilled(); }} />}
      {scope && !record && plans[scope] && (
        <KillFlow key={scope} agent={agent} scope={scope} plan={plans[scope]!} names={names}
          onCancel={() => setScope(null)}
          onKilled={(r) => { setRecord(r); setScope(null); onKilled(); }} />
      )}
    </section>
  );
}

function KillFlow({ agent, scope, plan, names, onCancel, onKilled }: {
  agent: Agent; scope: Scope; plan: Plan; names: Names; onCancel: () => void; onKilled: (r: KillRecord) => void;
}) {
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const armed = confirm === agent.name;
  const ready = plan.steps.length > 0 && reason.trim().length > 0 && armed && !busy;
  const others = [...new Set(Object.values(plan.blast_radius).flat())];
  const everyone = plan.steps.filter((st) => !st.principals.length).length;
  const recorded = plan.steps.filter((st) => !st.enforced).length;
  const label = SCOPES.find((s) => s.id === scope)!.label;

  const run = async () => {
    setBusy(true); setError(null);
    try { onKilled(await api.killAgent(agent.name, scope, reason.trim(), confirm)); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  return (
    <div className="kill-flow">
      <DangerZone title={`${label}: ${agent.name}`}>
        <p>
          <strong>{plural(plan.steps.length, "switch", "switches")}</strong> will be thrown
          {everyone > 0 && <>, <strong>{everyone}</strong> of them for every caller</>}
          {recorded > 0 && <> ({recorded} recorded only)</>}.
          {others.length > 0 && <> <strong>{others.join(", ")}</strong> {others.length === 1 ? "shares" : "share"} these resources.</>}
        </p>
        <p>New requests fail within about two minutes. Every change is recorded and can be restored.</p>
      </DangerZone>

      <section aria-label="Plan">
        <div className="section-title">Plan, broadest level first</div>
        <div style={{ display: "grid", gap: 10 }}>
          <Steps plan={plan} names={names} />
          <Warnings items={plan.warnings} />
        </div>
      </section>

      <div className="form-row">
        <label htmlFor="ks-reason">Reason</label>
        <textarea id="ks-reason" className="field-input" rows={2} value={reason} onChange={(e) => setReason(e.target.value)}
          placeholder="Incident or ticket, for example INC-4821 prompt injection" />
        <span className="hint">Saved to the audit ledger with your name.</span>
      </div>
      <div className={`form-row arm ${armed ? "armed" : ""}`}>
        <label htmlFor="ks-confirm">Type <span className="mono">{agent.name}</span> to arm the switch</label>
        <div className="arm-field">
          {armed ? <IconUnlock /> : <IconLock />}
          <input id="ks-confirm" className="field-input mono" value={confirm} onChange={(e) => setConfirm(e.target.value)}
            autoComplete="off" spellCheck={false} aria-describedby="ks-arm-state" />
          <span id="ks-arm-state" className={`tag ${armed ? "bad" : ""}`}>{armed ? "Armed" : "Locked"}</span>
        </div>
      </div>
      {error && <ErrorBanner message={error} />}

      <div className="confirm-bar">
        <span className="grow">
          {ready ? "Armed. This takes effect immediately." : !reason.trim() ? "Give a reason to continue." : !armed ? "Type the agent name to arm." : "Working"}
        </span>
        <button className="btn ghost" onClick={onCancel}>Cancel</button>
        <button className="btn danger lg" disabled={!ready} onClick={run}>
          <IconAlert size={16} />
          {busy ? "Throwing switches" : label}
        </button>
      </div>
    </div>
  );
}
