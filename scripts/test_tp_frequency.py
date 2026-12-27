"""Parity of the per-step, hold and lane evaluation, including low TP floors."""

import random
import subprocess
import tempfile
import unittest
from pathlib import Path
from tp_frequency import CFG, Grid, NAMES, PATHS, ROOT, bounds, replay, signals
from postbase_study import settle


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
                    results = dict(grid.evaluate(side, step, ratio, hold))
                    self.assertEqual(len(results), len(PATHS))
                    for path, result in results.items():
                        key = [NAMES[0], side, step, ratio, hold, path]
                        self.assertEqual(replay(bars, events, key)[0], result)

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


if __name__ == "__main__":
    unittest.main()
