import { useEffect, useState } from "react";
import { api, type KillRecord } from "../api";
import { ACTION_LABEL, keyName, leaf, plural, principalLabel, stamp } from "../lib/format";
import { IconUndo } from "../lib/icons";
import { ErrorBanner, State } from "./common";

const ENFORCE_SECONDS = 120;

/** Outcome of a kill: per-step status, time until Unity Gateway enforces it, and inline restore. */
export function RecordResult({ record, names, onChanged, fresh }: {
  record: KillRecord; names: Record<string, string | null> | undefined; onChanged: (r: KillRecord) => void; fresh?: boolean;
}) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(() => (Date.now() - new Date(record.created_at).getTime()) / 1000);

  useEffect(() => {
    if (record.restored_at || elapsed >= ENFORCE_SECONDS) return;
    const t = setInterval(() => setElapsed((Date.now() - new Date(record.created_at).getTime()) / 1000), 1000);
    return () => clearInterval(t);
  }, [record.created_at, record.restored_at, elapsed >= ENFORCE_SECONDS]);

  const done = record.outcomes.filter((o) => o.status === "SUCCEEDED").length;
  const failed = record.outcomes.filter((o) => o.status === "FAILED" || o.status === "RESTORE_FAILED").length;
  const restored = record.outcomes.filter((o) => o.status === "RESTORED").length;
  const restorable = record.status !== "RESTORED" && record.outcomes.some((o) => o.status === "SUCCEEDED" || o.status === "RESTORE_FAILED");
  const enforced = elapsed >= ENFORCE_SECONDS;
  const left = Math.max(0, Math.ceil(ENFORCE_SECONDS - elapsed));

  const restore = async () => {
    setBusy(true); setError(null);
    try { onChanged(await api.restore(record.id)); setConfirming(false); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  return (
    <div className="result">
      <div className="result-head">
        <State state={record.status} />
        <span className="big">
          {fresh && record.status !== "RESTORED" ? "Kill switch thrown"
            : `${record.scope ? `${record.scope.charAt(0)}${record.scope.slice(1).toLowerCase()} scope` : "Single resource"}, ${stamp(record.created_at)}`}
        </span>
        <span className="faint" style={{ marginLeft: "auto", fontSize: "var(--fs-sm)" }}>
          {record.status === "RESTORED" ? `${restored} undone` : `${done} done`}{failed ? `, ${failed} failed` : ""} · <span className="mono">{record.id}</span>
        </span>
      </div>

      {record.status !== "RESTORED" && done > 0 && (
        <div>
          <div className={`progress ${enforced ? "done" : ""}`}><span style={{ width: `${Math.min(100, (elapsed / ENFORCE_SECONDS) * 100)}%` }} /></div>
          <p className="faint" style={{ fontSize: "var(--fs-xs)", marginTop: 6 }} aria-live="polite">
            {enforced ? "Unity Gateway is enforcing these changes. Requests already running were allowed to finish."
              : `Unity Gateway applies suspensions and policies within about two minutes (about ${left} s left).`}
          </p>
        </div>
      )}

      <div className="outcomes">
        {record.outcomes.map((o, i) => (
          <div key={i} className="outcome">
            <State state={o.status} />
            <span className={`tag act ${o.action}`}>{ACTION_LABEL[o.action]}</span>
            <span className="mono" title={keyName(o.resource)}>
              {leaf(keyName(o.resource))}
              {o.principals.length > 0 && <span className="faint"> for {o.principals.map((p) => principalLabel(p, names)).join(", ")}</span>}
            </span>
            {o.message && o.status !== "RESTORED" && (o.status !== "SUCCEEDED" || o.message.startsWith("Kept")) && <span className="msg">{o.message}</span>}
          </div>
        ))}
      </div>

      {record.restored_at && (
        <p className="faint" style={{ fontSize: "var(--fs-sm)" }}>Restored {stamp(record.restored_at)} by {record.restored_by}</p>
      )}
      {error && <ErrorBanner message={error} />}

      {restorable && (
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          {confirming ? (
            <>
              <span className="muted" style={{ flex: 1, fontSize: "var(--fs-sm)" }}>
                Undo {plural(record.outcomes.filter((o) => o.status === "SUCCEEDED" || o.status === "RESTORE_FAILED").length, "switch", "switches")} in reverse order?
              </span>
              <button className="btn sm ghost" onClick={() => setConfirming(false)} disabled={busy}>Keep killed</button>
              <button className="btn sm primary" onClick={restore} disabled={busy} data-autofocus>
                {busy ? "Restoring" : "Restore now"}
              </button>
            </>
          ) : (
            <button className="btn sm" onClick={() => setConfirming(true)}><IconUndo size={14} /> Restore</button>
          )}
        </div>
      )}
    </div>
  );
}
