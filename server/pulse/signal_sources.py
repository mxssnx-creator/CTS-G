"""Causal experimental Signal sources with explicit, independently tested definitions.

This is not IndicationBook's combined vote. Source, range and completed-bar
timeframe identities remain separate. Unsupported sources fail explicitly.
Reference: CTS-A-O 2599b652, registry.ts and math/indicators.ts.
"""
from __future__ import annotations

import fastcore
import math
from collections import deque

from trend_reversal import SOURCES as REVERSAL_SOURCES, reversal_at, signal_period

DEFAULT_SOURCES = ("ema-cross", "macd-cross", "rsi-reversal", "ema-trend", "rsi-momentum", "donchian",
           "bb-bounce", "cci-reversal", "obv-trend")
# Owner 2026-12-18 "add micro, minimal, short indications ... from cts-h and web research": not in DEFAULT_SOURCES (entries name them).
#   act-breakout, conf-breakout, trend-eff: CTS-H shared/cts-trend-breakout (activity breakout, confirmed breakout, trend efficiency), on one series;
#   qh-fade, qh-follow: the quarter-hour effect (arXiv 2607.09426: imbalance in the window at a 15-minute boundary predicts later returns, with a short-run
#   reversal); with OHLCV only, the signed volume of the bar that opens a quarter hour stands in for the order imbalance.
#   supertrend, tema-cross, wick-reject, narrow-range-break (owner 2026-12-25 "new working signal sources from TP step 8 away"): the four of 34 studied families that
#   were over random entries of the same coins on long and short in both half years; they need the turnover filter of the hourly book.
#   range-sweep (owner 2027-01-01 "add new Signal sources"): under the lowest low of the n candles before and closed back over it with a rising candle, and the other way round; the wick needs no size.
#   The sixteen of MORE_SOURCES (owner 2027-01-01 "find new good performing sources, check also other cts projects"): bb-walk, keltner, atr-thrust, clv-breakout, squeeze, cci-trend,
#   range-break and ts-momentum follow CTS-A-O's hourly survivors and research signals, converging CTS-C's structure sources, the others are the usual trend indicators. Chosen as a group:
#   which single source did best in two years says nothing about the third (docs/verification/signals-six-years-20270101.md).
MORE_SOURCES = ("bb-walk", "keltner", "atr-thrust", "clv-breakout", "squeeze", "cci-trend", "range-break", "ts-momentum", "converging", "ichimoku", "adx-trend", "vwap-trend", "reg-trend", "chandelier",
                "new-extreme", "kama")
EXTRA_SOURCES = ("act-breakout", "conf-breakout", "trend-eff", "qh-fade", "qh-follow", "supertrend", "tema-cross", "wick-reject", "narrow-range-break", "range-sweep") + MORE_SOURCES
SOURCES = DEFAULT_SOURCES + REVERSAL_SOURCES + EXTRA_SOURCES
RANGES = ("short", "medium", "long")
DEFAULT_RANGES = ("short", "medium")     # an entry without "ranges" expands to these; "long" (owner 2026-12-18) is asked for by name


def _by_range(range_name, short, medium, long):
    """The parameter of a range: short / medium as ported from CTS-A-O, long about twice medium (owner 2026-12-18 "Short, Medium, Long")."""
    return short if range_name == "short" else medium if range_name == "medium" else long
TIMEFRAMES = (1, 5, 15, 30)


