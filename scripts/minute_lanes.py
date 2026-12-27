"""Offline HourBook comparisons on synchronized Binance USD-M monthly 1m kline archives."""

import argparse
import calendar
import csv
import hashlib
import io
import json
import math
import sys
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server/pulse"))
import hour_book as hb


def read_month(folder, month, symbols, *, flow=False):
    year, m = map(int, month.split("-"))
    start = calendar.timegm((year, m, 1, 0, 0, 0)) // 60
    length = calendar.monthrange(year, m)[1] * 1440
    data, hashes = {}, {}
    for symbol in symbols:
        path = folder / f"{symbol}-1m-{month}.zip"
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        rows = data[symbol] = []
        with zipfile.ZipFile(path) as archive, archive.open(path.stem + ".csv") as stream:
            for row in csv.reader(io.TextIOWrapper(stream)):
                if row[0] == "open_time":
                    continue
                o, h, l, c, v = map(float, row[1:6])
                if (
                    int(row[0]) != (start + len(rows)) * 60000
                    or not 0 < l <= min(o, c) <= max(o, c) <= h
                    or v < 0
                    or not all(map(math.isfinite, (o, h, l, c, v)))
                ):
                    raise ValueError(f"{path}: invalid or missing candle at minute {len(rows)}")
                values = (o, h, l, c, v)
                if flow:
                    taker = float(row[9])
                    if not 0 <= taker <= v:
                        raise ValueError(f"{path}: invalid taker volume")
                    values += (taker,)
                rows.append(values)
        if len(rows) != length:
            raise ValueError(f"{path}: incomplete month")
    return start, data, hashes


def summary(nets):
    gains = math.fsum(x for x in nets if x > 0)
    losses = -math.fsum(x for x in nets if x < 0)
    return dict(orders=len(nets), pf=round(gains / losses, 5) if losses else None, net=round(gains - losses, 6))


class Ledger:
    """One unit per path, optionally limiting gross entry notional per symbol."""

    def __init__(self, cap=None):
        self.cap = cap
        self.active, self.nets, self.steps = {}, [], defaultdict(list)
        self.realized = self.peak = self.draw = self.last = self.equity = 0.0
        self.max_symbol = self.max_total = 0.0
        self.hourly = []

    def advance(self, minute, book, candles, opened, closed):
        for r in closed:
            position = self.active.pop((r.symbol, r.set_i), None)
            if position:
                net = r.net * position[2]
                self.nets.append(net)
                self.steps[book.sets[r.set_i].step].append(net)
                self.realized += net
        if opened:
            held, requested = Counter(), Counter()
            for (symbol, _), (_, _, weight) in self.active.items():
                held[symbol] += weight
            for r in opened:
                requested[r.symbol] += r.volume * (1 + r.raised)
            # All simultaneous entries get the same fraction of their requested size.
            fraction = {
                s: min(1, max(0, self.cap - held[s]) / size) if self.cap else 1 for s, size in requested.items()
            }
            for r in opened:
                weight = r.volume * (1 + r.raised) * fraction[r.symbol]
                if weight > 1e-12:
                    self.active[r.symbol, r.set_i] = book.sets[r.set_i].side, r.entry, weight
                    held[r.symbol] += weight
            self.max_symbol = max(self.max_symbol, max(held.values(), default=0))
            self.max_total = max(self.max_total, sum(held.values()))
        self.equity = self.realized + math.fsum(
            weight * (side * (candles[s][3] / entry - 1) - book.cost)
            for (s, _), (side, entry, weight) in self.active.items()
        )
        self.peak = max(self.peak, self.equity)
        self.draw = max(self.draw, self.peak - self.equity)
        if minute % 60 == 59:
            self.hourly.append(self.equity - self.last)
            self.last = self.equity

    def report(self, partial):
        hours = self.hourly[int(partial) :]
        counts = Counter("positive" if x > 0 else "negative" if x < 0 else "flat" for x in hours)
        return {
            **summary(self.nets),
            "endMarkedNet": round(self.equity, 6),
            "open": len(self.active),
            "minuteDrawdown": round(self.draw, 6),
            "fullHours": len(hours),
            "hours": dict(counts),
            "firstPartialNet": round(self.hourly[0], 6) if partial else 0,
            "worstHour": round(min(hours), 6),
            "maxSymbolUnits": round(self.max_symbol, 6),
            "maxTotalUnits": round(self.max_total, 6),
            "executedByStep": {k: summary(v) for k, v in sorted(self.steps.items())},
        }


def simulate(start, data, config, cost):
    book = hb.HourBook({**config, "enabled": True}, cost)
    if book.tf != 1 or book.agree or book.block[1] or not book.sets:
        raise ValueError("Requires 1m Sets, block=false and no agreement bundling")
    full, limited, paper = Ledger(), Ledger(1), defaultdict(list)
    # Begin on the first eligible candle. Include the partial first hour separately.
    for index, values in enumerate(zip(*data.values(), strict=True)):
        minute = start + index
        candles = dict(zip(data, values))
        opened, closed = book.step(minute, candles)
        if index < book.warmup:
            continue
        for r in closed:
            paper[book.sets[r.set_i].step].append(r.net)
        orders = [r for r in opened if r.volume]
        for ledger in (full, limited):
            ledger.advance(minute, book, candles, orders, closed)
    partial = bool((start + book.warmup) % 60)
    report = book.report()
    return {
        **full.report(partial),
        "oneUnitPerSymbol": limited.report(partial),
        "paperByStep": {k: summary(v) for k, v in sorted(paper.items())},
        "paths": [report["stages"], *report.get("paths", [])],
        "sets": len(book.sets),
    }


def run(job):
    folder, month, symbols, config, cost = job
    start, data, hashes = read_month(folder, month, symbols)
    return hashes, simulate(start, data, config, cost)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--month", required=True)
    parser.add_argument("--symbols", nargs="+", required=True)
    parser.add_argument("--preset", type=Path, default=ROOT / "presets/minute-lanes-research.json")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--cost", type=float, default=0.0012)
    args = parser.parse_args()
    if not 0 <= args.cost < 1 or args.workers < 1:
        parser.error("invalid round-trip cost or worker count")
    preset = json.loads(args.preset.read_text())
    if preset.get("compareFade"):
        cases = preset["cases"]
        cases.update({k + "Fade": {**case, "modes": ["fade"]} for k, case in cases.items()})
        del preset["compareFade"]
    jobs = [
        (args.data, args.month, sorted(set(args.symbols)), {**preset["base"], **case}, args.cost)
        for case in preset["cases"].values()
    ]
    with ProcessPoolExecutor(max_workers=min(args.workers, len(jobs))) as pool:
        results = list(pool.map(run, jobs))
    if any(h != results[0][0] for h, _ in results):
        raise ValueError("Market data changed between runs")
    print(
        json.dumps(
            dict(
                month=args.month,
                cost=args.cost,
                sha256=results[0][0],
                preset=preset,
                cases=dict(zip(preset["cases"], (v for _, v in results))),
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
