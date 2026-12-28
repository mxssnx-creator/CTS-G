#!/usr/bin/env python3
"""Offline causal screen of settled-loss pauses on a saved portfolio replay.

This is a research utility. It never connects to an exchange or changes bot
configuration. Input is the supplied micro-test archive's sim_orders.csv.
"""

import argparse
import csv
import datetime as dt
import heapq
import io
import json
import zipfile
from collections import defaultdict


START = dt.datetime(2026, 11, 15, 17)
GROUP = ("Axis+Block", "Relate")
CAP = 8


def minute(value):
    return int((dt.datetime.fromisoformat(value) - START).total_seconds() / 60)


def load_signals(archive):
    signals = defaultdict(dict)
    with zipfile.ZipFile(archive) as source:
        with io.TextIOWrapper(source.open("sim_orders.csv"), encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                if row["strategy"] not in GROUP:
                    continue
                key = (minute(row["entryUTC"]), row["symbol"], int(row["profile"]))
                signals[key][row["strategy"]] = (
                    minute(row["exitUTC"]), float(row["net"]), float(row["factor"])
                )
    if not signals:
        raise ValueError("sim_orders.csv contains no selected strategy rows")
    return signals


def replay(signals, loss_threshold=None, loss_closes=None):
    """Replay admissions; settle exits before an entry at the same timestamp."""
    busy = {}
    active = []
    selected = []
    hourly_net = defaultdict(float)
    hourly_losses = defaultdict(int)
    stopped = set()

    for (entry, symbol, profile), values in sorted(signals.items()):
        present = [values[name] for name in GROUP if name in values]
        if not present:
            continue
        exit_at, net, factor = present[0]
        if not all(x == exit_at and abs(value / size - net / factor) < 1e-8
                   for x, value, size in present):
            raise ValueError("overlapping strategy rows disagree on exit or normalized return")

        size = sum(item[2] for item in present) / len(present) / CAP
        realized = net / factor * size
        while active and active[0][0] <= entry:
            settled_at, _, _, _, settled_net, _ = heapq.heappop(active)
            hour = (settled_at - 1) // 60  # exact-boundary exits belong to the prior hour
            hourly_net[hour] += settled_net
            if settled_net < 0:
                hourly_losses[hour] += 1

        busy = {key: close for key, close in busy.items() if close > entry}
        if symbol in busy or len(busy) >= CAP:
            continue

        hour = entry // 60
        if hour not in stopped:
            over_loss = loss_threshold is not None and hourly_net[hour] < -loss_threshold
            enough_losses = loss_closes is not None and hourly_losses[hour] >= loss_closes
            if over_loss or enough_losses:
                stopped.add(hour)
        if hour in stopped:
            continue

        busy[symbol] = exit_at
        heapq.heappush(active, (exit_at, entry, symbol, profile, realized, size))
        selected.append((exit_at, entry, symbol, profile, realized, size))
    return sorted(selected)


def measure(rows, lo, hi):
    hour_net = defaultdict(float)
    orders = 0
    gross_profit = gross_loss = stress_profit = stress_loss = net = equity = peak = drawdown = 0.0
    for exit_at, _, _, _, value, size in rows:
        hour = (exit_at - 1) // 60
        if not lo <= hour < hi:
            continue
        orders += 1
        hour_net[hour] += value
        gross_profit += max(value, 0.0)
        gross_loss += max(-value, 0.0)
        stressed = value - 0.05 * size
        stress_profit += max(stressed, 0.0)
        stress_loss += max(-stressed, 0.0)
        net += value
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)

    positive = sum(hour_net[hour] > 1e-12 for hour in range(lo, hi))
    negative = sum(hour_net[hour] < -1e-12 for hour in range(lo, hi))
    return {
        "orders": orders,
        "positive_hours": positive,
        "negative_hours": negative,
        "idle_hours": hi - lo - positive - negative,
        "pf": round(gross_profit / gross_loss, 4) if gross_loss else None,
        "stress_pf": round(stress_profit / stress_loss, 4) if stress_loss else None,
        "net": round(net, 4),
        "max_drawdown": round(drawdown, 4),
    }


def no_worse(dev, base):
    return (
        dev["orders"] >= 0.95 * base["orders"]
        and dev["positive_hours"] >= base["positive_hours"]
        and dev["negative_hours"] <= base["negative_hours"]
        and dev["pf"] >= base["pf"]
        and dev["stress_pf"] >= base["stress_pf"]
        and dev["net"] >= base["net"]
        and dev["max_drawdown"] <= base["max_drawdown"]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", help="path to x01-micro-test.zip")
    parser.add_argument("--dev-hours", type=int, default=504)
    parser.add_argument("--test-hours", type=int, default=504)
    args = parser.parse_args()
    signals = load_signals(args.archive)
    split = args.dev_hours
    end = split + args.test_hours
    base_rows = replay(signals)
    base_dev = measure(base_rows, 0, split)
    base_test = measure(base_rows, split, end)

    candidates = []
    for cents in range(1, 151):
        threshold = cents / 100
        rows = replay(signals, loss_threshold=threshold)
        candidates.append({
            "rule": {"loss_threshold": threshold, "trigger": "hourly net < -threshold"},
            "dev": measure(rows, 0, split),
            "test": measure(rows, split, end),
        })
    for count in range(1, 6):
        rows = replay(signals, loss_closes=count)
        candidates.append({
            "rule": {"negative_closes_in_hour": count},
            "dev": measure(rows, 0, split),
            "test": measure(rows, split, end),
        })

    strict = [candidate for candidate in candidates if no_worse(candidate["dev"], base_dev)]
    activity_candidates = [
        candidate for candidate in candidates
        if candidate["dev"]["orders"] >= 0.95 * base_dev["orders"]
        and candidate["dev"]["positive_hours"] >= base_dev["positive_hours"]
        and candidate["dev"]["negative_hours"] <= base_dev["negative_hours"]
    ]
    activity_best = max(
        activity_candidates,
        key=lambda item: (
            item["dev"]["positive_hours"],
            -item["dev"]["negative_hours"],
            item["dev"]["orders"],
        ),
        default=None,
    )
    print(json.dumps({
        "window_hours": {"dev": split, "test": args.test_hours},
        "portfolio": {"strategies": GROUP, "open_cap": CAP, "cost_stress_additional": 0.05},
        "baseline": {"dev": base_dev, "test": base_test},
        "candidate_count": len(candidates),
        "strict_dev_pass_count": len(strict),
        "best_dev_activity_tradeoff": activity_best,
    }, indent=2))


if __name__ == "__main__":
    main()
