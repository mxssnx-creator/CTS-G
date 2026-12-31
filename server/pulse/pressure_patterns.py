"""Finite-volume reversals and efficient trend pullbacks on closed candles."""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

NAMES = ("money-reclaim", "efficient-retest", "exhaustion")


def pressure(t, o, h, low, c, v, n):
    if n < 4:
        raise ValueError("need four changes")
    out = {name: np.zeros(len(c), np.int8) for name in NAMES}
    if len(c) <= n + 1:
        return out
    o, h, low, c, v = (np.asarray(a, float) for a in (o, h, low, c, v))
    typical = (h + low + c) / 3
    change = np.diff(typical)
    flow = typical[1:] * v[1:]

    def total(a):
        return sliding_window_view(a, n).sum(1)

    up = total(np.where(change > 0, flow, 0))
    down = total(np.where(change < 0, flow, 0))
    mfi = np.divide(
        100 * up, up + down, out=np.full_like(up, 50.0), where=up + down > 0
    )
    # Previous n changes only. Current candle confirms the trigger.
    distance = total(abs(np.diff(c)))[:-1]
    er = (c[n:-1] - c[: -n - 1]) / distance.clip(1e-12)
    prev = mfi[:-1]
    now = mfi[1:]
    s = slice(n + 1, None)
    width = h[s] - low[s]
    pos = (c[s] - low[s]) / width.clip(1e-12)
    volume = total(v[1:])[:-1] / n
    active = (v[s] > volume) & (volume > 0) & (width > 0)
    higher = (pos > 0.65) & (c[s] > o[s]) & (c[s] > c[n:-1])
    lower = (pos < 0.35) & (c[s] < o[s]) & (c[s] < c[n:-1])

    def mark(name, buy, sell):
        out[name][s] = active * (buy.astype(np.int8) - sell.astype(np.int8))

    mark(
        "money-reclaim",
        higher & (prev < 25) & (now >= 25),
        lower & (prev > 75) & (now <= 75),
    )
    mark(
        "efficient-retest",
        higher & (er > 0.35) & (low[s] < low[n:-1]) & (now > 55),
        lower & (er < -0.35) & (h[s] > h[n:-1]) & (now < 45),
    )
    mark(
        "exhaustion",
        higher & (er < -0.4) & (prev < 30) & (low[s] < low[n:-1]),
        lower & (er > 0.4) & (prev > 70) & (h[s] > h[n:-1]),
    )
    return out
