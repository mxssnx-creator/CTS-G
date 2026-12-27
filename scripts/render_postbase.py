"""Combine five chronological studies into a standalone filterable report."""

import argparse
import csv
import heapq
from itertools import groupby
import json
from pathlib import Path

from datetime import datetime, timezone

from minute_lanes import read_month
from postbase_study import COST, ROOT, SYMBOLS, DEFAULTS, FLOOR, qualifies, select, tp_range_of
from postbase_guard import AdaptiveEnds, Portfolio
from postbase_progressions import compare


def prepare(study):
    train, test = study["train"], study["test"]
    if train["start"] + 15 * 1440 != test["start"] or (train["days"], test["days"]) != (15, 12):
        raise ValueError("Expected adjacent 15 and 12 day periods")
    if len(train["configs"]) != 432 or [c[:4] for c in train["configs"]] != [c[:4] for c in test["configs"]]:
        raise ValueError("Configuration mismatch")
    if select(train["configs"]) != study["chosen"]:
        raise ValueError("Selection differs from the training tape")
    for p in (train, test):
        amounts = [[] for _ in p["configs"]]
        for a, b, _, i, net, _ in p["trades"]:
            if not 0 <= a <= b < p["days"] * 1440:
                raise ValueError("Trade crosses sample boundary")
            amounts[i].append(net)
        for cfg, values in zip(p["configs"], amounts):
            n, _, total, wins = cfg[4][-1]
            if n != len(values) or abs(total - sum(values)) > 1e-6 or wins != sum(v > 0 for v in values):
                raise ValueError("Trade ledger disagrees with stage totals")
    study["eligible"] = [i for i, c in enumerate(train["configs"]) if qualifies(c)]
    study["validated"] = [i for i in study["eligible"] if qualifies(test["configs"][i], True)]
    if study["confirmed"] != [i for i in study["chosen"] if i in study["validated"]]:
        raise ValueError("Confirmation mismatch")
    return study


def guarded(period):
    rules = DEFAULTS["guard"]
    pool = Portfolio(rules)
    sets = [AdaptiveEnds(step, FLOOR[tp_range_of(step)], rules) for _, _, step, _, _ in period["configs"]]
    pending, allowed, votes_by_lane = [], [], [0] * len(sets[0].lanes)

    def settle(before):
        while pending and pending[0][0] < before:
            t, sym, i, entry, group, snap, accepted, net = heapq.heappop(pending)
            sets[i].settle(snap, net)
            pool.settle(t, sym, group, net, accepted)

    for minute, entries in groupby(period["trades"], key=lambda r: r[0]):
        settle(minute)
        candidates = []
        for row in entries:
            i = row[3]
            snap = sets[i].snapshot()
            for vote in snap[0]:
                votes_by_lane[vote] += 1
            candidates.append((-len(snap[0]), row[2], i, snap, row))
        # Ties never use the exit, duration or return.
        for _, sym, i, snap, row in sorted(candidates, key=lambda x: x[:3]):
            name, side, step, _, _ = period["configs"][i]
            group = name, side, tp_range_of(step)
            accepted = pool.consider(minute, sym, group, snap[0], sets[i].minimum)
            if accepted:
                allowed.append(row)
            heapq.heappush(pending, (row[1], sym, i, minute, group, snap, accepted, row[4]))
    settle(float("inf"))
    return dict(
        trades=allowed,
        counts=pool.counts,
        fits=sum(x.fits for x in sets),
        floors=[x.floors for x in sets],
        votes=list(zip(sets[0].lanes, votes_by_lane)),
    )


def risk(
    period,
    bars,
    selected=None,
    *,
    cost=COST,
    exit_fee=0.0,
    tp_exit_fee=None,
    stop_exit_fee=None,
    time_exit_fee=None,
):
    """Mark each open trade at the minute close, reserving round-trip costs from entry."""
    tp_exit_fee = exit_fee if tp_exit_fee is None else tp_exit_fee
    stop_exit_fee = exit_fee if stop_exit_fee is None else stop_exit_fee
    time_exit_fee = exit_fee if time_exit_fee is None else time_exit_fee
    open_exit_fee = max(tp_exit_fee, stop_exit_fee, time_exit_fee)
    change = [0.0] * (1440 * period["days"])
    exposure = [0] * len(change)
    for entry, end, symbol, key, net, _, *sizes in period["trades"]:
        size = sizes[0] if sizes else 1.0
        if selected is not None and key not in selected:
            continue
        prices = bars[symbol]
        price, side = prices[entry][0], period["configs"][key][1]
        previous = 0.0
        for t in range(entry, end):
            price_ratio = prices[t][3] / price
            mark = size * (side * (price_ratio - 1) - (cost + open_exit_fee * price_ratio))
            change[t] += mark - previous
            previous = mark
        change[end] += net - previous
        exposure[entry] += 1
        if end + 1 < len(change):
            exposure[end + 1] -= 1
    total = peak = draw = last = active = most = 0
    hourly = []
    for t, delta in enumerate(change):
        total += delta
        peak = max(peak, total)
        draw = max(draw, peak - total)
        active += exposure[t]
        most = max(most, active)
        if t % 60 == 59:
            hourly.append(round(total - last, 10))
            last = total
    expected = sum(r[4] for r in period["trades"] if selected is None or r[3] in selected)
    if abs(total - expected) > 1e-6:
        raise ValueError("Final marks differ from settled net")
    return dict(draw=round(draw, 7), peakOrders=most, hourly=hourly)


