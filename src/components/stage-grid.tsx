import { type ReactNode } from "react";
import type { LiveStats } from "@/lib/live-stats";
import {
  type StageGridConfig, type StageName, BASE_SHORT_COUNTS, SHORT_COUNTS, LATE_SHORT_COUNTS, EXEC_SHORT_COUNTS, LAST_COUNTS,
  SIGN_MODES, LONG_MODES, STAGE_PROFILES, STAGE_ORDER, STAGE_LABEL, stageGridOf, postStageEvidence,
} from "@/lib/stage-grid";

function Choices<T extends string | number>({ label, choices, values, onChange, display }: {
  label: string;
  choices: readonly T[];
  values: readonly T[];
  onChange: (values: T[]) => void;
  display?: (choice: T) => ReactNode;
}) {
  return (
    <fieldset className="space-y-1">
      <legend className="text-xs font-medium text-muted">{label}</legend>
      <div className="flex flex-wrap gap-1">
        {choices.map((choice) => {
          const selected = values.includes(choice);
          return (
            <label key={choice} className={`flex items-center gap-1.5 rounded border px-2 py-1 text-xs ${selected ? "border-primary/40 text-foreground" : "border-border text-muted"}`}>
              <input
                type="checkbox"
                checked={selected}
                disabled={selected && values.length === 1}
                onChange={() => onChange(selected ? values.filter((v) => v !== choice) : [...values, choice])}
              />
              {display?.(choice) ?? choice}
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

export function StageGridSettings({ value, onChange }: {
  value: StageGridConfig;
  onChange: (value: StageGridConfig) => void;
}) {
  const changeStage = (stage: StageName, update: Record<string, unknown>) =>
    onChange(stageGridOf({ ...value, [stage]: { ...value[stage], ...update } }));
  return (
    <div className="space-y-3">
      <label className="flex items-center gap-2 text-sm font-medium">
        <input type="checkbox" checked={value.enabled} onChange={(e) => onChange({ ...value, enabled: e.target.checked })} />
        Use independent Last-N lanes through Exec
      </label>
      {value.enabled && (
        <>
          <label className="flex items-start gap-2 text-xs">
            <input type="checkbox" checked={value.continuous}
              onChange={e => onChange({...value,continuous:e.target.checked})} />
            Recheck open paper positions as earlier positions settle. Each stage inherits the parent position once.
          </label>
          <fieldset className="space-y-2 rounded-md border border-border p-3">
            <legend>Additional parallel stage profiles</legend>
            {STAGE_PROFILES.map(name => (
              <label key={name} className="flex items-start gap-2 text-xs">
                <input type="checkbox" checked={value.parallel.includes(name)}
                  onChange={e => onChange({...value,parallel:e.target.checked
                    ? [...value.parallel,name] : value.parallel.filter(k => k!==name)})} />
                {name === "activity"
                  ? "Higher activity · 0.5 bp · 4 + 4 · Base Long 10 → Main Short 4 → Real Short 4 → Exec Short 5"
                  : "Stable-03# · cost score ≥ 1.27 on 12–15 closes · Base Long 12 → Main Short 4 → Real Short 4 → Exec Short 5"}
              </label>
            ))}
            <p className="text-xs text-muted">Each profile has its own Set per target. The controls below edit the primary profile. Shared order and risk limits still apply.</p>
          </fieldset>
          <p className="text-xs text-muted">
            Every enabled combination gets its own Set at each stage. The Long, Short and Last blocks use distinct earlier closes.
            Each block uses its minimum or Auto PF. Negative blocks divide losses by gains. The full window must also meet its positive PF floor.
            Zero disables a block. Long-only lanes use the inherited Long and still require the total PF floor.
          </p>
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={value.stress2bp} onChange={(e) => onChange({...value,stress2bp:e.target.checked})} />
            Stress positive PF checks with extra cost per closed position
          </label>
          <label className="flex items-center gap-2 text-xs">
            Additional basis points
            <select className="rounded border border-border bg-surface p-1" disabled={!value.stress2bp}
              value={value.stressBps} onChange={(e) => onChange({...value,stressBps:Number(e.target.value)})}>
              {[0.5,1,1.5,2].map(n => <option key={n} value={n}>{n} bp</option>)}
            </select>
            Reported results use the original costs.
          </label>
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={value.mainHalves} onChange={(e) => onChange({...value,mainHalves:e.target.checked})} />
            Require two consecutive profitable groups of settled Base trades before Main
          </label>
          <label className="flex items-center gap-2 text-xs">
            Positions per group
            <select className="rounded border border-border bg-surface p-1" disabled={!value.mainHalves}
              value={value.mainHalfSize} onChange={(e) => onChange({...value,mainHalfSize:Number(e.target.value)})}>
              {[2,3,4,5].map(n => <option key={n} value={n}>{n}</option>)}
            </select>
            {value.mainHalves && <span>Requires {2*value.mainHalfSize} prior Base closes{value.stress2bp ? " after extra costs" : ""}.</span>}
          </label>
          <div className="grid gap-3 md:grid-cols-2">
            {STAGE_ORDER.map((stage) => {
              const options = value[stage];
              return (
                <section key={stage} className="space-y-2 rounded-md border border-border p-3">
                  <h3 className="text-sm font-medium">{STAGE_LABEL[stage]}</h3>
                  {stage === "base"
                    ? <Choices<number> label="Long" choices={[0,10,12,20,30,40,50]} values={value.base.long} onChange={(long) => changeStage(stage, { long })} />
                    : <Choices label="Long" choices={LONG_MODES} values={value[stage].longModes} onChange={(longModes) => changeStage(stage, { longModes })} display={(mode) => mode === "inherit" ? "Inherit Base Long" : "Without Long"} />}
                  <label className="flex items-center gap-2 text-xs">
                    <input type="checkbox" checked={options.longOnly} onChange={(e) => changeStage(stage, {longOnly:e.target.checked})} />
                    Add Long / 0 / 0 for each active Long
                  </label>
                  <Choices<number> label="Short" choices={[0,...(stage === "base" ? BASE_SHORT_COUNTS : stage === "exec" ? EXEC_SHORT_COUNTS : stage === "real" ? LATE_SHORT_COUNTS : SHORT_COUNTS)]} values={options.short} onChange={(short) => changeStage(stage, { short })} />
                  {options.short.some(Boolean) && <Choices label="Short sign" choices={SIGN_MODES} values={options.shortModes} onChange={(shortModes) => changeStage(stage, { shortModes })} display={signLabel} />}
                  <Choices<number> label="Last" choices={[0,...LAST_COUNTS,6]} values={options.last} onChange={(last) => changeStage(stage, { last })} />
                  {options.last.some(Boolean) && <Choices label="Last sign" choices={SIGN_MODES} values={options.lastModes} onChange={(lastModes) => changeStage(stage, { lastModes })} display={signLabel} />}
                </section>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}

function signLabel(mode: string) {
  return mode === "positive" ? "Positive" : "Negative";
}

const count = new Intl.NumberFormat();

export function StageGridPanel({ live }: { live?: LiveStats | null }) {
  const grid = live?.sets?.stageGrid;
  if (!grid) return null;
  const core = live.execution?.coreResults;
  const executed = live.execution?.exec ?? live.execStage;
  return (
    <section className="space-y-3 rounded-md border border-border bg-surface p-4" aria-label="Independent Last-N stages">
      <div>
        <h2 className="text-sm font-semibold">Base → Main → Real → Exec → Live</h2>
        {grid.profiles && <p className="text-xs">{Object.entries(grid.profiles).map(([k,n]) => k+" "+count.format(n)).join(" · ")}</p>}
        <p className="text-xs text-muted">{count.format(grid.baseSets)} Base Sets · sample coverage among reached lanes. Each lane counts its own slots. The same close may support several lanes.</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[37rem] text-left text-xs">
          <thead className="text-muted">
            <tr>
              {["Stage", "Valid / reached Sets", "Open paper positions", "Configured lanes", "Reached", "Full samples", "Usable slots / requested", "Most usable in one lane", "Fewest missing", "Qualified", "Window orders", "Window PF", "Post-stage closes", "Post-stage paper PF"].map((label, i) => (
                <th key={label} scope="col" className={i ? "px-2 pb-2 text-right font-medium" : "pb-2 font-medium"}>{label}</th>
              ))}
            </tr>
          </thead>
          <tbody className="font-mono">
            {STAGE_ORDER.map((stage) => {
              const row = grid.stages[stage];
              const post = postStageEvidence(grid, stage);
              return (
                <tr key={stage} className="border-t border-border">
                  <th scope="row" className="py-2 font-medium">{STAGE_LABEL[stage]}</th>
                  <td className="px-2 text-right">{row.reachedSets == null ? "—" : count.format(row.validSets ?? 0)+" / "+count.format(row.reachedSets)}</td>
                  <td className="px-2 text-right">{row.openPositions == null ? "—" : count.format(row.openPositions)}</td>
                  <td className="px-2 text-right">{count.format(row.configured)}</td>
                  <td className="px-2 text-right">{count.format(row.evaluated)}</td>
                  <td className="px-2 text-right">{count.format(row.sampleFull)} · {row.evaluated ? `${row.samplePct.toFixed(1)}%` : "—"}</td>
                  <td className="px-2 text-right">{row.availableSlots != null && row.requestedSlots != null ? count.format(row.availableSlots) + " / " + count.format(row.requestedSlots) : "—"}</td>
                  <td className="px-2 text-right">{row.evaluated && row.maxUsable != null ? count.format(row.maxUsable) : "—"}</td>
                  <td className="px-2 text-right">{row.minMissing == null ? "—" : count.format(row.minMissing)}</td>
                  <td className="px-2 text-right">
                    {count.format(row.qualified)} · {row.evaluated ? (100*row.qualified/row.evaluated).toFixed(2)+"%" : "—"}
                    {row.negativeShort != null && row.negativeLast != null && (
                      <div className="whitespace-nowrap text-[10px] text-muted">
                        {count.format(row.negativeShort)} Short− · {count.format(row.negativeLast)} Last−
                      </div>
                    )}
                  </td>
                  <td className="px-2 text-right">{count.format(row.orders)}</td>
                  <td className="px-2 text-right">{row.pf?.toFixed(2) ?? (row.gain > 0 && row.loss === 0 ? "No losses" : "—")}</td>
                  <td className="px-2 text-right">{post ? count.format(post.orders) : "—"}</td>
                  <td className="px-2 text-right">{post?.pf?.toFixed(2) ?? (post && post.gain > 0 && post.loss === 0 ? "No losses" : "—")}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {grid.postStages && <p className="text-xs text-muted">Post-stage PF uses closed paper positions. Base includes each validated close once per Set. Main, Real and Exec follow each Set’s selected path.</p>}
      {executed && (
        <p className="text-xs text-muted">
          Live mirrors Exec · {count.format(executed.activePositions)} active positions · {count.format(executed.activeFilledOrders)} filled orders on active positions
          {executed.activeControlOrders != null && ` · ${count.format(executed.activeControlOrders)} live controls`}
          {" · "}{count.format(executed.closedFilledOrders)} filled orders on closed positions · {executed.orders == null || !executed.orders ? "Exec PF awaiting settled positions" : executed.noLoss ? `Exec PF no losses (${executed.orders} closed positions)` : `Exec PF ${executed.pf?.toFixed(2) ?? "—"} (${executed.orders} closed positions)`}
          {!!executed.cashOrders && ` · Cash PF ${executed.cashNoLoss ? "no losses" : executed.cashPf?.toFixed(2) ?? "—"}`}
          {!!executed.reportedFundingUsdt && ` including ${executed.reportedFundingUsdt.toFixed(4)} USDT reported funding`}
          {!!executed.unverifiedPositions && ` · ${executed.unverifiedPositions} closed positions awaiting verified returns`}
        </p>
      )}
      {core && (
        <details className="text-xs">
          <summary className="cursor-pointer font-medium">
            Core Results · {count.format(core.filter(r => r.qualified).length)} of {count.format(core.length)} lanes qualified
          </summary>
          <p className="my-2 text-muted">All verified Exec closes, including commissions and reported funding. Each lane needs at least 20 closed positions.</p>
          <div className="max-h-72 overflow-auto">
            <table className="w-full text-left tabular-nums">
              <thead><tr>{["Market", "Set", "Exec lane", "Closed", "Cash PF", "Minimum", "Status"].map(h => <th key={h} className="p-1">{h}</th>)}</tr></thead>
              <tbody>{core.map(r => (
                <tr key={JSON.stringify([r.setId, r.lane, r.symbol, r.side])} className="border-t border-border">
                  <td className="p-1 whitespace-nowrap">{r.symbol} {r.side}</td>
                  <td className="p-1">{r.setId}</td><td className="p-1">{r.lane}</td>
                  <td className="p-1">{count.format(r.closed)}</td>
                  <td className="p-1">{r.noLoss ? "No losses" : r.pf?.toFixed(3) ?? "—"}</td>
                  <td className="p-1">{r.minPF.toFixed(3)}</td>
                  <td className="p-1">{r.qualified ? "Qualified" : r.closed < 20 ? "Collecting" : "Below minimum"}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}
