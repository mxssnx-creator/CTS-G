import { test } from "node:test";
import assert from "node:assert/strict";
import { AUTO_LOSS_RELATE, DEFAULT_RELATE_CONFIG, RELATE_SOURCES, relateConfigs } from "./relate-config.ts";

test("relate: absent key is the disabled default policy", () => {
  const [c] = relateConfigs(undefined);
  assert.deepEqual(c, DEFAULT_RELATE_CONFIG);
  assert.equal(c.enabled, false);
  assert.equal(c.maxLossRun, 0);
});

test("relate: sources include the config-wide and TP-step relations, in the server's order", () => {
  assert.ok(RELATE_SOURCES.includes("configAll"));
  assert.ok(RELATE_SOURCES.includes("step"));
  const [c] = relateConfigs([{ id: "x", sources: ["step", "configAll", "config"] }]);
  assert.deepEqual(c.sources, ["config", "configAll", "step"]);
});

test("relate: bounds equal the server's (minimum closes 5, last-N 10, stop ceiling 1.25, loss run 0..12)", () => {
  const ok = (patch: object) => relateConfigs([{ id: "p", ...patch }]);
  assert.doesNotThrow(() => ok({ minTrades: 5, lastN: 10, maxSlRatio: 1.25, maxLossRun: 12 }));
  for (const bad of [{ minTrades: 4 }, { lastN: 9, minTrades: 5 }, { maxSlRatio: 1.2501 }, { maxLossRun: 13 }, { maxLossRun: 1.5 }, { ratio: 0.3 }, { minTrades: 61, lastN: 60 }, { sources: ["nope"] }])
    assert.throws(() => ok(bad), /./, JSON.stringify(bad));
});

test("Relate trigger: every subsequent order or only after a win, refused otherwise", () => {
  assert.equal(relateConfigs(undefined)[0].trigger, "win");
  assert.equal(relateConfigs([{ id: "e", trigger: "every" }])[0].trigger, "every");
  assert.throws(() => relateConfigs([{ id: "x", trigger: "sometimes" }]));
});

test("Relate ranges and guard are optional, ordered and validated", () => {
  const [c] = relateConfigs([{ id: "m", ranges: ["minimal", "micro"], guard: true }]);
  assert.deepEqual(c.ranges, ["micro", "minimal"]);
  assert.equal(c.guard, true);
  assert.equal(relateConfigs([{ id: "n" }])[0].ranges, undefined);
  assert.throws(() => relateConfigs([{ id: "b", ranges: ["tiny"] }]));
  assert.throws(() => relateConfigs([{ id: "b", ranges: [] }]));
  assert.throws(() => relateConfigs([{ id: "g", guard: "yes" }]));
});

test("Relate gate is optional, ordered, empty means none, and gatePf is bounded", () => {
  const [c] = relateConfigs([{ id: "g", gate: ["indication", "configAll"], gatePf: 1.2 }]);
  assert.deepEqual(c.gate, ["configAll", "indication"]);
  assert.equal(c.gatePf, 1.2);
  assert.equal(relateConfigs([{ id: "e", gate: [] }])[0].gate, undefined);
  assert.throws(() => relateConfigs([{ id: "b", gate: ["nope"] }]));
  assert.throws(() => relateConfigs([{ id: "b", gatePf: 1 }]));
});

test("Relate Active skips 1..12 levels below steps and takes the loss trigger", () => {
  const [c] = relateConfigs([{ id: "a", trigger: "loss", active: 3, steps: 6 }]);
  assert.equal(c.active, 3);
  assert.equal(c.trigger, "loss");
  assert.equal(relateConfigs([{ id: "z", active: 0 }])[0].active, undefined);
  assert.throws(() => relateConfigs([{ id: "b", active: 6, steps: 6 }]));
  assert.throws(() => relateConfigs([{ id: "b", active: 2.5 }]));
});

test("Auto loss only accepts exact Sets with long windows and fewer than six losses", () => {
  const clean = (patch: object) => relateConfigs([{ ...AUTO_LOSS_RELATE, ...patch }]);
  assert.equal(clean({ active: 2 })[0].active, 2);
  for (const patch of [{ minTrades: 199 }, { sources: ["overall"] }, { active: 5 }, { guard: true },
    { maxLossRun: 6 }, { maxLossRun: 0 }, { trigger: "win" }, { autoLoss: "yes" }]) assert.throws(() => clean(patch));
});
