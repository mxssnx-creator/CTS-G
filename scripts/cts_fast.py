"""Compiled training scan with reference checks on every qualifying Set."""

import argparse
from array import array
import ctypes as ct
from itertools import product
import json
from pathlib import Path
import cts_lanes as lanes
from postbase_study import COST, DEFAULTS, SYMBOLS


def screen(folder, signals, library):
    lanes.init(folder)
    names = sorted(s + "USDT" for s in SYMBOLS)
    if sorted(signals) != names:
        raise ValueError("Missing or unexpected symbols")
    compiled = ct.CDLL(str(library.resolve())).screen
    i, d = ct.c_int, ct.c_double
    ints, doubles = ct.POINTER(i), ct.POINTER(d)
    compiled.argtypes = [doubles, i, i, ints, i, i, d, d, d, d, ints, i, doubles]
    compiled.restype = None
    raw = array("d", (v for s in names for row in lanes.BARS[1][s] for v in row[:4]))
    bars = (d * len(raw)).from_buffer(raw)
    if len(raw) != len(names) * 15 * 1440 * 4:
        raise ValueError("Invalid training block length")
    settings = [x for path in lanes.PATHS.values() for stage in path for x in stage]
    paths = (i * len(settings))(*settings)
    output = (d * (16 * len(lanes.PATHS)))()
    results = []
    profiles = sorted(set().union(*signals.values()))
    for index, (name, side) in enumerate(product(profiles, (-1, 1))):
        events = sorted((t, s) for s in names for t, direction in signals[s].get(name, []) if direction == side)
        items = array("i", (x for t, s in events if 1440 <= t < 16 * 1440 for x in (t - 1440, names.index(s))))
        entries = (i * len(items)).from_buffer(items)
        for step, ratio in product(DEFAULTS["steps"], DEFAULTS["slRatios"]):
            tp = step / 1000 + COST
            compiled(
                bars,
                len(names),
                15,
                entries,
                len(items) // 2,
                side,
                tp,
                tp * ratio,
                COST,
                max(1.15, 1 + step * 0.015),
                paths,
                len(lanes.PATHS),
                output,
            )
            train = test = None
            for k, path in enumerate(lanes.PATHS):
                stages = []
                for off in range(k * 16, k * 16 + 16, 4):
                    n, pf, net, wins = output[off : off + 4]
                    stages.append([int(n), round(pf, 6) if pf >= 0 else None, round(net, 8), int(wins)])
                selected = lanes.passes(stages, step)
                if selected or (index % 67 == 0 and step == 3 and ratio == 1):
                    if train is None:
                        train = lanes.fills(events, 1, 15, side, step, ratio)
                    if lanes.run_path(train, path, step)[0] != stages:
                        raise ValueError(f"Native stage mismatch {name} {side} {path} {step} {ratio}")
                result = [name, side, step, ratio, path, stages, None, False, []]
                if selected:
                    if test is None:
                        test = lanes.fills(events, 16, 12, side, step, ratio)
                    check, ledger = lanes.run_path(test, path, step, True)
                    result[6:] = [check, lanes.passes(check, step, True), ledger]
                results.append(result)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--events", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--library", type=Path, required=True)
    args = parser.parse_args()
    results = screen(args.data, json.loads(args.events.read_text()), args.library)
    args.out.write_text(json.dumps(results, separators=(",", ":"), allow_nan=False))
