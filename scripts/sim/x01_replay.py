"""The lanes of an x01 overlay over a few days of 1m candles: same code as live (lane_book.entries, coord_auto).

  python3 x01_replay.py <candle dir> <overlay.json> <first judged YYYYMMDD> <days> <report.html>

Candles before the first judged day build the stages' history. One position per coin and Set and at most maxStack
per coin and side, as live; entries at the next minute's open, stop before target within a candle, 0.10 % round trip.
Not modelled: order delay and slippage, margin limits, engine down time.
"""
import collections
import html
import json
import os
import sys
import time

import numpy as np

import catalog_sim as cs
import exit_opt as ex
import day_report as rp
import core_lane as cl
import lane_book
import screen_book
import coord_auto


def main(data, overlay, first, days, out):
    ov = json.load(open(overlay))
    lb = ov["laneBook"]
    bars = {os.path.basename(f)[:-4]: cs.load(f)[0] for f in ex.coin_files(data)}
    runner = cl.LaneRunner(None, lambda *_: None)
    runner.load(ov, 0.001)
    screen_book.REFERENCE = bars.get("BTC-USDT")
    screen_book.HISTORY_MS = 0
    start = cs.day_ms(first)
    days = int(days)
    end = start + days * 86_400_000
    rows, tape, cache, last = [], [], {}, None
    books = sorted(runner.books, key=lambda b: b["lane"])
    for i, book in enumerate(books):
        if book["lane"] != last:
            cache.clear()
            last = book["lane"]
        got = lane_book.entries(bars, 0.001, book, tape, cache, since=start)
        weight = book.get("weight", 1.0)
        rows += [dict(r, weight=weight) for r in got if r["t"] < end]
        print("book", i + 1, "of", len(books), "entries", len(got), flush=True)
    rows.sort(key=lambda r: r["t"])
    stack = int(lb.get("maxStack") or 0)
    open_, sim = [], []
    for r in rows:
        open_ = [o for o in open_ if o["exit"] is None or o["exit"] > r["t"]]
        if any(o["symbol"] == r["symbol"] and o["set"] == r["set"] for o in open_):
            continue
        if stack and sum(o["symbol"] == r["symbol"] and o["side"] == r["side"] for o in open_) >= stack:
            continue
        open_.append(r)
        r["open_now"] = len(open_)
        sim.append(r)
    # Axis / Block / Relate volume, as the lanes size it: learned from the staged closes, in time order
    coord = coord_auto.CoordAuto(runner.coord_floor, block_ratio=runner.block_step or 0.1, max_mult=2.5,
                                 axis_volume=runner.axis_volume, overall_ratio=runner.overall_step, relate_once=runner.relate_once)
    want = {(r["set"], r["symbol"], r["t"]): r for r in sim}

    def sized(row, tags, added):
        r = want.get((row[1], row[2], row[5]))
        if r is not None:
            r["mult"] = 1.0 + sum(added.values())

    coord.replay(tape, on_entry=sized)

    closed = [r for r in sim if r["net"] is not None]
    net = np.array([r["net"] for r in closed])
    unit = np.array([r["weight"] for r in closed])
    sized_ = unit * np.array([r.get("mult", 1.0) for r in closed])

    def stats(mask, m):
        v, w = net[mask], m[mask]
        won, lost = float((np.where(v > 0, v, 0) * w).sum()), float((np.where(v > 0, 0, -v) * w).sum())
        return {"n": int(mask.sum()), "pf": won / lost if lost else 0.0, "net": (won - lost) * 100,
                "per": (won - lost) / max(1e-9, float(w.sum())) * 1e4, "win": float((v > 0).mean() * 100) if len(v) else 0.0}

    t = np.array([r["t"] for r in closed])
    x = np.array([r["exit"] for r in closed])
    day = ((t - start) // 86_400_000).astype(int)
    every = np.ones(len(closed), bool)
    labels = [time.strftime("%d.%m.", time.gmtime((start + d * 86_400_000) / 1000)) for d in range(days)]
    head = ["", "Orders", "PF", "Netto %", "je Order bp", "Gewinner %", "PF mit Block/Relate/Axis", "Netto % damit"]

    def row(label, mask):
        a, b = stats(mask, unit), stats(mask, sized_)
        return [label, f"{a['n']:,}", f"{a['pf']:.2f}", f"{a['net']:+.0f}", f"{a['per']:+.1f}", f"{a['win']:.0f}",
                f"{b['pf']:.2f}", f"{b['net']:+.0f}"]

    step = np.array([r["step"] for r in closed])
    side = np.array([r["side"] for r in closed])
    src = np.array([r["set"].split(":")[1] for r in closed])
    hourly = np.bincount(((x - start) // 3_600_000).astype(int).clip(0), net * unit)
    traded = np.bincount(((x - start) // 3_600_000).astype(int).clip(0))
    hours_pos = float((hourly[traded > 0] > 0).mean() * 100) if (traded > 0).any() else 0.0
    peak = max((r["open_now"] for r in sim), default=0)
    H = [f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
         f"<title>x01 Replay</title><style>{rp.CSS}</style><h1>x01-Einstellungen, {labels[0]}–{labels[-1]}</h1>",
         f"<p class=muted>Binance 1-Minuten-Kerzen, {len(bars)} Coins, {len(books)} Sets, Stufen 10/5, Kosten 0.10 %. "
         "Netto % je Positionsgröße, ohne Hebel. Ohne Verzögerung, Slippage, Margin-Grenzen und Ruhezeiten.</p>",
         "<div class=note>Die Sets wurden mit Daten bis 31.12. ausgewählt. Nur der 01.01. war bei der Auswahl nicht sichtbar.</div>",
         "<h2>Netto je Tag (%)</h2>", rp.columns([float((net * unit)[day == d].sum() * 100) for d in range(days)], labels),
         "<h2>Je Tag</h2>", rp.table(head, [row(labels[d], day == d) for d in range(days)] + [row("Summe", every)]),
         "<h2>Je TP-Step</h2>", rp.table(head, [row(f"TP{int(s)}", step == s) for s in sorted(set(step.tolist()))]),
         "<h2>Long / Short</h2>", rp.table(head, [row("Long", side > 0), row("Short", side < 0)]),
         "<h2>Je Quelle</h2>", rp.table(head, [row(html.escape(s), src == s) for s in sorted(set(src.tolist()))])]
    open(out, "w").write("".join(H))
    for d in range(days):
        print(" | ".join(row(labels[d], day == d)))
    print(" | ".join(row("Summe", every)))
    print(" | ".join(row("Long", side > 0)))
    print(" | ".join(row("Short", side < 0)))
    for s in sorted(set(step.tolist())):
        print(" | ".join(row(f"TP{int(s)}", step == s)))
    print(f"still open {len(sim) - len(closed)} | positive hours {hours_pos:.0f}% | peak open {peak} | coins {len(bars)}")


if __name__ == "__main__":
    main(*sys.argv[1:])
