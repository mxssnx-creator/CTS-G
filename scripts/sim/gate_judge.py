"""The last days on 10-second candles: which Sets of x01 and which TP 1-12 candidates still succeed.

  rows    <out set.json> <out rels.json> <current screen set.json> <select.json> ...
  trades  <10s dir> <sigdir> <set.json> <tape.npz>
  judge   <set.json> <tape.npz> <first judged YYYYMMDD> <days> <result.json>

<10s dir> holds catalog_sim.py fetch files (Gate.io monthly 10s candles); signals come from the 1m bars built from
them (exit_opt.py signals), entries at the next 10s bar, stop and target checked bar by bar on 10s, 4 h holds (or a
row's own). Stages as in the lanes, their history from the start of the month; a row is judged on the orders that
passed both in the judged days. Candidates: one exit per signal, side and TP step (the better weaker selection month),
at most PER_STEP a step.
"""
import collections
import json
import os
import sys

import numpy as np

import catalog_sim as cs
import exit_opt as ex
from catalog_sim import sc
import lane_book

STAGES = ((10, 1.1), (5, 1.0))
PER_STEP = 20
COST, STRESS = 0.001, 0.0015
DT = [("cfg", "i4"), ("coin", "i2"), ("t", "i8"), ("x", "i8"), ("net", "f4")]


def split(row):
    """A screen set row: [source, name, lane, mode, step, ratio, side, trail, gate?, {"hold", "weight"}?]."""
    extra = row[-1] if isinstance(row[-1], dict) else {}
    return row[:8], extra


def rows(out_set, out_rels, current, *selections):
    have = json.load(open(current))
    seen = {(r[0], r[1], r[2], r[3], r[4], r[6]) for r in (split(x)[0] for x in have)}
    best = {}
    for path in selections:
        for r in json.load(open(path)):
            key = (r["src"], r["name"], r["lane"], r["mode"], r["step"], r["side"])
            if key not in seen and (key not in best or min(r["okt"], r["nov"]) > min(best[key]["okt"], best[key]["nov"])):
                best[key] = r
    new, trades = [], set()
    count = collections.Counter()
    for r in sorted(best.values(), key=lambda r: -min(r["okt"], r["nov"])):
        same = (r["step"], r["ratio"], r["trail"], r["lane"], r["side"], r["okt"], r["nov"], tuple(r["n"]))
        if count[r["step"]] < PER_STEP and same not in trades:  # a faded signal and its followed opposite once
            trades.add(same)
            count[r["step"]] += 1
            new.append([r["src"], r["name"], r["lane"], r["mode"], r["step"], r["ratio"], r["side"], r["trail"],
                        {"new": 1, "okt": r["okt"], "nov": r["nov"]}])
    got = have + new
    json.dump(got, open(out_set, "w"), separators=(",", ":"))
    json.dump(sorted({(r[0], r[1], r[2], r[3], r[6]) for r in (split(x)[0] for x in got)}), open(out_rels, "w"))
    print("rows", len(got), "current", len(have), "new", len(new), "per TP", dict(sorted(count.items())), flush=True)


def _trades(arg):
    files, items, keys, sigdir, out = arg
    sc.MIN_SL = 0.001
    groups = collections.defaultdict(list)
    for i, row in enumerate(items):
        r, extra = split(row)
        groups[(r[0], r[1], r[2], r[3], r[6], int(extra.get("hold") or 240))].append(i)
    got = []
    for ci, path in files:
        sym = os.path.basename(path)[:-4]
        try:
            z = np.load(os.path.join(sigdir, sym + ".npz"))
        except FileNotFoundError:
            continue
        fine = cs.load(path)[0]
        for (src, name, lane, mode, side, hold), members in groups.items():
            ii = ex.entries(fine, z, keys[(src, name, lane)], mode, side)
            if not len(ii):
                continue
            specs = []
            for i in members:
                r = items[i]
                step = r[4]
                specs.append(sc.ExitSpec(step, min(r[5], 0.025 / (COST * (1 + step))), r[7], hold * 6))  # 10s bars
            tr = sc.simulate(fine, ii, np.full(len(ii), side, np.int8), specs, cost=COST)
            if len(tr):
                part = np.zeros(len(tr), DT)
                part["cfg"], part["coin"] = np.asarray(members, np.int32)[tr["cfg"]], ci
                part["t"], part["x"] = fine.t[tr["entry_i"]], fine.t[tr["exit_i"]] + 10_000
                part["net"] = tr["ret"] - COST
                got.append(part)
        z.close()
        print("done", sym, flush=True)
    np.save(out, np.concatenate(got) if got else np.zeros(0, DT))
    return out


