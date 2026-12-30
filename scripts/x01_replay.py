"""Replay the screened profile from an aligned directory of closed 1m numpy candles."""

import argparse
from collections import Counter
from bisect import bisect_right
import json
from pathlib import Path
import sys
import numpy as np

PULSE = Path(__file__).resolve().parents[1] / "server/pulse"
sys.path.insert(0, str(PULSE))
import core_engine
import core_lane
import lane_book
import strategy_core


def score_entries(entries, tape, end, i, runner):
    ordered = sorted(tape)
    times = [x[0] for x in ordered]
    for row in entries:
        t = row["t"]
        if t >= end:
            continue
        k = bisect_right(times, t)
        if k < 25 or times[k - 25] <= t - runner.days * 86400000:
            continue
        score = core_lane.closed_pf(ordered[k - 25 : k], t)
        if score >= runner.entry_pf:
            yield t, -score, i, row["symbol"], row


def replay(
    folder,
    minutes,
    profile=None,
    entry_pf=None,
    guard_pf=None,
    compare=False,
    limit=None,
    legacy_block=False,
):
    cfg = json.loads((PULSE / "overlay-bingx-x01.json").read_text())
    runner = core_lane.LaneRunner(None, print)
    runner.cfg = core_engine.CoreConfig.from_overlay(cfg)
    runner.load(cfg, runner.cfg.cost)
    if legacy_block:
        runner.cfg.block_auto = False
    if entry_pf is not None:
        runner.entry_pf = max(1.0, entry_pf)
    if guard_pf is not None:
        runner.guard_pf = max(1.0, guard_pf)
    if profile:
        import screen_book

        runner.books = screen_book.selected(runner.cost, runner.flags, profile)
    bars = {
        s: strategy_core.Bars(*np.load(folder / (s + ".npy"), allow_pickle=False))
        for s in runner.symbols[:limit]
    }
    bars = {s: b.tail(minutes + int(runner.days * 1440)) for s, b in bars.items()}
    end = min(b.t[-1] for b in bars.values()) + 60000
    if any(b.t[-1] + 60000 != end for b in bars.values()):
        raise ValueError("Candles must have the same end time")
    start = end - minutes * 60000
    if any(
        len(b) < minutes + 600 or not np.all(np.diff(b.t) == 60000)
        for b in bars.values()
    ):
        raise ValueError("incomplete history")
    tapes, cache, due = [], {}, []
    for i, book in enumerate(runner.books):
        tape = []
        tapes.append(tape)
        if compare:
            book["axis"] = True  # collect per-symbol history for all comparisons
        entries = lane_book.entries(bars, runner.cost, book, tape, cache, since=start)
        due.extend(score_entries(entries, tape, end, i, runner))
    due.sort(key=lambda item: item[:4])
    modes = [("configured", runner.flags)]
    if compare:
        modes = [
            (name, {key: key == name for key in runner.flags})
            for name in ("ordinary", "axis", "block", "relate")
        ] + modes
    for name, flags in modes:
        print(name)
        runner.books = [{**book, **flags} for book in runner.books]
        execute(runner, due, tapes, minutes, end, flags)


