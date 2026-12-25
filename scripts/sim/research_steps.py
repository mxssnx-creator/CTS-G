#!/usr/bin/env python3
"""Which indications pay at TP steps 1-6? Every (indication, lane, rule, side,
exit) pooled over all coins in weekly folds: choose on the first folds, judge on
the later ones, which the choice never saw.

  research_steps.py DATA_DIR OUT.json [--symbols 120] [--train-days 21]
"""
from __future__ import annotations

import argparse
import json
import time
from multiprocessing import Pool

import numpy as np

import data
import strategy_core as sc

DAY = 86_400_000
STEPS = (1, 2, 3, 4, 5, 6)
RATIOS = (1.0, 1.5, 2.5)
_BARS: dict = {}


def specs(lane: int):
    """Fixed TP/SL at every step; trailing A and B from step 5."""
    return [s for s in sc.exit_grid(lane, STEPS, RATIOS, ("off", "a", "b"), 1) if s.trail == "off" or s.step >= 5]


def one(args):
    sym, split, cost, fee = args
    b = _BARS[sym]
    ls = sc.LaneSet(b)
    streams = sc.all_streams()
    ncfg = len(specs(1))
    acc = np.zeros((len(streams), ncfg, 2, 2, 3), np.float64)  # stream, cfg, side, period, (n, gp, gl)
    size = ncfg * 4
    for si, st in enumerate(streams):
        idx, d = ls.signals(st)
        tr = sc.simulate(b, idx, d, specs(st.lane), cost=cost)
        if not len(tr):
            continue
        net = tr["ret"].astype(np.float64) - fee
        key = tr["cfg"] * 4 + (tr["dir"] < 0) * 2 + (b.t[tr["entry_i"]] >= split)
        for k, w in enumerate((np.ones_like(net), np.maximum(net, 0), np.maximum(-net, 0))):
            acc[si, :, :, :, k] = np.bincount(key, weights=w, minlength=size).reshape(ncfg, 2, 2)
    return acc


def pf(gp, gl):
    return float(gp / gl) if gl > 0 else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("out")
    ap.add_argument("--symbols", type=int, default=120)
    ap.add_argument("--train-days", type=float, default=21)
    ap.add_argument("--cost", type=float, default=0.001, help="unit of the TP/SL distances")
    ap.add_argument("--fee", type=float, help="round trip actually paid (default: --cost)")
    a = ap.parse_args()
    _BARS.update(data.load(a.data, a.symbols))
    start = min(int(x.t[0]) for x in _BARS.values())
    split = start + int(a.train_days * DAY)
    t0 = time.time()
    with Pool(4) as pool:
        acc = sum(pool.imap_unordered(one, [(s, split, a.cost, a.cost if a.fee is None else a.fee) for s in _BARS]))
    streams = sc.all_streams()
    tr_n, tr_gp, tr_gl = (acc[:, :, :, 0, k] for k in range(3))
    keep = (tr_n >= 200) & (tr_gp >= 1.05 * tr_gl)
    rows, per_ind = [], {}
    for si, ci, sd in zip(*np.nonzero(keep)):
        st, sp = streams[si], specs(streams[si].lane)[ci]
        n, gp, gl = acc[si, ci, sd, 1]
        rows.append({"ind": st.ind, "lane": st.lane, "mode": st.mode, "side": "long" if sd == 0 else "short", "spec": sp.id,
                     "train_pf": round(pf(tr_gp[si, ci, sd], tr_gl[si, ci, sd]), 3), "train_n": int(tr_n[si, ci, sd]),
                     "test_pf": round(pf(gp, gl), 3), "test_n": int(n)})
        e = per_ind.setdefault(st.ind, [0, 0, 0.0, 0.0])
        e[0] += 1
        e[1] += int(gp > gl)
        e[2] += gp
        e[3] += gl
    total = [sum(v[i] for v in per_ind.values()) for i in range(4)]
    by_step = {s: round(pf(*acc[:, [i for i, x in enumerate(specs(1)) if x.step == s], :, 1, 1:].reshape(-1, 2).sum(0)), 3) for s in STEPS}
    out = {"symbols": len(_BARS), "configs": int(tr_n.size), "chosen": len(rows), "held": total[1],
           "test_pf_of_chosen": round(pf(total[2], total[3]), 3), "test_pf_all_by_step": by_step,
           "indications": {k: {"chosen": v[0], "held": v[1], "test_pf": round(pf(v[2], v[3]), 3)}
                           for k, v in sorted(per_ind.items(), key=lambda kv: -pf(kv[1][2], kv[1][3]))},
           "rows": sorted(rows, key=lambda r: -r["test_pf"])}
    with open(a.out, "w") as f:
        json.dump(out, f)
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))
    print(f"{time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
