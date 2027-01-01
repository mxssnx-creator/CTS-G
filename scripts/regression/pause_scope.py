"""Rest after a win and after a loss per indication x Set type x TP range (pauseScope, pauseLoss) and targets that add the cost (tpAddCost); owner 2026-12-24."""
import random

from common import T0, overlay
import set_engine as se


def book(**ov):
    b = se.SetBook()
    b.load(overlay(stratTrend=False, setMinStep=1, tpStepMin=1, setStepMax=18, directionMode="split", **ov))
    return b


def walk(n=2200, seed=3):
    rng, px, bars = random.Random(seed), 100.0, []
    for _ in range(n):
        o = px
        px *= 1 + rng.gauss(0, .0011)
        bars.append((o, max(o, px) * (1 + rng.random() * .0006), min(o, px) * (1 - rng.random() * .0006), px, 10.0))
    return bars


def run(b, bars, sets, loss_probe=None):
    n = len(bars)
    rng = random.Random(9)
    d = [rng.choice((1, -1)) if rng.random() < .2 else 0 for _ in range(n)]
    packs = b.packs
    dirs, confs = {p: d for p in packs}, {p: [1.0] * n for p in packs}
    cand = {p: [i for i in range(60, n) if d[i]] for p in packs}
    cfg = {"entry_conf": .5, "time_bars": 360, "scratch_bars": se.SCRATCH_NEVER, "scratch_min": .0016, "cooldown": b.cooldown_bars, "cost_pct": b.cost_pct,
           "honor_tp": True, "min_sl_distance_pct": b.min_sl_distance_pct}
    acc = se.BarIndex(bars)
    plan = b._pause_plan("X", bars, T0, 60, n, cfg, dirs, confs, cand, acc)
    side = b._cand_by_side(cand, dirs)
    out = {}
    for st in sets:
        lane = se.SetLane(st, "X")
        sel = b._lane_pause(lane, st.pack, plan, st.side)
        out[st.id] = lane.scan(60, n, bars, dirs[st.pack], confs[st.pack], True, cfg, side[(st.pack, st.side)], acc, select_pause=sel)
    return plan, out, side


def scopes():
    b = book(pauseMode="auto", pauseScope="range", pauseLoss="auto", pauseAutoMin=5)
    bars = walk()
    sets = [st for st in b.by_idx if st.pack == "general"][::40]
    plan, tapes, side = run(b, bars, sets)
    names = {k[0] for k in plan if se.pause_pack_of(k[0]) == "general"}
    want = {b.pause_scope_of(st) + t for st in b.by_idx if st.pack == "general" for t in ("", se.PAUSE_LOSS)}
    bad, longer = [], {False: 0, True: 0}
    for st in sets:
        cand = side[(st.pack, st.side)]
        rows = tapes[st.id]
        for a, z in zip(rows, rows[1:]):
            lost = a["pnl"] <= 0
            rest = max(b.cooldown_bars, int(b.pause_entry(plan, st, lost)[1](a["exit_i"])))
            longer[lost] += rest > b.cooldown_bars
            first = next(i for i in cand if i > a["exit_i"] + rest)
            if z["entry_i"] != first:
                bad.append((st.id, a["exit_i"], rest, z["entry_i"], first))
    chosen = {k: v for k, v in b.pause_now.items() if k[0].startswith("general|")}
    live = all(b.pause_minutes(st.pack, "X", st.side, loss, st) == chosen[(b.pause_scope_of(st) + (se.PAUSE_LOSS if loss else ""), "X", st.side)]
               for st in sets for loss in (False, True))
    ok = names == want and not bad and live and longer[True] > 0 and longer[False] > 0 and len(set(chosen.values())) > 1
    return ok, f"{len(names)} scopes, {sum(map(len, tapes.values()))} orders, wrong rests {bad[:2]}, longer rests after win/loss {longer[False]}/{longer[True]}, live = replay {live}"


