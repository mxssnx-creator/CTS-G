"""10-second Gate simulation. Each indication, candle length, side and with/against is a config.
Each exit and side has its own last-N Base lane and last-N Real lane. A lane stays shut until it holds N closes, and it opens only when that window's profit factor is at least its minimum. After a pass it holds for Next closes; after a fail it skips Pause closes. Real is taught only by orders that passed Base. No Axis, Block, Relate or DCA. The cost is paid once, on the fill."""
import argparse, gc, json, os, sys, time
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
def frame_signals(x, m):
    """One candle length: [kind, candle], spoken on the 10-second candle that completes the bar."""
    n = len(x); k = n // m; out = np.zeros((len(KINDS), n), np.int8)
    y = x[n - k * m:].reshape(k, m, 5)
    out[:, n - k * m + m - 1::m] = states(y[:, 0, 0], y[:, :, 1].max(1), y[:, :, 2].min(1), y[:, -1, 3], y[:, :, 4].sum(1))
    return out


def signals(x):
    """[frame, kind, candle] on the 10-second line: a longer candle speaks on the 10-second candle that completes it."""
    n = len(x); out = np.zeros((len(FRAMES), len(KINDS), n), np.int8)
    for f, m in enumerate(FRAMES):
        out[f] = frame_signals(x, m)
    return out


def _exit_tables():
    """Fixed exits, then trails. goal is the named target (0 for a trail, which fills from the trail table)."""
    E = len(EXITS) + len(TRAILS)
    is_trail = np.zeros(E, np.int8); a_of = np.zeros(E, np.int16); b_of = np.zeros(E, np.int16); goal = np.zeros(E)
    for e, (t, s) in enumerate(EXITS):
        a_of[e] = TPS.index(t); b_of[e] = SLS.index(s); goal[e] = t / 1000
    base = len(EXITS)
    for q in range(len(TRAILS)):
        e = base + q; is_trail[e] = 1; a_of[e] = q; b_of[e] = -1
    return is_trail, a_of, b_of, goal


def _by_candle(sig, start, n):
    if start[-1] == 0:
        return np.zeros(0, np.int32), np.zeros(n + 1, np.int64)
    stream_of = np.repeat(np.arange(len(start) - 1, dtype=np.int32), np.diff(start))
    order = np.argsort(sig, kind="mergesort")
    own = stream_of[order]
    bstart = np.zeros(n + 1, np.int64)
    bstart[1:] = np.cumsum(np.bincount(sig[order], minlength=n))
    return own, bstart


def _streams(frame, kinds, C):
    """Fires in kind, then + side, then − side, then coin. That order is the FIFO order of a shared close."""
    sigs, start, coin_of, dir_of, kind_of = [], [0], [], [], []
    for k in kinds:
        for sign in (1, -1):
            for c in range(C):
                hit = np.nonzero(frame[c, k] == sign)[0]
                hit = hit[hit >= WARM].astype(np.int32)
                sigs.append(hit); start.append(start[-1] + len(hit)); coin_of.append(c); dir_of.append(sign); kind_of.append(k)
    sig = np.concatenate(sigs) if start[-1] else np.zeros(0, np.int32)
    return sig, np.asarray(start, np.int64), np.asarray(coin_of, np.int32), np.asarray(dir_of, np.int8), np.asarray(kind_of, np.int16)


def _prepare(X, mlen, kinds, C):
    n = X.shape[1]; frame = np.empty((C, len(KINDS), n), np.int8); fired = 0
    for c in range(C):
        frame[c] = frame_signals(X[c], mlen)
        fired += int((frame[c, :, WARM:] != 0).sum())
    sig, start, coin_of, dir_of, kind_of = _streams(frame, kinds, C)
    owner, bstart = _by_candle(sig, start, n)
    del frame
    return fired, owner, bstart, coin_of, dir_of, kind_of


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


def rss_mb():
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return 0.0


def _pf(row):
    return row[1] / row[2] if row[2] > 0 else (float("inf") if row[1] > 0 else 0.0)


