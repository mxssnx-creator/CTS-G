import { type ReactNode } from "react";
import type { LiveStats } from "@/lib/live-stats";
import {
  type ExecEndConfig, type HourLane, type HourPath, type HourRound, type HourSetsConfig, type HourSetsReport, HOUR_BROAD_PATHS, HOUR_FRAMES, type HourFrame, hourFlashOf, hourFrameSeconds, hourFrameStart, hourLabel, HOUR_SCOPES, HOUR_SCOPE_LABEL, HOUR_STAGES,
  hourBlockMode, hourOverallOn, hourAxisOn, hourHalfStep, hourRelateMode, relateRun, relateLeast, withRelateRun, HOUR_AGAIN, HOUR_AXIS, HOUR_BLOCK_AUTO, HOUR_BLOCK_COUNTS, hourBlockSteps, HOUR_FAR, HOUR_LOCK, HOUR_PARTIES, HOUR_RUN, HOUR_RUSH, HOUR_RELATE_BACK, HOUR_WINDOWS, hourWindowsText, type HourAxis, type HourBlock, type HourRelate, hourCapsOf, hourCapsText, hourPretest, hourFloorOf, HOUR_FLOOR_BY, hourPathsOf, hourPathsPatch, hourRangeMode, hourRangeModePatch, type HourRangeMode, hourRangesOf, hourRangeToggled, HOUR_GROUPS, HOUR_KINDS, HOUR_RANGES, type StageGridConfig, type StageName, END_WINDOWS, END_PAUSES, END_NEXTS, LONG_COUNTS, BASE_SHORT_COUNTS, SHORT_COUNTS, LATE_SHORT_COUNTS, LAST_COUNTS, hourPartOn, HOUR_ACTIVE, HOUR_CONFIRM, HOUR_DCA, HOUR_HALF, HOUR_LANES, HOUR_MAJORITY, type HourMajority, type HourLanes, type HourActive, type HourConfirm, type HourDca, type HourHalf, hourReboundOf,
  EXEC_SHORT_COUNTS, STAGE_PROFILES, SIGN_MODES, LONG_MODES, STAGE_ORDER, STAGE_LABEL, stageGridOf, postStageEvidence,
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
  const chains = [report.stages ?? [], ...(report.paths ?? [])];
  return (
    <section className="space-y-3 rounded-md border border-border bg-surface p-4" aria-label={`Volume-shock Sets on ${hourLabel(report.tf)}`}>
      <div>
        <h2 className="text-sm font-semibold">Volume-shock Sets · {hourLabel(report.tf)}</h2>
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
                  {["Stage", "Passing", "Orders", "PF", "Next stage asks"].map((label, i) => (
                    <th key={label} scope="col" className={i ? "px-2 pb-2 text-right font-medium" : "pb-2 font-medium"}>{label}</th>
                  ))}
                </tr>
              </thead>
              {chains.map((stages, k) => (
                <tbody key={k} className="font-mono">
                  {chains.length > 1 && (
                    <tr className="border-t border-border"><th scope="rowgroup" colSpan={5} className="pt-3 font-sans font-medium text-muted">Path {k + 1}</th></tr>
                  )}
                  {stages.map((row) => (
                    <tr key={row.stage} className="border-t border-border">
                      <th scope="row" className="py-2 font-medium">{row.stage === "end" ? "End" : STAGE_LABEL[row.stage as StageName] ?? row.stage}</th>
                      <td className="px-2 text-right">{row.passing == null ? "—" : count.format(row.passing)}</td>
                      <td className="px-2 text-right">{count.format(row.orders)}</td>
                      <td className="px-2 text-right">{row.orders ? row.pf.toFixed(2) : "—"}</td>
                      <td className="px-2 text-right">{row.lanes?.join(" or ") ?? "Live opens them"}</td>
                    </tr>
                  ))}
                </tbody>
              ))}
            </table>
          </div>
          {report.exec && <p className="text-xs">All paths together · {count.format(report.exec.orders)} Exec orders, PF {report.exec.pf.toFixed(2)}</p>}
          {report.groups && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-muted">
                  <tr>{["Group", "Sets", "Sets in Main", "Base PF", "Main PF", "Exec orders", "Exec PF"].map((label, i) => <th key={label} scope="col" className={i ? "px-2 pb-2 text-right font-medium" : "pb-2 font-medium"}>{label}</th>)}</tr>
                </thead>
                <tbody className="font-mono">
                  {Object.entries(report.groups).map(([name, g]) => (
                    <tr key={name} className="border-t border-border">
                      <th scope="row" className="py-2 font-sans font-medium">{HOUR_GROUPS[name as keyof typeof HOUR_GROUPS] ?? name}</th>
                      {[count.format(g.sets), count.format(g.main.sets), g.base.pf.toFixed(2), g.main.orders ? g.main.pf.toFixed(2) : "—", count.format(g.exec.orders), g.exec.orders ? g.exec.pf.toFixed(2) : "—"]
                        .map((text, i) => <td key={i} className="px-2 text-right">{text}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {report.pretest && (
            <p className="text-xs">
              Pre-test over {report.pretest.days} days, PF at least {report.pretest.atLeast} · {count.format(report.pretest.off.length)} of {count.format(report.pretest.configs)} indications by direction on paper only today
              {report.pretest.off.length > 0 && <span className="text-muted"> · {report.pretest.off.map((x) => x.replace(/^hour-/, "")).join(", ")}</span>}
            </p>
          )}
          {report.autoPf?.map((row) => (
            <p key={row.group} className="text-xs" data-testid="hour-auto-pf">
              Auto minimum PF, {row.group}: last {row.last} by {row.by.join(", ")}, {row.need} must agree · opened {count.format(row.orders)}, PF {row.pf.toFixed(2)} · kept on paper {count.format(row.paper)}, PF {row.pfPaper.toFixed(2)}
              <span className="text-muted"> · learned: {Object.entries(row.chosen).map(([name, x]) => `${name} ${x.least.map((n, k) => (n ? `${n} from ${row.floors[k]}` : "")).filter(Boolean).join(", ") || "nothing proven"}${x.default ? `, ${x.default} on the default` : ""}${x.capped ? ` (${x.capped} up to a highest PF)` : ""}`).join(" · ")}</span>
            </p>
          ))}
          {report.block && (
            <p className="text-xs">
              {report.block.sizes ? "Block adds, every size on its own" : `Block add at ${report.block.at} stops in favour`} · {count.format(report.block.adds)} adds, PF {report.block.pf.toFixed(2)} · Exec with adds PF {report.block.with.toFixed(2)}
            </p>
          )}
          {report.block?.sizes?.map((row) => (
            <p key={row.at} className="text-xs text-muted">
              {row.at} stops in favour, {row.ratio} of a volume · followed {count.format(row.followed)} times, PF {row.pfPaper.toFixed(2)} · made {count.format(row.adds)}, PF {row.pf.toFixed(2)} ·
              working now: {Object.entries(row.works).map(([name, [good, all]]) => `${name} ${good}/${all}`).join(", ")}{row.windows ? ` · judged by last ${hourWindowsText(row.windows)}` : ""}
            </p>
          ))}
          {report.block?.active && (
            <p className="text-xs text-muted">Block -Active, from {report.block.active.from} lost adds of its {report.block.active.by} in a row · {count.format(report.block.active.adds)} adds enlarged, PF of the volume on top {report.block.active.pf.toFixed(2)}</p>
          )}
          {report.dca?.sizes.map((row) => (
            <p key={row.at} className="text-xs text-muted" data-testid="hour-dca">
              DCA {row.at} stops against the order, {row.ratio} of a volume · followed {count.format(row.followed)} times, PF {row.pfPaper.toFixed(2)} · made {count.format(row.adds)}, PF {row.pf.toFixed(2)} ·
              working now: {Object.entries(row.works).map(([name, [good, all]]) => `${name} ${good}/${all}`).join(", ")}
            </p>
          ))}
          {report.confirm && (
            <p className="text-xs" data-testid="hour-confirm">Traded after confirmation: {count.format(report.confirm.opened)} of {count.format(report.confirm.signals)} signals that passed every stage · {count.format(report.confirm.closed)} closed, PF with their adds {report.confirm.pf.toFixed(2)}</p>
          )}
          {report.relate && (
            <p className="text-xs" data-testid="hour-raises">
              Relate, Block -Overall and even volumes: {count.format(report.relate.raised)} of {count.format(report.relate.orders)} orders raised · PF {report.relate.pf.toFixed(2)} with, {report.relate.pfPlain.toFixed(2)} without ·
              net {report.relate.net.toFixed(1)} % with, {report.relate.netPlain.toFixed(1)} % without
            </p>
          )}
          {report.relate?.back && (
            <details className="text-xs">
              <summary>Relate -Overall: {report.relate.back.length} procedures (relation x Active){report.relate.raises === false ? ", followed only" : ""}</summary>
              {report.relate.back.map((row) => (
                <p key={`${row.relation}${row.active}`}>
                  {row.relation} · Active {row.active} · {count.format(row.groups)} groups, {count.format(row.works)} working · asked for more on {count.format(row.raised)} orders, PF of that part {row.pf.toFixed(2)}
                </p>
              ))}
            </details>
          )}
          {report.auto && Object.keys(report.auto).length > 0 && (
            <details className="text-xs">
              <summary>Auto lanes at Base, chosen for today</summary>
              {Object.entries(report.auto).map(([group, lanes]) => <p key={group}>{group} · {lanes.length ? lanes.join(" | ") : "none reaches the PF in both halves"}</p>)}
            </details>
          )}
          {report.axis && (
            <details className="text-xs" data-testid="hour-axis">
              <summary>Axis: {report.axis.orders} orders with a partial of {report.axis.ratio}, PF of the partials {report.axis.pf.toFixed(2)}, net {report.axis.net.toFixed(1)} %</summary>
              {report.axis.lanes.map((row) => (
                <p key={`${row.relation}-${row.last}`} className="text-muted-foreground">
                  {row.relation} · after {row.last} {row.last === 1 ? "loss" : "losses"} · {row.groups} groups, {row.open} open, {row.held} held back by their own results · {row.orders} orders let through, PF {row.pf.toFixed(2)}{row.raises ? " · adds volume" : " · followed only"}
                </p>
              ))}
            </details>
          )}
          {report.overall && report.overall.length > 0 && (
            <details className="text-xs">
              <summary>Block -Overall: {report.overall.length} lanes (relation x block count x Active)</summary>
              {report.overall.map((row) => (
                <p key={`${row.relation}${row.count}-${row.active ?? 0}`}>
                  {row.relation} · blocks of {row.count}{row.active ? ` · skips the first ${row.active}` : ""} · {row.groups} groups, {row.raised} raised now{row.steps && Object.keys(row.steps).length ? ` (${Object.entries(row.steps).map(([step, n]) => `step ${step}: ${n}`).join(", ")})` : ""}, {row.working} earning it · PF of those orders {row.pf.toFixed(2)}{row.raises ? " · adds volume" : " · followed only"}{row.windows ? ` · judged by last ${hourWindowsText(row.windows)}` : ""}
                </p>
              ))}
            </details>
          )}
          {report.rounds?.map((row) => (
            <p key={`${row.by}${row.n}${row.from}`} className="text-xs">Block rounds of {row.n} per {row.by}, results of {row.from} · {count.format(row.raised)} groups raised now</p>
          ))}
          <p className="text-xs text-muted">
            Paper results after costs over the loaded history{!!report.hours && ` · ${((100 * (report.hoursPositive ?? 0)) / report.hours).toFixed(1)}% of ${count.format(report.hours)} candles with closed Exec orders were positive`}.
          </p>
        </>
      )}
      {report.frames?.map((frame) => <HourSetsPanel key={frame.tf} report={frame} />)}
    </section>
  );
}

const FIELD = "rounded border border-border bg-background px-2 py-1 font-mono text-xs";

function NumberField({ label, value, min, max, step = 1, onChange }: { label: string; value: number; min: number; max: number; step?: number; onChange: (value: number) => void }) {
  return (
    <label className="grid gap-1 text-xs text-muted">
      {label}
      <input type="number" className={`${FIELD} w-20 text-foreground`} value={value} min={min} max={max} step={step}
        onChange={(e) => { const next = Number(e.target.value); if (e.target.value !== "" && next >= min && next <= max) onChange(next); }} />
    </label>
  );
}

function PickField({ label, value, options, onChange }: { label: string; value: string; options: readonly (readonly [string, string])[]; onChange: (value: string) => void }) {
  return (
    <label className="grid gap-1 text-xs text-muted">
      {label}
      <select className={`${FIELD} text-foreground`} value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select>
    </label>
  );
}

/** A list of numbers as text; it is taken over on leaving the field, unreadable parts are dropped. */
function ListField({ label, value, lo, hi, onChange }: { label: string; value: number[]; lo: number; hi: number; onChange: (value: number[]) => void }) {
  return (
    <label className="grid gap-1 text-xs text-muted">
      {label}
      <input key={value.join()} className={`${FIELD} w-40 text-foreground`} defaultValue={value.join(", ")}
        onBlur={(e) => onChange([...new Set(e.target.value.split(/[\s,;]+/).map(Number).filter((n) => n >= lo && n <= hi))].sort((a, b) => a - b))} />
    </label>
  );
}

function PathsEditor({ value, onChange }: { value: Record<string, unknown>; onChange: (patch: Record<string, unknown>) => void }) {
  const paths = hourPathsOf(value);
  const set = (next: HourPath[]) => onChange(hourPathsPatch(next));
  const lane = (path: number, stage: number, next: HourLane) => set(paths.map((p, i) => (i === path ? p.map((lanes, j) => (j === stage ? [next, ...lanes.slice(1)] : lanes)) : p)));
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="font-medium">Paths side by side ({paths.length})</span>
        <button type="button" className={FIELD} onClick={() => set([...paths, paths[paths.length - 1].map((lanes) => lanes.map((x) => ({ ...x, n: x.n + 5 })))])}>Add path</button>
        <button type="button" className={FIELD} onClick={() => set(HOUR_BROAD_PATHS)}>Eight paths for many coins</button>
        <button type="button" className={FIELD} onClick={() => onChange({ lanes: undefined, paths: undefined })}>Original lanes</button>
      </div>
      {paths.map((path, i) => (
        <details key={i} className="rounded border border-border p-2">
          <summary className="cursor-pointer text-xs">
            Path {i + 1}: {path.map(([x]) => `${x.below != null ? "weak" : "strong"} last ${x.n}${x.by ? ` per ${HOUR_SCOPE_LABEL[x.by as keyof typeof HOUR_SCOPE_LABEL]}` : ""}`).join(" → ")}
          </summary>
          <div className="mt-2 space-y-2">
            {path.map(([x], j) => (
              <fieldset key={j} className="flex flex-wrap items-end gap-2">
                <legend className="text-xs font-medium">{j === 3 ? "Exec → End" : STAGE_LABEL[HOUR_STAGES[j]]}</legend>
                <PickField label="Results of" value={x.by ?? "set"} options={HOUR_SCOPES.map((k) => [k, HOUR_SCOPE_LABEL[k]] as const)} onChange={(by) => lane(i, j, { ...x, by: by === "set" ? undefined : by })} />
                <NumberField label="Last N" value={x.n} min={0} max={20000} onChange={(n) => lane(i, j, { ...x, n })} />
                <PickField label="Window" value={x.below != null ? "below" : "atLeast"} options={[["below", "weak: PF under"], ["atLeast", "strong: PF at least"]]}
                  onChange={(kind) => lane(i, j, { ...x, below: undefined, atLeast: undefined, [kind]: x.below ?? x.atLeast ?? 1 })} />
                <NumberField label="PF" value={x.below ?? x.atLeast ?? 1} min={0.1} max={10} step={0.05} onChange={(pf) => lane(i, j, { ...x, [x.below != null ? "below" : "atLeast"]: pf })} />
                <NumberField label="Pause" value={x.pause ?? 0} min={0} max={50} onChange={(pause) => lane(i, j, { ...x, pause })} />
                <NumberField label="Next" value={x.next ?? 1} min={1} max={50} onChange={(next) => lane(i, j, { ...x, next })} />
                {j > 0 && <PickField label="Reads the results" value={x.after ? "after" : "bare"} options={[["bare", "of the orders alone"], ["after", "after Block and Relate"]]} onChange={(pick) => lane(i, j, { ...x, after: pick === "after" || undefined })} />}
              </fieldset>
            ))}
            <div className="flex gap-2 text-xs">
              {path.length < 4 && <button type="button" className={FIELD} onClick={() => set(paths.map((p, k) => (k === i ? [...p, [{ n: 200, below: 1, by: "side" }]] : p)))}>{path.length === 3 ? "Add End window" : "Add stage"}</button>}
              {path.length > 1 && <button type="button" className={FIELD} onClick={() => set(paths.map((p, k) => (k === i ? p.slice(0, -1) : p)))}>Remove last window</button>}
              {paths.length > 1 && <button type="button" className={FIELD} onClick={() => set(paths.filter((_, k) => k !== i))}>Remove path</button>}
            </div>
          </div>
        </details>
      ))}
    </div>
  );
}

/** The Block add and Relate of one book: each off, simple, or every relation a procedure of its own. */
function RaisesEditor({ value, onChange }: { value: Record<string, unknown>; onChange: (next: Record<string, unknown>) => void }) {
  const block = (typeof value.block === "object" && value.block !== null ? value.block : {}) as HourBlock;
  const relate = (typeof value.relate === "object" && value.relate !== null ? value.relate : {}) as HourRelate;
  const blockMode = hourBlockMode(value), relateMode = hourRelateMode(value);
  const auto = typeof block.auto === "object" && block.auto !== null ? block.auto : {};
  const setBlock = (next: Partial<HourBlock>) => onChange({ block: { ...block, ...next } });
  const setAuto = (next: Partial<HourRelate>) => setBlock({ auto: { ...auto, ...next } });
  const setRelate = (next: Partial<HourRelate>) => onChange({ relate: { ...relate, ...next } });
  const judge = (now: HourRelate, set: (next: Partial<HourRelate>) => void, ask: "weak" | "strong", last: number) => (
    <>
      <fieldset className="flex flex-wrap items-center gap-2 text-xs">
        <legend className="text-muted">Procedures per</legend>
        {HOUR_PARTIES.map(([name, label]) => {
          const on = now.relations ?? HOUR_PARTIES.map((x) => x[0]);
          return (
            <label key={name} className="flex items-center gap-1">
              <input type="checkbox" checked={on.includes(name)} onChange={(e) => { const next = HOUR_PARTIES.map((x) => x[0]).filter((x) => (x === name ? e.target.checked : on.includes(x))); if (next.length) set({ relations: next }); }} />
              {label}
            </label>
          );
        })}
      </fieldset>
      <PickField label="Runs after" value={now.ask ?? ask} options={[["weak", "a weak stretch of its own"], ["strong", "a strong stretch of its own"]]} onChange={(pick) => set({ ask: pick as "weak" | "strong" })} />
      <NumberField label="Stretch, hours with results" value={now.last ?? last} min={5} max={250} onChange={(n) => set({ last: Math.round(n) })} />
      <NumberField label="PF of the stretch" value={now.atLeast ?? 1} min={0.1} max={10} step={0.05} onChange={(atLeast) => set({ atLeast })} />
      <NumberField label="Relations that must agree (0 = each gives its share)" value={now.votes ?? 0} min={0} max={6} onChange={(votes) => set({ votes: Math.round(votes) })} />
    </>
  );
  return (
    <>
      <div className="flex flex-wrap items-end gap-2">
        <PickField label="Block add" value={blockMode} options={[["off", "off"], ["fixed", "one size"], ["auto", "Auto: every size and relation"]]}
          onChange={(mode) => onChange({ block: mode === "off" ? { ...block, enabled: false } : mode === "fixed" ? { at: block.at ?? 1.5, volume: block.volume ?? 1 } : HOUR_BLOCK_AUTO })} />
        {blockMode === "fixed" && <NumberField label="Stops in favour" value={block.at ?? 1.5} min={0.25} max={10} step={0.25} onChange={(at) => setBlock({ at })} />}
        {blockMode === "fixed" && <NumberField label="Volumes" value={block.volume ?? 1} min={1} max={3} onChange={(volume) => setBlock({ volume })} />}
        {blockMode === "auto" && <ListField label="Sizes, stops in favour" value={block.sizes ?? [1, 1.5, 2, 3]} lo={0.1} hi={10} onChange={(sizes) => { if (sizes.length) setBlock({ sizes }); }} />}
        {blockMode === "auto" && <NumberField label="Volume of an add (0 = after the stop)" value={typeof block.ratio === "number" ? block.ratio : 0} min={0} max={10} step={0.05} onChange={(ratio) => setBlock({ ratio: ratio > 0 ? ratio : "stop" })} />}
        {blockMode === "auto" && <NumberField label="Times that volume" value={block.times ?? 1} min={0.1} max={5} step={0.5} onChange={(times) => setBlock({ times })} />}
        {blockMode === "auto" && <NumberField label="Only so many candles after the order (0 = any time)" value={block.within ?? 0} min={0} max={1000} onChange={(n) => setBlock({ within: n >= 1 ? Math.round(n) : undefined })} />}
        {blockMode === "auto" && <NumberField label="Only with this much left to the target, % after costs (0 = any)" value={block.room ?? 0} min={0} max={50} step={0.1} onChange={(room) => setBlock({ room: room > 0 ? room : undefined })} />}
        {blockMode === "auto" && judge(auto, setAuto, "weak", 50)}
        {blockMode === "auto" && <WindowFields value={auto} onChange={setAuto} />}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <PickField label="Relate" value={relateMode} options={[["off", "off"], ["set", "per Set, one Auto ratio"], ["overall", "-Overall: every relation and Active"]]}
          onChange={(mode) => onChange({ relate: mode === "off" ? { ...relate, enabled: false } : mode === "set" ? {} : HOUR_RELATE_BACK })} />
        {relateMode === "set" && <NumberField label="Steps" value={relate.steps ?? 2} min={1} max={12} onChange={(steps) => setRelate({ steps })} />}
        {relateMode === "set" && <NumberField label="Active: first losses not raised" value={Number(relate.active) || 0} min={0} max={12} onChange={(active) => onChange({ relate: { ...relate, active } })} />}
        {relateMode === "overall" && <PickField label="Volumes" value={relate.raise === false ? "paper" : "raise"} options={[["paper", "followed on paper only"], ["raise", "raised"]]} onChange={(pick) => setRelate({ raise: pick === "raise" })} />}
        {relateMode === "overall" && <ListField label="Active: first losses not raised" value={Array.isArray(relate.active) ? relate.active : [0]} lo={0} hi={12} onChange={(list) => { const active = [...new Set(list.length ? list.map(Math.round) : [0])]; onChange({ relate: withRelateRun({ ...relate, active }, relateRun(relate), relateLeast(relate)) }); }} />}
        {relateMode === "overall" && <NumberField label="Ratio per loss (0 = back to net positive)" value={typeof relate.ratio === "number" ? relate.ratio : 0} min={0} max={3} step={0.05} onChange={(ratio) => setRelate({ ratio: ratio > 0 ? ratio : "back" })} />}
        {relateMode === "overall" && <NumberField label="At most on top, volumes" value={relate.most ?? 1} min={0.05} max={26} step={0.25} onChange={(most) => setRelate({ most })} />}
        {relateMode === "overall" && <PickField label="A win brings back" value={relate.usual === true ? "usual" : "stop"} options={[["usual", "what its newest winners brought"], ["stop", "the whole target or stop distance"]]} onChange={(pick) => setRelate({ usual: pick === "usual" })} />}
        {relateMode === "overall" && <NumberField label="Order and raise lose at most, % at the stop (0 = no limit)" value={relate.risk ?? 0} min={0} max={1000} step={1} onChange={(risk) => setRelate({ risk: risk > 0 ? risk : undefined })} />}
        {relateMode === "overall" && <PickField label="A loss is asked back by" value={relate.once === true ? "once" : "each"} options={[["once", "all running orders together, once"], ["each", "every order on its own"]]} onChange={(pick) => setRelate({ once: pick === "once" })} />}
        {relateMode === "overall" && <PickField label="Wider stops than the target" value={relate.byStop === true ? "less" : "same"} options={[["same", "same limit"], ["less", "lower limit"]]} onChange={(pick) => setRelate({ byStop: pick === "less" })} />}
        {relateMode === "overall" && <NumberField label="Only after at most so many losses in a row, last 20 (0 = any)" value={relateRun(relate) ?? 0} min={0} max={20} onChange={(n) => onChange({ relate: withRelateRun(relate, n > 0 ? n : undefined) })} />}
        {relateMode === "overall" && relateRun(relate) !== undefined && <NumberField label="and at least so many (-Active: only Sets with a longer run)" value={relateLeast(relate)} min={0} max={20} onChange={(n) => onChange({ relate: withRelateRun(relate, relateRun(relate), n) })} />}
        {relateMode === "overall" && judge(relate, setRelate, "strong", 20)}
      </div>
    </>
  );
}

/** The lengths a procedure of Block may judge itself by; it takes the one whose verdicts earned the most, anew after `every` results. */
function WindowFields({ value, onChange }: { value: { windows?: number[]; every?: number }; onChange: (next: { windows?: number[]; every?: number }) => void }) {
  const windows = Array.isArray(value.windows) ? value.windows : [];
  return (
    <>
      <ListField label="Samples each block count may choose from (empty = one length)" value={windows} lo={5} hi={250} onChange={(list) => onChange({ windows: list.length ? list.map(Math.round) : undefined })} />
      {windows.length > 0 && <NumberField label="Chosen anew after so many results" value={value.every ?? HOUR_WINDOWS.every} min={1} max={500} onChange={(every) => onChange({ every: Math.round(every) })} />}
    </>
  );
}

/** How a trailing order enters and leaves, and what follows it at stage Real beside Block: DCA and Block -Active. `flash`: the 10-second book has targets, so only the latter two. */
function EntryFields({ value, onChange, flash }: { value: Record<string, unknown>; onChange: (next: Record<string, unknown>) => void; flash?: boolean }) {
  const confirm = (value.confirm ?? {}) as HourConfirm, half = (value.half ?? {}) as HourHalf, dca = (value.dca ?? {}) as HourDca;
  const block = (typeof value.block === "object" && value.block !== null ? value.block : {}) as HourBlock, active = block.active ?? {};
  const auto = typeof block.auto === "object" ? block.auto : undefined;
  const confirmOn = hourPartOn(value.confirm), halfOn = hourPartOn(value.half), dcaOn = hourPartOn(value.dca), activeOn = hourPartOn(block.active);
  const majority = (value.majority ?? {}) as HourMajority, majorityOn = hourPartOn(value.majority);
  const box = (label: string, on: boolean, change: (on: boolean) => void) => (
    <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={on} onChange={(e) => change(e.target.checked)} />{label}</label>
  );
  return (
    <div className="flex flex-wrap items-end gap-2" data-testid="hour-entry-fields">
      {!flash && box("Entry waits for confirmation", confirmOn, (on) => onChange({ confirm: { ...HOUR_CONFIRM, ...confirm, enabled: on ? undefined : false } }))}
      {!flash && confirmOn && <NumberField label="Ahead of the signal, at most (stop distances)" value={confirm.to ?? HOUR_CONFIRM.to} min={0.01} max={5} step={0.01} onChange={(to) => onChange({ confirm: { ...confirm, to } })} />}
      {!flash && confirmOn && <NumberField label="Within so many candles" value={confirm.within ?? HOUR_CONFIRM.within} min={1} max={50} onChange={(n) => onChange({ confirm: { ...confirm, within: Math.round(n) } })} />}
      {!flash && box("A part leaves early", halfOn, (on) => onChange({ half: { ...HOUR_HALF, ...half, enabled: on ? undefined : false } }))}
      {!flash && halfOn && <ListField label="Order: at so many stop distances, one part each" value={Array.isArray(half.at) ? half.at : [half.at ?? 2]} lo={0.1} hi={20} onChange={(at) => { if (at.length) onChange({ half: { ...half, at } }); }} />}
      {!flash && halfOn && <NumberField label="Block add: at so many (0 = stays whole)" value={half.add ?? 0} min={0} max={20} step={0.05} onChange={(add) => onChange({ half: { ...half, add: add >= 0.1 ? add : undefined } })} />}
      {!flash && halfOn && <NumberField label="Part that leaves each time" value={half.part ?? 0.5} min={0.05} max={0.95} step={0.05} onChange={(part) => onChange({ half: { ...half, part } })} />}
      {!flash && halfOn && Boolean(half.add) && <NumberField label="Part of the Block add" value={half.addPart ?? 0.5} min={0.05} max={0.95} step={0.05} onChange={(addPart) => onChange({ half: { ...half, addPart } })} />}
      {box("DCA (stage Real, validated orders only)", dcaOn, (on) => onChange({ dca: { ...HOUR_DCA, ...dca, enabled: on ? undefined : false } }))}
      {dcaOn && <ListField label="DCA: stop distances against the order" value={dca.sizes ?? HOUR_DCA.sizes} lo={0.05} hi={0.95} onChange={(sizes) => { if (sizes.length) onChange({ dca: { ...dca, sizes } }); }} />}
      {dcaOn && <NumberField label="DCA: volume of an add" value={dca.times ?? 1} min={0.05} max={5} step={0.05} onChange={(times) => onChange({ dca: { ...dca, times } })} />}
      {dcaOn && <NumberField label="DCA: relations that must work (0 = each its share)" value={dca.auto?.votes ?? 0} min={0} max={6} onChange={(n) => onChange({ dca: { ...dca, auto: { ...dca.auto, votes: Math.round(n) } } })} />}
      {!flash && box("Majority: what the open orders of a group say about the next one", majorityOn, (on) => onChange({ majority: { ...HOUR_MAJORITY, ...majority, enabled: on ? undefined : false } }))}
      {!flash && majorityOn && <NumberField label="Against it: part of the volume" value={majority.against ?? HOUR_MAJORITY.against} min={0.05} max={1} step={0.05} onChange={(against) => onChange({ majority: { ...majority, against } })} />}
      {!flash && majorityOn && <NumberField label="Raised only with more open orders of its coin than (share of the newest)" value={majority.raise ?? HOUR_MAJORITY.raise} min={0} max={0.99} step={0.05} onChange={(raise) => onChange({ majority: { ...majority, raise } })} />}
      {!flash && majorityOn && <NumberField label="Newest orders compared" value={majority.last ?? HOUR_MAJORITY.last} min={50} max={5000} step={50} onChange={(last) => onChange({ majority: { ...majority, last: Math.round(last) } })} />}
      {!flash && majorityOn && dcaOn && <PickField label="DCA" value={majority.dca === true ? "with" : "all"} options={[["with", "only with the majority"], ["all", "every order"]]} onChange={(pick) => onChange({ majority: { ...majority, dca: pick === "with" } })} />}
      {auto && <PickField label="Block adds" value={block.sides?.length === 1 ? block.sides[0] : "both"} options={[["both", "long and short"], ["short", "short, long on paper"], ["long", "long, short on paper"]]} onChange={(pick) => onChange({ block: { ...block, sides: pick === "both" ? undefined : [pick as "long" | "short"] } })} />}
      {auto && box("Block -Active", activeOn, (on) => onChange({ block: { ...block, active: { ...HOUR_ACTIVE, ...active, enabled: on ? undefined : false } } }))}
      {auto && activeOn && <PickField label="-Active: losses in a row of" value={active.by ?? HOUR_ACTIVE.by} options={HOUR_PARTIES.map(([name, label]): [string, string] => [name, label])} onChange={(by) => onChange({ block: { ...block, active: { ...active, by } } })} />}
      {auto && activeOn && <NumberField label="-Active: from so many losses" value={active.from ?? HOUR_ACTIVE.from} min={1} max={20} onChange={(n) => onChange({ block: { ...block, active: { ...active, from: Math.round(n) } } })} />}
      {auto && activeOn && <NumberField label="-Active: volume a loss" value={active.step ?? HOUR_ACTIVE.step} min={0.05} max={3} step={0.05} onChange={(step) => onChange({ block: { ...block, active: { ...active, step } } })} />}
      {auto && activeOn && <NumberField label="-Active: at most" value={active.most ?? 2} min={0.05} max={10} step={0.25} onChange={(most) => onChange({ block: { ...block, active: { ...active, most } } })} />}
      {auto && <PickField label="Block learns from" value={auto.validated ? "opened" : "real"} options={[["real", "every order of stage Real"], ["opened", "opened orders only"]]} onChange={(pick) => onChange({ block: { ...block, auto: { ...auto, validated: pick === "opened" ? true : undefined } } })} />}
    </div>
  );
}

/** Axis at stage Real: several lanes beside each base Set, each with a partial volume and a judgement of its own. */
function AxisFields({ value, onChange }: { value: Record<string, unknown>; onChange: (next: Record<string, unknown>) => void }) {
  const on = hourAxisOn(value), axis: HourAxis = typeof value.axis === "object" && value.axis !== null ? value.axis as HourAxis : {};
  const set = (next: HourAxis) => onChange({ axis: { ...axis, ...next } });
  const raise = axis.raise ?? HOUR_AXIS.raise;
  return (
    <div className="flex flex-wrap items-end gap-2">
      <label className="flex items-center gap-2 text-xs">
        <input type="checkbox" checked={on} onChange={(e) => set({ enabled: e.target.checked ? undefined : false })} />
        Axis (stage Real)
      </label>
      {on && <ListField label="Lanes: open after so many losses in a row" value={axis.last ?? HOUR_AXIS.last} lo={1} hi={20} onChange={(list) => { if (list.length) set({ last: [...new Set(list.map(Math.round))] }); }} />}
      {on && <NumberField label="Next: stays open, results" value={axis.next ?? HOUR_AXIS.next} min={1} max={50} onChange={(n) => set({ next: Math.round(n) })} />}
      {on && <NumberField label="Pause: asked again after, results" value={axis.pause ?? HOUR_AXIS.pause} min={0} max={50} onChange={(n) => set({ pause: Math.round(n) })} />}
      {on && <NumberField label="Partial volume of a lane" value={axis.ratio ?? HOUR_AXIS.ratio} min={0.05} max={3} step={0.05} onChange={(ratio) => set({ ratio })} />}
      {on && <NumberField label="Judged by, hours with results" value={axis.judge ?? HOUR_AXIS.judge} min={5} max={250} onChange={(n) => set({ judge: Math.round(n) })} />}
      {on && <NumberField label="Adds after so many hours of proof (0 = at once)" value={axis.proof ?? HOUR_AXIS.proof} min={0} max={250} onChange={(n) => set({ proof: Math.round(n) })} />}
      {on && <NumberField label="Held back under PF" value={axis.atLeast ?? HOUR_AXIS.atLeast} min={0.1} max={10} step={0.05} onChange={(atLeast) => set({ atLeast })} />}
      {on && <PickField label="Learns from" value={axis.from ?? HOUR_AXIS.from} options={[["exec", "processed orders"], ["real", "every order of stage Real"]]} onChange={(pick) => set({ from: pick as "exec" | "real" })} />}
      {on && (
        <fieldset className="flex flex-wrap gap-2 text-xs">
          <legend className="text-muted-foreground">Relations that add volume (the others are followed)</legend>
          {HOUR_PARTIES.map(([name, label]) => (
            <label key={name} className="flex items-center gap-1">
              <input type="checkbox" checked={raise.includes(name)} onChange={(e) => set({ raise: HOUR_PARTIES.map((x) => x[0] as string).filter((x) => (x === name ? e.target.checked : raise.includes(x))) })} />
              {label}
            </label>
          ))}
        </fieldset>
      )}
    </div>
  );
}

/** Block -Overall: every relation x block count (1 - 12) is a lane of its own and judges itself: count 4 with 3 steps is 4, 4, 4 = 12 orders; with lengths of its own it also picks by how many of its results. */
function OverallFields({ value, onChange }: { value: Record<string, unknown>; onChange: (next: Record<string, unknown>) => void }) {
  const overall = typeof value.overall === "object" && value.overall !== null ? value.overall as HourLanes : {};
  const on = hourOverallOn(value), set = (next: Record<string, unknown>) => onChange({ overall: { ...overall, ...next } });
  const windows = Array.isArray(overall.windows) ? overall.windows : [];
  return (
    <>
      <label className="flex items-center gap-2 text-xs">
        <input type="checkbox" checked={on} onChange={(e) => set({ enabled: e.target.checked })} />
        Block -Overall (Auto)
      </label>
      {on && <PickField label="Back at zero counts" value={overall.volumes === true ? "volumes" : "one"} options={[["volumes", "the volume opened"], ["one", "one volume an order"]]} onChange={(pick) => set({ volumes: pick === "volumes" })} />}
      {on && <PickField label="Raises, where its results earn it" value={Array.isArray(overall.raise) ? overall.raise[0] ?? "no" : "symbol+side+step"}
        options={[["set", "each Set on its own"], ["symbol+side+step", "coin, direction, TP step and stop"], ["indication", "indication x direction"], ["type", "type x direction"], ["overall", "all orders"], ["no", "never, only judged"]]}
        onChange={(pick) => set({ raise: pick === "no" ? [] : [pick] })} />}
      {on && <PickField label="Volume of a step" value={overall.grow === "auto" ? "auto" : overall.grow ? "times" : "ratio"} options={[["auto", "auto: loss, usual win, stop"], ["times", "times the step before"], ["ratio", "a fixed ratio more"]]}
        onChange={(pick) => { const { grow: _, risk: __, ...rest } = overall; onChange({ overall: pick === "ratio" ? rest : { ...HOUR_LANES, ...rest, grow: pick === "auto" ? "auto" : 1.5, risk: overall.risk ?? 40 } }); }} />}
      {on && typeof overall.grow === "number" && <NumberField label="Times the step before" value={overall.grow} min={1.05} max={5} step={0.05} onChange={(grow) => set({ grow })} />}
      {on && !!overall.grow && <NumberField label="Order and raise lose at most, % at the stop" value={overall.risk ?? 40} min={0.1} max={1000} step={1} onChange={(risk) => set({ risk })} />}
      {on && !!overall.grow && <ListField label="-Active: lanes that skip their first steps" value={overall.active ?? [0]} lo={0} hi={12} onChange={(list) => set({ active: [...new Set(list.length ? list.map(Math.round) : [0])] })} />}
      {on && <ListField label="Block counts" value={Array.isArray(overall.counts) ? overall.counts : HOUR_BLOCK_COUNTS} lo={1} hi={12} onChange={(list) => set({ counts: list.length ? [...new Set(list.map(Math.round))] : HOUR_BLOCK_COUNTS })} />}
      {on && <NumberField label="Steps (blocks in a row, the last held until net positive)" value={hourBlockSteps(overall)} min={2} max={12} onChange={(steps) => { const { levels: _, ...rest } = overall; onChange({ overall: { ...rest, steps: Math.round(steps) } }); }} />}
      {on && !overall.grow && <NumberField label="Ratio" value={overall.ratio ?? 0.5} min={0.05} max={3} step={0.05} onChange={(ratio) => set({ ratio })} />}
      {on && !!overall.grow && <PickField label="Worth raising is judged" value={overall.judge === "count" ? "count" : "lane"} options={[["count", "per block count, all its lanes together"], ["lane", "every lane by itself"]]} onChange={(pick) => set({ judge: pick === "count" ? "count" : undefined })} />}
      {on && <WindowFields value={overall} onChange={set} />}
      {on && !windows.length && overall.judge !== "count" && <NumberField label="Samples" value={overall.last ?? 30} min={5} max={250} onChange={(last) => set({ last: Math.round(last) })} />}
    </>
  );
}

function BookEditor({ value, onChange, frame }: { value: Record<string, unknown>; onChange: (next: Record<string, unknown>) => void; frame?: boolean }) {
  const patch = (next: Record<string, unknown>) => onChange(Object.fromEntries(Object.entries({ ...value, ...next }).filter(([, x]) => x !== undefined)));
  const list = (key: string, fallback: number[]) => (Array.isArray(value[key]) ? value[key] as number[] : fallback);
  const even = typeof value.even === "object" && value.even !== null ? value.even as { enabled?: boolean; most?: number } : {};
  const evenOn = typeof value.even === "object" && value.even !== null && even.enabled !== false;
  const auto = typeof value.auto === "object" && value.auto !== null ? value.auto as { enabled?: boolean; best?: number; days?: number } : {};
  const autoOn = typeof value.auto === "object" && value.auto !== null && auto.enabled !== false;
  const trail = typeof value.trail === "object" && value.trail !== null ? value.trail as { from?: number; tightFrom?: number; tight?: number } : {};
  const micro = typeof value.micro === "object" && value.micro !== null ? value.micro as { enabled?: boolean; stops?: number[] } : {};
  const climax = typeof value.climax === "object" && value.climax !== null ? value.climax as { enabled?: boolean; trade?: number[]; ratio?: number; fall?: number; volume?: number } : undefined;
  const climaxOn = climax !== undefined && climax.enabled !== false;
  const rebound = value.tf === 1 ? hourReboundOf(value.rebound) : null;
  const setRebound = (next: object) => patch({ rebound: { ...(value.rebound as object), ...next } });
  const pretest = hourPretest(value);
  const rounds = (Array.isArray(value.rounds) ? value.rounds : []) as HourRound[];
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-2">
        <ListField label="Trailing stops, %" value={list("stops", [3, 5, 8, 12])} lo={0.3} hi={30} onChange={(stops) => patch({ stops })} />
        <ListField label="Turnover, times the mean" value={list("volumes", [5, 8])} lo={1} hi={1000} onChange={(volumes) => patch({ volumes: volumes.length ? volumes : undefined })} />
        <ListField label="Turnover for trailing stops (empty = the same)" value={list("stopVolumes", [])} lo={1} hi={1000} onChange={(stopVolumes) => patch({ stopVolumes: stopVolumes.length ? stopVolumes : undefined })} />
        {frame && <NumberField label="Longest hold of trailing stops, hours (0 = 240 candles)" value={Number(value.hold) || 0} min={0} max={720} onChange={(hold) => patch({ hold: hold > 0 ? Math.round(hold) : undefined })} />}
        <NumberField label="Pre-test, days (0 = off)" value={pretest.days} min={0} max={180} onChange={(days) => patch({ pretest: days > 0 ? { ...pretest, days: Math.round(days) } : undefined })} />
        {pretest.days > 0 && <NumberField label="Pre-test, lowest PF" value={pretest.atLeast} min={0.1} max={10} step={0.05} onChange={(atLeast) => patch({ pretest: { ...pretest, atLeast } })} />}
        <PickField label="Every order goes on from Real (0/0/0)" value={value.carry === true ? "on" : "off"} options={[["off", "only through its windows"], ["on", "unjudged as well"]]}
          onChange={(carry) => patch({ carry: carry === "on" ? true : undefined })} />
        <NumberField label="Small account: one volume when so many orders agree (0 = every volume)" value={Number(value.agree) || 0} min={0} max={1000} onChange={(agree) => patch({ agree: agree > 0 ? Math.round(agree) : undefined })} />
        <ListField label="Fixed TP steps (1-100)" value={list("steps", [])} lo={1} hi={100} onChange={(steps) => patch({ steps: steps.length ? steps.map(Math.round) : undefined })} />
        <ListField label="Stop per TP" value={list("slRatios", [1])} lo={0.25} hi={5} onChange={(slRatios) => patch({ slRatios: slRatios.length ? slRatios : undefined })} />
        <label className="text-xs text-muted">Largest stop per TP, up to step (6:4, 12:2, 100:1)
          <input key={hourCapsText(value.slMaxByStep)} className={`mt-1 block w-44 ${FIELD}`} defaultValue={hourCapsText(value.slMaxByStep)}
            onBlur={(e) => { const caps = hourCapsOf(e.target.value); patch({ slMaxByStep: caps.length ? caps : undefined }); }} />
        </label>
        {frame && <PickField label="This book" value={value.paper === true ? "paper" : "trades"} options={[["trades", "opens orders"], ["paper", "on paper: judged, opens nothing"]]} onChange={(pick) => patch({ paper: pick === "paper" ? true : undefined })} />}
        <ListField label="Trades only TP steps (empty = all)" value={list("tradeSteps", [])} lo={1} hi={100} onChange={(tradeSteps) => patch({ tradeSteps: tradeSteps.length ? tradeSteps.map(Math.round) : undefined })} />
        {frame && <ListField label="Micro patterns: trailing stops, % (empty = off)" value={micro.enabled === false ? [] : micro.stops ?? []} lo={0.3} hi={5} onChange={(stops) => patch({ micro: stops.length ? { ...micro, enabled: undefined, stops } : undefined })} />}
        {frame && <PickField label="Buy the first rising candle of a sell-off" value={climaxOn ? "on" : "off"} options={[["off", "off"], ["on", "on"]]} onChange={(on) => patch({ climax: { ...climax, enabled: on === "on" } })} />}
        {frame && climaxOn && <ListField label="Sell-off: TP steps that trade (empty = none, 1-5 are judged)" value={climax.trade ?? [3, 4, 5]} lo={1} hi={100} onChange={(trade) => patch({ climax: { ...climax, trade: trade.map(Math.round) } })} />}
        {frame && climaxOn && <NumberField label="Sell-off: fall over 10-60 candles, %" value={climax.fall ?? 3} min={0.5} max={30} step={0.5} onChange={(fall) => patch({ climax: { ...climax, fall } })} />}
        {frame && climaxOn && <NumberField label="Sell-off: turnover, times the mean" value={climax.volume ?? 30} min={2} max={200} onChange={(volume) => patch({ climax: { ...climax, volume } })} />}
        {frame && climaxOn && <NumberField label="Sell-off: stop per TP" value={climax.ratio ?? 16} min={1} max={40} onChange={(ratio) => patch({ climax: { ...climax, ratio } })} />}
        {value.tf === 1 && <PickField label="Trade against a move of 4 or 8 hours on its first turn" value={!rebound ? "off" : rebound.trade.length ? "trade" : "paper"} options={[["off", "off"], ["trade", "opens orders"], ["paper", "on paper: judged, opens nothing"]]}
          onChange={(pick) => setRebound({ enabled: pick === "off" ? false : undefined, trade: pick === "paper" ? [] : undefined })} />}
        {rebound && <ListField label="First turn: TP steps (an order runs on from its target)" value={rebound.steps} lo={1} hi={100} onChange={(steps) => setRebound({ steps: steps.length ? steps.map(Math.round) : undefined })} />}
        {rebound && rebound.trade.length > 0 && <ListField label="First turn: of these, the steps that open orders (empty = all)" value={rebound.trade.length === rebound.steps.length ? [] : rebound.trade} lo={1} hi={100} onChange={(trade) => setRebound({ trade: trade.length ? trade.map(Math.round) : undefined })} />}
        {rebound && <NumberField label="First turn: stop per TP (at most 4, and what the largest stop per TP says)" value={rebound.ratio} min={0.5} max={4} step={0.5} onChange={(ratio) => setRebound({ ratio })} />}
        {rebound && <NumberField label="First turn: widest stop before the cost, %" value={rebound.most} min={0.3} max={10} step={0.1} onChange={(most) => setRebound({ most })} />}
        {rebound && <NumberField label="First turn: from the target on, the stop follows at least so far behind, %" value={rebound.give} min={0.1} max={10} step={0.1} onChange={(give) => setRebound({ give })} />}
        {rebound && <NumberField label="First turn: longest hold, hours" value={rebound.hold} min={1} max={168} onChange={(hold) => setRebound({ hold: Math.round(hold) })} />}
        {frame && (
          <PickField label="Direction" value={Array.isArray(value.modes) && value.modes.length ? (value.modes as string[]).join("+") : "follow"} options={[["follow", "with the shock"], ["fade", "against it"], ["follow+fade", "both"]]}
            onChange={(modes) => patch({ modes: modes.split("+") })} />
        )}
      </div>
      <RaisesEditor value={value} onChange={patch} />
      <div className="flex flex-wrap items-end gap-2">
        <OverallFields value={value} onChange={patch} />
        <AxisFields value={value} onChange={patch} />
        <EntryFields value={value} onChange={patch} />
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={evenOn} onChange={(e) => patch({ even: { ...even, enabled: e.target.checked } })} />
          More volume for good configs with few orders
        </label>
        {evenOn && <NumberField label="At most, times the volume" value={even.most ?? 2} min={1} max={10} step={0.5} onChange={(most) => patch({ even: { ...even, most } })} />}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={autoOn} onChange={(e) => patch({ auto: { ...auto, enabled: e.target.checked } })} />
          Auto lanes at Base (Pause and Next included)
        </label>
        {autoOn && <NumberField label="Best lanes a day" value={auto.best ?? 1} min={1} max={50} onChange={(best) => patch({ auto: { ...auto, best } })} />}
        {autoOn && <NumberField label="Judged over days" value={auto.days ?? 30} min={2} max={180} onChange={(days) => patch({ auto: { ...auto, days } })} />}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <NumberField label="Trail starts, stops ahead" value={trail.from ?? 0} min={0} max={5} step={0.25} onChange={(from) => patch({ trail: { ...trail, from } })} />
        <NumberField label="Closer from, stops ahead" value={trail.tightFrom ?? 0} min={0} max={20} step={0.5} onChange={(tightFrom) => patch({ trail: { ...trail, tightFrom: tightFrom >= 1 ? tightFrom : undefined } })} />
        <NumberField label="Closer distance, stops" value={trail.tight ?? 1} min={0.1} max={1} step={0.05} onChange={(tight) => patch({ trail: { ...trail, tight } })} />
        {frame && <NumberField label="History, days" value={typeof value.days === "number" ? value.days : 0} min={0} max={365} onChange={(days) => patch({ days: days >= 7 ? days : undefined })} />}
      </div>
      <details className="rounded border border-border p-2">
        <summary className="cursor-pointer text-xs font-medium">Indications and Signal sources ({HOUR_KINDS.filter((kind) => hourRangesOf(value.indications, kind).length).length} of {HOUR_KINDS.length})</summary>
        <div className="mt-2 flex gap-2 text-xs">
          <button type="button" className={FIELD} onClick={() => patch({ indications: true })}>All</button>
          <button type="button" className={FIELD} onClick={() => patch({ indications: undefined })}>None</button>
        </div>
        <table className="mt-2 text-xs">
          <thead className="text-muted"><tr><th scope="col" className="pr-4 text-left font-medium">Source</th>{HOUR_RANGES.map((range) => <th key={range} scope="col" className="px-3 font-medium capitalize">{range}</th>)}</tr></thead>
          <tbody>
            {HOUR_KINDS.map((kind) => (
              <tr key={kind} className="border-t border-border">
                <th scope="row" className="py-1 pr-4 text-left font-normal">{kind}</th>
                {HOUR_RANGES.map((range) => (
                  <td key={range} className="px-3 text-center">
                    <input type="checkbox" aria-label={`${kind} ${range}`} checked={hourRangesOf(value.indications, kind).includes(range)} onChange={() => patch({ indications: hourRangeToggled(value.indications, kind, range) })} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      <PathsEditor value={value} onChange={patch} />
      {(Object.keys(HOUR_GROUPS) as (keyof typeof HOUR_GROUPS)[]).filter((name) => name !== "flash" && name !== "slow" && name !== "far").map((name) => {
        const groups = (value.groups ?? {}) as Record<string, Record<string, unknown> | undefined>;
        const group = groups[name] ?? {};
        const own = Array.isArray(group.lanes);
        const set = (next: Record<string, unknown>) => {
          const kept = Object.fromEntries(Object.entries(next).filter(([, x]) => x !== undefined));
          const rest = Object.fromEntries(Object.entries(groups).filter(([key]) => key !== name));
          const all = Object.keys(kept).length ? { ...rest, [name]: kept } : rest;
          patch({ groups: Object.keys(all).length ? all : undefined });
        };
        const mine = "pretest" in group;
        const floor = hourFloorOf(group);
        const test = hourPretest(mine ? group : value);
        return (
          <details key={name} className="rounded border border-border p-2">
            <summary className="cursor-pointer text-xs">{HOUR_GROUPS[name]}: {own ? (group.beside === true ? "the paths above and its own" : "own paths") : "the paths above, judged among themselves"}{mine ? test.days ? `, pre-test ${test.days} days at PF ${test.atLeast}` : ", no pre-test" : ""}{group.ranges ? `, short, medium and long as three types${group.together === true ? " with shared coin windows" : ""}` : ""}</summary>
            <div className="mt-2 space-y-2">
              <div className="flex flex-wrap items-end gap-2">
                <PickField label="Pre-test" value={mine ? "own" : "book"} options={[["book", "as above"], ["own", "its own"]]} onChange={(pick) => set({ ...group, pretest: pick === "own" ? test : undefined })} />
                {mine && <NumberField label="Pre-test, days (0 = off)" value={test.days} min={0} max={180} onChange={(days) => set({ ...group, pretest: { ...test, days: Math.round(days) } })} />}
                {mine && test.days > 0 && <NumberField label="Pre-test, lowest PF" value={test.atLeast} min={0.1} max={10} step={0.05} onChange={(atLeast) => set({ ...group, pretest: { ...test, atLeast } })} />}
                <NumberField label="Auto minimum PF: last results (0 = off)" value={floor.last} min={0} max={250} onChange={(last) => set({ ...group, autoPf: last > 0 ? { ...floor, last: Math.max(3, Math.round(last)) } : undefined })} />
                {floor.last > 0 && HOUR_FLOOR_BY.map((by) => (
                  <label key={by} className="flex items-center gap-1 text-xs">
                    <input type="checkbox" checked={floor.by.includes(by)} disabled={floor.by.length === 1 && floor.by[0] === by}
                      onChange={(e) => { const next = HOUR_FLOOR_BY.filter((x) => (x === by ? e.target.checked : floor.by.includes(x))); set({ ...group, autoPf: { ...floor, by: [...next], need: Math.min(floor.need, next.length) } }); }} />
                    {by}
                  </label>
                ))}
                {floor.last > 0 && <NumberField label="How many must agree" value={floor.need} min={1} max={floor.by.length} onChange={(need) => set({ ...group, autoPf: { ...floor, need: Math.round(need) } })} />}
                {floor.last > 0 && <NumberField label="Results each half needs, else the default" value={floor.samples} min={3} max={1000} onChange={(samples) => set({ ...group, autoPf: { ...floor, samples: Math.round(samples) } })} />}
                {floor.last > 0 && <NumberField label="Default minimum PF (0 = every order)" value={floor.default} min={0} max={10} step={0.05} onChange={(value) => set({ ...group, autoPf: { ...floor, default: value } })} />}
                <ListField label="Turnover, times the mean, of its own (0 = any candle, empty = as above)" value={Array.isArray(group.volumes) ? group.volumes as number[] : []} lo={0} hi={1000} onChange={(volumes) => set({ ...group, volumes: volumes.length ? volumes : undefined })} />
                <PickField label="Opens and leaves" value={group.direct === true ? "whole" : group.direct === "parts" ? "parts" : "book"} options={[["book", "as the book: confirmation, early parts, majority"], ["parts", "at once, with early parts"], ["whole", "at once, in one piece"]]}
                  onChange={(value) => set({ ...group, direct: value === "whole" ? true : value === "parts" ? "parts" : undefined })} />
                <NumberField label="What one volume of it is worth" value={typeof group.size === "number" ? group.size : 1} min={0.05} max={5} step={0.05} onChange={(size) => set({ ...group, size: size === 1 ? undefined : size })} />
                {floor.last > 0 && <PickField label="It learns" value={floor.ask} options={[["range", "a lowest or a highest PF"], ["least", "a lowest PF only"]]} onChange={(ask) => set({ ...group, autoPf: { ...floor, ask } })} />}
                {name !== "steps" && <ListField label="Trades only stops of, % (empty = all)" value={Array.isArray(group.stops) ? group.stops as number[] : []} lo={0.3} hi={30} onChange={(stops) => set({ ...group, stops: stops.length ? stops : undefined })} />}
                {name !== "steps" && name !== "shock" && name !== "micro" && name !== "climax" && name !== "rebound" && (
                  <PickField label="Short, medium and long ranges" value={hourRangeMode(group)} options={[["pooled", "one type"], ["types", "three types, coin and direction windows shared"], ["apart", "three types, nothing shared"]]}
                    onChange={(pick) => set({ ...group, ...hourRangeModePatch(pick as HourRangeMode, group.ranges) })} />
                )}
              </div>
              <button type="button" className={FIELD} onClick={() => set(own ? { ...group, lanes: undefined, paths: undefined, beside: undefined } : { ...group, ...hourPathsPatch(hourPathsOf(value)) })}>{own ? "Use the paths above" : "Give it paths of its own"}</button>
              {own && (
                <label className="flex items-center gap-2 text-xs">
                  <input type="checkbox" checked={group.beside === true} onChange={(e) => set({ ...group, beside: e.target.checked || undefined })} />
                  Run them beside the paths above
                </label>
              )}
              {own && <PathsEditor value={group} onChange={(next) => set({ ...group, ...next })} />}
            </div>
          </details>
        );
      })}
      <div className="space-y-2 text-xs">
        <div className="flex items-center gap-2">
          <span className="font-medium">Block rounds ({rounds.length})</span>
          <button type="button" className={FIELD} onClick={() => patch({ rounds: [...rounds, { by: "symbol+side", n: 5 + rounds.length, levels: 1, from: "main" }] })}>Add</button>
        </div>
        <p className="text-muted">After a losing block of N results the group trades one more volume until it is back at zero. In tests it raised net and drawdown together, so none is on by default.</p>
        {rounds.map((row, i) => {
          const set = (next: Partial<HourRound>) => patch({ rounds: rounds.map((x, k) => (k === i ? { ...x, ...next } : x)) });
          return (
            <div key={i} className="flex flex-wrap items-end gap-2">
              <PickField label="Group" value={row.by} options={HOUR_SCOPES.map((k) => [k, HOUR_SCOPE_LABEL[k]] as const)} onChange={(by) => set({ by })} />
              <NumberField label="Block count" value={row.n} min={1} max={100} onChange={(n) => set({ n })} />
              <NumberField label="Most extra volumes" value={row.levels ?? 1} min={1} max={5} onChange={(levels) => set({ levels })} />
              <PickField label="Results of" value={row.from ?? "exec"} options={HOUR_STAGES.map((k) => [k, STAGE_LABEL[k]] as const)} onChange={(from) => set({ from })} />
              <button type="button" className={FIELD} onClick={() => patch({ rounds: rounds.length > 1 ? rounds.filter((_, k) => k !== i) : undefined })}>Remove</button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** The 10-second frame: one rule, its TP steps and stops, and the chains that judge them. */
function FlashEditor({ value, onChange }: { value: Record<string, unknown>; onChange: (next: Record<string, unknown>) => void }) {
  const patch = (next: Record<string, unknown>) => onChange(Object.fromEntries(Object.entries({ ...value, ...next }).filter(([, x]) => x !== undefined)));
  const flash = hourFlashOf(value.flash);
  const set = (next: Partial<typeof flash>) => patch({ flash: { ...flash, ...next } });
  const some = (key: "steps" | "stops" | "tradeStops") => (list: number[]) => { if (list.length) set({ [key]: key === "steps" ? list.map(hourHalfStep) : list }); };
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted">Buys when a coin and the market have fallen together within minutes and both turn. Such falls come on a few days a month. Every step and stop is judged on paper; only the ones named here open orders.</p>
      <div className="flex flex-wrap items-end gap-2">
        <ListField label="TP steps that trade (empty = none)" value={flash.trade} lo={1} hi={10} onChange={(trade) => set({ trade: trade.map(hourHalfStep) })} />
        <ListField label="TP steps after a three-minute fall only" value={flash.tradeFast} lo={1} hi={10} onChange={(tradeFast) => set({ tradeFast: tradeFast.map(hourHalfStep) })} />
        <ListField label="Stops that trade, %, cost on top" value={flash.tradeStops} lo={0.1} hi={5} onChange={some("tradeStops")} />
        <PickField label="Short orders" value={flash.short ? "trade" : "paper"} options={[["paper", "on paper"], ["trade", "trade"]]} onChange={(pick) => set({ short: pick === "trade" })} />
        <PickField label="Turn after an hour's sell-off" value={!flash.slow ? "off" : flash.slow.losing ? "losing" : "always"} options={[["off", "off"], ["losing", "only while the last hour lost"], ["always", "always"]]}
          onChange={(pick) => set({ slow: pick === "off" ? undefined : { trade: flash.slow?.trade ?? [8, 10], losing: pick === "losing" } })} />
        {flash.slow && <ListField label="Its TP steps that trade (empty = none)" value={flash.slow.trade} lo={1} hi={10} onChange={(trade) => set({ slow: { trade: trade.map(hourHalfStep), losing: flash.slow!.losing } })} />}
        <PickField label="TP steps above 10 (1.2 % and more), a group of their own" value={flash.far ? "on" : "off"} options={[["on", "on"], ["off", "off"]]} onChange={(pick) => set({ far: pick === "on" ? { ...HOUR_FAR, trade: HOUR_FAR.steps } : undefined })} />
        {flash.far && <ListField label="Those steps judged" value={flash.far.steps} lo={11} hi={100} onChange={(steps) => set({ far: { ...flash.far!, steps } })} />}
        {flash.far && <ListField label="Those that trade (empty = none)" value={flash.far.trade} lo={11} hi={100} onChange={(trade) => set({ far: { ...flash.far!, trade } })} />}
        {flash.far && <ListField label="Their stops, % (0.4 = 0.40 %)" value={flash.far.stops} lo={0.1} hi={5} onChange={(stops) => set({ far: { ...flash.far!, stops } })} />}
        {flash.far && <ListField label="Those stops that trade" value={flash.far.tradeStops ?? flash.far.stops} lo={0.1} hi={5} onChange={(tradeStops) => set({ far: { ...flash.far!, tradeStops } })} />}
        <PickField label="At its target an order" value={flash.run ? "run" : "close"} options={[["run", "runs on with a trailing stop"], ["close", "closes"]]} onChange={(pick) => set({ run: pick === "run" ? HOUR_RUN : undefined })} />
        {flash.run && <NumberField label="It runs on up to TP step" value={flash.run.steps} min={1} max={100} onChange={(steps) => set({ run: { ...flash.run!, steps } })} />}
        {flash.run && <NumberField label="Its stop follows at least, %" value={flash.run.give} min={0.05} max={10} step={0.05} onChange={(give) => set({ run: { ...flash.run!, give } })} />}
        {flash.run && <NumberField label="Or this share of the target" value={flash.run.ratio} min={0} max={2} step={0.05} onChange={(ratio) => set({ run: { ...flash.run!, ratio } })} />}
        <PickField label="Larger steps lock a part of their gain" value={flash.lock ? "on" : "off"} options={[["on", "on"], ["off", "off"]]} onChange={(pick) => set({ lock: pick === "on" ? HOUR_LOCK : undefined })} />
        {flash.lock && <NumberField label="Once ahead by, %" value={flash.lock.from} min={0.05} max={20} step={0.05} onChange={(from) => set({ lock: { ...flash.lock!, from, at: Math.min(flash.lock!.at, Math.round((from - 0.05) * 100) / 100) } })} />}
        {flash.lock && <NumberField label="Their stop stands at, %" value={flash.lock.at} min={0} max={20} step={0.05} onChange={(at) => set({ lock: { ...flash.lock!, at: Math.min(at, Math.round((flash.lock!.from - 0.05) * 100) / 100) } })} />}
        <PickField label="Second turn after a new low" value={flash.again ? "on" : "off"} options={[["on", "on"], ["off", "off"]]} onChange={(pick) => set({ again: pick === "on" ? { ...HOUR_AGAIN, coins: 1 } : undefined })} />
        {flash.again && <NumberField label="The price went under the first by, %" value={flash.again.drop} min={0.1} max={20} step={0.1} onChange={(drop) => set({ again: { ...flash.again!, drop } })} />}
        <PickField label="With a crash or surge" value={!flash.rush ? "off" : flash.rush.trade.length ? "trade" : "paper"} options={[["off", "off"], ["paper", "on paper"], ["trade", "trade"]]}
          onChange={(pick) => set({ rush: pick === "off" ? undefined : { ...(flash.rush ?? { ...HOUR_RUSH, coins: 1 }), trade: pick === "trade" ? (flash.rush?.steps ?? HOUR_RUSH.steps) : [] } })} />
        <NumberField label="Small TP steps open only when so many coins turn at once (0 = always)" value={flash.together?.coins ?? 0} min={0} max={100} onChange={(coins) => set({ together: coins >= 2 ? { steps: flash.together?.steps ?? 4, coins: Math.round(coins) } : undefined })} />
        {flash.together && <NumberField label="Small means up to TP step" value={flash.together.steps} min={1} max={50} step={0.5} onChange={(steps) => set({ together: { ...flash.together!, steps: hourHalfStep(steps) } })} />}
        <ListField label="TP steps judged (1.5 = 0.15 %)" value={flash.steps} lo={1} hi={10} onChange={some("steps")} />
        <ListField label="Stops judged, %" value={flash.stops} lo={0.1} hi={5} onChange={some("stops")} />
        <label className="text-xs text-muted">Largest stop per TP, up to step (100:4)
          <input key={hourCapsText(value.slMaxByStep)} className={`mt-1 block w-44 ${FIELD}`} defaultValue={hourCapsText(value.slMaxByStep)}
            onBlur={(e) => { const caps = hourCapsOf(e.target.value); patch({ slMaxByStep: caps.length ? caps : undefined }); }} />
        </label>
      </div>
      <div className="flex flex-wrap gap-4 text-xs">
        <OverallFields value={value} onChange={patch} />
        <AxisFields value={value} onChange={patch} />
        <EntryFields value={value} onChange={patch} flash />
        <NumberField label="Most positions a candle asks the venue for, the rest bundled (0 = no limit)" value={Number(value.bundle) || 0} min={0} max={1000} onChange={(bundle) => patch({ bundle: bundle >= 10 ? Math.round(bundle) : undefined })} />
        <NumberField label="Size by target: 0 = every TP the same, 1 = every TP the same money at its target" value={Number(value.byTarget) || 0} min={0} max={1} step={0.25} onChange={(tilt) => patch({ byTarget: tilt > 0 ? tilt : undefined })} />
      </div>
      <RaisesEditor value={value} onChange={patch} />
      <PathsEditor value={value} onChange={patch} />
    </div>
  );
}

/** Every setting of the volume-shock Sets: the hourly book and, beside it, one independent book per shorter candle. */
export function HourSetsSettings({ value, onChange }: { value: HourSetsConfig; onChange: (value: HourSetsConfig) => void }) {
  const frames = (Array.isArray(value.frames) ? value.frames : []) as ({ tf: HourFrame; enabled?: boolean } & Record<string, unknown>)[];
  const left = HOUR_FRAMES.filter((tf) => !frames.some((frame) => frame.tf === tf));
  return (
    <div className="mt-3 space-y-3 border-t border-border pt-3">
      <h3 className="text-sm font-medium">Hourly candles</h3>
      <BookEditor value={value} onChange={(next) => onChange({ ...next, enabled: value.enabled })} />
      {frames.map((frame, i) => {
        const set = (next: Record<string, unknown>) => onChange({ ...value, frames: frames.map((x, k) => (k === i ? next : x)) });
        return (
          <div key={frame.tf} className="space-y-3 border-t border-border pt-3">
            <div className="flex items-center gap-3">
              <label className="flex items-center gap-2 text-sm font-medium">
                <input type="checkbox" checked={frame.enabled !== false} onChange={(e) => set({ ...frame, enabled: e.target.checked })} />
                {hourLabel(frame.tf).replace(/^./, (x) => x.toUpperCase())}
              </label>
              <button type="button" className={FIELD} onClick={() => onChange({ ...value, frames: frames.filter((_, k) => k !== i) })}>Remove</button>
            </div>
            {frame.enabled !== false && (frame.tf === "10s" ? <FlashEditor value={frame} onChange={set} /> : <BookEditor frame value={frame} onChange={set} />)}
          </div>
        );
      })}
      {!!left.length && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-medium">Add shorter candles</span>
          {left.map((tf) => <button key={tf} type="button" className={FIELD} onClick={() => onChange({ ...value, frames: [...frames, { ...hourFrameStart(tf), tf }].sort((a, b) => hourFrameSeconds(a.tf) - hourFrameSeconds(b.tf)) })}>{tf === "10s" ? "10 s" : `${tf} min`}</button>)}
        </div>
      )}
    </div>
  );
}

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
          Live mirrors Exec{live.execution?.mirror && ` · ${count.format(live.execution.mirror.mirrored)} mirrored, ${count.format(live.execution.mirror.notMirrored)} not mirrored${Object.entries(live.execution.mirror.why ?? {}).map(([why, n]) => ` (${why}: ${n})`).join("")}`} · {count.format(executed.activePositions)} active positions · {count.format(executed.activeFilledOrders)} filled orders on active positions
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
