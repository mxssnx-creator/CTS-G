"""Configs of other branches and short TP steps, judged behind the engine's two stages.

  rows    <out.json> <short_tp_rels.json>              the branch profiles (Stable-03#) plus short-TP configs
  trades  <datadir> <sigdir> <rows.json> <tape.npz> <first,days> ...
  judge   <rows.json> <tape.npz> <first,days> <first,days> <out.json> <keep.json>

Stages as in the lanes (lane_book.cascade): each config's closes over all coins, the last 10 at PF 1.1, then the last 5
of the passed ones at PF 1.0. A config is chosen on the first period (stage 2 PF >= CHOOSE_PF on CHOOSE_N orders) and
judged on the second, which plays no part in the choice.
"""
import json
import multiprocessing as mp
import os
import subprocess
import sys

import numpy as np

import catalog_sim as cs
import exit_opt as ex
from catalog_sim import sc
import lane_book

COST = 0.001
STAGES = ((10, 1.1), (5, 1.0))
CHOOSE_PF, CHOOSE_N = 1.2, 30
TRAIL_OF = {"runner": "of100-25", "scalp": "of70-18", "swing": "bf65-40", "extend": "of115-32",  # Stable-03# names,
            "early": "of55-10", "tight": "bf60-15", "late": "bf90-20", "lock": "bf82-12"}                       # same formula
PROFILES = ("scripts/x01_turns.json", "scripts/x01_month_study.json", "scripts/x01_high_tp_balanced.json",
            "scripts/x01_high_tp_diverse.json", "scripts/x01_candidates.json", "scripts/x01_tp_study.json",
            "server/pulse/x01_screen.json")
SHORT = [(step, ratio, trail, mode) for step in (1, 2, 3, 4, 6) for ratio in (1.4, 4.0) for trail in ("off", "od80-50")
         for mode in ("taker", "maker")]


def rows(out, short_rels, ref="origin/Stable-03#"):
    got, seen = [], set()
    for path in PROFILES:
        raw = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True, check=True).stdout
        data = json.loads(raw)
        for r in data if isinstance(data, list) else data.get("rows", []):
            meta = r if isinstance(r, dict) else {}
            c = meta.get("config", r if isinstance(r, list) else None)
            if not c or len(c) < 8:
                continue
            src, name, lane, way, step, ratio, side, trail = c[:8]
            trail = TRAIL_OF.get(trail, trail)
            if meta.get("stopBps"):
                ratio = meta["stopBps"] / 1e4 / (COST * (1 + step))
            row = {"src": src, "name": name, "lane": int(lane), "mode": int(way), "side": int(side), "step": float(step),
                   "ratio": round(float(ratio), 4), "trail": trail, "hold": int(meta.get("hold") or 240), "exec": "taker",
                   "from": path.split("/")[-1].replace("x01_", "").replace(".json", "")}
            key = (src, name, lane, way, side, step, row["ratio"], trail)
            if key not in seen:
                seen.add(key)
                got.append(row)
    for src, name, lane, way, side in json.load(open(short_rels)):
        for step, ratio, trail, mode in SHORT:
            got.append({"src": src, "name": name, "lane": int(lane), "mode": int(way), "side": int(side),
                        "step": float(step), "ratio": ratio, "trail": trail, "hold": 240, "exec": mode, "from": "short"})
    json.dump(got, open(out, "w"), separators=(",", ":"))
    rels = sorted({(r["src"], r["name"], r["lane"], r["mode"], r["side"]) for r in got})
    json.dump(rels, open(out + ".rels.json", "w"))
    print("rows", len(got), "branch", sum(r["from"] != "short" for r in got), "relations", len(rels),
          "signals", len({x[:3] for x in rels}), flush=True)


TRADE = [("row", "i4"), ("coin", "i2"), ("period", "i1"), ("t", "i8"), ("x", "i8"), ("net", "f4")]


def _trades(arg):
    files, items, keys, periods, sigdir, out = arg
    sc.MIN_SL = 0.001
    groups = {}
    for i, r in enumerate(items):
        groups.setdefault((r["src"], r["name"], r["lane"], r["mode"], r["side"], r["exec"], r["hold"]), []).append(i)
    got = []
    for ci, path in files:
        sym = os.path.basename(path)[:-4]
        try:
            z = np.load(os.path.join(sigdir, sym + ".npz"))
        except FileNotFoundError:
            continue
        fine, _ = cs.load(path)
        for p, (first, last) in enumerate(periods):
            cut = int(np.searchsorted(fine.t, last))
            bars = sc.Bars(*(getattr(fine, k)[:cut] for k in "tohlcv"))
            for (src, name, lane, mode, side, how, hold), members in groups.items():
                ii = ex.entries(bars, z, keys[(src, name, lane)], mode, side)
                ii = ii[(bars.t[ii] >= first) & (bars.t[ii] < last)]
                if not len(ii):
                    continue
                specs = [sc.ExitSpec(items[i]["step"], min(items[i]["ratio"], 0.025 / (COST * (1 + items[i]["step"]))),
                                     items[i]["trail"], hold) for i in members]
                tr = sc.simulate(bars, ii, np.full(len(ii), side, np.int8), specs, cost=COST,
                                 wait=1 if how == "maker" else 0)
                if not len(tr):
                    continue
                cost = COST if how == "taker" else np.where(tr["why"] == 1, 0.0004, 0.0007)
                r = np.zeros(len(tr), TRADE)
                r["row"], r["coin"], r["period"] = np.asarray(members, np.int32)[tr["cfg"]], ci, p
                r["t"] = bars.t[tr["entry_i"]]
                r["x"] = bars.t[tr["exit_i"]] + 60_000  # known at the close of the exit bar
                r["net"] = tr["ret"] - cost
                got.append(r)
        z.close()
        print("done", sym, flush=True)
    np.save(out, np.concatenate(got) if got else np.zeros(0, TRADE))
    return out


