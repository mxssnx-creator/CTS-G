import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { SIGNAL_RANGES, SIGNAL_SOURCES, indicationConfigList, defaultOverlay, DEFAULT_OVERLAY, manualStepPf, manualFloor, staticMinimalPfRatio, minPfRatio, ratioFloor, stageFloors, overlayFromCts, pfRangeFloorsOf, DEFAULT_SIGNAL_RANGES, signalConfigList, signalFloorsBy, SIGNAL_KEEP, DEFAULT_SIGNAL_SOURCES, stepPfRatio, dcaAutoFracsOf, syncOverlayFlags, PF_TYPE_DEFAULTS, TP_RANGES, type CtsSettings } from "./config-model.ts";
import { secureMinimalPreset } from "./presets.ts";

const cts = (extra: Record<string, unknown> = {}) => extra as unknown as CtsSettings;

test("the 13 to 20 TP band is presented as Medium", () => {
  assert.deepEqual(TP_RANGES.find((range) => range.id === "normal"), { id: "normal", label: "Medium", lo: 13, hi: 20 });
});

test("Settings can render default and legacy signal entries without missing selectors", () => {
  assert.deepEqual(overlayFromCts(cts()).signalConfigs, DEFAULT_OVERLAY.signalConfigs);
  // 2026-12-18 (owner: lighten the rules): the shipped entries are per source x range x timeframe x type, each enabled, with known
  // sources and ranges; the long-range entries are on. The old single-shape default (SIGNAL_KEEP x default ranges) is gone.
  for (const entry of DEFAULT_OVERLAY.signalConfigs) {
    assert.equal(entry.enabled, true);
    assert.ok(entry.sources.length > 0 && entry.sources.every((x) => (SIGNAL_SOURCES as readonly string[]).includes(x)));
    assert.ok(entry.ranges.length > 0 && entry.ranges.every((x) => (SIGNAL_RANGES as readonly string[]).includes(x)));
  }
  assert.ok(DEFAULT_OVERLAY.signalConfigs.some((entry) => entry.ranges.includes("long")), "the long range is shipped on");
  assert.ok(DEFAULT_OVERLAY.signalConfigs.some((entry) => entry.sources.includes("trend-reversal-confluence")), "the post-Base trend-reversal sources are shipped on");
  const legacy = [{ label: "legacy", enabled: false, timeframes: [15] }] as typeof DEFAULT_OVERLAY.signalConfigs;
  const [entry] = overlayFromCts(cts(), { signalConfigs: legacy }).signalConfigs;
  assert.equal(entry.enabled, false);
  assert.deepEqual(entry.timeframes, [15]);
  assert.deepEqual(entry.sources, DEFAULT_SIGNAL_SOURCES);
  assert.deepEqual(overlayFromCts(cts(), { signalConfigs: [] }).signalConfigs, []);
});

test("global and per-range Last-N retain the lowest requested windows", () => {
  for (const n of [1,2,3,5,8,10,200]) {
    const loaded=overlayFromCts(cts({setGateWindow:n,mainGateN:n,lastNByRange:{micro:{baseLong:n,mainLong:n}}}));
    assert.equal(loaded.setGateWindow,n);
    assert.equal(loaded.mainGateN,n);
    assert.deepEqual(loaded.lastNByRange.micro,{baseLong:n,mainLong:n});
    const saved=overlayFromCts(cts(),syncOverlayFlags(loaded));
    assert.equal(saved.setGateWindow,n);
    assert.equal(saved.lastNByRange.micro.baseLong,n);
  }
});

test("Micro range PF survives loading and saving independently of window-size floors", () => {
  assert.deepEqual(defaultOverlay().minPfByRange, { micro: 1.01 });
  const loaded = overlayFromCts(cts({ minPfByRange: { micro: 1.001, short: 1.2 } }));
  assert.deepEqual(loaded.minPfByRange, { micro: 1.001, short: 1.2 });
  assert.equal(loaded.minPfMicro, PF_TYPE_DEFAULTS.minPfMicro);
  const saved = syncOverlayFlags(loaded);
  assert.deepEqual(overlayFromCts(cts(), saved).minPfByRange, loaded.minPfByRange);
  assert.deepEqual(overlayFromCts(cts(), { minPfByRange: {} }).minPfByRange, {}, "explicit disable survives reload");
  assert.deepEqual(pfRangeFloorsOf({ Micro: "1.001", wide: Infinity, short: 9, normal: null, bogus: 1.3, long: "bad" }),
    { micro: 1.001, short: 2 });
});

