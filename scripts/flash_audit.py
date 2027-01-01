#!/usr/bin/env python3
"""The 10-second book recomputed order by order by a second, plain book that shares no code with the engine (owner 2027-01-01: "audit for whole progresses .. all independent types and sets and relations .. calcs, volumes are fully correct").

  python3 scripts/flash_audit.py --data DIR --overlay server/pulse/overlay-bingx-x02.json [--from 202611] [--to 202612]

The engine's book (server/pulse/hour_book.py) replays the recorded 10-second candles as scripts/flash_replay.py does. The plain book gets the same candles and the signals, and nothing else: it keeps lists and adds them up anew each
time. Compared for every order: whether it opened and with how many volumes, its exit and result, every Block size it reached with the volume of the add, and how much Relate and -Overall raised it. Any difference is printed; the
figures of both books stand below. What it reads of a stage, and in which order, is written out here on purpose:

  Base, Main, Real   a window holds the last n results of its scope; an order is judged by the windows as they stood before its candle, and a result is entered after the candle's entries
  Block (Real)       every size x relation judges itself by what that add brought every order that reached it, made or not; an order that is only followed on paper teaches it too
  Relate, -Overall   (Exec) only orders that opened teach them, when they close; what still runs says nothing yet, and what it asks back already is not asked again (`once`)"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flash_replay as fr  # noqa: E402

hb = fr.hb


def profit(rows, least):
    up, down = math.fsum(x for x in rows if x > 0), -math.fsum(x for x in rows if x < 0)
    return up >= least * down


class Window:
    def __init__(self, lane):
        self.n, self.below, self.bound = lane["n"], "below" in lane, lane.get("below", lane.get("atLeast", 1.0))
        self.pause, self.next, self.rows, self.state, self.wait, self.fresh = lane.get("pause", 0), lane.get("next", 1), [], lane["n"] == 0, 0, True

    def judge(self):
        last = self.rows[-self.n:]
        up, down = math.fsum(x for x in last if x > 0), -math.fsum(x for x in last if x < 0)
        self.state, self.fresh = up < self.bound * down if self.below else up > 0 and up >= self.bound * down, True

    @property
    def open(self):
        if not self.fresh:                                             # a window without pause and next is asked when somebody reads it
            self.judge()
        return self.state

    def enter(self, net):
        if not self.n:
            return
        self.rows.append(net)
        if self.wait:
            self.wait -= 1
        elif len(self.rows) >= self.n:
            self.fresh = False
            if self.pause or self.next > 1:
                self.judge()
                self.wait = self.next - 1 if self.state else self.pause


class Chooser:
    """Results, and the length they are judged by: of several, the one whose verdicts would have earned most over the last sixty results, picked anew after `every`."""

    def __init__(self, start, lengths, every, least, by_moment):
        self.start, self.lengths, self.every, self.least, self.by_moment = start, lengths, every, least, by_moment
        self.length, self.count, self.rows, self.moment, self.now, self.earned = start, 0, [], None, [], [[] for _ in lengths]

    def good(self, rows, n):
        rows = rows[-n:]
        return len(rows) >= 5 and profit(rows, self.least)

    def means(self):
        return self.rows[-max(self.lengths):] + ([sum(self.now) / len(self.now)] if self.now else [])

    def complete(self, before, result):
        for n, earned in zip(self.lengths, self.earned):
            earned.append(result if self.good(before, n) else 0.0)
        self.count += 1
        if self.count % self.every == 0:
            sums = [math.fsum(x[-60:]) for x in self.earned]
            self.length = self.lengths[sums.index(max(sums))]

    def enter(self, moment, net):
        if not self.by_moment:
            self.complete(self.means(), net)
            self.rows.append(net)
        elif self.now and self.moment == moment:
            self.now.append(net)
        else:
            if self.now:                                               # the hour before is over: one result
                mean = sum(self.now) / len(self.now)
                self.complete(self.rows[-max(self.lengths):], mean)
                self.rows.append(mean)
            self.moment, self.now = moment, [net]

    def works(self):
        return self.good(self.means(), self.length)

    def worth(self):
        rows = self.means()[-self.length:]
        up, down = math.fsum(x for x in rows if x > 0), -math.fsum(x for x in rows if x < 0)
        return max(0.0, 2 * (1 - down / up)) if up else 0.0


class Round:
    """-Overall, one lane: blocks of n processed orders. After a first block that lost every block that ends before the lane is over zero is a step, the first `skip` of them without volume; it is back when its orders are, with the volumes they had."""

    def __init__(self, n, skip, rule):
        self.n, self.skip, self.rule = n, skip, rule
        self.steps, self.block, self.since, self.more, self.plain = 0, [], 0.0, 0.0, []

    def volume(self, stop):
        """What it adds to an order with this stop (percent) now."""
        k, rule = max(0, self.steps - self.skip), self.rule
        grow = rule.get("grow")
        if not k or not grow:
            return k * rule.get("ratio", 0.5)
        more = self.more if grow == "auto" else grow ** k - 1
        risk = rule.get("risk", 40 if grow == "auto" else None)
        return min(more, rule.get("most", math.inf), max(0.0, risk / stop - 1) if risk else math.inf)

    def enter(self, net, volume):
        before, whole = max(0, self.steps - self.skip), net * (1 + volume)
        self.plain.append(net)
        self.block.append(whole)
        if self.steps:
            self.since += whole
            if self.since > 0:
                self.steps, self.block, self.since, self.more = 0, [], 0.0, 0.0
                return
        if len(self.block) == self.n:
            if sum(self.block) < 0 or self.steps:
                self.since = self.since if self.steps else sum(self.block)
                self.steps = min((self.rule["steps"] - 1 if "steps" in self.rule else self.rule.get("levels", 2)) + self.skip, self.steps + 1)
            self.block = []
        if max(0, self.steps - self.skip) > before:
            usual = self.plain[-self.rule.get("last", 30):]
            gain = math.fsum(x for x in usual if x > 0)
            if gain:
                self.more = max(self.more, -self.since * len(usual) / (self.n * gain))


class Loss:
    """Relate: what one relation lost since it was last at zero."""

    def __init__(self):
        self.count, self.net, self.out, self.results, self.extra = 0, 0.0, 0.0, [], {}

    def run(self):
        longest = now = 0
        for x in self.results[-20:]:
            now = now + 1 if x < 0 else 0
            longest = max(longest, now)
        return longest


class Lane:
    """Axis: a Set of its own beside the base Set. It opens after `last` losses in a row, holds for `next` results, rests for `pause`, and knows by the hour what it let through."""

    def __init__(self):
        self.open, self.wait, self.hours = False, 0, {}

    def enter(self, lost, last, follow, pause):
        if self.wait:
            self.wait -= 1
        else:
            self.open = len(lost) >= last and all(lost[-last:])
            self.wait = follow - 1 if self.open else pause

    def works(self, hours, least, proof):
        rows = [sum(x) / len(x) for x in list(self.hours.values())[-hours:]]
        if proof:
            return len(rows) >= max(5, proof) and profit(rows, least)
        return len(rows) < 5 or profit(rows, least)


class PlainBook:
    def __init__(self, config, sets, cost=0.0012):
        self.sets, self.cost, flash = sets, cost, config["flash"]
        groups = config.get("groups", {})
        self.paths = {name: [p for i, p in enumerate(ps) if p not in ps[:i]] for name in ("flash", "far", "again") for g in (groups.get(name, {}),) for ps in ([g["lanes"], *g.get("paths", [])] if "lanes" in g else [config["lanes"], *config.get("paths", [])],)}
        self.plain = {name: groups.get(name, {}).get("plain") is True for name in self.paths}
        self.windows, self.choosers, self.rounds, self.losses, self.open, self.closed, self.names = {}, {}, {}, {}, {}, [], {}
        self.block, self.relate, self.overall, self.flash = config["block"], config["relate"], config["overall"], flash
        a = config.get("axis")
        self.axis = {"relations": ["overall", "type", "indication", "symbol", "step", "set"], "raise": [], "last": [1, 2, 3, 4], "next": 3, "pause": 3, "ratio": 0.25, "from": "exec", "judge": 40, "atLeast": 1.2, "proof": 10, **a} if isinstance(a, dict) else None
        self.lanes, self.lost, self.partial = {}, {}, [0, 0.0, 0.0]
        self.dca, self.losing = config.get("dca"), {}
        self.kind = [{7: "flash", 9: "far", 10: "again"}.get(s.group) for s in sets]
        self.own = [0 if s.group == 7 else s.group for s in sets]
        self.paper = [self._paper(s) for s in sets]

    def _paper(self, s):
        f = self.flash
        if s.group == 10:
            return False
        if s.group == 9:
            return s.side < 0 or s.ratio not in f["far"]["tradeStops"]
        fast = hb.ALL_SIGNALS[s.signal][1] == 18
        return s.side < 0 or s.ratio not in f["tradeStops"] or not (s.step in f["trade"] or fast and s.step in f["tradeFast"])

    def _lanes(self, i, symbol, path, level):
        s, out = self.sets[i], []
        begins = self.names.setdefault((id(path), level), json.dumps(path[:level + 1]))
        for k, lane in enumerate(path[level]):
            scope = {"side": s.side, "all": 0, "exit+side": (s.step, s.stop, s.side)}[lane["by"]]
            key = (self.kind[i], begins, k, scope)
            if key not in self.windows:
                self.windows[key] = Window(lane)
            out.append((key, lane, self.windows[key]))
        return out

    def _passed(self, i, symbol):
        out = []
        for path in self.paths[self.kind[i]]:
            n = 0
            while n < len(path) and any(w.open for _, _, w in self._lanes(i, symbol, path, n)):
                n += 1
            out.append(n)
        return out

    def _who(self, name, i, symbol):
        s, own = self.sets[i], self.own[i]
        return {"overall": own, "type": (s.group, s.side), "indication": (s.signal, s.side, own), "symbol": (symbol, s.side, own), "step": (s.step, s.stop, s.side, own), "symbol+side+step": (symbol, s.side, s.step, s.stop), "set": i}[name]

    def _sizes(self, i, symbol, k):
        auto = self.block["auto"]
        for name in auto["relations"]:
            key = "size", name, self._who(name, i, symbol), k
            if key not in self.choosers:
                self.choosers[key] = Chooser(auto["last"], auto["windows"], auto["every"], auto["atLeast"], True)
            yield self.choosers[key]

    def _add(self, i, symbol, k):
        if self.plain[self.kind[i]]:
            return 0.0
        good = [x.worth() for x in self._sizes(i, symbol, k) if x.works()]
        return self.block["times"] / (1 + self.block["sizes"][k]) * (sum(good) / len(good)) if len(good) >= self.block["auto"]["votes"] else 0.0

    def _levels(self, i, symbol):
        o = self.overall
        for name in o["relations"]:
            for n in o.get("counts", range(1, 13)):
                for skip in o.get("active", [0]):
                    key = "round", name, n, skip, self._who(name, i, symbol)
                    if key not in self.rounds:
                        last = o.get("last", 30)
                        self.rounds[key] = Round(n, skip, o), Chooser(last, o.get("windows", [last]), o.get("every", 1 << 60), o.get("atLeast", 1.0), False)
                    yield name, self.rounds[key]

    def _raise(self, i, symbol):
        """(the volume of every lane now, what those that raise and earned it add to an order together)."""
        o, stop = self.overall, self.sets[i].stop
        lanes = [(name in o.get("raise", ["symbol+side+step"]), r.volume(stop), chosen) for name, (r, chosen) in self._levels(i, symbol)]
        says = [v for may, v, chosen in lanes if may and v and chosen.works()]
        return [v for _, v, _ in lanes], sum(says) / (len(says) if o.get("full") else len(o.get("counts", range(1, 13))) * len(o.get("active", [0]))) if says else 0.0

    def _downs(self, i, symbol, k):
        """DCA: the newest hours of every relation for this size."""
        auto = self.dca["auto"]
        return [self.losing.setdefault((name, self._who(name, i, symbol), k), {}) for name in auto["relations"]]

    def _down(self, i, symbol, k):
        auto = self.dca["auto"]
        rows = [[sum(x) / len(x) for x in list(hours.values())[-auto["last"]:]] for hours in self._downs(i, symbol, k)]
        good = sum(len(x) >= 5 and profit(x, auto["atLeast"]) for x in rows)
        return self.dca["times"] if good >= auto["votes"] and not self.plain[self.kind[i]] else 0.0

    def _axis(self, i, symbol):
        """(relation, its results, its lanes) of an order."""
        for name in self.axis["relations"]:
            key = name, self._who(name, i, symbol)
            yield name, self.lost.setdefault(key, []), self.lanes.setdefault(key, [Lane() for _ in self.axis["last"]])

    def _deficits(self, i, symbol):
        for name in self.relate["relations"]:
            yield self.losses.setdefault((name, self._who(name, i, symbol)), Loss())

    def step(self, at, candles, signals):
        cost, done, left = self.cost, [], set()
        for symbol in sorted(candles):
            _, high, low, close, _ = candles[symbol]
            first = candles[symbol][0]
            for i, o in list(self.open.get(symbol, {}).items()):
                s, e = self.sets[i], o["entry"]
                up, down = (high / e - 1, low / e - 1) if s.side > 0 else (1 - low / e, 1 - high / e)
                now, begin, step = s.side * (close / e - 1), s.side * (first / e - 1), s.step * 0.1
                runs = step <= self.flash["run"]["steps"] * 0.1 + 1e-9
                stop = o["stop"]                                       # where it stood before this candle
                lifted = stop
                if runs and up >= step / 100 + cost:
                    lifted = max(stop, up - max(self.flash["run"]["give"], self.flash["run"]["ratio"] * step) / 100)
                elif not runs and up >= self.flash["lock"]["from"] / 100 + cost:
                    lifted = max(stop, self.flash["lock"]["at"] / 100 + cost)
                if down <= stop:
                    gross, why = min(stop, begin), "sl"
                elif not runs and up >= step / 100 + cost:
                    gross, why = step / 100 + cost, "tp"
                elif lifted > max(stop, now) and up > o["best"]:
                    gross, why = now, "sl"
                elif at >= o["at"] + hb.FLASH_HOLD:
                    gross, why = now, "time"
                else:
                    o["best"], o["stop"] = max(o["best"], up), lifted
                    while ((o["volume"] or o["judged"]) and len(o["adds"]) < len(self.block["sizes"]) and at - o["at"] <= self.block["within"] and now > o["stop"]
                           and now >= self.block["sizes"][len(o["adds"])] * s.stop / 100 and (runs or step / 100 + cost - now >= self.block["room"] / 100 + cost)):
                        o["adds"].append((close, self._add(i, symbol, len(o["adds"]))))
                    while self.dca and (o["volume"] or o["judged"]) and len(o["downs"]) < len(self.dca["sizes"]) and now > o["stop"] + 2 * cost and -now >= self.dca["sizes"][len(o["downs"])] * s.stop / 100:
                        o["downs"].append((close, self._down(i, symbol, len(o["downs"]))))
                    continue
                del self.open[symbol][i]
                left.add((symbol, i))
                out = e * (1 + s.side * gross)
                o.update(net=gross - cost, end=at, why=why, results=[(s.side * (out / price - 1) - cost, much) for price, much in o["adds"]], dca=[(s.side * (out / price - 1) - cost, much) for price, much in o["downs"]])
                done.append(o)
        turning = {name: sum(any(self.kind[i] in names for i in which) for which in signals.values()) for name, names in (("first", ("flash", "far")), ("again", ("again",)))}
        few = {"flash": turning["first"] < self.flash["together"]["coins"], "again": turning["again"] < self.flash["again"]["coins"]}
        few["far"] = few["flash"]
        opened = []
        for symbol in sorted(signals):
            for i in signals[symbol]:
                if i in self.open.setdefault(symbol, {}) or (symbol, i) in left:
                    continue
                s, passed, paths = self.sets[i], self._passed(i, symbol), self.paths[self.kind[i]]
                trades = not self.paper[i] and not few[self.kind[i]]
                volume = sum(n == len(p) for n, p in zip(passed, paths)) if trades else 0
                if not trades:
                    passed = [min(n, len(p) - 1) for n, p in zip(passed, paths)]
                judged = any(n >= 1 and len(p) > 1 for n, p in zip(passed, paths))
                o = self.open[symbol][i] = dict(symbol=symbol, set=i, at=at, entry=candles[symbol][3], stop=-s.stop / 100, best=0.0, passed=passed, volume=volume, judged=judged, adds=[], downs=[], raised=0.0, levels=[], asks=[], axis=None, partial=0.0)
                if self.axis and (volume or self.axis["from"] == "real" and any(n >= len(p) - 1 for n, p in zip(passed, paths))):
                    o["axis"] = [[x.open for x in lanes] for _, _, lanes in self._axis(i, symbol)]
                    o["partial"] = self.axis["ratio"] * sum(x.open and x.works(self.axis["judge"], self.axis["atLeast"], self.axis["proof"]) for name, _, lanes in self._axis(i, symbol) if name in self.axis["raise"] for x in lanes)
                    if self.plain[self.kind[i]]:
                        o["partial"] = 0.0
                    if not (volume or judged):
                        o["raised"] = o["partial"]
                if volume or judged:
                    levels, more = self._raise(i, symbol)
                    o["raised"], o["levels"] = more + o["partial"], levels if volume else []
                    opened.append(o)
        takers = {}
        for o in opened:
            if o["volume"]:
                for k, _ in enumerate(self.relate["relations"]):
                    key = k, self._who(self.relate["relations"][k], o["set"], o["symbol"])
                    takers[key] = takers.get(key, 0) + 1
        for o in opened:
            i, symbol, s = o["set"], o["symbol"], self.sets[o["set"]]
            most = min(self.relate["most"], max(1.0, self.relate["most"] * min(1.0, s.step * 0.1 / s.stop)))
            says = []
            for k, loss in enumerate(self._deficits(i, symbol)):
                left = max(0.0, -loss.net - loss.out)
                want = min(most, (0.0 if loss.out and left < 1e-9 else left) / takers.get((k, self._who(self.relate["relations"][k], i, symbol)), 1) / (s.step * 0.001)) if loss.count else 0.0
                moments = [sum(x) / len(x) for x in list(loss.extra.values())[-self.relate["last"]:]]
                works = len(moments) >= 5 and not profit(moments, self.relate["atLeast"])
                o["asks"].append(want)
                if want and works and loss.run() <= self.relate["runs"][0][1]:
                    says.append(want)
            o["raised"] += sum(says) / len(says) if says else 0.0
            if self.plain[self.kind[i]]:
                o["raised"] = 0.0
        for o in opened:
            if o["volume"]:
                for loss, want in zip(self._deficits(o["set"], o["symbol"]), o["asks"]):
                    loss.out += want * self.sets[o["set"]].step * 0.001
        for o in done:                                                 # only now: nothing that opened on this candle knew these results
            i, symbol = o["set"], o["symbol"]
            whole, seen = o["net"] * (1 + o["raised"]) + sum(x * much for x, much in (*o["results"], *o["dca"])), set()
            for path, n in zip(self.paths[self.kind[i]], o["passed"]):
                for level in range(min(n + 1, len(path))):
                    for key, lane, window in self._lanes(i, symbol, path, level):
                        if key not in seen:
                            seen.add(key)
                            window.enter(whole if lane.get("after") else o["net"])
        for o in done:
            i, symbol, net = o["set"], o["symbol"], o["net"]
            if o["volume"]:
                for (_, (r, chosen)), level in zip(self._levels(i, symbol), o["levels"]):
                    if level:
                        chosen.enter(at, net * level)
                    r.enter(net, level)
        for o in done:
            if o["volume"]:
                for loss, want in zip(self._deficits(o["set"], o["symbol"]), o["asks"]):
                    loss.results.append(o["net"])
                    if o["net"] < 0 or loss.count:
                        loss.count += o["net"] < 0
                        loss.net += o["net"] * (1 + want)
                        if loss.net >= 0:
                            loss.count, loss.net = 0, 0.0
                    if want:
                        loss.extra.setdefault(at // 360, []).append(o["net"] * want)
                        loss.out = max(0.0, loss.out - want * self.sets[o["set"]].step * 0.001)
        for o in done:
            if o["axis"] is not None:
                for (_, lost, lanes), was in zip(self._axis(o["set"], o["symbol"]), o["axis"]):
                    lost.append(o["net"] < 0)
                    for lane, last, let in zip(lanes, self.axis["last"], was):
                        if let:
                            lane.hours.setdefault(at // 360, []).append(o["net"])
                        lane.enter(lost, last, self.axis["next"], self.axis["pause"])
        for o in done:
            for k, (net, _) in enumerate(o["results"]):
                for chosen in self._sizes(o["set"], o["symbol"], k):
                    chosen.enter(at // 360, net)             # all results of one hour are one: a fall closes dozens of orders at once
            for k, (net, _) in enumerate(o["dca"] if o["volume"] else ()):
                for hours in self._downs(o["set"], o["symbol"], k):
                    hours.setdefault(at // 360, []).append(net)
        self.closed += done
        return done


def compare(book, rows, plain, show=5):
    """The engine's closed orders against the plain ones: [what, how many differ]."""
    near = lambda a, b: abs(a - b) <= 1e-7 * max(1.0, abs(a), abs(b))
    mine = {(o["symbol"], o["set"], o["at"]): o for o in plain}
    bad = {"orders only one of them has": abs(len(rows) - len(plain))}
    for r in rows:
        o = mine.pop((r.symbol, r.set_i, r.entry_hour), None)
        if o is None:
            bad["orders only one of them has"] += 1
            continue
        for what, same in (("volumes", r.volume == o["volume"]), ("exit", r.exit_hour == o["end"] and r.reason == o["why"]), ("result", near(r.net, o["net"])), ("raised", near(r.raised, o["raised"])),
                           ("Block sizes", len(r.sizes) == len(o["results"]) and all(near(x[2], y[0]) and near(x[3], y[1]) for x, y in zip(r.sizes, o["results"]))),
                           ("DCA adds", len(r.dca) == len(o["dca"]) and all(near(x[2], y[0]) and near(x[3], y[1]) for x, y in zip(r.dca, o["dca"])))):
            bad[what] = bad.get(what, 0) + (not same)
            if not same and show > 0:
                show -= 1
                print("DIFFERS", what, book.sets[r.set_i].id, r, {k: o[k] for k in ("volume", "end", "why", "net", "raised", "results")})
    return bad


