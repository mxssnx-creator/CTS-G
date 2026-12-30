"""Offline Block isolation, non-anticipation and stacking regressions."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pulse"))
from block_matrix import BlockMatrix
from core_engine import CoreConfig
from core_lane import LaneRunner, candidate
import x01_local

SID = "x:src:test#1@5m:follow|s1|L"
OTHER = SID.replace("|s1", "|s2")
SET = SimpleNamespace(id=SID)
CFG = CoreConfig(block_auto=True, block_min_level=1, block_performing=1.27)


def tape(values, sid=SID, symbol="A"):
    return [(2*i+2, sid, symbol, 1, n, 2*i+1) for i, n in enumerate(values)]


class MatrixTest(unittest.TestCase):
    def test_all_counts_and_budget(self):
        matrix = BlockMatrix(CFG, [tape([.001]*200)], 3)
        mult, level = matrix.multiplier(SET, "A", 1, 400)
        self.assertEqual(level, 6)
        self.assertTrue(1 < mult <= 1 + CFG.block_ratio)
        self.assertEqual(len(matrix.passed), 36)
        self.assertEqual(matrix.stats["evaluations"], 72)
        self.assertEqual({k[1] for k in matrix.passed}, set(range(1,7)))

    def test_independent_and_pooled(self):
        own = tape([-.001]*200)
        other = tape([.005]*200, OTHER, "B")
        matrix = BlockMatrix(CFG, [own, other], 3)
        matrix.multiplier(SET, "A", 1, 400)
        self.assertEqual({k[0] for k in matrix.passed},
                         {"overall", "direction", "type", "indication"})
        self.assertEqual(matrix.evaluate(("overall", "*"), 400),
                         BlockMatrix(CFG, [other, own], 3).evaluate(("overall", "*"), 400))
        isolated = BlockMatrix(replace(CFG, block_overall=False), [other, own], 3)
        self.assertEqual(isolated.multiplier(SET, "A", 1, 400), (1, 0))

    def test_no_future_or_inflight_and_expiry(self):
        rows = tape([.001]*200)
        future = [(401, SID, "A", 1, -999, 100)]
        a = BlockMatrix(CFG, [rows], 3)
        b = BlockMatrix(CFG, [future + rows], 3)
        self.assertEqual(a.evaluate(("config", SID), 400), b.evaluate(("config", SID), 400))
        self.assertEqual(b.multiplier(SET, "A", 1, 400 + 4*86400000), (1, 0))
        simultaneous = [(400, SID, "A", 1, .1, 100)]*100
        self.assertEqual(BlockMatrix(CFG, [simultaneous], 3).multiplier(SET, "A", 1, 400), (1, 0))

    def test_recovery_separate_from_positive(self):
        cfg = replace(CFG, block_window=3, block_samples=10, block_counts=(1,))
        rows = tape(([-4, -4, -4, 3, 3, 3, 3, 3, 3]*20)[:-3])
        matrix = BlockMatrix(cfg, [rows], 3)
        decisions = matrix.evaluate(("config", SID), rows[-1][0])
        self.assertEqual([r[1] for r in decisions if r[-1]], ["recovery"])

    def test_stack_and_disable(self):
        r = LaneRunner(None, lambda _: None)
        self.addCleanup(r.close)
        r.cfg = replace(CFG, block_max_mult=1.3)
        r.books = [dict(block=True, relate=True)]
        r.axis_volume = 2.
        matrix = BlockMatrix(r.cfg, [tape([.001]*200)], 3)
        c = candidate(dict(set=SID, symbol="A", side=1, t=400, step=1), .001)
        key = ("A", c.set.id)
        r.nets = {key: [.1]*30}
        r.related = r.nets
        with patch("lane_book.axis_strong", return_value=True), patch("lane_book.relate_mult", return_value=2):
            r._block([c], [[{"set": SID}]], [(matrix, [])], 400)
        self.assertEqual(r.mult[key], (1.3, 6))
        r.cfg = replace(r.cfg, block_enabled=False)
        self.assertIsNone(r._judge(r.books[0], [], 400, matrix)[0])

    def test_watchdog(self):
        with patch.dict("os.environ", NOTIFY_SOCKET="@watch"), patch("socket.socket") as sock, patch("time.monotonic", return_value=200):
            x01_local.watchdog(70)
            sock.assert_not_called()
            x01_local.watchdog(100)
            sock.return_value.__enter__.return_value.sendto.assert_called_once_with(b"WATCHDOG=1", "\0watch")


if __name__ == "__main__":
    unittest.main()
