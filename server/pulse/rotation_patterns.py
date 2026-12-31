"""Finite-window stochastic and directional-movement combinations."""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

NAMES = ("stoch-reset", "direction-retest", "quiet-break", "range-divergence")


def rotation(t, o, h, low, c, v, n):
    if n < 4:
        raise ValueError("need four prior observations")
    result = {k: np.zeros(len(c), np.int8) for k in NAMES}
    if len(c) <= n:
        return result
    h, low, c, v = map(lambda x: np.asarray(x, float), (h, low, c, v))

    def prior(a):
        return sliding_window_view(a[:-1], n)

    high, floor = prior(h).max(1), prior(low).min(1)
    span = high - floor
    k = (c[n:] - floor) / span.clip(1e-12)
    prev = (c[n - 1 : -1] - floor) / span.clip(1e-12)
    # Finite sums of Wilder directional movement, not recursive ADX.
    up, down = np.diff(h, prepend=h[0]), -np.diff(low, prepend=low[0])
    positive = prior(np.where((up > down) & (up > 0), up, 0)).sum(1)
    negative = prior(np.where((down > up) & (down > 0), down, 0)).sum(1)
    di = (positive - negative) / (positive + negative).clip(1e-12)
    width = prior(h - low).mean(1)
    active = (span > 0) & (v[n:] > 0) & (v[n:] >= 0.7 * prior(v).mean(1))
    rising = c[n:] > c[n - 1 : -1]
    falling = c[n:] < c[n - 1 : -1]

    def mark(name, a, b):
        result[name][n:] = active * (a.astype(np.int8) - b.astype(np.int8))

    mark(
        "stoch-reset",
        (prev < 0.2) & (k >= 0.2) & (abs(di) < 0.4),
        (prev > 0.8) & (k <= 0.8) & (abs(di) < 0.4),
    )
    mark(
        "direction-retest",
        (di > 0.35) & (prev < 0.55) & (k > 0.55) & rising,
        (di < -0.35) & (prev > 0.45) & (k < 0.45) & falling,
    )
    mark(
        "quiet-break",
        (di > 0.2) & (k > 1) & (span < 3 * width),
        (di < -0.2) & (k < 0) & (span < 3 * width),
    )
    mark(
        "range-divergence",
        (low[n:] < floor) & (k > 0.15) & rising & (di > -0.5),
        (h[n:] > high) & (k < 0.85) & falling & (di < 0.5),
    )
    return result
