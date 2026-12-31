"""Which exit (TP step x stop ratio up to 2.2 x trail type) each signal relation and each TP step should use.

  signals <datadir> <relations.json> <sigdir> <first YYYYMMDD> <days> [k]  signal bars per coin (every k-th coin)
  grid    <datadir> <sigdir> <out.npz> <first> <days> <every k-th coin> every exit, totals (the selection period)
  pick    <grid.npz> <picks.json>                                       per relation, step and trail family the best
  judge   <datadir> <sigdir> <picks.json> <out.npz> <first,days> ...    the picks on every coin, totals per period

relations.json: rows [source, name, lane, mode, side]. Signals are computed once from data that starts before the
first period (warm-up). Trail types: off (fixed target), a, b, only, and bracket (b) / trailing-only (o) with a fixed
(f) or dynamic (d, ratio x (peak - entry)) gap (names as strategy_core.trail_params). Taker costs, one open position per relation, exit, coin.
"""
import json
import multiprocessing as mp
import os
import sys

import numpy as np

import catalog_sim as cs
import catalog_screen as scr
from catalog_sim import sc, screen_book

WORKERS = 4
STEPS = (1, 2, 3, 4, 6, 8, 10, 12, 15, 21)
RATIOS = (0.4, 0.8, 1.0, 1.4, 1.8, 2.2)
ARMS, GIVES, DYN = (30, 80, 120), (20, 50), (20, 30, 40, 50)
TRAILS = (["off", "a", "b", "only"]
          + [f"{k}f{a}-{g}" for k in "bo" for a in ARMS for g in GIVES]
          + [f"{k}d{a}-{r}" for k in "bo" for a in ARMS for r in DYN])
SPECS = [(s, r, t) for s in STEPS for r in RATIOS for t in TRAILS]
FAMILIES = {"fest": ("off",), "a/b": ("a", "b"), "nur Trailing": ("only",), "TP+SL+Trail fixed": ("bf",),
            "TP+SL+Trail dynamic": ("bd",), "nur Trail fixed": ("of",), "nur Trail dynamic": ("od",)}
MIN_N = 40  # trades an exit needs in the selection period (on the sampled coins)
MIN_PICK_PF = 1.1  # an exit below this PF in the selection period is not taken to the other periods
MEMBER_PF = 1.2  # a relation joins a TP step's default when one of the step's exits reaches this
COSTS = (0.001, 0.0015)  # round trip as charged, and with slippage on top
LOW_RATIO = 0.8  # stop ratios up to this are preferred; wider ones only where these do not carry a step


def family(trail: str) -> str:
    for name, keys in FAMILIES.items():
        if trail in keys or (trail[:2] in keys and len(trail) > 2):
            return name
    raise KeyError(trail)


def never_arms(trail: str) -> bool:
    """A bracket trail that arms only beyond the target is the fixed target under another name."""
    return trail[:2] in ("bf", "bd") and int(trail[2:].split("-")[0]) >= 100


def spec_of(step: int, ratio: float, trail: str, hold: int):
    # stops are never wider than 2.5 %, as live
    return sc.ExitSpec(step, min(ratio, 0.025 / (0.001 * (1 + step))), trail, hold)


def coin_files(data: str) -> list:
    return sorted(os.path.join(data, f) for f in os.listdir(data) if f.endswith(".npz"))


def reference(files: list) -> str:
    return next(f for f in files if os.path.basename(f).startswith(("BTC-", "BTC_")))


def pool(fn, parts: list) -> list:
    with mp.get_context("fork").Pool(WORKERS) as p:
        return p.map(fn, parts)


