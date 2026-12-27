"""Price action and flow coordination paper study for short TP distances."""

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
import json
from pathlib import Path
from statistics import median
import subprocess
import tempfile

from block_recovery_study import ADDED, MONTHS
from tp_frequency import ROOT, SYMBOLS, COST, evaluate_month, read_month, replay, split, floor
from render_postbase import risk

RULES = json.loads((ROOT / "presets/tp-2-4-research.json").read_text())
NAMES = (
    "Flow continuation",
    "Flow exhaustion",
    "Failed sweep",
    "Inside breakout",
    "Trend pullback",
    "Relative acceleration",
    "Breadth divergence",
    "Range expansion",
    "Wick absorption",
    "Compression release",
    "Breakout retest",
    "Momentum failure",
)


def events(data):
    out = defaultdict(list)
    last = {}
    for t in range(24, len(data[0]) - 1):
        returns = [rows[t][3] / rows[t - 4][3] - 1 for rows in data]
        market = median(returns)
        up = sum(x > 0 for x in returns)
        breadth = 1 if 15 * up >= 10 * len(data) else -1 if 15 * up <= 5 * len(data) else 0
        for i, rows in enumerate(data):
            o, h, l, c, v, b = rows[t]
            prior = rows[t - 16 : t]
            pv = sum(row[4] for row in prior)
            width = h - l
            av = sum(row[1] - row[2] for row in prior) / 16
            if (
                not v
                or not pv
                or not width
                or av / c < RULES["minAverageRange"]
                or 16 * v < pv * RULES["minVolumeFactor"]
            ):
                continue
            upper = max(row[1] for row in prior)
            lower = min(row[2] for row in prior)
            mean = sum(row[3] for row in prior) / 16
            fast = sum(row[3] for row in prior[-4:]) / 4
            prev = prior[-1]
            parent = prior[-2]
            trend = 1 if fast > mean else -1 if fast < mean else 0
            move = 1 if c > o else -1 if c < o else 0
            pressure = 2 * b / v - 1
            flow = 1 if pressure > 0.22 else -1 if pressure < -0.22 else 0
            wick = (2 * c - h - l) / width
            prior_flow = 2 * prev[5] / prev[4] - 1 if prev[4] else 0
            relative = (returns[i] - market) * c / av
            sweep = 1 if l < lower < c and wick > 0.35 else -1 if h > upper > c and wick < -0.35 else 0
            brk = 1 if c > upper else -1 if c < lower else 0
            broken_up = max(row[1] for row in prior[:-1])
            broken_dn = min(row[2] for row in prior[:-1])
            retest = (
                1
                if prev[3] > broken_up and l <= broken_up < c
                else -1
                if prev[3] < broken_dn and h >= broken_dn > c
                else 0
            )
            inside = prev[1] <= parent[1] and prev[2] >= parent[2]
            inside_break = 1 if inside and c > parent[1] else -1 if inside and c < parent[2] else 0
            narrow = max(row[1] for row in prior[-4:]) - min(row[2] for row in prior[-4:]) < 1.6 * av
            votes = (
                flow if flow == move and flow * prior_flow > 0.18 and abs(wick) > 0.3 else 0,
                -flow if flow * relative > 1.8 and flow * wick < -0.3 else 0,
                sweep if sweep * pressure > -0.18 else 0,
                inside_break if inside_break == flow else 0,
                trend if trend * flow > 0 and trend * (prev[3] - fast) < 0 < trend * (c - fast) else 0,
                flow if flow * relative > 1.5 and flow * wick > 0.4 else 0,
                -breadth if breadth * relative > 1.5 and breadth * wick < -0.4 else 0,
                brk if brk == move == flow and width > 1.5 * av else 0,
                sweep if sweep * pressure < -0.25 and abs(wick) > 0.55 else 0,
                flow if narrow and width > 1.6 * av and flow == move else 0,
                retest if retest * pressure > 0.15 else 0,
                -trend if trend * prior_flow > 0.25 and trend * pressure < -0.25 and trend * (c - mean) < 0 else 0,
            )
            for j, side in enumerate(votes):
                if side and t - last.get((j, i, side), -100) >= RULES["cooldownMinutes"]:
                    out[j, side].append((t + 1, i))
                    last[j, i, side] = t
    return out


