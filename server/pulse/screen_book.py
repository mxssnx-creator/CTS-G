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
_SET = re.compile(r"^x:(lib|libt|src|own|micro|technical|flow|regime|channel|trend|research|tuned|turn|oscillator|rotation|pressure):(.*)#[^#@]*@(\d+)m:(follow|fade)\|s(\d+)\|([LS])$")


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


def load_set(name: str) -> list:
    """A preset's own config list: screen_<name>.json (name: letters, digits, "-", "_")."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError(f"bad screen set name {name!r}")
    return _load(f"screen_{name}.json")


def books(cost: float, configs: Any = None) -> List[Dict[str, Any]]:
    out = []
    for source, name, lane, mode, step, ratio, side, trail, *gate in (CONFIGS if configs is None else configs):
        # a row may carry its own last-N gate: [[sizes], minimum PF], and a last {"hold": minutes, "weight": volume}
        extra = gate.pop() if gate and isinstance(gate[-1], dict) else {}
        lanes = tuple((int(n), float(gate[0][1])) for n in gate[0][0]) if gate else ()
        out.append({"lane": lane, "screen": (source, name, mode, side), "steps": (step,), "ratio": ratio, "trail": trail,
                    "hold": int(extra.get("hold") or HOLD), "stop_cap": STOP_CAP, "confirm": OWN_CONFIRM if source == "own" else (), "windows": (),
                    "trail_from": 0,  # a screened row names its exit: it holds on the short TP steps too, as screened
                    "after_loss": False, "min": 0, "axis": False, "block": False, "relate": False})
        if extra.get("weight"):
            out[-1]["weight"] = max(0.5, min(4.0, float(extra["weight"])))  # times the normal order
        if lanes:
            out[-1]["last_lanes"] = lanes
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


# signal families imported from Stable-03#: source -> (module, function); name is "family:window"
PATTERNS = {"micro": ("micro_patterns", "patterns"), "technical": ("technical_patterns", "technical"),
            "flow": ("flow_patterns", "flow"), "regime": ("regime_patterns", "regimes"),
            "channel": ("channel_patterns", "channels"), "tuned": ("tuned_patterns", "tuned"),
            "turn": ("turn_patterns", "turns"), "oscillator": ("oscillator_patterns", "oscillators"),
            "rotation": ("rotation_patterns", "rotation"), "pressure": ("pressure_patterns", "pressure")}
REFERENCE = None  # BTC-USDT 1m bars, needed by "trend" names; set by the caller
_GROUPS: Dict[tuple, tuple] = {}  # every family of one (coin, source, timeframe, window), per newest bar


def _pattern(sym: str, b: sc.Bars, source: str, name: str, lane: int, cols: tuple) -> np.ndarray:
    family, window = name.split(":")
    t, o, h, low, c, v = cols
    if not len(t):
        return np.zeros(0, dtype=np.int8)
    key = (sym, source, lane, int(window))
    stamp = (len(t), int(t[0]), int(t[-1]), float(c[-1]))
    held = _GROUPS.get(key)
    if held is None or held[0] != stamp:
        if source in ("trend", "research"):  # read against BTC
            if REFERENCE is None:
                return np.zeros(len(t), dtype=np.int8)
            if source == "trend":
                from trend_patterns import trends as read
            else:
                from research_patterns import research as read
            # BTC on the coin's own minutes: the latest one up to each (a minute missing on either side never
            # silences the family)
            at = np.searchsorted(REFERENCE.t, b.t, side="right") - 1
            if len(b) < 2 or not len(REFERENCE) or at[0] < 0 or b.t[-1] - REFERENCE.t[at[-1]] > 5 * 60_000:
                return np.zeros(len(t), dtype=np.int8)
            anchor = sc.Bars(b.t, *(getattr(REFERENCE, k)[at] for k in "ohlcv"))
            group = read(b, _bars(b, lane), anchor, lane, int(window))
        else:
            module, fn = PATTERNS[source]
            group = getattr(__import__(module), fn)(t, o, h, low, c, v, int(window))
        held = _GROUPS[key] = (stamp, group)
    return np.sign(np.nan_to_num(held[1][family])).astype(np.int8)


def library(name: str):
    """A library signal: indication_lib, else the wider set of indication_extra (Stable-23)."""
    import indication_lib
    got = indication_lib.LIB.get(name)
    if got is None:
        import indication_extra
        got = indication_extra.INDICATORS[name]
    return got


def states(sym: str, b: sc.Bars, source: str, name: str, lane: int) -> Tuple[np.ndarray, np.ndarray]:
    """(state per timeframe bar, 1m index of its close) of a library or source signal."""
    t, o, h, low, c, v, at = _bars(b, lane)
    if source in PATTERNS or source in ("trend", "research"):
        return _pattern(sym, b, source, name, lane, (t, o, h, low, c, v)), at
    known = _STATES.setdefault((sym, source, name, lane), {})
    stamps = b.t[at].tolist()
    since = stamps[-1] - HISTORY_MS if HISTORY_MS and stamps else 0
    new = set(stamps).difference(known)  # in C: nearly every minute has only the newest bar to compute
    missing = [j for j, s in enumerate(stamps) if s in new and s >= since] if new else []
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
        signal, width = library(name), indication_lib.rows_for(lane)
        rows = None
        indication_lib.use_series(None)
        for j in missing:
            i = int(at[j])
            if i + 1 < width // 2:
                continue
            if rows is None:
                # the library reads [o, h, l, c, v]. "libt" keeps the earlier time-first rows, under which its
                # Sets were screened (every column one place off).
                cols = [b.o.tolist(), b.h.tolist(), b.l.tolist(), b.c.tolist(), b.v.tolist()]
                if source == "libt":
                    cols = [b.t.tolist()] + cols
                rows = [list(r) for r in zip(*cols)]
                if len(missing) > 20:  # a warm-up over many bars: build the higher timeframes once
                    indication_lib.use_series(rows)
            r = signal(rows[max(0, i - width + 1):i + 1])
            known[stamps[j]] = (1 if r[0] > 0 else -1) if r else 0
        indication_lib.use_series(None)
    try:
        out = np.fromiter(map(known.__getitem__, stamps), dtype=np.int8, count=len(stamps))
    except KeyError:  # bars before the history that is computed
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
