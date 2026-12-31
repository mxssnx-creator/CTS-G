"""Do the configs that held on the last 24 h also hold on two other months, at another venue?

  candidates <picks.json> <enabled.json> <cands.json> <rels.json> [per_step]
  run        <datadir> <sigdir> <cands.json> <out.npz> <first YYYYMMDD,days> <first,days>
  report     <cands.json> <out.npz> <result.json> <confirmed.json>

<datadir> holds binance_fetch.py files (1m), <sigdir> the output of exit_opt.py signals for rels.json over it.
The last-N gate and the Block variant of every TP step are chosen on the first period and judged on the second;
"confirmed" = a candidate with PF >= CONFIRM_PF in both periods and enough trades.
"""
import collections
import json
import os
import sys

import numpy as np

import catalog_sim as cs
import day_full as df
import day_report as rp
import exit_opt as ex
from catalog_sim import sc

PER_STEP = 60
CONFIRM_PF, CONFIRM_N = 1.05, 30


def candidates(picks_path, enabled_path, out, rels_out, per_step=PER_STEP):
    """Per TP step the configs with the best weaker figure of the two it has (before the day, on the day)."""
    enabled = json.load(open(enabled_path))
    chosen = []
    for step in df.STEPS:
        rows = [p for p in enabled if p["step"] == step]
        rows.sort(key=lambda p: (-min(p["pf"], p["day_pf"]), -p["day_n"]))
        chosen += rows[:int(per_step)]
    json.dump(chosen, open(out, "w"), separators=(",", ":"))
    json.dump(sorted({tuple(p["rel"]) for p in chosen}), open(rels_out, "w"))
    print("candidates", len(chosen), "steps", sorted({p["step"] for p in chosen}), flush=True)


def _run(arg):
    files, cands, keys, periods, sigdir, out = arg
    sc.MIN_SL = 0.001
    by_rel = collections.defaultdict(list)
    for i, p in enumerate(cands):
        by_rel[tuple(p["rel"])].append(i)
    rows = []
    for ci, path in files:
        sym = os.path.basename(path)[:-4]
        try:
            z = np.load(os.path.join(sigdir, sym + ".npz"))
        except FileNotFoundError:
            continue
        fine, _ = cs.load(path)
        hold = cs.hold(fine)
        for p, (first, last) in enumerate(periods):  # each period starts flat
            cut = int(np.searchsorted(fine.t, last))
            bars = sc.Bars(*(getattr(fine, k)[:cut + hold] for k in "tohlcv"))
            for (src, name, lane, mode, side), members in by_rel.items():
                ii = ex.entries(bars, z, keys[(src, name, lane)], mode, side)
                if not len(ii):
                    continue
                ii = ii[(bars.t[ii] >= first) & (bars.t[ii] < last)]
                if not len(ii):
                    continue
                specs = df.specs_for(hold, [df.SPECS[cands[i]["spec"]] for i in members])
                tr = sc.simulate(bars, ii, np.full(len(ii), side, np.int8), specs, cost=df.COST)
                if not len(tr):
                    continue
                r = np.zeros(len(tr), df.TRADE)
                r["pick"], r["coin"], r["day"] = np.asarray(members, np.int32)[tr["cfg"]], ci, p
                r["t"], r["x"] = bars.t[tr["entry_i"]], bars.t[tr["exit_i"]]
                r["net"] = tr["ret"] - df.COST
                rows.append(r)
        z.close()
        print("done", sym, flush=True)
    np.save(out, np.concatenate(rows) if rows else np.zeros(0, df.TRADE))
    return out


def run(data, sigdir, cands_path, out, *spans):
    cands = json.load(open(cands_path))
    rels, keys = ex.load_rels(sigdir)
    periods = []
    for arg in spans:
        day, days = arg.split(",")
        periods.append((cs.day_ms(day), cs.day_ms(day) + int(days) * 86_400_000))
    files = [(i, f) for i, f in enumerate(ex.coin_files(data))
             if os.path.exists(os.path.join(sigdir, os.path.basename(f)))]
    parts = [(files[i::ex.WORKERS], cands, keys, periods, sigdir, f"{out}.part{i}.npy") for i in range(ex.WORKERS)]
    done = ex.pool(_run, parts)
    rows = np.concatenate([np.load(p) for p in done])
    for p in done:
        os.remove(p)
    rows = rows[np.argsort(rows["x"], kind="stable")]
    np.savez_compressed(out, rows=rows, coins=len(files))
    print("written", out, "trades", len(rows), "coins", len(files), flush=True)