def evaluate(job):
    folder, period, lib, manifest, commission = job
    entry_fee, tp_exit_fee, stop_exit_fee, time_exit_fee = (
        commission if commission is not None else (COST, 0.0, 0.0, 0.0)
    )
    names = sorted(s + "USDT" for s in SYMBOLS + ADDED)
    _, bars, hashes = read_month(folder, period, names, flow=True)
    if any(manifest[name] != digest for name, digest in hashes.items()):
        raise ValueError(f"Archive differs in {period}")
    data = [bars[s][: 28 * 1440] for s in names]
    tape = events(data)
    training = [r[1440 : 16 * 1440] for r in data]
    validation = [r[16 * 1440 :] for r in data]
    scores = evaluate_month(
        names,
        tape,
        training,
        validation,
        lib,
        cost=entry_fee,
        tp_exit_fee=tp_exit_fee,
        stop_exit_fee=stop_exit_fee,
        time_exit_fee=time_exit_fee,
        steps=(1, *RULES["steps"]) if commission is not None else RULES["steps"],
        ratios=RULES["ratios"],
        holds=RULES["holds"],
        signal_names=NAMES,
    )
    print(period, sum(map(len, tape.values())), flush=True)
    steps, sets, portfolios, diagnostic = [], [], [], []
    for step, tested, passed, best, chosen in scores["steps"]:
        steps.append(
            [
                period,
                step,
                tested,
                passed,
                len(chosen),
                sum(c[3] for c in chosen),
                sum(c[2][3][0] for c in chosen),
                best[0][0],
                best[1][3][0],
                best[1][3][1],
            ]
        )
        key, train_stats = best
        ev = tape[NAMES.index(key[0]), key[1]]
        train, _ = replay(
            training,
            split(ev, 1440, 15),
            key,
            cost=entry_fee,
            tp_exit_fee=tp_exit_fee,
            stop_exit_fee=stop_exit_fee,
            time_exit_fee=time_exit_fee,
        )
        if train != train_stats:
            raise ValueError(f"{period} diagnostic mismatch at TP {step}")
        test, orders = replay(
            validation,
            split(ev, 16 * 1440, 12),
            key,
            cost=entry_fee,
            tp_exit_fee=tp_exit_fee,
            stop_exit_fee=stop_exit_fee,
            time_exit_fee=time_exit_fee,
        )
        fills = [[a, b, sym, 0, net, why] for a, b, sym, net, why, *_ in orders]
        marks = risk(
            dict(trades=fills, configs=[key], days=12),
            validation,
            cost=entry_fee,
            tp_exit_fee=tp_exit_fee,
            stop_exit_fee=stop_exit_fee,
            time_exit_fee=time_exit_fee,
        )
        missed = []
        for i, stage in enumerate(("Main", "Real", "Exec"), start=1):
            count, pf, net, wins = train[i]
            if (
                count < (60, 30, 20)[i - 1]
                or pf is None
                or pf < round(floor(step) + 0.05 * (i - 1), 6)
                or net <= 0
            ):
                missed.append(stage)
        diagnostic.append(
            [
                period,
                *key,
                ",".join(missed),
                *(x for stage in train[1:] for x in stage[:2]),
                *(x for stage in test[1:] for x in stage[:2]),
                test[-1][2],
                marks["draw"],
                sum(x > 0 for x in marks["hourly"]),
            ]
        )
        for key, train, test, passed, _, marks, _ in chosen:
            sets.append(
                [
                    period,
                    *key,
                    *train[3][:2],
                    *(x for stage in test[1:] for x in stage[:2]),
                    test[3][2],
                    marks["draw"],
                    sum(x > 0 for x in marks["hourly"]),
                    passed,
                ]
            )
    for priority, _, models in scores["portfolios"]:
        for gate, model, (n, pf, net, wins), marks, _ in models:
            h = marks["hourly"]
            portfolios.append(
                [
                    period,
                    priority,
                    gate,
                    model,
                    n,
                    pf,
                    net,
                    marks["draw"],
                    sum(x > 0 for x in h),
                    sum(x < 0 for x in h),
                    h.count(0),
                ]
            )
    return steps, sets, portfolios, diagnostic


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    fee_model = parser.add_mutually_exclusive_group()
    fee_model.add_argument(
        "--commission-only",
        action="store_true",
        help="Apply configured taker fees to both fills and omit the extra slippage allowance",
    )
    fee_model.add_argument(
        "--passive-target",
        action="store_true",
        help="Research a resting maker TP, with taker entry, stop and time exits, and no slippage allowance",
    )
    args = parser.parse_args()
    commission = None
    if args.commission_only or args.passive_target:
        preset = "tp-passive-target-research.json" if args.passive_target else "signals-offline-research.json"
        fees = json.loads((ROOT / "presets" / preset).read_text())["fees"]
        commission = (
            fees["taker"],
            fees["maker"] if args.passive_target else fees["taker"],
            fees["taker"],
            fees["taker"],
        )
    manifest = {}
    for file in ("tp-frequency-archives.json", "block-recovery-archives.json"):
        manifest.update(json.loads((ROOT / "presets" / file).read_text()))
    with tempfile.TemporaryDirectory() as work:
        lib = Path(work) / "screen.so"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-O3",
                "-shared",
                "-fPIC",
                "-ffp-contract=off",
                ROOT / "scripts/cts_screen.cpp",
                "-o",
                lib,
            ],
            check=True,
        )
        with ProcessPoolExecutor(4) as pool:
            result = list(pool.map(evaluate, [(args.data, month, lib, manifest, commission) for month in MONTHS]))
    for j, (suffix, fields) in enumerate(
        (
            (
                "steps",
                "month,step,screened,training_passes,selected,validation_passes,candidate_orders,best_screened_signal,best_training_exec_orders,best_training_exec_pf",
            ),
            (
                "configs",
                "month,signal,side,step,sl_ratio,hold,path,train_exec_orders,train_exec_pf,test_main_orders,test_main_pf,test_real_orders,test_real_pf,test_exec_orders,test_exec_pf,test_net,marked_dd,positive,passed",
            ),
            ("portfolios", "month,priority,gate,sizing,orders,pf,net,marked_dd,positive,negative,flat"),
            (
                "diagnostics",
                "month,signal,side,step,sl_ratio,hold,path,failed_training_stages,train_main_orders,train_main_pf,train_real_orders,train_real_pf,train_exec_orders,train_exec_pf,test_main_orders,test_main_pf,test_real_orders,test_real_pf,test_exec_orders,test_exec_pf,test_net,marked_dd,positive",
            ),
        )
    ):
        prefix = "tp-passive-target" if args.passive_target else "tp-commission" if args.commission_only else "tp-2-4"
        with (ROOT / "reports" / f"{prefix}-{suffix}.csv").open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(fields.split(","))
            writer.writerows(row for month in result for row in month[j])


if __name__ == "__main__":
    main()
