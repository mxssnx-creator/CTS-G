"""Offline cross-symbol tape parity for parallel live evaluation."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import numpy as np

PULSE = Path(__file__).resolve().parents[2] / "server/pulse"
sys.path.insert(0, str(PULSE))
import core_lane
import lane_book
import strategy_core as sc


class ParallelLane(unittest.TestCase):
    def setUp(self):
        self.runner = core_lane.LaneRunner(None, lambda _: None)
        self.addCleanup(self.runner.close)
        cfg = json.loads((PULSE / "overlay-bingx-x01.json").read_text())
        self.runner.load(cfg, .001)
        self.runner.workers = 2
        rng = np.random.default_rng(20261230)
        self.bars = {}
        for i in reversed(range(6)):
            c = 100 * np.exp(rng.normal(0, .003, 1500).cumsum())
            o = np.r_[100, c[:-1]]
            self.bars[str(i)] = sc.Bars(np.arange(len(c))*60000, o, np.maximum(o,c)+.1,
                                         np.minimum(o,c)-.1, c, rng.lognormal(size=len(c)))

    def test_tape_and_entry_order(self):
        jobs = list(enumerate(self.runner.books))
        got = self.runner._parallel(self.bars, jobs, 0)
        cache = {}
        total = 0
        for i, book in jobs:
            tape = []
            rows = lane_book.entries(self.bars, .001, book, tape, cache, since=0)
            self.assertEqual(got[i], (rows, tape), i)
            total += len(tape)
        self.assertGreater(total, 25)
        pool = self.runner._pool
        again = self.runner._parallel(self.bars, jobs[:2], 0)
        self.assertIs(pool, self.runner._pool)
        self.assertEqual(again, {i: got[i] for i in range(2)})

    def test_overlapping_reads_keep_the_same_tape(self):
        r = self.runner
        r.symbols = list(self.bars)
        r.bars = self.bars
        r._fetch = lambda _: None
        jobs = list(enumerate(r.books))
        for real in (False, True):
            stamp = 1500 * 60000
            since = 0 if real else stamp
            batches = r._fetch_batches(jobs, stamp, real)
            self.assertEqual(len(batches), 2)
            self.assertEqual(r._parallel(self.bars, jobs, since, batches),
                             r._parallel(self.bars, jobs, since))

    def test_lagging_final_batch_discards_completed_work(self):
        r = self.runner
        r.symbols = [str(i) for i in range(32)]
        r.bars = {s: self.bars["0"] for s in r.symbols[:-1]}
        r._fetch = lambda _: None
        r._due = [object()]
        with patch("core_lane.time.time", return_value=1500*60+2), patch.object(
                r, "_parallel", side_effect=AssertionError("partial tape")) as merge:
            r._work()
        merge.assert_not_called()
        self.assertEqual(r.stats["coins"], 31)
        self.assertEqual(r.stats["stageSets"], 0)
        self.assertFalse(r.warmed)
        self.assertFalse(r._due)

    def test_partial_batch_never_published(self):
        r = self.runner
        r.symbols = list(self.bars)
        r.bars = self.bars
        r._fetch = lambda _: None
        r._due = [object()]
        r._ready = True
        with patch("core_lane.time.time", return_value=1500*60+2), patch.object(
                r, "_parallel", side_effect=RuntimeError("failed batch")):
            r._work()
        self.assertEqual(r.stats["coins"], 0)
        self.assertFalse(r._ready)
        self.assertFalse(r._due)
        self.assertFalse(r.warmed)


if __name__ == "__main__":
    unittest.main()
