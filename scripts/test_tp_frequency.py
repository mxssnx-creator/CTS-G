"""Parity of the per-step, hold and lane evaluation, including low TP floors."""

import random
import subprocess
import tempfile
import unittest
from pathlib import Path
from tp_frequency import CFG, Grid, NAMES, PATHS, ROOT, bounds, replay, signals
from postbase_study import settle
from tp_2_4_study import events as coordinated_events


class FrequencyTests(unittest.TestCase):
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

    def test_distance_and_hold(self):
        self.assertEqual(bounds(1, 0.5), bounds(1, 1))
        self.assertAlmostEqual(bounds(15, 1.8)[1], 0.0162 * 1.8)
        bars = [(100, 100, 100, 100)] * 240
        for hold in [12, 45, 120, 240]:
            self.assertEqual(settle(bars, 0, 1, 0.01, 0.01, hold)[0], hold - 1)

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
