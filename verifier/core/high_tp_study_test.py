"""Causal oscillator signals and budget-neutral parallel allocations."""

from pathlib import Path
import sys
import unittest
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server/pulse"), str(ROOT / "scripts")]
from oscillator_patterns import oscillators, BASE_NAMES, EXTENDED_NAMES, NAMES
from x01_high_tp_study import trials, STEPS
from x01_replay import (
    paper_slot_scale,
    paper_step_available,
    paper_cohort_scale,
    paper_pool_available,
)
from types import SimpleNamespace
from x01_audit import audit


class HighTpStudy(unittest.TestCase):
    def test_prefix_and_volume(self):
        rng = np.random.default_rng(42)
        c = 100 + rng.normal(size=250).cumsum()
        inputs = (np.arange(len(c)), c, c + 0.7, c - 0.7, c, np.ones(len(c)))
        full = oscillators(*inputs, 10)
        for end in (9, 10, 11, 17, 100):
            partial = oscillators(*(a[:end] for a in inputs), 10)
            for name in NAMES:
                np.testing.assert_array_equal(full[name][:end], partial[name])
        for a in oscillators(*inputs[:-1], np.zeros(len(c)), 10).values():
            self.assertFalse(a.any())

    def test_cohort_window_isolated_and_settlement_ties(self):
        rows = [
            (10, "lane|a|s6|L", "A", 1, -0.01),
            (10, "lane|a|s6|L", "B", 1, 0.003),
            (10, "lane|a|s6|S", "A", -1, 0.02),
            (10, "lane|a|s7|L", "A", 1, 0.02),
        ]
        self.assertEqual(paper_cohort_scale(rows, 6, 1, 1), 0.35)
        self.assertEqual(paper_cohort_scale(rows, 6, -1, 1), 1)
        self.assertEqual(paper_cohort_scale(rows, 7, 1, 1), 1)
        self.assertEqual(paper_cohort_scale(rows, 6, 1, 3), 1)

    def test_grid(self):
        for names in (BASE_NAMES, EXTENDED_NAMES):
            rows = [r for f in names for n in (10, 20) for r in trials(f, n)]
            self.assertEqual(len(rows), 640)
            self.assertEqual({r["config"][4] for r in rows}, set(STEPS))

    def test_parallel_limit_and_budget(self):
        self.assertEqual(paper_slot_scale(2, 4), 0.5)
        active = [(0, SimpleNamespace(set=SimpleNamespace(step=6)), 1.0, 0.0)] * 2
        self.assertFalse(paper_step_available(active, 6, 2))
        self.assertTrue(paper_step_available(active, 7, 2))
        self.assertTrue(paper_step_available(active, 6, None))
        self.assertFalse(paper_pool_available(active, 7, (2, {6, 7})))
        self.assertTrue(paper_pool_available(active, 8, (2, {6, 7})))
        self.assertAlmostEqual(paper_slot_scale(2, 6) * 6, 2)
        with self.assertRaises(ValueError):
            paper_slot_scale(2, 1)
        with self.assertRaises(ValueError):
            paper_slot_scale(2, 7)
        row = dict(
            t=10,
            exit=20,
            net=0.001,
            weight=1.0,
            set="lane|test|s6|L",
            step=6,
            group="Short/General",
            symbol="A",
            paths=[(0, 1)],
        )
        rows = [dict(row, symbol=s) for s in "ABCD"]
        self.assertEqual(audit(rows, max_open_limit=4)["maxOpen"], 4)
        with self.assertRaises(ValueError):
            audit(rows)
        with self.assertRaises(ValueError):
            audit([dict(row, weight=1.01)], max_open_limit=4)
        with self.assertRaises(ValueError):
            audit([row, row], max_open_limit=4)


if __name__ == "__main__":
    unittest.main()
