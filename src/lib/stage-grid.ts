export const STAGE_ORDER = ["base", "main", "real", "exec"] as const;
export type StageName = (typeof STAGE_ORDER)[number];

export const STAGE_LABEL = { base: "Base", main: "Main", real: "Real", exec: "Exec" } as const;
export const LONG_COUNTS = [10, 20, 30, 40, 50] as const;
export const BASE_SHORT_COUNTS = [4, 6, 8, 9, 12, 15, 16] as const;
export const BASE_SHORT_DEFAULT_COUNTS = [6, 9, 12, 15] as const;
export const SHORT_COUNTS = [4, 8, 12, 16] as const;
export const LATE_SHORT_COUNTS = [...SHORT_COUNTS, 20, 24, 28, 30] as const;
export const EXEC_SHORT_COUNTS = [4,5,8,10,12,15,16,20,24,28,30] as const;
export const EXEC_SHORT_DEFAULT_COUNTS = [20] as const;
export const LAST_COUNTS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] as const;
export const SIGN_MODES = ["positive", "negative"] as const;
export const LONG_MODES = ["none", "inherit"] as const;
type SignMode = (typeof SIGN_MODES)[number];
type LongMode = (typeof LONG_MODES)[number];

export type StageWindows = {
  longOnly: boolean;
  short: number[];
  last: number[];
  shortModes: SignMode[];
  lastModes: SignMode[];
};
export const STAGE_PROFILES = ["activity","stable03"] as const;
export type StageGridConfig = {
  continuous: boolean;
  parallel: (typeof STAGE_PROFILES)[number][];
  stress2bp: boolean;
  stressBps: number;
  mainHalfSize: number;
  mainHalves: boolean;
  enabled: boolean;
  base: StageWindows & { long: number[] };
} & Record<Exclude<StageName, "base">, StageWindows & { longModes: LongMode[] }>;

function selected<T>(choices: readonly T[], raw: unknown, defaults: readonly T[] = choices): T[] {
  const valid = Array.isArray(raw) ? choices.filter((choice) => raw.includes(choice)) : [];
  return valid.length ? valid : [...defaults];
}

export function stageGridOf(raw: unknown): StageGridConfig {
  const input = raw && typeof raw === "object" ? raw as Record<string, unknown> : {};
  function inputFor(name: StageName) {
    const value = input[name];
    return value && typeof value === "object" ? value as Record<string, unknown> : {};
  }
  function stage(name: StageName): StageWindows {
    const value = inputFor(name);
    const choices = name === "base" ? BASE_SHORT_COUNTS : name === "real" || name === "exec" ? LATE_SHORT_COUNTS : SHORT_COUNTS;
    const defaults = name === "base" ? BASE_SHORT_DEFAULT_COUNTS : name === "exec" ? EXEC_SHORT_DEFAULT_COUNTS : choices;
    const short = selected<number>([0,...(name === "exec" ? EXEC_SHORT_COUNTS : choices)], value.short, defaults);
    return {
      short,
      longOnly: typeof value.longOnly === "boolean" ? value.longOnly : Object.keys(value).length === 0,
      last: selected<number>([0,...LAST_COUNTS], value.last, LAST_COUNTS.slice(0,5)),
      shortModes: selected(SIGN_MODES, value.shortModes),
      lastModes: selected(SIGN_MODES, value.lastModes),
    };
  }
  function downstream(name: Exclude<StageName, "base">) {
    const options = stage(name);
    const longModes = selected(LONG_MODES, inputFor(name).longModes);
    if (!options.short.some(Boolean) && !options.last.some(Boolean) && !longModes.includes("inherit")) longModes.push("inherit");
    return { ...options, longModes };
  }
  const base = stage("base");
  const long = selected<number>([0,10,12,20,30,40,50], inputFor("base").long, LONG_COUNTS);
  const children = {main: downstream("main"), real: downstream("real"), exec: downstream("exec")};
  if (!long.some(Boolean) && [base,...Object.values(children)].some(s => !s.short.some(Boolean) && !s.last.some(Boolean))) {
    long.push(LONG_COUNTS[0]);
  }
  return {
    continuous: input.continuous === true,
    parallel: selected(STAGE_PROFILES, input.parallel, []),
    stress2bp: input.stress2bp === true,
    stressBps: [0.5,1,1.5,2].find(x => x === input.stressBps) ?? 2,
    mainHalfSize: [2,3,4,5].find(x => x === input.mainHalfSize) ?? 5,
    mainHalves: input.mainHalves === true,
    enabled: raw !== false && input.enabled !== false,
    base: { ...base, long },
    ...children,
  };
}

export const END_WINDOWS = [1, 5, 10, 15, 20, 25, 30] as const;
export const END_PAUSES = [0, 1, 2, 3, 4, 5, 6, 7, 8] as const;
export const END_NEXTS = [1, 2, 3, 4, 5, 6, 7, 8] as const;
/** The last evaluation of Exec (server/pulse/exec_lanes.py): every window x pause x next combination is a lane with orders of its own. */
export type ExecEndConfig = { enabled: boolean; windows: number[]; pause: number[]; next: number[] };

export function execEndOf(raw: unknown): ExecEndConfig {
  const input = raw && typeof raw === "object" ? raw as Record<string, unknown> : {};
  return {
    enabled: input.enabled === true,
    windows: selected<number>(END_WINDOWS, input.windows, [20]),
    pause: selected<number>(END_PAUSES, input.pause, [0]),
    next: selected<number>(END_NEXTS, input.next, [1]),
  };
}

/** Volume-shock Sets on hourly candles. Keys beside `enabled` (volumes, stops, lanes ...) belong to the engine and pass through unchanged. */
export type HourSetsConfig = { enabled: boolean } & Record<string, unknown>;

