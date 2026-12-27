"""Lowest TP steps (2 and 3) with indications screened from this engine and from
`main` (indication_lib, signal_sources), 2026-12-27.

Screen: 30 coins, 1-minute candles, the 20 days before the test, cost 0.1 %.
Stage window (Base, the last 3 closes of a config over all coins at PF 0.8)
chosen on the same days. Test, three unseen days, stops capped at 4 %: PF about
1.7, 80 % of the hours with a closed order positive. Three days are a small
sample, and at these stops one loss costs 15 to 20 wins.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import numpy as np

import strategy_core as sc

HOLD = 240            # minutes
STOP_CAP = 0.04       # widest stop, as price fraction
WINDOWS = ((3, 0.8),)
OWN_CONFIRM = (5, 15, 60)
# (source, name, lane, mode +1 follow / -1 fade, TP step, stop in targets, side)
CONFIGS = (
    ("lib", "ker_n55_t5", 5, -1, 3, 16.0, 1),
    ("src", "rsi-momentum:short", 15, 1, 3, 16.0, -1),
    ("src", "trend-eff:long", 5, -1, 3, 16.0, 1),
    ("own", "active-strong", 5, -1, 2, 16.0, 1),
    ("lib", "trendflag_n8_t15", 15, 1, 2, 16.0, 1),
    ("lib", "emax_n55_t15", 15, -1, 3, 16.0, 1),
    ("own", "laguerre", 15, -1, 2, 5.0, -1),
    ("own", "active-strong", 15, -1, 3, 16.0, -1),
    ("own", "laguerre", 5, 1, 3, 16.0, 1),
    ("src", "rsi-momentum:long", 5, -1, 3, 5.0, 1),
    ("src", "trend-reversal-confluence:long", 5, -1, 3, 5.0, -1),
)
# closed timeframe states per (coin, signal): {bar close time: -1 / 0 / 1}
_STATES: Dict[Tuple[str, str], Dict[int, int]] = {}


def books(cost: float) -> List[Dict[str, Any]]:
    out = []
    for source, name, lane, mode, step, ratio, side in CONFIGS:
        ratio = min(ratio, STOP_CAP / (cost * (1 + step)))
        out.append({"lane": lane, "screen": (source, name, mode, side), "steps": (step,), "ratio": ratio, "trail": "off",
                    "hold": HOLD, "confirm": OWN_CONFIRM if source == "own" else (), "windows": WINDOWS,
                    "after_loss": False, "min": WINDOWS[0][0], "axis": False, "block": False, "relate": False})
    return out


def _bars(b: sc.Bars, minutes: int) -> Tuple[np.ndarray, ...]:
    """Complete timeframe bars and the 1m index each one closed at."""
    key = b.t // (minutes * 60_000)
    first = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
    last = np.r_[first[1:], len(b)] - 1
    full = (last - first + 1) == minutes
    first, last = first[full], last[full]
    return (b.t[first], b.o[first], np.array([b.h[i:j + 1].max() for i, j in zip(first, last)]),
            np.array([b.l[i:j + 1].min() for i, j in zip(first, last)]), b.c[last],
            np.array([b.v[i:j + 1].sum() for i, j in zip(first, last)]), last)


def states(sym: str, b: sc.Bars, source: str, name: str, lane: int) -> Tuple[np.ndarray, np.ndarray]:
    """(state per timeframe bar, 1m index of its close) of a library or source signal."""
    t, o, h, low, c, v, at = _bars(b, lane)
    if source == "src":
        import signal_sources
        kind, rng = name.split(":")
        got = signal_sources.states(c.tolist(), kind, rng, h.tolist(), low.tolist(), v.tolist(), o.tolist(), t.tolist())
        return np.sign([x if x == x and x is not None else 0 for x in got]).astype(np.int8), at
    import indication_lib
    signal, width = indication_lib.LIB[name], indication_lib.rows_for(lane)
    known = _STATES.setdefault((sym, name), {})
    out = np.zeros(len(at), dtype=np.int8)
    rows = None
    for j, i in enumerate(at.tolist()):
        stamp = int(b.t[i])
        got = known.get(stamp)
        if got is None:
            if i + 1 < width // 2:
                continue
            if rows is None:
                rows = [list(r) for r in zip(b.t.tolist(), b.o.tolist(), b.h.tolist(), b.l.tolist(), b.c.tolist(), b.v.tolist())]
            r = signal(rows[max(0, i - width + 1):i + 1])
            got = known[stamp] = (1 if r[0] > 0 else -1) if r else 0
        out[j] = got
    if len(known) > 4 * len(at):
        for stamp in sorted(known)[:-2 * len(at)]:
            del known[stamp]
    return out, at


def edges(sym: str, b: sc.Bars, source: str, name: str, lane: int) -> Tuple[np.ndarray, np.ndarray]:
    """(1m index, direction) where the signal takes a new side."""
    s, at = states(sym, b, source, name, lane)
    if not len(s):
        return np.zeros(0, np.int32), np.zeros(0, np.int8)
    new = np.flatnonzero((s != 0) & (s != np.r_[0, s[:-1]]))
    return at[new].astype(np.int32), s[new]
