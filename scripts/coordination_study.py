"""Cross-market, flow and volatility confirmations on August and September samples."""

import argparse
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median

from minute_lanes import read_month
from postbase_study import SYMBOLS, evaluate_period, qualifies, select

NAMES = ("Absorption", "Breadth break", "Relative reversal", "VWAP turn", "Flow continuation", "Breadth pullback")


def coordinated(data, warm):
    events = defaultdict(list)
    last = defaultdict(lambda: -100)
    for t in range(warm - 1, len(next(iter(data.values()))) - 1):
        returns = {sym: rows[t][3] / rows[t - 5][3] - 1 for sym, rows in data.items()}
        center = median(returns.values())
        rising = sum(x > 0 for x in returns.values())
        breadth = 1 if rising >= 11 else -1 if rising <= 4 else 0
        for sym, rows in data.items():
            o, h, l, c, v, buy = rows[t]
            if not v or h <= l:
                continue
            before = rows[t - 20 : t]
            total = sum(r[4] for r in before)
            if total <= 0 or v < 1.4 * total / 20:
                continue
            pressure = 2 * buy / v - 1
            prev = rows[t - 1]
            prior = 2 * prev[5] / prev[4] - 1 if prev[4] else 0
            move = returns[sym] - center
            atr = sum(r[1] - r[2] for r in before) / 20
            if atr <= 0:
                continue
            bottom, top = min(r[2] for r in before), max(r[1] for r in before)
            vwap = sum(r[3] * r[4] for r in before) / total
            loc = (c - l) / (h - l)
            flip = 1 if pressure > 0.2 and prior < -0.2 else -1 if pressure < -0.2 and prior > 0.2 else 0
            absorb = (
                1
                if pressure < -0.3 and loc > 0.65 and l < bottom
                else -1
                if pressure > 0.3 and loc < 0.35 and h > top
                else 0
            )
            brk = breadth if breadth * pressure > 0.2 and (c > top if breadth > 0 else c < bottom) else 0
            reversal = flip if -flip * move * c > 1.5 * atr else 0
            turn = (
                1
                if prev[3] < vwap <= c and pressure > 0.25
                else -1
                if prev[3] > vwap >= c and pressure < -0.25
                else 0
            )
            flow = (
                1
                if pressure > 0.45 and prior > 0.25 and c > o
                else -1
                if pressure < -0.45 and prior < -0.25 and c < o
                else 0
            )
            pull = breadth if breadth * move * c < -atr and breadth * pressure > 0.15 else 0
            for k, side in enumerate((absorb, brk, reversal, turn, flow, pull)):
                if side and t - last[sym, k] >= 5:
                    events[k, side].append((t + 1 - warm, sym))
                    last[sym, k] = t
    return events


def run(job):
    folder, month, day, days = job
    start, data, hashes = read_month(folder, month, [s + "USDT" for s in SYMBOLS], flow=True)
    data = {s: rows[(day - 1) * 1440 : (day + days) * 1440] for s, rows in data.items()}
    events = coordinated(data, 1440)
    return evaluate_period(
        start + day * 1440,
        days,
        hashes,
        {s: rows[1440:] for s, rows in data.items()},
        events,
        NAMES,
        parallel=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--month", choices=["2026-08", "2026-09"], default="2026-08")
    args = parser.parse_args()
    with ProcessPoolExecutor(2) as pool:
        train, test = pool.map(run, [(args.data, args.month, 1, 15), (args.data, args.month, 16, 12)])
    chosen = select(train["configs"])
    confirmed = [i for i in chosen if qualifies(test["configs"][i], True)]
    args.out.write_text(
        json.dumps(
            dict(train=train, test=test, chosen=chosen, confirmed=confirmed),
            separators=(",", ":"),
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
