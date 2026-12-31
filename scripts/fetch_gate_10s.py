#!/usr/bin/env python3
"""Capture finished Gate USDT futures 10-second candles for offline replay."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen


ENDPOINT = "https://api.gateio.ws/api/v4/futures/usdt/candlesticks"
INTERVAL = 10
PAGE = 1800


def request(contract, **query):
    url = f"{ENDPOINT}?{urlencode(dict(contract=contract, interval='10s', **query))}"
    for attempt in range(3):
        try:
            with urlopen(url, timeout=20) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code < 500 and exc.code != 429:
                reason = exc.read().decode(errors="replace")
                raise ValueError(f"{contract}: Gate returned {exc.code}: {reason}") from exc
            if attempt == 2:
                raise
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(2**attempt)


def candle(row):
    opened = int(row["t"])
    op, hi, lo, close, volume = (float(row[key]) for key in ("o", "h", "l", "c", "v"))
    if opened % INTERVAL or not all(map(math.isfinite, (op, hi, lo, close, volume))) or not (
        0 < lo <= min(op, close) <= max(op, close) <= hi and volume >= 0
    ):
        raise ValueError(f"invalid Gate candle at {opened}")
    return [opened * 1000, op, hi, lo, close, volume]


def capture(contract, start, end):
    rows = {}
    for page_start in range(start, end, PAGE * INTERVAL):
        page_end = min(page_start + PAGE * INTERVAL, end)
        page = request(contract, **{"from": page_start, "to": page_end - INTERVAL})
        for raw in page:
            row = candle(raw)
            at = row[0] // 1000
            if not page_start <= at < page_end or (at in rows and rows[at] != row):
                raise ValueError(f"{contract}: unexpected candle at {at}")
            rows[at] = row
    missing = [at for at in range(start, end, INTERVAL) if at not in rows]
    if missing:
        raise ValueError(f"{contract}: {len(missing)} candles missing, first at {missing[0]}")
    return contract.replace("_", "-"), [rows[at] for at in sorted(rows)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--hours", type=int, default=24, choices=range(1, 26))
    parser.add_argument("--end", type=int, help="Common UTC endpoint in epoch seconds, exclusive")
    parser.add_argument("contracts", nargs="+")
    args = parser.parse_args()
    contracts = sorted(set(args.contracts))
    if any(not re.fullmatch(r"[A-Z0-9]+_USDT", contract) for contract in contracts):
        parser.error("Use Gate USDT futures contract names such as BTC_USDT")
    latest = max(int(row["t"]) for row in request("BTC_USDT", limit=3))
    end = args.end if args.end is not None else (latest // 3600) * 3600
    if end % INTERVAL or end > latest:
        parser.error("End must align to a finished ten-second boundary")
    start = end - args.hours * 3600
    args.out.mkdir(parents=True, exist_ok=True)
    files = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        captures = pool.map(lambda contract: capture(contract, start, end), contracts)
        for symbol, rows in captures:
            name = symbol + ".json"
            body = json.dumps(rows, separators=(",", ":"), allow_nan=False).encode()
            temp = args.out / (name + ".tmp")
            temp.write_bytes(body)
            temp.replace(args.out / name)
            files[name] = hashlib.sha256(body).hexdigest()
            print(f"{symbol} {len(rows)} candles", flush=True)
    manifest = {"source": ENDPOINT, "barSeconds": INTERVAL, "start": start, "end": end, "files": files}
    (args.out / "capture.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
