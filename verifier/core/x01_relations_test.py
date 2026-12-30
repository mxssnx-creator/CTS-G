"""Non-anticipation and volume accounting across screened relation groups."""

from dataclasses import replace
from pathlib import Path
import sys
import unittest
import numpy as np
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server/pulse"), str(ROOT / "scripts")]
from core_engine import CoreConfig
from core_lane import LaneRunner, candidate
import lane_book
import screen_book
import strategy_core as sc
from block_matrix import BlockMatrix
from relate_matrix import RelateMatrix, states
from trend_patterns import NAMES
from x01_fill_replay import label_for
from x01_confirm import by_hour

SID = "x:trend:late-push:8#2lock@5m:follow|s4|L"
CFG = CoreConfig(
    block_auto=True,
    block_risk_adjust=True,
    relate_overall=True,
    relate_samples=10,
    relate_stride=4,
)


def tape(values, sid=SID, symbol="A"):
    return [(2 * i + 2, sid, symbol, 1, v, 2 * i + 1) for i, v in enumerate(values)]


def matrix(values, cfg=CFG):
    return RelateMatrix(BlockMatrix(cfg, [values], 3))


class Relations(unittest.TestCase):
    def test_loss_lengths_and_full_recovery(self):
        for count in range(1, 7):
            a = states(np.array([-1.0] * count + [count + 0.2]))
            self.assertEqual(list(a), [0, *range(1, count + 1), -count])
            self.assertEqual(states(np.array([-1.0] * count + [count - 0.1]))[-1], 0)
        self.assertEqual(list(states(np.array([-1.0] * 7 + [10.0]))[-2:]), [0, 0])

    def test_foreign_relations_and_lookahead(self):
        values = tape([-0.001, 0.003] * 40 + [-0.001])
        at = values[-1][0]
        key = ("overall", "*")
        m = matrix(values + [(at + 1, SID, "A", 1, -1000.0, 1)])
        self.assertEqual(m.evaluate(key, at), matrix(values).evaluate(key, at))
        mult, tags = m.multiplier(SID, "A", 1, at)
        self.assertGreater(mult, 1)
        self.assertLessEqual(mult, 1 + CFG.relate_budget)
        self.assertEqual(len(tags), 6)
        self.assertEqual(m.multiplier(SID, "A", 1, at + 4 * 86400000), (1.0, ()))
        self.assertEqual(m.multiplier(SID, "A", 1, at), (mult, tags))
        other = SID.replace("s4", "s5")
        _, tags = m.multiplier(other, "B", 1, at)
        self.assertEqual(
            {t[0] for t in tags}, {"direction", "overall", "indication", "type"}
        )

    def test_overlap_simultaneous_and_refit(self):
        # Overlapping positions opened before the trigger cannot be followers.
        rows = [
            (x, sid, s, d, n, 0)
            for x, sid, s, d, n, _ in tape([-0.001, 0.01] * 20 + [-0.001])
        ]
        self.assertEqual(matrix(rows).evaluate(("overall", "*"), 100), (1, 0, 0.0))
        tied = tape([-0.01, 0.02] * 25)
        tied = [
            (4 * ((x - 1) // 4) + 4, sid, s, d, n, t) for x, sid, s, d, n, t in tied
        ]
        self.assertEqual(matrix(tied).evaluate(("overall", "*"), 100), (0, 0, 0.0))
        a = tape([-0.01, 0.02] * 12 + [-0.01, -0.02])
        m = matrix(a)
        key = ("overall", "*")
        self.assertGreater(m.evaluate(key, 42)[2], 0.0)
        # Same completed training samples, fresh interim guard.
        self.assertGreater(m.evaluate(key, 46)[2], 0.0)
        self.assertEqual(m.stats["refits"], 1)
        self.assertEqual(m.evaluate(key, 52)[2], 0.0)
        self.assertEqual(len(m.memo), 1)

    def test_tied_recent_guard_includes_all_siblings(self):
        # Both followers at 84 entered after the same losing settlement.
        # The nine later winners put the 10-close boundary inside this pair.
        early = tape([-0.01, 0.1] * 20 + [-0.01])
        late = tape([-0.01, 0.01] * 9 + [-0.01])
        tail = [(84 + x, sid, s, d, n, 84 + t) for x, sid, s, d, n, t in late]
        for first, second in ((-0.25, 0.01), (0.01, -0.25)):
            both = [(84, SID, "A", 1, first, 83), (84, SID, "B", 1, second, 83)]
            m = matrix(early + both + tail)
            key = ("overall", "*")
            self.assertEqual(m.evaluate(key, 122), (1, 30, 0.0))
            self.assertGreater(m.fits[(key, 1)][1], 0.0)

    def test_optional_block_controls(self):
        cfg = CoreConfig.from_overlay({})
        self.assertFalse(cfg.block_complete_groups)
        self.assertFalse(cfg.relate_overall)
        self.assertEqual(cfg.block_unconfirmed, 1.0)
        cfg = CoreConfig.from_overlay(
            dict(
                coreBlockCompleteGroups=True,
                coreBlockUnconfirmed=0.9,
                coreRelateOverall=True,
                coreAxisWindows=[4, 8, 12],
            )
        )
        self.assertEqual(cfg.axis_windows, (4, 8, 12))
        self.assertTrue(cfg.block_complete_groups and cfg.relate_overall)
        tied = [(2, SID, str(i), 1, 0.02, 1) for i in range(201)]
        m = BlockMatrix(cfg, [tied], 3)
        self.assertEqual(m.evaluate(("overall", "*"), 2), ())
        self.assertEqual(cfg.block_unconfirmed, 0.9)

    def test_recovery_and_bounded_stacks(self):
        runner = LaneRunner(None, print)
        self.addCleanup(runner.close)
        runner.cfg = replace(
            CFG, block_enabled=False, block_max_mult=1.04, axis_windows=(4, 8, 12)
        )
        runner.books = [dict(block=False, relate=True)]
        values = tape([-0.001, 0.002, 0.003] * 20 + [-0.001, 0.002])
        block, rel = runner.matrices([values])
        self.assertIsNone(block)
        c = candidate(dict(set=SID, symbol="A", side=1, t=124, step=4), 0.001)
        key = ("A", c.set.id)
        runner.nets = {key: [0.001] * 12}
        runner.axis_volume = 1.1
        runner._block([c], [[dict(set=SID)]], [(block, rel)], 124)
        self.assertEqual(runner.mult[key], (1.04, 0))
        self.assertTrue(runner.components[key]["relations"])
        self.assertTrue(
            all(k[-1] == "recovery" for k in runner.components[key]["relations"])
        )
        self.assertEqual(
            lane_book.axis_multiplier([0.01] * 10 + [-1.0], 1.1, (4, 8, 12)), 1.0
        )
        self.assertAlmostEqual(
            lane_book.axis_multiplier([0.01] * 8, 1.15, (4, 8, 12)), 1.10
        )

    def test_cache_rolls_with_both_boundaries(self):
        m = BlockMatrix(CFG, [tape([0.001, -0.002, 0.003] * 100)], 3)
        for t in range(100, 300):
            m.evaluate(("config", SID), t)
        self.assertEqual(len(m.memo), 1)
        self.assertEqual(m.evaluate(("config", SID), 4 * 86400000), ())

    def test_last_completed_hour(self):
        self.assertEqual(
            by_hour(
                [
                    dict(exit=3600000, net=-0.01),
                    dict(exit=3600001, net=0.1),
                    dict(exit=None, net=None),
                ]
            ),
            {1: "weak", 2: "strong"},
        )


class Trend(unittest.TestCase):
    def test_future_and_partition(self):
        rng = np.random.default_rng(42)

        def bars(n=1300):
            p = 100 * np.exp(rng.normal(0, 0.001, n).cumsum())
            o = np.r_[p[0], p[:-1]]
            return sc.Bars(
                np.arange(n) * 60000,
                o,
                np.maximum(o, p) + 0.1,
                np.minimum(o, p) - 0.1,
                p,
                rng.lognormal(size=n),
            )

        a, b = bars(), bars()
        cache = {"reference": a}
        full = {
            k: screen_book.states("S", b, "trend", k + ":8", 5, cache)[0] for k in NAMES
        }
        self.assertTrue(any(x.any() for x in full.values()))
        a.c[777:] *= 3
        b.c[777:] *= 4
        later = {"reference": a}
        for k, states0 in full.items():
            state, at = screen_book.states("S", b, "trend", k + ":8", 5, later)
            np.testing.assert_array_equal(state[at < 777], states0[at < 777])
            self.assertTrue(np.isin(states0, (-1, 0, 1)).all())
        with self.assertRaises(ValueError):
            screen_book.edges(
                "S", b, "trend", "late-push:8", 5, {"reference": a.tail(900)}
            )
        books = screen_book.selected(
            0.001,
            {},
            [
                dict(
                    config=["trend", "trend-vote:8", 5, 1, 2.5, 2, -1, "lock"], weight=1
                )
            ],
        )
        self.assertEqual(screen_book.top_key(label_for(books[0])[5:])[4], 2.5)
        r = LaneRunner(None, print)
        self.addCleanup(r.close)
        r.workers = 2
        group = {"BTC-USDT": a, "S": b, "C": bars(), "D": bars()}
        merged = r._parallel(group, [(0, books[0])], 0)
        tape0 = []
        rows = lane_book.entries(group, 0.001, books[0], tape0, {}, 0)
        self.assertEqual(merged[0], (rows, tape0))

    def test_rest_does_not_consume_a_slot(self):
        from types import SimpleNamespace as NS
        from core_live import CoreLive

        offered = [
            candidate(dict(set=sid, symbol=sym, side=d, t=60000, step=4), 0.001)
            for sym, sid, d in [("A", SID, 1), ("A", SID[:-1] + "S", -1), ("B", SID, 1)]
        ]
        lane = NS(
            tick=lambda now: offered,
            bars={},
            selected=True,
            paused=lambda *_: set(),
            stats={},
            hour_floors={},
            max_stack=1,
            nets={},
        )
        opened = []
        engine = NS(
            lane=lane,
            lots={},
            live_closes=[],
            cool={},
            foreign=set(),
            pending={},
            rest={("A", "lane|" + SID): 60001, ("B", "lane|" + SID): 60000},
            room=lambda: 2,
            log=lambda _: None,
            open_lot=opened.append,
            lane_precheck=None,
            _each=lambda _, fn, rows: [fn(row) for row in rows],
        )
        CoreLive.enter_lane(engine, True)
        self.assertEqual(opened, offered[1:])
        self.assertEqual(lane.stats["slotChecksRejected"], {"set rest": 1})

    def test_disjoint_pauses(self):
        item = dict(
            config=["trend", "late-push:8", 5, 1, 4, 2, 1, "off"], weight=1, hold=1
        )
        for value in (1.5, -1, True, 1500):
            with self.assertRaises(ValueError):
                screen_book.selected(0.001, {}, [dict(item, pauseWon=value)])
        idx = np.arange(0, 39, 4)
        prices = np.full(40, 100.0)
        closes = prices.copy()
        closes[idx[::2] + 1] = 100.3
        b = sc.Bars(
            np.arange(40) * 60000,
            prices,
            np.maximum(prices, closes),
            prices,
            closes,
            prices,
        )
        books = screen_book.selected(
            0.001, {}, [item, dict(item, pauseWon=7), dict(item, pauseLost=7)]
        )
        ids = set()
        schedules = []
        for book in books:
            tape0 = []
            with patch.object(
                screen_book, "edges", return_value=(idx, np.ones(len(idx), int))
            ):
                rows = lane_book.entries({"S": b}, 0.001, book, tape0, {})
            self.assertEqual(len(tape0), len(rows))
            live = candidate(rows[0], 0.001).set
            self.assertEqual(
                (live.pause_won, live.pause_lost), (book["pauseWon"], book["pauseLost"])
            )
            ids.add(label_for(book))
            self.assertEqual(label_for(book), "lane|" + rows[0]["set"])
            schedules.append(tuple(r["t"] for r in rows))
        self.assertEqual(len(ids), 3)
        self.assertEqual(len(set(schedules)), 3)


if __name__ == "__main__":
    unittest.main()
