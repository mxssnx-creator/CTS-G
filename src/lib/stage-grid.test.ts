import { readFileSync } from "node:fs";
import { SIGNAL_SOURCES } from "./config-model.ts";
import { hourRangeMode, hourRangeModePatch, hourCapsOf, hourCapsText, hourFlashOf, hourFrameSeconds, hourFrameStart, hourLabel, HOUR_FRAMES, hourRangesOf, hourRangeToggled, HOUR_KINDS, HOUR_BROAD_PATHS, HOUR_BLOCK_COUNTS, hourBlockSteps, hourBlockMode, hourBlockOn, hourRelateMode, relateRun, relateLeast, withRelateRun, HOUR_BLOCK_AUTO, HOUR_RELATE_BACK, hourOverallOn, hourPathsOf, hourPretest, hourFloorOf, hourPathsPatch, hourSetsOf, hourPartOn, HOUR_ACTIVE, HOUR_CONFIRM, HOUR_DCA, HOUR_HALF, HOUR_LANES, hourReboundOf } from "./stage-grid.ts";
import assert from "node:assert/strict";
import test from "node:test";
import { execEndOf, postStageEvidence, stageGridOf } from "./stage-grid.ts";

test("Post-Base uses the distinct validated closes of every qualified Base lane", () => {
  const validatedBase = { orders: 100, gain: 1.25, loss: 1, pf: 1.25 };
  const selected = { orders: 5, gain: 0.2, loss: 0.1, pf: 2 };
  const postStages = { base: selected, main: selected };
  assert.equal(postStageEvidence({ validatedBase, postStages }, "base"), validatedBase);
  assert.equal(postStageEvidence({ validatedBase, postStages }, "main"), selected);
  assert.equal(postStageEvidence({ postStages }, "base"), selected);
});

test("stage settings preserve independent sign and inherited Long selections", () => {
  const settings = stageGridOf({
    base: { long: [20, 50, 99, 20], shortModes: ["negative"] },
    main: { last: [1, 3], longModes: ["none"], lastModes: ["negative"] },
    real: { longModes: ["inherit"] },
    exec: { short: [16], shortModes: ["negative"] },
  });
  assert.deepEqual(settings.base.long, [20, 50]);
  assert.deepEqual(settings.base.shortModes, ["negative"]);
  assert.deepEqual(settings.main.longModes, ["none"]);
  assert.deepEqual(settings.main.last, [1, 3]);
  assert.deepEqual(settings.main.lastModes, ["negative"]);
  assert.deepEqual(settings.real.longModes, ["inherit"]);
  assert.deepEqual(settings.exec.shortModes, ["negative"]);
  assert.deepEqual(stageGridOf(settings), settings);
  assert.equal(stageGridOf(false).enabled, false);
});

test("stage defaults use Base Short 6–15 by three and an Exec Short-20 end gate", () => {
  const settings = stageGridOf({ enabled: true });
  assert.deepEqual(settings.base.short, [6, 9, 12, 15]);
  assert.deepEqual(settings.exec.short, [20]);
  assert.deepEqual(stageGridOf({ base: { short: [4, 8, 16] } }).base.short, [4, 8, 16]);
  assert.deepEqual(stageGridOf({ exec: { short: [] } }).exec.short, [20]);
});

test("Real and Exec support Short through 30, with custom choices preserved", () => {
  const settings = stageGridOf({
    real: { short: [8, 28] },
    exec: { short: [4, 20, 24, 28, 30, 32], shortModes: ["positive", "negative"] },
  });
  assert.deepEqual(settings.real.short, [8, 28]);
  assert.deepEqual(settings.exec.short, [4, 20, 24, 28, 30]);
  assert.deepEqual(settings.exec.shortModes, ["positive", "negative"]);
  assert.deepEqual(stageGridOf({ exec: { short: [] } }).exec.short, [20]);
  assert.deepEqual(stageGridOf({ real: { short: [] } }).real.short, [4, 8, 12, 16, 20, 24, 28, 30]);
  assert.deepEqual(stageGridOf({ exec: { short: [4, 8, 12, 16] } }).exec.short, [4, 8, 12, 16]);
});

