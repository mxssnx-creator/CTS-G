"""The last 24 hours on 10s candles: every relation x exit, then the stages an order passes.

  grid  <datadir> <sigdir> <out>              totals per relation x exit: selection (the days before, 1m exits)
                                              and the last 24 h (10s exits); hourly totals per exit
  pick  <out> <picks.json> [per_step]         per relation and TP step the exit that did best BEFORE the day; with
                                              per_step only the best that many per TP step (for the trade tape)
  tape  <datadir> <sigdir> <picks.json> <tape.npz>
                                              every trade of the picks, both periods, in close order

<datadir> holds gate_day.py files, <sigdir> the output of exit_opt.py signals over them. Taker costs 0.10 %
round trip (0.15 % as the stress case), one open position per relation, exit and coin, no look-ahead: each period
starts flat and the selection period ends where the judged day starts.
"""
import json
import os
import sys

import numpy as np

import catalog_sim as cs
import exit_opt as ex
from catalog_sim import sc

DAY_MS = 86_400_000
STEPS = (1, 2, 3, 4, 6, 8, 10, 12, 15, 21)
RATIOS = (0.4, 0.8, 1.4, 2.2)
TRAILS = ("off", "b", "only", "bf80-50", "bd80-30", "of80-50", "od30-30", "od80-50")
SPECS = [(s, r, t) for s in STEPS for r in RATIOS for t in TRAILS]
COST, STRESS = 0.001, 0.0015
MIN_N = 60          # trades over all coins a config needs before the day to be picked
PICK_PF = 1.1
TOP_N = 150         # trades before the day a config needs to enter the per-step top list


def day_start(data: str) -> int:
    return json.load(open(os.path.join(data, "meta.json")))["now"] - DAY_MS


def periods(path: str, start: int):
    """(exit series, first ms, last ms) of the selection period and of the judged day."""
    fine, one = cs.load(path)
    cut = int(np.searchsorted(one.t, start))
    before = sc.Bars(*(getattr(one, k)[:cut] for k in "tohlcv"))
    return (before, int(before.t[0]), start), (fine, start, start + DAY_MS)


def specs_for(hold: int, specs=SPECS):
    return [ex.spec_of(*s, hold) for s in specs]


