#!/usr/bin/env python3
"""Replays the volume-shock Sets (server/pulse/hour_book.py) over hourly histories: stage by stage orders and delivered PF, and for the executed orders the periods, the
share of positive hours and days, and the drawdown of the whole stack (one unit per order, marked every hour).

  python3 scripts/hour_sim.py --data DIR [--config '{"target": false}'] [--periods 6] [--out result.json]
  python3 scripts/hour_sim.py --data DIR --check docs/verification/volume-shock-reference.json      # the stable reference must come out again, to the order

DIR holds one <SYMBOL>.json per symbol: venue rows [open time ms, open, high, low, close, volume], interval 1h. The reference names its files by hash."""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "pulse"))
import hour_book as hb  # noqa: E402


def pf(nets):
    gain, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
    return round(gain / loss, 4) if loss > 0 else None


def run(paths, config, periods=6):
    digest = hashlib.sha256()
    history = {}
    for path in sorted(paths, key=os.path.basename):
        raw = open(path, "rb").read()
        name = os.path.basename(path)[:-5]
        if name in history:
            raise SystemExit(f"{name} is given twice")
        digest.update(name.encode() + hashlib.sha256(raw).digest())
        history[name] = hb.hourly(json.loads(raw))
    book = hb.HourBook({**config, "enabled": True})
    _, closed = hb.replay(book, history)
    first, last = min(r[0][0] for r in history.values()), max(r[-1][0] for r in history.values())
    rows = [r for r in closed if r.volume]
    out = {"symbols": sorted(history), "data": digest.hexdigest(), "firstHour": first, "lastHour": last, "config": config, "sets": len(book.sets), "stages": book.report()["stages"]}
    start, width = first + hb.WARMUP, (last + 1 - first - hb.WARMUP) / periods
    cut = [[r.net * r.volume for r in rows if start + k * width <= r.entry_hour < start + (k + 1) * width] for k in range(periods)]
    out["periods"] = [{"pf": pf(c), "orders": len(c)} for c in cut]
    entries = {}
    for r in rows:
        entries.setdefault((r.symbol, r.entry_hour, book.sets[r.set_i].side), []).append(r.net)
    out["perEntry"] = {"pf": pf([sum(v) / len(v) for v in entries.values()]), "entries": len(entries)}
    parts = [(r.symbol, book.sets[r.set_i].side, r.entry_hour, r.exit_hour, r.net, r.volume) for r in rows]
    out["exec"] = stack(parts, history, first, last)
    if any(r.volume > 1 for r in rows):
        out["exec"]["volumes"] = sum(r.volume for r in rows)
    if book.block[1]:
        adds = [(r.symbol, book.sets[r.set_i].side, r.add_hour, r.exit_hour, r.add, book.block[1] * r.volume) for r in rows if r.add is not None]
        whole = [[r.net * r.volume for r in rows if a <= r.entry_hour < b] + [r.add * book.block[1] * r.volume for r in rows if r.add is not None and a <= r.entry_hour < b] for a, b in ((start + k * width, start + (k + 1) * width) for k in range(periods))]
        out["withBlock"] = {**stack(parts + adds, history, first, last), "orders": len(rows), "adds": len(adds), "addPf": pf([x[4] for x in adds]), "periods": [pf(c) for c in whole]}
    if book.sizes:                                                     # every Auto size that was made, with the volume its procedures gave it
        adds = [(r.symbol, book.sets[r.set_i].side, at, r.exit_hour, net, much * r.volume) for r in rows for _, at, net, much in r.sizes if much]
        whole = [[r.net * r.volume for r in rows if a <= r.entry_hour < b] + [net * much * r.volume for r in rows if a <= r.entry_hour < b for _, _, net, much in r.sizes if much]
                 for a, b in ((start + k * width, start + (k + 1) * width) for k in range(periods))]
        out["withBlock"] = {**stack(parts + adds, history, first, last), "orders": len(rows), "adds": len(adds), "addPf": pf([x[4] * x[5] for x in adds]), "periods": [pf(c) for c in whole]}
    return out


def stack(parts, history, first, last):
    """The whole stack marked every hour: one unit per part (symbol, side, entry hour, exit hour, net, volume)."""
    change, active = [0.0] * (last - first + 1), [0] * (last - first + 2)
    close = {s: {int(r[0]): r[4] for r in h} for s, h in history.items()}
    for symbol, side, opened, ended, net, volume in parts:
        prices, before = close[symbol], 0.0
        for hour in range(opened + 1, ended + 1):
            now = volume * (net if hour == ended else side * (prices[hour] / prices[opened] - 1))
            change[hour - first] += now - before
            before = now
        active[opened - first] += volume
        active[ended - first] -= volume
    total = peak = draw = held = most = 0.0
    for x, a in zip(change, active):
        total += x
        peak = max(peak, total)
        draw = max(draw, peak - total)
        held += a
        most = max(most, held)
    moved = [x for x in change if x]
    days = [sum(change[i:i + 24]) for i in range(0, len(change) // 24 * 24, 24)]
    days = [x for x in days if x]
    return {"pf": pf([p[4] * p[5] for p in parts]), "orders": len(parts), "wins": round(sum(p[4] > 0 for p in parts) / max(1, len(parts)), 4), "netUnits": round(total, 2),
                   "drawdownUnits": round(draw, 2), "mostOpen": int(most), "positiveHours": round(sum(x > 0 for x in moved) / max(1, len(moved)), 4),
                   "positiveDays": round(sum(x > 0 for x in days) / max(1, len(days)), 4)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", action="append", required=True)
    ap.add_argument("--config", default="{}")
    ap.add_argument("--periods", type=int, default=6)
    ap.add_argument("--out")
    ap.add_argument("--check")
    a = ap.parse_args()
    by_name = {}
    for d in a.data:
        for path in glob.glob(os.path.join(d, "*.json")):
            by_name.setdefault(os.path.basename(path), path)
    want = json.load(open(a.check)) if a.check else None
    got = run(list(by_name.values()), want["config"] if want else json.loads(a.config), len(want["periods"]) if want else a.periods)
    if want:
        got = json.loads(json.dumps(got))
        wrong = [k for k in want if k != "note" and want[k] != got.get(k)]
        print("the reference comes out again" if not wrong else f"DIFFERS in {wrong}")
        return 1 if wrong else 0
    text = json.dumps(got, indent=1)
    if a.out:
        open(a.out, "w").write(text + "\n")
    print(json.dumps({k: got[k] for k in ("exec", "withBlock", "perEntry", "periods", "stages") if k in got}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
