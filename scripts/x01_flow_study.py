"""Research only. Use aligned UTC 1m numpy candles, 24 days for first 15 and 6 days for other 85."""

import json, sys, argparse
from pathlib import Path
import numpy as np

PULSE = Path(__file__).resolve().parents[1] / "server/pulse"
sys.path.insert(0, str(PULSE))
import strategy_core as sc, screen_book as sb
from flow_patterns import NAMES

STEPS = sorted(set(sc.STEPS_DEFAULT) | set(range(1, 11)))
GRID = [
    sc.ExitSpec(s, min(r, 25 / (1 + s)), trail, 240)
    for s in STEPS
    for r, trail in ((1.5, "off"), (3, "only"), (2, "runner"))
]
SIGNALS = [
    (f"{name}:{n}", lane, mode, side)
    for lane in (1, 3, 5, 15, 30)
    for n in (6, 12, 24)
    for name in NAMES
    for mode in (1, -1)
    for side in (-1, 1)
]
DAY = 1440


def collect(folder, symbols, wide):
    days = 3 if wide else 21
    totals = np.zeros((len(SIGNALS), len(GRID), days, 5))
    end = None
    for symbol in symbols:
        b = sc.Bars(*np.load(folder / (symbol + ".npy"))).tail((days + 3) * DAY)
        if end is None:
            end = b.t[-1]
        if (
            len(b) != (days + 3) * DAY
            or not np.all(np.diff(b.t) == 60000)
            or end != b.t[-1]
        ):
            raise ValueError(symbol)
        cache = {}
        for i, (name, lane, mode, side) in enumerate(SIGNALS):
            if i % 4 == 0:
                idx, d = sb.edges(symbol, b, "flow", name, lane, cache)
            events = idx[d * mode == side]
            if not len(events):
                continue
            tr = sc.simulate(b, events, np.full(len(events), side), GRID, cost=0.001)
            tr = tr[tr["entry_i"] >= 3 * DAY]
            net = tr["ret"].astype(float) - 0.001
            key = tr["cfg"] * days + tr["exit_i"] // DAY - 3
            for z, w in enumerate(
                (
                    None,
                    net.clip(0),
                    (-net).clip(0),
                    (net - 0.0005).clip(0),
                    (0.0005 - net).clip(0),
                )
            ):
                totals[i, :, :, z] += np.bincount(
                    key, weights=w, minlength=len(GRID) * days
                ).reshape(-1, days)
        print(symbol, flush=True)
    return totals


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--wide", action="store_true")
    args = p.parse_args()
    sy = json.loads((PULSE / "overlay-bingx-x01.json").read_text())["symbols"]
    sy = [
        s
        for s in sy
        if (args.folder / (s + ".npy")).exists()
        and np.load(args.folder / (s + ".npy"), mmap_mode="r").shape[1]
        >= (6 if args.wide else 24) * DAY
    ][: (100 if args.wide else 15)]
    if len(sy) != (100 if args.wide else 15):
        raise ValueError("Insufficient data")
    np.savez(args.output, totals=collect(args.folder, sy, args.wide), symbols=sy)
