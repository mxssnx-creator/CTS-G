"""Fit stop ceilings one TP at a time on an earlier aligned three-day basket."""

from pathlib import Path
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from contextlib import redirect_stdout
import os
from copy import deepcopy
import x01_replay as xr
import screen_book
from x01_fill_replay import label_for
from pressure_patterns import NAMES
from x01_audit import audit


def profile():
    base = json.loads((xr.PULSE / "x01_screen.json").read_text())
    extra = json.loads(Path(__file__).with_name("x01_tp_study.json").read_text())
    return [r for r in base + extra if r.get("enabled", True)]


def capped(rows, ceiling):
    trial = deepcopy(rows)
    if ceiling is None:
        return trial
    for row in trial:
        cfg = row["config"]
        target = (1 + cfg[4]) * 10
        old = row.get("stopBps", min(250, max(20, target * cfg[5])))
        if old <= ceiling:
            continue
        if ceiling <= 80:
            row.update(stopBps=ceiling)
            cfg[5] = 0
        else:
            cfg[5] = ceiling / target
    return trial


def variants(rows):
    step = rows[0]["config"][4]
    limits = list(range(10, 81, 5)) if step <= 4 else [80, 120, 160, 200]
    seen = []
    for cap in [None] + limits:
        trial = capped(rows, cap)
        if trial not in seen:
            seen.append(trial)
            yield cap, trial


def run(args):
    folder, step, rows, *options = args
    minutes, symbols = options[0] if options else (4320, None)
    results = []
    for cap, trial in variants(rows):
        report = {}
        with open(os.devnull, "w") as null, redirect_stdout(null):
            xr.replay(
                folder,
                minutes,
                profile=trial,
                limit=100,
                symbols=symbols,
                report=report,
            )
        a = audit(report["configured"])
        stats = a["groups"].get("all", {})
        results.append(dict(cap=cap, lossHours=a["negativeHours"], **stats))
    return step, results


def choose(results):
    def score(r):
        return r.get("net", 0) - r.get("drawdown", 0) - 0.001 * r["lossHours"]

    best = results[0]
    for r in results[1:]:
        if (
            r.get("n", 0) >= 15
            and r.get("stressedPf")
            and r["stressedPf"] > 1
            and r["lossHours"] <= results[0]["lossHours"]
            and score(r) > score(best)
        ):
            best = r
    return best["cap"]


def weak_candidates(args):
    folder, family, window = args
    trials = [
        dict(
            config=["pressure", f"{family}:{window}", 5, mode, step, 0, side, trail],
            stopBps=stop,
            hold=60,
            trail_from=1,
            weight=1,
            stageFit=dict(endN=10, additionalEndN=[30, 45], minPf=1.1),
        )
        for mode in (1, -1)
        for side in (-1, 1)
        for step, trail, stop in [
            (1, "scalp", 60),
            (2, "only", 80),
            (3, "only", 80),
            (4, "runner", 80),
            (6, "extend", 80),
            (8, "off", 80),
        ]
    ]
    report = {}
    with open(os.devnull, "w") as null, redirect_stdout(null):
        xr.replay(folder, 4320, profile=trials, limit=100, report=report)
    selected = []
    for row in trials:
        (book,) = screen_book.selected(0.001, {}, [row])
        label = label_for(book)
        trades = [r for r in report["configured"] if r["set"] == label]
        stats = audit(trades)["groups"].get("all", {})
        weak = [
            r["net"] * r["weight"] for r in trades if r["hour"] == "weak" and r["exit"]
        ]
        if (
            stats.get("n", 0) >= 10
            and (stats["stressedPf"] or 0) > 1
            and len(weak) >= 3
            and sum(weak) > 0
        ):
            selected.append(dict(row, hours=["weak"], weight=0.5))
    return selected


def historical_profile(rows, reports, before, minimum, factor):
    """Use only previously closed trades, excluding repeats in overlapping reports."""
    from collections import defaultdict

    observed = defaultdict(list)
    seen = set()
    for orders in reports:
        audit(orders)
        for r in orders:
            if r["exit"] is None or r["exit"] > before:
                continue
            key = (r["set"], r["symbol"], r["t"])
            if key in seen:
                raise ValueError("overlapping history")
            seen.add(key)
            observed[r["set"]].append(r["net"] * r["weight"])
    kept = []
    for row in rows:
        (book,) = screen_book.selected(0.001, {}, [row])
        nets = observed[label_for(book)]
        if len(nets) >= minimum and sum(nets) <= 0:
            if factor == 0:
                continue
            row = dict(row, weight=row["weight"] * factor)
        kept.append(row)
    return kept


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--minutes", type=int, default=4320)
    parser.add_argument("--full-history-symbols", action="store_true")
    parser.add_argument(
        "--pressure", action="store_true", help="Also screen 144 weak-hour candidates"
    )
    parser.add_argument(
        "--reports",
        nargs="+",
        type=Path,
        help="Fit historical weights from earlier configured reports instead",
    )
    parser.add_argument(
        "--before", type=int, help="Last allowed settlement timestamp in milliseconds"
    )
    parser.add_argument("--minimum", type=int, default=10)
    parser.add_argument("--factor", type=float, default=0.5)
    opts = parser.parse_args()
    rows = json.loads(opts.profile.read_text()) if opts.profile else profile()
    symbols = None
    if opts.full_history_symbols:
        import numpy as np

        names = json.loads((xr.PULSE / "overlay-bingx-x01.json").read_text())[
            "laneBook"
        ]["symbols"]
        symbols = [
            s
            for s in names
            if (opts.history / (s + ".npy")).exists()
            and np.load(opts.history / (s + ".npy"), mmap_mode="r").shape[1]
            >= opts.minutes + 4320
        ][:100]
        if len(symbols) != 100:
            parser.error("requires 100 complete markets")
    if opts.reports:
        if (
            opts.before is None
            or opts.pressure
            or opts.minimum < 1
            or not 0 <= opts.factor <= 1
        ):
            parser.error(
                "Reports require --before, positive minimum, factor in [0,1] and no --pressure"
            )
        reports = [json.loads(path.read_text())["configured"] for path in opts.reports]
        result = historical_profile(
            rows, reports, opts.before, opts.minimum, opts.factor
        )
        opts.out.write_text(json.dumps(result, indent=2) + "\n")
        return
    groups = {
        s: [r for r in rows if r["config"][4] == s]
        for s in sorted({r["config"][4] for r in rows})
    }
    with ProcessPoolExecutor(4) as pool:
        scores = dict(
            pool.map(
                run,
                [
                    (opts.history, s, g, (opts.minutes, symbols))
                    for s, g in groups.items()
                ],
            )
        )
    caps = {s: choose(v) for s, v in scores.items()}
    new = [capped([r], caps[r["config"][4]])[0] for r in rows]
    opts.out.write_text(json.dumps(new, indent=2) + "\n")
    opts.out.with_suffix(".scores.json").write_text(
        json.dumps(dict(caps=caps, steps=scores), indent=2) + "\n"
    )
    print(caps)
    if opts.pressure:
        with ProcessPoolExecutor(3) as pool:
            candidates = pool.map(
                weak_candidates,
                [(opts.history, k, n) for k in sorted(NAMES) for n in (14, 8)],
            )
            extended = new + [r for trials in candidates for r in trials]
        opts.out.with_suffix(".pressure.json").write_text(
            json.dumps(extended, indent=2) + "\n"
        )


if __name__ == "__main__":
    main()
