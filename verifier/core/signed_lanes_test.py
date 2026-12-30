"""Scalar oracle for every long/last/sign/tactic and every stage transition."""

from collections import defaultdict
from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server/pulse"))
import signed_lanes as sl
from regime_patterns import regimes
import strategy_core as sc


def reference(rows, end, floor, ddt, allowed=None, rising=False):
    def passes(hist, count, t):
        if len(hist) < count:
            return False
        w = loss = total = peak = 0.0
        since = None
        by_time = defaultdict(float)
        for x, v in hist[-count:]:
            w += max(0.0, v)
            loss += max(0.0, -v)
            by_time[x] += v
        for x, change in sorted(by_time.items()):
            if since is not None and ddt and x - since > ddt * 3600000:
                return False
            total += change
            if total >= peak - 1e-12:
                peak = max(total, peak)
                since = None
            elif since is None:
                since = x
        return (
            w > loss + 1e-12
            and w + 1e-12 >= floor * loss
            and (since is None or not ddt or t - since <= ddt * 3600000)
        )

    def strength(child, n, parent, m):
        if not rising:
            return True
        def wl(rows):
            return sum(max(v,0.) for _,v in rows), sum(max(-v,0.) for _,v in rows)
        wc,lc=wl(child[-n:])
        wp,lp=wl(parent[-m:])
        return wc*lp >= wp*lc*(1-64*sys.float_info.epsilon)

    flags = np.zeros((len(rows), len(sl.RULES)), np.uint16)
    for k, (long, n, sign, kind, span) in enumerate(sl.RULES):
        raw = defaultdict(list)
        parent = defaultdict(list)
        until = defaultdict(int)
        main = []
        real = [[] for _ in range(3)]
        exe = [[] for _ in range(3)]
        pending = []
        for i, (t, s, x, net) in enumerate(rows):
            while pending and pending[0][0] <= t:
                stamp, idx, coin, value, passed = pending.pop(0)
                raw[coin].append(value)
                if passed:
                    parent[coin].append(value)
                mask = int(flags[idx, k])
                if mask & 1:
                    main.append((stamp, value))
                for j in range(3):
                    if mask & (2 << j):
                        real[j].append((stamp, value))
                    if mask & (16 << j):
                        exe[j].append((stamp, value))
            passed = not long or (len(raw[s]) >= long and sum(raw[s][-long:]) > 1e-12)
            if x is not None:
                pending.append((x, i, s, net, passed))
                pending.sort()
            if not passed or len(parent[s]) < n:
                continue
            if n:
                triggered = sign * sum(parent[s][-n:]) > 1e-12
                if kind == "last":
                    if not triggered:
                        continue
                else:
                    if not until[s] and triggered:
                        until[s] = span
                    on = until[s] > 0
                    if on:
                        until[s] -= 1
                    if on != (kind == "next"):
                        continue
            flags[i, k] = 1
            for j, window in enumerate((4, 8, 12)):
                if passes(main, window, t):
                    flags[i, k] |= 2 << j
                    if (allowed is None or allowed[i]) and passes(real[j], window, t):
                        if not strength(real[j],window,main,window):
                            continue
                        flags[i, k] |= 16 << j
                        if passes(exe[j], end, t) and strength(exe[j],end,real[j],window):
                            flags[i, k] |= 128 << j
    return flags


