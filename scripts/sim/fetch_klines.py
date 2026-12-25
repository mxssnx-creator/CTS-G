#!/usr/bin/env python3
"""Download BingX USDT-M public 1m klines for the top-N symbols (no keys used).

Usage: fetch_klines.py OUT_DIR [--symbols 100] [--days 35] [--interval 1m]
Writes one <SYMBOL>.npz per symbol: t (ms, int64), o,h,l,c,v (float32).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

BASE = "https://open-api.bingx.com"
STEP_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000}


def get(path: str, params: dict, tries: int = 6):
    url = f"{BASE}{path}?{urllib.parse.urlencode(params)}" if params else f"{BASE}{path}"
    err = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                body = json.load(r)
            if body.get("code") == 0:
                return body.get("data")
            err = body.get("msg")
        except Exception as exc:  # network / 429
            err = str(exc)
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"{path} {params.get('symbol','')} {err}")


def top_symbols(n: int) -> list:
    rows = get("/openApi/swap/v2/quote/ticker", {})
    contracts = {c["symbol"]: c for c in get("/openApi/swap/v2/quote/contracts", {})}
    out = []
    for r in rows:
        s = str(r.get("symbol") or "")
        c = contracts.get(s)
        if not s.endswith("-USDT") or not c or str(c.get("status", 1)) != "1":
            continue
        # tokenised stocks / FX / metals trade sessions, not 24/7 crypto
        if s.startswith("NC") or s in ("USDC-USDT",):
            continue
        out.append((float(r.get("quoteVolume") or 0), s))
    out.sort(reverse=True)
    return [s for _, s in out[:n]]


def fetch_symbol(sym: str, interval: str, start_ms: int, end_ms: int, out_dir: str) -> int:
    path = os.path.join(out_dir, f"{sym}.npz")
    if os.path.exists(path):
        return -1
    step = STEP_MS[interval]
    rows: dict = {}
    end = end_ms
    while end > start_ms:
        data = get(
            "/openApi/swap/v3/quote/klines",
            {"symbol": sym, "interval": interval, "limit": 1440, "endTime": end},
        )
        if not data:
            break
        ts = [int(k["time"]) for k in data]
        for k in data:
            rows[int(k["time"])] = (
                float(k["open"]), float(k["high"]), float(k["low"]), float(k["close"]), float(k["volume"])
            )
        first = min(ts)
        if first >= end:
            break
        end = first - step
        time.sleep(0.12)
    keys = sorted(k for k in rows if start_ms <= k < end_ms)
    if len(keys) < 1000:
        return 0
    a = np.array([rows[k] for k in keys], dtype=np.float32)
    np.savez_compressed(path, t=np.array(keys, dtype=np.int64), o=a[:, 0], h=a[:, 1], l=a[:, 2], c=a[:, 3], v=a[:, 4])
    return len(keys)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--symbols", type=int, default=100)
    ap.add_argument("--days", type=float, default=35)
    ap.add_argument("--interval", default="1m", choices=sorted(STEP_MS))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    step = STEP_MS[args.interval]
    end_ms = int(time.time() * 1000) // step * step
    start_ms = end_ms - int(args.days * 86_400_000)
    syms = top_symbols(args.symbols)
    with open(os.path.join(args.out, "symbols.json"), "w") as f:
        json.dump(syms, f)

    def one(s: str):
        try:
            return s, fetch_symbol(s, args.interval, start_ms, end_ms, args.out)
        except Exception as exc:
            return s, str(exc)[:160]

    with ThreadPoolExecutor(max_workers=4) as ex:
        for i, (s, n) in enumerate(ex.map(one, syms)):
            print(f"{i + 1}/{len(syms)} {s} {n}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
