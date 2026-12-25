#!/usr/bin/env python3
"""Indications of branch Stable-02-01-03# (indication_ao.py, themselves ported
from CTS-A-O), vectorised over a lane for the shared strategy core. Same rules
at range 14; the lanes supply the timeframes. Causal: bar i uses bars <= i."""
from __future__ import annotations

import ctypes
from typing import Callable, Dict

import numpy as np

import strategy_core as sc

_READY = False


def _lib():
    global _READY
    k = sc.lib()
    if not _READY:
        f64 = np.ctypeslib.ndpointer(np.float64, flags="C_CONTIGUOUS")
        i8 = np.ctypeslib.ndpointer(np.int8, flags="C_CONTIGUOUS")
        n, d = ctypes.c_int32, ctypes.c_double
        k.laguerre.argtypes = [n, f64, d, f64]
        k.supertrend.argtypes = [n, f64, f64, f64, f64, d, i8, f64]
        k.frama.argtypes = [n, f64, f64, f64, n, f64]
        k.klinger_vf.argtypes = [n, f64, f64, f64, f64, f64]
        _READY = True
    return k


def _a(x) -> np.ndarray:
    return np.ascontiguousarray(x, dtype=np.float64)


def _ema(x: np.ndarray, p: int) -> np.ndarray:
    out = np.empty(len(x))
    sc.lib().ema(len(x), _a(x), p, out)
    return out


def _prev(x: np.ndarray, k: int = 1) -> np.ndarray:
    return np.concatenate([x[:k], x[:-k]]) if len(x) > k else x.copy()


def _rsum(x: np.ndarray, p: int) -> np.ndarray:
    cs = np.concatenate([[0.0], np.cumsum(x)])
    out = np.full(len(x), np.nan)
    if len(x) >= p:
        out[p - 1:] = cs[p:] - cs[:-p]
    return out


def _window(x: np.ndarray, p: int, fn) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= p:
        out[p - 1:] = fn(np.lib.stride_tricks.sliding_window_view(x, p), axis=1)
    return out


def _starts(long: np.ndarray, short: np.ndarray, warm: int) -> np.ndarray:
    """A signal is the bar where the condition begins."""
    out = sc._sig(long, short)
    out[1:] = np.where(out[1:] != out[:-1], out[1:], 0)
    out[:warm] = 0
    return out


def adx(x: sc.Lane, p: int = 14):
    """(ADX, +DI - -DI), Wilder."""
    def run():
        up, dn = x.h - _prev(x.h), _prev(x.l) - x.l
        st = x.wilder(x.tr(), p)
        with np.errstate(divide="ignore", invalid="ignore"):
            pi = 100 * x.wilder(np.where((up > dn) & (up > 0), up, 0.0), p) / st
            mi = 100 * x.wilder(np.where((dn > up) & (dn > 0), dn, 0.0), p) / st
            dx = np.nan_to_num(100 * np.abs(pi - mi) / np.maximum(1e-12, pi + mi))
        return np.stack([x.wilder(dx, p), np.nan_to_num(pi - mi)])
    return x._c(f"adx{p}", run)


def laguerre(x: sc.Lane, n: int = 14) -> np.ndarray:
    r = np.empty(len(x))
    _lib().laguerre(len(x), _a(x.c), max(0.3, min(0.9, 1.0 - 2.0 / (n + 1.0))), r)
    return _starts(sc._cross_up(r, 0.2), sc._cross_down(r, 0.8), n + 6)


def ultimate(x: sc.Lane, n: int = 7) -> np.ndarray:
    pc = _prev(x.c)
    low = np.minimum(x.l, pc)
    bp, tr = x.c - low, np.maximum(x.h, pc) - low
    with np.errstate(divide="ignore", invalid="ignore"):
        a, b, d = (_rsum(bp, p) / _rsum(tr, p) for p in (n, 2 * n, 4 * n))
    uo = 100.0 * (4 * a + 2 * b + d) / 7.0
    p = _prev(uo)
    with np.errstate(invalid="ignore"):
        return _starts((p < 30) & (uo > p), (p > 70) & (uo < p), 4 * n + 3)


