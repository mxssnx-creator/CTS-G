"""Stage 1: every signal of every kind on every lane, stop ratios up to 0.8, on a sample of coins and days.
usage: catalog_screen.py <datadir> <out.npz> <from_day | YYYYMMDD> <days> <coins> [workers]

Totals only (win, loss, trades) per relation x mode x side x (TP step, stop ratio, exit). Exits on 10s candles,
taker costs. catalog_select.py picks from them and catalog_sim.py judges the picks on other data.
"""
import json
import multiprocessing as mp
import os
import sys

import numpy as np

import catalog_sim as cs
from catalog_sim import sc, screen_book, lane_book

STEPS = (1, 2, 3, 4, 6, 8, 10, 12, 15, 21)
RATIOS = (0.4, 0.8)
TRAILS = ("off", "only")
SPECS = [(s, r, t) for s in STEPS for r in RATIOS for t in TRAILS]
LIB_LANE = 15  # the whole library is read on the 15m clock; a name carries its own series timeframe


def relations():
    import flow_patterns, micro_patterns, regime_patterns, channel_patterns, technical_patterns, trend_patterns
    import research_patterns, tuned_patterns
    import signal_sources as ss
    import indication_extra
    out = []
    for lane in (1, 5, 15):
        out += [("src", f"{k}:{r}", lane) for k in ss.SOURCES for r in ss.RANGES]
        out += [("own", n, lane) for n in lane_book.INDICATIONS]
    micro = tuple(dict.fromkeys(micro_patterns.FAMILIES + micro_patterns.FINE + micro_patterns.PORTS))
    for lane in (5, 15):
        out += [("micro", f"{n}:{w}", lane) for n in micro for w in (6, 12, 24)]
        out += [("technical", f"{n}:{w}", lane) for n in technical_patterns.NAMES for w in technical_patterns.PERIODS]
        for src, mod in (("flow", flow_patterns), ("regime", regime_patterns), ("channel", channel_patterns),
                         ("trend", trend_patterns), ("research", research_patterns)):
            out += [(src, f"{n}:{w}", lane) for n in mod.NAMES for w in (8, 16, 24)]
    out += [("tuned", f"{n}:{w}", lane) for lane in (1, 5, 15) for n in tuned_patterns.NAMES
            for w in (tuned_patterns.WINDOWS if not n.startswith("psar") else (14,))]
    out += [("lib", n, LIB_LANE) for n in indication_extra.INDICATORS if not n.startswith("ao__")]
    out += [(r[0], r[1], r[2]) for r in cs.CATALOG]
    return list(dict.fromkeys(tuple(x) for x in out))


def library_states(one, names, first):
    """state per 15m bar of every library name, bar by bar, so the names share the indicator memo."""
    t, o, h, low, c, v, at = screen_book._bars(one, LIB_LANE)
    width = __import__("indication_lib").rows_for(LIB_LANE)
    rows = [list(r) for r in zip(one.o.tolist(), one.h.tolist(), one.l.tolist(), one.c.tolist(), one.v.tolist())]
    fns = [screen_book.library(n) for n in names]
    out = np.zeros((len(names), len(at)), np.int8)
    dead = set()
    import indication_lib
    indication_lib.use_series(rows)
    for j, i in enumerate(at.tolist()):
        if int(one.t[i]) < first - LIB_LANE * 60_000 or i + 1 < width // 2:
            continue
        window = rows[max(0, i - width + 1):i + 1]
        for k, fn in enumerate(fns):
            if k in dead:
                continue
            try:
                r = fn(window)
            except Exception:
                dead.add(k)
                continue
            if r and r[0]:
                out[k, j] = 1 if r[0] > 0 else -1
    indication_lib.use_series(None)
    return out, at


