"""Settlement comparisons never query the exchange or assume a missing fill."""

import sys
import tempfile
import unittest
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from x01_fill_replay import compare, index_exits


class Comparison(unittest.TestCase):
    def test_short_and_incomplete(self):
        exits = index_exits()
        import screen_book
        books = screen_book.selected(.001, {}, include_disabled=True)
        self.assertEqual(len(exits), len(books))
        self.assertGreaterEqual(len(exits), 105)
        self.assertTrue(any("~h60@" in k and e.hold_min == 60 for k,e in exits.items()))
        self.assertTrue(all(e.fracs(.001)[1] <= .0250000001 for e in exits.values()))
        label = next(
            k for k in exits if k.startswith("lane|x:technical:") and k.endswith("|S")
        )
        row = dict(
            symbol="A", side="SHORT", signal_ms=60000, qty=1, entry=99, set_id=label
        )
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            bars = np.array(
                [
                    [0, 60000, 120000],
                    [100] * 3,
                    [100, 100, 110],
                    [100] * 3,
                    [100] * 3,
                    [1] * 3,
                ],
                dtype=float,
            )
            path = folder / "A.npy"
            np.save(path, bars)
            result = compare(folder, row, exits)
            self.assertEqual(result["status"], "paired")
            self.assertAlmostEqual(result["adverse_entry_bps"], 100)
            self.assertLess(result["sim_net_usdt"], 0)
            np.save(path, bars[:, [0, 2]])
            self.assertEqual(
                compare(folder, row, exits)["status"], "incomplete candles"
            )
            np.save(path, bars[:, :2])
            self.assertEqual(
                compare(folder, row, exits)["status"], "sim still open at last candle"
            )


if __name__ == "__main__":
    unittest.main()