test("Set Block add evaluation uses cumulative defaults and bounds a saved rolling window", () => {
  const defaults = overlayFromCts(cts());
  assert.deepEqual([defaults.blockAddLastN, defaults.blockAddAutoMin], [0, 15]);
  const loaded = overlayFromCts(cts({ blockAddLastN: 30 }), { blockAddLastN: 8, blockAddAutoMin: 12 });
  assert.deepEqual([loaded.blockAddLastN, loaded.blockAddAutoMin], [8, 8]);
  const saved = syncOverlayFlags({ ...loaded, blockAddLastN: 2 });
  assert.deepEqual([saved.blockAddLastN, saved.blockAddAutoMin], [3, 3]);
  const cycled = overlayFromCts(cts(), saved);
  assert.deepEqual([cycled.blockAddLastN, cycled.blockAddAutoMin], [3, 3]);
});

test("SL grids normalize legacy ratios once and empty grids retain the ten defaults", () => {
  const all = Array.from({length:10},(_,i)=>(i+1)/4);
  for (const v of [undefined, [], [NaN, Infinity, "wrong"]]) assert.deepEqual(overlayFromCts(cts({setSlRatios:v})).setSlRatios, all);
  // Thin ratios (under the 0.25 grid's first step) stay available as 0.1 .. 0.25 by 0.05 (snapSlRatio): 0.1 is kept, 0.3 -> 0.25, 0.6 -> 0.5, 3 and 5 -> 2.5.
  assert.deepEqual(overlayFromCts(cts({setSlRatios:[.1,.3,.6,1,3,5,1]})).setSlRatios,[.1,.25,.5,1,2.5]);
});

test("absolute protection grids preserve their own valid stops and gaps across reload", () => {
  const defaults = overlayFromCts(cts());
  assert.equal(defaults.setPriceDistanceGrid, false);
  assert.deepEqual(defaults.setPriceSlDistances, Array.from({ length: 21 }, (_, index) => (index + 2) / 10));
  assert.deepEqual(defaults.setPriceTrailGaps, Array.from({ length: 25 }, (_, index) => (index + 2) / 10));
  const saved = syncOverlayFlags(overlayFromCts(cts({
    setPriceDistanceGrid: true, setPriceSlDistances: [.6, .2, .6, 2.3], setPriceTrailGaps: [2.6, .1, 1.25, .4],
  })));
  const restored = overlayFromCts(cts(), saved);
  assert.equal(restored.setPriceDistanceGrid, true);
  assert.deepEqual(restored.setPriceSlDistances, [.2, .6]);
  assert.deepEqual(restored.setPriceTrailGaps, [.4, 2.6]);
});

test("Normal admission is independent and a raw trailing module disable survives a settings save", () => {
  const loaded = overlayFromCts(cts(), { stratNormal: false, stratTrailing: true,
    modules: { "strategy.trailing": false } });
  assert.equal(loaded.stratNormal, false);
  assert.equal(loaded.stratGeneral, true);
  assert.equal(loaded.stratTrailing, false);
  const saved = syncOverlayFlags(loaded);
  assert.equal(saved.modules?.["strategy.trailing"], false);
  assert.equal(saved.modules?.["strategy.trailRecalc"], false);
  const enabled = syncOverlayFlags({ ...loaded, stratTrailing: true });
  assert.equal(enabled.modules?.["strategy.trailing"], true, "explicit operator toggle can enable it again");
});

