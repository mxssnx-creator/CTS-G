"""Extra causal indicators for independent Set packs.

Every indicator is a pure function of the newest bars, 1m rows [o, h, l, c, v] (newest last), and returns
(direction, confidence) with direction +1 long / -1 short, or None when it has nothing to say. Only the last
LOOKBACK rows are read, nothing looks ahead, and the result does not depend on any clock.

The set is deliberately wide: classic trend, momentum, reversion, volatility and volume tools next to raw
price-action measures (streaks, range position, candle shape, the move before a pullback). Which of them earn a
place is decided by measurement (scripts/indicator_eval.py), not here: set_engine reads the overlay key
"extraIndicators" (a list of names) and creates a separate Set pack for each listed indicator. The default
is the empty list; the existing indication vote is unaffected.
"""
from __future__ import annotations

import fastcore
import math
import re
import threading
from array import array
from collections import OrderedDict
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

LOOKBACK = 160
Row = Sequence[float]
Signal = Optional[Tuple[int, float]]


def _ema_list(values: Sequence[float], period: int) -> List[float]:
    k = 2.0 / (period + 1.0)
    out: List[float] = []
    e = float(values[0])
    for v in values:
        e = float(v) * k + e * (1.0 - k)
        out.append(e)
    return out


def _true_ranges(rows: Sequence[Row]) -> List[float]:
    out = [float(rows[0][1]) - float(rows[0][2])]
    for i in range(1, len(rows)):
        h, lo, pc = float(rows[i][1]), float(rows[i][2]), float(rows[i - 1][3])
        out.append(max(h - lo, abs(h - pc), abs(lo - pc)))
    return out


def _atr(rows: Sequence[Row], period: int = 14) -> float:
    # Only these true ranges contribute. Retain the preceding close for the
    # first included range; computing thousands of discarded ranges was hot
    # in every Trend/Break replay. This preserves the original arithmetic.
    used = rows[-(period + 1):] if period > 0 else rows
    trs = _true_ranges(used)[-period:]
    return sum(trs) / len(trs) if trs else 0.0


def _rsi_series(closes: Sequence[float], period: int) -> List[float]:
    """Wilder RSI per bar (50 until the first full period)."""
    out = [50.0] * len(closes)
    if len(closes) <= period:
        return out
    gain = loss = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gain += max(d, 0.0)
        loss += max(-d, 0.0)
    gain /= period
    loss /= period
    out[period] = (50.0 if gain == 0 else 100.0) if loss == 0 else 100.0 - 100.0 / (1.0 + gain / loss)
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        gain = (gain * (period - 1) + max(d, 0.0)) / period
        loss = (loss * (period - 1) + max(-d, 0.0)) / period
        out[i] = (50.0 if gain == 0 else 100.0) if loss == 0 else 100.0 - 100.0 / (1.0 + gain / loss)
    return out


def _conf(base: float, extra: float, cap: float = 0.95) -> float:
    return max(0.5, min(cap, base + max(0.0, extra)))


def _tail(rows: Sequence[Row]) -> Sequence[Row]:
    return rows[-LOOKBACK:] if len(rows) > LOOKBACK else rows


# ---- trend ------------------------------------------------------------------------------------------------------


def supertrend(rows: Sequence[Row], period: int = 10, mult: float = 3.0, fresh: int = 3) -> Signal:
    """ATR band trend; signals in the first `fresh` bars after the trend flips."""
    r = _tail(rows)
    if len(r) < period + 12:
        return None
    trs = _true_ranges(r)
    atrs = [0.0] * len(r)
    a = sum(trs[:period]) / period
    for i in range(period, len(r)):
        a = (a * (period - 1) + trs[i]) / period
        atrs[i] = a
    up = dn = None
    trend = 1
    flipped_at = -10 ** 6
    for i in range(period, len(r)):
        mid = (float(r[i][1]) + float(r[i][2])) / 2.0
        bu, bd = mid + mult * atrs[i], mid - mult * atrs[i]
        c_prev = float(r[i - 1][3])
        up = bu if up is None or bu < up or c_prev > up else up
        dn = bd if dn is None or bd > dn or c_prev < dn else dn
        c = float(r[i][3])
        new = trend
        if trend == 1 and c < dn:
            new = -1
        elif trend == -1 and c > up:
            new = 1
        if new != trend:
            flipped_at = i
            trend = new
    age = len(r) - 1 - flipped_at
    if age >= fresh:
        return None
    return trend, _conf(0.62, 0.05 * (fresh - age))


def adx_trend(rows: Sequence[Row], period: int = 14, floor: float = 22.0) -> Signal:
    r = _tail(rows)
    if len(r) < period * 3:
        return None
    pdm: List[float] = []
    mdm: List[float] = []
    for i in range(1, len(r)):
        up = float(r[i][1]) - float(r[i - 1][1])
        dn = float(r[i - 1][2]) - float(r[i][2])
        pdm.append(up if up > dn and up > 0 else 0.0)
        mdm.append(dn if dn > up and dn > 0 else 0.0)
    trs = _true_ranges(r)[1:]
    sm_tr, sm_p, sm_m = sum(trs[:period]), sum(pdm[:period]), sum(mdm[:period])
    dxs: List[float] = []
    pdi = mdi = 0.0
    for i in range(period, len(trs)):
        sm_tr = sm_tr - sm_tr / period + trs[i]
        sm_p = sm_p - sm_p / period + pdm[i]
        sm_m = sm_m - sm_m / period + mdm[i]
        if sm_tr <= 0:
            continue
        pdi, mdi = 100.0 * sm_p / sm_tr, 100.0 * sm_m / sm_tr
        dxs.append(100.0 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi > 0 else 0.0)
    if len(dxs) < period:
        return None
    adx = sum(dxs[-period:]) / period
    if adx < floor or abs(pdi - mdi) < 5.0:
        return None
    return (1 if pdi > mdi else -1), _conf(0.6, (adx - floor) / 100.0)


def macd_cross(rows: Sequence[Row], fast: int = 12, slow: int = 26, sig: int = 9) -> Signal:
    r = _tail(rows)
    if len(r) < slow + sig + 4:
        return None
    closes = [float(b[3]) for b in r]
    ef, es = _ema_list(closes, fast), _ema_list(closes, slow)
    macd = [a - b for a, b in zip(ef, es)]
    signal = _ema_list(macd, sig)
    hist = [m - s for m, s in zip(macd, signal)]
    if hist[-2] <= 0 < hist[-1]:
        d = 1
    elif hist[-2] >= 0 > hist[-1]:
        d = -1
    else:
        return None
    atr = _atr(r)
    if atr <= 0 or abs(hist[-1]) < 0.03 * atr:
        return None
    return d, _conf(0.6, min(0.2, abs(hist[-1]) / atr))


def pullback_trend(rows: Sequence[Row]) -> Signal:
    """Trend (EMA20 vs EMA60, both sloping), a pullback of 0.6-1.8 ATR from the 30-bar extreme, and the close back
    through EMA9: the trend resumes."""
    r = _tail(rows)
    if len(r) < 80:
        return None
    closes = [float(b[3]) for b in r]
    e9, e20, e60 = _ema_list(closes, 9), _ema_list(closes, 20), _ema_list(closes, 60)
    atr = _atr(r)
    if atr <= 0:
        return None
    hi = max(float(b[1]) for b in r[-30:])
    lo = min(float(b[2]) for b in r[-30:])
    c = closes[-1]
    if e20[-1] > e60[-1] and e20[-1] > e20[-6] and e60[-1] > e60[-6]:
        dd = (hi - min(float(b[2]) for b in r[-8:])) / atr
        if 0.6 <= dd <= 1.8 and closes[-2] <= e9[-2] and c > e9[-1]:
            return 1, _conf(0.62, 0.05 * min(2.0, dd))
    if e20[-1] < e60[-1] and e20[-1] < e20[-6] and e60[-1] < e60[-6]:
        dd = (max(float(b[1]) for b in r[-8:]) - lo) / atr
        if 0.6 <= dd <= 1.8 and closes[-2] >= e9[-2] and c < e9[-1]:
            return -1, _conf(0.62, 0.05 * min(2.0, dd))
    return None


# ---- breakout / volatility ----------------------------------------------------------------------------------------


