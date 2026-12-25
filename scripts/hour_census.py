#!/usr/bin/env python3
"""Does everything process? Counts every symbol, every Set and every lane of a running connection's volume-shock books from the candles it keeps, and compares the totals with what the engine reports.
Reads files only: no request, no order. Exit code 1 when a symbol, a Set or a stage of a path makes no order, a candle file has a gap or is behind, or the engine counts something else.

    python3 -B scripts/hour_census.py --conn bingx-x02 [--dir /opt/grok-x01-pulse]"""
import argparse, collections, json, os, sys
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "pulse"))
import hour_book as hb   # noqa: E402
import hour_live as hl   # noqa: E402


def census(job):
    tf, config, symbols, folder, live = job
    store = hl.HourLive(folder, lambda b: [], tf=tf)
    history = {s: rows for s in symbols for rows in (store._load(s),) if rows}
    if not history:
        return [f"{hb.label(tf)}: no candles yet (engine: {live.get('phase')})"], [f"{hb.label(tf)} no candles for any of {len(symbols)} symbols"]
    until = min(live["hour"], max(r[-1][0] for r in history.values())) if live.get("hour") else None      # the engine may have stepped on since
    behind = [s for s in history if history[s][-1][0] < (until or max(r[-1][0] for r in history.values()))]
    book = hb.HourBook({**config, "enabled": True, "tf": tf}, float(live.get("costPct") or 0.12) / 100)
    closed = hb.replay(book, history, until)[1]
    base, real = collections.Counter(c.symbol for c in closed), collections.Counter()
    for c in closed:
        real[c.symbol] += c.volume
    sets = [t[book._uses[g][0]][0][0] for t, g in zip(book._totals, book.group)]                      # each on the first path of its group
    done = [sum(path[-1][0] for path in t) for t in book._totals]
    report = book.report()
    paths = [report["stages"], *report.get("paths", ())]
    out = [f"{hb.label(tf)}: {len(history)} of {len(symbols)} symbols with candles, {len(book.sets)} Sets, {len(paths)} paths, cost {book.cost * 100:.3g} %, through candle {book.hour}"]
    bad = []
    for name, missing in (("no candles", [s for s in symbols if s not in history]), ("candles behind", behind), ("no Base order", [s for s in history if not base[s]])):
        if missing:
            bad.append(f"{hb.label(tf)} {name}: {missing[:12]}")
    idle = [book.sets[i].id for i, n in enumerate(sets) if not n]
    if idle:
        bad.append(f"{hb.label(tf)} Sets without a Base order: {len(idle)} {idle[:6]}")
    out.append(f"  symbols: Base orders {min(base[s] for s in history)} - {max(base.values())} each; {sum(real[s] > 0 for s in history)} of {len(history)} with executed volume; "
               f"none executed yet: {[s for s in history if not real[s]][:12]}")
    out.append(f"  Sets: {sum(n > 0 for n in sets)} of {len(sets)} with Base orders, {sum(n > 0 for n in done)} reached execution on at least one path")
    for name, g in (report.get("groups") or {}).items():
        out.append(f"  group {name}: {g['sets']} Sets on {g['paths']} paths, " + ", ".join(f"{x} {g[x]['orders']} orders PF {g[x]['pf']}" for x in ("base", "main", "exec")))
    for k, stages in enumerate(paths):
        out.append(f"  path {k + 1}: " + "  ->  ".join(f"{x['stage']} {x['orders']} orders, {x['sets']} Sets, PF {x['pf']}" for x in stages))
        bad += [f"{hb.label(tf)} path {k + 1} {x['stage']}: no order" for x in stages if not x["orders"]]
    if live.get("hour") == book.hour:
        same = [[(x["stage"], x["orders"], x["pf"]) for x in s] for s in paths] == [[(x["stage"], x["orders"], x["pf"]) for x in s] for s in [live["stages"], *live.get("paths", ())]]
        out.append(f"  the engine's own counts: {'identical' if same else 'DIFFERENT'}")
        if not same:
            bad.append(f"{hb.label(tf)}: the engine counts {[(x['stage'], x['orders']) for x in live['stages']]}")
    else:
        out.append(f"  engine: {live.get('phase')}, candle {live.get('hour')}; not compared")
    return out, bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--conn", default="bingx-x02")
    ap.add_argument("--dir", default="/opt/grok-x01-pulse")
    a = ap.parse_args()
    overlay, stats = (json.load(open(f"{a.dir}/{n}-{a.conn}.json")) for n in ("overlay", "stats"))
    raw, live = overlay["hourSets"], stats.get("hourSets") or {}
    by_tf = {60: live, **{f.get("tf"): f for f in live.get("frames") or ()}}
    jobs = [(tf, config, overlay["symbols"], f"{a.dir}/hours-{a.conn}", by_tf.get(tf) or {}) for tf, config in
            [(60, {k: v for k, v in raw.items() if k != "frames"})] + [(f["tf"], f) for f in raw.get("frames") or () if f.get("enabled") is not False]]
    with ProcessPoolExecutor(2) as pool:
        found = list(pool.map(census, jobs))
    print("\n".join(line for out, _ in found for line in out))
    bad = [x for _, b in found for x in b]
    print("\nNOT PROCESSING:\n  " + "\n  ".join(bad) if bad else "\neverything processes")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
