"""Compare independent Block counts on 25 symbols and five 12-day holdouts."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import heapq
from itertools import groupby, product
import json
from pathlib import Path

from tp_frequency import ROOT, SYMBOLS, NAMES, read_month, replay, signals, split
from cts_forward import allocate
from render_postbase import risk
from postbase_study import stats
import block_rounds
import signal_sources as source
from cts_lanes import advance
from tp_frequency import floor

ADDED = "XLM UNI APT FIL ETC ATOM WLD AR OP INJ".split()
MONTHS = ["2026-02", "2026-04", "2026-06", "2026-09", "2026-11"]
ARMS = list(product((False, True), (2, 3, 5), (0.05, 0.1, 0.2), (False, True)))


def weight(tape, configs, arm):
    auto, top, ratio, hold_top = arm
    book = block_rounds.RoundsBook(
        cfg=block_rounds.config_of(
            {
                "enabled": True,
                "relations": ["set"],
                "maxMult": 1.5,
                "auto": auto,
                "autoN": 30,
                "autoMin": 15,
                "autoPf": 1.15,
                "autoRatio": ratio,
                "counts": {
                    str(n): {
                        "on": not auto,
                        "ratio": 0 if auto else ratio,
                        "step": True,
                        "pause": 1,
                        "maxLevel": top,
                        "holdMaxUntilPositive": hold_top,
                    }
                    for n in block_rounds.COUNTS
                },
            }
        )
    )
    pending = []
    filled = []
    for minute, trades in groupby(tape, key=lambda row: row[0]):
        while pending and pending[0][0] < minute:
            _, index, net = heapq.heappop(pending)
            book.closed(str(index), net)
        for a, b, symbol, i, net, reason in trades:
            name, side, step, _, path = configs[i]
            key = block_rounds.keys_of(symbol, side, name, "base", step, path, str(i))
            mult, _ = book.ask(key)
            index = len(filled)
            book.opened(str(index), key, mult)
            filled.append([a, b, symbol, i, net * mult, reason, mult])
            heapq.heappush(pending, (b, index, net))
    while pending:
        _, index, net = heapq.heappop(pending)
        book.closed(str(index), net)
    per_count = []
    for n in block_rounds.COUNTS:
        groups = [g for gid, g in book.groups.items() if gid.endswith(f"\t{n}")]
        per_count.append(
            (
                n,
                sum(g["blocks"] for g in groups),
                sum(g["recovered"] for g in groups),
                sum(g["level"] > 0 for g in groups),
                sum(bool(g.get("heldAdd")) for g in groups),
            )
        )
    return filled, per_count


def branch_portfolio(data, names):
    # Fixed-exit geometries from the CTS-C branch catalog, replayed with
    # CTS-G's corresponding signal definitions and the Rapid stage path.
    setups = (
        ("trend-eff", -1, 3, 1, 15, "Rapid"),
        ("trend-eff", -1, 4, 1, 15, "Rapid"),
        ("bb-bounce", -1, 3, 1, 15, "Rapid"),
        ("bb-bounce", -1, 4, 1, 15, "Rapid"),
        ("bb-bounce", -1, 6, 0.7183098591549296, 30, "Rapid"),
        ("rsi-reversal", 1, 3, 1, 15, "Rapid"),
        ("rsi-reversal", 1, 4, 1, 15, "Rapid"),
        ("rsi-reversal", -1, 6, 0.7183098591549296, 30, "Rapid"),
    )
    candidates = {}
    for family in {key[0] for key in setups}:
        for i, rows in enumerate(data):
            o, h, l, c, v, _ = zip(*rows)
            states = source.states(c, family, "short", h, l, v, o, range(len(rows)))
            for t in range(16 * 1440 - 1, len(states) - 1):
                sign = states[t]
                if sign and sign != states[t - 1] and v[t] > 1.6 * sum(v[t - 20 : t]) / 20:
                    candidates.setdefault((family, sign), []).append((t + 1 - 16 * 1440, i))
    configs, ledger, stages = [], [], []
    for i, key in enumerate(setups):
        family, side, step, ratio, hold, path = key
        modes, tape = replay([rows[16 * 1440 :] for rows in data], sorted(candidates.get((family, side), [])), key)
        stages.append([*key, *(cell for stage in modes for cell in stage[:3])])
        configs.append([family, side, step, ratio, path])
        ledger.extend([a, b, names[sym], i, v, why] for a, b, sym, v, why, *_ in tape)
    ledger.sort(key=lambda r: (r[0], r[3], r[2]))
    return configs, allocate(ledger, configs, None), stages


def run(job):
    folder, period, report, manifest = job
    names = sorted(s + "USDT" for s in SYMBOLS + ADDED)
    _, bars, hashes = read_month(folder, period, names, flow=True)
    if any(manifest[k] != v for k, v in hashes.items()):
        raise ValueError(f"Unverified inputs in {period}")
    data = [bars[s][: 28 * 1440] for s in names]
    events = signals(data)
    sample = [rows[16 * 1440 :] for rows in data]
    chosen = [r for s, n, p, b, choices in report["steps"] for r in choices]
    chosen.sort(key=lambda r: [-r[0][2], *r[6]], reverse=True)
    configs, ledger, last25 = [], [], []
    for i, (key, *_) in enumerate(chosen):
        name, side, step, ratio, hold, path = key
        entries = split(events[NAMES.index(name), side], 16 * 1440, 12)
        _, tape = replay(sample, entries, key)
        configs.append([name, side, step, ratio, f"{path}-{hold}"])
        ledger.extend([a, b, names[symbol], i, net, why] for a, b, symbol, net, why, *_ in tape)
        approved = advance(tape, (25, 0, 1), floor(step) + 0.1, False)
        last25.extend([a, b, names[symbol], i, net, why] for a, b, symbol, net, why, *_ in approved)
    ledger.sort(key=lambda row: (row[0], row[3], row[2]))
    admitted = allocate(ledger, configs, None)
    last25.sort(key=lambda row: (row[0], row[3], row[2]))
    guarded = allocate(last25, configs, None)
    sample_by_name = dict(zip(names, sample))
    portfolio = dict(days=12, configs=configs)
    branch_configs, branch_orders, branch_stages = branch_portfolio(data, names)
    results, details = [], []
    for arm in [None, "Last-25", "CTS-C bracket adaptation", *ARMS]:
        active_portfolio = portfolio
        if arm is None:
            trades, counts, label = admitted, [], "Fixed"
        elif arm == "Last-25":
            trades, counts, label = guarded, [], arm
        elif arm == "CTS-C bracket adaptation":
            trades, counts, label = branch_orders, [], arm
            active_portfolio = dict(portfolio, configs=branch_configs)
        else:
            trades, counts = weight(admitted, configs, arm)
            label = "/".join(map(str, arm))
        n, pf, net, wins = stats([r[4] for r in trades])
        marks = risk(dict(active_portfolio, trades=trades), sample_by_name)
        hours = marks["hourly"]
        results.append(
            [
                period,
                label,
                n,
                pf,
                net,
                wins,
                marks["draw"],
                sum(x > 0 for x in hours),
                sum(x < 0 for x in hours),
                hours.count(0),
                sum(len(r) > 6 and r[6] > 1 for r in trades),
                max((r[6] for r in trades if len(r) > 6), default=1),
            ]
        )
        details.extend([period, label, *row] for row in counts)
    print(f"{period} | {len(admitted)} admitted", flush=True)
    return results, details, [[period, *row] for row in branch_stages]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    args = parser.parse_args()
    manifest = {}
    for filename in ("tp-frequency-archives.json", "block-recovery-archives.json"):
        manifest.update(json.loads((ROOT / "presets" / filename).read_text()))
    report = (ROOT / "reports/tp-frequency.html").read_text()
    data = json.loads(report.split("const {reports,rules,signals,checks,december}=", 1)[1].split(", $=id=>", 1)[0])
    jobs = [(args.data, d["month"], d, manifest) for d in data["reports"] if d["month"] in MONTHS]
    with ProcessPoolExecutor(4) as pool:
        results = list(pool.map(run, jobs))
    for j, (filename, header) in enumerate(
        (
            (
                "block-recovery-25-symbols.csv",
                "month,arm,orders,pf,net,wins,marked_dd,positive,negative,flat,raised,max_multiple",
            ),
            ("block-recovery-counts.csv", "month,arm,count,completed_blocks,recovered,open_deficits,held_top"),
            (
                "cts-c-bracket-adaptation.csv",
                "month,source,side,step,sl_ratio,hold,path,base_orders,base_pf,base_net,main_orders,main_pf,main_net,real_orders,real_pf,real_net,exec_orders,exec_pf,exec_net",
            ),
        ),
    ):
        with (ROOT / "reports" / filename).open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(header.split(","))
            writer.writerows(row for result in results for row in result[j])


if __name__ == "__main__":
    main()
