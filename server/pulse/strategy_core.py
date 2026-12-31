#!/usr/bin/env python3
"""Shared strategy core: indications, lanes, exits, evaluation.

The historic replay, the walk-forward simulator (scripts/sim) and the live
engine all import this file, so a Set that was measured is the Set that trades.

Indication families ported from CTS-A-O (rsi momentum, bollinger, ema, macd,
sar, break, direction, move, axis) next to the CTS-G pulse pack.

A *stream* is (indication, lane minutes, follow|fade). A *config* is an exit
rule (TP step, SL ratio, trail, hold). A *Set* is stream x config and keeps its
own independent tape.

TP step s means the target clears the round trip cost and then s cost units:
    TP = cost * (1 + s)          (cost 0.1%: step 1 = 0.20%, step 6 = 0.70%)
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
COST_DEFAULT = 0.001  # fraction, round trip incl. slippage allowance
MIN_SL = 0.002

# --------------------------------------------------------------------- kernel


class _ExitCfg(ctypes.Structure):
    _fields_ = [
        ("tp", ctypes.c_double), ("sl", ctypes.c_double), ("arm", ctypes.c_double),
        ("give", ctypes.c_double), ("cost", ctypes.c_double), ("hold", ctypes.c_int32),
        ("pause_lost", ctypes.c_int32), ("pause_won", ctypes.c_int32), ("pad", ctypes.c_int32),
        ("ratio", ctypes.c_double), ("restep", ctypes.c_double),
    ]


TRADE_DTYPE = np.dtype(
    [("cfg", "<i4"), ("entry_i", "<i4"), ("exit_i", "<i4"), ("dir", "<i4"), ("ret", "<f4"), ("why", "<i4")]
)
WHY = ("sl", "tp", "trail", "time")

_LIB = None


def _build_kernel() -> str:
    src = os.path.join(HERE, "kernel.c")
    for out_dir in (HERE, tempfile.gettempdir()):
        so = os.path.join(out_dir, "kernel.so")
        if os.path.exists(so) and os.path.getmtime(so) >= os.path.getmtime(src):
            return so
        tmp = f"{so}.{os.getpid()}"
        try:
            subprocess.run(
                [os.environ.get("CC", "cc"), "-O3", "-shared", "-fPIC", "-o", tmp, src, "-lm"],
                check=True, capture_output=True, timeout=120,
            )
            os.replace(tmp, so)
            return so
        except Exception:
            continue
    raise RuntimeError("kernel.c could not be compiled (install gcc)")


def lib():
    global _LIB
    if _LIB is None:
        k = ctypes.CDLL(_build_kernel())
        f32 = np.ctypeslib.ndpointer(np.float32, flags="C_CONTIGUOUS")
        f64 = np.ctypeslib.ndpointer(np.float64, flags="C_CONTIGUOUS")
        i32 = np.ctypeslib.ndpointer(np.int32, flags="C_CONTIGUOUS")
        i8 = np.ctypeslib.ndpointer(np.int8, flags="C_CONTIGUOUS")
        k.simulate.restype = ctypes.c_int64
        k.simulate.argtypes = [
            ctypes.c_int32, f32, f32, f32, f32, ctypes.c_int32, i32, i8,
            ctypes.c_int32, ctypes.POINTER(_ExitCfg), ctypes.c_int32, ctypes.c_int32,
            np.ctypeslib.ndpointer(TRADE_DTYPE, flags="C_CONTIGUOUS"), ctypes.c_int64,
        ]
        k.ema.argtypes = [ctypes.c_int32, f64, ctypes.c_int32, f64]
        k.wilder.argtypes = [ctypes.c_int32, f64, ctypes.c_int32, f64]
        k.psar.argtypes = [ctypes.c_int32, f64, f64, ctypes.c_double, ctypes.c_double, i8]
        _LIB = k
    return _LIB


# ----------------------------------------------------------------------- bars


class Bars:
    """1m candles of one symbol. float32 keeps 100 symbols x weeks small."""

    __slots__ = ("t", "o", "h", "l", "c", "v")

    def __init__(self, t, o, h, l, c, v) -> None:
        self.t = np.asarray(t, dtype=np.int64)
        self.o, self.h, self.l, self.c, self.v = (np.ascontiguousarray(x, dtype=np.float32) for x in (o, h, l, c, v))

    def __len__(self) -> int:
        return len(self.t)

    def tail(self, n: int) -> "Bars":
        return Bars(*(getattr(self, k)[-n:].copy() for k in self.__slots__))

    def append(self, rows: Sequence[Sequence[float]], keep: int) -> "Bars":
        """rows: (t_ms, o, h, l, c, v). Same timestamp replaces the last bar."""
        if not rows:
            return self
        a = np.asarray(rows, dtype=np.float64)
        order = np.argsort(a[:, 0], kind="stable")
        a = a[order]
        first = np.int64(a[0, 0])
        cut = int(np.searchsorted(self.t, first))
        t = np.concatenate([self.t[:cut], a[:, 0].astype(np.int64)])[-keep:]
        cols = [np.concatenate([getattr(self, k)[:cut], a[:, i].astype(np.float32)])[-keep:]
                for i, k in enumerate(("o", "h", "l", "c", "v"), start=1)]
        return Bars(t, *cols)


class Lane:
    """Completed bars of one timeframe plus the 1m index at which each closed."""

    __slots__ = ("minutes", "o", "h", "l", "c", "v", "close_i", "_cache")

    def __init__(self, bars: Bars, minutes: int) -> None:
        self.minutes = minutes
        self._cache: Dict[str, np.ndarray] = {}
        if minutes == 1:
            self.o, self.h, self.l, self.c, self.v = (x.astype(np.float64) for x in (bars.o, bars.h, bars.l, bars.c, bars.v))
            self.close_i = np.arange(len(bars), dtype=np.int32)
            return
        span = minutes * 60_000
        key = bars.t // span
        if len(key) == 0:
            empty = np.zeros(0)
            self.o = self.h = self.l = self.c = self.v = empty
            self.close_i = np.zeros(0, dtype=np.int32)
            return
        starts = np.concatenate([[0], np.nonzero(np.diff(key))[0] + 1])
        ends = np.concatenate([starts[1:], [len(key)]]) - 1
        # a bar counts once its last minute is in (never a forming bar)
        done = bars.t[ends] == key[ends] * span + span - 60_000
        done[:-1] = True
        first_ok = 0 if bars.t[0] % span == 0 else 1
        sel = np.arange(len(starts))[first_ok:][done[first_ok:]]
        self.o = bars.o[starts][sel].astype(np.float64)
        self.h = np.maximum.reduceat(bars.h, starts)[sel].astype(np.float64)
        self.l = np.minimum.reduceat(bars.l, starts)[sel].astype(np.float64)
        self.c = bars.c[ends][sel].astype(np.float64)
        self.v = np.add.reduceat(bars.v.astype(np.float64), starts)[sel]
        self.close_i = ends[sel].astype(np.int32)

    def __len__(self) -> int:
        return len(self.c)

    # -- cached indicators ------------------------------------------------
    def _c(self, key: str, fn: Callable[[], np.ndarray]) -> np.ndarray:
        got = self._cache.get(key)
        if got is None:
            got = self._cache[key] = fn()
        return got

    def ema(self, p: int) -> np.ndarray:
        def run():
            out = np.empty(len(self), dtype=np.float64)
            lib().ema(len(self), np.ascontiguousarray(self.c), p, out)
            return out
        return self._c(f"ema{p}", run)

    def wilder(self, x: np.ndarray, p: int) -> np.ndarray:
        out = np.empty(len(x), dtype=np.float64)
        lib().wilder(len(x), np.ascontiguousarray(x, dtype=np.float64), p, out)
        return out

    def rsi(self, p: int) -> np.ndarray:
        def run():
            d = np.diff(self.c, prepend=self.c[:1])
            up = self.wilder(np.maximum(d, 0.0), p)
            dn = self.wilder(np.maximum(-d, 0.0), p)
            with np.errstate(divide="ignore", invalid="ignore"):
                r = 100.0 - 100.0 / (1.0 + up / dn)
            return np.where(dn == 0, np.where(up == 0, 50.0, 100.0), r)
        return self._c(f"rsi{p}", run)

    def tr(self) -> np.ndarray:
        def run():
            prev = np.concatenate([self.c[:1], self.c[:-1]])
            return np.maximum(self.h - self.l, np.maximum(np.abs(self.h - prev), np.abs(self.l - prev)))
        return self._c("tr", run)

    def atr(self, p: int = 14) -> np.ndarray:
        return self._c(f"atr{p}", lambda: self.wilder(self.tr(), p))

    def sma(self, p: int) -> np.ndarray:
        def run():
            cs = np.concatenate([[0.0], np.cumsum(self.c)])
            out = np.full(len(self), np.nan)
            if len(self) >= p:
                out[p - 1:] = (cs[p:] - cs[:-p]) / p
            return out
        return self._c(f"sma{p}", run)

    def std(self, p: int) -> np.ndarray:
        def run():
            out = np.full(len(self), np.nan)
            if len(self) >= p:
                w = np.lib.stride_tricks.sliding_window_view(self.c, p)
                out[p - 1:] = w.std(axis=1)
            return out
        return self._c(f"std{p}", run)

    def highest(self, p: int) -> np.ndarray:
        """Highest high of the p bars BEFORE each bar."""
        def run():
            out = np.full(len(self), np.inf)
            if len(self) > p:
                out[p:] = np.lib.stride_tricks.sliding_window_view(self.h, p).max(axis=1)[:-1]
            return out
        return self._c(f"hh{p}", run)

    def lowest(self, p: int) -> np.ndarray:
        def run():
            out = np.full(len(self), -np.inf)
            if len(self) > p:
                out[p:] = np.lib.stride_tricks.sliding_window_view(self.l, p).min(axis=1)[:-1]
            return out
        return self._c(f"ll{p}", run)


# ---------------------------------------------------------------- indications


def _cross_up(a: np.ndarray, b) -> np.ndarray:
    b = np.broadcast_to(b, a.shape)
    out = np.zeros(len(a), dtype=bool)
    out[1:] = (a[1:] > b[1:]) & (a[:-1] <= b[:-1])
    return out


def _cross_down(a: np.ndarray, b) -> np.ndarray:
    b = np.broadcast_to(b, a.shape)
    out = np.zeros(len(a), dtype=bool)
    out[1:] = (a[1:] < b[1:]) & (a[:-1] >= b[:-1])
    return out


def _sig(long: np.ndarray, short: np.ndarray) -> np.ndarray:
    out = np.zeros(len(long), dtype=np.int8)
    out[long] = 1
    out[short & ~long] = -1
    return out


def ind_rsimom(period: int, level: int) -> Callable[[Lane], np.ndarray]:
    def run(x: Lane) -> np.ndarray:
        r = x.rsi(period)
        return _sig(_cross_up(r, 100 - level), _cross_down(r, level))
    return run


def ind_bb(x: Lane) -> np.ndarray:
    mid, sd = x.sma(20), x.std(20)
    with np.errstate(invalid="ignore"):
        return _sig(_cross_up(x.c, mid + 2 * sd), _cross_down(x.c, mid - 2 * sd))


def ind_ema(fast: int, slow: int) -> Callable[[Lane], np.ndarray]:
    def run(x: Lane) -> np.ndarray:
        a, b = x.ema(fast), x.ema(slow)
        out = _sig(_cross_up(a, b), _cross_down(a, b))
        out[: slow] = 0
        return out
    return run


def ind_macd(x: Lane) -> np.ndarray:
    m = x.ema(12) - x.ema(26)
    sig = np.empty(len(m))
    lib().ema(len(m), np.ascontiguousarray(m), 9, sig)
    out = _sig(_cross_up(m, sig) & (m < 0), _cross_down(m, sig) & (m > 0))
    out[:35] = 0
    return out


def ind_sar(x: Lane) -> np.ndarray:
    trend = np.zeros(len(x), dtype=np.int8)
    lib().psar(len(x), np.ascontiguousarray(x.h), np.ascontiguousarray(x.l), 0.02, 0.2, trend)
    out = np.zeros(len(x), dtype=np.int8)
    out[1:] = np.where(trend[1:] != trend[:-1], trend[1:], 0)
    out[:20] = 0
    return out


def ind_break(period: int) -> Callable[[Lane], np.ndarray]:
    def run(x: Lane) -> np.ndarray:
        hi, lo = x.highest(period), x.lowest(period)
        return _sig(_cross_up(x.c, hi), _cross_down(x.c, lo))
    return run


def ind_move(k: int, mult: float) -> Callable[[Lane], np.ndarray]:
    """A k-bar move larger than mult x ATR x sqrt(k)."""
    def run(x: Lane) -> np.ndarray:
        move = np.zeros(len(x))
        move[k:] = x.c[k:] - x.c[:-k]
        th = x.atr(14) * mult * np.sqrt(k)
        out = _sig(_cross_up(move, th), _cross_down(move, -th))
        out[: k + 14] = 0
        return out
    return run


def ind_direction(fast_p: int, a_p: int, b_p: int) -> Callable[[Lane], np.ndarray]:
    """Pullback resumption inside an EMA trend."""
    def run(x: Lane) -> np.ndarray:
        a, b, fast = x.ema(a_p), x.ema(b_p), x.ema(fast_p)
        up = (a > b) & _cross_up(x.c, fast)
        dn = (a < b) & _cross_down(x.c, fast)
        out = _sig(up, dn)
        out[:b_p] = 0
        return out
    return run


def ind_active(range_mult: float, vol_mult: float) -> Callable[[Lane], np.ndarray]:
    """Range expansion bar with volume: trade in the bar's direction."""
    def run(x: Lane) -> np.ndarray:
        atr = x.atr(14)
        prev_atr = np.concatenate([atr[:1], atr[:-1]])
        vs = np.concatenate([[0.0], np.cumsum(x.v)])
        vavg = np.full(len(x), np.inf)
        if len(x) > 20:
            vavg[20:] = (vs[20:-1] - vs[:-21]) / 20
        big = (x.tr() > range_mult * prev_atr) & (x.v > vol_mult * vavg)
        out = _sig(big & (x.c > x.o), big & (x.c < x.o))
        out[:21] = 0
        return out
    return run