test("Long-only and independent Exec menus survive serialization", () => {
  const grid = stageGridOf({exec: {short: [0,5,10,15,20], last:[0,6]}, main:{short:[0],last:[0],longModes:["none"]}});
  assert.equal(grid.base.longOnly, true);
  assert.deepEqual(grid.exec.short, [0,5,10,15,20]);
  assert.deepEqual(grid.exec.last, [0,6]);
  assert.ok(grid.main.longModes.includes("inherit"));
  assert.deepEqual(stageGridOf(JSON.parse(JSON.stringify(grid))),grid);
});

test("zero Base Long stays disabled with active Short and Last", () => {
  const grid=stageGridOf({base:{long:[0],short:[6],last:[2]}});
  assert.deepEqual(grid.base.long,[0]);
  assert.deepEqual(stageGridOf(grid),grid);
});

test("stress and split filters stay opt-in", () => {
  assert.equal(stageGridOf({}).stress2bp,false);
  assert.equal(stageGridOf({}).mainHalves,false);
  const a=stageGridOf({stress2bp:true,mainHalves:true});
  assert.ok(a.stress2bp && a.mainHalves);
  assert.deepEqual(stageGridOf(a),a);
});

test("filter settings round-trip without changing Exec windows", () => {
  const x = stageGridOf({stress2bp:true,stressBps:0.5,mainHalves:true,mainHalfSize:4,exec:{short:[5,20],last:[0,1,2],longOnly:true}});
  assert.equal(x.stressBps,0.5);
  assert.equal(x.mainHalfSize,4);
  assert.deepEqual(x.exec.short,[5,20]);
  assert.deepEqual(stageGridOf(x),x);
});

test("parallel profiles round-trip and explicit opt-out survives", () => {
  const x = stageGridOf({parallel:["activity","activity","stable03","bad"],base:{long:[0,12]}});
  assert.deepEqual(x.parallel,["activity","stable03"]);
  assert.deepEqual(x.base.long,[0,12]);
  assert.deepEqual(stageGridOf(x),x);
  assert.deepEqual(stageGridOf({...x,parallel:[]}).parallel,[]);
});

test("Exec End is off without its key and keeps every valid choice", () => {
  assert.deepEqual(execEndOf(undefined), { enabled: false, windows: [20], pause: [0], next: [1] });
  assert.deepEqual(execEndOf({ enabled: true, windows: [30, 5, 7], pause: [0, 9, 3], next: [] }), { enabled: true, windows: [5, 30], pause: [0, 3], next: [1] });
});

test("the Block add of the hourly Sets is on unless switched off", () => {
  const on = [undefined, true, {}, { at: 2 }, { enabled: true }].map((block) => hourBlockOn(hourSetsOf({ enabled: true, block })));
  const off = [false, { enabled: false }].map((block) => hourBlockOn(hourSetsOf({ enabled: true, block })));
  assert.deepEqual([on, off], [[true, true, true, true, true], [false, false]]);
});

test("Block -Overall is on unless switched off", () => {
  assert.deepEqual([undefined, true, {}, { levels: 2 }].map((overall) => hourOverallOn({ overall })), [true, true, true, true]);
  assert.deepEqual([false, { enabled: false }].map((overall) => hourOverallOn({ overall })), [false, false]);
});

test("the paths of the hourly Sets read as the engine reads them and come back unchanged", () => {
  assert.equal(hourPathsOf({}).length, 1);
  assert.deepEqual(hourPathsOf(hourPathsPatch(HOUR_BROAD_PATHS)), HOUR_BROAD_PATHS);
  const odd = hourPathsOf({ lanes: "x", paths: [[[{ n: 0, below: 1 }]], [[{ n: 5, atLeast: 1.2, by: "moon", pause: 99 }]], [[{ n: 5, atLeast: 1.2 }]], HOUR_BROAD_PATHS[0]] });
  assert.deepEqual(odd.slice(1), [[[{ n: 5, atLeast: 1.2 }]], HOUR_BROAD_PATHS[0]]);
  const cleared = hourPathsPatch([[[{ n: 9, below: undefined, atLeast: 1, by: undefined }]]]);
  assert.deepEqual(cleared.lanes, [[{ n: 9, atLeast: 1 }]]);
});

