"""Measure the effect of modeled execution cost on TP steps 1–3."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import json
from pathlib import Path
import subprocess
import tempfile

from tp_frequency import ROOT, SYMBOLS, COST, evaluate_month, read_month, signals

RATES = (COST, 0.0008, 0.0004, 0.0)


def month(job):
    folder, period, lib, manifest = job
    names = sorted(s + "USDT" for s in SYMBOLS)
    _, bars, hashes = read_month(folder, period, names, flow=True)
    if any(manifest[name] != digest for name, digest in hashes.items()):
        raise ValueError(f"Archive differs in {period}")
    data = [bars[name][: 28 * 1440] for name in names]
    events = signals(data)
    training = [rows[1440 : 16 * 1440] for rows in data]
    validation = [rows[16 * 1440 :] for rows in data]
    step_rows = []
    portfolio_rows = []
    for cost in RATES:
        result = evaluate_month(names, events, training, validation, lib, cost=cost, steps=(1, 2, 3))
        for step, tested, passed, _, chosen in result["steps"]:
            step_rows.append(
                (
                    period,
                    cost,
                    step,
                    tested,
                    passed,
                    len(chosen),
                    sum(x[3] for x in chosen),
                    sum(x[2][3][0] for x in chosen),
                )
            )
        variants = result["portfolios"][-1][2]
        for gate, sizing, (n, pf, net, wins), marks, trades in variants:
            hours = marks["hourly"]
            gains = sum(max(0, r[4]) for r in trades)
            losses = sum(max(0, -r[4]) for r in trades)
            portfolio_rows.append(
                (
                    period,
                    cost,
                    gate,
                    sizing,
                    n,
                    pf,
                    net,
                    wins,
                    gains,
                    losses,
                    marks["draw"],
                    sum(x > 0 for x in hours),
                    sum(x < 0 for x in hours),
                    hours.count(0),
                )
            )
    print(f"Finished {period}", flush=True)
    return step_rows, portfolio_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((ROOT / "presets/tp-frequency-archives.json").read_text())
    with tempfile.TemporaryDirectory() as work:
        lib = Path(work) / "screen.so"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-O3",
                "-ffp-contract=off",
                "-fPIC",
                "-shared",
                ROOT / "scripts/cts_screen.cpp",
                "-o",
                lib,
            ],
            check=True,
        )
        jobs = [(args.data, f"2026-{m:02}", lib, manifest) for m in range(1, 12)]
        with ProcessPoolExecutor(4) as pool:
            results = list(pool.map(month, jobs))
    for filename, headers, rows in (
        (
            "tp-cost-steps.csv",
            "month,cost,step,screened,training_passes,selected,validation_passes,candidate_orders",
            (row for steps, _ in results for row in steps),
        ),
        (
            "tp-cost-portfolios.csv",
            "month,cost,type_gate,sizing,orders,pf,net,wins,gains,losses,marked_dd,positive,negative,flat",
            (row for _, portfolios in results for row in portfolios),
        ),
    ):
        with (ROOT / "reports" / filename).open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(headers.split(","))
            writer.writerows(rows)


if __name__ == "__main__":
    main()
