"""Prior-window channels adapted from CTS-C, CTS-A-O and CTS-S."""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from technical_patterns import average

NAMES = (
    "keltner-reset",
    "keltner-drive",
    "volume-cross",
    "vwap-turn",
    "buffer-break",
    "channel-reclaim",
    "flow-trend",
)


def channels(t, o, h, low, c, v, n):
    if n < 3:
        raise ValueError("short channel")
    result = {k: np.zeros(len(c), np.int8) for k in NAMES}
    if len(c) <= n:
        return result
    h, low, c, v = (np.asarray(a, float) for a in (h, low, c, v))

    def prior(a):
        return sliding_window_view(a[:-1], n)

    previous = np.r_[c[0], c[:-1]]
    tr = np.maximum(h, previous) - np.minimum(low, previous)
    atr = prior(tr).mean(1)
    fast = average(c[:-1], n, 2 / (n + 1))[n - 1 :]
    high, floor = prior(h).max(1), prior(low).min(1)
    volume = prior(v).sum(1)
    mean = prior(v * (h + low + c) / 3).sum(1) / volume.clip(1e-12)
    flow = prior(v * (2 * c - h - low) / (h - low).clip(1e-12)).sum(1) / volume.clip(
        1e-12
    )
    recent, price = previous[n:], c[n:]
    rising = recent > c[:-n]
    falling = recent < c[:-n]
    valid = (volume > 0) & (atr > 0) & (v[n:] > 0)

    def mark(name, up, down):
        result[name][n:] = valid * (up.astype(np.int8) - down.astype(np.int8))

    mark(
        "keltner-reset",
        (recent < fast - atr) & (price >= fast - atr),
        (recent > fast + atr) & (price <= fast + atr),
    )
    mark(
        "keltner-drive",
        rising & (price > fast + 1.5 * atr),
        falling & (price < fast - 1.5 * atr),
    )
    active = v[n:] >= 1.5 * volume / n
    mark(
        "volume-cross",
        active & (recent <= mean) & (price > mean),
        active & (recent >= mean) & (price < mean),
    )
    mark(
        "vwap-turn",
        (recent < mean - atr) & (price > recent),
        (recent > mean + atr) & (price < recent),
    )
    mark(
        "buffer-break",
        rising & (price > high + 0.1 * atr),
        falling & (price < floor - 0.1 * atr),
    )
    mark(
        "channel-reclaim",
        rising & (low[n:] < floor) & (price > floor + 0.15 * atr) & (price > recent),
        falling & (h[n:] > high) & (price < high - 0.15 * atr) & (price < recent),
    )
    mark(
        "flow-trend",
        rising & (flow > 0.1) & (price > mean),
        falling & (flow < -0.1) & (price < mean),
    )
    return result
