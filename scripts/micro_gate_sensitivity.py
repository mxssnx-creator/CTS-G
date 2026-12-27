#!/usr/bin/env python3
"""Walk-forward sensitivity of Micro TP1-3 stage PF gates on public symbols."""

from __future__ import annotations

import argparse
import csv
import html
import json
from pathlib import Path
import subprocess
import tempfile

from minute_lanes import read_month
from postbase_study import ROOT
import stable03_micro_study as micro
import tp_frequency as tf


CASES = (
    ("research-default", None, 0.05),
    ("micro-1.01-1.02-1.03-stage0.05", {1: 1.01, 2: 1.02, 3: 1.03}, 0.05),
    ("micro-1.01-flat-stage0.05", {1: 1.01, 2: 1.01, 3: 1.01}, 0.05),
    ("micro-1.01-1.02-1.03-stage0.02", {1: 1.01, 2: 1.02, 3: 1.03}, 0.02),
    # Engine parity: the configured per-step floor is the same at Base/Main/Real/Exec;
    # stage_margin models an additional gate and therefore has to be zero here.
    ("micro-1.01-1.02-1.03-all-stages", {1: 1.01, 2: 1.02, 3: 1.03}, 0.0),
    ("micro-1.01-flat-all-stages", {1: 1.01, 2: 1.01, 3: 1.01}, 0.0),
)


