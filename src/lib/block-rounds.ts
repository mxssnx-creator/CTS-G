/** Block rounds (server: server/pulse/block_rounds.py): a group's positions form blocks of N; after a losing one each
 * further block runs at more volume than the one before (1 + ratio x level of the original volume: count 4 with 3 steps is 4, 4, 4 = 12 positions),
 * the last step holds until the volume-weighted net is positive. Every block count 1..12 runs its own procedure. With `grow` a step has that many times the volume
 * of the step before. */
export const ROUND_RELATIONS = ["overall", "direction", "symbol", "indication", "type", "set", "step", "symbol+direction"] as const;
export type RoundRelation = (typeof ROUND_RELATIONS)[number];
export const ROUND_RELATION_LABEL: Record<RoundRelation, string> = {
  overall: "Overall (per symbol, Set, lane and direction)",
  direction: "Direction",
  symbol: "Symbol",
  indication: "Indication × direction",
  type: "Indication × type × direction",
  set: "Set × lane",
  step: "Step (indication × TP step × lane × direction)",
  "symbol+direction": "Symbol × direction",
};
export const ROUND_COUNTS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] as const;
export const ROUND_RATIO_MAX = 2;
export const ROUND_LEVEL_MAX = 11;
/** Blocks in a row, the first at the base volume: the top level + 1. */
export const ROUND_STEPS_MAX = ROUND_LEVEL_MAX + 1;
export const ROUND_PAUSE_MAX = 6;
export const ROUND_MULT_MAX = 32;
export type RoundCount = { on: boolean; ratio: number; step: boolean; maxLevel: number; pause: number; active?: number };
export type BlockRoundsConfig = {
  enabled: boolean;
  relations: RoundRelation[];
  maxMult: number;
  /** Auto (owner 2026-11-15): every block count of every relation raises while the PF of its newest autoN raise results is at least autoPf;
   * with fewer than autoMin results its manual switch holds. A count Auto switches on without a ratio of its own raises by autoRatio. */
  auto: boolean;
  autoN: number;
  autoMin: number;
  autoPf: number;
  autoRatio: number;
  grow?: number;
  counts: Record<string, RoundCount>;
};
export const ROUND_AUTO_N_MAX = 200;

export const ROUND_OFF: RoundCount = { on: false, ratio: 0, step: false, maxLevel: 1, pause: 0 };
/** The desk default = what the demo overlays carry (owner 2027-01-01): every block count 1 - 12 runs in 3 steps at 1, 1.1 and 1.2 volumes, Auto keeps the
 * ones that earn it. Ratio 0.1 read the smallest drawdown of the settings measured (docs/verification/block-steps-20270101.md). */
export const DEFAULT_BLOCK_ROUNDS: BlockRoundsConfig = {
  enabled: true,
  relations: ["step"],
  maxMult: 4,
  auto: true,
  autoN: 30,
  autoMin: 15,
  autoPf: 1,
  autoRatio: 0.1,
  counts: Object.fromEntries(ROUND_COUNTS.map((n) => [String(n), { on: true, ratio: 0.1, step: true, maxLevel: 2, pause: 0 }])),
};

/** A count's steps: 3 = three blocks in a row at 1, 1 + ratio and 1 + 2 x ratio volumes, the last held until net positive. */
export function roundSteps(c: RoundCount): number {
  return c.step ? c.maxLevel + 1 : 2;
}

export function withRoundSteps(steps: number): Pick<RoundCount, "step" | "maxLevel"> {
  const maxLevel = Math.trunc(Math.min(ROUND_STEPS_MAX, Math.max(2, steps))) - 1;
  return { step: maxLevel > 1, maxLevel };
}

function bounded(v: unknown, lo: number, hi: number, fallback: number): number {
  return typeof v === "number" && Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : fallback;
}

/** The overlay value -> a complete config. An absent key is the desk default; inside an object the server's parsing rules apply
 * (enabled only when true, a count on only when true, unreadable numbers take the off values). */
export function blockRoundsOf(raw: unknown): BlockRoundsConfig {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return structuredClone(DEFAULT_BLOCK_ROUNDS);
  const r = raw as Record<string, unknown>;
  const picked = Array.isArray(r.relations) ? ROUND_RELATIONS.filter((name) => (r.relations as unknown[]).includes(name)) : [];
  const src = r.counts && typeof r.counts === "object" && !Array.isArray(r.counts) ? (r.counts as Record<string, unknown>) : {};
  const counts: Record<string, RoundCount> = {};
  for (const n of ROUND_COUNTS) {
    const c = src[String(n)];
    if (c && typeof c === "object" && !Array.isArray(c)) {
      const o = c as Record<string, unknown>;
      counts[String(n)] = {
        on: o.on === true,
        ratio: Math.round(bounded(o.ratio, 0, ROUND_RATIO_MAX, 0) * 10000) / 10000,
        step: o.step === true,
        ...(Number(o.active) > 0 ? { active: Math.trunc(bounded(o.active, 0, 5, 0)) } : {}),
        maxLevel: Math.trunc(bounded(o.maxLevel, 1, ROUND_LEVEL_MAX, 1)),
        pause: Math.trunc(bounded(o.pause, 0, ROUND_PAUSE_MAX, 0)),
      };
    } else counts[String(n)] = { ...ROUND_OFF };
  }
  const autoN = Math.trunc(bounded(r.autoN, 1, ROUND_AUTO_N_MAX, 30));
  return {
    enabled: r.enabled === true,
    relations: picked.length ? picked : ["step"],
    maxMult: bounded(r.maxMult, 1, ROUND_MULT_MAX, 2),
    auto: r.auto === true,
    autoN,
    autoMin: Math.min(autoN, Math.trunc(bounded(r.autoMin, 1, ROUND_AUTO_N_MAX, 15))),
    autoPf: bounded(r.autoPf, 0.5, 3, 1),
    autoRatio: bounded(r.autoRatio, 0.05, ROUND_RATIO_MAX, 1),
    ...(Number(r.grow) > 0 ? { grow: bounded(r.grow, 1.05, 5, 1.5) } : {}),
    counts,
  };
}

/** The largest multiple one entry can get: 1 + every switched-on count at its top level, for every selected relation, under the ceiling. */
export function blockRoundsMax(cfg: BlockRoundsConfig): number {
  if (!cfg.enabled) return 1;
  if (cfg.grow) return Math.min(cfg.maxMult, cfg.grow ** Math.max(1, ...Object.values(cfg.counts).map((c) => ((c.on || cfg.auto) && c.step ? c.maxLevel : 1))));
  let add = 0;
  for (const n of ROUND_COUNTS) {
    const c = cfg.counts[String(n)];
    // with Auto any count may raise (its own ratio, else the Auto ratio)
    const ratio = c?.ratio && c.ratio > 0 ? c.ratio : cfg.auto ? cfg.autoRatio : 0;
    if (c && (c.on || cfg.auto) && ratio > 0) add += ratio * (c.step ? c.maxLevel : 1);
  }
  return Math.min(cfg.maxMult, 1 + add * cfg.relations.length);
}
