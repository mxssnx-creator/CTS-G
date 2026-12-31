"""Every signal of catalog.json on 10s candles, TP 1-6 x stop ratios x exits, long and short, taker and maker.

  fetch  <dir> <YYYYMM> <symbols.json> [threads]   Gate.io bulk 10s candles -> <dir>/<SYM>.npz
  run    <dir> <out.npz> [workers]                 per-config hourly results (entry hour and exit hour)

Maker: post-only entry at the signal close (filled only when a later 10s bar trades through it within 30 s), limit
target; 0.02 % entry + 0.02 % target or 0.05 % stop/time. Taker: 0.10 % round trip, entry at the next bar's open.
"""
import calendar
import gzip
import io
import json
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
import multiprocessing as mp

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "server", "pulse"))
import strategy_core as sc  # noqa: E402
import screen_book  # noqa: E402
import lane_book  # noqa: E402

STEPS = (1, 2, 3, 4, 5, 6)
RATIOS = (0.5, 1.0, 1.5, 2.5, 4.0)
TRAILS = ("off", "only")
SPECS = [(s, r, t) for s in STEPS for r in RATIOS for t in TRAILS]
HOURS, HOLD = 744, 1440  # hold 4 h in 10s bars
CATALOG = json.load(open(os.path.join(HERE, "catalog.json")))
CFG = [(*c[:4], side, *spec) for c in CATALOG for side in (1, -1) for spec in SPECS]
N = len(CFG)
MODES = ("taker", "maker")


def month_start(ym: str) -> int:
    return calendar.timegm((int(ym[:4]), int(ym[4:]), 1, 0, 0, 0))