def trades(data, sigdir, set_path, out):
    items = json.load(open(set_path))
    _, keys = ex.load_rels(sigdir)
    files = list(enumerate(ex.coin_files(data)))
    done = ex.pool(_trades, [(files[i::ex.WORKERS], items, keys, sigdir, f"{out}.part{i}.npy") for i in range(ex.WORKERS)])
    tape = np.concatenate([np.load(p) for p in done])
    for p in done:
        os.remove(p)
    order = np.lexsort((tape["x"], tape["cfg"]))
    np.savez_compressed(out, rows=tape[order], coins=[os.path.basename(f)[:-4] for _, f in files])
    print("written", out, "trades", len(tape), "coins", len(files), flush=True)


def judge(set_path, tape_path, first, days, out):
    items = json.load(open(set_path))
    z = np.load(tape_path)
    tape = z["rows"]
    start = cs.day_ms(first)
    end = start + int(days) * 86_400_000
    cut = np.searchsorted(tape["cfg"], np.arange(len(items) + 1))
    result = []
    passed = {}
    for i, row in enumerate(items):
        r, extra = split(row)
        m = tape[cut[i]:cut[i + 1]]
        depth = np.array(lane_book.cascade([(int(t), 0, int(x), float(n), 0.0) for t, x, n in zip(m["t"], m["x"], m["net"])],
                                           STAGES)) if len(m) else np.zeros(0, int)
        sel = m[(depth >= 2) & (m["t"] >= start) & (m["t"] < end)] if len(m) else m
        v = sel["net"].astype(float)
        won, lost = float(v[v > 0].sum()), float(-v[v <= 0].sum())
        passed[i] = sel
        result.append({"row": row, "new": bool(extra.get("new")), "n": int(len(v)), "won": won, "lost": lost,
                       "pf": round(won / lost, 3) if lost > 0 else (9.9 if won > 0 else 0.0),
                       "stress": round(float((v - (STRESS - COST)).sum()) * 100, 1), "net": round((won - lost) * 100, 1)})
    json.dump({"coins": int(len(z["coins"])), "first": first, "days": int(days), "rows": result}, open(out, "w"))

    def pooled(ids):
        w, l = sum(result[i]["won"] for i in ids), sum(result[i]["lost"] for i in ids)
        v = np.concatenate([passed[i] for i in ids]) if ids else tape[:0]
        day = np.bincount(((v["x"] - start) // 86_400_000).clip(0, int(days) - 1).astype(int), v["net"], int(days))
        hour = np.bincount(((v["x"] - start) // 3_600_000).clip(0, int(days) * 24 - 1).astype(int), v["net"], int(days) * 24)
        traded = np.bincount(((v["x"] - start) // 3_600_000).clip(0, int(days) * 24 - 1).astype(int), minlength=int(days) * 24)
        return (f"PF {w / l if l else 0:.2f} n {len(v):6d} netto {(w - l) * 100:+7.0f} Tage+ {int((day > 0).sum())}/{days} "
                f"Std+ {float((hour[traded > 0] > 0).mean() * 100) if (traded > 0).any() else 0:.0f}%")

    for label, ids in (("aktuell x01", [i for i, x in enumerate(result) if not x["new"]]),
                       ("neue Kandidaten", [i for i, x in enumerate(result) if x["new"]])):
        print(f"{label:16s} {len(ids):4d} Sets | {pooled(ids)}", flush=True)
        steps = collections.defaultdict(list)
        for i in ids:
            steps[result[i]["row"][4]].append(i)
        for step in sorted(steps):
            ok = [i for i in steps[step] if result[i]["n"] >= 20 and result[i]["pf"] >= 1.1]
            print(f"   TP{step:<3} {len(steps[step]):3d} Sets, {len(ok):3d} bestanden | alle: {pooled(steps[step])}", flush=True)


if __name__ == "__main__":
    {"rows": rows, "trades": trades, "judge": judge}[sys.argv[1]](*sys.argv[2:])
