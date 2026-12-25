#!/usr/bin/env python3
"""Choose selection floors on the first part of a simulated period and check
them on the rest. Input: the trades written by portfolio.py --out.

  tune.py trades.json [--split 0.6]

Every row printed with "test" was NOT used to choose anything.
"""
from __future__ import annotations

import argparse
import itertools
import json

import numpy as np


def measure(rows) -> dict:
    if not rows:
        return {"n": 0, "pf": 0.0, "net": 0.0, "avg": 0.0, "green": 0.0}
    w = np.array([r["net"] * r["mult"] for r in rows])
    hours: dict = {}
    for r, v in zip(rows, w):
        hours[r["exit"] // 3_600_000] = hours.get(r["exit"] // 3_600_000, 0.0) + v
    gl = float(-w[w < 0].sum())
    return {"n": len(rows), "pf": float(w[w > 0].sum()) / gl if gl else 99.0, "net": float(w.sum()) * 100,
            "avg": float(w.mean()) * 100, "green": sum(1 for v in hours.values() if v > 0) / len(hours) * 100}


def fmt(m: dict) -> str:
    return f"n={m['n']:>6} PF={m['pf']:4.2f} net={m['net']:+9.2f}% /tr={m['avg']:+.3f}% greenH={m['green']:3.0f}%"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("trades")
    ap.add_argument("--split", type=float, default=0.6)
    ap.add_argument("--min-trades", type=int, default=150)
    a = ap.parse_args()
    rows = json.load(open(a.trades))
    t0, t1 = min(r["entry"] for r in rows), max(r["entry"] for r in rows)
    cut = t0 + (t1 - t0) * a.split
    train = [r for r in rows if r["entry"] < cut]
    test = [r for r in rows if r["entry"] >= cut]
    print("all      train", fmt(measure(train)), "\n         test ", fmt(measure(test)))
    for key in ("range", "lane", "mode", "ind", "step", "level"):
        print(f"\nby {key}:")
        for v in sorted({r[key] for r in rows}):
            a_, b_ = measure([r for r in train if r[key] == v]), measure([r for r in test if r[key] == v])
            print(f"  {str(v):<16} train {fmt(a_)} | test {fmt(b_)}")
    print("\nfloors chosen on train (per range), then applied to test:")
    for name in sorted({r["range"] for r in rows}):
        tr = [r for r in train if r["range"] == name]
        best = None
        for pf, green, lastn in itertools.product((1.1, 1.2, 1.35, 1.5, 1.75, 2.0, 2.5),
                                                  (0.5, 0.6, 0.7, 0.8), (1.05, 1.15, 1.3, 1.5)):
            m = measure([r for r in tr if r["pf_long"] >= pf and r["green"] >= green and r["lastn"] >= lastn])
            if m["n"] >= a.min_trades and (best is None or m["pf"] > best[0]["pf"]):
                best = (m, pf, green, lastn)
        if not best:
            print(f"  {name:<7} too few trades")
            continue
        m, pf, green, lastn = best
        te = measure([r for r in test if r["range"] == name and r["pf_long"] >= pf and r["green"] >= green
                      and r["lastn"] >= lastn])
        print(f"  {name:<7} pf>={pf} green>={green} lastN>={lastn}\n            train {fmt(m)}\n            test  {fmt(te)}")


if __name__ == "__main__":
    main()
