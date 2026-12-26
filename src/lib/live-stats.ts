import type { HourSetsReport, StageGridReport } from "./stage-grid.ts";
import type { SetIndexRow } from "./sets-view.ts";
export type LiveOpen = {
  symbol: string;
  side: string;
  qty: number;
  entry: number;
  px: number | null;
  uPnlPct: number;
  ageS: number;
  reason: string;
  sl: number;
  tp: number;
  slOid?: string;
  tpOid?: string;
  secSl?: number;
  secTp?: number;
  secSlOid?: string;
  secTpOid?: string;
  controls?: boolean;
  ctrlVerified?: boolean;
  ctrlUndercovered?: boolean;
  closePosition?: boolean;
  ctrlQty?: number;
  overall?: boolean;
  security?: boolean;
  connection?: string;
  connType?: string;
  unit?: string;
  slRatio?: number;
  trailKey?: string;
  slPct?: number;
  tpPct?: number;
  setId?: string;
  execLaneId?: string;
  filledOrders?: number;
  pack?: string;
  clientId?: string;
  ours?: boolean;
  indKind?: string;
};

export type PfEvidence = {
  pfFinite?: number | null;
  pfState?: "finite" | "no-loss" | "empty" | "flat";
  netGain?: number;
  netLoss?: number;
};

export type CostModel = {
  paperCostPct?: number;
  slippageAllowancePct?: number;
  executionSlippage?: string;
  error?: string;
  symbols?: Record<string, { makerRate: number | null; takerRate: number | null; source: string }>;
};

export type LanePfDetail = PfEvidence & {
  n?: number;
  count?: number;
  avgR?: number;
  ratio?: number;
  pf?: number;
  costPct?: number;
  netPct?: number;
  netSumPct?: number;
  grossPct?: number;
};

export type LiveClosed = {
  t: number;
  symbol: string;
  side: string;
  qty: number;
  entry: number;
  exit: number;
  pnl: number;
  pnl_pct: number;
  net_pnl_pct?: number | null;
  fees_usdt?: number | null;
  fee_source?: string;
  reason: string;
  hold_s: number;
  set_id?: string;
  pack?: string;
  sl_ratio?: number;
  trail_key?: string;
  /** Which lane closed it (bingx-x01 or bingx-x02). The overall snapshot sets it; a lane view filters on it. */
  connection?: string;
  connType?: string;
  unit?: string;
};

/** Post-Base standard figures: the effective PF of the Sets that pass Base validation, the unfiltered PF of every
 * Set (all configured Sets), and the share of Sets validated, in total and per strategy pack. */
export type PfPool = PfEvidence & { pf: number; n: number; sets: number };
/** One stage's figures over the Sets that pass it (`pfBase.stages`): `n` is the window orders behind the PF, `orders` all orders of the stage's Set. */
export type StageFigure = PfEvidence & { sets: number; pct: number; pf: number; meanPf: number; n: number; orders: number };
/**
 * One last-N window on its own (`pfBase.windows`): the Sets of the stage's population that pass THIS window alone (`pop` of them are judged: all Sets for Base,
 * the Base-passing Sets for Main, the Main-passing Sets for Real), their share of that population (`pct`) and of every configured Set (`pctAll`), the pooled PF of
 * the orders this window reads (`pf`, `orders` behind it) and the mean of the Sets' own PFs. `n` is the configured window (a list for the Main short and
 * Negative candidates), `chosen` (Main short) how many Sets run each candidate, `mode` (minimal windows) positive / negative / both.
 */
