"""15-symbol walk-forward study across TP steps 1 to 15. Offline only."""

import argparse
import ctypes as ct
from array import array
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import product
import json
from pathlib import Path
import subprocess
import tempfile
from statistics import median

from postbase_study import ROOT, SYMBOLS, COST, settle, stats
from minute_lanes import read_month
from cts_lanes import advance, passes
from render_postbase import risk
from cts_forward import evaluate

CFG = json.loads((ROOT / "presets/tp-frequency.json").read_text())
NAMES = (
    "Flow burst",
    "Burst fade",
    "Channel break",
    "Channel rejection",
    "VWAP reclaim",
    "Compression",
    "Absorption",
    "Pressure turn",
    "Breadth continuation",
    "Breadth pullback",
    "Relative reversal",
    "Relative leader",
    "Inside expansion",
    "Range exhaustion",
    "Trend reset",
    "Failed breakout",
    "Shock follow",
    "Shock fade",
    "Shock sweep",
    "Shock flow",
    "Wick trap",
    "Wide reversal",
    "Breadth shock",
    "Capitulation",
    "Pressure divergence",
    "Cascade",
)
PATHS = CFG["paths"]


def signals(data):
    events = defaultdict(list)
    last = {}
    for t in range(60, len(data[0]) - 1):
        returns = [rows[t][3] / rows[t - 5][3] - 1 for rows in data]
        center = median(returns)
        up = sum(x > 0 for x in returns)
        breadth = 1 if 15 * up >= 11 * len(data) else -1 if 15 * up <= 4 * len(data) else 0
        for sym, rows in enumerate(data):
            o, h, l, c, v, b = rows[t]
            if h <= l or not v or (h - l) / c < COST:
                continue
            prev = rows[t - 1]
            history = rows[t - 20 : t]
            total = sum(x[4] for x in history)
            if total <= 0 or v < 1.6 * total / 20:
                continue
            width = h - l
            loc = (c - l) / width
            pressure = 2 * b / v - 1
            prev_flow = 2 * prev[5] / prev[4] - 1 if prev[4] else 0
            mean = sum(x[3] * x[4] for x in history) / total
            avg = sum(x[1] - x[2] for x in history) / 20
            if avg <= 0:
                continue
            top = max(x[1] for x in history)
            bottom = min(x[2] for x in history)
            fast = sum(x[3] for x in history[-5:]) / 5
            edge = 1 if c > top else -1 if c < bottom else 0
            body = 1 if c > o else -1 if c < o else 0
            trend = 1 if fast > mean else -1 if fast < mean else 0
            flow = 1 if pressure > 0.3 else -1 if pressure < -0.3 else 0
            burst = flow if body == flow and width > 1.5 * avg else 0
            relative = (returns[sym] - center) * c / avg
            inside = prev[1] <= rows[t - 2][1] and prev[2] >= rows[t - 2][2]
            flip = flow if flow * prev_flow < -0.2 else 0
            rejection = 1 if l < bottom < c and loc > 0.7 else -1 if h > top > c and loc < 0.3 else 0
            vw = 1 if prev[3] < mean <= c else -1 if prev[3] > mean >= c else 0
            band = max(x[1] for x in history[-5:]) - min(x[2] for x in history[-5:])
            votes = (
                burst,
                -burst,
                edge,
                rejection,
                vw if vw == flow else 0,
                flow if flow == body and band < 1.8 * avg and width > avg else 0,
                rejection if rejection * pressure < -0.2 else 0,
                flip,
                breadth if breadth == flow and breadth == trend else 0,
                breadth if breadth * relative < -1 and breadth == body else 0,
                flip if flip * relative < -1.5 else 0,
                flow if flow * relative > 2 else 0,
                body if inside and (c > rows[t - 2][1] or c < rows[t - 2][2]) else 0,
                -body if width > 3 * avg and abs(c - mean) > 2 * avg else 0,
                trend if trend * body > 0 and (prev[3] - fast) * trend < 0 < (c - fast) * trend else 0,
                -1
                if prev[3] > max(x[1] for x in history[:-1]) and c < prev[2]
                else 1
                if prev[3] < min(x[2] for x in history[:-1]) and c > prev[1]
                else 0,
            )
            shock = width / c >= 0.005 and v >= 2.5 * total / 20
            if shock:
                wick = 1 if (min(o, c) - l) / width > 0.55 else -1 if (h - max(o, c)) / width > 0.55 else 0
                votes += (
                    body,
                    -body,
                    rejection,
                    flow,
                    wick,
                    flip,
                    breadth,
                    -flow if flow * relative > 2 and abs(c - mean) > 2 * avg else 0,
                    body if flow * body < 0 else 0,
                    edge if edge == body == flow else 0,
                )
            for i, side in enumerate(votes):
                if side and t - last.get((i, sym), -100) >= CFG["restMinutes"]:
                    events[i, side].append((t + 1, sym))
                    last[i, sym] = t
    return events