def ind_axis(x: Lane) -> np.ndarray:
    """CTS-A-O Axis: displaced 0.35..2.6 ATR from the ~132 minute EMA and turning back."""
    period = max(8, int(round(132 / x.minutes)))
    axis, atr = x.ema(period), x.atr(14)
    with np.errstate(divide="ignore", invalid="ignore"):
        disp = np.where(atr > 0, (x.c - axis) / atr, 0.0)
    prev = np.concatenate([x.c[:1], x.c[:-1]])
    pd = np.concatenate([disp[:1], disp[:-1]])
    long = (disp <= -0.9) & (disp >= -2.6) & (x.c > prev) & (pd <= disp)
    short = (disp >= 0.9) & (disp <= 2.6) & (x.c < prev) & (pd >= disp)
    out = _sig(long, short)
    out[:period] = 0
    return out


def ind_pulse(x: Lane) -> np.ndarray:
    """CTS-G general pack (set_engine.general_signal), vectorised."""
    n = len(x)
    if n < 22:
        return np.zeros(n, dtype=np.int8)
    c, h, l, v = x.c, x.h, x.l, x.v
    r = x.rsi(7)
    slope = (x.ema(8) - x.ema(21)) / c
    prev = np.concatenate([c[:1], c[:-1]])
    h2 = np.concatenate([h[:2], h[:-2]])
    l2 = np.concatenate([l[:2], l[:-2]])
    body = c - prev
    c4 = np.concatenate([c[:3], c[:-3]])
    mom = (c - c4) / c4
    sw = np.lib.stride_tricks.sliding_window_view
    hh = np.concatenate([np.full(7, np.inf), sw(h, 8).max(axis=1)])
    ll = np.concatenate([np.full(7, -np.inf), sw(l, 8).min(axis=1)])
    rng = np.where(hh - ll > 0, hh - ll, c * 0.002)
    with np.errstate(invalid="ignore"):
        loc = np.where(np.isfinite(rng), (c - ll) / rng, 0.5)
    vavg = np.concatenate([np.full(11, np.inf), sw(v, 12).mean(axis=1)])
    lc = np.where(r < 32, 0.34, np.where(r < 42, 0.16, 0.0))
    sc = np.where(r > 68, 0.34, np.where(r > 58, 0.16, 0.0))
    lc += 0.22 * (slope > 0.00015) + 0.18 * ((body > 0) & (c > h2)) + 0.12 * (mom > 0.0012)
    sc += 0.22 * (slope < -0.00015) + 0.18 * ((body < 0) & (c < l2)) + 0.12 * (mom < -0.0012)
    lc += 0.20 * ((loc < 0.18) & (r < 45)) + 0.06 * (v > vavg * 1.15)
    sc += 0.20 * ((loc > 0.82) & (r > 55)) + 0.06 * (v > vavg * 1.15)
    out = _sig((lc >= 0.58) & (lc > sc + 0.10), (sc >= 0.58) & (sc > lc + 0.10))
    # a level condition: only the bar where it starts is a new signal
    out[1:] = np.where(out[1:] != out[:-1], out[1:], 0)
    out[:22] = 0
    return out


