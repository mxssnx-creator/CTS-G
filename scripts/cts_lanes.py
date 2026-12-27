"""Per-Set qualification with exact lane ancestry and prior-close decisions."""

import argparse
import json
from bisect import bisect_left
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
from postbase_study import FLOOR, COST, SYMBOLS, DEFAULTS, hb, settle, stats, tp_range_of
from minute_lanes import read_month

# Each stage reads only the preceding stage's settled orders on the same path.
PATHS = {
    "Fast": ((12, 2, 3), (8, 1, 2), (6, 1, 2)),
    "Balanced": ((24, 3, 4), (16, 2, 3), (10, 1, 2)),
    "Slow": ((48, 4, 5), (24, 2, 3), (12, 2, 2)),
}
BARS = {}


def advance(tape, spec, floor, trace):
    n, pause, follow = spec
    lane = hb._Lane(n, floor, False, pause, follow)
    closes, decisions, child = [], [], []
    for row in tape:
        entry, exit_, *_ = row
        before = bisect_left(closes, entry)
        if before and decisions[before - 1]:
            child.append(row + [decisions[before - 1]] if trace else row)
        lane.push(row[3])
        closes.append(exit_)
        if lane.open and trace:
            if lane.left == follow - 1:
                last = [len(closes), exit_, lane.gain, lane.loss]
            decisions.append(last)
        else:
            decisions.append(lane.open)
    return child


def run_path(base, path, step, trace=False):
    floor = max(1.15, FLOOR[tp_range_of(step)], 1 + step * 0.015)
    stages = [stats([r[3] for r in base])]
    for k, spec in enumerate(PATHS[path]):
        base = advance(base, spec, floor + k * 0.05, trace)
        stages.append(stats([r[3] for r in base]))
    return stages, base


def passes(stages, step, validation=False, minimum_pf=None, stage_margin=0.05):
    minimum = DEFAULTS["validationMinimum" if validation else "selectionMinimum"]
    base_floor = max(1.15, 1 + step * 0.015) if minimum_pf is None else float(minimum_pf)
    for k, (n, pf, net, wins) in enumerate(stages[1:]):
        if n < minimum[k] or pf is None or pf < round(base_floor + k * stage_margin, 6) or net <= 0:
            return False
    return True


def fills(events, day, days, side, step, ratio):
    busy, base = {}, []
    tp = step / 1000 + COST
    for t, sym in events:
        if not day * 1440 <= t < (day + days) * 1440 or t <= busy.get(sym, -1):
            continue
        entry = t - day * 1440
        end, net, reason = settle(BARS[day][sym], entry, side, tp, tp * ratio)
        busy[sym] = end + day * 1440
        base.append([entry, end, sym, net, reason])
    return sorted(base, key=lambda x: (x[1], x[2]))


def init(folder):
    start, data, hashes = read_month(folder, "2026-10", [s + "USDT" for s in SYMBOLS])
    for day, stop in ((1, 16), (16, 28)):
        BARS[day] = {s: rows[day * 1440 : stop * 1440] for s, rows in data.items()}


def evaluate(job):
    (name, side), events = job
    results = []
    for step, ratio in product(DEFAULTS["steps"], DEFAULTS["slRatios"]):
        train = fills(events, 1, 15, side, step, ratio)
        test = None
        for path in PATHS:
            stages, _ = run_path(train, path, step)
            result = [name, side, step, ratio, path, stages, None, False, []]
            if passes(stages, step):
                if test is None:
                    test = fills(events, 16, 12, side, step, ratio)
                check, ledger = run_path(test, path, step, True)
                result[6:] = [check, passes(check, step, True), ledger]
            results.append(result)
    return results


def screen(folder, signals):
    groups = defaultdict(list)
    for symbol, m in signals.items():
        for name, events in m.items():
            for side in (-1, 1):
                groups[name, side]
            for t, side in events:
                groups[name, side].append((t, symbol))
    for group in groups.values():
        group.sort()
    with ProcessPoolExecutor(4, initializer=init, initargs=(folder,)) as pool:
        return [r for batch in pool.map(evaluate, sorted(groups.items())) for r in batch]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--events", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    results = screen(args.data, json.loads(args.events.read_text()))
    args.out.write_text(json.dumps(results, separators=(",", ":"), allow_nan=False))
