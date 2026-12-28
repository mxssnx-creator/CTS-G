"""Replays exercise the live SetBook publication path without venue calls."""
import unittest
from unittest.mock import patch

from test_stage_grid import se, sg


class OpenStageProgress(unittest.TestCase):
    def test_next_stage_during_same_set_calculation(self):
        book = se.SetBook()
        child = {"short": [4], "last": [0], "shortModes": ["positive"], "longModes": ["none"]}
        book.load({
            "stageLastN": {"base": {"long": [10], "short": [0], "last": [0]},
                           "main": child, "real": child, "exec": {**child, "short": [5]}},
            "setMinStep": 2, "setStepMax": 3, "setSlRatios": [1.0], "stratGeneral": True,
            "stratIndications": False, "stratTrailing": False, "exitSets": False,
            "directionMode": "both", "minPfByStep": False, "minPfStepAuto": False,
        })
        first, second = book.by_idx
        symbol = "BTC-USDT"
        anchor = 1700000040
        rows = [[100., 101., 99., 100., 1.] for _ in range(160)]
        samples = 22

        def replay(_symbol, output, _clock, on_step=None):
            output[first.id].extend(
                dict(t=anchor + 60*i, symbol=symbol, side="LONG", pnl=.005,
                     pnl_pct=.005, hold_s=15, reason="fixture", set_id=first.id)
                for i in range(1, samples + 1)
            )
            return {"paper_open": {first.id: anchor + 60*(samples+1) - 15}}

        with patch.object(book, "_replay_symbol", side_effect=replay):
            for count, expected in ((10,(1,0,0,0)),(14,(1,1,0,0)),
                                    (18,(1,1,1,0)),(22,(1,1,1,0)),(23,(1,1,1,1))):
                samples = count
                stamp = anchor + 60*count + 46
                book.ingest_bars(symbol, rows, last_t=stamp-1)
                book.replay_all(now=stamp)
                actual = first.exec_grid
                self.assertEqual(actual.open_counts, expected)
                self.assertEqual(actual.ready, count >= 23)
                self.assertEqual(second.exec_grid.open_counts, ())
                if count in (22,23):
                    self.assertEqual(actual.counts[-1].max_usable, count - 18)

    def test_entry_cannot_read_a_simultaneous_close(self):
        child = {"short": [4], "last": [0], "shortModes": ["positive"], "longModes": ["none"]}
        grid = sg.StageGrid.from_settings({"base":{"long":[10],"short":[0],"last":[0]},
                                          "main":child,"real":child,"exec":child})
        closes = list(range(60,1500,60))
        entries = [t-1 for t in closes]
        history = sg.StageHistory(grid,closes,entries,[.01]*len(closes),3600,lambda _:1.03)
        result = history.evaluate(1500)
        self.assertTrue(result.ready)
        self.assertEqual(history.open_progress(result.path,(600, 601, 1501),1500),(1,0,0,0))