def _grid(arg):
    files, rels, keys, start, sigdir, out = arg
    sc.MIN_SL = 0.001
    ns = len(SPECS)
    acc = np.zeros((len(rels), ns, 2, 4), np.float32)  # win, loss, n, stressed net
    hours = np.zeros((ns, 24, 3))  # judged day: win, loss, n per exit and hour of the close
    for path in files:
        sym = os.path.basename(path)[:-4]
        try:
            z = np.load(os.path.join(sigdir, sym + ".npz"))
        except FileNotFoundError:
            print("no signals", sym, flush=True)
            continue
        spans = periods(path, start)
        for p, (bars, first, last) in enumerate(spans):
            specs = specs_for(cs.hold(bars))
            for ri, (src, name, lane, mode, side) in enumerate(rels):
                ii = ex.entries(bars, z, keys[(src, name, lane)], mode, side)
                if not len(ii):
                    continue
                ii = ii[(bars.t[ii] >= first) & (bars.t[ii] < last)]
                if not len(ii):
                    continue
                tr = sc.simulate(bars, ii, np.full(len(ii), side, np.int8), specs, cost=COST)
                if not len(tr):
                    continue
                cfg = tr["cfg"].astype(np.int64)
                net = tr["ret"].astype(float) - COST
                win, loss = np.where(net > 0, net, 0), np.where(net > 0, 0, -net)
                got = acc[ri, :, p]
                got[:, 0] += np.bincount(cfg, win, ns).astype(np.float32)
                got[:, 1] += np.bincount(cfg, loss, ns).astype(np.float32)
                got[:, 2] += np.bincount(cfg, minlength=ns).astype(np.float32)
                got[:, 3] += np.bincount(cfg, net - (STRESS - COST), ns).astype(np.float32)
                if p == 1:
                    hour = np.clip((bars.t[tr["exit_i"]] - start) // 3_600_000, 0, 23)
                    flat = cfg * 24 + hour
                    for k, values in enumerate((win, loss, None)):
                        hours[..., k] += np.bincount(flat, values, ns * 24).reshape(ns, 24)
        z.close()
        print("done", sym, flush=True)
    np.save(out + ".acc.npy", acc)
    np.save(out + ".hours.npy", hours)
    return out


def grid(data, sigdir, out):
    rels, keys = ex.load_rels(sigdir)
    files = ex.coin_files(data)
    start = day_start(data)
    print("relations", len(rels), "exits", len(SPECS), "coins", len(files), flush=True)
    parts = [(files[i::ex.WORKERS], rels, keys, start, sigdir, f"{out}.part{i}") for i in range(ex.WORKERS)]
    done = ex.pool(_grid, parts)
    acc = np.zeros((len(rels), len(SPECS), 2, 4), np.float32)
    hours = 0
    for p in done:
        acc += np.load(p + ".acc.npy")
        hours = hours + np.load(p + ".hours.npy")
        os.remove(p + ".acc.npy")
        os.remove(p + ".hours.npy")
    np.save(out + ".acc.npy", acc)
    np.save(out + ".hours.npy", hours)
    json.dump({"rels": rels, "coins": len(files), "start": start, "specs": SPECS}, open(out + ".json", "w"))
    print("written", out, flush=True)


def pick(out, picks_path, per_step=0):
    """Per relation and TP step the exit with the best PF before the day (MIN_N trades, PF >= PICK_PF, still
    positive with the stress cost). The day itself plays no part in the choice."""
    acc = np.load(out + ".acc.npy", mmap_mode="r")
    rels = json.load(open(out + ".json"))["rels"]
    picks = []
    for step in STEPS:
        cols = [j for j, s in enumerate(SPECS) if s[0] == step and not ex.never_arms(s[2])]
        sel = np.asarray(acc[:, cols, 0])
        win, loss, n, stressed = (sel[..., k].astype(float) for k in range(4))
        score = np.where((n >= MIN_N) & (stressed > 0), win / np.maximum(loss, 1e-12), 0.0)
        for ri in np.flatnonzero(score.max(1) >= PICK_PF):
            k = _best(score[ri], cols)
            j = cols[k]
            picks.append({"rel": rels[ri], "step": step, "ratio": SPECS[j][1], "trail": SPECS[j][2], "spec": j,
                          "pf": round(float(score[ri, k]), 4), "n": int(n[ri, k])})
    if int(per_step):
        top = []
        for step in STEPS:  # the best before the day, on enough trades to mean something
            rows = sorted((p for p in picks if p["step"] == step and p["n"] >= TOP_N), key=lambda p: -p["pf"])
            top += rows[:int(per_step)]
        picks = top
    json.dump(picks, open(picks_path, "w"), separators=(",", ":"))
    print("picks", len(picks), "relations", len({tuple(p["rel"]) for p in picks}), flush=True)


def _best(score, cols) -> int:
    """Best exit of one relation and step; among those within 0.02 of it the lowest stop ratio."""
    top = score.max()
    return min((k for k in range(len(cols)) if score[k] >= top - 0.02), key=lambda k: (SPECS[cols[k]][1], -score[k]))


TRADE = [("pick", "i4"), ("coin", "i2"), ("day", "i1"), ("t", "i8"), ("x", "i8"), ("net", "f4")]


def _tape(arg):
    files, picks, keys, start, sigdir, out = arg
    sc.MIN_SL = 0.001
    by_rel = {}
    for i, p in enumerate(picks):
        by_rel.setdefault(tuple(p["rel"]), []).append(i)
    rows = []
    for ci, path in files:
        sym = os.path.basename(path)[:-4]
        try:
            z = np.load(os.path.join(sigdir, sym + ".npz"))
        except FileNotFoundError:
            continue
        for p, (bars, first, last) in enumerate(periods(path, start)):
            hold = cs.hold(bars)
            for (src, name, lane, mode, side), members in by_rel.items():
                ii = ex.entries(bars, z, keys[(src, name, lane)], mode, side)
                if not len(ii):
                    continue
                ii = ii[(bars.t[ii] >= first) & (bars.t[ii] < last)]
                if not len(ii):
                    continue
                specs = specs_for(hold, [SPECS[picks[i]["spec"]] for i in members])
                tr = sc.simulate(bars, ii, np.full(len(ii), side, np.int8), specs, cost=COST)
                if not len(tr):
                    continue
                r = np.zeros(len(tr), TRADE)
                r["pick"], r["coin"], r["day"] = np.asarray(members, np.int32)[tr["cfg"]], ci, p
                r["t"], r["x"] = bars.t[tr["entry_i"]], bars.t[tr["exit_i"]]
                r["net"] = tr["ret"] - COST
                rows.append(r)
        z.close()
        print("done", sym, flush=True)
    np.save(out, np.concatenate(rows) if rows else np.zeros(0, TRADE))
    return out


def tape(data, sigdir, picks_path, out):
    rels, keys = ex.load_rels(sigdir)
    picks = json.load(open(picks_path))
    files = list(enumerate(ex.coin_files(data)))
    parts = [(files[i::ex.WORKERS], picks, keys, day_start(data), sigdir, f"{out}.part{i}.npy")
             for i in range(ex.WORKERS)]
    done = ex.pool(_tape, parts)
    rows = np.concatenate([np.load(p) for p in done])
    for p in done:
        os.remove(p)
    rows = rows[np.argsort(rows["x"], kind="stable")]
    np.savez_compressed(out, rows=rows, coins=[os.path.basename(f)[:-4] for _, f in files])
    print("written", out, "trades", len(rows), flush=True)


if __name__ == "__main__":
    {"grid": grid, "pick": pick, "tape": tape}[sys.argv[1]](*sys.argv[2:])
