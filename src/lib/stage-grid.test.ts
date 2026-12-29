import { hourCapsOf, hourCapsText, hourRangesOf, hourRangeToggled, HOUR_KINDS, HOUR_BROAD_PATHS, hourBlockOn, hourOverallOn, hourPathsOf, hourPretest, hourPathsPatch, hourSetsOf } from "./stage-grid.ts";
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
  assert.deepEqual(settings.base.shortPositive, []);
  assert.deepEqual(settings.base.shortNegative, [6, 9, 12, 15]);
  assert.deepEqual(settings.main.longModes, ["none"]);
  assert.deepEqual(settings.main.lastPositive, []);
  assert.deepEqual(settings.main.lastNegative, [1, 3]);
  assert.deepEqual(settings.real.longModes, ["inherit"]);
  assert.deepEqual(settings.exec.shortPositive, []);
  assert.deepEqual(settings.exec.shortNegative, [16]);
  assert.deepEqual(stageGridOf(settings), settings);
  assert.equal(stageGridOf(false).enabled, false);
});

test("stage defaults use Base Short 6–15 by three and an Exec Short-20 end gate", () => {
  const settings = stageGridOf({ enabled: true });
  assert.deepEqual(settings.base.shortPositive, [6, 9, 12, 15]);
  assert.deepEqual(settings.base.shortNegative, [6, 9, 12, 15]);
  assert.deepEqual(settings.exec.shortPositive, [20]);
  assert.deepEqual(settings.exec.shortNegative, [20]);
  assert.deepEqual(stageGridOf({ base: { short: [4, 8, 16] } }).base.shortPositive, [4, 8, 16]);
  assert.deepEqual(stageGridOf({ exec: { short: [] } }).exec.shortPositive, [20]);
});

test("Real and Exec support Short through 30, with custom choices preserved", () => {
  const settings = stageGridOf({
    real: { short: [8, 28] },
    exec: { short: [4, 20, 24, 28, 30, 32], shortModes: ["positive", "negative"] },
  });
  assert.deepEqual(settings.real.shortPositive, [8, 28]);
  assert.deepEqual(settings.real.shortNegative, [8, 28]);
  assert.deepEqual(settings.exec.shortPositive, [4, 20, 24, 28, 30]);
  assert.deepEqual(settings.exec.shortNegative, [4, 20, 24, 28, 30]);
  assert.deepEqual(stageGridOf({ exec: { short: [] } }).exec.shortPositive, [20]);
  assert.deepEqual(stageGridOf({ real: { short: [] } }).real.shortPositive, [4, 8, 12, 16, 20, 24, 28, 30]);
  assert.deepEqual(stageGridOf({ exec: { short: [4, 8, 12, 16] } }).exec.shortPositive, [4, 8, 12, 16]);
});

test("stage window signs and independent long ranges survive normalization", () => {
  const settings = stageGridOf({
    base: { long: [20, 30], shortPositive: [0, 5], shortNegative: [4, 8], lastPositive: [0, 1, 2, 3, 4, 5, 6], lastNegative: [0, 1, 2, 3, 4, 5, 6] },
    main: { long: [12, 16], shortPositive: [0, 5], shortNegative: [4, 8], lastPositive: [0, 1, 2, 3, 4, 5, 6], lastNegative: [0, 1, 2, 3, 4, 5, 6] },
    real: { long: [12, 16], shortPositive: [0, 5], shortNegative: [4, 8], lastPositive: [0, 1, 2, 3, 4, 5, 6], lastNegative: [0, 1, 2, 3, 4, 5, 6] },
  });
  assert.deepEqual(settings.base.long, [20, 30]);
  assert.deepEqual(settings.main.long, [12, 16]);
  assert.deepEqual(settings.real.long, [12, 16]);
  assert.deepEqual(settings.main.shortPositive, [0, 5]);
  assert.deepEqual(settings.main.shortNegative, [4, 8]);
  assert.deepEqual(settings.main.lastPositive, [0, 1, 2, 3, 4, 5, 6]);
  assert.deepEqual(settings.main.lastNegative, [0, 1, 2, 3, 4, 5, 6]);
  assert.deepEqual(stageGridOf(settings), settings);
});

test("Exec End is off without its key and keeps every valid choice", () => {
  assert.deepEqual(execEndOf(undefined), { enabled: false, windows: [20], pause: [0], next: [1] });
  assert.deepEqual(execEndOf({ enabled: true, windows: [6, 5, 7, 50, 51, 1], pause: [0, 6, 9, 3], next: [1, 5, 6, 9], maxVolumeUnits: 2 }),
    { enabled: true, windows: [1, 5, 6, 7, 50], pause: [0, 3, 6], next: [1, 5, 6], maxVolumeUnits: 2 });
  assert.equal(execEndOf({ enabled: false, maxVolumeUnits: 1 }).maxVolumeUnits, 1);
  assert.equal(execEndOf({ maxVolumeUnits: 2.5 }).maxVolumeUnits, undefined);
});

test("settings keep engine-supported custom counts and leave unspecified signs off", () => {
  const result = stageGridOf({
    base: { long: [12, 20], shortPositive: [5, 45], lastNegative: [10, 11] },
    main: { long: [7, 18], shortNegative: [4, 33], lastPositive: [0, 50] },
  });
  assert.deepEqual(result.base.long, [20]);
  assert.deepEqual(result.base.shortPositive, [5, 45]);
  assert.deepEqual(result.base.shortNegative, []);
  assert.deepEqual(result.base.lastPositive, []);
  assert.deepEqual(result.base.lastNegative, [10, 11]);
  assert.deepEqual(result.main, { long: [7, 18], longModes: [], shortPositive: [], shortNegative: [4, 33], lastPositive: [0, 50], lastNegative: [] });
  assert.deepEqual(stageGridOf(result), result);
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