export function hourSetsOf(raw: unknown): HourSetsConfig {
  const input = raw && typeof raw === "object" && !Array.isArray(raw) ? raw as Record<string, unknown> : {};
  return { ...input, enabled: input.enabled === true };
}

/** The Block add (one more volume 1.5 stops in favour) is on unless it was switched off. */
export function hourBlockOn(config: HourSetsConfig): boolean {
  const block = config.block as { enabled?: unknown } | boolean | undefined;
  return !(block === false || (typeof block === "object" && block !== null && block.enabled === false));
}

/** Whose orders a procedure of the Auto block sizes and of Relate -Overall follows. */
export const HOUR_PARTIES = [["overall", "all orders"], ["type", "type"], ["indication", "indication"], ["symbol", "symbol"], ["step", "TP step and stop"], ["set", "each Set"]] as const;
type HourJudge = { judge?: "count"; relations?: string[]; last?: number; atLeast?: number; ask?: "weak" | "strong"; votes?: number; windows?: number[]; every?: number; weigh?: boolean; validated?: boolean };
export type HourBlock = { enabled?: boolean; at?: number; volume?: number; auto?: HourJudge | boolean; sizes?: number[]; ratio?: number | "stop"; times?: number; within?: number; room?: number; active?: HourActive; sides?: ("long" | "short")[] };
export type HourRelate = HourJudge & { enabled?: boolean; active?: number[]; ratio?: number | "back"; steps?: number; most?: number; raise?: boolean; runs?: [number, number][]; byStop?: boolean; once?: boolean; usual?: boolean; risk?: number; full?: boolean };
/** Block -Overall as lanes: every block count (1 to 12) x Active of every relation and group counts its processed orders in blocks. A block that leaves the lane behind is a step, the next block opens with more, and the volume
 * of the last step stays until the lane is net positive. `grow` "auto": what brings the open loss back with one more block of its usual orders; `risk`: an order and its raise lose at most so many percent at their stop. */
export type HourLanes = { judge?: "count"; enabled?: boolean; relations?: string[]; counts?: number[]; raise?: string[]; active?: number[]; levels?: number; ratio?: number; grow?: number | "auto"; steps?: number; full?: boolean; most?: number; risk?: number; last?: number; windows?: number[]; every?: number; volumes?: boolean };
/** What the open orders of a group say about the next one: against the side most of them are on it opens with a part of its volume, and Block -Overall, Relate and Axis raise only one that goes with them and whose coin and
 * side hold as many of them as that share of the newest orders found. */
export type HourMajority = { enabled?: boolean; against?: number; raise?: number; last?: number; dca?: boolean };
export const HOUR_MAJORITY = { against: 0.25, raise: 0.7, last: 1000, dca: true };
export const HOUR_LANE_RELATIONS = [["set", "each Set"], ["type", "type"], ["indication", "indication"], ["symbol+side+step", "symbol, side and step"], ["overall", "all orders"]] as const;
export const HOUR_LANES: HourLanes = { relations: HOUR_LANE_RELATIONS.map((x) => x[0]), counts: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], raise: ["set"], active: [0, 1, 2], steps: 6, grow: "auto", full: true, risk: 60, volumes: true, last: 100, judge: "count" };
const { judge: _judge, ...HOUR_LANES_ALONE } = HOUR_LANES;
/** The 10-second book: every lane by itself, and at most 4 % at the stop. */
const HOUR_LANES_FAST: HourLanes = { ...HOUR_LANES_ALONE, risk: 4 };

export const HOUR_BLOCK_AUTO: HourBlock = { auto: { relations: HOUR_PARTIES.map((x) => x[0]), last: 50, atLeast: 1, ask: "weak", votes: 0 }, sizes: [0.5, 1, 1.5, 2, 3], ratio: 2 };
export const HOUR_RELATE_BACK: HourRelate = { relations: ["set"], active: [0, 1, 2], ratio: "back", usual: true, full: true, risk: 60, most: 20, last: 100, atLeast: 1, ask: "strong", votes: 1, runs: [[0, 4], [0, 4], [0, 4]], judge: "count" };

/** The longest run of losses (of the newest 20 results) a group may have and still be raised; undefined = any. The engine wants one [from, to] for every active. */
export function relateRun(relate: HourRelate): number | undefined {
  const actives = Array.isArray(relate.active) ? relate.active.length : 1;
  return Array.isArray(relate.runs) && relate.runs.length === actives ? Math.max(...relate.runs.map((x) => x[1])) : undefined;
}

/** The shortest run of losses a raise waits for (3 = only Sets that lost three in a row lately); 0 = none. */
export function relateLeast(relate: HourRelate): number {
  return relateRun(relate) === undefined ? 0 : Math.min(...relate.runs!.map((x) => x[0]));
}

/** Sets one end of the band and keeps the other; bands of several actives keep their own other end. No longest = no band at all. */
export function withRelateRun(relate: HourRelate, longest: number | undefined, least?: number): HourRelate {
  const { runs, ...rest } = relate;
  const actives = Array.isArray(relate.active) ? relate.active : [0];
  if (longest === undefined) return rest;
  const top = Math.min(20, Math.max(0, Math.round(longest)));
  const old = relateRun(relate) === undefined ? undefined : runs;
  return { ...rest, active: actives, runs: actives.map((_, k): [number, number] => {
    const high = least !== undefined && old ? old[k][1] : top;
    return [Math.min(high, Math.max(0, Math.round(least ?? old?.[k][0] ?? 0))), high];
  }) };
}

/** How the Block add runs: off, one fixed size, or every size x relation a procedure of its own (the engine reads any `auto` part as Auto). */
export function hourBlockMode(config: Record<string, unknown>): "off" | "fixed" | "auto" {
  if (!hourBlockOn(config as HourSetsConfig)) return "off";
  const auto = (config.block as HourBlock | undefined)?.auto;
  return auto === true || (typeof auto === "object" && auto !== null) ? "auto" : "fixed";
}

