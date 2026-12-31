"""Rank independent exits on two earlier slices, then score two untouched slices."""

from pathlib import Path
import sys
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server/pulse"))
import strategy_core as sc
from channel_patterns import channels

DAY = 86400000
COST = 0.001
GRID = [
    sc.ExitSpec(s, 0.0, trail, h, stop_bps=bp)
    for s in (1, 2, 3, 4, 5, 8)
    for bp in sc.STOP_BPS
    for trail in ("off", "tight", "runner", "extend")
    for h in (15, 60)
]


def score(args):
    path, start, end, split = args
    a = np.load(path, allow_pickle=False)
    a = a[:, (a[0] >= start) & (a[0] < end)]
    if not np.array_equal(a[0], np.arange(start, end, 10000)):
        raise ValueError(f"incomplete {path}")
    b = sc.Bars(*a)
    scores = {}
    for width in (1, 6):
        x = a.reshape(6, -1, width)
        cols = (
            x[0, :, 0],
            x[1, :, 0],
            x[2].max(1),
            x[3].min(1),
            x[4, :, -1],
            x[5].sum(1),
        )
        for n in (12, 24, 60):
            for name, state in channels(*cols, n).items():
                edges = np.flatnonzero((state != 0) & (state != np.r_[0, state[:-1]]))
                for side in (-1, 1):
                    for mode in (-1, 1):
                        idx = (edges[state[edges] * mode == side] + 1) * width - 1
                        idx = idx[idx + 1 < len(b)]
                        idx = idx[b.v[idx + 1] > 0]
                        trades = sc.simulate(
                            b,
                            idx,
                            np.full(len(idx), side),
                            GRID,
                            cost=COST,
                            cooldown=12,
                            frame_seconds=10,
                        )
                        result = np.zeros((len(GRID), len(split) - 1, 5))
                        for j, (lo, hi) in enumerate(zip(split, split[1:])):
                            part = trades[
                                (b.t[trades["entry_i"]] >= lo)
                                & (b.t[trades["exit_i"]] < hi)
                            ]
                            net = part["ret"].astype(float) - COST
                            for k, weights in enumerate(
                                (
                                    np.ones(len(net)),
                                    net.clip(0),
                                    (-net).clip(0),
                                    (net - 0.0005).clip(0),
                                    (0.0005 - net).clip(0),
                                )
                            ):
                                result[:, j, k] = np.bincount(
                                    part["cfg"], weights=weights, minlength=len(GRID)
                                )
                        scores[name, n, width, mode, side] = result
    return scores


def convert_archives(source, destination):
    """Build the same 10s input layout from local daily Binance aggTrade zips."""
    import x01_ten_second as ticks

    destination.mkdir(parents=True, exist_ok=True)
    symbols = sorted({p.name.split("-")[0] for p in source.glob("*.zip")})
    for symbol in symbols:
        paths = sorted(source.glob(symbol + "-*.zip"))
        data = ticks.pd.concat([ticks.load(p) for p in paths], ignore_index=True)
        if not data.transact_time.is_monotonic_increasing or not np.all(
            np.diff(data.agg_trade_id) == 1
        ):
            raise ValueError(f"trade gap in {symbol}")
        bars = ticks.frames(data, 10)
        with (destination / (symbol + ".npy")).open("xb") as file:
            np.save(file, np.stack([getattr(bars, k) for k in bars.__slots__]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binance", type=Path)
    parser.add_argument("gate", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--archives",
        type=Path,
        help="Build Binance inputs from checksummed daily aggTrades first",
    )
    opts = parser.parse_args()
    if opts.archives:
        convert_archives(opts.archives, opts.binance)
    sc.lib()

    def bounds(folder):
        paths = sorted(folder.glob("*.npy"))
        data = [np.load(p, mmap_mode="r") for p in paths]
        first = int(max(a[0, 0] for a in data))
        last = int(min(a[0, -1] for a in data)) + 10000
        return paths, ((first + 59999) // 60000) * 60000, last // 60000 * 60000

    paths, t, u = bounds(opts.binance)
    gate, g, f = bounds(opts.gate)
    if not (u - t >= 8 * DAY - 60000 and f - g >= DAY and g >= u):
        raise ValueError("expected eight days followed by one out-of-time day")
    with ProcessPoolExecutor(4) as pool:

        def aggregate(files, start, end, split):
            total = 0
            keys = None
            for z in pool.map(score, [(p, start, end, split) for p in files]):
                if keys is None:
                    keys = list(z)
                assert keys == list(z)
                total += np.stack(list(z.values()))
            return keys, total

        keys, train = aggregate(paths, t, u, [t, t + 4 * DAY, t + 6 * DAY, u])
        check, test = aggregate(gate, g, f, [g, f])
    assert keys == check
    result = np.concatenate((train, test), axis=2)
    np.savez(opts.out, scores=result, keys=np.array(keys), bounds=[t, u, g, f])
    pf = result[..., 1] / np.maximum(result[..., 2], 1e-12)
    stress = result[..., 3] / np.maximum(result[..., 4], 1e-12)
    candidates = []
    for step in sorted({s.step for s in GRID}):
        choices = []
        for i, key in enumerate(keys):
            for j, s in enumerate(GRID):
                if s.step != step or train[i, j, 0, 0] < 30 or train[i, j, 1, 0] < 15:
                    continue
                choices.append((min(pf[i, j, :2]), i, j))
        # Two distinct minute signals for the staged replay. No holdout selection.
        picked = set()
        for value, i, j in sorted(choices, reverse=True):
            family, n, width, mode, side = keys[i]
            if width != 6 or i in picked:
                continue
            picked.add(i)
            cfg = GRID[j]
            candidates.append(
                dict(
                    config=[
                        "channel",
                        f"{family}:{n}",
                        1,
                        mode,
                        step,
                        0,
                        side,
                        cfg.trail,
                    ],
                    weight=1.0,
                    hold=cfg.hold_min,
                    trail_from=1,
                    stopBps=cfg.stop_bps,
                )
            )
            if len(picked) == 2:
                break
        seen = set()
        for value, i, j in sorted(choices, reverse=True):
            if i in seen:
                continue
            seen.add(i)
            print(
                json.dumps(
                    dict(
                        step=step,
                        signal=keys[i],
                        exit=GRID[j].id,
                        count=result[i, j, :, 0].tolist(),
                        pf=pf[i, j].round(3).tolist(),
                        stress=stress[i, j].round(3).tolist(),
                    )
                )
            )
            if len(seen) == 4:
                break

    opts.out.with_suffix(".candidates.json").write_text(
        json.dumps(candidates, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
