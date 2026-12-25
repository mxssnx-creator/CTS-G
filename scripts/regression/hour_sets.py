"""Volume-shock Sets on hourly candles (server/pulse/hour_book.py): the rules read a second time in plain code, and the stable reference's configuration."""
from __future__ import annotations

import json
import math
import os
import random

from common import ROOT
import hour_book as hb


def _history(seed, n=1500, symbols=6):
    """Random walks with bursts of turnover, some followed by a run and some by a reversal."""
    out = {}
    for s in range(symbols):
        rnd, price, rows, drift, left = random.Random(seed * 100 + s), 100.0, [], 0.0, 0
        for h in range(n):
            burst = h > 200 and rnd.random() < 0.02
            if burst:
                drift, left = rnd.choice((1, -1)) * 0.0025, rnd.randint(3, 40)
            step = rnd.gauss(0, 0.006) + (drift if left > 0 else 0) + (rnd.choice((1, -1)) * 0.03 if burst else 0)
            left -= 1
            c = price * math.exp(step)
            rows.append([1000 + h, price, max(price, c) * (1 + abs(rnd.gauss(0, 0.003))), min(price, c) * (1 - abs(rnd.gauss(0, 0.003))), c, (12 if burst else 1) * rnd.uniform(50, 150)])
            price = c
        out[f"S{s}"] = rows
    return out


CONFIG = {"enabled": True, "volumes": [3, 5], "lanes": [[{"n": 6, "below": 1.0}], [{"n": 4, "below": 1.0}], [{"n": 3, "below": 1.0}]]}


def _runs(config=None, history=None):
    book = hb.HourBook(config or CONFIG)
    opened, closed = hb.replay(book, history or _history(1))
    return book, opened, closed


def each_stage_judges_its_own_set():
    """Every order's stage, from nothing: an order is in the next stage's Set only when the newest results of THIS stage's own Set, closed on earlier candles, were weak."""
    book, opened, closed = _runs()
    wrong, per_stage = 0, [0, 0, 0, 0]
    by = {}
    for r in closed:
        by.setdefault(r.set_i, []).append(r)
    for rows in by.values():
        for r in rows:
            stage = 0
            for level, (n, bound) in enumerate(((6, 1.0), (4, 1.0), (3, 1.0))):
                seen = [x.net for x in rows if x.stage >= level and x.exit_hour < r.entry_hour][-n:]
                gain, loss = sum(x for x in seen if x > 0), -sum(x for x in seen if x < 0)
                if len(seen) < n or not gain < bound * loss - 1e-12:
                    break
                stage += 1
            wrong += stage != r.stage
            per_stage[r.stage] += 1
    totals = [t["orders"] for t in book.report()["stages"]]
    want = [sum(per_stage[k:]) for k in range(4)]
    return wrong == 0 and totals == want and per_stage[3] > 20, f"{len(closed)} orders, {wrong} differ; per stage {totals} against {want}"


def exits_follow_the_rule():
    """Every order walked again on its candles: the stop as it stood before the candle first (a gap fills at the open), then target, then time, then the stop trails."""
    history = _history(2)
    book, _, closed = _runs(history=history)
    at = {s: {r[0]: r for r in rows} for s, rows in history.items()}
    wrong, reasons = 0, {}
    for r in closed:
        s, e = book.sets[r.set_i], at[r.symbol][r.entry_hour][4]
        level, got = -s.stop / 100, None
        for hour in range(r.entry_hour + 1, r.exit_hour + 1):
            _, o, h, l, c, _ = at[r.symbol][hour]
            low, high = (l / e - 1, h / e - 1) if s.side > 0 else (1 - h / e, 1 - l / e)
            goal = 1.0 if s.side > 0 else 0.5
            if low <= level:
                got = hour, min(level, s.side * (o / e - 1)), "sl"
            elif high >= goal:
                got = hour, goal, "tp"
            elif hour - r.entry_hour >= s.hold:
                got = hour, s.side * (c / e - 1), "time"
            if got:
                break
            level = max(level, high - s.stop / 100)
        reasons[r.reason] = reasons.get(r.reason, 0) + 1
        wrong += got is None or got[0] != r.exit_hour or got[2] != r.reason or abs(got[1] - 0.0012 - r.net) > 1e-12
    return wrong == 0 and len(closed) > 300, f"{len(closed)} orders {reasons}, {wrong} differ"


def nothing_reads_the_future():
    """The decisions of the first 1,200 hours stay the same when every later candle is another one; another symbol's or Set's removal leaves a Set's own exits alone."""
    a, b = _history(3), _history(3)
    for rows in b.values():
        for r in rows[1200:]:
            r[1:5] = [x * 3 for x in r[1:5]]
    key = lambda o: (o.set_i, o.symbol, o.entry_hour, o.stage)
    x, y = [sorted(key(o) for o in _runs(history=h)[1] if o.entry_hour < 2200) for h in (a, b)]
    whole = _runs(history=a)
    part = _runs({**CONFIG, "stops": [5]}, a)
    ids = lambda run, only: sorted((run[0].sets[r.set_i].id, r.symbol, r.entry_hour, r.exit_hour, r.net, r.stage) for r in run[2] if not only or run[0].sets[r.set_i].stop == 5)
    alone = ids(part, False) == ids(whole, True)
    return x == y and len(x) > 100 and alone, f"{len(x)} entries before the change; the same: {x == y}; one stop's Sets alone the same: {alone}"


def late_symbols_and_reference():
    """A seeded symbol decides as one that was there from the start, a symbol outside the universe opens nothing and finishes its orders; the reference's configuration is the
    default (without the outer target), its record is complete."""
    history = _history(4, symbols=1)
    rows = history["S0"]
    full, late = hb.HourBook(CONFIG), hb.HourBook(CONFIG)
    late.seed("S0", rows[:900])
    signs = []
    for r in rows:
        a = full.step(r[0], {"S0": r[1:]})[0]
        if r[0] > rows[899][0]:
            signs.append([sorted(o.set_i for o in a)] and full._entries("S0") == (late.step(r[0], {"S0": r[1:]}), late._entries("S0"))[1])
    shut = hb.HourBook(CONFIG)
    none = sum(len(shut.step(r[0], {"S0": r[1:]}, enter=set())[0]) for r in rows)
    want = json.load(open(os.path.join(ROOT, "docs/verification/volume-shock-reference.json")))
    book = hb.HourBook({"enabled": True})
    same = (len(book.sets) == want["sets"] == 416 and book.lanes == hb.LANES == (((30, 1.0, True),), ((15, 1.0, True),), ((15, 1.0, True),))
            and [s["lanes"] for s in book.report()["stages"][:3]] == [s["lanes"] for s in want["stages"][:3]] and want["config"] == {"target": False})
    return all(signs) and none == 0 and same, f"seeded signals equal {all(signs)}, entries outside the universe {none}, reference configuration kept {same}"


CHECKS = [
    ("hour-sets.each-stage-judges-its-own-set-on-earlier-closes", each_stage_judges_its_own_set),
    ("hour-sets.exits-follow-the-rule-candle-by-candle", exits_follow_the_rule),
    ("hour-sets.nothing-reads-the-future-and-sets-are-independent", nothing_reads_the_future),
    ("hour-sets.late-symbols-and-the-stable-reference-configuration", late_symbols_and_reference),
]
