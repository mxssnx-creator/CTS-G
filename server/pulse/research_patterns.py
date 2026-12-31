"""Indications after the published intraday findings, from closed 1m candles of the coin and of BTC.

qh-mom / qh-flow   quarter-hour effect: the first minutes of the last n quarter hours (return / signed volume)
btc-lead           BTC moved, the coin has not yet (beta-adjusted) -> BTC's direction
resid              shock of the coin's return against BTC (screened follow and fade: short-horizon reversal)
mflow              money flow (close location x volume) over n bars, an OHLCV stand-in for order-flow imbalance
vshock             volume shock with a large body
vwap               stretch from the rolling VWAP
effic              efficient (straight) move over n bars
wick               long rejection wick on raised volume
exhaust            four closes one way on falling volume
day / session      move since the UTC day open / since the last 8 h funding time, in its own sigmas

Every family answers +1 / -1 / 0 per closed lane bar and reads only that bar and earlier ones.
"""
import numpy as np

NAMES = ("qh-mom", "qh-flow", "btc-lead", "resid", "mflow", "vshock", "vwap", "effic", "wick", "exhaust", "day",
         "session")


def _sum(x, n):
    """Sum of the latest n values, this one included (nan while fewer)."""
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.r_[0.0, x])
        out[n - 1:] = c[n:] - c[:-n]
    return out


def _prev(x, n):
    """Sum of the n values before this one."""
    return np.r_[np.nan, _sum(x, n)[:-1]]


def _dir(up, down):
    return up.astype(np.int8) - down.astype(np.int8)


def research(bars, columns, anchor, minutes, n):
    t, o, h, low, c, v, at = columns
    if n < 6 or minutes < 2:
        raise ValueError("research windows require at least six complete multi-minute bars")
    out = {k: np.zeros(len(c), np.int8) for k in NAMES}
    if len(c) <= n + 1:
        return out
    if anchor is None or not np.array_equal(anchor.t, bars.t):
        raise ValueError("research requires aligned BTC-USDT minute closes")
    o, h, low, c, v = (np.asarray(z, dtype=float) for z in (o, h, low, c, v))
    btc = np.asarray(anchor.c, dtype=float)[at]
    with np.errstate(divide="ignore", invalid="ignore"):
        # quarter hour: its first minute, held until the next one
        qi = np.flatnonzero(bars.t % 900_000 == 0)
        if len(qi) >= n:
            r = bars.c[qi] / bars.o[qi] - 1
            mean = _sum(r, n) / n
            sd = np.sqrt(np.maximum(_sum(r * r, n) / n - mean * mean, 0))
            z = mean / np.maximum(sd, 1e-12) * np.sqrt(n)
            vq = bars.v[qi]
            flow = _sum(np.sign(bars.c[qi] - bars.o[qi]) * vq, n) / np.maximum(_sum(vq, n), 1e-12)
            last = np.searchsorted(qi, at, side="right") - 1
            seen = last >= 0
            out["qh-mom"][seen] = _dir(z[last[seen]] > 1.0, z[last[seen]] < -1.0)
            out["qh-flow"][seen] = _dir(flow[last[seen]] > 0.3, flow[last[seen]] < -0.3)

        ret = np.r_[0.0, c[1:] / c[:-1] - 1]
        mkt = np.r_[0.0, btc[1:] / btc[:-1] - 1]
        sm, sr, smm, smr = _prev(mkt, n), _prev(ret, n), _prev(mkt * mkt, n), _prev(mkt * ret, n)
        var = smm / n - (sm / n) ** 2
        beta = np.clip((smr / n - (sm / n) * (sr / n)) / np.maximum(var, 1e-14), 0.0, 3.0)
        lead = mkt / np.maximum(np.sqrt(np.maximum(var, 0)), 1e-9)
        lag = ret * np.sign(mkt) < 0.5 * beta * np.abs(mkt)
        out["btc-lead"] = _dir((lead > 2.0) & lag, (lead < -2.0) & lag)
        resid = ret - np.nan_to_num(beta) * mkt
        rsd = np.sqrt(np.maximum(_prev(resid * resid, n) / n, 0))
        out["resid"] = _dir(resid > 2.5 * rsd, resid < -2.5 * rsd) * (rsd > 0)

        span = h - low
        clv = np.where(span > 0, (2 * c - h - low) / np.maximum(span, 1e-12), 0.0)
        mf = _sum(clv * v, n) / np.maximum(_sum(v, n), 1e-12)
        out["mflow"] = _dir(mf > 0.25, mf < -0.25)

        vol_avg = _prev(v, n) / n
        span_avg = _prev(span, n) / n
        body = c - o
        shock = (v > 3.0 * vol_avg) & (vol_avg > 0) & (np.abs(body) > span_avg)
        out["vshock"] = _dir(shock & (body > 0), shock & (body < 0))

        vwap = _sum((h + low + c) / 3 * v, n) / np.maximum(_sum(v, n), 1e-12)
        mc = _sum(c, n) / n
        csd = np.sqrt(np.maximum(_sum(c * c, n) / n - mc * mc, 0))
        out["vwap"] = _dir(c - vwap > 2.0 * csd, vwap - c > 2.0 * csd) * ((csd > 1e-9 * c) & (vwap > 0))

        path = _sum(np.abs(np.r_[0.0, np.diff(c)]), n)
        move = np.r_[np.full(n, np.nan), c[n:] - c[:-n]]
        eff = move / np.maximum(path, 1e-12)
        out["effic"] = _dir(eff > 0.6, eff < -0.6)

        big = (v > 1.5 * vol_avg) & (span > span_avg) & (span > 0)
        out["wick"] = _dir(big & (np.minimum(o, c) - low > 0.6 * span), big & (h - np.maximum(o, c) > 0.6 * span))

        step = np.sign(np.r_[0.0, np.diff(c)])
        run = _sum(step, 4)
        fading = np.r_[False, False, (v[2:] < v[1:-1]) & (v[1:-1] < v[:-2])]
        out["exhaust"] = _dir((run == 4) & fading, (run == -4) & fading)

        sd1 = np.sqrt(np.maximum(_prev(ret * ret, n * 4) / (n * 4), 0))
        idx = np.arange(len(c))
        for name, period in (("day", 86_400_000), ("session", 28_800_000)):
            key = t // period
            first = np.maximum.accumulate(np.where(np.r_[True, key[1:] != key[:-1]], idx, 0))
            bars_in = idx - first + 1
            z = (c / o[first] - 1) / np.maximum(sd1 * np.sqrt(bars_in), 1e-9)
            out[name] = _dir(z > 2.0, z < -2.0) * ((sd1 > 0) & (bars_in >= 3))
    return out
