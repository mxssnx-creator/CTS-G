#!/usr/bin/env python3
"""Every indication on 10-second candles, one day, all coins: each indication x candle length x direction x with / against it x exit is a Set of its own and runs through Base, Main and Real, with every Axis, Block and Relate
form beside each other. Kernels in numba, one process per share of the indications.

  scripts/ten_second_grid.py --candles DIR --contracts contracts.json [--history DIR] [--back N] --out grid.npz

DIR holds what scripts/fetch_gate_10s.py wrote (the newest day); --history the monthly arrays of scripts/flash_replay.py, which give the day before it. --back N reads the day N days before the end of the arrays instead.

An order: the signal is read at the close of a finished candle, the order opens at the open of the next candle with a trade (at most 30 seconds later: Gate's own close of a thin coin is an old price). Target = step x 0.1 %
plus the cost, stop = its percent plus the cost, never more than four targets; a stop that a candle jumped is filled at that candle's open; a candle that touches both counts as the stop. Out after four hours.
Stages, each on the Set's own results that closed before the signal: Base last 30 at PF 0.8, Main last 20 of Base's orders ("strong" at 0.8, "weak" under 1), Real last 20 at PF 1 after Axis, Block and Relate."""
import argparse, json, os, sys, time
import numpy as np
import numba as nb

COST, HOLD, DAY, WARM, WAIT = 0.0012, 1440, 8640, 5400, 3
TPS = (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 15, 18, 20, 25, 30)
SLS = (*(round(0.15 + 0.05 * k, 2) for k in range(8)), 0.75, 1.0, 1.5, 2.0)
TRAILS = tuple((s, arm, give) for s in (0.3, 0.5) for arm, give in ((0.2, 0.1), (0.3, 0.1), (0.3, 0.2), (0.5, 0.2), (0.5, 0.3), (0.8, 0.3), (1.0, 0.5), (1.5, 0.5)))      # stop, starts at, follows behind, percent
EXITS = tuple((t, s) for t in TPS for s in SLS if s <= (0.4 if t < 10 else 0.1) * t + 1e-9 and (t < 10 or s >= 0.3))      # as the TP grows the widest stop shrinks: four targets, from step 10 on one
FRAMES = (1, 3, 6, 30)
KINDS = (*(("direction", k, 1.0) for k in (5, 16, 48)), *(("move", k, q) for k in (5, 16, 48) for q in (1.5, 2.5)), *(("active", k, 1.0) for k in (5, 16, 48)), *(("channel", k, 0) for k in (10, 24, 96)), *(("turn", k, 0) for k in (5, 16, 48)),
         *(("rsi", k, q) for k in (3, 7, 14) for q in (20, 30)), ("rsi-50", 14, 50), ("psar", 1, 20), ("psar", 2, 20), ("psar", 5, 20), ("adx", 5, 30), ("adx", 5, 40), ("adx", 14, 20), ("adx", 14, 25), ("adx", 14, 30),
         ("rsi+psar", 7, 30), ("psar+adx", 14, 20), ("rsi+adx", 14, 20), ("rsi+psar+adx", 14, 20), ("boll", 20, 2.0), ("boll", 20, 3.0), ("ema", 9, 21), ("macd", 12, 26), ("supertrend", 10, 3), ("burst", 15, 4), ("burst", 60, 4),
         ("pin", 15, 0), ("sweep", 15, 0), ("sweep", 60, 0), ("engulf", 2, 0))
AXES = ("plain", "Axis last", "Axis prev", "Axis cont", "Axis pause", "Block", "Relate", "Relate -Active", "Block + Relate", "Axis + Block + Relate")
CHAINS = ("strong", "weak")
STAGES = ("tape", "base", "main", "real")
BLOCKS = (0.25, 0.5, 0.75, 1.0)


@nb.njit(cache=True)
def wilder(c, h, l, k):
    n = len(c); rsi = np.full(n, 50.0); adx = np.zeros(n); di = np.zeros(n, np.int8); up = down = p = m = s = 0.0
    for i in range(1, n):
        d = c[i] - c[i - 1]; up += (max(d, 0.0) - up) / k; down += (max(-d, 0.0) - down) / k
        rsi[i] = 100 * up / (up + down) if up + down > 0 else 50.0
        u, w = h[i] - h[i - 1], l[i - 1] - l[i]
        p += ((u if u > w and u > 0 else 0.0) - p) / k; m += ((w if w > u and w > 0 else 0.0) - m) / k
        s += ((100 * abs(p - m) / (p + m) if p + m > 0 else 0.0) - s) / k; adx[i] = s; di[i] = (p > m) - (p < m)
    return rsi, adx, di