def execute(runner, due, tapes, minutes, end, flags):
    matrix = (core_lane.BlockMatrix(runner.cfg, [t for t,b in zip(tapes,runner.books) if b.get("block")], runner.days)
              if flags["block"] and runner.cfg.block_auto and runner.cfg.block_enabled else None)
    active, settled, returns = [], [], []
    counts = Counter()
    adjusted = Counter()
    closed = Counter()
    groups = {}
    by_group = Counter()
    hourly = Counter()

    history = []
    tags = {}

    def settle(x, c, w, n):
        history.append((x, c.set.id, c.symbol, n, w, tags[c.symbol, c.set.id]))
        returns.append((n, w))
        closed[c.set.id] += 1
        by_group[groups[c.set.id]] += 1
        # A fill at the minute boundary belongs to the minute that just ended.
        hourly[(x - 1) // 3600000] += w * n

    for t, negative_pf, i, s, row in due:
        for x, c, w, n in sorted(active, key=lambda a: a[0]):
            if x <= t:
                settled.append((x, c.set.id, c.symbol, c.dir, n))
                settle(x, c, w, n)
        active = [a for a in active if a[0] > t]
        c = core_lane.candidate(row, runner.cost)
        if len(active) >= runner.cfg.max_lots:
            continue
        settled = [a for a in settled if a[0] > t - 86400000]
        if c.set.id in runner.paused([a for a in settled if a[1] == c.set.id], t):
            continue
        if flags["axis"] and core_engine.axis_block(
            runner.cfg, row["nets"], sum(a[1].set.id == c.set.id for a in active)
        ):
            continue
        if len(active) >= runner.cfg.max_lots or any(
            a[1].symbol == s and a[1].dir == c.dir for a in active
        ):
            continue
        book = runner.books[i]
        # Only the preceding complete UTC hour is available at entry.
        state = core_lane.prior_hour(settled, t)
        if "hours" in book and state not in book["hours"]:
            continue
        if -negative_pf < getattr(runner, "hour_floors", {}).get(
            state, runner.entry_pf
        ):
            continue
        tags[s, c.set.id] = state
        groups[c.set.id] = book["coordination"] + "/" + book["subtype"]
        key = (s, c.set.id)
        runner.related = {key: row.get("nets", [])}
        runner.nets = runner.related if flags["axis"] else {}
        runner.mult = {}
        runner._block(
            [c],
            [[]] * i + [[row]],
            [None] * i
            + [
                runner._judge(
                    book, [x for x in tapes[i] if x[0] > t - runner.days * 86400000], t, matrix
                )
            ],
            t,
        )
        mult, _ = runner.mult.get(key, (1, 0))
        if mult != 1:
            adjusted[c.set.step] += 1
        w = min(runner.cfg.block_max_mult, mult * book["weight"])
        counts[c.set.step] += 1
        active.append((row["exit"] or end + 1, c, w, row["net"]))
    for x, c, w, n in active:
        if x <= end:
            settle(x, c, w, n)
    for state in ("weak", "neutral", "strong"):
        values = [n * w for _, _, _, n, w, tag in history if tag == state]
        loss = -sum(v for v in values if v < 0)
        print(
            "previous hour",
            state,
            len(values),
            round(sum(values), 6),
            "PF",
            round(sum(v for v in values if v > 0) / loss, 3) if loss else "undefined",
        )
    # These are relative, equal-base weights. No account margin assumptions.
    increments = Counter()
    for x, _, _, n, w, _ in history:
        increments[x] += n * w
    curve = np.cumsum([0.0] + [increments[x] for x in sorted(increments)])
    print(
        "weighted drawdown (base notional units)",
        round(float(max(np.maximum.accumulate(curve) - curve)), 6),
    )
    print(
        "positive UTC hours / hours with closes",
        sum(x > 0 for x in hourly.values()),
        len(hourly),
    )
    print("closed by coordination", dict(by_group))
    print("closed by set", dict(closed))
    print(
        f"{minutes} minutes, {len(due)} eligible, entries by TP {dict(counts)}, {len(returns)} closed"
    )
    print("volume adjustments by TP", dict(adjusted))
    for extra in (0, 0.0005):
        values = [(n - extra) * w for n, w in returns]
        loss = -sum(v for v in values if v < 0)
        print(
            "extra",
            extra,
            "weighted PF",
            round(sum(v for v in values if v > 0) / loss, 3) if loss else "undefined",
        )

    if matrix is not None:
        print("Block tests", matrix.stats["evaluations"], "passes", dict(sorted(matrix.passed.items())))
    return history, counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--minutes", type=int, default=1140)
    parser.add_argument("--entry-pf", type=float)
    parser.add_argument("--guard-pf", type=float)
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Compare ordinary, Axis, Block, Relate and configured execution",
    )
    parser.add_argument("--symbols", type=int)
    parser.add_argument("--legacy-block", action="store_true")
    args = parser.parse_args()
    replay(
        args.folder,
        args.minutes,
        entry_pf=args.entry_pf,
        guard_pf=args.guard_pf,
        compare=args.compare,
        limit=args.symbols,
        legacy_block=args.legacy_block,
    )