# ------------------------------------------------------------------ signals
def _signals(arg):
    files, rels, first, last, ref_path, sigdir = arg
    screen_book.HISTORY_MS = 0
    ref = cs.load(ref_path)[1]
    keys = sorted({r[:3] for r in rels})
    names = [n for src, n, lane in keys if src == "lib" and lane == scr.LIB_LANE]
    for path in files:
        sym = os.path.basename(path)[:-4]
        if os.path.exists(os.path.join(sigdir, sym + ".npz")):  # a stopped run is taken up where it ended
            continue
        screen_book._STATES.clear()
        screen_book._GROUPS.clear()
        fine, one = cs.load(path)
        one = sc.Bars(*(getattr(one, k)[:int(np.searchsorted(one.t, last))] for k in "tohlcv"))
        screen_book.REFERENCE = ref
        own = sc.LaneSet(one, (1, 5, 15))
        lib, lib_at = scr.library_states(one, names, first) if names else (None, None)
        row = {n: k for k, n in enumerate(names)}
        out = {}
        for k, (src, name, lane) in enumerate(keys):
            try:
                if src == "lib" and lane == scr.LIB_LANE:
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
            idx, d = idx[keep], np.asarray(d)[keep]
            out[f"t{k}"] = one.t[idx]  # open time of the 1m bar the signal closed on
            out[f"d{k}"] = d.astype(np.int8)
        np.savez_compressed(os.path.join(sigdir, sym + ".tmp.npz"), **out)
        os.replace(os.path.join(sigdir, sym + ".tmp.npz"), os.path.join(sigdir, sym + ".npz"))
        print("done", sym, flush=True)


def signals(data, rel_path, sigdir, day, days, every=1):
    os.makedirs(sigdir, exist_ok=True)
    rels = [tuple(r) for r in json.load(open(rel_path))]
    ref = reference(coin_files(data))
    files = coin_files(data)[::int(every)]
    first = cs.day_ms(day)
    parts = [(files[i::WORKERS], rels, first, first + int(days) * 86_400_000, ref, sigdir)
             for i in range(WORKERS)]
    pool(_signals, parts)
    json.dump(rels, open(os.path.join(sigdir, "relations.json"), "w"))
    print("signals written", len(files), "coins", len({r[:3] for r in rels}), "signals", flush=True)


def entries(fine, z, k: int, mode: int, side: int) -> np.ndarray:
    """Exit-series indices (the signal bar) of one relation on one coin."""
    if f"t{k}" not in z.files:
        return np.zeros(0, np.int32)
    t, d = z[f"t{k}"], z[f"d{k}"]
    at = np.searchsorted(fine.t, t + 60000) - 1
    ok = (at >= 0) & (at < len(fine) - 1) & (d * mode == side)
    return at[ok].astype(np.int32)


def add(a: np.ndarray, cfg: np.ndarray, period: np.ndarray, net: np.ndarray, ns: int, np_: int) -> None:
    flat = cfg.astype(np.int64) * np_ + period
    a[..., 0] += np.bincount(flat, np.where(net > 0, net, 0), ns * np_).reshape(ns, np_)
    a[..., 1] += np.bincount(flat, np.where(net > 0, 0, -net), ns * np_).reshape(ns, np_)
    a[..., 2] += np.bincount(flat, minlength=ns * np_).reshape(ns, np_)


# ------------------------------------------------------------------ the whole grid, selection period
def _grid(arg):
    files, rels, keys, first, last, sigdir, out = arg
    sc.MIN_SL = 0.001
    acc = np.zeros((len(rels), len(SPECS), 1, 3))
    for path in files:
        sym = os.path.basename(path)[:-4]
        fine, _ = cs.load(path)
        hold = cs.hold(fine)
        cut = int(np.searchsorted(fine.t, last))
        fine = sc.Bars(*(getattr(fine, k)[:cut + hold] for k in "tohlcv"))
        specs = [spec_of(*s, hold) for s in SPECS]
        with np.load(os.path.join(sigdir, sym + ".npz")) as z:
            for ri, (src, name, lane, mode, side) in enumerate(rels):
                ii = entries(fine, z, keys[(src, name, lane)], mode, side)
                ii = ii[(fine.t[ii] >= first) & (fine.t[ii] < last)]
                if not len(ii):
                    continue
                tr = sc.simulate(fine, ii, np.full(len(ii), side, np.int8), specs, cost=0.001)
                if len(tr):
                    add(acc[ri], tr["cfg"], np.zeros(len(tr), np.int64), tr["ret"].astype(float) - 0.001, len(SPECS), 1)
        print("done", sym, flush=True)
    np.save(out, acc.astype(np.float32))
    return out