/** How Relate runs: off, one ratio per Set, or -Overall: every relation x Active a procedure of its own, back to net positive. */
export function hourRelateMode(config: Record<string, unknown>): "off" | "set" | "overall" {
  const raw = config.relate as HourRelate | null | undefined;
  if (typeof raw !== "object" || raw === null || raw.enabled === false) return "off";
  return Array.isArray(raw.relations) ? "overall" : "set";
}

/** Block counts of -Overall (server: BLOCK_COUNTS) and its steps: 3 = three blocks in a row at 1, 1 + ratio and 1 + 2 x ratio volumes. `levels` (earlier settings) is steps - 1. */
export const HOUR_BLOCK_COUNTS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12];
export function hourBlockSteps(overall: { steps?: unknown; levels?: unknown }): number {
  const whole = (x: unknown, lo: number, hi: number): x is number => typeof x === "number" && Number.isInteger(x) && x >= lo && x <= hi;
  return whole(overall.steps, 2, 12) ? overall.steps : whole(overall.levels, 1, 11) ? overall.levels + 1 : 3;
}

/** Block -Overall (every relation x block count a procedure of its own, Auto lets the ones that earn it raise) is on unless it was switched off. */
export function hourOverallOn(config: Record<string, unknown>): boolean {
  const raw = config.overall as { enabled?: unknown } | boolean | undefined;
  return !(raw === false || (typeof raw === "object" && raw !== null && raw.enabled === false));
}

/** Axis at stage Real: of every base Set each length is a lane of its own. After so many processed orders of its relation lost in a row it opens, stays for `next` results, is otherwise asked again after `pause` more, and adds `ratio` volume while it performs. */
export type HourAxis = { enabled?: boolean; relations?: string[]; raise?: string[]; last?: number[]; next?: number; pause?: number; ratio?: number; from?: "exec" | "real"; judge?: number; atLeast?: number; proof?: number };
/** Chosen on two books, two periods and coins no study had read (docs/verification/axis-audit-seven-weeks-20270101.md): after losses, proven by ten hours of its own. It is followed and reported; no relation adds volume by default, because over 18 months a partial raised the net but lowered the PF on both coin groups. */
export const HOUR_AXIS: Required<Omit<HourAxis, "enabled">> = { relations: HOUR_PARTIES.map((x) => x[0] as string), raise: [], last: [1, 2, 3, 4], next: 3, pause: 3, ratio: 0.25, from: "exec", judge: 40, atLeast: 1.2, proof: 10 } ;

/** Absent = off, as the engine reads it. */
export function hourAxisOn(config: Record<string, unknown>): boolean {
  const raw = config.axis as HourAxis | null | undefined;
  return typeof raw === "object" && raw !== null && raw.enabled !== false;
}

/** What is traded waits for a close in this band ahead of its signal (stop distances), at most `within` candles; a part of a trailing order leaves at each of a few fixed gains, one of its Block adds at another (docs/verification/steady-hours-20270101.md). */
export type HourConfirm = { enabled?: boolean; from?: number; to?: number; within?: number; volume?: number };
export type HourHalf = { enabled?: boolean; at?: number | number[]; part?: number; add?: number; addPart?: number };
/** DCA at stage Real: only orders that passed every stage get one and teach it, per size and relation; never a wider stop. */
export type HourDca = { enabled?: boolean; sizes?: number[]; times?: number; auto?: HourJudge };
/** Block -Active: a size grows with every further candle of lost adds in a row in its relation, until one wins. */
export type HourActive = { enabled?: boolean; by?: string; from?: number; step?: number; most?: number };
export const HOUR_CONFIRM = { from: 0, to: 0.1, within: 3, volume: 1 };
export const HOUR_HALF = { at: [0.5, 1, 2], part: 0.2, add: 0.1, addPart: 0.9 };
export const HOUR_DCA: HourDca & { sizes: number[]; times: number; auto: HourJudge } = { sizes: [0.25, 0.5], times: 0.5, auto: { relations: ["type", "symbol", "set"], last: 50, atLeast: 1, ask: "strong", votes: 2 } };
export const HOUR_ACTIVE = { by: "indication", from: 2, step: 0.5, most: 2 };

/** Such a part is on when it is there and not switched off, as the engine reads it. */
export function hourPartOn(raw: unknown): boolean {
  return typeof raw === "object" && raw !== null && !Array.isArray(raw) && (raw as { enabled?: unknown }).enabled !== false;
}

/** The pre-test: an indication and direction whose paper orders of the last `days` days are under `atLeast` opens nothing that day. days 0 = off; unreadable = off, as the engine reads it. */
export function hourPretest(config: Record<string, unknown>): { days: number; atLeast: number } {
  const raw = config.pretest as { enabled?: unknown; days?: unknown; atLeast?: unknown } | null | undefined;
  const days = raw && typeof raw === "object" && raw.enabled !== false && Number.isInteger(raw.days) ? raw.days as number : 0;
  const atLeast = raw?.atLeast === undefined ? 1 : Number(raw.atLeast);
  return days >= 1 && days <= 180 && atLeast > 0 && atLeast <= 10 ? { days, atLeast } : { days: 0, atLeast: 1 };
}

/** What an Auto minimum PF can be learned for, each on its own (server/pulse/hour_book.py FLOOR_KEYS). */
export const HOUR_FLOOR_BY = ["source", "type", "source+type", "symbol", "symbol+source", "symbol+type", "side"] as const;
export type HourFloor = { last: number; by: string[]; need: number; ask: "range" | "least"; samples: number; default: number };

