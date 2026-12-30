"""Refit low-range entries, pause durations and trailing exits on three chronological slices."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import numpy as np
import x01_stage_study as fit


def candidates(raw, width):
    base = fit.shortlist(raw, width, True)
    low = [r for r in base if r[4] <= 12]
    for r in low:
        yield r
        for sl, trail, hold, lost, won in (
            (2, "lock", 60, 5, 15),
            (3, "extend", 120, 10, 0),
            (1.5, "early", 60, 15, 5),
        ):
            yield r[:5] + [sl, r[6], trail, hold, lost, won]
    # The same directions and exits are separate Sets, even for a shared signal.
    for original in json.loads((fit.PULSE / "x01_screen.json").read_text()):
        if not original.get("enabled", True) or original["config"][4] > 6:
            continue
        row = original["config"]
        for step in sorted({1, row[4]}):
            for lost, won in ((0, 10), (15, 0), (10, 5)):
                yield (
                    row[:4] + [step] + row[5:] + [original.get("hold", 240), lost, won]
                )


def holds(rows):
    for row in rows:
        if not row.get("enabled", True):
            continue
        config = row["config"]
        for hold in (15, 30, 45, 90):
            yield config + [hold, row.get("pauseLost", 0), row.get("pauseWon", 0)]
            if config[4] in (2, 3, 4, 5, 6):
                for step in (1, config[4]):
                    yield config[:4] + [step, 2, config[6], "early", hold, 10, 0]
                    yield config[:4] + [step, 1.5, config[6], "lock", hold, 0, 5]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("trend_totals", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--width", type=int, default=5)
    p.add_argument("--symbols", type=int, default=100)
    p.add_argument(
        "--holds",
        action="store_true",
        help="Pass a screened JSON profile instead of trend totals and fit shorter expiries",
    )
    args = p.parse_args()
    if args.output.exists() or args.output.with_suffix(".jsonl").exists():
        p.error("choose a new research output")
    names = [
        s
        for s in fit.CFG["laneBook"]["symbols"]
        if (args.folder / (s + ".npy")).exists()
        and np.load(args.folder / (s + ".npy"), mmap_mode="r").shape == (6, 33 * fit.D)
    ]
    if not 1 <= args.symbols <= len(names) or args.width < 1:
        p.error("invalid sample size")
    if args.holds:
        configs = sorted(
            {tuple(c) for c in holds(json.loads(args.trend_totals.read_text()))}
        )
    else:
        configs = list(
            dict.fromkeys(
                tuple(c) for c in candidates(np.load(args.trend_totals), args.width)
            )
        )
    result = []
    with ProcessPoolExecutor(
        args.workers,
        initializer=fit.setup,
        initargs=(args.folder, names[: args.symbols]),
    ) as pool:
        with args.output.with_suffix(".jsonl").open("x") as stream:
            for i, res in enumerate(pool.map(fit.study, configs)):
                result.extend(fit.select([res]))
                print(json.dumps(res), file=stream, flush=True)
                if i % 20 == 0:
                    print(i, len(configs), len(result), flush=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
