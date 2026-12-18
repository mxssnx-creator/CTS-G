#!/usr/bin/env python3
"""Processing coverage of every Set of an overlay, read from a trade_sim replay cache (no gate pass, no execution).

For the report window, per pack, pack x kind, kind x TP range, TP step, direction and SL ratio: the Sets, the pack's
signals, the paper orders the Sets closed and their pooled PF (before Base: every Set's own tape, normally under 1), and
the Sets that closed no order. It answers "does every indication / strategy / type / range / step process?" on grids too
large for a 1-minute gate pass (the all-on grid has about 8,400 Sets).

usage: STAGE_OVERLAY_PATCH='{...}' coverage_replay.py --data DIR --cache replay.pkl --symbols 12 --last-hours 24 --out cov.json
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "server", "pulse"))


def post_base(book, names, times, shadow, cf, lo, hi):
    """Per pack (and pack x kind): the post-Base orders (Main Set) and the Real orders whose entry lies in [lo, hi), from the engine's
    stage_chain over the Set's own tape of all symbols (exit time order, nets after one PositionCost). Floors: SetBook.stage_params (the
    Set's own manual / step floor; no Auto floor is learned in this offline pass). Split into the window's two halves by entry time."""
    import set_engine as se
    mid = (lo + hi) / 2
    agg = collections.defaultdict(lambda: {"main": [[0, 0.0, 0.0], [0, 0.0, 0.0]], "real": [[0, 0.0, 0.0], [0, 0.0, 0.0]], "sets": 0, "sets_main": 0,
                                           "entries": collections.defaultdict(list)})
    for st in book.by_idx:
        rows = []
        for s in names:
            entries, exits, pnl = shadow[s][3][st.idx]
            clock = times[s]
            rows.extend((clock[x] + 60.0, clock[e] + 60.0, p - cf, s) for e, x, p in zip(entries, exits, pnl))
        rows.sort()
        P = book.stage_params(st.pack, st)
        ch = se.stage_chain([r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows], P) if rows else {"main": [], "real": []}
        for key in (st.pack, f"{st.pack}/{st.kind}"):
            g = agg[key]
            g["sets"] += 1
            used = False
            for lane in ("main", "real"):
                for i in ch.get(lane) or ():
                    t_in, net = rows[i][1], rows[i][2]
                    if not lo <= t_in < hi or rows[i][0] >= hi:
                        continue                          # entered and closed inside the window: nothing after hi is read
                    h = g[lane][0 if t_in < mid else 1]
                    h[0] += 1; h[1] += max(net, 0.0); h[2] += max(-net, 0.0)
                    used = used or lane == "main"
                    if lane == "main":
                        g["entries"][(rows[i][3], t_in, st.side)].append(net)
            g["sets_main"] += used
    out = []
    for key, g in sorted(agg.items()):
        row = {"group": key, "sets": g["sets"], "sets_with_post_base": g["sets_main"]}
        for lane in ("main", "real"):
            n = sum(h[0] for h in g[lane]); gp = sum(h[1] for h in g[lane]); gl = sum(h[2] for h in g[lane])
            row[lane] = {"orders": n, "pf": round(gp / gl, 3) if gl else (99.0 if gp else None), "net_pct": round(100 * (gp - gl), 2),
                         "halves": [{"orders": h[0], "pf": round(h[1] / h[2], 3) if h[2] else (99.0 if h[1] else None)} for h in g[lane]]}
        ent = [(k[1], sum(v) / len(v)) for k, v in g["entries"].items()]
        halves = [[x for t, x in ent if t < mid], [x for t, x in ent if t >= mid]]

        def _pf(v):
            gp = sum(x for x in v if x > 0); gl = -sum(x for x in v if x < 0)
            return round(gp / gl, 3) if gl else (99.0 if gp else None)
        row["per_entry"] = {"entries": len(ent), "pf": _pf([x for _, x in ent]), "net_pct": round(100 * sum(x for _, x in ent), 2),
                            "halves": [{"entries": len(h), "pf": _pf(h)} for h in halves]}
        out.append(row)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--symbols", type=int, default=12)
    ap.add_argument("--last-hours", type=int, default=24)
    ap.add_argument("--end-hours-ago", type=int, default=0,
                    help="end the read window this many hours before the data's end (a selection window that leaves the newest days out of sample)")
    ap.add_argument("--patch", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--accept-engine-change", action="store_true",
                    help="read a cache whose engine fingerprint differs (printed): only for engine edits that leave this grid's tapes unchanged")
    ap.add_argument("--post-base", action="store_true",
                    help="also run the engine's stage chain over every Set's whole tape (causal: each order judged on the closes before its entry) and "
                         "report per pack the post-Base orders (the Main Set: opened while Base passed) and the Real orders, by half of the window")
    a = ap.parse_args()
    if a.patch:
        os.environ["STAGE_OVERLAY_PATCH"] = a.patch if a.patch.lstrip().startswith("{") else open(a.patch).read()
    import stage_eval as sg
    import replay_cache
    from position_cost import cost_as_frac, tp_range_of
    book = sg.make_book()
    names, bars, times = sg.load_bars(a.data, a.symbols)
    overlay = sg.replay_overlay()
    manifest = replay_cache.fingerprint(a.data, names, overlay, sg.PULSE, sg.__file__)
    meta = json.load(open(a.cache + ".meta.json"))
    # The replay tapes depend on the market data, the overlay and the engine; the simulator file only on grid_at's caches.
    for key in ("markets", "settings", "engine", "sourceAssets"):
        if meta["fingerprint"].get(key) != manifest.get(key):
            if key == "engine" and a.accept_engine_change:
                print("WARNING: cache engine fingerprint differs from the current engine; read as asked (--accept-engine-change)")
                continue
            raise SystemExit(f"cache {key} differs from the inputs: rebuild it")
    shadow = replay_cache.load(a.cache, meta["fingerprint"])
    cf = cost_as_frac(book.cost_pct)
    end = min(times[s][-1] for s in names)
    hi = (end + 60) // 3600 * 3600 - max(0, a.end_hours_ago) * 3600
    lo = hi - a.last_hours * 3600
    agg = collections.defaultdict(lambda: collections.defaultdict(float))
    set_rows = []
    signals = {}
    for pack in book.packs:
        n = 0
        for s in names:
            dirs, conf = shadow[s][1].get(pack, ()), shadow[s][2].get(pack, ())
            n += sum(1 for i, d in enumerate(dirs) if d and conf[i] >= book.entry_conf and lo <= times[s][i] + 60 < hi)
        signals[pack] = n
    for st in book.by_idx:
        side = "long" if st.side > 0 else "short" if st.side < 0 else "both"
        rng = tp_range_of(st.step) if st.kind != "trail" else "trail"
        step = f"{st.kind} step {st.step:02d}" if st.kind != "trail" else f"trail {st.trail_key}"
        keys = [("all", "all"), ("pack", st.pack), ("type", f"{st.pack}/{st.kind}"), ("kind", st.kind),
                ("tprange", f"{st.kind}/{rng}"), ("step", step), ("side", f"{st.pack}/{side}"),
                ("family", re.sub(r"-t\d+$", "", st.pack))]
        if st.kind != "trail":
            keys.append(("sl", f"{st.kind}/sl {st.sl_ratio:.2f}"))
        n = gp = gl = 0
        closed = []
        for s in names:
            entries, exits, pnl = shadow[s][3][st.idx]
            clock = times[s]
            for e, x, p in zip(entries, exits, pnl):
                if lo <= clock[x] + 60 < hi:
                    net = p - cf
                    n += 1
                    gp += max(net, 0.0)
                    gl += max(-net, 0.0)
                    closed.append((clock[x], net))
        # The Set's own paper equity over its closes in time order (all symbols, one notional each): maximum drawdown in %.
        eq = peak = dd = 0.0
        for _, net in sorted(closed):
            eq += net
            peak = max(peak, eq)
            dd = max(dd, peak - eq)
        set_rows.append({"set": st.id, "pack": st.pack, "kind": st.kind, "step": st.step, "sl_ratio": st.sl_ratio,
                         "trail": st.trail_key, "side": side, "orders": n, "pf": round(gp / gl, 3) if gl else (99.0 if gp else None),
                         "net_pct": round(100 * (gp - gl), 3), "max_dd_pct": round(100 * dd, 3)})
        for k in keys:
            g = agg[k]
            g["sets"] += 1
            g["orders"] += n
            g["gain"] += gp
            g["loss"] += gl
            g["idle_sets"] += n == 0
    out = {"window": [lo, hi], "symbols": names, "sets": len(book.by_idx), "signals": signals, "rows": []}
    for (dim, group), g in sorted(agg.items()):
        out["rows"].append({"dimension": dim, "group": group, "sets": int(g["sets"]), "orders": int(g["orders"]),
                            "pool_pf": round(g["gain"] / g["loss"], 3) if g["loss"] else None,
                            "net_pct": round(100 * (g["gain"] - g["loss"]), 3), "idle_sets": int(g["idle_sets"]),
                            "signals": signals.get(group) if dim == "pack" else None})
    if a.post_base:
        out["post_base"] = post_base(book, names, times, shadow, cf, lo, hi)
    out["set_rows"] = set_rows
    # Per pack: how many of its Sets are profitable on paper, the median and best Set (PF, orders, drawdown).
    by_pack = collections.defaultdict(list)
    for r in set_rows:
        if r["orders"]:
            by_pack[r["pack"]].append(r)
    out["pack_sets"] = []
    for pack, rows_ in sorted(by_pack.items()):
        rows_.sort(key=lambda r: (r["pf"] or 0))
        good = [r for r in rows_ if (r["pf"] or 0) >= 1]
        best = max(rows_, key=lambda r: ((r["pf"] or 0) if r["orders"] >= 20 else 0, r["orders"]))
        out["pack_sets"].append({"pack": pack, "sets_with_orders": len(rows_), "sets_pf_ge_1": len(good),
                                 "median_pf": rows_[len(rows_) // 2]["pf"],
                                 "median_dd_pct": sorted(r["max_dd_pct"] for r in rows_)[len(rows_) // 2],
                                 "best": best})
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
    rows = [r for r in out["rows"] if r["dimension"] == "pack"]
    dead = [r["group"] for r in rows if not r["orders"]]
    print(f"Sets {out['sets']}, packs {len(rows)}, packs without a paper order: {dead or 'none'}")
    for r in out["rows"]:
        if r["dimension"] in ("all", "kind", "tprange"):
            print(r)
    for r in out.get("post_base") or ():
        if "/" not in r["group"]:
            m, re_ = r["main"], r["real"]
            pe = r["per_entry"]
            print(f"post-Base {r['group']:<44} {m['pf']}/{m['orders']} halves {m['halves'][0]['pf']}/{m['halves'][1]['pf']}  real {re_['pf']}/{re_['orders']}"
                  f"  per entry {pe['pf']}/{pe['entries']} halves {pe['halves'][0]['pf']}/{pe['halves'][1]['pf']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
