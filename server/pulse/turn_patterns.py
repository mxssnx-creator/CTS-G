"""Price extremes and their recency, evaluated on completed bars."""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

NAMES = (
    "range-return",
    "trend-reentry",
    "failed-extension",
    "volume-climax",
    "deep-sweep",
    "dry-rejection",
)


def turns(t, o, h, low, c, v, n):
    if n < 4:
        raise ValueError("need four prior observations")
    result = {name: np.zeros(len(c), np.int8) for name in NAMES}
    if len(c) <= n:
        return result
    h, low, c, v = (np.asarray(a, float) for a in (h, low, c, v))

    def prior(x):
        return sliding_window_view(x[:-1], n)

    highs, lows = prior(h), prior(low)
    high, floor = highs.max(1), lows.min(1)
    # Reverse before argmax so repeated extremes use the latest timestamp.
    age_hi = highs[:, ::-1].argmax(1)
    age_lo = lows[:, ::-1].argmin(1)
    trend = (age_lo - age_hi) / (n - 1)
    span = high - floor
    last = (c[n - 1 : -1] - floor) / span.clip(1e-12)
    here = (c[n:] - floor) / span.clip(1e-12)
    valid = (span > 0) & (v[n:] > 0) & (v[n:] >= prior(v).mean(1) * 0.8)

    def mark(name, buy, sell):
        result[name][n:] = valid * (buy.astype(np.int8) - sell.astype(np.int8))

    mark(
        "range-return",
        (last < 0.2) & (here >= 0.2) & (trend < -0.35),
        (last > 0.8) & (here <= 0.8) & (trend > 0.35),
    )
    mark(
        "trend-reentry",
        (trend > 0.5) & (last < 0.65) & (here >= 0.65),
        (trend < -0.5) & (last > 0.35) & (here <= 0.35),
    )
    mark(
        "failed-extension",
        (low[n:] < floor) & (here > 0.15) & (here > last) & (age_lo <= 2),
        (h[n:] > high) & (here < 0.85) & (here < last) & (age_hi <= 2),
    )
    avg = prior(h - low).mean(1)
    width = h[n:] - low[n:]
    surge = (v[n:] > 2 * prior(v).mean(1)) & (width > 1.5 * avg)
    mark(
        "volume-climax",
        surge & (last < 0.15) & (here > last) & (trend < -0.4),
        surge & (last > 0.85) & (here < last) & (trend > 0.4),
    )
    mark(
        "deep-sweep",
        (low[n:] < floor - 0.3 * avg) & (here > 0.05) & (trend < 0),
        (h[n:] > high + 0.3 * avg) & (here < 0.95) & (trend > 0),
    )
    dry = (v[n:] < 1.2 * prior(v).mean(1)) & (width > avg)
    mark(
        "dry-rejection",
        dry & (low[n:] < floor) & (here > 0.10) & (age_lo < 4),
        dry & (h[n:] > high) & (here < 0.90) & (age_hi < 4),
    )
    return result
