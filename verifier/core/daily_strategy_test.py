"""Causal daily risk and strategy evidence regressions."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from dataclasses import replace
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server/pulse"), str(ROOT / "scripts")]
from x01_replay import daily_weight
from core_engine import CoreConfig
from block_matrix import BlockMatrix, step_period_key
from relate_matrix import RelateMatrix
import real_dca
from x01_daily_profile import fit
from x01_fill_replay import label_for
from screen_book import selected


class DailyStrategy(unittest.TestCase):
    def test_daily_budget_and_profit_lock(self):
        self.assertAlmostEqual(daily_weight(1, 0.009, 0.001, 0, 0, 0.005, 0.01, 0), 0.5)
        self.assertEqual(daily_weight(1, 0.009, 0.001, -0.012, 0, 0, 0.01, 0), 0)
        self.assertAlmostEqual(
            daily_weight(1, 0.009, 0.001, 0.012, 0.02, 0.002, 0.01, 0.5), 0
        )
        self.assertEqual(daily_weight(1, 0.009, 0.001, -1, 0, 0, 0, 0), 1)
        self.assertAlmostEqual(
            daily_weight(1, 0.009, 0.001, 0.005, 0.006, 0, 0.02, 0.5, 0.005), 0.2
        )

    def test_dca_no_add_reserve_is_counted(self):
        # Three profitable additions alone look better, but twelve idle reserves
        # on otherwise profitable trades make the complete policy worse.
        rows = [dict(t=i, symbol="A", exit=i + 1, net=0.003) for i in range(16)]
        with patch.object(real_dca, "addon", side_effect=[0.004] * 3 + [None] * 13):
            real_dca.assess(rows, 0.001, {"A": None})
        self.assertNotIn("dcaPlanned", rows[-1])

    def test_multi_trigger_only_past_complete_plans(self):
        rows = [dict(t=i, symbol="A", exit=i + 1, net=0.001) for i in range(20)]

        def leg(row, bars, cost, frame, ratio=0.4):
            return 0.004 if ratio == 0.2 else (0.002 if row["t"] > 16 else None)

        with patch.object(real_dca, "addon", side_effect=leg):
            real_dca.assess(rows, 0.001, {"A": None}, ratios=(0.2, 0.4))
        self.assertNotIn("dcaPlanned", rows[14])
        self.assertEqual(rows[15]["dcaTrigger"], 0.2)
        self.assertAlmostEqual(rows[15]["dcaNet"], 0.002)

    def test_profile_weights_never_use_future_or_increase(self):
        row = dict(
            config=["rotation", "stoch-reset:10", 10, -1, 6, 2, -1, "extend"], weight=1
        )
        sid = label_for(selected(0.001, {}, [row])[0])
        base = dict(
            symbol="A",
            set=sid,
            step=6,
            group="Short/Reverse",
            weight=0.5,
            paths=[(0, 1)],
        )
        old = [dict(base, t=1, exit=2, net=-0.01), dict(base, t=4, exit=5, net=-0.01)]
        newer = [
            dict(base, t=10, exit=11, net=-0.01),
            dict(base, t=20, exit=21, net=1.0),
        ]
        updated, evidence = fit([row], [old, newer], 11, minimum=3)
        self.assertEqual(updated[0]["weight"], 0.5)
        self.assertEqual(evidence[sid]["samples"], 3)
        with self.assertRaises(ValueError):
            fit([row], [old, old], 11, minimum=3)

    def test_stressed_block_and_fractional_key(self):
        cfg = CoreConfig(
            block_overall=True,
            block_auto=True,
            block_enabled=True,
            block_counts=(1,),
            block_window=3,
            block_samples=10,
            block_min_level=1,
            block_performing=1.05,
            block_ratio=0.25,
        )
        sid = "x:test|s3.5|L"
        tape = [(2 * i + 1, sid, "A", 1, 0.0003, 2 * i) for i in range(100)]
        normal = BlockMatrix(cfg, [tape], 3)
        stress = BlockMatrix(replace(cfg, strategy_edge_stress_bps=5), [tape], 3)
        k = ("config", sid)
        self.assertTrue(any(r[-1] > 0 for r in normal.evaluate(k, 200)))
        self.assertFalse(any(r[-1] > 0 for r in stress.evaluate(k, 200)))
        self.assertEqual(step_period_key(sid, 1), ("step-side", "s3.5:1"))


if __name__ == "__main__":
    unittest.main()
