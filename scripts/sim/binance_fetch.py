"""1m futures klines with taker-buy volume from data.binance.vision.

  python3 binance_fetch.py <out dir> <symbols.json> <first YYYY-MM-DD> <last YYYY-MM-DD> [threads]

One <SYM>.npz per symbol: t (ms, gap-free minutes), a (open, high, low, close, volume), tb (taker-buy volume).
Missing minutes repeat the last close with zero volume.
"""
import datetime as dt
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

BASE = "https://data.binance.vision/data/futures/um"
KEEP_MIN = 0.3  # a symbol with less than this share of real minutes is dropped


def rows(url: str):
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "client"})
            raw = urllib.request.urlopen(req, timeout=120).read()
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except Exception:
            pass
        time.sleep(2 ** attempt)
    else:
        raise RuntimeError("download failed: " + url)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        text = z.read(z.namelist()[0]).decode()
    if text[:1].isalpha():
        text = text.split("\n", 1)[1]
    # open_time, open, high, low, close, volume, close_time, quote_volume, count, taker_buy_volume
    return np.loadtxt(io.StringIO(text), delimiter=",", usecols=(0, 1, 2, 3, 4, 5, 9), ndmin=2)


def spans(first: dt.date, last: dt.date):
    """Whole months as monthly files, the rest day by day."""
    d = first
    while d <= last:
        nxt = (d.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
        if d.day == 1 and nxt - dt.timedelta(days=1) <= last:
            yield "monthly", d.strftime("%Y-%m")
            d = nxt
        else:
            yield "daily", d.isoformat()
            d += dt.timedelta(days=1)


def fetch(out: str, sym: str, first: dt.date, last: dt.date) -> bool:
    name = sym.replace("-", "")
    got = [r for kind, tag in spans(first, last)
           if (r := rows(f"{BASE}/{kind}/klines/{name}/1m/{name}-1m-{tag}.zip")) is not None]
    if not got:
        return False
    d = np.concatenate(got)
    t0 = int(dt.datetime(first.year, first.month, first.day, tzinfo=dt.timezone.utc).timestamp() * 1000)
    n = ((last - first).days + 1) * 1440
    k = ((d[:, 0] - t0) // 60000).astype(np.int64)
    ok = (k >= 0) & (k < n)
    d, k = d[ok], k[ok]
    if len(k) < n * KEEP_MIN:
        return False
    a, tb = np.zeros((n, 5)), np.zeros(n)
    c = np.full(n, np.nan)
    c[k] = d[:, 4]
    c = c[np.maximum.accumulate(np.where(np.isnan(c), 0, np.arange(n)))]
    a[:, 0] = a[:, 1] = a[:, 2] = a[:, 3] = c
    a[k] = d[:, 1:6]
    tb[k] = d[:, 6]
    lo = int(k[0])
    np.savez_compressed(f"{out}/{sym}.npz", t=t0 + 60000 * np.arange(lo, n), a=a[lo:].astype(np.float32),
                        tb=tb[lo:].astype(np.float32))
    return True


def main() -> None:
    out, syms = sys.argv[1], json.load(open(sys.argv[2]))
    first, last = (dt.date.fromisoformat(x) for x in sys.argv[3:5])
    threads = int(sys.argv[5]) if len(sys.argv) > 5 else 16
    os.makedirs(out, exist_ok=True)
    with ThreadPoolExecutor(threads) as ex:
        got = list(ex.map(lambda s: fetch(out, s, first, last), syms))
    print("fetched", sum(got), "of", len(syms), "missing:", [s for s, g in zip(syms, got) if not g], flush=True)


if __name__ == "__main__":
    main()