export type WindowFigure = PfEvidence & {
  on: boolean;
  n: number | number[] | null;
  pop: number;
  sets: number;
  pct: number;
  pctAll: number;
  pf: number | null;
  meanPf: number | null;
  orders: number;
  chosen?: Record<string, number>;
  configuredSets?: Record<string, number>;
  samples?: { population: number; full: number; insufficient: number; unavailable: number; disabled: number; pct: number | null; at: number | null; oldestAt: number | null; basis: string };
  mode?: "positive" | "negative" | "both" | "avgpositive" | "avgnegative" | "avgboth";
  role?: "coordination";
};
export type WindowKey = "baseLong" | "baseShort" | "baseMinimal" | "mainLong" | "mainShort" | "mainMinimal" | "negative" | "real" | "realNeg";
export type PfBase = {
  /** The end figure: the pool of the Sets that pass every gate (Base and Main). */
  base: PfPool;
  /** The pool of the Sets that pass the Base gate alone. */
  baseOnly?: PfPool;
  /** The same pools with one Set per identical tape: Sets whose exits never differ trade the same orders, so `base` counts those orders once per copy. */
  baseDistinct?: PfPool;
  baseOnlyDistinct?: PfPool;
  /** How many Sets traded, how many distinct tapes they make (`copies` are the rest), the largest group of identical Sets and the validated distinct share. */
  distinct?: { traded: number; tapes: number; copies: number; largestGroup: number; valid: number; validPct: number; baseOnly: number };
  /** The same window orders, one result per entry (the best-ranked Set's): a pack's Sets share entries, the pool counts each once per Set. */
  baseEntry?: { pf: number; entries: number; orders: number; setsPerEntry: number };
  baseOnlyEntry?: { pf: number; entries: number; orders: number; setsPerEntry: number };
  /** Main PF-passing Sets over their Main long windows. */
  main?: PfPool & { on: boolean; lastN: number | number[] };
  /** Main windows of all final PF-validated Sets, including the separate Negative lane. */
  mainAllLanes?: PfPool & { lastN: number | number[] };
  /** The Main Sets of every Base-passing Set. */
  processed?: PfPool & { orders: number; lastN: number | number[] };
  /** Real stage: the Real Sets (orders opened while Base and Main passed) of the Sets valid on the positive lane, over the Real last N. */
  real?: { pf: number; sets: number; n?: number; orders: number; lastN: number | number[]; on: boolean };
  /** Real stage, Negative lane: the Real Negative Sets of the Sets valid on it. */
  realneg?: { pf: number; sets: number; n?: number; orders: number; lastN: number | number[]; on: boolean };
  stageSets?: { base: number; main: number; negative: number; real: number; realNeg: number };
  /** Per stage, over the Sets that pass it (never over all Sets): how many, their share of every configured Set, the pooled PF and the mean of their own PFs. */
  stages?: Record<"base" | "main" | "real" | "realNeg" | "valid", StageFigure> & { allSets: number };
  /** Per last-N window (Base long / short / minimal, Main long / short / minimal, Negative, Real, Real Negative), each judged on its own. */
  windows?: Record<WindowKey, WindowFigure>;
  validatedBasePct?: number;
  unfiltered: PfPool;
  total?: number;
  valid?: number;
  eligible?: number;
  eligiblePct?: number;
  coordinationWaiting?: number;
  validatedPct?: number;
  byPack?: Record<string, { base: PfPool; baseOnly?: PfPool; unfiltered: PfPool; total: number; valid: number;
    validatedPct: number; validatedBasePct?: number; minPf?: number }>;
  /** "gate-window": pooled over each Set's last setGateWindow orders, never the whole tape. */
  basis?: string;
  /** Continuous progress of the effective PF and the validated share, one point per scoring pass (oldest first). */
  history?: Array<{ t: number; pf: number; n: number; valid: number; validatedPct: number; unfiltered: number;
    /** Per stage at that pass: the Sets passing it, their share of all Sets and the PF of their own window. */
    stages?: Record<string, { sets: number; pct: number; pf: number | null }>;
    /** Relation lanes built and passing at that pass; `by` = [passing, built] per relation. */
    relations?: { lanes: number; passing: number; by?: Record<string, [number, number]> } }>;
};

export type RelationLaneRow = {
  id: string; relation: string; role: string; pack: string; side: string; value: string; sets: number;
  entries: number; orders: number; mainN: number; mainPf: number; mainOk: boolean;
  realEntries: number; realN: number; realPf: number; realOk: boolean; ok: boolean; ratio: number;
};
export type RelationSummary = {
  role: string; on: boolean; ratio: number; lanes: number; mainOk: number; ok: number; entries: number; orders: number;
  mainPf: number; mainObs: number; passPf: number; passObs: number;
};
export type RelationReport = {
  config?: { enabled?: boolean; mainN?: number; realN?: number; minPf?: number; maxMult?: number; fullWindow?: boolean;
    relations?: Record<string, { on?: boolean; ratio?: number; role?: string }> };
  at?: number; ms?: number; lanes?: number; passing?: number;
  byRelation?: Record<string, RelationSummary>;
  rows?: RelationLaneRow[]; rowsOmitted?: number;
};

/** Per relation, in the fixed order, the figures of the relation lanes for the desk; empty when the lanes are off or not built yet. */
export function relationFigures(report: RelationReport | undefined | null): Array<RelationSummary & { key: string }> {
  const by = report?.byRelation;
  if (!report?.config?.enabled || !by) return [];
  return ["overall", "indication", "type", "range", "step"].filter((k) => by[k]).map((k) => ({ key: k, ...by[k] }));
}

/** Sets and orders as executed, after every validation gate (Pulse.execution_snapshot). */
export type OverallScope = {
  allow?: boolean;
  reasons?: string[];
  orders?: number;
  consecLoss?: number;
  lastPf?: number;
  prevPf?: number;
  pf?: number;
  n?: number;
  realPf?: number;
  realN?: number;
  executed: {
    orders: number;
    wins: number;
    pf: number | null;
    basis?: string;
    returnOrders?: number;
    missingReturns?: number;
    noLoss?: boolean;
    cashOrders?: number;
    missingCash?: number;
    cashPf?: number | null;
    cashNoLoss?: boolean;
    feeSources?: Record<string, number>;
  };
};