def load_rels(sigdir):
    rels = [tuple(r) for r in json.load(open(os.path.join(sigdir, "relations.json")))]
    keys = {k: i for i, k in enumerate(sorted({r[:3] for r in rels}))}
    return rels, keys


def grid(data, sigdir, out, day, days, every):
    rels, keys = load_rels(sigdir)
    files = coin_files(data)[::int(every)]
    first = cs.day_ms(day)
    print("relations", len(rels), "exits", len(SPECS), "coins", len(files), flush=True)
    parts = [(files[i::WORKERS], rels, keys, first, first + int(days) * 86_400_000, sigdir, f"{out}.part{i}.npy")
             for i in range(WORKERS)]
    done = pool(_grid, parts)
    acc = sum(np.load(p).astype(np.float64) for p in done)
    for p in done:
        os.remove(p)
    np.savez_compressed(out, acc=acc[:, :, 0], coins=len(files))
    json.dump(rels, open(out + ".rels.json", "w"))
    print("written", out, flush=True)


def best_low(pf: np.ndarray, js: list) -> int:
    """Index of the best exit, the lowest stop ratio winning among those within 0.02 of the best PF."""
    top = max(pf[j] for j in js)
    return min((j for j in js if pf[j] >= top - 0.02), key=lambda j: (SPECS[j][1], -pf[j]))


def step_default(acc: np.ndarray, step: int, members: list) -> tuple:
    """(spec index, pooled PF, trades, relations) of one TP step over the relations that carry it."""
    tot = acc[members].sum(0)
    win, loss, n = tot[:, 0], tot[:, 1], tot[:, 2]
    pf = np.where(n >= MIN_N * 3, win / np.maximum(loss, 1e-12), 0.0)
    cols = [j for j, sp in enumerate(SPECS) if sp[0] == step]
    low = [j for j in cols if SPECS[j][1] <= LOW_RATIO]
    j = best_low(pf, low)
    if pf[j] < MIN_PICK_PF:  # the low stops do not carry this step: up to the widest ratio
        j = best_low(pf, cols)
    return j, float(pf[j]), int(n[j]), len(members)


def pick(grid_path, out):
    """picks: per relation, step and trail family the best exit, plus one default per step (family "Standard")."""
    acc = np.load(grid_path)["acc"]
    rels = json.load(open(grid_path + ".rels.json"))
    win, loss, n = acc[..., 0], acc[..., 1], acc[..., 2]
    score = np.where(n >= MIN_N, win / np.maximum(loss, 1e-12), 0.0)
    cols = {(s, f): [j for j, sp in enumerate(SPECS) if sp[0] == s and family(sp[2]) == f and not never_arms(sp[2])]
            for s in STEPS for f in FAMILIES}
    picks, defaults, used = [], {}, set()
    for step in STEPS:
        of_step = [j for j, sp in enumerate(SPECS) if sp[0] == step]
        members = [i for i in range(len(rels)) if score[i, of_step].max() >= MEMBER_PF]
        if not members:
            continue
        j, pf, trades, k = step_default(acc, step, members)
        low = [c for c in of_step if SPECS[c][1] <= LOW_RATIO]
        tot = acc[members].sum(0)
        pooled = np.where(tot[:, 2] >= MIN_N * 3, tot[:, 0] / np.maximum(tot[:, 1], 1e-12), 0.0)
        defaults[step] = {"ratio": SPECS[j][1], "trail": SPECS[j][2], "pf": round(pf, 4), "n": trades, "relations": k,
                          "best_low": round(float(pooled[low].max()), 4),
                          "by_ratio": {str(r): round(float(max(pooled[c] for c in of_step if SPECS[c][1] == r)), 4)
                                       for r in RATIOS},
                          "by_family": {f: round(float(pooled[cols[(step, f)]].max()), 4) for f in FAMILIES}}
        wide = best_low(pooled, of_step)  # the best with any stop up to the widest, judged next to the default
        defaults[step]["wide"] = {"ratio": SPECS[wide][1], "trail": SPECS[wide][2], "pf": round(float(pooled[wide]), 4)}
        for i in members:
            used.add(i)
            for fam, c in (("Standard", j), ("Weit", wide)):
                picks.append({"rel": rels[i], "step": step, "family": fam, "ratio": SPECS[c][1], "trail": SPECS[c][2],
                              "pf": round(float(score[i, c]), 4), "n": int(n[i, c])})
    for ri, rel in enumerate(rels):
        for (step, fam), js in cols.items():
            j = best_low(score[ri], js)
            if score[ri, j] >= MIN_PICK_PF:
                used.add(ri)
                picks.append({"rel": rel, "step": step, "family": fam, "ratio": SPECS[j][1], "trail": SPECS[j][2],
                              "pf": round(float(score[ri, j]), 4), "n": int(n[ri, j])})
    json.dump(picks, open(out, "w"), separators=(",", ":"))
    json.dump(defaults, open(out + ".defaults.json", "w"), indent=1)
    json.dump([rels[i] for i in sorted(used)], open(out + ".rels.json", "w"))
    print("picks", len(picks), "relations", len(used), flush=True)


