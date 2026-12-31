"""Fine-tuned RSI, Parabolic SAR, ADX/DMI and direction / move / active families, on closed lane bars.

Every family answers +1 / -1 / 0 per bar (the state; an entry is the bar it begins) and reads only that bar and
earlier ones. The window is the indicator period.

rsi-<b>-rev    RSI left the band again: rose back above <b> (+1) / fell back below 100-<b> (-1)
rsi-<b>-ext    RSI is inside the band: below <b> (+1) / above 100-<b> (-1)
rsi-mid        RSI crossed 50
psar-<s>-<m>   SAR flip with acceleration step s % and maximum m % (window 14 only: SAR has no period)
adx-<t>-cross  +DI / -DI order while ADX is above <t>
adx-<t>-rise   the same, only while ADX is rising
direction      close above / below its mean, both sloping the same way
move-<k>       move over the window beyond <k>/10 ATR x sqrt(window)
active-<k>     bar range and volume both <k>/10 x their average, direction of the bar
<a>+adx        momentum entry only while ADX is above 20 and the DI order agrees
<a>+flat       RSI reversion only while ADX is below 20 (a ranging market)
<a>+dir        <a> only while "direction" agrees
"""
import numpy as np

import strategy_core as sc

BANDS = (15, 20, 25, 30, 35)
PSARS = ((1, 10), (1, 20), (2, 20), (3, 20), (4, 40))
ADX = (18, 22, 25, 30, 35)
MOVES = (8, 12, 16, 24)
ACTIVE = (13, 18, 25)
WINDOWS = (5, 7, 9, 14, 21, 28)
# entries of one family confirmed by the state of another
REVERSIONS = ("rsi-20-rev", "rsi-30-rev", "rsi-25-ext")
MOMENTUM = ("rsi-mid", "psar-1-20", "psar-2-20", "move-12", "active-18")
CONFIRMED = tuple((a, b) for a in REVERSIONS for b in ("flat", "dir")) + tuple((a, b) for a in MOMENTUM for b in ("adx", "dir"))
NAMES = (tuple(f"rsi-{b}-{m}" for b in BANDS for m in ("rev", "ext")) + ("rsi-mid",)
         + tuple(f"psar-{s}-{m}" for s, m in PSARS) + tuple(f"adx-{t}-{m}" for t in ADX for m in ("cross", "rise"))
         + ("direction",) + tuple(f"move-{k}" for k in MOVES) + tuple(f"active-{k}" for k in ACTIVE))
NAMES += tuple(f"{a}+{b}" for a, b in CONFIRMED)


def _wilder(x, p):
    out = np.empty(len(x))
    sc.lib().wilder(len(x), np.ascontiguousarray(x, dtype=np.float64), p, out)
    return out


def _dir(up, down):
    return up.astype(np.int8) - down.astype(np.int8)


def _prev(x, n):
    """Mean of the n values before this one (nan while fewer)."""
    out = np.full(len(x), np.nan)
    if len(x) > n:
        c = np.cumsum(np.r_[0.0, x])
        out[n:] = (c[n:-1] - c[:-n - 1]) / n
    return out


def tuned(t, o, h, low, c, v, n):
    o, h, low, c, v = (np.ascontiguousarray(x, dtype=np.float64) for x in (o, h, low, c, v))
    out = {k: np.zeros(len(c), np.int8) for k in NAMES}
    if len(c) < max(3 * n, 10):
        return out
    d = np.diff(c, prepend=c[:1])
    up, dn = _wilder(np.maximum(d, 0.0), n), _wilder(np.maximum(-d, 0.0), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        rsi = 100.0 - 100.0 / (1.0 + up / dn)
    rsi = np.where(dn == 0, np.where(up == 0, 50.0, 100.0), rsi)
    warm = np.arange(len(c)) >= 2 * n  # the Wilder averages have settled
    was = np.r_[50.0, rsi[:-1]]
    for b in BANDS:
        out[f"rsi-{b}-rev"] = _dir((was < b) & (rsi >= b) & warm, (was > 100 - b) & (rsi <= 100 - b) & warm)
        out[f"rsi-{b}-ext"] = _dir((rsi < b) & warm, (rsi > 100 - b) & warm)
    out["rsi-mid"] = _dir((was <= 50) & (rsi > 50) & warm, (was >= 50) & (rsi < 50) & warm)

    if n == 14:
        sar = np.empty(len(c), np.int8)
        for s, m in PSARS:
            sc.lib().psar(len(c), h, low, s / 100.0, m / 100.0, sar)
            flip = np.r_[False, sar[1:] != sar[:-1]]
            out[f"psar-{s}-{m}"] = np.where(flip & warm, sar, 0).astype(np.int8)

    prev = np.r_[c[:1], c[:-1]]
    tr = np.maximum(h - low, np.maximum(np.abs(h - prev), np.abs(low - prev)))
    up_move = np.diff(h, prepend=h[:1])
    down_move = -np.diff(low, prepend=low[:1])
    atr = np.maximum(_wilder(tr, n), 1e-12)
    pdi = _wilder(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), n) / atr
    mdi = _wilder(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), n) / atr
    with np.errstate(divide="ignore", invalid="ignore"):
        dx = np.nan_to_num(100.0 * np.abs(pdi - mdi) / (pdi + mdi))
    adx = _wilder(dx, n)
    rising = np.r_[False, adx[1:] > adx[:-1]]
    for level in ADX:
        strong = (adx > level) & warm
        out[f"adx-{level}-cross"] = _dir(strong & (pdi > mdi), strong & (mdi > pdi))
        out[f"adx-{level}-rise"] = _dir(strong & rising & (pdi > mdi), strong & rising & (mdi > pdi))

    with np.errstate(invalid="ignore"):
        mean = np.r_[np.nan, _prev(c, n)[1:]]
        slope = mean - np.r_[np.full(n // 2 + 1, np.nan), mean[:-(n // 2 + 1)]]
        out["direction"] = _dir((c > mean) & (slope > 0), (c < mean) & (slope < 0))
        move = c - np.r_[np.full(n, np.nan), c[:-n]]
        base = _prev(tr, 3 * n) * np.sqrt(n)
        for k in MOVES:
            out[f"move-{k}"] = _dir(move > k / 10 * base, move < -k / 10 * base)
        rng, vol = _prev(tr, n), _prev(v, n)
        for k in ACTIVE:
            busy = (tr > k / 10 * rng) & (v > k / 10 * vol) & (vol > 0)
            out[f"active-{k}"] = _dir(busy & (c > o), busy & (c < o))
    strong = (adx > 20) & warm
    confirm = {"adx": _dir(strong & (pdi > mdi), strong & (mdi > pdi)), "dir": out["direction"]}
    ranging = (adx < 20) & warm
    for a, b in CONFIRMED:
        keep = ranging if b == "flat" else out[a] == confirm[b]
        out[f"{a}+{b}"] = np.where(keep, out[a], 0).astype(np.int8)
    return out
