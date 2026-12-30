"""Screen on 23 days, leaving the last seven untouched. Data: 33 aligned days of 1m OHLCV."""

from argparse import ArgumentParser
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
import numpy as np

PULSE = Path(__file__).resolve().parents[1] / "server/pulse"
sys.path.insert(0, str(PULSE))
import strategy_core as sc
import screen_book as sb
from regime_patterns import NAMES
from trend_patterns import NAMES as TREND_NAMES, REFERENCE

D = 1440
STEPS = sorted(set(range(1, 71)) | set(sc.STEPS_DEFAULT))
GRID = [
    sc.ExitSpec(s, min(r, 25 / (1 + s)), trail, 240)
    for s in STEPS
    for r, trail in (
        (1.5, "off"),
        (2, "runner"),
        (0.85, "swing"),
        (3, "scalp") if s <= 10 else (1, "only"),
    )
]
SIGNALS = [
    (f"{name}:{n}", tf, way, side)
    for tf in (5, 10, 15)
    for n in (8, 16)
    for name in NAMES
    for way in (1, -1)
    for side in (-1, 1)
]


TREND_SIGNALS = [
    (f"{name}:{n}", tf, way, side)
    for tf in (5, 15)
    for n in (8, 16)
    for name in TREND_NAMES
    for way in (1, -1)
    for side in (-1, 1)
]
TREND_GRID = [
    sc.ExitSpec(step, min(r, 25 / (1 + step)), trail, hold, lost, won)
    for step in STEPS
    for r, trail, hold, lost, won in (
        (1.25, "lock", 60, 0, 0),
        (2, "extend", 120, 10, 0),
        (3, "early", 60, 0, 5),
        (0.85, "off", 240, 15, 5),
    )
]


MICRO_SIGNALS = [
    (f"{name}:{n}", tf, way, side)
    for tf in (3, 5)
    for n in (6, 12, 30)
    for name in TREND_NAMES
    for way in (1, -1)
    for side in (-1, 1)
]
MICRO_GRID = [
    sc.ExitSpec(step, r, trail, hold, lost, won)
    for step in (1, 2, 2.5, 3, 3.5, 4)
    for r, trail, hold, lost, won in (
        (1, "lock", 15, 3, 0),
        (1.5, "extend", 30, 0, 3),
        (2, "early", 45, 10, 0),
        (3, "off", 60, 0, 10),
        (2.5, "runner", 90, 10, 5),
        (4, "only", 120, 5, 15),
    )
]


def study_grid(trend):
    if trend == "micro":
        return MICRO_SIGNALS, MICRO_GRID
    return (TREND_SIGNALS, TREND_GRID) if trend else (SIGNALS, GRID)


def collect(path, trend=False):
    signals, grid = study_grid(trend)
    data = np.load(path, allow_pickle=False)
    if (
        data.shape != (6, 33 * D)
        or not np.all(np.diff(data[0]) == 60000)
        or not np.isfinite(data).all()
    ):
        raise ValueError(f"Bad data {path}")
    b = sc.Bars(*data[:, : 26 * D])
    totals = np.zeros((len(signals), len(grid), 3, 5))
    cache = {}
    if trend:
        cache["reference"] = sc.Bars(
            *np.load(path.parent / (REFERENCE + ".npy"), allow_pickle=False)[
                :, : 26 * D
            ]
        )
    for i, (name, tf, way, side) in enumerate(signals):
        if i % 4 == 0:
            idx, dirs = sb.edges(
                path.stem, b, "trend" if trend else "regime", name, tf, cache
            )
        selected = idx[dirs * way == side]
        if not len(selected):
            continue
        trades = sc.simulate(
            b, selected, np.full(len(selected), side), grid, cost=0.001
        )
        a = np.searchsorted([3 * D, 11 * D, 19 * D], trades["entry_i"], side="right")
        z = np.searchsorted([3 * D, 11 * D, 19 * D], trades["exit_i"], side="right")
        ok = (a == z) & (a > 0)
        nets = trades["ret"][ok].astype(float) - 0.001
        key = trades["cfg"][ok] * 3 + a[ok] - 1
        for j, w in enumerate(
            (
                None,
                nets.clip(0),
                (-nets).clip(0),
                (nets - 0.0005).clip(0),
                (0.0005 - nets).clip(0),
            )
        ):
            totals[i, :, :, j] = np.bincount(
                key, weights=w, minlength=3 * len(grid)
            ).reshape(-1, 3)
    return int(data[0, -1]), totals


def qualify(totals, trend=False):
    signals, grid = study_grid(trend)
    counts, win, loss, _, _ = np.moveaxis(totals, -1, 0)
    pf = win / np.maximum(loss, 1e-12)
    combined = win.sum(-1) / np.maximum(loss.sum(-1), 1e-12)
    out = []
    for i, j in zip(
        *np.where(
            (counts.min(-1) >= 30)
            & (loss.min(-1) > 0)
            & (pf.min(-1) > 1)
            & (combined > 1.10)
        )
    ):
        name, tf, way, side = signals[i]
        g = grid[j]
        vals = totals[i, j]
        num, w, l, sw, sl = vals.sum(axis=0)
        out.append(
            dict(
                config=[
                    "trend" if trend else "regime",
                    name,
                    tf,
                    way,
                    g.step,
                    g.sl_ratio,
                    side,
                    g.trail,
                ],
                hold=g.hold_min,
                pauseLost=g.pause_lost,
                pauseWon=g.pause_won,
                trail_from=1,
                weight=1.0,
                results=[
                    int(counts[i, j, 0]),
                    pf[i, j, 0],
                    int(counts[i, j, 1]),
                    pf[i, j, 1],
                    w / l,
                    sw / sl,
                ],
                validation=[int(counts[i, j, 2]), pf[i, j, 2], vals[2, 3] / vals[2, 4]],
                prior=[int(counts[i, j, 0]), pf[i, j, 0], vals[0, 3] / vals[0, 4]],
                n=int(num),
                floor=float(pf[i, j].min()),
            )
        )
    return sorted(out, key=lambda r: (-r["floor"], -r["results"][4]))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--symbols", type=int, default=100)
    signals = parser.add_mutually_exclusive_group()
    signals.add_argument("--trend", action="store_true")
    signals.add_argument("--micro", dest="trend", action="store_const", const="micro")
    args = parser.parse_args()
    syms = json.loads((PULSE / "overlay-bingx-x01.json").read_text())["laneBook"][
        "symbols"
    ]
    files = [args.folder / (s + ".npy") for s in syms]
    files = [
        f
        for f in files
        if f.exists() and np.load(f, mmap_mode="r").shape == (6, 33 * D)
    ][: args.symbols]
    if len(files) != args.symbols:
        raise ValueError("not enough complete series")
    ends = set()
    total = 0
    with ProcessPoolExecutor(args.workers) as pool:
        for i, (end, part) in enumerate(
            pool.map(collect, files, [args.trend] * len(files))
        ):
            ends.add(end)
            total += part
            print(i + 1, files[i].stem, flush=True)
    if len(ends) != 1:
        raise ValueError("inconsistent end")
    np.save(args.output.with_suffix(".npy"), total)
    wins = qualify(total, args.trend)
    print(total.shape[0] * total.shape[1], "tested", len(wins), "qualified")
    args.output.write_text(json.dumps(wins, indent=2) + "\n")


if __name__ == "__main__":
    main()
