#!/usr/bin/env python3
"""The volume-shock positions of a running connection against the replay of the candles it kept: what should have opened since the start hour, what did, at which price, and how it closed.
Reads files only: candles, open book, trades, overlay. No request, no order.

    python3 -B scripts/hour_live_diff.py --conn bingx-x02 --since 2026-12-25T07 [--dir /opt/grok-x01-pulse] [--rows 40]

`--since` is the UTC hour of the first entry candle that counts (the first hour the engine saw complete). Slippage and gaps are in percent, a minus sign is worse for the position."""
import argparse, calendar, contextlib, io, json, os, sys, time
from multiprocessing import Pool

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "pulse"))
import hour_book as hb   # noqa: E402
import hour_live as hl   # noqa: E402


def pf(nets):
    gain, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
    return round(gain / loss, 3) if loss else None


def expected(history, config, since, cost=0.0012, tf=60):
    """(symbol, bundle id) -> [entry price, volume, gross or None while open, reason, hour it opens] of every position live should hold or have held."""
    live = hl.HourLive("", lambda b: [], tf=tf)
    live.book = book = hb.HourBook({**config, "enabled": True, "tf": tf}, cost)
    at = {s: {r[0]: r[1:] for r in rows} for s, rows in history.items() if rows}
    out, first, last = {}, min(min(v) for v in at.values()), max(max(v) for v in at.values())
    for hour in range(first, last + 1):
        candles = {s: v[hour] for s, v in at.items() if hour in v}
        opened, closed = book.step(hour, candles)
        if hour < since:
            continue
        for b in live.bundles(opened) + live.add_bundles():
            out[b.symbol, b.set_id] = [candles[b.symbol][3], len(b.sets), None, "", hour]
        for r in closed:
            s = book.sets[r.set_i]
            for add, net in ((False, r.net), (True, r.add)):
                row = out.get((r.symbol, hl.bundle_id(s.side, s.stop, r.entry_hour, add, tf, s.target, book.own_hours(s.stop, s.step, book.move_of(r.set_i)), book.move_of(r.set_i))))
                if row is not None and net is not None and r.volume:
                    row[2:4] = net + cost, r.reason
    return out, last


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--conn", default="bingx-x02")
    ap.add_argument("--dir", default="/opt/grok-x01-pulse")
    ap.add_argument("--since", required=True)
    ap.add_argument("--rows", type=int, default=40)
    ap.add_argument("--tf", type=int, default=0, help="one book only: 1, 5, 30 or 60 minutes")
    a = ap.parse_args()
    start = calendar.timegm(time.strptime(a.since, "%Y-%m-%dT%H"))
    overlay = json.load(open(f"{a.dir}/overlay-{a.conn}.json"))
    raw = overlay.get("hourSets") or {}
    try:
        cost = float(json.load(open(f"{a.dir}/stats-{a.conn}.json"))["hourSets"]["costPct"]) / 100       # what the engine's own Sets are judged with
    except (OSError, KeyError, ValueError):
        cost = 0.0012
    books = [(60, {k: v for k, v in raw.items() if k != "frames"})] + [(f["tf"], f) for f in raw.get("frames") or () if f.get("enabled") is not False]
    with Pool(2) as pool:                                              # each book replays on its own; printed in their order
        for text in pool.imap(one_book, [(a, tf, config, start, cost, overlay["symbols"]) for tf, config in books if a.tf in (0, tf)], chunksize=1):
            print(text, end="", flush=True)


def one_book(args):
    a, tf, config, start, cost, symbols = args
    since = start // (tf * 60)
    store = hl.HourLive(f"{a.dir}/hours-{a.conn}", lambda b: [], tf=tf)
    history = {s: rows for s in symbols for rows in (store._load(s),) if rows}
    with contextlib.redirect_stdout(io.StringIO()) as out:
        if history:
            compare(a, tf, *expected(history, config, since, cost, tf), since)
    return out.getvalue()


def compare(a, tf, want, last, since):
    held, done = {}, {}
    if os.path.exists(f"{a.dir}/open-{a.conn}.json"):
        held = {(p["symbol"], p["set_id"]): p for p in json.load(open(f"{a.dir}/open-{a.conn}.json")).values() if hl.is_hour(p.get("set_id")) and hl.parse(p["set_id"]).tf == tf}
    if os.path.exists(f"{a.dir}/trades-{a.conn}.jsonl"):
        done = {(p["symbol"], p["set_id"]): p for p in map(json.loads, open(f"{a.dir}/trades-{a.conn}.jsonl")) if hl.is_hour(p.get("set_id")) and hl.parse(p["set_id"]).tf == tf and hl.parse(p["set_id"]).hour >= since - 720}
    both, slip, pairs, lines = 0, [], [], []
    for key, (price, volume, gross, reason, hour) in sorted(want.items(), key=lambda x: (x[1][4], x[0])):
        p, side = done.get(key) or held.get(key), hl.parse(key[1])[0]
        if p is None:
            lines.append(f"not opened  {key[0]:16s}{key[1]:26s} x{volume}")
            continue
        both += 1
        entry = float(p.get("base_entry") or p["entry"])
        slip.append(-side * (entry / price - 1) * 100)
        live = float(p["pnl_pct"]) if key in done else None
        if live is not None and gross is not None:
            pairs.append((live - 0.0012, gross - 0.0012, volume))
        state = f"live {live * 100:+.2f} % {p.get('reason')}" if live is not None else "live open"
        lines.append(f"{'            ' if (live is None) == (gross is None) else 'STATE DIFF  '}{key[0]:16s}{key[1]:26s} x{volume}  entry {slip[-1]:+.3f} %  {state}  replay {'open' if gross is None else f'{gross * 100:+.2f} % {reason}'}")
    extra = [k for k in {**held, **done} if k not in want and hl.parse(k[1])[3] >= since]
    print("\n".join(lines[-a.rows:]))
    for k in extra:
        print("only live  ", *k)
    print(json.dumps({"candle": hb.label(tf), "newest": time.strftime("%Y-%m-%dT%H:%M", time.gmtime(last * tf * 60)), "due": len(want), "taken": both, "notOpened": len(want) - both, "onlyLive": len(extra), "openLive": len(held),
                      "entrySlipPct": round(sum(slip) / len(slip), 4) if slip else None, "worstEntryPct": round(min(slip), 3) if slip else None, "closedBoth": len(pairs),
                      "pfLive": pf([x * v for x, _, v in pairs]), "pfReplay": pf([y * v for _, y, v in pairs]),
                      "netGapPct": round(sum(x - y for x, y, _ in pairs) / len(pairs) * 100, 4) if pairs else None}, indent=1))


if __name__ == "__main__":
    main()
