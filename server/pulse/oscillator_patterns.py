"""Finite-volume oscillators, channel rejection and momentum transitions.

Every calculation at row i uses only completed candles through row i.
CCI uses a finite mean absolute deviation. The channel is a finite
ATR-like range around a weighted center; it is not exponential Keltner.
"""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

BASE_NAMES = ("cci-return", "cci-trend", "mfi-return", "atr-retest")
EXTENDED_NAMES = (
    "cci-slope-return",
    "mfi-slope-return",
    "vwap-reclaim",
    "efficiency-pull",
)
NAMES = BASE_NAMES + EXTENDED_NAMES


def oscillators(t, o, h, low, c, v, n):
    if n < 4:
        raise ValueError("need four candles")
    h, low, c, v = map(lambda a: np.asarray(a, float), (h, low, c, v))
    out = {k: np.zeros(len(c), np.int8) for k in NAMES}
    if len(c) <= n:
        return out
    typical = (h + low + c) / 3
    windows = sliding_window_view(typical, n)
    mean = windows.mean(1)
    mad = np.abs(windows - mean[:, None]).mean(1)
    cci = (typical[n - 1 :] - mean) / (0.015 * mad).clip(1e-12)
    change = np.diff(typical, prepend=typical[0])
    flow = typical * v
    pos = sliding_window_view(np.where(change > 0, flow, 0), n).sum(1)
    neg = sliding_window_view(np.where(change < 0, flow, 0), n).sum(1)
    mfi = np.divide(
        100 * pos, pos + neg, out=np.full_like(pos, 50), where=(pos + neg) > 0
    )
    prior = c[:-1]
    tr = np.maximum.reduce(
        (h[1:] - low[1:], np.abs(h[1:] - prior), np.abs(low[1:] - prior))
    )
    width = sliding_window_view(np.r_[h[0] - low[0], tr][:-1], n).mean(1)
    weights = np.arange(1.0, n + 1)
    center = (windows[:-1] @ weights) / weights.sum()
    z = (c[n:] - center) / width.clip(1e-12)
    previous = (c[n - 1 : -1] - center) / width.clip(1e-12)
    trend = (mean[1:] - mean[:-1]) / width.clip(1e-12)
    active = (
        (width > 0)
        & (v[n:] > 0)
        & (v[n:] >= 0.6 * sliding_window_view(v[:-1], n).mean(1))
    )
    rising = c[n:] > c[n - 1 : -1]
    falling = c[n:] < c[n - 1 : -1]

    def mark(name, up, down):
        out[name][n:] = active * (up.astype(np.int8) - down.astype(np.int8))

    a, b = cci[:-1], cci[1:]
    mark(
        "cci-return",
        (a < -100) & (b >= -100) & rising,
        (a > 100) & (b <= 100) & falling,
    )
    mark(
        "cci-trend",
        (a < 0) & (b >= 0) & (trend > 0.08),
        (a > 0) & (b <= 0) & (trend < -0.08),
    )
    a, b = mfi[:-1], mfi[1:]
    mark("mfi-return", (a < 30) & (b >= 30) & rising, (a > 70) & (b <= 70) & falling)
    mark(
        "atr-retest",
        (previous < -1.5) & (z >= -1.5) & rising,
        (previous > 1.5) & (z <= 1.5) & falling,
    )
    history = sliding_window_view(c[:-1], n)
    direction = (history[:, -1] - history[:, 0]) / width.clip(1e-12)
    path = np.abs(np.diff(history, axis=1)).sum(1)
    efficiency = (history[:, -1] - history[:, 0]) / path.clip(1e-12)
    a, b = cci[:-1], cci[1:]
    mark(
        "cci-slope-return",
        (a < -75) & (b >= -75) & (direction > 0.7) & rising,
        (a > 75) & (b <= 75) & (direction < -0.7) & falling,
    )
    a, b = mfi[:-1], mfi[1:]
    mark(
        "mfi-slope-return",
        (a < 40) & (b >= 40) & (direction > 0.5) & rising,
        (a > 60) & (b <= 60) & (direction < -0.5) & falling,
    )
    vw = sliding_window_view(v[:-1], n)
    vwap = (windows[:-1] * vw).sum(1) / vw.sum(1).clip(1e-12)
    mark(
        "vwap-reclaim",
        (c[n - 1 : -1] < vwap) & (c[n:] > vwap) & (direction > 0.6),
        (c[n - 1 : -1] > vwap) & (c[n:] < vwap) & (direction < -0.6),
    )
    mark(
        "efficiency-pull",
        (efficiency > 0.35) & (c[n - 1 : -1] < history[:, -2]) & rising,
        (efficiency < -0.35) & (c[n - 1 : -1] > history[:, -2]) & falling,
    )
    return out
