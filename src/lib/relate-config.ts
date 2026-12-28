export const RELATE_SOURCES = ["config", "configAll", "overall", "symbol", "direction", "indication", "strategy", "coordination", "range", "step"] as const;
export type RelateSource = (typeof RELATE_SOURCES)[number];
export type RelateConfig = {
  id: string; enabled: boolean; steps: number; ratio: number; mode: "shared" | "additive";
  sources: RelateSource[]; lastN: number; minTrades: number; minPf: number; maxStack: number; maxSlRatio: number; maxLossRun: number;
  /** "loss" (default): one level per losing close, a win resets; "win": one level per winning close, a loss resets; "every": every subsequent order, up to steps. */
  trigger: "win" | "every" | "loss";
  /** Loss path only. Next volume is the previous losing volume × this factor (default 2.5). Absent on the 1+ratio ladder. */
  lossVolumeMultiplier?: number;
  /** Active: the first k levels of a run are counted at the base volume, raises start at level k + 1; absent / 0 = off (2026-12-18). */
  active?: number;
  autoLoss?: boolean;
  /** Only entries of these TP ranges raise and teach the policy; absent = every range (owner 2026-12-18). */
  ranges?: RelateRange[];
  /** The policy's own raised volume must not be in deficit: a deficit pauses its raises until their paper result earned it back (owner 2026-12-18). */
  guard?: boolean;
  /** Raise only while these relations themselves pass gatePf (default minPf) on their last N; absent or empty = no gate (2026-12-18). */
  gate?: RelateSource[];
  gatePf?: number;
};
export const RELATE_RANGES = ["micro", "minimal", "short", "normal", "long", "wide"] as const;
export type RelateRange = (typeof RELATE_RANGES)[number];
export const DEFAULT_RELATE_CONFIG: RelateConfig = { id: "relate-12", enabled: false, steps: 12, ratio: .2,
  mode: "shared", sources: ["config", "symbol"], lastN: 250, minTrades: 60, minPf: 1.1, maxStack: 8, maxSlRatio: 1.25, maxLossRun: 0,
  trigger: "loss", lossVolumeMultiplier: 2.5 };

export const AUTO_LOSS_RELATE: RelateConfig = {
  ...DEFAULT_RELATE_CONFIG, id: "relate-loss", autoLoss: true, trigger: "loss",
  sources: ["config"], steps: 5, maxLossRun: 5, minTrades: 200, lastN: 200,
  maxSlRatio: 1.25, ratio: .4,
};

/** Invalid policies are refused whole; silently changing a sizing policy would reuse the wrong evidence. */
export function relateConfigs(raw: unknown): RelateConfig[] {
  if (raw == null) return [structuredClone(DEFAULT_RELATE_CONFIG)];
  if (!Array.isArray(raw) || !raw.length || raw.length > 12) throw new Error("Relate requires 1–12 independent policies");
  const ids = new Set<string>();
  return raw.map((item) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) throw new Error("Invalid Relate policy");
    const patch = item as Record<string, unknown>;
    const ratioSpecified = Object.prototype.hasOwnProperty.call(patch, "ratio");
    const multSpecified = Object.prototype.hasOwnProperty.call(patch, "lossVolumeMultiplier");
    const c = { ...DEFAULT_RELATE_CONFIG, ...item } as RelateConfig;
    if (typeof c.id !== "string" || !c.id || c.id.length > 64 || ids.has(c.id)) throw new Error("Relate IDs must be unique");
    ids.add(c.id);
    if (typeof c.enabled !== "boolean" || !["shared", "additive"].includes(c.mode)) throw new Error("Invalid Relate mode");
    if (!["win", "every", "loss"].includes(c.trigger)) throw new Error("Invalid Relate trigger");
    for (const [key, lo, hi, integer] of [
      ["steps",2,15,true], ["lastN",10,1000,true], ["minTrades",5,1000,true],
      ["maxLossRun",0,12,true], ["ratio",.2,6,false], ["minPf",1.000001,100,false], ["maxStack",1,8,false], ["maxSlRatio",.01,1.25,false],
    ] as const) {
      const n = c[key];
      if (typeof n !== "number" || !Number.isFinite(n) || n < lo || n > hi || (integer && !Number.isInteger(n))) throw new Error(`Invalid Relate ${key}`);
    }
    if (c.minTrades > c.lastN || Math.abs(c.ratio*5-Math.round(c.ratio*5))>1e-9) throw new Error("Invalid Relate sample or ratio step");
    const ratioIsDefault = Math.abs(c.ratio - 0.2) <= 1e-12;
    // Same rule as the server: loss × 2.5 unless a non-default ratio was named and no multiplier was.
    if (c.trigger !== "loss" || (ratioSpecified && !ratioIsDefault && !multSpecified)) delete c.lossVolumeMultiplier;
    else {
      if (!multSpecified) c.lossVolumeMultiplier = 2.5;
      const m = c.lossVolumeMultiplier;
      if (typeof m !== "number" || !Number.isFinite(m) || m < 1.25 || m > 8) throw new Error("Invalid Relate lossVolumeMultiplier");
    }
    if (!Array.isArray(c.sources) || !c.sources.length || c.sources.some(s => !RELATE_SOURCES.includes(s))) throw new Error("Invalid Relate sources");
    if (c.ranges !== undefined && c.ranges !== null) {
      if (!Array.isArray(c.ranges) || !c.ranges.length || c.ranges.some(r => !RELATE_RANGES.includes(r))) throw new Error("Invalid Relate ranges");
      c.ranges = RELATE_RANGES.filter(r => c.ranges!.includes(r));
    }
    if (c.guard !== undefined && typeof c.guard !== "boolean") throw new Error("Invalid Relate guard");
    if (c.active !== undefined && c.active !== null && c.active !== 0) {
      if (typeof c.active !== "number" || !Number.isInteger(c.active) || c.active < 1 || c.active > 12 || c.active >= c.steps) throw new Error("Invalid Relate active");
    } else delete c.active;
    if (c.gate !== undefined && c.gate !== null) {
      if (!Array.isArray(c.gate) || c.gate.some(s => !RELATE_SOURCES.includes(s))) throw new Error("Invalid Relate gate");
      c.gate = RELATE_SOURCES.filter(s => c.gate!.includes(s));
      if (!c.gate.length) delete c.gate;
    }
    if (c.gatePf !== undefined && c.gatePf !== null && (typeof c.gatePf !== "number" || !Number.isFinite(c.gatePf) || c.gatePf < 1.000001 || c.gatePf > 100)) throw new Error("Invalid Relate gatePf");
    if (c.autoLoss !== undefined && typeof c.autoLoss !== "boolean") throw new Error("Invalid Relate autoLoss");
    if (c.autoLoss && (c.trigger !== "loss" || c.sources.some(s => s !== "config") || c.gate?.length || c.guard ||
      c.minTrades < 200 || c.maxLossRun < 1 || c.maxLossRun > 5 || (c.active ?? 0) >= c.maxLossRun))
      throw new Error("Auto loss requires the exact config, 200+ samples, 1–5 losses and fewer skipped levels");
    if (!c.autoLoss) delete c.autoLoss;
    return { ...c, sources: RELATE_SOURCES.filter(s => c.sources.includes(s)) };
  });
}
