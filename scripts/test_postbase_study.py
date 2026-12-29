import bisect
import random
import unittest
from postbase_study import COST, DEFAULTS, qualifies, replay, select, settle, signals
from postbase_guard import AdaptiveEnds, Portfolio
from postbase_progressions import choose_ratio, compare, book
import axis_sets
import block_rounds
from render_postbase import guarded
from coordination_study import coordinated


class StudyTests(unittest.TestCase):
    def test_adaptive_pause_next_and_recovery(self):
        rules = {**DEFAULTS["guard"], "windows": [2], "pause": [1], "next": [3]}
        engine = AdaptiveEnds(1, 1.01, rules)
        # 2 losses fail, one evaluation is skipped, then a 3-order pass.
        votes = []
        for net in [-1, -1, 1, 1, -1, 2, 2]:
            snap = engine.snapshot()
            votes.append(bool(snap[0]))
            engine.settle(snap, net)
        self.assertEqual(votes, [False, False, False, False, True, False, True])
        self.assertEqual(list(engine.own[0]), [2, 2])

    def test_observed_step_floors_are_independent(self):
        a = AdaptiveEnds(12, 1.01, DEFAULTS["guard"])
        b = AdaptiveEnds(1, 1.01, DEFAULTS["guard"])
        self.assertEqual(a.minimum, 1.12)
        for _ in range(60):
            a.settle(a.snapshot(), 1)
        self.assertGreater(a.fits, 0)
        self.assertEqual(len(a.snapshot()[0]), 12)
        self.assertEqual(b.fits, 0)
        self.assertEqual(b.snapshot()[0], ())

    def test_time_and_exposure(self):
        p = Portfolio({**DEFAULTS["guard"], "maxOpen": 1})
        for i in range(40):
            p.settle(i, "A", "k", 1, False)
        for i in (40, 42):
            self.assertTrue(p.consider(i, "A", "k", [0], 1.1))
            self.assertFalse(p.consider(i, "B", "k", [0], 1.1))
            p.settle(i + 1, "A", "k", -1, True)
        self.assertFalse(p.consider(133, "B", "k", [0], 1.1))
        self.assertTrue(p.consider(134, "B", "k", [0], 1.1))

    def test_guard_does_not_read_exit_at_entry(self):
        def replay_rows(turn):
            period = {
                "configs": [["A", 1, 10, 1, []]],
                "trades": [
                    [i, i + 3, str(i % 5), 0, 0.01 if i + 3 < 60 or not turn else -0.02, "tp"] for i in range(100)
                ],
            }
            period["guard"] = guarded(period)
            return [(r[:4], r[6:]) for r in compare(period)["ledger"] if r[0] <= 60]

        a, b = replay_rows(True), replay_rows(False)
        self.assertTrue(a)
        self.assertEqual(a, b)

    def test_auto_ratio_requires_net_and_drawdown(self):
        self.assertEqual(choose_ratio([(1, 1.1, 1.2)] * 10), 0)
        trades = [(-1, -1, -1.2), (2, 2.1, 3)] * 10
        self.assertEqual(choose_ratio(trades), 1)
        self.assertEqual(choose_ratio([(-1, -1, -1)] * 20), 0)

    def test_parallel_axis_matches_plain_rules(self):
        rng = random.Random(12)
        cfg = axis_sets.AxisSetsCfg(enabled=True, n=15, min_n=5, combos=True)
        for _ in range(6):
            exits = sorted(rng.randrange(50) for _ in range(85))
            entries = [x - rng.randrange(7) for x in exits]
            nets = [rng.choice([0.013, -0.01, 0]) for _ in exits]
            base = axis_sets.pf(nets[-cfg.n :]) or 0
            best, choice = base, None
            for rule in axis_sets.candidates(True):
                xs = [
                    x
                    for x, at in zip(nets, entries)
                    if axis_sets.admits(rule, nets[: bisect.bisect_left(exits, at)], 1.15)
                ]
                score = axis_sets.pf(xs[-cfg.n :]) or 0
                if len(xs) >= cfg.min_n and score > best and score >= base * cfg.margin:
                    best, choice = score, [list(part) for part in rule]
            actual = axis_sets.choose(exits, entries, nets, 1.15, cfg)
            self.assertEqual((actual["setting"], actual["pf"]), (choice, round(best, 4)))

    def test_block_does_not_raise_another_set(self):
        b = book(0.10)

        def keys(i):
            return block_rounds.keys_of("X", 1, "flow", "base", 10, "exec", str(i))

        # A loss, its recovery and one rest position per cycle.
        for i in range(60):
            b.opened(str(i), keys(1))
            b.closed(str(i), -0.01 if i % 3 == 0 else 0.015)
        b.opened("last", keys(1))
        b.closed("last", -0.01)
        self.assertEqual(b.ask(keys(2)), (1.0, []))
        self.assertGreater(b.ask(keys(1))[0], 1)
        self.assertLessEqual(b.ask(keys(1))[0], 1.25)
        self.assertGreater(sum(x["recovered"] for x in b.groups.values()), 0)

    def test_progression_keeps_sibling_paths_independent(self):
        configs = [["flow", 1, 4, 1, "Rapid-5"], ["flow", 1, 4, 1, "Steady-15"]]

        def replay_paths(sibling_net):
            trades = []
            for i in range(120):
                net = -.004 if i % 3 == 0 else .009
                trades.extend([[4*i, 4*i+1, "X", 0, net, "close"],
                               [4*i+2, 4*i+3, "X", 1, sibling_net, "close"]])
            period = {"configs": configs, "trades": trades, "guard": {"trades": trades}}
            return [r[6] for r in compare(period)["ledger"] if r[3] == 0]

        winning_sibling = replay_paths(.012)
        losing_sibling = replay_paths(-.015)
        self.assertTrue(any(weights[2] > 1 for weights in losing_sibling))
        self.assertEqual(winning_sibling, losing_sibling)

    def test_parallel_stage_paths_do_not_double_book(self):
        data = {"A": [(100, 102, 100, 101, 2)] * 100}
        events = [(t, "A") for t in range(100)]
        stages, trades = replay(data, events, 1, 1, 1, 0, parallel=True)
        self.assertEqual([x[0] for x in stages], [100, 80, 68, 60])
        self.assertEqual(len({(x[0], x[2]) for x in trades}), 60)
        self.assertEqual(trades[0][0], 40)

    def test_cross_market_inputs_stop_at_entry(self):
        rng = random.Random(12)
        bars = {}
        for i in range(15):
            rows = []
            for t in range(220):
                vol = rng.choice([1, 1, 1, 5])
                rows.append((100, 102, 98, 100 + rng.uniform(-2, 2), vol, vol * rng.random()))
            bars[str(i)] = rows
        short = coordinated({s: rows[:180] for s, rows in bars.items()}, 60)
        full = coordinated(bars, 60)
        self.assertTrue(short)
        for key in short.keys() | full.keys():
            self.assertEqual(short[key], [x for x in full[key] if x[0] < 120])

    def test_fill_order_and_gaps(self):
        for side in (-1, 1):
            t, net, reason = settle([(100, 103, 97, 100, 1)], 0, side, 0.01, 0.02)
            self.assertEqual((t, reason), (0, "SL"))
            self.assertAlmostEqual(net, -0.02 - COST)
            price = 100 - 4 * side
            data = [(100, 100, 100, 100, 1), (price, 105, 95, price, 1)]
            self.assertAlmostEqual(settle(data, 0, side, 0.01, 0.02)[1], -0.04 - COST)
            self.assertEqual(settle(data, 0, -side, 0.01, 0.02)[2], "TP")

    def test_batch_does_not_read_its_peers(self):
        data = {str(s): [(100, 102, 100, 101, 2)] * 50 for s in range(2)}
        events = [(t, s) for t in range(50) for s in data]
        stages, trades = replay(data, events, 1, 1, 1, 0)
        self.assertEqual([s[0] for s in stages], [100, 60, 40, 30])
        self.assertEqual(trades[0][0], 35)
        self.assertAlmostEqual(stages[-1][2], 0.03)

    def test_signal_prefix(self):
        rng = random.Random(4)
        rows = [(100, 102, 98, 100 + rng.uniform(-2, 2), rng.choice([1, 1, 1, 10])) for _ in range(2000)]
        a = list(signals(rows[:1000], 200))
        self.assertTrue(a)
        self.assertEqual(a, [r for r in signals(rows, 200) if r[0] < 800])

    def test_selection_rejects_bad_main_and_missing_losses(self):
        good = ["X", 1, 3, 1, [[100, 0.8, -1, 1]] + [[80, 1.4, 1, 45]] * 3]
        self.assertTrue(qualifies(good))
        self.assertEqual(select([good, good]), [0])
        for bad in (None, 0.99):
            good[-1][1] = [80, bad, 1, 45]
            self.assertFalse(qualifies(good))


if __name__ == "__main__":
    unittest.main()
