import { type ReactNode } from "react";
import type { LiveStats } from "@/lib/live-stats";
import {
  type ExecEndConfig, type HourSetsReport, type StageGridConfig, type StageName, END_WINDOWS, END_PAUSES, END_NEXTS, LONG_COUNTS, BASE_SHORT_COUNTS, SHORT_COUNTS, LATE_SHORT_COUNTS, LAST_COUNTS,
  SIGN_MODES, LONG_MODES, STAGE_ORDER, STAGE_LABEL, stageGridOf, postStageEvidence,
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
          <p className="text-xs text-muted">
            Every enabled combination gets its own Set at each stage. The Long, Short and Last blocks use distinct earlier closes.
            Each block uses its minimum or Auto PF. Negative blocks divide losses by gains. The full window must also meet its positive PF floor.
            Base Short evaluates 6, 9, 12 and 15 samples; Exec ends with the independent Short-20 gate by default.
          </p>
          <div className="grid gap-3 md:grid-cols-2">
            {STAGE_ORDER.map((stage) => {
              const options = value[stage];
              return (
                <section key={stage} className="space-y-2 rounded-md border border-border p-3">
                  <h3 className="text-sm font-medium">{STAGE_LABEL[stage]}</h3>
                  {stage === "base"
                    ? <Choices<number> label="Long" choices={LONG_COUNTS} values={value.base.long} onChange={(long) => changeStage(stage, { long })} />
                    : <Choices label="Long" choices={LONG_MODES} values={value[stage].longModes} onChange={(longModes) => changeStage(stage, { longModes })} display={(mode) => mode === "inherit" ? "Inherit Base Long" : "Without Long"} />}
                  <Choices<number> label="Short" choices={stage === "base" ? BASE_SHORT_COUNTS : stage === "real" || stage === "exec" ? LATE_SHORT_COUNTS : SHORT_COUNTS} values={options.short} onChange={(short) => changeStage(stage, { short })} />
                  <Choices label="Short sign" choices={options.short.some((n) => n <= 12) ? SIGN_MODES : ["positive"] as const} values={options.shortModes} onChange={(shortModes) => changeStage(stage, { shortModes })} display={signLabel} />
                  <Choices<number> label="Last" choices={LAST_COUNTS} values={options.last} onChange={(last) => changeStage(stage, { last })} />
                  <Choices label="Last sign" choices={SIGN_MODES} values={options.lastModes} onChange={(lastModes) => changeStage(stage, { lastModes })} display={signLabel} />
                </section>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}

export function ExecEndSettings({ all, value, onAll, onChange }: {
  all: boolean;
  value: ExecEndConfig;
  onAll: (value: boolean) => void;
  onChange: (value: ExecEndConfig) => void;
}) {
  return (
    <section className="mt-3 space-y-2 rounded-md border border-border p-3" aria-label="Exec orders">
      <label className="flex items-center gap-2 text-sm font-medium">
        <input type="checkbox" checked={all} onChange={(e) => onAll(e.target.checked)} />
        Every validated Exec Set opens its own order
      </label>
      <p className="text-xs text-muted">
        Live mirrors them all: each Set keeps its own quantity, stop, target and time exit, at full size. Many Sets on one signal multiply the risk on that symbol. Off: only the best Set of a signal opens.
      </p>
      {all && (
        <>
          <label className="flex items-center gap-2 text-sm font-medium">
            <input type="checkbox" checked={value.enabled} onChange={(e) => onChange({ ...value, enabled: e.target.checked })} />
            End last N, Pause and Next lanes
          </label>
          {value.enabled && (
            <>
              <p className="text-xs text-muted">
                End: the newest N Exec results must reach the Set&apos;s minimum PF. Pause: after a failed End the next results are not judged. Next: a passed End opens the lane for the next positions.
                All {value.windows.length * value.pause.length * value.next.length} combinations run in parallel; every open one is an order of its own.
              </p>
              <Choices<number> label="End last N" choices={END_WINDOWS} values={value.windows} onChange={(windows) => onChange({ ...value, windows })} />
              <Choices<number> label="Pause" choices={END_PAUSES} values={value.pause} onChange={(pause) => onChange({ ...value, pause })} />
              <Choices<number> label="Next" choices={END_NEXTS} values={value.next} onChange={(next) => onChange({ ...value, next })} />
            </>
          )}
        </>
      )}
    </section>
  );
}

function pfText(row?: { pf: number | null; gain: number; loss: number }) {
  if (!row) return "—";
  return row.pf?.toFixed(2) ?? (row.gain > 0 && row.loss === 0 ? "No losses" : "—");
}

function signLabel(mode: string) {
  return mode === "positive" ? "Positive" : "Negative";
}

const count = new Intl.NumberFormat();

export function HourSetsPanel({ report }: { report?: HourSetsReport }) {
  if (!report?.enabled) return null;
  return (
    <section className="space-y-3 rounded-md border border-border bg-surface p-4" aria-label="Volume-shock Sets">
      <div>
        <h2 className="text-sm font-semibold">Volume-shock Sets · hourly candles</h2>
        <p className="text-xs text-muted">
          {report.stages?.length
            ? `${count.format(report.sets ?? 0)} Sets · ${count.format(report.symbols ?? 0)} symbols · ${count.format(report.open ?? 0)} paper orders open`
            : `Loading: ${report.phase}`}
        </p>
      </div>
      {!!report.stages?.length && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-muted">
                <tr>
                  {["Stage", "Sets passing", "Orders", "PF", "Next stage asks"].map((label, i) => (
                    <th key={label} scope="col" className={i ? "px-2 pb-2 text-right font-medium" : "pb-2 font-medium"}>{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="font-mono">
                {report.stages.map((row) => (
                  <tr key={row.stage} className="border-t border-border">
                    <th scope="row" className="py-2 font-medium">{STAGE_LABEL[row.stage as StageName] ?? row.stage}</th>
                    <td className="px-2 text-right">{row.passing == null ? "—" : `${count.format(row.passing)} / ${count.format(report.sets ?? 0)}`}</td>
                    <td className="px-2 text-right">{count.format(row.orders)}</td>
                    <td className="px-2 text-right">{row.orders ? row.pf.toFixed(2) : "—"}</td>
                    <td className="px-2 text-right">{row.lanes?.join(" or ") ?? "Live opens them"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {report.block && (
            <p className="text-xs">
              Block add at {report.block.at} stops in favour · {count.format(report.block.adds)} adds, PF {report.block.pf.toFixed(2)} · Exec with adds PF {report.block.with.toFixed(2)}
            </p>
          )}
          <p className="text-xs text-muted">
            Paper results after costs over the loaded history{!!report.hours && ` · ${((100 * (report.hoursPositive ?? 0)) / report.hours).toFixed(1)}% of ${count.format(report.hours)} hours with closed Exec orders were positive`}.
          </p>
        </>
      )}
    </section>
  );
}

export function StageGridPanel({ live }: { live?: LiveStats | null }) {
  const grid = live?.sets?.stageGrid;
  if (!grid) return null;
  const executed = live.execution?.exec ?? live.execStage;
  return (
    <section className="space-y-3 rounded-md border border-border bg-surface p-4" aria-label="Independent Last-N stages">
      <div>
        <h2 className="text-sm font-semibold">Base → Main → Real → Exec → Live</h2>
        <p className="text-xs text-muted">{count.format(grid.baseSets)} Base Sets · sample coverage among reached lanes</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[37rem] text-left text-xs">
          <thead className="text-muted">
            <tr>
              {["Stage", "Sets passed", "Lanes validated", "Full samples", "Stage orders", "Stage PF", "Validated orders", "Validated window PF", "Post-stage orders", "Post-stage PF"].map((label, i) => (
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
                  <td className="px-2 text-right">{row.sets == null ? "—" : `${count.format(row.setsPassed ?? 0)} / ${count.format(row.sets)}`}</td>
                  <td className="px-2 text-right">
                    {count.format(row.qualified)} / {count.format(row.evaluated)}
                    {row.negativeShort != null && row.negativeLast != null && (
                      <div className="whitespace-nowrap text-[10px] text-muted">
                        {count.format(row.negativeShort)} Short− · {count.format(row.negativeLast)} Last−
                      </div>
                    )}
                  </td>
                  <td className="px-2 text-right">{count.format(row.sampleFull)} · {row.evaluated ? `${row.samplePct.toFixed(1)}%` : "—"}</td>
                  <td className="px-2 text-right">{row.all ? count.format(row.all.orders) : "—"}</td>
                  <td className="px-2 text-right">{pfText(row.all)}</td>
                  <td className="px-2 text-right">{count.format(row.orders)}</td>
                  <td className="px-2 text-right">{pfText(row)}</td>
                  <td className="px-2 text-right">{post ? count.format(post.orders) : "—"}</td>
                  <td className="px-2 text-right">{pfText(post)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {grid.postStages && <p className="text-xs text-muted">Stage PF reads every order of the Sets that reached the stage, validated or not. Post-stage PF uses closed paper positions. Base includes each validated close once per Set. Main, Real and Exec follow each Set’s selected path.</p>}
      {executed && (
        <p className="text-xs text-muted">
          Live mirrors Exec{live.execution?.mirror && ` · ${count.format(live.execution.mirror.mirrored)} mirrored, ${count.format(live.execution.mirror.notMirrored)} not mirrored`} · {count.format(executed.activePositions)} active positions · {count.format(executed.activeFilledOrders)} filled orders on active positions
          {executed.activeControlOrders != null && ` · ${count.format(executed.activeControlOrders)} live controls`}
          {" · "}{count.format(executed.closedFilledOrders)} filled orders on closed positions · {executed.orders == null || !executed.orders ? "Exec PF awaiting settled positions" : executed.noLoss ? `Exec PF no losses (${executed.orders} closed positions)` : `Exec PF ${executed.pf?.toFixed(2) ?? "—"} (${executed.orders} closed positions)`}
          {!!executed.cashOrders && ` · Cash PF ${executed.cashNoLoss ? "no losses" : executed.cashPf?.toFixed(2) ?? "—"}`}
          {!!executed.reportedFundingUsdt && ` including ${executed.reportedFundingUsdt.toFixed(4)} USDT reported funding`}
          {!!executed.unverifiedPositions && ` · ${executed.unverifiedPositions} closed positions awaiting verified returns`}
        </p>
      )}
    </section>
  );
}
