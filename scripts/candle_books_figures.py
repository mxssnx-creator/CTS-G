#!/usr/bin/env python3
"""Figures of a long replay of the candle books: reads the pickles of candle_books_sim.py and writes one JSON for candle_books_report.py.

One unit = the notional of one order. Every path (chain of windows) that passed opens one volume; a Block add is an order of its own; raised volumes (Relate, Block -Overall) count as opened.
Net is counted in units, after the round-trip cost. Equity is marked at every hourly close, open orders included. "Positions": all orders of one coin, direction, entry candle, stop and target once, as live opens them.

usage: candle_books_figures.py --data DIR --main h60.pkl,h30.pkl,... [--agree a60.pkl,a30.pkl] --fresh 2026-12-26 --out figures.json"""
from __future__ import annotations

import argparse
import calendar
import collections
import json
import math
import os
import pickle
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "pulse"))

NAMES = {60: "Hour", 30: "30 min", 5: "5 min", 1: "1 min"}
REASON = {"sl": "stop / trail", "tp": "target", "time": "hold time", "open": "open at end"}
O = collections.namedtuple("O", "tf set symbol side entry exit price net volume reason group signal range stop step add done mark")


def pf(up, down):
    return round(up / down, 4) if down > 0 else None


def weigh(rows):
    """PF, net, count over (net, volume)."""
    up = math.fsum(n * v for n, v in rows if n > 0)
    down = -math.fsum(n * v for n, v in rows if n < 0)
    return pf(up, down), round(up - down, 3), len(rows), round(sum(v for _, v in rows), 1), round(100 * sum(v for n, v in rows if n > 0) / max(1e-9, sum(v for _, v in rows)), 1)


def orders_of(raw):
    """Executed orders (volume > 0), each Block add as an order of its own."""
    out, sets, tf, size = [], raw["sets"], raw["tf"], raw["block"][1]
    for i, symbol, entry, close, price, _, net, _, reason, volume, raised, add, add_at, add_net, *_ in raw["rows"]:
        if not volume:
            continue
        sid, pack, group, span, side, stop, step, ratio, *_ = sets[i]
        v = volume * (1 + raised)
        base = (tf, i, symbol, side, entry, close, price, net, v, reason, group, pack.split("-", 1)[1], span, stop, step)
        out.append(O(*base, False, close > 0, None))
        if add_net is not None and size:
            out.append(O(*base[:4], add_at, close, add, add_net, v * size, *base[9:], True, close > 0, None))
    return out