def build_library(work: Path) -> Path:
    lib = work / "screen.so"
    subprocess.run(
        ["g++", "-std=c++17", "-O3", "-shared", "-fPIC", "-ffp-contract=off",
         ROOT / "scripts/cts_screen.cpp", "-o", lib], check=True,
    )
    return lib


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=Path("/tmp/study"))
    ap.add_argument("--month", default="2026-11")
    ap.add_argument("--out", type=Path, default=ROOT / "reports")
    args = ap.parse_args()
    archives = sorted(args.data.glob(f"*-1m-{args.month}.zip"))
    names = [p.name.split("-1m-")[0] for p in archives]
    if not 15 <= len(names) <= 100:
        raise SystemExit(f"Expected 15 to 100 one-minute archives for {args.month}; found {len(names)}")
    symbol_count = len(names)
    prefix = (
        "micro-gate-sensitivity"
        if symbol_count == 30 and args.month == "2026-11"
        else f"micro-gate-sensitivity-{symbol_count}symbol-{args.month}"
    )
    start, raw, hashes = read_month(args.data, args.month, names, flow=True)
    names = sorted(raw)
    data = [raw[s][: 20 * 1440] for s in names]
    if any(len(rows) != 20 * 1440 for rows in data):
        raise ValueError("An input archive does not cover the full 20-day study window")
    train = [rows[: 10 * 1440] for rows in data]
    test = [rows[10 * 1440 :] for rows in data]
    with tempfile.TemporaryDirectory(prefix="cts-micro-gates-") as temp:
        work = Path(temp)
        checkout = work / "stable03"
        checkout.mkdir()
        for filename in ("strategy_core.py", "ind_ported.py", "kernel.c"):
            content = subprocess.check_output(["git", "show", f"{micro.REVISION}:server/pulse/{filename}"], cwd=ROOT)
            (checkout / filename).write_bytes(content)
        lib = build_library(work)
        signal_names, raw_events = micro.entries(checkout, start, data, micro_only=True)
        events = micro.candle_offsets(raw_events)
        results = []
        for label, floor_map, margin in CASES:
            print(f"running {label}: {len(signal_names)} Micro indications, {symbol_count} symbols", flush=True)
            result = tf.evaluate_month(
                names, events, train, test, lib, cost=0.0005, tp_exit_fee=0.0005,
                stop_exit_fee=0.0005, time_exit_fee=0.0005, steps=(1, 2, 3),
                signal_names=signal_names, ratios=(0.5, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0),
                holds=tf.CFG["holds"], train_days=10, test_days=10, train_start_day=0,
                max_per_step=100, min_pf_by_step=floor_map, stage_margin=margin,
            )
            results.append((label, floor_map, margin, result))

    payload = {
        "source": "Binance Vision USD-M 1m candles",
        "month": args.month,
        "symbols": names,
        "trainDays": 10,
        "testDays": 10,
        "fees": {"entryTakerBps": 5, "tpExitTakerBps": 5, "slExitTakerBps": 5, "timeExitTakerBps": 5, "slippageBpsPerLeg": 0},
        "archives": hashes,
        "relationDisposition": "relation lanes remain off; the repo's prior two-window comparison found no stable lift",
        "cases": [],
    }
    csv_rows = []
    for label, floor_map, margin, result in results:
        case = {"name": label, "stepFloors": floor_map, "stageIncrement": margin, "steps": [], "portfolios": []}
        for step, screened, passed, best, choices in result["steps"]:
            row = {"step": step, "screened": screened, "trainingPasses": passed,
                   "selected": len(choices), "heldoutStagePasses": sum(c[3] for c in choices), "configs": [],
                   "bestTraining": {"signal": best[0][0], "side": "LONG" if best[0][1] > 0 else "SHORT",
                                    "slRatio": best[0][3], "holdMinutes": best[0][4], "path": best[0][5],
                                    "stages": best[1]}}
            for key, train_stats, test_stats, validation, tape, marks, _priority in choices:
                cfg = {"signal": key[0], "side": "LONG" if key[1] > 0 else "SHORT", "step": key[2],
                       "slRatio": key[3], "holdMinutes": key[4], "path": key[5],
                       "trainStages": train_stats, "testStages": test_stats,
                       "testPass": validation, "testOrders": len(tape),
                       "testNetPct": round(sum(x[3] for x in tape) * 100, 6),
                       "testDrawdownPct": round(marks["draw"] * 100, 6),
                       "positiveHours": sum(x > 0 for x in marks["hourly"]), "hours": len(marks["hourly"])}
                row["configs"].append(cfg)
                csv_rows.append([label, *[floor_map.get(key[2], tf.floor(key[2])) if floor_map else tf.floor(key[2])], margin,
                                  key[2], key[0], cfg["side"], key[3], key[4], key[5],
                                  len(tape), stats_pf(test_stats[0]), stats_pf(test_stats[1]), stats_pf(test_stats[2]), stats_pf(test_stats[3]),
                                  cfg["testNetPct"], cfg["testDrawdownPct"], cfg["positiveHours"], cfg["hours"], validation])
            case["steps"].append(row)
        for policy, configs, variants in result["portfolios"]:
            pcase = {"policy": policy, "configs": len(configs), "variants": []}
            for gate, coordination, metrics, marks, _fills in variants if configs else ():
                pcase["variants"].append({"gate": gate, "coordination": coordination,
                    "orders": metrics[0], "pf": metrics[1], "netPct": round(metrics[2] * 100, 6),
                    "positiveHours": sum(x > 0 for x in marks["hourly"]), "hours": len(marks["hourly"]),
                    "drawdownPct": round(marks["draw"] * 100, 6), "peakOrders": marks["peakOrders"]})
            case["portfolios"].append(pcase)
        payload["cases"].append(case)

    args.out.mkdir(parents=True, exist_ok=True)
    json_path = args.out / f"{prefix}-results.json"
    csv_path = args.out / f"{prefix}-configs.csv"
    steps_path = args.out / f"{prefix}-steps.csv"
    html_path = args.out / f"{prefix}.html"
    json_path.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False))
    with csv_path.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["case", "base_floor", "stage_increment", "step", "indication", "side", "sl_ratio", "hold_minutes", "path", "test_orders", "base_pf", "main_pf", "real_pf", "exec_pf", "test_net_pct", "test_drawdown_pct", "positive_hours", "hours", "stage_pass"])
        writer.writerows(csv_rows)
    with steps_path.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["case", "step", "screened", "training_passes", "best_signal", "best_side", "best_sl_ratio", "best_hold_minutes", "best_path", "base_n", "base_pf", "base_net", "main_n", "main_pf", "main_net", "real_n", "real_pf", "real_net", "exec_n", "exec_pf", "exec_net"])
        for case in payload["cases"]:
            for item in case["steps"]:
                best = item["bestTraining"]
                writer.writerow([case["name"], item["step"], item["screened"], item["trainingPasses"], best["signal"], best["side"], best["slRatio"], best["holdMinutes"], best["path"], *[v for stage in best["stages"] for v in stage[:3]]])

    rows = []
    for case in payload["cases"]:
        for item in case["steps"]:
            best = item["bestTraining"]
            stage_text = " · ".join(f"{name} n={stage[0]} PF={stage[1]} net={stage[2]}" for name, stage in zip(("Base", "Main", "Real", "Exec"), best["stages"]))
            rows.append(f"<tr><td>{html.escape(case['name'])}</td><td>TP{item['step']}</td><td>{item['screened']}</td><td>{item['trainingPasses']}</td><td>{html.escape(best['signal'])} {best['side']}; SL×{best['slRatio']}; {best['holdMinutes']}m; {html.escape(best['path'])}<br>{html.escape(stage_text)}</td><td>{item['heldoutStagePasses']}/{item['selected']}</td></tr>")
        for policy in case["portfolios"]:
            for variant in policy["variants"]:
                rows.append(f"<tr><td>{html.escape(case['name'])} · {html.escape(policy['policy'])}</td><td>{html.escape(variant['gate'])} / {html.escape(variant['coordination'])}</td><td>{variant['orders']}</td><td>{variant['pf']}</td><td>net {variant['netPct']}% · DD {variant['drawdownPct']}% · up hours {variant['positiveHours']}/{variant['hours']}</td></tr>")
    page = """<!doctype html><meta charset=utf-8><title>Micro TP gate sensitivity</title>
<style>body{font:15px system-ui;max-width:1250px;margin:2rem auto;padding:0 1rem;color:#17212b}table{border-collapse:collapse;width:100%;margin:1rem 0}td,th{padding:.5rem;border:1px solid #ccd3d9;text-align:left}th{background:#edf2f6}.note{background:#f5f7f9;padding:1rem}</style>
<h1>Micro TP1–3 gate sensitivity</h1><p class=note>__SYMBOL_COUNT__ public Binance USD-M symbols; 10 training days and 10 held-out days; 5 bps taker fee on entry and every exit; zero slippage. Training gates select configs; held-out results are not used to select them. This is paper research, not a live-profit guarantee.</p>
<table><thead><tr><th>Gate case</th><th>Step</th><th>Screened</th><th>Training configs passed</th><th>Best training config and stage evidence</th><th>Held-out passes / selected</th></tr></thead><tbody>__ROWS__</tbody></table>
<p>When no training config passes, Axis and Block variants have no held-out configs to coordinate and are omitted. Relation remains off because prior sealed windows did not show a stable lift. The steps CSV includes the best training candidate even when it fails a count, PF or net gate. The config CSV contains held-out TP, SL ratio, signal, path, staged PF, orders, net, drawdown and positive-hour details for selected configs.</p>""".replace("__ROWS__", "\n".join(rows))
    html_path.write_text(page.replace("__SYMBOL_COUNT__", str(symbol_count)))
    print(f"wrote {json_path}\n      {steps_path}\n      {csv_path}\n      {html_path}", flush=True)


def stats_pf(stats):
    return stats[1]


if __name__ == "__main__":
    main()