/** `groups.<name>.autoPf` as the engine reads it; last 0 = off. */
export function hourFloorOf(group: Record<string, unknown>): HourFloor {
  const raw = group.autoPf as Record<string, unknown> | null | undefined;
  const on = Boolean(raw) && typeof raw === "object" && !Array.isArray(raw) && raw!.enabled !== false;
  const whole = (x: unknown, d: number, lo: number, hi: number) => (Number.isInteger(x) && (x as number) >= lo && (x as number) <= hi ? x as number : d);
  const by = [...new Set((on && Array.isArray(raw!.by) ? raw!.by as string[] : ["source", "type", "source+type"]).filter((x) => (HOUR_FLOOR_BY as readonly string[]).includes(x)))];
  const need = Math.min(by.length, whole(raw?.need, Math.floor(by.length / 2) + 1, 1, HOUR_FLOOR_BY.length));
  return { last: on && by.length ? whole(raw!.last, 12, 3, 250) : 0, by, need, ask: raw?.ask === "least" ? "least" : "range",
    samples: on ? whole(raw!.samples, 20, 3, 1000) : 20, default: on && typeof raw!.default === "number" && raw!.default >= 0 && raw!.default <= 10 ? raw!.default : 0 };
}

export const HOUR_SCOPES = ["set", "symbol", "symbol+side", "symbol+stop+side", "stop+side", "signal+side", "side", "all", "step+side", "exit+side", "signal+stop+side"] as const;
export const HOUR_SCOPE_LABEL: Record<(typeof HOUR_SCOPES)[number], string> = {
  set: "own Set", symbol: "symbol", "symbol+side": "symbol + direction", "symbol+stop+side": "symbol + stop + direction",
  "stop+side": "stop + direction", "signal+side": "signal + direction", side: "direction", all: "all Sets",
  "step+side": "TP step + direction", "exit+side": "TP step, stop + direction", "signal+stop+side": "signal, stop + direction",
};
export const HOUR_FRAMES = ["10s", 1, 3, 5, 15, 30] as const;
export type HourFrame = (typeof HOUR_FRAMES)[number];
/** Seconds a candle of a frame lasts, for the order they are listed in. */
export const hourFrameSeconds = (tf: HourFrame): number => (tf === "10s" ? 10 : tf * 60);
/** "1-minute candles"; the engine's own figures name the 10-second frame -10. */
export const hourLabel = (tf?: HourFrame | number): string => (!tf || tf === 60 ? "hourly candles" : tf === "10s" ? "10-second candles" : tf < 0 ? `${-tf}-second candles` : `${tf}-minute candles`);

/** `flash` of the 10-second frame: a sudden fall of coin and market bought as both turn. Everything not listed to trade is judged on paper (hour_book.flash_of). */
export type HourFlash = { steps: number[]; stops: number[]; trade: number[]; tradeFast: number[]; tradeStops: number[]; short: boolean; slow?: { trade: number[]; losing: boolean }; far?: HourFar; together?: { steps: number; coins: number };
  run?: { steps: number; give: number; ratio: number }; lock?: { above: number; from: number; at: number }; again?: { steps: number[]; stops: number[]; gap: number; drop: number; coins?: number }; rush?: { steps: number[]; stops: number[]; trade: number[]; surge: boolean; coins?: number } };