def klinger(x: sc.Lane, n: int = 14) -> np.ndarray:
    vf = np.empty(len(x))
    _lib().klinger_vf(len(x), _a(x.h), _a(x.l), _a(x.c), _a(x.v), vf)
    kvo = _ema(vf, n) - _ema(vf, 2 * n)
    sig = _ema(kvo, n)
    return _starts(sc._cross_up(kvo, sig) & (kvo > 0), sc._cross_down(kvo, sig) & (kvo < 0), 3 * n + 4)


def rvi(x: sc.Lane, n: int = 10) -> np.ndarray:
    def smooth(v):
        return v + 2 * _prev(v, 1) + 2 * _prev(v, 2) + _prev(v, 3)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.nan_to_num(_rsum(smooth(x.c - x.o), n) / _rsum(smooth(x.h - x.l), n))
    sig = smooth(r) / 6.0
    return _starts(sc._cross_up(r, sig) & (r > 0), sc._cross_down(r, sig) & (r < 0), n + 9)


def frama(x: sc.Lane, n: int = 14) -> np.ndarray:
    f = np.empty(len(x))
    _lib().frama(len(x), _a(x.h), _a(x.l), _a(x.c), n + n % 2, f)
    back, pc, pf = _prev(f, 3), _prev(x.c), _prev(f)
    return _starts((f > back) & (pc <= pf) & (x.c > f), (f < back) & (pc >= pf) & (x.c < f), n + 6)


def apz(x: sc.Lane, n: int = 14) -> np.ndarray:
    centre, spread = _ema(_ema(x.c, n), n), _ema(_ema(x.h - x.l, n), n)
    quiet = (adx(x)[0] < 25) & (spread > 0)
    pc = _prev(x.c)
    lo_p, up_p = _prev(centre) - 2 * _prev(spread), _prev(centre) + 2 * _prev(spread)
    return _starts(quiet & (pc <= lo_p) & (x.c > centre - 2 * spread), quiet & (pc >= up_p) & (x.c < centre + 2 * spread), 2 * n + 30)


def stpb(x: sc.Lane, n: int = 14) -> np.ndarray:
    d, line = np.empty(len(x), dtype=np.int8), np.empty(len(x))
    _lib().supertrend(len(x), _a(x.h), _a(x.l), _a(x.c), _a(x.atr(n)), 2.0, d, line)
    e = x.ema(9)
    pc, pe = _prev(x.c), _prev(e)
    same = np.concatenate([[False], d[1:] == d[:-1]]) if len(d) else np.zeros(0, bool)
    return _starts(same & (d == 1) & (x.c > line) & (pc <= pe) & (x.c > e),
                   same & (d == -1) & (x.c < line) & (pc >= pe) & (x.c < e), max(40, n + 12))


def cfltrend(x: sc.Lane, n: int = 14) -> np.ndarray:
    e = x.ema(n)
    macd = x.ema(12) - x.ema(26)
    hist = macd - _ema(macd, 9)
    a, di = adx(x)
    back = _prev(e, 3)
    return _starts((a >= 20) & (e > back) & (hist > 0) & (di > 0), (a >= 20) & (e < back) & (hist < 0) & (di < 0), 52)


def cflbrk(x: sc.Lane, n: int = 14) -> np.ndarray:
    hi, lo = x.highest(n), x.lowest(n)
    avg = _prev(_window(x.v, n, np.mean))
    rng = x.h - x.l
    with np.errstate(divide="ignore", invalid="ignore"):
        loc = np.where(rng > 0, (x.c - x.l) / rng, 0.5)
        loud = (rng > 0) & (x.v >= 1.5 * avg) & (avg > 0)
    return _starts(loud & (x.c > hi) & (loc >= 0.7), loud & (x.c < lo) & (loc <= 0.3), n + 2)


