"""Offline rolling x01 decisions with the live worker's exact candle boundary.

Use in a separate process for short audit windows. This runs the actual lane
and portfolio selection code on closed bars. Only the offline fill callback
can see subsequent candles. It has no client, credentials or market access.
"""

import argparse
from collections import Counter
import json
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from x01_replay import PULSE, core_engine, core_lane, strategy_core as sc
from x01_fill_replay import index_exits, label_for
from x01_audit import audit
import core_live


def outcomes(bars, j, side, spec, cost):
    """Simulated exit from the minute following the decision candle."""
    trade = sc.simulate(bars, np.array([j - 1]), np.array([side]), [spec], cost=cost)
    if not len(trade):
        return None, None
    return int(bars.t[trade[0]["exit_i"]]) + 60000, float(trade[0]["ret"]) - cost


def decide(runner, bars, j, orders):
    """Evaluate one opening boundary against the existing simulated book."""
    first = j - int(1440 * runner.days)
    if first < 0:
        raise ValueError("full worker warm-up required")
    t = int(next(iter(bars.values())).t[j])
    runner.bars = {
        s: sc.Bars(*(getattr(b, k)[first:j] for k in b.__slots__))
        for s, b in bars.items()
    }
    active, closed, rest = {}, [], {}
    for i, o in enumerate(orders):
        if o["t"] >= t:
            raise ValueError("non-monotone decisions")
        side = 1 if o["set"].endswith("|L") else -1
        if o["exit"] is None or t < o["exit"]:
            active[i] = SimpleNamespace(
                symbol=o["symbol"],
                side="LONG" if side > 0 else "SHORT",
                set_id=o["set"],
            )
        elif o["exit"] > t - (1440 + 2) * 60000:
            # A full-day pause also has the simulator's two-minute cooldown.
            if o["exit"] > t - 86400000:
                closed.append((o["exit"], o["set"], o["symbol"], side, o["net"]))
            book = runner.books[runner.by_id[o["set"]]]
            pause = book["pauseWon"] if o["net"] > 0 else book["pauseLost"]
            rest[o["symbol"], o["set"]] = o["exit"] + (2 + pause) * 60000
    closed.sort(key=lambda c: c[0])
    accepted = []
    engine = SimpleNamespace(
        lane=runner,
        cfg=runner.cfg,
        lots=active,
        live_closes=closed,
        cool={},
        rest=rest,
        foreign=set(),
        pending={},
        lane_precheck=None,
        room=lambda: runner.cfg.max_lots - len(active),
        log=lambda *_: None,
        bars={},
        manage=lambda: None,
        open_lot=accepted.append,
        _each=lambda _, fn, rows: [fn(row) for row in rows],
    )
    clock = SimpleNamespace(time=lambda: t / 1000 + 3, monotonic=time.monotonic)
    with (
        patch.object(core_lane, "time", clock),
        patch.object(core_live, "_now_ms", lambda: t + 3000),
    ):
        runner._work()
        if (
            not runner._ready
            or runner.stats["coins"] != len(bars)
            or runner.stats["error"]
        ):
            raise ValueError(f"incomplete snapshot {t} {runner.stats['error']}")
        core_live.CoreLive.enter_lane(engine, True)
    result = []
    for c in accepted:
        if c.bar_ms != t:
            raise ValueError("late candidate")
        key = (c.symbol, c.set.id, t)
        book = runner.books[runner.by_id[c.set.id]]
        result.append(
            dict(
                t=t,
                symbol=c.symbol,
                set=c.set.id,
                step=c.set.step,
                group=book["coordination"] + "/" + book["subtype"],
                weight=runner.mult[c.symbol, c.set.id][0],
                paths=runner.paths[key],
            )
        )
    return result


def rolling(
    folder, minutes, symbols=200, workers=None, real_n=None, confirm_end=0, rising=False
):
    if minutes < 1:
        raise ValueError("positive duration required")
    cfg = json.loads((PULSE / "overlay-bingx-x01.json").read_text())
    if real_n is not None:
        cfg["laneBook"]["signedLanes"].update(
            coreSource="real",
            coreN=real_n,
            confirmEndN=confirm_end,
            nondecreasingPF=rising,
        )
    elif confirm_end or rising:
        raise ValueError("confirmation needs Real Core PF")
    runner = core_lane.LaneRunner(None, print)
    runner.cfg = core_engine.CoreConfig.from_overlay(cfg)
    runner.load(cfg, runner.cfg.cost)
    if not 1 <= symbols <= len(runner.symbols):
        raise ValueError("invalid number of markets")
    runner.symbols = runner.symbols[:symbols]
    if workers is not None:
        runner.workers = max(1, min(workers, runner.workers))
    runner._fetch = lambda _: None
    exits = index_exits()
    runner.by_id = {}
    for i, b in enumerate(runner.books):
        label = label_for(b)
        if label not in exits or label in runner.by_id:
            raise ValueError("missing or duplicate exit")
        runner.by_id[label] = i
    warm = int(1440 * runner.days)
    size = warm + minutes
    bars = {
        s: sc.Bars(*np.load(folder / (s + ".npy"), allow_pickle=False)[:, -size:])
        for s in runner.symbols
    }
    ts = next(iter(bars.values())).t
    if (
        len(ts) != size
        or not np.all(np.diff(ts) == 60000)
        or any(not np.array_equal(b.t, ts) for b in bars.values())
    ):
        raise ValueError("expected aligned warm-up and replay candles")
    frames = {b["lane"] for b in runner.books}
    orders = []
    stats = Counter()
    try:
        for j in range(warm, size):
            if all(ts[j] % (frame * 60000) for frame in frames):
                continue
            accepted = decide(runner, bars, j, orders)
            stats["cycles"] += 1
            for key in ("rawSignals", "validSignals", "due", "endPaths"):
                stats[key] += runner.stats[key]
            for order in accepted:
                order["exit"], order["net"] = outcomes(
                    bars[order["symbol"]],
                    j,
                    1 if order["set"].endswith("|L") else -1,
                    exits[order["set"]],
                    runner.cost,
                )
                orders.append(order)
    finally:
        runner.close()
    print("rolling totals", dict(stats))
    return {"configured": orders}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--minutes", type=int, default=60)
    p.add_argument("--symbols", type=int, default=200)
    p.add_argument("--workers", type=int)
    p.add_argument("--real-core", type=int)
    p.add_argument("--nondecreasing-pf", action="store_true")
    p.add_argument("--confirm-end", type=int, choices=(5, 10, 12, 20, 25), default=0)
    p.add_argument("--report", type=Path)
    args = p.parse_args()
    report = rolling(
        args.folder,
        args.minutes,
        args.symbols,
        args.workers,
        args.real_core,
        args.confirm_end,
        args.nondecreasing_pf,
    )
    print(json.dumps(audit(report["configured"])))
    if args.report:
        args.report.write_text(json.dumps(report))