export type HourFar = { steps: number[]; stops: number[]; trade: number[]; tradeStops?: number[] };
export function hourFlashOf(raw: unknown): HourFlash {
  const row = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const kept = (key: string, lo: number, hi: number, fallback: number[], none = false) => {
    const list = row[key];
    if (!Array.isArray(list)) return fallback;
    const good = [...new Set(list.filter((x): x is number => typeof x === "number" && x >= lo && x <= hi))].sort((a, b) => a - b);
    return good.length || (none && !list.length) ? good : fallback;
  };
  const half = (key: string, fallback: number[], none = false) => [...new Set(kept(key, 1, 100, fallback, none).map(hourHalfStep))];
  return { steps: half("steps", [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]), stops: kept("stops", 0.1, 5, Array.from({ length: 8 }, (_, k) => Math.round(15 + 5 * k) / 100)),
    trade: half("trade", [4, 5, 6, 8, 10], true), tradeFast: half("tradeFast", [3], true), tradeStops: kept("tradeStops", 0.1, 5, [0.5]), short: row.short === true, ...hourSlowOf(row.slow), ...hourFarOf(row.far), ...hourTogetherOf(row.together), ...hourMovesOf(row), ...hourAgainOf(row.again), ...hourRushOf(row.rush) };
}
/** `slow`: the turn after an hour's sell-off, traded only while the flash orders of the last hour lost together (`losing`); absent = no such Set (hour_book.slow_of). */
function hourSlowOf(raw: unknown): { slow?: { trade: number[]; losing: boolean } } {
  if (!raw || typeof raw !== "object" || (raw as { enabled?: unknown }).enabled === false) return {};
  const row = raw as { trade?: unknown; losing?: unknown };
  const trade = Array.isArray(row.trade) ? [...new Set(row.trade.filter((x): x is number => typeof x === "number" && x >= 1 && x <= 100).map(hourHalfStep))].sort((a, b) => a - b) : [];
  return { slow: { trade: trade.length || (Array.isArray(row.trade) && !row.trade.length) ? trade : [8, 10], losing: row.losing !== false } };
}
export const HOUR_FAR = { steps: [12, 15, 18, 20, 25, 30, 35, 40], stops: [0.4, 0.5, 0.75, 1] };
/** `far`: the TP steps above 10 with stops of their own, a group nothing of the smaller steps depends on; absent = no such Set (hour_book.far_of). */
function hourFarOf(raw: unknown): { far?: HourFar } {
  if (!raw || typeof raw !== "object" || (raw as { enabled?: unknown }).enabled === false) return {};
  const row = raw as Record<string, unknown>;
  const list = (key: string, usual: number[], lo: number, hi: number) => {
    const kept = Array.isArray(row[key]) ? [...new Set((row[key] as unknown[]).filter((x): x is number => typeof x === "number" && x >= lo && x <= hi))].sort((a, b) => a - b) : [];
    return kept.length ? kept : usual;
  };
  const steps = list("steps", HOUR_FAR.steps, 11, 100), stops = list("stops", HOUR_FAR.stops, 0.1, 5);
  return { far: { steps, stops, trade: Array.isArray(row.trade) && !row.trade.length ? [] : list("trade", steps, 11, 100), ...(Array.isArray(row.tradeStops) ? { tradeStops: list("tradeStops", stops, 0.1, 5).filter((x) => stops.includes(x)) } : {}) } };
}
const flashPart = (raw: unknown): Record<string, unknown> | undefined => (raw && typeof raw === "object" && !Array.isArray(raw) && (raw as { enabled?: unknown }).enabled !== false ? (raw as Record<string, unknown>) : undefined);
const flashNumber = (row: Record<string, unknown>, key: string, usual: number, lo: number, hi: number): number => (typeof row[key] === "number" && (row[key] as number) >= lo && (row[key] as number) <= hi ? (row[key] as number) : usual);
const flashList = (raw: unknown, usual: number[], lo: number, hi: number): number[] => {
  const kept = Array.isArray(raw) ? [...new Set(raw.filter((x): x is number => typeof x === "number" && x >= lo && x <= hi))].sort((a, b) => a - b) : [];
  return kept.length ? kept : usual;
};
const flashCoins = (row: Record<string, unknown>) => (Number.isInteger(row.coins) && (row.coins as number) >= 0 && (row.coins as number) <= 100 ? { coins: row.coins as number } : {});
/** `run` and `lock`: how the stop of an order moves; absent = it stands still (hour_book.moves_of). */
export const HOUR_RUN = { steps: 10, give: 0.15, ratio: 0.5 }, HOUR_LOCK = { above: 10, from: 0.8, at: 0.5 };
function hourMovesOf(row: Record<string, unknown>): Pick<HourFlash, "run" | "lock"> {
  const run = flashPart(row.run), lock = flashPart(row.lock);
  const from = lock ? flashNumber(lock, "from", 0.5, 0.05, 20) : 0, at = lock ? flashNumber(lock, "at", 0.3, 0, 20) : 0;
  return { ...(run ? { run: { steps: flashNumber(run, "steps", 10, 1, 100), give: flashNumber(run, "give", 0.15, 0.05, 10), ratio: flashNumber(run, "ratio", 0, 0.05, 2) } } : {}),
    ...(lock && from > at ? { lock: { above: flashNumber(lock, "above", 10, 0, 100), from, at } } : {}) };
}
/** the stops of the 10-second book that open orders, in percent without the cost */
export const HOUR_THIN = [0.3, 0.35, 0.4, 0.45, 0.5];
/** `again`: a coin that fell on after its first turn and turns a second time, a group of its own; absent = no such Set (hour_book.again_of). */
export const HOUR_AGAIN = { steps: [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 15, 18, 20, 25, 30, 35, 40], stops: [0.3, 0.4, 0.5], gap: 12, drop: 1 };
function hourAgainOf(raw: unknown): Pick<HourFlash, "again"> {
  const row = flashPart(raw);
  return row ? { again: { steps: flashList(row.steps, HOUR_AGAIN.steps, 1, 100), stops: flashList(row.stops, HOUR_AGAIN.stops, 0.1, 5), gap: Number.isInteger(row.gap) ? flashNumber(row, "gap", 12, 1, 1079) : 12, drop: flashNumber(row, "drop", 1, 0.1, 20), ...flashCoins(row) } } : {};
}
/** `rush`: with the move of the majors while it goes on, a short in a crash, a long in a surge; absent = no such Set (hour_book.rush_of). */
export const HOUR_RUSH = { steps: [5, 10, 15, 20, 25, 30, 40], stops: [0.3, 0.4, 0.5], trade: [] as number[], surge: false };
function hourRushOf(raw: unknown): Pick<HourFlash, "rush"> {
  const row = flashPart(raw);
  if (!row) return {};
  const steps = flashList(row.steps, HOUR_RUSH.steps, 1, 100);
  return { rush: { steps, stops: flashList(row.stops, HOUR_RUSH.stops, 0.1, 5), trade: Array.isArray(row.trade) && !row.trade.length ? [] : flashList(row.trade, steps, 1, 100), surge: row.surge === true, ...flashCoins(row) } };
}
/** `together`: the TP steps up to `steps` open only on a candle at which at least `coins` coins turn at once; absent = always (hour_book.together_of). */
function hourTogetherOf(raw: unknown): { together?: { steps: number; coins: number } } {
  if (!raw || typeof raw !== "object" || (raw as { enabled?: unknown }).enabled === false) return {};
  const { steps = 4, coins = 3 } = raw as { steps?: unknown; coins?: unknown };
  return typeof steps === "number" && steps > 0 && steps <= 50 && Number.isInteger(coins) && (coins as number) >= 2 && (coins as number) <= 100 ? { together: { steps, coins: coins as number } } : {};
}
/** The lengths a procedure of Block may judge itself by, and after how many results it chooses anew (hour_book._windows_of). */
export const HOUR_WINDOWS = { windows: [10, 20, 40, 80, 160], every: 12 };
/** "20 (14), 40 (3)": how many procedures judge by which length now. */
export const hourWindowsText = (windows: Record<string, number>): string => Object.entries(windows).map(([n, count]) => `${n} (${count})`).join(", ");
/** A TP step of the 10-second frame: 0.1 %, half steps count. */
export const hourHalfStep = (step: number): number => Math.floor(step * 2) / 2;
const flashPath = (base: HourPath[number], real: HourLane): HourPath => [base, [{ ...real, after: true }]];
const FLASH_BASE: HourLane = { n: 30, atLeast: 0.8, by: "exit+side" };
/** Base asks a PF of 0.8, Real 1.0 after Block and Relate. */
const FLASH_LANES: HourPath = flashPath([FLASH_BASE, { n: 20, below: 1, by: "all" }], { n: 400, atLeast: 1, by: "side" });
/** The TP steps above 10: every TP step and stop asks its own newest results, over four windows side by side, each an order of its own. */
const FAR_PATHS: HourPath[] = [10, 20, 30, 50, 100].map((n) => flashPath([{ ...FLASH_BASE, atLeast: 1 }], { n, atLeast: 1, by: "exit+side", next: 10 }));
/** A second turn is bought after weak results of its own step and stop: after strong ones it lost. */
const AGAIN_LANES: HourPath = [[{ n: 30, below: 1, by: "exit+side" }]];
/** What a frame added in the desk starts with. */
export const hourFrameStart = (tf: HourFrame): Record<string, unknown> => (tf === "10s"
  ? { tf, flash: { ...hourFlashOf({ trade: [3, 4, 5, 6, 8, 10], tradeFast: [1, 1.5, 2, 2.5], tradeStops: HOUR_THIN }), far: { ...HOUR_FAR, stops: [...HOUR_THIN, 0.75, 1], trade: HOUR_FAR.steps, tradeStops: HOUR_THIN }, together: { steps: 50, coins: 4 }, run: HOUR_RUN, lock: HOUR_LOCK, again: { ...HOUR_AGAIN, coins: 1 }, rush: { ...HOUR_RUSH, coins: 1 } }, slMaxByStep: [[100, 4]], byTarget: 1, dca: HOUR_DCA, bundle: 60, overall: HOUR_LANES_FAST, axis: HOUR_AXIS,
      block: { auto: { relations: ["overall", "type", "indication", "symbol", "step", "set"], last: 10, atLeast: 1.5, ask: "strong", votes: 3, windows: [20, 40, 80, 160], every: 12, weigh: true }, sizes: [0.25, 0.5, 0.75, 1], ratio: "stop", times: 4, within: 1, room: 0.3 },
      relate: { relations: ["step", "set"], active: [0], runs: [[0, 2]], ratio: "back", most: 6, byStop: true, last: 50, atLeast: 1, ask: "weak", votes: 1, once: true },
      lanes: FLASH_LANES, groups: { far: { lanes: FAR_PATHS[0], paths: FAR_PATHS }, again: { plain: true, lanes: AGAIN_LANES, paths: [AGAIN_LANES] } } }
  : { tf, stops: [2, 3, 5, 8], volumes: [3, 5, 8, 15] });