@nb.njit(cache=True)
def sar(h, l, step, most):
    n = len(h); out = np.zeros(n, np.int8); up, at, best, v = True, l[0], h[0], step
    for i in range(1, n):
        at += v * (best - at)
        if up:
            at = min(at, l[i - 1], l[max(0, i - 2)])
            if l[i] < at: up, at, best, v = False, best, l[i], step
            elif h[i] > best: best = h[i]; v = min(most, v + step)
        else:
            at = max(at, h[i - 1], h[max(0, i - 2)])
            if h[i] > at: up, at, best, v = True, best, h[i], step
            elif l[i] < best: best = l[i]; v = min(most, v + step)
        out[i] = 1 if up else -1
    return out


@nb.njit(cache=True)
def ema(c, k):
    out = c.copy(); a = 2 / (k + 1)
    for i in range(1, len(c)): out[i] = out[i - 1] + a * (c[i] - out[i - 1])
    return out


@nb.njit(cache=True)
def supertrend(h, l, c, k, q):
    n = len(c); out = np.zeros(n, np.int8); atr = h[0] - l[0]; top, low, d = np.inf, -np.inf, 1
    for i in range(1, n):
        atr += (max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) - atr) / k; mid = (h[i] + l[i]) / 2
        a, b = mid + q * atr, mid - q * atr
        top = a if a < top or c[i - 1] > top else top; low = b if b > low or c[i - 1] < low else low
        d = 1 if c[i] > top else -1 if c[i] < low else d; out[i] = d
    return out


def roll(x, k, f):
    """max or min of the k values before each one"""
    out = np.full(len(x), np.nan); w = np.lib.stride_tricks.sliding_window_view(x, k); out[k:] = f(w[:-1], axis=1); return out