def donchian_break(rows: Sequence[Row], n: int = 20, vol_mult: float = 1.5) -> Signal:
    r = _tail(rows)
    if len(r) < n + 2:
        return None
    prior = r[-n - 1 : -1]
    hi = max(float(b[1]) for b in prior)
    lo = min(float(b[2]) for b in prior)
    avg_v = sum(float(b[4]) for b in prior) / n
    c, v = float(r[-1][3]), float(r[-1][4])
    if avg_v <= 0 or v < vol_mult * avg_v:
        return None
    if c > hi:
        return 1, _conf(0.62, min(0.2, (v / avg_v - vol_mult) * 0.05))
    if c < lo:
        return -1, _conf(0.62, min(0.2, (v / avg_v - vol_mult) * 0.05))
    return None


def micro_compression_break(rows: Sequence[Row]) -> Signal:
    """Five closed bars compress inside the prior range, then break with trend and volume."""
    if len(rows) < 25:
        return None
    reference, tight, current = rows[-25:-6], rows[-6:-1], rows[-1]
    ref_hi = max(b[1] for b in reference)
    ref_lo = min(b[2] for b in reference)
    high = max(b[1] for b in tight)
    low = min(b[2] for b in tight)
    volume = sum(b[4] for b in tight) / len(tight)
    if not ref_lo < ref_hi or high - low > (ref_hi - ref_lo) * .4 or volume <= 0 or current[4] < 1.35 * volume:
        return None
    if current[3] > high and reference[-1][3] > reference[0][3]:
        return 1, .66
    if current[3] < low and reference[-1][3] < reference[0][3]:
        return -1, .66
    return None


def micro_impulse_retest(rows: Sequence[Row]) -> Signal:
    """An eight-bar breakout holds a one-bar retest and resumes on the next closed bar."""
    if len(rows) < 11:
        return None
    reference = rows[-11:-3]
    impulse, retest, current = rows[-3:]
    high, low = max(b[1] for b in reference), min(b[2] for b in reference)
    volume = sum(b[4] for b in reference) / len(reference)
    if high <= low or volume <= 0 or impulse[4] < 1.4 * volume:
        return None
    tolerance = .15 * (high - low)
    if impulse[3] > high and high - tolerance <= retest[2] <= high + tolerance and retest[3] >= high and current[3] > impulse[3]:
        return 1, .65
    if impulse[3] < low and low - tolerance <= retest[1] <= low + tolerance and retest[3] <= low and current[3] < impulse[3]:
        return -1, .65
    return None


def squeeze_release(rows: Sequence[Row], n: int = 20, min_on: int = 6) -> Signal:
    """Bollinger bands inside Keltner channels for at least `min_on` bars, released this bar; direction from the
    close against the channel midline."""
    r = _tail(rows)
    if len(r) < n + min_on + 2:
        return None
    closes = [float(b[3]) for b in r]
    trs = _true_ranges(r)
    flags: List[bool] = []
    mids: List[float] = []
    for i in range(n - 1, len(r)):
        w = closes[i - n + 1 : i + 1]
        m = sum(w) / n
        sd = math.sqrt(sum((x - m) ** 2 for x in w) / n)
        kc = sum(trs[i - n + 1 : i + 1]) / n * 1.5
        flags.append(2.0 * sd < kc)
        mids.append(m)
    if flags[-1] or sum(1 for f in flags[-(min_on + 1) : -1] if f) < min_on:
        return None
    d = 1 if closes[-1] > mids[-1] else -1
    return d, _conf(0.62, 0.0)


def range_expansion(rows: Sequence[Row]) -> Signal:
    """Short ATR well above the long ATR and a decisive candle body: the move continues."""
    r = _tail(rows)
    if len(r) < 40:
        return None
    a_s, a_l = _atr(r, 5), _atr(r, 30)
    if a_l <= 0 or a_s / a_l < 1.8:
        return None
    o, c, h, lo = float(r[-1][0]), float(r[-1][3]), float(r[-1][1]), float(r[-1][2])
    rng = h - lo
    if rng <= 0 or abs(c - o) / rng < 0.6:
        return None
    return (1 if c > o else -1), _conf(0.6, min(0.2, (a_s / a_l - 1.8) * 0.1))


# ---- reversion ----------------------------------------------------------------------------------------------------


def rsi2_reversion(rows: Sequence[Row], lo: float = 10.0, hi: float = 90.0, trend_ema: int = 60) -> Signal:
    r = _tail(rows)
    if len(r) < trend_ema + 5:
        return None
    closes = [float(b[3]) for b in r]
    rs = _rsi_series(closes, 2)[-1]
    e = _ema_list(closes, trend_ema)[-1]
    if rs < lo and closes[-1] > e:
        return 1, _conf(0.6, (lo - rs) / 100.0)
    if rs > hi and closes[-1] < e:
        return -1, _conf(0.6, (rs - hi) / 100.0)
    return None


def stoch_rsi_cross(rows: Sequence[Row], period: int = 14, lo: float = 20.0, hi: float = 80.0) -> Signal:
    r = _tail(rows)
    if len(r) < period * 3:
        return None
    closes = [float(b[3]) for b in r]
    rs = _rsi_series(closes, period)
    k: List[float] = []
    for i in range(period, len(rs)):
        w = rs[i - period + 1 : i + 1]
        lo_w, hi_w = min(w), max(w)
        k.append(100.0 * (rs[i] - lo_w) / (hi_w - lo_w) if hi_w > lo_w else 50.0)
    if len(k) < 5:
        return None
    d_now = sum(k[-3:]) / 3.0
    d_prev = sum(k[-4:-1]) / 3.0
    if k[-2] <= d_prev and k[-1] > d_now and k[-1] < lo + 15:
        return 1, _conf(0.6, (lo + 15 - k[-1]) / 200.0)
    if k[-2] >= d_prev and k[-1] < d_now and k[-1] > hi - 15:
        return -1, _conf(0.6, (k[-1] - (hi - 15)) / 200.0)
    return None


def range_position(rows: Sequence[Row], n: int = 60) -> Signal:
    """Close in the bottom/top 6% of the n-bar range with RSI(14) stretched: fade it."""
    r = _tail(rows)
    if len(r) < n + 2:
        return None
    w = r[-n:]
    hi = max(float(b[1]) for b in w)
    lo = min(float(b[2]) for b in w)
    if hi <= lo:
        return None
    pos = (float(r[-1][3]) - lo) / (hi - lo)
    rsi = _rsi_series([float(b[3]) for b in r], 14)[-1]
    if pos < 0.06 and rsi < 30:
        return 1, _conf(0.6, (30 - rsi) / 150.0)
    if pos > 0.94 and rsi > 70:
        return -1, _conf(0.6, (rsi - 70) / 150.0)
    return None


def vwap_revert(rows: Sequence[Row], n: int = 60, z: float = 2.2) -> Signal:
    r = _tail(rows)
    if len(r) < n + 2:
        return None
    w = r[-n:]
    pv = vv = 0.0
    for b in w:
        tp = (float(b[1]) + float(b[2]) + float(b[3])) / 3.0
        pv += tp * float(b[4])
        vv += float(b[4])
    if vv <= 0:
        return None
    vwap = pv / vv
    devs = [float(b[3]) - vwap for b in w]
    sd = math.sqrt(sum(d * d for d in devs) / n)
    if sd <= 0:
        return None
    zz = devs[-1] / sd
    if zz < -z:
        return 1, _conf(0.6, min(0.2, (-zz - z) * 0.1))
    if zz > z:
        return -1, _conf(0.6, min(0.2, (zz - z) * 0.1))
    return None


def vwap_trend(rows: Sequence[Row], n: int = 60) -> Signal:
    """Close crosses VWAP with EMA9 above/below EMA21 and a VWAP that slopes the same way."""
    r = _tail(rows)
    if len(r) < n + 8:
        return None

    def vwap_at(end: int) -> float:
        pv = vv = 0.0
        for b in r[end - n : end]:
            pv += (float(b[1]) + float(b[2]) + float(b[3])) / 3.0 * float(b[4])
            vv += float(b[4])
        return pv / vv if vv > 0 else 0.0

    v_now, v_prev, v_old = vwap_at(len(r)), vwap_at(len(r) - 1), vwap_at(len(r) - 5)
    if v_now <= 0:
        return None
    closes = [float(b[3]) for b in r]
    e9, e21 = _ema_list(closes, 9)[-1], _ema_list(closes, 21)[-1]
    if closes[-2] <= v_prev < closes[-1] and e9 > e21 and v_now > v_old:
        return 1, 0.63
    if closes[-2] >= v_prev > closes[-1] and e9 < e21 and v_now < v_old:
        return -1, 0.63
    return None


