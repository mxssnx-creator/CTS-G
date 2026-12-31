"""Finite-window intraday signals. No recursive state or unfinished candles."""

import numpy as np

NAMES = (
    "pressure-return",
    "channel-failure",
    "shock-retreat",
    "range-drive",
    "rsi-reclaim",
    "dry-retest",
    "wick-continuation",
    "flow-consensus",
)


def regimes(t, o, h, low, c, volume, n):
    if n < 4:
        raise ValueError("need at least four bars")
    result = {name: np.zeros(len(c), np.int8) for name in NAMES}
    if len(c) <= n:
        return result
    o, h, low, c, volume = (np.asarray(x, dtype=float) for x in (o, h, low, c, volume))

    def prior(x):
        return np.lib.stride_tricks.sliding_window_view(x[:-1], n)

    def signed(long, short):
        return long.astype(np.int8) - short.astype(np.int8)

    width = np.maximum(h - low, 1e-12)
    avg = prior(width).mean(axis=1)
    top, bottom = prior(h).max(axis=1), prior(low).min(axis=1)
    before = prior(c)
    mid = before.mean(axis=1)
    delta = np.diff(before, axis=1)
    direction = delta.sum(axis=1) / np.maximum(np.abs(delta).sum(axis=1), 1e-12)
    # Signed efficiency equals (simple-window RSI - 50) / 50.
    prev = before[:, -1]
    pressure = (2 * c - h - low) / width
    flow = prior(pressure * volume).sum(axis=1) / np.maximum(prior(volume).sum(axis=1), 1e-12)
    v = prior(volume).mean(axis=1)
    x, y, a, b, q, p, w = (z[n:] for z in (c, o, h, low, volume, pressure, width))
    up, down = (p > 0.35) & (x > y), (p < -0.35) & (x < y)
    trend = signed(direction > 0.24, direction < -0.24)
    fade = signed((b < bottom) & (x > bottom) & up, (a > top) & (x < top) & down)
    reclaim = signed((prev < mid) & (x >= mid) & up, (prev > mid) & (x <= mid) & down)
    active = (q >= v) & (w < 2.5 * avg)
    push = signed((x > top) & up & (flow > 0), (x < bottom) & down & (flow < 0))
    reset = signed((direction < -0.42) & (x > prev) & up, (direction > 0.42) & (x < prev) & down)
    pull = signed(
        (trend > 0) & (b < mid + 0.25 * avg) & up, (trend < 0) & (a > mid - 0.25 * avg) & down
    )
    wick = signed((y - b > 0.4 * w) & up & (flow > 0.08), (a - y > 0.4 * w) & down & (flow < -0.08))
    vote = reset + fade + reclaim + wick + push + pull
    for name, state in zip(
        NAMES,
        (
            reclaim * (reclaim * flow > 0.06),
            fade * (q > 0.6 * v),
            reset * (q > 1.8 * v) * (w > 1.2 * avg),
            push * active,
            reset * (w > 0.65 * avg) * (q < 1.4 * v),
            pull * (q < v),
            wick * (trend == wick),
            signed(vote >= 2, vote <= -2),
        ),
    ):
        result[name][n:] = state * (v > 0) * (q > 0) * (top > bottom)
    return result
