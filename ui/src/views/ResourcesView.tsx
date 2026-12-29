import { useEffect, useMemo, useState } from "react";
import { api, type Action, type KillRecord, type Plan, type Resource } from "../api";
import { DangerZone, Drawer, ErrorBanner, Lvl, SkeletonRows, State } from "../components/common";
import { Impact, Steps, Warnings } from "../components/PlanSteps";
import { RecordResult } from "../components/RecordResult";
import { ACTION_HELP, ACTION_LABEL, ACTION_VERB, LEVEL_NAME, RESOURCE_KIND, leaf, plural, principalLabel } from "../lib/format";
import { IconAlert, IconChevron, IconSearch } from "../lib/icons";

type Names = Record<string, string | null> | undefined;

export function ResourcesView({ resources, names, onChanged }: {
  resources: Resource[] | null; names: Names; onChanged: () => void;
}) {
  const [level, setLevel] = useState<number | "ALL">("ALL");
  const [q, setQ] = useState("");
  const [openKey, setOpenKey] = useState<string | null>(null);
  const all = resources ?? [];
  const byLevel = useMemo(() => {
    const m: Record<number, number> = {};
    all.forEach((r) => { m[r.level] = (m[r.level] ?? 0) + 1; });
    return m;
  }, [all]);
  const needle = q.trim().toLowerCase();
  const shown = all
    .filter((r) => (level === "ALL" || r.level === level) && (!needle || `${r.name} ${r.comment ?? ""}`.toLowerCase().includes(needle)))
    .sort((a, b) => a.level - b.level || a.name.localeCompare(b.name));
  const open = openKey ? all.find((r) => r.key === openKey) : undefined;

  return (
    <>
      <div className="toolbar">
        <div className="search">
          <IconSearch />
          <input className="field-input" placeholder="Search resources" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search resources" />
        </div>
        <div className="seg" role="group" aria-label="Filter by level">
          <button aria-pressed={level === "ALL"} onClick={() => setLevel("ALL")}>All <span className="n">{all.length}</span></button>
          {[1, 2, 3, 4, 5, 6].map((l) => (
            <button key={l} aria-pressed={level === l} onClick={() => setLevel(l)} title={LEVEL_NAME[l]}>
              <Lvl level={l} /> <span className="n">{byLevel[l] ?? 0}</span>
            </button>
          ))}
        </div>
        <span className="grow" />
        <span className="faint" style={{ fontSize: "var(--fs-sm)" }}>
          {level === "ALL" ? "L1 is the most granular switch, L6 the broadest" : `L${level} ${LEVEL_NAME[level]}`}
        </span>
      </div>

      <div className="table-wrap">
        <table className="data">
          <thead><tr><th>Level</th><th>Resource</th><th>Kind</th><th>State</th><th>Direct grants</th><th>Inherited</th><th className="td-chev"><span className="sr-only">Open</span></th></tr></thead>
          <tbody>
            {!resources && <SkeletonRows cols={7} />}
            {shown.map((r) => (
              <tr key={r.key} className="row" tabIndex={0} aria-selected={openKey === r.key} onClick={() => setOpenKey(r.key)}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpenKey(r.key); } }}>
                <td><Lvl level={r.level} /></td>
                <td>
                  <div className="cell-title">{r.kind === "SERVICE_PRINCIPAL" ? principalLabel(r.name, names) : leaf(r.name)}</div>
                  <div className="cell-sub mono">{r.name}</div>
                </td>
                <td className="muted">{RESOURCE_KIND[r.kind] ?? r.kind}</td>
                <td>
                  <State state={r.state} />
                  {r.kill_policies.length > 0 && <div><span className="tag policy" style={{ marginTop: 4 }}>{plural(r.kill_policies.length, "deny policy", "deny policies")}</span></div>}
                </td>
                <td><div className="grants">
                  {r.direct_grants.slice(0, 3).map((g) => <span key={g.principal + g.privilege} className="principal">{principalLabel(g.principal, names)}</span>)}
                  {r.direct_grants.length > 3 && <span className="faint">+{r.direct_grants.length - 3}</span>}
                  {!r.direct_grants.length && <span className="faint">None</span>}
                </div></td>
                <td className="num">{new Set(r.inherited_grants.map((g) => g.principal)).size}</td>
                <td className="td-chev"><IconChevron /></td>
              </tr>
            ))}
          </tbody>
        </table>
        {resources && !shown.length && <div className="empty"><strong>No resource matches</strong></div>}
      </div>

      {open && <ResourceDrawer key={open.key} r={open} names={names} onClose={() => setOpenKey(null)} onChanged={onChanged} />}
    </>
  );
}

