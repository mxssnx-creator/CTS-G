#!/usr/bin/env python3
"""Multi-symbol CTS-G walk-forward trade simulation with Exec End comparisons.

The first 10 days select indication / TP / stop / hold / coordination paths.
The following 10 days are held out. The same symbols are kept in both
windows; no config is selected from held-out results. Fee accounting charges
the configured 5 bp taker rate on both entry and every exit, without slippage.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
import subprocess
import sys
import tempfile

from minute_lanes import read_month
from postbase_study import ROOT, stats
import tp_frequency as tf
import stable03_micro_study as micro
from render_postbase import risk
from cts_forward import allocate

PULSE = ROOT / "server" / "pulse"
sys.path.insert(0, str(PULSE))
import exec_lanes  # noqa: E402

TRAIN_DAYS = 10
TEST_DAYS = 10
TOTAL_DAYS = TRAIN_DAYS + TEST_DAYS
FEE = 0.0005
END_POLICIES = [
    {"id": "off", "window": 0, "pause": 0, "next": 1},
    {"id": "e1-p0-n1", "window": 1, "pause": 0, "next": 1},
    {"id": "e5-p0-n1", "window": 5, "pause": 0, "next": 1},
    {"id": "e10-p0-n1", "window": 10, "pause": 0, "next": 1},
    {"id": "e20-p0-n1", "window": 20, "pause": 0, "next": 1},
    {"id": "e20-p2-n1", "window": 20, "pause": 2, "next": 1},
    {"id": "e20-p4-n1", "window": 20, "pause": 4, "next": 1},
    {"id": "e20-p2-n2", "window": 20, "pause": 2, "next": 2},
]
THIN_SL_RATIOS = (0.1, 0.15, 0.2)


def compile_screen(destination: Path) -> Path:
    library = destination / "screen.so"
    subprocess.run(
        [
            "g++", "-std=c++17", "-O3", "-shared", "-fPIC", "-ffp-contract=off",
            ROOT / "scripts" / "cts_screen.cpp", "-o", library,
        ],
        check=True,
    )
    return library


def merge_streams(train_tape, test_tape, test_offset: int):
    """Keep full Exec-child candidates with absolute minute positions for causal End decisions."""
    out = []
    for source, offset, tape in (("train", 0, train_tape), ("test", test_offset, test_tape)):
        for row in tape:
            entry, close, symbol, net, reason, *_ = row
            out.append(
                {
                    "source": source,
                    "entry": int(entry) + offset,
                    "close": int(close) + offset,
                    "symbol": int(symbol),
                    "net": float(net),
                    "reason": str(reason),
                    "row": row,
                }
            )
    return out


def apply_exec_end_many(train_tape, test_tape, test_offset: int, lanes, floor: float):
    """Filter a stream through all End lanes together, using only earlier settled results."""
    lanes = tuple(lanes)
    if not lanes:
        return {}
    stream = merge_streams(train_tape, test_tape, test_offset)
    queries = sorted((x for x in stream if x["source"] == "test"), key=lambda x: (x["entry"], x["symbol"]))
    by_close = sorted(stream, key=lambda x: (x["close"], x["entry"], x["symbol"]))
    accepted = exec_lanes.replay_lanes(
        [x["entry"] for x in by_close], [x["close"] for x in by_close],
        [x["net"] for x in by_close], [x["entry"] for x in queries], lanes, floor,
    )
    return {lane: [queries[i]["row"] for i in indices] for lane, indices in accepted.items()}


def apply_exec_end(train_tape, test_tape, test_offset: int, lane, floor: float):
    """Compatibility helper for one lane."""
    if lane is None:
        return list(test_tape)
    return apply_exec_end_many(train_tape, test_tape, test_offset, (lane,), floor)[lane]


def make_trade_rows(configs, tapes, symbol_names):
    rows = []
    for config_index, tape in enumerate(tapes):
        for entry, close, symbol, net, reason, *_ in tape:
            rows.append([int(entry), int(close), symbol_names[int(symbol)], config_index, float(net), str(reason)])
    rows.sort(key=lambda r: (r[0], r[3], r[2]))
    return rows


def portfolio_metrics(configs, tapes, bars, symbol_names, days, lane_counts=None):
    trade_rows = make_trade_rows(configs, tapes, symbol_names)
    selected = allocate(trade_rows, configs, None)
    selected.sort(key=lambda r: (r[0], r[3], r[2]))
    if lane_counts is not None:
        selected = [[entry, close, symbol, config, net * lane_counts[config, entry, symbol], reason,
                     lane_counts[config, entry, symbol]]
                    for entry, close, symbol, config, net, reason in selected]
    nets = [r[4] for r in selected]
    marks = risk(
        {"days": days, "configs": configs, "trades": selected},
        bars,
        cost=FEE,
        tp_exit_fee=FEE,
        stop_exit_fee=FEE,
        time_exit_fee=FEE,
    )
    base = stats(nets)
    return {
        "orders": base[0],
        "laneOrders": sum(r[6] if len(r) > 6 else 1 for r in selected),
        "pf": base[1],
        "netPct": round(base[2] * 100, 6),
        "wins": base[3],
        "losses": sum(x < 0 for x in nets),
        "flats": sum(x == 0 for x in nets),
        "maxDrawdownPct": round(marks["draw"] * 100, 6),
        "peakOpen": marks["peakOrders"],
        "positiveHours": sum(x > 0 for x in marks["hourly"]),
        "hours": len(marks["hourly"]),
        "selected": selected,
        "hourly": marks["hourly"],
        "tradeRows": trade_rows,
    }


def parallel_end_metrics(configs, tapes_by_policy, bars, names, days):
    """Bundle the independently admitted End lanes of each parent into nominal size."""
    tapes = [{} for _ in configs]
    counts = Counter()
    for policy, policy_tapes in tapes_by_policy.items():
        if policy == "off":
            continue
        for config, tape in enumerate(policy_tapes):
            for row in tape:
                entry, _, symbol, *_ = row
                tapes[config][entry, symbol] = row
                counts[config, entry, names[symbol]] += 1
    weighted = portfolio_metrics(configs, [tape.values() for tape in tapes], bars, names, days, counts)
    stats_only = {k: v for k, v in weighted.items() if k not in ("selected", "hourly", "tradeRows")}
    return stats_only, weighted


def four_hour_rows(result, configs):
    rows = []
    selected = result["selected"]
    for bucket in range((TEST_DAYS * 24) // 4):
        lo, hi = bucket * 240, (bucket + 1) * 240
        fills = [r for r in selected if lo <= r[0] < hi]
        nets = [r[4] for r in fills]
        g = sum(x for x in nets if x > 0)
        l = -sum(x for x in nets if x < 0)
        detail = {}
        for r in fills:
            cfg = configs[r[3]]
            tp, sl = tf.bounds(cfg[2], cfg[3], side=cfg[1], cost=FEE, tp_exit_fee=FEE, stop_exit_fee=FEE)
            key = (
                f"TP{cfg[2]} {cfg[0]} {'LONG' if cfg[1] > 0 else 'SHORT'}; "
                f"SL {sl * 100:.4f}% (x{cfg[3]:g}); TP {tp * 100:.4f}%; {cfg[4]}"
            )
            acc = detail.setdefault(key, {"orders": 0, "laneOrders": 0, "wins": 0, "losses": 0, "netPct": 0.0})
            acc["orders"] += 1
            acc["laneOrders"] += r[6] if len(r) > 6 else 1
            acc["wins"] += int(r[4] > 0)
            acc["losses"] += int(r[4] < 0)
            acc["netPct"] += r[4] * 100
        rows.append(
            {
                "index": bucket,
                "day": bucket // 6 + 1,
                "utcRange": f"D{bucket // 6 + 1} {bucket % 6 * 4:02d}:00–{(bucket % 6 + 1) * 4:02d}:00",
                "orders": len(fills),
                "laneOrders": sum(r[6] if len(r) > 6 else 1 for r in fills),
                "wins": sum(x > 0 for x in nets),
                "losses": sum(x < 0 for x in nets),
                "pf": round(g / l, 6) if l else (None if not g else 99.0),
                "netPct": round(sum(nets) * 100, 6),
                "steps": detail,
            }
        )
    return rows


def step_rows(study, family):
    out = []
    for step, screened, passed, best, choices in study["steps"]:
        chosen = []
        for choice in choices:
            key, train, test, test_pass, tape, marks, priority = choice
            tp, sl = tf.bounds(
                key[2], key[3], side=key[1], cost=FEE,
                tp_exit_fee=FEE, stop_exit_fee=FEE,
            )
            chosen.append(
                {
                    "signal": key[0],
                    "side": "LONG" if key[1] > 0 else "SHORT",
                    "step": key[2],
                    "slRatio": key[3],
                    "tpGrossPct": round(tp * 100, 6),
                    "slPct": round(sl * 100, 6),
                    "holdMinutes": key[4],
                    "coordination": key[5],
                    "trainStages": train,
                    "testStages": test,
                    "testValidationPass": bool(test_pass),
                    "testExecOrders": len(tape),
                    "testExecNetPct": round(sum(r[3] for r in tape) * 100, 6),
                    "testExecPf": stats([r[3] for r in tape])[1],
                    "testMaxDrawdownPct": round(marks["draw"] * 100, 6),
                    "testPositiveHours": sum(x > 0 for x in marks["hourly"]),
                }
            )
        diagnostic = best[0]
        out.append(
            {
                "step": step,
                "screened": screened,
                "trainingPasses": passed,
                "diagnostic": {
                    "signal": diagnostic[0],
                    "side": "LONG" if diagnostic[1] > 0 else "SHORT",
                    "slRatio": diagnostic[3],
                    "holdMinutes": diagnostic[4],
                    "coordination": diagnostic[5],
                    "trainStages": best[1],
                },
                "selected": chosen,
            }
        )
    return out


def evaluate_family(family, signal_names, events, steps, ratios, train, test, library, names):
    result = tf.evaluate_month(
        names,
        events,
        train,
        test,
        library,
        cost=FEE,
        tp_exit_fee=FEE,
        stop_exit_fee=FEE,
        time_exit_fee=FEE,
        steps=steps,
        signal_names=signal_names,
        ratios=ratios,
        holds=tf.CFG["holds"],
        train_days=TRAIN_DAYS,
        test_days=TEST_DAYS,
        train_start_day=0,
        max_per_step=100,
        build_portfolios=False,
    )
    return {"id": family, "signalNames": list(signal_names), "result": result, "events": events}


def evaluate_end_policies(families, train, test, names):
    configs = []
    all_train, all_test = [], []
    config_meta = []
    for family in families:
        result = family["result"]
        events = family["events"]
        signal_names = family["signalNames"]
        for step, _, _, _, choices in result["steps"]:
            for choice in choices:
                key = choice[0]
                signal_index = signal_names.index(key[0])
                train_events = tf.split(events[signal_index, key[1]], 0, TRAIN_DAYS)
                train_stages, train_tape = tf.replay(
                    train, train_events, key,
                    cost=FEE, tp_exit_fee=FEE, stop_exit_fee=FEE, time_exit_fee=FEE,
                )
                if train_stages != choice[1]:
                    raise ValueError(f"training replay mismatch for {key}")
                configs.append([key[0], key[1], key[2], key[3], f"{key[5]}-{key[4]}"])
                all_train.append(train_tape)
                all_test.append(choice[4])
                config_meta.append(
                    {
                        "family": family["id"],
                        "step": key[2],
                        "signal": key[0],
                        "side": "LONG" if key[1] > 0 else "SHORT",
                        "slRatio": key[3],
                        "holdMinutes": key[4],
                        "coordination": key[5],
                        "trainStages": choice[1],
                        "testStages": choice[2],
                        "testValidationPass": bool(choice[3]),
                    }
                )

    train_bars = {symbol: rows for symbol, rows in zip(names, train, strict=True)}
    test_bars = {symbol: rows for symbol, rows in zip(names, test, strict=True)}
    train_results, test_results = {}, {}
    config_level = {}
    policy_lanes = {
        policy["id"]: None if policy["window"] == 0 else exec_lanes.Lane(policy["window"], policy["pause"], policy["next"])
        for policy in END_POLICIES
    }
    train_tapes_by_policy = {policy["id"]: [] for policy in END_POLICIES}
    test_tapes_by_policy = {policy["id"]: [] for policy in END_POLICIES}
    lanes = tuple(lane for lane in policy_lanes.values() if lane is not None)
    for train_tape, test_tape, meta in zip(all_train, all_test, config_meta, strict=True):
        floor = tf.floor(meta["step"]) + 0.10
        filtered_train = apply_exec_end_many([], train_tape, 0, lanes, floor)
        filtered_test = apply_exec_end_many(train_tape, test_tape, TRAIN_DAYS * 1440, lanes, floor)
        for policy in END_POLICIES:
            lane = policy_lanes[policy["id"]]
            if lane is None:
                train_tapes_by_policy[policy["id"]].append(list(train_tape))
                test_tapes_by_policy[policy["id"]].append(list(test_tape))
            else:
                train_tapes_by_policy[policy["id"]].append(filtered_train[lane])
                test_tapes_by_policy[policy["id"]].append(filtered_test[lane])
    for policy in END_POLICIES:
        train_tapes = train_tapes_by_policy[policy["id"]]
        test_tapes = test_tapes_by_policy[policy["id"]]
        train_results[policy["id"]] = portfolio_metrics(configs, train_tapes, train_bars, names, TRAIN_DAYS)
        test_results[policy["id"]] = portfolio_metrics(configs, test_tapes, test_bars, names, TEST_DAYS)
        config_level[policy["id"]] = [
            {
                **meta,
                "orders": len(tape),
                "netPct": round(sum(r[3] for r in tape) * 100, 6),
                "pf": stats([r[3] for r in tape])[1],
                "wins": sum(r[3] > 0 for r in tape),
                "losses": sum(r[3] < 0 for r in tape),
            }
            for meta, tape in zip(config_meta, test_tapes, strict=True)
        ]

    base = train_results["off"]
    candidates = []
    for policy in END_POLICIES[1:]:
        row = train_results[policy["id"]]
        if (
            row["orders"] >= 20
            and row["pf"] is not None
            and row["pf"] >= 1.15
            and row["netPct"] > 0
            and base["pf"] is not None
            and row["pf"] > base["pf"]
            and row["maxDrawdownPct"] <= base["maxDrawdownPct"]
        ):
            candidates.append((row["pf"], row["netPct"], -row["maxDrawdownPct"], row["orders"], policy["id"]))
    trained_choice = max(candidates)[-1] if candidates else "off"
    heldout = test_results[trained_choice]
    deployed = trained_choice if (
        heldout["orders"] >= 10
        and heldout["pf"] is not None
        and heldout["pf"] >= 1.15
        and heldout["netPct"] > 0
        and heldout["maxDrawdownPct"] <= test_results["off"]["maxDrawdownPct"]
    ) else "off"

    rendered = []
    for policy in END_POLICIES:
        policy_id = policy["id"]
        rendered.append(
            {
                **policy,
                "training": {k: v for k, v in train_results[policy_id].items() if k not in ("selected", "hourly", "tradeRows")},
                "test": {k: v for k, v in test_results[policy_id].items() if k not in ("selected", "hourly", "tradeRows")},
                "fourHour": four_hour_rows(test_results[policy_id], configs),
                "configResults": config_level[policy_id],
            }
        )
    parallel_train, _ = parallel_end_metrics(configs, train_tapes_by_policy, train_bars, names, TRAIN_DAYS)
    parallel_test, weighted_test = parallel_end_metrics(configs, test_tapes_by_policy, test_bars, names, TEST_DAYS)
    return {
        "configs": config_meta,
        "policies": rendered,
        "trainChoice": trained_choice,
        "deployedChoice": deployed,
        "parallelEnd": {"laneCount": len(lanes), "training": parallel_train, "test": parallel_test,
                        "fourHour": four_hour_rows(weighted_test, configs)},
        "testBars": test_bars,
        "rawResults": test_results,
    }


def csv_outputs(out_dir: Path, families, policies, prefix):
    steps_file = out_dir / f"{prefix}-steps.csv"
    with steps_file.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["family", "step", "screened", "training_passes", "diagnostic_signal", "diagnostic_side", "selected_configs", "test_stage_passes"])
        for family in families:
            for row in family["stepRows"]:
                writer.writerow([
                    family["id"], row["step"], row["screened"], row["trainingPasses"],
                    row["diagnostic"]["signal"], row["diagnostic"]["side"], len(row["selected"]),
                    sum(x["testValidationPass"] for x in row["selected"]),
                ])
    detail_file = out_dir / f"{prefix}-configs.csv"
    with detail_file.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["family", "step", "signal", "side", "SL_ratio", "TP_gross_pct", "SL_pct", "hold_min", "coordination", "train_main_n", "train_main_pf", "train_real_n", "train_real_pf", "train_exec_n", "train_exec_pf", "test_main_n", "test_main_pf", "test_real_n", "test_real_pf", "test_exec_n", "test_exec_pf", "test_validation_pass", "test_net_pct", "test_drawdown_pct"])
        for family in families:
            for row in family["stepRows"]:
                for cfg in row["selected"]:
                    writer.writerow([
                        family["id"], cfg["step"], cfg["signal"], cfg["side"], cfg["slRatio"], cfg["tpGrossPct"], cfg["slPct"], cfg["holdMinutes"], cfg["coordination"],
                        cfg["trainStages"][1][0], cfg["trainStages"][1][1], cfg["trainStages"][2][0], cfg["trainStages"][2][1], cfg["trainStages"][3][0], cfg["trainStages"][3][1],
                        cfg["testStages"][1][0], cfg["testStages"][1][1], cfg["testStages"][2][0], cfg["testStages"][2][1], cfg["testStages"][3][0], cfg["testStages"][3][1], cfg["testValidationPass"], cfg["testExecNetPct"], cfg["testMaxDrawdownPct"],
                    ])
    write_hourly_csv(out_dir / f"{prefix}-four-hour.csv", policies)


def write_hourly_csv(hours_file, policies):
    with hours_file.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["end_policy", "window", "pause", "next", "four_hour_bin", "orders", "wins", "losses", "PF", "net_pct", "step_signal_detail", "lane_orders"])
        parallel = {"id": "parallel-all", "window": "", "pause": "", "next": "",
                    "fourHour": policies["parallelEnd"]["fourHour"]}
        for policy in [*policies["policies"], parallel]:
            for row in policy["fourHour"]:
                writer.writerow([policy["id"], policy["window"], policy["pause"], policy["next"], row["utcRange"], row["orders"], row["wins"], row["losses"], row["pf"], row["netPct"], json.dumps(row["steps"], separators=(",", ":")), row["laneOrders"]])


def main():
    global TRAIN_DAYS, TEST_DAYS, TOTAL_DAYS, END_POLICIES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("/tmp/study"))
    parser.add_argument("--month", default="2026-11")
    parser.add_argument("--out", type=Path, default=ROOT / "reports")
    parser.add_argument("--train-days", type=int, default=TRAIN_DAYS, help="training/pre-history days before the held-out simulation")
    parser.add_argument("--test-days", type=int, default=TEST_DAYS, help="held-out trade-simulation days")
    parser.add_argument("--all-end-lanes", action="store_true", help="evaluate all 6 End windows × 5 Pause × 5 Next lanes in parallel")
    args = parser.parse_args()
    if args.train_days < 1 or args.test_days < 1 or args.train_days + args.test_days > 30:
        raise SystemExit("Training plus held-out days must be between 2 and 30")
    TRAIN_DAYS, TEST_DAYS = args.train_days, args.test_days
    TOTAL_DAYS = TRAIN_DAYS + TEST_DAYS
    if args.all_end_lanes:
        END_POLICIES = [{"id": "off", "window": 0, "pause": 0, "next": 1}] + [
            {"id": f"e{window}-p{pause}-n{next_n}", "window": window, "pause": pause, "next": next_n}
            for window in range(1, 7) for pause in range(1, 6) for next_n in range(1, 6)
        ]
    files = sorted(args.data.glob(f"*-1m-{args.month}.zip"))
    symbols = [p.name.split("-1m-")[0] for p in files]
    if not 15 <= len(symbols) <= 100:
        raise SystemExit(f"Expected 15 to 100 one-minute archives for {args.month}; found {len(symbols)} in {args.data}")
    symbol_count = len(symbols)
    prefix = f"cts-{symbol_count}symbol-{TRAIN_DAYS}pre-{TEST_DAYS}test"
    start, raw, hashes = read_month(args.data, args.month, symbols, flow=True)
    names = sorted(raw)
    data = [raw[s][: TOTAL_DAYS * 1440] for s in names]
    if any(len(rows) != TOTAL_DAYS * 1440 for rows in data):
        raise ValueError("An input archive does not cover the full 20-day study window")
    train = [rows[: TRAIN_DAYS * 1440] for rows in data]
    test = [rows[TRAIN_DAYS * 1440 : TOTAL_DAYS * 1440] for rows in data]
    generic_events = tf.signals(data)

    with tempfile.TemporaryDirectory(prefix="cts30-10d-") as temporary:
        work = Path(temporary)
        checkout = work / "stable03"
        checkout.mkdir()
        for name in ("strategy_core.py", "ind_ported.py", "kernel.c"):
            content = subprocess.check_output(
                ["git", "show", f"{micro.REVISION}:server/pulse/{name}"], cwd=ROOT
            )
            (checkout / name).write_bytes(content)
        library = compile_screen(work)
        micro_names, micro_events = micro.entries(checkout, start, data, micro_only=True)
        micro_events = micro.candle_offsets(micro_events)
        generic = evaluate_family(
            "CTS-G active indications", tf.NAMES, generic_events, range(1, 16), tuple(sorted(set(tf.CFG["ratios"]) | set(THIN_SL_RATIOS))),
            train, test, library, names,
        )
        exact_micro = evaluate_family(
            "Stable-03 Micro", micro_names, micro_events, range(1, 4),
            tuple(sorted({0.1, 0.15, 0.2, 0.5, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0})),
            train, test, library, names,
        )

    for family in (generic, exact_micro):
        family["stepRows"] = step_rows(family["result"], family["id"])
    policies = evaluate_end_policies((generic, exact_micro), train, test, names)
    family_rows = []
    for family in (generic, exact_micro):
        family_rows.append({"id": family["id"], "signalNames": family["signalNames"], "stepRows": family["stepRows"]})
    # Enrich the report with source and data provenance, stage selection counts,
    # fees, and the untouched held-out split boundaries.
    manifest = {
        "source": "Binance Vision USD-M monthly 1m klines",
        "month": args.month,
        "window": {"symbols": names, "trainDays": TRAIN_DAYS, "testDays": TEST_DAYS, "trainStartUtc": args.month + "-01T00:00:00Z", "testStartUtc": args.month + f"-{TRAIN_DAYS + 1:02d}T00:00:00Z"},
        "fees": {"entryTakerBps": 5, "tpExitTakerBps": 5, "stopExitTakerBps": 5, "timeExitTakerBps": 5, "slippageBpsPerLeg": 0},
        "archives": {k: v for k, v in sorted(hashes.items())},
        "archiveSha256": {k: hashlib.sha256((args.data / k).read_bytes()).hexdigest() for k in sorted(hashes)},
        "selection": "Only configs passing all three stage gates on the first 10 days are selected. Holdout results do not rank configs.",
        "microSignalTimebase": "Stable-03 signal minutes are offsets from the first candle; replay preserves offsets and does not subtract epoch minutes.",
        "endPolicySelection": "Choose on training only: PF >= 1.15, net > 0, at least 20 trades, PF above off, and drawdown no higher than off. Holdout must also stay profitable with PF >= 1.15 and at least 10 trades or deployment remains off.",
        "parallelEndScope": "The paper allocator caps physical parent positions. Each passing lane contributes one unit of nominal position size. Parallel PF, net and drawdown are weighted by those units.",
    }
    selected_total = sum(len(row["selected"]) for family in family_rows for row in family["stepRows"])
    passed_steps = sum(row["trainingPasses"] for family in family_rows for row in family["stepRows"])
    payload = {
        "manifest": manifest,
        "families": [
            {"id": family["id"], "signalNames": family["signalNames"], "steps": family["stepRows"]}
            for family in family_rows
        ],
        "policies": policies["policies"],
        "trainChoice": policies["trainChoice"],
        "deployedChoice": policies["deployedChoice"],
        "parallelEnd": policies["parallelEnd"],
        "selectedConfigs": selected_total,
        "trainingPasses": passed_steps,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{prefix}-results.json").write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False))
    csv_outputs(args.out, family_rows, policies, prefix)
    template = (ROOT / "scripts" / "cts-30symbol-10day.html").read_text()
    template = template.replace("30-Symbol", f"{symbol_count}-Symbol").replace("10-Day", f"{TEST_DAYS}-Day").replace("first ten days", f"first {TRAIN_DAYS} days")
    html = template.replace("__RESULTS__", json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c"))
    (args.out / f"{prefix}.html").write_text(html)
    summary = [
        f"{symbol_count} symbols; {TRAIN_DAYS} training/pre-history days + {TEST_DAYS} held-out days; {selected_total} trained configs; {passed_steps} training-passing step rows.",
        f"Exec End: train choice {policies['trainChoice']}; held-out deploy decision {policies['deployedChoice']}.",
    ]
    for policy in policies["policies"]:
        t = policy["test"]
        summary.append(f"{policy['id']}: test orders {t['orders']}, PF {t['pf']}, net {t['netPct']}%, DD {t['maxDrawdownPct']}%, positive hours {t['positiveHours']}/{t['hours']}.")
    print("\n".join(summary), flush=True)


if __name__ == "__main__":
    main()
