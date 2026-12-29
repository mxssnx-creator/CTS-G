#!/usr/bin/env python3
"""Relate sizing on executed parents, in time order (owner 2026-12-18: "make Relate work with Micro, Minimal without losing").

Reads the executed orders of one or more `trade_sim.py --out` files and drives the engine's own RelateBook
(`server/pulse/relate_engine.py`) through them: every entry asks `decide` at its entry time (only closes before it
are visible), every close teaches the book at its exit time. Events are processed in time order, so a raise reads
only parents that had closed before it. The volume multiple scales the order's net result (the engine applies it to
the base volume; the per-unit result is unchanged).

Reported per arm, on the whole file and on each half (by entry time): unit PF / orders, volume-weighted PF, net and
maximum drawdown (net points, volume-weighted), the raised entries and the PF of the raised entries' unit results.
`--ranges micro,minimal` restricts raises to those TP ranges (the engine key `ranges` of a policy); every other
order keeps volume 1. A weighted PF is never quoted as a unit PF.
New ledgers include effective paper TP and stop distances. For an older ledger, `--geometry` can supply them
from its replay inputs JSON. Without matching geometry, the study labels the nominal-distance approximation.

  python3 -B scripts/relate_study.py RUN.json [RUN2.json ...] [--grid] [--ranges micro,minimal] [--top 25]
"""
from __future__ import annotations
import argparse, itertools, json, math, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "pulse"))
from relate_engine import RelateBook  # noqa: E402

UNIT = 0.001   # one TP step = 0.1 % of price


def pf(vals):
    g = math.fsum(v for v in vals if v > 0); l = -math.fsum(v for v in vals if v < 0)
    return g / l if l > 0 else (float("inf") if g > 0 else 0.0)


def max_dd(vals):
    eq = peak = dd = 0.0
    for v in vals:
        eq += v; peak = max(peak, eq); dd = max(dd, peak - eq)
    return dd


def load(paths, geometry=None):
    rows = []
    for p in paths:
        for r in json.load(open(p))["trades"]:
            row = dict(r, _file=os.path.basename(p))
            match = geometry.get(row["set"]) if geometry else None
            if match and "sl_distance_pct" not in row and "tp_distance_pct" not in row:
                row.update(sl_distance_pct=match["modeledSlPct"], tp_distance_pct=match["modeledTpPct"])
            rows.append(row)
    rows.sort(key=lambda r: (r["t_in"], r["symbol"]))
    return rows


def identity(r):
    pack = str(r.get("pack") or "pack")
    tf = r.get("tf")
    return {"config": str(r.get("exec_lane_id") or r.get("set")), "symbol": r["symbol"], "side": "LONG" if r["side"] > 0 else "SHORT",
            "indication": f"{pack}:{tf}" if tf else pack, "strategy": str(r.get("kind") or "base"), "coordination": "Exec",
            "range": str(r.get("tp_range") or "none"), "lane": str(r.get("lane") or "pos"), "step": str(r.get("step_bucket", r.get("step")))}


def distances(r):
    if "sl_distance_pct" in r or "tp_distance_pct" in r:
        return float(r["sl_distance_pct"]) / 100, float(r["tp_distance_pct"]) / 100
    tp = float(r["step"]) * UNIT
    return tp * float(r.get("sl_ratio") or 1.0), tp


def run(rows, policy, ranges=None):
    """Volume multiple of every order under `policy` (a relate_engine config), in time order."""
    pol = dict(policy, enabled=True)
    if ranges:
        pol["ranges"] = sorted(ranges)   # the engine's own range filter: other ranges neither raise nor teach the policy
    book = RelateBook([pol])
    events = []
    for i, r in enumerate(rows):
        events.append((r["t_in"], 0, i))
        events.append((r["t_out"], 1, i))   # entries at the same clock cannot read this close
    events.sort()
    mult = [1.0] * len(rows); receipts = [None] * len(rows)
    for at, kind, i in events:
        r = rows[i]
        if kind == 0:
            sl, tp = distances(r)
            rec = book.decide(identity(r), at, sl, tp, qualified=True)
            receipts[i] = rec; mult[i] = rec["total"]
        elif receipts[i] is not None:
            book.close(receipts[i], f"{i}:{r['symbol']}:{r['t_in']}", max(at, receipts[i]["at"]), r["net_pct"], accepted=True, final=True)
    return mult


def figures(rows, mult, sel=None):
    idx = [i for i in range(len(rows)) if sel is None or sel(rows[i])]
    unit = [rows[i]["net_pct"] for i in idx]; w = [rows[i]["net_pct"] * mult[i] for i in idx]
    raised = [i for i in idx if mult[i] > 1 + 1e-9]
    return {"n": len(idx), "unit_pf": pf(unit), "unit_net": math.fsum(unit), "w_pf": pf(w), "w_net": math.fsum(w),
            "dd": max_dd(w), "unit_dd": max_dd(unit), "raised": len(raised),
            "raised_pf": pf([rows[i]["net_pct"] for i in raised]), "max_mult": max([mult[i] for i in idx] or [1.0])}