class Stages(unittest.TestCase):
    def test_reference_every_transition(self):
        rng = np.random.default_rng(42)
        rows = [
            (
                t * 3600000,
                str(s),
                (t + 2 - s % 2) * 3600000,
                float(rng.choice([0.013, 0.009, -0.008, 0.0])),
            )
            for t in range(0, 128, 2)
            for s in range(3)
        ]
        rows.append((128 * 3600000, "X", None, None))
        for args in ((5, 1.1, 18), (10, 1.0, 0)):
            flags = sl.evaluate(rows, *args)
            np.testing.assert_array_equal(flags, reference(rows, *args))
            for j in range(3):
                self.assertFalse(np.any((flags & (128 << j) > 0) & (flags & (16 << j) == 0)))
                self.assertFalse(np.any((flags & (16 << j) > 0) & (flags & (2 << j) == 0)))
                self.assertGreater((flags & (128 << j) > 0).sum(), 0)
        self.assertEqual(len(set(sl.RULES)), 532)

    def test_outcome_blind_and_immediate(self):
        rows = [(i, "A", i + 1, 0.01) for i in range(32)]
        past = sl.evaluate(rows)
        live = sl.evaluate(rows[:24] + [(24, "A", None, None)])
        np.testing.assert_array_equal(past[:25], live)
        self.assertTrue(live[-1, 0] & 128)
        self.assertEqual(np.flatnonzero(past[:, 0] & 128)[0], 13)
        self.assertEqual(np.flatnonzero(past[:, 0] & 256)[0], 21)
        self.assertEqual(np.flatnonzero(past[:, 0] & 512)[0], 29)
        same = sl.evaluate(rows[:24] + [(24, "A", 25, -99.0)])
        np.testing.assert_array_equal(live, same)

    def test_timing_and_identity(self):
        rows = [
            (i * 10, "A", i * 10 + 5, v)
            for i, v in enumerate([-0.1, 0.1, 0.1, 0.1, -0.1, 0.1, 0.1])
        ]
        rows.append((70, "B", None, None))
        flags = sl.evaluate(rows)
        for kind, expected in [
            ("next", [0, 1, 1, 1, 0, 1, 1, 0]),
            ("pause", [0, 0, 0, 0, 1, 0, 0, 0]),
        ]:
            key = sl.RULES.index((0, 1, -1, kind, 3))
            self.assertEqual((flags[:, key] & 1).tolist(), expected)
        for sign in (-1, 1):
            self.assertFalse(flags[2, sl.RULES.index((0, 2, sign, "last", 1))])
        self.assertEqual(flags[-1].astype(bool).sum(), 1)
        for bad in (
            [(0, "s", 1, None)],
            [(10, "s", 11, 0.1), (5, "b", 8, 0.2)],
            [(1, "s", 5, 0.1), (2, "s", 3, 0.1)],
        ):
            with self.assertRaises(ValueError):
                sl.evaluate(bad)
        with self.assertRaises(ValueError):
            sl.evaluate([], 26)
        with self.assertRaises(ValueError):
            sl.evaluate([], 5, 0.99)
        with self.assertRaises(ValueError):
            sl.apply([{"set": "B"}], [(4, "A", "x", 1, 0.1, 2)], {}, dict(enabled=True), 18, 3, {})

    def test_snapshot_matches_replay_and_coalesces(self):
        t = sl.DAY * 2
        tape = [(t + i, "test", "x", 1, 0.01, t + i - 1) for i in range(1, 48)]
        data = [dict(t=r[5], symbol=r[2], exit=r[0], set=r[1]) for r in tape]
        settings = {"enabled": True, "steps": {"5": {"minPf": 1.25, "endN": 10}}}
        book = {"steps": (5,)}
        passed = sl.apply(data, tape, book, settings, 18, 3, {})
        self.assertEqual(passed[0]["t"], t + 18)
        self.assertEqual(len({x["t"] for x in passed}), len(passed))
        for i in (0, 15, 20, 40):
            query = [dict(data[i], exit=None)]
            live = sl.apply(query, tape[:i], book, settings, 18, 3, {})
            self.assertEqual(bool(live), data[i] in passed)
            self.assertEqual(query[0]["paths"], data[i]["paths"])
        self.assertGreater(len(passed[-1]["paths"]), 100)

    def test_parameters_and_invalid_profiles(self):
        book = dict(steps=(3.5,), screen=("micro", "x", 1, 1), per_coin=True)
        settings = {"steps": {"3.5": {"minPf": 1.15, "endN": 20}}}
        self.assertEqual(sl.parameters(book, settings), (20, 1.15))
        self.assertEqual(sl.parameters(dict(book, stageFit={"endN": 5}), settings), (5, 1.15))
        self.assertEqual(sl.parameters(dict(book, steps=(2,)), settings), (5, 1.0))
        for bad in (
            dict(book, steps=(3, 4)),
            dict(book, stageFit={"endN": 0}),
            dict(book, per_coin=False),
        ):
            with self.assertRaises(ValueError):
                sl.validate(settings, [bad], 18)

    def test_independent_sets_and_window_totals(self):
        t = 3 * sl.DAY

        def call(name, n):
            tape = [(t + i, name, "A", 1, n, t + i - 1) for i in range(1, 151)]
            row = dict(t=t + 150, symbol="A", exit=None, set=name)
            return sl.apply([row], tape, {"steps": (4,)}, {"enabled": True}, 18, 3, {})

        first = call("win", 0.02)
        self.assertFalse(call("loss", -0.02))
        self.assertEqual(first, call("win", 0.02))
        self.assertEqual(
            first[0]["stageCounts"][-1], sum(mask.bit_count() for _, mask in first[0]["paths"])
        )

    def test_prefix_and_shock(self):
        rng = np.random.default_rng(88)
        c = 100 * rng.lognormal(0, 0.01, 800)
        bars = (np.arange(800), np.roll(c, 1), c + 1, c - 1, c, rng.lognormal(size=800))
        for window in (8, 16):
            expected = regimes(*[col[:500] for col in bars], window)
            for k, v in regimes(*bars, window).items():
                np.testing.assert_array_equal(v[:500], expected[k])
                self.assertTrue(set(v) <= {0, -1, 1})
        b = sc.Bars(np.arange(7) * 60000, *[np.ones(7) for _ in range(5)])
        b.h[-1] = 1.05
        self.assertTrue(sl.stable_market(b, 6 * 60000, 0.015))
        self.assertFalse(sl.stable_market(b, 7 * 60000, 0.015))


if __name__ == "__main__":
    unittest.main()
