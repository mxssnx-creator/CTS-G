#!/usr/bin/env python3
"""Wide-target Sets on 1h candles over a year, quarter by quarter.

The base bar here is 1h: exit holds are in hours. Re-checks the CTS-A-O
findings (RSI-extreme momentum, wide TP/SL, 24-48h hold).

  wide.py DATA_1H_DIR
"""
from __future__ import annotations

import sys

import numpy as np

import data
import strategy_core as sc

COST = sc.COST_DEFAULT
FUND = 0.0000125  # funding per hour held (0.01% / 8h), charged on every trade
INDS = list(sc.INDICATIONS) + ["rsimom-14-15", "rsimom-21-15", "rsimom-21-20"]
for p, lv in ((14, 15), (21, 15), (21, 20)):
    sc.INDICATIONS[f"rsimom-{p}-{lv}"] = sc.ind_rsimom(p, lv)


def specs():
    out = []
    for tp in (0.03, 0.05, 0.07, 0.10):
        step = int(round(tp / COST - 1))
        for r in (0.6, 1.5, 2.5):
            for trail in ("off", "b"):
                for hold in (24, 48):
                    out.append(sc.ExitSpec(step, r, trail, hold))
    return out


def main() -> None:
    bars = data.load(sys.argv[1])
    sp = specs()
    t_end = max(int(b.t[-1]) for b in bars.values())
    q_edges = t_end - np.array([365, 274, 183, 91, 0]) * 86_400_000
    mult = {"1h": 1, "4h": 4}
    streams = [(i, lane, m) for i in INDS for lane in mult for m in sc.MODES]
    acc = np.zeros((len(streams), len(sp), 4, 3))  # quarter, (n, gp, gl)
    for b in bars.values():
        lanes = {}
        for name, m in mult.items():
            lanes[name] = sc.Lane(b, 1) if m == 1 else sc.Lane(b, 1)
        # 4h lane built from the 1h base
        x4 = sc.Lane.__new__(sc.Lane)
        span = 4 * 3_600_000
        key = b.t // span
        starts = np.concatenate([[0], np.nonzero(np.diff(key))[0] + 1])
        ends = np.concatenate([starts[1:], [len(key)]]) - 1
        full = (ends - starts) == 3
        x4.minutes, x4._cache = 240, {}
        x4.o = b.o[starts][full].astype(np.float64)
        x4.h = np.maximum.reduceat(b.h, starts)[full].astype(np.float64)
        x4.l = np.minimum.reduceat(b.l, starts)[full].astype(np.float64)
        x4.c = b.c[ends][full].astype(np.float64)
        x4.v = np.add.reduceat(b.v.astype(np.float64), starts)[full]
        x4.close_i = ends[full].astype(np.int32)
        lanes["4h"] = x4
        lanes["1h"].minutes = 60
        for si, (ind, lane, mode) in enumerate(streams):
            idx, d = sc.signals(lanes[lane], sc.Stream(ind, lanes[lane].minutes, mode))
            tr = sc.simulate(b, idx, d, sp, cost=COST, cooldown=1)
            if not len(tr):
                continue
            net = tr["ret"].astype(np.float64) - COST - FUND * (tr["exit_i"] - tr["entry_i"] + 1)
            q = np.searchsorted(q_edges, b.t[tr["entry_i"]], side="right") - 1
            q = np.clip(q, 0, 3)
            key_ = tr["cfg"] * 4 + q
            for k, w in enumerate((np.ones_like(net), np.maximum(net, 0), np.maximum(-net, 0))):
                acc[si, :, :, k] += np.bincount(key_, weights=w, minlength=len(sp) * 4).reshape(len(sp), 4)
    n, gp, gl = acc[..., 0], acc[..., 1], acc[..., 2]
    pf = gp / np.maximum(gl, 1e-12)
    print(f"{len(bars)} symbols, {len(streams)} streams x {len(sp)} exits")
    # pooled per stream (all exits)
    rows = []
    for si, (ind, lane, mode) in enumerate(streams):
        a = acc[si].sum(axis=0)
        p = a[:, 1] / np.maximum(a[:, 2], 1e-12)
        rows.append((p.min(), (a[:, 1].sum() / max(a[:, 2].sum(), 1e-12)), f"{ind}@{lane}:{mode}", p, a[:, 0].sum()))
    rows.sort(reverse=True, key=lambda r: r[1])
    print("Best streams by year PF (quarters oldest -> newest)")
    for _, total, name, p, cnt in rows[:12]:
        print(f"  {name:<28} year {total:.2f}  q " + " ".join(f"{x:.2f}" for x in p) + f"  n={int(cnt / len(sp))}/exit")
    # select on the first three quarters, judge on the last
    sel_pf = gp[..., :3].sum(-1) / np.maximum(gl[..., :3].sum(-1), 1e-12)
    ok3 = (pf[..., :3] > 1.0).all(-1) & (n[..., :3].sum(-1) >= 200)
    for thr in (1.05, 1.15, 1.3):
        m = ok3 & (sel_pf >= thr)
        g, l, c = gp[..., 3][m].sum(), gl[..., 3][m].sum(), n[..., 3][m].sum()
        print(f"sets with q1-q3 all >1 and PF>={thr}: {m.sum():>4} -> q4 PF {g / max(l, 1e-12):.2f} "
              f"(n={int(c)}, net/trade {(g - l) / max(c, 1) * 100:+.3f}%, share>1 {((pf[..., 3] > 1) & m).sum() / max(m.sum(), 1) * 100:.0f}%)")
    order = np.argsort(np.where(ok3, sel_pf, 0), axis=None)[::-1][:12]
    print("Top sets on q1-q3 and their q4")
    for f in order:
        si, ci = np.unravel_index(f, sel_pf.shape)
        ind, lane, mode = streams[si]
        print(f"  {ind}@{lane}:{mode:<6} {sp[ci].id:<20} q1-3 PF {sel_pf[si, ci]:.2f}  q4 PF {pf[si, ci, 3]:.2f} n4={int(n[si, ci, 3])}")


if __name__ == "__main__":
    main()
