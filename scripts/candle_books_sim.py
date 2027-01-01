#!/usr/bin/env python3
"""Replays one candle book (server/pulse/hour_book.py) with the settings of an overlay and keeps every order opened inside a window.

The book reads its pre-history first (as the live engine does at a start: two years of hours, 120 days of 30-minute, 35 days of 5-minute, 14 days of 1-minute candles); only orders opened inside the
window are kept, whenever they close, and those open at the end are kept with their state. DIR comes from fetch_candle_books.py. 5-minute candles are built from the 1-minute ones.

Output (pickle): sets, config, paths, per path and stage the paper figures, `paper` = per (Set, deepest stage) the closed orders, gains and losses (the 1-minute book closes some 350,000 paper orders
a day, too many to keep), and one row per executed order:
(set, symbol, entry minute, exit minute, entry price, exit price, net, deepest stage, reason, volume, raised, add price, add minute, add net, agreed); exit minute 0 = open at the end.

usage: candle_books_sim.py --data DIR --config server/pulse/overlay-bingx-x02.json --tf 60 --out h60.pkl [--until DAYS]"""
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

BEFORE = {60: 680, 30: 120, 5: 35, 1: 14}       # days of candles the live book reads before its first entry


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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--tf", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cost", type=float, default=0.12, help="percent per order, round trip, slippage allowance included")
    ap.add_argument("--until", type=float, default=0, help="stop after so many days of the window (timing runs)")
    a = ap.parse_args()
    meta = json.load(open(os.path.join(a.data, "universe.json")))
    start, end = (calendar.timegm(time.strptime(meta[k], "%Y-%m-%d")) // 60 for k in ("start", "end"))
    if a.until:
        end = start + int(a.until * 1440)
    whole = json.load(open(a.config))["hourSets"]
    tf = a.tf
    cfg = {k: v for k, v in whole.items() if k != "frames"} if tf == 60 else next(f for f in whole["frames"] if f["tf"] == tf)
    book, t0 = hb.HourBook({**cfg, "enabled": True, "tf": tf}, a.cost / 100), time.time()
    data, holes = {}, 0
    for s in meta["symbols"]:
        got = load(a.data, s, tf, start - BEFORE[tf] * 1440, end)
        if got:
            data[s] = got[:2]
            holes += got[2]
    first, stop = min(x for x, _ in data.values()), end // tf
    sizes = [len(p) for p in book.paths]
    stages = [[[0, 0.0, 0.0] for _ in range(n + 1)] for n in sizes]      # per path: orders and gains, losses of each stage inside the window; the last = executed
    rows, live, said, paper, twice = [], {}, 0, {}, 0                     # twice: a Set opened a coin it still held (must stay 0)
    for base in range(first, stop, 1000):
        part = {s: (max(x, base), v[max(0, base - x):max(0, base + 1000 - x)].tolist()) for s, (x, v) in data.items()}
        for c in range(base, min(stop, base + 1000)):
            opened, closed = book.step(c, {s: v[c - x] for s, (x, v) in part.items() if x <= c < x + len(v)})
            for r in closed:
                got = live.pop((r.symbol, r.set_i), None)
                if got is None:
                    continue
                o, agreed = got
                side, entry = book.sets[r.set_i].side, o.entry
                deep = max(o.levels)
                t = paper.setdefault((r.set_i, deep), [0, 0.0, 0.0])
                t[0] += 1
                t[1 if r.net > 0 else 2] += abs(r.net)
                if r.volume:
                    rows.append((r.set_i, r.symbol, (r.entry_hour + 1) * tf, (r.exit_hour + 1) * tf, entry, entry * (1 + side * (r.net + book.cost)), r.net, deep, r.reason, r.volume, r.raised,
                                 o.add, (o.add_hour + 1) * tf if o.add else 0, r.add, agreed))
                up, down = max(r.net, 0.0), max(-r.net, 0.0)
                for k, done in enumerate(o.levels):
                    for level in range(min(done, sizes[k]) + 1) if done >= 0 else ():
                        if level == sizes[k] and not r.volume:
                            break
                        t = stages[k][level]
                        t[0] += 1
                        t[1] += up
                        t[2] += down
            if (c + 1) * tf >= start:
                for o in opened:
                    s = book.sets[o.set_i]
                    twice += (o.symbol, o.set_i) in live
                    live[o.symbol, o.set_i] = (o, bool(book.agree and o.volume and book.agreed.get((o.symbol, s.side, s.stop, s.target, o.entry_hour))))
        if time.time() - said > 30:
            said = time.time()
            print(f"{tf}m {time.strftime('%m-%d %H:%M', time.gmtime(min(stop, base + 1000) * tf * 60))} executed {len(rows)} {said - t0:.0f}s", flush=True)
    for (symbol, i), (o, agreed) in live.items():                        # open at the end: marked at the last close
        if not o.volume:
            continue
        side, price = book.sets[i].side, float(data[symbol][1][-1, 3])
        rows.append((i, symbol, (o.entry_hour + 1) * tf, 0, o.entry, price, side * (price / o.entry - 1) - book.cost, max(o.levels), "open", o.volume, o.raised, o.add, (o.add_hour + 1) * tf if o.add else 0,
                     side * (price / o.add - 1) - book.cost if o.add else None, agreed))
    sets = [(s.id, s.pack, hb.GROUPS[s.group], s.range, s.side, s.stop, s.step, s.ratio, s.volume, s.fade, book.paper[i]) for i, s in enumerate(book.sets)]
    out = {"tf": tf, "config": os.path.basename(a.config), "start": start, "end": end, "cost": a.cost, "symbols": sorted(data), "holes": holes, "sets": sets, "paths": book.paths,
           "uses": {" ".join(filter(None, book._parts[p])): book._uses[p] for p in sorted(set(book.part))}, "stages": stages, "block": book.block, "agree": book.agree, "paper": paper, "twice": twice, "rows": rows, "seconds": time.time() - t0}
    with open(a.out, "wb") as fh:
        pickle.dump(out, fh, protocol=pickle.HIGHEST_PROTOCOL)
    done = [r for r in rows if r[9] and r[3]]
    gain, loss = sum(r[6] * r[9] for r in done if r[6] > 0), -sum(r[6] * r[9] for r in done if r[6] < 0)
    print(f"{tf}m {out['config']}: {len(sets)} Sets, {len(sizes)} paths, {sum(t[0] for t in paper.values())} orders ({len(done)} executed, volume {sum(r[9] for r in done)}), PF by volume {gain / loss if loss else 0:.3f}, "
          f"{holes} missing candles, {twice} opened twice, {out['seconds']:.0f}s", flush=True)


if __name__ == "__main__":
    main()
