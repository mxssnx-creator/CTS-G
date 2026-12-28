import { manualFloor, STEP_PF_TP_MAX, TP_UNIT_PCT, TP_STEP_MIN, TP_STEP_MAX, TP_RANGES, type PulseOverlay } from "./config-model.ts";
import type { LiveStats } from "./live-stats.ts";

type LearnedStep = NonNullable<NonNullable<NonNullable<LiveStats["sets"]>["stepPf"]>["steps"]>[number];
/** Shared step-table defaults. Exact config policy overrides are evaluated by their own lanes. */
export function stepPfRows(overlay: PulseOverlay, learned: LearnedStep[] = []) {
  const byKey = new Map(learned.map(row => [`${row.step}:${row.side ?? 0}`, row]));
  const sides = overlay.directionMode === "split" ? [1, -1] : [0];
  const rows = [];
  for (let step = TP_STEP_MIN; step <= TP_STEP_MAX; step++) {
    const tp = Math.round(step * TP_UNIT_PCT * 1000) / 1000;
    const bucket = Math.min(step, Math.round(STEP_PF_TP_MAX / TP_UNIT_PCT));
    const manual = manualFloor(tp, overlay);
    const range = TP_RANGES.find(range => step >= range.lo && step <= range.hi);
    const rangeFloor = range && overlay.minPfByRange?.[range.id];
    const rangeDefault = range && overlay.autoPfDefaultByRange?.[range.id];
    const high = Math.max(overlay.minPfStepAutoLow, overlay.minPfStepAutoHigh);
    const staticFloor = Math.min(high, Math.max(overlay.stageBlockPf ? overlay.minPfStepAutoLow : 1, manual));
    const fallback = rangeFloor ?? (overlay.stageLastN.enabled && overlay.minPfStepAuto && rangeDefault != null
      ? Math.min(high, Math.max(overlay.minPfStepAutoLow, rangeDefault)) : staticFloor);
    for (const side of sides) {
      const evidence = byKey.get(`${bucket}:${side}`);
      const auto = overlay.minPfStepAuto ? evidence?.auto : undefined;
      const source = rangeFloor != null ? "Range override" : auto != null ? "Auto" :
        overlay.stageLastN.enabled && overlay.minPfStepAuto && rangeDefault != null ? "Auto fallback" : "Manual";
      const used = rangeFloor ?? (auto != null ? Math.min(high, auto) : fallback);
      rows.push({ step, tp, bucket, side, manual, fallback, used, source, evidence });
    }
  }
  return rows;
}
