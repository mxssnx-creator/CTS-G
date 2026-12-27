"""Completed-bar signal candidates for the October paper comparison."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from collections import defaultdict
from pathlib import Path
from minute_lanes import read_month
from postbase_study import SYMBOLS
import signal_sources as sources
from indication_extra import cts_c_technical


def candidates(job):
    folder, sym, month = job
    start, data, hashes = read_month(folder, month, [sym], flow=True)
    rows = data[sym][: 28 * 1440]
    o, h, l, c, v, buy = zip(*rows)
    times = [(start + i) * 60000 for i in range(len(rows))]
    hot = [i for i in range(120, len(rows) - 1) if v[i] > 1.6 * sum(v[i - 20 : i]) / 20]
    events = defaultdict(list)
    for name in sources.SOURCES:
        series = sources.states(c, name, "short", h, l, v, o, times)
        for i in hot:
            if series[i] and series[i] != series[i - 1]:
                events[name].append((i + 1, series[i]))
    for kind in ("efficiency", "volume_break", "atr_break"):
        for i in hot:
            vote = cts_c_technical(rows[i - 60 : i + 1], 10, 1, kind)
            if vote:
                events["cts-c-" + kind].append((i + 1, vote[0]))
    fast, slow = sources.ema(c, 8), sources.ema(c, 21)
    tr = [0] + [max(h[j], c[j - 1]) - min(l[j], c[j - 1]) for j in range(1, len(c))]
    for n in (5, 8):
        rsi = sources.rsi(c, n)
        for i in hot:
            direction = 1 if rsi[i - 1] <= 65 < rsi[i] else -1 if rsi[i - 1] >= 35 > rsi[i] else 0
            if direction:
                events[f"cts-c-rsi-{n}"].append((i + 1, direction))
    for i in hot:
        trend = 1 if fast[i] > slow[i] else -1 if fast[i] < slow[i] else 0
        atr = sum(tr[i - 14 : i]) / 14
        high, low = max(h[i - 20 : i]), min(l[i - 20 : i])
        rise = c[i] - c[i - 1]
        if trend * rise > 0:
            events["cts-kn-momentum"].append((i + 1, trend))
            if trend * ((c[i - 1] - c[i - 20]) * 4 / 19 - rise) > 0.65 * atr:
                events["cts-s-forecast"].append((i + 1, trend))
        if trend * (c[i] - (high if trend > 0 else low)) > 0.1 * atr:
            events["cts-s-donchian"].append((i + 1, trend))
        upper, lower = h[i - 2], l[i - 2]
        if (
            h[i - 1] <= upper
            and l[i - 1] >= lower
            and h[i - 1] - l[i - 1] <= 0.65 * (upper - lower)
            and upper - lower <= 2 * atr
            and trend * (c[i - 1] - c[i - 20]) > 0
            and 0 < trend * (c[i] - (upper if trend > 0 else lower)) <= atr
        ):
            events["cts-s-inside"].append((i + 1, trend))
        if trend and trend * (c[i - 1] - (max(h[i - 21 : i - 1]) if trend > 0 else min(l[i - 21 : i - 1]))) > 0:
            if trend * rise > 0:
                events["cts-c-continuation"].append((i + 1, trend))
        for side in (1, -1):
            bound = max(h[i - 11 : i - 1]) if side > 0 else min(l[i - 11 : i - 1])
            if (
                trend == side
                and side * (c[i - 1] - bound) > 0
                and side * (c[i] - bound) > 0
                and side * ((l[i] if side > 0 else h[i]) - bound) <= 0
            ):
                events["cts-c-retest"].append((i + 1, side))

        def wr(j):
            top, bottom = max(h[j - 13 : j + 1]), min(l[j - 13 : j + 1])
            return -100 * (top - c[j]) / (top - bottom) if top > bottom else -50

        prev, cur = wr(i - 1), wr(i)
        flow = 2 * buy[i] / v[i] - 1
        turn = 1 if prev < -80 <= cur else -1 if prev > -20 >= cur else 0
        if turn and turn * flow > 0.2:
            events["Williams flow"].append((i + 1, turn))
        mid = sum(c[i - 20 : i]) / 20
        quiet = max(h[i - 5 : i]) - min(l[i - 5 : i]) < 0.45 * (max(h[i - 20 : i]) - min(l[i - 20 : i]))
        side = (
            1 if c[i] > max(h[i - 5 : i]) and c[i] > mid else -1 if c[i] < min(l[i - 5 : i]) and c[i] < mid else 0
        )
        if quiet and side * flow > 0.3:
            events["Compression release"].append((i + 1, side))
        flip = (
            1
            if l[i] < min(l[i - 10 : i]) and c[i] > h[i - 1]
            else -1
            if h[i] > max(h[i - 10 : i]) and c[i] < l[i - 1]
            else 0
        )
        if flip and flip * flow > 0.15:
            events["Sweep engulf"].append((i + 1, flip))
    return sym, events


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--month", choices=["2026-10", "2026-11"], default="2026-10")
    args = parser.parse_args()
    with ProcessPoolExecutor(4) as pool:
        result = dict(pool.map(candidates, [(args.data, s + "USDT", args.month) for s in SYMBOLS]))
    args.out.write_text(json.dumps(result, separators=(",", ":")))
