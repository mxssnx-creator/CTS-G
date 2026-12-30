"""Screened configs (TP steps up to 6) and the kept Sets of the former lanes.

Screen of 2026-12-27: indications of this engine and of `main` (indication_lib,
signal_sources) on 30 coins and 1-minute candles, 20 days before the test, cost
0.1 %, both halves PF >= 1.2 per config. No stage window: the most orders at a
Stops up to 2.5 %. Engine replay of 3 test days with laneBook.breadthMax 0.5:
PF 1.25, 1.04 at 0.05 % extra cost. A stop of its own per TP step (0.4 to 1.5 %
scanned) read 0.99, so it is not used.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Tuple

import numpy as np

import strategy_core as sc

HOLD = 240            # minutes
STOP_CAP = 0.025      # widest stop, as price fraction (screened and kept configs)
OWN_CONFIRM = (5, 15, 60)
HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name: str) -> list:
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


# [source, name, lane, mode +1 follow / -1 fade, TP step, stop in targets, side, trail]
CONFIGS = _load("screen_configs.json")
# [book, set, stop]: the Sets of the former lanes that stay (executed PF >= 1.2 in both
# halves of the 13 days before the test, at least 10 trades each)
KEPT = _load("kept_configs.json")
# Top: the 11 screened configs that performed first. Their Sets trade with
# TOP_MULT times the normal order, and their own loss guard (group "top").
TOP_MULT = 4.0
TOP = frozenset(tuple(x) for x in _load("top_configs.json"))
_SET = re.compile(r"^x:(lib|src|own):(.*)#[^#@]*@(\d+)m:(follow|fade)\|s(\d+)\|([LS])$")


def top_key(set_name: str) -> Any:
    """(source, name, lane, mode, step, side) of a screened Set name, or None."""
    m = _SET.match(set_name)
    if not m:
        return None
    src, name, lane, way, step, side = m.groups()
    return (src, name, int(lane), 1 if way == "follow" else -1, int(step), 1 if side == "L" else -1)


def is_top(set_name: str) -> bool:
    return top_key(set_name) in TOP


# closed timeframe states per (coin, source, signal, timeframe): {bar close time: -1 / 0 / 1}
_STATES: Dict[Tuple[str, str, str, int], Dict[int, int]] = {}
# 0 = every bar. The live lane sets it, when no book judges past results, so that a
# restart only computes the bars whose positions can still be open (hold is 4 h).
HISTORY_MS = 0


def books(cost: float) -> List[Dict[str, Any]]:
    out = []
    for source, name, lane, mode, step, ratio, side, trail in CONFIGS:
        out.append({"lane": lane, "screen": (source, name, mode, side), "steps": (step,), "ratio": ratio, "trail": trail,
                    "hold": HOLD, "stop_cap": STOP_CAP, "confirm": OWN_CONFIRM if source == "own" else (), "windows": (),
                    "after_loss": False, "min": 0, "axis": False, "block": False, "relate": False})
    return out


def kept_books() -> List[Dict[str, Any]]:
    """The former lanes, narrowed to their kept Sets, without Axis, Block and Relate."""
    import lane_book
    former = (list(lane_book.BOOKS) + list(lane_book.MICRO_LOW) + list(lane_book.SIGNAL_BOOKS) + [lane_book.LIVE_LOW])
    out = []
    for i, book in enumerate(former):
        for stop in sorted({s for n, _, s in KEPT if n == i}):  # one stop per TP step
            only = frozenset(name for n, name, s in KEPT if n == i and s == stop)
            out.append({**book, "only": only, "stop_cap": stop, "axis": False, "block": False, "relate": False})
    return out


def _bars(b: sc.Bars, minutes: int) -> Tuple[np.ndarray, ...]:
    """Complete timeframe bars and the 1m index each one closed at."""
    key = b.t // (minutes * 60_000)
    first = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
    last = np.r_[first[1:], len(b)] - 1
    full = (last - first + 1) == minutes
    high, low, volume = (np.maximum.reduceat(b.h, first)[full], np.minimum.reduceat(b.l, first)[full],
                         np.add.reduceat(b.v, first)[full])
    first, last = first[full], last[full]
    return b.t[first], b.o[first], high, low, b.c[last], volume, last


def states(sym: str, b: sc.Bars, source: str, name: str, lane: int) -> Tuple[np.ndarray, np.ndarray]:
    """(state per timeframe bar, 1m index of its close) of a library or source signal."""
    t, o, h, low, c, v, at = _bars(b, lane)
    known = _STATES.setdefault((sym, source, name, lane), {})
    stamps = b.t[at].tolist()
    since = stamps[-1] - HISTORY_MS if HISTORY_MS and stamps else 0
    missing = [j for j, s in enumerate(stamps) if s not in known and s >= since]
    if source == "src":
        # computed again only when a timeframe bar has closed, not every minute
        if missing:
            import signal_sources
            kind, rng = name.split(":")
            if kind in signal_sources.REVERSAL_SOURCES:  # bounded prefix: only the new bars
                from trend_reversal import reversal_at, signal_period
                rows = list(zip(o.tolist(), h.tolist(), low.tolist(), c.tolist(), v.tolist()))
                period, tactic = signal_period(rng), kind.removeprefix("trend-reversal-")
                for j in missing:
                    known[stamps[j]] = reversal_at(rows, j, period, tactic)
            else:
                got = signal_sources.states(c.tolist(), kind, rng, h.tolist(), low.tolist(), v.tolist(), o.tolist(), t.tolist())
                for s, x in zip(stamps, got):
                    known[s] = 0 if x is None or x != x or x == 0 else (1 if x > 0 else -1)
    else:
        import indication_lib
        signal, width = indication_lib.LIB[name], indication_lib.rows_for(lane)
        rows = None
        for j in missing:
            i = int(at[j])
            if i + 1 < width // 2:
                continue
            if rows is None:
                rows = [list(r) for r in zip(b.t.tolist(), b.o.tolist(), b.h.tolist(), b.l.tolist(), b.c.tolist(), b.v.tolist())]
            r = signal(rows[max(0, i - width + 1):i + 1])
            known[stamps[j]] = (1 if r[0] > 0 else -1) if r else 0
    out = np.fromiter((known.get(s, 0) for s in stamps), dtype=np.int8, count=len(stamps))
    if len(known) > 2 * len(at) + 8:
        for s in sorted(known)[:-len(at) - 4]:
            del known[s]
    return out, at


def edges(sym: str, b: sc.Bars, source: str, name: str, lane: int) -> Tuple[np.ndarray, np.ndarray]:
    """(1m index, direction) where the signal takes a new side."""
    s, at = states(sym, b, source, name, lane)
    if not len(s):
        return np.zeros(0, np.int32), np.zeros(0, np.int8)
    new = np.flatnonzero((s != 0) & (s != np.r_[0, s[:-1]]))
    return at[new].astype(np.int32), s[new]
