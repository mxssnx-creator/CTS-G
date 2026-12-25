#!/usr/bin/env python3
"""Portfolio trade simulation that drives core_engine exactly like the engine.

Every `--step-min` minutes: core_engine.evaluate() on the candles known so far;
until the next step only the validated Sets take new signals. Every Set holds
its own lot per symbol (independent of every other Set), entry at the next 1m open, exits by the Set's own rule, Block Overall
volume from closes known at entry time.

  portfolio.py DATA_DIR --symbols 80 --days 14 [--set coreMinGreen=0.6 ...]
"""
from __future__ import annotations

import heapq

import argparse
import json
import pickle
import sys
import time
from multiprocessing import Pool

import numpy as np

import data
import strategy_core as sc
import core_engine as ce

_BARS: dict = {}
_CFG = None


def _eval(t):
    res = ce.evaluate(_BARS, _CFG, t)
    return t, res


def parse_overrides(items):
    ov = {}
    for it in items or []:
        k, v = it.split("=", 1)
        ov[k] = json.loads(v)
    return ov


def evaluations(cfg, times, jobs, cache=None):
    """Evaluations are the slow part; block/portfolio variants reuse them."""
    global _CFG
    if cache:
        try:
            with open(cache, "rb") as f:
                return pickle.load(f)
        except FileNotFoundError:
            pass
    _CFG = cfg
    with Pool(jobs) as pool:
        out = dict(pool.map(_eval, times, chunksize=1))
    if cache:
        with open(cache, "wb") as f:
            pickle.dump(out, f)
    return out


def run(cfg, evals, step_ms, max_open=0, cooldown_min=2, top_valid=0, per_symbol=False):
    """Turn evaluations into trades. Returns list of dict rows."""
    cands = []  # (entry_ms, -score, sym, dir, set, exit_ms, net)
    for t, res in evals.items():
        valid = res.valid[:top_valid] if top_valid else res.valid
        if not valid:
            continue
        lanes = tuple(sorted({s.lane for s in valid}))
        for sym, b in _BARS.items():
            a = int(np.searchsorted(b.t, t - 60_000, side="left"))
            z = int(np.searchsorted(b.t, t + step_ms - 60_000, side="left"))
            if z <= a or a < 240:
                continue
            lo = max(0, a - cfg.history_min)
            hi = min(len(b), z + 2900)
            v = sc.Bars(b.t[lo:hi], b.o[lo:hi], b.h[lo:hi], b.l[lo:hi], b.c[lo:hi], b.v[lo:hi])
            ls = sc.LaneSet(v, lanes)
            for s in valid:
                idx, d = ls.signals(sc.Stream(s.ind, s.lane, s.mode))
                keep = np.nonzero((idx >= a - lo) & (idx < z - lo) & ((s.side == 0) | (d == s.side)))[0]
                spec = sc.ExitSpec.parse(s.spec)
                for k in keep:
                    tr = sc.simulate(v, idx[k:k + 1], d[k:k + 1], [spec], cost=cfg.cost)
                    if not len(tr):
                        continue
                    r = tr[0]
                    cands.append((int(v.t[r["entry_i"]]), -s.score, sym, int(r["dir"]), s,
                                  int(v.t[r["exit_i"]]) + 60_000, float(r["ret"]) - cfg.cost, t))
    cands.sort(key=lambda c: (c[0], c[1], c[2]))
    open_until: dict = {}  # positions actually taken
    shadow_until: dict = {}  # every signal, taken or not: what Axis learns from
    pending: list = []  # (exit_ms, i, set, sym, dir, net, taken) not yet known
    since: dict = {}  # set id -> [(exit_ms, net)] of shadow results
    books: dict = {}
    closed: list = []  # taken closes, as the live Block relations see them
    exits: dict = {}  # set id -> exit times of open taken positions
    trades = []
    for i, (entry_ms, _, sym, d, s, exit_ms, net, t_eval) in enumerate(cands):
        while pending and pending[0][0] <= entry_ms:
            x_ms, _, sid, ind, mode, x_sym, x_dir, x_net, taken = heapq.heappop(pending)
            since.setdefault(sid, []).append((x_ms, x_net))
            if taken:
                closed.append((x_ms, sid, ind, mode, x_sym, x_dir, x_net))
                for book in books.values():
                    book._add(x_ms, sid, ind, mode, x_sym, x_dir, x_net)
        key = sym if per_symbol else (sym, s.id)
        wait = lambda won: (cooldown_min + (s.pause_won if won else s.pause_lost)) * 60_000
        fresh = shadow_until.get(key, 0) <= entry_ms
        tape = s.tape
        last = tape[-1][0] if tape else 0
        running = exits[s.id] = [x for x in exits.get(s.id, ()) if x > entry_ms]
        take = open_until.get(key, 0) <= entry_ms
        if take and max_open and sum(1 for u in open_until.values() if u > entry_ms) >= max_open:
            take = False
        nets = [x[3] for x in tape] + [n for t, n in since.get(s.id, ()) if t > last]
        if take and ce.axis_block(cfg, nets, len(running)):
            take = False
        lanes_open = ce.exec_open(cfg, nets) if take else 0
        take = take and lanes_open > 0
        book = books.get(t_eval)
        if book is None:
            book = books[t_eval] = ce.BlockOverall(cfg, evals[t_eval].valid)
            for row in closed:
                if row[0] > t_eval:
                    book._add(*row)
        mult, level = book.multiplier(s, sym, d)
        mult *= max(1, min(lanes_open, cfg.exec_volume_max))
        if take and cfg.block_min_gate and level < cfg.block_min_gate:
            take = False
        if fresh or take:
            shadow_until[key] = exit_ms + wait(net > 0)
            heapq.heappush(pending, (exit_ms, i, s.id, s.ind, s.mode, sym, d, net, take))
        if not take:
            continue
        open_until[key] = exit_ms + wait(net > 0)
        running.append(exit_ms)
        trades.append({"entry": entry_ms, "exit": exit_ms, "sym": sym, "dir": d, "set": s.id,
                       "lane": s.lane, "step": s.step, "range": s.range, "net": net, "side": s.side, "hold": s.hold_min,
                       "pause": ("both" if s.pause_lost and s.pause_won else "after lost" if s.pause_lost else "after won" if s.pause_won else "none"),
                       "ind": s.ind, "mode": s.mode, "pf_long": s.pf_long, "green": s.green,
                       "lastn": min(s.windows.values(), default=0.0), "score": s.score, "mult": mult, "level": level})
    return trades