test("indication ranges read as the engine reads them and toggle one at a time", () => {
  assert.deepEqual(hourRangesOf(undefined, "rsi"), []);
  assert.deepEqual(hourRangesOf({ rsi: ["long", "huge"], move: true }, "rsi"), ["long"]);
  const without = hourRangeToggled(true, "active", "medium");
  assert.deepEqual([Object.keys(without).length, without.active, without.rsi], [HOUR_KINDS.length, ["short", "long"], ["short", "medium", "long"]]);
  assert.deepEqual(hourRangeToggled({ rsi: ["short"] }, "rsi", "short"), {});
});

test("the pre-test is read as the engine reads it", () => {
  assert.deepEqual(hourPretest({ pretest: { days: 20 } }), { days: 20, atLeast: 1 });
  assert.deepEqual(hourPretest({ pretest: { days: 10, atLeast: 1.2 } }), { days: 10, atLeast: 1.2 });
  for (const pretest of [undefined, null, 5, { days: 0 }, { days: 1.5 }, { days: 181 }, { days: 10, enabled: false }, { days: 10, atLeast: 0 }]) assert.equal(hourPretest({ pretest }).days, 0);
});

test("the stop ceiling per TP step reads back what was typed and drops what the engine would not take", () => {
  assert.deepEqual(hourCapsOf("100:1, 6:4 12:2; 0:2, 7:9, x, 5"), [[6, 4], [12, 2], [100, 1]]);
  assert.equal(hourCapsText(hourCapsOf("6:4, 12:2, 100:1")), "6:4, 12:2, 100:1");
  assert.deepEqual([hourCapsOf(""), hourCapsText(undefined)], [[], ""]);
});

test("the 10-second frame reads its flash settings as the engine does, an empty trade list stays empty", () => {
  const usual = hourFlashOf({});
  assert.deepEqual([usual.trade, usual.tradeFast, usual.tradeStops, usual.short, usual.stops.length, usual.stops[0], usual.stops[7]], [[4, 5, 6, 8, 10], [3], [0.5], false, 8, 0.15, 0.5]);
  assert.deepEqual([usual.steps.slice(0, 5), hourFlashOf({ steps: [1.2, 1, 2.5, 2.9] }).steps], [[1, 1.5, 2, 2.5, 3], [1, 2.5]]);
  assert.deepEqual([usual.slow, hourFlashOf({ slow: {} }).slow, hourFlashOf({ slow: { trade: [], losing: false } }).slow, hourFlashOf({ slow: { enabled: false } }).slow], [undefined, { trade: [8, 10], losing: true }, { trade: [], losing: false }, undefined]);
  assert.deepEqual([usual.far, hourFlashOf({ far: {} }).far, hourFlashOf({ far: { steps: [4, 20], trade: [], stops: [1] } }).far], [undefined, { steps: [12, 15, 18, 20, 25, 30, 35, 40], stops: [0.4, 0.5, 0.75, 1], trade: [12, 15, 18, 20, 25, 30, 35, 40] }, { steps: [20], stops: [1], trade: [] }]);
  const own = hourFlashOf({ trade: [], tradeFast: [2, 2, 1], stops: [0.05, 9], tradeStops: [0.8, 0.4], short: 1 });
  assert.deepEqual([own.trade, own.tradeFast, own.stops.length, own.tradeStops, own.short], [[], [1, 2], 8, [0.4, 0.8], false]);
  assert.deepEqual(HOUR_FRAMES.map(hourFrameSeconds), [10, 60, 180, 300, 900, 1800]);
  assert.deepEqual([hourLabel(), hourLabel("10s"), hourLabel(-10), hourLabel(5)], ["hourly candles", "10-second candles", "10-second candles", "5-minute candles"]);
  for (const file of ["overlay-bingx-x02.json", "overlay-bybit-x02.json"]) {      // a 10-second frame added in the desk is the shipped one
    const shipped = JSON.parse(readFileSync(new URL(`../../server/pulse/${file}`, import.meta.url), "utf8")).hourSets.frames.find((x: { tf: unknown }) => x.tf === "10s");
    const { flash, ...rest } = hourFrameStart("10s"), { flash: theirs, ...others } = shipped;
    assert.deepEqual([rest, hourFlashOf(flash)], [others, hourFlashOf(theirs)], file);
  }
});