export type Execution = {
  sets: {
    configured: number;
    valid: number;
    waiting?: number;
    pfValid?: number;
    baseValid: number;
    invalid: number;
    reasons: Record<string, number>;
    /** Sets at each stage now: passed Base, passed Main, in a Main dip, valid on Real, valid on Real Negative. */
    stages?: { base: number; main: number; negative: number; real: number; realNeg: number; exec?: number };
  };
  /** Positions and closes per lane: Real (positive) and Real Negative. */
  lanes?: { openPos: number; openNeg: number; closedPos: number; closedNeg: number; winsPos: number; lossesPos: number; winsNeg: number; lossesNeg: number };
  /** The Real stage's overall strategies per scope ("overall", "lane:pos|neg", "pack:<pack>"), each judged on its own paper stream. */
  overall?: { scopes: Record<string, OverallScope>; blocked: number };
  open: { positions: number; setPositions: number; noSet: number; sets: number; underInvalidSet: number; setRetired: number; byPack: Record<string, { open: number; underInvalidSet: number }> };
  closed: { orders: number; setLane: number; exitLane: number; wins: number; losses: number; skippedNotScored: number; droppedNoRecord: number; setsThatTraded: number; blockAddFills?: number; downtimeCloses?: number };
  /** The settled Set parents once without and once with each stack type (server: pulse_trader.lift_report), returns on the original base notional. */
  lift?: ExecutionLift;
  /** The replay's result next to the exchange's result of the same settled Set closes (server: sim_diff.diff_report). */
  simDiff?: SimDiff;
  exec?: Partial<NonNullable<OverallScope["executed"]>> & {
    reportedFundingUsdt?: number;
    activePositions: number;
    activeFilledOrders: number;
    activeControlOrders?: number;
    closedFilledOrders: number;
    unverifiedPositions?: number;
  };
  /** Profit group gate: settings and per group (pack x type x range x lane x side) the newest executed results it judges. */
  groups?: { enabled: boolean; n: number; pf: number; hours: number; min: number; scopes: Record<string, { orders: number; pf: number | null; allow: boolean }> };
  /** execAllSets: the Exec Sets due that live opened, and those the venue, the margin or a safety rule did not let through. */
  mirror?: { mirrored: number; notMirrored: number; why?: Record<string, number> };
  /** Entries never sent: thin venue book, or a Real scope blocked. */
  entriesSkipped?: { thinBook: number; scopeBlocked: number; venueOrderLimit?: number };
  /** Block rounds procedures (block_rounds snapshot). */
  blockRounds?: unknown;
};
export type SimDiffRow = { n: number; livePf: number | null; simPf: number | null; liveNoLoss?: boolean; simNoLoss?: boolean; liveNetPct: number; simNetPct: number; fillGapPct: number; costGapPct: number; netGapPct: number; netGapPerClosePct: number | null };
export type SimDiff = {
  closes: number; unknown: number; total: SimDiffRow; byExit: Record<string, SimDiffRow>; byPack: Record<string, SimDiffRow>;
  stopFactor: { n: number; median: number | null; mean: number | null; p90: number | null };
  targetFactor: { n: number; median: number | null; mean: number | null; p10: number | null };
  basis?: string;
};
export type LiftPair = { pf: number | null; netPct: number };
export type ExecutionLift = {
  parents: number; unknown: number;
  block: { parentsWithAdds: number; adds: number; without: LiftPair; with: LiftPair; addParentsWithout: LiftPair; addParentsWith: LiftPair };
  relation: { raised: number; volume: number; without: LiftPair; with: LiftPair; netPerVolumeWithoutPct: number | null; netPerVolumeWithPct: number | null;
    raisedUnit: LiftPair; notRaisedUnit: LiftPair };
  relationAsked?: number; relationRaised?: number; basis?: string;
};
export type LiftRow = { key: string; label: string; n: number; without: LiftPair; with: LiftPair; note: string };

/** The with / without rows the desk shows: only stack types that acted on at least one settled parent. A PF of 99 is "no loss"; null = no result. */
export function liftRows(lift: ExecutionLift | undefined | null): LiftRow[] {
  if (!lift || !lift.parents) return [];
  const rows: LiftRow[] = [];
  if (lift.block.parentsWithAdds > 0) {
    rows.push({ key: "block-all", label: "Block · every Set parent", n: lift.parents, without: lift.block.without, with: lift.block.with,
      note: `${lift.block.adds} adds on ${lift.block.parentsWithAdds} parents` });
    rows.push({ key: "block-add", label: "Block · the parents that got an add", n: lift.block.parentsWithAdds, without: lift.block.addParentsWithout, with: lift.block.addParentsWith,
      note: "base position alone against base + adds" });
  }
  if (lift.relation.raised > 0) {
    rows.push({ key: "relation-all", label: "Relation lanes · every Set parent", n: lift.parents, without: lift.relation.without, with: lift.relation.with,
      note: `volume ${lift.relation.volume.toFixed(2)} on ${lift.parents} parents · net per volume ${lift.relation.netPerVolumeWithoutPct ?? "—"} % → ${lift.relation.netPerVolumeWithPct ?? "—"} %` });
    rows.push({ key: "relation-raised", label: "Relation lanes · raised against not raised (volume 1)", n: lift.relation.raised, without: lift.relation.notRaisedUnit, with: lift.relation.raisedUnit,
      note: "left: the parents that were not raised · right: the raised parents" });
  }
  return rows;
}