def work(arg):
    files, rels, first, last, reference, out = arg
    sc.MIN_SL = 0.001
    screen_book.HISTORY_MS = 0
    ref = cs.load(reference)[1]
    hold = cs.hold(cs.load(reference)[0])
    specs = [sc.ExitSpec(s, min(r, 0.025 / (0.001 * (1 + s))), t, hold) for s, r, t in SPECS]
    acc = np.zeros((len(rels) * 4, len(SPECS), 3))
    names = [n for src, n, lane in rels if src == "lib" and lane == LIB_LANE]
    for path in files:
        sym = os.path.basename(path)[:-4]
        screen_book._STATES.clear()
        screen_book._GROUPS.clear()
        fine, one = cs.load(path)
        screen_book.REFERENCE = ref
        cut = int(np.searchsorted(fine.t, last))
        fine = sc.Bars(*(getattr(fine, k)[:cut + hold] for k in "tohlcv"))
        one = sc.Bars(*(getattr(one, k)[:int(np.searchsorted(one.t, last))] for k in "tohlcv"))
        own = sc.LaneSet(one, (1, 5, 15))
        lib, lib_at = library_states(one, names, first)
        row = {n: k for k, n in enumerate(names)}
        for ri, (src, name, lane) in enumerate(rels):
            try:
                if src == "lib" and lane == LIB_LANE:
                    s = lib[row[name]]
                    new = np.flatnonzero((s != 0) & (s != np.r_[0, s[:-1]]))
                    idx, d = lib_at[new], s[new]
                else:
                    idx, d = cs.signals(sym, one, own, src, name, lane)
                    idx, d = np.asarray(idx), np.asarray(d, np.int8)
            except Exception as e:
                print(sym, src, name, lane, type(e).__name__, str(e)[:80], flush=True)
                continue
            if not len(idx):
                continue
            keep = one.t[idx] >= first
            idx, d = idx[keep], d[keep]
            at = np.searchsorted(fine.t, one.t[idx] + 60000) - 1
            ok = (at >= 0) & (at < len(fine) - 1)
            at, d = at[ok], d[ok]
            for mi, mode in enumerate((1, -1)):
                for si, side in enumerate((1, -1)):
                    ii = at[d * mode == side].astype(np.int32)
                    if not len(ii):
                        continue
                    tr = sc.simulate(fine, ii, np.full(len(ii), side, np.int8), specs, cost=0.001)
                    if not len(tr):
                        continue
                    net = tr["ret"].astype(float) - 0.001
                    k = ri * 4 + mi * 2 + si
                    acc[k, :, 0] += np.bincount(tr["cfg"], np.where(net > 0, net, 0), len(SPECS))
                    acc[k, :, 1] += np.bincount(tr["cfg"], np.where(net > 0, 0, -net), len(SPECS))
                    acc[k, :, 2] += np.bincount(tr["cfg"], minlength=len(SPECS))
        print("done", sym, flush=True)
    np.save(out, acc)
    return out


def main(data, out, day, days, coins, workers):
    files = sorted(os.path.join(data, f) for f in os.listdir(data) if f.endswith(".npz"))
    ref = next(f for f in files if os.path.basename(f).startswith("BTC-"))
    order = json.load(open(os.path.join(os.path.dirname(data.rstrip("/")), "syms.json")))  # by volume
    have = {os.path.basename(f)[:-4]: f for f in files}
    ranked = [have[s] for s in order if s in have]
    pick = ranked[::max(1, len(ranked) // coins)][:coins]
    if day > 31:  # a date: data that is not one month per directory
        first = cs.day_ms(day)
    else:
        first = (cs.month_start(os.path.basename(data.rstrip("/"))[-6:]) + (day - 1) * 86400) * 1000
    last = first + days * 86_400_000
    rels = relations()
    if os.environ.get("SCREEN_SOURCE"):  # screen one signal source only
        rels = [r for r in rels if r[0] == os.environ["SCREEN_SOURCE"]]
    print("relations", len(rels), "configs", len(rels) * 4 * len(SPECS), "coins", len(pick), flush=True)
    parts = [(pick[i::workers], rels, first, last, ref, f"{out}.part{i}.npy") for i in range(workers)]
    with mp.get_context("fork").Pool(workers) as pool:
        done = pool.map(work, parts)
    acc = sum(np.load(p) for p in done)
    for p in done:
        os.remove(p)
    np.savez(out, acc=acc)
    json.dump(rels, open(out + ".rels.json", "w"))
    print("written", out, flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], *(int(a) for a in sys.argv[3:6]), int(sys.argv[6]) if len(sys.argv) > 6 else 4)