# ------------------------------------------------------------------ the picks on every coin
def _judge(arg):
    files, picks, rels, keys, periods, sigdir, out = arg
    sc.MIN_SL = 0.001
    by_rel = {}
    for i, p in enumerate(picks):
        by_rel.setdefault(tuple(p["rel"]), []).append(i)
    np_ = len(periods)
    edges = np.array([p[0] for p in periods] + [periods[-1][1]], np.int64)
    acc = np.zeros((len(picks), np_, 2, 3))  # costs 0.10 % and, stressed, 0.15 %
    for path in files:
        sym = os.path.basename(path)[:-4]
        fine, _ = cs.load(path)
        hold = cs.hold(fine)
        cut = int(np.searchsorted(fine.t, periods[-1][1]))
        fine = sc.Bars(*(getattr(fine, k)[:cut + hold] for k in "tohlcv"))
        with np.load(os.path.join(sigdir, sym + ".npz")) as z:
            for rel, members in by_rel.items():
                src, name, lane, mode, side = rel
                ii = entries(fine, z, keys[(src, name, lane)], mode, side)
                if not len(ii):
                    continue
                specs = [spec_of(picks[i]["step"], picks[i]["ratio"], picks[i]["trail"], hold) for i in members]
                dirs = np.full(len(ii), side, np.int8)
                for p, (first, last) in enumerate(periods):  # each period starts flat
                    sel = (fine.t[ii] >= first) & (fine.t[ii] < last)
                    if not sel.any():
                        continue
                    tr = sc.simulate(fine, ii[sel], dirs[sel], specs, cost=0.001)
                    if not len(tr):
                        continue
                    for c, cost in enumerate(COSTS):
                        a = np.zeros((len(members), 1, 3))
                        add(a, tr["cfg"], np.zeros(len(tr), np.int64), tr["ret"].astype(float) - cost, len(members), 1)
                        acc[members, p, c] += a[:, 0]
        print("done", sym, flush=True)
    np.save(out, acc)
    return out


def judge(data, sigdir, picks_path, out, *spans):
    rels, keys = load_rels(sigdir)
    picks = json.load(open(picks_path))
    periods = []
    for arg in spans:
        day, days = arg.split(",")
        periods.append((cs.day_ms(day), cs.day_ms(day) + int(days) * 86_400_000))
    files = coin_files(data)
    parts = [(files[i::WORKERS], picks, rels, keys, periods, sigdir, f"{out}.part{i}.npy") for i in range(WORKERS)]
    done = pool(_judge, parts)
    acc = sum(np.load(p) for p in done)
    for p in done:
        os.remove(p)
    np.savez_compressed(out, acc=acc, coins=len(files))
    print("written", out, flush=True)


if __name__ == "__main__":
    {"signals": signals, "grid": grid, "pick": pick, "judge": judge}[sys.argv[1]](*sys.argv[2:])
