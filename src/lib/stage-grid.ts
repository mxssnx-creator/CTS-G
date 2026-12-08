export const STAGE_ORDER = ["base", "main", "real", "exec"] as const;
export type StageName = (typeof STAGE_ORDER)[number];

export const STAGE_LABEL = { base: "Base", main: "Main", real: "Real", exec: "Exec" } as const;
export const LONG_COUNTS = [10, 20, 30, 40, 50] as const;
export const BASE_SHORT_COUNTS = [6, 9, 12, 15] as const;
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
    const configuredShort = name === "base" && Array.isArray(value.short)
      ? value.short.map((count) => ({ 4: 6, 8: 9, 12: 12, 16: 15 } as Record<number, number>)[Number(count)] ?? count)
      : value.short;
    const choices = name === "base" ? BASE_SHORT_COUNTS
      : name === "real" || name === "exec" ? LATE_SHORT_COUNTS : SHORT_COUNTS;
    const defaults = name === "exec" ? EXEC_SHORT_DEFAULT_COUNTS : choices;
    const short = selected(choices, configuredShort, defaults);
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

export type StageGridFigures = {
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
