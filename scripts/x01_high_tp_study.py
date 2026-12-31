"""Train and cross-validate target-step oscillator configurations on archived candles."""

import argparse
import json
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from oscillator_patterns import BASE_NAMES, EXTENDED_NAMES
from x01_turn_study import screen, select

STEPS = (6, 7, 8, 9, 15)


def trials(family, n, short=False):
    for lane in (5, 10):
        for mode in (1, -1):
            for side in (-1, 1):
                for step in STEPS:
                    for trail, ratio, hold in (("only", 2, 120), ("runner", 1.25, 180)):
                        yield dict(
                            config=[
                                "oscillator",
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
                            subtype="Reverse" if mode == -1 else "General",
                            stageFit=dict(endN=10, additionalEndN=[20, 30], minPf=1.1),
                        )


def recheck(args):
    folder, end, rows, limit = args

    def candidates(f, n, short):
        return rows

    return screen((folder, end, "", 0, limit, False, candidates))


def grouped(rows):
    groups = {}
    for r in rows:
        groups.setdefault(tuple(r["config"][:3]), []).append(r)
    return list(groups.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--end", type=int, required=True)
    parser.add_argument("--symbols", type=int, default=50)
    parser.add_argument("--candidates", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--extended", action="store_true")
    a = parser.parse_args()
    if a.end % 60000 or a.symbols < 1 or not 1 <= a.workers <= 8:
        parser.error("invalid window, market count, or workers")
    with ProcessPoolExecutor(a.workers) as pool:
        if a.candidates:
            rows = json.loads(a.candidates.read_text())
            results = list(
                pool.map(
                    recheck, [(a.folder, a.end, r, a.symbols) for r in grouped(rows)]
                )
            )
        else:
            results = list(
                pool.map(
                    screen,
                    [
                        (a.folder, a.end, f, n, a.symbols, False, trials)
                        for f in (EXTENDED_NAMES if a.extended else BASE_NAMES)
                        for n in (10, 20)
                    ],
                )
            )
    scores = [s for _, group in results for s in group]
    survivors = select(scores)
    a.output.write_text(json.dumps(survivors, indent=2) + "\n")
    a.output.with_suffix(".scores.json").write_text(
        json.dumps(dict(symbols=results[0][0], end=a.end, scores=scores)) + "\n"
    )
    print("trials", len(scores), "qualified", len(survivors), flush=True)


if __name__ == "__main__":
    main()