def bounds(step, ratio, *, side=1, cost=COST, exit_fee=0.0, tp_exit_fee=None, stop_exit_fee=None):
    tp_exit_fee = exit_fee if tp_exit_fee is None else tp_exit_fee
    stop_exit_fee = exit_fee if stop_exit_fee is None else stop_exit_fee
    if cost or tp_exit_fee:
        tp = (step / 1000 + cost + tp_exit_fee) / (1 - side * tp_exit_fee)
        stop_floor = CFG["minStop"] - COST + cost + stop_exit_fee
    else:
        tp = step / 1000 + COST
        stop_floor = CFG["minStop"]
    return tp, max(stop_floor, tp * ratio)


def floor(step):
    return max(1.15, 1 + step * 0.015)


class Grid:
    def __init__(self, data, days, lib):
        self.days = days
        self.symbols = len(data)
        raw = array("d", (v for rows in data for row in rows for v in row[:4]))
        if len(raw) != len(data) * days * 1440 * 4:
            raise ValueError("Period length")
        i, d = ct.c_int, ct.c_double
        self.bars = (d * len(raw)).from_buffer(raw)
        self.call = ct.CDLL(str(lib)).screen_fee_tiers
        ints, doubles = ct.POINTER(i), ct.POINTER(d)
        self.call.argtypes = [doubles, i, i, ints, i, i, d, d, d, d, d, d, d, ints, i, doubles, i, d]
        self.call.restype = None
        specs = [x for path in PATHS.values() for stage in path for x in stage]
        self.paths = (i * len(specs))(*specs)
        self.out = (d * (16 * len(PATHS)))()

    def entries(self, events):
        values = array("i", (x for e in events for x in e))
        self.buffer = (ct.c_int * len(values)).from_buffer(values)

    def evaluate(
        self,
        side,
        step,
        ratio,
        hold,
        *,
        cost=COST,
        exit_fee=0.0,
        tp_exit_fee=None,
        stop_exit_fee=None,
        time_exit_fee=None,
        minimum_pf=None,
        stage_margin=0.05,
    ):
        tp_exit_fee = exit_fee if tp_exit_fee is None else tp_exit_fee
        stop_exit_fee = exit_fee if stop_exit_fee is None else stop_exit_fee
        time_exit_fee = exit_fee if time_exit_fee is None else time_exit_fee
        tp, sl = bounds(
            step, ratio, side=side, cost=cost, exit_fee=exit_fee,
            tp_exit_fee=tp_exit_fee, stop_exit_fee=stop_exit_fee
        )
        self.call(
            self.bars,
            self.symbols,
            self.days,
            self.buffer,
            len(self.buffer) // 2,
            side,
            tp,
            sl,
            cost,
            tp_exit_fee,
            stop_exit_fee,
            time_exit_fee,
            floor(step) if minimum_pf is None else minimum_pf,
            self.paths,
            len(PATHS),
            self.out,
            hold,
            stage_margin,
        )
        for k, path in enumerate(PATHS):
            stages = []
            for off in range(k * 16, k * 16 + 16, 4):
                n, p, g, w = self.out[off : off + 4]
                stages.append([int(n), round(p, 6) if p >= 0 else None, round(g, 8), int(w)])
            yield path, stages


def replay(
    bars,
    events,
    key,
    *,
    cost=COST,
    exit_fee=0.0,
    tp_exit_fee=None,
    stop_exit_fee=None,
    time_exit_fee=None,
    minimum_pf=None,
    stage_margin=0.05,
):
    name, side, step, ratio, hold, path = key
    tp_exit_fee = exit_fee if tp_exit_fee is None else tp_exit_fee
    stop_exit_fee = exit_fee if stop_exit_fee is None else stop_exit_fee
    time_exit_fee = exit_fee if time_exit_fee is None else time_exit_fee
    tp, sl = bounds(
        step, ratio, side=side, cost=cost, exit_fee=exit_fee,
        tp_exit_fee=tp_exit_fee, stop_exit_fee=stop_exit_fee
    )
    busy = {}
    tape = []
    for entry, sym in events:
        if entry <= busy.get(sym, -1):
            continue
        end, net, reason = settle(
            bars[sym], entry, side, tp, sl, hold, cost=cost, exit_fee=exit_fee,
            tp_exit_fee=tp_exit_fee, stop_exit_fee=stop_exit_fee, time_exit_fee=time_exit_fee
        )
        busy[sym] = end
        tape.append([entry, end, sym, net, reason])
    tape.sort(key=lambda x: (x[1], x[2]))
    stages = [stats([r[3] for r in tape])]
    for k, spec in enumerate(PATHS[path]):
        base_floor = floor(step) if minimum_pf is None else float(minimum_pf)
        tape = advance(tape, spec, base_floor + stage_margin * k, True)
        stages.append(stats([r[3] for r in tape]))
    return stages, tape