class Market:
    def __init__(self, folder, symbols, start, end):
        self.start, self.n = start, (end - start) // 60
        self.close = {}
        for s in symbols:
            rows = np.load(os.path.join(folder, "60", s + ".npy"))
            rows = rows[(rows[:, 0] >= start) & (rows[:, 0] < end)]
            x = np.full(self.n, np.nan)
            x[((rows[:, 0] - start) // 60).astype(int)] = rows[:, 4]
            for k in range(1, self.n):
                if x[k] != x[k]:
                    x[k] = x[k - 1]
            self.close[s] = x
        path = os.path.join(folder, "funding.json")
        self.funding = {s: (np.array([t for t, _ in v]), np.r_[0.0, np.cumsum([r for _, r in v])]) for s, v in json.load(open(path)).items()} if os.path.exists(path) else {}

    def paid(self, o, end):
        """Funding a position pays (+) between its entry and exit, at its entry notional."""
        if o.symbol not in self.funding:
            return 0.0
        at, total = self.funding[o.symbol]
        return o.side * float(total[np.searchsorted(at, o.exit or end, "right")] - total[np.searchsorted(at, o.entry, "right")])

    def curve(self, orders, end, funding=False):
        """(equity marked at every hourly close, volume open there); index 0 is the start. Orders with the same life are marked once."""
        change, held = np.zeros(self.n + 2), np.zeros(self.n + 2)
        marks = np.zeros(self.n + 1)
        lives = collections.defaultdict(float)
        for o in orders:
            lives[o.symbol, o.side, o.entry, o.exit, o.price, o.net - (self.paid(o, end) if funding else 0.0)] += o.volume
        for (symbol, side, entry, close, price, net), v in lives.items():
            a = math.ceil((entry - self.start) / 60)                  # first hourly close at or after the entry
            b = math.ceil((close - self.start) / 60) if close else self.n
            change[b] += v * net
            if b > a or not close:
                from_ = max(a, 1)                                     # index 0 is the start itself: nothing has moved yet
                marks[from_:b] += v * side * (self.close[symbol][from_ - 1:b - 1] / price - 1)
                held[a] += v
                held[b if close else self.n + 1] -= v
        return np.cumsum(change)[:self.n + 1] + marks, np.cumsum(held)[:self.n + 1]


def shape(equity):
    moves = np.diff(equity)
    top = np.maximum.accumulate(equity)
    days = equity[24::24] - equity[:-24:24]
    act, actd = moves[np.abs(moves) > 1e-12], days[np.abs(days) > 1e-12]
    return {"net": round(float(equity[-1]), 2), "dd": round(float((top - equity).max()), 2), "hoursUp": int((act > 0).sum()), "hours": len(act), "daysUp": int((actd > 0).sum()), "days": len(actd),
            "bestDay": round(float(days.max()), 2), "worstDay": round(float(days.min()), 2)}


def groups(rows, key, least=1, keep=None):
    g = collections.defaultdict(list)
    for o in rows:
        g[key(o)].append((o.net, o.volume))
    out = [[str(k), *weigh(v)] for k, v in g.items() if len(v) >= least]
    out.sort(key=lambda r: -r[2])
    return out[:keep] if keep else out


def positions(orders):
    """Live's bundles: one coin, direction, entry candle, stop and target = one position; its volume is the sum."""
    g = {}
    for o in orders:
        if o.add:
            continue
        k = (o.tf, o.symbol, o.side, o.entry, o.stop, o.step)
        got = g.get(k)
        if got is None:
            g[k] = [o, o.volume, {o.signal}]
        else:
            got[1] += o.volume
            got[2].add(o.signal)
    return list(g.values())


def without(done):
    """The same orders less the coins, or entry days, that earned most; also the net per coin and the coins by net."""
    coins, day = collections.defaultdict(float), collections.defaultdict(float)
    for o in done:
        coins[o.symbol] += o.net * o.volume
        day[o.entry // 1440] += o.net * o.volume
    best, top = sorted(coins, key=lambda s: -coins[s]), sorted(day, key=lambda d: -day[d])
    rows = [[label, *weigh([(o.net, o.volume) for o in done if o.symbol not in drop])] for label, drop in
            (("best coin", set(best[:1])), ("best 3 coins", set(best[:3])), ("best 5 coins", set(best[:5])), ("best 10 coins", set(best[:10])))]
    return rows + [[label, *weigh([(o.net, o.volume) for o in done if o.entry // 1440 not in drop])] for label, drop in (("best entry day", set(top[:1])), ("best 3 entry days", set(top[:3])))], coins, best


def control(folder, raws, tags, seeds=10):
    """Random entries beside real ones, `seeds` each, same direction, stop, target and hold: "coin" = the same minute on another coin (is the choice of the coin worth anything), "time" = the same coin at any
    candle of the window (is the moment worth anything). Not "the same coin in the same week": a signal picks the week because the coin moved, and a random entry before the move would collect it.
    `tags`: positions as (tf, symbol, side, entry, stop, step, net, volume). The walk reads the same candles by the same rules (stop first, the trail after the candle)."""
    import random
    from candle_books_sim import load
    rng, out, held = random.Random(7), {}, {}
    start, end, cost = raws[0]["start"], raws[0]["end"], raws[0]["cost"] / 100
    names = raws[0]["symbols"]

    def walk(tf, symbol, side, minute, stop, step):
        if (tf, symbol) not in held:
            x, v, _ = load(folder, symbol, tf, start - 1440, end)
            held[tf, symbol] = x, v.tolist()
        x, v = held[tf, symbol]
        at, d = minute // tf - 1 - x, stop / 100
        goal = (step * 0.1 + cost * 100) / 100 if step else (1.0 if side > 0 else 0.5)
        hold = 240 if tf == 30 else {3.0: 240, 5.0: 480}.get(stop, 720)
        price, best, level = v[at][3], 0.0, -d
        for k in range(at + 1, min(len(v), at + hold + 1)):
            o, h, l, _, _ = v[k]
            worst, top = (l / price - 1, h / price - 1) if side > 0 else (1 - h / price, 1 - l / price)
            if worst <= level:
                return min(level, side * (o / price - 1)) - cost
            if top >= goal:
                return goal - cost
            if top > best:
                best = top
                if not step and best >= d:
                    level = max(level, best - d * (0.5 if best >= 3 * d else 1.0))
        return side * (v[min(len(v) - 1, at + hold)][3] / price - 1) - cost

    for tf, symbol, side, entry, stop, step, net, volume in tags:
        got = out.setdefault((tf, side), {"coin": [], "time": []})
        for _ in range(seeds):
            got["coin"].append((walk(tf, rng.choice(names), side, entry, stop, step), volume))
            got["time"].append((walk(tf, symbol, side, rng.randrange(start // tf + 1, end // tf) * tf, stop, step), volume))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--main", required=True)
    ap.add_argument("--agree", default="")
    ap.add_argument("--fresh", default="", help="first day the settings had not seen when they were shipped")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    meta = json.load(open(os.path.join(a.data, "universe.json")))
    raws = [pickle.load(open(p, "rb")) for p in a.main.split(",")]
    start, end = raws[0]["start"], raws[0]["end"]
    market = Market(a.data, raws[0]["symbols"], start, end)
    fresh = calendar.timegm(time.strptime(a.fresh, "%Y-%m-%d")) // 60 if a.fresh else 0
    books = {NAMES[r["tf"]]: orders_of(r) for r in raws}
    everything = [o for v in books.values() for o in v]
    out = {"start": start * 60, "end": end * 60, "fresh": fresh * 60, "cost": raws[0]["cost"], "symbols": meta["symbols"], "turnover": meta["turnover"], "universe": {k: meta[k] for k in ("contracts", "eligible", "rankDays", "listedDays")},
           "config": raws[0]["config"], "books": [], "views": {}}

    def figures(orders):
        done = [o for o in orders if o.exit]
        p, net, n, volume, win = weigh([(o.net, o.volume) for o in done])
        once, flat = positions(done), None
        flat = weigh([(x[0].net, 1) for x in once])
        each = weigh([(o.net, 1) for o in done if not o.add])
        equity, held = market.curve(orders, end)
        after, _ = market.curve(orders, end, True)
        f = {"pf": p, "closedNet": round(net, 2), "orders": n, "volume": volume, "win": win, "open": len(orders) - n, "openVolume": round(sum(o.volume for o in orders if not o.exit), 1),
             "pfOrder": each[0], "ordersOnce": each[2], "pfPosition": flat[0], "positions": flat[2], "netPosition": round(flat[1], 2), "peakOpen": round(float(held.max()), 1), "meanOpen": round(float(held.mean()), 1), **shape(equity)}
        fd = [(o.net - market.paid(o, end), o.volume) for o in done]
        f["pfFunding"], f["netFunding"] = weigh(fd)[0], round(float(after[-1]), 2)
        return f, equity, held

    views = {"All books": everything, **books}
    for name, orders in views.items():
        f, equity, held = figures(orders)
        if name != "All books":
            out["books"].append(name)
        done = [o for o in orders if o.exit]
        v = {"figures": f, "equity": [round(float(x), 2) for x in equity], "held": [round(float(x), 1) for x in held]}
        week = lambda o: (o.entry - start) // 10080
        v["weeks"] = [[w, *weigh([(o.net, o.volume) for o in done if week(o) == w]), round(float(equity[min(len(equity) - 1, (w + 1) * 168)] - equity[w * 168]), 2)] for w in range(7)]
        v["periods"] = [[label, *weigh([(o.net, o.volume) for o in done if lo <= o.entry < hi]), weigh([(x[0].net, 1) for x in positions([o for o in done if lo <= o.entry < hi])])[0]]
                        for label, lo, hi in (("known", start, fresh or end), ("fresh", fresh or end, end))]
        v["group"] = groups(done, lambda o: "Block add" if o.add else o.group)
        v["signal"] = groups(done, lambda o: f"{'TP step ' + format(o.step, '02d') if o.step else o.signal} · {'long' if o.side > 0 else 'short'}")
        v["range"] = groups([o for o in done if o.range], lambda o: f"{o.group} · {o.range}")
        v["side"] = groups(done, lambda o: "long" if o.side > 0 else "short")
        v["sideWeek"] = {s: [weigh([(o.net, o.volume) for o in done if week(o) == w and (o.side > 0) == (s == "long")])[:3] for w in range(7)] for s in ("long", "short")}
        v["exit"] = groups(done, lambda o: f"TP step {o.step}, stop {o.stop:g} %" if o.step else f"trailing {o.stop:g} %")
        v["reason"] = groups(done, lambda o: REASON[o.reason])
        v["symbol"] = groups(done, lambda o: o.symbol)
        kinds = collections.Counter()
        cell = collections.defaultdict(list)
        for o in done:
            k = "Block add" if o.add else f"{o.group} {o.range}".strip()
            kinds[k] += o.volume
            cell[k, week(o)].append((o.net, o.volume))
        v["heat"] = [[k, [weigh(cell[k, w])[:4] if cell[k, w] else None for w in range(7)]] for k, _ in kinds.most_common()]
        clock = collections.defaultdict(list)
        for o in done:
            clock[(o.entry // 60) % 24].append((o.net, o.volume))
        v["clock"] = [weigh(clock[h])[:4] for h in range(24)]
        hist, edges = np.histogram(np.clip([100 * o.net for o in done], -12.5, 25), bins=np.arange(-12.5, 25.5, 0.5), weights=[o.volume for o in done]) if done else ([], [])
        v["hist"] = [[round(float(x), 2) for x in edges], [round(float(x), 1) for x in hist]]
        spans = ((0, 1), (1, 4), (4, 12), (12, 24), (24, 72), (72, 168), (168, 1e9))
        v["held_h"] = [[f"{a_}-{b_} h" if b_ < 1e9 else f"over {a_} h", *weigh([(o.net, o.volume) for o in done if a_ <= (o.exit - o.entry) / 60 < b_])] for a_, b_ in spans]
        v["costs"] = [[c, weigh([(o.net + out["cost"] / 100 - c / 100, o.volume) for o in done])[0]] for c in (0.0, 0.05, 0.08, 0.12, 0.16, 0.2, 0.25, 0.3, 0.4, 0.5)]
        v["without"], coins, best = without(done)
        v["coinsUp"] = [sum(x > 0 for x in coins.values()), len(coins)]
        v["bestCoins"] = best[:5]
        curves = {}
        for s in best[:3] + best[-2:] if len(best) >= 6 else best:
            curves[s] = [round(float(x), 2) for x in market.curve([o for o in orders if o.symbol == s], end)[0][::6]]
        v["coinCurves"] = curves
        v["sideCurves"] = {n: [round(float(x), 2) for x in market.curve([o for o in orders if (o.side > 0) == (n == "long")], end)[0][::3]] for n in ("long", "short")}
        gs = collections.Counter()
        for o in orders:
            gs["Block add" if o.add else o.group] += o.volume
        v["groupCurves"] = {g: [round(float(x), 2) for x in market.curve([o for o in orders if ("Block add" if o.add else o.group) == g], end)[0][::3]] for g, _ in gs.most_common(6)}
        out["views"][name] = v

    out["stages"] = {}
    for raw in raws:
        sets = raw["sets"]
        g = collections.defaultdict(lambda: [[0, 0.0, 0.0] for _ in range(4)])
        config = collections.defaultdict(lambda: [[0, 0.0, 0.0], []])
        name = lambda i: (sets[i][1].split("-", 1)[1] if not sets[i][6] else f"TP step {sets[i][6]:02d}", sets[i][4])

        def put(t, n, up, down):
            t[0] += n
            t[1] += up
            t[2] += down
        for (i, deep), t in raw["paper"].items():
            for level in range(min(3, deep + 1)):
                put(g[sets[i][2]][level], *t)
            put(config[name(i)][0], *t)
        for i, _, _, close, _, _, net, _, _, volume, raised, *_ in raw["rows"]:
            if close and volume:
                put(g[sets[i][2]][3], 1, max(net, 0.0), max(-net, 0.0))
                config[name(i)][1].append((net, volume * (1 + raised)))
        whole = [sum(t[k] for t in raw["paper"].values()) for k in range(3)]
        lanes = []
        words = lambda path: " → ".join(" or ".join("all go on" if not n else f"{more[2] if len(more) > 2 else 'set'} last {n} {'<' if weak else '≥'} {bound:g}" + (f" (pause {more[0]}, next {more[1]})" if more and tuple(more[:2]) != (0, 1) else "")
                                         for n, bound, weak, *more in stage[:2]) + (f" … {len(stage)} windows, best chosen daily" if len(stage) > 2 else "") for stage in path)
        for k, t in enumerate(raw["stages"]):
            if t[0][0]:
                owners = [n for n, uses in raw["uses"].items() if k in uses]
                lanes.append([k + 1, ", ".join(owners), words(raw["paths"][k]), [[x[0], pf(x[1], x[2])] for x in t], round(t[-1][1] - t[-1][2], 2)])
        out["stages"][NAMES[raw["tf"]]] = {"sets": len(sets), "paperOnly": sum(1 for s in sets if s[10]), "paths": len(raw["paths"]), "orders": whole[0], "holes": raw["holes"], "pf": pf(whole[1], whole[2]),
                                           "groups": {k: [[pf(x[1], x[2]), round(x[1] - x[2], 3), x[0]] for x in v] for k, v in g.items()}, "lanes": lanes,
                                           "configs": [[f"{k} · {'long' if side > 0 else 'short'}", pf(p[1], p[2]), p[0], *((weigh(e)[0], len(e), round(weigh(e)[1], 2)) if e else (None, 0, 0))] for (k, side), (p, e) in sorted(config.items())]}
    out["positions"] = [[o.tf, o.symbol, o.side, o.entry, o.exit, round(o.price, 10), round(100 * o.net, 2), round(v, 2), o.reason, o.step, o.stop, len(s), sorted(s)[0]]
                        for o, v, s in sorted(positions(everything), key=lambda x: x[0].entry)]
    def against(rows):
        """The positions beside random ones, per book and direction."""
        tags = [(o.tf, o.symbol, o.side, o.entry, o.stop, o.step, o.net, v) for o, v, _ in positions(rows) if o.exit and o.tf in (60, 30)]
        luck, real = control(a.data, raws, tags), collections.defaultdict(list)
        for t in tags:
            real[t[0], t[2]].append((t[6], t[7]))
        flat = lambda x: weigh([(n, 1) for n, _ in x])[0]
        return [[f"{NAMES[tf]} · {'long' if side > 0 else 'short'}", len(x), flat(x), *(flat(luck[tf, side][k]) for k in ("coin", "time")), weigh(x)[0], *(weigh(luck[tf, side][k])[0] for k in ("coin", "time"))]
                for (tf, side), x in sorted(real.items(), reverse=True)]

    out["control"] = against(everything)
    lines = {s: market.close[s] for s in raws[0]["symbols"]}
    first = {s: np.load(os.path.join(a.data, "60", s + ".npy")) for s in lines}
    base = {s: float(x[x[:, 0] < start][-1, 4]) for s, x in first.items()}
    both = np.array([lines[s] / base[s] - 1 for s in lines]) * 100
    out["market"] = {"btc": [0.0] + [round(float(x), 2) for x in (lines["BTC-USDT"] / base["BTC-USDT"] - 1) * 100], "mean": [0.0] + [round(float(x), 2) for x in both.mean(0)], "down": int((both[:, -1] < 0).sum()), "median": round(float(np.median(both[:, -1])), 1)}
    if a.agree:
        rows = []
        for path in a.agree.split(","):
            raw = pickle.load(open(path, "rb"))
            seen = set()
            for i, symbol, entry, close, price, _, net, _, reason, volume, _, add, add_at, add_net, agreed in raw["rows"]:
                s = raw["sets"][i]
                key = (symbol, s[4], entry, s[5], s[6])
                if not agreed or key in seen:
                    continue
                seen.add(key)
                base = (raw["tf"], i, symbol, s[4], entry, close, price, net, 1.0, reason, s[2], s[1].split("-", 1)[1], s[3], s[5], s[6])
                rows.append(O(*base, False, close > 0, None))
                if add_net is not None and raw["block"][1]:
                    rows.append(O(*base[:4], add_at, close, add, add_net, 1.0, *base[9:], True, close > 0, None))
        f, equity, held = figures(rows)
        out["agree"] = {"figures": f, "equity": [round(float(x), 2) for x in equity], "held": [round(float(x), 1) for x in held], "config": "overlay-bingx-x01.json",
                        "weeks": [[w, *weigh([(o.net, o.volume) for o in rows if o.exit and (o.entry - start) // 10080 == w])] for w in range(7)],
                        "books": groups([o for o in rows if o.exit], lambda o: NAMES[o.tf]), "side": groups([o for o in rows if o.exit], lambda o: "long" if o.side > 0 else "short"),
                        "symbol": groups([o for o in rows if o.exit], lambda o: o.symbol), "control": against(rows), "without": without([o for o in rows if o.exit])[0],
                        "periods": [[label, *weigh([(o.net, o.volume) for o in rows if o.exit and lo <= o.entry < hi])] for label, lo, hi in (("known", start, fresh or end), ("fresh", fresh or end, end))]}
    json.dump(out, open(a.out, "w"), separators=(",", ":"))
    show = lambda f: {k: f[k] for k in ("pf", "pfPosition", "positions", "volume", "net", "dd", "peakOpen", "pfFunding", "netFunding")}
    for name in out["views"]:
        print(name, show(out["views"][name]["figures"]), [w[1] for w in out["views"][name]["weeks"]])
    if a.agree:
        print("agreement", show(out["agree"]["figures"]), [w[1] for w in out["agree"]["weeks"]])


if __name__ == "__main__":
    main()
