"""TP steps 1 to 6: which entry, filter, stop and trail carry them, month by month.

  rels   <day_grid> <extra_rels.json> <out_rels.json>     relations to search (the day's best short-TP ones + extra)
  grid   <datadir> <sigdir> <out> <first YYYYMMDD,days> <first,days> <first,days>
  select <out> <chosen.json>                              chosen on period 1, confirmed on period 2, period 3 judges

<sigdir> holds exit_opt.py signals over <datadir> (1m candles). A target of a short TP step is 0.2 to 0.7 %, so the
0.1 % round trip is the thing to beat: besides the taker entry, a post-only entry at the signal close (filled only
when the next bar trades through it; 0.04 % to the target, 0.07 % to a stop) is measured. Filters read only what is
known at the signal bar:

  alle    every signal
  vol     the coin's 30-minute mean true range is at least a quarter of the target
  btc+    BTC moved the signal's way over the last hour
  btc-    BTC moved against it
  vol btc-
"""
import json
import multiprocessing as mp
import os
import sys

import numpy as np

import catalog_sim as cs
import exit_opt as ex
from catalog_sim import sc

STEPS = (1, 2, 3, 4, 6)
RATIOS = (0.8, 1.4, 2.2, 3.0, 4.0, 6.0)
TRAILS = ("off", "b", "od80-50")
EXITS = [(r, t) for r in RATIOS for t in TRAILS]
FILTERS = ("alle", "vol", "btc+", "btc-", "vol btc-")
MODES = ("taker", "maker")
MIN_N = (100, 60)          # trades a config needs in period 1 and 2
MIN_PF = (1.2, 1.05)
COST = 0.001               # taker round trip


def span(arg: str):
    day, days = arg.split(",")
    return cs.day_ms(day), cs.day_ms(day) + int(days) * 86_400_000


def rels(day_grid, extra_path, out, per_step=60):
    acc = np.load(day_grid + ".acc.npy", mmap_mode="r")
    meta = json.load(open(day_grid + ".json"))
    names, specs = meta["rels"], meta["specs"]
    got = set()
    for step in STEPS:
        cols = [j for j, s in enumerate(specs) if s[0] == step]
        for p in (0, 1):  # best before the day, and best on it
            t = np.asarray(acc[:, cols, p], dtype=float)
            pf = np.where(t[..., 2] >= 100, t[..., 0] / np.maximum(t[..., 1], 1e-12), 0).max(1)
            got |= {tuple(names[i]) for i in np.argsort(-pf)[:per_step]}
    got |= {tuple(r) for r in json.load(open(extra_path))}
    json.dump(sorted(got), open(out, "w"))
    print("relations", len(got), "signals", len({r[:3] for r in got}), flush=True)


class Coin:
    """Entries of one coin, and what the filters read at each signal bar."""

    def __init__(self, path, sigdir, btc):
        self.bars = cs.load(path)[0]
        sym = os.path.basename(path)[:-4]
        self.sig = np.load(os.path.join(sigdir, sym + ".npz"))
        b = self.bars
        c, h, low = b.c.astype(float), b.h.astype(float), b.l.astype(float)
        prev = np.r_[c[:1], c[:-1]]
        tr = np.maximum(h - low, np.maximum(np.abs(h - prev), np.abs(low - prev))) / c
        run = np.cumsum(np.r_[0.0, tr])
        self.atr = np.full(len(c), 0.0)
        self.atr[30:] = (run[31:] - run[1:-30]) / 30
        at = np.clip(np.searchsorted(btc.t, b.t, side="right") - 1, 0, len(btc) - 1)
        bc = btc.c.astype(float)[at]
        self.btc = np.zeros(len(c))
        self.btc[60:] = bc[60:] - bc[:-60]

    def keep(self, ii, side, step, name):
        target = COST * (1 + step)
        vol = self.atr[ii] >= target / 4
        with_ = self.btc[ii] * side > 0
        against = self.btc[ii] * side < 0
        return ii[{"alle": np.ones(len(ii), bool), "vol": vol, "btc+": with_, "btc-": against,
                   "vol btc-": vol & against}[name]]


def simulate(coin, ii, side, step, mode, hold):
    """(exit column, entry bar, exit bar, net) of one step's exits on these signal bars."""
    specs = [sc.ExitSpec(step, min(r, 0.025 / (COST * (1 + step))), t, hold) for r, t in EXITS]
    tr = sc.simulate(coin.bars, ii, np.full(len(ii), side, np.int8), specs, cost=COST,
                     wait=1 if mode == "maker" else 0)
    if not len(tr):
        return None
    cost = COST if mode == "taker" else np.where(tr["why"] == 1, 0.0004, 0.0007)
    return tr["cfg"].astype(np.int64), tr["entry_i"], tr["exit_i"], tr["ret"].astype(float) - cost