def split(events, start, days):
    return [(t - start, s) for t, s in events if start <= t < start + days * 1440]


def study(job):
    folder, month, lib, out = job
    names = sorted(s + "USDT" for s in SYMBOLS)
    start, raw, hashes = read_month(folder, month, names, flow=True)
    data = [raw[s][: 28 * 1440] for s in names]
    events = signals(data)
    train = [x[1440 : 16 * 1440] for x in data]
    test = [x[16 * 1440 :] for x in data]
    result = evaluate_month(names, events, train, test, lib)
    result.update(start=start, month=month, hashes=hashes)
    (out / (month + ".json")).write_text(json.dumps(result, separators=(",", ":"), allow_nan=False))
    print(month, sum(len(v) for v in events.values()), flush=True)


def evaluate_month(
    names,
    events,
    train,
    test,
    lib,
    *,
    cost=COST,
    exit_fee=0.0,
    steps=None,
    signal_names=NAMES,
    ratios=None,
    holds=None,
    tp_exit_fee=None,
    stop_exit_fee=None,
    time_exit_fee=None,
    train_days=15,
    test_days=12,
    train_start_day=1,
    max_per_step=None,
    build_portfolios=True,
    min_pf_by_step=None,
    stage_margin=0.05,
):
    tp_exit_fee = exit_fee if tp_exit_fee is None else tp_exit_fee
    stop_exit_fee = exit_fee if stop_exit_fee is None else stop_exit_fee
    time_exit_fee = exit_fee if time_exit_fee is None else time_exit_fee
    if steps is None:
        steps = CFG["steps"]
    if ratios is None:
        ratios = CFG["ratios"]
    if holds is None:
        holds = CFG["holds"]
    max_per_step = CFG["maxPerStep"] if max_per_step is None else int(max_per_step)
    min_pf_by_step = {} if min_pf_by_step is None else {int(k): float(v) for k, v in min_pf_by_step.items()}
    if train_days <= 0 or test_days <= 0 or train_start_day < 0:
        raise ValueError("Training and test windows must have positive lengths and a nonnegative start day")
    grid = Grid(train, train_days, lib)
    rows = defaultdict(list)
    for i, side in product(range(len(signal_names)), (-1, 1)):
        entries = split(events[i, side], train_start_day * 1440, train_days)
        grid.entries(entries)
        for step, hold in product(steps, holds):
            seen = set()
            for ratio in ratios:
                sl = bounds(
                    step, ratio, side=side, cost=cost, exit_fee=exit_fee,
                    tp_exit_fee=tp_exit_fee, stop_exit_fee=stop_exit_fee
                )[1]
                if sl in seen:
                    continue
                seen.add(sl)
                for path, stages in grid.evaluate(
                    side, step, ratio, hold, cost=cost, exit_fee=exit_fee,
                    tp_exit_fee=tp_exit_fee, stop_exit_fee=stop_exit_fee, time_exit_fee=time_exit_fee,
                    minimum_pf=min_pf_by_step.get(step), stage_margin=stage_margin,
                ):
                    key = [signal_names[i], side, step, ratio, hold, path]
                    rows[step].append([key, stages])
    report = []
    for step, gridrows in rows.items():

        def rank(row):
            a = row[1]
            pf = min(x[1] or 0 for x in a[1:])
            return min(2, pf) * min(a[3][0], 200) ** 0.5, pf, a[3][0]

        ranked = sorted(gridrows, key=rank, reverse=True)
        passed = [
            r for r in ranked
            if passes(r[1], step, minimum_pf=min_pf_by_step.get(step), stage_margin=stage_margin)
        ]

        def measure(key, days, bars, ev):
            stages, tape = replay(
                bars, ev, key, cost=cost, exit_fee=exit_fee,
                tp_exit_fee=tp_exit_fee, stop_exit_fee=stop_exit_fee, time_exit_fee=time_exit_fee,
                minimum_pf=min_pf_by_step.get(key[2]), stage_margin=stage_margin,
            )
            marks = risk(
                dict(trades=[[a, b, s, 0, v, r] for a, b, s, v, r, *_ in tape], days=days, configs=[key]),
                bars,
                cost=cost,
                exit_fee=exit_fee,
                tp_exit_fee=tp_exit_fee,
                stop_exit_fee=stop_exit_fee,
                time_exit_fee=time_exit_fee,
            )
            return stages, tape, marks

        scored = []
        for key, train_stats in passed:
            ev = events[signal_names.index(key[0]), key[1]]
            stages, tape, marks = measure(
                key, train_days, train, split(ev, train_start_day * 1440, train_days)
            )
            if stages != train_stats:
                raise ValueError("Training mismatch")
            priority = [
                sum(v > 0 for v in marks["hourly"]),
                len(tape),
                -marks["draw"],
                min(x[1] for x in stages[1:]),
            ]
            scored.append((priority, key, train_stats))
        choices = []
        for priority, key, train_stats in sorted(scored, reverse=True):
            if key[0] in {v[0][0] for v in choices}:
                continue
            ev = events[signal_names.index(key[0]), key[1]]
            test_start_day = train_start_day + train_days
            stages, tape, marks = measure(
                key, test_days, test, split(ev, test_start_day * 1440, test_days)
            )
            choices.append([key, train_stats, stages, passes(stages, step, True, min_pf_by_step.get(step), stage_margin), tape, marks, priority])
            if len(choices) >= max_per_step:
                break
        report.append([step, len(gridrows), len(passed), ranked[0], choices])
    portfolios = []
    if build_portfolios:
        for policy in ("Lowest TP", "Positive hours", "Micro only"):
            chosen = [r for s, n, p, b, choices in report for r in choices if policy != "Micro only" or s <= 3]
            chosen.sort(key=lambda r: ([-r[0][2]] if policy == "Lowest TP" else []) + r[6], reverse=True)
            configs = [[n, side, step, ratio, f"{path}-{hold}"] for (n, side, step, ratio, hold, path), *_ in chosen]
            trades = [
                [a, b, names[sym], i, v, reason] for i, r in enumerate(chosen) for a, b, sym, v, reason, *_ in r[4]
            ]
            variants = evaluate(
                configs,
                trades,
                test_days,
                dict(zip(names, test)),
                lambda step: min_pf_by_step.get(step, floor(step)),
                cost=cost,
                exit_fee=exit_fee,
                tp_exit_fee=tp_exit_fee,
                stop_exit_fee=stop_exit_fee,
                time_exit_fee=time_exit_fee,
            )
            portfolios.append([policy, configs, variants])
    return dict(
        steps=report,
        names=names,
        portfolios=portfolios,
        train_days=train_days,
        test_days=test_days,
        train_start_day=train_start_day,
    )


