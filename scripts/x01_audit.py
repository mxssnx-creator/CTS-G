"""Audit a screened x01 replay --report file without exchange or account access."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from x01_replay import component_stats, signed_lanes


def audit(orders, require_paths=True, max_open_limit=2):
    """Validate actual economic entries and distinguish them from overlapping path support."""
    if type(max_open_limit) is not int or not 1 <= max_open_limit <= 6:
        raise ValueError("invalid paper allocation limit")
    live = []
    seen = set()
    path_votes = Counter()
    adjustments = Counter()
    cohorts = defaultdict(list)
    hourly = defaultdict(list)
    daily = defaultdict(list)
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
        if len(live) >= max_open_limit or any(x[1:] == (row["symbol"], direction) for x in live):
            raise ValueError("simultaneous order limit exceeded")
        if not 0 < row["weight"] <= min(2, 4/max_open_limit) or (row["exit"] is None) != (row["net"] is None):
            raise ValueError("invalid weight or outcome")
        if row["exit"] is not None and row["exit"] <= t:
            raise ValueError("close before entry")
        if row["net"] is not None and not math.isfinite(row["net"]):
            raise ValueError("nonfinite outcome")
        if row["exit"] is not None:
            hour = (row["exit"] - 1) // 3600000
            event = (row["exit"], row["net"] * row["weight"])
            hourly[hour].append(event)
            daily[hour // 24].append(event)
        live.append((row["exit"], row["symbol"], direction))
        max_open = max(max_open, len(live))
        kinds = set()
        ids = set()
        for lane, mask in row.get("paths", []):
            if lane in ids or not (
                0 <= lane < len(signed_lanes.RULES) and 1 <= mask <= 7
            ):
                raise ValueError("invalid lane/window id")
            ids.add(lane)
            kind = signed_lanes.RULES[lane][3]
            path_votes[kind] += mask.bit_count()
            kinds.add(kind)
        if require_paths and not kinds:
            raise ValueError("order lacks qualified path evidence")
        labels = [
            "all",
            "side/long" if direction == "L" else "side/short",
            "set/" + row["set"],
            "tp/" + str(row["step"]),
            "group/" + row["group"],
            "signal/" + row["set"].split("#")[0].removeprefix("lane|x:"),
        ]
        if "hour" in row:
            if row["hour"] not in ("weak", "neutral", "strong"):
                raise ValueError("unknown prior-hour state")
            labels.append("hour/" + row["hour"])
        components = row.get("components", {})
        for name in ("axis", "block", "relate"):
            factor = components.get(name, 1.0)
            if (
                not math.isfinite(factor)
                or factor <= 0
                or (name != "block" and factor < 1)
            ):
                raise ValueError("invalid strategy multiplier")
            if factor < 1:
                adjustments["reduced"] += 1
                labels.append("reduced/" + name)
            if factor > 1:
                adjustments[name] += 1
                labels.append("boost/" + name)
        relations = set()
        for relation, count, phase in components.get("relations", ()):
            if (
                relation in relations
                or relation
                not in (
                    "config",
                    "symbol",
                    "indication",
                    "type",
                    "direction",
                    "overall",
                )
                or count not in range(1, 7)
                or phase not in ("recovery", "loss")
            ):
                raise ValueError("invalid Relate attribution")
            relations.add(relation)
            labels.append(f"relate/{relation}/{count}/{phase}")
        for label in labels + ["overlap/" + k for k in kinds]:
            cohorts[label].append(row)
    result = {}
    for label, rows in sorted(cohorts.items()):
        closed = [r for r in rows if r["exit"] is not None]
        stats = component_stats([(r["exit"], r["net"] * r["weight"]) for r in closed])
        stress = component_stats(
            [(r["exit"], (r["net"] - 0.0005) * r["weight"]) for r in closed]
        )
        result[label] = dict(
            entries=len(rows),
            wins=sum(r["net"] > 0 for r in closed),
            stressedPf=stress["pf"],
            **stats,
        )
    return dict(
        uniqueEntries=len(seen),
        maxOpen=max_open,
        windowVotes=dict(path_votes),
        adjustments=dict(adjustments),
        daysWithCloses=len(daily),
        positiveDays=sum(math.fsum(n for _, n in b) > 0 for b in daily.values()),
        negativeDays=sum(math.fsum(n for _, n in b) < 0 for b in daily.values()),
        byCloseDay={
            datetime.fromtimestamp(day * 86400, timezone.utc).date().isoformat(): component_stats(b)
            for day, b in sorted(daily.items())
        },
        negativeHours=sum(math.fsum(n for _, n in b) < 0 for b in hourly.values()),
        hoursWithCloses=len(hourly),
        positiveHours=sum(
            math.fsum(n for _, n in block) > 0 for block in hourly.values()
        ),
        byCloseHour={
            datetime.fromtimestamp(h * 3600, timezone.utc).strftime(
                "%Y-%m-%dT%HZ"
            ): component_stats(block)
            for h, block in sorted(hourly.items())
        },
        groups=result,
    )


def compare(baseline, proposed):
    """Report each failure independently. Never promote or rewrite a profile."""
    before = baseline["groups"].get("all", {})
    after = proposed["groups"].get("all", {})
    failures = []
    if not before.get("n") or not after.get("n"):
        failures.append("missing settled sample")
    else:
        if after["entries"] < before["entries"]:
            failures.append("fewer entries")
        if after["n"] < before["n"]:
            failures.append("fewer closes")
        if after["net"] <= 0 or after["net"] < before["net"]:
            failures.append("nonpositive or lower net")
        if after["drawdown"] > before["drawdown"]:
            failures.append("higher drawdown")
        if (
            after["pf"] is None
            or before["pf"] is None
            or after["pf"] <= max(1.0, before["pf"])
        ):
            failures.append("no measured PF improvement")
        if after["stressedPf"] is None or after["stressedPf"] <= 1:
            failures.append("fails extra 5 bp")
    return dict(passed=not failures, failures=failures, before=before, after=after)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--unstaged", action="store_true")
    parser.add_argument("--max-open", type=int, default=2)
    args = parser.parse_args()
    results = {
        mode: audit(rows, not args.unstaged, 2 if mode == "baseline" else args.max_open)
        for mode, rows in json.loads(args.report.read_text()).items()
    }
    if "baseline" in results and "configured" in results:
        results["comparison"] = compare(results["baseline"], results["configured"])
    print(json.dumps(results, indent=2))
