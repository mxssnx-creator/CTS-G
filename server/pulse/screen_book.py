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
_SET = re.compile(r"^x:(lib|src|own|micro|technical|flow|regime|trend|channel):(.*)#[^#@]*@(\d+)m:(follow|fade)\|s(\d+(?:\.\d+)?)\|([LS])$")


def top_key(set_name: str) -> Any:
    """(source, name, lane, mode, step, side) of a screened Set name, or None."""
    m = _SET.match(set_name)
    if not m:
        return None
    src, name, lane, way, step, side = m.groups()
    return (src, name, int(lane), 1 if way == "follow" else -1, float(step), 1 if side == "L" else -1)


def is_top(set_name: str) -> bool:
    return top_key(set_name) in TOP


# closed timeframe states per (coin, signal): {bar close time: -1 / 0 / 1}
_STATES: Dict[Tuple[str, str, int], Dict[int, int]] = {}


def books(cost: float, configs=None) -> List[Dict[str, Any]]:
    out = []
    for source, name, lane, mode, step, ratio, side, trail in (CONFIGS if configs is None else configs):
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
    first, last = first[full], last[full]
    # Timeframe buckets are contiguous. Exclude any partial first/last bucket.
    def reduce(values, operation):
        if not len(first):
            return values[:0]
        matrix = values[first[0]:last[-1]+1]
        if len(matrix) == minutes * len(first) and np.all(np.diff(first) == minutes):
            return operation(matrix.reshape(-1, minutes), axis=1)
        return np.array([operation(values[i:j+1]) for i, j in zip(first, last)])
    return (b.t[first], b.o[first], reduce(b.h, np.max), reduce(b.l, np.min),
            b.c[last], reduce(b.v, np.sum), last)


_REVERSALS = {}


def _reversals(key, kind, rng, cols):
    """Reuse completed rolling windows only when the overlapping OHLCV rows match."""
    import signal_sources as ss
    t, o, h, low, c, v = cols
    rows = np.column_stack(cols)
    prev = _REVERSALS.get(key)
    out = np.zeros(len(t), dtype=np.int8)
    start = 0
    if prev is not None and len(t):
        old, values = prev
        offset = int(np.searchsorted(old[:, 0], t[0]))
        overlap = min(len(t), len(old)-offset)
        if overlap and np.array_equal(old[offset:offset+overlap], rows[:overlap]):
            # At the left edge a rolling series must warm up again.
            n = ss.signal_period(rng) * (2 if kind.endswith(("pullback", "confluence")) else 1) + 1
            out[n:overlap] = values[offset+n:offset+overlap]
            start = overlap
    if start < len(t):
        out[start:] = ss.last_states(c.tolist(), kind, rng, h.tolist(), low.tolist(),
                                     v.tolist(), o.tolist(), t.tolist(), count=len(t)-start)
    if len(_REVERSALS) >= 1024 and key not in _REVERSALS:
        _REVERSALS.pop(next(iter(_REVERSALS)))
    _REVERSALS[key] = (rows, out.copy())
    return out