def fmt(f):
    return (f"unit {f['unit_pf']:.3f}/{f['n']} net {f['unit_net']:+.2f} | w {f['w_pf']:.3f} net {f['w_net']:+.2f} dd {f['dd']:.2f} "
            f"(unit dd {f['unit_dd']:.2f}) | raised {f['raised']} PF {f['raised_pf']:.2f} max x{f['max_mult']:.2f}")


GRID = {
    "sources": [["config"], ["configAll"], ["range"], ["step"], ["indication"], ["direction"], ["overall"], ["symbol"],
                ["configAll", "range"], ["indication", "range"], ["config", "symbol"]],
    "ratio": [0.2, 0.4, 1.0],
    "minPf": [1.1, 1.3],
    "lastN": [10, 20, 40],
    "minTrades": [5],
    "trigger": ["win", "every"],
    "guard": [False, True],
    "gate": [[], ["configAll"], ["indication"], ["configAll", "indication"]],
}
# owner 2026-12-18: Relate "-Active" -- the first k levels of a run are counted at the base, raises start at level k + 1 (k 2..4)
GRID_ACTIVE = {
    "sources": GRID["sources"],
    "ratio": [0.2, 0.4, 1.0],
    "minPf": [1.01, 1.1],
    "lastN": [10, 20, 40],
    "minTrades": [5],
    "trigger": ["win", "every", "loss"],
    "active": [2, 3, 4],
    "guard": [False, True],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--active", action="store_true", help="grid of the Active option (skip the first k levels, k 2..4)")
    ap.add_argument("--ranges", default="", help="comma list of TP ranges allowed to raise (default: every range)")
    ap.add_argument("--grid", action="store_true")
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--policy", default="", help="one policy as JSON")
    ap.add_argument("--geometry", default="", help="replay inputs JSON with exact setGeometry for older ledgers")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    geometry = {r["setId"]: r for r in json.load(open(a.geometry))["setGeometry"]} if a.geometry else None
    rows = load(a.runs, geometry)
    effective_rows = sum("sl_distance_pct" in row and "tp_distance_pct" in row for row in rows)
    ranges = set(x for x in a.ranges.split(",") if x) or None
    mid = rows[len(rows) // 2]["t_in"] if rows else 0
    halves = (lambda r: r["t_in"] < mid, lambda r: r["t_in"] >= mid)
    base = [1.0] * len(rows)
    print(f"{len(rows)} executed orders from {len(a.runs)} file(s); raises in {sorted(ranges) if ranges else 'every range'}")
    print(f"Geometry: {effective_rows} effective paper distances, {len(rows) - effective_rows} nominal approximations")
    print("without      ", fmt(figures(rows, base)))
    for h, s in zip(("1st", "2nd"), halves):
        print(f"  {h} half    ", fmt(figures(rows, base, s)))
    for rg in ("micro", "minimal"):
        print(f"  {rg:<10}  ", fmt(figures(rows, base, lambda r, rg=rg: r.get("tp_range") == rg)))
    policies = []
    if a.policy:
        policies = [json.loads(a.policy)]
    elif a.grid:
        grid = GRID_ACTIVE if a.active else GRID
        keys = list(grid)
        for combo in itertools.product(*(grid[k] for k in keys)):
            c = dict(zip(keys, combo))
            if c["minTrades"] > c["lastN"]:
                continue
            policies.append(dict(c, id="s", steps=12, mode="shared", maxStack=2.0, maxSlRatio=1.25))
    results = []
    for c in policies:
        m = run(rows, c, ranges)
        f = figures(rows, m); fh = [figures(rows, m, s) for s in halves]; bh = [figures(rows, base, s) for s in halves]
        better = all(x["w_pf"] >= y["w_pf"] and x["w_net"] >= y["w_net"] for x, y in zip(fh, bh))
        results.append({"policy": c, "all": f, "halves": fh, "better_both": better})
    results.sort(key=lambda x: (x["better_both"], x["all"]["raised"] if x["better_both"] else 0, x["all"]["w_pf"]), reverse=True)
    if results:
        print(f"\n{sum(r['better_both'] for r in results)} of {len(results)} policies at or above 'without' (weighted PF and net) on both halves")
        for r in results[:a.top]:
            c = r["policy"]
            tag = f"{'+'.join(c['sources'])} r{c.get('ratio', .2)} pf{c['minPf']} N{c['lastN']}/{c['minTrades']} {c.get('trigger','loss')}{' x'+str(c['lossVolumeMultiplier']) if c.get('lossVolumeMultiplier') else ''}{' guard' if c.get('guard') else ''}{(' gate ' + '+'.join(c['gate'])) if c.get('gate') else ''}{(' active ' + str(c['active'])) if c.get('active') else ''}"
            print(("OK " if r["better_both"] else "   ") + f"{tag:<52}", fmt(r["all"]))
            for h, f in zip(("1st", "2nd"), r["halves"]):
                print(f"      {h}: w {f['w_pf']:.3f} net {f['w_net']:+.2f} raised {f['raised']}")
    if a.out:
        json.dump({"rows": len(rows), "exact_geometry_rows": effective_rows, "nominal_geometry_rows": len(rows) - effective_rows,
                   "ranges": sorted(ranges) if ranges else None, "results": results}, open(a.out, "w"), default=str)


if __name__ == "__main__":
    main()
