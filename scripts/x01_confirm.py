"""Confirm candidates on a separate interval using an unchanged portfolio's prior UTC hours."""

from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import numpy as np
from x01_stage_study import CFG, CORE, sc, sb, sl, supported, core_engine
from x01_replay import core_lane, lane_book, score_entries

HOUR = 3600000


def by_hour(orders):
    sums = Counter()
    for r in orders:
        if r["exit"] is not None:
            sums[(r["exit"] - 1) // HOUR] += r["net"]
    return {
        h + 1: ("weak" if n < -0.001 else "strong" if n > 0.001 else "neutral")
        for h, n in sums.items()
    }


def metrics(values):
    win = sum(max(n, 0.0) for n in values)
    loss = -sum(min(n, 0.0) for n in values)
    return [len(values), round(win / loss, 6) if loss else None]


def passes(result, minimum, floor):
    count, pf = result
    return count >= minimum and pf is not None and pf > floor


def confirm(bars, candidates, benchmark, minutes):
    runner = core_lane.LaneRunner(None, print)
    runner.cfg = CORE
    runner.load(CFG, CORE.cost)
    cache = {}
    start = int(next(iter(bars.values())).t[-minutes])
    end = start + minutes * 60000
    if not benchmark or any(
        r["t"] < start or r["t"] >= end or r["symbol"] not in bars for r in benchmark
    ):
        raise ValueError(
            "the reference portfolio must cover the same markets and interval"
        )
    states = by_hour(benchmark)
    selected = []
    seen = set()
    try:
        for row in candidates:
            book = sb.selected(CORE.cost, runner.flags, [row])[0]
            key = tuple(row["config"]) + (
                book["hold"],
                book["pauseLost"],
                book["pauseWon"],
            )
            if key in seen:
                continue
            seen.add(key)
            tape = []
            entries = lane_book.entries(bars, CORE.cost, book, tape, cache, since=start)
            valid = sl.apply(
                [r for r in entries if r["t"] < end],
                tape,
                book,
                runner.stages,
                CORE.max_ddt_h,
                runner.days,
                bars,
            )
            groups = {s: [] for s in ("weak", "neutral", "strong")}
            for t, score, _, _, r in score_entries(valid, tape, end, 0, runner):
                state = states.get(t // HOUR, "neutral")
                if r["net"] is None or -score < runner.hour_floors.get(
                    state, runner.entry_pf
                ):
                    continue
                if supported(
                    CORE, r["step"], r["nets"], -score
                ) and not core_engine.axis_block(CORE, r["nets"], 0):
                    groups[state].append(r["net"])
            evidence = {state: metrics(nets) for state, nets in groups.items()}
            # Freeze weak and neutral specialists before testing slot competition.
            hours = [s for s in ("weak", "neutral") if passes(evidence[s], 12, 1.10)]
            values = [n for s in hours for n in groups[s]]
            result = metrics(values)
            if passes(result, 25, 1.25) and passes(
                metrics([x - 0.0005 for x in values]), 25, 1.0
            ):
                selected.append(
                    dict(
                        row, hours=hours, confirmation=result, hourConfirmation=evidence
                    )
                )
    finally:
        runner.close()
    return selected


def diverse(rows):
    """Keep the strongest worst-slice result per horizon and distinct trigger."""

    def rank(r):
        return (
            min(r["prior"][1], r["validation"][1], r["results"][3]),
            r["results"][5],
            r["confirmation"][1],
            -r["config"][4],
        )

    chosen = {}
    for row in sorted(rows, key=rank, reverse=True):
        src, name, tf, mode, step, _, side, _ = row["config"]
        key = (
            src,
            name,
            tf,
            mode,
            side,
            tuple(row["hours"]),
            step if step < 10 else int(step >= 21),
        )
        chosen.setdefault(key, row)
    return list(chosen.values())


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("reference", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("candidates", type=Path, nargs="+")
    p.add_argument("--symbols", type=int, default=100)
    p.add_argument("--minutes", type=int, default=20160)
    p.add_argument(
        "--diverse",
        action="store_true",
        help="Limit correlated exits to the strongest worst slice",
    )
    args = p.parse_args()
    size = 4320 + args.minutes
    names = [
        s
        for s in CFG["laneBook"]["symbols"]
        if (args.folder / (s + ".npy")).exists()
        and np.load(args.folder / (s + ".npy"), mmap_mode="r").shape[1] >= size
    ][: args.symbols]
    if (
        args.output.exists()
        or len(names) != args.symbols
        or args.symbols < 1
        or args.minutes < 1
    ):
        p.error("need complete markets, a positive duration and a separate output")
    bars = {s: sc.Bars(*np.load(args.folder / (s + ".npy"))[:, -size:]) for s in names}
    ts = bars[names[0]].t
    if not np.all(np.diff(ts) == 60000) or any(
        not np.array_equal(b.t, ts) for b in bars.values()
    ):
        raise ValueError("unaligned histories")
    result = confirm(
        bars,
        [r for f in args.candidates for r in json.loads(f.read_text())],
        json.loads(args.reference.read_text())["configured"],
        args.minutes,
    )
    if args.diverse:
        result = diverse(result)
    print(len(result), "qualified")
    args.output.write_text(json.dumps(result, indent=2) + "\n")
