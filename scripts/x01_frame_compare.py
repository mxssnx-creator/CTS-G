"""Cross-check 5s/10s futures signals and exits against 1m BingX histories."""

import argparse
import json
from pathlib import Path
import numpy as np
from x01_flow_study import PULSE, sb, sc
from x01_ten_second import load, frames, GRID
from dataclasses import replace

signals = [
    (name, n, lane)
    for name in [
        "s-failure",
        "trend-eff",
        "rsi-momentum",
        "range-turn",
        "wick-reject",
        "quiet-vote",
        "pressure-break",
        "thin-failure",
        "drift-pullback",
        "quiet-coil",
        "vote",
        "panic-reclaim",
        "vwap-reclaim",
    ]
    for n in (
        ["long", "short"]
        if name in ["trend-eff", "rsi-momentum"]
        else [6, 12, 16, 20, 24]
    )
    for lane in (1, 3, 5, 10)
]
grid = [sp for sp in GRID if sp.trail != "off" and sp.hold_min == 240]


def source(name):
    return (
        "src"
        if name in ["trend-eff", "rsi-momentum"]
        else "micro" if name == "s-failure" else "flow"
    )


def run(ticks, folder):
    import pandas as pd

    result = np.zeros((len(signals), 2, 2, len(grid), 6 if ticks else 4, 5))
    sy = json.load(open(PULSE / "overlay-bingx-x01.json"))["symbols"][:100]
    if ticks:
        sy = sorted(set(p.name.split("-")[0] for p in folder.glob("*.zip")))
    for h, s in enumerate(sy):
        if ticks:
            data = pd.concat(
                [load(p) for p in sorted(folder.glob(s + "-*.zip"))], ignore_index=True
            )
            if not np.all(np.diff(data.agg_trade_id) == 1):
                raise ValueError(s)
            b = frames(data, 60)
            bucket = b.t[0] // 86400000 * 86400000
            arr = [(frame, frames(data, frame)) for frame in [5, 10]]
        else:
            b = sc.Bars(*np.load(folder / (s + ".npy"))).tail(34560 if h < 15 else 8640)
            arr = [(60, b)]
        if not ticks and (
            len(b) != (34560 if h < 15 else 8640) or not np.all(np.diff(b.t) == 60000)
        ):
            raise ValueError(s)
        cache = {}
        for ix, (name, n, lane) in enumerate(signals):
            idx, d = sb.edges(s, b, source(name), f"{name}:{n}", lane, cache)
            for k, (frame, base) in enumerate(arr):
                specs = [replace(g, hold_min=g.hold_min * 60 // frame) for g in grid]
                for m, mode in enumerate([-1, 1]):
                    for z, side in enumerate([-1, 1]):
                        ids = idx[d * mode == side]
                        if not len(ids):
                            continue
                        if ticks:
                            ids = np.searchsorted(base.t, b.t[ids] + 60000) - 1
                            ids = ids[ids + 1 < len(base)]
                            ids = ids[base.v[ids + 1] > 0]
                        tr = sc.simulate(
                            base,
                            ids,
                            np.full(len(ids), side),
                            specs,
                            cost=0.001,
                            cooldown=120 // frame,
                        )
                        if not len(tr):
                            continue
                        for j, (u, v) in enumerate(
                            [(0, 4), (4, 6), (6, 8)]
                            if ticks
                            else [(21, 9), (9, 3), (3, 0), (3, 0)]
                        ):
                            if ticks:
                                p = tr[
                                    (base.t[tr["entry_i"]] >= bucket + u * 86400000)
                                    & (base.t[tr["exit_i"]] < bucket + v * 86400000)
                                ]
                            elif h >= 15 and j != 3:
                                continue
                            else:
                                p = tr[
                                    (tr["entry_i"] >= len(b) - u * 1440)
                                    & (tr["exit_i"] < len(b) - v * 1440)
                                ]
                            y = p["ret"].astype(float) - 0.001
                            for col, w in enumerate(
                                (
                                    None,
                                    y.clip(0),
                                    (-y).clip(0),
                                    (y - 0.0005).clip(0),
                                    (0.0005 - y).clip(0),
                                )
                            ):
                                result[ix, m, z, :, k * 3 + j, col] += np.bincount(
                                    p["cfg"], weights=w, minlength=len(grid)
                                )
        print(s, flush=True)
    return result


def compare(z):
    pf = z[..., 1] / np.maximum(z[..., 2], 1e-10)
    p = z[..., 3] / np.maximum(z[..., 4], 1e-10)
    for step in range(1, 5):
        good = (z[..., 0].min(axis=-1) >= 10) & np.array([s.step == step for s in grid])
        print(step, good.sum(), sum((pf.min(-1)[good] > 1)), sum(p.min(-1)[good] > 1))
        if good.any():
            key = np.unravel_index(
                np.argmax(np.where(good, pf.min(-1), -1)), good.shape
            )
            i, m, j, k = key
            print(signals[i], m, j, grid[k].id, pf[key].round(2), p[key].min())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bingx", type=Path)
    parser.add_argument("binance", type=Path)
    args = parser.parse_args()
    compare(np.concatenate((run(False, args.bingx), run(True, args.binance)), axis=4))