def statistics(book, plain):
    """Every figure of the statistics page that sums orders, against the sums of the plain orders: [(name, page, plain)] of those that differ."""
    got, out = book.report(), []
    shares = [book.share_of(o["set"]) * o["volume"] for o in plain.closed]
    ratio = lambda rows: round(up / down, 3) if (down := -math.fsum(x for x in rows if x < 0)) and (up := math.fsum(x for x in rows if x > 0)) is not None else (99.0 if any(x > 0 for x in rows) else 0.0)
    traded = [(o, k) for o, k in zip(plain.closed, shares) if o["volume"]]
    adds = [x * much * k for o, k in traded for x, much in o["results"] if much]
    hours = {}
    for o, k in traded:
        hours[o["end"]] = hours.get(o["end"], 0.0) + k * (o["net"] * (1 + o["raised"]) + sum(x * much for x, much in (*o["results"], *o["dca"])))
    want = {"candles with closed orders": (got["hours"], len(hours)), "of them positive": (got["hoursPositive"], sum(x > 0 for x in hours.values())),
            "Relate, orders": (got["relate"]["orders"], len(traded)), "Relate, raised": (got["relate"]["raised"], sum(o["raised"] > 0 for o, _ in traded)),
            "PF at one volume": (got["relate"]["pfPlain"], ratio([o["net"] * k for o, k in traded])), "PF raised": (got["relate"]["pf"], ratio([o["net"] * (1 + o["raised"]) * k for o, k in traded])),
            "net raised": (got["relate"]["net"], round(100 * math.fsum(o["net"] * (1 + o["raised"]) * k for o, k in traded), 2)), "Block adds, PF": (got["block"]["pf"], ratio(adds))}
    want["PF with Block and Relate"] = got["block"]["with"], ratio([x for o, k in traded for x in (o["net"] * (1 + o["raised"]) * k, *(a * much * k for a, much in (*o["results"], *o["dca"]) if much))])
    for k, row in enumerate(got.get("dca", {}).get("sizes", [])):
        reached = [o["dca"][k][0] for o, _ in traded if len(o["dca"]) > k]
        made = [o["dca"][k][0] * o["dca"][k][1] * share for o, share in traded if len(o["dca"]) > k and o["dca"][k][1]]
        want.update({f"DCA size {row['at']}, followed": (row["followed"], len(reached)), f"DCA size {row['at']}, PF on paper": (row["pfPaper"], ratio(reached)), f"DCA size {row['at']}, PF made": (row["pf"], ratio(made))})
    want["Block adds"] = got["block"]["adds"], sum(o["volume"] for o, _ in traded for _, much in o["results"] if much)
    for k, row in enumerate(got["block"]["sizes"]):
        reached = [o["results"][k][0] for o in plain.closed if len(o["results"]) > k]
        made = [o["results"][k][0] * o["results"][k][1] * share for o, share in traded if len(o["results"]) > k and o["results"][k][1]]
        want.update({f"Block size {row['at']}, followed": (row["followed"], len(reached)), f"Block size {row['at']}, PF on paper": (row["pfPaper"], ratio(reached)), f"Block size {row['at']}, PF made": (row["pf"], ratio(made))})
    if plain.axis:
        part = [(o["net"] * o["partial"] * k) for o, k in traded if o["partial"]]
        want["Axis, orders with a partial"], want["Axis, PF of the partials"] = (got["axis"]["orders"], len(part)), (got["axis"]["pf"], ratio(part))
    return [(name, a, b) for name, (a, b) in want.items() if abs(a - b) > 0.0011 * max(1, abs(b)) ** 0.5]


