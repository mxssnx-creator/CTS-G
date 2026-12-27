"""Compare slot reservation and Axis backfilling on the same historical orders."""

import argparse
from pathlib import Path
import csv
import json
from concurrent.futures import ProcessPoolExecutor
from cts_forward import evaluate
from tp_frequency import floor, read_month, ROOT


def check(job):
    folder, d = job
    _, bars, hashes = read_month(folder, d["month"], d["names"])
    if hashes != d["hashes"]:
        raise ValueError(f"Archive differs in {d['month']}")
    sample = {name: v[16 * 1440 : 28 * 1440] for name, v in bars.items()}
    result = []
    for policy, configs, old in d["portfolios"]:
        chosen = [r for s, n, p, b, choices in d["steps"] for r in choices if policy != "Micro only" or s <= 3]
        chosen.sort(key=lambda r: ([-r[0][2]] if policy == "Lowest TP" else []) + r[6], reverse=True)
        expected_configs = [
            [n, side, step, ratio, f"{path}-{hold}"] for (n, side, step, ratio, hold, path), *_ in chosen
        ]
        if configs != expected_configs:
            raise ValueError("Selection differs from the original report")
        trades = [
            [a, b, d["names"][sym], i, v, reason]
            for i, r in enumerate(chosen)
            for a, b, sym, v, reason, *_ in r[4]
        ]
        new = evaluate(configs, trades, 12, sample, floor, backfill=True)
        for before, after in zip(old, new, strict=True):
            if after[1] not in ("Axis", "Axis + Auto Block"):
                if before != after:
                    raise ValueError("Backfill unexpectedly changed a non-Axis comparison")
                continue
            for label, variant in [("Reserved slots", before), ("Fill unused slots", after)]:
                gate, model, (n, pf, net, wins), marks, rows = variant
                hours = marks["hourly"]
                result.append(
                    [
                        d["month"],
                        policy,
                        gate,
                        model,
                        label,
                        n,
                        pf,
                        net,
                        marks["draw"],
                        sum(h > 0 for h in hours),
                        sum(h < 0 for h in hours),
                        hours.count(0),
                        sum(max(0, r[4]) for r in rows),
                        sum(max(0, -r[4]) for r in rows),
                    ]
                )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    args = parser.parse_args()
    report = (ROOT / "reports/tp-frequency.html").read_text()
    prefix = "const {reports,rules,signals,checks,december}="
    data = json.loads(report.split(prefix, 1)[1].split(", $=id=>", 1)[0])
    jobs = [(args.data, d) for d in data["reports"]]
    with ProcessPoolExecutor(4) as pool, (ROOT / "reports/tp-axis-backfill.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(
            "month,priority,type_gate,model,admission,orders,pf,net,marked_dd,positive,negative,flat,gains,losses".split(
                ","
            )
        )
        for rows in pool.map(check, jobs):
            writer.writerows(rows)
