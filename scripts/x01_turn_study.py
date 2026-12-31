"""Screen on earlier closed, stage-qualified entries before running portfolio tests."""

import argparse
from pathlib import Path
import json
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import x01_replay as xr
import screen_book
from turn_patterns import NAMES

DAY = 86400000
STEPS = (1, 5, 6, 7, 8, 9)


def trials(family, n, short=False):
    if short:
        for lane in (5, 10, 15):
            for mode in (1, -1):
                for side in (-1, 1):
                    for trail, ratio, hold in [
                        ("scalp", 4, 60),
                        ("only", 5, 120),
                        ("extend", 6, 120),
                    ]:
                        yield dict(
                            config=[
                                "turn",
                                f"{family}:{n}",
                                lane,
                                mode,
                                1,
                                ratio,
                                side,
                                trail,
                            ],
                            hold=hold,
                            trail_from=1,
                            weight=0.5,
                            stageFit=dict(endN=20, additionalEndN=[30, 45], minPf=1.25),
                        )
        return
    if family in NAMES[3:]:
        for lane in (5, 10):
            for mode in (1, -1):
                for side in (-1, 1):
                    for step in STEPS:
                        for trail, ratio, hold in [("only", 3, 120), ("extend", 2, 60)]:
                            yield dict(
                                config=[
                                    "turn",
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
                                stageFit=dict(
                                    endN=5, additionalEndN=[20, 30], minPf=1.05
                                ),
                            )
        return
    for mode in (1, -1):
        for side in (-1, 1):
            for s in STEPS:
                for trail, bp in (
                    [("scalp", 40), ("extend", 80)]
                    if s == 1
                    else [("only", 80), ("runner", 60)]
                ):
                    yield dict(
                        config=["turn", f"{family}:{n}", 5, mode, s, 0, side, trail],
                        stopBps=bp,
                        hold=60,
                        trail_from=1,
                        weight=0.5,
                        stageFit=dict(endN=10, additionalEndN=[20, 30], minPf=1.1),
                    )


def screen(args):
    folder, end, family, n, limit, short, *factory = args
    cfg = json.loads((xr.PULSE / "overlay-bingx-x01.json").read_text())
    r = xr.core_lane.LaneRunner(None, print)
    r.cfg = xr.core_engine.CoreConfig.from_overlay(cfg)
    r.load(cfg, r.cfg.cost)
    bars = {}
    start = end - 8 * DAY
    stamps = np.arange(start - 3 * DAY, end, 60000)
    for symbol in r.symbols:
        path = folder / (symbol + ".npy")
        if not path.exists():
            continue
        a = np.load(path, mmap_mode="r")
        i, j = np.searchsorted(a[0], [stamps[0], end])
        if np.array_equal(a[0, i:j], stamps):
            bars[symbol] = xr.strategy_core.Bars(*a[:, i:j])
        if len(bars) == limit:
            break
    if len(bars) != limit:
        raise ValueError("incomplete training basket")
    cache = {}
    scores = []
    for row in (factory[0] if factory else trials)(family, n, short):
        (book,) = screen_book.selected(r.cost, r.flags, [row])
        tape = []
        entries = [
            z
            for z in xr.lane_book.entries(bars, r.cost, book, tape, cache, since=start)
            if z["t"] < end
        ]
        passing = xr.signed_lanes.apply(
            entries, tape, book, r.stages, r.cfg.max_ddt_h, r.days, bars
        )
        due = [z[-1] for z in xr.score_entries(passing, tape, end, 0, r, book)]
        stats = []
        for lo in (start, start + 4 * DAY):
            closes = [
                (z["exit"], z["net"])
                for z in due
                if z["t"] >= lo and z["exit"] and z["exit"] <= lo + 4 * DAY
            ]
            stats.append(
                dict(
                    **xr.component_stats(closes),
                    stress=xr.component_stats([(x, v - 0.0005) for x, v in closes])[
                        "pf"
                    ],
                )
            )
        scores.append(dict(row=row, stats=stats))
    r.close()
    return list(bars), scores


def select(scores, best_only=False):
    ranked = {}
    selected = []
    for candidate in scores:
        halves = candidate["stats"]
        if len(halves) != 2 or any(
            a["n"] < 10
            or a["net"] <= 0.0005 * a["n"]
            or (a["stress"] is not None and a["stress"] <= 1)
            for a in halves
        ):
            continue
        row = candidate["row"]
        selected.append(row)
        rank = min(a["net"] / (0.001 + a["drawdown"]) for a in halves)
        step = row["config"][4]
        if step not in ranked or rank > ranked[step][0]:
            ranked[step] = (rank, row)
    return [ranked[k][1] for k in sorted(ranked)] if best_only else selected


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
    p.add_argument("--volume", action="store_true")
    p.add_argument("--short", action="store_true")
    p.add_argument(
        "--best-only",
        action="store_true",
        help="Return just the top candidate per step for comparison",
    )
    args = p.parse_args()
    if args.end % 60000 or args.symbols < 1:
        p.error("use a UTC minute boundary and positive symbol count")
    families = NAMES[3:] if args.volume else NAMES[:3]
    with ProcessPoolExecutor(4) as pool:
        results = list(
            pool.map(
                screen,
                [
                    (args.folder, args.end, f, n, args.symbols, args.short)
                    for f in families
                    for n in (10, 20)
                ],
            )
        )
    scores = [item for _, group in results for item in group]
    args.out.write_text(json.dumps(select(scores, args.best_only), indent=2))
    args.out.with_suffix(".scores.json").write_text(
        json.dumps(dict(symbols=results[0][0], end=args.end, scores=scores))
    )
