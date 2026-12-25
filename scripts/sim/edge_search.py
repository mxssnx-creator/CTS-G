#!/usr/bin/env python3
"""Search for an edge at short TP steps, before any stage or gate is applied.

  edge_search.py DATA_DIR OUT.json [--symbols 120] [--holdout-days 21] [--confirm-days 29]

Signals: the engine's indications, cross-sectional ranks, volume shocks and
impulses. Entries: market (next open) and post-only limit. Context at entry:
market regime, volatility, session. The newest `holdout-days` are never counted.
A config is picked on the older part and must hold on the confirm part.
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
FEE_TAKER = 0.0005  # per side
FEE_MAKER = 0.0002
UNIT = 0.001  # TP steps are multiples of this
STEPS = (1, 2, 4, 6, 8)
XS_WINDOWS = (5, 15, 60)
MAKER_WAIT = 3  # bars a limit entry stays on the book

_BARS: dict = {}
_PANEL: dict = {}


def exits() -> list:
    out = []
    for s in STEPS:
        for r in (1.5, 2.5):
            out.append(sc.ExitSpec(s, r, "off", 120))
    for t in ("a", "b"):
        for s in (6, 8):
            out.append(sc.ExitSpec(s, 2.5, t, 120))
    return out


def stream_names() -> list:
    names = [f"{ind}@{lane}m:{mode}" for ind in sc.INDICATIONS for lane in (5, 15, 60) for mode in ("follow", "fade")]
    names += [f"xs{k}:{mode}" for k in XS_WINDOWS for mode in ("mom", "rev")]
    names += [f"vshock{k}:{mode}" for k in (5, 10) for mode in ("follow", "fade")]
    names += [f"impulse{k}:{mode}" for k in (3, 6) for mode in ("follow", "fade")]
    return names


CTX = [f"{a}/{b}" for a in ("btc-with", "btc-flat", "btc-against") for b in ("breadth-with", "breadth-flat", "breadth-against")]
CTX += ["vol-high", "vol-normal", "h00-06", "h06-12", "h12-18", "h18-24"]


def panel() -> None:
    """Per minute, across coins: return ranks, BTC 4h trend, breadth."""
    t0 = min(int(b.t[0]) for b in _BARS.values()) // 60_000
    t1 = max(int(b.t[-1]) for b in _BARS.values()) // 60_000
    n = t1 - t0 + 1
    syms = list(_BARS)
    close = np.full((len(syms), n), np.nan, dtype=np.float32)
    for i, s in enumerate(syms):
        b = _BARS[s]
        close[i, b.t // 60_000 - t0] = b.c
    _PANEL.update(t0=t0, syms={s: i for i, s in enumerate(syms)})
    for k in XS_WINDOWS:
        ret = np.full_like(close, np.nan)
        ret[:, k:] = close[:, k:] / close[:, :-k] - 1.0
        have = np.sum(np.isfinite(ret), axis=0)
        order = np.argsort(np.argsort(np.where(np.isfinite(ret), ret, np.inf), axis=0), axis=0)
        rank = np.where(np.isfinite(ret) & (have >= 20), order / np.maximum(1, have - 1), 0.5).astype(np.float32)
        _PANEL[f"rank{k}"] = rank
        _PANEL[f"ret{k}"] = np.nan_to_num(ret)
    up = np.where(np.isfinite(_PANEL["ret60"]), (_PANEL["ret60"] > 0).astype(np.float32), 0.0)
    breadth = up.mean(axis=0)
    btc = close[syms.index("BTC-USDT")] if "BTC-USDT" in syms else close[0]
    trend = np.zeros(n)
    trend[240:] = np.nan_to_num(btc[240:] / btc[:-240] - 1.0)
    _PANEL["btc"] = np.where(trend > 0.005, 1, np.where(trend < -0.005, -1, 0)).astype(np.int8)
    _PANEL["breadth"] = np.where(breadth > 0.6, 1, np.where(breadth < 0.4, -1, 0)).astype(np.int8)


def onset(long: np.ndarray, short: np.ndarray):
    sig = np.where(long, 1, np.where(short, -1, 0)).astype(np.int8)
    sig[1:] = np.where(sig[1:] != sig[:-1], sig[1:], 0)
    idx = np.nonzero(sig)[0]
    idx = idx[idx >= 1440]
    return idx.astype(np.int32), sig[idx]


def rolling_mean(x: np.ndarray, n: int) -> np.ndarray:
    cs = np.concatenate([[0.0], np.cumsum(x, dtype=np.float64)])
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def signals(sym: str, b: sc.Bars, ls: sc.LaneSet, minute: np.ndarray):
    """(stream index, bar indexes, directions)."""
    si = 0
    for ind in sc.INDICATIONS:
        for lane in (5, 15, 60):
            for mode in ("follow", "fade"):
                idx, d = ls.signals(sc.Stream(ind, lane, mode))
                keep = idx >= 1440
                yield si, idx[keep], d[keep]
                si += 1
    row = _PANEL["syms"][sym]
    for k in XS_WINDOWS:
        rank, ret = _PANEL[f"rank{k}"][row, minute], _PANEL[f"ret{k}"][row, minute]
        big = np.abs(ret) >= 0.006
        idx, d = onset((rank >= 0.97) & big & (ret > 0), (rank <= 0.03) & big & (ret < 0))
        yield si, idx, d
        yield si + 1, idx, -d
        si += 2
    c, h, l, v = (x.astype(np.float64) for x in (b.c, b.h, b.l, b.v))
    lane1 = ls.lanes[1]
    hi, lo = lane1.highest(60), lane1.lowest(60)
    v5, vday = rolling_mean(v, 5), rolling_mean(v, 1440)
    for k in (5, 10):
        with np.errstate(invalid="ignore"):
            loud = v5 > k * vday
            idx, d = onset(loud & (c > hi), loud & (c < lo))
        yield si, idx, d
        yield si + 1, idx, -d
        si += 2
    rng = rolling_mean(h - l, 1440)
    move = np.zeros(len(c))
    move[5:] = c[5:] - c[:-5]
    for k in (3, 6):
        with np.errstate(invalid="ignore"):
            idx, d = onset(move > k * rng, move < -k * rng)
        yield si, idx, d
        yield si + 1, idx, -d
        si += 2


def one(args):
    sym, confirm_from, holdout_from, weeks = args
    b = _BARS[sym]
    ls = sc.LaneSet(b, (1, 5, 15, 60))
    minute = (b.t // 60_000 - _PANEL["t0"]).astype(np.int64)
    specs = exits()
    ns, nx = len(stream_names()), len(specs)
    week = np.minimum(weeks - 1, np.maximum(0, (b.t - (holdout_from - weeks * 7 * DAY)) // (7 * DAY))).astype(np.int64)
    r1 = rolling_mean((b.h - b.l).astype(np.float64), 60)
    r24 = rolling_mean((b.h - b.l).astype(np.float64), 1440)
    with np.errstate(invalid="ignore"):
        vol_high = r1 > 1.5 * r24
    hour = ((b.t // 3_600_000) % 24) // 6
    btc, breadth = _PANEL["btc"][minute], _PANEL["breadth"][minute]
    # [entry kind, stream, exit, side, week, (n, gp, gl)] and [.., context, period, ..]
    by_week = np.zeros((2, ns, nx, 2, weeks, 3), np.float32)
    by_ctx = np.zeros((2, ns, nx, 2, len(CTX), 2, 3), np.float32)
    for si, idx, d in signals(sym, b, ls, minute):
        if not len(idx):
            continue
        for kind, wait in enumerate((0, MAKER_WAIT)):
            tr = sc.simulate(b, idx, d, specs, cost=UNIT, wait=wait)
            if not len(tr):
                continue
            e = tr["entry_i"]
            tr = tr[b.t[e] < holdout_from]
            e = tr["entry_i"]
            sig = e - 1  # context as known when the signal fired
            gross = tr["ret"].astype(np.float64)
            if kind == 0:
                fee = 2 * FEE_TAKER
                net = gross - fee
            else:
                net = gross - np.where(tr["why"] == 1, 2 * FEE_MAKER, FEE_MAKER + FEE_TAKER)
            side = (tr["dir"] < 0).astype(np.int64)
            key = (tr["cfg"].astype(np.int64) * 2 + side)
            size = nx * 2
            weights = (np.ones_like(net), np.maximum(net, 0), np.maximum(-net, 0))
            wk = key * weeks + week[e]
            for k, w in enumerate(weights):
                by_week[kind, si, :, :, :, k] += np.bincount(wk, weights=w, minlength=size * weeks).reshape(nx, 2, weeks)
            period = (b.t[e] >= confirm_from).astype(np.int64)
            d_tr = tr["dir"]
            regime = (1 - btc[sig] * d_tr) * 3 + (1 - breadth[sig] * d_tr)
            for ctx in (regime, np.where(vol_high[sig], 9, 10), 11 + hour[sig]):
                ck = (key * len(CTX) + ctx) * 2 + period
                for k, w in enumerate(weights):
                    by_ctx[kind, si, :, :, :, :, k] += np.bincount(ck, weights=w, minlength=size * len(CTX) * 2).reshape(nx, 2, len(CTX), 2)
    return by_week, by_ctx


def pf(gp, gl):
    return np.where(gl > 0, gp / np.maximum(gl, 1e-12), 0.0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("out")
    ap.add_argument("--symbols", type=int, default=120)
    ap.add_argument("--holdout-days", type=float, default=21)
    ap.add_argument("--confirm-days", type=float, default=29)
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    _BARS.update(data.load(a.data, a.symbols))
    end = max(int(x.t[-1]) for x in _BARS.values()) + 60_000
    start = min(int(x.t[0]) for x in _BARS.values())
    holdout = end - int(a.holdout_days * DAY)
    confirm = holdout - int(a.confirm_days * DAY)
    weeks = max(1, int((holdout - start) // (7 * DAY)))
    t0 = time.time()
    panel()
    print(f"{len(_BARS)} symbols, {weeks} scored weeks, panel {time.time() - t0:.0f}s", flush=True)
    by_week = by_ctx = None
    with Pool(a.jobs) as pool:
        for i, (w, c) in enumerate(pool.imap_unordered(one, [(s, confirm, holdout, weeks) for s in _BARS])):
            by_week = w.astype(np.float64) if by_week is None else by_week + w
            by_ctx = c.astype(np.float64) if by_ctx is None else by_ctx + c
            if (i + 1) % 20 == 0:
                print(f"{i + 1}/{len(_BARS)} {time.time() - t0:.0f}s", flush=True)
    names, specs = stream_names(), exits()
    first_confirm = weeks - int(round(a.confirm_days / 7))
    select = by_week[:, :, :, :, :first_confirm].sum(axis=4)
    later = by_week[:, :, :, :, first_confirm:].sum(axis=4)
    wk = by_week[:, :, :, :, :first_confirm]
    active = wk[..., 0] > 20
    green = np.where(active.sum(axis=4) > 0, ((wk[..., 1] > wk[..., 2]) & active).sum(axis=4) / np.maximum(1, active.sum(axis=4)), 0)
    summary: dict = {"symbols": len(_BARS), "weeks": weeks, "configs": int(select[..., 0].size)}
    rows = []

    def take(mask, sel, lat, label):
        for ix in zip(*np.nonzero(mask)):
            kind, si, xi, side = ix[:4]
            s_, l_ = sel[ix], lat[ix]
            rows.append({"entry": ("market", "limit")[kind], "stream": names[si], "exit": specs[xi].id,
                         "side": ("long", "short")[side], "context": label(ix),
                         "select_pf": round(float(pf(s_[1], s_[2])), 3), "select_n": int(s_[0]),
                         "confirm_pf": round(float(pf(l_[1], l_[2])), 3), "confirm_n": int(l_[0])})

    plain = (select[..., 0] >= 300) & (pf(select[..., 1], select[..., 2]) >= 1.15) & (green >= 0.6)
    take(plain, select, later, lambda ix: "any")
    csel, clat = by_ctx[..., 0, :], by_ctx[..., 1, :]
    ctx_mask = (csel[..., 0] >= 300) & (pf(csel[..., 1], csel[..., 2]) >= 1.2)
    take(ctx_mask, csel, clat, lambda ix: CTX[ix[4]])
    held = [r for r in rows if r["confirm_pf"] >= 1.1 and r["confirm_n"] >= 100]
    summary.update(
        picked=len(rows), held=len(held),
        picked_median_confirm_pf=round(float(np.median([r["confirm_pf"] for r in rows])), 3) if rows else None,
        market_pf_by_step={s: round(float(pf(*by_week[0, :, [i for i, x in enumerate(specs) if x.step == s]].reshape(-1, 3).sum(0)[1:])), 3) for s in STEPS},
        limit_pf_by_step={s: round(float(pf(*by_week[1, :, [i for i, x in enumerate(specs) if x.step == s]].reshape(-1, 3).sum(0)[1:])), 3) for s in STEPS},
    )
    held.sort(key=lambda r: -r["confirm_pf"] * np.log10(max(10, r["confirm_n"])))
    with open(a.out, "w") as f:
        json.dump({"summary": summary, "held": held[:4000], "picked": len(rows)}, f)
    print(json.dumps(summary, indent=1))
    fam: dict = {}
    for r in held:
        k = (r["entry"], r["stream"].split("@")[0].split(":")[0], r["context"])
        fam[k] = fam.get(k, 0) + 1
    for k, v in sorted(fam.items(), key=lambda kv: -kv[1])[:25]:
        print(v, k)
    for r in held[:20]:
        print(r)
    print(f"{time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