export const HOUR_STAGES = ["base", "main", "real", "exec"] as const;
/** `after`: every stage behind Base may read the results as Block and Relate made them. One Last-N window: `below` asks for a weak one (PF under the bound), `atLeast` for a strong one; `by` is whose results it reads. */
export type HourLane = { n: number; below?: number; atLeast?: number; pause?: number; next?: number; by?: string; after?: boolean };
export type HourPath = HourLane[][];
export type HourRound = { by: string; n: number; levels?: number; from?: string };

const HOUR_DEFAULT_PATH: HourPath = [[{ n: 30, below: 1 }], [{ n: 15, below: 1 }], [{ n: 15, below: 1 }]];
/** Eight chains side by side, chosen on random universes of 120 coins (docs/verification/hour-paths-20261225.md). */
export const HOUR_BROAD_PATHS: HourPath[] = [[[{n: 10, atLeast: 1, by: "side"}], [{n: 5, below: 1, by: "all"}], [{n: 30, below: 1}]],
  [[{n: 10, atLeast: 1, by: "side"}], [{n: 5, below: 1, by: "all"}], [{n: 60, atLeast: 1, by: "symbol"}]],
  [[{n: 20, atLeast: 1, by: "side"}], [{n: 10, below: 1, by: "all"}], [{n: 30, below: 1}]],
  [[{n: 20, atLeast: 1, by: "side"}], [{n: 10, below: 1, by: "all"}], [{n: 60, atLeast: 1, by: "symbol"}]],
  [[{n: 30, atLeast: 1, by: "side"}], [{n: 20, below: 1, by: "side"}], [{n: 30, below: 1}]],
  [[{n: 20, atLeast: 1, by: "side"}], [{n: 20, below: 1, by: "signal+side"}], [{n: 30, below: 1}]],
  [[{n: 10, atLeast: 1, by: "side"}], [{n: 10, below: 1, by: "signal+side"}], [{n: 60, atLeast: 1, by: "stop+side"}]],
  [[{n: 15, atLeast: 1, by: "side"}], [{n: 5, below: 1, by: "all"}], [{n: 30, below: 1}]]];

const whole = (value: unknown, lo: number, hi: number, fallback: number) => (typeof value === "number" && Number.isInteger(value) && value >= lo && value <= hi ? value : fallback);

function hourLaneOf(raw: unknown, stage = 0): HourLane | null {
  if (!raw || typeof raw !== "object") return null;
  const row = raw as Record<string, unknown>;
  const weak = "below" in row;
  const bound = weak ? row.below : row.atLeast ?? 1;
  if (typeof bound !== "number" || !(bound > 0 && bound <= 10) || whole(row.n, 1, 20000, 0) === 0) return null;
  const lane: HourLane = { n: row.n as number, [weak ? "below" : "atLeast"]: bound };
  if (whole(row.pause, 1, 50, 0)) lane.pause = row.pause as number;
  if (whole(row.next, 2, 50, 0)) lane.next = row.next as number;
  if (HOUR_SCOPES.includes(row.by as never) && row.by !== "set") lane.by = row.by as string;
  if (stage > 0 && row.after === true) lane.after = true;
  return lane;
}

