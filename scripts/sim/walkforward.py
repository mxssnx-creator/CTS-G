#!/usr/bin/env python3
"""Walk-forward screening: progressive Set evaluation, hour by hour.

At every decision hour each Set is judged ONLY on trades that had closed before
it (last-N windows and time windows). The trades it then opens during that hour
are its forward (out of sample) result. Nothing looks ahead.

  walkforward.py build DATA_DIR CUBE.npz [--symbols 80]
  walkforward.py rules CUBE.npz
"""
from __future__ import annotations

import argparse
import sys
import time
from multiprocessing import Pool

import numpy as np

import data
import strategy_core as sc

STEPS = (1, 2, 4, 6, 11, 21, 40)
RATIOS = (0.6, 1.0, 1.5, 2.5)
LAST_N = (10, 25, 50)
HOURS_LONG = (24, 72)
H = 3_600_000
_BARS: dict = {}
_T0 = 0
_NH = 0


def specs(lane: int):
    return sc.exit_grid(lane, STEPS, RATIOS)


def one_stream(args):
    """features[cfg, hour, F] from closed trades, fwd[cfg, hour, (n, wins, gp, gl)]."""
    si, st, cost = args
    sp = specs(st.lane)
    ncfg = len(sp)
    parts_c, parts_en, parts_ex, parts_net = [], [], [], []
    for bars in _BARS.values():
        lane = sc.Lane(bars, st.lane)
        idx, d = sc.signals(lane, st)
        tr = sc.simulate(bars, idx, d, sp, cost=cost)
        if not len(tr):
            continue
        parts_c.append(tr["cfg"].copy())
        parts_en.append(bars.t[tr["entry_i"]])
        parts_ex.append(bars.t[tr["exit_i"]] + 60_000)
        parts_net.append((tr["ret"] - cost).astype(np.float32))
    nfeat = len(LAST_N) * 3 + len(HOURS_LONG) * 4
    feat = np.zeros((ncfg, _NH, nfeat), dtype=np.float32)
    fwd = np.zeros((ncfg, _NH, 4), dtype=np.float32)
    if not parts_c:
        return si, feat, fwd
    cfg = np.concatenate(parts_c)
    en = np.concatenate(parts_en)
    ex = np.concatenate(parts_ex)
    net = np.concatenate(parts_net).astype(np.float64)

    eh = (en - _T0) // H
    ok = (eh >= 0) & (eh < _NH)
    key = cfg[ok] * _NH + eh[ok]
    size = ncfg * _NH
    for k, w in enumerate((np.ones(ok.sum()), (net[ok] > 0).astype(float), np.maximum(net[ok], 0), np.maximum(-net[ok], 0))):
        fwd[:, :, k] = np.bincount(key, weights=w, minlength=size).reshape(ncfg, _NH)

    order = np.lexsort((ex, cfg))
    cfg, ex, net = cfg[order], ex[order], net[order]
    edges = np.searchsorted(cfg, np.arange(ncfg + 1))
    times = _T0 + np.arange(_NH) * H
    for c in range(ncfg):
        a, b = edges[c], edges[c + 1]
        if a == b:
            continue
        x, t = net[a:b], ex[a:b]
        cs = np.concatenate([[0.0], np.cumsum(x)])
        cg = np.concatenate([[0.0], np.cumsum(np.maximum(x, 0))])
        cw = np.concatenate([[0.0], np.cumsum(x > 0)])
        k = np.searchsorted(t, times, side="right")
        f = 0
        for n in LAST_N:
            lo = np.maximum(k - n, 0)
            cnt = k - lo
            s = cs[k] - cs[lo]
            g = cg[k] - cg[lo]
            feat[c, :, f] = cnt
            feat[c, :, f + 1] = np.where(cnt > 0, s / np.maximum(cnt, 1), 0)  # avg net
            feat[c, :, f + 2] = np.where(g - s > 1e-12, g / np.maximum(g - s, 1e-12), np.where(g > 0, 99, 0))  # PF
            f += 3
        for hrs in HOURS_LONG:
            lo = np.searchsorted(t, times - hrs * H, side="right")
            cnt = k - lo
            s = cs[k] - cs[lo]
            g = cg[k] - cg[lo]
            feat[c, :, f] = cnt
            feat[c, :, f + 1] = np.where(cnt > 0, s / np.maximum(cnt, 1), 0)
            feat[c, :, f + 2] = np.where(g - s > 1e-12, g / np.maximum(g - s, 1e-12), np.where(g > 0, 99, 0))
            # share of 4 equal sub windows that ended positive
            pos = np.zeros(_NH)
            for q in range(4):
                a0 = np.searchsorted(t, times - hrs * H + q * hrs * H // 4, side="right")
                a1 = np.searchsorted(t, times - hrs * H + (q + 1) * hrs * H // 4, side="right")
                pos += (cs[a1] - cs[a0]) > 0
            feat[c, :, f + 3] = pos / 4
            f += 4
    return si, feat, fwd


def build(a) -> None:
    global _T0, _NH
    _BARS.update(data.load(a.data, a.symbols))
    _T0 = min(int(b.t[0]) for b in _BARS.values()) // H * H
    end = max(int(b.t[-1]) for b in _BARS.values())
    _NH = int((end - _T0) // H) + 1
    streams = sc.all_streams()
    ncfg = len(specs(1))
    feat = np.zeros((len(streams), ncfg, _NH, len(LAST_N) * 3 + len(HOURS_LONG) * 4), dtype=np.float32)
    fwd = np.zeros((len(streams), ncfg, _NH, 4), dtype=np.float32)
    t0 = time.time()
    with Pool(4) as pool:
        for si, f, w in pool.imap_unordered(one_stream, [(i, s, a.cost) for i, s in enumerate(streams)]):
            feat[si], fwd[si] = f, w
    np.savez(a.out, feat=feat, fwd=fwd, t0=_T0, streams=[s.id for s in streams],
             cfgs=[s.id for s in specs(1)], cost=a.cost, symbols=len(_BARS))
    print(f"cube {feat.shape} from {len(_BARS)} symbols in {time.time() - t0:.0f}s")


# column helpers ---------------------------------------------------------------
def cols(feat):
    out = {}
    f = 0
    for n in LAST_N:
        out[f"n{n}"], out[f"avg{n}"], out[f"pf{n}"] = (feat[..., f + i] for i in range(3))
        f += 3
    for h in HOURS_LONG:
        out[f"c{h}h"], out[f"avg{h}h"], out[f"pf{h}h"], out[f"sub{h}h"] = (feat[..., f + i] for i in range(4))
        f += 4
    return out


def report(name, fwd_sel, warm: int, split: int):
    """fwd_sel[hour, 4] summed over the selected Sets."""
    out = []
    for lo, hi in ((warm, split), (split, len(fwd_sel))):
        x = fwd_sel[lo:hi]
        n, w, g, l = x.sum(axis=0)
        act = x[:, 0] > 0
        green = ((x[:, 2] - x[:, 3]) > 0)[act].mean() * 100 if act.any() else 0
        out.append(f"PF {g / max(l, 1e-12):5.2f} net/tr {(g - l) / max(n, 1) * 100:+.3f}% tr/h {n / max(hi - lo, 1):8.1f} "
                   f"active {act.mean() * 100:3.0f}% green {green:3.0f}%")
    print(f"{name:<46} dev {out[0]} || holdout {out[1]}")


def rules(a) -> None:
    z = np.load(a.cube)
    feat, fwd = z["feat"], z["fwd"]
    nh = fwd.shape[2]
    warm, split = 72, nh - 14 * 24
    c = cols(feat)
    cost = float(z["cost"])
    lanes = np.array([int(s.split("@")[1].split("m")[0]) for s in z["streams"]])

    def run(name, mask, top=0, score=None, lane=None):
        m = mask if lane is None else mask & (lanes == lane)[:, None, None]
        if top:
            s = np.where(m, score, -1e9).reshape(-1, nh)
            sel = np.zeros_like(s, dtype=bool)
            idx = np.argpartition(-s, top, axis=0)[:top]
            np.put_along_axis(sel, idx, True, axis=0)
            sel &= s > -1e9
            total = np.einsum("sh,shk->hk", sel.astype(np.float32), fwd.reshape(-1, nh, 4))
        else:
            total = np.einsum("ach,achk->hk", m.astype(np.float32), fwd)
        report(name, total, warm, split)

    ratio = lambda avg: 1 + avg / cost * 0.1  # noqa: E731
    run("everything (no gate)", np.ones(c["n10"].shape, bool))
    run("last10 ratio>=1.1", (c["n10"] >= 10) & (ratio(c["avg10"]) >= 1.1))
    run("last25 ratio>=1.1", (c["n25"] >= 25) & (ratio(c["avg25"]) >= 1.1))
    run("last50 ratio>=1.05", (c["n50"] >= 50) & (ratio(c["avg50"]) >= 1.05))
    multi = (c["n50"] >= 50) & (ratio(c["avg50"]) >= 1.02) & (ratio(c["avg25"]) >= 1.05) & (ratio(c["avg10"]) >= 1.1)
    run("multi 10/25/50", multi)
    durable = (c["c72h"] >= 40) & (c["pf72h"] >= 1.15) & (c["sub72h"] >= 0.75)
    run("durable 72h PF>=1.15 3/4 subwindows", durable)
    both = durable & (c["n25"] >= 25) & (ratio(c["avg25"]) >= 1.0) & (c["pf24h"] >= 1.0)
    run("durable + last25>=1.0 + 24h PF>=1", both)
    for L in sc.LANES:
        run(f"  lane {L}m durable+last25", both, lane=L)
    score = np.minimum(np.minimum(c["pf72h"], 5), np.minimum(c["pf50"], 5))
    for k in (5, 20, 60):
        run(f"top{k} by min(pf72h,pf50) of durable+last25", both, top=k, score=score)
    for thr in (1.3, 1.6, 2.0):
        run(f"durable PF72h>={thr} + last50 PF>={thr}", both & (c["pf72h"] >= thr) & (c["n50"] >= 50) & (c["pf50"] >= thr))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("data")
    b.add_argument("out")
    b.add_argument("--symbols", type=int, default=80)
    b.add_argument("--cost", type=float, default=sc.COST_DEFAULT)
    r = sub.add_parser("rules")
    r.add_argument("cube")
    a = ap.parse_args()
    (build if a.cmd == "build" else rules)(a)


if __name__ == "__main__":
    sys.exit(main())