def figures(book, rows):
    """Gains over losses, every part of an order a result of its own, in volumes."""
    parts = [x for volume, raised, net, sizes, i in rows if volume for k in (volume * book.share_of(i),) for x in (net * (1 + raised) * k, *(a * m * k for a, m in sizes if m))]
    return len([1 for r in rows if r[0]]), round(fr.pf(parts) or 0, 4), round(100 * sum(parts), 2)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--overlay", required=True)
    ap.add_argument("--from", dest="first", default="")
    ap.add_argument("--to", dest="last", default="999999")
    a = ap.parse_args()
    with open(a.overlay) as f:
        config = next(x for x in json.load(f)["hourSets"]["frames"] if x.get("tf") == "10s")
    flash = {k: v for k, v in config["flash"].items() if k != "rush"}      # on paper, a group of its own: not audited here
    config = {**config, "flash": flash, "enabled": True}
    heard = []

    class Heard(hb.HourBook):
        def _entries(self, symbol):
            got = super()._entries(symbol)
            if got:
                heard[-1][2][symbol] = list(got)
            return got

        def step(self, at, candles, enter=None):
            heard.append((at, {s: tuple(map(float, c)) for s, c in candles.items()}, {}))
            return super().step(at, candles, enter)

    months = sorted({f[:-4].split("-")[-1] for f in os.listdir(a.data) if f.endswith(".npy")})
    book, _, rows = fr.run(a.data, [m for m in months if a.first <= m <= a.last], {}, book=Heard(config, 0.0012))
    plain = PlainBook(config, book.sets)
    for at, candles, signals in heard:
        plain.step(at, candles, signals)
    bad = compare(book, rows, plain.closed)
    print("differences:", bad)
    wrong = statistics(book, plain)
    print("statistics that differ:", wrong)
    print("engine  (orders opened, PF, net %):", *figures(book, [(r.volume, r.raised, r.net, [(x[2], x[3]) for x in (*r.sizes, *r.dca)], r.set_i) for r in rows]))
    print("plain   (orders opened, PF, net %):", *figures(book, [(o["volume"], o["raised"], o["net"], [*o["results"], *o["dca"]], o["set"]) for o in plain.closed]))
    sys.exit(any(bad.values()) or bool(wrong))


if __name__ == "__main__":
    main()
