#!/usr/bin/env python3
"""Replay a frozen Micro candidate with causal End, Axis and Block controls."""

import argparse
import csv
import json
from pathlib import Path

import micro_shortest_study as micro
from cts_30symbol_10day import apply_exec_end_many, make_trade_rows, portfolio_metrics
from postbase_progressions import compare
import exec_lanes


def study(data_dir, month, frozen):
    choices = frozen["factor3TrainingSelections"]
    if len(choices) != 1:
        raise ValueError("The frozen report must identify one factor 3 training selection")
    pick = choices[0]
    symbols = sorted(p.name.split("-1m-")[0] for p in data_dir.glob(f"*-1m-{month}.zip"))
    _, raw, hashes = micro.read_month(data_dir, month, symbols, flow=True)
    if not raw or any(len(rows) < micro.TOTAL_DAYS * 1440 for rows in raw.values()):
        raise ValueError(f"{month} requires complete 30-day symbol tapes")
    source, step, ratio, hold, path = (pick[k] for k in ("source", "tpStep", "slRatio", "holdMinutes", "path"))
    side = 1 if pick["side"] == "LONG" else -1
    names = sorted(raw)
    bars = [raw[s][:micro.TOTAL_DAYS * 1440] for s in names]
    events = micro._make_events(bars, (source,))[0, side]
    cfg = [[source, side, step, ratio, f"{path}-{hold}"]]
    floors = micro._stage_floors(step, 3.0, frozen["protocol"].get("stageIncrease", 1.0))
    days = micro.TRAIN_DAYS
    if days != micro.TEST_DAYS:
        raise ValueError("This comparison expects equal training and holdout lengths")
    offset = days * 1440
    tapes, bars_by_window, stage_checks = [], [], []
    for window, first in enumerate((micro.PREHISTORY_DAYS, micro.PREHISTORY_DAYS + days)):
        start = first * 1440
        candles = [rows[start:start + offset] for rows in bars]
        tape = micro._settle_tape(candles, micro.tf.split(events, start, days), side, step, ratio, hold)
        stages = [micro.tf.stats([r[3] for r in tape])]
        for rule, floor in zip(micro.tf.PATHS[path], floors[1:], strict=True):
            tape = micro.advance(tape, rule, floor, False)
            stages.append(micro.tf.stats([r[3] for r in tape]))
        tapes.append(tape)
        bars_by_window.append(dict(zip(names, candles, strict=True)))
        stage_checks.append(micro._stage_checks(stages, step, bool(window), floors))

    lanes = exec_lanes.config_of(dict(enabled=True, windows=list(range(1, 7)),
                                    pause=list(range(1, 6)), next=list(range(1, 6))))
    train_results = apply_exec_end_many([], tapes[0], 0, lanes, floors[-1])
    ranked = []
    base = portfolio_metrics(cfg, [tapes[0]], bars_by_window[0], names, days)
    for lane, tape in train_results.items():
        row = portfolio_metrics(cfg, [tape], bars_by_window[0], names, days)
        if (row["orders"] >= 20 and row["pf"] is not None and row["pf"] >= floors[-1]
                and row["netPct"] > 0 and row["pf"] > (base["pf"] or 0)
                and row["maxDrawdownPct"] <= base["maxDrawdownPct"]):
            ranked.append((row["positiveHours"], row["orders"], row["pf"], -row["maxDrawdownPct"], lane))
    lane = max(ranked)[-1] if ranked else None
    picked = [train_results[lane], apply_exec_end_many(tapes[0], tapes[1], offset, (lane,), floors[-1])[lane]] if lane else tapes

    def joined(windows, allocate):
        rows = []
        for i, tape in enumerate(windows):
            selected = (portfolio_metrics(cfg, [tape], bars_by_window[i], names, days)["selected"]
                        if allocate else make_trade_rows(cfg, [tape], names))
            for a, b, symbol, index, net, why, *_ in selected:
                rows.append([a + i * offset, b + i * offset, symbol, index, net, why])
        return sorted(rows, key=lambda row: (row[0], row[2]))

    parent = joined(tapes, False)
    comparisons = []
    policies = [("End off", tapes)]
    if lane:
        policies.append((lane.key, picked))
    for policy, windows in policies:
        progress = compare({"configs": cfg, "trades": parent, "guard": {"trades": joined(windows, True)}}, lambda _: floors[-1])
        for index, label in enumerate(progress["labels"]):
            for window in (0, 1):
                start = window * offset
                fills = [[a-start, b-start, symbol, 0, net * weights[index], why, weights[index]]
                         for a, b, symbol, _, net, why, weights, *_ in progress["ledger"]
                         if start <= a < start + offset and weights[index] > 0]
                marks = micro.mark_risk({"days": days, "configs": cfg, "trades": fills}, bars_by_window[window],
                                        cost=micro.FEE, tp_exit_fee=micro.FEE, stop_exit_fee=micro.FEE, time_exit_fee=micro.FEE)
                comparisons.append({"end": policy, "coordination": label, "period": ("training", "holdout")[window],
                                    **micro.metric([r[4] for r in fills]), "markedDrawdownPct": 100 * marks["draw"],
                                    "positiveHours": sum(x > 0 for x in marks["hourly"]), "hours": len(marks["hourly"]),
                                    "totalVolume": sum(r[6] for r in fills)})
    return {"frozenSourceMonth": frozen["protocol"]["month"], "month": month, "archives": hashes,
            "symbols": names, "feesBpsPerLeg": 5, "slippageBpsPerLeg": 0, "source": source, "tpStep": step,
            "side": pick["side"], "slRatio": ratio, "holdMinutes": hold, "path": path, "minExecPF": floors[-1],
            "trainingGates": stage_checks[0], "holdoutGates": stage_checks[1],
            "trainingEndCandidates": len(ranked), "trainingEndPick": lane.key if lane else None,
            "researchScope": "Axis and Block use causal per-Set paper evidence. Variants are diagnostics even if the frozen Set fails a stage gate.",
            "comparisons": comparisons}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--month", required=True)
    parser.add_argument("--frozen", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = study(args.data, args.month, json.loads(args.frozen.read_text()))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "coordination.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    with (args.out / "coordination.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(result["comparisons"][0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(result["comparisons"])
