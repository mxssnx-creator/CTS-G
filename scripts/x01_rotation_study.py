"""Screen on earlier closed, stage-qualified entries before running portfolio tests."""

import argparse
from pathlib import Path
import json
from concurrent.futures import ProcessPoolExecutor
from rotation_patterns import NAMES

from x01_turn_study import screen, select


def trials(family, n, short=False):
    for lane in (5, 10):
        for mode in (1, -1):
            for side in (-1, 1):
                for step in (1, 5, 6, 7, 8, 9):
                    for trail, ratio, hold in (("only", 3, 120), ("extend", 2, 60)):
                        yield dict(
                            config=[
                                "rotation",
                                f"{family}:{n}",
                                lane,
                                mode,
                                step,
                                ratio,
                                side,
                                trail,
                            ],
                            hold=hold,
                            trail_from=1,
                            weight=0.5,
                            stageFit=dict(endN=10, additionalEndN=[20, 30], minPf=1.1),
                        )


def micro_trials(family, n, short=False):
    for lane in (5, 10):
        for mode, side in ((1, -1), (-1, -1), (-1, 1)):
            for trail, stop in (
                ("scalp", 40),
                ("scalp", 80),
                ("only", 80),
                ("extend", 80),
                ("only", 160),
            ):
                row = dict(
                    config=["micro", f"{family}:{n}", lane, mode, 1, 0, side, trail],
                    hold=60,
                    trail_from=1,
                    weight=0.5,
                    stageFit=dict(endN=20, additionalEndN=[30, 45], minPf=1.2),
                )
                if stop <= 80:
                    row["stopBps"] = stop
                else:
                    row["config"][5] = stop / 20
                yield row


def screen_candidates(args):
    folder, end, family, n, limit, rows = args

    def candidates(f, period, short):
        return [r for r in rows if r["config"][1] == f"{f}:{period}"]

    return screen((folder, end, family, n, limit, False, candidates))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument(
        "--end",
        type=int,
        required=True,
        help="Exclusive training cutoff, milliseconds UTC",
    )
    p.add_argument("--symbols", type=int, default=50)
    p.add_argument("--micro", action="store_true")
    p.add_argument("--candidates", type=Path)
    p.add_argument(
        "--best-only",
        action="store_true",
        help="Return just the top candidate per step for comparison",
    )
    args = p.parse_args()
    if args.end % 60000 or args.symbols < 1:
        p.error("use a UTC minute boundary and positive symbol count")
    if args.micro and args.candidates:
        p.error("choose either micro grid or candidates")
    with ProcessPoolExecutor(4) as pool:
        if args.candidates:
            rows = json.loads(args.candidates.read_text())
            pairs = sorted(
                {
                    (r["config"][1].split(":")[0], int(r["config"][1].split(":")[1]))
                    for r in rows
                }
            )
            results = list(
                pool.map(
                    screen_candidates,
                    [
                        (args.folder, args.end, f, n, args.symbols, rows)
                        for f, n in pairs
                    ],
                )
            )
        else:
            families = (
                ("s-failure", "burst-failure", "quiet-trend", "range-stall")
                if args.micro
                else NAMES
            )
            periods = (16, 24) if args.micro else (10, 20)
            factory = micro_trials if args.micro else trials
            results = list(
                pool.map(
                    screen,
                    [
                        (args.folder, args.end, f, n, args.symbols, args.micro, factory)
                        for f in families
                        for n in periods
                    ],
                )
            )
    scores = [item for _, group in results for item in group]
    selected = select(scores, args.best_only)
    for row in selected:
        if row["config"][3] == -1:
            row["subtype"] = "Reverse"
    args.out.write_text(json.dumps(selected, indent=2) + "\n")
    args.out.with_suffix(".scores.json").write_text(
        json.dumps(dict(symbols=results[0][0], end=args.end, scores=scores))
    )