INDICATIONS: Dict[str, Callable[[Lane], np.ndarray]] = {
    "rsimom-10-25": ind_rsimom(10, 25),
    "rsimom-14-20": ind_rsimom(14, 20),
    "rsimom-14-25": ind_rsimom(14, 25),
    "rsimom-21-25": ind_rsimom(21, 25),
    "bb": ind_bb,
    "ema-9-21": ind_ema(9, 21),
    "ema-50-100": ind_ema(50, 100),
    "macd": ind_macd,
    "sar": ind_sar,
    "break-20": ind_break(20),
    "break-55": ind_break(55),
    "move-2": ind_move(2, 1.0),
    "move": ind_move(4, 1.0),
    "move-8": ind_move(8, 1.0),
    "move-15": ind_move(15, 1.2),
    "direction-fast": ind_direction(5, 10, 30),
    "direction": ind_direction(8, 20, 50),
    "direction-slow": ind_direction(13, 50, 200),
    "active-fast": ind_active(1.5, 1.2),
    "active": ind_active(2.0, 1.5),
    "active-strong": ind_active(3.0, 2.0),
    "axis": ind_axis,
    "pulse": ind_pulse,
}
import sys  # noqa: E402

sys.modules.setdefault("strategy_core", sys.modules[__name__])
import ind_ported  # noqa: E402  (needs the helpers above)