def trades(data, sigdir, rows_path, out, *spans):
    items = json.load(open(rows_path))
    _, keys = ex.load_rels(sigdir)
    periods = []
    for arg in spans:
        day, days = arg.split(",")
        periods.append((cs.day_ms(day), cs.day_ms(day) + int(days) * 86_400_000))
    files = [(i, f) for i, f in enumerate(ex.coin_files(data)) if os.path.exists(os.path.join(sigdir, os.path.basename(f)))]
    parts = [(files[i::ex.WORKERS], items, keys, periods, sigdir, f"{out}.part{i}.npy") for i in range(ex.WORKERS)]
    done = ex.pool(_trades, parts)
    all_ = np.concatenate([np.load(p) for p in done])
    for p in done:
        os.remove(p)
    np.savez_compressed(out, rows=all_[np.argsort(all_["row"], kind="stable")])
    print("written", out, "trades", len(all_), "coins", len(files), flush=True)


def judge(rows_path, tape_path, first_span, second_span, out, keep_out):
    items = json.load(open(rows_path))
    tape = np.load(tape_path)["rows"]
    spans = []
    for arg in (first_span, second_span):
        day, days = arg.split(",")
        spans.append((cs.day_ms(day), cs.day_ms(day) + int(days) * 86_400_000))
    cut = np.searchsorted(tape["row"], np.arange(len(items) + 1))
    acc = np.zeros((len(items), 2, 3, 3))  # row, period (judged window), stage, (won, lost, n)
    for i in range(len(items)):
        a = tape[cut[i]:cut[i + 1]]
        if not len(a):
            continue
        for p, (first, last) in enumerate(spans):
            mine = a[a["period"] == p]
            if not len(mine):
                continue
            got = [(int(t), 0, int(x), float(n), 0.0) for t, x, n in zip(mine["t"], mine["x"], mine["net"])]
            depth = np.array(lane_book.cascade(got, STAGES))
            judged = mine["t"] >= first
            for s in range(3):
                v = mine["net"][judged & (depth >= s)].astype(float)
                acc[i, p, s] = v[v > 0].sum(), -v[v <= 0].sum(), len(v)

    def pf(t):
        return float(t[0] / t[1]) if t[1] > 0 else 0.0

    def block(sel, p):
        return [{"pf": round(pf(acc[sel, p, s].sum(0)), 3), "n": int(acc[sel, p, s, 2].sum()),
                 "net": round(float(acc[sel, p, s, 0].sum() - acc[sel, p, s, 1].sum()) * 100, 1)} for s in range(3)]

    result, keep = {"rows": len(items), "groups": {}}, []
    groups = {"Zweige " + f: np.array([r["from"] == f for r in items]) for f in sorted({r["from"] for r in items} - {"short"})}
    for step in (1, 2, 3, 4, 6):
        groups[f"kurz TP{step}"] = np.array([r["from"] == "short" and r["step"] == step for r in items])
    for step in sorted({r["step"] for r in items if r["from"] != "short"}):
        groups[f"Zweige TP{step:g}"] = np.array([r["from"] != "short" and r["step"] == step for r in items])
    chosen = (acc[:, 0, 2, 2] >= CHOOSE_N) & (acc[:, 0, 2, 0] >= CHOOSE_PF * np.maximum(acc[:, 0, 2, 1], 1e-12))
    for label, sel in groups.items():
        both = sel & chosen
        result["groups"][label] = {"rows": int(sel.sum()), "first": block(sel, 0), "second": block(sel, 1),
                                   "chosen": int(both.sum()), "chosen_first": block(both, 0), "chosen_second": block(both, 1)}
        g = result["groups"][label]
        print(f"{label:24s} rows {g['rows']:5d} | alle: Nov {' > '.join(f'{x['pf']:.2f}' for x in g['first'])}"
              f" Dez {' > '.join(f'{x['pf']:.2f}' for x in g['second'])} | gewaehlt {g['chosen']:4d}: Nov "
              f"{g['chosen_first'][2]['pf']:.2f} -> Dez {g['chosen_second'][2]['pf']:.2f} (n {g['chosen_second'][2]['n']})",
              flush=True)
    for i in np.flatnonzero(chosen):
        keep.append({**items[i], "nov_pf": round(pf(acc[i, 0, 2]), 3), "nov_n": int(acc[i, 0, 2, 2]),
                     "dec_pf": round(pf(acc[i, 1, 2]), 3), "dec_n": int(acc[i, 1, 2, 2])})
    result["chosen"] = block(chosen, 1)
    result["chosen_first"] = block(chosen, 0)
    json.dump(result, open(out, "w"), indent=1)
    json.dump(keep, open(keep_out, "w"), separators=(",", ":"))
    print("chosen", len(keep), "Nov", result["chosen_first"][2], "Dez", result["chosen"][2])


if __name__ == "__main__":
    {"rows": rows, "trades": trades, "judge": judge}[sys.argv[1]](*sys.argv[2:])