# ---- volume / raw price action ------------------------------------------------------------------------------------


def volume_momentum(rows: Sequence[Row], n: int = 10) -> Signal:
    r = _tail(rows)
    if len(r) < 40:
        return None
    atr = _atr(r)
    if atr <= 0:
        return None
    w = r[-n:]
    ret = float(w[-1][3]) - float(w[0][0])
    vol_now = sum(float(b[4]) for b in w) / n
    vol_old = sum(float(b[4]) for b in r[-40:-n]) / (40 - n)
    if vol_old <= 0 or vol_now < 1.5 * vol_old:
        return None
    z = ret / (atr * math.sqrt(n))
    if abs(z) < 1.5:
        return None
    return (1 if z > 0 else -1), _conf(0.6, min(0.2, (abs(z) - 1.5) * 0.08))


def move_continuation(rows: Sequence[Row], n: int = 15) -> Signal:
    """The move before: a displacement of at least 4 ATR over n bars, a pullback of at most 38% of it, and the last
    bar resumes: the move continues."""
    r = _tail(rows)
    if len(r) < n + 20:
        return None
    atr = _atr(r)
    if atr <= 0:
        return None
    seg = r[-n - 1 : -1]
    start, end = float(seg[0][3]), float(seg[-1][3])
    move = end - start
    if abs(move) < 4.0 * atr:
        return None
    c0, c1 = float(r[-2][3]), float(r[-1][3])
    if move > 0:
        peak = max(float(b[1]) for b in seg)
        if (peak - c0) <= 0.38 * (peak - start) and c1 > c0:
            return 1, _conf(0.62, min(0.2, (move / atr - 4.0) * 0.02))
    else:
        trough = min(float(b[2]) for b in seg)
        if (c0 - trough) <= 0.38 * (start - trough) and c1 < c0:
            return -1, _conf(0.62, min(0.2, (abs(move) / atr - 4.0) * 0.02))
    return None


def move_fade(rows: Sequence[Row], n: int = 15) -> Signal:
    """The move before, exhausted: 5+ ATR over n bars and a reversal candle that closes back over 50% of the last bar."""
    r = _tail(rows)
    if len(r) < n + 20:
        return None
    atr = _atr(r)
    if atr <= 0:
        return None
    move = float(r[-2][3]) - float(r[-n - 1][3])
    if abs(move) < 5.0 * atr:
        return None
    o1, c1, o0, c0 = float(r[-1][0]), float(r[-1][3]), float(r[-2][0]), float(r[-2][3])
    body0 = abs(c0 - o0)
    if body0 <= 0:
        return None
    if move > 0 and c1 < o1 and (c1 <= c0 - 0.5 * body0):
        return -1, _conf(0.6, min(0.2, (move / atr - 5.0) * 0.02))
    if move < 0 and c1 > o1 and (c1 >= c0 + 0.5 * body0):
        return 1, _conf(0.6, min(0.2, (abs(move) / atr - 5.0) * 0.02))
    return None


def engulfing(rows: Sequence[Row]) -> Signal:
    r = _tail(rows)
    if len(r) < 20:
        return None
    atr = _atr(r)
    if atr <= 0:
        return None
    o1, h1, l1, c1 = (float(x) for x in r[-1][:4])
    o0, c0 = float(r[-2][0]), float(r[-2][3])
    downs = all(float(b[3]) < float(b[0]) for b in r[-4:-1])
    ups = all(float(b[3]) > float(b[0]) for b in r[-4:-1])
    if downs and c1 > o1 and c1 >= o0 and o1 <= c0 and (h1 - l1) >= atr:
        return 1, 0.62
    if ups and c1 < o1 and c1 <= o0 and o1 >= c0 and (h1 - l1) >= atr:
        return -1, 0.62
    return None


def streak_exhaustion(rows: Sequence[Row], n: int = 6) -> Signal:
    """n consecutive closes in one direction on shrinking volume: fade it."""
    r = _tail(rows)
    if len(r) < n + 2:
        return None
    seg = r[-n - 1 :]
    diffs = [float(seg[i][3]) - float(seg[i - 1][3]) for i in range(1, len(seg))]
    vols = [float(b[4]) for b in seg[1:]]
    shrinking = vols[-1] < vols[0] and vols[-1] < sum(vols) / len(vols)
    if all(d > 0 for d in diffs) and shrinking:
        return -1, 0.6
    if all(d < 0 for d in diffs) and shrinking:
        return 1, 0.6
    return None


# ---- Low-Range family ---------------------------------------------------------------------------------------------
# A low range is a stretch where the last n bars span only a few ATR and the Bollinger bandwidth sits at the bottom
# of its own recent distribution. Three tactics read it: fade the box edges, take the break of the box (alone, and
# only in the direction of the slope of a slower EMA), and the narrow-range bar (NR7, inside bar) break. All are
# causal and read only the newest LOOKBACK bars.


