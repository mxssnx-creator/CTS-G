#!/usr/bin/env python3
"""Replays one candle book (server/pulse/hour_book.py) with the settings of an overlay and keeps every order opened inside a window.

The book reads its pre-history first (as the live engine does at a start: two years of hours, 120 days of 30-minute, 35 days of 5-minute, 14 days of 1-minute candles); only orders opened inside the
window are kept, whenever they close, and those open at the end are kept with their state. DIR comes from fetch_candle_books.py. 5-minute candles are built from the 1-minute ones.

Output (pickle): sets, config, paths, per path and stage the paper figures, `paper` = per (Set, deepest stage) the closed orders, gains and losses (the 1-minute book closes some 350,000 paper orders
a day, too many to keep), and one row per executed order:
(set, symbol, entry minute, exit minute, entry price, exit price, net, deepest stage, reason, volume, raised, add price, add minute, add net, agreed,
 size share, of it -Overall, of it Relate, of it Axis, Block sizes made); exit minute 0 = open at the end. A Block size is (stop distances in favour, price, minute, net per volume, volume).

`--tf -10` is the 10-second book: `--data` is then the folder of scripts/flash_replay.py (one array a coin and month), `--months` what it reads (the first ones only warm the windows), and the
figures of what the venue would take (`flash_replay.as_live`) are kept as `live`.

usage: candle_books_sim.py --data DIR --config server/pulse/overlay-bingx-x02.json --tf 60 --out h60.pkl [--start 2026-12-18 --end 2027-01-01] [--until DAYS]"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import pickle
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "pulse"))
import hour_book as hb  # noqa: E402

BEFORE = {60: 730, 30: 120, 5: 35, 1: 14}       # days of candles the live book reads before its first entry (hour_live.FRAME_HISTORY)


def load(folder, symbol, tf, since, end):
    """(first candle, n x 5) without holes; a missing candle stands still at the close before it."""
    rows = np.load(os.path.join(folder, str(60 if tf == 60 else 30 if tf == 30 else 1), symbol + ".npy"))
    rows = rows[(rows[:, 0] >= since) & (rows[:, 0] < end)]
    if not len(rows):
        return None
    key = (rows[:, 0] // tf).astype(int)
    first = np.flatnonzero(np.r_[True, np.diff(key) > 0])
    last = np.r_[first[1:], len(key)] - 1
    x = np.stack([rows[first, 1], np.maximum.reduceat(rows[:, 2], first), np.minimum.reduceat(rows[:, 3], first), rows[last, 4], np.add.reduceat(rows[:, 5], first)], axis=1)
    at = key[first] - key[0]
    where = np.searchsorted(at, np.arange(at[-1] + 1), side="right") - 1
    full = x[where]
    hole = at[where] != np.arange(at[-1] + 1)
    full[hole, :3] = full[hole, 3:4]
    full[hole, 4] = 0
    return int(key[0]), full, int(hole.sum())


COUNTED = ("sized", "axed", "backed", "relating", "added", "partial")      # a book's running sums over what its strategies followed and raised


def counters(book):
    return {k: [list(r) for r in v] if v and isinstance(v[0], list) else list(v) for k in COUNTED for v in (getattr(book, k, None),) if isinstance(v, list)}


def since(now, before):
    """The sums of `now` less those of `before`, row by row."""
    return {k: [[a - b for a, b in zip(r, q)] for r, q in zip(v, before[k])] if v and isinstance(v[0], list) else [a - b for a, b in zip(v, before[k])] for k, v in now.items()}


class Capture:
    """Reads along with a book: every order that opened, what -Overall added to its volume (an order keeps only the sum of what raised it), and the book's sums as the window began."""

    def __init__(self, book, start):
        self.open, self.asked, self.before = {}, {}, None
        step, raising = book.step, book._raise

        def _raise(i, symbol):
            blocks, more = raising(i, symbol)
            self.asked[i, symbol] = more
            return blocks, more

        def _step(hour, candles, enter=None):
            if self.before is None and (hour + 1) * book.sec / 60 >= start:
                self.before = counters(book)
            self.asked.clear()
            opened, closed = step(hour, candles, enter)
            for o in opened:
                self.open[o.set_i, o.symbol, o.entry_hour] = (o, self.asked.get((o.set_i, o.symbol), 0.0) if o.raised else 0.0,
                                                              bool(book.agree and o.volume and book.agreed.get((o.symbol, book.sets[o.set_i].side, book.sets[o.set_i].stop, book.sets[o.set_i].target, o.entry_hour))))
            return opened, closed

        book.step, book._raise = _step, _raise


