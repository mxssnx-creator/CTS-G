#!/usr/bin/env python3
"""Fetch a fixed public BingX 1m research window into compact per-symbol NPZs.

Read-only market data only. The client globally paces requests, retries 429s,
and refuses to publish an archive if any symbol has a missing or invalid bar.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import numpy as np


API = "https://open-api.bingx.com/openApi/swap/v2/quote/klines"
PAGE_LIMIT = 1440


def parse_time(value: str) -> datetime:
    raw = value[:-1] + "+00:00" if value.endswith("Z") else value
    result = datetime.fromisoformat(raw)
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


class RequestPacer:
    def __init__(self, requests_per_second: float):
        if not math.isfinite(requests_per_second) or not 0 < requests_per_second <= 10:
            raise ValueError("requests-per-second must be in (0, 10]")
        self.interval = 1.0 / requests_per_second
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            due = max(now, self.next_at)
            self.next_at = due + self.interval
        delay = due - now
        if delay > 0:
            time.sleep(delay)

    def defer(self, seconds: float):
        with self.lock:
            self.next_at = max(self.next_at, time.monotonic() + max(0.0, seconds))


def request_page(symbol: str, end_ms: int, pacer: RequestPacer, tries: int = 6):
    query = urllib.parse.urlencode({
        "symbol": symbol,
        "interval": "1m",
        "limit": str(PAGE_LIMIT),
        "endTime": str(end_ms),
    })
    url = f"{API}?{query}"
    for attempt in range(tries):
        pacer.wait()
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if payload.get("code") == 0:
                return payload.get("data") or []
            if payload.get("code") == 109500:
                # BingX occasionally returns this transient quote-service code
                # while a symbol's historical page is being served.
                delay = min(30.0, 2.0 ** attempt)
                pacer.defer(delay)
                if attempt + 1 < tries:
                    time.sleep(delay)
                    continue
            raise RuntimeError(f"BingX response {payload.get('code')}: {payload.get('msg', '')}")
        except urllib.error.HTTPError as error:
            retry_after = error.headers.get("Retry-After") if error.headers else None
            delay = float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else min(60.0, 2.0 ** attempt)
            if error.code == 429 or error.code >= 500:
                pacer.defer(delay)
                if attempt + 1 < tries:
                    time.sleep(delay)
                    continue
            raise RuntimeError(f"BingX HTTP {error.code} for {symbol}") from error
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            if attempt + 1 >= tries:
                raise RuntimeError(f"BingX request failed for {symbol}: {type(error).__name__}") from error
            time.sleep(min(20.0, 0.5 * (2 ** attempt)))
    raise RuntimeError(f"BingX retries exhausted for {symbol}")


def fetch_symbol(symbol: str, start_ms: int, end_ms: int, pacer: RequestPacer):
    count = (end_ms - start_ms) // 60_000
    if count <= 0 or (end_ms - start_ms) % 60_000:
        raise ValueError("the requested window must contain whole minutes")
    times = start_ms + 60_000 * np.arange(count, dtype=np.int64)
    values = np.full((count, 5), np.nan, dtype=np.float64)
    seen = np.zeros(count, dtype=np.bool_)
    cursor = end_ms - 1
    requests = 0
    while cursor >= start_ms:
        rows = request_page(symbol, cursor, pacer)
        requests += 1
        if not rows:
            break
        page_times = []
        for row in rows:
            timestamp = int(row["time"])
            page_times.append(timestamp)
            if start_ms <= timestamp < end_ms:
                if (timestamp - start_ms) % 60_000:
                    raise ValueError(f"{symbol}: unaligned candle timestamp {timestamp}")
                i = (timestamp - start_ms) // 60_000
                candle = np.asarray([row[k] for k in ("open", "high", "low", "close", "volume")], dtype=np.float64)
                if not np.all(np.isfinite(candle)):
                    raise ValueError(f"{symbol}: non-finite OHLCV at {timestamp}")
                o, h, low, c, volume = candle
                if not (0 < low <= min(o, c) <= max(o, c) <= h and volume >= 0):
                    raise ValueError(f"{symbol}: invalid OHLCV at {timestamp}")
                if seen[i] and not np.array_equal(values[i], candle):
                    raise ValueError(f"{symbol}: conflicting duplicate candle at {timestamp}")
                values[i] = candle
                seen[i] = True
        oldest = min(page_times)
        if oldest <= start_ms or oldest >= cursor + 1:
            break
        cursor = oldest - 1
    missing = np.flatnonzero(~seen)
    if len(missing):
        first = datetime.fromtimestamp(times[int(missing[0])] / 1000, timezone.utc).isoformat()
        last = datetime.fromtimestamp(times[int(missing[-1])] / 1000, timezone.utc).isoformat()
        raise ValueError(f"{symbol}: {len(missing)} missing 1m bars, from {first} through {last}")
    return symbol, times, values, requests


def load_symbols(path: Path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    symbols = raw.get("symbols") if isinstance(raw, dict) else raw
    if not isinstance(symbols, list) or not symbols or any(not isinstance(s, str) or not s.endswith("-USDT") for s in symbols):
        raise ValueError("roster must contain a non-empty symbols array of BingX USDT perpetuals")
    if len(symbols) != len(set(symbols)):
        raise ValueError("roster symbols must be unique")
    return symbols


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roster", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--start", default="2026-11-12T17:00:00Z")
    parser.add_argument("--end", default="2026-12-27T17:00:00Z", help="exclusive UTC end")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--requests-per-second", type=float, default=4.0)
    args = parser.parse_args()
    symbols = load_symbols(args.roster)
    start = parse_time(args.start)
    end = parse_time(args.end)
    if start.second or start.microsecond or end.second or end.microsecond or end <= start:
        parser.error("start and end must be minute-aligned UTC instants with end after start")
    if not 1 <= args.workers <= 8:
        parser.error("workers must be between 1 and 8")
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    pacer = RequestPacer(args.requests_per_second)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(args.out.suffix + ".part")
    lock = args.out.with_suffix(args.out.suffix + ".lock")
    if args.out.exists():
        parser.error(f"output already exists: {args.out}")
    if tmp.exists():
        parser.error(f"partial output already exists; inspect and remove it before retry: {tmp}")
    try:
        lock_fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        parser.error(f"another fetch already owns this output: {lock}")
    os.write(lock_fd, f"pid={os.getpid()}\n".encode())
    os.close(lock_fd)
    began = time.perf_counter()
    member_hashes = {}
    request_count = 0
    completed = 0
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as archive:
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = [pool.submit(fetch_symbol, symbol, start_ms, end_ms, pacer) for symbol in symbols]
                for future in as_completed(futures):
                    symbol, times, candles, requests = future.result()
                    buffer = io.BytesIO()
                    np.savez_compressed(buffer, t=times, a=candles)
                    payload = buffer.getvalue()
                    archive.writestr(f"{symbol}.npz", payload)
                    member_hashes[symbol] = hashlib.sha256(payload).hexdigest()
                    request_count += requests
                    completed += 1
                    print(f"{completed}/{len(symbols)} {symbol}: {len(times)} complete 1m bars", flush=True)
            manifest = {
                "source": API,
                "interval": "1m",
                "start_utc": start.isoformat(),
                "end_exclusive_utc": end.isoformat(),
                "bars_per_symbol": (end_ms - start_ms) // 60_000,
                "symbols": symbols,
                "requests": request_count,
                "request_budget_per_second": args.requests_per_second,
                "workers": args.workers,
                "member_sha256": member_hashes,
                "elapsed_seconds": round(time.perf_counter() - began, 3),
                "gaps": 0,
            }
            archive.writestr("manifest.json", json.dumps(manifest, separators=(",", ":")))
        tmp.replace(args.out)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        lock.unlink(missing_ok=True)
    print(json.dumps({"archive": str(args.out), "symbols": len(symbols), "requests": request_count,
                      "elapsed_seconds": round(time.perf_counter() - began, 2),
                      "bytes": args.out.stat().st_size}, separators=(",", ":")))


if __name__ == "__main__":
    main()
