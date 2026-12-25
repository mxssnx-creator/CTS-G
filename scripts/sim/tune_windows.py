#!/usr/bin/env python3
"""Compare evaluation windows / stages on several separate test windows.

  tune_windows.py DATA_DIR CACHE_DIR VARIANTS.json --symbols 120 --days 4 --ends 4,8
VARIANTS.json: {name: {CoreConfig field: value}}
"""
from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import replace

import data
import portfolio as P
import core_engine as ce

H = 3_600_000


def line(rows):
    w = [r["net"] for r in rows]
    up, dn = sum(x for x in w if x > 0), -sum(x for x in w if x < 0)
    hours: dict = {}
    for r in rows:
        hours[r["exit"] // H] = hours.get(r["exit"] // H, 0.0) + r["net"]
    return (f"n={len(w):6d} pf={up / dn if dn else 99:.3f} net={100 * sum(w):+9.1f} "
            f"green={sum(1 for v in hours.values() if v > 0)}/{len(hours)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("cache")
    ap.add_argument("variants")
    ap.add_argument("--symbols", type=int, default=120)
    ap.add_argument("--days", type=float, default=4)
    ap.add_argument("--ends", default="4,8", help="window ends, days before the data ends")
    ap.add_argument("--step-min", type=int, default=60)
    ap.add_argument("--set", action="append")
    ap.add_argument("--trades", help="write the trades of every variant and window here")
    a = ap.parse_args()
    P._BARS.update(data.load(a.data, a.symbols))
    os.makedirs(a.cache, exist_ok=True)
    base = ce.CoreConfig.from_overlay(P.parse_overrides(a.set))
    last = max(int(b.t[-1]) for b in P._BARS.values()) + 60_000
    step = a.step_min * 60_000
    dump = {}
    with open(a.variants) as f:
        variants = json.load(f)
    for name, kw in variants.items():
        kw = {k: tuple(tuple(x) if isinstance(x, list) else x for x in v) if isinstance(v, list) else v for k, v in kw.items()}
        cfg = replace(base, **kw)
        for back in (float(x) for x in a.ends.split(",")):
            end = (last - int(back * 24) * H) // (4 * H) * (4 * H)
            start = end - int(a.days * 24) * H
            t0 = time.time()
            evals = P.evaluations(cfg, list(range(start, end, step)), 4, os.path.join(a.cache, f"{name}-{back:g}.pkl"))
            rows = [r for r in P.run(cfg, evals, step) if start <= r["exit"] < end]
            dump[f"{name}|{back:g}"] = rows
            print(f"{name:28s} end-{back:g}d  {line(rows)}  ({time.time() - t0:.0f}s)", flush=True)
    if a.trades:
        with open(a.trades, "w") as f:
            json.dump(dump, f)


if __name__ == "__main__":
    main()
