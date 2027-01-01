#!/usr/bin/env python3
"""Public BingX candles for a long replay of the candle books (read only, no key, no order).

The universe is fixed BEFORE the window: open crypto USDT perpetuals with at least --listed days of candles before the start, ranked by their mean daily turnover of the --rank days before it.
Every book gets the venue's own candles of its length with its pre-history, as DIR/<tf>/<SYMBOL>.npy (rows: open minute, open, high, low, close, volume).

usage: fetch_candle_books.py --out DIR --start 2026-11-13 --end 2027-01-01 --top 100"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_audit_market import eligible_symbol  # noqa: E402

BASE = "https://open-api.bingx.com"
LENGTHS = {60: ("1h", 680), 30: ("30m", 120), 1: ("1m", 35)}      # minutes: venue name, days of pre-history (the live books read two years, 120 days, 35 for 5 minutes and 14 for 1 minute)
# 5-minute candles are built from the 1-minute ones: the venue keeps them for about 35 days only, the 1-minute ones for more than 110.
PAGE = {1: 1440}                                                                   # candles the venue gives at once; 1000 for every longer length, whatever is asked for
lock, due = threading.Lock(), [0.0]


def get(path, rate, **params):
    for attempt in range(8):
        with lock:
            at = max(time.monotonic(), due[0])
            due[0] = at + 1 / rate
        time.sleep(max(0.0, at - time.monotonic()))
        try:
            with urllib.request.urlopen(f"{BASE}{path}?{urllib.parse.urlencode(params)}", timeout=30) as r:
                got = json.load(r)
            if got.get("code") == 0:
                return got.get("data") or []
            if got.get("code") in (109425, 109415):                  # no such contract now
                return []
            error = f"code {got.get('code')} {got.get('msg')}"
        except Exception as e:                                        # noqa: BLE001  (network: asked again, and raised below when it never answers)
            error = repr(e)
        with lock:
            due[0] = max(due[0], time.monotonic() + min(30, 2 ** attempt))
    raise RuntimeError(f"{path} {params}: {error}")


def candles(symbol, name, tf, start, end, rate):
    """Rows of [start, end) in minutes, oldest first; the venue pages backwards from endTime."""
    rows, cursor, page = {}, end * 60000 - 1, PAGE.get(tf, 1000)
    while cursor >= start * 60000:
        got = get("/openApi/swap/v3/quote/klines", rate, symbol=symbol, interval=name, limit=page, endTime=cursor, startTime=max(start * 60000, cursor + 1 - page * tf * 60000))
        if not got:
            break
        for r in got:
            t = int(r["time"]) // 60000
            o, h, l, c, v = (float(r[k]) for k in ("open", "high", "low", "close", "volume"))
            if start <= t < end and t % tf == 0 and 0 < l <= min(o, c) <= max(o, c) <= h:
                rows[t] = (t, o, h, l, c, v)
        cursor -= page * tf * 60000
    return np.array([rows[t] for t in sorted(rows)], dtype=float).reshape(-1, 6)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--top", type=int, default=100)
    ap.add_argument("--rank", type=int, default=20)
    ap.add_argument("--listed", type=int, default=45)
    ap.add_argument("--rate", type=float, default=10.0)
    ap.add_argument("--jobs", type=int, default=12)
    a = ap.parse_args()
    start, end = (calendar.timegm(time.strptime(x, "%Y-%m-%d")) // 60 for x in (a.start, a.end))
    os.makedirs(a.out, exist_ok=True)
    meta_path = os.path.join(a.out, "universe.json")
    if os.path.exists(meta_path):
        meta = json.load(open(meta_path))
    else:
        names = sorted(r["symbol"] for r in get("/openApi/swap/v2/quote/contracts", a.rate) if eligible_symbol(r["symbol"]) and str(r.get("apiStateOpen")).lower() == "true")
        with ThreadPoolExecutor(a.jobs) as pool:
            daily = dict(zip(names, pool.map(lambda s: candles(s, "1d", 1440, start - max(a.rank, a.listed) * 1440, start, a.rate), names)))
        ranked = []
        for s, d in daily.items():
            last = d[d[:, 0] >= start - a.rank * 1440] if len(d) else d
            if len(d) >= a.listed and len(last) == a.rank:
                ranked.append((float((last[:, 4] * last[:, 5]).mean()), s))
        ranked.sort(reverse=True)
        meta = {"start": a.start, "end": a.end, "contracts": len(names), "eligible": len(ranked), "rankDays": a.rank, "listedDays": a.listed,
                "symbols": [s for _, s in ranked[:a.top]], "turnover": {s: round(v) for v, s in ranked[:a.top]}}
        json.dump(meta, open(meta_path, "w"), indent=1)
    print(f"{meta['contracts']} contracts, {meta['eligible']} eligible, {len(meta['symbols'])} taken", flush=True)
    jobs = [(tf, s) for tf in LENGTHS for s in meta["symbols"]]

    def one(job):
        tf, s = job
        path = os.path.join(a.out, str(tf), s + ".npy")
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            rows = candles(s, LENGTHS[tf][0], tf, start - LENGTHS[tf][1] * 1440, end, a.rate)
            with open(path + ".part", "wb") as fh:
                np.save(fh, rows)
            os.replace(path + ".part", path)
        rows = np.load(path)
        want = (end - start) // tf
        have = int((rows[:, 0] >= start).sum()) if len(rows) else 0
        return tf, s, len(rows), want - have
    with ThreadPoolExecutor(a.jobs) as pool:
        for k, (tf, s, n, missing) in enumerate(pool.map(one, jobs), 1):
            if missing or k % 50 == 0:
                print(f"{k}/{len(jobs)} {tf}m {s}: {n} candles, {missing} missing in the window", flush=True)


if __name__ == "__main__":
    main()