function ResourceDrawer({ r, names, onClose, onChanged }: { r: Resource; names: Names; onClose: () => void; onChanged: () => void }) {
  const [action, setAction] = useState<Action | null>(r.actions[0] ?? null);
  return (
    <Drawer label={`Resource ${r.name}`} onClose={onClose}
      head={
        <>
          <h2>{r.kind === "SERVICE_PRINCIPAL" ? principalLabel(r.name, names) : leaf(r.name)}</h2>
          <div className="meta">
            <State state={r.state} /><Lvl level={r.level} /><span>{RESOURCE_KIND[r.kind] ?? r.kind}</span>
            {r.owner && <><span aria-hidden="true">·</span><span>Owner {r.owner}</span></>}
          </div>
          <p className="desc mono faint" style={{ fontSize: "var(--fs-sm)" }}>{r.name}</p>
          {r.comment && r.kind !== "SERVICE_PRINCIPAL" && <p className="desc">{r.comment}</p>}
        </>
      }>
      <div className="drawer-body">
        {r.depends_on.length > 0 && (
          <section>
            <div className="section-title">Depends on</div>
            <div className="grants">{r.depends_on.map((d) => <span key={d} className="principal">{leaf(d.split(":")[1] ?? d)}</span>)}</div>
          </section>
        )}
        <section>
          <div className="section-title">Switch</div>
          {r.actions.length ? (
            <div className="seg" role="radiogroup" aria-label="Action">
              {r.actions.map((a) => (
                <button key={a} role="radio" aria-checked={action === a} aria-pressed={action === a} onClick={() => setAction(a)}>
                  <IconAlert size={13} className="caution" />{ACTION_LABEL[a]}
                </button>
              ))}
            </div>
          ) : <p className="muted">No switch applies to this resource.</p>}
        </section>
        {action && <ResourceAction key={action} r={r} action={action} names={names} onChanged={onChanged} onCancel={onClose} />}
      </div>
    </Drawer>
  );
}

function ResourceAction({ r, action, names, onChanged, onCancel }: {
  r: Resource; action: Action; names: Names; onChanged: () => void; onCancel: () => void;
}) {
  const needsPrincipals = action === "REVOKE" || action === "DENY_POLICY";
  const known = [...new Set(r.direct_grants.map((g) => g.principal))];
  const [picked, setPicked] = useState<string[]>([]);
  const [extra, setExtra] = useState("");
  const [plan, setPlan] = useState<Plan | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [record, setRecord] = useState<KillRecord | null>(null);
  const principals = [...picked, ...extra.split(",").map((p) => p.trim()).filter(Boolean)];
  const sig = principals.join("|");

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      setError(null);
      api.planResource(r.key, action, principals)
        .then((p) => live && setPlan(p))
        .catch((e) => { if (live) { setPlan(null); setError((e as Error).message); } });
    }, 250);
    return () => { live = false; clearTimeout(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [r.key, action, sig]);

  if (record) return <RecordResult record={record} names={names} fresh onChanged={(x) => { setRecord(x); onChanged(); }} />;

  const run = async () => {
    setBusy(true); setError(null);
    try { setRecord(await api.killResource(r.key, action, principals, reason.trim())); onChanged(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const everyone = !needsPrincipals || principals.length === 0;
  const target = r.kind === "SERVICE_PRINCIPAL" ? principalLabel(r.name, names) : leaf(r.name);
  return (
    <>
      <DangerZone title={`${ACTION_VERB[action]} ${target}`}>
        <p>{ACTION_HELP[action]}</p>
        <p>
          {everyone
            ? <><strong>Every caller</strong> {action === "REVOKE" ? "with a direct grant" : ""} loses access. </>
            : <><strong>{plural(principals.length, "principal")}</strong> lose access. </>}
          Changes apply within about two minutes and can be restored from the Ledger.
        </p>
      </DangerZone>
      {needsPrincipals && (
        <div className="form-row">
          <span style={{ fontWeight: 600, fontSize: "var(--fs-sm)" }}>Principals</span>
          {known.length > 0 && (
            <div className="pick">
              {known.map((p) => (
                <label key={p}>
                  <input type="checkbox" checked={picked.includes(p)}
                    onChange={(e) => setPicked((x) => e.target.checked ? [...x, p] : x.filter((y) => y !== p))} />
                  <span>{principalLabel(p, names)}</span>
                  {principalLabel(p, names) !== p && <span className="mono faint" style={{ fontSize: "var(--fs-xs)" }}>{p}</span>}
                </label>
              ))}
            </div>
          )}
          <input className="field-input" value={extra} onChange={(e) => setExtra(e.target.value)} aria-label="Other principals"
            placeholder="Other principals, comma-separated (group name or application id)" />
          <span className="hint">
            {action === "REVOKE" ? "None selected revokes from every direct grantee." : "None selected applies the policy to account users."}
          </span>
        </div>
      )}
      {plan && (
        <div style={{ display: "grid", gap: 10 }}>
          <Impact plan={plan} names={names} />
          <Steps plan={plan} names={names} />
          <Warnings items={plan.warnings} />
        </div>
      )}
      {error && <ErrorBanner message={error} />}
      <div className="form-row">
        <label htmlFor="rs-reason">Reason</label>
        <textarea id="rs-reason" className="field-input" rows={2} value={reason} onChange={(e) => setReason(e.target.value)}
          placeholder="Incident or ticket" />
      </div>
      <div className="confirm-bar">
        <span className="grow">{reason.trim() ? `${ACTION_LABEL[action]} on L${r.level}. Takes effect immediately.` : "Give a reason to continue."}</span>
        <button className="btn ghost" onClick={onCancel}>Cancel</button>
        <button className="btn danger lg" disabled={busy || !plan?.steps.length || !reason.trim()} onClick={run}>
          <IconAlert size={16} />{busy ? "Working" : `${ACTION_VERB[action]} ${r.kind === "SERVICE_PRINCIPAL" ? principalLabel(r.name, names) : leaf(r.name)}`}
        </button>
      </div>
    </>
  );
}
