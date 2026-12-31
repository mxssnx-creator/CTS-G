"""Cross-check the post-Real engine against an independent scalar event clock."""

from collections import defaultdict
from pathlib import Path
import sys
import unittest
import numpy as np
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pulse"))
import core_engine
import real_core as rc
import real_dca
import signed_lanes as sl
import strategy_core as sc
from signed_lanes_test import reference


class Real(unittest.TestCase):
    def test_extended_end_windows_match_independent_runs(self):
        rows = [(i, "A", i+1, -.009 if i % 9 == 0 else .004) for i in range(160)]
        approved = np.array([int(i % 11 != 0) for i in range(len(rows))])
        windows = (5, 30, 60)
        def run(n):
            bits = sl.evaluate(rows, n)
            ordinary = bits.copy()
            rc.finish(rows, bits, approved, n, 1., 18)
            return np.stack((ordinary, bits))
        individual = [run(n) for n in windows]
        self.assertTrue((individual[-1] & sl.END).any())
        np.testing.assert_array_equal(run(windows), np.bitwise_or.reduce(individual))
        for invalid in [[], [0], [1, 61], [True], [3.5]]:
            with self.assertRaises(ValueError):
                sl.end_mask(invalid)

    def test_reject_invalid_live_settings(self):
        books = [{"steps": [3]}]
        self.assertEqual(rc.samples({}, 3), 25)
        self.assertEqual(rc.samples({"steps": {"3": {"coreN": 12}}}, 3), 12)
        for settings in ({"coreN": 3}, {"coreN": 61}, {"coreN": 4.5},
                         {"paperDca": True}, {"nondecreasingPF": "false"},
                         {"confirmEndN": 9}, {"steps": {"3": {"coreN": 0}}}):
            with self.assertRaises(ValueError):
                rc.validate(settings, books)

    def test_all_masks_and_rejected_parents(self):
        rng = np.random.default_rng(26)
        rows = [
            (
                t * 3600000,
                str(s),
                (t + 2 - s % 2) * 3600000,
                float(rng.choice([0.013, 0.009, -0.008, 0.0])),
            )
            for t in range(0, 100, 2)
            for s in range(3)
        ]
        allow = np.asarray([int(i % 4 != 0) for i in range(len(rows))], np.uint8)
        bits = sl.evaluate(rows, 5, 1.1, 18)
        rc.finish(rows, bits, allow, 5, 1.1, 18)
        expected = reference(rows, 5, 1.1, 18, allow)
        np.testing.assert_array_equal(bits, expected)
        self.assertFalse((bits[~allow.astype(bool)] & (112 | sl.END)).any())
        self.assertTrue((bits & sl.END).any())
        raw = sl.evaluate(rows)
        second = raw.copy()
        rc.finish(rows, second, np.ones(len(rows)), 5, 1.0, 18)
        np.testing.assert_array_equal(raw, second)

    def test_nondecreasing_checks_the_matching_parent(self):
        rng = np.random.default_rng(763)
        rows = [
            (t, str(s), t + 1, float(rng.choice([0.006, 0.008, -0.007])))
            for t in range(72)
            for s in range(2)
        ]
        allowed = np.array([i % 6 != 0 for i in range(len(rows))])
        strict = sl.evaluate(rows, 5, 1.05, 18, rising=True)
        rc.finish(rows, strict, allowed, 5, 1.05, 18, True)
        np.testing.assert_array_equal(
            strict, reference(rows, 5, 1.05, 18, allowed, True)
        )
        self.assertTrue(np.any(strict & sl.END))
        self.assertFalse(np.array_equal(strict, sl.evaluate(rows, 5, 1.05, 18)))

    def test_confirmation_observes_settled_eligible_positions_only(self):
        rows = [(i, "A", i + 1, 0.002) for i in range(10)]
        rows[0] = (0, "A", 1, -0.9)
        eligible = np.ones(10, dtype=bool)
        eligible[0] = False
        out = rc.confirmed(rows, eligible, 5, 1.0)
        self.assertEqual(list(np.flatnonzero(out)), [6, 7, 8, 9])
        self.assertFalse(
            rc.confirmed(
                [(i, "A", i + 1, 0.0004) for i in range(10)], eligible, 5, 1.0
            ).any()
        )
        with self.assertRaises(ValueError):
            rc.confirmed(rows, eligible, 1, 1.0)

    def test_core_history_counts_sets_not_votes(self):
        rows = [(i, "A", i + 1, 0.01) for i in range(40)]
        bits = sl.evaluate(rows)
        real = (bits & 112).any(axis=1)
        approved, scores = rc.qualify(rows, real, 4, 4, 1.0, None, {})
        self.assertEqual(list(np.flatnonzero(real))[:1], [8])
        self.assertEqual(list(np.flatnonzero(approved))[:1], [12])
        self.assertEqual(scores[12][2], 4)
        rc.finish(rows, bits, approved, 5, 1.0, 18.0)
        self.assertEqual(np.flatnonzero(bits[:, 0] & 128)[0], 17)
        self.assertFalse(bits[11, 0] & 16)
        self.assertTrue(bits[11, 0] & 2)

    def test_real_clock_and_ties(self):
        rows = [
            (0, "A", 4, -1.0),
            (1, "B", 4, 0.3),
            (2, "C", 6, 0.3),
            (3, "D", 7, 0.3),
            (4, "E", 8, 0.3),
            (5, "F", 6, -100.0),
            (8, "G", 10, -60.0),
            (9, "H", None, None),
        ]
        real = [True] * 5 + [False, True, True]
        allowed, scores = rc.qualify(rows, real, 5, 4, 1.0, None, {})
        self.assertEqual(list(np.flatnonzero(allowed)), [6, 7])
        self.assertAlmostEqual(scores[6][0], 1.2)
        self.assertEqual(scores[6][2], 5)
        self.assertEqual(scores[6][1], [])
        rows[6] = (8, "G", 10, 10000.0)
        self.assertEqual(rc.qualify(rows, real, 5, 4, 1.0, None, {})[1], scores)
        self.assertFalse(rc.qualify(rows, real, 5, 4, 1.21, None, {})[0].any())

    def test_real_decision_before_future_exit(self):
        book = {"steps": (4,), "per_coin": True}
        cfg = core_engine.CoreConfig()
        settings = {"enabled": True, "steps": {"4": {"coreN": 4}}}

        def go(seq):
            return rc.route(
                seq, [], book, settings, cfg, {"A": None}, 0, 1.0, defaultdict(list)
            )

        rows = [
            dict(t=i, symbol="A", side=1, set="a", exit=i + 1, net=0.01)
            for i in range(40)
        ]
        historical, tape = go([dict(r) for r in rows])
        rolling, _ = go(
            [dict(r) for r in rows[:21]] + [dict(rows[21], exit=None, net=None)]
        )
        self.assertEqual(len(tape), 32)
        self.assertEqual(rolling[-1]["t"], 21)
        for k in ("pf", "nets", "paths", "stageCounts", "realSamples"):
            self.assertEqual(rolling[-1][k], historical[4][k])
        with self.assertRaises(ValueError):
            go([*rows, dict(rows[-1], set="b")])
        for n in (False, 3, 61, 4.2):
            with self.assertRaises(ValueError):
                rc.samples({"coreN": n}, 6)

    def test_symbol_controls_receive_only_confirmed_real(self):
        rows = [(i, "A", i + 1, 0.001 if i % 2 else -0.5) for i in range(20)]
        with (
            patch.object(rc.core_engine, "axis_block", return_value="") as axis,
            patch.object(rc, "supported", return_value=True) as block,
        ):
            rc.qualify(
                rows,
                [i % 2 for i in range(20)],
                4,
                4,
                1.0,
                None,
                dict(axis=True, block=True),
            )
        self.assertEqual(axis.call_args.args[1], [0.001] * 9)
        self.assertEqual(block.call_args.args[2], [0.001] * 9)