def report(cands_path, out, result_path, confirmed_path):
    cands = json.load(open(cands_path))
    z = np.load(out)
    rows = z["rows"]
    step_of = np.array([p["step"] for p in cands])[rows["pick"]]
    first = rows["day"] == 0
    before_n, by = rp.closed_before(rows)
    keeps = {name: (np.ones(len(rows), bool) if rule is None else rp.gate(rows, rule, before_n, by))
             for name, rule in rp.GATES.items()}
    result = {"coins": int(z["coins"]), "trades": int(len(rows)), "steps": {}}
    for step in df.STEPS:
        of = step_of == step
        if not of.any():
            continue
        table = {}
        for name, keep in keeps.items():
            a, b = rows["net"][of & keep & first].astype(float), rows["net"][of & keep & ~first].astype(float)
            table[name] = {"first": rp.stats(a), "second": rp.stats(b)}
        usable = [k for k, v in table.items() if v["first"]["n"] >= 0.1 * max(1, table["ohne Gate"]["first"]["n"])]
        gate = max(usable or ["ohne Gate"], key=lambda k: table[k]["first"]["pf"])
        sub = rows[of & keeps[gate]]
        mults = rp.coordinate(sub, cands)
        mults.update(rp.auto_mults(sub, cands))
        coords = {}
        for cname, parts in {"Basis": (), "Axis": ("Axis",), "Relate": ("Relate",),
                             **{b: (b,) for b in rp.BLOCKS}, **{a: (a,) for a in rp.AUTO}}.items():
            m = rp.combine(mults, parts) if parts else np.ones(len(sub))
            got = {}
            for label, sel in (("first", sub["day"] == 0), ("second", sub["day"] == 1)):
                s = rp.stats(sub["net"][sel].astype(float), m[sel])
                s["per_unit"] = s["net"] / max(1e-9, float(m[sel].sum()))
                got[label] = s
            coords[cname] = got
        result["steps"][str(step)] = {"configs": int(sum(p["step"] == step for p in cands)), "gates": table,
                                      "gate": gate, "coords": coords}
        print(f"TP{step}: gate {gate} PF {table[gate]['first']['pf']:.2f} -> {table[gate]['second']['pf']:.2f} "
              f"(ungated {table['ohne Gate']['first']['pf']:.2f} -> {table['ohne Gate']['second']['pf']:.2f})", flush=True)
    confirmed = []
    for i, p in enumerate(cands):
        mine = rows["pick"] == i
        a, b = rows["net"][mine & first].astype(float), rows["net"][mine & ~first].astype(float)
        if len(a) < CONFIRM_N or len(b) < CONFIRM_N:
            continue
        sa, sb = rp.stats(a), rp.stats(b)
        if sa["pf"] >= CONFIRM_PF and sb["pf"] >= CONFIRM_PF:
            confirmed.append({**p, "first_pf": round(sa["pf"], 3), "first_n": sa["n"], "second_pf": round(sb["pf"], 3),
                              "second_n": sb["n"], "gate": result["steps"][str(p["step"])]["gate"]})
    result["confirmed"] = len(confirmed)
    result["confirmed_by_step"] = dict(collections.Counter(p["step"] for p in confirmed))
    json.dump(result, open(result_path, "w"), indent=1, default=float)
    json.dump(confirmed, open(confirmed_path, "w"), separators=(",", ":"))
    print("confirmed", len(confirmed), result["confirmed_by_step"], flush=True)


if __name__ == "__main__":
    {"candidates": candidates, "run": run, "report": report}[sys.argv[1]](*sys.argv[2:])