INDICATIONS.update(ind_ported.FAMILIES)
LANES: Tuple[int, ...] = (1, 5, 15, 60)
MODES: Tuple[str, ...] = ("follow", "fade")


@dataclass(frozen=True)
class Stream:
    ind: str
    lane: int
    mode: str

    @property
    def id(self) -> str:
        return f"{self.ind}@{self.lane}m:{self.mode}"

    @staticmethod
    def parse(text: str) -> "Stream":
        head, mode = text.rsplit(":", 1)
        ind, lane = head.rsplit("@", 1)
        return Stream(ind, int(lane.rstrip("m")), mode)


def all_streams(inds: Optional[Sequence[str]] = None, lanes: Sequence[int] = LANES,
                modes: Sequence[str] = MODES) -> List[Stream]:
    return [Stream(i, m, md) for i in (inds or INDICATIONS) for m in lanes for md in modes]


def signals(bars_lane: Lane, stream: Stream) -> Tuple[np.ndarray, np.ndarray]:
    """(1m bar index, direction) of every signal of a stream."""
    key = f"sig:{stream.ind}"
    raw = bars_lane._cache.get(key)
    if raw is None:
        raw = bars_lane._cache[key] = INDICATIONS[stream.ind](bars_lane)
    at = np.nonzero(raw)[0]
    d = raw[at] if stream.mode == "follow" else -raw[at]
    return np.ascontiguousarray(bars_lane.close_i[at], dtype=np.int32), np.ascontiguousarray(d, dtype=np.int8)


