"""Audit a screened x01 replay --report file without exchange or account access."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from x01_replay import component_stats, signed_lanes


def audit(orders, require_paths=True):
    """Validate actual economic entries and distinguish them from overlapping path support."""
    live = []
    seen = set()
    path_votes = Counter()
    cohorts = defaultdict(list)
    previous = -1
    max_open = 0
    for row in orders:
        t = row["t"]
        key = (t, row["symbol"], row["set"])
        direction = row["set"].rsplit("|", 1)[-1]
        if key in seen or t < previous or direction not in ("L", "S"):
            raise ValueError("duplicate or out-of-order order")
        seen.add(key)
        previous = t
        live = [x for x in live if x[0] is None or x[0] > t]
        if len(live) >= 2 or any(x[1:] == (row["symbol"], direction) for x in live):
            raise ValueError("simultaneous order limit exceeded")
        if not 0 < row["weight"] <= 2 or (row["exit"] is None) != (row["net"] is None):
            raise ValueError("invalid weight or outcome")
        if row["exit"] is not None and row["exit"] <= t:
            raise ValueError("close before entry")
        live.append((row["exit"], row["symbol"], direction))
        max_open = max(max_open, len(live))
        kinds = set()
        ids = set()
        for lane, mask in row.get("paths", []):
            if lane in ids or not (0 <= lane < len(signed_lanes.RULES) and 1 <= mask <= 7):
                raise ValueError("invalid lane/window id")
            ids.add(lane)
            kind = signed_lanes.RULES[lane][3]
            path_votes[kind] += mask.bit_count()
            kinds.add(kind)
        if require_paths and not kinds:
            raise ValueError("order lacks qualified path evidence")
        labels = [
            "all",
            "set/" + row["set"],
            "tp/" + str(row["step"]),
            "group/" + row["group"],
            "signal/" + row["set"].split("#")[0].removeprefix("lane|x:"),
        ]
        for label in labels + ["overlap/" + k for k in kinds]:
            cohorts[label].append(row)
    result = {}
    for label, rows in sorted(cohorts.items()):
        closed = [r for r in rows if r["exit"] is not None]
        stats = component_stats([(r["exit"], r["net"] * r["weight"]) for r in closed])
        stress = component_stats([(r["exit"], (r["net"] - 0.0005) * r["weight"]) for r in closed])
        result[label] = dict(
            entries=len(rows),
            wins=sum(r["net"] > 0 for r in closed),
            stressedPf=stress["pf"],
            **stats,
        )
    return dict(
        uniqueEntries=len(seen), maxOpen=max_open, windowVotes=dict(path_votes), groups=result
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--unstaged", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            {
                mode: audit(rows, not args.unstaged)
                for mode, rows in json.loads(args.report.read_text()).items()
            },
            indent=2,
        )
    )