test("Secure, Minimal is an isolated, bounded 50-symbol preset", () => {
  const preset = secureMinimalPreset();
  const saved = JSON.parse(readFileSync(new URL("../../presets/secure-minimal.json", import.meta.url), "utf8"));
  assert.deepEqual(preset, saved, "saved preset and Settings must stay identical");
  assert.equal(preset.symbolCap, 50);
  assert.equal(preset.symbolsAll && preset.symbolsDynamic, true);
  assert.equal(preset.symbolSort, "quoteVolume");
  assert.deepEqual([preset.useMaxLeverage, preset.leverage, preset.maxOpen], [false, 1, 2]);
  assert.deepEqual([preset.strictSizeCap, preset.sizePctOfBalance, preset.sizeMaxNotional], [true, 2, 5]);
  assert.deepEqual([preset.maxModeledStopLossPct, preset.ddHaltPct], [3, 3]);
  assert.deepEqual([preset.blockEnabled, preset.stratBlock, preset.dcaEnabled, preset.stratDca], [false, false, false, false]);
  assert.deepEqual([preset.setMinStep, preset.setStepMax, preset.shortRangeStepMin, preset.shortRangeStepMax], [2, 8, 2, 6]);
  assert.deepEqual([preset.histLookbackBars, preset.histLookbackAuto, preset.setGateMinTrades, preset.stageFullWindow], [720, false, 12, true]);
  assert.equal(preset.mainNegEnabled, false, "the unverified inverse lane cannot bypass Main in this preset");
  for (const key of Object.keys(PF_TYPE_DEFAULTS) as (keyof typeof PF_TYPE_DEFAULTS)[]) assert.equal(preset[key], PF_TYPE_DEFAULTS[key]);
  preset.symbols.push("TEST-USDT");
  assert.equal(secureMinimalPreset().symbols.includes("TEST-USDT"), false);
});

test("PF defaults, saved overrides and an independent reset agree", () => {
  const defaults = overlayFromCts(cts());
  assert.deepEqual(
    Object.fromEntries(Object.keys(PF_TYPE_DEFAULTS).map((key) => [key, defaults[key as keyof typeof PF_TYPE_DEFAULTS]])),
    PF_TYPE_DEFAULTS,
  );
  const saved = overlayFromCts(cts({ minPfShort: 1.4, minPfSignals: 1.6 }), { minPfMinimal: 1.2 });
  assert.equal(saved.minPfShort, 1.4);
  assert.equal(saved.minPfMinimal, 1.2);
  assert.equal(saved.minPfSignals, 2.2, "legacy Signal floors are raised to the owner's minimum");
  assert.equal(overlayFromCts(cts({}), { minPfSignals: 1.3 }).minPfSignals, 2.2);
  assert.equal(syncOverlayFlags({ ...saved, minPfSignals: 1.3 }).minPfSignals, 2.2);
  assert.equal(syncOverlayFlags({ ...saved, minPfSignals: 2.7 }).minPfSignals, 2.7);
  const bounds = overlayFromCts(cts(), { minPfMicroN: 9, minPfMinimalN: 3, minPfShortN: 4, minPfMediumN: 7 });
  assert.deepEqual([bounds.minPfMicroN, bounds.minPfMinimalN, bounds.minPfShortN, bounds.minPfMediumN], [9, 9, 9, 9]);
  const reset = defaultOverlay();
  reset.minPfSignals = 2;
  reset.symbols.push("TEST-USDT");
  assert.equal(defaultOverlay().minPfSignals, 2.2);
  assert.equal(defaultOverlay().symbols.includes("TEST-USDT"), false);
});