class LaneSet:
    """All lanes of one symbol, built once and reused by every stream."""

    def __init__(self, bars: Bars, lanes: Sequence[int] = LANES) -> None:
        self.bars = bars
        self.lanes = {m: Lane(bars, m) for m in lanes}
        self._trend: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}

    def trend(self, minutes: int) -> Tuple[np.ndarray, np.ndarray]:
        """(1m index each bar closed at, sign of EMA8 - EMA21) of a timeframe."""
        got = self._trend.get(minutes)
        if got is None:
            x = self.lanes.get(minutes) or Lane(self.bars, minutes)
            spread = x.ema(8) - x.ema(21) if len(x) else np.zeros(0)
            got = self._trend[minutes] = (x.close_i, np.sign(spread).astype(np.int8))
        return got

    def signals(self, stream: Stream, confirm: Sequence[int] = ()) -> Tuple[np.ndarray, np.ndarray]:
        """The stream's signals; with `confirm`, only those every listed
        timeframe trends with, read from bars closed before the signal bar."""
        idx, d = signals(self.lanes[stream.lane], stream)
        for m in confirm:
            end, side = self.trend(m)
            if not len(idx) or len(end) <= 25:
                return idx[:0], d[:0]
            j = np.searchsorted(end, idx, side="left") - 1
            keep = (j >= 25) & (side[np.maximum(j, 0)] == d)
            idx, d = idx[keep], d[keep]
        return idx, d


