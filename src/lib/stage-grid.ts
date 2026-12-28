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
export const LAST_COUNTS = [1, 2, 3, 4, 5] as const;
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
      last: selected<number>([0,...LAST_COUNTS,6], value.last, LAST_COUNTS),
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

export type StageGridFigures = {
  reachedSets?: number;
  validSets?: number;
  openPositions?: number;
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