test("pre-history settings retain two weeks and a separate collection target", () => {
  const defaults = overlayFromCts(cts());
  assert.equal(defaults.histLookbackBars, 10080, "seven days of pre-history by default");
  assert.equal(defaults.histLookbackMax, 20160);
  assert.equal(defaults.histLookbackTargetN, 12);
  assert.equal(defaults.setGateMinTrades, 0, "collection must not add an admission gate");
  assert.equal(overlayFromCts(cts({histLookbackBars: 30000})).histLookbackBars, 20160);
  assert.equal(overlayFromCts(cts({histLookbackMax: 30000})).histLookbackMax, 20160);
  const saved = overlayFromCts(cts({ histLookbackBars: 4320, histLookbackMax: 4320, histLookbackTargetN: 30 }));
  assert.equal(saved.histLookbackBars, 4320);
  assert.equal(saved.histLookbackMax, 4320);
  assert.equal(saved.histLookbackTargetN, 30);
  assert.equal(overlayFromCts(cts({ histLookbackBars: 5000, histLookbackMax: 6000 })).histLookbackBars, 5000);
  assert.equal(overlayFromCts(cts({ histLookbackMax: 6000 })).histLookbackMax, 6000);
});

test("Main long N is independently limited to 1 through 200", () => {
  assert.equal(overlayFromCts(cts({ setGateWindow: 10, mainGateN: 200 })).mainGateN, 200);
  assert.equal(overlayFromCts(cts({ mainGateN: 3 })).mainGateN, 3);
  assert.equal(overlayFromCts(cts({ mainGateN: 250 })).mainGateN, 200);
});

test("the Main short window and the Main minimal window default to the owner's settings", () => {
  const o = overlayFromCts(cts());
  assert.equal(o.mainShortEnabled, true);
  assert.deepEqual(o.mainShortWindows, [5, 10, 15]);
  assert.equal(o.mainShortMaxRatio, 0.5);
  assert.equal(o.mainShortMin, 1, "no minimum-orders gate (owner 2026-11-04)");
  assert.equal(o.mainShortMargin, 1.02);
  assert.equal(o.mainMinN, 0, "the Main minimal window is off by default");
  assert.equal(o.mainMinMode, "positive");
});

test("the earlier mainAuto keys still load, and the new key wins when both are given", () => {
  const legacy = overlayFromCts(cts({ mainAutoEnabled: false, mainAutoWindows: [4, 6], mainAutoMaxRatio: 0.3, mainAutoMin: 5, mainAutoMargin: 1.1 }));
  assert.equal(legacy.mainShortEnabled, false);
  assert.deepEqual(legacy.mainShortWindows, [4, 6]);
  assert.equal(legacy.mainShortMaxRatio, 0.3);
  assert.equal(legacy.mainShortMin, 5);
  assert.equal(legacy.mainShortMargin, 1.1);
  const both = overlayFromCts(cts({ mainShortEnabled: true, mainAutoEnabled: false, mainShortWindows: [5], mainAutoWindows: [9] }));
  assert.equal(both.mainShortEnabled, true);
  assert.deepEqual(both.mainShortWindows, [5]);
});

test("the Main minimal window is held to 0..10 and to a mode of positive or negative", () => {
  assert.equal(overlayFromCts(cts({ mainMinN: 99 })).mainMinN, 10);
  assert.equal(overlayFromCts(cts({ mainMinN: -2 })).mainMinN, 0);
  for (const n of [1,2,3,4,5,9,10]) {
    const loaded = overlayFromCts(cts({mainMinN:n}));
    assert.equal(overlayFromCts(cts(), syncOverlayFlags(loaded)).mainMinN, n);
  }
  assert.equal(overlayFromCts(cts({ mainMinN: 2, mainMinMode: "NEGATIVE" })).mainMinMode, "negative");
  assert.equal(overlayFromCts(cts({ mainMinMode: "sideways" })).mainMinMode, "positive");
  assert.equal(overlayFromCts(cts({ mainMinN: 2, mainMinMode: "Both" })).mainMinMode, "both");
  assert.equal(overlayFromCts(cts({ setGateMinN: 2, setGateMinMode: "both" })).setGateMinMode, "both");
  assert.equal(overlayFromCts(cts({ setGateMinN: 2, setGateMinMode: "negative" })).setGateMinMode, "negative", "the Base minimal window reads the same way");
  assert.equal(overlayFromCts(cts({ setGateMinN: 2, setGateMinMode: "AvgNegative" })).setGateMinMode, "avgnegative", "the average rule loads");
  assert.equal(overlayFromCts(cts({ mainMinN: 3, mainMinMode: "avgboth" })).mainMinMode, "avgboth");
  assert.equal(overlayFromCts(cts({ mainMinN: 1, mainMinMode: "avgpositive" })).mainMinMode, "avgpositive");
});

