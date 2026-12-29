"""Parity of the per-step, hold and lane evaluation, including low TP floors."""

import random
import subprocess
import tempfile
import unittest
from pathlib import Path
from tp_frequency import CFG, Grid, NAMES, PATHS, ROOT, bounds, replay, signals, stats
from postbase_study import settle
from tp_2_4_study import events as coordinated_events
from cts_lanes import advance, passes
from stable03_micro_study import candle_offsets
from micro_shortest_study import BASE_MIN_PF, _compile_stage_screen, _native_stage_grid, _passes as micro_passes, _stage_floors


class FrequencyTests(unittest.TestCase):
    def test_micro_base_uses_its_pf_gate_and_later_stages_require_positive_net(self):
        for step, base_min in BASE_MIN_PF.items():
            floors = _stage_floors(step, 1.0)
            stages = [
                [60, base_min + 0.01, -0.2, 20],
                [60, floors[1] + 0.02, 0.2, 40],
                [30, floors[2] + 0.02, 0.1, 20],
                [20, floors[3] + 0.02, 0.1, 12],
            ]
            self.assertTrue(micro_passes(stages, step, False, floors), step)
            below_base = [row[:] for row in stages]
            below_base[0][1] = base_min - 0.01
            self.assertFalse(micro_passes(below_base, step, False, floors), step)
            losing_main = [row[:] for row in stages]
            losing_main[1][2] = -0.01
            self.assertFalse(micro_passes(losing_main, step, False, floors), step)

    def test_micro_stage_increase_is_independent_and_matches_default_formula(self):
        self.assertEqual(_stage_floors(2, 3.0), [1.06, 1.066, 1.0726, 1.0799])
        self.assertEqual(_stage_floors(2, 3.0, 0.0), [1.06, 1.06, 1.06, 1.06])
        self.assertEqual(_stage_floors(2, 3.0, 0.6), [1.06, 1.0636, 1.0674, 1.0714])

    def test_parallel_end_reports_parent_counts_and_weighted_lane_results(self):
        from cts_30symbol_10day import parallel_end_metrics, portfolio_metrics

        configs = [["sample", 1, 4, 1.0, "Rapid-5"]]
        bars = {"AAA": [(100., 100., 100., 100.)] * 1440}
        win = [1, 2, 0, .004, "TP"]
        loss = [60, 61, 0, -.002, "SL"]
        baseline = portfolio_metrics(configs, [[win, loss]], bars, ["AAA"], days=1)
        parallel, ledger = parallel_end_metrics(
            configs, {"off": [[win, loss]], "a": [[win, loss]], "b": [[win]]},
            bars, ["AAA"], days=1,
        )
        self.assertEqual((baseline["orders"], baseline["laneOrders"], baseline["pf"]), (2, 2, 2.0))
        self.assertEqual((parallel["orders"], parallel["laneOrders"], parallel["pf"]), (2, 3, 4.0))
        self.assertEqual((parallel["hours"], parallel["netPct"]), (24, .6))
        self.assertEqual([row[-1] for row in ledger["selected"]], [2, 1])

    def test_native_factor_grid_matches_python_stage_paths(self):
        rng = random.Random(9204)
        screen = _compile_stage_screen()
        factors = (1.0, 1.8, 3.0, 6.2, 10.0)
        stage_increase = 0.6
        for seed in range(12):
            rng.seed(seed)
            tape, close = [], 0
            for i in range(250):
                close += rng.randint(1, 5)
                entry = max(0, close - rng.randint(0, 3))
                net = rng.choice((-1, 1)) * rng.uniform(0.00001, 0.02)
                tape.append([entry, close, i % 7, net, "TP" if net > 0 else "SL"])
            tape.sort(key=lambda row: (row[1], row[2]))
            step = 1 + seed % 4
            got = _native_stage_grid(screen, tape, step, factors, stage_increase)
            for factor in factors:
                floors = _stage_floors(step, factor, stage_increase)
                for path, specs in PATHS.items():
                    current = list(tape)
                    expected = [stats([row[3] for row in current])]
                    for k, spec in enumerate(specs):
                        current = advance(current, spec, floors[k + 1], True)
                        expected.append(stats([row[3] for row in current]))
                    self.assertEqual(got[factor][path], expected, (seed, step, factor, path))

    def test_native_all_steps(self):
        rng = random.Random(44)
        bars = []
        for _ in range(3):
            series = []
            for j in range(1440):
                p = 100 + rng.uniform(-0.45, 0.45)
                series.append((p, p + rng.random() * 0.55, p - rng.random() * 0.55, p, 1, 1))
            bars.append(series)
        events = [(i, s) for i in range(0, 1440, 9) for s in range(3)]
        with tempfile.TemporaryDirectory() as work:
            lib = Path(work) / "test.so"
            subprocess.run(
                [
                    "g++",
                    "-std=c++17",
                    "-O3",
                    "-shared",
                    "-fPIC",
                    "-ffp-contract=off",
                    ROOT / "scripts/cts_screen.cpp",
                    "-o",
                    lib,
                ],
                check=True,
            )
            grid = Grid(bars, 1, lib)
            grid.entries(events)
            for step in CFG["steps"]:
                ratio = CFG["ratios"][step % 5]
                for hold in CFG["holds"]:
                    side = (-1) ** step
                    costs = ((0.0012, 0), (0.0004, 0), (0.0, 0), (0.0005, 0.0005)) if step <= 3 else ((0.0012, 0),)
                    for cost, exit_fee in costs:
                        results = dict(grid.evaluate(side, step, ratio, hold, cost=cost, exit_fee=exit_fee))
                        self.assertEqual(len(results), len(PATHS))
                        for path, result in results.items():
                            key = [NAMES[0], side, step, ratio, hold, path]
                            self.assertEqual(replay(bars, events, key, cost=cost, exit_fee=exit_fee)[0], result)
                    if step <= 3:
                        low_floor = 1.01 + (step - 1) * 0.01
                        result = dict(grid.evaluate(side, step, ratio, hold, minimum_pf=low_floor, stage_margin=0.02))
                        for path, stages in result.items():
                            key = [NAMES[0], side, step, ratio, hold, path]
                            expected, _ = replay(bars, events, key, minimum_pf=low_floor, stage_margin=0.02)
                            self.assertEqual(stages, expected)

    def test_commission_uses_fill_notional_for_both_sides(self):
        for side in (-1, 1):
            tp, sl = bounds(2, 1.0, side=side, cost=0.0005, exit_fee=0.0005)
            bar = (100, 101 if side > 0 else 100, 99 if side < 0 else 100, 100)
            _, net, reason = settle([bar], 0, side, tp, sl, cost=0.0005, exit_fee=0.0005)
            self.assertEqual(reason, "TP")
            self.assertAlmostEqual(net, 0.002)
            bars = [(100, 100.1, 99.9, 100), (100 - side, 101, 99, 100 - side)]
            _, loss, tag = settle(bars, 0, side, tp, sl, cost=0.0005, exit_fee=0.0005)
            self.assertEqual(tag, "SL")
            self.assertAlmostEqual(loss, -0.01 - 0.0005 - 0.0005 * (1 - side * 0.01))

    def test_passive_target_and_taker_stop_fee_tiers_match_native_replay(self):
        rng = random.Random(812)
        bars = []
        for _ in range(3):
            series = []
            price = 100.0
            for _ in range(1440):
                opening = price
                close = opening * (1 + rng.uniform(-0.0025, 0.0025))
                high = max(opening, close) * (1 + rng.random() * 0.002)
                low = min(opening, close) * (1 - rng.random() * 0.002)
                series.append((opening, high, low, close, 1, 1))
                price = close
            bars.append(series)
        events = [(i, s) for i in range(0, 1440, 11) for s in range(3)]
        fee_tiers = dict(cost=0.0005, tp_exit_fee=0.0002, stop_exit_fee=0.0004, time_exit_fee=0.0008)
        with tempfile.TemporaryDirectory() as work:
            lib = Path(work) / "test.so"
            subprocess.run(
                [
                    "g++",
                    "-std=c++17",
                    "-O3",
                    "-shared",
                    "-fPIC",
                    "-ffp-contract=off",
                    ROOT / "scripts/cts_screen.cpp",
                    "-o",
                    lib,
                ],
                check=True,
            )
            grid = Grid(bars, 1, lib)
            grid.entries(events)
            for side in (-1, 1):
                for step in (1, 2, 4):
                    key = [NAMES[0], side, step, 1.0, 45, "Pulse"]
                    native = dict(grid.evaluate(side, step, 1.0, 45, **fee_tiers))
                    python, _ = replay(bars, events, key, **fee_tiers)
                    self.assertEqual(native["Pulse"], python)

    def test_passive_target_fee_solves_net_tp_distance(self):
        for side in (-1, 1):
            tp, _ = bounds(2, 1.0, side=side, cost=0.0005, tp_exit_fee=0.0002, stop_exit_fee=0.0005)
            row = (100, 100 + 101 * tp, 100 - 101 * tp, 100)
            _, net, reason = settle(
                [row], 0, side, tp, 1.0, hold=1, cost=0.0005, tp_exit_fee=0.0002, stop_exit_fee=0.0005
            )
            self.assertEqual(reason, "TP")
            self.assertAlmostEqual(net, 0.002, places=12)

    def test_distance_and_hold(self):
        self.assertEqual(bounds(1, 0.5), bounds(1, 1))
        self.assertAlmostEqual(bounds(15, 1.8)[1], 0.0162 * 1.8)
        bars = [(100, 100, 100, 100)] * 240
        for hold in [12, 45, 120, 240]:
            self.assertEqual(settle(bars, 0, 1, 0.01, 0.01, hold)[0], hold - 1)

    def test_micro_gate_floor_and_stage_margin_are_independent(self):
        stages = [[100, 1.2, 1.0, 55], [100, 1.03, 1.0, 51], [50, 1.05, 0.5, 28], [20, 1.07, 0.2, 11]]
        self.assertTrue(passes(stages, 1, minimum_pf=1.01, stage_margin=0.02))
        self.assertFalse(passes(stages, 1, minimum_pf=1.01, stage_margin=0.05))

    def test_stable03_micro_signal_times_remain_candle_offsets(self):
        epoch_minute = 30_000_000
        source = {(0, 1): [(9, 2), (1449, 0)]}
        got = candle_offsets(source)
        self.assertEqual(got, source)
        self.assertLess(got[(0, 1)][0][0], 10)
        self.assertNotEqual(got[(0, 1)][0][0], 9 - epoch_minute)

    def test_future_candles_cannot_change_entries(self):
        rng = random.Random(1)
        bars = [
            [
                (100, 101, 99, 100 + rng.uniform(-1, 1), v, v * rng.random())
                for v in rng.choices([1, 1, 1, 8], k=300)
            ]
            for _ in range(15)
        ]
        partial = signals([r[:210] for r in bars])
        full = signals(bars)
        self.assertTrue(partial)
        for k in full.keys() | partial.keys():
            self.assertEqual(partial[k], [r for r in full[k] if r[0] < 210])

    def test_tp_2_4_entries_are_causal_and_deduplicated(self):
        rng = random.Random(3)
        data = []
        for _ in range(25):
            rows = []
            for t in range(180):
                o = 100 + rng.uniform(-0.2, 0.2)
                c = 100 + rng.uniform(-0.2, 0.2)
                v = rng.choice([1, 1, 1, 5])
                rows.append((o, max(o, c) + 0.05, min(o, c) - 0.05, c, v, v * rng.random()))
            data.append(rows)
        full = coordinated_events(data)
        partial = coordinated_events([rows[:120] for rows in data])
        self.assertTrue(partial)
        for key, entries in full.items():
            self.assertEqual(len(entries), len(set(entries)))
            self.assertEqual(partial.get(key, []), [entry for entry in entries if entry[0] < 120])


if __name__ == "__main__":
    unittest.main()
