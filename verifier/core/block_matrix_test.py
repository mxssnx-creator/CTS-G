"""Offline Block isolation, non-anticipation and stacking regressions."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pulse"))
from block_matrix import BlockMatrix, risk_edge, supported
import numpy as np
from core_engine import CoreConfig
from core_lane import LaneRunner, candidate
import x01_local

SID = "x:src:test#1@5m:follow|s1|L"
OTHER = SID.replace("|s1", "|s2")
SET = SimpleNamespace(id=SID)
CFG = CoreConfig(block_auto=True, block_min_level=1, block_performing=1.27)


def tape(values, sid=SID, symbol="A"):
    return [(2*i+2, sid, symbol, 1, n, 2*i+1) for i, n in enumerate(values)]


class TimedBars(np.ndarray):
    @property
    def t(self):
        return self


class MatrixTest(unittest.TestCase):
    def test_periods_expire_and_do_not_see_future_or_sibling(self):
        cfg = replace(CFG, block_period_risk=True)
        rows = tape([-.01]*24 + [1.])
        m = BlockMatrix(cfg, [rows, tape([.01]*24, OTHER)], 3)
        key = ("config", SID)
        self.assertAlmostEqual(m.period_scale(key, 48), .55*.75)
        self.assertEqual(m.period_scale(("config", OTHER), 48), 1.)
        self.assertEqual(m.period_scale(key, 50), 1.)
        self.assertAlmostEqual(m.period_scale(key, 48), .55*.75)
        m = BlockMatrix(cfg, [rows[:-1]], 3)
        self.assertAlmostEqual(m.period_scale(key, 3600048), .55)
        self.assertEqual(m.period_scale(key, 86400048), 1.)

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

    def test_per_count_drawdown_and_weaker_half(self):
        stable = np.array([3., -1., 3., -1.] * 4)
        clustered = np.array([3., 3., 3., 3., -1., -1., -1., -1.] * 2)
        self.assertLess(risk_edge(clustered), risk_edge(stable))
        self.assertEqual(risk_edge(stable, np.ones(16)), 0.)
        times = np.repeat(np.arange(4), 4)
        self.assertAlmostEqual(risk_edge(stable, times), risk_edge(stable[::-1], times))
        self.assertEqual(risk_edge(np.array([2., 2., -1., -1.])), 0.)
        rows = tape(([.003] * 3 + [-.001]) * 50)
        cfg = replace(CFG, block_risk_adjust=True)
        together = BlockMatrix(cfg, [rows], 3).evaluate(("config", SID), 400)
        for count in cfg.block_counts:
            single = replace(cfg, block_counts=(count,))
            alone = BlockMatrix(single, [rows], 3).evaluate(("config", SID), 400)
            self.assertEqual(tuple(r for r in together if r[0] == count), alone)
            self.assertGreater(alone[0][-1], 0.)

    def test_local_gate_and_tp5(self):
        cfg = replace(CFG, block_local_n=2, block_cold_pf=2.)
        for nets in ([], [.1]):
            self.assertFalse(supported(cfg, 5, nets, 10.))
            self.assertFalse(supported(cfg, 6, nets, 1.99))
            self.assertTrue(supported(cfg, 6, nets, 2.))
        for step in (2, 5, 6):
            self.assertFalse(supported(cfg, step, [9., -2., 1.], 10.))
            self.assertFalse(supported(cfg, step, [-1., 1.], 10.))
            self.assertTrue(supported(cfg, step, [-5., -1., 2.], 1.2))
            self.assertTrue(supported(replace(cfg, block_enabled=False), step, [], 1.))
            self.assertTrue(supported(replace(cfg, block_auto=False), step, [], 1.))

    def test_replay_history_is_local_and_bounded(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        from x01_replay import score_entries
        tm = 100000000
        rows = [(tm-86400000, SID, "A", 1, -8., 1),
                (tm-1, OTHER, "A", 1, 3., 1),
                (tm, SID, "A", 1, .01, 2),
                (tm+1, SID, "A", 1, -7., 1)]
        rows += [(tm-j, SID, "B", 1, .1, 1) for j in range(2, 31)]
        row = dict(t=tm, set=SID, symbol="A", nets=[-8., .01])
        runner = SimpleNamespace(days=1, entry_pf=1.)
        picked = list(score_entries([row], rows, tm+1, 0, runner))
        self.assertEqual(picked[0][-1]["nets"], [.01])
        self.assertEqual(row["nets"], [-8., .01])

    def test_audit_and_coincident_drawdown(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        from x01_replay import audit_components, component_stats
        m = BlockMatrix(CFG, [tape([.001]*200)], 3)
        c = candidate(dict(set=SID, symbol="A", side=1, t=400, step=1), .001)
        labels = audit_components(m, c)
        self.assertIn("count/6", labels)
        self.assertIn("config/1/positive", labels)
        self.assertEqual(len(labels), 6 + 6 + 36)
        self.assertEqual(component_stats([(1, -3.), (1, 2.), (2, 4.)]),
                         dict(n=3, net=3., pf=2., drawdown=1.))

    def test_cached_symbol_cannot_inflate_coverage(self):
        r = LaneRunner(None, lambda _: None)
        self.addCleanup(r.close)
        r.selected = True
        r.symbols = ["A", "B"]
        a = np.arange(1000) * 60000
        r.bars = {s: a[:end].view(TimedBars) for s,end in [("A", 1000), ("B", 999)]}
        calls = []
        r._fetch = calls.append
        with patch("core_lane.time.time", return_value=60005):
            r._work()
        self.assertEqual((r.stats["coins"], r.stats["evaluated"]), (1, 0))
        self.assertEqual(calls.count("B"), 2)
        self.assertEqual(calls.count("A"), 1)
        self.assertFalse(r._due)

    def test_order_snapshot_requires_full_exchange_stop(self):
        lot = SimpleNamespace(symbol="A", side="LONG", qty=3., sl_oid="9", tp_oid="", tp=0.)
        stop = dict(orderId=9, symbol="A", positionSide="LONG", side="SELL",
                    origQty="3", type="STOP_MARKET", status="NEW")
        check = x01_local.orders_clear
        self.assertTrue(check([], []))
        self.assertTrue(check([lot], [stop]))
        self.assertFalse(check([lot], []))
        self.assertFalse(check([lot, lot], [stop]))
        self.assertFalse(check([], [stop]))
        for bad in [dict(status="CANCELED"), dict(origQty="2"), dict(executedQty=1),
                    dict(positionSide="SHORT"), dict(side="BUY"), dict(type="LIMIT")]:
            self.assertFalse(check([lot], [{**stop, **bad}]))
        lot.tp, lot.tp_oid = 2., "10"
        self.assertFalse(check([lot], [stop]))
        self.assertTrue(check([lot], [stop, dict(stop, orderId=10, type="LIMIT")]))

    def test_watchdog(self):
        with patch.dict("os.environ", NOTIFY_SOCKET="@watch"), patch("socket.socket") as sock, patch("time.monotonic", return_value=200):
            x01_local.watchdog(70)
            sock.assert_not_called()
            x01_local.watchdog(100)
            sock.return_value.__enter__.return_value.sendto.assert_called_once_with(b"WATCHDOG=1", "\0watch")


if __name__ == "__main__":
    unittest.main()
