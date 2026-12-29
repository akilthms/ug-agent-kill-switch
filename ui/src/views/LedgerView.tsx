import { Fragment, useState } from "react";
import type { KillRecord } from "../api";
import { SkeletonRows, State } from "../components/common";
import { RecordResult } from "../components/RecordResult";
import { keyName, leaf, stamp } from "../lib/format";
import { IconAlert, IconChevron } from "../lib/icons";

type Names = Record<string, string | null> | undefined;

export function LedgerView({ records, names, onChanged }: { records: KillRecord[] | null; names: Names; onChanged: () => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const [filter, setFilter] = useState<"ALL" | "OPEN">("ALL");
  const isOpen = (r: KillRecord) => r.status !== "RESTORED";
  const all = records ?? [];
  const shown = filter === "OPEN" ? all.filter(isOpen) : all;

  return (
    <>
      <div className="toolbar">
        <div className="seg" role="group" aria-label="Filter ledger">
          <button aria-pressed={filter === "ALL"} onClick={() => setFilter("ALL")}>All <span className="n">{all.length}</span></button>
          <button aria-pressed={filter === "OPEN"} onClick={() => setFilter("OPEN")}>Not restored <span className="n">{all.filter(isOpen).length}</span></button>
        </div>
        <span className="grow" />
        <span className="faint" style={{ fontSize: "var(--fs-sm)" }}>Every switch thrown, by whom and why. Restore undoes them in reverse.</span>
      </div>
      <div className="table-wrap">
        <table className="data">
          <thead><tr><th className="td-chev"><span className="sr-only">Expand</span></th><th>When</th><th>Target</th><th>Scope</th><th>Operator</th><th>Reason</th><th>Status</th></tr></thead>
          <tbody>
            {!records && <SkeletonRows cols={7} />}
            {shown.map((r) => {
              const expanded = open === r.id;
              const target = r.agent ?? (r.outcomes[0] ? leaf(keyName(r.outcomes[0].resource)) : "Unknown");
              return (
                <Fragment key={r.id}>
                  <tr className="row" aria-selected={expanded} onClick={() => setOpen(expanded ? null : r.id)}>
                    <td className="td-chev">
                      <button className="btn ghost icon sm" aria-expanded={expanded} aria-controls={`rec-${r.id}`}
                        aria-label={`${expanded ? "Hide" : "Show"} details for ${target}`}
                        onClick={(e) => { e.stopPropagation(); setOpen(expanded ? null : r.id); }}>
                        <IconChevron style={{ transform: expanded ? "rotate(90deg)" : undefined, transition: "transform 140ms" }} />
                      </button>
                    </td>
                    <td className="num" title={r.created_at}>{stamp(r.created_at)}</td>
                    <td className="cell-title">{target}</td>
                    <td className="muted">{r.scope ? r.scope.charAt(0) + r.scope.slice(1).toLowerCase() : "Resource"}</td>
                    <td className="muted">{r.operator}</td>
                    <td><div className="cell-sub" style={{ marginTop: 0 }} title={r.reason}>{r.reason}</div></td>
                    <td><State state={r.status} /></td>
                  </tr>
                  {expanded && (
                    <tr id={`rec-${r.id}`}>
                      <td colSpan={7} style={{ background: "var(--sunken)", padding: 14 }}>
                        <RecordResult record={r} names={names} onChanged={onChanged} />
                        {r.warnings.length > 0 && (
                          <ul className="notes" style={{ marginTop: 10 }}>{r.warnings.map((w, i) => <li key={i}><IconAlert size={14} /><span>{w}</span></li>)}</ul>
                        )}
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
        {records && !shown.length && (
          <div className="empty"><strong>{all.length ? "Everything is restored" : "No kills yet"}</strong>
            <span>{all.length ? "No switch is currently thrown." : "Kills you throw from Agents or Resources are recorded here."}</span></div>
        )}
      </div>
    </>
  );
}