def low_range_state(rows: Sequence[Row], n: int = 24, bw_len: int = 20, rank_len: int = 120, lag: int = 0) -> Optional[Dict[str, float]]:
    """Measures of the current range: box width in percent and in ATR, the close's position in the box, the
    percentile rank of the Bollinger bandwidth over `rank_len` bars (0 = the narrowest seen), and the slope of EMA50
    in percent over 10 bars. `lag` reads the bandwidth rank `lag` bars back: a break reads the regime BEFORE the bar
    that breaks it, because that bar widens the bandwidth itself. None when there are not enough bars.

    The four Low-Range tactics ask for the same state of the same bars, so the answer is memoised per bar in the indicator memo
    (indication_lib._memo: bounded, per thread, keyed by the first and newest row objects, the count and the newest row's values, the entry
    holds both rows so their ids are not reused). Only the bandwidths the rank reads are computed (each depends on its own window alone), so the
    values are exactly those of the full series."""
    r = _tail(rows)
    if len(r) < max(n, rank_len // 2) + 12:
        return None
    from indication_lib import _memo
    memo = _memo()
    key = ("lrs", n, bw_len, rank_len, lag, id(r[0]), id(r[-1]), len(r), tuple(r[-1][:5]))
    got = memo.get(key)
    if got is not None:
        return None if got[2] is None else dict(got[2])
    out = _low_range_state(r, n, bw_len, rank_len, lag)
    memo[key] = (r[0], r[-1], out)
    return None if out is None else dict(out)


def _low_range_state(r: Sequence[Row], n: int, bw_len: int, rank_len: int, lag: int) -> Optional[Dict[str, float]]:
    box = r[-n - 1 : -1]            # the box is the n bars BEFORE the current bar: a break is outside it
    hi = max(float(b[1]) for b in box)
    lo = min(float(b[2]) for b in box)
    c = float(r[-1][3])
    if lo <= 0 or hi <= lo:
        return None
    atr = _atr(r)
    closes = [float(b[3]) for b in r]
    # window i (the bar it ends on) is closes[i - bw_len + 1 : i + 1] for i = bw_len - 1 .. len - 1; the rank reads the last rank_len of the first
    # len - bw_len + 1 - lag of them, i.e. the windows ending on i in [first, last]
    last = len(closes) - 1 - lag
    first = max(bw_len - 1, last - rank_len + 1)
    widths: List[float] = []
    for i in range(first, last + 1):
        w = closes[i - bw_len + 1 : i + 1]
        m = sum(w) / bw_len
        sd = math.sqrt(sum((x - m) ** 2 for x in w) / bw_len)
        widths.append(4.0 * sd / m if m > 0 else 0.0)
    hist = widths
    rank = sum(1 for x in hist if x <= hist[-1]) / len(hist)
    e50 = _ema_list(closes, 50)
    slope = (e50[-1] - e50[-11]) / e50[-11] * 100.0 if e50[-11] > 0 else 0.0
    return {
        "hi": hi, "lo": lo, "close": c,
        "width_pct": (hi - lo) / lo * 100.0,
        "width_atr": (hi - lo) / atr if atr > 0 else 99.0,
        "pos": (c - lo) / (hi - lo),
        "bw_rank": rank,
        "slope_pct": slope,
        "atr_pct": atr / c * 100.0 if c > 0 else 0.0,
    }


def low_range_levels(rows: Sequence[Row], cost_pct: float, step: int = 2) -> Optional[Dict[str, float]]:
    """Stop and target distances (percent of price) for a low-range entry, each with the PositionCost added: the
    stop is the box width plus one PositionCost (never under the overall minimum of two), the target is `step`
    PositionCosts on top of the cost."""
    st = low_range_state(rows)
    if st is None:
        return None
    sl = max(st["width_pct"] + cost_pct, 2.0 * cost_pct)
    return {"range_pct": st["width_pct"], "sl_pct": sl, "tp_pct": step * cost_pct + cost_pct}


def lr_fade(rows: Sequence[Row], max_atr: float = 3.0, edge: float = 0.12) -> Signal:
    """Inside a low range (box no wider than max_atr ATR, bandwidth in the bottom 35%) the close touches the lower or
    upper edge of the box with RSI(14) leaning the same way: fade it."""
    s = low_range_state(rows, lag=1)
    if s is None or s["width_atr"] > max_atr or s["bw_rank"] > 0.35:
        return None
    if abs(s["slope_pct"]) > 0.25:      # a sloping market is a trend, not a range
        return None
    rsi = _rsi_series([float(b[3]) for b in _tail(rows)], 14)[-1]
    if s["pos"] <= edge and rsi < 40:
        return 1, _conf(0.6, (0.5 - s["pos"]) * 0.2)
    if s["pos"] >= 1.0 - edge and rsi > 60:
        return -1, _conf(0.6, (s["pos"] - 0.5) * 0.2)
    return None


def lr_break(rows: Sequence[Row], max_atr: float = 3.0, vol_mult: float = 1.2) -> Signal:
    """A close outside the box of a low range, on a volume above the box average: the break."""
    s = low_range_state(rows, lag=1)
    if s is None or s["width_atr"] > max_atr or s["bw_rank"] > 0.35:
        return None
    r = _tail(rows)
    avg_v = sum(float(b[4]) for b in r[-25:-1]) / 24.0
    if avg_v <= 0 or float(r[-1][4]) < vol_mult * avg_v:
        return None
    if s["close"] > s["hi"]:
        return 1, _conf(0.62, 0.0)
    if s["close"] < s["lo"]:
        return -1, _conf(0.62, 0.0)
    return None


def lr_trendbreak(rows: Sequence[Row], max_atr: float = 3.5) -> Signal:
    """The box break, taken only in the direction of the EMA50 slope (the trend the range paused)."""
    s = low_range_state(rows, lag=1)
    if s is None or s["width_atr"] > max_atr or s["bw_rank"] > 0.5:
        return None
    if s["close"] > s["hi"] and s["slope_pct"] > 0.02:
        return 1, _conf(0.62, min(0.15, s["slope_pct"] * 0.2))
    if s["close"] < s["lo"] and s["slope_pct"] < -0.02:
        return -1, _conf(0.62, min(0.15, -s["slope_pct"] * 0.2))
    return None


def lr_nr7(rows: Sequence[Row]) -> Signal:
    """NR7 (Crabel: the narrowest high-low of the last 7 bars, true range not used) one bar ago, and this bar closes
    beyond that bar's high or low."""
    r = _tail(rows)
    if len(r) < 10:
        return None
    sig = r[-2]
    rng = float(sig[1]) - float(sig[2])
    prior = [float(b[1]) - float(b[2]) for b in r[-8:-2]]
    if rng <= 0 or rng >= min(prior):      # strictly the narrowest of the last 7: a tie is not an NR7
        return None
    c = float(r[-1][3])
    if c > float(sig[1]):
        return 1, 0.62
    if c < float(sig[2]):
        return -1, 0.62
    return None


def lr_inside(rows: Sequence[Row]) -> Signal:
    """Inside bar inside a low range: the break of the mother bar."""
    s = low_range_state(rows, lag=1)
    if s is None or s["width_atr"] > 4.0 or s["bw_rank"] > 0.5:
        return None
    r = _tail(rows)
    mother, inner = r[-3], r[-2]
    if not (float(inner[1]) < float(mother[1]) and float(inner[2]) > float(mother[2])):
        return None
    c = float(r[-1][3])
    if c > float(mother[1]):
        return 1, 0.62
    if c < float(mother[2]):
        return -1, 0.62
    return None


# ---- Trend, breakout and prior-move relations ----------------------------------------------------------------------
# The research found intraday momentum at the half-hour scale and a short reversal at the quarter-hour scale in crypto
# futures, thin and mixed evidence on retests against immediate breaks (false breaks run 15-26%), and no measured gain
# from a higher-timeframe filter. These indicators put each of those relations to the test; none is trusted before it
# has been measured after Base validation.


def _closes(rows: Sequence[Row]) -> List[float]:
    return [float(b[3]) for b in rows]


def htf_align(rows: Sequence[Row]) -> Signal:
    """The 5, 15 and 60 bar moves agree in direction and are large against ATR; one pullback bar has just resumed."""
    r = _tail(rows)
    if len(r) < 70:
        return None
    c = _closes(r)
    atr = _atr(r)
    if atr <= 0:
        return None
    m5, m15, m60 = (c[-1] - c[-6]) / atr, (c[-1] - c[-16]) / atr, (c[-1] - c[-61]) / atr
    e9 = _ema_list(c, 9)[-1]
    if m60 >= 2.0 and m15 >= 1.2 and m5 > 0 and c[-2] < c[-3] and c[-1] > c[-2] and c[-1] > e9:
        return 1, _conf(0.62, min(0.15, (m60 - 2.0) * 0.02))
    if m60 <= -2.0 and m15 <= -1.2 and m5 < 0 and c[-2] > c[-3] and c[-1] < c[-2] and c[-1] < e9:
        return -1, _conf(0.62, min(0.15, (-m60 - 2.0) * 0.02))
    return None


def half_hour_continuation(rows: Sequence[Row]) -> Signal:
    """The last 30 bars and the 30 before them moved the same way (the second at least one ATR, the first at least two
    and a half), and the last three bars resume: the half-hour momentum goes on."""
    r = _tail(rows)
    if len(r) < 70:
        return None
    c = _closes(r)
    atr = _atr(r)
    if atr <= 0:
        return None
    a, b = c[-1] - c[-31], c[-31] - c[-61]
    if a >= 2.5 * atr and b >= atr and c[-1] > c[-4] and c[-1] >= c[-2]:
        return 1, _conf(0.6, min(0.15, (a / atr - 2.5) * 0.02))
    if a <= -2.5 * atr and b <= -atr and c[-1] < c[-4] and c[-1] <= c[-2]:
        return -1, _conf(0.6, min(0.15, (-a / atr - 2.5) * 0.02))
    return None


def quarter_reversal(rows: Sequence[Row]) -> Signal:
    """A 15-bar move of three ATR or more that ended three bars ago, and the last three bars have given back at least
    35% of it: the short reversal after an imbalance, taken once it is under way."""
    r = _tail(rows)
    if len(r) < 40:
        return None
    c = _closes(r)
    atr = _atr(r)
    if atr <= 0:
        return None
    m = c[-4] - c[-19]
    back = c[-1] - c[-4]
    if m <= -3.0 * atr and back >= 0.35 * -m:
        return 1, _conf(0.6, min(0.15, (-m / atr - 3.0) * 0.02))
    if m >= 3.0 * atr and back <= -0.35 * m:
        return -1, _conf(0.6, min(0.15, (m / atr - 3.0) * 0.02))
    return None


def breakout_retest(rows: Sequence[Row]) -> Signal:
    """A close above the 30-bar high within the last 8 bars, a pullback in the last 4 bars that touches the old high
    (within 0.25 ATR above to 0.5 ATR below) and a close that holds above it, with EMA50 sloping up."""
    r = _tail(rows)
    if len(r) < 70:
        return None
    atr = _atr(r)
    if atr <= 0:
        return None
    c = _closes(r)
    e50 = _ema_list(c, 50)
    up = e50[-1] > e50[-8]
    dn = e50[-1] < e50[-8]
    ref_hi = max(float(b[1]) for b in r[-40:-8])
    ref_lo = min(float(b[2]) for b in r[-40:-8])
    if up and any(float(b[3]) > ref_hi for b in r[-8:-2]):
        touch = any(ref_hi - 0.5 * atr <= float(b[2]) <= ref_hi + 0.25 * atr for b in r[-4:])
        if touch and c[-1] > ref_hi + 0.1 * atr and c[-1] > c[-2]:
            return 1, 0.64
    if dn and any(float(b[3]) < ref_lo for b in r[-8:-2]):
        touch = any(ref_lo - 0.25 * atr <= float(b[1]) <= ref_lo + 0.5 * atr for b in r[-4:])
        if touch and c[-1] < ref_lo - 0.1 * atr and c[-1] < c[-2]:
            return -1, 0.64
    return None


def failed_breakout(rows: Sequence[Row]) -> Signal:
    """A bar pokes through the 30-bar high but closes back under it, and the next close is lower still: the false break
    (15-26% of breaks on 1m) is faded. Mirrored for the low."""
    r = _tail(rows)
    if len(r) < 40:
        return None
    ref_hi = max(float(b[1]) for b in r[-32:-2])
    ref_lo = min(float(b[2]) for b in r[-32:-2])
    p, last = r[-2], r[-1]
    if float(p[1]) > ref_hi and float(p[3]) < ref_hi and float(last[3]) < float(p[3]):
        return -1, 0.62
    if float(p[2]) < ref_lo and float(p[3]) > ref_lo and float(last[3]) > float(p[3]):
        return 1, 0.62
    return None


def vol_expansion_trend(rows: Sequence[Row]) -> Signal:
    """The 5-bar ATR was at most 0.8 of the 60-bar ATR five bars ago and is now at least 1.3 of it: volatility expands,
    and the move is taken in the direction of the close against EMA20 when EMA20 slopes the same way."""
    r = _tail(rows)
    if len(r) < 80:
        return None
    a60 = _atr(r, 60)
    if a60 <= 0:
        return None
    before, now = _atr(r[:-5], 5) / a60, _atr(r, 5) / a60
    if before > 0.8 or now < 1.3:
        return None
    c = _closes(r)
    e20 = _ema_list(c, 20)
    if c[-1] > e20[-1] and e20[-1] > e20[-6]:
        return 1, _conf(0.62, min(0.15, (now - 1.3) * 0.1))
    if c[-1] < e20[-1] and e20[-1] < e20[-6]:
        return -1, _conf(0.62, min(0.15, (now - 1.3) * 0.1))
    return None


def trend_breakout_combo(rows: Sequence[Row]) -> Signal:
    """The trend and the breakout together: a close beyond the prior 30-bar extreme, EMA9 > EMA21 > EMA55 (or the
    reverse), and ADX(14) at least 20 in the same direction."""
    r = _tail(rows)
    if len(r) < 80:
        return None
    c = _closes(r)
    prior = r[-31:-1]
    hi, lo = max(float(b[1]) for b in prior), min(float(b[2]) for b in prior)
    e9, e21, e55 = _ema_list(c, 9)[-1], _ema_list(c, 21)[-1], _ema_list(c, 55)[-1]
    adx = adx_trend(r, floor=20.0)
    if adx is None:
        return None
    if c[-1] > hi and e9 > e21 > e55 and adx[0] == 1:
        return 1, _conf(0.64, adx[1] - 0.6)
    if c[-1] < lo and e9 < e21 < e55 and adx[0] == -1:
        return -1, _conf(0.64, adx[1] - 0.6)
    return None


def _prior_move_break(rows: Sequence[Row], same_direction: bool) -> Signal:
    s = low_range_state(rows, lag=1)
    if s is None or s["width_atr"] > 3.5 or s["bw_rank"] > 0.5:
        return None
    r = _tail(rows)
    if len(r) < 100:
        return None
    atr = _atr(r)
    c = _closes(r)
    before = c[-26] - c[-86]            # the 60 bars before the 24-bar box
    if atr <= 0 or abs(before) < 2.0 * atr:
        return None
    avg_v = sum(float(b[4]) for b in r[-25:-1]) / 24.0
    if avg_v <= 0 or float(r[-1][4]) < avg_v:
        return None
    brk = 1 if s["close"] > s["hi"] else -1 if s["close"] < s["lo"] else 0
    if brk == 0:
        return None
    prev = 1 if before > 0 else -1
    if (brk == prev) == same_direction:
        return brk, _conf(0.62, 0.0)
    return None


def lr_prevmove_break(rows: Sequence[Row]) -> Signal:
    """A low-range break in the direction of the move that came before the range: the prior move resumes."""
    return _prior_move_break(rows, True)


def lr_prevmove_reverse(rows: Sequence[Row]) -> Signal:
    """A low-range break against the move that came before the range: the prior move has ended."""
    return _prior_move_break(rows, False)


def mean_stretch_revert(rows: Sequence[Row], n: int = 120, z: float = 2.5) -> Signal:
    """The close two standard deviations and a half away from the 120-bar mean and a candle back toward it."""
    r = _tail(rows)
    if len(r) < n:
        return None
    c = _closes(r)[-n:]
    m = sum(c) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in c) / n)
    if sd <= 0:
        return None
    zz = (c[-1] - m) / sd
    o, cl = float(r[-1][0]), float(r[-1][3])
    if zz <= -z and cl > o:
        return 1, _conf(0.6, min(0.15, (-zz - z) * 0.05))
    if zz >= z and cl < o:
        return -1, _conf(0.6, min(0.15, (zz - z) * 0.05))
    return None