def states(sym: str, b: sc.Bars, source: str, name: str, lane: int, cache=None) -> Tuple[np.ndarray, np.ndarray]:
    """(state per timeframe bar, 1m index of its close) of a library or source signal."""
    # This cache is local to one pass. Each market and timeframe is aggregated once.
    key = (sym, "columns", lane)
    columns = cache.get(key) if cache is not None else None
    if columns is None:
        columns = _bars(b, lane)
        if cache is not None:
            cache[key] = columns
    t, o, h, low, c, v, at = columns
    if source == "trend":
        from trend_patterns import trends
        family, window = name.split(":")
        key = (sym, source, lane, window)
        group = cache.get(key) if cache is not None else None
        if group is None:
            group = trends(b, columns, cache.get("reference") if cache is not None else None, lane, int(window))
            if cache is not None:
                cache[key] = group
        return group[family], at
    if source in ("micro", "technical", "flow", "regime", "channel", "pressure", "turn", "rotation", "oscillator"):
        from micro_patterns import patterns
        family, window = name.split(":")
        key = (sym, source, lane, window)
        group = cache.get(key) if cache is not None else None
        if group is None:
            from technical_patterns import technical
            from flow_patterns import flow
            from regime_patterns import regimes
            from channel_patterns import channels
            from pressure_patterns import pressure
            from turn_patterns import turns
            from rotation_patterns import rotation
            from oscillator_patterns import oscillators
            calculate = {"oscillator": oscillators, "rotation": rotation, "turn": turns, "pressure": pressure, "channel": channels, "regime": regimes, "technical": technical, "micro": patterns, "flow": flow}[source]
            group = calculate(t, o, h, low, c, v, int(window))
            if cache is not None:
                cache[key] = group
        return group[family], at
    if source == "src":
        import signal_sources
        kind, rng = name.split(":")
        if kind in signal_sources.REVERSAL_SOURCES:
            return _reversals((sym, name, lane), kind, rng, (t, o, h, low, c, v)), at
        got = signal_sources.states(c.tolist(), kind, rng, h.tolist(), low.tolist(), v.tolist(), o.tolist(), t.tolist())
        return np.sign([x if x == x and x is not None else 0 for x in got]).astype(np.int8), at
    import indication_lib
    signal, width = indication_lib.LIB[name], indication_lib.rows_for(lane)
    # For single-timeframe signals the library aggregates the same completed
    # windows repeatedly. Reuse the complete candles with the exact OHLCV layout.
    single = re.fullmatch(r"(rsirev|burstfade)_n(\d+)_t(\d+)", name)
    if single and int(single[3]) == lane and np.all(np.diff(b.t) == 60000):
        if single[1] == "rsirev":
            fn = indication_lib.rsirev_closes
            candles = c.tolist()
        else:
            fn = indication_lib.FAMILIES[single[1]][1]
            volume = [sum(map(float, b.v[j-lane+1:j+1])) for j in at]
            candles = list(zip(o.tolist(), h.tolist(), low.tolist(), c.tolist(), volume))
        out = np.zeros(len(at), dtype=np.int8)
        for j in np.flatnonzero(at + 1 >= width // 2):
            r = fn(candles[max(0, j+1-width//lane):j+1], int(single[2]))
            if r:
                out[j] = 1 if r[0] > 0 else -1
        return out, at
    known = _STATES.setdefault((sym, name, lane), {})
    out = np.zeros(len(at), dtype=np.int8)
    rows = None
    for j, i in enumerate(at.tolist()):
        stamp = int(b.t[i])
        got = known.get(stamp)
        if got is None:
            if i + 1 < width // 2:
                continue
            if rows is None:
                rows = [list(r) for r in zip(b.o.tolist(), b.h.tolist(), b.l.tolist(), b.c.tolist(), b.v.tolist())]
            r = signal(rows[max(0, i - width + 1):i + 1])
            got = known[stamp] = (1 if r[0] > 0 else -1) if r else 0
        out[j] = got
    if len(known) > 4 * len(at):
        for stamp in sorted(known)[:-2 * len(at)]:
            del known[stamp]
    return out, at


def edges(sym: str, b: sc.Bars, source: str, name: str, lane: int, cache=None) -> Tuple[np.ndarray, np.ndarray]:
    """(1m index, direction) where the signal takes a new side."""
    s, at = states(sym, b, source, name, lane, cache)
    if not len(s):
        return np.zeros(0, np.int32), np.zeros(0, np.int8)
    new = np.flatnonzero((s != 0) & (s != np.r_[0, s[:-1]]))
    return at[new].astype(np.int32), s[new]

def selected(cost: float, flags: dict, profile=None, include_disabled=False) -> list:
    """Exact screened exits. Additional cost is reported separately."""
    result = []
    for row in (_load("x01_screen.json") if profile is None else profile):
        if not include_disabled and not row.get("enabled", True):
            continue
        book, = books(cost, [row["config"]])
        if "rankExits" in row:
            if type(row["rankExits"]) is not bool:
                raise ValueError("invalid exit ranking option")
            book["rankExits"] = row["rankExits"]
        if "entryMinPf" in row:
            minimum = row["entryMinPf"]
            if type(minimum) not in (int, float) or not 1 <= minimum < float("inf"):
                raise ValueError("invalid Set entry PF")
            book["entryMinPf"] = minimum
        if "stopBps" in row:
            bp = row["stopBps"]
            if type(bp) is not int or bp not in sc.STOP_BPS:
                raise ValueError("invalid screened absolute stop")
            book.update(stopBps=bp, ratio=0.)
        if "stageFit" in row:
            book["stageFit"] = dict(row["stageFit"])
        if "hold" in row:
            if type(row["hold"]) is not int or not 1 <= row["hold"] <= HOLD:
                raise ValueError("invalid screened hold")
            book["hold"] = row["hold"]
        for name in ("pauseLost", "pauseWon"):
            value = row.get(name, 0)
            if type(value) is not int or not 0 <= value <= 1440:
                raise ValueError(f"invalid {name} minutes")
            book[name] = value
        if "trail_from" in row:
            book["trail_from"] = row["trail_from"]
        if "hours" in row:
            book["hours"] = tuple(row["hours"])
        step = book["steps"][0]
        coordination = "Micro" if step <= 3.5 else "Short" if step <= 6 else "Medium" if step <= 20 else "Long"
        result.append({**book, **flags, "weight": row["weight"], "per_coin": True,
                       "coordination": coordination, "subtype": row.get("subtype", "General")})
    keys = [(b["screen"], b["lane"], b["steps"], b["ratio"], b.get("stopBps", 0), b["trail"], b["hold"], b["pauseLost"], b["pauseWon"]) for b in result]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate screened Set")
    # Live and replay order simultaneous candidates by closed PF then book index.
    # Top resolves equal scores without bypassing any gate or increasing leverage.
    return sorted(result, key=lambda b: b["subtype"] != "Top")
