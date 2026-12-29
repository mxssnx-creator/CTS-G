"""Evaluate closed trades across disjoint windows. This command never edits the live profile."""

import argparse
import sys
import json
import multiprocessing as mp
from pathlib import Path
import numpy as np

PULSE = Path(__file__).resolve().parents[1] / "server/pulse"
sys.path.insert(0, str(PULSE))
import strategy_core as sc, screen_book as sb, signal_sources as ss

from micro_patterns import FINE, FAMILIES, WINDOWS, patterns

patterns_grid = [
    ("micro", f"{family}:{n}", lane)
    for lane in (1, 3, 5, 10, 15, 30)
    for n in WINDOWS
    for family in FAMILIES
]
fine_grid = [x for x in patterns_grid if x[1].split(":")[0] in FINE]
sources = [
    ("src", s + ":" + r, l) for s in ss.SOURCES for r in ss.RANGES for l in (5, 15, 30)
] + [
    ("lib", f"{s}_n{n}_t15", 15)
    for s in ("burstfade", "rsirev", "atrx")
    for n in (14, 21, 34, 55)
]
specs = [
    sc.ExitSpec(s, r, "off", 240) for s in [1, 2, 3] for r in [1.0, 1.5, 2.5, 4.0, 5.0]
]


ordinary = [
    sc.ExitSpec(s, r, "off", 240) for s in (4, 5, 6, 8, 10) for r in (1.0, 1.5, 2.0)
]


def go(p, custom=False):
    grid = patterns_grid if custom else sources
    a = np.load(p)
    b = sc.Bars(a[0].astype("int64"), *a[1:])
    res = np.zeros((len(grid), 4, len(specs), 3, 5))
    if len(b) < (4320 if custom else 5400) or not np.all(np.diff(b.t) == 60000):
        raise ValueError(f"Bad candle series {p.stem}")
    intervals = (
        [(-4320, -2880), (-2880, -1440), (-1440, 0)]
        if custom
        else [(-5040, -2880), (-2880, -1150), (-1150, 0)]
    )
    previous = None
    for i, (src, name, l) in enumerate(grid):
        if custom and src == "src":
            if previous != l:
                t, o, h, low, c, v, at = sb._bars(b, l)
                columns = [x.tolist() for x in (t, o, h, low, c, v)]
                previous = l
            t, o, h, low, c, v = columns
            kind, rng = name.split(":")
            got = ss.states(c, kind, rng, h, low, v, o, t)
            state = np.sign([x if x is not None and x == x else 0 for x in got]).astype(
                np.int8
            )
            edge = np.flatnonzero((state != 0) & (state != np.r_[0, state[:-1]]))
            idx, d = at[edge], state[edge]
        elif custom:
            family, window = name.split(":")
            if previous != (l, window):
                *columns, at = sb._bars(b, l)
                from technical_patterns import technical

                calculate = technical if src == "technical" else patterns
                group = calculate(*columns, int(window))
                previous = l, window
            state = group[family]
            edge = np.flatnonzero((state != 0) & (state != np.r_[0, state[:-1]]))
            idx, d = at[edge], state[edge]
        else:
            idx, d = sb.edges(p.stem, b, src, name, l)

        for j, (mode, side) in enumerate([(1, 1), (1, -1), (-1, 1), (-1, -1)]):
            ii = idx[d * mode == side]
            tr = sc.simulate(b, ii, np.full(len(ii), side), specs, cost=0.001)
            n = tr["ret"].astype(float) - 0.001
            for k, (lo, hi) in enumerate(intervals):
                keep = (tr["entry_i"] >= len(b) + lo) & (tr["exit_i"] < len(b) + hi)
                x = n[keep]
                g = tr["cfg"][keep]
                for z, vals in enumerate(
                    (
                        np.ones(len(x)),
                        x.clip(0),
                        (-x).clip(0),
                        (x - 0.0005).clip(0),
                        (0.0005 - x).clip(0),
                    )
                ):
                    res[i, j, :, k, z] = np.bincount(
                        g, weights=vals, minlength=len(specs)
                    )
    sb._STATES.clear()

    return res, int(b.t[-1])


def ratio(won, lost):
    return round(float(won / lost), 4) if lost else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--patterns", action="store_true")
    parser.add_argument("--fine", action="store_true")
    parser.add_argument(
        "--ordinary",
        action="store_true",
        help="Test wider fixed exits on the fine grid",
    )
    args = parser.parse_args()
    global patterns_grid, specs
    if args.ordinary:
        args.fine = True
        specs = ordinary
    if args.fine:
        args.patterns = True
        patterns_grid = fine_grid
    from functools import partial

    worker = partial(go, custom=args.patterns)
    grid = patterns_grid if args.patterns else sources
    symbols = json.loads((PULSE / "overlay-bingx-x01.json").read_text())["laneBook"][
        "symbols"
    ]
    a = 0
    ends = set()
    with mp.Pool(args.workers) as pool:
        for result, end in pool.imap(
            worker, [args.folder / (s + ".npy") for s in symbols]
        ):
            a += result
            ends.add(end)
    if len(ends) != 1:
        raise ValueError("Align all markets to the same closing minute")
    n, w, l, sw, sl = a.transpose(4, 0, 1, 2, 3)
    out = []
    for i, j, z in zip(*np.where((n.min(-1) >= 10) & (w > l).all(-1))):
        mode, side = [(1, 1), (1, -1), (-1, 1), (-1, -1)][j]
        s = specs[z]
        c = [*grid[i], mode, s.step, s.sl_ratio, side, "off"]
        p = w[i, j, z]
        b = l[i, j, z]
        out.append(
            dict(
                config=c,
                gains=p.tolist(),
                losses=b.tolist(),
                counts=n[i, j, z].astype(int).tolist(),
                pf=[ratio(x, y) for x, y in zip(p, b)],
                overall=ratio(p.sum(), b.sum()),
                stressed=ratio(sw[i, j, z].sum(), sl[i, j, z].sum()),
            )
        )
    print(
        json.dumps(
            dict(lastBarMs=ends.pop(), tested=int(np.prod(n.shape[:3])), qualified=out),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
