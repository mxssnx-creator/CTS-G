"""Measure legacy Stable-03 and Stable-03-top# signals with identical two-slot capacity.

Run only against a checked-out legacy revision (first argument: its server/pulse).
Uses native breadth, group guards and book order. No real API clients.
"""

import argparse
from collections import Counter, defaultdict
from itertools import zip_longest
import json
from pathlib import Path
import sys
import numpy as np


def legacy_windows(sb):
    """Reuse complete single-frame aggregates in the old adapter.

    Preserve even the historical timestamp-first column order. Compare
    boundary slices against that revision's unmodified aggregation.
    """
    import indication_lib as lib
    import re

    original = sb.states

    def states(sym, b, source, name, lane):
        match = re.fullmatch(r"(\w+)_n(\d+)_t(\d+)", name)
        if source != "lib" or not match or int(match[3]) != lane:
            return original(sym, b, source, name, lane)
        width = lib.rows_for(lane)
        if width % lane:
            return original(sym, b, source, name, lane)
        *_, at = sb._bars(b, lane)
        cols = zip(
            b.t.tolist(), b.o.tolist(), b.h.tolist(), b.l.tolist(), b.c.tolist(), b.v.tolist()
        )
        raw = list(map(list, cols))
        agg = []
        out = np.zeros(len(at), np.int8)
        fn = lib.FAMILIES[match[1]][1]
        for j, i in enumerate(at.tolist()):
            chunk = raw[i - lane + 1 : i + 1]
            agg.append(
                [
                    chunk[0][0],
                    max(a[1] for a in chunk),
                    min(a[2] for a in chunk),
                    chunk[-1][3],
                    sum(a[4] for a in chunk),
                ]
            )
            if i + 1 < width // 2:
                continue
            bars = lib._AggregatedBars(agg[-(width // lane) :])
            if j in (width // lane, len(at) - 1) and not np.array_equal(
                bars, lib._agg(raw[max(0, i - width + 1) : i + 1], lane)
            ):
                raise ValueError("legacy aggregation mismatch")
            signal = fn(bars, int(match[2]))
            if signal:
                out[j] = 1 if signal[0] > 0 else -1
        return out, at

    sb.states = states


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pulse", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--minutes", type=int, required=True)
    parser.add_argument("--symbols", type=int, required=True)
    parser.add_argument(
        "--native", action="store_true", help="Repeat aggregation on every library call"
    )
    a = parser.parse_args()
    sys.path.insert(0, str(a.pulse.resolve()))
    import core_lane as cl
    import lane_book as lb
    import screen_book as sb
    import strategy_core as sc

    if not a.native:
        legacy_windows(sb)
    cfg = json.loads((a.pulse / "overlay-bingx-x01.json").read_text())
    runner = cl.LaneRunner(None, print)
    runner.load(cfg, 0.001)
    syms = json.loads(
        (Path(__file__).resolve().parents[1] / "server/pulse/overlay-bingx-x01.json").read_text()
    )["laneBook"]["symbols"][: a.symbols]
    size = a.minutes + 4320
    bars = {s: sc.Bars(*np.load(a.folder / (s + ".npy"))).tail(size) for s in syms}
    sample = bars[syms[0]]
    assert all(
        len(b) == size and np.array_equal(b.t, sample.t) and np.all(np.diff(b.t) == 60000)
        for b in bars.values()
    )
    start = int(sample.t[4320])
    end = int(sample.t[-1]) + 60000
    breadth = np.mean([b.c[60:] > b.c[:-60] for b in bars.values()], axis=0)
    cache, orders = {}, defaultdict(lambda: defaultdict(list))
    for i, book in enumerate(runner.books):
        for r in lb.entries(bars, 0.001, book, None, cache, since=start):
            t = r["t"]
            if t >= end:
                continue
            idx = (t - int(sample.t[0])) // 60000 - 61
            if r["set"].startswith("x:") and lb.crowded(
                breadth[idx], r["side"], runner.breadth_max
            ):
                continue
            orders[t][i].append(r)
        if i % 10 == 0:
            print("books", i + 1, len(runner.books), flush=True)
    active, closes, results = [], [], []
    count = 0
    for t in sorted(orders.keys() | {end}):
        for x, r, w in sorted(active, key=lambda a: a[0]):
            if x <= t:
                closes.append((x, cl.PREFIX + r["set"], r["symbol"], r["side"], r["net"]))
                results.append((x, r["net"] * w))
        active = [e for e in active if e[0] > t]
        if len(active) >= 2:
            continue
        paused = runner.paused(closes, t)
        for turn in zip_longest(*orders[t].values()):
            for r in turn:
                if not r or len(active) >= 2:
                    continue
                if cl.group_of(cl.PREFIX + r["set"]) in paused:
                    continue
                if any((e["symbol"], e["side"]) == (r["symbol"], r["side"]) for _, e, _ in active):
                    continue
                mult = sb.TOP_MULT if hasattr(sb, "is_top") and sb.is_top(r["set"]) else 1.0
                active.append((r["exit"] or end + 1, r, mult))
                count += 1
    daily = Counter()
    for x, v in results:
        daily[x] += v
    equity = np.cumsum([0.0] + [daily[k] for k in sorted(daily)])
    print(
        dict(
            books=len(runner.books),
            entries=count,
            closed=len(results),
            pf=sum(max(v, 0.0) for _, v in results)
            / max(1e-12, sum(max(-v, 0.0) for _, v in results)),
            net=equity[-1],
            drawdown=max(np.maximum.accumulate(equity) - equity),
        )
    )
    runner._io.shutdown()


if __name__ == "__main__":
    main()