def add_marks(folder, studies):
    cached = None
    for study in studies:
        for period in (study["train"], study["test"]):
            month = datetime.fromtimestamp(period["start"] * 60, timezone.utc).strftime("%Y-%m")
            if month != cached:
                start, data, hashes = read_month(folder, month, [s + "USDT" for s in SYMBOLS])
                cached = month
            if any(period["files"][k] != v for k, v in hashes.items()):
                raise ValueError("Marking archive differs from simulation")
            offset = period["start"] - start
            bars = {s: rows[offset:] for s, rows in data.items()}
            period["guard"] = guarded(period)
            period["risk"] = [
                risk(period, bars, selection)
                for selection in (None, study["chosen"], study["confirmed"], study["eligible"], study["validated"])
            ]
            progress = period["progress"] = compare(period)
            progress["variants"] = []
            for k in range(len(progress["labels"])):
                weighted = [
                    [a, b, s, i, net * weights[k], reason, weights[k]]
                    for a, b, s, i, net, reason, weights, *_ in progress["ledger"]
                    if weights[k]
                ]
                progress["variants"].append(weighted)
                period["risk"].append(risk({**period, "trades": weighted}, bars))


def write_report(studies, out):
    """Newest first. Match the report's portfolio selector and marked equity."""
    template = Path(__file__).with_name("postbase_report.html").read_text()
    raw = json.dumps(studies, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    default = studies[0]["test"]["progress"]["labels"].index(DEFAULTS["defaultComparison"])
    out.write_text(template.replace("__COMPARISON__", str(default)).replace("__STUDY__", raw))
    with out.with_suffix(".csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(
            [
                "start_utc",
                "days",
                "portfolio",
                "orders",
                "active_sets",
                "validated_sets",
                "symbol_minutes",
                "wins",
                "pf",
                "net_units",
                "marked_dd",
                "peak_orders",
                "marked_up_h",
                "marked_down_h",
                "marked_flat_h",
                "marked_up_pct",
            ]
        )
        for d in studies:
            for period in (d["train"], d["test"]):
                start = datetime.fromtimestamp(period["start"] * 60, timezone.utc).date()
                portfolios = [("All", period["trades"])]
                for name in ("chosen", "confirmed", "eligible", "validated"):
                    portfolios.append((name, [r for r in period["trades"] if r[3] in d[name]]))
                progress = period["progress"]
                portfolios.extend(zip(progress["labels"], progress["variants"]))
                for (name, rows), risk_data in zip(portfolios, period["risk"], strict=True):
                    nets = [r[4] for r in rows]
                    loss = -sum(x for x in nets if x < 0)
                    hours = risk_data["hourly"]
                    writer.writerow(
                        [
                            start,
                            period["days"],
                            name,
                            len(rows),
                            len({r[3] for r in rows}),
                            len({r[3] for r in rows}.intersection(d["validated"])),
                            len({(r[0], r[2]) for r in rows}),
                            sum(x > 0 for x in nets),
                            round(sum(x for x in nets if x > 0) / loss, 6) if loss else "",
                            round(sum(nets), 8),
                            risk_data["draw"],
                            risk_data["peakOrders"],
                            sum(x > 0 for x in hours),
                            sum(x < 0 for x in hours),
                            hours.count(0),
                            round(100 * sum(x > 0 for x in hours) / len(hours), 3),
                        ]
                    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "studies", nargs=5, type=Path, help="May, June, July, August and September JSON outputs, in order"
    )
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "reports/postbase-15-symbols.html")
    args = parser.parse_args()
    studies = [prepare(json.loads(path.read_text())) for path in args.studies]
    if [v["train"]["start"] for v in studies] != sorted({v["train"]["start"] for v in studies}):
        raise ValueError("Expected chronological inputs")
    add_marks(args.data, studies)
    write_report(studies[::-1], args.out)


if __name__ == "__main__":
    main()