/** Session and machine figures for the desk footer (server: Pulse.system_info). */
export type SystemInfo = {
  pid?: number;
  conn?: string;
  base?: string;
  startedAt?: number;
  uptimeS?: number;
  cpuPct?: number | null;
  cpuCount?: number | null;
  rssMb?: number;
  machineMb?: number | null;
  availMb?: number | null;
  restPerS?: number | null;
  wsPerS?: number | null;
  restTotal?: number;
  wsTotal?: number;
  db?: string;
  lastRun?: { previousStartedAt?: number | null; previousEnd?: number | null; clean?: boolean; reason?: string; openAtStart?: number };
  restore?: Array<{ t: number; what: string; symbol: string; side: string; detail: string }>;
  errors?: number;
  lastError?: string;
  recentErrors?: Array<{ t?: number; kind?: string; path?: string; code?: number | string; msg?: string; method?: string; wait?: number }>;
};

export type LiveStats = {
  /** Compact Overall fallback: only explicitly attributed connection fields are available. */
  compactFallback?: boolean;
  costModel?: CostModel;
  /** Sets and orders after every validation gate, as executed (open positions stay handled until closed). */
  execution?: Execution;
  execStage?: Execution["exec"];
  /** Volume-shock Sets on hourly candles (hour_live.HourLive.report). */
  hourSets?: HourSetsReport;
  running: boolean;
  mode: string;
  connection: string;
  exchange: string;
  startedAt?: number;
  now: number;
  uptimeS?: number;
  equity: number;
  startEquity?: number;
  available: number;
  usedMargin: number | null;
  unrealized: number;
  realizedPnl?: number;
  sessionPnl: number;
  pnlPct: number | null;
  drawdownPct: number | null;
  wins: number;
  losses: number;
  winRate: number;
  openCount: number;
  maxOpen: number | null;
  symbols: string[];
  symbolCount?: number;
  symbolMax?: number;
  scanMs?: number;
  rssMb?: number;
  system?: SystemInfo;
  klinesReady?: number;
  regime?: string;
  coord?: {
    axes?: Record<string, { enabled: boolean; max_window: number }>;
    minPf?: number;
    pfWindow?: number;
    positionCostPct?: number;
    rearrange?: boolean;
    gate?: { allow?: boolean; reasons?: string[]; metrics?: Record<string, number> };
    stages?: Record<string, { pf?: number; n?: number; open?: boolean }>;
    mainEval?: number;
    realEval?: number;
  };
  indications?: {
    enabled?: boolean;
    types?: Record<string, boolean>;
    typeHits?: Record<string, number>;
    minSources?: number;
    minAgreement?: number;
    extraSources?: boolean;
    evalN?: number;
    lanes?: Record<string, string[]>;
    primary?: Array<{
      symbol: string;
      direction: string;
      mode: string;
      confidence: number;
      agreement: number;
      strength: number;
      stop_loss_pct: number;
      take_profit_pct: number;
      sources: string[];
      votes_long: number;
      votes_short: number;
      timeframe?: string;
    }>;
    tf?: Record<string, { independent?: string[]; combined?: string | null }>;
    tf1m?: boolean;
    tf5m?: boolean;
    tf15m?: boolean;
    tfCombined?: boolean;
    tfMinAgree?: number;
  };
  halted: boolean;
  haltReason: string | null;
  leverage?: number;
  useMaxLeverage?: boolean;
  leverageMap?: Record<string, number>;
  slPct?: number;
  tpPct?: number;
  targetNotional?: number;
  activityPerMin?: number;
  consecLoss?: number;
  errors: number;
  lastError?: string;
  cycle?: number;
  progressPct?: number;
  progressPhase?: string;
  progressDetail?: string;
  progressReady?: boolean;
  progressSymbol?: string;
  progressSetId?: string;
  progressSymbolsDone?: number;
  progressSymbolsTotal?: number;
  progressSetsDone?: number;
  progressSetsTotal?: number;
  progressBarsDone?: number;
  progressBarsTotal?: number;
  progressElapsedMs?: number;
  progressLastRunMs?: number;
  progressCycle?: number;
  progressError?: string;
  alive?: boolean;
  tests?: Array<{name:string;pass:boolean;detail:string}>;
  open: LiveOpen[];
  closed: LiveClosed[];
  signals: Array<Record<string, unknown>>;
  prices: Record<string, number | undefined>;
  block?: {
    enabled: boolean;
    maxStack: number;
    volumeRatio: number;
    profitFactorRatio: number;
    pauseCountRatio: number;
    activeLive: boolean;
    activeReal: boolean;
    defaultMinPF: number;
    allCounts?: Array<{ n: number; inc: number; targetAdd: number; targetBlock?: number; minPF: number }>;
    countN?: number;
    setLanes?: { error?: string; archivedLedgers?: number; guard?: { on?: boolean; holding?: boolean; legacyBlocked?: boolean; scopes?: number;
      byScope?: Array<{ set: string; lane: string; side: string; relation: string; group: unknown[]; count: number; holding: boolean; net: number; shadow: number }> } };
    lanes: Array<{
      symbol: string;
      side: string;
      baseQty: number;
      confirmedAdd: number;
      aggregate: number;
      counts: Array<{
        n: number;
        kind: string;
        inc: number;
        targetAdd: number;
        requested: number;
        minPF: number;
        obsPF: number;
        pass: boolean;
        paused: boolean;
        satisfied: boolean;
        cold: boolean;
      }>;
    }>;
  };
  dca?: {
    enabled?: boolean;
    active?: boolean;
    deactReason?: string;
    maxSteps?: number;
    distancesPct?: number[];
    mults?: number[];
    tpMode?: string;
    lastPick?: string;
    emits?: number;
    pf15?: number;
    ratio?: number;
    last25AvgR?: number;
    last15N?: number;
    lanes?: Array<{
      symbol: string;
      side: string;
      parentQty: number;
      avgEntry: number;
      filledN: number;
      steps: Array<{ n: number; distancePct: number; mult: number; filled: boolean; qty: number; paused: boolean }>;
    }>;
  };
  pulse?: Record<string, unknown>;
  coverage?: {
    strategies?: Record<string, boolean>;
    indicationTypes?: Record<string, boolean>;
    indicationHits?: Record<string, number>;
    evals?: { n?: number; symbols?: number; typeHits?: Record<string, number> };
    coord?: {
      allow?: boolean;
      stages?: Record<string, { pf?: number; n?: number; open?: boolean }>;
      mainEval?: number;
      realEval?: number;
      axes?: Record<string, { enabled?: boolean; maxWindow?: number }>;
    };
    tracking?: {
      tag?: string;
      ours?: number;
      foreign?: number;
      withSet?: number;
      withCid?: number;
      closedOurs?: number;
    };
    block?: {
      enabled?: boolean;
      maxStack?: number;
      countN?: number;
      allCounts?: Array<{ n: number; inc: number; targetAdd: number; targetBlock?: number; minPF: number }>;
      liveLanes?: number;
      activeReal?: boolean;
    };
    sets?: {
      families?: { base?: number; trail?: number };
      setCount?: number;
      activeCount?: number;
      histFills?: number;
      trailCover?: boolean;
      independentTrail?: boolean;
      slCover?: boolean;
      product?: number;
      packs?: string[];
      slRatios?: number[];
      trails?: string[];
      steps?: number[];
      dims?: { pack?: number; sl?: number; trail?: number; step?: number };
    };
    controls?: { open?: number; ok?: number; missing?: number; security?: number; undercovered?: number };
    recon?: { ok?: boolean; detail?: string };
    px?: number;
    symbols?: number;
    scan?: {
      universe?: number;
      px?: number;
      kl1m?: number;
      kl5m?: number;
      kl15m?: number;
      indications?: number;
      missingInd?: string[];
    };
    load?: {
      level?: string;
      rssMb?: number;
      peakMb?: number;
      scanChunk?: number;
      histChunk?: number;
      trimmed?: number;
      gcN?: number;
      shed?: string[];
      partial?: boolean;
    };
  };
  unit?: string;
  connType?: string;
  paused?: boolean;
  volumeFactor?: number;
  sizingVolumeFactor?: number;
  /** The three exchange slots the desk lists; none is connected yet. */
  slots?: Array<{ type: string; label: string; ready: boolean }>;
  lanes?: Array<{
    type: string;
    id: string;
    label: string;
    unit: string;
    exchange: string;
    mode?: string;
    running: boolean;
    halted: boolean;
    haltReason?: string;
    equity: number;
    available: number;
    unrealized: number;
    openCount: number;
    wins: number;
    losses: number;
    sessionPnl: number;
    pf: number | null;
    scanMs?: number;
    rssMb?: number;
    errors: number;
    alive: boolean;
    paused?: boolean;
    progressPct?: number;
    progressPhase?: string;
    progressDetail?: string;
    progressReady?: boolean;
    progressSymbol?: string;
    progressSetId?: string;
    progressSymbolsDone?: number;
    progressSymbolsTotal?: number;
    progressSetsDone?: number;
    progressSetsTotal?: number;
    progressBarsDone?: number;
    progressBarsTotal?: number;
    progressElapsedMs?: number;
    progressLastRunMs?: number;
    progressCycle?: number;
    progressError?: string;
    klinesReady?: number;
    hotMs?: number;
    pfCost?: number;
    /** The lane's own PF block (null when the lane reports none). */
    pfDetail?: LanePfDetail | null;
    costModel?: CostModel | null;
    pfUsdt?: number;
    progressErrors?: number;
    statsAgeS?: number;
    svcActive?: boolean;
    /** null when the lane does not report it: never a fake zero. */
    usedMargin?: number | null;
    pnlPct?: number | null;
    drawdownPct?: number | null;
    maxOpen?: number | null;
    stale?: boolean;
    controlsOk?: number;
    controlsMissing?: number;
    controlsSecurity?: number;
    symbolCount?: number;
    lastError?: string;
    trackPrefix?: string;
    cycle?: number;
  }>;
  equityLive?: number;
  equityVst?: number;
  sessionPnlLive?: number;
  sessionPnlVst?: number;
  detailConn?: string;
  detailType?: string;
  engine?: {
    hotMs?: number;
    warmMs?: number;
    asyncP50?: number;
    asyncN?: number;
    qaPass?: number;
    qaFail?: number;
    scanS?: number;
    cycleMs?: number;
    cycleWaitMs?: number;
    cycleOverrun?: boolean;
    trackPrefix?: string;
    ignoredForeign?: number;
    klineLimit?: number;
    tfReady?: Record<string, number>;
    scanChunk?: number;
    scanKeep?: string[];
    load?: {
      level?: string;
      rssMb?: number;
      peakMb?: number;
      softMb?: number;
      hardMb?: number;
      scanChunk?: number;
      histChunk?: number;
      klineBatch?: number;
      lookback?: number;
      extraN?: number;
      tf5m?: boolean;
      tf15m?: boolean;
      extraSources?: boolean;
      histRun?: boolean;
      doGc?: boolean;
      statsFull?: boolean;
      partial?: boolean;
      trimmed?: number;
      gcN?: number;
      overrunN?: number;
      shed?: string[];
      hotMs?: number;
      warmMs?: number;
      histBusy?: boolean;
    };
  };
  api?: {
    wsOk?: boolean;
    asyncP50?: number;
    wsAgeMs?: number;
    rest?: number;
    ws?: number;
    rateTrips?: number;
    httpErr?: number;
  };
  pfCost?: PfEvidence & {
    n?: number;
    count?: number;
    avgR?: number;
    ratio?: number;
    pf?: number;
    costPct?: number;
    netPct?: number;
    netSumPct?: number;
    grossPct?: number;
    minPf?: number;
    pass?: boolean;
    scale?: string;
    neutral?: number;
    plus1x?: number;
  };
  profitFactor?: number;
  pf?: number;
  pfNeutral?: number;
  pfPlus1xCost?: number;
  pfScale?: string;
  variants?: {
    slRatio?: number;
    slAuto?: boolean;
    slPick?: string;
    trailKey?: string;
    trailArmPct?: number;
    trailGivePct?: number;
    trailAuto?: boolean;
    trailPick?: string;
    slGrid?: Array<{ ratio: number; rr: number; slPct: number; tpPct: number; selected: boolean }>;
    slScores?: Array<{ key: string; n: number; ratio: number; pf: number; selected: boolean }>;
    trailScores?: Array<{ key: string; n: number; ratio: number; pf: number; selected: boolean; inRange?: boolean }>;
  };
  sets?: {
    normalEntriesEnabled?: boolean;
    lastNMode?: string;
    stageGrid?: StageGridReport | null;
    independentLastNLanes?: boolean;
    stageContextBars?: number;
    stageContextFullSymbols?: number;
    stageContextShortSymbols?: number;
    enabled?: boolean;
    ready?: boolean;
    lookback?: number;
    lookbackPending?: boolean;
    pfWindow?: number;
    deactN?: number;
    minPf?: number;
    maxDdS?: number;
    useHistoricGate?: boolean;
    setCount?: number;
    /** Every configured Set in compact form, with the gate-window fields that pool the PF of any selection. */
    index?: SetIndexRow[];
    /** Minimum PF per TP step: the settings and, per step 0.2-3.5 %, the manual floor, what Auto learned (null: the manual value stands) and the figures behind it. */
    stepPf?: {
      on?: boolean;
      auto?: boolean;
      ratio?: number;
      autoN?: number;
      autoMin?: number;
      steps?: Array<{ step: number; side?: number; source?: string; tpPct: number; manual: number; auto: number | null; used: number; orders: number; admitted: number; pfAll: number; pfAdmitted: number }>;
    };
    /** Relation lanes (SetBook.relation_report): the configuration, per relation the lanes built / passing with the pooled PF of ALL the observations their
     * windows read, and the lanes themselves (passing first). One observation = one entry, the mean net of its member Sets' closed post-Base orders. */
    relations?: RelationReport;
    /** Pause after success: the mode and settings, and per indication (pack) the minutes the Auto Mode chose across symbols. */
    pause?: {
      mode?: string;
      fixedMin?: number;
      candidates?: number[];
      autoMax?: number;
      autoMin?: number;
      packs?: Record<string, number>;
      off?: string[];
      chosen?: Record<string, { symbols: number; withPause: number; median: number; max: number }>;
    };
    /** Signals packs (signal_packs.expand): packs built per entry and the combinations dropped. */
    signalConfigs?: { enabled?: boolean; packs?: number; entries?: Array<{ label: string; packs: number; stepMin: number; stepMax: number; ratios: number; types: string[] }>;
      dropped?: Array<{ entry: string; name: string; reason: string }> };
    /** The Auto floor per config Set (minPfStepAutoScope "set"): Sets with their own learned floor, Sets on the defaults. */
    setFloors?: { scope?: string; learned?: number; defaults?: number; minAdmitted?: number; trainingHours?: number | null };
    /** Auto SL range per TP step (slAutoRange): the learned min / max SL ratio per step and side, the orders behind it and the PF in the range against all. */
    slRanges?: { auto?: boolean; minOrders?: number; tolPct?: number;
      steps?: Array<{ step: number; side: number; tpPct: number; ratios: number[]; lo: number | null; hi: number | null; orders: number; pfIn: number | null; pfAll: number | null; source: string }> };
    minPfSignals?: number;
    /** The engine's expansion of `indicationConfigs`: names built per entry and the combinations it dropped (with the reason). */
    indicationConfigs?: {
      names?: number;
      entries?: Array<{ label: string; names: number; stepMin: number; stepMax: number; ratios: number; types: string[]; steps: number }>;
      dropped?: Array<{ entry: string; name: string; reason: string }>;
    };
    /** Pooled PF: `base` = Sets that pass Base validation (the effective PF), `unfiltered` = every Set before Base (under 1 is normal). */
    pfBase?: PfBase;
    counts?: { valid: number; waiting?: number; pfValid?: number; invalid: number; locked: number; error: number; configured: number; retired?: number;
      reasons?: Record<string, number> };
    minStep?: number;
    minStepCfg?: number;
    stepMax?: number;
    stepAdapt?: boolean;
    steps?: number[];
    activeCount?: number;
    histFills?: number;
    barsSymbols?: number;
    lanes?: Array<{
      type?: string;
      id?: string;
      label?: string;
      progress?: {
        phase?: string;
        pct?: number;
        detail?: string;
        ready?: boolean;
        cycle?: number;
      };
      activeCount?: number;
      setCount?: number;
      ready?: boolean;
      histFills?: number;
      running?: boolean;
      halted?: boolean;
    }>;
    progress?: {
      phase?: string;
      pct?: number;
      symbol?: string;
      setId?: string;
      barsDone?: number;
      barsTotal?: number;
      setsDone?: number;
      setsTotal?: number;
      symbolsDone?: number;
      symbolsTotal?: number;
      elapsedMs?: number;
      lastRunMs?: number;
      cycle?: number;
      detail?: string;
      ready?: boolean;
      error?: string;
    };
    rows?: Array<{
      id: string;
      pack: string;
      tf: string;
      slRatio: number;
      priceSlPct?: number | null;
      trailKey: string;
      step?: number;
      tpPct?: number;
      n: number;
      liveN: number;
      wins: number;
      pf: number;
      gateN: number;
      pf15: number;
      ratio: number;
      last15N: number;
      last15R: number;
      last25AvgR: number;
      last25N: number;
      last25AvgPnl: number;
      maxDdS: number;
      avgDdS: number;
      ddEpisodes: number;
      wr?: number;
      expectancy?: number;
      avgHoldS?: number;
      pfAll?: number;
      intern?: {
        pf15?: number;
        classic15?: number;
        avgR15?: number;
        avgR25?: number;
        maxDdS?: number;
        avgDdS?: number;
        wr?: number;
        E?: number;
        avgHoldS?: number;
        n?: number;
        liveN?: number;
      };
      active: boolean;
      deactReason: string;
      locked: boolean;
    }>;
  };
  exits?: {
    enabled?: boolean;
    ignoreTp?: boolean;
    bestOf?: boolean;
    lockOn?: boolean;
    peakOn?: boolean;
    revOn?: boolean;
    timeOn?: boolean;
    lockPct?: number;
    optSlPct?: number;
    lastPick?: string;
    lanes?: Array<{
      key: string;
      n: number;
      wins: number;
      ratio: number;
      last15Pf: number;
      last25AvgR: number;
      maxDdS: number;
      active: boolean;
      deactReason: string;
      selected?: boolean;
    }>;
  };
  klinesTf?: Record<string, number>;
  cts?: Record<string, unknown>;
  /** The engine stats file has not moved for more than 20 s: the engine is not running. */
  stale?: boolean;
};


