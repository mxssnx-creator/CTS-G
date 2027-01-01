"""Fit conservative paper weights from disjoint, completed archive reports."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
from x01_audit import audit
from x01_fill_replay import label_for
from screen_book import selected


def fit(rows, reports, before, minimum=10, factor=0.5, slots=4):
    if type(minimum) is not int or minimum < 2 or not 0 < factor <= 1:
        raise ValueError("invalid historical shrinkage")
    seen = set()
    periods = []
    for orders in reports:
        audit(orders, max_open_limit=slots)
        group = defaultdict(list)
        for r in orders:
            if r["exit"] is None or r["exit"] > before:
                continue
            key = (r["set"], r["symbol"], r["t"])
            if key in seen:
                raise ValueError("overlapping history")
            seen.add(key)
            group[r["set"]].append((r["net"] - 0.0005) * r["weight"])
        periods.append(group)
    result = []
    evidence = {}
    for r in rows:
        (book,) = selected(0.001, {}, [r])
        sid = label_for(book)
        windows = [g[sid] for g in periods]
        sample = sum(map(len, windows))
        # No increase, no rejection of an unobserved indication. Require
        # two distinct periods with enough total closed evidence.
        weak = (
            sum(bool(x) for x in windows) >= 2
            and sample >= minimum
            and sum(map(sum, windows)) < 0
        )
        row = dict(r, weight=r["weight"] * factor) if weak else dict(r)
        evidence[sid] = dict(
            samples=sample, netByPeriod=[sum(x) for x in windows], shrunk=weak
        )
        result.append(row)
    return result, evidence


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("reports", type=Path, nargs="+")
    p.add_argument("--before", type=int, required=True)
    p.add_argument("--minimum", type=int, default=10)
    p.add_argument("--factor", type=float, default=0.5)
    p.add_argument("--slots", type=int, default=4)
    a = p.parse_args()
    rows = json.loads(a.profile.read_text())
    reports = [json.loads(path.read_text())["configured"] for path in a.reports]
    new, evidence = fit(rows, reports, a.before, a.minimum, a.factor, a.slots)
    a.output.write_text(json.dumps(new, indent=2) + "\n")
    a.output.with_suffix(".evidence.json").write_text(
        json.dumps(evidence, indent=2) + "\n"
    )
    print("scaled", sum(r["shrunk"] for r in evidence.values()), "of", len(rows))


if __name__ == "__main__":
    main()
