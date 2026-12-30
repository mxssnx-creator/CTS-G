"""Unique entry counts, path overlap and slot checks against settlement boundaries."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from x01_audit import audit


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

    def test_overlap_does_not_inflate_results(self):
        second = dict(self.row, t=15, exit=20, net=-0.005)
        outcome = audit([self.row, second, dict(second, symbol="B", exit=None, net=None)])
        self.assertEqual(outcome["maxOpen"], 2)
        self.assertEqual(outcome["uniqueEntries"], 3)
        self.assertEqual(outcome["groups"]["all"]["pf"], 2.0)
        self.assertEqual(outcome["groups"]["all"]["n"], 2)
        self.assertEqual(outcome["windowVotes"], dict(direct=9, last=3, pause=3, next=3))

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
