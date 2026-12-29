import { useState } from "react";
import type { Plan } from "../api";
import { ACTION_LABEL, keyName, leaf, plural, principalLabel } from "../lib/format";
import { IconAlert, IconChevron } from "../lib/icons";
import { Code, Lvl } from "./common";

type Names = Record<string, string | null> | undefined;

/** One-line summary of what a plan touches, read before the steps. */
export function Impact({ plan, names }: { plan: Plan; names: Names }) {
  const shared = Object.entries(plan.blast_radius);
  const others = [...new Set(shared.flatMap(([, v]) => v))];
  const recorded = plan.steps.filter((s) => !s.enforced).length;
  const scoped = plan.steps.every((s) => s.principals.length > 0);
  if (!plan.steps.length) return <div className="impact none">Nothing to switch off. Everything in this graph is already off.</div>;
  return (
    <div className={`impact ${others.length && !scoped ? "" : "none"}`} role="status">
      <strong>{plural(plan.steps.length, "switch", "switches")}</strong>
      {recorded > 0 && <span>· {recorded} recorded only</span>}
      {others.length ? (
        <>
          <span>· {scoped ? "on resources shared with" : "also affects"}</span>
          {others.map((o) => <span key={o} className="chip">{principalLabel(o, names)}</span>)}
        </>
      ) : <span>· no other agent affected</span>}
      {others.length > 0 && scoped && <span>· cuts only the listed principals</span>}
    </div>
  );
}

export function Steps({ plan, names }: { plan: Plan; names: Names }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!plan.steps.length) return null;
  return (
    <ol className="steps">
      {plan.steps.map((s, i) => (
        <li key={i} className="step">
          <button className="step-head" onClick={() => setOpen(open === i ? null : i)} aria-expanded={open === i}>
            <span className="ix">{String(i + 1).padStart(2, "0")}</span>
            <Lvl level={s.level} />
            <span className={`tag act ${s.action}`}>{ACTION_LABEL[s.action]}</span>
            <span className="nm mono" title={s.name}>{leaf(s.name)}</span>
            <span style={{ display: "flex", gap: 6, alignItems: "center" }}>
              {!s.enforced && <span className="tag warn">Recorded only</span>}
              <IconChevron style={{ transform: open === i ? "rotate(90deg)" : undefined, transition: "transform 140ms", color: "var(--text-3)" }} />
            </span>
            {s.principals.length > 0 && (
              <span className="who-for">for {s.principals.map((p) => principalLabel(p, names)).join(", ")}</span>
            )}
          </button>
          {open === i && (
            <div className="step-body">
              <span className="mono faint">{keyName(s.resource)}</span>
              {s.rationale && <p>{s.rationale}</p>}
              <Code text={s.statement} />
            </div>
          )}
        </li>
      ))}
    </ol>
  );
}

export function Warnings({ items }: { items: string[] }) {
  if (!items.length) return null;
  return (
    <ul className="notes" aria-label="Read before you kill">
      {items.map((w, i) => <li key={i}><IconAlert size={14} /><span>{w}</span></li>)}
    </ul>
  );
}