# ---- trend and breakout families: ranges 6..40 bars on the 1m, 5m and 15m series, single and combined -------------------

FAMILY_WINDOW = 300              # 1m rows the family reads (a 40-bar range on 15m needs 600; 300 covers ranges up to 20 there)
FAMILY_RANGES = (6, 10, 20, 40)  # bars of the timeframe series: from the lowest to the highest range
FAMILY_TFS = (1, 5, 15)          # minutes per bar (the combined votes _c<n>)
FAMILY_TFS_EXT = (1, 5, 15, 30)  # with the 30m series: single _t30 names and the combined votes _x<n>


def _rows_for_tf(tf: int) -> int:
    """1m rows the family reads for a tf-minute series (indication_lib.rows_for, never under FAMILY_WINDOW)."""
    from indication_lib import rows_for
    return max(FAMILY_WINDOW, rows_for(tf))


_aggregate_local = threading.local()


def bar_memo_open():
    """Open a memo for the evaluation of ONE bar (set_engine.bar_signal): every window read inside it is a slice of the same
    unchanged bars ending on the same row, so a window is identified by its length and the identity of its first, middle and newest
    row objects. The many names that read the same aggregate or the same trend / breakout result on that bar then compute it once.
    Returns the previous memo for bar_memo_close (nesting is allowed)."""
    previous = getattr(_aggregate_local, "bar", None)
    _aggregate_local.bar = {}
    return previous


def bar_memo_close(previous) -> None:
    _aggregate_local.bar = previous