test("a window may read the results after Block and Relate, never the one of Base", () => {
  const stage = [{ n: 20, atLeast: 1, by: "side", after: true }];
  assert.deepEqual(hourPathsOf({ lanes: [stage, stage], paths: [] })[0], [[{ n: 20, atLeast: 1, by: "side" }], stage]);
});

test("block and relate modes are read as the engine reads them", () => {
  assert.deepEqual([undefined, true, {}, { at: 2 }, false, { enabled: false, auto: {} }, { auto: true }, { auto: {} }, { auto: false }].map((block) => hourBlockMode({ block })),
    ["fixed", "fixed", "fixed", "fixed", "off", "off", "auto", "auto", "fixed"]);
  assert.deepEqual([undefined, null, true, {}, { by: "set" }, { relations: ["set"] }, { relations: ["set"], enabled: false }].map((relate) => hourRelateMode({ relate })),
    ["off", "off", "off", "set", "set", "overall", "off"]);
  assert.equal(hourBlockMode({ block: HOUR_BLOCK_AUTO }), "auto");
  assert.equal(hourRelateMode({ relate: HOUR_RELATE_BACK }), "overall");
});

test("The longest run of losses becomes one band for every Active and leaves with it", () => {
  const limited = withRelateRun({ relations: ["set"], active: [0, 2], most: 6 }, 2);
  assert.deepEqual(limited.runs, [[0, 2], [0, 2]]);
  assert.equal(relateRun(limited), 2);
  assert.equal(relateRun({ ...limited, active: [0] }), undefined);      // the engine drops a list that does not fit its actives
  assert.equal("runs" in withRelateRun(limited, undefined), false);
  const active = withRelateRun({ relations: ["set"], active: [2], most: 6 }, 6, 3);      // -Active: Sets that lost three to six in a row lately
  assert.deepEqual([active.runs, relateLeast(active), relateLeast({ relations: ["set"] }), withRelateRun(active, 9).runs, withRelateRun(active, 6, 8).runs], [[[3, 6]], 3, 0, [[3, 9]], [[6, 6]]]);
});

test("Entry confirmation, the part that leaves early, DCA and Block -Active are on only when they are there, and their defaults are what the engine reads", () => {
  for (const raw of [undefined, null, true, false, [], { enabled: false }]) assert.equal(hourPartOn(raw), false);
  assert.equal(hourPartOn({}), true);
  assert.equal(hourPartOn(HOUR_DCA), true);
  const engine = readFileSync(new URL("../../server/pulse/hour_book.py", import.meta.url), "utf8");
  assert.ok(engine.includes(`real("to", ${HOUR_CONFIRM.to},`) && engine.includes(`<= 50 else ${HOUR_CONFIRM.within},`));
  assert.ok(engine.includes(`DCA_SIZES = (${HOUR_DCA.sizes.join(", ")})`));
  assert.ok(engine.includes(`else "${HOUR_ACTIVE.by}"`) && HOUR_ACTIVE.most <= 2 && HOUR_DCA.auto.ask === "strong");
  for (const conn of ["bingx-x02", "bybit-x02"]) {
    const sets = JSON.parse(readFileSync(new URL(`../../server/pulse/overlay-${conn}.json`, import.meta.url), "utf8")).hourSets;
    assert.ok(hourPartOn(sets.confirm) && hourPartOn(sets.half) && hourPartOn(sets.dca) && hourPartOn(sets.block.active), conn);
    assert.deepEqual([sets.confirm.within, sets.half.at, sets.half.add, sets.dca.times, sets.block.active.by], [HOUR_CONFIRM.within, HOUR_HALF.at, HOUR_HALF.add, HOUR_DCA.times, HOUR_ACTIVE.by], conn);
  }
});

