#!/usr/bin/env python3
"""The sections of one page over the candle books of a short window: books, days, stages, TP steps, the additional strategies, coins and x01's agreement. Draw it with books_report.py.

usage: two_week_report.py --data DIR --main h60.pkl,h30.pkl,h5.pkl,h1.pkl,h10.pkl --agree a60.pkl,a30.pkl --out data.json
(the pickles are candle_books_sim.py's; DIR is fetch_candle_books.py's)"""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import pickle
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from candle_books_figures import Market, O, positions, shape, weigh, without  # noqa: E402

NAMES = {60: "1 hour", 30: "30 min", 5: "5 min (paper)", 1: "1 min", -10: "10 s"}
ORDER = (60, 30, 1, -10, 5)
PARTS = ("one volume", "-Overall", "Relate", "Axis", "Block sizes")
REASONS = {"sl": "stop or trail", "tp": "target", "time": "hold time", "open": "still open (marked at the last close)"}
LADDER = ("every order", "passed 1+ window", "passed 2+", "passed 3+", "passed 4")


def day(minute):
    return time.strftime("%d %b", time.gmtime(minute * 60))


def pf_of(rows):
    """PF over (net, volume)."""
    up, down = math.fsum(n * v for n, v in rows if n > 0), -math.fsum(n * v for n, v in rows if n < 0)
    return round(up / down, 2) if down > 0 else (None if not up else 99.0)


def ratio(gain, loss):
    return round(gain / loss, 2) if loss > 1e-12 else (None if not gain else 99.0)


def num(x):
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:,.1f}"


def txt(x):
    return "-" if x is None else "no loss" if x == 99.0 else f"{x:.2f}"


def orders_of(raw):
    """(O rows: every executed order with its volume, each Block size as an order of its own; the parts of every order: name -> [(net, volume)])."""
    out, parts, sets = [], collections.defaultdict(list), raw["sets"]
    for i, symbol, entry, close, price, _, net, _, reason, volume, raised, _, _, _, _, share, over, relate, axis, sizes in raw["rows"]:
        _, pack, group, span, side, stop, step = sets[i][:7]
        v = volume * share
        signal = pack.split("-", 1)[1] if "-" in pack else pack
        out.append(O(raw["tf"], i, symbol, side, entry, close, price, net, v * (1 + raised), reason, group, signal, span, stop, step, False, bool(close), None))
        parts["one volume"].append((net, v))
        for name, much in (("-Overall", over), ("Relate", relate), ("Axis", axis)):
            if abs(much) > 1e-12:
                parts[name].append((net, v * much))
        for _, at_price, at, add_net, much in sizes:
            out.append(O(raw["tf"], i, symbol, side, at, close, at_price, add_net, volume * much * share, reason, group, signal, span, stop, step, True, bool(close), None))
            parts["Block sizes"].append((add_net, volume * much * share))
    return out, parts


def plain(orders, raw):
    """The same orders at one volume each: nothing raised, no Block size."""
    share = {}
    for r in raw["rows"]:
        share[r[0], r[1], r[2]] = r[9] * r[15]
    return [o._replace(volume=share[o.set, o.symbol, o.entry]) for o in orders if not o.add]


def figures(market, orders, end):
    if not orders:
        return None
    p, net, n, volume, _ = weigh([(o.net, o.volume) for o in orders])
    done = [o for o in orders if o.exit]
    once = positions(orders)
    equity, held = market.curve(orders, end)
    s = shape(equity)
    return {"pf": p, "closed": weigh([(o.net, o.volume) for o in done])[0], "net": net, "orders": len([o for o in orders if not o.add]), "adds": len([o for o in orders if o.add]),
            "volume": volume, "positions": len(once), "equal": weigh([(x[0].net, 1) for x in once])[0], "wins": round(100 * sum(o.net > 0 for o in done) / max(1, len(done)), 1),
            "open": sum(1 for o in orders if not o.exit), "funding": round(math.fsum(market.paid(o, end) * o.volume for o in orders), 1), "dd": s["dd"], "daysUp": s["daysUp"], "days": s["days"],
            "hoursUp": s["hoursUp"], "hours": s["hours"], "peakOpen": round(float(held.max())), "equity": equity}


