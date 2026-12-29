"""Replay the screened profile from an aligned directory of closed 1m numpy candles."""

import argparse
from collections import Counter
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


def replay(folder, minutes, profile=None, entry_pf=None, guard_pf=None):
    cfg = json.loads((PULSE / "overlay-bingx-x01.json").read_text())
    runner = core_lane.LaneRunner(None, print)
    runner.cfg = core_engine.CoreConfig.from_overlay(cfg)
    runner.load(cfg, runner.cfg.cost)
    if entry_pf is not None:
        runner.entry_pf = max(1.0, entry_pf)
    if guard_pf is not None:
        runner.guard_pf = max(1.0, guard_pf)
    if profile:
        import screen_book

        runner.books = [
            {
                **screen_book.books(runner.cost, [row["config"]])[0],
                **runner.flags,
                "per_coin": True,
                "weight": row["weight"],
            }
            for row in profile
        ]
    bars = {
        s: strategy_core.Bars(*np.load(folder / (s + ".npy"), allow_pickle=False))
        for s in runner.symbols
    }
    end = min(b.t[-1] for b in bars.values()) + 60000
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
        for row in lane_book.entries(bars, runner.cost, book, tape, cache, since=start):
            if row["t"] < end:
                score = core_lane.closed_pf(tape, row["t"])
                if score >= runner.entry_pf:
                    due.append((row["t"], -score, i, row["symbol"], row))
    active, settled, returns = [], [], []
    counts = Counter()
    for t, _, i, s, row in sorted(due):
        for x, c, w, n in sorted(active, key=lambda a: a[0]):
            if x <= t:
                settled.append((x, c.set.id, c.symbol, c.dir, n))
                returns.append((n, w))
        active = [a for a in active if a[0] > t]
        c = core_lane.candidate(row, runner.cost)
        if c.set.id in runner.paused(settled, t):
            continue
        if core_engine.axis_block(
            runner.cfg, row["nets"], sum(a[1].set.id == c.set.id for a in active)
        ):
            continue
        if len(active) >= runner.cfg.max_lots or any(
            a[1].symbol == s and a[1].dir == c.dir for a in active
        ):
            continue
        book = runner.books[i]
        key = (s, c.set.id)
        runner.nets = runner.related = {key: row["nets"]}
        runner.mult = {}
        runner._block(
            [c], [[]] * i + [[row]], [None] * i + [runner._judge(book, tapes[i], t)], t
        )
        mult, _ = runner.mult.get(key, (1, 0))
        w = min(runner.cfg.block_max_mult, mult * book["weight"])
        counts[c.set.step] += 1
        active.append((row["exit"] or end + 1, c, w, row["net"]))
    returns.extend((n, w) for x, c, w, n in active if x <= end)
    print(
        f"{minutes} minutes, {len(due)} eligible, entries by TP {dict(counts)}, {len(returns)} closed"
    )
    for extra in (0, 0.0005):
        values = [(n - extra) * w for n, w in returns]
        loss = -sum(v for v in values if v < 0)
        print(
            "extra",
            extra,
            "weighted PF",
            round(sum(v for v in values if v > 0) / loss, 3) if loss else "undefined",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--minutes", type=int, default=1140)
    parser.add_argument("--entry-pf", type=float)
    parser.add_argument("--guard-pf", type=float)
    args = parser.parse_args()
    replay(args.folder, args.minutes, entry_pf=args.entry_pf, guard_pf=args.guard_pf)
