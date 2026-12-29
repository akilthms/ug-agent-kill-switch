import { useEffect, useMemo, useRef, useState } from "react";
import type { Agent, KillRecord } from "../api";
import { Drawer, Lvl, SkeletonRows, State, Strip } from "../components/common";
import { DepGraph } from "../components/DepGraph";
import { KillLauncher } from "../components/KillPanel";
import { RecordResult } from "../components/RecordResult";
import { AGENT_KIND, LEVEL_NAME, keyName, leaf, plural, principalLabel, when } from "../lib/format";
import { IconAlert, IconSearch, StateGlyph } from "../lib/icons";

type Names = Record<string, string | null> | undefined;
type SortKey = "name" | "state" | "kind" | "owner" | "deps";
const STATE_ORDER: Record<string, number> = { KILLED: 0, DEGRADED: 1, LIVE: 2 };

export function AgentsView({ agents, ledger, names, onChanged }: {
  agents: Agent[] | null; ledger: KillRecord[] | null; names: Names; onChanged: () => void;
}) {
  const [q, setQ] = useState("");
  const [state, setState] = useState<string>("ALL");
  const [kind, setKind] = useState("ALL");
  const [team, setTeam] = useState("ALL");
  const [level, setLevel] = useState("ALL");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "state", dir: 1 });
  const [open, setOpen] = useState<{ name: string; tab: Tab } | null>(null);
  const search = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) {
        e.preventDefault(); search.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const all = agents ?? [];
  const counts = useMemo(() => {
    const c: Record<string, number> = { ALL: all.length, LIVE: 0, DEGRADED: 0, KILLED: 0 };
    all.forEach((a) => { c[a.state] = (c[a.state] ?? 0) + 1; });
    return c;
  }, [all]);
  const kinds = [...new Set(all.map((a) => a.kind))];
  const teams = [...new Set(all.map((a) => a.owner_team || "Unowned"))].sort();

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const rows = all.filter((a) =>
      (state === "ALL" || a.state === state) &&
      (kind === "ALL" || a.kind === kind) &&
      (team === "ALL" || (a.owner_team || "Unowned") === team) &&
      (level === "ALL" || a.resources.some((r) => r.level === Number(level))) &&
      (!needle || [a.name, a.description, a.owner_team, ...a.resources.map((r) => r.name)].join(" ").toLowerCase().includes(needle)));
    const val = (a: Agent): string | number => ({
      name: a.name, state: STATE_ORDER[a.state] ?? 9, kind: a.kind, owner: a.owner_team, deps: a.resources.length,
    })[sort.key];
    return rows.sort((a, b) => (val(a) < val(b) ? -1 : val(a) > val(b) ? 1 : a.name.localeCompare(b.name)) * sort.dir);
  }, [all, q, state, kind, team, level, sort]);

  const filtered = q || state !== "ALL" || kind !== "ALL" || team !== "ALL" || level !== "ALL";
  const reset = () => { setQ(""); setState("ALL"); setKind("ALL"); setTeam("ALL"); setLevel("ALL"); };
  const selected = open ? all.find((a) => a.name === open.name) : undefined;

  const th = (key: SortKey, label: string, cls?: string) => (
    <th className={cls} aria-sort={sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button onClick={() => setSort((s) => ({ key, dir: s.key === key ? (-s.dir as 1 | -1) : 1 }))}>
        {label}{sort.key === key && <span className="dir" aria-hidden="true">{sort.dir === 1 ? "↑" : "↓"}</span>}
      </button>
    </th>
  );

  const openKills = (ledger ?? []).filter((r) => r.status !== "RESTORED");
  const hit = (counts.KILLED ?? 0) + (counts.DEGRADED ?? 0);
  const posture = !agents ? null : counts.KILLED ? "alarm" : hit || openKills.length ? "warn" : "ok";

  return (
    <>
      {posture && (
        <div className={`posture ${posture === "ok" ? "" : posture}`} role="status">
          <span className="headline">
            <span className={`state ${posture === "alarm" ? "KILLED" : posture === "warn" ? "DEGRADED" : "LIVE"}`}>
              <StateGlyph state={posture === "alarm" ? "KILLED" : posture === "warn" ? "DEGRADED" : "LIVE"} />
            </span>
            {posture === "ok" ? `All ${plural(all.length, "agent")} live`
              : counts.KILLED ? `${plural(counts.KILLED, "agent")} killed` : hit ? `${plural(hit, "agent")} degraded` : "Switches thrown"}
          </span>
          <span className="detail">
            {posture === "ok" ? "No kill switch is thrown." : `${plural(openKills.length, "kill")} not restored${counts.DEGRADED && counts.KILLED ? `, ${counts.DEGRADED} degraded` : ""}.`}
          </span>
          {hit > 0 && (
            <button className="btn sm" onClick={() => setState(counts.KILLED ? "KILLED" : "DEGRADED")}>Show affected agents</button>
          )}
        </div>
      )}
      <div className="toolbar" role="search">
        <div className="search">
          <IconSearch />
          <input ref={search} className="field-input" placeholder="Search agents, models, tools" value={q}
            onChange={(e) => setQ(e.target.value)} aria-label="Search agents" />
          <kbd aria-hidden="true">/</kbd>
        </div>
        <div className="seg" role="group" aria-label="Filter by state">
          {(["ALL", "LIVE", "DEGRADED", "KILLED"] as const).map((s) => (
            <button key={s} aria-pressed={state === s} onClick={() => setState(s)}>
              {s !== "ALL" && <span className={`state ${s}`}><StateGlyph state={s} size={8} /></span>}
              {s === "ALL" ? "All" : s.charAt(0) + s.slice(1).toLowerCase()}
              <span className="n">{counts[s] ?? 0}</span>
            </button>
          ))}
        </div>
        <select className="field-input" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Filter by kind">
          <option value="ALL">Any kind</option>
          {kinds.map((k) => <option key={k} value={k}>{AGENT_KIND[k] ?? k}</option>)}
        </select>
        <select className="field-input" value={team} onChange={(e) => setTeam(e.target.value)} aria-label="Filter by owner team">
          <option value="ALL">Any team</option>
          {teams.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        <select className="field-input" value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Filter by dependency level">
          <option value="ALL">Any level</option>
          {[1, 2, 3, 4, 5, 6].map((l) => <option key={l} value={l}>Uses L{l} {LEVEL_NAME[l]}</option>)}
        </select>
        {filtered && <button className="btn ghost sm filters-reset" onClick={reset}>Clear filters</button>}
        <span className="grow" />
        <span className="faint" style={{ fontSize: "var(--fs-sm)" }} aria-live="polite">
          {agents ? `${shown.length} of ${plural(all.length, "agent")}` : ""}
        </span>
      </div>

      <div className="table-wrap">
        <table className="data">
          <thead>
            <tr>
              {th("name", "Agent")}
              {th("kind", "Kind and owner")}
              {th("state", "State")}
              {th("deps", "Depends on")}
              <th>Identity</th>
              <th className="hide-md">Last kill</th>
              <th className="td-act"><span className="sr-only">Kill switch</span></th>
            </tr>
          </thead>
          <tbody>
            {!agents && <SkeletonRows cols={8} />}
            {agents && shown.map((a) => (
              <AgentRow key={a.name} agent={a} names={names} ledger={ledger} selected={open?.name === a.name}
                onOpen={(tab) => setOpen({ name: a.name, tab })} />
            ))}
          </tbody>
        </table>
        {agents && !shown.length && (
          <div className="empty">
            {all.length ? (
              <><strong>No agent matches these filters</strong><button className="btn sm" onClick={reset}>Clear filters</button></>
            ) : (
              <><strong>No agents in the governed schemas</strong>
                <span>Register agent services in Unity Gateway, or list agents in <span className="mono">assets/agents.yaml</span>.</span></>
            )}
          </div>
        )}
      </div>

      {selected && open && (
        <AgentDrawer key={selected.name} agent={selected} names={names} ledger={ledger} initialTab={open.tab}
          onClose={() => setOpen(null)} onChanged={onChanged} />
      )}
    </>
  );
}

function lastKill(agent: Agent, ledger: KillRecord[] | null) {
  return ledger?.find((r) => r.agent === agent.name) ?? null;
}

function AgentRow({ agent, names, ledger, selected, onOpen }: {
  agent: Agent; names: Names; ledger: KillRecord[] | null; selected: boolean; onOpen: (tab: Tab) => void;
}) {
  const levels = new Set(agent.resources.map((r) => r.level));
  const off = new Set(agent.resources.filter((r) => r.state === "OFF").map((r) => r.level));
  const last = lastKill(agent, ledger);
  return (
    <tr className={`row ${agent.state}`} tabIndex={0} aria-selected={selected} onClick={() => onOpen("overview")}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpen("overview"); } }}>
      <td>
        <div className="cell-title">{agent.name}</div>
        <div className="cell-sub">{agent.description || "No description"}</div>
      </td>
      <td>
        <div className="muted" style={{ whiteSpace: "nowrap" }}>{AGENT_KIND[agent.kind] ?? agent.kind}</div>
        <div className="faint" style={{ fontSize: "var(--fs-xs)", whiteSpace: "nowrap" }}>{agent.owner_team || "Unowned"}</div>
      </td>
      <td><State state={agent.state} /></td>
      <td><Strip levels={levels} off={off} /></td>
      <td>
        {agent.principals.length
          ? <span className="principal" title={agent.principals.join(", ")}>{principalLabel(agent.principals[0], names)}{agent.principals.length > 1 ? ` +${agent.principals.length - 1}` : ""}</span>
          : <span className="faint">None</span>}
      </td>
      <td className="hide-md">
        {last ? <span className="muted" title={last.reason}>{when(last.created_at)}{last.status !== "RESTORED" && <span className="tag bad" style={{ marginLeft: 6 }}>In force</span>}</span>
          : <span className="faint">Never</span>}
      </td>
      <td className="td-act">
        <button className="btn sm danger-outline row-kill" aria-label={`Kill ${agent.name}`}
          onClick={(e) => { e.stopPropagation(); onOpen("overview"); }}
          onKeyDown={(e) => e.stopPropagation()}>
          <IconAlert size={13} />Kill
        </button>
      </td>
    </tr>
  );
}