export function statsMatchesConn(s: LiveStats, conn: string): boolean {
  const got = String(s.connType || "").toLowerCase();
  const cid = String(s.connection || "").toLowerCase();
  const unit = String(s.unit || "").toLowerCase();
  const bybit = cid.startsWith("bybit") || got.startsWith("bybit");
  if (conn === "live") {
    if (got === "overall" || cid === "overall" || bybit) return false;
    if (got === "vst" || cid.includes("x02") || unit === "vst") return false;
    return got === "live" || cid.includes("x01") || unit === "usdt";
  }
  if (conn === "vst") {
    if (got === "overall" || cid === "overall" || bybit) return false;
    if (got === "live" || cid.includes("x01") || unit === "usdt") return false;
    return got === "vst" || cid.includes("x02") || unit === "vst";
  }
  if (conn === "overall") return got === "overall" || cid === "overall";
  // another venue's lane (Bybit): its own connection type, matched by the type or the connection id
  if (conn.startsWith("bybit")) return got === conn || cid === (conn === "bybit" ? "bybit-x01" : "bybit-x02");
  return false;
}

export function pickView(stats: LiveStats | null, conn: string): LiveStats | null {
  if (!stats) return null;
  return statsMatchesConn(stats, conn) ? stats : null;
}

function cidPrefix(conn: string): string {
  if (conn === "live") return "Gx01";
  if (conn === "vst") return "Gx02";
  if (conn === "bybit") return "Gb01";
  if (conn === "bybit-demo") return "Gb02";
  return "";
}