def _window_id(rows: Sequence[Row]):
    n = len(rows)
    return (n, id(rows[0]), id(rows[n // 2]), id(rows[-1])) if n else (0,)


def _agg(rows: Sequence[Row], minutes: int) -> List[List[float]]:
    """Causal N-minute bars aligned to the newest row (the newest bar ends on the newest row), as indication_engine does."""
    m = max(1, int(minutes))
    if m == 1:
        return _aggregate_rows(rows, 1)    # a fresh copy costs less than its cache key; the values are the same
    bar = getattr(_aggregate_local, "bar", None)
    if bar is not None:
        key = ("agg", m) + _window_id(rows)
        got = bar.get(key)
        if got is None:
            got = bar[key] = _aggregate_rows(rows, m)
        return got
    cache = getattr(_aggregate_local, "cache", None)
    if cache is None:
        cache = _aggregate_local.cache = OrderedDict()
    # Exact content, including interior corrections, is part of the key.
    # Callers treat these internal shared aggregates as read-only. Sixteen
    # windows bound retention independently of symbols or replay length.
    cols = None
    lib = fastcore.lib if type(rows) is list else None
    packed = lib.pack(rows, 0, len(rows), 1) if lib is not None else None
    if packed is not None:                         # the same key bytes and the same bars, without the float columns in between
        key = (m, len(rows), packed)
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
        out = lib.aggregate(rows, 0, m)
        if out is not None:
            cache[key] = out
            while len(cache) > 16:
                cache.popitem(last=False)
            return out
    try:
        # the exact content as IEEE bytes, column by column (the same rows give the same key, any interior correction a new one);
        # the columns are built once and also feed the aggregation (performance 2026-12-17)
        cols = _columns(rows)
        key = (m, len(rows), b"".join(array("d", c).tobytes() for c in cols))
    except (TypeError, ValueError, IndexError):
        cols = None
        key = (m, tuple(tuple(row[:5]) for row in rows))
    if key in cache:
        cache.move_to_end(key)
        return cache[key]
    out = _aggregate_rows(rows, m, cols)
    cache[key] = out
    while len(cache) > 16:
        cache.popitem(last=False)
    return out


def _columns(rows: Sequence[Row]) -> Tuple[List[float], ...]:
    """open, high, low, close and volume of the rows as float columns."""
    return ([float(r[0]) for r in rows], [float(r[1]) for r in rows], [float(r[2]) for r in rows],
            [float(r[3]) for r in rows], [float(r[4]) for r in rows])


def _aggregate_rows(rows: Sequence[Row], m: int, cols=None) -> List[List[float]]:
    if m == 1:
        return [list(r[:5]) for r in rows]
    k = len(rows) // m
    n = len(rows)
    o, h, l_, c, v = cols if cols is not None else _columns(rows)
    out: List[List[float]] = []
    # max / min / sum over a column slice visit the same floats in the same order as the per-row generators did (bit-identical)
    for j in range(k):
        hi = n - (k - 1 - j) * m
        lo = hi - m
        out.append([o[lo], max(h[lo:hi]), min(l_[lo:hi]), c[hi - 1], sum(v[lo:hi])])
    return out


def _fit(c: Sequence[float]) -> Tuple[float, float]:
    """Least-squares slope per bar and R^2 of the closes against the bar index."""
    n = len(c)
    xm = (n - 1) / 2.0
    ym = sum(c) / n
    sxx = sum((i - xm) ** 2 for i in range(n))
    sxy = sum((i - xm) * (c[i] - ym) for i in range(n))
    syy = sum((v - ym) ** 2 for v in c)
    if sxx <= 0 or syy <= 0:
        return 0.0, 0.0
    return sxy / sxx, (sxy * sxy) / (sxx * syy)


def _bar_memo(kind, rows, n, tf, args, fn):
    bar = getattr(_aggregate_local, "bar", None)
    if bar is None:
        return fn(rows, n, tf, *args)
    w = rows[-_rows_for_tf(tf):]
    key = (kind, n, tf, args) + _window_id(w)
    if key in bar:
        return bar[key]
    out = bar[key] = fn(w, n, tf, *args)
    return out


def trend_signal(rows: Sequence[Row], n: int, tf: int, r2_min: float = 0.55, er_min: float = 0.30) -> Signal:
    """See _trend_signal; computed once per window and parameters within one bar's evaluation."""
    return _bar_memo("trend", rows, n, tf, (r2_min, er_min), _trend_signal)


def breakout_signal(rows: Sequence[Row], n: int, tf: int, vol_mult: float = 1.1) -> Signal:
    """See _breakout_signal; computed once per window and parameters within one bar's evaluation."""
    return _bar_memo("breakout", rows, n, tf, (vol_mult,), _breakout_signal)


def _trend_signal(rows: Sequence[Row], n: int, tf: int, r2_min: float = 0.55, er_min: float = 0.30) -> Signal:
    """Quality trend over the last n bars of the tf-minute series: a straight, efficient move (R^2 of the closes against
    time and Kaufman's efficiency ratio both high), the close on the trend side of EMA(n) with EMA(n/2) leading it, and not
    stretched more than 3 ATR from EMA(n). Direction is the slope's; confidence grows with the straightness."""
    b = _agg(rows[-_rows_for_tf(tf):], tf)     # the window, or TF_BARS bars of the timeframe (a 40-bar range on 15m)
    if len(b) < n + 3:
        return None
    c = [float(x[3]) for x in b[-n:]]
    slope, r2 = _fit(c)
    path = sum(abs(c[i] - c[i - 1]) for i in range(1, n))
    if path <= 0:
        return None
    er = abs(c[-1] - c[0]) / path
    if r2 < r2_min or er < er_min:
        return None
    side = 1 if slope > 0 else -1
    allc = [float(x[3]) for x in b]
    e_n = _ema_list(allc, n)[-1]
    e_h = _ema_list(allc, max(2, n // 2))[-1]
    atr = _atr(b, max(3, min(14, n)))
    if atr <= 0:
        return None
    if side * (c[-1] - e_n) <= 0 or side * (e_h - e_n) <= 0 or abs(c[-1] - e_n) > 3.0 * atr:
        return None
    return side, _conf(0.58, 0.25 * (r2 - r2_min) / (1 - r2_min) + 0.15 * (er - er_min), 0.92)


def _breakout_signal(rows: Sequence[Row], n: int, tf: int, vol_mult: float = 1.1) -> Signal:
    """Range breakout on the tf-minute series: the close beyond the prior n-bar extreme, on a bar at least as wide as the
    ATR that closes in the outer 30 % of its own range, out of a range that was not itself a wild swing (prior range under
    4 ATR x sqrt(n)), with volume at least vol_mult x the prior average when volume is reported."""
    b = _agg(rows[-_rows_for_tf(tf):], tf)     # the window, or TF_BARS bars of the timeframe (a 40-bar range on 15m)
    if len(b) < n + 3:
        return None
    prior = b[-n - 1 : -1]
    hi = max(float(x[1]) for x in prior)
    lo = min(float(x[2]) for x in prior)
    last = b[-1]
    c, h, l = float(last[3]), float(last[1]), float(last[2])
    atr = _atr(b[:-1], max(3, min(14, n)))
    if atr <= 0 or h - l < atr or (hi - lo) > 4.0 * atr * math.sqrt(n):
        return None
    loc = (c - l) / (h - l) if h > l else 0.5
    avg_v = sum(float(x[4]) for x in prior) / n
    vr = float(last[4]) / avg_v if avg_v > 0 else 1.0
    if avg_v > 0 and vr < vol_mult:
        return None
    if c > hi and loc >= 0.7:
        return 1, _conf(0.6, min(0.22, (c - hi) / atr * 0.1 + max(0.0, vr - vol_mult) * 0.04), 0.92)
    if c < lo and loc <= 0.3:
        return -1, _conf(0.6, min(0.22, (lo - c) / atr * 0.1 + max(0.0, vr - vol_mult) * 0.04), 0.92)
    return None


def cts_c_technical(rows: Sequence[Row], n: int, tf: int, kind: str) -> Signal:
    """CTS-C Trend_Efficiency, Break_Volume and Break_ATR in the bounded CTS-G window.

    Source: CTS-C 5d0a111a, core/technical-signals.ts. Baselines exclude the
    current bar. EMA and Wilder ATR retain the warmup supplied by CTS-G.
    """
    tail = rows[-(6 * n + 1) * tf:]
    bars = tail if tf == 1 else _agg(tail, tf)
    if len(bars) < 2 * n + 2:
        return None
    closes = _closes(bars)
    fast, slow = _ema_list(closes, n), _ema_list(closes, 2 * n)
    c = closes[-1]
    side = 1 if fast[-1] > slow[-1] > slow[-2] and c > fast[-1] else (
        -1 if fast[-1] < slow[-1] < slow[-2] and c < fast[-1] else 0
    )
    if not side:
        return None
    if kind == "efficiency":
        recent = closes[-n - 1:]
        distance = sum(abs(a - b) for a, b in zip(recent[1:], recent))
        return (side, 0.75) if distance > 0 and abs(c - recent[0]) >= 0.3 * distance else None
    if kind == "volume_break":
        prior = bars[-n - 1:-1]
        volume = sum(row[4] for row in prior) / n
        bound = max(row[1] for row in prior) if side > 0 else min(row[2] for row in prior)
        return (side, 0.75) if volume > 0 and bars[-1][4] >= 1.5 * volume and side * (c - bound) > 0 else None
    ranges = _true_ranges(bars[:-1])[1:]
    atr = sum(ranges[:n]) / n
    for tr in ranges[n:]:
        atr += (tr - atr) / n
    bound = fast[-2] + side * 2 * atr
    return (side, 0.75) if atr > 0 and side * (closes[-2] - bound) <= 0 < side * (c - bound) else None


def rsi_band_reclaim(bars: Sequence[Row], period: int, band: float) -> Signal:
    """A completed-bar cross back inside a symmetric Wilder RSI band."""
    from indication_lib import _rsi

    if len(bars) < 2 * period + 2:
        return None
    closes = _closes(bars)
    previous, current = _rsi(closes, period)[-2:]
    if previous < band <= current and closes[-1] > closes[-2]:
        return 1, 0.72
    upper = 100 - band
    if previous > upper >= current and closes[-1] < closes[-2]:
        return -1, 0.72
    return None


def rsi_trend_reclaim(bars: Sequence[Row], period: int, trend: int) -> Signal:
    """Buy a reclaim of RSI 45 in an uptrend, or sell a loss of 55 in a downtrend."""
    signal = rsi_band_reclaim(bars, period, 45.0)
    if signal is None or len(bars) < trend + 3:
        return None
    side, confidence = signal
    closes = _closes(bars[-3 * trend:])
    ema = _ema_list(closes, trend)
    if side * (ema[-1] - ema[-4]) > 0 and side * (closes[-1] - ema[-1]) > 0:
        return side, confidence
    return None


def sar_state(bars: Sequence[Row], start: float, step: float, maximum: float) -> tuple[int, float, bool]:
    """Wilder SAR at the last completed bar, including whether it reversed."""
    if len(bars) < 2:
        return 0, 0.0, False
    first, second = bars[:2]
    up, down = second[1] - first[1], first[2] - second[2]
    side = -1 if down > max(0, up) else 1
    sar = min(first[2], second[2]) if side > 0 else max(first[1], second[1])
    extreme = max(first[1], second[1]) if side > 0 else min(first[2], second[2])
    acceleration, flipped = start, False
    penultimate, previous = first, second
    for current in bars[2:]:
        high, low = current[1], current[2]
        candidate = sar + acceleration * (extreme - sar)
        if side > 0:
            candidate = min(candidate, previous[2], penultimate[2])
            flipped = low <= candidate
            if flipped:
                side, sar, extreme, acceleration = -1, max(extreme, high, previous[1]), low, start
            else:
                sar = candidate
                if high > extreme:
                    extreme, acceleration = high, min(maximum, acceleration + step)
        else:
            candidate = max(candidate, previous[1], penultimate[1])
            flipped = high >= candidate
            if flipped:
                side, sar, extreme, acceleration = 1, min(extreme, low, previous[2]), high, start
            else:
                sar = candidate
                if low < extreme:
                    extreme, acceleration = low, min(maximum, acceleration + step)
        penultimate, previous = previous, current
    return side, sar, flipped


def sar_signal(bars: Sequence[Row], start: float, step: float, maximum: float, confirmed: bool) -> Signal:
    if len(bars) < 18 or max(row[1] for row in bars[-18:]) <= min(row[2] for row in bars[-18:]):
        return None
    side, stop, flipped = sar_state(bars, start, step, maximum)
    if not flipped or side * (bars[-1][3] - stop) <= 0:
        return None
    if confirmed:
        closes = _closes(bars[-17:])
        ema = _ema_list(closes, 8)
        if side * (closes[-1] - ema[-1]) <= 0 or side * (ema[-1] - ema[-2]) <= 0:
            return None
    return side, 0.72


def sar_retest(bars: Sequence[Row], start: float, step: float, maximum: float) -> Signal:
    """A close back across EMA(8) in an established SAR trend."""
    if len(bars) < 21:
        return None
    side, stop, flipped = sar_state(bars, start, step, maximum)
    if flipped:
        return None
    closes = _closes(bars[-24:])
    ema = _ema_list(closes, 8)
    if not (side * (closes[-2] - ema[-2]) <= 0 < side * (closes[-1] - ema[-1])
            and side * (ema[-1] - ema[-4]) > 0):
        return None
    atr = _atr(bars[-29:-1], 14)
    return (side, 0.72) if atr > 0 and 0 < side * (closes[-1] - stop) <= 3.0 * atr else None


def bollinger_reclaim(bars: Sequence[Row], period: int) -> Signal:
    """Re-enter the prior two-standard-deviation band against the preceding excursion."""
    if len(bars) < period + 2:
        return None
    closes = _closes(bars[-period - 2:])
    reference = closes[:-2]
    center = sum(reference) / period
    width = 2 * math.sqrt(sum((c - center) ** 2 for c in reference) / period)
    previous, current = closes[-2:]
    if width <= 0:
        return None
    if previous < center - width <= current < center:
        return 1, 0.72
    if previous > center + width >= current > center:
        return -1, 0.72
    return None


def keltner_cross(bars: Sequence[Row], period: int) -> Signal:
    """Break the prior EMA channel by two prior ATRs in the direction of its slope."""
    if len(bars) < 2 * period + 2:
        return None
    closes = _closes(bars)
    ema = _ema_list(closes[:-1], period)
    width = 2 * _atr(bars[:-1], period)
    if width <= 0:
        return None
    previous, current = closes[-2:]
    if ema[-1] > ema[-4] and previous <= ema[-1] + width < current:
        return 1, 0.72
    if ema[-1] < ema[-4] and previous >= ema[-1] - width > current:
        return -1, 0.72
    return None


class _ThinIndicator(NamedTuple):
    timeframe: int
    bars: int
    calculate: Callable[[Sequence[Row]], Signal]

    def __call__(self, rows: Sequence[Row]) -> Signal:
        tail = rows[-self.timeframe * self.bars:]
        return self.calculate(tail if self.timeframe == 1 else _agg(tail, self.timeframe))


def _thin_settings() -> Dict[str, Tuple[int, _ThinIndicator]]:
    def on_frame(fn, tf, bars):
        return tf * bars, _ThinIndicator(tf, bars, fn)

    out = {}
    psar = {"slow": (.01, .01, .10, False), "classic": (.02, .02, .20, False),
            "fast": (.03, .03, .18, False), "trend": (.02, .02, .20, True)}
    for tf in (1, 3, 5):
        for period in (5, 7, 9):
            for band in (25, 30):
                out[f"rsi_reclaim_n{period}_b{band}_t{tf}"] = on_frame(
                    lambda b, p=period, edge=band: rsi_band_reclaim(b, p, edge), tf, 8 * period
                )
        for name, factors in psar.items():
            out[f"psar_{name}_t{tf}"] = on_frame(lambda b, af=factors: sar_signal(b, *af), tf, 120)
    for tf in (3, 5, 15):
        out[f"rsi_reclaim_n14_b30_t{tf}"] = on_frame(lambda b: rsi_band_reclaim(b, 14, 30), tf, 112)
        for period, trend in ((7, 24), (14, 30)):
            out[f"rsi_trend_n{period}_ema{trend}_t{tf}"] = on_frame(
                lambda b, p=period, e=trend: rsi_trend_reclaim(b, p, e), tf, max(8 * period, 3 * trend)
            )
        for name in ("slow", "classic"):
            factors = psar[name][:3]
            out[f"psar_retest_{name}_t{tf}"] = on_frame(lambda b, af=factors: sar_retest(b, *af), tf, 120)
    for name, factors in psar.items():
        out[f"psar_{name}_t15"] = on_frame(lambda b, af=factors: sar_signal(b, *af), 15, 120)
    for tf in (5, 15):
        for period in (12, 20):
            out[f"bb_reclaim_n{period}_t{tf}"] = on_frame(lambda b, p=period: bollinger_reclaim(b, p), tf, period + 2)
            out[f"kelt_cross_n{period}_t{tf}"] = on_frame(lambda b, p=period: keltner_cross(b, p), tf, 4 * period + 1)
    return out


def _combine(sigs: List[Signal], need: int = 2) -> Signal:
    """Timeframes (or families) agreeing: at least `need` fire the same way and none fires the other way."""
    fired = [s for s in sigs if s]
    up = [s for s in fired if s[0] > 0]
    dn = [s for s in fired if s[0] < 0]
    if up and dn:
        return None
    side = up or dn
    if len(side) < need:
        return None
    return side[0][0], _conf(max(x[1] for x in side), 0.04 * (len(side) - 1), 0.95)


def _make_family() -> Dict[str, Callable[[Sequence[Row]], Signal]]:
    out: Dict[str, Callable[[Sequence[Row]], Signal]] = {}
    for n in FAMILY_RANGES:
        for tf in FAMILY_TFS_EXT:
            out[f"trend_n{n}_t{tf}"] = (lambda r, n=n, tf=tf: trend_signal(r, n, tf))
            out[f"brk_n{n}_t{tf}"] = (lambda r, n=n, tf=tf: breakout_signal(r, n, tf))
        out[f"trend_x{n}"] = (lambda r, n=n: _combine([trend_signal(r, n, tf) for tf in FAMILY_TFS_EXT]))
        out[f"brk_x{n}"] = (lambda r, n=n: _combine([breakout_signal(r, n, tf) for tf in FAMILY_TFS_EXT]))
        out[f"trend_c{n}"] = (lambda r, n=n: _combine([trend_signal(r, n, tf) for tf in FAMILY_TFS]))
        out[f"brk_c{n}"] = (lambda r, n=n: _combine([breakout_signal(r, n, tf) for tf in FAMILY_TFS]))
        out[f"tb_c{n}"] = (lambda r, n=n: _combine([trend_signal(r, n, 5), breakout_signal(r, n, 1), breakout_signal(r, n, 5)]))
    return out


FAMILY = _make_family()
WINDOWS: Dict[str, int] = {name: FAMILY_WINDOW for name in FAMILY}

CTS_C_TECHNICAL = {
    f"ctsc_{kind}_n{n}_t{tf}": (lambda rows, n=n, tf=tf, kind=kind: cts_c_technical(rows, n, tf, kind))
    for kind in ("efficiency", "volume_break", "atr_break") for n in (6, 10, 20) for tf in (1, 5, 15)
}
WINDOWS.update({f"ctsc_{kind}_n{n}_t{tf}": (6 * n + 1) * tf
                for kind in ("efficiency", "volume_break", "atr_break") for n in (6, 10, 20) for tf in (1, 5, 15)})


def window_of(name: str) -> int:
    """1m rows an indicator reads (the family reads more than the classic ones; a composite name@relation what its parts read)."""
    if "@" in str(name):
        import indication_rel
        return indication_rel.window_of(str(name)) or LOOKBACK
    return WINDOWS.get(name, LOOKBACK)


def resolve(name: str) -> Optional[Callable[[Sequence[Row]], Signal]]:
    """The callable of an indicator name: a registered name, or a composite name@relation (indication_rel); None when unknown."""
    name = str(name)
    if "@" in name:
        import indication_rel
        return indication_rel.resolve(name)
    if _ported_known(name):return lambda rows:_ported_direct(name,rows)
    return INDICATORS.get(name)


def known(name: str) -> bool:
    return resolve(name) is not None


INDICATORS: Dict[str, Callable[[Sequence[Row]], Signal]] = {
    "supertrend": supertrend,
    "adx_trend": adx_trend,
    "macd_cross": macd_cross,
    "pullback_trend": pullback_trend,
    "donchian_break": donchian_break,
    "micro_compression_break": micro_compression_break,
    "micro_impulse_retest": micro_impulse_retest,
    "squeeze_release": squeeze_release,
    "range_expansion": range_expansion,
    "rsi2_reversion": rsi2_reversion,
    "stoch_rsi_cross": stoch_rsi_cross,
    "range_position": range_position,
    "vwap_revert": vwap_revert,
    "vwap_trend": vwap_trend,
    "volume_momentum": volume_momentum,
    "move_continuation": move_continuation,
    "move_fade": move_fade,
    "engulfing": engulfing,
    "streak_exhaustion": streak_exhaustion,
    "lr_fade": lr_fade,
    "lr_break": lr_break,
    "lr_trendbreak": lr_trendbreak,
    "lr_nr7": lr_nr7,
    "lr_inside": lr_inside,
    "htf_align": htf_align,
    "half_hour_continuation": half_hour_continuation,
    "quarter_reversal": quarter_reversal,
    "breakout_retest": breakout_retest,
    "failed_breakout": failed_breakout,
    "vol_expansion_trend": vol_expansion_trend,
    "trend_breakout_combo": trend_breakout_combo,
    "lr_prevmove_break": lr_prevmove_break,
    "lr_prevmove_reverse": lr_prevmove_reverse,
    "mean_stretch_revert": mean_stretch_revert,
}
INDICATORS.update(FAMILY)
INDICATORS.update(CTS_C_TECHNICAL)
from indication_lib import LIB as _LIB, WINDOW as _LIB_WINDOW  # noqa: E402  (the library imports nothing from this module)
INDICATORS.update(_LIB)
WINDOWS.update({name: _LIB_WINDOW for name in _LIB})
from indication_lib import rows_for as _rows_for  # noqa: E402
from indication_ao import AO as _AO  # noqa: E402  (ported from CTS-A-O; imports indication_lib only)
INDICATORS.update(_AO)
WINDOWS.update({name: _LIB_WINDOW for name in _AO})
from indication_ao_lowrange import LOW_RANGE as _AO_LOW_RANGE  # noqa: E402
INDICATORS.update(_AO_LOW_RANGE)
WINDOWS.update({name: _LIB_WINDOW for name in _AO_LOW_RANGE})


def _highest_tf(name: str) -> int:
    """The highest timeframe a name reads: its own lane (_t5, _t15), 15 for a combined vote over the three timeframes or a group
    vote, else 1."""
    m = re.search(r"_t(\d+)$", name)
    if m:
        return int(m.group(1))
    if re.search(r"_x\d+$", name):
        return 30
    return 15 if re.search(r"_c\d+$", name) or name.startswith("g_") else 1


# a name on a higher timeframe reads TF_BARS of its bars (indication_lib.rows_for); the others keep their own window
WINDOWS.update({name: max(WINDOWS.get(name, LOOKBACK), _rows_for(_highest_tf(name))) for name in INDICATORS if _highest_tf(name) > 1})
THIN_INDICATOR_SETTINGS = _thin_settings()
INDICATORS.update({name: fn for name, (_, fn) in THIN_INDICATOR_SETTINGS.items()})
WINDOWS.update({name: width for name, (width, _) in THIN_INDICATOR_SETTINGS.items()})
HISTORY = max(WINDOWS.values())         # the most 1m rows any indicator reads


def thin_signals(rows: Sequence[Row], names: Sequence[str]) -> Dict[str, Tuple[int, float, str]]:
    """Share completed trailing frames across independent thin indicators on one bar."""
    settings = {name: THIN_INDICATOR_SETTINGS[name][1] for name in names if name in THIN_INDICATOR_SETTINGS}
    widths: Dict[int, int] = {}
    for rule in settings.values():
        tf = rule.timeframe
        widths[tf] = max(widths.get(tf, 0), rule.bars)
    frames = {1: rows}
    for tf, width in widths.items():
        if tf == 1:
            continue
        try:
            frames[tf] = _aggregate_rows(rows[-tf * width:], tf)
        except (ValueError, TypeError, IndexError):
            # Try each indicator's own tail when a malformed earlier bar
            # only affects the wider profiles on this timeframe.
            continue
    result = {}
    for name, rule in settings.items():
        try:
            frame = frames.get(rule.timeframe)
            signal = rule.calculate(frame[-rule.bars:]) if frame is not None else rule(rows)
        except Exception:
            signal = None
        result[name] = (int(signal[0]), float(signal[1]), name) if signal else (0, 0.0, "flat")
    return result


def extra_votes(rows: Sequence[Row], names: Sequence[str]) -> List[Tuple[int, float, str]]:
    """(direction, confidence, name) for each listed indicator that has a signal. Unknown names are ignored; one
    indicator failing never takes the others down."""
    out: List[Tuple[int, float, str]] = []
    slices: Dict[int, Sequence[Row]] = {}          # one slice per window size: the library memoises on the rows object
    for name in names:
        fn = resolve(str(name))
        if fn is None:
            continue
        w = window_of(str(name))
        if w not in slices:
            slices[w] = rows[-w:]
        try:
            sig = fn(slices[w])
        except Exception:
            sig = None
        if sig:
            out.append((int(sig[0]), float(sig[1]), str(name)))
    return out

# Independent imported sources never enter the existing group votes.
from ported_indications import NAMES as _PORTED_NAMES, direct as _ported_direct, known as _ported_known
WINDOWS.update({name:4320 for name in _PORTED_NAMES})