def warmup_bars(source, range_name):
    """Minimum completed TF bars for the first possible nonzero source state."""
    if source not in SOURCES or range_name not in RANGES:
        raise ValueError("unsupported Signal source/range")
    if source in REVERSAL_SOURCES:
        period = signal_period(range_name)
        return period * (2 if source.endswith(("pullback", "confluence")) else 1) + 2
    if source in MORE_SOURCES:
        n, *more = MORE_N[source][RANGES.index(range_name)]
        return {"ichimoku": n + (more[0] if more else 0), "ts-momentum": n + 168, "adx-trend": 3 * n, "keltner": 3 * n, "atr-thrust": 3 * n, "squeeze": 3 * n, "kama": 4 * n,
                "chandelier": max(n, 2 * (more[0] if more else 0))}.get(source, n) + 8
    if source in EXTRA_SOURCES:
        n = _extra_n(source, range_name)
        return {"conf-breakout": 3 * n, "trend-eff": 2 * n, "supertrend": 2 * n, "tema-cross": 3 * n, "narrow-range-break": n + 1}.get(source, n) + 1
    return _by_range(range_name, *{"ema-cross": (21, 55, 89), "ema-trend": (26, 50, 100),
            "macd-cross": (26, 35, 70), "rsi-reversal": (8, 15, 22),
            "rsi-momentum": (15, 22, 29), "donchian": (11, 21, 41), "bb-bounce": (20, 50, 100),
            "cci-reversal": (14, 20, 40), "obv-trend": (20, 50, 100)}[source])


def validate_bars(rows):
    previous = None
    for row in rows:
        if len(row) != 6 or any(not math.isfinite(x) for x in row):
            raise ValueError("Signal OHLCV must have six finite numbers")
        t, o, h, low, c, v = row
        if t % 60000 or min(o, low, c) <= 0 or low > min(o, c) or h < max(o, c) or v < 0:
            raise ValueError("invalid Signal candle")
        if previous is not None and t != previous + 60000:
            raise ValueError("Signal minutes must be contiguous, ordered and unique")
        previous = t


