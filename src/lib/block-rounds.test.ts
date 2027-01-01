import { test } from "node:test";
import assert from "node:assert/strict";
import { DEFAULT_BLOCK_ROUNDS, ROUND_COUNTS, blockRoundsMax, blockRoundsOf, roundSteps, withRoundSteps } from "./block-rounds.ts";

test("block rounds: an absent key is the shipped default, an object follows the server's parsing", () => {
  assert.deepEqual(blockRoundsOf(undefined), DEFAULT_BLOCK_ROUNDS);
  assert.deepEqual(blockRoundsOf(DEFAULT_BLOCK_ROUNDS), DEFAULT_BLOCK_ROUNDS);
  const c = blockRoundsOf({ enabled: "yes", relations: ["nope", "symbol"], maxMult: 99, counts: { "2": { on: true, ratio: 9, step: true, maxLevel: 40, pause: -3 }, "3": { ratio: 1 } } });
  assert.equal(c.enabled, false);
  assert.deepEqual(c.relations, ["symbol"]);
  assert.equal(c.maxMult, 32);
  assert.deepEqual(c.counts["2"], { on: true, ratio: 2, step: true, maxLevel: 11, pause: 0 });
  assert.equal(Object.keys(c.counts).length, 12);
  assert.equal(blockRoundsOf({ enabled: true, grow: 1.5, maxMult: 32, counts: { "12": { on: true, ratio: 1, step: true, maxLevel: 6 } } }).counts["12"].on, true);
  assert.equal(c.counts["3"].on, false);
  assert.equal(c.counts["1"].ratio, 0);
});

test("block rounds: the largest multiple is bounded by the ceiling and is 1 when off", () => {
  assert.ok(Math.abs(blockRoundsMax(DEFAULT_BLOCK_ROUNDS) - 3.4) < 1e-9);
  assert.equal(blockRoundsMax({ ...DEFAULT_BLOCK_ROUNDS, maxMult: 2 }), 2);
  assert.equal(blockRoundsMax({ ...DEFAULT_BLOCK_ROUNDS, enabled: false }), 1);
});

test("block rounds: Auto per block count, newest 30 results, at least 15 (owner 2026-11-15), bounded like the server", () => {
  assert.equal(DEFAULT_BLOCK_ROUNDS.auto, true);
  assert.equal(DEFAULT_BLOCK_ROUNDS.autoN, 30);
  assert.equal(DEFAULT_BLOCK_ROUNDS.autoMin, 15);
  const c = blockRoundsOf({ enabled: true, auto: "yes", autoN: 900, autoMin: 500, autoPf: 9, autoRatio: 0 });
  assert.equal(c.auto, false);
  assert.equal(c.autoN, 200);
  assert.equal(c.autoMin, 200);
  assert.equal(c.autoPf, 3);
  assert.equal(c.autoRatio, 0.05);
  assert.equal(blockRoundsOf({ enabled: true, autoN: 10, autoMin: 15 }).autoMin, 10);
  // with Auto every count may raise: the ceiling bounds it
  assert.equal(blockRoundsMax({ ...DEFAULT_BLOCK_ROUNDS, maxMult: 3 }), 3);
});

test("block rounds: counts 1 - 12, steps are blocks in a row, the first at the base volume (owner 2027-01-01)", () => {
  assert.deepEqual([...ROUND_COUNTS], [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]);
  for (const steps of [2, 3, 12]) assert.equal(roundSteps({ on: true, ratio: 1, pause: 0, ...withRoundSteps(steps) }), steps);
  assert.deepEqual(withRoundSteps(3), { step: true, maxLevel: 2 });
  assert.equal(roundSteps({ on: true, ratio: 1, step: false, maxLevel: 4, pause: 0 }), 2);
  assert.deepEqual(withRoundSteps(99), { step: true, maxLevel: 11 });
});