def follow(job):
    folder, month, keys = job
    names = sorted(s + "USDT" for s in SYMBOLS)
    start, raw, hashes = read_month(folder, month, names, flow=True)
    data = [raw[s][: 28 * 1440] for s in names]
    events = signals(data)
    checks = []
    for day, days in ((1, 15), (16, 12)):
        bars = [rows[day * 1440 : (day + days) * 1440] for rows in data]
        for key in keys:
            entries = split(events[NAMES.index(key[0]), key[1]], day * 1440, days)
            stages, tape = replay(bars, entries, key)
            marks = risk(
                dict(trades=[[a, b, s, 0, v, r] for a, b, s, v, r, *_ in tape], days=days, configs=[key]), bars
            )
            checks.append([start + day * 1440, key, stages, marks, passes(stages, key[2], days == 12)])
    return checks


def repeat(folder, reports):
    keys = [r[0] for d in reports for s, n, p, b, c in d["steps"] for r in c if r[3]]
    with ProcessPoolExecutor(4) as pool:
        return [
            r for period in pool.map(follow, [(folder, f"2026-{i:02}", keys) for i in range(5, 9)]) for r in period
        ]


def december_check(folder, reports):
    from cts_forward import START, archive
    from concurrent.futures import ThreadPoolExecutor
    import csv, io, zipfile, math

    digest = json.loads((ROOT / "presets/cts-december.json").read_text())
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(archive, [(folder, k, v) for k, v in digest.items()]))
    names = sorted(s + "USDT" for s in SYMBOLS)
    start, raw, hashes = read_month(folder, "2026-11", names, flow=True)
    if hashes != reports[-1]["hashes"] or start + 30 * 1440 != START:
        raise ValueError("Warmup differs")
    data = []
    for symbol in names:
        rows = raw[symbol][-1440:]
        for day in range(1, 25):
            path = folder / f"{symbol}-1m-2026-12-{day:02d}.zip"
            with zipfile.ZipFile(path) as z, z.open(path.stem + ".csv") as stream:
                for row in csv.reader(io.TextIOWrapper(stream)):
                    if row[0] == "open_time":
                        continue
                    o, h, l, c, v = map(float, row[1:6])
                    buy = float(row[9])
                    if (
                        int(row[0]) != (START + len(rows) - 1440) * 60000
                        or not 0 < l <= min(o, c) <= max(o, c) <= h
                        or not 0 <= buy <= v
                        or not all(map(math.isfinite, (o, h, l, c, v, buy)))
                    ):
                        raise ValueError(f"Bad candle in {path}")
                    rows.append((o, h, l, c, v, buy))
            if len(rows) != (day + 1) * 1440:
                raise ValueError(f"Incomplete {path}")
        data.append(rows)
    events = signals(data)
    result = []
    for d in reports:
        for step, n, p, b, choices in d["steps"]:
            for key, train, validation, ok, *_ in choices:
                if not ok:
                    continue
                for day in (1, 13):
                    bars = [rows[day * 1440 : (day + 12) * 1440] for rows in data]
                    entries = split(events[NAMES.index(key[0]), key[1]], day * 1440, 12)
                    stages, tape = replay(bars, entries, key)
                    marks = risk(
                        dict(trades=[[a, b, s, 0, v, r] for a, b, s, v, r, *_ in tape], days=12, configs=[key]),
                        bars,
                    )
                    result.append([d["month"], day, key, validation, stages, marks, passes(stages, key[2], True)])
    return result


