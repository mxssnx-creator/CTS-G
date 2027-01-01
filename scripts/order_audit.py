#!/usr/bin/env python3
"""Walks every paper order of the ordinary 1-minute Sets again, from the raw candles and the written rules, without the engine's exit code; and compares the entries of every
pack with random entries under the same exits.

  python3 scripts/order_audit.py --data DIR --cache TAPE.pkl --patch PATCH.json [--overlay FILE] [--days 21]

DIR and TAPE are those of scripts/trade_sim.py (--data, --cache), PATCH its --patch. Ends with an error when one order differs. Needs a C compiler.

The rules, one candle after the other from the one behind the entry (the close of the signal's candle): the stop first, at the candle's open when that is already beyond it; then the
target; then the time limit at the close. A trailing stop follows the best price from `arm` on; the stop a candle has raised is in place at its close: with trailOnClose an order
whose candle closed beyond it leaves at that close, without it at the stop itself, a price the candle had already left."""
from __future__ import annotations

import argparse
import ctypes
import gzip
import json
import os
import pickle
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "server", "pulse")]

WALK = r"""
static int walk(const double*O,const double*H,const double*L,const double*C,int n,int e,int side,double sl,double tp,double arm,double give,int fixed,int hold,int at_close,double*g){
  double p=C[e],stop=p*(1-side*sl),goal=p*(1+side*tp),best=p;
  for(int i=e+1;i<n;i++){
    double bad=side>0?L[i]:H[i],good=side>0?H[i]:L[i];
    if(side*(bad-stop)<=0){ double x=side*(O[i]-stop)<0?O[i]:stop; *g=(x-p)/p*side; return i; }
    if(tp>0&&side*(good-goal)>=0){ *g=(goal-p)/p*side; return i; }
    if(side*(good-best)>0)best=good;
    if(arm>0&&side*(best-p)/p>=arm){ double t=fixed?best-side*p*give:best*(1-side*give); if(side*(t-stop)>0)stop=t;
      if(side*(C[i]-stop)<=0){ *g=((at_close?C[i]:stop)-p)/p*side; return i; } }
    if(i-e>=hold){ *g=(C[i]-p)/p*side; return i; }
  }
  *g=0; return n;
}
void again(const double*O,const double*H,const double*L,const double*C,int n,const int*E,long m,int side,double sl,double tp,double arm,double give,int fixed,int hold,int at_close,int*X,double*P){
  for(long k=0;k<m;k++)X[k]=walk(O,H,L,C,n,E[k],side,sl,tp,arm,give,fixed,hold,at_close,&P[k]); }
long lane(const double*O,const double*H,const double*L,const double*C,int n,const signed char*D,int side,double sl,double tp,double arm,double give,int hold,int rest,int*E,double*P){
  long m=0; for(int i=0;i<n;){ if(D[i]!=side){i++;continue;} double g; int x=walk(O,H,L,C,n,i,side,sl,tp,arm,give,0,hold,1,&g); if(x>=n)break; E[m]=i; P[m++]=g; i=x+1+rest; } return m; }
"""


def kernel():
    with tempfile.TemporaryDirectory(prefix="order-audit-") as folder:
        source, built = os.path.join(folder, "walk.c"), os.path.join(folder, "walk.so")
        with open(source, "w", encoding="ascii") as out:
            out.write(WALK)
        subprocess.run(["cc", "-O2", "-shared", "-fPIC", source, "-o", built], check=True)
        lib = ctypes.CDLL(built)
    lib.lane.restype = ctypes.c_long
    return lib


_p = lambda a: a.ctypes.data_as(ctypes.c_void_p)  # noqa: E731
_d = ctypes.c_double


def again(lib, px, entries, side, sl, tp, arm, give, fixed, hold, at_close):
    """(exit candles, gross moves) of orders opened at the close of `entries`."""
    e = np.ascontiguousarray(entries, np.int32)
    x, g = np.empty(len(e), np.int32), np.empty(len(e))
    lib.again(*map(_p, px), len(px[3]), _p(e), ctypes.c_long(len(e)), int(side), _d(sl), _d(tp), _d(arm), _d(give), int(fixed), int(hold), int(at_close), _p(x), _p(g))
    return x, g


def lane(lib, px, dirs, side, sl, tp, arm, give, hold, rest=2):
    """(entry candles, gross moves) of one lane, one position at a time."""
    d = np.ascontiguousarray(dirs, np.int8)
    e, g = np.empty(len(d), np.int32), np.empty(len(d))
    m = lib.lane(*map(_p, px), len(d), _p(d), int(side), _d(sl), _d(tp), _d(arm), _d(give), int(hold), int(rest), _p(e), _p(g))
    return e[:m].copy(), g[:m].copy()


def rules(st, lane_, cfg):
    """(stop, target or 0, arm, give, fixed gap, hold) of a Set as its settings say: step x 0.1 % and ratio x step, the PositionCost on top once."""
    cost = cfg["cost_pct"] / 100.0
    floor = cost + cfg["min_sl_distance_pct"] / 100.0
    trail = st.kind == "trail"
    honor = bool(cfg["honor_tp"] if lane_.honor is None else lane_.honor)
    if trail:
        stop, target = max(floor, lane_.sl_base), lane_.tp_frac
    else:
        stop, target = max(floor, cost + st.step * 0.001 * st.sl_ratio), cost + st.step * 0.001
    return stop, target if honor else 0.0, lane_.arm if trail else 0.0, lane_.give if trail else 0.0, bool(lane_.fixed_gap), int(lane_.hold or cfg["time_bars"])


