#!/usr/bin/env python3
"""Audit Gate candle archives and rebuild verified candles from public futures trades."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from functools import partial
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import re
import shutil
import tempfile
from urllib.error import HTTPError
from urllib.request import urlopen
import zipfile

from fetch_gate_10s import INTERVAL, candle


GATE = "https://gateio-public-data.s3.amazonaws.com/futures_usdt"
BINANCE = "https://data.binance.vision/data/futures/um/daily"
DAY = timedelta(days=1)


def epoch(day):
    return int(datetime.combine(day, time(), timezone.utc).timestamp())


def archive(cache, url):
    path = cache / url.rsplit("/", 1)[-1]
    if not path.is_file():
        with urlopen(url, timeout=40) as response:
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as temp:
                try:
                    shutil.copyfileobj(response, temp)
                    temp.flush()
                    Path(temp.name).replace(path)
                finally:
                    Path(temp.name).unlink(missing_ok=True)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return path, {"url": url, "sha256": digest}


def gate_archives(cache, contract, start, end, frame):
    base = f"{GATE}/candlesticks_{frame}"
    cache = cache / f"gate-{frame}"
    cache.mkdir(parents=True, exist_ok=True)
    day = start
    while day < end:
        month = day.strftime("%Y%m")
        next_month = (day.replace(day=28) + 4 * DAY).replace(day=1)
        try:
            yield archive(cache, f"{base}/{month}/{contract}-{month}.csv.gz")
        except HTTPError as exc:
            if exc.code != 404:
                raise
            for offset in range((min(end, next_month) - day).days):
                stamp = (day + offset * DAY).strftime("%Y%m%d")
                yield archive(cache, f"{base}/{month}/{contract}-{stamp}.csv.gz")
        day = next_month


def gate_rows(cache, contract, start, end, frame):
    rows, sources = {}, []
    low, high = epoch(start), epoch(end)
    for path, source in gate_archives(cache, contract, start, end, frame):
        sources.append(source)
        with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
            for t, v, close, hi, lo, op, *_ in csv.reader(stream):
                at = int(t)
                if low <= at < high:
                    item = candle({"t": at, "o": op, "h": hi, "l": lo, "c": close, "v": v})
                    if at in rows:
                        raise ValueError(f"{contract} contains two native candles at {at}")
                    rows[at] = item
    return rows, sources


def agrees_with_minute(bars, minute, *, raw_trades=False):
    if minute is None:
        return False
    if not bars:
        return minute[5] == 0 and minute[1] == minute[2] == minute[3] == minute[4]
    open_price, high, low, close = (
        bars[0][1], max(c[2] for c in bars), min(c[3] for c in bars), bars[-1][4],
    )
    if (open_price, high, low, close) != tuple(minute[1:5]):
        return False
    if raw_trades:
        return gate_volume_agrees(sum(row[5] for row in bars), minute[5])
    return math.fsum(c[5] for c in bars) == minute[5]


def gate_volume_agrees(raw, native):
    # Gate's archived candle volumes may store whole contracts whereas raw
    # trade sizes retain the fractional contracts. Truncation is per bucket.
    return float(raw) == native or (native % 1 == 0 and math.floor(raw) == native)


def fill_gate_empty(rows, minutes, start, end, verified=()):
    filled, previous = 0, None
    for minute in range(epoch(start), epoch(end), 60):
        clocks = range(minute, minute + 60, INTERVAL)
        bars = [rows[at] for at in clocks if at in rows]
        confirmed = len(bars) < 6 and (minute in verified or agrees_with_minute(bars, minutes.get(minute)))
        for at in clocks:
            if at in rows:
                previous = rows[at][4]
            elif confirmed and previous is not None:
                rows[at] = [at * 1000, previous, previous, previous, previous, 0.0]
                filled += 1
            else:
                previous = None
    return filled


def gate_trade_buckets(path, wanted):
    """Build traded buckets in selected UTC minutes from Gate's signed trade sizes."""
    bars, previous, rejected, empty = {}, {}, set(), set()
    last_minute, last_values = None, None
    with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
        for line in stream:
            stamp, _, values = line.partition(",")
            seconds = int(stamp.partition(".")[0])
            minute = seconds - seconds % 60
            if last_minute is not None and minute - last_minute > 60:
                skipped = wanted.intersection(range(last_minute + 60, minute, 60))
                if skipped and int(values.partition(",")[0]) == int(last_values.partition(",")[0]) + 1:
                    empty.update(skipped)
            last_minute, last_values = minute, values
            if minute not in wanted or minute in rejected:
                continue
            trade_id, price, size = values.split(",")
            trade_id, price, size = int(trade_id), float(price), abs(Decimal(size))
            when = float(stamp)
            last = previous.get(minute)
            if (not all(map(math.isfinite, (when, price))) or price <= 0 or not size.is_finite() or size <= 0
                    or (last is not None and (trade_id != last[0] + 1 or when < last[1]))):
                rejected.add(minute)
                continue
            previous[minute] = (trade_id, when)
            at = seconds - seconds % INTERVAL
            row = bars.get(at)
            if row is None:
                bars[at] = [at * 1000, price, price, price, price, size]
            else:
                row[2:6] = [max(row[2], price), min(row[3], price), price, row[5] + size]
    return bars, rejected, empty.difference(previous, rejected)