test("pause after success: mode, minutes, candidates and per-indication minutes are bounded and survive a settings load", () => {
  const loaded = overlayFromCts(
    cts({ pauseMode: "auto", pauseFixedMin: 9999, pauseCandidates: "30, 5; 5, 0, -3, 9999", pauseAutoMax: 5, pauseAutoMin: 2, pausePack: { general: 15, bad: -4, z: "q" } }),
  );
  assert.equal(loaded.pauseMode, "auto");
  assert.equal(loaded.pauseFixedMin, 240, "a fixed pause is at most four hours");
  assert.deepEqual(loaded.pauseCandidates, [5, 30, 240], "candidates are unique whole minutes, ascending, 1-240");
  assert.equal(loaded.pauseAutoMax, 10);
  assert.equal(loaded.pauseAutoMin, 8, "the sample floor the engine applies (MIN_VALIDATION_N)");
  assert.deepEqual(loaded.pausePack, { general: 15 });
  assert.equal(overlayFromCts(cts({ pauseMode: "sideways" })).pauseMode, "auto", "an unknown mode falls back to the default, auto");
  assert.equal(overlayFromCts(cts()).pauseMode, "auto", "auto is the default");
  assert.equal(overlayFromCts(cts({ pauseMode: "off" })).pauseMode, "off", "off stays selectable");
  assert.deepEqual(overlayFromCts(cts()).pauseCandidates, [2, 3, 5, 8, 12, 20, 30, 45, 60]);
});

test("indication range configurations are normalised the way the engine expands them", () => {
  const out = overlayFromCts(
    cts({
      indicationConfigs: [
        { label: "fast", families: "donch, kelt", ranges: "8, 99, 14", timeframes: [1, 7, "c", "x"], relations: ["", "T5"], stepMin: 12, stepMax: 3, slRatios: [1, 9], types: ["base", "nope"], pause: 15, signalIntervalMinutes: 3, holdMinutes: 25 },
        { enabled: false, pause: "auto", signalIntervalMinutes: 7, holdMinutes: 721 },
        "junk",
      ],
    }),
  ).indicationConfigs;
  assert.equal(out.length, 3);
  assert.deepEqual(out[0].families, ["donch", "kelt"]);
  assert.deepEqual(out[0].ranges, [8, 14], "ranges outside 2-60 are dropped");
  assert.deepEqual(out[0].timeframes, [1, "c", "x"], "only 1/5/15/30 minutes and the combined votes");
  assert.deepEqual(out[0].relations, ["", "T5"]);
  assert.ok(out[0].stepMax >= out[0].stepMin, "the step range is ordered");
  assert.deepEqual(out[0].slRatios, [1], "SL ratios outside 0.5-3.5 are dropped");
  assert.deepEqual(out[0].types, ["base"]);
  assert.equal(out[0].pause, 15);
  assert.equal(out[0].signalIntervalMinutes, 3);
  assert.equal(out[0].holdMinutes, 25);
  assert.equal(out[1].enabled, false);
  assert.equal(out[1].pause, "auto");
  assert.equal(out[1].signalIntervalMinutes, undefined);
  assert.equal(out[1].holdMinutes, undefined);
  assert.equal(out[2].label, "entry 3", "an unreadable entry becomes the default entry");
  assert.deepEqual(overlayFromCts(cts()).indicationConfigs, []);
});

