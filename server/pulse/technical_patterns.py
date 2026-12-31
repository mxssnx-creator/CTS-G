"""Completed-bar Wilder indicators and independent, signed setup states."""

import numpy as np

NAMES = (
    "rsi-extreme",
    "rsi-reset",
    "rsi-trend",
    "rsi-diverge",
    "rsi-mid",
    "rsi-fast",
    "rsi-pair",
    "rsi-sar",
    "rsi-adx",
    "rsi-range",
    "rsi-band",
    "sar-fast",
    "sar-slow",
    "sar-trend",
    "sar-reset",
    "sar-adx",
    "adx-start",
    "adx-cross",
    "adx-fade",
    "adx-pull",
    "trend-stack",
    "trend-turn",
    "trend-retest",
    "band-break",
    "volume-turn",
    "triple-vote",
)
PERIODS = (5, 7, 9, 12, 14, 21)


def average(x, n, alpha=None):
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1] = x[:n].mean()
        for i in range(n, len(x)):
            out[i] = out[i - 1] + (alpha or 1 / n) * (x[i] - out[i - 1])
    return out


def rsi(c, n):
    d = np.diff(c)
    gain = average(d.clip(0), n)
    loss = average((-d).clip(0), n)
    return np.r_[
        np.nan,
        np.divide(
            100 * gain,
            gain + loss,
            out=np.full_like(gain, 50.0),
            where=(gain + loss) != 0,
        ),
    ]


def sar(h, l, c, step, cap):
    out = np.zeros(len(c), np.int8)
    if len(c) < 2:
        return out
    side = 1 if c[1] >= c[0] else -1
    point, peak = (min(l[:2]), max(h[:2])) if side == 1 else (max(h[:2]), min(l[:2]))
    acc = step
    out[1] = side
    for i in range(2, len(c)):
        point += acc * (peak - point)
        point = (
            min(point, l[i - 1], l[i - 2])
            if side == 1
            else max(point, h[i - 1], h[i - 2])
        )
        if (side == 1 and l[i] < point) or (side == -1 and h[i] > point):
            side = -side
            point, peak, acc = peak, h[i] if side == 1 else l[i], step
        elif (side == 1 and h[i] > peak) or (side == -1 and l[i] < peak):
            peak = h[i] if side == 1 else l[i]
            acc = min(cap, acc + step)
        out[i] = side
    return out


def technical(t, o, h, l, c, v, n):
    if n not in PERIODS:
        raise ValueError("unsupported technical period")
    if len(c) <= 2 * n:
        return {k: np.zeros(len(c), np.int8) for k in NAMES}

    def prev(x):
        return np.r_[x[0], x[:-1]]

    def sign(a, b):
        return a.astype(np.int8) - b.astype(np.int8)

    def cross(x, a, b):
        return sign((prev(x) < a) & (x >= a), (prev(x) > b) & (x <= b))

    r = rsi(c, n)
    quick = rsi(c, max(2, n // 2))
    slow = rsi(c, 2 * n)
    up, down = np.diff(h), -np.diff(l)
    pos = average(np.where((up > down) & (up > 0), up, 0), n)
    neg = average(np.where((down > up) & (down > 0), down, 0), n)
    # The common Wilder true-range divisor cancels in DX and DI comparisons.
    dx = np.divide(
        100 * abs(pos - neg), pos + neg, out=np.zeros_like(pos), where=(pos + neg) > 0
    )
    adx = np.r_[np.full(n, np.nan), average(dx[n - 1 :], n)]
    di = np.r_[0, np.sign(pos - neg)]
    fast = sar(h, l, c, 0.04, 0.3)
    safe = sar(h, l, c, 0.01, 0.15)
    trend = np.sign(average(c, n, 2 / (n + 1)) - average(c, 2 * n, 2 / (2 * n + 1)))
    prior = np.lib.stride_tricks.sliding_window_view(c[:-1], n)
    pad = lambda x: np.r_[np.full(n, np.nan), x]
    hi, lo = pad(prior.max(1)), pad(prior.min(1))
    mean, dev = pad(prior.mean(1)), pad(prior.std(1))
    lower, upper = mean - 2 * dev, mean + 2 * dev
    loud = v > 1.5 * prev(average(v, n))
    strong = adx >= 25
    rising = adx > prev(adx)
    reset = cross(r, 40, 60)
    flip = fast * (fast != prev(fast))
    change = np.sign(c - prev(c))
    wick = sign((l < lo) & (c > lo), (h > hi) & (c < hi))
    aligned = (trend == di) & (di == fast)
    raw = [
        cross(r, 25, 75),
        cross(r, 30, 70),
        reset * (trend == reset),
        sign(
            ((l < lo) & (r > prev(r)) & (prev(r) < 35)),
            (h > hi) & (r < prev(r)) & (prev(r) > 65),
        ),
        cross(r, 50, 50) * (di == trend),
        cross(quick, 20, 80) * (slow > 35) * (slow < 65),
        cross(quick - r, 0, 0) * (abs(r - 50) > 12),
        reset * (reset == safe),
        cross(r, 45, 55) * strong * (trend == di),
        cross(r, 35, 65) * (adx < 20),
        sign(
            (l < lower) & (c >= lower) & (r < 40), (h > upper) & (c <= upper) & (r > 60)
        ),
        flip,
        safe * (safe != prev(safe)),
        flip * (trend == flip),
        flip * (flip * (r - 50) < 0),
        flip * strong * (flip == di),
        di * (prev(adx) < 22) * (adx >= 22),
        di * (di != prev(di)) * strong,
        -di * (adx > 35) * ~rising * (change != di),
        di * strong * (di == trend) * (change != di) * loud,
        trend * aligned * rising * (change == trend),
        trend * (trend != prev(trend)) * (fast == trend),
        wick * (wick == trend) * strong,
        sign(c > upper, c < lower) * rising * loud,
        wick * loud * (wick * (r - 50) < 0),
        trend * aligned * strong * (reset == trend),
    ]
    return {
        k: np.where(
            (np.arange(len(c)) >= 2 * n) & np.isfinite(x) & (v > 0), x, 0
        ).astype(np.int8)
        for k, x in zip(NAMES, raw, strict=True)
    }