def causal():
    bars = walk()
    cut = 1500
    flipped = bars[:cut] + [(o, h * 1.01, l_ * .99, c * (1.004 if i % 2 else .996), v) for i, (o, h, l_, c, v) in enumerate(bars[cut:])]
    b = book(pauseMode="auto", pauseScope="range", pauseLoss="auto", pauseAutoMin=5)
    sets = [st for st in b.by_idx if st.pack == "general"][::60]
    a, z = (run(b, x, sets)[1] for x in (bars, flipped))
    head = lambda t: [(r["entry_i"], r["exit_i"], r["pnl_pct"]) for r in t if r["exit_i"] < cut]      # noqa: E731
    same = all(head(a[k]) == head(z[k]) for k in a)
    off, fixed = book(pauseMode="off"), book(pauseMode="off", pauseLoss="fixed", pauseLossFixedMin=30)
    plan_off = run(off, bars, [])[0]
    osets = [st for st in fixed.by_idx if st.pack == "general"][::60]
    gaps = [q["entry_i"] - p["exit_i"] for t in run(fixed, bars, osets)[1].values() for p, q in zip(t, t[1:]) if p["pnl"] <= 0]
    ok = same and not plan_off and off.pause_minutes("general", "X", 1, True) == 0 and gaps and min(gaps) > 30
    return ok, f"orders before the changed bars identical {same}; plan without keys {plan_off}; shortest gap after a loss with 30 min fixed {min(gaps)}"


def step_one():
    """Every TP step earns its step after the cost (owner 2026-12-28; before, step 1 alone and the steps up to tpAddCost): target = PositionCost once + step x 0.1 %,
    whatever tpAddCost says, never the cost twice."""
    b, every, five = book(), book(tpAddCost=True), book(tpAddCost=5)
    got = {k: {round(x.lane_fracs(st)[1] * 100, 6) for st in x.by_idx if st.kind == "base" and st.step == k} for k in (1, 2, 5, 6, 18) for x in (b,)}
    got5 = {k: {round(five.lane_fracs(st)[1] * 100, 6) for st in five.by_idx if st.kind == "base" and st.step == k} for k in (1, 5, 6)}
    goty = {k: {round(every.lane_fracs(st)[1] * 100, 6) for st in every.by_idx if st.kind == "base" and st.step == k} for k in (1, 18)}
    bars = walk()
    st1 = [st for st in b.by_idx if st.kind == "base" and st.step == 1 and st.pack == "general"]
    rows = [r for t in run(b, bars, st1)[1].values() for r in t]
    wins = {round(r["pnl"] * 100, 6) for r in rows if r["reason"] == "tp"}
    lane = se.SetLane(st1[0], "X")
    lane.step(0, bars[0], 1, 1.0, True, {"entry_conf": .5, "time_bars": 360, "scratch_bars": se.SCRATCH_NEVER, "scratch_min": .0016, "cooldown": 2, "cost_pct": b.cost_pct,
                                         "honor_tp": True, "min_sl_distance_pct": b.min_sl_distance_pct})
    walked = round((lane.open["tp"] / bars[0][3] - 1) * 100, 6) if st1[0].side > 0 else .22
    stops = min(b.lane_fracs(st)[0] for st in st1) * 100
    ok = (got == {1: {.22}, 2: {.32}, 5: {.62}, 6: {.72}, 18: {1.92}} and got5 == {1: {.22}, 5: {.62}, 6: {.72}} and goty == {1: {.22}, 18: {1.92}} and wins == {.1}
          and walked == .22 and stops >= b.cost_pct)
    return ok, f"gross targets {got}, up to 5 {got5}, every step {goty}; step 1 targets net {wins} % on {len(rows)} orders, smallest stop {stops:.3f} %"


def ratio_ladder():
    """minPfRatio against CTS-K-N's table: the unit tests of scripts/test_stage_grid.py, so the suite and its mutants ask them too."""
    import unittest
    import test_stage_grid
    result = unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromTestCase(test_stage_grid.RatioFloorTests).run(result)
    return result.wasSuccessful() and result.testsRun >= 3, f"{result.testsRun} tests; {[str(t) + e[-200:] for t, e in result.failures + result.errors]}"


CHECKS = [("step-pf.ratio-floors-follow-the-cts-k-n-ladder-per-stage", ratio_ladder),
          ("pause.win-and-loss-rest-by-type-range-and-direction", scopes),
          ("pause.loss-rest-is-causal-and-off-without-its-key", causal),
          ("grid.step-one-earns-its-step-after-the-cost", step_one)]
