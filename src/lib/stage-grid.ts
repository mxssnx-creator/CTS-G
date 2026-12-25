export const STAGE_ORDER = ["base", "main", "real", "exec"] as const;
export type StageName = (typeof STAGE_ORDER)[number];

export const STAGE_LABEL = { base: "Base", main: "Main", real: "Real", exec: "Exec" } as const;
export const LONG_COUNTS = [10, 20, 30, 40, 50] as const;
export const BASE_SHORT_COUNTS = [4, 6, 8, 9, 12, 15, 16] as const;
export const BASE_SHORT_DEFAULT_COUNTS = [6, 9, 12, 15] as const;
export const SHORT_COUNTS = [4, 8, 12, 16] as const;
export const LATE_SHORT_COUNTS = [...SHORT_COUNTS, 20, 24, 28, 30] as const;
export const EXEC_SHORT_DEFAULT_COUNTS = [20] as const;
export const LAST_COUNTS = [1, 2, 3, 4, 5] as const;
export const SIGN_MODES = ["positive", "negative"] as const;
export const LONG_MODES = ["none", "inherit"] as const;
type SignMode = (typeof SIGN_MODES)[number];
type LongMode = (typeof LONG_MODES)[number];

export type StageWindows = {
  short: number[];
  last: number[];
  shortModes: SignMode[];
  lastModes: SignMode[];
};
export type StageGridConfig = {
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
    const short = selected(choices, value.short, defaults);
    return {
      short,
      last: selected(LAST_COUNTS, value.last),
      shortModes: selected(SIGN_MODES, value.shortModes),
      lastModes: selected(SIGN_MODES, value.lastModes),
    };
  }
  function downstream(name: Exclude<StageName, "base">) {
    return { ...stage(name), longModes: selected(LONG_MODES, inputFor(name).longModes) };
  }
  return {
    enabled: raw !== false && input.enabled !== false,
    base: { ...stage("base"), long: selected(LONG_COUNTS, inputFor("base").long) },
    main: downstream("main"),
    real: downstream("real"),
    exec: downstream("exec"),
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

export type HourSetsReport = {
  enabled: boolean;
  phase: string;
  sets?: number;
  symbols?: number;
  open?: number;
  hours?: number;
  hoursPositive?: number;
  /** Block adds of the Exec orders: closed adds, their PF, and the PF of Exec orders and adds together. */
  block?: { at: number; volume: number; adds: number; pf: number; with: number };
  stages?: { stage: string; sets: number; orders: number; pf: number; passing?: number; lanes?: string[] }[];
};

export type StageGridFigures = {
  /** Every order of the stage's Sets, before a lane of the stage judged them. */
  all?: StageEvidence;
  /** Sets with a lane in the stage, and those with a lane the stage validated. */
  sets?: number;
  setsPassed?: number;
  configured: number;
  evaluated: number;
  sampleFull: number;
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
  baseSets: number;
  stages: Record<StageName, StageGridFigures>;
  postStages?: Record<StageName, StageEvidence>;
  validatedBase?: StageEvidence;
};
export type StageGridSelection = {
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
