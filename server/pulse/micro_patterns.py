"""Closed-bar combinations for short-distance exits. Positive states point up."""

import numpy as np

FAMILIES = (
    "sweep",
    "pressure",
    "absorb",
    "coil",
    "reclaim",
    "drift",
    "quiet-break",
    "exhaust",
    "quarter",
    "divergence",
    "vote",
    "pullback",
    "wick-trend",
    "late-break",
    "range-turn",
    "volume-cross",
    "failed-drive",
    "drift-turn",
    "squeeze",
    "quarter-wick",
    "slow-reclaim",
    "two-speed",
    "counterflow",
    "quiet-trend",
    "trend-absorb",
    "trend-snap",
    "retest",
    "volume-pivot",
    "tight-turn",
    "double-reject",
    "vwap-wick",
    "high-range",
    "opening-drive",
    "compression-reclaim",
    "wick-flow",
    "burst-turn",
)
# Low-range subset ported from Stable-23 and Stable-02-01-04#,
# server/pulse/indication_ao_lowrange.py. Same prior-only geometry.
FINE = (
    "lr-turn",
    "lr-reject",
    "lr-mid",
    "lr-break",
    "lr-compression",
    "lr-trend-turn",
    "lr-move-reject",
    "lr-active-mid",
    "lr-active-break",
    "lr-active-turn",
    "clock-retest",
    "clock-flow",
    "clock-turn",
    "thin-reclaim",
    "dry-sweep",
    "dry-turn",
    "turn-flow",
    "flow-release",
    "burst-failure",
    "refill",
    "capitulation",
    "tight-pivot",
    "flush-reclaim",
    "range-stall",
    "range-flip",
    "range-pulse",
)
# CTS-S desk research adaptations using CTS-G prior mean range for scale.
PORTS = (
    "kn-momentum",
    "c-donchian",
    "ao-confirmed",
    "s-inside",
    "s-forecast",
    "s-reentry",
    "s-failure",
)
FAMILIES += FINE + PORTS
WINDOWS = (6, 12, 24)