def completed_bars(rows, minutes):
    """Aggregate only complete UTC-aligned blocks; never use a partial last bar."""
    if minutes not in TIMEFRAMES:
        raise ValueError("unsupported Signal timeframe")
    out, group, bucket = [], [], None
    width = minutes * 60000
    for row in rows:
        key = int(row[0] // width) * width
        if key != bucket:
            group, bucket = [], key
        group.append(row)
        if len(group) == minutes and group[0][0] == key and row[0] + 60000 == key + width:
            out.append([key, group[0][1], max(r[2] for r in group), min(r[3] for r in group), row[4], sum(r[5] for r in group)])
    return out


def ema(values, period):
    got = fastcore.lib.source_ema(values, period) if fastcore.lib is not None and type(period) is int else None
    if got is not None:
        return got
    out = [math.nan] * len(values)
    start = next((i for i, x in enumerate(values) if math.isfinite(x)), len(values))
    total, previous, k = 0.0, math.nan, 2 / (period + 1)
    for i in range(start, len(values)):
        if i - start < period - 1:
            total += values[i]
            continue
        previous = (total + values[i]) / period if i - start == period - 1 else values[i] * k + previous * (1 - k)
        out[i] = previous
    return out


def rsi(values, period):
    out = [math.nan] * len(values)
    gain = loss = 0.0
    for i in range(1, len(values)):
        change = values[i] - values[i - 1]
        up, down = max(0, change), max(0, -change)
        if i <= period:
            gain += up
            loss += down
            if i == period:
                gain /= period
                loss /= period
        else:
            gain = (gain * (period - 1) + up) / period
            loss = (loss * (period - 1) + down) / period
        if i >= period:
            out[i] = (50 if gain == 0 else 100) if loss == 0 else 100 - 100 / (1 + gain / loss)
    return out


def held(events, keep=6):
    out, current, left = [], 0, 0
    for event in events:
        if event:
            current, left = event, keep
        out.append(current if left else 0)
        left = max(0, left - 1)
    return out


def _extra_n(source, range_name):
    if source == "range-sweep":
        return _by_range(range_name, 12, 36, 96)
    if source in ("supertrend", "tema-cross", "wick-reject", "narrow-range-break"):
        return _by_range(range_name, 10, 20, 50)
    return _by_range(range_name, 20, 40, 80) if source.startswith("qh-") else _by_range(range_name, 10, 20, 40)


def _supertrend(closes, highs, lows, n, width=3.0):
    """The side of the Supertrend band: the average true range over n (Wilder), the bands only tighten while the close stays inside them."""
    m, out = len(closes), [0] * len(closes)
    if not m:
        return out
    atr, up, down, side = highs[0] - lows[0], 0.0, 0.0, 0
    for i in range(m):
        if i:
            tr = max(highs[i], closes[i - 1]) - min(lows[i], closes[i - 1])
            atr += (tr - atr) / n
        mid = (highs[i] + lows[i]) / 2
        hi, lo = mid + width * atr, mid - width * atr
        if not i:
            up, down = hi, lo
            continue
        up = hi if hi < up or closes[i - 1] > up else up
        down = lo if lo > down or closes[i - 1] < down else down
        side = 1 if closes[i] > up else -1 if closes[i] < down else side
        out[i] = side if i >= n else 0
    return out


def _tema(closes, n):
    a = ema(closes, n)
    b = ema(a, n)
    return [3 * x - 3 * y + z for x, y, z in zip(a, b, ema(b, n))]


MORE_N = {                                                              # short, medium, long: the window, and what else a source reads
    "bb-walk": ((20,), (50,), (100,)), "keltner": ((20,), (50,), (100,)), "atr-thrust": ((14,), (50,), (100,)), "clv-breakout": ((20,), (48,), (96,)), "squeeze": ((20, 4), (50, 5), (100, 6)),
    "cci-trend": ((20,), (40,), (80,)), "range-break": ((24,), (168,), (336,)), "ts-momentum": ((24,), (72,), (168,)), "converging": ((32,), (64,), (128,)),
    "ichimoku": ((52, 26, 9), (120, 60, 20), (288, 144, 48)), "adx-trend": ((14, 25), (28, 22), (50, 20)), "vwap-trend": ((24,), (72,), (168,)), "reg-trend": ((24,), (48,), (96,)),
    "chandelier": ((24, 20), (48, 50), (96, 100)), "new-extreme": ((24,), (55,), (96,)), "kama": ((10,), (20,), (40,))}


def _wilder(values, n):
    """The running mean with weight 1 / n, from the first value on."""
    out, now = [], values[0] if values else 0.0
    for x in values:
        now += (x - now) / n
        out.append(now)
    return out


def _mean_sd(values, i, n):
    """Mean and standard deviation of the n values up to and with i, added from the oldest on."""
    total = 0.0
    for k in range(i - n + 1, i + 1):
        total += values[k]
    mean, square = total / n, 0.0
    for k in range(i - n + 1, i + 1):
        square += (values[k] - mean) * (values[k] - mean)
    return mean, math.sqrt(square / n)


def _more_states(c, source, range_name, h, l, v, o, count=None):
    """The MORE_SOURCES on one completed-bar series; bar i reads bars <= i only, with `count` only the newest that many values hold. `native/ctsfast.c: source_starts` does the same operations in the same order."""
    m = len(c)
    out = [0] * m
    new = 0 if count is None else max(0, m - count)
    n, *more = MORE_N[source][RANGES.index(range_name)]
    first = max(new, n + 1)
    if first >= m:
        return out
    if source == "bb-walk":                                             # two closes in a row beyond two standard deviations
        def beyond(i):
            mean, sd = _mean_sd(c, i, n)
            return 1 if c[i] > mean + 2 * sd else -1 if c[i] < mean - 2 * sd else 0
        before = beyond(first - 1)
        for i in range(first, m):
            now = beyond(i)
            out[i], before = now if now == before else 0, now
        return out
    if source == "cci-trend":                                           # the typical price beyond 1.6 standard deviations, followed
        tp = [(a + b + x) / 3 for a, b, x in zip(h, l, c)]
        for i in range(first, m):
            mean, sd = _mean_sd(tp, i, n)
            out[i] = 1 if tp[i] > mean + 1.6 * sd else -1 if tp[i] < mean - 1.6 * sd else 0
        return out
    if source == "range-break":                                         # the first close beyond the extreme of the n bars before
        for i in range(first, m):
            out[i] = (1 if c[i] > max(h[i - n:i]) and c[i - 1] <= max(h[i - 1 - n:i - 1]) else -1 if c[i] < min(l[i - n:i]) and c[i - 1] >= min(l[i - 1 - n:i - 1]) else 0)
        return out
    if source == "new-extreme":                                         # a new extreme of n bars that closes beyond the last ten, held for six bars
        events = [0] * m
        for i in range(max(n + 1, new - 6), m):
            events[i] = 1 if h[i] > max(h[i - n:i]) and c[i] > max(h[i - 10:i]) else -1 if l[i] < min(l[i - n:i]) and c[i] < min(l[i - 10:i]) else 0
        return held(events)
    if source == "converging":                                          # out of a channel that lies inside the one before and is narrower than 65 % of it
        old = n * 3 // 4
        for i in range(first, m):
            top, low, upper, lower = max(h[i - n:i - n + old]), min(l[i - n:i - n + old]), max(h[i - n + old:i]), min(l[i - n + old:i])
            if upper < top and lower > low and upper - lower <= 0.65 * (top - low):
                out[i] = 1 if c[i] > upper else -1 if c[i] < lower else 0
        return out
    if source == "ichimoku":                                            # above (below) the cloud of `base` bars ago with the fast middle over (under) the slow one
        base, turn = more
        middle = lambda i, k: (max(h[i - k + 1:i + 1]) + min(l[i - k + 1:i + 1])) / 2
        for i in range(max(new, n + base), m):
            fast, slow, then = middle(i, turn), middle(i, base), i - base
            a, b = (middle(then, turn) + middle(then, base)) / 2, middle(then, n)
            out[i] = 1 if c[i] > max(a, b) and fast > slow else -1 if c[i] < min(a, b) and fast < slow else 0
        return out
    if source == "ts-momentum":                                         # the move over n bars beyond 1.5 of what a random walk makes in them
        logs = [math.log(x) for x in c]
        steps = [0.0] + [b - a for a, b in zip(logs, logs[1:])]
        for i in range(max(new, n + 1, 168), m):
            z = (logs[i] - logs[i - n]) / (_mean_sd(steps, i, 168)[1] * math.sqrt(n) + 1e-12)
            out[i] = 1 if z > 1.5 else -1 if z < -1.5 else 0
        return out
    if source == "reg-trend":                                           # a straight line explains three quarters of the last n closes
        logs, half, spread = [math.log(x) for x in c], (n - 1) / 2, n * (n * n - 1) / 12
        for i in range(first, m):
            a = b = q = 0.0
            for k in range(n):
                z = logs[i - n + 1 + k] - logs[i]
                a += z
                b += (k - half) * z
                q += z * z
            rest = q - a * a / n
            out[i] = (1 if b > 0 else -1 if b < 0 else 0) if rest > 1e-18 and b * b / spread / rest > 0.75 else 0
        return out
    if source == "kama":                                                # Kaufman's average moves by more than 0.05 % of the price
        now, path = c[0], 0.0
        for i in range(1, m):
            path = 0.0
            for k in range(max(1, i - n + 1), i + 1):
                path += abs(c[k] - c[k - 1])
            ratio = abs(c[i] - c[i - n]) / path if i >= n and path > 0 else 0.0
            speed = min(ratio, 1.0) * (2 / 3 - 2 / 31) + 2 / 31
            move = speed * speed * (c[i] - now)
            now += move
            out[i] = (1 if move > 0.0005 * c[i] else -1 if move < -0.0005 * c[i] else 0) if i >= first else 0
        return out
    trs = [h[0] - l[0]] + [max(h[i], c[i - 1]) - min(l[i], c[i - 1]) for i in range(1, m)]
    if source == "vwap-trend":                                          # two mean ranges away from the volume-weighted price of n bars
        for i in range(first, m):
            money = volume = width = 0.0
            for k in range(i - n + 1, i + 1):
                money += (h[k] + l[k] + c[k]) / 3 * v[k]
                volume += v[k]
                width += trs[k]
            mean, far = money / volume if volume > 0 else c[i], 2 * (width / n)
            out[i] = 1 if c[i] > mean + far else -1 if c[i] < mean - far else 0
        return out
    if source == "adx-trend":                                           # the stronger direction while the ADX is over its limit
        up, down = [0.0], [0.0]
        for i in range(1, m):
            a, b = h[i] - h[i - 1], l[i - 1] - l[i]
            up.append(a if a > b and a > 0 else 0.0)
            down.append(b if b > a and b > 0 else 0.0)
        up, down = _wilder(up, n), _wilder(down, n)
        power = _wilder([100 * abs(a - b) / (a + b) if a + b > 0 else 0.0 for a, b in zip(up, down)], n)
        for i in range(first, m):
            out[i] = (1 if up[i] > down[i] else -1 if up[i] < down[i] else 0) if power[i] > more[0] else 0
        return out
    atr = _wilder(trs, 14 if source == "clv-breakout" else more[0] if source == "chandelier" else n)
    if source == "keltner":
        middle = ema(c, n)
        for i in range(first, m):
            out[i] = 1 if c[i] > middle[i] + 2.5 * atr[i] else -1 if c[i] < middle[i] - 2.5 * atr[i] else 0
    elif source == "atr-thrust":                                        # one bar moves more than two true ranges
        for i in range(first, m):
            out[i] = 1 if c[i] - c[i - 1] > 2 * atr[i - 1] else -1 if c[i] - c[i - 1] < -2 * atr[i - 1] else 0
    elif source == "clv-breakout":                                      # out of the channel on a wide bar that closes in its own outer quarter
        for i in range(first, m):
            width = h[i] - l[i]
            place = (2 * c[i] - h[i] - l[i]) / width if width > 0 else 0.0
            if trs[i] > 1.5 * atr[i]:
                out[i] = 1 if c[i] > max(h[i - n:i]) and place > 0.5 else -1 if c[i] < min(l[i - n:i]) and place < -0.5 else 0
    elif source == "chandelier":                                        # above both the long and the short exit line, or under both
        for i in range(first, m):
            top, low = max(h[i - n + 1:i + 1]) - 3 * atr[i], min(l[i - n + 1:i + 1]) + 3 * atr[i]
            out[i] = 1 if c[i] > top and c[i] > low else -1 if c[i] < top and c[i] < low else 0
    else:                                                               # squeeze: the first bar after `more` or more with the Bollinger band inside the Keltner channel, held for six bars
        middle, events, run = ema(c, n), [0] * m, 0
        for i in range(max(n, new - 8 - more[0] if count is not None else 0), m):
            mean, sd = _mean_sd(c, i, n)
            inside = mean + 2 * sd < middle[i] + 1.5 * atr[i] and mean - 2 * sd > middle[i] - 1.5 * atr[i]
            if not inside and run >= more[0]:
                events[i] = 1 if c[i] > mean else -1
            run = run + 1 if inside else 0
        return held(events)
    return out


def _extra_states(closes, source, range_name, highs, lows, volumes, opens, times, count=None):
    """The EXTRA_SOURCES on one completed-bar series; bar i reads bars <= i only. With `count` only the newest that many values hold: the window sums of older bars are not taken."""
    m = len(closes)
    new = 0 if count is None else max(0, m - count)
    kept = max(0, new - 6)                                              # an event is held for six bars
    if any(col is None or len(col) != m for col in (highs, lows, volumes, opens)):
        raise ValueError(f"{source} needs all OHLCV columns")
    if source in MORE_SOURCES:
        return _more_states(closes, source, range_name, highs, lows, volumes, opens, count)
    n = _extra_n(source, range_name)
    events = [0] * m
    if source == "supertrend":
        return _supertrend(closes, highs, lows, n)
    if source == "tema-cross":
        return [1 if x > y else -1 if x < y else 0 for x, y in zip(_tema(closes, n // 2), _tema(closes, n))]
    if source == "wick-reject":                                         # beyond the last n candles' extreme and closed back inside, in the outer quarter of its own range
        for i in range(max(n, new), m):
            hi, lo, width = max(highs[i - n:i]), min(lows[i - n:i]), highs[i] - lows[i]
            place = (2 * closes[i] - highs[i] - lows[i]) / width if width > 0 else 0.0
            events[i] = 1 if lows[i] < lo < closes[i] and place > 0.5 else -1 if highs[i] > hi > closes[i] and place < -0.5 else 0
        return events
    if source == "range-sweep":
        for i in range(max(n, new), m):
            hi, lo = max(highs[i - n:i]), min(lows[i - n:i])
            events[i] = 1 if lows[i] < lo < closes[i] and closes[i] > opens[i] else -1 if highs[i] > hi > closes[i] and closes[i] < opens[i] else 0
        return events
    if source == "narrow-range-break":                                  # the candle after the narrowest range of n + 1 closes beyond it
        size = [h - l for h, l in zip(highs, lows)]
        for i in range(max(n + 1, new), m):
            if size[i - 1] <= min(size[i - 1 - n:i - 1]):
                events[i] = 1 if closes[i] > highs[i - 1] else -1 if closes[i] < lows[i - 1] else 0
        return events
    if source in ("act-breakout", "conf-breakout"):
        slow = ema(closes, 3 * n) if source == "conf-breakout" else None
        trs = [highs[i] - lows[i] if i == 0 else max(highs[i], closes[i - 1]) - min(lows[i], closes[i - 1]) for i in range(m)]
        for i in range(max(n, kept), m):
            hi, lo = max(highs[i - n:i]), min(lows[i - n:i])
            side = 1 if closes[i] > hi else -1 if closes[i] < lo else 0
            if not side:
                continue
            if source == "act-breakout":
                tr_now, v_now = math.fsum(trs[i - 2:i + 1]) / 3, math.fsum(volumes[i - 2:i + 1]) / 3
                tr_ref, v_ref = math.fsum(trs[i - n:i]) / n, math.fsum(volumes[i - n:i]) / n
                ok = tr_now > 1.2 * tr_ref and v_now > 1.2 * v_ref
            else:
                ok = math.isfinite(slow[i]) and math.isfinite(slow[i - 1]) and (slow[i] - slow[i - 1]) * side > 0 and (closes[i] - slow[i]) * side > 0
            events[i] = side if ok else 0
        return held(events)
    if source == "trend-eff":
        trend = ema(closes, 2 * n)
        out = [0] * m
        for i in range(max(n, new), m):
            move = closes[i] - closes[i - n]
            path = math.fsum(abs(closes[k] - closes[k - 1]) for k in range(i - n + 1, i + 1))
            side = 1 if move > 0 else -1 if move < 0 else 0
            if side and path > 0 and abs(move) / path >= 0.5 and math.isfinite(trend[i]) and math.isfinite(trend[i - 1]) and (trend[i] - trend[i - 1]) * side > 0:
                out[i] = side
        return out
    if times is None or len(times) != m:
        raise ValueError(f"{source} needs the bar open times")
    sign = -1 if source == "qh-fade" else 1
    for i in range(max(n, kept), m):
        if int(times[i] // 60000) % 15:
            continue                                                     # only the bar that opens a quarter hour
        body = closes[i] - opens[i]
        ref = math.fsum(abs(closes[k] - opens[k]) for k in range(i - n, i)) / n
        vref = math.fsum(volumes[i - n:i]) / n
        if body and ref > 0 and abs(body) > 2 * ref and volumes[i] > 1.5 * vref:
            events[i] = sign * (1 if body > 0 else -1)
    return held(events)


def _bb_bounce_at(closes, i, period):
    if i < period - 1:
        return 0
    window = closes[i - period + 1:i + 1]
    origin = window[0]
    offsets = [x - origin for x in window]
    mean = math.fsum(offsets) / period
    sd = math.sqrt(math.fsum((x - mean) ** 2 for x in offsets) / period)
    delta = closes[i] - origin - mean
    return 1 if delta < -2 * sd else -1 if delta > 2 * sd else 0


def _cci_at(typical, i, period):
    if i < period - 1:
        return 0
    window = typical[i - period + 1:i + 1]
    origin = window[0]
    offsets = [x - origin for x in window]
    mean = math.fsum(offsets) / period
    deviation = math.fsum(abs(x - mean) for x in offsets) / period
    delta = typical[i] - origin - mean
    return 1 if delta < -1.5 * deviation else -1 if delta > 1.5 * deviation else 0


def last_states(closes, source, range_name, highs=None, lows=None, volumes=None, opens=None, times=None, count=2):
    """The newest `count` values of states(...), identical to states(...)[-count:].

    Local-window sources (bb-bounce, cci-reversal) evaluate only those bars.
    Recursive sources still walk the series, then keep the tail.
    """
    if count <= 0:
        return []
    if source == "bb-bounce":
        period = _by_range(range_name, 20, 50, 100)
        n = len(closes)
        start = max(0, n - count)
        return [_bb_bounce_at(closes, i, period) for i in range(start, n)]
    if source == "cci-reversal":
        if highs is None or lows is None or len(highs) != len(closes) or len(lows) != len(closes):
            raise ValueError("CCI needs corresponding high/low data")
        period = _by_range(range_name, 14, 20, 40)
        typical = [(h + l + c) / 3 for h, l, c in zip(highs, lows, closes)]
        n = len(closes)
        start = max(0, n - count)
        return [_cci_at(typical, i, period) for i in range(start, n)]
    if source in REVERSAL_SOURCES and not any(col is None or len(col) != len(closes) for col in (opens, highs, lows, volumes)):
        rows = list(zip(opens, highs, lows, closes, volumes))
        period, tactic = signal_period(range_name), source.removeprefix("trend-reversal-")
        return [reversal_at(rows, i, period, tactic) for i in range(max(0, len(rows) - count), len(rows))]
    if source in EXTRA_SOURCES and range_name in RANGES:
        return _extra_states(closes, source, range_name, highs, lows, volumes, opens, times, count)[-count:]
    series = states(closes, source, range_name, highs, lows, volumes, opens, times)
    return series[-count:]


def states(closes, source, range_name, highs=None, lows=None, volumes=None, opens=None, times=None):
    if source not in SOURCES or range_name not in RANGES:
        raise ValueError("unsupported Signal source/range")
    if source in EXTRA_SOURCES:
        return _extra_states(closes, source, range_name, highs, lows, volumes, opens, times)
    if source in REVERSAL_SOURCES:
        if any(col is None or len(col) != len(closes) for col in (opens, highs, lows, volumes)):
            raise ValueError("Trend-Reversal needs all OHLCV columns")
        rows = list(zip(opens, highs, lows, closes, volumes))
        period = signal_period(range_name)
        tactic = source.removeprefix("trend-reversal-")
        return [reversal_at(rows, i, period, tactic) for i in range(len(rows))]
    if source == "bb-bounce":
        period = _by_range(range_name, 20, 50, 100)
        return [_bb_bounce_at(closes, i, period) for i in range(len(closes))]
    if source == "cci-reversal":
        if highs is None or lows is None or len(highs) != len(closes) or len(lows) != len(closes):
            raise ValueError("CCI needs corresponding high/low data")
        period = _by_range(range_name, 14, 20, 40)
        typical = [(h+l+c)/3 for h,l,c in zip(highs,lows,closes)]
        # CCI ±100 is exactly ±1.5 mean deviation. Avoid another division.
        return [_cci_at(typical, i, period) for i in range(len(closes))]
    if source == "obv-trend":
        if volumes is None or len(volumes) != len(closes) or any(not math.isfinite(v) or v < 0 for v in volumes):
            raise ValueError("OBV needs corresponding finite, nonnegative volume")
        period = _by_range(range_name, 20, 50, 100)
        obv = [0.0] * len(closes)
        for i in range(1,len(closes)):
            obv[i] = obv[i-1] + (volumes[i] if closes[i]>closes[i-1] else -volumes[i] if closes[i]<closes[i-1] else 0)
        return [1 if x>y else -1 if x<y else 0 for x,y in zip(obv,ema(obv,period))]
    if source in ("ema-cross", "ema-trend"):
        fast, slow = _by_range(range_name, (9, 21), (21, 55), (34, 89)) if source == "ema-cross" else _by_range(range_name, (12, 26), (20, 50), (40, 100))
        a, b = ema(closes, fast), ema(closes, slow)
        if source == "ema-cross":
            return [1 if x > y else -1 if x < y else 0 for x, y in zip(a, b)]
        return [1 if x > y and c > y else -1 if x < y and c < y else 0 for x, y, c in zip(a, b, closes)]
    if source in ("rsi-reversal", "rsi-momentum"):
        p, low, high = _by_range(range_name, (7, 15, 85), (14, 25, 75), (21, 30, 70)) if source == "rsi-reversal" else _by_range(range_name, (14, 20, 80), (21, 20, 80), (28, 25, 75))
        sign = 1 if source == "rsi-reversal" else -1
        return [sign if x < low else -sign if x > high else 0 for x in rsi(closes, p)]
    if source == "donchian":
        if highs is None or lows is None or len(highs) != len(closes) or len(lows) != len(closes):
            raise ValueError("Donchian needs corresponding high/low data")
        period, up, down, events = _by_range(range_name, 10, 20, 40), deque(), deque(), []
        for i, close in enumerate(closes):
            while up and up[0] < i - period: up.popleft()
            while down and down[0] < i - period: down.popleft()
            events.append((1 if close > highs[up[0]] else -1 if close < lows[down[0]] else 0) if i >= period else 0)
            while up and highs[up[-1]] <= highs[i]: up.pop()
            while down and lows[down[-1]] >= lows[i]: down.pop()
            up.append(i); down.append(i)
        return held(events)
    fast, slow, length = _by_range(range_name, (8, 21, 5), (12, 26, 9), (24, 52, 18))
    line = [a - b for a, b in zip(ema(closes, fast), ema(closes, slow))]
    signal = ema(line, length)
    out, current, left = [0] * len(closes), 0, 0
    for i in range(1, len(closes)):
        event = 0
        if math.isfinite(signal[i - 1]):
            event = 1 if line[i - 1] < signal[i - 1] and line[i] > signal[i] else -1 if line[i - 1] > signal[i - 1] and line[i] < signal[i] else 0
        if event:
            current, left = event, 6
        if left:
            out[i], left = current, left - 1
    return out


def starts(names, opens, highs, lows, closes, turnover):
    """The direction each (source, range) of `names` starts on the newest bar, read from six of its warm-ups; 0 = it starts none. The trend sources in one native call, the others one after the other."""
    asked = [(source, name, min(len(closes), 6 * warmup_bars(source, name) + 2)) for source, name in names]
    codes = [(NATIVE.index(source) if source in NATIVE else -1, RANGES.index(name), n) for source, name, n in asked]
    got = fastcore.lib.source_starts(codes, opens, highs, lows, closes, turnover) if fastcore.lib is not None else None
    out = list(got) if got is not None else [None] * len(asked)
    for k, (source, name, n) in enumerate(asked):
        if out[k] is None:
            c = closes[-n:]
            before, now = last_states(c, source, name, highs[-n:], lows[-n:], [x / p for x, p in zip(turnover[-n:], c)], opens[-n:])
            out[k] = now if now != before else 0
    return out


NATIVE = ("ema-cross", "ema-trend", "macd-cross", "rsi-momentum", "donchian", "obv-trend", "act-breakout", "conf-breakout", "trend-eff", "supertrend", "tema-cross", "wick-reject", "narrow-range-break") + MORE_SOURCES + ("rsi-reversal", "bb-bounce", "trend-reversal-reclaim",
          "trend-reversal-structure", "trend-reversal-impulse", "range-sweep")


def onsets(rows, source, range_name, minutes):
    """Decision at a completed bar's end; a model fill can use the next 1m open."""
    bars = completed_bars(rows, minutes)
    series = states([b[4] for b in bars], source, range_name, [b[2] for b in bars], [b[3] for b in bars], [b[5] for b in bars], [b[1] for b in bars],
                    [b[0] for b in bars])
    return {int(bars[i][0] + minutes * 60000): side for i, side in enumerate(series)
            if i > 0 and side and side != series[i - 1]}
