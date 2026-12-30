"""Replays must use the live boundary even with older and later candles available."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import x01_live_window as snapshot


class Window(unittest.TestCase):
    def test_exact_snapshot(self):
        candles = np.ones((6, 4350))
        candles[0] = np.arange(4350) * 60000
        seen = []
        original = snapshot.core_lane.LaneRunner._work

        def record(runner):
            b = runner.bars["BTC-USDT"]
            seen.append((len(b), int(b.t[0]), int(b.t[-1])))
            original(runner)

        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            path = folder / "BTC-USDT.npy"
            np.save(path, candles)
            with (
                patch.object(snapshot.core_lane.LaneRunner, "_work", record),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                result = snapshot.rolling(folder, 10, 1, 1)
            self.assertEqual(result, {"configured": []})
            self.assertEqual(
                seen, [(4320, 20 * 60000, 4339 * 60000), (4320, 25 * 60000, 4344 * 60000)]
            )
            candles[0, -2] += 60000
            np.save(path, candles)
            with self.assertRaises(ValueError):
                snapshot.rolling(folder, 10, 1, 1)

    def test_exit_requires_completed_outcome(self):
        sc = snapshot.sc
        bars = sc.Bars(np.arange(5) * 60000, *[np.ones(5) for _ in range(5)])
        spec = sc.ExitSpec(4, 1, "off", 2)
        self.assertEqual(snapshot.outcomes(bars, 4, 1, spec, 0.001), (None, None))
        self.assertEqual(snapshot.outcomes(bars, 3, 1, spec, 0.001), (300000, -0.001))


if __name__ == "__main__":
    unittest.main()
