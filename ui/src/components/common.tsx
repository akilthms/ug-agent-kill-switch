import { useEffect, useRef, useState, type ReactNode } from "react";
import { IconAlert, IconClose, IconCopy, StateGlyph } from "../lib/icons";
import { STATE_LABEL } from "../lib/format";

export function State({ state }: { state: string }) {
  return (
    <span className={`state ${state}`}>
      <StateGlyph state={state} />
      {STATE_LABEL[state] ?? state}
    </span>
  );
}

export function Lvl({ level }: { level: number }) {
  return <span className={`lvl l${level}`}>L{level}</span>;
}

/** L1 to L6 cells; filled where the agent depends on that level, outlined red where a dependency is off. */
export function Strip({ levels, off }: { levels: Set<number>; off: Set<number> }) {
  const label = [1, 2, 3, 4, 5, 6].filter((l) => levels.has(l)).map((l) => `L${l}${off.has(l) ? " off" : ""}`).join(", ");
  return (
    <span className="strip" role="img" aria-label={`Depends on ${label || "nothing"}`}>
      {[1, 2, 3, 4, 5, 6].map((l) => (
        <i key={l} className={`l${l} ${levels.has(l) ? "on" : ""} ${off.has(l) ? "off" : ""}`}>{l}</i>
      ))}
    </span>
  );
}

export function Code({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); }
    catch {
      const t = document.createElement("textarea");
      t.value = text; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove();
    }
    setCopied(true); setTimeout(() => setCopied(false), 1400);
  };
  return (
    <pre className="code">{text}
      <button className="btn ghost icon sm copy" onClick={copy} aria-label={copied ? "Copied" : "Copy statement"} title={copied ? "Copied" : "Copy"}>
        <IconCopy size={14} />
      </button>
    </pre>
  );
}

export function SkeletonRows({ cols, rows = 5 }: { cols: number; rows?: number }) {
  return (
    <>
      {Array.from({ length: rows }, (_, i) => (
        <tr key={i} aria-hidden="true">
          {Array.from({ length: cols }, (_, j) => (
            <td key={j}><div className="skel" style={{ width: `${40 + ((i * 7 + j * 13) % 50)}%` }} /></td>
          ))}
        </tr>
      ))}
    </>
  );
}

/** Right-hand drawer. Traps focus, closes on Escape or scrim click, returns focus to the opener. */
export function Drawer({ label, onClose, head, tabs, children }: {
  label: string; onClose: () => void; head: ReactNode; tabs?: ReactNode; children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    ref.current?.querySelector<HTMLElement>("[data-autofocus], button")?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); close.current(); return; }
      if (e.key !== "Tab" || !ref.current) return;
      const f = [...ref.current.querySelectorAll<HTMLElement>(
        "button:not(:disabled), input:not(:disabled), textarea, select, a[href], [tabindex='0']")];
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); opener?.focus?.(); };
  }, []);
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div className="drawer" role="dialog" aria-modal="true" aria-label={label} ref={ref}>
        <div className="drawer-head">
          <div className="top">
            <div style={{ flex: 1, minWidth: 0 }}>{head}</div>
            <button className="btn ghost icon" onClick={onClose} aria-label="Close panel"><IconClose /></button>
          </div>
          {tabs}
        </div>
        {children}
      </div>
    </>
  );
}

export function ErrorBanner({ message }: { message: string }) {
  return <div className="banner bad" role="alert">{message}</div>;
}

/** Plain statement of what a disruptive action will do, flagged with a red caution icon. */
export function DangerZone({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <section className="consequence" aria-label="Caution: disruptive action">
      <IconAlert size={18} className="caution" />
      <div>
        <h3>{title}</h3>
        {children && <div className="dz-text">{children}</div>}
      </div>
    </section>
  );
}