test("Block lanes and Relate: what the desk writes is what both demo overlays ship", () => {
  assert.deepEqual([HOUR_LANES.counts?.length, HOUR_LANES.steps, HOUR_LANES.active], [12, 6, [0, 1, 2]]);
  for (const conn of ["bingx-x02", "bybit-x02"]) {
    const sets = JSON.parse(readFileSync(new URL(`../../server/pulse/overlay-${conn}.json`, import.meta.url), "utf8")).hourSets;
    assert.deepEqual(sets.overall, HOUR_LANES, conn);
    assert.deepEqual(sets.relate, HOUR_RELATE_BACK, conn);
    const fast = sets.frames.find((x: { tf: unknown }) => x.tf === "10s");
    assert.deepEqual(fast.overall, hourFrameStart("10s").overall, conn);
  }
});

test("short, medium and long of a group: one type, three with shared coin windows, or nothing shared", () => {
  for (const mode of ["pooled", "types", "apart"] as const) assert.equal(hourRangeMode(hourRangeModePatch(mode)), mode);
  const own = { short: { stops: [5] } };
  assert.equal(hourRangeModePatch("types", own).ranges, own);
  assert.deepEqual(hourRangeModePatch("pooled", own), { ranges: undefined, together: undefined });
});

test("the desk offers every source of the engine", () => {
  const engine = readFileSync(new URL("../../server/pulse/signal_sources.py", import.meta.url), "utf8");
  const more = [...engine.match(/^MORE_SOURCES = \(([^)]*)\)/m)![1].matchAll(/"([^"]+)"/g)].map((x) => x[1]);
  assert.equal(more.length, 16);
  assert.deepEqual(more.filter((x) => !(HOUR_KINDS as readonly string[]).includes(x) || !(SIGNAL_SOURCES as readonly string[]).includes(x)), []);
});

test("Block -Overall: steps are read as the server reads them", () => {
  assert.deepEqual([{}, { steps: 4 }, { levels: 1 }, { steps: 1 }, { steps: 12 }].map((x) => hourBlockSteps(x)), [3, 4, 2, 3, 12]);
  assert.equal(HOUR_BLOCK_COUNTS.length, 12);
});

test("the trade against a move of hours reads as in hour_book.rebound_of", () => {
  const usual = { steps: [1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 32], trade: [1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 32], ratio: 4, most: 2, give: 2, hold: 24 };
  assert.deepEqual([undefined, null, true, [], { enabled: false }].map(hourReboundOf), [null, null, null, null, null]);
  assert.deepEqual(hourReboundOf({}), usual);
  assert.deepEqual(hourReboundOf({ steps: [3, 1, 3, 0], trade: [], ratio: 9, most: 1.5, give: 0, hold: 12 }), { steps: [1, 3], trade: [], ratio: 4, most: 1.5, give: 2, hold: 12 });
  assert.deepEqual(hourReboundOf({ steps: [1, 2, 8], trade: [8] })?.trade, [8]);
});

test("the Auto minimum PF reads as the engine does", () => {
  assert.deepEqual(hourFloorOf({ autoPf: {} }), { last: 12, by: ["source", "type", "source+type"], need: 2, ask: "range", samples: 20, default: 0 });
  assert.deepEqual(hourFloorOf({ autoPf: { last: 20, by: ["symbol", "symbol", "x"], need: 9, ask: "least", samples: 30, default: 1.1 } }), { last: 20, by: ["symbol"], need: 1, ask: "least", samples: 30, default: 1.1 });
  for (const autoPf of [undefined, null, { enabled: false }, { by: ["none"] }]) assert.equal(hourFloorOf({ autoPf }).last, 0);
});