test("the desk pause defaults equal the engine's", () => {
  const py = readFileSync(new URL("../../server/pulse/set_engine.py", import.meta.url), "utf8");
  const cands = /PAUSE_CANDIDATES_DEFAULT = \(([0-9, ]+)\)/.exec(py)?.[1].split(",").map((x) => Number(x.trim()));
  const max = Number(/PAUSE_MAX = (\d+)/.exec(py)?.[1]);
  const o = overlayFromCts(cts());
  assert.deepEqual(o.pauseCandidates, cands);
  assert.equal(o.pauseFixedMin <= max, true);
  assert.equal(overlayFromCts(cts({ pauseFixedMin: 1e6 })).pauseFixedMin, max);
  assert.equal(Number(/PAUSE_AUTO_MAX_DEFAULT = (\d+)/.exec(py)?.[1]), o.pauseAutoMax);
  assert.equal(Number(/PAUSE_AUTO_MIN_DEFAULT = (\d+)/.exec(py)?.[1]), o.pauseAutoMin);
});

test("the manual floor per TP step is 1 + TP% x ratio on the 0.1% grid rounded down, with the engine's numbers", () => {
  // the same table as scripts/regression/step_pf.py
  const table: Array<[number, number, number]> = [
    [0.2, 0.2, 1.04], [0.25, 0.2, 1.04], [0.29, 0.2, 1.04], [0.3, 0.2, 1.06], [3.2, 0.2, 1.64], [3.5, 0.2, 1.7], [9.0, 0.2, 1.7], [5.0, 0.2, 1.7], [4.2, 0.2, 1.7], [1.5, 1.5, 3.25],
    [0.1, 0.2, 1.02], [0.2, 1.1, 1.22], [3.5, 1.1, 4.85], [1.0, 0.1, 1.1], [0.5, 0.2, 1.1],
  ];
  for (const [tp, ratio, want] of table) assert.equal(manualStepPf(tp, ratio), want, `${tp}% at ratio ${ratio}`);
  const snaps: Array<[unknown, number]> = [[0.05, 0.1], [0.1, 0.1], [0.2, 0.2], [0.33, 0.35], [1.1, 1.1], [1.5, 1.5], [1.8, 1.5], ["x", 0.2], [null, 0.2], [Number.NaN, 0.2], [Infinity, 0.2]];
  for (const [raw, want] of snaps) assert.equal(stepPfRatio(raw), want, `ratio ${String(raw)}`);
});

test("the TP-step floor settings are on by default, bounded, and survive a settings load", () => {
  const d = overlayFromCts(cts());
  assert.deepEqual([d.minPfByStep, d.minPfStepAuto, d.minPfStepRatio, d.minPfStepAutoN, d.minPfStepAutoMin], [true, true, 0.3, 20, 1]);
  const o = overlayFromCts(cts({ minPfByStep: false, minPfStepAuto: false, minPfStepRatio: 0.45, minPfStepAutoN: 12, minPfStepAutoMin: 500 }));
  assert.deepEqual([o.minPfByStep, o.minPfStepAuto, o.minPfStepRatio, o.minPfStepAutoN, o.minPfStepAutoMin], [false, false, 0.46, 12, 500]);
  assert.equal(d.rankByLane, true);
  assert.equal(overlayFromCts(cts({ rankByLane: false })).rankByLane, false);
  const bad = overlayFromCts(cts({ minPfStepRatio: "x", minPfStepAutoN: 999, minPfStepAutoMin: 1 }));
  assert.deepEqual([bad.minPfStepRatio, bad.minPfStepAutoN, bad.minPfStepAutoMin], [0.2, 50, 1]);
  assert.equal(overlayFromCts(cts({ minPfStepRatio: 1.8 })).minPfStepRatio, 1, "the static ratio ends at 10");
  assert.equal(overlayFromCts(cts({ minPfStepRatio: 0.01 })).minPfStepRatio, 0.1, "and starts at 0.1");
});

test("Absolute SL distances preserve half steps without changing old defaults", () => {
  const overlay = overlayFromCts(cts({ setPriceDistanceGrid: true, setPriceSlDistances: [.1, .15, .55, .8, .83, 1.2] }));
  assert.deepEqual(syncOverlayFlags(overlay).setPriceSlDistances, [.1, .15, .55, .8, 1.2]);
  assert.equal(overlayFromCts(cts()).setPriceSlDistances[0], .2);
});


