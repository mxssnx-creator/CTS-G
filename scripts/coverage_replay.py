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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--symbols", type=int, default=12)
    ap.add_argument("--last-hours", type=int, default=24)
    ap.add_argument("--patch", default="")
    ap.add_argument("--out", required=True)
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
            raise SystemExit(f"cache {key} differs from the inputs: rebuild it")
    shadow = replay_cache.load(a.cache, meta["fingerprint"])
    cf = cost_as_frac(book.cost_pct)
    end = min(times[s][-1] for s in names)
    hi = (end + 60) // 3600 * 3600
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