def patterns(t, o, h, low, c, v, n):
    """Prior windows exclude the current bar. All prices and volumes are OHLCV."""
    if len(c) <= n:
        return {key: np.zeros(len(c), np.int8) for key in FAMILIES}

    def history(x):
        return np.lib.stride_tricks.sliding_window_view(x[:-1], n)

    high, floor = history(h).max(1), history(low).min(1)
    atr = np.maximum(1e-14, history(h - low).mean(1))
    volume = history(v)
    mean = volume.mean(1)
    vwap = (history(c) * volume).sum(1) / np.maximum(volume.sum(1), 1e-14)
    trend = np.sign(c[n - 1 : -1] - o[:-n])
    fast = (c[n:] - c[n - n // 2 : -n // 2]) / atr
    prev = c[n - 1 : -1]
    o_prior = o[n - 1 : -1]
    prev_place = (2 * prev - h[n - 1 : -1] - low[n - 1 : -1]) / np.maximum(
        1e-14, h[n - 1 : -1] - low[n - 1 : -1]
    )
    recent_vol = v[n - 1 : -1]

    closes = c.tolist()  # Python floats: the same double arithmetic, several times faster than array items

    def ema(period):
        k, last = 2 / (period + 1), closes[0]
        out = [last]
        for x in closes[1:]:
            last = last + k * (x - last)
            out.append(last)
        return np.array(out)[n:]

    spread = ema(8) - ema(21)
    hist = history(c)
    slope = ((hist - prev[:, None]) * (np.arange(n) - (n - 1) / 2)).sum(1)
    center = hist.mean(1)
    dev = hist.std(1)
    drift = (prev - hist[:, 0]) / (n - 1)
    parent_h, parent_l = h[n - 2 : -2], low[n - 2 : -2]
    inside = (
        (h[n - 1 : -1] <= parent_h)
        & (low[n - 1 : -1] >= parent_l)
        & ((h[n - 1 : -1] - low[n - 1 : -1]) <= 0.65 * (parent_h - parent_l))
        & ((parent_h - parent_l) <= 2 * atr)
    )
    span = high - floor
    valid = (span > 0) & (span <= 0.025 * prev)
    older = np.full_like(span, np.nan, dtype=float)
    if len(c) > 2 * n:
        wide = lambda x: np.lib.stride_tricks.sliding_window_view(x[:-1], 2 * n)
        older[n:] = wide(h).max(1) - wide(low).min(1)
    lrtrend = (
        np.sign(prev - history(c).mean(1))
        if n >= 12
        else np.r_[np.zeros(min(len(prev), 2)), np.sign(prev[2:] - c[: -n - 2])]
    )
    move = np.log(prev / c[:-n])
    flow = (history(np.sign(c - o)) * volume).sum(1) / np.maximum(volume.sum(1), 1e-14)
    t, o, h, low, c, v = (x[n:] for x in (t, o, h, low, c, v))
    width = np.maximum(1e-14, h - low)
    place = (2 * c - h - low) / width
    body = (c - o) / atr
    bias = (c - vwap) / atr
    loud = v > 1.8 * mean
    edge = (c > high).astype(int) - (c < floor).astype(int)
    sweep = ((low < floor) & (c > floor) & (place > 0.4)).astype(int) - (
        (h > high) & (c < high) & (place < -0.4)
    ).astype(int)
    pressure = np.where(
        loud & (np.abs(place) > 0.65) & (np.abs(body) > 0.8), np.sign(place), 0
    )
    absorb = np.where(
        loud & (width > 1.3 * atr) & (np.abs(body) < 0.45), np.sign(place), 0
    )
    reclaim = np.where((prev - vwap) * bias < 0, np.sign(bias), 0)
    votes = sweep + absorb + reclaim + pressure
    prior_body = (prev - o_prior) / atr

    def signed(up, down):
        return up.astype(int) - down.astype(int)

    turn = signed(
        (prev <= floor + 0.25 * span) & (c > prev),
        (prev >= high - 0.25 * span) & (c < prev),
    )
    mid = (floor + high) / 2
    cross = signed((prev < mid) & (c >= mid), (prev > mid) & (c <= mid))
    reject = signed((low < floor) & (c > floor), (h > high) & (c < high))
    active = v >= 1.2 * mean
    clock = (t // 60000) % 15 == 0
    dry = v < 0.65 * mean
    flip = place * prev_place < -0.5
    up, down = spread > 0, spread < 0
    rising, falling = c > prev, c < prev
    raw = dict(
        **{
            "kn-momentum": signed(up & rising, down & falling),
            "c-donchian": signed(
                up & (c > high + 0.1 * atr), down & (c < floor - 0.1 * atr)
            ),
            "ao-confirmed": signed(
                up & (slope > 0) & (low < floor) & (c > floor + 0.15 * atr) & rising,
                down & (slope < 0) & (h > high) & (c < high - 0.15 * atr) & falling,
            ),
            "s-inside": inside
            * signed(
                up & (drift > 0) & (c > parent_h) & (c - parent_h <= atr),
                down & (drift < 0) & (c < parent_l) & (parent_l - c <= atr),
            ),
            "s-forecast": signed(
                up & rising & (prev + 4 * drift - c > 0.65 * atr),
                down & falling & (c - prev - 4 * drift > 0.65 * atr),
            ),
            "s-reentry": ((dev > 0.2 * atr) & (np.abs(spread) <= 1.1 * atr))
            * signed(
                (prev < center - 2 * dev) & (c >= center - 2 * dev),
                (prev > center + 2 * dev) & (c <= center + 2 * dev),
            ),
            "s-failure": (width >= 1.4 * atr)
            * signed(
                (low < floor) & (c > floor) & (place > 0.5),
                (h > high) & (c < high) & (place < -0.5),
            ),
        },
        **{
            "lr-turn": valid * turn,
            "lr-reject": valid * reject,
            "lr-mid": valid * cross,
            "lr-break": valid * edge,
            "lr-compression": valid * (span <= 0.65 * older) * edge,
            "lr-trend-turn": valid * (turn == lrtrend) * turn,
            "lr-move-reject": valid
            * (move * reject <= -0.2 * np.log1p(span / floor))
            * reject,
            "lr-active-mid": valid * active * cross,
            "lr-active-break": valid * active * edge,
            "lr-active-turn": valid * active * turn,
            "clock-retest": clock * (trend * place > 0.5) * flip * trend,
            "clock-flow": clock * (flow * body < -0.25) * np.sign(body),
            "clock-turn": clock * active * turn,
            "thin-reclaim": dry * (flow * reclaim < -0.25) * reclaim,
            "dry-sweep": dry * (sweep * trend < 0) * sweep,
            "dry-turn": dry * (place * turn > 0.55) * turn,
            "turn-flow": (flow * turn > 0.35) * turn,
            "flow-release": (flow * edge < -0.22) * active * edge,
            "burst-failure": (recent_vol > 2 * mean) * flip * dry * np.sign(place),
            "refill": (recent_vol > 2 * mean)
            * (v < mean)
            * (body * trend > 0.5)
            * trend,
            "capitulation": (flow * place < -0.3)
            * loud
            * (width > 1.8 * atr)
            * np.sign(place),
            "tight-pivot": (width < 0.6 * atr)
            * flip
            * (bias * place < -1)
            * np.sign(place),
            "flush-reclaim": (prior_body * reclaim < -1) * active * reclaim,
            "range-stall": (atr > 0.003 * c) * dry * (np.abs(body) < 0.2) * turn,
            "range-flip": (atr > 0.004 * c) * flip * active * np.sign(place),
            "range-pulse": (atr > 0.003 * c) * loud * (edge * flow > 0) * edge,
        },
        **{
            "trend-absorb": np.where(trend * absorb > 0, absorb, 0),
            "trend-snap": np.where(
                (trend * fast < -0.8) & (trend * body > 0.35) & (v > mean), trend, 0
            ),
            "retest": np.where(
                (prev_place * place < -0.5)
                & (trend * place > 0)
                & (trend * bias > 0.8),
                trend,
                0,
            ),
            "volume-pivot": np.where(
                (recent_vol > 2 * mean) & (v < mean) & (body * prior_body < 0),
                np.sign(body),
                0,
            ),
            "tight-turn": np.where(
                (width < 0.6 * atr) & (np.abs(bias) > 1.5) & (place * bias < 0),
                np.sign(place),
                0,
            ),
            "double-reject": np.where(
                (prev_place * place > 0.6) & (place * bias < 0) & (v > mean),
                np.sign(place),
                0,
            ),
            "vwap-wick": np.where((sweep * bias < 0) & (v > mean), sweep, 0),
            "high-range": np.where(
                (width > 2 * atr) & (place * trend < -0.6), np.sign(place), 0
            ),
            "opening-drive": np.where(((t // 60000) % 60 == 0) & (v > mean), edge, 0),
            "compression-reclaim": np.where(
                (high - floor < 3 * atr) & (v > mean), reclaim, 0
            ),
            "wick-flow": np.where((sweep * fast < 0) & loud, sweep, 0),
            "burst-turn": np.where(
                (prev_place * place < -0.4)
                & (recent_vol > mean * 2)
                & (trend * place < 0),
                np.sign(place),
                0,
            ),
            "wick-trend": np.where(sweep == trend, sweep, 0),
            "late-break": np.where((edge * trend > 0) & loud, edge, 0),
            "range-turn": np.where(
                (np.abs(bias) > 1.5) & (body * bias < 0) & (np.abs(place) > 0.5),
                np.sign(body),
                0,
            ),
            "volume-cross": np.where(loud, reclaim, 0),
            "failed-drive": np.where(
                (np.abs(prior_body) > 1.2) & (prior_body * body < -0.5),
                np.sign(body),
                0,
            ),
            "drift-turn": np.where(
                (trend * fast > 1.5) & (trend * place < -0.6), -trend, 0
            ),
            "squeeze": np.where(
                (width > 1.5 * atr) & (np.abs(prior_body) < 0.25) & loud, edge, 0
            ),
            "quarter-wick": np.where((t // 60000) % 15 == 0, sweep, 0),
            "slow-reclaim": np.where((trend * reclaim > 0) & ~loud, reclaim, 0),
            "two-speed": np.where(
                (trend * fast < -1.5) & (np.abs(place) > 0.7), np.sign(place), 0
            ),
            "counterflow": np.where(
                (pressure * trend < 0) & (np.abs(bias) < 1), pressure, 0
            ),
            "quiet-trend": np.where(
                (v < mean) & (trend * bias > 1.5) & (trend * body < 0), trend, 0
            ),
        },
        sweep=sweep,
        pressure=pressure,
        absorb=absorb,
        coil=np.where((high - floor) < 3.5 * atr, edge, 0),
        reclaim=reclaim,
        drift=np.where((trend * body > 0.5) & (trend * bias > 1) & ~loud, trend, 0),
        **{"quiet-break": np.where(v < mean, edge, 0)},
        exhaust=np.where(
            loud & (np.abs(bias) > 2) & (bias * place < 0), -np.sign(bias), 0
        ),
        quarter=np.where(
            ((t // 60000) % 15 == 0) & (np.abs(body) > 0.6), np.sign(body), 0
        ),
        divergence=np.where(
            (np.abs(fast) > 1.5) & (fast * body < -0.4) & loud, np.sign(body), 0
        ),
        vote=np.where(np.abs(votes) >= 2, np.sign(votes), 0),
        pullback=np.where(
            (trend * bias > 0) & (trend * fast < -0.8) & (trend * place > 0.4), trend, 0
        )
    )
    live = mean > 0
    out = {}
    for key, value in raw.items():  # n leading zeros, without np.pad's overhead
        full = np.zeros(n + len(live), np.int8)
        full[n:] = np.where(live, value, 0).astype(np.int8)
        out[key] = full
    return out
