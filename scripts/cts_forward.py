"""Frozen October paths on later months, with exposure limits and type-specific Pause/Next."""

from collections import defaultdict
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path
from urllib.request import urlopen
import argparse
import csv
import hashlib
import heapq
import io
import json
import math
import subprocess
import zipfile

from postbase_study import ROOT, SYMBOLS, COST, hb, stats
from minute_lanes import read_month
from render_postbase import risk
from postbase_progressions import compare
import cts_lanes as lanes
import signal_sources as sources

TYPES = {"Fast": (8, 1, 3), "Balanced": (16, 2, 2), "Slow": (32, 3, 1)}
START = 1796083200 // 60  # 2026-12-01 UTC


def archive(job):
    folder, filename, digest = job
    file = folder / filename
    symbol = filename.split("-")[0]
    url = f"https://data.binance.vision/data/futures/um/daily/klines/{symbol}/1m/{filename}"
    data = file.read_bytes() if file.exists() else urlopen(url, timeout=60).read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Bad checksum for {filename}")
    if not file.exists():
        file.write_bytes(data)


def december(folder, symbol, wanted):
    start, prior, hashes = read_month(folder, "2026-11", [symbol])
    manifest = json.loads((ROOT / "presets/cts-crosscheck-archives.json").read_text())
    if not all(manifest[k] == v for k, v in hashes.items()) or start + 30 * 1440 != START:
        raise ValueError("Invalid warmup")
    rows = prior[symbol][-1440:]
    for day in range(1, 25):
        path = folder / f"{symbol}-1m-2026-12-{day:02d}.zip"
        with zipfile.ZipFile(path) as z, z.open(path.stem + ".csv") as stream:
            for row in csv.reader(io.TextIOWrapper(stream)):
                if row[0] == "open_time":
                    continue
                o, h, l, c, v = map(float, row[1:6])
                if (
                    int(row[0]) != (START + len(rows) - 1440) * 60000
                    or not 0 < l <= min(o, c) <= max(o, c) <= h
                    or v < 0
                    or not all(map(math.isfinite, (o, h, l, c, v)))
                ):
                    raise ValueError(f"Invalid candle in {path}")
                rows.append((o, h, l, c, v))
        if len(rows) != (day + 1) * 1440:
            raise ValueError(f"Incomplete tape {path}")
    body = json.dumps([START - 1440, rows, sorted(wanted)])
    raw = subprocess.run(
        ["node", Path(__file__).with_name("cts_shared_signals.mjs")],
        input=body,
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    signals = json.loads(raw.stdout)
    o, h, l, c, v = zip(*rows)
    for name in wanted - set(signals):
        series = sources.states(
            c, name, "short", h, l, v, o, [(START - 1440 + i) * 60000 for i in range(len(rows))]
        )
        signals[name] = [
            (i + 1, series[i])
            for i in range(120, len(rows) - 1)
            if series[i] and series[i] != series[i - 1] and v[i] > 1.6 * sum(v[i - 20 : i]) / 20
        ]
    return rows, signals


def allocate(trades, configs, profile, *, tradable=None):
    """Deduplicate simultaneous type votes before updating independent paper histories."""
    gates, pending, opened, chosen = {}, [], {}, []
    for t, batch in groupby(trades, key=lambda r: r[0]):
        while pending and pending[0][0] < t:
            end, sym, i, key, net = heapq.heappop(pending)
            gates[key].push(net)
        votes = {}
        candidates = []
        for row in batch:
            _, _, sym, i, *_ = row
            name, side, step, ratio, path = configs[i]
            key = (name.split("/")[0], side)
            if key not in gates and profile:
                n, pause, follow = TYPES[profile]
                gates[key] = hb._Lane(n, 1.15, False, pause, follow)
            # Config order is fixed using earlier evidence only.
            votes.setdefault((sym, key), row)
            candidates.append((key, row))
        opened = {s: exit_ for s, exit_ in opened.items() if exit_ >= t}
        if profile:
            for (sym, key), row in votes.items():
                _, end, _, i, net, _ = row
                heapq.heappush(pending, (end, sym, i, key, net))
        if tradable is None:
            candidates = [(key, row) for (_, key), row in votes.items()]
        for key, row in sorted(candidates, key=lambda x: (x[1][3], x[1][2])):
            entry, end, sym, i, _, _ = row
            if (profile and not gates[key].open) or (tradable is not None and (entry, sym, i) not in tradable):
                continue
            if sym in opened or len(opened) >= 3:
                continue
            opened[sym] = end
            chosen.append(row)
    return chosen


def evaluate(
    configs,
    trades,
    days,
    bars,
    axis_floor=None,
    *,
    cost=COST,
    exit_fee=0.0,
    tp_exit_fee=None,
    stop_exit_fee=None,
    time_exit_fee=None,
    backfill=False,
):
    trades.sort(key=lambda r: (r[0], r[3], r[2]))
    period = dict(
        days=days, configs=[[f"{n}/{path}", s, t, r, None] for n, s, t, r, path in configs], trades=trades
    )
    progress = compare({**period, "guard": {"trades": trades}}, axis_floor)
    sizes = {(a, s, i): weights for a, b, s, i, net, why, weights, *_ in progress["ledger"]}
    variants = []
    for profile in (None, *TYPES):
        reserved = allocate(trades, configs, profile)
        for k, label in enumerate(progress["labels"]):
            accepted = reserved
            if backfill and k in (1, 5):
                tradable = {identity for identity, weights in sizes.items() if weights[k] > 0}
                accepted = allocate(trades, configs, profile, tradable=tradable)
            fills = []
            for a, b, s, i, v, reason in accepted:
                size = sizes[a, s, i][k]
                if size:
                    fills.append([a, b, s, i, size * v, reason, size])
            marks = risk(
                {**period, "trades": fills},
                bars,
                cost=cost,
                exit_fee=exit_fee,
                tp_exit_fee=tp_exit_fee,
                stop_exit_fee=stop_exit_fee,
                time_exit_fee=time_exit_fee,
            )
            if marks["peakOrders"] > 3:
                raise ValueError("Exposure exceeded")
            variants.append([profile or "No type gate", label, stats([x[4] for x in fills]), marks, fills])
    return variants


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    args = parser.parse_args()
    folder = args.data
    manifest = json.loads((ROOT / "presets/cts-december.json").read_text())
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(archive, [(folder, k, v) for k, v in manifest.items()]))
    raw = (
        (ROOT / "reports/cts-lane-audit.html")
        .read_text()
        .split('<script id="screen-data" type="application/json">', 1)[1]
        .split("</script>", 1)[0]
    )
    selected = [r for r in json.loads(raw)["rows"] if r[7]]
    selected.sort(key=lambda r: (-min(x[1] for j in (5, 6) for x in r[j][1:]), -r[6][-1][0], r[:5]))
    configs = [r[:5] for r in selected]
    periods = []
    start, data, hashes = read_month(folder, "2026-11", [s + "USDT" for s in SYMBOLS])
    for day, days, index in ((1, 15, 11), (16, 12, 14)):
        trades = [[a, b, s, i, v, reason] for i, r in enumerate(selected) for a, b, s, v, reason, *_ in r[index]]
        bars = {s: rows[day * 1440 : (day + days) * 1440] for s, rows in data.items()}
        periods.append([start + day * 1440, evaluate(configs, trades, days, bars)])
    del data
    events = defaultdict(list)
    wanted = {r[0] for r in configs}
    dec = {}
    for s in SYMBOLS:
        sym = s + "USDT"
        dec[sym], signals = december(folder, sym, wanted)
        for name, values in signals.items():
            for t, side in values:
                events[name, side].append((t, sym))
    for day in (1, 13):
        bars = lanes.BARS[day] = {s: rows[day * 1440 : (day + 12) * 1440] for s, rows in dec.items()}
        trades = []
        for i, (name, side, step, ratio, path) in enumerate(configs):
            base = lanes.fills(sorted(events[name, side]), day, 12, side, step, ratio)
            stages, ledger = lanes.run_path(base, path, step)
            trades.extend([a, b, s, i, v, reason] for a, b, s, v, reason in ledger)
        periods.append([START + (day - 1) * 1440, evaluate(configs, trades, 12, bars)])
    payload = json.dumps(dict(configs=configs, periods=periods), separators=(",", ":"), allow_nan=False)
    with (ROOT / "reports/cts-forward.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(
            [
                "start_utc",
                "type_gate",
                "sizing",
                "orders",
                "wins",
                "pf",
                "net",
                "marked_dd",
                "peak_orders",
                "up_h",
                "down_h",
                "flat_h",
                "up_pct",
            ]
        )
        for minute, variants in periods:
            for gate, model, (n, pf, net, wins), marks, _ in variants:
                h = marks["hourly"]
                up = sum(x > 0 for x in h)
                writer.writerow(
                    [
                        datetime.fromtimestamp(minute * 60, timezone.utc).date(),
                        gate,
                        model,
                        n,
                        wins,
                        pf,
                        net,
                        marks["draw"],
                        marks["peakOrders"],
                        up,
                        sum(x < 0 for x in h),
                        h.count(0),
                        round(100 * up / len(h), 3),
                    ]
                )
    template = Path(__file__).with_name("cts_forward.html").read_text()
    (ROOT / "reports/cts-forward.html").write_text(template.replace("__FORWARD__", payload))


if __name__ == "__main__":
    main()
