#!/usr/bin/env python3
"""Compare Exec End / Pause / Next, Axis and Block settings on cached
evaluations (no re-scoring): pick on the first cache, confirm on the rest.

  tune_lanes.py DATA_DIR TUNE.pkl CONFIRM.pkl... --symbols 120 [--set k=json]
"""
from __future__ import annotations

import argparse
import pickle
from dataclasses import replace
from multiprocessing import Pool

import data
import portfolio as P
import core_engine as ce

H = 3_600_000
ALL = [(w, p, n) for w in (3, 5, 10, 20) for p in (0, 2) for n in (1, 3)]
VARIANTS = {
    "no lanes": {},
    **{f"End {w}": {"exec_end": ((w, 0, 1),)} for w in (3, 5, 10, 20, 40)},
    "End 10 floor 1.3": {"exec_end": ((10, 0, 1),), "exec_min_pf": 1.3},
    "End 5 Pause 2": {"exec_end": ((5, 2, 1),)},
    "End 5 Pause 5": {"exec_end": ((5, 5, 1),)},
    "End 5 Next 3": {"exec_end": ((5, 0, 3),)},
    "End 5 Next 8": {"exec_end": ((5, 0, 8),)},
    "End 10 Pause 2 Next 3": {"exec_end": ((10, 2, 3),)},
    "16 lanes, any open": {"exec_end": tuple(ALL)},
    "16 lanes, volume up to 4": {"exec_end": tuple(ALL), "exec_volume_max": 4},
    "End 10, no Axis": {"exec_end": ((10, 0, 1),), "axis_enabled": False},
    "End 10, Block gate 2": {"exec_end": ((10, 0, 1),), "block_min_gate": 2},
}
_EV: dict = {}
_BASE = None


def stats(rows) -> dict:
    w = [r["net"] * (r["mult"] if r.get("weigh") else 1.0) for r in rows]
    up, dn = sum(x for x in w if x > 0), -sum(x for x in w if x < 0)
    hours: dict = {}
    for r, v in zip(rows, w):
        hours[r["exit"] // H] = hours.get(r["exit"] // H, 0.0) + v
    return {"n": len(w), "pf": up / dn if dn else (99.0 if up else 0.0), "net": 100 * sum(w),
            "green": sum(1 for v in hours.values() if v > 0), "hours": len(hours)}


def line(m: dict) -> str:
    return f"n={m['n']:6d} pf={m['pf']:5.3f} net={m['net']:+8.1f} green={m['green']:3d}/{m['hours']:<3d}"


def one(name: str):
    cfg = replace(_BASE, **VARIANTS[name])
    rows = P.run(cfg, _EV, H)
    ts = sorted(_EV)
    rows = [r for r in rows if ts[0] <= r["exit"] < ts[-1] + H]
    vol = [{**r, "weigh": True} for r in rows]
    return name, stats(rows), stats([r for r in rows if r["step"] <= 6]), stats(vol)


def main() -> None:
    global _EV, _BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("caches", nargs="+")
    ap.add_argument("--symbols", type=int, default=120)
    ap.add_argument("--set", action="append")
    a = ap.parse_args()
    P._BARS.update(data.load(a.data, a.symbols))
    _BASE = ce.CoreConfig.from_overlay(P.parse_overrides(a.set))
    for path in a.caches:
        with open(path, "rb") as f:
            _EV = pickle.load(f)
        print(f"===== {path.split('/')[-1]}  (all steps | steps 1-6 | with volume)")
        with Pool(4) as pool:
            for name, m, low, vol in pool.map(one, list(VARIANTS)):
                print(f"{name:26s} {line(m)} | low {line(low)} | vol pf={vol['pf']:.3f}", flush=True)


if __name__ == "__main__":
    main()