type Tab = "overview" | "access" | "history";

function AgentDrawer({ agent, names, ledger, initialTab, onClose, onChanged }: {
  agent: Agent; names: Names; ledger: KillRecord[] | null; initialTab: Tab; onClose: () => void; onChanged: () => void;
}) {
  const [tab, setTab] = useState<Tab>(initialTab);
  const history = (ledger ?? []).filter((r) => r.agent === agent.name);
  const tabs: { id: Tab; label: string; n?: number }[] = [
    { id: "overview", label: "Dependencies", n: agent.resources.length },
    { id: "access", label: "Access" },
    { id: "history", label: "History", n: history.length },
  ];

  return (
    <Drawer label={`Agent ${agent.name}`} onClose={onClose}
      head={
        <>
          <h2>{agent.name}</h2>
          <div className="meta">
            <State state={agent.state} />
            <span>{AGENT_KIND[agent.kind] ?? agent.kind}</span>
            <span aria-hidden="true">·</span>
            <span>{agent.owner_team || "Unowned"}</span>
            <span aria-hidden="true">·</span>
            <span className="faint">{agent.source === "registry+manifest" ? "Registry and manifest" : agent.source === "registry" ? "Agent registry" : "Manifest"}</span>
          </div>
          {agent.description && <p className="desc">{agent.description}</p>}
        </>
      }
      >
      <div className="drawer-body">
        <KillLauncher agent={agent} names={names} onKilled={onChanged} />
        <div>
          <div className="tabs body-tabs" role="tablist" aria-label="Agent details">
            {tabs.map((t) => (
              <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)}>
                {t.label}{t.n !== undefined && <span className="faint mono" style={{ fontSize: "var(--fs-xs)" }}>{t.n}</span>}
              </button>
            ))}
          </div>
          <div role="tabpanel" className="body-panel">
            {tab === "overview" && <DepGraph agent={agent} names={names} />}
            {tab === "access" && <Access agent={agent} names={names} />}
            {tab === "history" && (
              history.length
                ? <div style={{ display: "grid", gap: 12 }}>{history.map((r) => <RecordResult key={r.id} record={r} names={names} onChanged={onChanged} />)}</div>
                : <div className="empty"><strong>Never killed</strong><span>Kills and restores for this agent appear here.</span></div>
            )}
          </div>
        </div>
      </div>
    </Drawer>
  );
}

