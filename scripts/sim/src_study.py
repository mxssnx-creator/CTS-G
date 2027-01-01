"""Every signal source behind the two stages: which ones to trade.

  run     <datadir> <sigdir> <out.npz>
  select  <sigdir> <out.npz> <current.json> <picked.json>

<sigdir> holds exit_opt.py signals (from 3 October) for source "src" relations. A config (source:range, lane,
follow or fade, side, TP step, stop ratio, fixed target and stop) is judged over all coins behind the lanes' two
stages, three weeks each in October, November and December. Chosen on October and November only: stage-2 PF at
least SELECT_PF with SELECT_N orders in both; December is not looked at for the choice.
"""
import json
import os
import sys

import numpy as np

import catalog_sim as cs
import exit_opt as ex
from catalog_sim import sc
import lane_book
import pool_study as ps

STEPS = (8, 10, 15, 21)
RATIOS = (1.0, 1.5, 2.5)
EXITS = [(s, r) for s in STEPS for r in RATIOS]
PERIODS = (("20261003", 28), ("20261103", 28), ("20261203", 28))   # a week of stage history, then three judged
SELECT_PF, SELECT_N = 1.2, 40
COST = 0.001
BEST_PER_SIGNAL = 1


def _run(arg):
    share, rels, keys, files, sigdir, out = arg
    sc.MIN_SL = 0.001
    coins = []
    for path in files:
        bars = cs.load(path)[0]
        coins.append((bars, np.load(os.path.join(sigdir, os.path.basename(path)))))
    got = np.zeros((len(share), len(EXITS), len(PERIODS), 3))
    for row, ri in enumerate(share):
        src, name, lane, mode, side = rels[ri]
        for p, (day, days) in enumerate(PERIODS):
            first, last = cs.day_ms(day), cs.day_ms(day) + days * 86_400_000
            trades = [[] for _ in EXITS]
            for bars, z in coins:
                ii = ex.entries(bars, z, keys[(src, name, lane)], mode, side)
                ii = ii[(bars.t[ii] >= first) & (bars.t[ii] < last)]
                if not len(ii):
                    continue
                cut = sc.Bars(*(getattr(bars, k)[:int(np.searchsorted(bars.t, last))] for k in "tohlcv"))
                specs = [sc.ExitSpec(s, min(r, 0.025 / (COST * (1 + s))), "off", 240) for s, r in EXITS]
                tr = sc.simulate(cut, ii, np.full(len(ii), side, np.int8), specs, cost=COST)
                if not len(tr):
                    continue
                rows = np.zeros(len(tr), ps_dtype)
                rows["t"], rows["x"] = cut.t[tr["entry_i"]], cut.t[tr["exit_i"]] + 60_000
                rows["net"], rows["period"] = tr["ret"] - COST, p
                for e in range(len(EXITS)):
                    trades[e].append(rows[tr["cfg"] == e])
            for e in range(len(EXITS)):
                if not trades[e]:
                    continue
                data = np.concatenate(trades[e])
                data = data[np.argsort(data["x"], kind="stable")]
                s = ps._series(data, cs.day_ms(day) + 7 * 86_400_000, p)
                got[row, e, p] = s["won"], s["lost"], s["n"]
    np.save(out, got)
    return out


ps_dtype = [("t", "i8"), ("x", "i8"), ("net", "f4"), ("period", "i1")]


def run(data, sigdir, out):
    rels, keys = ex.load_rels(sigdir)
    files = [f for f in ex.coin_files(data) if os.path.exists(os.path.join(sigdir, os.path.basename(f)))]
    order = np.random.default_rng(0).permutation(len(rels))  # the slow lanes spread over the workers
    shares = [order[i::ex.WORKERS].tolist() for i in range(ex.WORKERS)]
    parts = [(shares[i], rels, keys, files, sigdir, f"{out}.part{i}.npy") for i in range(ex.WORKERS)]
    done = ex.pool(_run, parts)
    acc = np.zeros((len(rels), len(EXITS), len(PERIODS), 3))
    for share, p in zip(shares, done):
        acc[share] = np.load(p)
        os.remove(p)
    np.savez_compressed(out, acc=acc, coins=len(files))
    print("written", out, "coins", len(files), "configs", len(rels) * len(EXITS), flush=True)


def select(sigdir, out, current_path, picked_path):
    rels, _ = ex.load_rels(sigdir)
    acc = np.load(out)["acc"]
    won, lost, n = acc[..., 0], acc[..., 1], acc[..., 2]
    pf = np.where(lost > 0, won / np.maximum(lost, 1e-12), np.where(won > 0, 9.9, 0.0))
    ok = (n[:, :, 0] >= SELECT_N) & (n[:, :, 1] >= SELECT_N) & (pf[:, :, 0] >= SELECT_PF) & (pf[:, :, 1] >= SELECT_PF)
    chosen = []
    for ri in np.flatnonzero(ok.any(1)):
        e = max(np.flatnonzero(ok[ri]), key=lambda j: min(pf[ri, j, 0], pf[ri, j, 1]))
        chosen.append((int(ri), int(e)))
    def pooled(sel, p):
        w = sum(won[r, e, p] for r, e in sel); l = sum(lost[r, e, p] for r, e in sel)
        return {"pf": round(float(w / l), 3) if l else 0.0, "n": int(sum(n[r, e, p] for r, e in sel)),
                "net": round(float(w - l) * 100, 1)}
    print("configs passing October and November:", int(ok.sum()), "| relations:", len(chosen))
    for p, label in enumerate(("Okt", "Nov", "Dez")):
        print(f"  {label}: {pooled(chosen, p)}")
    have = {(r[0], r[1], r[2], r[3], r[6], float(r[4])) for r in json.load(open(current_path))}
    rows = []
    for ri, e in chosen:
        src, name, lane, mode, side = rels[ri]
        step, ratio = EXITS[e]
        if (src, name, lane, mode, side, float(step)) in have:
            continue
        rows.append({"row": [src, name, lane, mode, step, round(min(ratio, 0.025 / (COST * (1 + step))), 4), side, "off"],
                     "okt": round(float(pf[ri, e, 0]), 2), "nov": round(float(pf[ri, e, 1]), 2),
                     "dez": round(float(pf[ri, e, 2]), 2), "n": [int(n[ri, e, p]) for p in range(3)]})
    rows.sort(key=lambda r: -min(r["okt"], r["nov"]))
    json.dump(rows, open(picked_path, "w"), indent=1)
    for r in rows[:30]:
        print(f"   {r['row'][1]:32s} {r['row'][2]:2d}m {'follow' if r['row'][3] > 0 else 'fade  '} "
              f"{'L' if r['row'][6] > 0 else 'S'} TP{r['row'][4]:<3} {r['row'][5]:4.2f} | Okt {r['okt']} Nov {r['nov']} Dez {r['dez']} n {r['n']}")


if __name__ == "__main__":
    {"run": run, "select": select}[sys.argv[1]](*sys.argv[2:])
