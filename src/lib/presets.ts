import { defaultOverlay, PF_TYPE_DEFAULTS, type PulseOverlay } from "./config-model.ts";

/** A conservative starting configuration, not a guarantee of trading results or realized loss. */
export function secureMinimalPreset(): PulseOverlay {
  const defaults = defaultOverlay();
  defaults.stageLastN.parallel = [];
  defaults.stageLastN.continuous = false;
  for (const stage of ["base","main","real","exec"] as const) {
    defaults.stageLastN[stage].longOnly = false;
    defaults.stageLastN[stage].last = [1,2,3,4,5];
  }
  return {
    ...defaults,
    forcedSymbols: [],
    axisRecoveryRatio: 1,
    staticMinimalPfRatio: 2, minPfStepRatio: .2, minPfRatio: 0,
    ...PF_TYPE_DEFAULTS,
    // the conservative start keeps the earlier packs, no group gate and the wide SL ceiling whatever the desk default is (the desk default follows the x01 instruction of 2026-11-14)
    stratTrend: false,
    stratReversion: false,
    stratFlow: false,
    stratMulti: false,
    stratSignals: false,
    signalConfigs: [],
    tpStepMin: 0,
    trailStepMin: 3,
    groupGate: false,
    configGate: false,
    groupGateN: 10,
    groupGateHours: 12,
    maxStopLossRatio: 2.5,
    realGateN: 15,
    positionCostPct: 0.176,
    slippageAllowancePct: 0.016,
    makerFeeRate: 0.0005,
    takerFeeRate: 0.0008,
    symbols: ["*"],
    symbolsAll: true,
    symbolsDynamic: true,
    symbolSort: "quoteVolume",
    symbolCap: 50,
    useMaxLeverage: false,
    leverage: 1,
    maxOpen: 2,
    maxPerGroup: 1,
    sizePctOfBalance: 2,
    volumeFactor: 1,
    sizeMaxNotional: 5,
    strictSizeCap: true,
    maxEntrySlipPct: 0.2,
    ddHaltPct: 3,
    ddHaltBasis: "session",
    maxModeledStopLossPct: 3,
    blockEnabled: false,
    stratBlock: false,
    dcaEnabled: false,
    stratDca: false,
    stratIndications: true,
    stratGeneral: true,
    stratShortRange: true,
    stratTrailing: true,
    setMinStep: 2,
    setStepMax: 8,
    setStepAdapt: false,
    shortRangeStepMin: 2,
    shortRangeStepMax: 6,
    histLookbackBars: 720,
    histLookbackMax: 720,
    histLookbackAuto: false,
    setGateMinTrades: 12,
    stageFullWindow: true,
    execAllSets: false,
    minPfBySize: true,
    // The existing Negative lane bypasses a passing positive Main window and
    // does not yet simulate the requested independent opposite-direction Set.
    mainNegEnabled: false,
  };
}
