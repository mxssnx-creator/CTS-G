"""Finite, close-aligned trend and reversal states relative to BTC."""

import numpy as np

NAMES = (
    "trend-resume",
    "late-push",
    "relative-drive",
    "relative-snap",
    "drawdown-turn",
    "quiet-break",
    "split-trend",
    "failed-drive",
    "trend-vote",
    "reverse-vote",
)
REFERENCE = "BTC-USDT"


def trends(bars, columns, anchor, minutes, n):
    t, o, h, low, c, volume, at = columns
    if n < 6 or minutes < 2:
        raise ValueError(
            "trend windows require at least six complete multi-minute bars"
        )
    out = {k: np.zeros(len(c), np.int8) for k in NAMES}
    if len(c) <= n:
        return out
    if anchor is None or not np.array_equal(anchor.t, bars.t):
        raise ValueError("trend requires aligned BTC-USDT minute closes")
    if np.any(np.diff(bars.t) != 60000):
        raise ValueError("incomplete minute history")

    def history(z):
        return np.lib.stride_tricks.sliding_window_view(z[:-1], n)

    def sign(a, b):
        return a.astype(np.int8) - b.astype(np.int8)

    o, h, low, c, v, btc = (
        np.asarray(z, dtype=float) for z in (o, h, low, c, volume, anchor.c[at])
    )
    prev = history(c)
    diff = np.diff(prev, axis=1)
    span = np.maximum(1e-12, history(h - low).mean(1))
    path = np.abs(diff).sum(1)
    trend = diff.sum(1) / np.maximum(path, 1e-12)
    lead = prev[:, n // 2] - prev[:, 0]
    middle = prev[:, -1] - prev[:, n // 2]
    base = prev[:, -1]
    hi, lo = history(h).max(1), history(low).min(1)
    x, y, a, b, q = (z[n:] for z in (c, o, h, low, v))
    last = at[n:]
    tail = (x - bars.o[last]) / span
    late = bars.v[last] * minutes / np.maximum(q, 1e-12)
    strength = q / np.maximum(history(v).mean(1), 1e-12)
    rank = (x - b) / np.maximum(a - b, 1e-12)
    turn = sign(
        (x > base) & (rank > 0.65) & (tail > 0.05),
        (x < base) & (rank < 0.35) & (tail < -0.05),
    )
    push = sign((trend > 0.28) & (x > y), (trend < -0.28) & (x < y))
    gain = x / prev[:, 0] - 1
    market = btc[n:] / btc[:-n] - 1
    relative = (gain - market) * base / span
    draw = (hi - base) / span
    rally = (base - lo) / span
    pull = sign(
        (lead > span) & (middle < 0) & (x > y), (lead < -span) & (middle > 0) & (x < y)
    )
    recovery = sign(
        (draw > 2) & (diff[:, -1] < 0) & (turn > 0),
        (rally > 2) & (diff[:, -1] > 0) & (turn < 0),
    )
    false_break = sign(
        (b < lo) & (x > lo) & (rank > 0.65), (a > hi) & (x < hi) & (rank < 0.35)
    )
    continuation = sign(
        (lead > 0) & (middle > 0) & (turn > 0), (lead < 0) & (middle < 0) & (turn < 0)
    )
    drive = turn * (turn * relative > 1.3) * (turn * market > 0)
    snap = turn * (turn * relative < -1.5) * (turn * (btc[n:] - btc[n - 1 : -1]) > 0)
    active = (late > 1.3) & (strength > 0.8)
    vote = push + continuation + drive + pull
    rev = recovery + false_break + snap + pull
    values = (
        pull * (pull == turn),
        push * active * (turn == push),
        drive,
        snap,
        recovery * (strength > 1.1),
        sign(x > hi, x < lo)
        * (strength > 1.3)
        * (history(h - low)[:, -2:].mean(1) < 0.7 * span),
        continuation * (strength > 0.9) * (np.abs(trend) > 0.28),
        false_break * (late > 1.1),
        sign(vote >= 3, vote <= -3),
        sign(rev >= 2, rev <= -2),
    )
    liquid = (q > 0) & (hi > lo) & (path > 0)
    for k, value in zip(NAMES, values):
        out[k][n:] = value * liquid
    return out