def _grid(arg):
    files, names, keys, periods, sigdir, ref, out = arg
    sc.MIN_SL = 0.001
    ne = len(EXITS)
    acc = np.zeros((len(names), len(STEPS), ne, len(FILTERS), len(MODES), len(periods), 4), np.float32)
    btc = cs.load(ref)[0]
    for path in files:
        sym = os.path.basename(path)[:-4]
        if not os.path.exists(os.path.join(sigdir, sym + ".npz")):
            continue
        coin = Coin(path, sigdir, btc)
        hold = cs.hold(coin.bars)
        for ri, (src, name, lane, mode_, side) in enumerate(names):
            ii = ex.entries(coin.bars, coin.sig, keys[(src, name, lane)], mode_, side)
            if not len(ii):
                continue
            t = coin.bars.t[ii]
            for p, (first, last) in enumerate(periods):
                mine = ii[(t >= first) & (t < last - hold * 60_000)]
                if not len(mine):
                    continue
                for si, step in enumerate(STEPS):
                    for fi, filt in enumerate(FILTERS):
                        sel = coin.keep(mine, side, step, filt)
                        if not len(sel):
                            continue
                        for mi, mode in enumerate(MODES):
                            got = simulate(coin, sel, side, step, mode, hold)
                            if got is None:
                                continue
                            cfg, _, _, net = got
                            cell = acc[ri, si, :, fi, mi, p]
                            cell[:, 0] += np.bincount(cfg, np.where(net > 0, net, 0), ne)
                            cell[:, 1] += np.bincount(cfg, np.where(net > 0, 0, -net), ne)
                            cell[:, 2] += np.bincount(cfg, minlength=ne)
                            cell[:, 3] += np.bincount(cfg, net - 0.0002, ne)  # 0.02 % of slippage on top
        coin.sig.close()
        print("done", sym, flush=True)
    np.save(out, acc)
    return out


def grid(data, sigdir, out, *spans):
    names, keys = ex.load_rels(sigdir)
    files = [f for f in ex.coin_files(data) if os.path.exists(os.path.join(sigdir, os.path.basename(f)))]
    periods = [span(s) for s in spans]
    parts = [(files[i::ex.WORKERS], names, keys, periods, sigdir, ex.reference(ex.coin_files(data)), f"{out}.part{i}.npy")
             for i in range(ex.WORKERS)]
    done = ex.pool(_grid, parts)
    acc = sum(np.load(p) for p in done)
    for p in done:
        os.remove(p)
    np.save(out + ".acc.npy", acc)
    json.dump({"rels": names, "coins": len(files), "spans": spans}, open(out + ".json", "w"))
    print("written", out, "coins", len(files), flush=True)


def _pf(t):
    return t[..., 0] / np.maximum(t[..., 1], 1e-12)


def select(out, chosen_path):
    """Chosen on period 1, confirmed on period 2; period 3 plays no part and shows what the choice is worth."""
    acc = np.load(out + ".acc.npy").astype(float)
    meta = json.load(open(out + ".json"))
    names = meta["rels"]
    chosen, report = [], {}
    for si, step in enumerate(STEPS):
        a = acc[:, si]  # rel, exit, filter, mode, period, 4
        ok = np.ones(a.shape[:4], bool)
        for p in (0, 1):
            ok &= (a[..., p, 2] >= MIN_N[p]) & (_pf(a[..., p, :]) >= MIN_PF[p]) & (a[..., p, 3] > 0)
        row = {"tested": int((a[..., 0, 2] >= MIN_N[0]).sum()), "passed": int(ok.sum())}
        if ok.any():
            held = a[ok]  # n x period x 4
            for p, label in enumerate(("first", "second", "third")):
                t = held[:, p].sum(0)
                row[label] = {"pf": float(_pf(t)), "n": int(t[2]), "net": float((t[0] - t[1]) * 100)}
            row["third_held"] = int((_pf(held[:, 2]) >= 1.0).sum())
            for mi, mode in enumerate(MODES):
                t = held[np.nonzero(ok)[3] == mi, 2].sum(0)
                row["third_" + mode] = {"pf": float(_pf(t)), "n": int(t[2])}
        report[step] = row
        for ri, e, f, m in zip(*np.nonzero(ok)):
            t = a[ri, e, f, m]
            chosen.append({"rel": names[ri], "step": step, "ratio": EXITS[e][0], "trail": EXITS[e][1], "filter": FILTERS[f],
                           "mode": MODES[m], "pf": [round(float(_pf(t[p])), 3) for p in range(3)],
                           "n": [int(t[p, 2]) for p in range(3)]})
        print(f"TP{step}:", json.dumps(row), flush=True)
    json.dump(chosen, open(chosen_path, "w"), separators=(",", ":"))
    json.dump(report, open(chosen_path + ".report.json", "w"), indent=1)


if __name__ == "__main__":
    {"rels": rels, "grid": grid, "select": select}[sys.argv[1]](*sys.argv[2:])
