"""Replay exact Stable-03 indications through current CTS-G's post-Base lanes."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from collections import defaultdict
import csv
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

from block_recovery_study import ADDED, MONTHS
from tp_frequency import ROOT, SYMBOLS, evaluate_month, read_month, signals

REVISION = "f407ffd5c7e6a79e59494f3d8321e2eb1ca47032"
PRIMARY = (
    "confluence-break",
    "axis",
    "rsimom-10-25",
    "confluence-trend",
    "compression",
    "streak",
    "break-20",
    "htf-pullback",
    "vol-regime",
    "klinger",
    "ultimate",
    "rvi",
    "frama",
)


def entries(checkout, start, data, confirmed=False):
    sys.path.insert(0, str(checkout))
    core = importlib.import_module("strategy_core")
    ported = importlib.import_module("ind_ported")
    core.INDICATIONS.update(ported.MICRO)
    wanted = tuple(ported.MICRO) + tuple(name for name in PRIMARY if name in core.INDICATIONS)
    branches = [(name, 1, mode) for name in wanted for mode in ("follow", "fade")]
    branches += [(name, 5, "follow") for name in ("confluence-break", "axis", "rsimom-10-25")]
    if confirmed:
        branches = [(name, minutes, "follow") for name in ported.MICRO for minutes in (1, 5)]
    names = [core.Stream(*entry).id for entry in branches]
    events = defaultdict(list)
    for symbol, rows in enumerate(data):
        t = (np.arange(len(rows), dtype=np.int64) + start) * 60000
        o, h, l, c, v, _ = map(np.asarray, zip(*rows))
        lanes = core.LaneSet(core.Bars(t, o, h, l, c, v), (1, 5, 15, 60) if confirmed else (1, 5))
        for index, entry in enumerate(branches):
            at, direction = lanes.signals(core.Stream(*entry), confirm=(5, 15, 60) if confirmed else ())
            for minute, side in zip(at, direction, strict=True):
                if minute + 1 < len(rows):
                    events[index, int(side)].append((int(minute + 1), symbol))
    if confirmed:
        return tuple(names), {key: sorted(tape) for key, tape in events.items()}
    volume_events = signals(data)
    # A branch trigger can be coordinated with existing volume, relative-return
    # or market-breadth evidence on the same closed minute and direction.
    selected = (0, 4, 8, 10)
    for name in ("confluence-break@1m:follow", "axis@1m:follow", "rsimom-10-25@1m:follow"):
        branch = names.index(name)
        for side in (-1, 1):
            aligned = {row for i in selected for row in volume_events[i, side]}
            events[len(names), side] = [row for row in events[branch, side] if row in aligned]
        names.append(name + " + flow")
    return tuple(names), {key: sorted(tape) for key, tape in events.items()}


def month(job):
    folder, period, checkout, library, manifest, confirmed = job
    names = sorted(s + "USDT" for s in SYMBOLS + ADDED)
    start, bars, files = read_month(folder, period, names, flow=True)
    if any(manifest[name] != value for name, value in files.items()):
        raise ValueError(f"Bad candle archive for {period}")
    data = [bars[s][: 28 * 1440] for s in names]
    source_names, events = entries(checkout, start, data, confirmed)
    result = evaluate_month(
        names,
        events,
        [v[1440 : 16 * 1440] for v in data],
        [v[16 * 1440 :] for v in data],
        library,
        steps=range(1, 4 if confirmed else 13),
        ratios=(1.5, 2.0, 2.5, 3.0) if confirmed else None,
        signal_names=source_names,
    )
    print(period, len(source_names), sum(map(len, events.values())), flush=True)
    return period, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument(
        "--confirm-micro",
        action="store_true",
        help="Use Stable-03 higher-timeframe confirmation on its Micro sources",
    )
    args = parser.parse_args()
    manifest = {}
    for file in ("tp-frequency-archives.json", "block-recovery-archives.json"):
        manifest.update(json.loads((ROOT / "presets" / file).read_text()))
    with tempfile.TemporaryDirectory() as work:
        checkout = Path(work)
        for name in ("strategy_core.py", "ind_ported.py", "kernel.c"):
            content = subprocess.check_output(["git", "show", f"{REVISION}:server/pulse/{name}"], cwd=ROOT)
            (checkout / name).write_bytes(content)
        library = checkout / "screen.so"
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
                library,
            ],
            check=True,
        )
        with ProcessPoolExecutor(4) as pool:
            result = list(
                pool.map(month, [(args.data, m, checkout, library, manifest, args.confirm_micro) for m in MONTHS])
            )
    directory = ROOT / "reports"
    for filename, columns in (
        ("stable03-steps.csv", "month,step,screened,training_passes,selected,validation_passes"),
        (
            "stable03-configs.csv",
            "month,signal,side,step,sl_ratio,hold,path,train_exec_orders,train_exec_pf,test_main_orders,test_main_pf,test_real_orders,test_real_pf,test_exec_orders,test_exec_pf,test_net,positive,negative,flat,marked_dd,passed",
        ),
        ("stable03-portfolios.csv", "month,priority,gate,sizing,orders,pf,net,positive,negative,flat,marked_dd"),
    ):
        output_name = filename.replace("stable03-", "stable03-confirmed-") if args.confirm_micro else filename
        with (directory / output_name).open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(columns.split(","))
            for period, data in result:
                if filename == "stable03-portfolios.csv":
                    for policy, _, variants in data["portfolios"]:
                        for gate, sizing, (n, pf, net, _), risk, _ in variants:
                            h = risk["hourly"]
                            writer.writerow(
                                [
                                    period,
                                    policy,
                                    gate,
                                    sizing,
                                    n,
                                    pf,
                                    net,
                                    sum(x > 0 for x in h),
                                    sum(x < 0 for x in h),
                                    h.count(0),
                                    risk["draw"],
                                ]
                            )
                    continue
                for step, tested, n, _, selected in data["steps"]:
                    if filename == "stable03-steps.csv":
                        writer.writerow([period, step, tested, n, len(selected), sum(c[3] for c in selected)])
                    else:
                        for config, train, test, passed, _, risk, _ in selected:
                            h = risk["hourly"]
                            writer.writerow(
                                [
                                    period,
                                    *config,
                                    *train[3][:2],
                                    *(x for stage in test[1:] for x in stage[:2]),
                                    test[3][2],
                                    sum(x > 0 for x in h),
                                    sum(x < 0 for x in h),
                                    h.count(0),
                                    risk["draw"],
                                    passed,
                                ]
                            )


if __name__ == "__main__":
    main()
