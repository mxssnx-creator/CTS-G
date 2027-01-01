#!/usr/bin/env python3
"""The hourly book of an overlay over one calendar year of scripts/fetch_binance_1h.py, as the engine runs it (server/pulse/hour_book.py with Block adds and volumes): per group, and per range of the Signals, the traded
orders, PF, drawdown, positive hours and days.

  python3 scripts/signal_years.py --data DIR --year 2024 [--overlay bingx-x02] [--coins 120] [--skip 0] [--code OTHER/server/pulse] [--out rows.json]

The coins are those with the most turnover in the 90 days BEFORE the year (`--skip` 120: the next ones), so neither a later winner nor a delisted loser is chosen or left out by what came after."""
from __future__ import annotations

import argparse
import glob
import json
import os
import resource
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WARM = 90 * 24 + 721


def hour(text: str) -> int:
    return int(np.datetime64(text, "h").astype(int))


def load(path: str) -> np.ndarray:
    with np.load(path) as z:
        return z["a"]


def universe(data: str, start: int, count: int, skip: int = 0) -> list[str]:
    out = []
    for path in sorted(glob.glob(os.path.join(data, "*USDT.npz"))):
        a = load(path)
        h = a[:, 0] // 3600000
        before = (h >= start - 2160) & (h < start)
        if before.sum() > 2000:
            out.append((float((a[before, 4] * a[before, 5]).sum()), os.path.basename(path)[:-4]))
    return [s for _, s in sorted(out, reverse=True)][skip:skip + count]


def figures(rows: list, origin: int) -> dict:
    """rows: (closing hour, net x volume)."""
    hours, net = np.array([r[0] for r in rows]) - origin, np.array([r[1] for r in rows])
    by, some = np.bincount(hours, net), np.bincount(hours) > 0
    days, traded = np.bincount(hours // 24, net), np.bincount(hours // 24) > 0
    path = np.r_[0.0, np.cumsum(by)]
    fall = float((np.maximum.accumulate(path) - path).max())
    loss = float(-net[net < 0].sum())
    return {"pf": round(float(net[net > 0].sum()) / loss, 3) if loss else None, "net": round(float(net.sum()), 1), "drawdown": round(fall, 1), "netPerDrawdown": round(float(net.sum()) / fall, 2) if fall else None,
            "positiveHours": round(100 * float(np.mean(by[some] > 0)), 1), "positiveDays": round(100 * float(np.mean(days[traded] > 0)), 1)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--overlay", default="bingx-x02", help="a connection of this repository, or a file that holds `hourSets` or is one")
    ap.add_argument("--coins", type=int, default=120)
    ap.add_argument("--skip", type=int, default=0)
    ap.add_argument("--code", default=os.path.join(HERE, "..", "server", "pulse"))
    ap.add_argument("--out")
    ap.add_argument("--orders", help="write every traded order here (entry hour, exit hour, symbol, Set id, net, volume), what scripts/block_steps.py reads")
    args = ap.parse_args()
    sys.path.insert(0, os.path.abspath(args.code))
    import hour_book as hb
    path = args.overlay if os.path.exists(args.overlay) else os.path.join(HERE, "..", "server", "pulse", f"overlay-{args.overlay}.json")
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    config = {k: v for k, v in raw.get("hourSets", raw).items() if k != "frames"}
    first = min(int(load(p)[0, 0] // 3600000) for p in glob.glob(os.path.join(args.data, "*USDT.npz")))
    start = max(hour(f"{args.year}-01-01"), first + 2880)
    end = hour(f"{args.year + 1}-01-01")
    history = {}
    for symbol in universe(args.data, start, args.coins, args.skip):
        a = load(os.path.join(args.data, symbol + ".npz"))
        h = (a[:, 0] // 3600000).astype(int)
        keep = (h >= start - WARM) & (h < end)
        history[symbol] = [[int(t), *map(float, r)] for t, r in zip(h[keep], a[keep, 1:6])]
    book = hb.HourBook({**config, "enabled": True})
    began = time.time()
    _, closed = hb.replay(book, history)
    took = time.time() - began
    parts: dict = {}
    for r in closed:
        if not r.volume or r.entry_hour < start:
            continue
        s, size = book.sets[r.set_i], book.share_of(r.set_i) * r.volume
        made = [(r.exit_hour, r.net * size * (1 + r.raised))] + [(r.exit_hour, net * much * size) for _, _, net, much in r.sizes if much]
        if r.add is not None:
            made.append((r.exit_hour, r.add * book.block[1] * size))
        for name in ("all", hb.GROUPS[s.group], *((f"{hb.GROUPS[s.group]} {s.range}",) if s.group == 2 else ()), f"{hb.GROUPS[s.group]} {'long' if s.side > 0 else 'short'} side"):
            part = parts.setdefault(name, [0, 0, []])
            part[0] += 1
            part[1] += r.volume
            part[2] += made
    out = {"year": args.year, "from": int(start), "coins": len(history), "skip": args.skip, "overlay": args.overlay, "sets": len(book.sets), "seconds": round(took, 1), "memoryMB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
           "groups": {name: {"orders": n, "volumes": volume, **figures(rows, start)} for name, (n, volume, rows) in sorted(parts.items())}}
    print(json.dumps(out, indent=1))
    if args.orders:
        with open(args.orders, "w", encoding="utf-8") as f:
            json.dump([(r.entry_hour, r.exit_hour, r.symbol, book.sets[r.set_i].id, r.net, r.volume) for r in closed if r.volume and r.entry_hour >= start], f)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(out, f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