def differing(lib, px, tape, rule, side, at_close, tol=1e-12):
    """(orders of a tape (entry candles, exit candles, gross moves) that come out otherwise or start before the order in front of them had closed, ties). A tie: the candle
    touched the level exactly, so the last binary digit of the level decides; it comes out the same once a level moves by a part in 10^12."""
    e, x, g = (np.asarray(v) for v in tape)
    if not len(e):
        return 0, 0
    stop, target, arm, give, fixed, hold = rule
    xx, gg = again(lib, px, e, side, stop, target, arm, give, fixed, hold, at_close)
    early = np.r_[False, e[1:] <= x[:-1]]
    other = (xx != x) | (np.abs(gg - g) > tol)
    at, same = np.flatnonzero(other & ~early), np.zeros(int((other & ~early).sum()), bool)
    for a in (-1e-12, 0.0, 1e-12):
        for b in (-1e-12, 0.0, 1e-12):
            xx, gg = again(lib, px, e[at], side, stop * (1 + a), target * (1 + b), arm, give, fixed, hold, at_close)
            same |= (xx == x[at]) & (np.abs(gg - g[at]) <= 1e-11)
    return int((other | early).sum() - same.sum()), int(same.sum())


def pf(nets):
    loss = -nets[nets < 0].sum()
    return float(nets[nets > 0].sum() / loss) if loss > 0 else float("nan")


SKILL = [(0.004, 0.004, 0, 1, 1440), (0.01, 0.01, 0, 1, 1440), (0.01, 0, 0.006, 0.006, 1440), (0.015, 0, 0.017, 0.016, 2880)]     # two fixed targets, two trailings; cost on top


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--patch")
    ap.add_argument("--overlay")
    ap.add_argument("--days", type=int, default=21)
    a = ap.parse_args()
    import stage_eval as sg
    overlay = json.load(open(a.overlay or sg.OVERLAY, encoding="utf-8"))
    overlay.update(json.load(open(a.patch, encoding="utf-8")) if a.patch else {})
    with tempfile.TemporaryDirectory(prefix="order-audit-") as folder:      # the only thing this script ever deletes
        sg.OVERLAY = os.path.join(folder, "overlay.json")
        with open(sg.OVERLAY, "w", encoding="utf-8") as made:
            json.dump(overlay, made)
        book = sg.make_book()
    cfg = sg.lane_cfg(book, 60)
    if any(st.side == 0 for st in book.by_idx) or cfg["scratch_bars"] < 10 ** 6 or cfg["trail_armed_free"]:
        raise SystemExit("this walk knows Sets of one direction (directionMode split), no scratch exit (setScratchEnabled) and no trailing without a time limit (trailHoldArmedFree)")
    cost = cfg["cost_pct"] / 100.0
    with open(a.cache, "rb") as raw:
        packed = raw.read(2) == b"\x1f\x8b"
    with (gzip.open if packed else open)(a.cache, "rb") as f:
        tapes = pickle.load(f)                                        # only ever a file trade_sim.py wrote on this machine
    lib, orders, bad, ties, wrong = kernel(), 0, 0, 0, []
    own, chance = {}, {}
    for symbol in sorted(tapes):
        rows = np.array(json.load(open(os.path.join(a.data, symbol + ".json"), encoding="utf-8")), float)
        px = [np.ascontiguousarray(rows[:, k]) for k in range(1, 5)]
        done = set()
        for st in book.by_idx:
            tape = tapes[symbol][3][st.idx]
            if id(tape[0]) in done:                                   # a Set that trades another's orders keeps them once
                continue
            done.add(id(tape[0]))
            n, tie = differing(lib, px, tape, rules(st, sg.replay_lane(st, symbol, 60), cfg), st.side, cfg["trail_on_close"])
            orders, bad, ties = orders + len(tape[0]), bad + n, ties + tie
            if n and len(wrong) < 10:
                wrong.append((symbol, st.id, n))
        rng = np.random.default_rng(sum(map(ord, symbol)))
        start = len(rows) - a.days * 1440
        for pack in book.packs:
            conf = np.array(tapes[symbol][2][pack])
            dirs = np.where(conf >= cfg["entry_conf"], np.array(tapes[symbol][1][pack]), 0).astype(np.int8)
            for side in (1, -1):
                for k, (sl, tp, arm, give, hold) in enumerate(SKILL):
                    for into, d in ((own, dirs), (chance, rng.permutation(dirs))):
                        e, g = lane(lib, px, d, side, sl, tp and tp + cost, arm, give, hold)
                        into.setdefault((pack, side, k), []).append(g[e >= start] - cost)
    print(f"{orders:,} orders walked again, {bad} differ, {ties} ties on a level", *wrong)
    print("\npack, side: PF of its entries / of as many random ones (fixed 0.4 %, fixed 1 %, trailing from 0.6 %, trailing from 1.7 %)")
    for pack in book.packs:
        for side in (1, -1):
            cells = [(pf(np.concatenate(own[pack, side, k])), pf(np.concatenate(chance[pack, side, k]))) for k in range(len(SKILL))]
            print(f"  {pack:14s}{'long ' if side > 0 else 'short'}", "  ".join(f"{x:.2f} / {y:.2f}" for x, y in cells), f"  {sum(map(len, own[pack, side, 0])):,} orders")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
