#!/usr/bin/env python3
"""Pooled PF of every Set (stream x exit config) over all symbols, train vs test.

Usage: pooled.py DATA_DIR OUT.npz [--symbols 80] [--test-days 14]
"""
from __future__ import annotations

import argparse
import time
from multiprocessing import Pool

import numpy as np

import data
import strategy_core as sc

STEPS = (1, 2, 4, 6, 11, 21, 40)
RATIOS = (0.6, 1.0, 1.5, 2.5)
_BARS: dict = {}


def specs(lane: int):
    return sc.exit_grid(lane, STEPS, RATIOS)


def one_symbol(args):
    sym, split_t, cost = args
    bars = _BARS[sym]
    ls = sc.LaneSet(bars)
    streams = sc.all_streams()
    ncfg = len(specs(1))
    # [stream, cfg, period, (n, wins, gp, gl)]
    acc = np.zeros((len(streams), ncfg, 2, 4))
    for si, st in enumerate(streams):
        idx, d = ls.signals(st)
        tr = sc.simulate(bars, idx, d, specs(st.lane), cost=cost)
        if not len(tr):
            continue
        net = tr["ret"].astype(np.float64) - cost
        per = (bars.t[tr["entry_i"]] >= split_t).astype(np.int64)
        key = tr["cfg"] * 2 + per
        size = ncfg * 2
        for k, w in enumerate((np.ones_like(net), (net > 0).astype(float), np.maximum(net, 0), np.maximum(-net, 0))):
            acc[si, :, :, k] = np.bincount(key, weights=w, minlength=size).reshape(ncfg, 2)
    return acc


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("out")
    ap.add_argument("--symbols", type=int, default=80)
    ap.add_argument("--test-days", type=float, default=14)
    ap.add_argument("--cost", type=float, default=sc.COST_DEFAULT)
    a = ap.parse_args()
    _BARS.update(data.load(a.data, a.symbols))
    end = max(int(b.t[-1]) for b in _BARS.values())
    split = end - int(a.test_days * 86_400_000)
    t0 = time.time()
    with Pool(4) as pool:
        total = sum(pool.imap_unordered(one_symbol, [(s, split, a.cost) for s in _BARS]))
    np.savez_compressed(a.out, acc=total, streams=[s.id for s in sc.all_streams()],
                        cfgs=[s.id for s in specs(1)], cost=a.cost)
    print(f"{len(_BARS)} symbols in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