def words(path):
    def lane(n, bound, weak, *more):
        if not n:
            return "all go on"
        scope = more[2] if len(more) > 2 else "set"
        pause = f", pause {more[0]} next {more[1]}" if more and more[0] else ""
        return f"{scope} last {n} {'<' if weak else '>='} {bound:g}{pause}"
    names = ("Base", "Main", "Real", "Exec")
    return " | ".join(f"{names[min(k, 3)]}: " + " or ".join(lane(*x) for x in level[:2]) + (f" (+{len(level) - 2} more)" if len(level) > 2 else "") for k, level in enumerate(path))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--main", required=True)
    ap.add_argument("--agree", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    meta = json.load(open(os.path.join(a.data, "universe.json")))
    raws = {r["tf"]: r for r in (pickle.load(open(p, "rb")) for p in a.main.split(","))}
    tfs = [t for t in ORDER if t in raws]
    start, end = raws[60]["start"], raws[60]["end"]
    market = Market(a.data, raws[60]["symbols"], start, end)
    built = {t: orders_of(raws[t]) for t in tfs}
    everything = [o for t in tfs for o in built[t][0]]
    figs = {t: figures(market, built[t][0], end) for t in tfs}
    bare = {t: figures(market, plain(built[t][0], raws[t]), end) for t in tfs}
    total = figures(market, everything, end)
    total_bare = figures(market, [o for t in tfs for o in plain(built[t][0], raws[t])], end)
    days = (end - start) // 1440
    window = f"{day(start)} to {day(end - 1)} {time.strftime('%Y', time.gmtime((end - 1) * 60))}"
    grid = list(range(0, days * 24 + 1, 6))
    labels = [day(start + h * 60) if h % 24 == 0 else day(start + h * 60) + f" {h % 24:02d}:00" for h in grid]
    series = lambda f: [round(float(f["equity"][h]), 1) for h in grid] if f else [0.0] * len(grid)
    S = []
    sec = lambda h, kind, p="", **more: S.append({"h": h, "kind": kind, "p": p, **more})

    up = sum(1 for d in range(days) if total["equity"][(d + 1) * 24] > total["equity"][d * 24])
    sec("Result", "tiles", "x02's settings, every book, closed orders and those still open at the end marked at the last close. One unit = the size of one order; cost 0.12 % an order, funding apart.",
        tiles=[[txt(round(total["pf"], 2)), "profit factor by volume"], [txt(round(total["equal"], 2)), "profit factor, equal positions"], [num(total["net"]), "net, in order sizes"],
               [num(total["dd"]), "largest drawdown, order sizes"], [f"{total['positions']:,}", "positions opened"], [f"{up} of {days}", "days up"], [f"{total['orders']:,} + {total['adds']:,}", "orders + Block adds"],
               [num(abs(total["funding"])), "funding " + ("received" if total["funding"] < 0 else "paid") + ", order sizes"]])

    rows = []
    for t in tfs:
        r, paper = raws[t], [sum(x[k] for x in raws[t]["paper"].values()) for k in range(3)]
        f = figs[t]
        adds = []
        raise_ = r["names"]["raise"]
        if r["flags"]["sizes"]:
            adds.append("Block sizes")
        if raise_["overall"]:
            adds.append("-Overall (" + ", ".join(raise_["overall"]) + ")")
        if raise_["relate"] or (t == -10 and r["flags"]["relate"]):
            adds.append("Relate")
        if raise_["axis"]:
            adds.append("Axis")
        paper_only = sum(1 for s in r["sets"] if s[10])
        watch = [n for n, on, used in (("Relate", r["flags"]["relate"], "Relate" in adds), ("Axis", r["flags"]["axis"], "Axis" in adds), ("-Overall", r["flags"]["overall"], bool(raise_["overall"]))) if on and not used]
        rows.append([NAMES[t], f"{len(r['sets']):,}", f"{paper_only:,}", len(r["paths"]), len(r["symbols"]), f"{paper[0]:,}", txt(ratio(paper[1], paper[2])),
                     ", ".join(adds) if paper_only < len(r["sets"]) else "nothing (paper book)", ", ".join(watch) or "-"])
    sec("What ran", "table", "The books of the repository's x02 overlay, built by the live engine's own code (HourLive.configure). Every Set is followed on paper; only Sets that are not paper-only may open.",
        head=["book", "Sets", "paper only", "paths", "coins", "paper orders", "PF of all paper orders", "raises the volume", "follows only"], rows=rows)

    rows = []
    for name, f in [(NAMES[t], figs[t]) for t in tfs] + [("all books", total)]:
        if not f:
            rows.append([name, 0, 0, 0, "-", "-", "-", "-", "-", "-", "-", 0])
            continue
        rows.append([name, f"{f['orders']:,}", f"{f['adds']:,}", f"{f['positions']:,}", txt(round(f["pf"], 2)), txt(round(f["equal"], 2)), txt(f["closed"] and round(f["closed"], 2)), f"{f['wins']} %",
                     num(f["net"]), num(f["dd"]), f"{f['daysUp']} of {f['days']}", f"{f['open']:,}"])
    sec("Each book", "table", "PF by volume counts every volume as opened; equal positions gives every position (coin, direction, candle, stop, target) the same size. The wins are of closed orders.",
        head=["book", "orders", "Block adds", "positions", "PF by volume", "PF equal", "PF closed only", "wins", "net", "drawdown", "days up", "open at end"], rows=rows)

    panels = []
    for name, f, b in [("all books", total, total_bare)] + [(NAMES[t], figs[t], bare[t]) for t in tfs if figs[t]]:
        panels.append({"name": name, "note": f"net {num(f['net'])} with, {num(b['net'])} at one volume", "lines": [["one volume an order", series(b)], ["as opened", series(f)]]})
    sec("Day by day, with and without the volume strategies", "multi", "Cumulated net in order sizes, marked every hour with the open orders, read every six hours. The same orders in both lines.", x=labels, panels=panels)
    sec("Net of every day, all books", "bars", "Change of the marked equity over each day.", x=[day(start + d * 1440) for d in range(days)],
        values=[round(float(total["equity"][(d + 1) * 24] - total["equity"][d * 24]), 1) for d in range(days)])
    rows = []
    for d in range(days):
        cells = [day(start + d * 1440)]
        for t in tfs:
            if figs[t]:
                mine = [o for o in built[t][0] if not o.add and (o.entry - start) // 1440 == d]
                cells += [f"{len(mine):,}", num(float(figs[t]["equity"][(d + 1) * 24] - figs[t]["equity"][d * 24]))]
        cells.append(num(float(total["equity"][(d + 1) * 24] - total["equity"][d * 24])))
        rows.append(cells)
    sec("Days", "table", "Orders opened that day, and the marked net of the day.", head=["day"] + [x for t in tfs if figs[t] for x in (f"{NAMES[t]} orders", "net")] + ["all books net"], rows=rows)

    # ---- stages
    heat_rows, values, counts, rows = [], [], [], []
    for t in tfs:
        r = raws[t]
        groups = collections.defaultdict(lambda: [[0, 0.0, 0.0] for _ in range(5)])
        for (i, deep), x in r["paper"].items():
            for name in (NAMES[t], f"{NAMES[t]} · {r['sets'][i][2]}"):
                for k in range(min(4, deep) + 1):
                    for j in range(3):
                        groups[name][k][j] += x[j]
        done = collections.defaultdict(list)
        for o in built[t][0]:
            if not o.add and o.exit:                                 # closed ones, as the stages count
                for name in (NAMES[t], f"{NAMES[t]} · {o.group}"):
                    done[name].append((o.net, o.volume))
        names = sorted(groups, key=lambda n: (n != NAMES[t], n))
        if len(names) == 2:
            names = names[:1]
        for name in names:
            g = groups[name]
            heat_rows.append(name)
            row = [ratio(x[1], x[2]) if x[0] else None for x in g] + [pf_of(done[name]) if done[name] else None]
            values.append([None if v == 99.0 else v for v in row])          # a cell without a loss stays empty
            counts.append([int(x[0]) for x in g] + [len(done[name])])
            rows.append([name] + [f"{int(x[0]):,}" if x[0] else "-" for x in g] + [f"{len(done[name]):,}"])
    cols = list(LADDER) + ["executed, closed"]
    sec("Stages: profit factor", "heat", "Every closed paper order by the most windows it passed on one of its paths (Base, Main, Real, Exec), at one volume; executed = as opened. A path has one to four windows, so a column is not one stage. Hover a cell for the number of orders; a cell is empty with no order or no loss.",
        rows=heat_rows, cols=cols, values=values, mid=1, fmt="pf", counts=counts)
    sec("Stages: orders", "table", "", head=["book and group"] + cols, rows=rows)
    rows = []
    for t in tfs:
        r = raws[t]
        owners = lambda k: ", ".join(n for n, uses in r["uses"].items() if k in uses)
        lanes = [(k, x) for k, x in enumerate(r["stages"]) if x[0][0]]
        best = sorted(lanes, key=lambda kx: (-kx[1][-1][0], -kx[1][0][0]))[:8]
        for k, x in best:
            cell = lambda row: f"{row[0]:,} · {txt(ratio(row[1], row[2]))}" if row[0] else "-"
            rows.append([NAMES[t], owners(k), words(r["paths"][k])] + [cell(x[j]) if j < len(x) else "" for j in range(5)])
    sec("Stage paths with the most executed orders", "table", "Orders and PF at each stage of one path (all, then after each window; the last column of a path's row is its executed orders). Eight paths a book.",
        head=["book", "groups", "windows", "all", "after 1", "after 2", "after 3", "after 4"], rows=rows, wide=2)
    rows = [[NAMES[t], REASONS.get(why, why), f"{len(mine):,}", txt(pf_of(mine)), num(math.fsum(n * v for n, v in mine))]
            for t in tfs for why in REASONS for mine in ([(o.net, o.volume) for o in built[t][0] if o.reason == why],) if mine]
    sec("How the orders ended", "table", "", head=["book", "exit", "orders and adds", "PF", "net"], rows=rows)

    # ---- TP steps and stops
    for t in tfs:
        r, orders = raws[t], [o for o in built[t][0] if not o.add]
        key = lambda step, stop: (1, step) if step else (0, stop)
        name = lambda k: f"TP {k[1] / 10:g} % (step {k[1]:g})" if k[0] else f"trailing stop {k[1]:g} %"
        paper, done = collections.defaultdict(lambda: [0, 0.0, 0.0]), collections.defaultdict(list)
        for (i, _), x in r["paper"].items():
            mine = paper[key(r["sets"][i][6], r["sets"][i][5])]
            for j in range(3):
                mine[j] += x[j]
        for o in built[t][0]:
            done[key(o.step, o.stop)].append(o)
        rows = []
        for k in sorted(set(paper) | set(done)):
            x, mine = paper[k], done[k]
            side = lambda s: pf_of([(o.net, o.volume) for o in mine if o.side == s])
            stops = sorted({s[5] for s in r["sets"] if key(s[6], s[5]) == k and not s[10]})
            rows.append([name(k), f"{x[0]:,}", txt(ratio(x[1], x[2])), f"{sum(1 for o in mine if not o.add):,}", txt(pf_of([(o.net, o.volume) for o in mine])), num(math.fsum(o.net * o.volume for o in mine)),
                         txt(side(1)), txt(side(-1)), ", ".join(f"{s:g}" for s in stops[:10]) if k[0] else ""])
        sec(f"TP steps and stops: {NAMES[t]}", "table",
            "Paper: every closed order of every Set of the step, one volume. Executed: as opened, with its Block adds and the orders still open." + (" Only steps 50, 75 and 100 may open on this book." if t == 30 else ""),
            head=["exit", "paper orders", "paper PF", "executed orders", "executed PF", "net", "long PF", "short PF", "stops % that may open"], rows=rows)
        steps = sorted({o.step for o in orders if o.step})
        stops = sorted({o.stop for o in orders if o.step})
        if len(steps) > 1 and any(len({o.stop for o in orders if o.step == x}) > 1 for x in steps):      # one stop a step would be a diagonal
            cell = collections.defaultdict(list)
            for o in built[t][0]:
                if o.step:
                    cell[o.step, o.stop].append((o.net, o.volume))
            sec(f"TP step x stop: {NAMES[t]}", "heat", "Executed PF of each target and stop; hover for the orders.", rows=[f"TP {s / 10:g} %" for s in steps], cols=[f"{x:g} %" for x in stops],
                values=[[pf_of(cell[s, x]) if cell[s, x] else None for x in stops] for s in steps], counts=[[len(cell[s, x]) for x in stops] for s in steps], mid=1, fmt="pf")

    # ---- additional strategies
    rows = []
    for t in tfs:
        for name in PARTS:
            mine = built[t][1].get(name)
            if mine:
                rows.append([NAMES[t], name, f"{len(mine):,}", num(math.fsum(v for _, v in mine)), num(math.fsum(n * v for n, v in mine)), txt(pf_of(mine))])
    sec("What each volume strategy added", "table", "Every executed order split into its one volume and what each strategy put on top (Block sizes: every add is an order of its own from its own price). Open orders are marked at the last close.",
        head=["book", "part", "orders it is on", "volume", "net", "PF"], rows=rows)
    panels = []
    for t in tfs:
        orders, raw = built[t][0], raws[t]
        if not any(o.add for o in orders) and not built[t][1].get("-Overall") and not built[t][1].get("Relate"):
            continue
        one = plain(orders, raw)
        with_over = plain(orders, raw)
        over = {(r[0], r[1], r[2]): r[9] * r[15] * (1 + r[16] + r[17] + r[18]) for r in raw["rows"]}
        with_over = [o._replace(volume=over[o.set, o.symbol, o.entry]) for o in orders if not o.add]
        adds = [o for o in orders if o.add]
        lines = [["one volume an order", series(figures(market, one, end))], ["with raises", series(figures(market, with_over, end))]]
        if adds:
            lines.append(["with raises and Block adds", series(figures(market, with_over + adds, end))])
        panels.append({"name": NAMES[t], "note": "cumulated net, order sizes", "lines": lines})
    if panels:
        sec("Strategy by strategy", "multi", "The same orders: first at one volume, then with -Overall, Relate and Axis raises, then with the Block adds.", x=labels, panels=panels)
    rows = []
    for t in tfs:
        r = raws[t]
        for k, x in enumerate(r["window"].get("sized", [])):
            n, gain, loss, made, mg, ml, volume = x[:7]
            if not n and not made:
                continue
            rows.append([NAMES[t], f"{r['flags']['sizes'][k]:g} stops in favour", f"{n:,.0f}", txt(ratio(gain, loss)), f"{made:,.0f}", num(volume), txt(ratio(mg, ml))])
    sec("Block sizes, size by size", "table", "Every size is followed on every order that reaches it and judged by its own results; it adds volume only while they pass. Counted over the orders closed inside the window, also those opened before it.",
        head=["book", "size", "orders followed", "PF of the adds followed", "order volumes that got it", "volume added", "PF of the adds made"], rows=rows)
    rows = []
    for t in tfs:
        r = raws[t]
        axed, n = r["window"].get("axed", []), len(r["names"]["lengths"])
        for k, x in enumerate(axed):
            if x[0]:
                rows.append([NAMES[t], r["names"]["axis"][k // n], f"after {r['names']['lengths'][k % n]} loss(es)", f"{x[0]:,.0f}", txt(ratio(x[1], x[2])), "yes" if r["names"]["axis"][k // n] in r["names"]["raise"]["axis"] else "no, watched"])
    sec("Axis (stage Real): every lane", "table", "Beside each Set a lane opens after 1 to 4 processed losses in a row; the orders it let through and their PF, closed inside the window. It adds no volume with today's settings.",
        head=["book", "relation", "lane", "orders let through", "PF", "adds volume"], rows=rows)
    rows = []
    for t in tfs:
        r = raws[t]
        for (name, active), x in zip(r["names"]["back"], r["window"].get("backed", [])):
            if x[0]:
                rows.append([NAMES[t], name, active, f"{x[0]:,.0f}", txt(ratio(x[1], x[2])), "yes" if r["names"]["raise"]["relate"] else "no, watched"])
    sec("Relate: every relation", "table", "A loss is asked back from the next orders of its relation; these are the orders it asked more for and what that extra part made, closed inside the window.",
        head=["book", "relation", "after (active orders)", "orders asked", "PF of the extra", "adds volume"], rows=rows)

    # ---- 10 s
    if -10 in raws:
        r = raws[-10]
        live = r["live"] or {}
        rows = [[time.strftime("%b %Y", time.strptime(m, "%Y-%m")), f"{x[0]:,}", txt(ratio(x[1], x[2]))] for m, x in sorted(r["history"].items())]
        sec("10-second book", "table", f"In the window the flash signal fired on one day, 20 December: {sum(x[0] for x in r['paper'].values()):,} paper orders, none executed: its stage windows let none through, and it has executed nothing since 4 December. "
            f"Below, what the same book executed in the months it read; June and July only warm its windows. A second book without the engine's code agrees on all 17,812 orders it opened. Positions asked in the window: {live.get('asked', 0):,}.",
            head=["month", "executed orders", "PF as opened"], rows=rows)

    # ---- coins
    coins = collections.defaultdict(list)
    for o in everything:
        coins[o.symbol].append((o.net, o.volume))
    ranked = sorted(coins, key=lambda s: -math.fsum(n * v for n, v in coins[s]))
    rows = [[s, f"{len(coins[s]):,}", txt(pf_of(coins[s])), num(math.fsum(n * v for n, v in coins[s]))] for s in ranked[:10] + ranked[-10:]]
    sec("Coins", "table", f"The ten best and ten worst of the {len(coins)} coins that traded; {sum(1 for s in coins if sum(n * v for n, v in coins[s]) > 0)} of them are up.", head=["coin", "orders and adds", "PF", "net"], rows=rows)
    rows = [[label, txt(p and round(p, 2)), num(n), f"{k:,}"] for label, p, n, k, *_ in without([o._replace(exit=o.exit or end) for o in everything])[0]]
    sec("Without the best coins and days", "table", "The same orders less those.", head=["left out", "PF", "net", "orders and adds"], rows=rows)

    # ---- x01
    if a.agree:
        agreed = []
        for path in a.agree.split(","):
            raw, seen = pickle.load(open(path, "rb")), set()
            for i, symbol, entry, close, price, _, net, _, reason, volume, _, _, _, _, ok, *_ in raw["rows"]:
                s = raw["sets"][i]
                key = (symbol, s[4], entry, s[5], s[6])
                if ok and key not in seen:
                    seen.add(key)
                    agreed.append(O(raw["tf"], i, symbol, s[4], entry, close, price, net, 1.0, reason, s[2], s[1], s[3], s[5], s[6], False, bool(close), None))
        rows = []
        for name, mine in [(NAMES[t], [o for o in agreed if o.tf == t]) for t in (60, 30)] + [("both", agreed)]:
            f = figures(market, mine, end)
            if f:
                rows.append([name, f"{f['positions']:,}", txt(round(f["pf"], 2)), f"{f['wins']} %", num(f["net"]), num(f["dd"]), f"{f['daysUp']} of {f['days']}", f"{f['open']:,}",
                             txt(pf_of([(o.net, 1) for o in mine if o.side > 0])), txt(pf_of([(o.net, 1) for o in mine if o.side < 0]))])
        sec("x01's agreement settings, on the same 100 coins", "table", "The hour and 30-minute books of the x01 overlay: a position opens only where its Sets agree, at one volume. x01 itself is stopped and was not touched.",
            head=["book", "positions", "PF", "wins", "net", "drawdown", "days up", "open at end", "long PF", "short PF"], rows=rows)
        both = figures(market, agreed, end)
        if both:
            sec("", "multi", "", x=labels, panels=[{"name": "x01 agreement", "note": "cumulated net, order sizes", "lines": [["net", series(both)]]}])

    mk = np.array([market.close[s] / market.close[s][0] - 1 for s in market.close])
    sec("Read this with it", "table", "", head=["limit", "what it means"], wide=1, rows=[
        ["No day was unseen", "Today's settings were chosen on data that includes these two weeks. This shows what they do on it, not what to expect next."],
        ["The market", f"{int((mk[:, -1] < 0).sum())} of {len(mk)} coins fell over the window; the median coin moved {float(np.median(mk[:, -1]) * 100):+.1f} %."],
        ["Fills", "Entries at the candle's close, stops at their level or the gap, cost 0.12 % an order. Live stops have filled worse than their level."],
        ["Live limits", "No request-rate or margin limit on the candle books: the peak open volume is what the venue and the account would have to carry."],
        ["Open orders", f"{total['open']:,} orders were still open at the end and are marked at the last close; PF by volume of closed ones alone is {txt(total['closed'] and round(total['closed'], 2))}."],
        ["Coins", f"100 coins by turnover before 13 November, so fixed before this window; the 10-second book has the 97 Gate lists."],
        ["Peak open volume", f"{total['peakOpen']:,} order sizes at once."]])

    title = f"Trade sim, two weeks, 100 coins"
    data = {"title": title, "about": "CTS-G candle books, two weeks, 100 coins", "sub": f"{window}. x02's books with its enabled settings, on paper; no connection was started and no setting changed.", "sections": S}
    with open(a.out, "w") as fh:
        json.dump(data, fh, separators=(",", ":"), default=float)
    for t in tfs:
        f = figs[t]
        print(NAMES[t], f and {k: f[k] for k in ("orders", "adds", "positions", "pf", "equal", "closed", "net", "dd", "daysUp")})
    print("all", {k: total[k] for k in ("orders", "adds", "positions", "pf", "equal", "closed", "net", "dd", "daysUp", "open", "peakOpen", "funding")})


if __name__ == "__main__":
    main()