def states(o, h, l, c, t):
    """Per kind the direction its rule starts on every candle (0 = none)."""
    n = len(c); lc = np.log(c); r = np.diff(lc, prepend=lc[0]); w = min(240, n // 4)
    s2 = np.cumsum(r * r); s1 = np.cumsum(r); sd = np.full(n, np.nan); sd[w:] = np.sqrt(np.maximum((s2[w:] - s2[:-w]) / w - ((s1[w:] - s1[:-w]) / w) ** 2, 1e-18))
    mean = np.full(n, np.nan); ct = np.cumsum(t); mean[w:] = (ct[w:] - ct[:-w]) / w
    lag = lambda x, k: np.concatenate([np.full(k, np.nan), x[:-k]]); fresh = lambda d: np.where(np.nan_to_num(d) != np.nan_to_num(lag(d.astype(float), 1)), d, 0)
    sign = lambda x: np.sign(np.nan_to_num(x)); top, low, wil, out = {}, {}, {}, []
    span, up, down = np.maximum(h - l, 1e-12), h - np.maximum(o, c), np.minimum(o, c) - l; moved = np.cumsum(np.abs(np.diff(c, prepend=c[0]))); steps = np.cumsum(np.sign(np.diff(c, prepend=c[0])))
    edge = lambda k: (top.setdefault(k, roll(h, k, np.max)) if k not in top else top[k], low.setdefault(k, roll(l, k, np.min)) if k not in low else low[k])
    wild = lambda k: wil[k] if k in wil else wil.setdefault(k, wilder(c, h, l, k))
    for kind, k, q in KINDS:
        if kind in ("direction", "move", "active"):
            now = lc - lag(lc, k); before = lag(now, k); z = now / (sd * np.sqrt(k)); s = sign(now)
            if kind == "move": d = s * (np.abs(z) > q)
            elif kind == "direction": d = s * ((np.abs(now) >= np.maximum(0.001, q * sd * np.sqrt(k))) & (np.abs(before) >= np.maximum(0.001, q * sd * np.sqrt(k))) & (now * before < 0))
            else:
                a, b = roll(c, 2 * k, np.max), roll(c, 2 * k, np.min); m = (k + 1) // 2
                d = s * ((np.abs(now) >= np.maximum(0.002, q * sd * np.sqrt(k))) & (moved - lag(moved, k) >= lag(moved, k) - lag(moved, 2 * k)) & (np.where(s > 0, c > a * 1.0005, c < b * 0.9995)) & ((steps - lag(steps, m)) * s >= 0))
            d = fresh(np.nan_to_num(d))
        elif kind == "channel": a, b = edge(k); d = fresh((c > a) * 1.0 - (c < b))
        elif kind == "turn": then, last = lag(c, k), lag(c, 1); d = ((c > then) & (then >= last)) * 1.0 - ((c < then) & (then <= last))
        elif kind == "rsi": x = wild(k)[0]; y = lag(x, 1); d = ((y < q) & (x >= q)) * 1.0 - ((y > 100 - q) & (x <= 100 - q))
        elif kind == "rsi-50": d = fresh(np.sign(wild(k)[0] - 50))
        elif kind == "psar": d = fresh(sar(h, l, k / 100, q / 100))
        elif kind == "adx": _, x, di = wild(k); d = fresh(di * (x > q))
        elif kind == "rsi+psar": x = wild(k)[0]; y = lag(x, 1); p = sar(h, l, 0.02, 0.2); d = ((y < q) & (x >= q) & (p > 0)) * 1.0 - ((y > 100 - q) & (x <= 100 - q) & (p < 0))
        elif kind == "psar+adx": _, x, di = wild(k); p = fresh(sar(h, l, 0.02, 0.2)); d = p * ((x > q) & (di == p))
        elif kind == "rsi+adx": y, x, di = wild(k); p = fresh(di * (x > q)); d = p * ((y - 50) * p > 0)
        elif kind == "rsi+psar+adx": y, x, di = wild(k); p = sar(h, l, 0.02, 0.2); d = fresh(p * ((x > q) & (di == p) & ((y - 50) * p > 5)))
        elif kind == "boll": cs, cq = np.cumsum(c / c[0]), np.cumsum((c / c[0]) ** 2); x = c / c[0]; m = (cs - lag(cs, k)) / k; v = np.sqrt(np.maximum((cq - lag(cq, k)) / k - m * m, 1e-14)); d = fresh((x > m + q * v) * 1.0 - (x < m - q * v))
        elif kind == "ema": d = fresh(np.sign(ema(c, k) - ema(c, q)))
        elif kind == "macd": m = ema(c, k) - ema(c, q); d = fresh(np.sign(m - ema(m, 9)))
        elif kind == "supertrend": d = fresh(supertrend(h, l, c, k, float(q)))
        elif kind == "burst": a, b = edge(k); d = ((c > a) * 1.0 - (c < b)) * (t > q * mean)
        elif kind == "pin": a, b = edge(k); d = ((down > 0.6 * span) & (l <= b)) * 1.0 - ((up > 0.6 * span) & (h >= a))
        elif kind == "sweep": a, b = edge(k); d = ((l < b) & (c > b) & (down > 0.5 * span)) * 1.0 - ((h > a) & (c < a) & (up > 0.5 * span))
        else: po, pc = lag(o, 1), lag(c, 1); d = ((c > o) & (pc < po) & (c > po) & (o <= pc) & (np.abs(c - o) > 1.5 * np.abs(pc - po)) & (t > 2 * mean)) * 1.0 - ((c < o) & (pc > po) & (c < po) & (o >= pc) & (np.abs(c - o) > 1.5 * np.abs(pc - po)) & (t > 2 * mean))
        d = np.nan_to_num(d).astype(np.int8); d[:w] = 0; out.append(d)
    return np.array(out)


def signals(x):
    """[frame, kind, candle] on the 10-second line: a longer candle speaks on the 10-second candle that completes it."""
    n = len(x); out = np.zeros((len(FRAMES), len(KINDS), n), np.int8)
    for f, m in enumerate(FRAMES):
        k = n // m; y = x[n - k * m:].reshape(k, m, 5); out[f][:, n - k * m + m - 1::m] = states(y[:, 0, 0], y[:, :, 1].max(1), y[:, :, 2].min(1), y[:, -1, 3], y[:, :, 4].sum(1))
    return out


@nb.njit(cache=True)
def outcomes(x, tps, sls, trails, first):
    """Per side and signal candle: where the order opens, the candle each target and stop is reached (offset from the signal, HOLD + 9 = never), what the stop brings, and each trailing exit."""
    n = len(x); T, S, R = len(tps), len(sls), len(trails); never = 32000
    at = np.full(n, -1, np.int32); tp = np.full((2, T, n), never, np.int16); sl = np.full((2, S, n), never, np.int16); sn = np.zeros((2, S, n), np.float32)
    tr = np.full((2, R, n), never, np.int16); rn = np.zeros((2, R, n), np.float32); end = np.full(n, never, np.int16); en = np.zeros((2, n), np.float32)
    for i in range(first, n - 1):
        for j in range(i + 1, min(n, i + 1 + WAIT)):
            if x[j, 4] > 0: at[i] = j; break
        j = at[i]
        if j < 0: continue
        e = x[j, 0]; stop = min(n, j + HOLD)
        for d in range(2):
            s = 1 if d == 0 else -1; nt = ns = 0; gone = np.zeros(R, np.bool_); best = 0.0; left = R
            for k in range(j, stop):
                o = s * (x[k, 0] / e - 1); hi = s * (x[k, 1 if s > 0 else 2] / e - 1); lo = s * (x[k, 2 if s > 0 else 1] / e - 1)
                while ns < S and lo <= -sls[ns]: sl[d, ns, i] = k - i; sn[d, ns, i] = min(-sls[ns], o) - COST; ns += 1
                while nt < T and hi >= tps[nt]: tp[d, nt, i] = k - i; nt += 1
                if left:
                    for q in range(R):
                        if gone[q]: continue
                        lev = best - trails[q, 2] if best >= trails[q, 1] else -trails[q, 0]
                        if lo <= lev: tr[d, q, i] = k - i; rn[d, q, i] = min(lev, o) - COST; gone[q] = True; left -= 1
                    best = max(best, hi)
                if ns == S and left == 0: break
            if stop == j + HOLD:
                g = s * (x[stop - 1, 3] / e - 1) - COST; en[d, i] = g; end[i] = stop - 1 - i
                for q in range(R):
                    if not gone[q]: tr[d, q, i] = stop - 1 - i; rn[d, q, i] = g
    return at, tp, sl, sn, tr, rn, end, en


@nb.njit(cache=True)
def pf_ok(ring, m, N, least, weak):
    if m < N: return False
    g = l = 0.0
    for k in range(N):
        v = ring[(m - 1 - k) % len(ring)]
        if v > 0: g += v
        else: l -= v
    return g < least * l if weak else (g >= least * l and g > 0)


@nb.njit(cache=True, nogil=True)
def one_set(sig, start, end, side, X, at, tp, sl, sn, tr, rn, en_i, en_n, goal, dist, a, b, n, test, buf, st, hr, eh, xh, day):
    """One Set through every stage and form. sig: its signal candles, coin by coin. a, b: target and stop (b < 0: trailing exit a). st [chain, form, 6]: results; day [stage 0-2, chain, 3]."""
    m = 0; coin, sg, op, cl, net = buf; d = 0 if side > 0 else 1
    for c in range(len(start) - 1):
        free = -1
        for q in range(start[c], start[c + 1]):
            i = sig[q]
            if i <= free or at[c, i] < 0: continue
            if b < 0: x = tr[c, d, a, i]; y = rn[c, d, a, i]
            else:
                p, s = tp[c, d, a, i], sl[c, d, b, i]; x = min(p, s, en_i[c, i])
                if x >= 32000: y = 0.0
                elif s <= p and s <= en_i[c, i]: y = sn[c, d, b, i]
                elif p <= en_i[c, i]: y = goal
                else: y = en_n[c, d, i]
            if x >= 32000: break
            free = i + x
            if m >= len(coin): break
            coin[m] = c; sg[m] = i; cl[m] = i + x; net[m] = y; op[m] = at[c, i]; m += 1
    if not m: return 0
    # order numbers by signal candle and by closing candle
    byO = np.empty(m, np.int32); byC = np.empty(m, np.int32); h1 = np.zeros(n + 1, np.int32); h2 = np.zeros(n + 1, np.int32)
    for k in range(m): h1[sg[k] + 1] += 1; h2[cl[k] + 1] += 1
    for k in range(n): h1[k + 1] += h1[k]; h2[k + 1] += h2[k]
    for k in range(m): byO[h1[sg[k]]] = k; h1[sg[k]] += 1; byC[h2[cl[k]]] = k; h2[cl[k]] += 1
    R0 = np.zeros(32); R1 = np.zeros(32); m0 = m1 = 0; stage = np.zeros(m, np.int8)
    V = 10; Mr = np.zeros((2, 32)); Mm = np.zeros(2, np.int64); Rr = np.zeros((2, V, 32)); Rm = np.zeros((2, V), np.int64)
    los = np.zeros((2, V, 2), np.int64); defi = np.zeros((2, V, 2)); Ar = np.zeros((2, 4, 32)); Am = np.zeros((2, 4), np.int64); hold = np.zeros(2, np.int64); rest = np.zeros(2, np.int64)
    took = np.zeros((m, 2), np.int32); vol = np.zeros((m, 2, V), np.float32); adds = np.zeros((m, 4), np.float32); made = np.zeros((m, 2), np.int8); p2 = 0
    tgt = goal if b >= 0 else dist
    for o in range(m):
        k = byO[o]; now = sg[k]
        while p2 < m and cl[byC[p2]] < now:
            z = byC[p2]; p2 += 1; y = net[z]
            R0[m0 % 32] = y; m0 += 1
            if stage[z] & 1: R1[m1 % 32] = y; m1 += 1
            for g in range(2):
                if not stage[z] & (2 << g): continue
                Mr[g, Mm[g] % 32] = y; Mm[g] += 1
                if hold[g] > 0: hold[g] -= 1
                if rest[g] > 0: rest[g] -= 1
                elif Mm[g] >= 4 and not pf_ok(Mr[g], Mm[g], 4, 1.0, False): rest[g] = 8
                if pf_ok(Mr[g], Mm[g], 8, 1.0, False): hold[g] = 5
                extra = 0.0
                for w in range(4):
                    if adds[z, w] != 0: Ar[g, w, Am[g, w] % 32] = adds[z, w]; Am[g, w] += 1
                    if made[z, g] & (1 << w): extra += adds[z, w] / (1 + BLOCKS[w])
                for v in range(V):
                    if not took[z, g] & (1 << v): continue
                    whole = y * (1 + vol[z, g, v]) + (extra if v == 5 or v >= 8 else 0.0)
                    Rr[g, v, Rm[g, v] % 32] = whole; Rm[g, v] += 1
                    for r in range(2):
                        part = y * (1 + vol[z, g, v])
                        if y < 0: los[g, v, r] += 1; defi[g, v, r] -= part
                        elif los[g, v, r]:
                            defi[g, v, r] -= part
                            if defi[g, v, r] <= 0: los[g, v, r] = 0; defi[g, v, r] = 0.0
        base = pf_ok(R0, m0, 30, 0.8, False); s = 1 if base else 0
        if base:
            if pf_ok(R1, m1, 20, 0.8, False): s |= 2
            if pf_ok(R1, m1, 20, 1.0, True): s |= 4
        stage[k] = s; y = net[k]; T = now >= test; H = (cl[k] - test) // 360 if T else 0
        if T:
            for lv in range(3):
                for g in range(2):
                    if lv == 0 or (lv == 1 and base) or (lv == 2 and s & (2 << g)): day[lv, g, 0] += 1; day[lv, g, 1 if y > 0 else 2] += abs(y)
        if s < 2: continue
        if s & 6:                                                    # what each Block add would bring: made at the next trade after a close that far ahead
            c = coin[k]; e = X[c, op[k], 0]; sd = 1 if side > 0 else -1; w = 0; gross = y + COST
            for t in range(op[k], cl[k]):
                ahead = sd * (X[c, t, 3] / e - 1)
                while w < 4 and ahead >= BLOCKS[w] * dist and t + 1 <= cl[k] and X[c, t + 1, 4] > 0:
                    price = X[c, t + 1, 0]; adds[k, w] = sd * (e * (1 + sd * gross) / price - 1) - COST; w += 1
                if w == 4: break
        run = longest = 0
        for q in range(min(m1, 20)):
            if R1[(m1 - 1 - q) % 32] < 0: run += 1; longest = max(longest, run)
            else: run = 0
        for g in range(2):
            if not s & (2 << g): continue
            last = pf_ok(Mr[g], Mm[g], 4, 1.0, False); prev = False
            if Mm[g] >= 12:
                gn = ls = 0.0
                for q in range(4, 12):
                    v_ = Mr[g, (Mm[g] - 1 - q) % 32]
                    if v_ > 0: gn += v_
                    else: ls -= v_
                prev = gn >= ls and gn > 0
            for w in range(4):
                if adds[k, w] != 0 and pf_ok(Ar[g, w], Am[g, w], 10, 1.0, False): made[k, g] |= 1 << w
            for v in range(V):
                if v == 1 and not last or v == 2 and not prev or v == 3 and hold[g] <= 0 or v == 4 and rest[g] > 0 or v == 9 and not last: continue
                took[k, g] |= 1 << v; up = 0.0
                if v >= 6:
                    most = max(1.0, 6.0 * min(1.0, tgt / dist)); a0 = longest <= 2 and los[g, v, 0] > 0; a2 = 3 <= longest <= 6 and los[g, v, 1] > 2
                    if v != 7 and a0: up = min(most, defi[g, v, 0] / tgt)
                    if v != 6 and a2: up = min(most, defi[g, v, 1] / tgt)
                vol[k, g, v] = up
                if pf_ok(Rr[g, v], Rm[g, v], 20, 1.0, False):
                    r = st[g, v] if T else np.zeros(9); part = y * (1 + up); r[0] += 1; r[1 if y > 0 else 2] += abs(part); extra = 0.0
                    if v == 5 or v >= 8:
                        for w in range(4):
                            if made[k, g] & (1 << w): z_ = adds[k, w] / (1 + BLOCKS[w]); extra += z_; r[3] += 1; r[4 if z_ > 0 else 5] += abs(z_)
                    if up > 0: r[6] += 1; r[7 if y > 0 else 8] += abs(y * up)
                    whole = part + extra
                    if T and 0 <= H < 24: hr[g, v, H] += whole
                    if T: eh[g, v, d, now, 0 if whole > 0 else 1] += abs(whole)
                    xh[g, v, d, cl[k], 0 if whole > 0 else 1] += abs(whole)
    return m


def load(a):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import flash_replay as fr
    from datetime import datetime, timezone
    size = {c["name"]: float(c["quanto_multiplier"]) for c in json.load(open(a.contracts))}
    names = sorted(f[:-5] for f in os.listdir(a.candles) if f.endswith("-USDT.json")); man = json.load(open(os.path.join(a.candles, "capture.json")))
    end = (man["end"] // 10) - a.back * DAY; n = WARM + 2 * DAY; first = end - n; rows, kept = [], []
    months = sorted({datetime.fromtimestamp(t * 10, timezone.utc).strftime("%Y%m") for t in (first, end)})
    for s in names:
        x = fr.Tape(a.history, s, months).read(first, end)
        if not a.back:
            y = np.array(json.load(open(os.path.join(a.candles, s + ".json")))); y[:, 5] *= y[:, 4] * size.get(s.replace("-", "_"), 1.0); k = (y[:, 0] // 10000).astype(int) - first; ok = (k >= 0) & (k < n); x[k[ok]] = y[ok, 1:]
        bad = ~np.isfinite(x[:, 3])
        if bad[WARM // 2:].mean() > 0.02: continue
        last = np.maximum.accumulate(np.where(bad, -1, np.arange(n))); hole = bad & (last >= 0); x[hole, :4] = x[last[hole], 3][:, None]; x[hole, 4] = 0
        if bad[0]: g = np.argmax(~bad); x[:g, :4] = x[g, 0]; x[:g, 4] = 0
        rows.append(x); kept.append(s)
    return kept, np.array(rows), first, end


def share(job):
    """All Sets of some (frame, kind) pairs."""
    out = []; n = X.shape[1]; test = n - DAY; buf = (np.empty(3_000_000, np.int32), np.empty(3_000_000, np.int32), np.empty(3_000_000, np.int32), np.empty(3_000_000, np.int32), np.empty(3_000_000, np.float64)); E = len(EXITS) + len(TRAILS)
    EH = np.zeros((2, 10, 2, n, 2), np.float32); XH = np.zeros_like(EH)
    for f, k in job:
        G = SIG[:, f, k]
        for d in (1, -1):
            hit = [np.nonzero(G[c] == d)[0] for c in range(len(G))]; hit = [h[h >= WARM] for h in hit]; start = np.cumsum([0] + [len(h) for h in hit]); sig = np.concatenate(hit).astype(np.int32)
            for mode in (1, -1):
                ST = np.zeros((E, 2, 10, 9)); HR = np.zeros((E, 2, 10, 24)); DY = np.zeros((E, 3, 2, 3))
                for e in range(E):
                    if e < len(EXITS): t, s = EXITS[e]; a, b, goal, dist = TPS.index(t), SLS.index(s), t / 1000, s / 100 + COST
                    else: q = e - len(EXITS); a, b, goal, dist = q, -1, 0.0, TRAILS[q][0] / 100 + COST
                    one_set(sig, start, None, d * mode, X, *OUT, goal, dist, a, b, n, test, buf, ST[e], HR[e], EH, XH, DY[e])
                out.append((f, k, d * mode, mode, len(sig), ST, HR, DY))
    return out, EH, XH


def main():
    global X, SIG, OUT
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); p.add_argument("--candles", required=True); p.add_argument("--contracts", required=True); p.add_argument("--history", required=True)
    p.add_argument("--back", type=int, default=0); p.add_argument("--jobs", type=int, default=4); p.add_argument("--out", required=True); p.add_argument("--kinds", default=""); p.add_argument("--check", type=int, default=0); a = p.parse_args()
    from multiprocessing import get_context
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.time(); names, X, first, end = load(a); n = X.shape[1]; print(f"{len(names)} coins, {n} candles, {time.time() - t0:.0f} s", flush=True)
    tps = np.array([t / 1000 + COST for t in TPS]); sls = np.array([s / 100 + COST for s in SLS]); trs = np.array(TRAILS) / 100; trs[:, 0] += COST
    ctx = get_context("fork"); outcomes(X[0, :3000].copy(), tps, sls, trs, 2900); signals(X[0])
    def work(c): return signals(X[c]), outcomes(X[c], tps, sls, trs, WARM)
    global _w; _w = work
    with ctx.Pool(a.jobs) as q: r = q.map(_call, range(len(names)), 2)
    SIG = np.array([x[0] for x in r]); at, tp, sl, sn, tr, rn, en_i, en_n = (np.array([x[1][i] for x in r]) for i in range(8)); OUT = (at, tp, sl, sn, tr, rn, en_i, en_n); del r
    print(f"signals {int((SIG[:, :, :, WARM:] != 0).sum())}, exits known, {time.time() - t0:.0f} s", flush=True)
    if a.check: bad = check(a.check); print(f"{a.check} Sets read again in plain Python, {len(bad)} differ", bad[:2]); return
    jobs = [(f, k) for f in range(len(FRAMES)) for k in range(len(KINDS)) if not a.kinds or KINDS[k][0] in a.kinds.split(",")]; weight = lambda j: -int((SIG[:, j[0], j[1]] != 0).sum()); jobs.sort(key=weight)
    with ctx.Pool(a.jobs) as q: r = list(q.imap_unordered(share, [jobs[i::a.jobs * 6] for i in range(a.jobs * 6)]))
    rows = sorted((x for part, _, _ in r for x in part), key=lambda x: x[:4])
    np.savez_compressed(a.out, key=np.array([x[:5] for x in rows]), st=np.array([x[5] for x in rows], np.float32), hr=np.array([x[6] for x in rows], np.float32), dy=np.array([x[7] for x in rows], np.float32), eh=sum(x[1] for x in r), xh=sum(x[2] for x in r), names=names, first=first, end=end)
    dy = np.array([x[7] for x in rows]).sum((0, 1)); st = np.array([x[5] for x in rows]).sum((0, 1)); print("tape orders %d PF %.3f" % (dy[0, 0, 0], dy[0, 0, 1] / dy[0, 0, 2]), "base %d %.3f" % (dy[1, 0, 0], dy[1, 0, 1] / dy[1, 0, 2]))
    for g in range(2):
        print(CHAINS[g], "main %d %.3f" % (dy[2, g, 0], dy[2, g, 1] / dy[2, g, 2]), *("| %s %d %.3f" % (AXES[v], st[g, v, 0], (st[g, v, 1] + st[g, v, 4]) / max(st[g, v, 2] + st[g, v, 5], 1e-9)) for v in range(10)))
    print(f"{len(rows) * (len(EXITS) + len(TRAILS))} Sets, {time.time() - t0:.0f} s")


def check(sets):
    """Sets drawn at random against a plain reading of the rules in ordinary Python: the orders from the candles, the stages from lists. Returns the differing ones."""
    import random
    rnd, bad, seen, n, test = random.Random(7), [], 0, X.shape[1], X.shape[1] - DAY; at = OUT[0]; E = len(EXITS) + len(TRAILS)
    good = lambda w, k, least, weak=False: len(w) >= k and ((lambda g, l: g < least * l if weak else g >= least * l and g > 0)(sum(x for x in w[-k:] if x > 0), -sum(x for x in w[-k:] if x < 0)))
    while seen < sets:
        f, k, d, mode, e = rnd.randrange(4), rnd.randrange(len(KINDS)), rnd.choice((1, -1)), rnd.choice((1, -1)), rnd.randrange(E); hit = [[i for i in np.nonzero(SIG[c, f, k] == d)[0] if i >= WARM] for c in range(len(X))]
        if not 200 < sum(map(len, hit)) < 9000: continue
        seen += 1; side, orders = d * mode, []; trail = e >= len(EXITS); t, sp = (0, 0) if trail else EXITS[e]; q = TRAILS[e - len(EXITS)] if trail else None
        for c, rows in enumerate(hit):
            free, x = -1, X[c]
            for i in rows:
                j = next((j for j in range(i + 1, min(n, i + 1 + WAIT)) if x[j, 4] > 0), None)
                if i <= free or j is None or i >= n - 1: continue
                entry, best, got = x[j, 0], 0.0, None
                for z in range(j, min(n, j + HOLD)):
                    a, b = (x[z, 1], x[z, 2]) if side > 0 else (x[z, 2], x[z, 1]); a, b, o = (side * (v / entry - 1) for v in (a, b, x[z, 0]))
                    level = -(sp / 100 + COST) if not trail else best - q[2] / 100 if best >= q[1] / 100 else -(q[0] / 100 + COST)
                    if b <= level: got = min(level, o) - COST
                    elif not trail and a >= t / 1000 + COST: got = t / 1000
                    elif z == j + HOLD - 1: got = side * (x[z, 3] / entry - 1) - COST
                    if got is not None: break
                    best = max(best, a)
                if got is None: break
                free = z; orders.append((i, c, z, got))
        orders.sort(key=lambda r: (r[0], r[1])); plain = [[0, 0.0, 0.0] for _ in range(7)]; info = {}
        for r in orders:
            i, c, z, y = r; closed = sorted((o for o in info if o[2] < i), key=lambda o: (o[2], o[1], o[0])); base = good([o[3] for o in closed], 30, 0.8); w1 = [o[3] for o in closed if info[o][0]]
            strong, weak = base and good(w1, 20, 0.8), base and good(w1, 20, 1.0, True); s2, w2 = [o[3] for o in closed if info[o][1]], [o[3] for o in closed if info[o][2]]
            lasts = strong and good(s2, 4, 1.0); a2 = [o[3] for o in closed if info[o][3]]; info[r] = (base, strong, weak, lasts)
            if i >= test:
                for hit_, row in zip((True, base, strong, weak, strong and good(s2, 20, 1.0), weak and good(w2, 20, 1.0), lasts and good(a2, 20, 1.0)), plain):
                    if hit_: row[0] += 1; row[1 if y > 0 else 2] += abs(y)
        flat = [np.array([i for i in h], np.int32) for h in hit]; ST, HR, DY = np.zeros((2, 10, 9)), np.zeros((2, 10, 24)), np.zeros((3, 2, 3)); EH = np.zeros((2, 10, 2, n, 2), np.float32); buf = tuple(np.empty(100000, np.int32) for _ in range(4)) + (np.empty(100000),)
        a, b, goal, dist = (e - len(EXITS), -1, 0.0, q[0] / 100 + COST) if trail else (TPS.index(t), SLS.index(sp), t / 1000, sp / 100 + COST)
        one_set(np.concatenate(flat), np.cumsum([0] + [len(h) for h in flat]), None, side, X, *OUT, goal, dist, a, b, n, test, buf, ST, HR, EH, EH.copy(), DY)
        mine = [DY[0, 0], DY[1, 0], DY[2, 0], DY[2, 1], ST[0, 0, :3], ST[1, 0, :3], ST[0, 1, :3]]
        if any(abs(float(u) - float(v)) > 1e-4 * max(1, abs(v)) for x_, y_ in zip(mine, plain) for u, v in zip(x_, y_)): bad.append((f, KINDS[k], side, mode, e, [list(map(float, x_)) for x_ in mine], plain))
    return bad


def _call(c): return _w(c)


if __name__ == "__main__":
    main()
