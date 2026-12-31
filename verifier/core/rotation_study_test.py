"""Causal rotation signals and segregated Block period evidence."""

from pathlib import Path
import sys
import unittest
from dataclasses import replace
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server/pulse"), str(ROOT / "scripts")]
from rotation_patterns import rotation, NAMES
from block_matrix import BlockMatrix, step_period_key
from core_engine import CoreConfig
from core_lane import entry_order
from x01_step_study import variants
from x01_rotation_study import trials, micro_trials


class RotationStudy(unittest.TestCase):
    def test_prefix_and_zero_activity(self):
        rng = np.random.default_rng(42)
        c = 100 + rng.normal(size=200).cumsum()
        inputs = (np.arange(len(c)), c, c + 0.7, c - 0.7, c, np.ones(len(c)))
        full = rotation(*inputs, 10)
        for end in (9, 10, 11, 17, 100):
            partial = rotation(*(a[:end] for a in inputs), 10)
            for name in NAMES:
                np.testing.assert_array_equal(full[name][:end], partial[name])
        for a in rotation(*inputs[:-1], np.zeros(len(c)), 10).values():
            self.assertFalse(a.any())

    def test_period_risk_by_side_and_step(self):
        cfg = CoreConfig(
            block_overall=True,
            block_period_risk=True,
            block_step_periods=True,
            block_stress_bps=5,
        )
        sid = "x:rotation:stoch-reset:10#2@5m:fade|s5|L"
        other = sid.replace("|s5|", "|s6|")
        short = sid.replace("|L", "|S")

        def tape(label, direction, net):
            return [
                (1000 + i * 2000, label, "A", direction, net, i * 2000)
                for i in range(25)
            ]

        rows = tape(sid, 1, 0.0003) + tape(other, 1, 0.003) + tape(short, -1, 0.003)
        rows += [(100000, sid, "A", 1, 100.0, 99000)]
        stressed = BlockMatrix(cfg, [rows], 3)
        normal = BlockMatrix(replace(cfg, block_stress_bps=0), [rows], 3)
        self.assertAlmostEqual(
            stressed.period_scale(step_period_key(sid, 1), 50000), 0.55 * 0.75
        )
        self.assertEqual(normal.period_scale(step_period_key(sid, 1), 50000), 1)
        self.assertEqual(stressed.period_scale(step_period_key(other, 1), 50000), 1)
        self.assertEqual(stressed.period_scale(step_period_key(short, -1), 50000), 1)

    def test_grids_and_entry_priority(self):
        self.assertEqual(
            len([r for k in NAMES for n in (10, 20) for r in trials(k, n)]), 768
        )
        rows = list(micro_trials("s-failure", 16))
        self.assertEqual(len(rows), 30)
        caps = {cap for cap, _ in variants([rows[-1]])}
        self.assertTrue(set(range(10, 81, 5)).issubset(caps))
        short = dict(step=1, hold=30)
        long = dict(step=5, hold=100)
        opts = dict(enabled=True, preferShort=True)
        self.assertLess(
            entry_order(opts, 1, -1.1, 0, "A", short),
            entry_order(opts, 1, -2, 0, "B", long),
        )
        opts["preferPf"] = True
        self.assertGreater(
            entry_order(opts, 1, -1.1, 0, "A", short),
            entry_order(opts, 1, -2, 0, "B", long),
        )


if __name__ == "__main__":
    unittest.main()
