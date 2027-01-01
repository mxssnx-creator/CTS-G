#!/usr/bin/env python3
"""Public BingX funding rates of the coins of a fetch_candle_books.py folder, as DIR/funding.json {symbol: [[minute, rate], ...]}. usage: fetch_funding.py DIR"""
import calendar
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_candle_books import get  # noqa: E402

folder = sys.argv[1]
meta = json.load(open(os.path.join(folder, "universe.json")))
start, end = (calendar.timegm(time.strptime(meta[k], "%Y-%m-%d")) * 1000 for k in ("start", "end"))


def one(symbol):
    rows = {}
    for at in range(start, end, 30 * 86400000):                       # hourly funding at most: 720 rows a month, under the 1,000 of one answer
        for r in get("/openApi/swap/v2/quote/fundingRate", 5, symbol=symbol, startTime=at, endTime=min(end, at + 30 * 86400000), limit=1000):
            rows[int(r["fundingTime"]) // 60000] = float(r["fundingRate"])
    return symbol, sorted(rows.items())


with ThreadPoolExecutor(4) as pool:
    got = dict(pool.map(one, meta["symbols"]))
json.dump(got, open(os.path.join(folder, "funding.json"), "w"))
n = sorted(len(v) for v in got.values())
print(len(got), "coins, rates each", n[0], n[len(n) // 2], n[-1], "first", time.strftime("%m-%d %H:%M", time.gmtime(min(v[0][0] for v in got.values() if v) * 60)))