def htfpb(x: sc.Lane, n: int = 14) -> np.ndarray:
    """Pullback to EMA(n) inside the 4x trend (approximated on the same series
    with 4x periods, which needs no second candle grid)."""
    h8, h20, e = x.ema(32), x.ema(80), x.ema(n)
    up = (x.c > h20) & (h8 > h20)
    dn = (x.c < h20) & (h8 < h20)
    return _starts(up & (x.l <= e) & (x.c > e) & (x.c > x.o), dn & (x.h >= e) & (x.c < e) & (x.c < x.o), 96)


def _rank(v: np.ndarray, w: int) -> np.ndarray:
    out = np.full(len(v), np.nan)
    if len(v) >= w:
        s = np.lib.stride_tricks.sliding_window_view(v, w)
        out[w - 1:] = ((s < s[:, -1:]).sum(axis=1) + 0.5 * (s == s[:, -1:]).sum(axis=1)) / w
    return out


def volregime(x: sc.Lane, n: int = 14) -> np.ndarray:
    """High ATR rank: trade a break. Low rank: fade a 2-sigma stretch."""
    rank = _rank(x.atr(n), 100)
    mid, sd = x.sma(20), x.std(20)
    hi, lo = x.highest(n), x.lowest(n)
    with np.errstate(invalid="ignore"):
        long = ((rank >= 0.7) & (x.c > hi)) | ((rank <= 0.3) & (x.c < mid - 2 * sd))
        short = ((rank >= 0.7) & (x.c < lo)) | ((rank <= 0.3) & (x.c > mid + 2 * sd))
    return _starts(long, short, 130)


def compression(x: sc.Lane, n: int = 20) -> np.ndarray:
    """Bollinger width in its lowest fifth, then a close outside the band."""
    mid, sd = x.sma(n), x.std(n)
    with np.errstate(divide="ignore", invalid="ignore"):
        width = np.nan_to_num(sd / mid)
        tight = _prev(_rank(width, 100)) <= 0.2
        return _starts(tight & (x.c > mid + 2 * sd), tight & (x.c < mid - 2 * sd), 130)


# Micro: thin (very short, sensitive) settings for the TP steps 1..3
def rsi_thin(x: sc.Lane, p: int, low: float) -> np.ndarray:
    """RSI(p) back inside after an extreme."""
    r = x.rsi(p)
    pr = _prev(r)
    return _starts((pr < low) & (r >= low), (pr > 100 - low) & (r <= 100 - low), p * 3 + 2)


def psar_thin(x: sc.Lane, step: float, cap: float) -> np.ndarray:
    """A fast Parabolic SAR flips."""
    trend = np.zeros(len(x), dtype=np.int8)
    sc.lib().psar(len(x), np.ascontiguousarray(x.h), np.ascontiguousarray(x.l), step, cap, trend)
    prev = np.concatenate([trend[:1], trend[:-1]])
    out = np.where(trend != prev, np.sign(trend), 0).astype(np.int8)
    out[:20] = 0
    return out


def adx_thin(x: sc.Lane, p: int, low: float) -> np.ndarray:
    """The directional lines cross while a short ADX shows movement."""
    strength, spread = adx(x, p)
    ps = _prev(spread)
    return _starts((ps <= 0) & (spread > 0) & (strength >= low), (ps >= 0) & (spread < 0) & (strength >= low), p * 3 + 2)


MICRO = {
    "micro-rsi2": lambda x: rsi_thin(x, 2, 10.0),
    "micro-rsi3": lambda x: rsi_thin(x, 3, 20.0),
    "micro-psar-fast": lambda x: psar_thin(x, 0.05, 0.4),
    "micro-psar-mid": lambda x: psar_thin(x, 0.03, 0.3),
    "micro-adx5": lambda x: adx_thin(x, 5, 20.0),
    "micro-adx7": lambda x: adx_thin(x, 7, 15.0),
}

FAMILIES: Dict[str, Callable[[sc.Lane], np.ndarray]] = {
    "laguerre": laguerre, "ultimate": ultimate, "klinger": klinger, "rvi": rvi, "frama": frama, "apz": apz,
    "supertrend-pb": stpb, "confluence-trend": cfltrend, "confluence-break": cflbrk, "htf-pullback": htfpb,
    "vol-regime": volregime, "compression": compression,
}


FAMILIES.update(MICRO)
