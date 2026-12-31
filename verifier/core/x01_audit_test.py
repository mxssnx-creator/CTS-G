"""Unique entry counts, path overlap and slot checks against settlement boundaries."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from x01_audit import audit, compare


class ReplayAudit(unittest.TestCase):
    def setUp(self):
        self.row = dict(
            t=10,
            symbol="A",
            set="lane|x:signal#1@5m|s3|S",
            step=3,
            group="Micro/General",
            weight=1.0,
            exit=15,
            net=0.01,
            paths=[[0, 7], [1, 1], [2, 1], [7, 2]],
        )

    def test_direction_and_calendar_boundaries(self):
        day = 86400000
        a = dict(self.row, exit=day)
        b = dict(self.row, t=day, set=self.row["set"][:-1]+"L", exit=day+1, net=-.02)
        report = audit([a, b])
        self.assertEqual(report["daysWithCloses"], 2)
        self.assertEqual((report["negativeDays"], report["negativeHours"]), (1, 1))
        self.assertEqual(report["groups"]["side/short"]["net"], .01)
        self.assertEqual(report["groups"]["side/long"]["net"], -.02)

    def test_overlap_does_not_inflate_results(self):
        second = dict(self.row, t=15, exit=20, net=-0.005)
        outcome = audit(
            [self.row, second, dict(second, symbol="B", exit=None, net=None)]
        )
        self.assertEqual(outcome["maxOpen"], 2)
        self.assertEqual(outcome["uniqueEntries"], 3)
        self.assertEqual(outcome["groups"]["all"]["pf"], 2.0)
        self.assertEqual(outcome["groups"]["all"]["n"], 2)
        self.assertEqual(
            outcome["windowVotes"], dict(direct=9, last=3, pause=3, next=3)
        )

    def test_hourly_assigns_boundary_to_previous_hour_and_counts_actual_closes(self):
        rows = [
            dict(self.row, exit=3600000),
            dict(self.row, t=3600000, exit=3600001, weight=2.0, net=-0.004),
            dict(self.row, t=3600001, exit=None, net=None),
        ]
        result = audit(rows)
        self.assertEqual(result["hoursWithCloses"], 2)
        self.assertEqual(result["positiveHours"], 1)
        self.assertEqual(result["byCloseHour"]["1970-01-01T00Z"]["net"], 0.01)
        self.assertEqual(result["byCloseHour"]["1970-01-01T01Z"]["net"], -0.008)

    def test_partial_improvement_cannot_hide_a_regression(self):
        before = audit([self.row, dict(self.row, t=15, exit=20, net=-0.005)])
        smaller = audit(
            [dict(self.row, net=0.004), dict(self.row, t=15, exit=20, net=-0.003)]
        )
        checks = compare(before, smaller)
        self.assertFalse(checks["passed"])
        self.assertIn("no measured PF improvement", checks["failures"])
        self.assertIn("nonpositive or lower net", checks["failures"])
        self.assertFalse(compare(before, audit([]))["passed"])
        stronger = audit(
            [dict(self.row, net=0.015), dict(self.row, t=15, exit=20, net=-0.004)]
        )
        self.assertTrue(compare(before, stronger)["passed"])
        with self.assertRaises(ValueError):
            audit([dict(self.row, net=float("nan"))])
        with self.assertRaises(ValueError):
            audit(
                [
                    dict(
                        self.row,
                        components=dict(relations=[["overall", 1, "loss"]] * 2),
                    )
                ]
            )

    def test_invalid_entries_fail(self):
        for row in (
            dict(self.row, paths=[]),
            dict(self.row, paths=[[532, 1]]),
            dict(self.row, paths=[[0, 1], [0, 2]]),
            dict(self.row, weight=3.0),
            dict(self.row, exit=10),
            dict(self.row, net=None),
        ):
            with self.assertRaises(ValueError):
                audit([row])
        for rows in (
            [self.row, self.row],
            [self.row, dict(self.row, t=11)],
            [dict(self.row, symbol=x) for x in "ABC"],
        ):
            with self.assertRaises(ValueError):
                audit(rows)


if __name__ == "__main__":
    unittest.main()