export function viewFromSnapshot(s: LiveStats, conn: string): LiveStats | null {
  if (statsMatchesConn(s, conn)) return s;
  const overall = String(s.connType || s.connection || "").toLowerCase() === "overall";
  if (!overall) return null;
  if (conn === "overall") return s;
  const lane = (s.lanes || []).find((l) => l.type === conn);
  if (!lane) return null;
  const prefix = cidPrefix(conn);
  const open = (s.open || []).filter((p) => {
    if (p.connection) return p.connection === lane.id;
    if (p.connType) return p.connType === conn;
    const cid = String(p.clientId || "");
    return Boolean(prefix) && cid.startsWith(prefix);
  });
  return {
    // An allowlist prevents every future Overall-only field from silently
    // acquiring this connection's label. Detailed stats use the direct endpoint.
    compactFallback: true,
    now: s.now,
    lanes: [lane],
    signals: [],
    prices: {},
    connType: conn,
    connection: lane.id || (conn === "live" ? "bingx-x01" : "bingx-x02"),
    unit: lane.unit || (conn === "vst" ? "VST" : "USDT"),
    mode: lane.mode || (conn === "vst" ? "VST_DEMO" : "LIVE_MAINNET"),
    exchange: lane.exchange || (conn === "vst" ? "BingX VST" : "BingX"),
    running: lane.running,
    halted: lane.halted,
    haltReason: lane.haltReason ?? null,
    paused: lane.paused,
    equity: lane.equity,
    available: lane.available,
    unrealized: lane.unrealized,
    sessionPnl: lane.sessionPnl,
    wins: lane.wins,
    losses: lane.losses,
    winRate: lane.wins + lane.losses ? (lane.wins / (lane.wins + lane.losses)) * 100 : 0,
    openCount: lane.openCount,
    open,
    // everything the overall snapshot merges across lanes is taken from this lane only
    // These blocks have no per-lane payload in this compact fallback. Missing is
    // safer than relabeling pooled results as this account's independent evidence.
    sets: undefined,
    execution: undefined,
    coord: undefined,
    variants: undefined,
    block: undefined,
    exits: undefined,
    dca: undefined,
    closed: (s.closed ?? []).filter((c) => c.connection === lane.id),
    symbols: Array.from(new Set(open.map((p) => String(p.symbol)))).sort(),
    usedMargin: lane.usedMargin ?? null,
    pnlPct: lane.pnlPct ?? null,
    drawdownPct: lane.drawdownPct ?? null,
    maxOpen: lane.maxOpen ?? null,
    pfCost: lane.pfDetail ?? undefined,
    costModel: lane.costModel ?? undefined,
    profitFactor: lane.pf ?? undefined,
    stale: Boolean(lane.stale),
    symbolCount: lane.symbolCount,
    scanMs: lane.scanMs,
    rssMb: lane.rssMb,
    errors: lane.errors,
    lastError: lane.lastError,
    pf: lane.pf ?? undefined,
    progressPct: lane.progressPct,
    progressPhase: lane.progressPhase,
    progressDetail: lane.progressDetail,
    progressReady: lane.progressReady,
    progressSymbol: lane.progressSymbol,
    progressSetId: lane.progressSetId,
    progressSymbolsDone: lane.progressSymbolsDone,
    progressSymbolsTotal: lane.progressSymbolsTotal,
    progressSetsDone: lane.progressSetsDone,
    progressSetsTotal: lane.progressSetsTotal,
    progressBarsDone: lane.progressBarsDone,
    progressBarsTotal: lane.progressBarsTotal,
    progressElapsedMs: lane.progressElapsedMs,
    progressLastRunMs: lane.progressLastRunMs,
    progressCycle: lane.progressCycle,
    progressError: lane.progressError,
    klinesReady: lane.klinesReady,
    alive: lane.alive,
    cycle: lane.cycle,
  };
}

async function fetchJson(url: string, timeoutMs = 4000): Promise<unknown | null> {
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), timeoutMs);
  try {
    const r = await fetch(url, { cache: "no-store", signal: ac.signal });
    if (!r.ok) return null;
    const j = await r.json();
    return j && typeof j === "object" ? j : null;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchLiveStats(conn = "overall"): Promise<LiveStats | null> {
  const snapP = fetchJson("/live-stats.json", 4000);
  const live = (await fetchJson(`/stats.json?conn=${encodeURIComponent(conn)}`, 1600)) as LiveStats | null;
  if (live && statsMatchesConn(live, conn)) return live;
  if (live) {
    const fromLive = viewFromSnapshot(live, conn);
    if (fromLive) return fromLive;
  }
  const snap = (await snapP) as LiveStats | null;
  if (!snap) return null;
  return viewFromSnapshot(snap, conn);
}
