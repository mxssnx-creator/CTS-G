"""trade_sim signal confirmation and pack filter."""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trade_sim as ts


class ConfirmFilterTest(unittest.TestCase):
    def test_window_direction_and_confidence(self):
        shadow = {"A": (0, {"p": [0, 1, 0, 0, 0, -1, 1]}, {"p": [0, .9, 0, 0, 0, .9, .1]}, {})}
        flags = ts.confirm_bars(shadow, ["A"], ["p"], .58, 3)
        self.assertEqual(list(flags["A", 1]), [0, 1, 1, 1, 0, 0, 0])      # low confidence at bar 6 does not confirm
        self.assertEqual(list(flags["A", -1]), [0, 0, 0, 0, 0, 1, 1])
        keep = ts.entry_filter({"A": list(range(0, 420, 60))}, flags, ())
        st = types.SimpleNamespace(pack="extra.x")
        self.assertTrue(keep(st, "A", 1, 60 + 60, 0))                     # entry at the close of bar 1
        self.assertFalse(keep(st, "A", -1, 60 + 60, 0))
        self.assertFalse(keep(st, "A", 1, 4 * 60 + 60, 0))

    def test_only_packs(self):
        keep = ts.entry_filter({}, None, ("extra.donch",))
        self.assertTrue(keep(types.SimpleNamespace(pack="extra.donch_n8"), "A", 1, 60, 0))
        self.assertFalse(keep(types.SimpleNamespace(pack="extra.emax_n5"), "A", 1, 60, 0))

    def test_unknown_confirm_pack_stops(self):
        with self.assertRaises(SystemExit):
            ts.confirm_bars({"A": (0, {}, {}, {})}, ["A"], ["p"], .58, 1)


if __name__ == "__main__":
    unittest.main()