def stats(trades, t_from, t_to, label=""):
    rows = [x for x in trades if t_from <= x["entry"] < t_to]
    hours = max(1, (t_to - t_from) // 3_600_000)
    if not rows:
        return f"{label:<10} no trades"
    out = [f"{label:<10} n={len(rows):>6} tr/h={len(rows) / hours:6.1f}"]
    for name, mult in (("unit", False), ("block", True)):
        w = np.array([x["net"] * (x["mult"] if mult else 1.0) for x in rows])
        by_hour: dict = {}
        for x, v in zip(rows, w):
            h = x["exit"] // 3_600_000
            by_hour[h] = by_hour.get(h, 0.0) + v
        green = sum(1 for v in by_hour.values() if v > 0) / len(by_hour) * 100
        eq = np.cumsum([by_hour[h] for h in sorted(by_hour)])
        dd = float(np.max(np.maximum.accumulate(eq) - eq)) if len(eq) else 0.0
        gp, gl = w[w > 0].sum(), -w[w < 0].sum()
        out.append(f"{name}: PF={gp / max(gl, 1e-12):4.2f} net={w.sum() * 100:+8.2f}% /tr={w.mean() * 100:+.3f}% "
                   f"wr={(w > 0).mean() * 100:4.1f}% greenH={green:3.0f}% maxDD={dd * 100:6.2f}%")
    return "  ".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("--symbols", type=int, default=80)
    ap.add_argument("--days", type=float, default=14)
    ap.add_argument("--step-min", type=int, default=60)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--set", action="append", help="overlay key=json")
    ap.add_argument("--cache", help="pickle file for the evaluations")
    ap.add_argument("--out", help="write trades as JSON")
    ap.add_argument("--per-symbol", action="store_true", help="one position per symbol instead of per Set")
    a = ap.parse_args()
    _BARS.update(data.load(a.data, a.symbols))
    cfg = ce.CoreConfig.from_overlay(parse_overrides(a.set))
    end = max(int(b.t[-1]) for b in _BARS.values()) + 60_000
    step = a.step_min * 60_000
    start = (end - int(a.days * 86_400_000)) // step * step
    times = list(range(start, end, step))
    t0 = time.time()
    evals = evaluations(cfg, times, a.jobs, a.cache)
    print(f"{len(_BARS)} symbols, {len(times)} evaluations in {time.time() - t0:.0f}s, "
          f"avg valid {np.mean([len(r.valid) for r in evals.values()]):.1f}")
    trades = run(cfg, evals, step, per_symbol=a.per_symbol)
    mid = start + (end - start) // 2
    print(stats(trades, start, mid, "first half"))
    print(stats(trades, mid, end, "second"))
    print(stats(trades, start, end, "ALL"))
    for name, *_ in cfg.ranges:
        print(stats([x for x in trades if x["range"] == name], start, end, f" {name}"))
        row = {k: (np.mean([r.stages[name][k]["sets"] for r in evals.values()]),
                   np.mean([r.stages[name][k]["pf"] for r in evals.values() if r.stages[name][k]["sets"]] or [0]))
               for k in ("base", "main", "real", "exec")}
        print("   stages at selection: " + "  ".join(f"{k} {n:.0f} sets PF {p:.2f}" for k, (n, p) in row.items()))
    for lane in cfg.lanes:
        print(stats([x for x in trades if x["lane"] == lane], start, end, f" lane {lane}m"))
    if a.out:
        with open(a.out, "w") as f:
            json.dump(trades, f)


if __name__ == "__main__":
    sys.exit(main())
