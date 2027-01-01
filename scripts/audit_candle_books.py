#!/usr/bin/env python3
"""Second reading of a candle-book replay: every executed order (or an even sample of --sample) is walked again on the raw candles by the written rules, without the book's code.

Rules: entry at the close of its candle; then per candle, first the stop (a gap fills at the open), then the target, then the hold time at the close; the stop of a trailing order moves only after the
candle, stands still until the order was `from` stop distances ahead and follows at `tight` of the distance from `tightFrom` on. Also checked: the entry price is that candle's close, no second order
of a Set and coin while one is open, and net = gross - one cost.

usage: audit_candle_books.py --data DIR --config OVERLAY --in h60.pkl [--sample 20000]"""
import argparse
import collections
import json
import os
import pickle
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from candle_books_sim import BEFORE, load  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--data", required=True)
ap.add_argument("--config", required=True)
ap.add_argument("--in", dest="inp", required=True)
ap.add_argument("--sample", type=int, default=20000)
a = ap.parse_args()
raw = pickle.load(open(a.inp, "rb"))
tf, cost = raw["tf"], raw["cost"] / 100
whole = json.load(open(a.config))["hourSets"]
cfg = whole if tf == 60 else next(f for f in whole["frames"] if f["tf"] == tf)
trail = cfg.get("trail") or {}
micro = (cfg.get("micro") or {}).get("trail", {"from": 1, "tightFrom": 3, "tight": 0.5})      # the micro orders have a trail of their own, and this one when nothing is set
done = [r for r in raw["rows"] if r[9] and r[3]]
pick = done[::max(1, len(done) // a.sample)]
candles = {}
wrong, why = collections.Counter(), []
for i, symbol, entry, close, price, out, net, _, reason, *_ in pick:
    if symbol not in candles:
        x, v, _ = load(a.data, symbol, tf, raw["start"] - BEFORE[tf] * 1440, raw["end"])
        candles[symbol] = x, v.tolist()
    x, v = candles[symbol]
    _, pack, group, _, side, stop, step, _, _, _, _ = raw["sets"][i]
    at = int(entry // tf) - 1 - x
    if abs(v[at][3] / price - 1) > 1e-12:
        wrong["entry price"] += 1
        continue
    stop /= 100
    target = (step * 0.1 + raw["cost"]) / 100 if step else (1.0 if side > 0 else 0.5)
    last = int(close // tf) - 1 - x
    best, level, got = 0.0, -stop, None
    for k in range(at + 1, last + 2):
        if k >= len(v):
            break
        o, h, l, c, _ = v[k]
        low, high, start = ((l, h, o) if side > 0 else (h, l, o))
        worst, top = side * (low / price - 1), side * (high / price - 1)
        if worst <= level:
            got = k, min(level, side * (start / price - 1)), "sl"
        elif top >= target:
            got = k, target, "tp"
        elif reason == "time" and k == last:                          # the hold of a Set is its own setting: only that it ends at that candle's close is checked
            got = k, side * (c / price - 1), "time"
        if got:
            break
        best = max(best, top)
        if not step:
            rule = micro if group == "micro" else trail
            start_at, far, tight = rule.get("from", 0), rule.get("tightFrom", 0), rule.get("tight", 1)
            if best >= start_at * stop:
                level = max(level, best - stop * (tight if far and best >= far * stop else 1.0))
    if got is None or got[0] != last or got[2] != reason or abs(got[1] - cost - net) > 1e-9:
        wrong["exit"] += 1
        why.append((raw["sets"][i][0], symbol, entry, close, reason, round(net, 6), got and (got[0] + x + 1) * tf, got and round(got[1] - cost, 6), got and got[2]))
print(f"{tf}m {raw['config']}: {len(pick)} of {len(done)} executed orders walked again, differing: {dict(wrong) or 0}; orders a Set opened on a coin it still held: {raw['twice']}")
for w in why[:6]:
    print("  ", w)
sys.exit(1 if wrong or raw['twice'] else 0)
