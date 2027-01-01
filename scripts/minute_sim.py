#!/usr/bin/env python3
"""A candle book of an overlay as live trades it, every position computed again on 1-minute candles: three weeks by default, never more than three months (owner 2027-01-01).

  python3 scripts/minute_sim.py --minutes DIR --history DIR [--tf 60] [--overlay bingx-x02] [--days 21] [--blocks 21] [--code OTHER/server/pulse] [--out rows.json]

--minutes  <SYMBOL>.npy per coin: rows [minute, open, high, low, close, volume], the time in minutes since 1970
--history  the engine's own folder of completed candles (<SYMBOL>.h1, .m30 ...): only the run-up of the windows, as the live book has it; no order of it is counted

The book (server/pulse/hour_book.py) says which orders open and how large. Everything else is computed here without its code: entry at the open of the first minute after the candle, the stop that stands during a
candle is the one its predecessors made (live moves it after every completed candle), a fill at the stop or at the minute's open when it gaps through, the stop first when one minute touches both, the
holding time, parts that leave early at their own price in the minute that touches it (the venue holds them as targets), Block and DCA adds from the minute after their candle, one cost an order. The account is marked every minute, so the drawdown holds the open losses. `bookDiffers` counts orders whose result is over 0.05 % away
from the book's own figure on whole candles; with parts that leave early the book is the careful one: it gives a part nothing on the candle that stops the order.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MOST_DAYS = 92


def label(tf: int) -> str:
    return "h1" if tf == 60 else f"m{tf}"


def completed(path: str) -> np.ndarray:
    return np.fromfile(path).reshape(-1, 6) if os.path.exists(path) else np.zeros((0, 6))


def candles(m: np.ndarray, tf: int) -> np.ndarray:
    """Whole candles of `tf` minutes out of minutes without a hole; one with a missing minute is left out."""
    k = (m[:, 0] // tf).astype(int)
    first = np.flatnonzero(np.r_[True, k[1:] != k[:-1]])
    last = np.r_[first[1:], len(k)]
    full = last - first == tf
    return np.c_[k[first], m[first, 1], np.maximum.reduceat(m[:, 2], first), np.minimum.reduceat(m[:, 3], first), m[last - 1, 4], np.add.reduceat(m[:, 5], first)][full]


class Minutes:
    """One coin: its minutes on a grid without holes (a missing minute keeps the last close and trades nothing)."""

    def __init__(self, m: np.ndarray, begin: int, end: int) -> None:
        self.begin, n = begin, end - begin
        self.o, self.h, self.l, self.c = (np.full(n, np.nan) for _ in range(4))
        at = m[:, 0].astype(int) - begin
        ok = (at >= 0) & (at < n)
        for into, column in zip((self.o, self.h, self.l, self.c), (1, 2, 3, 4)):
            into[at[ok]] = m[ok, column]
        self.missing = int(np.isnan(self.c).sum())
        seen = np.maximum.accumulate(np.where(np.isnan(self.c), 0, np.arange(n)))
        hole = np.isnan(self.c)
        self.c = self.c[seen]
        for x in (self.o, self.h, self.l):
            x[hole] = self.c[hole]

    def walk(self, candle: int, tf: int, side: int, stop: float, target: float, hold: int, trail: tuple, fixed: bool) -> tuple:
        """(entry minute, entry, exit minute, exit price, reason) of an order decided at the end of `candle`; reason "open" = the data ends first. Percent are fractions here."""
        start = (candle + 1) * tf - self.begin
        if start < 0 or start >= len(self.o):
            return None
        e, level, best = self.o[start], -stop, 0.0
        begin_from, tight_from, tight = trail
        for j in range(hold):
            a, b = start + j * tf, min(start + (j + 1) * tf, len(self.o))
            if a >= len(self.o):
                return start, e, len(self.o) - 1, self.c[-1], "open"
            low, high = (self.l[a:b], self.h[a:b]) if side > 0 else (self.h[a:b], self.l[a:b])
            at_stop, goal = e * (1 + side * level), e * (1 + side * target)
            hit = low <= at_stop if side > 0 else low >= at_stop
            won = (high >= goal if side > 0 else high <= goal) if math.isfinite(target) else np.zeros(b - a, bool)
            i, k = (int(np.argmax(x)) if x.any() else b - a for x in (hit, won))
            if i < b - a and i <= k:
                first = self.o[a + i]
                return start, e, a + i, (min(first, at_stop) if side > 0 else max(first, at_stop)), "sl"
            if k < b - a:
                return start, e, a + k, goal, "tp"
            if not fixed:
                top = (high.max() / e - 1) if side > 0 else (1 - high.min() / e)
                if top > best:
                    best = top
                    if best >= begin_from * stop:
                        level = max(level, best - stop * (tight if tight_from and best >= tight_from * stop else 1.0))
                        now = self.c[b - 1]                                  # the stop this candle made already lies beyond its close: the venue closes at the next price
                        if side * (now / e - 1) <= level and b < len(self.o) and j + 1 < hold:
                            return start, e, b, self.o[b], "sl"
        b = start + hold * tf
        return (start, e, b, self.o[b], "time") if b < len(self.o) else (start, e, len(self.o) - 1, self.c[-1], "open")


    def reaches(self, a: int, b: int, side: int, price: float) -> int:
        """The first minute of a..b (without b, where the order itself has left) that touches a resting target, -1 = none."""
        hit = self.h[a:b] >= price if side > 0 else self.l[a:b] <= price
        return a + int(np.argmax(hit)) if hit.any() else -1


def figures(rows: list, curve: np.ndarray, a: int, b: int) -> dict:
    """rows: (exit minute, net x volume, orders) of what closed inside the minutes a..b; curve: the marked account."""
    rows = [r for r in rows if a <= r[0] < b]
    net = np.array([r[1] for r in rows])
    if not len(rows):
        return {"orders": 0}
    loss, when = float(-net[net < 0].sum()), np.array([r[0] for r in rows])
    by, day = (np.bincount((when - a) // k, net) for k in (60, 1440))
    used, lived = (np.bincount((when - a) // k) > 0 for k in (60, 1440))
    part = curve[a:b] - (curve[a - 1] if a else 0.0)
    fall = float((np.maximum.accumulate(np.r_[0.0, part]) - np.r_[0.0, part]).max())
    return {"orders": int(sum(r[2] for r in rows)), "pf": round(float(net[net > 0].sum()) / loss, 3) if loss else None, "net": round(100 * float(net.sum()), 1), "drawdown": round(100 * fall, 1),
            "netPerDrawdown": round(float(net.sum()) / fall, 2) if fall else None, "wins": round(100 * float(np.mean(net > 0)), 1), "hours": int(used.sum()), "positiveHours": round(100 * float(np.mean(by[used] > 0)), 1),
            "days": int(lived.sum()), "positiveDays": round(100 * float(np.mean(day[lived] > 0)), 1)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--minutes", required=True)
    ap.add_argument("--history", required=True)
    ap.add_argument("--overlay", default="bingx-x02", help="a connection of this repository, or a file that holds `hourSets`")
    ap.add_argument("--tf", type=int, default=60)
    ap.add_argument("--days", type=int, default=21, help="how many of the newest days are counted, at most 92")
    ap.add_argument("--blocks", type=int, default=21, help="also print stretches of so many days, the newest last")
    ap.add_argument("--symbols", type=int, default=30)
    ap.add_argument("--skip", type=float, default=0, help="leave the newest days out (what a setting is chosen on must not hold them)")
    ap.add_argument("--code", default=os.path.join(HERE, "..", "server", "pulse"))
    ap.add_argument("--out")
    args = ap.parse_args()
    if not 1 <= args.days <= MOST_DAYS:
        ap.error("--days: 1 - 92 (owner: three weeks as a rule, at most three months)")
    sys.path.insert(0, os.path.abspath(args.code))
    import hour_book as hb
    path = args.overlay if os.path.exists(args.overlay) else os.path.join(HERE, "..", "server", "pulse", f"overlay-{args.overlay}.json")
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)["hourSets"]
    config = {k: v for k, v in raw.items() if k != "frames"} if args.tf == 60 else next(x for x in raw["frames"] if x.get("tf") == args.tf)
    names = sorted(n[:-4] for n in os.listdir(args.minutes) if n.endswith(".npy"))
    if os.path.exists(os.path.join(args.minutes, "meta.json")):
        with open(os.path.join(args.minutes, "meta.json"), encoding="utf-8") as f:
            names = [n for n in json.load(f)["symbols"] if n in names]
    names, tf = names[:args.symbols], args.tf
    minutes = {n: np.load(os.path.join(args.minutes, n + ".npy")) for n in names}
    end = int(min(m[-1, 0] for m in minutes.values()) + 1 - args.skip * 1440) // tf * tf
    begin = (end - args.days * 1440) // tf * tf
    grid, history, other = {}, {}, 0
    for n, m in minutes.items():
        m = m[m[:, 0] < end]
        own = candles(m, tf)
        past = completed(os.path.join(args.history, f"{n}.{label(tf)}"))
        both = {int(r[0]): r for r in past}
        other += sum(int(r[0]) in both and max(abs(both[int(r[0])][1:5] / r[1:5] - 1)) > 1e-6 for r in own)
        rows = {int(r[0]): [int(r[0]), *map(float, r[1:])] for r in (*past, *own) if r[0] < end // tf}
        history[n] = [rows[k] for k in sorted(rows)]
        grid[n] = Minutes(m, begin, end)
    book = hb.HourBook({**config, "enabled": True, **({"tf": tf} if tf != 60 else {})})
    began = time.time()
    _, closed = hb.replay(book, history)
    opened = [(i, s, row) for s, rows in book._open.items() for i, row in rows.items() if row.volume]          # still open at the end: marked, not counted as closed
    took = time.time() - began
    first, cost = begin // tf, book.cost
    walks, parts, differ, curves, weigh, table = {}, {}, 0, {}, {}, []

    def walk(s, symbol, entry):
        fixed = bool(s.step)
        key = (symbol, s.side, s.stop, s.target if fixed else 0.0, s.hold, entry)
        if key not in walks:
            far = s.target / 100 if fixed else book.target[s.side]
            walks[key] = grid[symbol].walk(entry, tf, s.side, s.stop / 100, far, s.hold, book.trails(s.stop), fixed)
        return key, walks[key]

    def note(names_, minute, net, count):
        for name in names_:
            parts.setdefault(name, []).append((minute, net, count))

    def mark(groups, key, got, weight, since=None, price=None):
        symbol, side = key[0], key[1]
        a, e, b, x, _ = got
        a, e = (a if since is None else since), (e if price is None else price)
        for name in groups:
            w = weigh.setdefault(name, {})
            w[symbol, side, a, e, b, x] = w.get((symbol, side, a, e, b, x), 0.0) + weight
    rows = [(r.set_i, r.symbol, r.entry_hour, r.volume, r.raised, r.sizes, r.add, r.add_hour, r.net, [x[1::2] for x in getattr(r, "dca", ())]) for r in closed if r.volume and r.entry_hour >= first]
    rows += [(i, s, r.entry_hour, r.volume, r.raised, tuple((0, at, 0.0, much) for _, at, much in r.sizes), r.add or None, r.add_hour, None, [(at, much) for _, at, much in getattr(r, "downs", ())]) for i, s, r in opened if r.entry_hour >= first]
    for i, symbol, entry, volume, raised, sizes, add, add_at, said, downs in rows:
        s = book.sets[i]
        key, got = walk(s, symbol, entry)
        if got is None:
            continue
        a, e, b, x, reason = got
        size = book.share_of(i) * volume
        kind = hb.ALL_SIGNALS[s.signal][0]
        groups = ("all", hb.GROUPS[s.group], "long" if s.side > 0 else "short", f"{hb.GROUPS[s.group]} {s.range}".strip() + " type" if s.range else "plain type", f"source {kind}", f"symbol {symbol}", f"stop {s.stop:g}", *((f"step {s.step}",) if s.step else ()))
        main_ = groups[:2]
        half = None if s.step or hasattr(book, "entire_of") and book.entire_of(i) else getattr(book, "half", None)
        def legs(since, price, weight, gains, part):
            """(exit minute, exit price, weight): each part rests at its gain from the minute after its entry and leaves there if the order is still open; what is left goes with the order."""
            out, left = [], weight
            for gain in gains:
                goal = price * (1 + s.side * gain * s.stop / 100)
                t = grid[symbol].reaches(since, b, s.side, goal)
                if t >= 0:
                    out.append((t, goal, weight * part))
                    left -= weight * part
            return [*out, (b, x, left)]
        net = 0.0
        for t, price, w in legs(a, e, 1.0, half[0], half[1]) if half else [(b, x, 1.0)]:
            one = s.side * (price / e - 1) - cost
            net += w * one
            mark(main_, (symbol, s.side), (a, e, t, price, ""), size * (1 + raised) * w)
            if t < b or reason != "open":                             # what left before the data ends is booked in its minute
                note(groups, t, one * w * size * (1 + raised), volume if t == b else 0)
                note(("no raises, no adds",), t, one * w * size, volume if t == b else 0)
        if reason != "open":
            differ += said is not None and abs(net - said) > 0.0005
            table.append((entry, symbol, s.id, a + begin, round(float(e), 10), b + begin, round(float(x), 10), reason, round(net, 6), size * (1 + raised), said))
        more = [(at, much, "Block adds") for _, at, _, much in sizes if much] + ([(add_at, book.block[1], "Block adds")] if add is not None and book.block[1] else []) + [(at, much, "DCA adds") for at, much in downs if much]
        for at, much, what in more:
            m0 = (at + 1) * tf - begin
            if m0 < b:
                price = grid[symbol].o[m0]
                for t, out_, w in legs(m0, price, much, (half[2],), half[3]) if half and half[2] and what == "Block adds" else [(b, x, much)]:
                    mark(main_, (symbol, s.side), (m0, price, t, out_, ""), size * w)
                    if t < b or reason != "open":
                        note((*groups, what), t, (s.side * (out_ / price - 1) - cost) * size * w, 0)
    for name, w in weigh.items():
        curve, done = np.zeros(end - begin), np.zeros(end - begin + 1)
        for (symbol, side, a, e, b, x), weight in w.items():
            curve[a:b] += weight * (side * (grid[symbol].c[a:b] / e - 1) - cost)
            done[b] += weight * (side * (x / e - 1) - cost)
        curves[name] = curve + np.cumsum(done)[:-1]
    flat = np.zeros(end - begin)
    def told(a, b):
        out = {}
        for name, r in sorted(parts.items()):
            out[name] = figures(r, curves.get(name, flat), a, b)
            if name not in curves:
                for k in ("drawdown", "netPerDrawdown"):
                    out[name].pop(k, None)
        return out
    spans = [(max(0, end - begin - (k + 1) * args.blocks * 1440), end - begin - k * args.blocks * 1440) for k in range(max(1, args.days // args.blocks))][::-1]
    day = lambda m: str(np.datetime64(int(m + begin), "m"))
    out = {"tf": tf, "overlay": args.overlay, "from": day(0), "to": day(end - begin), "symbols": names, "sets": len(book.sets), "bookSeconds": round(took, 1), "orders": len(table), "bookDiffers": differ,
           "missingMinutes": sum(g.missing for g in grid.values()), "candlesUnlikeTheEngines": other, "stillOpen": sum(1 for r in rows if r[8] is None),
           "whole": told(0, end - begin), "blocks": [{"from": day(a), "to": day(b), **told(a, b)} for a, b in spans], "autoPf": book.report().get("autoPf")}
    print(f"{args.overlay} tf {tf}: {out['from']} - {out['to']}, {len(names)} coins, {len(book.sets)} Sets, {out['orders']} orders, {differ} over 0.05 % from the book, minutes missing {out['missingMinutes']}, candles unlike the engine's {other}")
    for name in ("all", "no raises, no adds", "Block adds", "DCA adds", *hb.GROUPS, "long", "short"):
        if name in parts:
            print(f"  {name:20s}" + " | ".join(" ".join(str(x.get(name, {}).get(k, "-")) for k in ("orders", "pf", "net", "drawdown", "positiveHours", "positiveDays")) for x in (out["whole"], *out["blocks"])))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({**out, "rows": table}, f, default=lambda x: x.item())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