def recover_gate_trades(cache, contract, rows, minutes, start, end):
    """Restore missing traded buckets only when raw trades match both candle archives."""
    cache = cache / "gate-trades"
    cache.mkdir(parents=True, exist_ok=True)
    needed = {}
    for minute in range(epoch(start), epoch(end), 60):
        clocks = range(minute, minute + 60, INTERVAL)
        native = [rows[at] for at in clocks if at in rows]
        if len(native) < 6 and not agrees_with_minute(native, minutes.get(minute)):
            month = datetime.fromtimestamp(minute, timezone.utc).strftime("%Y%m")
            needed.setdefault(month, set()).add(minute)
    sources, verified = [], set()
    for month, wanted in needed.items():
        try:
            path, source = archive(cache, f"{GATE}/trades/{month}/{contract}-{month}.csv.gz")
        except HTTPError as exc:
            if exc.code != 404:
                raise
            continue
        bars, rejected, empty = gate_trade_buckets(path, wanted)
        recovered = 0
        for minute in sorted(wanted - rejected):
            clocks = range(minute, minute + 60, INTERVAL)
            traded = [bars[at] for at in clocks if at in bars]
            candle = minutes.get(minute)
            if candle is None:
                if minute in empty and not any(at in rows for at in clocks):
                    verified.add(minute)
                continue
            if not agrees_with_minute(traded, candle, raw_trades=True):
                continue
            if any(at not in bars or rows[at][:5] != bars[at][:5]
                   or not gate_volume_agrees(bars[at][5], rows[at][5]) for at in clocks if at in rows):
                continue
            verified.add(minute)
            for bar in traded:
                at = bar[0] // 1000
                if at not in rows:
                    rows[at] = [*bar[:5], float(bar[5])]
                    recovered += 1
        sources.append({**source, "recoveredTradedCandles": recovered,
                        "verifiedMinutes": len(verified & wanted),
                        "minutesWithInvalidSequence": len(rejected)})
    return sources, verified


def read_gate(cache, symbol, start, end, *, repair_from_trades=False):
    contract = symbol.replace("-", "_")
    rows, sources = gate_rows(cache, contract, start, end, "10s")
    if len(rows) == (epoch(end) - epoch(start)) // INTERVAL:
        return rows, sources, 0
    minutes, checks = gate_rows(cache, contract, start, end, "1m")
    verified = ()
    if repair_from_trades:
        raw_sources, verified = recover_gate_trades(cache, contract, rows, minutes, start, end)
        checks += raw_sources
    filled = fill_gate_empty(rows, minutes, start, end, verified)
    return rows, sources + checks, filled


