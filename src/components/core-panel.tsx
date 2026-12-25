import type { LiveStats } from "@/lib/live-stats";

/** Live state of the strategy core: validated Sets, lanes and closed results. */
export function CorePanel({ stats }: { stats: LiveStats | null }) {
  const core = stats?.core;
  if (!core?.enabled) return null;
  const ev = core.eval;
  const live = core.live;
  const hour = core.hourSets;
  const facts: [string, string][] = [
    ["Open lots", String(core.openLots ?? 0)],
    ["Symbols", `${core.symbols ?? 0} · ${Math.round((core.stats?.warm ?? 0) * 100)}% warm`],
    ["1m–60m Sets", core.minuteSets === false ? "off" : ev ? `${ev.valid} used · ${ev.passed}/${ev.setsTotal} passed` : "first evaluation running"],
    ["Hourly Sets", !hour?.enabled ? "off" : hour.ready ? `${hour.sets} on ${hour.symbols} coins` : hour.error || "loading history"],
    ["Closed", live ? `${live.n} · win ${live.wr}%` : "0"],
    ["Profit / loss", live?.n ? live.pf.toFixed(2) : "—"],
    ["Net, after costs", live?.n ? `${live.netPct.toFixed(2)}%` : "—"],
    ["Orders", `${core.stats?.entries ?? 0} in · ${core.stats?.exits ?? 0} out · ${core.stats?.rejected ?? 0} rejected`],
    ["Skipped (foreign)", String(core.stats?.foreign ?? 0)],
  ];
  return (
    <section className="space-y-4 rounded-radius border border-border bg-surface p-4">
      <div>
        <h2 className="text-sm font-medium tracking-wide text-muted uppercase">Strategy core · live</h2>
        {core.stats?.lastError ? <p className="mt-1 break-all text-sm text-muted">Last error: {core.stats.lastError}</p> : null}
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {facts.map(([k, v]) => (
          <div key={k} className="rounded-lg border border-border bg-bg2 px-3 py-2">
            <div className="font-mono text-xs text-muted">{k}</div>
            <div className="mt-0.5 text-sm">{v}</div>
          </div>
        ))}
      </div>
      {hour?.enabled && hour.stages.length ? (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="font-mono text-xs text-muted">
              <tr>
                {["Hourly stage", "Sets", "Orders", "PF", "Passing now"].map((h) => (
                  <th key={h} className="pb-2 font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {hour.stages.map((s) => (
                <tr key={s.stage} className="border-t border-border font-mono">
                  <td className="py-1.5 pr-3 capitalize">{s.stage}</td>
                  <td className="py-1.5 pr-3">{s.sets}</td>
                  <td className="py-1.5 pr-3">{s.orders}</td>
                  <td className="py-1.5 pr-3">{s.pf.toFixed(2)}</td>
                  <td className="py-1.5">{s.passing ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1 text-xs text-muted">Replayed on past hourly candles, not traded results. Forward results are the closed figures above.</p>
        </div>
      ) : null}
      {ev?.stages ? (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="font-mono text-xs text-muted">
              <tr>
                <th className="pb-2 font-medium">Range</th>
                {["Base", "Main", "Real", "Exec"].map((h) => (
                  <th key={h} className="pb-2 font-medium">{h} · Sets / avg PF</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {Object.entries(ev.stages).map(([name, row]) => (
                <tr key={name} className="border-t border-border font-mono">
                  <td className="py-1.5 pr-3 capitalize">{name}</td>
                  {(["base", "main", "real", "exec"] as const).map((k) => (
                    <td key={k} className="py-1.5 pr-3">{row[k].sets} / {row[k].sets ? row[k].pf.toFixed(2) : "—"}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1 text-xs text-muted">Stage PF is measured on the history used to select the Sets. Forward results are the closed figures above.</p>
        </div>
      ) : null}
      {ev?.auto && Object.keys(ev.auto).length ? (
        <div>
          <div className="font-mono text-xs text-muted">Automatic PF floor per TP step · floor → forward PF</div>
          <div className="mt-1 grid gap-2 sm:grid-cols-3 lg:grid-cols-5">
            {Object.entries(ev.auto).map(([step, a]) => (
              <div key={step} className="rounded-lg border border-border bg-bg2 px-3 py-1.5 font-mono text-sm">
                step {step}: {a.on ? `${a.floor} on last ${a.samples} → ${a.pf.toFixed(2)}` : `off (${a.pf.toFixed(2)})`}
              </div>
            ))}
          </div>
        </div>
      ) : null}
      {ev ? (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="font-mono text-xs text-muted">
              <tr>
                <th className="pb-2 font-medium">Set</th>
                <th className="pb-2 font-medium">Closes</th>
                <th className="pb-2 font-medium">PF long</th>
                <th className="pb-2 font-medium">Last-N ratios</th>
              </tr>
            </thead>
            <tbody>
              {ev.rows.map((r) => (
                <tr key={r.id} className="border-t border-border font-mono">
                  <td className="py-1.5 pr-3">{r.id}</td>
                  <td className="py-1.5 pr-3">{r.n}</td>
                  <td className="py-1.5 pr-3">{r.pf_long.toFixed(2)}</td>
                  <td className="py-1.5">{Object.values(r.windows).map((v) => v.toFixed(2)).join(" · ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