function hourPathOf(raw: unknown): HourPath | null {
  if (!Array.isArray(raw)) return null;
  const path = raw.slice(0, 4).map((stage, k) => (Array.isArray(stage) ? stage : [stage]).map((lane) => hourLaneOf(lane, k)).filter((lane): lane is HourLane => lane !== null));
  return path.length && path.every((stage) => stage.length) ? path : null;
}

/** The indications and Signal sources beside the volume-shock signals (hour_book.KINDS), each range as Sets of its own. */
export const HOUR_RANGES = ["short", "medium", "long"] as const;
export const HOUR_KINDS = ["direction", "move", "active", "channel", "rsi", "turn", "ema-cross", "macd-cross", "rsi-reversal", "ema-trend", "rsi-momentum", "donchian", "bb-bounce", "cci-reversal", "obv-trend",
  "trend-reversal-reclaim", "trend-reversal-structure", "trend-reversal-impulse", "trend-reversal-pullback", "trend-reversal-rsi", "trend-reversal-psar", "trend-reversal-confluence",
  "act-breakout", "conf-breakout", "trend-eff", "supertrend", "tema-cross", "wick-reject", "narrow-range-break",
  "bb-walk", "keltner", "atr-thrust", "clv-breakout", "squeeze", "cci-trend", "range-break", "ts-momentum", "converging", "ichimoku", "adx-trend", "vwap-trend", "reg-trend", "chandelier", "new-extreme", "kama",
  "range-sweep", "rsi-reversal-x4", "trend-reversal-reclaim-x4", "trend-reversal-structure-x4", "wick-reject-x4", "range-sweep-x4"] as const;
/** Sets that are judged only among themselves; a group may have paths of its own. */
/** "6:4, 12:2, 100:1" (up to step : largest stop per TP) and back; what cannot be read is left out. */
export const hourCapsText = (raw: unknown): string => (Array.isArray(raw) ? raw : []).filter((x) => Array.isArray(x) && x.length === 2).map((x) => `${x[0]}:${x[1]}`).join(", ");
export const hourCapsOf = (text: string): [number, number][] =>
  text.split(/[,;\s]+/).map((x) => x.split(":").map(Number) as [number, number])
    .filter((x) => x.length === 2 && Number.isInteger(x[0]) && x[0] >= 1 && x[0] <= 100 && x[1] >= 0.25 && x[1] <= 5).sort((a, b) => a[0] - b[0]);
export const HOUR_GROUPS = { shock: "Volume shock", indications: "Indications", signals: "Signal sources, trend", reversal: "Signal sources, reversal", steps: "Fixed TP steps", micro: "Micro, 1-minute patterns", climax: "Sell-off bought, TP steps", flash: "Sudden fall bought, 10-second candles", slow: "Turn after an hour's sell-off, 10-second candles", far: "Sudden fall bought, TP 1.2 % and more", again: "Second turn after a new low, 10-second candles", rush: "With a crash or surge, 10-second candles", rebound: "Against a move of hours, on its first turn, TP steps" } as const;

export type HourRebound = { steps: number[]; trade: number[]; ratio: number; most: number; give: number; hold: number };
/** `rebound` as hour_book.rebound_of reads it (1-minute candles only); null = absent or off. `trade` [] = every step on paper. */
export function hourReboundOf(raw: unknown): HourRebound | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw) || (raw as { enabled?: unknown }).enabled === false) return null;
  const row = raw as Record<string, unknown>;
  const numbers = (key: string, usual: number[]) => {
    const kept = Array.isArray(row[key]) ? [...new Set((row[key] as unknown[]).filter((x): x is number => typeof x === "number" && x >= 1 && x <= 100))].sort((x, y) => x - y) : [];
    return kept.length ? kept : usual;
  };
  const one = (key: string, usual: number, lo: number, hi: number) => (typeof row[key] === "number" && (row[key] as number) >= lo && (row[key] as number) <= hi ? (row[key] as number) : usual);
  const steps = numbers("steps", [1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 32]);
  return { steps, trade: Array.isArray(row.trade) && !row.trade.length ? [] : numbers("trade", steps), ratio: one("ratio", 4, 0.5, 4), most: one("most", 2, 0.3, 10), give: one("give", 2, 0.1, 10), hold: one("hold", 24, 1, 168) };
}

/** Which ranges of an indication run, as hour_book.indications_of reads them. */
export function hourRangesOf(raw: unknown, kind: string): string[] {
  const want = raw === true ? true : raw && typeof raw === "object" ? (raw as Record<string, unknown>)[kind] : undefined;
  return want === true ? [...HOUR_RANGES] : Array.isArray(want) ? HOUR_RANGES.filter((name) => want.includes(name)) : [];
}

/** How the short, medium and long configurations of a group stand to each other: one pool, types of their own that share the windows over a coin or a direction, or nothing shared. */
export type HourRangeMode = "pooled" | "types" | "apart";
export const hourRangeMode = (group: { ranges?: unknown; together?: unknown }): HourRangeMode => (!group.ranges ? "pooled" : group.together === true ? "types" : "apart");
export const hourRangeModePatch = (mode: HourRangeMode, ranges?: unknown) => ({
  ranges: mode === "pooled" ? undefined : ranges && typeof ranges === "object" ? ranges : { short: {}, medium: {}, long: {} }, together: mode === "types" ? true : undefined });

export function hourRangeToggled(raw: unknown, kind: string, range: string): Record<string, string[]> {
  const now = Object.fromEntries(HOUR_KINDS.map((name) => [name, hourRangesOf(raw, name)]));
  now[kind] = HOUR_RANGES.filter((name) => (name === range) !== now[kind].includes(name));
  return Object.fromEntries(Object.entries(now).filter(([, names]) => names.length));
}

