#!/usr/bin/env python3
"""Every order of an hourly book walked again, candle by candle, without the engine's code: entry, stop and trailing, each part that leaves early, each Block add and its part, each DCA add, the result of all of them together,
and the quantities a venue with whole lots would be asked for.

  python3 scripts/part_audit.py --candles DIR [--overlay server/pulse/overlay-bingx-x02.json] [--days 120] [--coins 40]

DIR holds one file per coin, `<coin>-1h.npy` or `.json`: rows of [seconds, open, high, low, close, volume]. Prints what differs; nothing is sent anywhere. Trailing Sets only (fixed targets have no parts)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]


def walk(cfg: Dict[str, Any], cost: float, candles: Dict[str, Tuple[int, Sequence[Sequence[float]]]], orders: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """`candles`: first hour and rows [open, high, low, close] per coin. `orders`: what the engine says of each: symbol, set, side, stop (share), entry, exit (hours), net, reason, volume, raised, half, adds, parts, dca."""
    on = lambda key: cfg[key] if isinstance(cfg.get(key), dict) and cfg[key].get("enabled") is not False else {}
    every, block, dca, trail = on("half"), on("block"), on("dca"), cfg.get("trail") or {}
    begin, tight_from, tight = trail.get("from", 0), trail.get("tightFrom", 1e9), trail.get("tight", 1)
    out: Dict[str, Any] = {"orders": 0, "parts": 0, "blockAdds": 0, "dcaAdds": 0, "differing": {}}
    last: Dict[Tuple[str, str], int] = {}

    def wrong(what: str, order: Dict[str, Any]) -> None:
        out["differing"].setdefault(what, []).append({k: order[k] for k in ("symbol", "set", "entry", "exit", "net", "reason")})
    for r in sorted(orders, key=lambda x: x["entry"]):
        half = {} if r.get("direct") else every                       # a group that leaves in one piece
        at = half.get("at", [])
        at = sorted(at if isinstance(at, list) else [at])
        part, add_at, add_part = half.get("part", 0.5), half.get("add"), half.get("addPart", half.get("part", 0.5))
        first, rows = candles[r["symbol"]]
        side, stop, entry = r["side"], r["stop"], rows[r["entry"] - first][3]
        out["orders"] += 1
        if last.get((r["symbol"], r["set"]), 0) > r["entry"]:
            wrong("one Set twice on a coin", r)
        last[(r["symbol"], r["set"])] = r["exit"]
        best, level, ceiling = 0.0, -stop, 1.0 if side > 0 else 0.5
        left: List[int] = []                                          # the hours on which a part of the order left
        adds: List[List[Any]] = []                                    # hour, price, hour its own part left
        downs: List[Tuple[int, float]] = []
        end = None
        for hour in range(r["entry"] + 1, r["exit"] + 1):
            o, h, l, c = rows[hour - first][:4]
            worst, top = side * ((l if side > 0 else h) / entry - 1), side * ((h if side > 0 else l) / entry - 1)
            if side < 0:
                worst, top = 1 - h / entry, 1 - l / entry
            if worst <= level:
                end = (hour, min(level, side * (o / entry - 1)), "sl")
            elif top >= ceiling:
                end = (hour, ceiling, "tp")
            elif hour == r["exit"] and r["reason"] == "time":
                end = (hour, side * (c / entry - 1), "time")
            if end:
                break
            for a in adds:
                if add_at and a[2] is None and side * ((h if side > 0 else l) / a[1] - 1) >= add_at * stop:
                    a[2] = hour
            if top > best:
                best = top
                if best >= begin * stop:
                    level = max(level, best - stop * (tight if best >= tight_from * stop else 1))
            while len(left) < len(at) and top >= at[len(left)] * stop:
                left.append(hour)
            gain = side * (c / entry - 1)
            if gain > level:
                while len(adds) < len(block.get("sizes", [])) and gain >= sorted(block["sizes"])[len(adds)] * stop:
                    adds.append([hour, c, None])
            if level + 2 * cost < gain < 0:
                while len(downs) < len(dca.get("sizes", [])) and -gain >= sorted(dca["sizes"])[len(downs)] * stop:
                    downs.append((hour, c))
        if end is None or end[0] != r["exit"] or end[2] != r["reason"]:
            wrong("exit", r)
            continue
        whole = (1 - part * len(left)) * (end[1] - cost) + sum(part * (at[k] * stop - cost) for k in range(len(left)))
        out["parts"] += len(left)
        if abs(whole - r["net"]) > 1e-9 or left != list(r["half"]):
            wrong("result or parts", r)
        price = entry * (1 + side * end[1])
        if len(adds) != len(r["adds"]) or len(downs) != len(r["dca"]):
            wrong("number of adds", r)
        for k, (mine, theirs) in enumerate(zip(adds, r["adds"])):
            out["blockAdds"] += 1
            net = side * (price / mine[1] - 1) - cost
            if mine[2] is not None:
                out["parts"] += 1
                net = add_part * (add_at * stop - cost) + (1 - add_part) * net
            gone = r["parts"][k][0] if r["parts"] else -1
            if abs(net - theirs[2]) > 1e-9 or theirs[1] != mine[0] or (mine[2] if mine[2] is not None else -1) != gone:
                wrong("Block add", r)
        for mine, theirs in zip(downs, r["dca"]):
            out["dcaAdds"] += 1
            if abs(side * (price / mine[1] - 1) - cost - theirs[2]) > 1e-9 or theirs[1] != mine[0]:
                wrong("DCA add", r)
    return out


def orders_of(book: Any, closed: Sequence[Any]) -> List[Dict[str, Any]]:
    got = []
    for r in closed:
        s = book.sets[r.set_i]
        if r.volume and not s.step:
            got.append({"symbol": r.symbol, "set": s.id, "side": s.side, "stop": s.stop / 100.0, "entry": r.entry_hour, "exit": r.exit_hour, "net": r.net, "reason": r.reason, "volume": r.volume, "raised": r.raised,
                        "half": r.half, "adds": r.sizes, "parts": r.parts, "dca": r.dca, "direct": book.entire_of(r.set_i)})
    return got


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--candles", required=True)
    ap.add_argument("--overlay", default=str(ROOT / "server/pulse/overlay-bingx-x02.json"))
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--coins", type=int, default=40)
    a = ap.parse_args()
    sys.path.insert(0, str(ROOT / "server/pulse"))
    import hour_book as hb
    cfg = {k: v for k, v in json.loads(Path(a.overlay).read_text())["hourSets"].items() if k != "frames"}
    history: Dict[str, List[List[float]]] = {}
    for f in sorted(Path(a.candles).glob("*-1h.*"))[: a.coins]:
        if f.suffix == ".npy":
            import numpy as np
            rows = np.load(f, allow_pickle=False).tolist()
        else:
            rows = json.loads(f.read_text())
        rows = rows[-a.days * 24:]
        if rows and all(y[0] - x[0] == 3600 for x, y in zip(rows, rows[1:])):
            history[f.name.split("-1h.")[0]] = rows
    cost = 0.0012
    book = hb.HourBook(cfg, cost)
    _, closed = hb.replay(book, {k: [[x[0] // 3600, *x[1:6]] for x in v] for k, v in history.items()})
    got = walk(cfg, cost, {k: (int(v[0][0]) // 3600, [x[1:5] for x in v]) for k, v in history.items()}, orders_of(book, closed))
    print(f"{len(history)} coins, {got['orders']} orders, {got['parts']} parts, {got['blockAdds']} Block adds, {got['dcaAdds']} DCA adds walked again")
    for what, rows in got["differing"].items():
        print("DIFFERS", what, len(rows), rows[0])
    print("nothing differs" if not got["differing"] else "")
    return 1 if got["differing"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
