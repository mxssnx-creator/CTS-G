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
    raw = dict(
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
    return {
        key: np.pad(np.where(mean > 0, value, 0).astype(np.int8), (n, 0))
        for key, value in raw.items()
    }
