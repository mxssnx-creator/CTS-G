"""Reconcile the cross-project screen, then replay survivors on November without refitting."""

import argparse
import csv
import gzip
import json
from pathlib import Path
import cts_lanes as lanes
from postbase_study import ROOT, SYMBOLS, stats
from minute_lanes import read_month
from render_postbase import risk


def validate_ledger(stages, ledger, step, path):
    if stats([x[3] for x in ledger]) != stages[-1]:
        raise ValueError("Exec count or P&L differs")
    for entry, end, sym, net, reason, *chain in ledger:
        if len(chain) != 3 or entry > end:
            raise ValueError("Missing ancestor")
        for k, (count, last, gain, loss) in enumerate(chain):
            floor = max(1.15, step * 0.015 + 1) + 0.05 * k
            if count < lanes.PATHS[path][k][0] or last >= entry or gain <= 0 or gain < floor * loss:
                raise ValueError("Unqualified entry")


def mark(ledger, side, days, bars):
    trades = [[a, b, s, 0, v, why] for a, b, s, v, why, *_ in ledger]
    return risk(dict(trades=trades, days=days, configs=[["", side]]), bars)


def render(folder, results, nov_files):
    out = ROOT / "reports"
    by_step = [[i, 0, 0, 0, 0] for i in range(1, 13)]
    chosen = []
    with gzip.open(out / "cts-screen.csv.gz", "wt", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["profile", "side", "step", "sl_ratio", "path"]
            + [
                f"{sample}_{stage}_{field}"
                for sample in ("train", "test")
                for stage in ("base", "main", "real", "exec")
                for field in ("orders", "pf", "net", "wins")
            ]
            + ["passed_both"]
        )
        for row in results:
            name, side, step, ratio, path, train, test, passed, ledger = row
            by_step[step - 1][1] += 1
            if bool(test) != lanes.passes(train, step) or passed != bool(test and lanes.passes(test, step, True)):
                raise ValueError("Incorrect stage promotion")
            writer.writerow(
                row[:5] + [x for stage in train + (test or [[None] * 4] * 4) for x in stage] + [passed]
            )
            if test:
                by_step[step - 1][2] += 1
                by_step[step - 1][3] += int(passed)
                validate_ledger(test, ledger, step, path)
                chosen.append(row)
    _, bars, _ = read_month(folder, "2026-10", [s + "USDT" for s in SYMBOLS])
    bars = {s: rows[16 * 1440 : 28 * 1440] for s, rows in bars.items()}
    for row in chosen:
        row.append(mark(row[8], row[1], 12, bars))
    del bars
    wanted = {r[0] for r in chosen if r[7]}
    events = {}
    for file in nov_files:
        signals = json.loads(file.read_text())
        for sym, mapping in signals.items():
            for name in wanted.intersection(mapping):
                for t, side in mapping[name]:
                    events.setdefault((name, side), []).append((t, sym))
        del signals
    _, bars, _ = read_month(folder, "2026-11", [s + "USDT" for s in SYMBOLS])
    lanes.BARS[1] = {s: rows[1440 : 16 * 1440] for s, rows in bars.items()}
    lanes.BARS[16] = {s: rows[16 * 1440 : 28 * 1440] for s, rows in bars.items()}
    for row in chosen:
        if not row[7]:
            continue
        name, side, step, ratio, path = row[:5]
        for day, days in ((1, 15), (16, 12)):
            base = lanes.fills(sorted(events.get((name, side), [])), day, days, side, step, ratio)
            stages, ledger = lanes.run_path(base, path, step, True)
            validate_ledger(stages, ledger, step, path)
            row.extend([stages, ledger, mark(ledger, side, days, lanes.BARS[day])])
        if lanes.passes(row[10], step) and lanes.passes(row[13], step, True):
            by_step[step - 1][4] += 1
    chosen.sort(key=lambda r: (not r[7], r[2], r[0], r[1], r[3], r[4]))
    payload = dict(rows=chosen, counts=by_step, profiles=len(set(r[0] for r in results)), paths=lanes.PATHS)
    template = Path(__file__).with_name("cts_report.html").read_text()
    raw = json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    (out / "cts-lane-audit.html").write_text(template.replace("__RESULTS__", raw))
    print(by_step, flush=True)
    for r in chosen:
        if r[7]:
            print(r[:5], [r[i][-1] for i in (5, 6, 10, 13)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("files", type=Path, nargs=4)
    args = parser.parse_args()
    render(args.data, [r for f in args.files[:2] for r in json.loads(f.read_text())], args.files[2:])