test("per-config lane policy, major/minor identity and quarter SL survive settings round-trip", () => {
  const entry = {label:"Micro", names:["momchg_n5_t1"], major:"trend", minor:"additional", coordination:"independent", symbols:["BTC-USDT"], slRatios:[.25,.5],
    lastNLanes:[{id:"minor",role:"minor",scope:"symbol",lastN:{baseLong:20,realN:5},minPfByStep:{"2":1.01}}]};
  const parsed = indicationConfigList([entry])[0];
  assert.deepEqual(parsed.slRatios,[.25,.5]);
  assert.equal(parsed.major,"trend"); assert.equal(parsed.minor,"additional");
  assert.equal(parsed.lastNLanes![0].lastN.realN,5);
  const ov = overlayFromCts(cts({indicationConfigs:[entry]}));
  assert.deepEqual(overlayFromCts(cts(), syncOverlayFlags(ov)).indicationConfigs,ov.indicationConfigs);
  assert.throws(()=>indicationConfigList([{...entry,lastNLanes:[{id:"bad",lastN:{realN:0}}]}]));
});


test("TP-step PF ratio decimal midpoints match native half-up normalization", () => {
  for(let k=0;k<28;k++) assert.equal(stepPfRatio(.125+.05*k), Math.round((.15+.05*k)*100)/100);
  assert.equal(stepPfRatio(1e300),1.5);
  assert.equal(stepPfRatio(-1e300),.1);
});

test("Normal and Trailing range processing survives save/reload without enabling a sibling", () => {
  const value = {micro:{normal:false,trailing:false},short:{normal:true,trailing:true}};
  const loaded=overlayFromCts(cts(),{stratNormal:false,stratTrailing:true,strategyProcessingByRange:value});
  const saved=overlayFromCts(cts(),syncOverlayFlags(loaded));
  assert.deepEqual(saved.strategyProcessingByRange,value);
  assert.equal(saved.stratNormal,false);
});

test("Signals: long range by name, entry holds, and floors per range and type", () => {
  const [plain, named] = signalConfigList([{ sources: ["ema-cross"] }, { sources: ["ema-cross"], ranges: ["long", "bogus"], holdMinutes: 2000, trailTimeExit: false }]);
  assert.deepEqual(plain.ranges, ["short", "medium"]);
  assert.equal(plain.holdMinutes, undefined);
  assert.deepEqual(named.ranges, ["long"]);
  assert.equal(named.holdMinutes, 720);
  assert.equal(named.trailTimeExit, false);
  assert.deepEqual(signalFloorsBy({ short: 1.3, long: { trail: 0.5, "*": 9, x: 2 }, huge: 2, medium: "a" }), { short: 1.3, long: { trail: 1.02, "*": 5 } });
  assert.deepEqual(signalFloorsBy(null), {});
});

test("DCA auto rungs: fractions of the stop read as the engine reads them, one late rung by default", () => {
  assert.deepEqual(dcaAutoFracsOf([0.2, 0.1, 0.15, 5, "x", 0.1]), [0.1, 0.15, 0.2]);
  assert.deepEqual(dcaAutoFracsOf("0.2, 0.1"), [0.1, 0.2]);
  assert.deepEqual(dcaAutoFracsOf(undefined), [0.4]);
  assert.deepEqual(overlayFromCts(cts()).dcaAutoFracs, [0.4]);
  assert.equal(overlayFromCts(cts()).dcaAutoMult, 0.5);
  assert.deepEqual(overlayFromCts(cts({ dcaAutoFracs: [0.1, 0.15, 0.2], dcaAutoMult: 9 })).dcaAutoFracs, [0.1, 0.15, 0.2]);
  assert.equal(overlayFromCts(cts({ dcaAutoMult: 9 })).dcaAutoMult, 2);
});

test("individual SL caps keep independent 0.05 increments and ignore invalid steps", () => {
  const caps = {1: .9, 2: .55, 3: 1.15, 50: 1.4};
  const source = overlayFromCts(cts({slMaxByStep: {...caps, 0: .9, 51: .8, 4: Infinity}}));
  assert.deepEqual(source.slMaxByStep,caps);
  assert.deepEqual(overlayFromCts(cts(),source).slMaxByStep,caps);
});