/** The chains the engine runs for this configuration: `lanes` first, then the parallel `paths` (hour_book.paths_of). */
export function hourPathsOf(config: Record<string, unknown>): HourPath[] {
  const paths = [hourPathOf(config.lanes) ?? HOUR_DEFAULT_PATH, ...(Array.isArray(config.paths) ? config.paths : []).map(hourPathOf).filter((path): path is HourPath => path !== null)];
  return paths.filter((path, i) => paths.findIndex((other) => JSON.stringify(other) === JSON.stringify(path)) === i);
}

export function hourPathsPatch(paths: HourPath[]): { lanes: HourPath; paths: HourPath[] } {
  const clean = JSON.parse(JSON.stringify(paths)) as HourPath[];      // a cleared key is absent, as the engine reads it
  return { lanes: clean[0] ?? HOUR_DEFAULT_PATH, paths: clean.slice(1) };
}

export type HourSetsReport = {
  tf?: number;
  /** The parallel paths beside `stages`, and the Exec orders of all of them. */
  paths?: NonNullable<HourSetsReport["stages"]>[];
  exec?: { sets: number; orders: number; pf: number };
  rounds?: { by: string; n: number; levels: number; from: string; raised: number }[];
  groups?: Partial<Record<keyof typeof HOUR_GROUPS, { paths: number; sets: number } & Record<"base" | "main" | "exec", { sets: number; orders: number; pf: number }>>>;
  frames?: HourSetsReport[];
  /** The pre-test: how many indications x directions are read, and those kept on paper today. */
  pretest?: { days: number; atLeast: number; configs: number; off: string[] };
  /** The Auto minimum PF per group: orders it let open and kept on paper, and per relation how many of its groups chose which lowest PF. */
  autoPf?: { group: string; last: number; need: number; by: string[]; ask: string; orders: number; pf: number; paper: number; pfPaper: number; floors: number[]; default: number; samples: number; chosen: Record<string, { groups: number; default: number; least: number[]; capped: number }> }[];
  enabled: boolean;
  phase: string;
  sets?: number;
  symbols?: number;
  open?: number;
  hours?: number;
  hoursPositive?: number;
  /** Block adds of the Exec orders: closed adds, their PF, and the PF of Exec orders and adds together. */
  /** Auto lanes per group and direction: the windows chosen for today. */
  auto?: Record<string, string[]>;
  relate?: { orders: number; raised: number; pfPlain: number; pf: number; netPlain: number; net: number; sets: number; raisingNow: number; raises?: boolean; back?: { relation: string; active: number; groups: number; raised: number; pf: number; works: number }[] };
  overall?: { relation: string; count: number; active?: number; steps?: Record<string, number>; groups: number; raised: number; working: number; orders: number; pf: number; raises: boolean; windows?: Record<string, number> }[];
  axis?: { orders: number; pf: number; net: number; ratio: number; next: number; pause: number; from: string; lanes: { relation: string; last: number; raises: boolean; groups: number; open: number; held: number; orders: number; pf: number }[] };
  block?: { at?: number; volume?: number; adds: number; pf: number; with: number; sizes?: { at: number; ratio: number; followed: number; pfPaper: number; adds: number; volume: number; pf: number; works: Record<string, [number, number]> ; windows?: Record<string, number>}[]; active?: { by: string; from: number; adds: number; pf: number } };
  dca?: { sizes: { at: number; ratio: number; followed: number; pfPaper: number; adds: number; volume: number; pf: number; works: Record<string, [number, number]> }[] };
  confirm?: { signals: number; opened: number; closed: number; pf: number };
  stages?: { stage: string; sets: number; orders: number; pf: number; passing?: number; lanes?: string[] }[];
};

export type StageGridFigures = {
  reachedSets?: number;
  validSets?: number;
  openPositions?: number;

  /** Every order of the stage's Sets, before a lane of the stage judged them. */
  all?: StageEvidence;
  /** Sets with a lane in the stage, and those with a lane the stage validated. */
  sets?: number;
  setsPassed?: number;
  configured: number;
  evaluated: number;
  sampleFull: number;
  requestedSlots?: number;
  availableSlots?: number;
  maxUsable?: number;
  minMissing?: number | null;
  qualified: number;
  negativeShort?: number;
  negativeLast?: number;
  samplePct: number;
  orders: number;
  gain: number;
  loss: number;
  pf: number | null;
};
type StageEvidence = Pick<StageGridFigures, "orders" | "gain" | "loss" | "pf">;
export type StageGridReport = {
  profiles?: Record<string,number>;
  baseSets: number;
  stages: Record<StageName, StageGridFigures>;
  postStages?: Record<StageName, StageEvidence>;
  validatedBase?: StageEvidence;
};
export type StageGridSelection = {
  openPositions?: Partial<Record<StageName, number>>;
  executedOpen?: number;
  windows: Partial<Record<StageName, { long: number; short: number; last: number; shortMode: SignMode; lastMode: SignMode }>>;
  id?: string;
  parentIds: Partial<Record<StageName, string>>;
  setIds?: Partial<Record<StageName, string>>;
  selectedBlocks?: Partial<Record<StageName, Partial<Record<"long" | "short" | "last", StageEvidence>>>>;
  selectedWindows?: Partial<Record<StageName, StageEvidence>>;
  selectedFloors?: Partial<Record<StageName, Partial<Record<"long" | "short" | "last" | "total", number>>>>;
  validatedBase?: StageEvidence;
  postStages?: Partial<Record<StageName, StageEvidence>>;
};

export function postStageEvidence(grid: Pick<StageGridSelection, "postStages" | "validatedBase"> | undefined, stage: StageName) {
  if (stage === "base" && grid?.validatedBase) return grid.validatedBase;
  return grid?.postStages?.[stage];
}