def read_binance(cache, symbol, start, end, *, aggregate=False):
    contract = symbol.replace("-", "")
    dataset = "aggTrades" if aggregate else "trades"
    columns = (["agg_trade_id", "price", "quantity", "first_trade_id", "last_trade_id", "transact_time", "is_buyer_maker"]
               if aggregate else ["id", "price", "qty", "quote_qty", "time", "is_buyer_maker"])
    stamp_column = columns.index("transact_time" if aggregate else "time")
    rows, sources = {}, []
    previous_id, previous_time = None, None
    for offset in range((end - start).days):
        day = start + offset * DAY
        url = f"{BINANCE}/{dataset}/{contract}/{contract}-{dataset}-{day}.zip"
        path, source = archive(cache, url)
        sources.append(source)
        with zipfile.ZipFile(path) as zipped:
            member, = zipped.namelist()
            with zipped.open(member) as csv_file:
                records = csv.reader(io.TextIOWrapper(csv_file, encoding="utf-8", newline=""))
                if next(records) != columns:
                    raise ValueError(f"Unknown trade schema in {path.name}")
                low, high = epoch(day) * 1000, epoch(day + DAY) * 1000
                day_count = 0
                for trade in records:
                    tid, when = int(trade[0]), int(trade[stamp_column])
                    px, qty = float(trade[1]), float(trade[2])
                    if not low <= when < high or not (math.isfinite(px) and math.isfinite(qty) and px > 0 and qty > 0):
                        raise ValueError(f"Invalid trade {tid} in {path.name}")
                    if previous_id is not None and (tid != previous_id + 1 or when < previous_time):
                        raise ValueError(f"Missing, duplicate or out of order trade at {tid} in {path.name}")
                    previous_id, previous_time = tid, when
                    day_count += 1
                    at = when // (INTERVAL * 1000) * INTERVAL
                    row = rows.get(at)
                    if row is None:
                        rows[at] = [at * 1000, px, px, px, px, qty]
                    else:
                        row[2], row[3], row[4], row[5] = max(row[2], px), min(row[3], px), px, row[5] + qty
                if not day_count:
                    raise ValueError(f"No trades in {path.name}")
    # Consecutive trade IDs prove that an internal empty bucket had no trades.
    # Keep the trailing boundary absent unless there is a trade in its last bucket.
    closed, previous = 0, None
    for at in range(min(rows), max(rows) + INTERVAL, INTERVAL):
        row = rows.get(at)
        if row is None:
            rows[at] = [at * 1000, previous, previous, previous, previous, 0.0]
            closed += 1
        else:
            previous = row[4]
    return rows, sources, closed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sources = {"gate": (GATE, read_gate), "gate-repair": (GATE, partial(read_gate, repair_from_trades=True)),
               "binance": (f"{BINANCE}/trades", read_binance),
               "binance-agg": (f"{BINANCE}/aggTrades", partial(read_binance, aggregate=True))}
    parser.add_argument("--source", choices=sources, required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="Exclusive UTC date")
    parser.add_argument("--cache", type=Path, required=True, help="Directory for original compressed archives")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--audit-only", action="store_true", help="Record gaps without writing replay candles")
    parser.add_argument("symbols", nargs="+", help="USDT perpetual symbols such as BTC-USDT")
    args = parser.parse_args()
    if args.end <= args.start or any(not re.fullmatch(r"[A-Z0-9]+-USDT", s) for s in args.symbols):
        parser.error("Use an increasing UTC date range and canonical USDT futures symbols")
    args.out.mkdir(parents=True, exist_ok=True)
    args.cache.mkdir(parents=True, exist_ok=True)
    symbols = sorted(set(args.symbols))
    start, end = epoch(args.start), epoch(args.end)
    source, read = sources[args.source]
    audits, files = {}, {}

    def build(symbol):
        rows, sources, inactive = read(args.cache, symbol, args.start, args.end)
        missing = [at for at in range(start, end, INTERVAL) if at not in rows]
        result = {"observedCandles": len(rows) - inactive, "zeroTradeCandles": inactive,
                  "missingCandles": len(missing), "firstMissing": missing[:10], "archives": sources}
        digest = None
        if not missing and not args.audit_only:
            body = json.dumps([rows[at] for at in sorted(rows)], separators=(",", ":"), allow_nan=False).encode()
            (args.out / (symbol + ".json")).write_bytes(body)
            digest = hashlib.sha256(body).hexdigest()
        return symbol, result, digest

    with ThreadPoolExecutor(max_workers=min(6, len(symbols))) as pool:
        for symbol, result, digest in pool.map(build, symbols):
            audits[symbol] = result
            if digest:
                files[symbol + ".json"] = digest
            print(f"{symbol} {result['observedCandles']} observed, {result['zeroTradeCandles']} empty, {result['missingCandles']} missing", flush=True)
    manifest = {"source": source, "barSeconds": INTERVAL,
                "start": start, "end": end, "symbols": audits, "files": files}
    (args.out / "capture.json").write_text(json.dumps(manifest, indent=2) + "\n")
    if not args.audit_only and len(files) != len(symbols):
        raise ValueError("The capture contains missing intervals; see capture.json and use complete symbols or raw trades")


if __name__ == "__main__":
    main()
