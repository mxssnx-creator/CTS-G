"""Accounting and market-data checks for the offline minute comparison."""

import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

from minute_lanes import Ledger, read_month, summary


class MinuteAccounting(unittest.TestCase):
    def setUp(self):
        self.book = SimpleNamespace(cost=0.0012, sets=[SimpleNamespace(side=1, step=1)] * 3)
        self.rows = [SimpleNamespace(symbol="A", set_i=i, entry=100, volume=1, raised=i) for i in range(3)]

    def test_simultaneous_orders_share_capacity_and_open_losses_are_marked(self):
        capped = Ledger(1)
        capped.advance(59, self.book, {"A": [100] * 4}, self.rows[:2], [])
        self.assertAlmostEqual(capped.active["A", 0][2], 1 / 3)
        self.assertAlmostEqual(capped.active["A", 1][2], 2 / 3)
        capped.advance(60, self.book, {"A": [90] * 4}, self.rows[2:], [])
        self.assertNotIn(("A", 2), capped.active)
        self.assertAlmostEqual(capped.draw, 0.1012)
        self.rows[0].net = 0.03
        capped.advance(119, self.book, {"A": [100] * 4}, [], self.rows[:1])
        out = capped.report(False)
        self.assertEqual(out["hours"], {"positive": 1, "negative": 1})
        self.assertEqual(out["endMarkedNet"], 0.0092)
        self.assertEqual(out["net"], 0.01)
        self.assertEqual(out["open"], 1)

    def test_raised_orders_and_flat_hours(self):
        full = Ledger()
        full.advance(59, self.book, {"A": [100] * 4}, self.rows[:2], [])
        self.rows[0].net, self.rows[1].net = 0.03, -0.02
        full.advance(119, self.book, {}, [], self.rows[:2])
        full.advance(179, self.book, {}, [], [])
        result = full.report(True)
        self.assertEqual(result["pf"], 0.75)
        self.assertEqual(result["hours"], {"negative": 1, "flat": 1})
        self.assertIsNone(summary([])["pf"])

    def test_missing_minute_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "A-1m-2025-11.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(path.stem + ".csv", "1761955260000,1,1,1,1,1\n")
            with self.assertRaisesRegex(ValueError, "missing candle"):
                read_month(path.parent, "2025-11", ["A"])


if __name__ == "__main__":
    unittest.main()