class DCA(unittest.TestCase):
    def test_adverse_bar_before_add_and_gap_stop(self):
        p = np.array([100.0, 99.5, 100.0])
        b = sc.Bars(np.arange(3) * 60000, p, p, p, np.array([99.5, 100.0, 100.0]), p)
        row = dict(
            t=0, exit=180000, side=1, step=4, ratio=2.0, trail="off", hold=60, net=0.004
        )
        self.assertAlmostEqual(real_dca.addon(row, b, 0.001), 100.5 / 99.5 - 1 - 0.001)
        b.o[1] = 98.0
        self.assertIsNone(real_dca.addon(row, b, 0.001))
        self.assertIsNone(real_dca.addon(dict(row, exit=None), b, 0.001))

    def test_plan_cannot_spend_more_than_reserved(self):
        rows = [dict(t=i, symbol="S", exit=i + 1, net=0.001) for i in range(19)]
        with patch.object(
            real_dca, "addon", side_effect=[0.003] * 16 + [None, 0.003, -0.04]
        ):
            real_dca.assess(rows, 0.001, {"S": None})
        self.assertNotIn("dcaPlanned", rows[14])
        self.assertAlmostEqual(rows[15]["dcaNet"], 0.005 / 3)
        self.assertAlmostEqual(rows[16]["dcaNet"], 0.002 / 3)
        self.assertTrue(rows[18]["dcaAdded"])


if __name__ == "__main__":
    unittest.main()