def main():
    global X, OUT, T0
    import lane_book
    lane_book.self_test()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--candles", required=True); p.add_argument("--contracts", required=True); p.add_argument("--history", required=True)
    p.add_argument("--back", type=int, default=0); p.add_argument("--jobs", type=int, default=1); p.add_argument("--out", required=True)
    p.add_argument("--kinds", default=""); p.add_argument("--coins", type=int, default=0); p.add_argument("--check", type=int, default=0)
    a = p.parse_args()
    t0 = time.time(); names, X, first, end = load(a); T0 = t0
    if a.coins:
        names, X = names[:a.coins], X[:a.coins]
    X = np.ascontiguousarray(X, np.float32); gc.collect()
    n = X.shape[1]
    print(f"{len(names)} coins, {n} candles, {X.dtype}, {time.time() - t0:.0f} s, rss {rss_mb():.0f} MB", flush=True)
    # stop distance is the named percent. The cost is subtracted once, on the fill, inside outcomes.
    tps = np.array([t / 1000 + COST for t in TPS]); sls = np.array([s / 100 for s in SLS]); trs = np.array(TRAILS) / 100
    print("compiling lanes", flush=True)
    lane_book.compile_lanes()
    tiny = np.ascontiguousarray(X[0, :4000]); outcomes(tiny, tps, sls, trs, 3500); del tiny; gc.collect()
    print(f"compiled, {time.time() - t0:.0f} s, rss {rss_mb():.0f} MB", flush=True)
    C = len(names); T, S, R = len(tps), len(sls), len(trs)
    at = np.empty((C, n), np.int32); tp = np.empty((C, 2, T, n), np.int16); sl = np.empty((C, 2, S, n), np.int16); sn = np.empty((C, 2, S, n), np.float32)
    tr = np.empty((C, 2, R, n), np.int16); rn = np.empty((C, 2, R, n), np.float32); en_i = np.empty((C, n), np.int16); en = np.empty((C, 2, n), np.float32)
    print(f"exit tables {sum(z.nbytes for z in (at, tp, sl, sn, tr, rn, en_i, en)) / 1e6:.0f} MB, rss {rss_mb():.0f} MB", flush=True)
    for c in range(C):
        a1, tp1, sl1, sn1, tr1, rn1, e1, en1 = outcomes(X[c], tps, sls, trs, WARM)
        at[c], tp[c], sl[c], sn[c], tr[c], rn[c], en_i[c], en[c] = a1, tp1, sl1, sn1, tr1, rn1, e1, en1
        if c % 25 == 24 or c + 1 == C:
            print(f"exits {c + 1}/{C}, {time.time() - t0:.0f} s, rss {rss_mb():.0f} MB", flush=True)
    OUT = (at, tp, sl, sn, tr, rn, en_i, en)
    del a1, tp1, sl1, sn1, tr1, rn1, e1, en1; gc.collect()
    print(f"exits known, {time.time() - t0:.0f} s, rss {rss_mb():.0f} MB", flush=True)
    is_trail, a_of, b_of, goal = _exit_tables()
    E = len(goal)
    tp_of = np.zeros(E, np.int16)
    for e, (step, _s) in enumerate(EXITS):
        tp_of[e] = TPS.index(step)
    tp_of[len(EXITS):] = len(TPS)
    rows = np.array(lane_book.PRESETS, np.float64)
    bn, bpf, bp, bx, rn_, rpf, rp, rx = lane_book._params(rows)
    K = len(rows); nstep = len(TPS) + 1
    ncfg = len(FRAMES) * len(KINDS) * 4
    stats = np.zeros((K, nstep, 4)); shours = np.zeros((K, nstep, 24, 4))
    cfg_stats = np.zeros((K, ncfg, nstep, 4)); cfg_hours = np.zeros((K, ncfg, nstep, 24, 4))
    print(f"per-config search {cfg_hours.nbytes / 1e6:.0f} MB, rss {rss_mb():.0f} MB", flush=True)
    kinds = [k for k in range(len(KINDS)) if not a.kinds or KINDS[k][0] in a.kinds.split(",")]
    test = n - DAY
    for f, mlen in enumerate(FRAMES):
        label = f"{mlen * 10}s" if mlen < 6 else f"{mlen / 6:g}m"
        fired, owner, bstart, coin_of, dir_of, kind_of = _prepare(X, mlen, kinds, C)
        print(f"signals {label}, {fired} fires, {time.time() - t0:.0f} s, rss {rss_mb():.0f} MB", flush=True)
        lane_book.sweep_frame(owner, bstart, coin_of, dir_of, kind_of, f, len(KINDS), WARM, *OUT, is_trail, a_of, b_of, goal, bn, bpf, bp, bx, rn_, rpf, rp, rx, tp_of, test, stats, shours, cfg_stats, cfg_hours)
        print(f"sweep {label}, {time.time() - t0:.0f} s, rss {rss_mb():.0f} MB", flush=True)
        del owner, bstart, coin_of, dir_of, kind_of; gc.collect()
    choice, step_on, keep, picked, picked_hour, meta, avg, trials = lane_book.choose(cfg_stats, cfg_hours, rpf)
    del cfg_stats, cfg_hours; gc.collect()
    names_step = [f"{t / 10:.2f}%" for t in TPS] + ["trail"]
    for s, name in enumerate(names_step):
        k = int(choice[s]); n_, g, loss, _w = picked[s]; pfv = _pf((n_, g, loss, _w))
        floor = meta[s, 1]
        pool = stats[k, s]
        if step_on[s] and (n_ < 300 or pfv + 1e-4 < floor):
            raise SystemExit(f"step {name} marked on under its minimum PF")
        print(f"step {name} preset {k} {'ON' if step_on[s] else 'off'} kept n {n_:.0f} PF {pfv:.3f} hours {meta[s, 5]:.0f}/{meta[s, 4]:.0f} ({100 * meta[s, 3]:.0f}%) ddt {meta[s, 2]:.0f}h samples {meta[s, 0]:.0f} floor {floor:.2f} conc {meta[s, 6]:.2f} pool n {pool[0]:.0f} PF {_pf(pool):.3f} configs {int(keep[s].sum())} lane N {int(rows[k, 4])} min {rows[k, 5]:.2f} pause {int(rows[k, 6])} next {int(rows[k, 7])}", flush=True)
    base_n = np.zeros(E, np.int32); base_pf = np.zeros(E); base_pause = np.zeros(E, np.int32); base_next = np.ones(E, np.int32)
    real_n = np.zeros(E, np.int32); real_pf = np.zeros(E); real_pause = np.zeros(E, np.int32); real_next = np.ones(E, np.int32)
    for e in range(E):
        k = int(choice[int(tp_of[e])])
        base_n[e], base_pf[e], base_pause[e], base_next[e] = rows[k, 0], rows[k, 1], rows[k, 2], rows[k, 3]
        real_n[e], real_pf[e], real_pause[e], real_next[e] = rows[k, 4], rows[k, 5], rows[k, 6], rows[k, 7]
    ncfg = len(FRAMES) * len(KINDS) * 4
    stage_exit = np.zeros((E, 3, 4)); cfg_stage = np.zeros((ncfg, 3, 4)); cfg_exit = np.zeros((ncfg, E, 4))
    cfg_hour = np.zeros((ncfg, 24, 4)); cfg_min = np.zeros((ncfg, DAY // 6))
    print(f"report pass, {int(step_on.sum())}/{nstep} steps on, rss {rss_mb():.0f} MB", flush=True)

    def save():
        part = a.out + ".part.npz"
        np.savez_compressed(part, stage="lanes-minpf", stage_exit=stage_exit, cfg_stage=cfg_stage, cfg_exit=cfg_exit, cfg_hour=cfg_hour, cfg_min=cfg_min, names=np.array(names), first=first, end=end, presets=rows, choice=choice, step_on=step_on, sweep=stats, sweep_hour=shours, picked=picked, picked_hour=picked_hour, meta=meta, avg=avg, trials=trials)
        os.replace(part, a.out)

    for f, mlen in enumerate(FRAMES):
        label = f"{mlen * 10}s" if mlen < 6 else f"{mlen / 6:g}m"
        _fired, owner, bstart, coin_of, dir_of, kind_of = _prepare(X, mlen, kinds, C)
        opened = lane_book.report_frame(owner, bstart, coin_of, dir_of, kind_of, f, len(KINDS), WARM, *OUT, is_trail, a_of, b_of, goal, base_n, base_pf, base_pause, base_next, real_n, real_pf, real_pause, real_next, step_on, keep, tp_of, test, stage_exit, cfg_stage, cfg_exit, cfg_hour, cfg_min)
        save()
        tape, base, rr = (cfg_stage[:, lv].sum(0) for lv in range(3))
        real = cfg_stage[:, 2]
        on = int(((real[:, 0] >= 200) & (real[:, 1] >= real[:, 2]) & (real[:, 1] > 0)).sum())
        print(f"book {label} opened {opened}, tape {tape[0]:.0f} PF {_pf(tape):.3f}, base {base[0]:.0f} PF {_pf(base):.3f}, real {rr[0]:.0f} PF {_pf(rr):.3f}, configs {on}/{ncfg}, {time.time() - t0:.0f} s, rss {rss_mb():.0f} MB", flush=True)
        del owner, bstart, coin_of, dir_of, kind_of; gc.collect()
    if abs(cfg_min.sum() - (cfg_hour[:, :, 2] - cfg_hour[:, :, 3]).sum()) > 1e-4:
        raise SystemExit("minute net and hour net disagree")
    real = cfg_stage[:, 2]
    pf_on = (real[:, 0] >= 200) & (real[:, 1] >= real[:, 2]) & (real[:, 1] > 0)
    bad = (cfg_hour[:, :, 0] >= 30) & ((cfg_hour[:, :, 2] - cfg_hour[:, :, 3]) <= 0)
    clean = int((pf_on & ~bad.any(1)).sum())
    print(f"minute net {cfg_min.sum():.2f} hour net {(cfg_hour[:, :, 2] - cfg_hour[:, :, 3]).sum():.2f}, pf-on {int(pf_on.sum())}, hour-clean {clean}, {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