test("New settings enable parallel profiles and preserve opt-outs", () => {
  for (const settings of [defaultOverlay(), overlayFromCts(cts())]) {
    assert.deepEqual(settings.stageLastN.parallel, ["activity", "stable03"]);
    settings.stageLastN.parallel = [];
    assert.deepEqual(overlayFromCts(cts(), syncOverlayFlags(settings)).stageLastN.parallel, []);
  }
  assert.equal(overlayFromCts(cts(), {}).stageLastN.enabled, false);
});

test("Forced defaults, Axis recovery and Auto minimal PF Ratio survive settings round trips", () => {
  const x = defaultOverlay();
  assert.equal(new Set(x.forcedSymbols).size,12);
  for (const token of ["BCH","XRP","SOL","ZEC"]) assert.ok(x.forcedSymbols?.includes(token+"-USDT"));
  assert.equal(x.axisRecoveryRatio,1.2);
  const updated=syncOverlayFlags(overlayFromCts(cts(),{...x,forcedSymbols:[],axisRecoveryRatio:1.15,minPfRatio:4}));
  assert.equal(updated.minPfRatio,4);
  assert.deepEqual(updated.forcedSymbols,[]);
  assert.equal(updated.axisRecoveryRatio,1.15);
});

test("minimum PF ratio, target after costs and pause scope load with the engine's bounds", () => {
  const d = overlayFromCts(cts());
  assert.deepEqual([d.minPfRatio, d.minPfStageIncrease, d.tpAddCost, d.pauseScope, d.pauseLoss, d.pauseLossFixedMin], [4, 1, 1, "pack", "off", 0]);
  const o = overlayFromCts(cts({ minPfRatio: 4, minPfStageIncrease: 2, tpAddCost: true, pauseScope: "range", pauseLoss: "fixed", pauseLossFixedMin: 7 }));
  assert.deepEqual([o.minPfRatio, o.minPfStageIncrease, o.tpAddCost, o.pauseScope, o.pauseLoss, o.pauseLossFixedMin], [4, 2, 50, "range", "fixed", 7]);
  for (const bad of [0, 11, 4.5, "x", null]) assert.equal(minPfRatio(bad), 0);
  assert.deepEqual([0.1, 0.2, 0.5, 1, 1.8].map((tp) => ratioFloor(tp, 4)), [1.04, 1.08, 1.2, 1.4, 1.72]);
  assert.deepEqual(stageFloors(1.08, 1), [1.08, 1.088, 1.0968, 1.1065]);
  assert.equal(manualFloor(1, { minPfRatio: 0, minPfStepRatio: 0.2 }), 1.2);
});

test("hold defaults and candidates per TP range drop what the engine drops", () => {
  const d = overlayFromCts(cts());
  assert.deepEqual([d.holdByRange, d.holdCandidatesByRange, d.holdAutoEvery], [{}, {}, 0]);
  const o = overlayFromCts(cts({ holdByRange: { micro: 25, short: 90, bogus: 5, minimal: -4 }, holdCandidatesByRange: { micro: [40, 10, 25, 999999, "x"] }, holdAutoEvery: 25 }));
  assert.deepEqual([o.holdByRange, o.holdCandidatesByRange, o.holdAutoEvery], [{ micro: 25, short: 90 }, { micro: [10, 25, 40] }, 25]);
});

test("Static Minimal PF Ratio is independent of Auto across all TP steps", () => {
  assert.deepEqual([undefined, false, "bad", 0, 3.1, 12].map(staticMinimalPfRatio), [3, 3, 3, 1, 3.2, 10]);
  for (const ratio of [3, 3.2, 1, 10]) for (const auto of [1, 4, 10]) {
    const o = overlayFromCts(cts(), { staticMinimalPfRatio: ratio, minPfRatio: auto });
    assert.equal(o.minPfStepRatio, ratio / 10);
    for (let step = 1; step <= 50; step++)
      assert.equal(manualFloor(step / 10, o), Number((1 + step * ratio / 100).toFixed(4)));
  }
});
