"""Directed short-exit study on the same first 26 days and fixed training universe."""

import argparse, json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from x01_stage_study import setup, study, CFG, D
import numpy as np


def configs():
    sources = [
        ("regime", name, tf, mode, side)
        for name in ("wick-continuation:8", "dry-retest:16", "shock-retreat:8", "shock-retreat:16")
        for tf in (10, 15)
        for mode, side in ((1, -1), (-1, -1))
    ]
    sources.extend(
        [
            ("micro", "s-failure:16", 10, -1, -1),
            ("micro", "s-failure:20", 10, -1, -1),
            ("src", "rsi-momentum:short", 5, -1, 1),
            ("technical", "rsi-reset:7", 10, 1, 1),
            ("technical", "sar-adx:7", 10, -1, -1),
            ("technical", "adx-fade:7", 15, 1, -1),
        ]
    )
    for src, name, tf, mode, side in sources:
        for step in (1, 2, 2.5, 3, 3.5, 4, 5):
            for ratio, trail in ((4, "only"), (1.5, "tight")):
                yield [src, name, tf, mode, step, ratio, side, trail]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    syms = [
        s
        for s in CFG["laneBook"]["symbols"]
        if (args.folder / (s + ".npy")).exists()
        and np.load(args.folder / (s + ".npy"), mmap_mode="r").shape == (6, 33 * D)
    ][:100]
    if len(syms) != 100:
        raise ValueError("incomplete training sample")
    with ProcessPoolExecutor(args.workers, initializer=setup, initargs=(args.folder, syms)) as pool:
        with args.output.open("w") as stream:
            for res in pool.map(study, configs()):
                print(json.dumps(res), file=stream, flush=True)
