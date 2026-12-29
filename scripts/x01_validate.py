"""Cross-check Micro and wider fixed exits across three distinct historical samples."""

import argparse
from functools import partial
import multiprocessing as mp
import json
from pathlib import Path
import numpy as np
import x01_micro_sweep as sweep

extra_grid = [
    ("micro", f"{family}:{n}", lane)
    for lane in (15, 20, 30)
    for n in (4, 8, 16, 18, 20)
    for family in sweep.FAMILIES
]


def setup(grid, specs):
    sweep.patterns_grid = grid
    sweep.specs = specs


def collect(folder, grid, specs, workers):
    total = 0
    ends = set()
    files = sorted(folder.glob("*.npy"))
    with mp.Pool(workers, initializer=setup, initargs=(grid, specs)) as pool:
        for result, end in pool.imap(partial(sweep.go, custom=True), files):
            total += result
            ends.add(end)
    if len(ends) != 1:
        raise ValueError(f"Unaligned or empty sample {folder}")
    return total, ends.pop(), len(files)


def metrics(values):
    n, w, l, sw, sl = values
    return [int(n), sweep.ratio(w, l), sweep.ratio(sw, sl)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("recent", "prior", "validation"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--workers", type=int, default=7)
    parser.add_argument("--extra", action="store_true")
    args = parser.parse_args()
    grid = extra_grid if args.extra else sweep.fine_grid
    specs = sweep.specs if args.extra else sweep.specs + sweep.ordinary
    samples = [
        collect(folder, grid, specs, args.workers)
        for folder in (args.recent, args.prior, args.validation)
    ]
    ends = sorted(end for _, end, _ in samples)
    if min(np.diff(ends)) < 4320 * 60000:
        raise ValueError("Overlapping samples")
    a, p, v = [result for result, _, _ in samples]
    first = a[..., :2, :].sum(-2)
    last = a[..., 2, :]
    total = a.sum(-2)

    def good(x, count):
        return (x[..., 0] >= count) & (x[..., 1] > x[..., 2]) & (x[..., 2] > 0)

    def passes(x):
        return good(x, 30) & (x[..., 3] > x[..., 4])

    p = p.sum(-2)
    v = v.sum(-2)
    ok = (
        good(first, 20)
        & good(last, 10)
        & passes(total)
        & (total[..., 1] > 1.1 * total[..., 2])
        & passes(p)
    )
    rows = []
    for i, j, z in zip(*np.where(ok & passes(v))):
        mode, side = [(1, 1), (1, -1), (-1, 1), (-1, -1)][j]
        s = specs[z]
        k = (i, j, z)
        rows.append(
            dict(
                config=[*grid[i], mode, s.step, s.sl_ratio, side, "off"],
                weight=1,
                results=metrics(first[k])[:2]
                + metrics(last[k])[:2]
                + metrics(total[k])[1:],
                prior=metrics(p[k]),
                validation=metrics(v[k]),
            )
        )
    print(
        json.dumps(
            dict(
                samples=[dict(end=end, symbols=size) for _, end, size in samples],
                tested=ok.size,
                shortlisted=int(ok.sum()),
                qualified=rows,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