def minute_of(book, candle):
    """The minute candle `candle` closes at: a whole number on candle books, a fraction on 10-second ones."""
    return (candle + 1) * book.sec // 60 if not book.sec % 60 else (candle + 1) * book.sec / 60


def row_of(book, o, over, agreed, exit_hour, price, net, reason, volume, raised, add_net, mark=None):
    """One executed order; `mark` is the price an order still open is valued at."""
    side, minutes = book.sets[o.set_i].side, lambda c: minute_of(book, c)
    axis = o.partial if raised else 0.0
    sizes = []
    for x, (at_price, at, much) in zip(book.sizes[0] if book.sizes else (), o.sizes):
        if much:
            end = mark if mark is not None else price
            sizes.append((x, at_price, minutes(at), side * (end / at_price - 1) - book.cost, much))
    return (o.set_i, o.symbol, minutes(o.entry_hour), 0 if mark is not None else minutes(exit_hour), o.entry, price, net, max(o.levels), reason, volume, raised,
            o.add, minutes(o.add_hour) if o.add else 0, add_net, agreed, book.share_of(o.set_i), over, raised - over - axis, axis, sizes)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--tf", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cost", type=float, default=0.12, help="percent per order, round trip, slippage allowance included")
    ap.add_argument("--until", type=float, default=0, help="stop after so many days of the window (timing runs)")
    ap.add_argument("--start", default="", help="first day of the window (default: the one of universe.json)")
    ap.add_argument("--end", default="", help="the day after the window")
    ap.add_argument("--months", default="202609,202610,202611,202612", help="--tf -10: the months it reads")
    a = ap.parse_args()
    meta = json.load(open(os.path.join(a.data, "universe.json"))) if a.tf > 0 else {}
    start, end = (calendar.timegm(time.strptime(getattr(a, k) or meta[k], "%Y-%m-%d")) // 60 for k in ("start", "end"))
    if a.until:
        end = start + int(a.until * 1440)
    whole = json.load(open(a.config))["hourSets"]
    tf = a.tf
    cfg = {k: v for k, v in whole.items() if k != "frames"} if tf == 60 else next(f for f in whole["frames"] if hb.frame_of(f["tf"]) == tf)
    book, t0 = hb.HourBook({**cfg, "enabled": True, "tf": "10s" if tf == -10 else tf}, a.cost / 100), time.time()
    got = Capture(book, start)
    sizes = [len(p) for p in book.paths]
    stages = [[[0, 0.0, 0.0] for _ in range(n + 1)] for n in sizes]      # per path: orders and gains, losses of each stage inside the window; the last = executed
    rows, paper, twice, holds = [], {}, [0], set()                       # twice: a Set opened a coin it still held (must stay 0)
    minutes = lambda c: minute_of(book, c)

    def take(opened, closed):
        for o in opened:
            if minutes(o.entry_hour) >= start:
                twice[0] += (o.symbol, o.set_i) in holds
                holds.add((o.symbol, o.set_i))
        for r in closed:
            found = got.open.pop((r.set_i, r.symbol, r.entry_hour), None)
            if found is None or not start <= minutes(r.entry_hour) < end:
                continue
            o, over, agreed = found
            holds.discard((r.symbol, r.set_i))
            deep = max(o.levels)
            t = paper.setdefault((r.set_i, deep), [0, 0.0, 0.0])
            t[0] += 1
            t[1 if r.net > 0 else 2] += abs(r.net)
            if r.volume:
                price = o.entry * (1 + book.sets[r.set_i].side * (r.net + book.cost))
                rows.append(row_of(book, o, over, agreed, r.exit_hour, price, r.net, r.reason, r.volume, r.raised, r.add))
            up, down = max(r.net, 0.0), max(-r.net, 0.0)
            for k, done in enumerate(o.levels):
                for level in range(min(done, sizes[k]) + 1) if done >= 0 else ():
                    if level == sizes[k] and not r.volume:
                        break
                    t = stages[k][level]
                    t[0] += 1
                    t[1] += up
                    t[2] += down

    data, holes, live, last, history = {}, 0, None, {}, {}
    if tf == -10:
        import flash_replay as fr
        months = a.months.split(",")
        _, opened, closed = fr.run(a.data, months, cfg, book=book, log=print)
        take(opened, closed)
        live = fr.as_live(book, [r for r in closed if start <= minutes(r.entry_hour) < end])
        for r in closed:                                                 # what the book executed in every month it read, as opened
            if r.volume:
                t = history.setdefault(time.strftime("%Y-%m", time.gmtime(minutes(r.entry_hour) * 60)), [0, 0.0, 0.0])
                t[0] += 1
                t[1 if r.net > 0 else 2] += abs(r.net) * r.volume * (1 + r.raised) * book.share_of(r.set_i)
        names = sorted({f.split("-")[0] + "-USDT" for f in os.listdir(a.data) if f.endswith(".npy")})
        for o, over, agreed in got.open.values():                        # open when the recording ends: its last price
            tape = fr.Tape(a.data, o.symbol, months)
            stop = fr.span(months[-1])[0] + fr.span(months[-1])[1]
            closes = tape.read(stop - 8640, stop)[:, 3]
            last[o.symbol] = float(closes[np.isfinite(closes)][-1])
        meta = {"symbols": names}
    else:
        for s in meta["symbols"]:
            loaded = load(a.data, s, tf, start - BEFORE[tf] * 1440, end)
            if loaded:
                data[s] = loaded[:2]
                holes += loaded[2]
        first, stop, said = min(x for x, _ in data.values()), end // tf, 0
        for base in range(first, stop, 1000):
            part = {s: (max(x, base), v[max(0, base - x):max(0, base + 1000 - x)].tolist()) for s, (x, v) in data.items()}
            for c in range(base, min(stop, base + 1000)):
                take(*book.step(c, {s: v[c - x] for s, (x, v) in part.items() if x <= c < x + len(v)}))
            if time.time() - said > 30:
                said = time.time()
                print(f"{tf}m {time.strftime('%m-%d %H:%M', time.gmtime(min(stop, base + 1000) * tf * 60))} executed {len(rows)} {said - t0:.0f}s", flush=True)
        last = {s: float(v[1][-1, 3]) for s, v in data.items()}
    for o, over, agreed in got.open.values():                            # open at the end: marked at the last close
        if not o.volume or not start <= minutes(o.entry_hour) < end:
            continue
        s, price = book.sets[o.set_i], last[o.symbol]
        net = s.side * (price / o.entry - 1) - book.cost
        rows.append(row_of(book, o, over, agreed, 0, price, net, "open", o.volume, o.raised, s.side * (price / o.add - 1) - book.cost if o.add else None, mark=price))
    window = since(counters(book), got.before or counters(book))
    names_of = {"axis": list(book.axis[0]) if book.axis else [], "lengths": list(book.axis[2]) if book.axis else [], "back": [(n, a) for n in book.back[4] for a in book.back[0]] if book.back else [],
                "raise": {"overall": sorted({x for rule in book.overall if rule for x in rule[2]}), "axis": list(book.axis[1]) if book.axis else [], "relate": bool(book.back and book.back[9])}}
    sets = [(s.id, s.pack, hb.GROUPS[s.group], s.range, s.side, s.stop, s.step, s.ratio, s.volume, s.fade, book.paper[i]) for i, s in enumerate(book.sets)]
    flags = {"relate": any(book.relate) or bool(book.back), "overall": any(book.overall), "axis": bool(book.axis), "sizes": list(book.sizes[0]) if book.sizes else [], "bundle": book.bundle}
    out = {"tf": tf, "config": os.path.basename(a.config), "start": start, "end": end, "cost": a.cost, "symbols": sorted(meta["symbols"]) if tf == -10 else sorted(data), "holes": holes, "sets": sets,
           "paths": book.paths, "uses": {" ".join(filter(None, book._parts[p])): book._uses[p] for p in sorted(set(book.part))}, "stages": stages, "block": book.block, "agree": book.agree, "flags": flags, "window": window, "names": names_of,
           "live": live, "history": history, "paper": paper, "twice": twice[0], "rows": rows, "seconds": time.time() - t0}
    with open(a.out, "wb") as fh:
        pickle.dump(out, fh, protocol=pickle.HIGHEST_PROTOCOL)
    done = [r for r in rows if r[3]]
    gain, loss = sum(r[6] * r[9] for r in done if r[6] > 0), -sum(r[6] * r[9] for r in done if r[6] < 0)
    print(f"{tf} {out['config']}: {len(sets)} Sets, {len(sizes)} paths, {sum(t[0] for t in paper.values())} orders ({len(done)} executed, volume {sum(r[9] for r in done)}), PF by volume {gain / loss if loss else 0:.3f}, "
          f"{holes} missing candles, {twice[0]} opened twice, {out['seconds']:.0f}s", flush=True)


if __name__ == "__main__":
    main()
