#!/usr/bin/env python3
"""Forward paper run of the lane book on live public candles. No keys, no orders.

  lane_shadow.py STATE_DIR symbols.json [--days 4]

Writes STATE_DIR/shadow.jsonl: every gated entry seen live (with the price at
the moment it was seen, to measure slippage) and, later, its result.
"""
import argparse
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "server", "pulse"))
import numpy as np  # noqa: E402
import strategy_core as sc  # noqa: E402
import lane_book  # noqa: E402

BASE = "https://open-api.bingx.com/openApi/swap/v3/quote/klines"


def klines(sym: str, start: int, end: int):
    rows, cur = {}, end
    while cur > start:
        url = f"{BASE}?symbol={sym}&interval=1m&limit=1440&endTime={cur}"
        with urllib.request.urlopen(url, timeout=30) as r:
            data = json.load(r).get("data") or []
        if not data:
            break
        for d in data:
            rows[int(d["time"])] = [float(d[k]) for k in ("open", "high", "low", "close", "volume")]
        oldest = min(int(d["time"]) for d in data)
        if oldest >= cur:
            break
        cur = oldest - 1
        time.sleep(0.1)
    return {t: v for t, v in rows.items() if t >= start}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("symbols")
    ap.add_argument("--days", type=float, default=4)
    ap.add_argument("--micro", action="store_true", help="the TP-3 candidate on the 1m lane")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    log = os.path.join(a.out, "shadow.jsonl")
    with open(a.symbols) as f:
        symbols = json.load(f)
    store = {s: {} for s in symbols}
    seen, closed = {}, set()
    started = int(time.time() * 1000)

    def refresh(sym: str) -> None:
        now = int(time.time() * 1000)
        have = max(store[sym]) if store[sym] else now - int(a.days * 86_400_000)
        try:
            store[sym].update(klines(sym, have - 60_000, now))
        except Exception as e:  # one coin failing only skips that coin
            print(time.strftime("%FT%T"), sym, "fetch", str(e)[:80], flush=True)
        for t in [t for t in store[sym] if t < now - int(a.days * 86_400_000) or t > now - 60_000]:
            del store[sym][t]  # too old, or the minute still forming

    while True:
        t0 = time.time()
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(refresh, symbols))
        bars = {}
        for s, rows in store.items():
            if len(rows) > 600:
                ts = sorted(rows)
                v = np.array([rows[t] for t in ts])
                bars[s] = sc.Bars(np.array(ts, dtype=np.int64), *(v[:, i] for i in range(5)))
        now = int(time.time() * 1000)
        with open(log, "a") as f:
            for r in lane_book.entries(bars, book=lane_book.MICRO_BOOK if a.micro else lane_book.BOOK):
                key = (r["t"], r["symbol"], r["set"])
                # only entries due after the start and seen while fresh
                if key not in seen and r["t"] >= started and now - r["t"] <= 7 * 60_000:
                    last = store[r["symbol"]]
                    seen[key] = r
                    f.write(json.dumps({"kind": "open", "seen": now, "lagS": round((now - r["t"]) / 1000),
                                        "seenPrice": last[max(last)][3], **{k: r[k] for k in ("t", "symbol", "set", "side", "price")}}) + "\n")
                if key in seen and r["exit"] is not None and key not in closed:
                    closed.add(key)
                    f.write(json.dumps({"kind": "close", **{k: r[k] for k in ("t", "symbol", "set", "side", "exit", "net")}}) + "\n")
        done = [seen[k] | {"net": None} for k in seen if k not in closed]
        rows = [json.loads(x) for x in open(log)] if os.path.exists(log) else []
        res = [x for x in rows if x["kind"] == "close"]
        print(f"{time.strftime('%FT%T')} coins {len(bars)} paper entries {len(seen)} open {len(done)} "
              f"closed {len(res)} PF {lane_book.pf(res):.2f} took {time.time() - t0:.0f}s", flush=True)
        time.sleep(max(5, 60 - (time.time() - t0)))


if __name__ == "__main__":
    main()
