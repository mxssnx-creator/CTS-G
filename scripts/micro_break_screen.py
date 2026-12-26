#!/usr/bin/env python3
"""Micro range screen of breakout indications (owner 2026-12-18: "research new indications ... for the Micro Range ... with breakout indications multiple").

Every named indication opens one position per symbol at a time on its signal bar's close, with a fixed Micro geometry (TP step 2 / 3 / 4 = 0.2 / 0.3 /
0.4 %, SL ratio 0.75 / 1.0 x TP, stop first when one bar touches both, time exit after 60 bars) and one PositionCost (0.12 %) per order. Reports per name
and geometry the PF / orders / net of the first and second half of the window (by entry time) and pooled: a pre-Base screen, so a pool PF under 1 is
the normal case; it only ranks which names are worth a Set-engine run.

  python3 -B scripts/micro_break_screen.py --data DIR [--hours 72] [--jobs 2] [--names a,b] [--out FILE]
"""
from __future__ import annotations
import argparse, glob, json, math, os, sys
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "pulse"))
import indication_extra as ix  # noqa: E402
from set_engine import hit_exit  # noqa: E402

COST = 0.12
GEOMS = [(st, r) for st in (2, 3, 4) for r in (0.75, 1.0)]   # --sl / --steps replace it (owner 2026-12-18: Micro SL ratios up to 3.5)
FAMS_NEW = ("mbrk", "mbrkv", "brkfollow", "thrust", "ignite")
FAMS_OLD = ("donch", "bbb", "kelt", "nr", "inside", "atrx", "rvol", "maru", "squeeze", "brkvol", "rangebrk", "brkretest", "burstgo", "momchg", "sweep", "wickrev")
DEFAULT_NAMES = [f"{f}_n{n}_t{tf}" for f in FAMS_NEW + FAMS_OLD for n in (5, 8) for tf in (1, 5)]


def worker(args):
    path, names, hours, geoms = args
    raw = sorted(json.load(open(path)), key=lambda r: r[0])
    raw = raw[-(hours * 60 + 2000):]
    bars = [[float(x) for x in r[1:6]] for r in raw]
    n = len(bars); start = max(2000, n - hours * 60); mid = start + (n - start) // 2
    out = {}
    for name in names:
        fn = ix.resolve(name); win = ix.window_of(name)
        sig = [None] * n
        for i in range(start, n - 1):
            s = fn(bars[max(0, i + 1 - win):i + 1])
            if s and s[1] >= 0.58:
                sig[i] = s[0]
        for st, r in geoms:
            tp_f = st * 0.001; sl_f = tp_f * r
            res = {"h1": [], "h2": []}; busy = -1
            for i in range(start, n - 1):
                if i <= busy or not sig[i]:
                    continue
                side = sig[i]; entry = bars[i][3]
                sl = entry * (1 - side * sl_f); tp = entry * (1 + side * tp_f)
                end = min(n - 1, i + 60); ex = px = None
                for j in range(i + 1, end + 1):
                    why, price = hit_exit(side, entry, sl, tp, None, bars[j])
                    if why:
                        ex, px = j, price; break
                if ex is None:
                    if end < i + 60:
                        break
                    ex, px = end, bars[end][3]
                busy = ex
                res["h1" if i < mid else "h2"].append(side * (px - entry) / entry * 100 - COST)
            out[f"{name}|{st}|{r}"] = res
    return os.path.basename(path), out


def pf(v):
    g = math.fsum(x for x in v if x > 0); l = -math.fsum(x for x in v if x < 0)
    return g / l if l > 0 else (99.0 if g > 0 else 0.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--hours", type=int, default=72)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--names", default="")
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--out", default="")
    ap.add_argument("--sl", default="", help="SL ratios, e.g. 0.75,1,1.5,2,2.5,3,3.5")
    ap.add_argument("--steps", default="", help="TP steps, e.g. 2,3,4")
    a = ap.parse_args()
    names = [x for x in a.names.split(",") if x] or DEFAULT_NAMES
    unknown = [x for x in names if not ix.known(x)]
    if unknown:
        raise SystemExit(f"unknown names: {unknown}")
    paths = sorted(p for p in glob.glob(os.path.join(a.data, "*.json")) if not os.path.basename(p).startswith("_"))
    agg = {}
    with ProcessPoolExecutor(a.jobs) as ex:
        sls = [float(x) for x in a.sl.split(",") if x] or [0.75, 1.0]
        steps = [int(x) for x in a.steps.split(",") if x] or [2, 3, 4]
        geoms = [(st, r) for st in steps for r in sls]
        for sym, out in ex.map(worker, [(p, names, a.hours, geoms) for p in paths]):
            for k, res in out.items():
                g = agg.setdefault(k, {"h1": [], "h2": []})
                g["h1"] += res["h1"]; g["h2"] += res["h2"]
            print("done", sym, flush=True)
    rows = []
    for k, g in agg.items():
        name, st, r = k.split("|")
        allv = g["h1"] + g["h2"]
        rows.append({"name": name, "step": int(st), "sl": float(r), "pf": pf(allv), "n": len(allv), "net": math.fsum(allv),
                     "pf1": pf(g["h1"]), "n1": len(g["h1"]), "pf2": pf(g["h2"]), "n2": len(g["h2"])})
    rows.sort(key=lambda x: (min(x["pf1"], x["pf2"]) if x["n"] >= 40 else 0), reverse=True)
    print(f"\n{len(rows)} name x geometry cells, {len(paths)} symbols, last {a.hours} h; sorted by the weaker half (>= 40 orders)")
    print(f"{'name':<22}{'step':>5}{'sl':>6}{'PF':>7}{'n':>6}{'net%':>8}{'PF h1':>8}{'n1':>5}{'PF h2':>8}{'n2':>5}")
    for x in rows[:a.top]:
        print(f"{x['name']:<22}{x['step']:>5}{x['sl']:>6}{x['pf']:>7.3f}{x['n']:>6}{x['net']:>8.2f}{x['pf1']:>8.3f}{x['n1']:>5}{x['pf2']:>8.3f}{x['n2']:>5}")
    fam = {}
    for x in rows:
        f = x["name"].split("_n")[0]
        fam.setdefault(f, [0.0, 0.0, 0])
    for k, g in agg.items():
        f = k.split("_n")[0]
        for v in g["h1"] + g["h2"]:
            fam[f][0 if v > 0 else 1] += abs(v); fam[f][2] += 1
    print("\nby family (pooled over n, timeframe and geometry):")
    for f, (gp, gl, cnt) in sorted(fam.items(), key=lambda kv: -(kv[1][0] / kv[1][1] if kv[1][1] else 0)):
        print(f"  {f:<12} PF {gp / gl if gl else 0:.3f} on {cnt}")
    if a.out:
        json.dump(rows, open(a.out, "w"))


if __name__ == "__main__":
    main()
