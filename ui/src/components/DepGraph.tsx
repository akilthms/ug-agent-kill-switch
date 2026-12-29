import type { Agent, Resource } from "../api";
import { AGENT_KIND, RESOURCE_KIND, leaf, principalLabel } from "../lib/format";
import { StateGlyph } from "../lib/icons";
import { Lvl } from "./common";

type Names = Record<string, string | null> | undefined;

const W = 184, H = 56, GAP_X = 48, GAP_Y = 14;
const START = "__agent__";

interface Node { key: string; col: number; row: number; res?: Resource }

/** Layout only: places the agent's dependency graph in columns by hops from the agent, left to right. */
function layout(agent: Agent) {
  const byKey = new Map(agent.resources.map((r) => [r.key, r]));
  const start = agent.root && byKey.has(agent.root) ? agent.root : START;
  const out = new Map<string, string[]>();
  agent.resources.forEach((r) => out.set(r.key, r.depends_on.filter((d) => byKey.has(d) && d !== r.key)));
  const targets = new Set([...out.values()].flat());
  const tops = agent.resources.map((r) => r.key).filter((k) => k !== start && !targets.has(k));
  out.set(start, [...new Set([...(out.get(start) ?? []), ...tops])]);

  // longest path from the start keeps every edge pointing right
  const depth = new Map<string, number>([[start, 0]]);
  for (let pass = 0; pass < byKey.size + 1; pass++) {
    let changed = false;
    for (const [from, tos] of out) {
      const d = depth.get(from);
      if (d === undefined) continue;
      for (const to of tos) if ((depth.get(to) ?? -1) < d + 1) { depth.set(to, d + 1); changed = true; }
    }
    if (!changed) break;
  }
  agent.resources.forEach((r) => { if (!depth.has(r.key)) depth.set(r.key, 1); });

  const cols: string[][] = [];
  depth.forEach((d, k) => { (cols[d] ??= []).push(k); });
  const rowOf = new Map<string, number>();
  cols.forEach((keys, c) => {
    const parentRow = (k: string) => {
      const ps = [...out].filter(([, tos]) => tos.includes(k)).map(([p]) => rowOf.get(p) ?? 0);
      return ps.length ? ps.reduce((a, b) => a + b, 0) / ps.length : 0;
    };
    keys.sort((a, b) => (c === 0 ? 0 : parentRow(a) - parentRow(b))
      || (byKey.get(b)?.level ?? 0) - (byKey.get(a)?.level ?? 0) || a.localeCompare(b));
    keys.forEach((k, i) => rowOf.set(k, i));
  });

  const tallest = Math.max(...cols.map((c) => c.length));
  const nodes: Node[] = [];
  const pos = new Map<string, { x: number; y: number }>();
  cols.forEach((keys, c) => {
    const offset = ((tallest - keys.length) * (H + GAP_Y)) / 2;
    keys.forEach((k, r) => {
      nodes.push({ key: k, col: c, row: r, res: byKey.get(k) });
      pos.set(k, { x: c * (W + GAP_X), y: offset + r * (H + GAP_Y) });
    });
  });
  const edges = [...out].flatMap(([from, tos]) => tos.filter((t) => pos.has(t) && pos.has(from)).map((to) => ({ from, to })));
  return { nodes, edges, pos, width: cols.length * W + (cols.length - 1) * GAP_X, height: tallest * H + (tallest - 1) * GAP_Y };
}

export function DepGraph({ agent, names }: { agent: Agent; names: Names }) {
  const { nodes, edges, pos, width, height } = layout(agent);
  const offKey = (k: string) => agent.resources.find((r) => r.key === k)?.state === "OFF";
  return (
    <section aria-label="Dependency graph">
      <div className="section-title">What this agent calls, left to right</div>
      <div className="depgraph-scroll">
        <div className="depgraph" style={{ width, height }}>
          <svg width={width} height={height} aria-hidden="true">
            {edges.map(({ from, to }) => {
              const a = pos.get(from)!, b = pos.get(to)!;
              const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2, mx = (x1 + x2) / 2;
              return <path key={`${from}>${to}`} d={`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2 - 6},${y2}`}
                className={offKey(to) ? "edge off" : "edge"} markerEnd={`url(#${offKey(to) ? "arrow-off" : "arrow"})`} />;
            })}
            <defs>
              <marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
                <path d="M0,0 L8,4 L0,8 Z" className="arrowhead" /></marker>
              <marker id="arrow-off" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
                <path d="M0,0 L8,4 L0,8 Z" className="arrowhead off" /></marker>
            </defs>
          </svg>
          {nodes.map((n) => {
            const p = pos.get(n.key)!;
            const r = n.res;
            if (!r) {
              return (
                <div key={n.key} className={`gnode start ${agent.state}`} style={{ left: p.x, top: p.y, width: W, height: H }}>
                  <div className="gname mono" title={agent.name}>{agent.name}</div>
                  <div className="gsub"><span className={`state ${agent.state}`}><StateGlyph state={agent.state} size={8} /></span>
                    {AGENT_KIND[agent.kind] ?? agent.kind}{agent.principals[0] && ` · as ${principalLabel(agent.principals[0], names)}`}</div>
                </div>
              );
            }
            const name = r.kind === "SERVICE_PRINCIPAL" ? principalLabel(r.name, names) : leaf(r.name);
            return (
              <div key={n.key} className={`gnode ${r.state} ${n.key === agent.root ? "start" : ""}`} style={{ left: p.x, top: p.y, width: W, height: H }}
                title={`${RESOURCE_KIND[r.kind] ?? r.kind} ${r.name}`}>
                <div className="gname"><Lvl level={r.level} /><span className="mono">{name}</span></div>
                <div className="gsub"><span className={`state ${r.state}`}><StateGlyph state={r.state} size={8} /></span>{RESOURCE_KIND[r.kind] ?? r.kind}</div>
              </div>
            );
          })}
        </div>
      </div>
      <p className="faint" style={{ fontSize: "var(--fs-xs)", marginTop: 8 }}>
        Each node shows its kill level. A dashed red edge leads to something switched off.
      </p>
    </section>
  );
}
