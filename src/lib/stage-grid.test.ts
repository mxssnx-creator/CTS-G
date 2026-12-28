import assert from "node:assert/strict";
import test from "node:test";
import { postStageEvidence, stageGridOf } from "./stage-grid.ts";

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