def fetch(out: str, ym: str, syms: list, threads: int = 8) -> None:
    os.makedirs(out, exist_ok=True)
    t0 = month_start(ym)
    n = calendar.monthrange(int(ym[:4]), int(ym[4:]))[1] * 8640

    def job(sym):
        base = sym.replace("-", "_").split("_")[0]
        names = [base] + ([base[4:]] if base.startswith("1000") and not base.startswith("10000") else [])
        for b in names:
            url = f"https://download.gatedata.org/futures_usdt/candlesticks_10s/{ym}/{b}_USDT-{ym}.csv.gz"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "client"})
                raw = gzip.decompress(urllib.request.urlopen(req, timeout=120).read())
            except Exception as e:
                if "404" not in str(e):
                    print(sym, str(e)[:80], flush=True)
                continue
            d = np.loadtxt(io.BytesIO(raw), delimiter=",", ndmin=2)  # t, volume, close, high, low, open
            k = ((d[:, 0] - t0) // 10).astype(np.int64)
            ok = (k >= 0) & (k < n)
            d, k = d[ok], k[ok]
            if len(k) < n * 0.05:
                return False
            a = np.zeros((n, 5))
            c = np.full(n, np.nan)
            c[k] = d[:, 2]
            c = c[np.maximum.accumulate(np.where(np.isnan(c), 0, np.arange(n)))]
            a[:, 0] = a[:, 1] = a[:, 2] = a[:, 3] = c
            a[k, 0], a[k, 1], a[k, 2], a[k, 4] = d[:, 5], d[:, 3], d[:, 4], d[:, 1]
            first = (int(k[0]) + 5) // 6 * 6
            np.savez_compressed(f"{out}/{sym}.npz", t=(t0 + 10 * np.arange(first, n)) * 1000, a=a[first:].astype(np.float32))
            return True
        return False

    with ThreadPoolExecutor(threads) as ex:
        got = list(ex.map(job, syms))
    print("fetched", sum(got), "of", len(syms), flush=True)


def hold(fine) -> int:
    """4 h in bars of the exit series."""
    return HOLD if fine.t[1] - fine.t[0] == 10_000 else HOLD // 6


def day_ms(ymd) -> int:
    return calendar.timegm((int(str(ymd)[:4]), int(str(ymd)[4:6]), int(str(ymd)[6:8]), 0, 0, 0)) * 1000


def load(path: str):
    z = np.load(path)
    if "t10" in z.files:  # recent data: 1m candles with their warmup, 10s only for the last day
        return (sc.Bars(z["t10"], *(z["a10"][:, i] for i in range(5))),
                sc.Bars(z["t1"], *(z["a1"][:, i] for i in range(5))))
    t, a = z["t"], z["a"].astype(float)
    if len(t) > 1 and t[1] - t[0] == 60_000:  # 1m only (Binance): signals and exits on the same bars
        one = sc.Bars(t, *(a[:, i] for i in range(5)))
        return one, one
    n = len(t) // 6 * 6
    m = a[:n].reshape(-1, 6, 5)
    one = sc.Bars(t[:n:6], m[:, 0, 0], m[:, :, 1].max(1), m[:, :, 2].min(1), m[:, -1, 3], m[:, :, 4].sum(1))
    return sc.Bars(t, *(a[:, i] for i in range(5))), one


def signals(sym: str, one, own, src: str, name: str, lane: int):
    if src == "own":
        if "+" in name:
            own.lanes[lane]._cache[f"sig:{name}"] = lane_book._combo(own.lanes[lane], name)
        return own.signals(sc.Stream(name, lane, "follow"), screen_book.OWN_CONFIRM)
    return screen_book.edges(sym, one, src, name, lane)


def work(arg):
    files, start, reference, out = arg
    sc.MIN_SL = 0.001
    screen_book.HISTORY_MS = 0
    if reference:
        screen_book.REFERENCE = load(reference)[1]
    hourly = {f"{m}_{k}": np.zeros(N * HOURS, np.float32) for m in MODES for k in ("enW", "enL", "enN", "exW", "exL")}
    total = {f"{m}_{k}": np.zeros(N, np.float64) for m in MODES for k in ("lossW", "lossL", "axisW", "axisL")}
    specs = [sc.ExitSpec(s, min(r, 0.025 / (0.001 * (1 + s))), t, HOLD) for s, r, t in SPECS]
    width = len(SPECS)
    for path in files:
        sym = os.path.basename(path)[:-4]
        screen_book._STATES.clear()
        screen_book._GROUPS.clear()
        fine, one = load(path)
        own = sc.LaneSet(one, (1, 5, 15))
        cache, rows = {}, {m: [] for m in MODES}
        for ri, (src, name, lane, mode, _origin) in enumerate(CATALOG):
            key = (src, name, lane)
            if key not in cache:
                try:
                    idx, d = signals(sym, one, own, src, name, lane)
                    cache[key] = (np.asarray(idx), np.asarray(d, np.int8))
                except Exception as e:  # reported once per coin, the rest still runs
                    print(sym, key, type(e).__name__, str(e)[:80], flush=True)
                    cache[key] = (np.zeros(0, np.int64), np.zeros(0, np.int8))
            idx, d = cache[key]
            if not len(idx):
                continue
            # last 10s bar of the minute the signal closed on
            at = np.searchsorted(fine.t, one.t[idx] + 60000) - 1
            d = d * mode
            for si, side in enumerate((1, -1)):
                ii = at[(d == side) & (at >= 0) & (at < len(fine) - 1)].astype(np.int32)
                if not len(ii):
                    continue
                base = (ri * 2 + si) * width
                dirs = np.full(len(ii), side, np.int8)
                for m, wait in (("taker", 0), ("maker", 3)):
                    tr = sc.simulate(fine, ii, dirs, specs, cost=0.001, wait=wait)
                    if not len(tr):
                        continue
                    cost = 0.001 if m == "taker" else np.where(tr["why"] == 1, 0.0004, 0.0007)
                    rows[m].append((base + tr["cfg"], fine.t[tr["entry_i"]], fine.t[tr["exit_i"]],
                                    (tr["ret"] - cost).astype(np.float32)))
        for m in MODES:
            if not rows[m]:
                continue
            cfg, t_in, t_out, net = (np.concatenate(x) for x in zip(*rows[m]))
            win, loss = np.where(net > 0, net, 0), np.where(net > 0, 0, -net)
            for prefix, t, extra in (("en", t_in, True), ("ex", t_out, False)):
                hour = np.clip((t - start * 1000) // 3600000, 0, HOURS - 1)
                flat = cfg.astype(np.int64) * HOURS + hour
                u, inv = np.unique(flat, return_inverse=True)
                hourly[f"{m}_{prefix}W"][u] += np.bincount(inv, win).astype(np.float32)
                hourly[f"{m}_{prefix}L"][u] += np.bincount(inv, loss).astype(np.float32)
                if extra:
                    hourly[f"{m}_enN"][u] += np.bincount(inv).astype(np.float32)
            # the Set's own earlier results on this coin (one open position per Set, so rows are in close order):
            # after a loss (Block / Relate) and latest four net positive (Axis)
            prev = np.r_[False, (cfg[1:] == cfg[:-1])]
            after_loss = prev & np.r_[False, net[:-1] <= 0]
            run = np.cumsum(np.r_[0.0, net])
            same4 = np.r_[np.zeros(min(4, len(cfg)), bool), cfg[4:] == cfg[:-4]]
            strong = same4 & np.r_[np.zeros(min(4, len(cfg)), bool), (run[4:-1] - run[:-5]) > 0]
            for name, sel in (("loss", after_loss), ("axis", strong)):
                total[f"{m}_{name}W"] += np.bincount(cfg[sel], win[sel], N)
                total[f"{m}_{name}L"] += np.bincount(cfg[sel], loss[sel], N)
        print("done", sym, flush=True)
    np.savez(out, **hourly, **total)
    return out


def run(data: str, out: str, workers: int = 4) -> None:
    files = sorted(os.path.join(data, f) for f in os.listdir(data) if f.endswith(".npz"))
    ym = os.path.basename(os.path.normpath(data))[-6:]
    if ym.isdigit():
        start = month_start(ym)
    else:  # recent data
        with np.load(files[0]) as z:
            start = int(z["t10"][0]) // 1000
    ref = next((f for f in files if os.path.basename(f).startswith("BTC-") or os.path.basename(f).startswith("BTC_")), None)
    parts = [(files[i::workers], start, ref, f"{out}.part{i}.npz") for i in range(workers)]
    with mp.get_context("fork").Pool(workers) as pool:
        done = pool.map(work, parts)
    sum_ = {}
    for path in done:
        with np.load(path) as z:
            for k in z.files:
                sum_[k] = sum_.get(k, 0) + z[k]
        os.remove(path)
    np.savez(out, coins=len(files), **sum_)
    print("written", out, "coins", len(files), "configs", N, flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "fetch":
        fetch(sys.argv[2], sys.argv[3], json.load(open(sys.argv[4])), int(sys.argv[5]) if len(sys.argv) > 5 else 8)
    else:
        run(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 4)