function Access({ agent, names }: { agent: Agent; names: Names }) {
  const mine = new Set(agent.principals);
  return (
    <>
      <section>
        <div className="section-title">Runs as</div>
        {agent.principals.length ? (
          <dl className="kv">
            {agent.principals.map((p) => (
              <div key={p} style={{ display: "contents" }}>
                <dt>{principalLabel(p, names)}</dt><dd className="mono faint">{p}</dd>
              </div>
            ))}
          </dl>
        ) : <p className="muted">No identity of its own. Use Agent or Global scope, which switch resources off for everyone.</p>}
      </section>
      <section>
        <div className="section-title">Grants on each dependency</div>
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>Resource</th><th>Direct</th><th>Inherited</th><th>Policies</th></tr></thead>
            <tbody>
              {agent.resources.filter((r) => r.kind !== "SERVICE_PRINCIPAL").map((r) => (
                <tr key={r.key}>
                  <td><div style={{ display: "flex", gap: 8, alignItems: "center" }}><Lvl level={r.level} /><span className="mono">{leaf(keyName(r.key))}</span></div></td>
                  <td><div className="grants">
                    {r.direct_grants.length ? r.direct_grants.map((g) => (
                      <span key={g.principal + g.privilege} className="principal" title={`${g.principal} ${g.privilege}`}
                        style={mine.has(g.principal) ? { background: "var(--primary-soft)", color: "var(--primary-text)" } : undefined}>
                        {principalLabel(g.principal, names)}
                      </span>
                    )) : <span className="faint">None</span>}
                  </div></td>
                  <td className="num">{new Set(r.inherited_grants.map((g) => g.principal)).size || <span className="faint">0</span>}</td>
                  <td>{r.kill_policies.length ? <span className="tag policy">{plural(r.kill_policies.length, "deny policy", "deny policies")}</span> : <span className="faint">None</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="faint" style={{ fontSize: "var(--fs-xs)", marginTop: 8 }}>Highlighted grants belong to this agent's identity.</p>
      </section>
    </>
  );
}