# --------------------------------------------------------------------- exits

STEPS_DEFAULT: Tuple[float, ...] = (1, 2, 2.5, 3, 3.5, 4, 5, 6, 8, 10, 12, 15, 21, 29, 40, 55)
SL_RATIOS_DEFAULT: Tuple[float, ...] = (0.6, 1.0, 1.5, 2.5)
# name: (take profit on, arm as share of TP, give-back as share of TP)
TRAILS: Dict[str, Tuple[bool, float, float]] = {
    "off": (True, 0.0, 0.0),
    "a": (True, 0.5, 0.25),
    "b": (True, 0.7, 0.3),
    "only": (False, 0.8, 0.35),
}


# further trail names, shares in percent: <b|o>f<arm>-<give> or <b|o>d<arm>-<ratio>
#   b = bracket (target, stop and trailing), o = trailing only; arm = share of the target distance that starts it
#   f = fixed: the stop follows the peak at give x target distance
#   d = dynamic: the stop sits ratio x (peak - entry) behind the peak, recalculated once the peak moved another
#       DYNAMIC_STEP x that gap past the last calculation
DYNAMIC_STEP = 0.5
_TRAIL_NAME = re.compile(r"^([bo])(?:f(\d+)-(\d+)|d(\d+)-(\d+))$")


def trail_params(name: str) -> Tuple[bool, float, float, float]:
    """(target on, arm share, give share, dynamic ratio; 0 = fixed gap) of a trail name."""
    got = TRAILS.get(name)
    if got:
        return got[0], got[1], got[2], 0.0
    m = _TRAIL_NAME.match(name)
    if not m:
        raise KeyError(name)
    kind, fa, fg, da, ratio = m.groups()
    r = int(ratio or 0) / 100.0
    if (ratio is not None and not 0 < r < 1) or not int(fa or da):
        raise KeyError(name)
    return kind == "b", int(fa or da) / 100.0, int(fg or 0) / 100.0, r


def is_trail(name: str) -> bool:
    try:
        trail_params(name)
        return True
    except KeyError:
        return False


@dataclass(frozen=True)
class ExitSpec:
    step: int
    sl_ratio: float
    trail: str
    hold_min: int
    pause_lost: int = 0  # minutes without a new entry after a lost trade
    pause_won: int = 0

    def fracs(self, cost: float = COST_DEFAULT) -> Tuple[float, float, float, float]:
        """(tp, sl, arm, give) as price fractions. tp 0 = trailing only."""
        base = cost * (1 + self.step)
        sl = max(MIN_SL, base * self.sl_ratio)
        has_tp, a, g, ratio = trail_params(self.trail)
        arm = give = 0.0
        if ratio:
            arm = max(base * a, cost / (1 - ratio))  # an armed trail never books a loss
        elif a > 0:
            give = max(cost * 0.67, base * g)
            arm = max(base * a, give + cost)
        return (base if has_tp else 0.0), sl, arm, give

    def ratio(self) -> float:
        """Dynamic trailing ratio, 0 = fixed gap."""
        return trail_params(self.trail)[3]

    @property
    def id(self) -> str:
        return f"s{self.step}:r{self.sl_ratio:.1f}:{self.trail}:h{self.hold_min}"

    @staticmethod
    def parse(text: str) -> "ExitSpec":
        s, r, t, h = text.split(":")
        return ExitSpec(int(s[1:]), float(r[1:]), t, int(h[1:]))


