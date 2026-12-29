import { useCallback, useEffect, useState } from "react";
import { api, type Agent, type KillRecord, type Overview, type Resource } from "./api";
import { ErrorBanner } from "./components/common";
import { useTheme, type ThemePref } from "./lib/theme";
import {
  IconAgents, IconBook, IconLayers, IconLedger, IconMonitor, IconMoon, IconPower, IconRefresh, IconSun, IconUser,
} from "./lib/icons";
import { AgentsView } from "./views/AgentsView";
import { DocsView } from "./views/DocsView";
import { LedgerView } from "./views/LedgerView";
import { ResourcesView } from "./views/ResourcesView";

type View = "agents" | "resources" | "ledger" | "docs";

const PAGES: Record<View, { title: string; sub: string }> = {
  agents: { title: "Agents", sub: "Every agent Unity Gateway governs, with what it reaches and whether it is running." },
  resources: { title: "Resources", sub: "Throw a single switch on one model, tool, connection, app or identity." },
  ledger: { title: "Ledger", sub: "Audit trail of every kill and restore." },
  docs: { title: "How it works", sub: "Levels, mechanisms, scopes and limits." },
};

const THEMES: { id: ThemePref; label: string; Icon: typeof IconSun }[] = [
  { id: "light", label: "Light theme", Icon: IconSun },
  { id: "system", label: "Match system", Icon: IconMonitor },
  { id: "dark", label: "Dark theme", Icon: IconMoon },
];

function initialView(): View {
  const h = location.hash.slice(1);
  return (["agents", "resources", "ledger", "docs"] as View[]).includes(h as View) ? (h as View) : "agents";
}

export default function App() {
  const [view, setView] = useState<View>(initialView);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [agents, setAgents] = useState<Agent[] | null>(null);
  const [resources, setResources] = useState<Resource[] | null>(null);
  const [ledger, setLedger] = useState<KillRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadedAt, setLoadedAt] = useState<Date | null>(null);
  const { pref, setPref } = useTheme();

  const refresh = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const [o, a, r, l] = await Promise.all([api.overview(), api.agents(), api.resources(), api.ledger()]);
      setOverview(o); setAgents(a); setResources(r); setLedger(l); setLoadedAt(new Date());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => { history.replaceState(null, "", `#${view}`); }, [view]);

  const names = overview?.principal_names;
  const openKills = ledger?.filter((r) => r.status !== "RESTORED").length ?? 0;

  const nav: { id: View; label: string; Icon: typeof IconAgents; count?: number; alert?: boolean }[] = [
    { id: "agents", label: "Agents", Icon: IconAgents, count: overview?.agents },
    { id: "resources", label: "Resources", Icon: IconLayers, count: resources?.length },
    { id: "ledger", label: "Ledger", Icon: IconLedger, count: openKills || undefined, alert: openKills > 0 },
  ];

  return (
    <div className="shell">
      <aside className="side" aria-label="Kill switch">
        <div className="side-brand">
          <span className="mark"><IconPower size={16} /></span>
          <div><strong>Agent Kill Switch</strong><span>Unity Gateway</span></div>
        </div>
        <nav aria-label="Sections" style={{ display: "grid", gap: 2 }}>
          <div className="side-label">Operate</div>
          {nav.map(({ id, label, Icon, count, alert }) => (
            <button key={id} className="nav-item" aria-current={view === id ? "page" : undefined} onClick={() => setView(id)} title={label}>
              <Icon /><span className="label">{label}</span>
              {count !== undefined && <span className={`count ${alert ? "alert" : ""}`}>{count}</span>}
            </button>
          ))}
          <div className="side-label">Reference</div>
          <button className="nav-item" aria-current={view === "docs" ? "page" : undefined} onClick={() => setView("docs")} title="How it works">
            <IconBook /><span className="label">How it works</span>
          </button>
        </nav>
        <div className="side-foot">
          <div className="theme-toggle" role="group" aria-label="Theme">
            {THEMES.map(({ id, label, Icon }) => (
              <button key={id} aria-pressed={pref === id} aria-label={label} title={label} onClick={() => setPref(id)}><Icon size={14} /></button>
            ))}
          </div>
          {overview && (
            <>
              <div className="who" title={overview.operator}><IconUser size={14} /><span>{overview.operator}</span></div>
              <div className="env" title={overview.scopes.join(", ")}>{overview.scopes.join(", ")}</div>
            </>
          )}
        </div>
      </aside>

      <div className="main">
        <header className="page-head">
          <div>
            <h1>{PAGES[view].title}</h1>
            <p className="sub">{PAGES[view].sub}</p>
          </div>
          <span className="spacer" />
          {overview?.backend === "memory" && <span className="demo-flag">Demo estate, offline</span>}
          {loadedAt && <span className="faint" style={{ fontSize: "var(--fs-xs)" }}>Updated {loadedAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>}
          <button className="btn" onClick={refresh} disabled={loading} aria-label="Refresh from Unity Gateway">
            <IconRefresh size={14} className={loading ? "spin" : undefined} />{loading ? "Refreshing" : "Refresh"}
          </button>
        </header>
        <main className="content">
          {error && <div style={{ marginBottom: 14 }}><ErrorBanner message={`Could not load from Unity Gateway. ${error}`} /></div>}
          {view === "agents" && <AgentsView agents={agents} ledger={ledger} names={names} onChanged={refresh} />}
          {view === "resources" && <ResourcesView resources={resources} names={names} onChanged={refresh} />}
          {view === "ledger" && <LedgerView records={ledger} names={names} onChanged={refresh} />}
          {view === "docs" && <DocsView overview={overview} />}
        </main>
      </div>
    </div>
  );
}
