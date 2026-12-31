"""Causal OHLCV signals. All rolling baselines exclude the current bar."""

import numpy as np

NAMES = (
    "vwap-reclaim",
    "wick-reject",
    "pressure-break",
    "quiet-coil",
    "drift-pullback",
    "panic-reclaim",
    "range-turn",
    "thin-failure",
    "vote",
    "quiet-vote",
)


def flow(t, o, h, l, c, v, n):
    if n < 3:
        raise ValueError("window must be at least three bars")
    out = {k: np.zeros(len(c), np.int8) for k in NAMES}
    if len(c) <= n:
        return out
    o, h, l, c, v = (np.asarray(a, dtype=float) for a in (o, h, l, c, v))

    def prior(a):
        return np.lib.stride_tricks.sliding_window_view(a[:-1], n)

    def mean(a):
        return prior(a).mean(axis=1)

    def side(up, down):
        return up.astype(np.int8) - down.astype(np.int8)

    sl = slice(n, None)
    high, low = prior(h).max(1), prior(l).min(1)
    volume = mean(v)
    fair = mean(v * (h + l + c) / 3) / np.maximum(volume, 1e-14)
    width = np.maximum(h - l, c * 1e-10)
    pressure = (2 * c - h - l) / width
    atr = mean(width)
    distance = np.maximum(mean(np.abs(np.diff(c, prepend=c[0]))) * n, 1e-12)
    efficiency = (c[n - 1 : -1] - c[:-n]) / distance
    prev = c[n - 1 : -1]
    x, y, a, b, q, p, w = c[sl], o[sl], h[sl], l[sl], v[sl], pressure[sl], width[sl]
    busy = q > 1.3 * volume
    quiet = np.abs(efficiency) < 0.23
    up = (p > 0.45) & (x > y)
    dn = (p < -0.45) & (x < y)
    reclaim = side((prev <= fair) & (x > fair) & up, (prev >= fair) & (x < fair) & dn)
    reject = side(
        (b < low) & (x > low) & (p > 0.25), (a > high) & (x < high) & (p < -0.25)
    )
    breakout = side((x > high) & up, (x < low) & dn)
    pull = side(
        (efficiency > 0.28) & (b <= fair) & up, (efficiency < -0.28) & (a >= fair) & dn
    )
    turn = side((x < fair - 0.55 * atr) & up, (x > fair + 0.55 * atr) & dn)
    vote = reject + turn + reclaim + pull + side(up & busy, dn & busy)
    states = [
        reclaim * (q > volume),
        reject * (w > atr),
        breakout * busy,
        breakout * quiet * (w > 1.2 * atr),
        pull,
        reject * busy * (w > 1.5 * atr),
        turn * quiet,
        -breakout * (q < 0.8 * volume),
        side(vote >= 2, vote <= -2),
        side(vote >= 2, vote <= -2) * quiet,
    ]
    for name, state in zip(NAMES, states):
        out[name][sl] = state * (q > 0) * (volume > 0)
    return out