def hold_minutes(lane: int, step: int) -> int:
    """Long enough for the target to be reachable on that lane."""
    return int(min(2880, max(60, lane * 32, step * 40)))


def exit_grid(lane: int, steps: Sequence[int] = STEPS_DEFAULT, ratios: Sequence[float] = SL_RATIOS_DEFAULT,
              trails: Sequence[str] = tuple(TRAILS), min_step: int = 1) -> List[ExitSpec]:
    return [ExitSpec(s, r, t, hold_minutes(lane, s))
            for s in steps if s >= min_step for r in ratios for t in trails]


def _cfg_array(specs: Sequence[ExitSpec], cost: float):
    arr = (_ExitCfg * len(specs))()
    for i, sp in enumerate(specs):
        tp, sl, arm, give = sp.fracs(cost)
        arr[i] = _ExitCfg(tp, sl, arm, give, cost, sp.hold_min, sp.pause_lost, sp.pause_won, 0, sp.ratio(), DYNAMIC_STEP)
    return arr


def simulate(bars: Bars, idx: np.ndarray, dirs: np.ndarray, specs: Sequence[ExitSpec],
             cost: float = COST_DEFAULT, cooldown: int = 2, wait: int = 0) -> np.ndarray:
    """Independent tape per exit config, one open position per config."""
    if len(idx) == 0 or len(specs) == 0 or len(bars) < 2:
        return np.zeros(0, dtype=TRADE_DTYPE)
    cfg = _cfg_array(specs, cost)
    idx = np.ascontiguousarray(idx, dtype=np.int32)
    dirs = np.ascontiguousarray(dirs, dtype=np.int8)
    cap = max(1024, len(idx) * len(specs))
    out = np.empty(cap, dtype=TRADE_DTYPE)
    got = lib().simulate(len(bars), bars.o, bars.h, bars.l, bars.c, len(idx), idx, dirs,
                         len(specs), cfg, cooldown, wait, out, cap)
    if got < 0:
        raise RuntimeError("trade buffer overflow")
    return out[:got].copy()


def exit_step(direction: int, entry: float, stop: float, tp: float, arm: float, give: float,
              peak: float, high: float, low: float, ratio: float = 0.0,
              anchor: float = 0.0) -> Tuple[Optional[str], float, float, float]:
    """One closed bar of the live exit, identical to the kernel.

    Returns (reason or None, new stop, new peak, anchor). ratio > 0 is dynamic trailing: the gap is
    ratio x (peak - entry); anchor is the peak it was last calculated at.
    """
    if direction > 0:
        if low <= stop:
            return "sl", stop, peak, anchor
        if tp > 0 and high >= tp:
            return "tp", stop, peak, anchor
        peak = max(peak, high)
    else:
        if high >= stop:
            return "sl", stop, peak, anchor
        if tp > 0 and low <= tp:
            return "tp", stop, peak, anchor
        peak = min(peak, low)
    if arm > 0 and (peak - entry) * direction >= arm * entry:
        gap, recalc = give * entry, True
        if ratio > 0:
            recalc = not anchor or ((peak - anchor) * direction
                                    >= DYNAMIC_STEP * ratio * (anchor - entry) * direction - entry * 1e-12)
            gap = ratio * (peak - entry) * direction
            if recalc:
                anchor = peak
        ts = peak - direction * gap
        if recalc and (ts - stop) * direction > 0:
            stop = ts
    return None, stop, peak, anchor


# ---------------------------------------------------------------- evaluation


def cts_ratio(net_avg: float, cost: float = COST_DEFAULT) -> float:
    """CTS PF coordinate: 1.00 = break even, +0.10 per cost unit of net per trade."""
    return 1.0 + (net_avg / cost) * 0.10


def classic_pf(net: np.ndarray) -> float:
    gp = float(net[net > 0].sum())
    gl = float(-net[net < 0].sum())
    return gp / gl if gl > 0 else (99.0 if gp > 0 else 0.0)