def render(reports, checks, december):
    import csv

    out = ROOT / "reports"
    expected = json.loads((ROOT / "presets/tp-frequency-archives.json").read_text())
    for d in reports:
        if len(d["hashes"]) != 15 or any(expected[k] != v for k, v in d["hashes"].items()):
            raise ValueError("Wrong archive for frequency study")
    with (out / "tp-frequency.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(
            [
                "month",
                "priority",
                "type_gate",
                "sizing",
                "orders",
                "wins",
                "pf",
                "net",
                "marked_dd",
                "positive",
                "negative",
                "flat",
                "up_pct",
                "orders_per_hour",
            ]
        )
        for d in reports:
            for policy, configs, variants in d["portfolios"]:
                for gate, model, (n, pf, net, wins), marks, fills in variants:
                    h = marks["hourly"]
                    if stats([r[4] for r in fills]) != [n, pf, net, wins] or abs(sum(h) - net) > 1e-6:
                        raise ValueError("Unexpected portfolio totals")
                    up = sum(x > 0 for x in h)
                    writer.writerow(
                        [
                            d["month"],
                            policy,
                            gate,
                            model,
                            n,
                            wins,
                            pf,
                            net,
                            marks["draw"],
                            up,
                            sum(x < 0 for x in h),
                            h.count(0),
                            round(100 * up / len(h), 3),
                            round(n / len(h), 3),
                        ]
                    )
    payload = json.dumps(
        dict(reports=reports, rules=CFG, signals=NAMES, checks=checks, december=december),
        separators=(",", ":"),
        allow_nan=False,
    )
    template = Path(__file__).with_name("tp_frequency.html").read_text()
    (out / "tp-frequency.html").write_text(template.replace("__TAPE__", payload))


def main():
    from run_postbase import fetch
    from concurrent.futures import ThreadPoolExecutor

    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "tmp/postbase")
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    months = [f"2026-{i:02}" for i in range(1, 12)]
    hashes = json.loads((ROOT / "presets/tp-frequency-archives.json").read_text())
    with ThreadPoolExecutor(5) as pool:
        list(
            pool.map(
                fetch, [(args.data, s + "USDT", m, hashes[f"{s}USDT-1m-{m}.zip"]) for s in SYMBOLS for m in months]
            )
        )
    with tempfile.TemporaryDirectory() as work:
        out = Path(work)
        lib = out / "screen.so"
        subprocess.run(
            [
                "g++",
                "-O3",
                "-std=c++17",
                "-ffp-contract=off",
                "-fPIC",
                "-shared",
                ROOT / "scripts/cts_screen.cpp",
                "-o",
                lib,
            ],
            check=True,
        )
        with ProcessPoolExecutor(4) as pool:
            list(pool.map(study, [(args.data, month, lib, out) for month in months]))
        reports = [json.loads((out / (m + ".json")).read_text()) for m in months]
        render(reports, repeat(args.data, reports[:4]), december_check(args.data, reports))


if __name__ == "__main__":
    main()
