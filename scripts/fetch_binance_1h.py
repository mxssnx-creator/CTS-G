#!/usr/bin/env python3
"""Hourly candles of every USDT perpetual Binance has ever listed, the delisted ones too, from its public archive (data.binance.vision, monthly files): one <SYMBOL>.npz each with rows [open time ms, open, high, low,
close, volume]. BingX keeps two years; this reaches back to 2020, so a setting can be read on years nobody chose it on (scripts/signal_years.py). 929 symbols from 2021 on: 330 MB, about eight minutes.

  python3 scripts/fetch_binance_1h.py DIR [--since 2021-01] [--workers 24]        # a symbol that is there already is left alone"""
from __future__ import annotations

import argparse
import io
import os
import re
import sys
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

LIST = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
FILES = "https://data.binance.vision"
BASE = "data/futures/um/monthly/klines/"


def get(url: str) -> bytes:
    for k in range(6):
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                return r.read()
        except OSError:
            if k == 5:
                raise
            time.sleep(1.5 ** k)
    return b""


def listing(prefix: str, folders: bool) -> list[str]:
    out, marker = [], ""
    while True:
        page = get(f"{LIST}?{'delimiter=/&' if folders else ''}prefix={prefix}&marker={marker}").decode()
        got = re.findall(r"<CommonPrefixes><Prefix>([^<]+)</Prefix>" if folders else r"<Key>([^<]+)</Key>", page)
        out += got
        if "<IsTruncated>true" not in page or not got:
            return out
        more = re.search(r"<NextMarker>([^<]+)</NextMarker>", page)
        marker = more.group(1) if more else got[-1]


def fetch(folder: str, symbol: str, since: str) -> int:
    path = os.path.join(folder, symbol + ".npz")
    if os.path.exists(path):
        return -1
    rows = []
    for key in listing(f"{BASE}{symbol}/1h/", False):
        if key.endswith(".zip") and key[-11:-4] >= since:
            with zipfile.ZipFile(io.BytesIO(get(f"{FILES}/{key}"))) as z:
                rows += [[float(x) for x in line.split(",")[:6]] for line in z.read(z.namelist()[0]).decode().splitlines() if line[:1].isdigit()]
    if rows:
        a = np.array(rows)
        a = a[np.argsort(a[:, 0], kind="stable")]
        part = f"{path}.part.npz"
        np.savez_compressed(part, a=a[np.r_[True, np.diff(a[:, 0]) > 0]])
        os.replace(part, path)
    return len(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder")
    ap.add_argument("--since", default="2021-01")
    ap.add_argument("--workers", type=int, default=24)
    args = ap.parse_args()
    os.makedirs(args.folder, exist_ok=True)
    symbols = [s for s in (p[len(BASE):-1] for p in listing(BASE, True)) if re.fullmatch(r"[A-Z0-9]+USDT", s)]
    with ThreadPoolExecutor(args.workers) as pool:
        for n, (symbol, rows) in enumerate(zip(symbols, pool.map(lambda s: fetch(args.folder, s, args.since), symbols)), 1):
            if n % 50 == 0 or n == len(symbols):
                print(f"{n}/{len(symbols)} {symbol} {rows}", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
