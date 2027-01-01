"""Volume-shock Sets on hourly candles (server/pulse/hour_book.py): the rules read a second time in plain code, and the stable reference's configuration."""
from __future__ import annotations

import inspect
import json
import math
import os
import pickle
import random
import re

import subprocess
import sys
import shutil
import tempfile
import threading
import time
import types

from common import ROOT, overlay
import hour_book as hb
import hour_live as hl
import pulse_trader as pt
from exec_mirror import HedgeVenue, ListVenue, SYM, _isolated, _pulse, _quantities


def _history(seed, n=1500, symbols=6):
    """Random walks with bursts of turnover, some followed by a run and some by a reversal."""
    out = {}
    for s in range(symbols):
        rnd, price, rows, drift, left = random.Random(seed * 100 + s), 100.0, [], 0.0, 0
        for h in range(n):
            burst = h > 200 and rnd.random() < 0.02
            if burst:
                drift, left = rnd.choice((1, -1)) * 0.0025, rnd.randint(3, 40)
            step = rnd.gauss(0, 0.006) + (drift if left > 0 else 0) + (rnd.choice((1, -1)) * 0.03 if burst else 0)
            left -= 1
            c = price * math.exp(step)
            rows.append([1000 + h, price, max(price, c) * (1 + abs(rnd.gauss(0, 0.003))), min(price, c) * (1 - abs(rnd.gauss(0, 0.003))), c, (12 if burst else 1) * rnd.uniform(50, 150)])
            price = c
        out[f"S{s}"] = rows
    return out


CONFIG = {"enabled": True, "volumes": [3, 5], "lanes": [[{"n": 6, "below": 1.0}], [{"n": 4, "below": 1.0}], [{"n": 3, "below": 1.0}]]}


def _runs(config=None, history=None):
    book = hb.HourBook(config or CONFIG)
    opened, closed = hb.replay(book, history or _history(1))
    return book, opened, closed


def each_stage_judges_its_own_set():
    """Every order's stage, from nothing: an order is in the next stage's Set only when the newest results of THIS stage's own Set, closed on earlier candles, were weak."""
    book, opened, closed = _runs()
    wrong, per_stage = 0, [0, 0, 0, 0]
    by = {}
    for r in closed:
        by.setdefault(r.set_i, []).append(r)
    for rows in by.values():
        for r in rows:
            stage = 0
            for level, (n, bound) in enumerate(((6, 1.0), (4, 1.0), (3, 1.0))):
                seen = [x.net for x in rows if x.stage >= level and x.exit_hour < r.entry_hour][-n:]
                gain, loss = sum(x for x in seen if x > 0), -sum(x for x in seen if x < 0)
                if len(seen) < n or not gain < bound * loss - 1e-12:
                    break
                stage += 1
            wrong += stage != r.stage
            per_stage[r.stage] += 1
    totals = [t["orders"] for t in book.report()["stages"]]
    want = [sum(per_stage[k:]) for k in range(4)]
    return wrong == 0 and totals == want and per_stage[3] > 20, f"{len(closed)} orders, {wrong} differ; per stage {totals} against {want}"


PATHS = {**CONFIG, "volumes": [3, 5], "lanes": [[{"n": 5, "atLeast": 1.0, "by": "side"}], [{"n": 4, "below": 1.0, "by": "all"}], [{"n": 3, "below": 1.0}]],
         "paths": [[[{"n": 6, "below": 1.5, "pause": 2, "next": 3}], [{"n": 8, "atLeast": 0.7, "by": "symbol"}]],
                   [[{"n": 7, "below": 2.0, "by": "signal+side"}], [{"n": 3, "below": 2.0, "by": "symbol+stop+side", "next": 2}], [{"n": 4, "atLeast": 0.5, "by": "stop+side"}], [{"n": 2, "below": 9.0, "by": "all"}]]]}


def _scope(by, s, r):
    return {"set": r.set_i, "side": s.side, "all": 0, "symbol": r.symbol, "signal+side": (s.signal, s.side), "symbol+stop+side": (r.symbol, s.stop, s.side), "stop+side": (s.stop, s.side),
            "step+side": (s.step, s.fade, s.side), "exit+side": (s.step, s.stop, s.fade, s.side)}[by]


def _open_now(nets, lane):
    """The verdict of a window after these results, judged one by one: a failed one skips `pause` results, a passed one holds for `next`."""
    n, bound, below, wait, state, i = lane["n"], lane.get("below", lane.get("atLeast")), "below" in lane, 0, False, 0
    for i in range(1, len(nets) + 1):
        if wait:
            wait -= 1
        elif i >= n:
            seen = nets[i - n:i]
            gain, loss = math.fsum(x for x in seen if x > 0), -math.fsum(x for x in seen if x < 0)
            state = gain < bound * loss if below else gain >= bound * loss and gain > 0
            wait = lane.get("next", 1) - 1 if state else lane.get("pause", 0)
    return state


def parallel_paths_and_scopes_follow_the_rule():
    """Three whole chains side by side, their windows per side, over all, per symbol, per signal, per stop and per Set, with Pause and Next: every order's stages on every path from
    nothing, its volume = the paths it passed; a path alone gives the same Sets as beside the others."""
    history = _history(5, 1300)
    book, opened, closed = _runs(PATHS, history)
    chains = [PATHS["lanes"], *PATHS["paths"]]
    level_of, wrong, volumes = {}, 0, [0] * 5
    orders = {(o.symbol, o.set_i, o.entry_hour): o for o in opened}
    for r in sorted(closed, key=lambda x: x.entry_hour):
        s, got = book.sets[r.set_i], []
        for k, chain in enumerate(chains):
            done = 0
            for level, (lane,) in enumerate(chain):
                me = _scope(lane.get("by", "set"), s, r)
                nets = [x.net for x in closed if x.exit_hour < r.entry_hour and level_of[x.symbol, x.set_i, x.entry_hour][k] >= level and _scope(lane.get("by", "set"), book.sets[x.set_i], x) == me]
                if not _open_now(nets, lane):
                    break
                done += 1
            got.append(done)
        level_of[r.symbol, r.set_i, r.entry_hour] = got
        volume = sum(d == len(c) for d, c in zip(got, chains))
        volumes[volume] += 1
        wrong += tuple(got) != orders[r.symbol, r.set_i, r.entry_hour].levels or volume != r.volume
    alone = [_runs({**PATHS, "lanes": c, "paths": []}, history)[2] for c in chains]
    apart = all([x.stage for x in rows] == [level_of[x.symbol, x.set_i, x.entry_hour][k] for x in rows] for k, rows in enumerate(alone))
    report = book.report()
    figures = report["exec"]["orders"] == sum(r.volume for r in closed) and len(report["paths"]) == 2
    return wrong == 0 and apart and figures and min(volumes[:3]) > 5, f"{len(closed)} orders, {wrong} differ, by volume {volumes}; each path alone the same {apart}, figures {figures}"


def relate_raises_after_every_loss_of_its_own_set():
    """Owner 2026-12-26: after every single loss of a Set its next orders open with `ratio` more, until a win brings the Set back to net plus; Auto picks the ratio from the Set's own orders.
    Every volume again from the closed orders before it; another Set's results change nothing; no order enters or leaves by it; live opens the position with exactly that volume."""
    history, wrong, raised, picked = _history(5, 1300), 0, 0, set()
    history = {k: [[r[0], *(x * 1.0008 ** n for x in r[1:5]), r[5]] for n, r in enumerate(rows)] for k, rows in history.items()}      # a rising market: some Sets earn, so Auto has a choice
    base = {**CONFIG, "lanes": [[{"n": 6, "below": 1.0}]]}
    plain = _runs(base, history)[2]
    for rule in ({"ratios": [0.5], "steps": 3, "auto": False}, {"ratios": [0.25, 1.0], "steps": 2, "last": 8}, {"ratio": 1.0, "active": 2, "steps": 4, "auto": False, "by": "set+symbol"}):
        book, _, closed = _runs({**base, "relate": rule}, history)
        ratios, active = rule.get("ratios", [1.0]), rule.get("active", 0)
        wrong += [(r.symbol, r.set_i, r.entry_hour, r.net) for r in closed] != [(r.symbol, r.set_i, r.entry_hour, r.net) for r in plain]
        had = {}
        for r in sorted((r for r in closed if r.volume), key=lambda x: x.entry_hour):
            mine = [x for x in closed if x.volume and x.set_i == r.set_i and x.exit_hour < r.entry_hour and (rule.get("by") != "set+symbol" or x.symbol == r.symbol)]
            volumes = []
            for k, ratio in enumerate(ratios):
                losses, net = 0, 0.0
                for x in mine:
                    if x.net < 0 or losses:
                        losses, net = losses + (x.net < 0), net + x.net * had[x.symbol, x.set_i, x.entry_hour][k]
                        if x.net >= 0 and net >= 0:
                            losses, net = 0, 0.0
                volumes.append(1 + ratio * min(rule["steps"], max(0, losses - active)))
            had[r.symbol, r.set_i, r.entry_hour] = volumes
            want = volumes[0] - 1
            if rule.get("auto") is not False:
                seen = mine[-rule["last"]:]
                def pf(k):
                    rows = [x.net * (had[x.symbol, x.set_i, x.entry_hour][k] if k is not None else 1) for x in seen]
                    return sum(x for x in rows if x > 0) / max(-sum(x for x in rows if x < 0), 1e-12)
                best = max(range(len(ratios)), key=pf)
                use = len(seen) >= 5 and pf(best) > max(1.0, pf(None))
                want = volumes[best] - 1 if use else 0.0
                picked.add(best if use else None)
            wrong += abs(want - r.raised) > 1e-9
            raised += r.raised > 0
    live = hl.HourLive(lambda *a: None, lambda *a: None)
    live.book = book
    rows = [hb.Order(3, "S1", 1500, 100.0, 0.03, 240, (1,), 1), hb.Order(3, "S1", 1500, 100.0, 0.03, 240, (1,), 2)]
    rows[1].raised = 0.5
    got = live.bundles(rows)
    live.due = {(b.symbol, b.set_id): b for b in got}
    volume = live.volume_of("S1", got[0].set_id)
    return wrong == 0 and raised > 20 and len(picked) > 1 and len(got) == 1 and volume == 4.0, f"{wrong} volumes differ, {raised} orders raised, Auto used {sorted(map(str, picked))}, live volume {volume}"


def block_overall_judges_every_relation_and_count():
    """Owner 2026-12-26 (Block -Overall): indication, type, symbol + direction + step and all, each with every block count, are procedures of their own; the volume of every order again from
    the closed orders before it. A procedure raises only while the orders it had raised earned it; one alone counts as beside the others; only following changes no volume."""
    history = {k: [[r[0], *(x * 1.0015 ** n for x in r[1:5]), r[5]] for n, r in enumerate(rows)] for k, rows in _history(5, 900).items()}
    base = {**CONFIG, "lanes": [[{"n": 0}]], "paths": []}
    rule = {"counts": [1, 3], "raise": ["type", "indication"], "levels": 2, "last": 12, "ratio": 0.5}
    book, _, closed = _runs({**base, "overall": rule}, history)
    done, wrong, raised, held = sorted((r for r in closed if r.volume), key=lambda x: x.entry_hour), 0, 0, 0
    keys = {"indication": lambda s, r: (s.signal, s.side), "type": lambda s, r: (s.group, s.side), "symbol+side+step": lambda s, r: (r.symbol, s.side, s.stop, s.step), "overall": lambda s, r: 0}
    at, order = {}, [x for x in closed if x.volume]
    for r in done:
        want = 0.0
        for name, key in keys.items():
            me = key(book.sets[r.set_i], r)
            for n in rule["counts"]:
                level, count, total, since, seen = 0, 0, 0.0, 0.0, []
                for x in order:
                    if x.exit_hour >= r.entry_hour or key(book.sets[x.set_i], x) != me:
                        continue
                    had = at[name, n, x.symbol, x.set_i, x.entry_hour]
                    seen += [x.net * had] if had else []
                    total, count, since = total + x.net, count + 1, since + x.net if level else 0.0
                    if level and since > 0:
                        level, count, total = 0, 0, 0.0
                    elif count == n:
                        if level:
                            level = min(2, level + 1)
                        elif total < 0:
                            since, level = total, 1
                        count, total = 0, 0.0
                at[name, n, r.symbol, r.set_i, r.entry_hour] = level
                seen = seen[-12:]
                earns = len(seen) >= 5 and sum(x for x in seen if x > 0) >= -sum(x for x in seen if x < 0)
                if name in rule["raise"]:
                    want += 0.5 * level / 2 if earns else 0
                    held += bool(level and not earns)
        wrong += abs(want - r.raised) > 1e-9
        raised += r.raised > 0
    alone = _runs({**base, "overall": {**rule, "relations": ["type"]}}, history)[2]
    beside = _runs({**base, "overall": {**rule, "raise": ["type"]}}, history)[2]
    watched = _runs({**base, "overall": {**rule, "raise": []}}, history)[2]
    apart = [r.raised for r in alone] == [r.raised for r in beside] and not any(r.raised for r in watched)
    own = hb.HourBook({**base, "groups": {"shock": {"overall": {"levels": 4}}}})
    default = bool(hb.HourBook(base).overall[0]) and hb.HourBook({**base, "overall": False}).overall[0] is None and hb.HourBook({**base, "agree": 5}).overall[0] is None      # on unless switched off
    rows = book.report()["overall"]
    return wrong == 0 and apart and raised > 20 and held > 20 and len(rows) == 8 and own.overall[0] and own.overall[1] == own.overall[2] != own.overall[0] and default, (f"{len(done)} orders, {wrong} differ, {raised} raised, {held} raises held back, "
                                                                                                                             f"alone = beside {apart}, {len(rows)} procedures shown")


def each_block_count_steps_up_until_it_is_net_positive():
    """Owner 2027-01-01 ("block counts 1-12 .. like block count 4 .. 4, 4, 4 (3 steps) = 12 pos .. each to further increase vol related to previous .. and keep it at the last one until net positive", "up to 6 steps", "-Active means to skip
    the first N steps", "auto calcs related to SL and prev processed and risk"): every count x skip of every Set is a lane of its own; the volume of every order again from the processed orders before it, in plain code. First by hand: a
    count of 4, lost block after lost block: 4 orders with one volume, 4 on step 1, 4 on step 2, ... at most six steps, and the last volume stays until what the lane lost is back at the volumes it opened."""
    hand = hb._Overall(4, 6, 100)
    rule = hb.overall_of({"grow": 1.5, "volumes": True, "levels": 6, "counts": [4]})
    steps = []
    def one(net):
        more = hb.lane_volume(rule, hand, 5.0)
        steps.append((hand.level, round(1 + more, 4)))
        hand.round.push(net * (1 + more))
    for _ in range(32):
        one(-0.01)
    lost, back = sum(0.01 * v for _, v in steps), 0
    while hand.level and back < 999:                                  # won blocks that leave it behind change nothing at the last step
        one(0.01)
        back += 1
    by_hand = [x[0] for x in steps[:32]] == [k for k in (0, 1, 2, 3, 4, 5, 6, 6) for _ in range(4)] and [steps[4 * k][1] for k in range(7)] == [round(1.5 ** k, 4) for k in range(7)]
    by_hand = by_hand and all(x == (6, round(1.5 ** 6, 4)) for x in steps[28:]) and back == math.floor(round((lost - sum(0.01 * v for _, v in steps[:4]) + 0.04) / (0.01 * 1.5 ** 6), 6)) + 1
    won = hb._Overall(2, 6, 100)                                       # a block that won but leaves the lane behind is a step too, and exactly zero is not net positive
    for net in (-0.05, -0.05, 0.01, 0.01):
        won.round.push(net)
    flat = hb._Overall(1, 6, 100)
    for net in (-0.25, 0.25):
        flat.round.push(net)
    by_hand = by_hand and (won.level, flat.level) == (2, 2)
    later = hb._Overall(2, 6, 100, 2)                            # -Active 2: the first two steps open with one volume, and six steps follow them
    path = [later.level]
    for _ in range(9):
        later.round.push(-0.01)
        later.round.push(-0.01)
        path.append(later.level)
    by_hand = by_hand and path == [0, 0, 0, 1, 2, 3, 4, 5, 6, 6]
    own, grown = hb._Overall(1, 6, 100), []
    own.usual = []                      # "auto", a count of 1: 0.01 a win and 0.03 open = 3 / the share that wins; a better lane asks for less, but never for less than its last step; back = from nothing
    for net, weighed in ((0.01, 0.01), (-0.03, -0.03), (0.02, 0.001), (0.05, 0.05), (-0.001, -0.001)):
        own.usual.append(net)
        own.step(net, weighed)
        grown.append(round(own.more, 6))
    by_hand = by_hand and grown == [0.0, 6.0, 6.0, 0.0, round(0.001 / (0.08 / 5), 6)]

    history = {k: [[r[0], *(x * 1.0015 ** n for x in r[1:5]), r[5]] for n, r in enumerate(rows)] for k, rows in _history(5, 1100).items()}
    base = {**CONFIG, "lanes": [[{"n": 0}]], "paths": []}
    counts, actives, out = [1, 2, 4], [0, 1, 2], []
    for extra, full in (({"grow": 1.5, "most": 6}, True), ({"grow": "auto", "risk": 30}, True), ({"grow": "auto"}, False)):
        book, _, closed = _runs({**base, "overall": {"relations": ["set"], "raise": ["set"], "counts": counts, "active": actives, "levels": 6, "volumes": True, "full": full, "last": 15, "atLeast": 0.5, **extra}}, history)
        order, at, wrong, raised, top, deep, capped = [x for x in closed if x.volume], {}, 0, 0, 0.0, 0, 0
        for r in sorted(order, key=lambda x: x.entry_hour):
            asks, stop = [], book.sets[r.set_i].stop
            for n in counts:
                for skip in actives:
                    level, done, net, more, usual, seen = 0, [], 0.0, 0.0, [], []
                    for x in order:
                        if x.set_i != r.set_i or x.exit_hour >= r.entry_hour:
                            continue
                        had = at[n, skip, x.symbol, x.entry_hour, x.set_i]
                        seen += [x.net * had] if had else []
                        usual, result, was = [*usual, x.net][-15:], x.net * (1 + had), max(0, level - skip)
                        done.append(result)
                        net += result if level else 0.0
                        if level and net > 0:
                            level, done, net, more = 0, [], 0.0, 0.0
                            continue
                        if len(done) == n:
                            if level or sum(done) < 0:
                                net = net if level else sum(done)
                                level = min(6 + skip, level + 1)
                            done = []
                        if max(0, level - skip) > was:
                            more = max(more, -net / (n * sum(u for u in usual if u > 0) / len(usual))) if any(u > 0 for u in usual) else more
                    step = max(0, level - skip)
                    want = 0.0 if not step else more if extra["grow"] == "auto" else 1.5 ** step - 1
                    limit = extra.get("risk", 40) / stop - 1 if extra["grow"] == "auto" else 6
                    capped += want > limit
                    want = min(want, limit)
                    at[n, skip, r.symbol, r.entry_hour, r.set_i] = want
                    seen, deep = seen[-15:], max(deep, step)
                    if want and len(seen) >= 5 and sum(x for x in seen if x > 0) >= 0.5 * -sum(x for x in seen if x < 0):
                        asks.append(want)
            want = sum(asks) / (len(asks) if full else len(counts) * len(actives)) if asks else 0.0
            wrong += abs(want - r.raised) > 1e-9 * max(1, want)
            raised, top = raised + (want > 0), max(top, want)
        rows = book.report()["overall"]
        out.append((wrong, raised, round(top, 2), deep, capped, len(rows), sum(bool(x.get("active")) for x in rows), any(x["steps"] for x in rows)))
    ok = by_hand and all(x[0] == 0 and x[1] > 7 and x[3] == 6 and x[4] > 0 and x[5] == 9 and x[6] == 6 and x[7] for x in out)
    return ok, f"by hand {by_hand} (32 lost orders, {back} won ones to be back); differ, raised, highest, steps, held by the limit, lanes shown, -Active among them, steps shown: {out}"


def relate_asks_for_what_a_win_brings():
    """Owner 2027-01-01 ("Relate with higher vol ratios to bring net positive on win .. also related to SL ranges"): with `usual` the raise is the open loss over what the group's own newest winners brought with one volume, with `risk` an order
    and its raise lose at most so much at the stop, with `full` only the actives that ask share the mean. Every raise of every order again from the processed orders before it."""
    history = {k: [[r[0], *(x * 1.0015 ** n for x in r[1:5]), r[5]] for n, r in enumerate(rows)] for k, rows in _history(6, 1100).items()}
    base = {**CONFIG, "lanes": [[{"n": 0}]], "paths": [], "overall": False}
    out = []
    for usual, risk, full in ((True, 30, True), (True, 30, False), (False, 30, True), (True, 0, True)):
        rule = {"relations": ["set"], "active": [0, 1], "ratio": "back", "most": 8, "last": 12, "atLeast": 0.5, "votes": 1, "usual": usual, "risk": risk, "full": full}
        book, _, closed = _runs({**base, "relate": rule}, history)
        order, at, wrong, raised, held, other = [x for x in closed if x.volume], {}, 0, 0, 0, 0
        for r in sorted(order, key=lambda x: x.entry_hour):
            asks, stop = [], book.sets[r.set_i].stop
            for active in (0, 1):
                losses, net, wins, hours = 0, 0.0, [], {}
                for x in order:
                    if x.set_i != r.set_i or x.exit_hour >= r.entry_hour:
                        continue
                    had = at[active, x.symbol, x.entry_hour, x.set_i]
                    wins += [x.net] if x.net > 0 else []
                    if x.net < 0 or losses:
                        losses, net = losses + (x.net < 0), net + x.net * (1 + had)
                        losses, net = (0, 0.0) if net >= 0 else (losses, net)
                    if had:
                        hours.setdefault(x.exit_hour, []).append(x.net * had)
                wins = wins[-12:]
                bring = sum(wins) / len(wins) if usual and len(wins) >= 5 else stop / 100
                other += bring != stop / 100
                most = min(8, max(0, risk / stop - 1)) if risk else 8
                want = -net / bring if losses > active else 0.0
                held += want > most
                want = at[active, r.symbol, r.entry_hour, r.set_i] = min(most, want)
                means = [sum(v) / len(v) for v in list(hours.values())[-12:]]
                works = len(means) >= 5 and sum(x for x in means if x > 0) >= 0.5 * -sum(x for x in means if x < 0)
                asks.append(want if works else 0.0)
            n = sum(x > 0 for x in asks) if full else 2
            want = sum(asks) / n if n else 0.0
            wrong += abs(want - r.raised) > 1e-9 * max(1, want)
            raised += want > 0
        out.append((wrong, raised, held, other))
    ok = all(x[0] == 0 and x[1] > 20 and x[2] > 5 for x in out) and all((x[3] > 50) == u for x, u in zip(out, (True, True, False, True)))
    return ok, f"differ, raised, held by the limit, read from its own winners: {out}"


def the_open_orders_of_a_group_decide_how_large_the_next_one_is():
    """Owner 2027-01-01 ("perform on losing days"): `majority`. An order against the side most open orders of its group are on opens with a part of its volume; lanes raise only one that goes with them and whose coin holds enough of them;
    DCA adds volume only to those; which orders open, when they end and what their Block adds bring does not change. Every stand again from the orders themselves, and `block.sides` keeps the other side's adds on paper."""
    history = _history(8, 1100, 8)
    base = {**CONFIG, "lanes": [[{"n": 0}]], "overall": {"relations": ["type"], "counts": [1, 2], "raise": ["type"], "auto": False}, "dca": {"sizes": [0.25, 0.5], "auto": {"votes": 0, "atLeast": 0.1, "relations": ["type"]}},
            "block": {"sizes": [0.5, 1], "volume": 1, "auto": {"votes": 0, "ask": "strong", "atLeast": 0.1, "relations": ["type"]}}}
    _, _, without = _runs(base, history)
    book, opened, closed = _runs({**base, "majority": {"against": 0.25, "raise": 0.6, "last": 50, "dca": True}, "block": {**base["block"], "sides": ["short"]}}, history)
    key = lambda r: (r.set_i, r.symbol, r.entry_hour)
    same = [(key(r), r.exit_hour, r.net, [x[:3] for x in r.sizes], [x[:3] for x in r.dca]) for r in without] == [(key(r), r.exit_hour, r.net, [x[:3] for x in r.sizes], [x[:3] for x in r.dca]) for r in closed]
    ends, kind = {key(r): r for r in closed}, lambda o: (book.sets[o.set_i].group, book.sets[o.set_i].side)
    live = [o for o in opened if o.volume]
    wrong, found, seen, dca, adds = 0, {}, [0, 0, 0], [0, 0], [0, 0]
    for hour in sorted({o.entry_hour for o in live}):
        before = [o for o in live if o.entry_hour < hour and (key(o) not in ends or ends[key(o)].exit_hour >= hour)]
        now, line = [o for o in live if o.entry_hour == hour], {}
        for o in now:
            g, side = kind(o)
            mine, others = sum(kind(x) == (g, side) for x in before), sum(kind(x) == (g, -side) for x in before)
            rows = sorted(found.get(g, [])[-50:])
            line = max(1, rows[int(0.6 * (len(rows) - 1))]) if rows else 1
            goes, may = mine > others, mine > others and sum(kind(x) == (g, side) and x.symbol == o.symbol for x in before) >= line
            wrong += (o.goes, o.size, o.may) != (goes, 1.0 if goes else 0.25, may) or not may and abs(o.raised - (o.size - 1)) > 1e-12
            seen = [seen[0] + (not goes), seen[1] + (goes and not may), seen[2] + (o.raised > 0)]
            if key(o) in ends:
                r = ends[key(o)]
                wrong += any(x[3] for x in r.dca) and not goes or any(x[3] for x in r.sizes) and side > 0
                dca, adds = [dca[0] + any(x[3] for x in r.dca), dca[1] + bool(r.dca and not goes)], [adds[0] + any(x[3] for x in r.sizes), adds[1] + bool(r.sizes and side > 0)]
        for o in now:
            found.setdefault(kind(o)[0], []).append(sum(kind(x) == kind(o) and x.symbol == o.symbol for x in before))
    return same and wrong == 0 and min(seen + dca + adds) > 10, f"same orders {same}; wrong {wrong}; against, with but not to be raised, raised {seen}; DCA bought / left on paper {dca}; Block adds of shorts / longs left on paper {adds}"


def a_block_count_is_judged_over_all_its_lanes():
    """Owner 2027-01-01 ("auto eval block counts if worth proceeding by optimal last N pos samples and recalcs samples"): with `judge` "count" the raises of every lane of one block count and -Active in a group are one record, a candle one
    sample; it is worth its volume while its own last N samples earn, and N is chosen anew after so many samples by what each length would have let through. Read again plainly from the samples; and in a book the lanes of a count share it."""
    rnd, wrong, chosen, turns = random.Random(4), 0, set(), 0
    for seed in range(6):
        windows, every, got, rows, n = (5, 10, 40), 15, hb._Joint((5, 10, 40), 15), [], 10
        works = lambda rows, n: len(rows) >= 5 and sum(x for x in rows[-n:] if x > 0) >= -sum(x for x in rows[-n:] if x < 0)
        now = None
        for moment in range(400):
            values = [rnd.gauss(0.2 if (moment // (20 + 15 * seed)) % 2 else -0.2, 1) for _ in range(rnd.randint(1, 4))]
            if now is not None:
                rows.append(now)
                if len(rows) % every == 0:
                    earned = [sum(x for k, x in enumerate(rows) if k >= len(rows) - 60 and works(rows[:k], w)) for w in windows]
                    n = windows[max(range(3), key=lambda k: (round(earned[k], 9), -k))]
                    chosen.add(n)
            for x in values:
                got.push(moment, x, 1.0)
            now = math.fsum(values)
            say = works(rows, n)
            turns += say
            wrong += got.last != n or got.works(1.0) != say
    rule = {"relations": ["type", "set"], "counts": [1, 2], "raise": ["set"], "grow": "auto", "risk": 30, "active": [0, 1], "judge": "count"}
    book, _, closed = _runs({**CONFIG, "lanes": [[{"n": 0}]], "overall": rule}, _history(6, 900))
    of = {}
    for (_, name, _), lanes in book._blocks.items():
        for lane in lanes:
            of.setdefault(id(lane.joint), set()).add((lane.round.n, lane.skip))
    shared = sorted(len(v) for v in of.values()) == [1] * len(of) and len(of) == 4 * len({s.group for s in book.sets if book._blocks and s.group in {k[1] for k in book._joints}})
    alone = _runs({**CONFIG, "lanes": [[{"n": 0}]], "overall": {**rule, "judge": None}}, _history(6, 900))[2]
    raised = [sum(r.raised > 0 for r in rows if r.volume) for rows in (closed, alone)]
    return wrong == 0 and len(chosen) == 3 and 200 < turns < 2200 and shared and raised[0] > 20 and raised[0] != raised[1], f"differ {wrong}, lengths chosen {sorted(chosen)}, worth it {turns} of 2400; one record a count and -Active {shared} ({len(of)}); raised {raised}"


def every_part_and_add_walks_again_from_the_candles():
    """Owner 2027-01-01 ("make sure that all partial orders of each Set are calculated, processed, stacked and handled correctly"): scripts/part_audit.py, which shares no code with the engine, finds every exit, part, Block add with its
    part and DCA add of a whole run again from the candles, to the last digit; and it does see one that is wrong."""
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import part_audit
    config = {**CONFIG, "lanes": [[{"n": 0}]], "trail": {"from": 1, "tightFrom": 2, "tight": 0.5}, "half": {"at": [0.5, 1, 2], "part": 0.2, "add": 0.1, "addPart": 0.9},
              "block": {"sizes": [0.5, 1, 1.5], "volume": 1, "auto": {"votes": 0, "ask": "strong", "atLeast": 0.1, "relations": ["type"]}}, "dca": {"sizes": [0.25, 0.5], "auto": {"votes": 0, "atLeast": 0.1, "relations": ["type"]}}}
    history = _history(12, 1200)
    book, _, closed = _runs(config, history)
    candles = {s: (rows[0][0], [r[1:5] for r in rows]) for s, rows in history.items()}
    orders = part_audit.orders_of(book, closed)
    got = part_audit.walk(config, 0.0012, candles, orders)
    count = [got[k] for k in ("orders", "parts", "blockAdds", "dcaAdds")]
    k = next(i for i, o in enumerate(orders) if o["half"] and o["adds"])
    bad = [{**orders[k], "net": orders[k]["net"] + 1e-6}, {**orders[k], "half": orders[k]["half"][:-1]}, {**orders[k], "adds": orders[k]["adds"][:-1]}, {**orders[k], "exit": orders[k]["exit"] + 1}]
    sees = [bool(part_audit.walk(config, 0.0012, candles, [o])["differing"]) for o in bad]
    return not got["differing"] and min(count) > 100 and all(sees), f"orders, parts, Block adds, DCA adds {count}; differing {({k: len(v) for k, v in got['differing'].items()})}; a wrong one is seen {sees}"


def the_parts_of_an_order_are_together_the_order():
    """The quantities live: every part was rounded to a lot, and lifted to the venue's smallest order, on its own, so the parts of one order came to more than the order. They are shared out of the order rounded once: together exactly
    it, none under the smallest order, each as near to its share as whole lots allow. And through the trader: what the venue holds is the order."""
    rnd, wrong, whole = random.Random(3), 0, 0
    for _ in range(4000):
        volumes, least = [rnd.choice((0.2, 0.1, 0.9, 0.4, rnd.random())) * rnd.choice((1, 3.7)) for _ in range(rnd.randint(1, 5))], rnd.randint(1, 6)
        lots = rnd.randint(least, 60)
        got = hl.portions(volumes, lots, least)
        wrong += sum(got) != lots or any(0 < x < least for x in got)
        if all(got) and least == 1:
            whole += 1
            wrong += any(abs(x - lots * v / sum(volumes)) > 1.0 + 1e-9 for x, v in zip(got, volumes))
    hand = [hl.portions([0.2, 0.2, 0.2, 0.4], n, 1) for n in (1, 3, 5, 10)], hl.portions([0.9, 0.1], 5, 2), hl.portions([0.2, 0.2, 0.2, 0.4], 7, 3)

    def opened(volume, half):
        p, _ = _pulse(HedgeVenue(), (1,))
        p.contracts[SYM] = pt.Contract(SYM, 0.02, 0.02, 2, 2, 0.1, 150)      # one volume is one lot
        hour = 500000
        book = p.hours.book = hb.HourBook({"enabled": True, **({"half": {"at": [0.5, 1, 2], "part": 0.2}} if half else {})})
        p.hours.ready = True
        book.bars[SYM], book.last[SYM], book.hour = tuple([100.0] for _ in range(4)) + ([1.0],), hour, hour
        parts = [(0.2, 0.5), (0.2, 1.0), (0.2, 2.0), (0.4, 0.0)] if half else [(1.0, 0.0)]
        rows = [hl.Bundle(hl.bundle_id(1, 3.0, hour, out=3.0 * at), SYM, 1, 3.0, hb.hold_of(3.0), hour, ("a",), volume=v * volume) for v, at in parts]
        p.hours.due = {(b.symbol, b.set_id): b for b in rows}
        for conf, s, d, why, sid in p.hour_candidates((hour + 1) * 3600 + 20).values():
            p.place(s, d, why, conf, sid)
        return round(sum(x.qty for x in p.open.values()), 9), len(p.open)
    live = [[_isolated(lambda: opened(volume, half)) for half in (False, True)] for volume in (1, 3, 7, 23)]
    return wrong == 0 and whole > 200 and hand == ([[0, 0, 1, 0], [1, 0, 1, 1], [1, 1, 1, 2], [2, 2, 2, 4]], [5, 0], [0, 3, 0, 4]) and all(a[0] == b[0] for a, b in live) and live[-1][1][1] == 4, f"wrong {wrong}; by hand {hand}; whole and in parts at the venue {live}"


def every_shipped_setting_takes_effect():
    """Owner 2027-01-01 ("make sure that all changes do take effect"): each setting of every book the demo ships is changed on its own, and the rules the engine runs by must change with it. One nobody reads - a typing error, a value out of
    its bounds, a key of another book - would be a setting that only looks set. And the live trader gets the same books: nothing is lost between the overlay and the one it steps."""
    import hour_live
    with open(os.path.join(ROOT, "server", "pulse", "overlay-bingx-x02.json")) as f:
        shipped = json.load(f)["hourSets"]
    quiet = {("60", "signalsOff"): "an empty list", ("60", "groups.signals.carry"): "the whole book carries already", ("30", "tradeSteps"): "the book is on paper", ("30", "days"): "read by the live part", ("1", "days"): "read by the live part"}

    def rules(config):
        return repr(vars(hb.HourBook(config, 0.0012)))

    def settings(x, at=()):
        for k, v in x.items():
            if isinstance(v, dict) and v:
                yield from settings(v, at + (k,))
            else:
                yield at + (k,), v

    def number(v):
        for x in (v.values() if isinstance(v, dict) else v) if isinstance(v, (list, dict)) else ():
            got = number(x)
            if got:
                return got
        return v if type(v) is int and v > 1 else None

    def otherwise(v):
        if isinstance(v, bool):
            return [not v]
        if isinstance(v, (int, float)):
            return [v + 1, v * 2, v / 2, v - 1]
        if isinstance(v, list):
            first = number(v)
            return [v[:-1], v[1:], ["type"], [1], [[{"n": 4, "below": 1.0}]], [[[{"n": 4, "below": 1.0}]]], *([json.loads(json.dumps(v).replace(str(first), str(first + 1)))] if first else [])]
        return ["strong", "weak", "least", "exec", "real", 0.5, "type", "set+symbol"]

    def changed(config, path, *value):
        config = at = json.loads(json.dumps(config))
        for k in path[:-1]:
            at = at[k]
        if value:
            at[path[-1]] = value[0]
        else:
            del at[path[-1]]
        return config
    books = {"60": {**{k: v for k, v in shipped.items() if k != "frames"}, "enabled": True}, **{str(f["tf"]): {**f, "enabled": True} for f in shipped["frames"]}}
    dead, tried = [], 0
    for name, config in books.items():
        want = rules(config)
        for path, v in settings(config):
            tried += 1
            if (name, ".".join(path)) not in quiet and all(rules(x) == want for x in (changed(config, path), *(changed(config, path, y) for y in otherwise(v)))):
                dead.append((name, ".".join(path)))
    typo = {**books["60"], "overal": {"levels": 3}}                    # the check itself: a key nobody reads is found
    found = rules(typo) == rules(books["60"])
    live = hour_live.for_account(shipped, 1000.0, {}) == shipped
    return not dead and tried > 200 and found and live, f"{tried} settings of {len(books)} books changed one by one, without effect: {dead}; a key nobody reads is found {found}; the live trader gets them as written {live}"


def shared_beginnings_count_as_each_path_alone():
    """Paths that begin with the same stages share windows and tapes: every tape again from the orders, and a Set on paper never gets into the last one, whatever a longer path beside it says."""
    history = _history(5, 2200)
    first, second, third = [{"n": 4, "below": 1.0}], [{"n": 6, "below": 1.0, "by": "symbol+side"}], [{"n": 3, "atLeast": 0.5}]
    one = {**CONFIG, "lanes": [first, second], "paths": [[first], [first, second, third], [first, third]], "overall": False}
    quiet = hb.HourBook({**one, "enabled": True}).sets[0].pack
    book, _, closed = _runs({**one, "paperOnly": [quiet]}, history)
    tapes, lengths = book._totals, [len(p) for p in book.paths]
    alone = [_runs({**one, "lanes": path, "paths": [], "paperOnly": [quiet]}, history)[0]._totals for path in ([first, second], [first], [first, second, third], [first, third])]
    order = [[list(p) for p in ([first, second], [first], [first, second, third], [first, third])].index([[{"n": w[0], ("below" if w[2] else "atLeast"): w[1], **({"by": w[5]} if len(w) > 5 and w[5] != "set" else {})} for w in stage] for stage in path]) for path in book.paths]
    near = lambda a, b: a[0] == b[0] and abs(a[1] - b[1]) < 1e-9 and abs(a[2] - b[2]) < 1e-9
    wrong = sum(not near(x, y) for i in range(len(book.sets)) for k, at in enumerate(order) for x, y in zip(tapes[i][k], alone[at][i][0]))
    paper = [i for i, x in enumerate(book.sets) if x.pack == quiet]
    reached = sum(tapes[i][k][n - 1][0] for i in paper for k, n in enumerate(lengths) if n > 1)
    last = sum(tapes[i][k][-1][0] for i in paper for k in range(len(lengths)))
    idle, _, judged = _runs({**one, "paper": True}, history)          # a whole book on paper: every order is judged as before, none opens
    still = all(idle.paper) and len(judged) == len(closed)
    none = sum(x[-1][0] for tape in idle._totals for x in tape)
    return wrong == 0 and last == 0 and reached > 20 and len(set(order)) == 4 and still and none == 0, f"{len(closed)} orders, 4 paths, {wrong} tapes differ from the path alone; on paper {reached} orders at the stage before, {last} in the last; the whole book on paper {len(judged)} judged, {none} opened"


def block_sizes_run_only_where_they_work():
    """Owner 2026-12-30 (Block for every size and relation, only performing ones run): each size x relation follows what that add would have brought every order; the volume of every add again
    from the results before it, one per hour, and an add never risks more than its order. Following alone changes no order."""
    history, rnd = _history(3, 1500), random.Random(9)
    for rows in history.values():                                         # wicks: a candle that ran far and closed beyond the stop it had just moved gets no add
        for r in rows:
            k = rnd.choice((0, 0, 0, 0, 0, 0, 0, 1, 2))
            r[2], r[3] = r[2] * (1.05 if k == 1 else 1), r[3] * (0.95 if k == 2 else 1)
    names = {"overall": lambda s, r: 0, "type": lambda s, r: (s.group, s.side), "indication": lambda s, r: (s.signal, s.side), "symbol": lambda s, r: (r.symbol, s.side),
             "step": lambda s, r: (s.step, s.stop, s.side), "set": lambda s, r: r.set_i}
    base, sizes = {**CONFIG, "lanes": [[{"n": 0}]], "paths": [], "overall": False}, [0.5, 1, 1.5]
    good, made, held, seen = True, 0, 0, 0
    for auto in ({"last": 8, "ask": "weak"}, {"last": 6, "ask": "strong", "atLeast": 1.2, "votes": 3}):
        book, _, closed = _runs({**base, "block": {"auto": auto, "sizes": sizes}}, history)
        plain = _runs({**base, "block": False}, history)[2]
        good &= [r[:7] for r in closed] == [r[:7] for r in plain]
        at = {x: {r[0]: r for r in rows} for x, rows in history.items()}
        for r in closed:
            s, want, best = book.sets[r.set_i], [], 0.0
            e = at[r.symbol][r.entry_hour][4]
            for hour in range(r.entry_hour + 1, r.exit_hour):
                _, _, h, l, c, _ = at[r.symbol][hour]
                best = max(best, h / e - 1 if s.side > 0 else 1 - l / e)
                while len(want) < 3 and s.side * (c / e - 1) >= sizes[len(want)] * s.stop / 100 and s.side * (c / e - 1) > best - s.stop / 100:
                    want.append((sizes[len(want)], hour, s.side * (e * (1 + s.side * (r.net + 0.0012)) / c - 1) - 0.0012))
            good &= len(want) == len(r.sizes) and all(a == b and abs(x - y) < 1e-12 and h == g for (a, h, x), (b, g, y, _) in zip(want, r.sizes))
            seen += len(want)
        for r in closed[::3]:
            for k, (size, hour, _, much) in enumerate(r.sizes):
                votes = 0
                for key in names.values():
                    me, hours = key(book.sets[r.set_i], r), {}
                    for x in closed:
                        if x.exit_hour < hour and len(x.sizes) > k and key(book.sets[x.set_i], x) == me:
                            hours.setdefault(x.exit_hour, []).append(x.sizes[k][2])
                    means = [sum(v) / len(v) for _, v in sorted(hours.items())][-auto["last"]:]
                    enough = sum(x for x in means if x > 0) >= auto.get("atLeast", 1.0) * -sum(x for x in means if x < 0)
                    votes += len(means) >= 5 and enough != (auto["ask"] == "weak")
                share = float(votes >= 3) if "votes" in auto else votes / 6
                good &= abs(much - share / (1 + size)) < 1e-12
                made += much > 0
                held += much == 0
        done = [net * much for r in closed for _, _, net, much in r.sizes if much]
        good &= book.report()["block"]["adds"] == len(done) and abs(book.added[1] - book.added[2] - sum(done)) < 1e-9
    absent = [hb.sizes_of(x) for x in (None, True, False, {"at": 2}, {"auto": False}, {"enabled": False, "auto": True})]
    return bool(good) and made > 20 and held > 20 and not any(absent) and hb.HourBook({**base, "block": {"auto": True}, "agree": 5}).sizes is None, f"{seen} sizes reached, {made} made and {held} held back of those read again; {bool(good)}"


def real_reads_results_after_block_and_relate():
    """Owner 2026-12-31: the PF Real asks for is that of the orders with what Block and Relate made of them. Every order against a plain reading of the last n such results of its scope; both
    strategies work on the orders a shut window leaves on paper (Relate with the deficit of the orders that opened: one on paper lost nothing), no add of such an order is ever handed to the trader, and Base never takes the key."""
    history = _history(3, 1300)
    first = [{"n": 5, "atLeast": 0.6, "by": "side"}]
    rule = {"sizes": [0.25, 0.5], "auto": {"last": 5, "votes": 1}}
    base = {**CONFIG, "volumes": [5], "steps": [5, 10], "slRatios": [0.5, 2], "paths": [], "overall": False, "block": rule,
            "relate": {"relations": ["symbol", "set"], "active": [0], "ratio": "back", "most": 4, "last": 8, "votes": 1}}
    good, seen, differ = True, [], 0
    for by, key in (("side", lambda s, r: (s.step > 0, s.side)), ("step+side", lambda s, r: (s.step, s.side)), ("set", lambda s, r: r.set_i)):      # fixed targets are a group of their own
        n = 6 if by == "set" else 12
        chain = [first, [{"n": n, "atLeast": 1.0, "by": by, "after": True}]]
        book, handed = hb.HourBook({**base, "lanes": chain}), []
        hours = sorted({r[0] for rows in history.values() for r in rows})
        at, closed = {s: {r[0]: r[1:6] for r in rows} for s, rows in history.items()}, []
        for h in hours:
            closed += book.step(h, {s: at[s][h] for s in at if h in at[s]})[1]
            handed += [row for row, _, _ in book.sized_adds]
        good &= all(row.volume for row in handed) and bool(handed)
        plain = lambda r: r.net * (1 + r.raised) + sum(x * much for _, _, x, much in r.sizes)
        tapes, opens, order = {}, {}, sorted(range(len(closed)), key=lambda k: closed[k].entry_hour)
        done = 0
        for k in order:
            r = closed[k]
            while done < len(closed) and closed[done].exit_hour < r.entry_hour:      # booked in the order they closed
                x = closed[done]
                done += 1
                if x.stage >= 1:
                    tapes.setdefault(key(book.sets[x.set_i], x), []).append(plain(x))
            row = tapes.get(key(book.sets[r.set_i], r), [])[-n:]
            up, down = sum(x for x in row if x > 0), -sum(x for x in row if x < 0)
            want = r.stage >= 1 and len(row) == n and up >= down and up > 0
            differ += bool(want) != bool(r.volume)
        paper = [r for r in closed if r.stage == 1]
        seen.append((sum(r.volume > 0 for r in closed), sum(r.raised > 0 for r in paper), sum(any(x[3] for x in r.sizes) for r in paper)))
        other = _runs({**base, "lanes": [first, [{"n": n, "atLeast": 1.0, "by": by}]]}, history)[2]
        good &= {(r.symbol, r.set_i, r.entry_hour, r.net) for r in other} == {(r.symbol, r.set_i, r.entry_hour, r.net) for r in closed} and any(a.volume != b.volume for a, b in zip(other, closed))
        good &= not any(r.raised or any(x[3] for x in r.sizes) for r in other if not r.volume)
    never = hb.lanes_of([[{"n": 5, "after": True}], [{"n": 5, "after": True}, {"n": 5}]]) == (((5, 1.0, False),), ((5, 1.0, False, 0, 1, "set", True), (5, 1.0, False)))
    return bool(good) and never and not differ and all(min(x[0], x[2]) > 5 for x in seen) and sum(x[1] for x in seen) > 0, f"(opened, raised on paper, added on paper) {seen}; {differ} orders differ from the plain reading, Base takes no such window {never}"


def relate_goes_back_to_net_positive():
    """Owner 2026-12-30 (Relate -Overall for every relation and +Active beside it): what every procedure asks for again from the orders closed before: as much as brings its open deficit back with one
    target, the first `active` losses raise nothing; only procedures whose raised part earned are opened, `raise` false changes no volume. `runs`: only while the
    group's longest run of losses is in the band of its active; `byStop`: fewer volumes the wider the stop is against the target."""
    history = _history(3, 1500)
    base = {**CONFIG, "lanes": [[{"n": 0}]], "paths": [], "overall": False, "block": False}
    every = names = {"overall": lambda s, r: 0, "symbol": lambda s, r: (r.symbol, s.side), "set": lambda s, r: r.set_i}
    banded, wide, largest = 0, 0, 0.0
    good, raised, held, asked = True, 0, 0, 0
    for rule in ({"relations": list(names), "active": [0, 2], "ratio": "back", "most": 1.5, "last": 8}, {"relations": list(names), "active": [1], "ratio": 0.5, "steps": 3, "last": 8, "ask": "weak", "votes": 2},
                 {"relations": ["symbol", "set"], "active": [0, 1], "ratio": "back", "most": 6, "byStop": True, "runs": [[0, 2], [2, 4]], "last": 8, "ask": "weak", "votes": 1}):
        names = {k: v for k, v in every.items() if k in rule["relations"]}
        if "runs" in rule:                                                  # fixed targets too: their stops are wider than the target
            base, history = {**base, "volumes": [5], "steps": [5, 10], "slRatios": [0.5, 2]}, _history(3, 1250)
        book, _, closed = _runs({**base, "relate": rule}, history)
        plain = _runs(base, history)[2]
        paper = _runs({**base, "relate": {**rule, "raise": False}}, history)
        good &= [r[:10] for r in closed] == [r[:10] for r in plain] and not any(r.raised for r in paper[2]) and [x[0] for x in paper[0].backed] == [x[0] for x in book.backed]
        want = {}
        for r in sorted(closed, key=lambda x: x.entry_hour):
            s = book.sets[r.set_i]
            each = []
            for name, key in names.items():
                part, fits = [], []
                for active, (low, high) in zip(rule["active"], rule.get("runs") or [(0, 99)] * 3):
                    losses, net, hours, row = 0, 0.0, {}, []
                    for x in closed:
                        if x.exit_hour >= r.entry_hour or key(book.sets[x.set_i], x) != key(s, r):
                            continue
                        more = want[name, active, x.symbol, x.set_i, x.entry_hour]
                        row.append("x" if x.net < 0 else " ")
                        if x.net < 0:
                            losses, net = losses + 1, net + x.net * (1 + more)
                        elif losses:
                            net += x.net * (1 + more)
                            if net >= 0:
                                losses, net = 0, 0.0
                        if more:
                            hours.setdefault(x.exit_hour, []).append(x.net * more)
                    n = losses - active
                    most = rule.get("most", 1.0) if not rule.get("byStop") else max(1.0, rule["most"] * min(1.0, (s.step * 0.1 or s.stop) / s.stop))
                    wide += most < rule.get("most", 1.0)
                    more = 0.0 if n <= 0 else min(most, 0.5 * min(3, n) if rule["ratio"] == 0.5 else -net / ((s.step * 0.1 or s.stop) / 100))
                    want[name, active, r.symbol, r.set_i, r.entry_hour] = more
                    means = [sum(v) / len(v) for _, v in sorted(hours.items())][-8:]
                    enough = sum(x for x in means if x > 0) >= -sum(x for x in means if x < 0)
                    part.append(more if len(means) >= 5 and enough != (rule.get("ask") == "weak") else 0.0)
                    asked += more > 0
                    held += more > 0 and not part[-1]
                    fits.append(low <= max(map(len, "".join(row[-20:]).split()), default=0) <= high)
                banded += not all(fits)
                each.append(sum(x for x, y in zip(part, fits) if y) / max(1, sum(fits)))
            count = sum(x > 0 for x in each)
            now = sum(each) / (count if "votes" in rule else len(names)) if count >= rule.get("votes", 1) else 0.0
            good &= abs(now - r.raised) < 1e-9
            raised += now > 0
            largest = max(largest, now)
    keeps = hb.relate_of({"relations": ["set"]}) is None and hb.back_of({"by": "set"}) is None and hb.back_of(None) is None and hb.back_of({"relations": ["set"], "active": [0], "runs": [[0, 2], [3, 4]]})[10] is None
    return bool(good) and keeps and raised > 20 and held > 20 and banded > 20 and wide > 20 and largest > 1.5, f"{banded} bands not met, {wide} wide stops, at most {largest:.1f} on top; {len(closed)} orders, {asked} asked, {held} of them held back, {raised} orders raised; {bool(good)}"


def every_block_size_is_a_position_of_its_own():
    """Live: every Auto size opens as its own position with its procedures' volume, a part of one included; the id says the size and keeps stop, target and hold of its orders."""
    history, folder = _history(3, 1500), tempfile.mkdtemp()
    book = hb.HourBook({**CONFIG, "enabled": True, "lanes": [[{"n": 0}]], "paths": [], "overall": False, "block": {"auto": {"last": 8, "ask": "weak"}, "sizes": [0.5, 1, 1.5]}})
    frame = hl.HourLive(folder, lambda batch: [])
    frame.book, wrong, seen, parts = book, 0, 0, 0
    at = {}
    for x, rows in history.items():
        for r in rows:
            at.setdefault(r[0], {})[x] = r[1:]
    for hour in sorted(at):
        book.step(hour, at[hour])
        want = {}
        for row, size, much in book.sized_adds:
            s = book.sets[row.set_i]
            key = (row.symbol, s.side, s.stop, row.entry_hour, size)
            want[key] = want.get(key, 0.0) + much * row.volume
        got = {}
        for b in frame.add_bundles():
            p = hl.parse(b.set_id)
            got[b.symbol, p.side, p.stop, p.hour, float(re.search(r"b([0-9.]+):@", b.set_id).group(1))] = b.volume
            wrong += not p.add or not hl.is_add(b.set_id) or p.hold != b.hold
            frame.due = {(b.symbol, b.set_id): b}
            wrong += abs(frame.volume_of(b.symbol, b.set_id) - max(0.05, b.volume)) > 1e-12
            parts += b.volume < 1
        wrong += got.keys() != want.keys() or any(abs(got[k] - want[k]) > 1e-9 for k in want)
        seen += len(got)
    old = hl.parse(hl.bundle_id(1, 5.0, 77, True))
    return wrong == 0 and seen > 20 and parts > 5 and old.add and old.hour == 77, f"{seen} positions of Block sizes, {parts} with a part of a volume, {wrong} differ"


def even_volumes_lift_good_configs_with_few_orders():
    """Owner 2026-12-26: a configuration that earns but has fewer orders than the average one opens with more volume, so that it weighs the same; every volume again from the orders before it."""
    history = {k: [[r[0], *(x * 1.0015 ** n for x in r[1:5]), r[5]] for n, r in enumerate(rows)] for k, rows in _history(5, 900).items()}
    base, wrong, raised, held = {**CONFIG, "lanes": [[{"n": 0}]], "paths": [[[{"n": 4, "below": 1.0}]]], "overall": False}, 0, 0, 0
    for rule in ({"last": 20, "atLeast": 1.1, "most": 3, "days": 1}, {"by": "symbol+side", "most": 5, "days": 10}):
        book, _, closed = _runs({**base, "even": rule}, history)
        plain = _runs(base, history)[2]
        wrong += [(r.symbol, r.set_i, r.entry_hour, r.net) for r in closed] != [(r.symbol, r.set_i, r.entry_hour, r.net) for r in plain] or any(r.raised for r in plain)
        key = lambda r: (r.symbol if "by" in rule else (book.sets[r.set_i].signal, book.sets[r.set_i].stop), book.sets[r.set_i].side)
        for r in closed:
            past = [x for x in closed if x.exit_hour < r.entry_hour]
            nets = [x.net * x.volume for x in past if key(x) == key(r)][-rule.get("last", 100):]
            newest = max((x.exit_hour for x in past), default=0)
            days = [key(x) for x in past if x.exit_hour >= newest - rule["days"] * 24 for _ in range(x.volume)]
            want = 1.0
            if len(nets) >= 5 and sum(x for x in nets if x > 0) >= 1.1 * -sum(x for x in nets if x < 0):
                want = min(rule["most"], max(1.0, len(days) / max(1, len(set(days))) / max(1, days.count(key(r)))))
            else:
                held += len(nets) >= 5
            wrong += abs(want - 1 - r.raised) > 1e-9
            raised += r.raised > 0
    return wrong == 0 and raised > 20 and held > 20, f"{len(closed)} orders, {wrong} differ, {raised} raised, {held} without the PF at one volume"


def many_windows_at_once_equal_each_alone():
    """The Auto candidates share their sums; after every result each of them must say what the plain window says, and a kept bank goes on the same."""
    rng = random.Random(5)
    lanes = [(n, bound, below, pause, follow) for n in (0, 1, 3, 5, 12) for bound, below in ((1.0, True), (1.2, False), (0.8, False)) for pause, follow in ((0, 1), (4, 1), (0, 3), (2, 5))]
    bank, plain, wrong, seen = hb._Bank(hb._Bank.plan(list(enumerate(lanes)))), [hb._Lane(*x) for x in lanes], 0, 0
    for t in range(3000):
        net = rng.choice((0.0, 0.01, -0.01, rng.uniform(-0.03, 0.031)))
        bank.push(net)
        for lane in plain:
            lane.push(net)
        wrong += bank.open != sum(1 << j for j, lane in enumerate(plain) if lane.open)
        seen += bin(bank.open).count("1")
        if t == 1500:
            bank = pickle.loads(pickle.dumps(bank, 5))
    return wrong == 0 and 0.2 < seen / 3000 / len(lanes) < 0.8, f"{len(lanes)} windows, 3000 results, {wrong} times different, {seen / 3000:.1f} open on average"


def auto_lanes_are_chosen_by_earlier_days():
    """Owner 2026-12-26: Base makes lanes of its own, Pause and Next included. Which windows are lanes on a day, and which orders open by them, from nothing: the windows judged one by one on the
    group's own orders, the choice from the results of the days before; the paths beside it stay the same."""
    history = {k: [[r[0], *(x * 1.0015 ** n for x in r[1:5]), r[5]] for n, r in enumerate(rows)] for k, rows in _history(5, 1100).items()}
    grid = [{"n": 4, "below": 1.0, "by": "side"}, {"n": 6, "atLeast": 1.2, "by": "symbol", "pause": 3, "next": 4}, {"n": 5, "atLeast": 1.0, "by": "signal+side", "next": 3}, {"n": 3, "below": 1.0, "by": "symbol+side", "pause": 2}]
    base = {**CONFIG, "lanes": [[{"n": 6, "below": 1.0}]], "paths": [], "overall": False}
    rule = {"days": 6, "best": 2, "atLeast": 1.0, "grid": grid, "then": [[{"n": 3, "below": 1.0, "by": "all"}]]}
    book, opened, closed = _runs({**base, "auto": rule}, history)
    plain = _runs(base, history)[2]
    key = {"side": lambda s, r: s.side, "symbol": lambda s, r: r.symbol, "signal+side": lambda s, r: (s.signal, s.side), "symbol+side": lambda s, r: (r.symbol, s.side)}
    side = lambda r: book.sets[r.set_i].side
    let, passed, wrong, used = {}, {}, 0, 0
    of = {(o.symbol, o.set_i, o.entry_hour): o for o in opened}
    for r in sorted(closed, key=lambda x: x.entry_hour):
        me, past = (r.symbol, r.set_i, r.entry_hour), [x for x in closed if x.exit_hour < r.entry_hour]
        let[me] = [_open_now([x.net for x in past if key[w["by"]](book.sets[x.set_i], x) == key[w["by"]](book.sets[r.set_i], r)], w) for w in grid]
        day, good = r.entry_hour // 24, []
        for j in range(len(grid)):
            rows = [(x.exit_hour // 24, x.net) for x in closed if day - 6 <= x.exit_hour // 24 < day and side(x) == side(r) and let[x.symbol, x.set_i, x.entry_hour][j]]
            halves = [[n for d, n in rows if (d < day - 3) is early] for early in (True, False)]
            sums = [(sum(n for n in h if n > 0), -sum(n for n in h if n <= 0)) for h in halves]
            if len(rows) >= 20 and all(g >= l for g, l in sums):
                good.append((-(sums[0][0] + sums[1][0]) / max(sums[0][1] + sums[1][1], 1e-6), j))
        level = 1 if any(let[me][j] for _, j in sorted(good)[:2]) else 0
        if level:
            level += _open_now([x.net for x in past if passed[x.symbol, x.set_i, x.entry_hour] >= 1], rule["then"][0][0])
        passed[me] = level
        wrong += of[me].levels[1] != level or r.volume != (r.stage >= 1) + (level == 2)
        used += level == 2
    same = [(r.symbol, r.set_i, r.entry_hour, r.net, r.stage) for r in closed] == [(r.symbol, r.set_i, r.entry_hour, r.net, r.stage) for r in plain]
    loud = {**base, "lanes": [[{"n": 3, "below": 1.0, "by": "symbol"}]], "overall": {"levels": 2, "raise": ["type"], "auto": False}, "relate": {"by": "set"}}
    with_auto, without = ({(r.symbol, r.set_i, r.entry_hour): r for r in _runs({**loud, **more}, history)[2]} for more in ({"auto": rule}, {}))
    beside = all(r.raised == (without[k].raised if without[k].volume else 0.0) for k, r in with_auto.items())
    alone = sum(1 for k, r in with_auto.items() if r.volume and not without[k].volume)
    same = same and beside and alone > 20 and any(r.raised for r in without.values())
    names = [x for rows in book.report()["auto"].values() for x in rows]
    return wrong == 0 and same and used > 20 and names and len(hb.auto_of({})[0][0]) == 160, f"{len(closed)} orders, {wrong} differ, {used} opened by auto lanes, the other path the same {same}, lanes now {names}"


def block_rounds_follow_the_rule():
    """The volume of every Exec order again from the results before it: blocks of n of its group, after a losing one one level more per block until the group is net positive, then one volume again;
    the evidence is the stage that was asked for, and no order enters or leaves by it."""
    history, wrong, seen = _history(5, 1300), 0, set()
    base = {**CONFIG, "lanes": [[{"n": 6, "below": 1.0}]]}
    plain = _runs(base, history)[2]
    for stage, need in (("base", 0), ("main", 1), ("exec", 1)):
        rule = {"by": "stop+side", "n": 4, "levels": 3, **({"from": stage} if stage != "exec" else {})}
        book, _, closed = _runs({**base, "rounds": [rule]}, history)
        same = [(r.symbol, r.set_i, r.entry_hour, r.net) for r in closed] == [(r.symbol, r.set_i, r.entry_hour, r.net) for r in plain]
        for r in closed:
            me = _scope("stop+side", book.sets[r.set_i], r)
            level, count, total, since = 0, 0, 0.0, 0.0
            for x in closed:
                if x.exit_hour < r.entry_hour and x.stage >= need and _scope("stop+side", book.sets[x.set_i], x) == me:
                    total, count, since = total + x.net, count + 1, since + x.net if level else 0.0
                    if level and since > 0:
                        level, count, total = 0, 0, 0.0
                    elif count == 4:
                        if level:
                            level = min(3, level + 1)
                        elif total < 0:
                            since, level = total, 1
                        count, total = 0, 0.0
            wrong += r.volume != (1 + level if r.stage else 0)
            seen.add(r.volume)
        wrong += not same
    odd = hb.rounds_of([{"by": "x", "n": 3}, {"by": "all", "n": 0}, {"by": "all", "n": 5, "levels": 12}, {"by": "side", "n": 4, "steps": 3}, {"by": "side", "n": 2, "enabled": False}])
    return wrong == 0 and seen == {0, 1, 2, 3, 4} and odd == (("all", 5, 1, "exec"), ("side", 4, 2, "exec")), f"{wrong} differ, volumes {sorted(seen)}, unreadable entries {odd}"


def block_counts_run_in_steps():
    """Owner 2027-01-01: block counts 1 - 12, each a lane of its own; count 4 with 3 steps is 4, 4, 4 = 12 orders, each block over the one before, the last volume held until the lane is net positive."""
    def walk(nets, n, top):
        got, out = hb._Round(n, top), []
        for x in nets:
            out.append(got.level)
            got.push(x)
        return out
    worked = walk([-1, -1, 1, -1, 1, 1, -1, -1, -1, -1, 1, -1, 1, -1, 1, 1, 1, 1, 1, -1], 4, 2)       # -2 | 0, one step more though it did not lose | -2, the last | +2, held: net -2 | the third win makes it +1: one volume
    want = [0] * 4 + [1] * 4 + [2] * 11 + [0]
    zero = walk([-1, 1, 1, -1], 1, 2)                                  # exactly zero is not net positive
    fine = walk([1, -1, 1, 1, -3, 1], 2, 3)                            # a block that did not lose starts nothing
    asks = [hb.overall_of(x) for x in (True, {"steps": 4}, {"levels": 1}, {"steps": 1}, {"counts": [4, 9], "steps": 12})]
    parts = [(a[1], a[4]) for a in asks] == [(tuple(range(1, 13)), 2), (tuple(range(1, 13)), 3), (tuple(range(1, 13)), 1), (tuple(range(1, 13)), 2), ((4, 9), 11)]
    book = _runs({**CONFIG, "lanes": [[{"n": 0}]], "paths": [], "overall": {"auto": False}}, _history(5, 900))[0]
    lanes, most = {(name, x.round.n) for (_, name, _), mine in book._blocks.items() for x in mine}, max(x.round.level for mine in book._blocks.values() for x in mine)
    return worked == want and zero == [0, 1, 2, 0] and fine == [0] * 6 and parts and len(lanes) == 12 * len(hb.overall_of(True)[0]) and most == 2, f"{worked}, at zero {zero}, no loss {fine}, readings {parts}, {len(lanes)} lanes, highest step {most}"


def steps_and_frames_follow_the_rule():
    """Fixed targets: TP step x 0.1 % plus the cost, a stop that stands still, on candles of five minutes; against the shock is the same entry the other way round."""
    cost, history = 0.0012, _history(6, 2600, 4)
    cfg = {"enabled": True, "tf": 5, "volumes": [3], "stops": [], "steps": [1, 8, 35], "slRatios": [1, 2], "modes": ["follow", "fade"], "lanes": CONFIG["lanes"], "block": False}
    book, _, closed = _runs(cfg, history)
    at, wrong, reasons = {s: {r[0]: r for r in rows} for s, rows in history.items()}, 0, {}
    for r in closed:
        s, e = book.sets[r.set_i], at[r.symbol][r.entry_hour][4]
        goal = s.step / 1000 + cost
        stop, got = max(goal * s.ratio, 2 * cost), None
        for hour in range(r.entry_hour + 1, r.entry_hour + 241):
            _, o, h, l, c, _ = at[r.symbol][hour]
            low, high = (l / e - 1, h / e - 1) if s.side > 0 else (1 - h / e, 1 - l / e)
            got = (min(-stop, s.side * (o / e - 1)), "sl") if low <= -stop else (goal, "tp") if high >= goal else (s.side * (c / e - 1), "time") if hour - r.entry_hour >= 240 else None
            if got:
                break
        reasons[r.reason] = reasons.get(r.reason, 0) + 1
        wrong += got is None or hour != r.exit_hour or got[1] != r.reason or abs(got[0] - cost - r.net) > 2e-6
    follow, fade = ({(r.symbol, r.entry_hour, book.sets[r.set_i].signal, d * book.sets[r.set_i].side) for r in closed if book.sets[r.set_i].fade == f} for f, d in ((False, 1), (True, -1)))
    names = {s.id.split(":", 2)[2] for s in book.sets}
    apart = len({s.id for s in book.sets}) == len(book.sets) and names == {f"5m:v3:st{n}r{r}" for n in (1, 8, 35) for r in (1, 2)}
    return wrong == 0 and reasons.get("tp", 0) > 100 and reasons.get("sl", 0) > 100 and len(follow & fade) > 50 and apart, f"{len(closed)} orders {reasons}, {wrong} differ; {len(follow & fade)} entries taken both ways, ids {apart}"


def exits_follow_the_rule():
    """Every order walked again on its candles: the stop as it stood before the candle first (a gap fills at the open), then target, then time, then the stop trails."""
    history = _history(2)
    rnd = random.Random(9)
    for rows in history.values():                                         # every tenth candle opens away from the close before it, some beyond a stop
        for r in rows[1:]:
            if rnd.random() < 0.1:
                r[1] *= math.exp(rnd.gauss(0, 0.05))
                r[2], r[3] = max(r[2], r[1]), min(r[3], r[1])
    book, _, closed = _runs(history=history)
    at = {s: {r[0]: r for r in rows} for s, rows in history.items()}
    wrong, reasons = 0, {}
    for r in closed:
        s, e = book.sets[r.set_i], at[r.symbol][r.entry_hour][4]
        level, got = -s.stop / 100, None
        for hour in range(r.entry_hour + 1, r.exit_hour + 1):
            _, o, h, l, c, _ = at[r.symbol][hour]
            low, high = (l / e - 1, h / e - 1) if s.side > 0 else (1 - h / e, 1 - l / e)
            goal = 1.0 if s.side > 0 else 0.5
            if low <= level:
                got = hour, min(level, s.side * (o / e - 1)), "sl"
            elif high >= goal:
                got = hour, goal, "tp"
            elif hour - r.entry_hour >= s.hold:
                got = hour, s.side * (c / e - 1), "time"
            if got:
                break
            level = max(level, high - s.stop / 100)
        reasons[r.reason] = reasons.get(r.reason, 0) + 1
        wrong += got is None or got[0] != r.exit_hour or got[2] != r.reason or abs(got[1] - 0.0012 - r.net) > 1e-12
    return wrong == 0 and len(closed) > 300, f"{len(closed)} orders {reasons}, {wrong} differ"


def block_adds_follow_the_rule():
    """The Block add of every Exec order again from its candles: the first close 1.5 stops ahead that is not beyond the new stop, out with the order; only Exec orders have one, the
    lanes never read one, `block: false` changes nothing else."""
    history = _history(2)
    rnd = random.Random(9)
    for rows in history.values():                                         # wicks: a candle that ran far and closed beyond the stop it had just moved gets no add
        for r in rows:
            k = rnd.choice((0, 0, 0, 0, 0, 0, 0, 1, 2))
            r[2], r[3] = r[2] * (1.05 if k == 1 else 1), r[3] * (0.95 if k == 2 else 1)
    one = {**CONFIG, "lanes": [[{"n": 6, "below": 1.0}]]}
    book, _, closed = _runs(one, history)
    off, _, plain = _runs({**one, "block": False}, history)
    at = {s: {r[0]: r for r in rows} for s, rows in history.items()}
    wrong, made, total = 0, 0, 0.0
    for r in closed:
        s, e, best, want = book.sets[r.set_i], at[r.symbol][r.entry_hour][4], 0.0, None
        for hour in range(r.entry_hour + 1, r.exit_hour):
            _, _, h, l, c, _ = at[r.symbol][hour]
            best = max(best, h / e - 1 if s.side > 0 else 1 - l / e)
            if r.stage and s.side * (c / e - 1) >= 1.5 * s.stop / 100 and s.side * (c / e - 1) > best - s.stop / 100:
                want = hour, s.side * (e * (1 + s.side * (r.net + 0.0012)) / c - 1) - 0.0012
                break
        wrong += (want is None) != (r.add is None) or want is not None and (want[0] != r.add_hour or abs(want[1] - r.add) > 1e-12)
        made += want is not None
        total += want[1] if want else 0.0
    same = [r[:7] for r in closed] == [r[:7] for r in plain] and not any(r.add is not None for r in plain) and "block" not in off.report()
    figures = book.report()["block"]
    sums = figures["adds"] == made and abs(book.added[1] - book.added[2] - total) < 1e-9
    bounds = [hb.block_of(x) for x in (None, True, False, {"enabled": False}, {"at": 2, "volume": 3}, {"at": 0, "volume": 1.5})]
    good = wrong == 0 and made > 20 and same and sums and bounds == [(1.5, 1), (1.5, 1), (0.0, 0), (0.0, 0), (2.0, 3), (1.5, 1)]
    return good, f"{made} adds on {len(closed)} orders, {wrong} differ; the orders without adds the same {same}, figures {figures}, settings {bounds}"


def nothing_reads_the_future():
    """The decisions of the first 1,200 hours stay the same when every later candle is another one; another symbol's or Set's removal leaves a Set's own exits alone."""
    a, b = _history(3), _history(3)
    for rows in b.values():
        for r in rows[1200:]:
            r[1:5] = [x * 3 for x in r[1:5]]
    key = lambda o: (o.set_i, o.symbol, o.entry_hour, o.stage)
    x, y = [sorted(key(o) for o in _runs(history=h)[1] if o.entry_hour < 2200) for h in (a, b)]
    whole = _runs(history=a)
    part = _runs({**CONFIG, "stops": [5]}, a)
    ids = lambda run, only: sorted((run[0].sets[r.set_i].id, r.symbol, r.entry_hour, r.exit_hour, r.net, r.stage) for r in run[2] if not only or run[0].sets[r.set_i].stop == 5)
    alone = ids(part, False) == ids(whole, True)
    return x == y and len(x) > 100 and alone, f"{len(x)} entries before the change; the same: {x == y}; one stop's Sets alone the same: {alone}"


def late_symbols_and_reference():
    """A seeded symbol decides as one that was there from the start, a symbol outside the universe opens nothing and finishes its orders; the reference's configuration is the
    default (without the outer target), its record is complete."""
    history = _history(4, symbols=1)
    rows = history["S0"]
    full, late = hb.HourBook(CONFIG), hb.HourBook(CONFIG)
    late.seed("S0", rows[:900])
    signs = []
    for r in rows:
        a = full.step(r[0], {"S0": r[1:]})[0]
        if r[0] > rows[899][0]:
            signs.append([sorted(o.set_i for o in a)] and full._entries("S0") == (late.step(r[0], {"S0": r[1:]}), late._entries("S0"))[1])
    shut = hb.HourBook(CONFIG)
    none = sum(len(shut.step(r[0], {"S0": r[1:]}, enter=set())[0]) for r in rows)
    want = json.load(open(os.path.join(ROOT, "docs/verification/volume-shock-reference.json")))
    book = hb.HourBook({"enabled": True})
    same = (len(book.sets) == want["sets"] == 416 and book.lanes == hb.LANES == (((30, 1.0, True),), ((15, 1.0, True),), ((15, 1.0, True),))
            and [s["lanes"] for s in book.report()["stages"][:3]] == [s["lanes"] for s in want["stages"][:3]] and want["config"] == {"target": False})
    return all(signs) and none == 0 and same, f"seeded signals equal {all(signs)}, entries outside the universe {none}, reference configuration kept {same}"


class _Klines:
    """A venue of hourly candles: pages, the forming candle, and refusals."""

    def __init__(self, history):
        self.history, self.now, self.asked, self.down, self.torn = history, 0, 0, set(), None
        self.kinds = []

    def __call__(self, batch):
        out = []
        for path, extra in batch:
            self.asked += 1
            s, step = extra["symbol"], 60 if extra["interval"] == "1h" else int(extra["interval"][:-1])
            self.kinds.append((extra["interval"], s))
            step *= 60000
            if s in self.down or s == self.torn and int(extra["startTime"]) <= self.history[s][200][0] * step <= int(extra["endTime"]):
                out.append((path, extra, {"code": 100410, "msg": "rate"}))
                continue
            a, b = int(extra["startTime"]), int(extra["endTime"])
            rows = [{"time": r[0] * step, "open": str(r[1]), "high": str(r[2]), "low": str(r[3]), "close": str(r[4]), "volume": str(r[5])}
                    for r in self.history[s] if a <= r[0] * step <= b and r[0] * step < self.now * 1000]
            out.append((path, extra, {"code": 0, "data": rows[::-1][:int(extra["limit"])]}))
        return out


def live_steps_equal_the_replay():
    """Restart, missed hours, a symbol whose candle comes late and one that joins: the live book opens what the replay opens, asks only for what it lacks, and bundles every
    Exec order exactly once."""
    history = _history(5)
    end = history["S0"][-1][0] + 1
    one = {**CONFIG, "lanes": [[{"n": 6, "below": 1.0}]]}
    want, opened, _ = _runs(one, history)
    exec_orders = {}
    for o in want.executable(opened):
        exec_orders.setdefault(o.entry_hour, set()).add((o.symbol, want.sets[o.set_i].id, False))
        if o.add:
            exec_orders.setdefault(o.add_hour, set()).add((o.symbol, want.sets[o.set_i].id, True))
    want_stop = {s.id: s.stop for s in want.sets}
    folder = tempfile.mkdtemp()
    venue = _Klines(history)
    live = hl.HourLive(folder, venue, history_h=5000, pause=lambda s: None)
    names, bad, seen, adds, asks = sorted(history), 0, 0, 0, []
    for hour in range(end - 400, end + 1):
        venue.now = hour * 3600 + 10
        if hour == end - 250:                                             # a new process on the same files
            live = hl.HourLive(folder, venue, history_h=5000, pause=lambda s: None)
        if end - 200 < hour < end - 190:                                  # nobody asks for nine hours
            continue
        live.configure(one, 0.0012)
        before = venue.asked
        live.tick(names, venue.now)
        asks.append(venue.asked - before)
        got = [(b.symbol, i, hl.is_add(b.set_id)) for b in live.candidates(venue.now) for i in b.sets]
        adds += sum(x[2] for x in got)
        bad += any(want_stop[i] != b.stop for b in live.candidates(venue.now) for i in b.sets)
        bad += set(got) != exec_orders.get(hour - 1, set()) or len(got) != len(set(got))
        seen += len(got)
        bad += any(live.candidates(venue.now + hl.FRESH_S))
        for b in live.candidates(venue.now):
            live.take(b.symbol, b.set_id)
        bad += len(live.candidates(venue.now))                            # taken: not again in its hour
    first, restart, quiet = asks[0], asks[150], max(asks[1:150])
    return bad == 0 and seen > 10 and adds > 10 and quiet == 6 and restart == 6, f"{seen} Exec orders opened ({adds} Block adds), {bad} hours differ; requests first {first}, restart {restart}, per hour {quiet}"


def missing_answers_never_shift_a_symbol():
    history = _history(6, symbols=3)
    end = history["S0"][-1][0] + 1
    venue = _Klines(history)
    live = hl.HourLive(tempfile.mkdtemp(), venue, history_h=5000, pause=lambda s: None)
    live.configure(CONFIG, 0.0012)
    venue.now, venue.down = (end - 50) * 3600 + 10, {"S0", "S1"}
    live.tick(["S0", "S1", "S2"], venue.now)
    refused = live.ready
    venue.down = {"S1"}
    live.tick(["S0", "S1", "S2"], venue.now)
    joined = live.ready and "S1" not in live.book.bars
    venue.down = set()
    for hour in range(end - 49, end + 1):
        venue.now, venue.down = hour * 3600 + 10, {"S0"} if hour == end - 20 else set()
        live.tick(["S0", "S1", "S2"], venue.now)
    tails = all(live.book.bars[s][3][-300:] == [r[4] for r in history[s]][-300:] for s in ("S0", "S1", "S2"))
    part = hl.HourLive(tempfile.mkdtemp(), venue, history_h=5000, pause=lambda s: None)
    part.configure(CONFIG, 0.0012)
    venue.torn = "S1"                                                     # one page of its history refused: it waits, never flat hours in its place
    part.tick(["S0", "S1", "S2"], venue.now)
    torn = part.ready and "S1" not in part.book.bars
    live.configure({**CONFIG, "enabled": False}, 0.0012)
    off = not live.tick(["S0"], venue.now + 3600) and not live.candidates(venue.now)
    return not refused and joined and tails and torn and off, f"one page refused waits {torn}, starts with most answers missing {refused}, one missing joins later {joined}, candles aligned after gaps {tails}, off {off}"


def ten_second_orders_open_coin_by_coin():
    """2026-12-31: a fall of the whole market brings more orders than a venue takes in 20 seconds (over 1,000 on 19 candles of 24 months, 85 % of the net). Every coin's largest target goes first, then every coin's next one; what is
    open already does not move the turn of the others; the hour's bundles keep their order behind them, the largest first."""
    def run():
        p, _ = _pulse(HedgeVenue(), (1,))
        hour, names = 178_000_200 // 360 * 360, ["AAA-USDT", "BBB-USDT", "CCC-USDT"]
        pt.SYMBOLS[:] = names
        make = lambda symbol, stop, target, tf, at: hl.Bundle(hl.bundle_id(1, stop, at, False, tf, target), symbol, 1, stop, 1440, at, ("x",) * (3 if stop == 9 else 1), -1, tf)
        ten = [make(n, stop, target, -10, hour) for n in names[:2] for target in (0.32, 4.12, 1.12) for stop in (0.52, 0.62)] + [make("CCC-USDT", 0.52, 0.42, -10, hour)]
        now = (hour + 1) * 10 + 1
        slow = [make("AAA-USDT", stop, 0, 60, now // 3600 - 1) for stop in (3.0, 9.0)]
        frame = p.hours.frames[-10] = hl.HourLive(tempfile.mkdtemp(), lambda batch: [], tf=-10)
        frame.due, p.hours.due = {(b.symbol, b.set_id): b for b in ten}, {(b.symbol, b.set_id): b for b in slow}
        order = lambda: [(s, hl.parse(i).target, hl.parse(i).stop) for _, s, _, _, i in sorted(p.hour_candidates(now).values(), reverse=True)]
        first = order()
        for s, _, sid in [(x[1], x[2], x[4]) for x in sorted(p.hour_candidates(now).values(), reverse=True)][:4]:
            frame.take(s, sid)
        rest = order()
        add = hl.Bundle(hl.bundle_id(1, 0.52, hour - 1, 0.25, -10, 0.52), "CCC-USDT", 1, 0.52, 1440, hour - 1, ("x",), hour, -10)
        frame.due[add.symbol, add.set_id] = add
        return first, rest, order()
    first, rest, added = _isolated(run)
    turns = [sorted(first[k:k + n]) for k, n in ((0, 3), (3, 2), (5, 2), (7, 2), (9, 2), (11, 2))]
    want = [[("AAA-USDT", 4.12, 0.52), ("BBB-USDT", 4.12, 0.52), ("CCC-USDT", 0.42, 0.52)]] + [[(n, t, x) for n in ("AAA-USDT", "BBB-USDT")] for t, x in ((4.12, 0.62), (1.12, 0.52), (1.12, 0.62), (0.32, 0.52), (0.32, 0.62))]
    ok = turns == want and first[13:] == [("AAA-USDT", 0.0, 9.0), ("AAA-USDT", 0.0, 3.0)] and rest == first[4:] and added == [("CCC-USDT", 0.52, 0.52)] + rest      # a Block add before every entry
    return ok, f"{len(first)} due, the first three {first[:3]}, the hour's last {first[13:]}; with four open the others keep their turn {rest == first[4:]}"


def live_opens_one_position_per_bundle():
    """Through the trader and a venue: three Sets of one bundle open one position of three volumes with the rule's stop and target; the stop follows the completed candles; the
    time exit closes it; a candle closing beyond its own new stop closes it; the stop reads the newest price, not the highest; it does not reopen in the same hour; a bundle of another stop is its own part."""
    def run():
        venue = HedgeVenue()
        p, _ = _pulse(venue, (1,))
        hour = 500000
        book = p.hours.book = hb.HourBook({"enabled": True})
        p.hours.ready = True
        bars = lambda rows: tuple([r[k] for r in rows] for k in range(4)) + ([1.0] * len(rows),)
        book.bars[SYM], book.last[SYM], book.hour = bars([(100.0, 100.0, 100.0, 100.0)]), hour, hour
        bundles = [hl.Bundle(hl.bundle_id(1, x, hour), SYM, 1, x, hb.hold_of(x), hour, tuple("abc"[:n])) for x, n in ((3.0, 3), (5.0, 1))]
        p.hours.due = {(b.symbol, b.set_id): b for b in bundles}
        now = (hour + 1) * 3600 + 20
        found = p.hour_candidates(now)
        for conf, s, d, why, sid in found.values():
            p.place(s, d, why, conf, sid)
            p.hours.take(s, sid)
        three, one = (next(x for x in p.open.values() if x.set_id == b.set_id) for b in bundles)
        hangs = p.hours.stop(SYM, hl.bundle_id(1, 3.0, hour, True), 106.0)               # a Block add filled at 106 stops where the order it follows stops (entry 100)
        named = p.parse_track(p.cid("o", pos=one))["set_id"] == one.set_id
        opened = (len(found), round(three.qty / one.qty, 3), round(three.sl_pct, 4), round(one.sl_pct, 4), round(three.tp_pct, 4), _quantities(p, venue), three.sl, one.sl)
        again = len(p.hour_candidates(now + 30))
        e = three.base_entry
        book.bars[SYM], book.last[SYM], book.hour = bars([(100.0,) * 4, (e, e * 1.10, e, e * 1.09)]), hour + 1, hour + 1
        p.px[SYM] = venue.px = e * 1.09
        p._trail_control_next = 0
        p.manage_set_lane(three, e * 1.09, now, 3600.0, 0.09)
        moved = round(three.sl / e, 4)
        p._trail_control_next = 0
        book.bars[SYM][1][-1] = e                                          # a lower candle never lowers the stop
        p.manage_set_lane(three, e * 1.09, now, 3600.0, 0.09)
        kept = round(three.sl / e, 4)
        venue.stream = {SYM: 120.0}
        p.api = types.SimpleNamespace(px=venue.stream)
        p.ingest_ws_px()
        venue.stream[SYM] = 100.0
        p.ingest_ws_px()
        short = types.SimpleNamespace(symbol=SYM, side="SHORT", entry=100.0, sl_pct=0.03)
        after_fall = p.clamp_ctrl_price(short, "sl", 103.0)
        p.api, p.px[SYM] = venue, e * 1.09
        book.bars[SYM][1][-1] = e * 1.12                                   # while the pace of order changes holds the venue's stop back, the lane already closes at its own
        p._trail_control_next = now + 1e9
        p.manage_set_lane(one, e * 1.09, now, 3600.0, 0.09)
        held_back = (round(one.trail / e, 3), one.sl < one.trail)
        book.bars[SYM][1][-1] = e * 1.20                                   # the high was 20 % up, the close only 9 %: its 5 % stop (at +15 %) is already passed
        p.manage_set_lane(one, e * 1.09, now, 3600.0, 0.09)
        gone = (one not in p.open.values(), p.closed[-1].reason, round(p.closed[-1].exit / e, 3), held_back)
        book.bars[SYM][1][-1] = e
        book.hour = book.last[SYM] = hour + hb.hold_of(3.0)
        p.manage_set_lane(three, e * 1.09, now, 0.0, 0.09)
        left = [x.set_id for x in p.open.values()]
        return opened, again, moved, kept, left == [], _quantities(p, venue), named, after_fall, gone, hangs
    opened, again, moved, kept, left, q, named, after_fall, gone, hangs = _isolated(run)
    good = (opened[0] == 2 and opened[1] == 3.0 and opened[2:5] == (0.03, 0.05, 1.0) and opened[5][0] == opened[5][1] and opened[6:] == (97.0, 95.0) and again == 0 and moved == 1.07 == kept and left
            and q[0] == q[1] and named and after_fall == 103.0 and gone == (True, "sl", 1.09, (1.07, True)) and hangs == (500000, 97.0))
    return good, f"opened {opened}, again {again}, stop {moved} then {kept}, both closed {left} {q}, order id names its bundle {named}; a short's stop after a fall {after_fall}; a candle closing beyond its stop {gone}; an add's stop {hangs}"


def the_trader_equals_the_replay():
    """The real trader over a stub venue on recorded-style candles, with a new process half way: every position closes where, when and why the replay's order does."""
    folder = tempfile.mkdtemp()
    for s, rows in _history(5).items():
        with open(os.path.join(folder, s + "-USDT.json"), "w") as f:
            json.dump([[r[0] * 3600000, *r[1:]] for r in rows], f)
    config = json.dumps({**CONFIG, "lanes": [[{"n": 6, "below": 1.0}]]})
    run = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "scripts", "hour_live_sim.py"), "--data", folder, "--hours", "400", "--config", config], capture_output=True, text=True, timeout=300)
    text = run.stdout
    if "{" not in text:
        return False, (run.stderr or text)[-400:]
    got = json.JSONDecoder().raw_decode(text[text.index("\n{") + 1:])[0]
    good = (got["compared"] > 50 and got["blockAdds"] > 5 and got["onlyLive"] == got["onlyReplay"] == got["sidesWhereBookAndVenueDiffer"] == got["openWithoutWorkingStop"] == 0
            and got["largestGrossGap"] <= 0.0025 and abs(got["pfLive"] - got["pfReplay"]) < 0.02 and not any(got["errors"].values()))
    return good, f"{got['compared']} positions ({got['blockAdds']} Block adds), {got['differ']} apart by at most {got['largestGrossGap']:.4f} (the venue takes no stop closer than 0.2 %), PF {got['pfLive']} live, {got['pfReplay']} replay; one side only {got['onlyLive']} / {got['onlyReplay']}; {got['errors']}"


def the_demo_reads_the_real_markets_candles():
    """The demo asks the real market, a live connection its own client; over a real local server one connection serves many requests, a closed one is opened again,
    a refused answer is an error, and the newest candles of 100 coins are asked in one go while pages of history stay paced."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    asked, saved = [], hl._get

    def run():
        p, _ = _pulse(HedgeVenue(), (1,))
        calls = []
        p.api = types.SimpleNamespace(base="https://open-api-vst.bingx.com", gather_public=lambda batch, timeout: calls.append(batch) or [])
        demo = p._hour_fetch([(hl.PATH, {"symbol": SYM, "limit": "1"})])
        p.api.base = "https://open-api.bingx.com"
        p._hour_fetch([(hl.PATH, {"symbol": SYM, "limit": "1"})])
        return demo, len(calls)
    hl._get = lambda url: asked.append(url) or {"code": 0, "data": []}
    try:
        demo, own = _isolated(run)
    finally:
        hl._get = saved
    lines, served = set(), []

    class Venue(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            lines.add(self.client_address)
            served.append(self.path)
            body = b'{"code": 0}'
            self.send_response(429 if "busy" in self.path else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = "last" in self.path

        def log_message(self, *_):
            pass
    server = HTTPServer(("127.0.0.1", 0), Venue)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{server.server_port}/x?n="
    good = all(hl._get(f"{at}{n}") == {"code": 0} for n in (1, 2, 3)) and len(lines) == 1
    good = good and hl._get(f"{at}last") == {"code": 0} and hl._get(f"{at}5") == {"code": 0} and len(lines) == 2 and len(served) == 5
    try:
        hl._get(f"{at}busy")
        good = False
    except ValueError:
        pass
    hl._LINE.line = None
    server.shutdown()
    server.server_close()
    sizes, naps = [], []
    book = hl.HourLive("", lambda batch: sizes.append(len(batch)) or [], pause=naps.append, tf=1)
    book._ask({f"S{i}": (9, 9) for i in range(100)})
    newest = (list(sizes), len(naps))
    book._ask({"S1": (0, hl.PAGE * 13 - 1)})
    paced = (sizes[1:], len(naps))
    good = good and newest == ([100], 0) and paced == ([6, 6, 1], 3)
    good = good and asked == [f"https://open-api.bingx.com{hl.PATH}?symbol={SYM}&limit=1"] and demo[0][2] == {"code": 0, "data": []} and own == 1
    return good, f"demo asked {asked}, a live connection its own client {own} time(s); {len(served)} requests over {len(lines)} connections; newest candles {newest}, history {paced}"


def a_sell_off_is_bought_on_its_first_rising_candle():
    """`climax` (2026-12-26): against a plain reading of the rule: entries, targets, the wide stop, the time; long only; steps 1 and 2 are judged on paper and never traded; other groups keep their orders."""
    import random
    rnd, tf, base = random.Random(5), 1, 1_000_000
    rows, price = [], 100.0
    for i in range(24000):
        event = i > 10200 and i % 180 < 4                               # three falling candles, then one that rises, on turnover
        event_goes_on = i > 10200 and i % 180 in range(4, 12) and i // 180 % 9 == 0          # every ninth one falls on, through the stop
        move = -0.02 if event_goes_on else (-0.012 - 0.01 * rnd.random() if i % 180 < 3 else rnd.choice((0.004, 0.004, -0.003))) if event else rnd.gauss(0, 0.0012) + (100 / price - 1) * 0.004
        o, c = price, price * (1 + move)
        rows.append((o, max(o, c) * (1 + rnd.random() * 0.0008), min(o, c) * (1 - rnd.random() * 0.0008), c, (rnd.choice((4e5, 9e4)) if event and i % 180 == 3 else 5e3 * (0.5 + rnd.random())) / c))
        price = c
    turn = [r[3] * r[4] for r in rows]
    def signal(i):
        o, _, _, c, _ = rows[i]
        mean = sum(turn[i - 239:i + 1]) / 240
        return c > o and mean > 2000 and turn[i] >= 30 * mean and any(c <= 0.97 * rows[i - k][3] for k in (10, 15, 30, 60))
    want = set()
    for step in (1, 2, 3, 4, 5):
        goal, i = (step * 0.1 + 0.12) / 100, 10081
        while i < len(rows):
            if not signal(i):
                i += 1
                continue
            e = rows[i][3]
            for j in range(i + 1, min(i + 241, len(rows))):
                o, h, l, c, _ = rows[j]
                got = ("sl", min(-16 * goal, o / e - 1)) if l / e - 1 <= -16 * goal else ("tp", goal) if h / e - 1 >= goal else ("time", c / e - 1) if j - i == 240 else None
                if got:
                    want.add((step, i + base, j + base, got[0], round(got[1] - 0.0012, 6)))
                    break
            else:
                break
            i = j + 1
    cfg = {"enabled": True, "tf": tf, "stops": [5], "steps": [3], "climax": {}, "groups": {"climax": {"lanes": [[{"n": 3, "atLeast": 0.1, "by": "step+side"}]]}}}
    def run(c):
        book, closed = hb.HourBook(c), []
        for i, r in enumerate(rows):
            closed += book.step(base + i, {SYM: r})[1]
        return book, closed
    book, closed = run(cfg)
    without, plain = run({k: v for k, v in cfg.items() if k != "climax"})
    mine = [r for r in closed if book.sets[r.set_i].group == 6]
    got = {(book.sets[r.set_i].step, r.entry_hour, r.exit_hour, r.reason, round(r.net, 6)) for r in mine}
    others = sorted((book.sets[r.set_i].id, r.entry_hour, r.exit_hour, r.net, r.volume) for r in closed if book.sets[r.set_i].group != 6) == sorted((without.sets[r.set_i].id, r.entry_hour, r.exit_hour, r.net, r.volume) for r in plain)
    traded = {book.sets[r.set_i].step for r in mine if r.volume}
    form = {(s.side, s.ratio, s.hold, s.stop == round(16 * s.target, 4)) for s in book.sets if s.group == 6} == {(1, 16.0, 240, True)}
    hour_only = not any(s.group == 6 for s in hb.HourBook({"enabled": True, "climax": {}}).sets)
    quiet, on_paper = run({**cfg, "climax": {"trade": []}})
    hour_only = hour_only and not any(r.volume for r in on_paper if quiet.sets[r.set_i].group == 6) and sum(quiet.sets[r.set_i].group == 6 for r in on_paper) == len(mine)      # none trades, all are judged
    ok = got == want and len(want) > 50 and {x[3] for x in want} >= {"tp", "sl"} and traded == {3, 4, 5} and others and form and hour_only
    return ok, f"{len(got)} orders, plain reading {len(want)}, differ {len(got ^ want)}; exits {sorted({x[3] for x in want})}; traded steps {sorted(traded)}; other groups unchanged {others} ({len(plain)}); form {form}; not on the hour {hour_only}"


def a_move_of_hours_is_traded_against_on_its_first_turn():
    """`rebound` (2027-01-01): against a plain reading of the rule on random 1-minute candles: both windows and sides, every TP step, the stop of at most 4 targets (and what `slMaxByStep` says), no close at the target but a
    stop that follows from there, the day it may last, the steps on paper; the weak window of ten; other groups keep their orders; not on hourly candles; absent = no Set."""
    import random
    rnd, base, rows, price, left, drift = random.Random(8), 2_000_000, [], 100.0, 0, 0.0
    for i in range(16000):
        if not left:
            left, drift = rnd.choice(((300, 0.0), (240, 0.00022), (240, -0.00022), (430, 0.00016), (430, -0.00016)))
        left -= 1
        o, c = price, price * math.exp(rnd.gauss(0, 0.0007) + (drift if i > 9000 else 0) + math.log(100 / price) * 0.0003)
        rows.append((o, max(o, c) * (1 + rnd.random() * 0.0004), min(o, c) * (1 - rnd.random() * 0.0004), c, 400.0 if i % 40 == 0 else 50.0))
        price = c
    log = [math.log(r[3]) for r in rows]
    turns = {}
    for k in (240, 480):
        for side in (1, -1):
            held = set()
            for i in range(10081, len(rows)):
                beyond = rows[i][3] > rows[i - 1][1] if side > 0 else rows[i][3] < rows[i - 1][2]
                if beyond:
                    went = max(-side * (log[i - j] - log[i - j - k]) for j in (1, 2, 3))
                    if went >= 0.01 and went > 3 * math.sqrt(sum((log[j] - log[j - 1]) ** 2 for j in range(i - 1439, i + 1)) / 1440 * k):
                        held.add(i)
            turns[k, side] = sorted(i for i in held if i - 1 not in held)
    steps, caps = (1, 2, 5, 8, 16, 32), ((6, 4), (12, 2), (100, 1))
    want = set()
    for (k, side), starts in turns.items():
        for step in steps:
            goal, give, free = (step * 0.1 + 0.12) / 100, max(2.0, step * 0.1) / 100, 0
            far = (min(2.0, step * 0.1 * next(x for n, x in caps if step <= n)) + 0.12) / 100
            for i in starts:
                if i < free:
                    continue
                e, stop, best = rows[i][3], -far, 0.0
                for j in range(i + 1, min(i + 1441, len(rows))):
                    o, h, l, c, _ = rows[j]
                    gain = lambda p: side * (p / e - 1)
                    bad, good = (gain(l), gain(h)) if side > 0 else (gain(h), gain(l))
                    if bad <= stop:
                        out = "sl", min(stop, gain(o))
                        break
                    best = max(best, good)
                    new = max(stop, best - give) if best >= goal else stop
                    if new > stop and new > gain(c):
                        out = "sl", gain(c)
                        break
                    if j - i == 1440:
                        out = "time", gain(c)
                        break
                    stop = new
                else:
                    break
                want.add((k, side, step, i + base, j + base, out[0], round(out[1] - 0.0012, 6)))
                free = j                                               # the candle it closed on may bring the next one
    cfg = {"enabled": True, "tf": 1, "volumes": [3], "stops": [5], "steps": [3], "slMaxByStep": [list(x) for x in caps], "overall": False, "block": False,
           "rebound": {"steps": list(steps), "trade": [1, 2, 5, 8, 16]}, "groups": {"rebound": {"lanes": [[{"n": 10, "below": 1}]]}}}

    def run(c, rows=rows, began=None):
        book, closed = hb.HourBook(c), []
        ask = getattr(book, "_rebounds")
        def told(symbol, bars):
            out = ask(symbol, bars)
            if began is not None:
                began.extend((hb.ALL_SIGNALS[x][1], d, book.count[symbol] - 1) for x, d in out)
            return out
        book._rebounds = told
        for i, r in enumerate(rows):
            closed += book.step(base + i, {SYM: r})[1]
        return book, closed
    told = []
    book, closed = run(cfg, began=told)
    signals = sorted(told) == sorted((k, side, i) for (k, side), starts in turns.items() for i in starts)
    calm = [tuple(100 * (x / 100) ** 0.05 for x in r[:4]) + (r[4],) for r in rows]      # a twentieth of every move: as many deviations, but never one percent
    small = []
    run({**cfg, "volumes": [900], "steps": [3]}, calm, small)
    of = lambda b, r: b.sets[r.set_i]
    mine = [r for r in closed if of(book, r).group == 12]
    got = {(hb.ALL_SIGNALS[s.signal][1], s.side, s.step, r.entry_hour, r.exit_hour, r.reason, round(r.net, 6)) for r in mine for s in (of(book, r),)}
    tape, weak = {}, 0                                                 # the gate again: the Set's last ten closed before the entry brought no more than they lost
    for r in mine:
        tape.setdefault(r.set_i, []).append(r)
    for i, own in tape.items():
        for r in own:
            seen = [x.net for x in own if x.exit_hour <= r.entry_hour][-10:]
            lets = len(seen) == 10 and sum(x for x in seen if x > 0) < -sum(x for x in seen if x <= 0) and book.sets[i].step != 32
            weak += lets != bool(r.volume)
    without, plain = run({k: v for k, v in cfg.items() if k != "rebound"})
    row = lambda b, r: (of(b, r).id, r.entry_hour, r.exit_hour, r.net, r.volume)
    others = sorted(row(book, r) for r in closed if of(book, r).group != 12) == sorted(row(without, r) for r in plain) and len(plain) > 20
    widest = all(s.stop <= min(2.0, 0.4 * s.step) + 0.12 + 1e-9 for s in book.sets if s.group == 12)
    only = not any(s.group == 12 for c in ({"rebound": {}}, {"rebound": {}, "tf": 5}, {"tf": 1}) for s in hb.HourBook({"enabled": True, **c}).sets)
    name = hl.parse(hl.bundle_id(1, 0.52, 7, False, 1, 0.22, book.own_hours(0.52, 0.22, (2.0,)), (2.0,)))
    live = name.hold == 1440 == book.held(0.52, 0.22, (2.0,)) and name.move == (2.0,) and book.held(0.52, 0.22) == 240
    traded = sum(1 for r in mine if r.volume)
    ok = got == want and len(want) > 100 and {x[5] for x in want} == {"sl", "time"} and {x[1] for x in want} == {1, -1} and not weak and traded > 20 and others and widest and only and live and signals and not small
    return ok, f"signals {signals}, in a calm market {len(small)}; {len(got)} orders, plain reading {len(want)}, differ {len(got ^ want)}; traded {traded}, by the gate otherwise {weak}; other groups unchanged {others} ({len(plain)}); stops capped {widest}; only here {only}; name {live}; turns {({k: len(v) for k, v in turns.items()})}"


def _falls(seed=3, length=14000, base=5_000_000, lasts=(17, 46), second=0):
    """Ten-second candles of the ten majors and two coins: quiet, and now and then a fall (or a rise) of all together that turns; every fourth one goes on falling. `second`: another one so many candles after the first."""
    import random
    rnd, rows = random.Random(seed), {}
    names = [*hb.FLASH_MAJORS, "AAA-USDT", "BBB-USDT", "CCC-USDT", "DDD-USDT"]
    starts = [(i, rnd.choice(lasts), rnd.choice((1, 1, 1, -1)), rnd.choice((0.021, 0.026, 0.019)), rnd.random() < 0.25) for i in range(1700, length - 1600, 230)]
    starts += [(a + second, k, side, size, False) for a, k, side, size, _ in starts] if second else []
    for name in names:
        price, out, big = 100.0, [], name[:3] in ("AAA", "BBB", "CCC", "DDD")
        for i in range(length):
            move, turn = rnd.gauss(0, 0.0001) + (100 / price - 1) * 0.0005, 3000 * (0.6 + 0.8 * rnd.random())
            for a, k, side, size, on in starts:
                if a <= i < a + k:
                    move, turn = -side * size * (rnd.choice((2.1, 2.6)) if big else 1) / k, turn * (rnd.choice((12, 5)) if big else 8)
                elif a + k <= i < a + k + 4:
                    move, turn = side * (0.0012 if big else 0.0005), turn * 5
                elif a + k + 4 <= i < a + k + 40:
                    move = side * (-0.0009 if on else rnd.choice((0.0009, 0.0003)))
            o, c = price, price * (1 + move)
            out.append((o, max(o, c) * (1 + rnd.random() * 0.0002), min(o, c) * (1 - rnd.random() * 0.0002), c, turn / c))
            price = c
        rows[name] = out
    return base, rows


FLASH_CFG = {"enabled": True, "tf": "10s", "flash": {}, "slMaxByStep": [[100, 4]], "overall": False, "lanes": [[{"n": 0, "atLeast": 1}]]}


def a_sudden_fall_is_bought_as_coin_and_market_turn():
    """`flash` (2026-12-31), ten-second candles: every order against a plain reading of the rule (entry, exit, net). The stop never passes 4 x TP and the cost is on top of it; TP 1 and 2, the other
    stops and the shorts are judged on paper; TP 3 opens only after the three-minute fall; no other Set runs on these candles, and none of these on others."""
    import math, statistics
    base, rows = _falls()
    names, length = sorted(rows), len(next(iter(rows.values())))
    close = {s: [r[3] for r in rows[s]] for s in names}
    turn = {s: [r[3] * r[4] for r in rows[s]] for s in names}
    major = lambda i, k: statistics.median([math.log(close[s][i] / close[s][i - k]) for s in hb.FLASH_MAJORS])
    signals = []
    for s in names:
        rest = {}
        for i in range(1440, length):
            side = 1 if close[s][i] > close[s][i - 3] else -1 if close[s][i] < close[s][i - 3] else 0
            for k, fall in ((18, 0.04), (48, 0.05)):
                if not side or not any(side * (close[s][i - a] / close[s][i - a - k] - 1) <= -fall for a in range(0, 19, 3)) or side * major(i, 3) <= 0.001 or not any(side * major(i - a, k) <= -0.02 for a in range(0, 19, 3)):
                    continue
                mean = sum(turn[s][i - 1439:i + 1]) / 1440
                if mean * 8640 > 2e6 and sum(turn[s][i - 29:i + 1]) >= 90 * mean and i - rest.get((k, side), -999) >= 180:
                    rest[k, side] = i
                    signals.append((s, i, k, side))
    book, closed = hb.HourBook(FLASH_CFG), []      # half steps are steps of their own
    for i in range(length):
        closed += book.step(base + i, {s: rows[s][i] for s in names})[1]
    want, free = set(), {}
    for s, i, k, side in signals:
        for step in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
            for pct in [x / 100 for x in range(15, 55, 5) if x <= 40 * step]:
                key, goal, stop, e = (s, k, side, step, pct), (step * 0.1 + 0.12) / 100, (pct + 0.12) / 100, close[s][i]
                if free.get(key, -1) > i:
                    continue
                for j in range(i + 1, min(i + 1441, length)):
                    o, h, l, c, _ = rows[s][j]
                    worst, best, first = (l, h, o) if side > 0 else (h, l, o)
                    got = min(-stop, side * (first / e - 1)) if side * (worst / e - 1) <= -stop else goal if side * (best / e - 1) >= goal else side * (c / e - 1) if j - i == 1440 else None
                    if got is not None:
                        want.add((*key, i + base, j + base, round(got - 0.0012, 6)))
                        free[key] = j
                        break
                else:
                    free[key] = length
    of = lambda r: book.sets[r.set_i]
    got = {(r.symbol, hb.ALL_SIGNALS[of(r).signal][1], of(r).side, of(r).step, of(r).ratio, r.entry_hour, r.exit_hour, round(r.net, 6)) for r in closed}
    traded = {(of(r).step, hb.ALL_SIGNALS[of(r).signal][1]) for r in closed if r.volume}
    paper = all(not r.volume or of(r).ratio == 0.5 and of(r).side > 0 for r in closed) and {of(r).side for r in closed} == {1, -1}
    capped = all(s.ratio <= 0.4 * s.step + 1e-9 and abs(s.stop - s.ratio - 0.12) < 1e-9 and abs(s.target - 0.1 * s.step - 0.12) < 1e-9 for s in book.sets)
    alone = {s.group for s in book.sets} == {7} and not any(s.group == 7 for tf in (1, 5, 60) for s in hb.HourBook({**FLASH_CFG, "tf": tf}).sets)
    half = hb.flash_of({"steps": [1, 1.2, 1.5, 2.9], "trade": [2.5]})[0:3:2] == ((1, 1.5, 2.5), (2.5,)) and "st1.5sl0.5" in " ".join(s.id for s in book.sets)
    none = half and not any(o.volume for o in _opened({**FLASH_CFG, "flash": {"trade": [], "tradeFast": []}}, base, rows))
    ok = got == want and len(signals) > 40 and {k for _, _, k, _ in signals} == {18, 48} and traded == {(n, k) for n in (4, 5, 6, 8, 10) for k in (18, 48)} | {(3, 18)} and paper and capped and alone and none
    return ok, f"{len(signals)} signals, {len(got)} orders, plain reading {len(want)}, differ {len(got ^ want)}; traded {sorted(traded)}; paper {paper}, capped {capped}, alone {alone}, none trades on an empty list {none}"


def a_small_target_runs_on_and_a_larger_one_locks_its_gain():
    """`flash.run` / `lock` (2027-01-01): an order of a small TP step does not close at its target, from there on its stop follows the highest price at the larger of `give` and its share of the target; a larger step that was 0.5 % ahead
    after the cost leaves with 0.3 % at least. Every order against a plain reading of its candles: the stop that counts on a candle is the one the candles before it made, and a candle that
    closes behind the stop it made itself ends the order at that close. Without the keys nothing moves."""
    base, rows = _falls(5, 9000)
    cfg = {**FLASH_CFG, "flash": {"trade": [1, 2, 4, 6], "tradeFast": [], "tradeStops": [0.3, 0.5], "far": {"steps": [12, 60], "stops": [0.3, 0.5, 1], "tradeStops": [0.3, 0.5]}}}
    moving = {**cfg, "flash": {**cfg["flash"], "run": {"steps": 5, "give": 0.15, "ratio": 0.5}, "lock": {"above": 10, "from": 0.5, "at": 0.3}}}
    def run(c):
        book, out = hb.HourBook(c), []
        for i in range(9000):
            out += book.step(base + i, {s: rows[s][i] for s in rows})[1]
        return book, out
    def plain(book, x, moves):
        s, r = book.sets[x.set_i], rows[x.symbol]
        side, e, top, stop, goal = s.side, r[x.entry_hour - base][3], 0.0, -s.stop / 100, s.target / 100
        runs, locks = moves and s.step <= 5, moves and s.step > 10
        for j in range(x.entry_hour - base + 1, 9000):
            o, h, l, c, _ = r[j]
            low, high = ((l, h) if side > 0 else (h, l))
            if side * (low / e - 1) <= stop:
                return j + base, "sl", round(min(stop, side * (o / e - 1)) - 0.0012, 9)
            if side * (high / e - 1) >= goal and not runs:
                return j + base, "tp", round(goal - 0.0012, 9)
            if j + base - x.entry_hour == 1440:
                return j + base, "time", round(side * (c / e - 1) - 0.0012, 9)
            top = max(top, side * (high / e - 1))
            if runs and top >= goal:
                stop = max(stop, top - max(0.0015, 0.0005 * s.step))
            if locks and top >= 0.0062:
                stop = max(stop, 0.0042)
            if side * (c / e - 1) < stop and (runs or locks):
                return j + base, "sl", round(side * (c / e - 1) - 0.0012, 9)
    (still, a), (book, b) = run(cfg), run(moving)
    bad = [sum(plain(w, x, m) != (x.exit_hour, x.reason, round(x.net, 9)) for x in rows_) for w, rows_, m in ((still, a, False), (book, b, True))]
    ran = [x for x in b if book.sets[x.set_i].step <= 5 and x.reason == "sl" and x.net > 0]
    locked = [x for x in b if book.sets[x.set_i].step > 10 and x.reason == "sl" and x.net > 0]
    beyond = sum(x.net > book.sets[x.set_i].target / 100 for x in ran)
    wide = not any(x.volume and book.sets[x.set_i].step > 10 and book.sets[x.set_i].ratio == 1 for x in b) and any(x.volume and book.sets[x.set_i].step > 10 for x in b) and any(book.sets[x.set_i].ratio == 1 for x in b)
    same = [s.id for s in still.sets] == [s.id for s in book.sets] and not any(x.reason == "sl" and x.net > 0 for x in a)
    ok = bad == [0, 0] and len(ran) > 100 and beyond > 50 and len(locked) > 10 and wide and same
    return ok, f"{len(a)} orders with still stops and {len(b)} with moving ones, different from the plain reading {bad}; {len(ran)} ran on, {beyond} beyond their target, {len(locked)} left with the locked gain; widest stops only on paper {wide}"


def second_turns_and_rushes_are_groups_of_their_own():
    """`flash.again` and `flash.rush` (2027-01-01): a coin that fell 1 % under its first turn and turns again while the first rule still rests; with the move of the majors while it goes on. Every signal against a plain reading; neither
    changes an order of the first turns, a candle's count of turning coins is asked of each group alone, `groups.<name>.size` is a size only, `plain` keeps Relate and Block adds off one group, and an empty step list keeps a rush on paper."""
    import math, statistics
    def signals(rows, length, drop):
        names = sorted(rows)
        close, low, turn = ({s: [f(r) for r in rows[s]] for s in names} for f in (lambda r: r[3], lambda r: r[2], lambda r: r[3] * r[4]))
        major = lambda i, k: statistics.median([math.log(close[s][i] / close[s][i - k]) for s in hb.FLASH_MAJORS])
        again, rush = set(), set()
        for s in names:
            rest, last, hold = {}, None, {}
            for i in range(1440, length):
                mean = sum(turn[s][i - 1439:i + 1]) / 1440
                side = 1 if close[s][i] > close[s][i - 3] else -1
                hit = [k for k, fall in ((18, 0.04), (48, 0.05)) if any(side * (close[s][i - a] / close[s][i - a - k] - 1) <= -fall for a in range(0, 19, 3)) and side * major(i, 3) > 0.001 and any(side * major(i - a, k) <= -0.02 for a in range(0, 19, 3))
                       and mean * 8640 > 2e6 and sum(turn[s][i - 29:i + 1]) >= 90 * mean]
                new = [k for k in hit if i - rest.get((k, side), -999) >= 180]
                rest.update({(k, side): i for k in new})
                if side > 0 and new:
                    last = i
                elif side > 0 and hit and last is not None and 12 <= i - last < 1080 and close[s][i] < close[s][last] and min(low[s][last + 1:i + 1]) <= (1 - drop / 100) * close[s][last]:
                    again.add((s, i))
                    last = i
                for k, q in ((6, 0.015), (18, 0.02)):
                    d = 1 if major(i, k) > 0 else -1
                    if d * major(i, k) >= q and d * major(i, 3) > q / 3 and d * major(i, 1) > 0 and d * (close[s][i] - close[s][i - 1]) > 0 and d * math.log(close[s][i] / close[s][i - k]) >= 1.5 * q and mean * 8640 > 2e6 and i - hold.get((k, d), -999) >= 180:
                        hold[k, d] = i
                        rush.add((s, i, k, d))
        return again, rush
    out, got, lifted = {}, {}, {}
    late = _falls(7, 6000, lasts=(6, 9))[1]
    for coin in ("AAA-USDT", "BBB-USDT"):                              # two coins move on while the majors have turned already
        late[coin] = late[coin][:3] + late[coin][:-3]
    second = _falls(7, 6000, second=95)[1]
    for name, rows, drop in (("again", second, 1.0), ("rush", late, 1.0), ("again", second, 2.5)):
        key = name if drop == 1.0 else "deeper"
        want = dict(zip(("again", "rush"), signals(rows, 6000, drop)))[name]
        plain = {**FLASH_CFG, "flash": {"trade": [2, 4], "tradeStops": [0.5], "together": {"steps": 50, "coins": 3}}, "byTarget": 0.5, "block": {"auto": {"relations": ["step"], "last": 5, "votes": 1, "ask": "strong", "atLeast": 0.1}, "sizes": [0.25, 0.5]}}
        mine = lambda **k: {**plain, "flash": {**plain["flash"], name: {"steps": [2, 4, 20], "stops": [0.3, 0.5], **({"trade": [2, 4]} if name == "rush" else {"drop": drop}), **k}}}
        def run(c):
            book, rows_ = hb.HourBook(c), []
            for i in range(6000):
                rows_ += book.step(5_000_000 + i, {s: rows[s][i] for s in rows})[1]
            first = [(x.symbol, book.sets[x.set_i].id, x.entry_hour, x.net, x.volume, x.sizes) for x in rows_ if book.sets[x.set_i].group < 10]
            return book, first, [x for x in rows_ if book.sets[x.set_i].group >= 10]
        (_, alone, _), (book, beside, own), (half, _, small), (_, _, few) = run(plain), run(mine(coins=1)), run({**mine(coins=1), "groups": {name: {"size": 0.2}}}), run(mine(coins=100))
        of = lambda x: book.sets[x.set_i]
        seen = {(x.symbol, x.entry_hour - 5_000_000) + ((hb.ALL_SIGNALS[of(x).signal][1], of(x).side) if name == "rush" else ()) for x in own if of(x).step == 2 and of(x).ratio == 0.3}
        missing = {w for w in want if w not in seen}                  # only where an order of the Set was still open
        trades = {(of(x).step, of(x).side) for x in own if x.volume}
        raising = lambda **k: run({**mine(coins=1), "relate": {"relations": ["step", "set"], "active": [0], "runs": [[0, 2]], "ratio": "back", "most": 6, "votes": 1, "last": 5, "atLeast": 0.1, "ask": "strong"}, "groups": {name: k}})
        (_, firsts, loud), (_, same, calm) = raising(), raising(plain=True)
        grown = lambda rows_: sum(x.raised > 0 or any(z[3] for z in x.sizes) for x in rows_ if x.volume)
        lifted[key] = grown(loud), grown(calm)
        alone = alone if firsts == same and grown(calm) == 0 and len(calm) == len(loud) else None
        out[key] = [len(want), seen <= want, len(missing), alone == beside and len(alone or ()) > 100, not any(x.volume for x in few) and len(few) == len(own), abs(half._share[small[0].set_i] - 0.2 * book._share[small[0].set_i]) < 1e-12 and [x[:6] for x in small] == [x[:6] for x in own]]
        got[key] = trades
    quiet = {**FLASH_CFG, "flash": {"rush": {"trade": []}}}
    groups = [s.group for s in hb.HourBook(quiet).sets]
    mine = [x for x in _opened(quiet, 5_000_000, _falls(7, 6000, lasts=(6, 9))[1]) if groups[x.set_i] == 11]
    silent = len(mine) > 100 and not any(x.volume for x in mine)
    both = hb.HourBook({**FLASH_CFG, "flash": {"far": {}, "again": {"stops": [0.3, 0.5]}, "rush": {}}}).sets
    shared = sorted({(name, x.group, y.group) for name, party in [*hb.PARTIES.items(), *hb.RELATIONS.items()] if party and name != "symbol+side+step" for keys in ({},) for x in both for y in (keys.setdefault(party(x, "AAA-USDT"), x),) if x.group != y.group})      # procedures two groups would teach together
    ok = not shared and all(v[0] >= 10 and v[1] and v[2] <= v[0] * 0.35 and all(v[3:]) for v in out.values()) and out["deeper"][0] < out["again"][0] and got["again"] == {(2, 1), (4, 1), (20, 1)} and got["rush"] == {(2, -1), (4, -1)} and silent and lifted["rush"][0] > 50
    return ok, f"signals, all of the plain reading, missing, first turns unchanged, count per group, size: {out}; traded {got}; a rush with no step to trade on paper {silent}; procedures two groups share {shared}; orders raised or added to, then with `plain` {lifted}"


def a_slow_sell_off_is_bought_only_while_the_falls_lose():
    """`flash.slow` (2026-12-31): the turn after an hour in which the majors lost 3 % and the coin 7 %. Every order against a plain reading; it opens only while the flash orders closed within the last
    360 candles lost together, Block and Relate counted, and only the named steps; without the key no such Set exists and the flash orders stay as they are."""
    import math, random, statistics
    base, rows = _falls(5, 17000)
    names, rnd, length = sorted(rows), random.Random(9), 17000
    for name in names:                                                   # on top of the falls: slow slides that turn, some of them right after a fall that went on
        lift, out, big = 1.0, [], name[:3] in ("AAA", "BBB", "CCC", "DDD")
        for i, (o, h, l, c, v) in enumerate(rows[name]):
            k = (i - 2300) % 2300 if i > 2300 else -1
            step = (-0.086 if big else -0.036) / 350 if 0 <= k < 350 else (0.0004 if big else 0.00035) if 350 <= k < 400 else (0.0009 if big else 0.00035) / 10 * (k < 700 and k >= 400)
            new = lift * (1 + step)
            out.append((o * lift, max(h * lift, h * new), min(l * lift, l * new), c * new, v * (4 if big else 1)))
            lift = new
        rows[name] = out
    close = {s: [r[3] for r in rows[s]] for s in names}
    turn = {s: [r[3] * r[4] for r in rows[s]] for s in names}
    cfg = {**FLASH_CFG, "flash": {"slow": {"trade": [2, 8]}}, "block": {"auto": {"relations": ["overall"], "last": 5, "votes": 1}, "sizes": [0.25, 0.5]}}
    def run(c):
        book, closed, opened = hb.HourBook(c), [], []
        for i in range(length):
            a, b = book.step(base + i, {s: rows[s][i] for s in names})
            opened += a
            closed += b
        return book, opened, closed
    book, opened, closed = run(cfg)
    move = lambda k, i: statistics.median(math.log(close[s][i] / close[s][i - k]) for s in hb.FLASH_MAJORS)
    deep = {i for i in range(1440, length) if move(360, i) <= -0.03}
    want = set()
    for s in names:
        rest = -999
        for i in range(1440, length):
            if close[s][i] <= close[s][i - 3] or not any(i - a in deep for a in range(0, 19, 3)) or move(18, i) <= 0.001 or move(3, i) <= 0.0005:
                continue
            if any(math.log(close[s][i - a] / close[s][i - a - 360]) <= -0.07 for a in range(0, 19, 3)) and sum(turn[s][i - 1439:i + 1]) / 1440 * 8640 > 2e6 and i - rest >= 180:
                want.add((s, i + base))
                rest = i
    mine = lambda r: book.sets[r.set_i].signal == hb.SLOW_AT
    got = {(r.symbol, r.entry_hour) for r in opened if mine(r)}
    whole = lambda r: r.volume * (r.net * (1 + r.raised) + sum(x * much for _, _, x, much in r.sizes))
    falls = [(r.exit_hour, whole(r)) for r in closed if not mine(r) and r.volume]
    state = lambda t: sum(x for at, x in falls if t - 360 < at < t) < 0
    held = sum(r.volume for r in opened if mine(r) and not state(r.entry_hour))
    wrong = sum(bool(r.volume) != (state(r.entry_hour) and book.sets[r.set_i].step in (2, 8) and book.sets[r.set_i].ratio == 0.5) for r in opened if mine(r))
    free = run({**cfg, "flash": {"slow": {"trade": [2, 8], "losing": False}}})[1]
    plain = run({**cfg, "flash": {}})
    same = {(r.symbol, r.set_i, r.entry_hour) for r in opened if not mine(r)} == {(r.symbol, r.set_i, r.entry_hour) for r in plain[1]} and not any(s.signal == hb.SLOW_AT for s in plain[0].sets)
    alone = {s.group for s in book.sets} == {7, 8} and {s.side for s in book.sets if s.signal == hb.SLOW_AT} == {1}
    n = sum(r.volume > 0 for r in opened if mine(r))
    more = sum(r.volume > 0 for r in free if mine(r))
    return got <= want and len(got) == len(want) > 10 and not wrong and not held and 0 < n < more and same and alone, f"{len(got)} signals, plain reading {len(want)}, differ {len(got ^ want)}; {n} opened while the falls lost, {more} without that rule, {wrong} wrong; without the key the same flash orders {same}, a group of its own {alone}"


def the_larger_steps_reach_nothing_of_the_smaller_ones():
    """`flash.far` (2026-12-31): TP steps above 10 with stops of their own are a group of their own. The orders of the smaller steps, their volumes, raises and Block adds are the same with and without it, although Block, Relate
    and -Overall follow every order together; every far order against a plain reading of its candles; its stop is never over the cap; a step that is not named trades on paper only."""
    base, rows = _falls(5, 14000)
    names = sorted(rows)
    every = ["overall", "indication", "symbol"]                       # the relations that would reach across the groups
    cfg = {**FLASH_CFG, "flash": {"trade": [2, 4, 6, 10], "tradeStops": [0.3, 0.5]}, "overall": {"raise": ["overall", "indication"], "auto": False}, "block": {"auto": {"relations": every, "last": 5, "votes": 1, "ask": "strong", "atLeast": 0.1}, "sizes": [0.1, 0.25]},
           "relate": {"relations": every, "active": [0], "ratio": "back", "most": 3, "last": 10, "votes": 1}, "lanes": [[{"n": 0}]]}
    def run(c):
        book, closed = hb.HourBook(c), []
        for i in range(14000):
            closed += book.step(base + i, {s: rows[s][i] for s in names})[1]
        return book, closed
    far = {**cfg, "flash": {**cfg["flash"], "far": {"steps": [12, 20], "stops": [0.5, 1, 1.5], "trade": [12]}}, "slMaxByStep": [[10, 4], [100, 1]], "groups": {"far": {"lanes": [[{"n": 0}]]}}}
    (a, plain), (b, mixed) = run({**cfg, "slMaxByStep": [[10, 4], [100, 1]]}), run(far)
    key = lambda book, r: (book.sets[r.set_i].id, *r[1:])
    same = sorted(map(repr, (key(a, r) for r in plain))) == sorted(map(repr, (key(b, r) for r in mixed if b.sets[r.set_i].group == 7)))
    mine = [r for r in mixed if b.sets[r.set_i].group == 9]
    sets = {(s.step, s.ratio) for s in b.sets if s.group == 9}
    wrong = 0
    for r in mine:
        s, e = b.sets[r.set_i], rows[r.symbol][r.entry_hour - base][3]
        for j in range(r.entry_hour - base + 1, 14000):
            o, h, l, c, _ = rows[r.symbol][j]
            hi, lo = (h / e - 1, l / e - 1) if s.side > 0 else (1 - l / e, 1 - h / e)
            stop, goal = (s.ratio + 0.12) / 100, (s.step * 0.1 + 0.12) / 100
            got = min(-stop, s.side * (o / e - 1)) if lo <= -stop else goal if hi >= goal else s.side * (c / e - 1) if j - (r.entry_hour - base) == 1440 else None
            if got is not None:
                wrong += j + base != r.exit_hour or abs(got - 0.0012 - r.net) > 1e-6
                break
    open_ = {(b.sets[r.set_i].step, b.sets[r.set_i].side) for r in mine if r.volume}
    raised = sum(r.raised > 0 for r in plain), sum(any(x[3] for x in r.sizes) for r in plain)
    ok = same and not wrong and sets == {(12, 0.5), (12, 1.0), (20, 0.5), (20, 1.0), (20, 1.5)} and open_ == {(12, 1)} and min(raised) > 0 and len(mine) > 100 and hb.far_of({}) == ((), (), ()) and not any(s.step > 10 for s in a.sets)
    return ok, f"{len(plain)} smaller orders, {raised[0]} raised, {raised[1]} with adds, the same with the larger steps {same}; {len(mine)} larger ones, {wrong} differ from the candles; steps x stops {sorted(sets)}; opened {open_}"


def the_ten_second_replay_steps_only_the_busy_hours_and_loses_nothing():
    """`scripts/flash_replay.py` reads recorded candles around the market's moves only: its orders, raises and Block adds are those of a book that steps every candle. (Until 2026-12-31 an add due at a quiet candle was left out.) The second turns and the
    rushes too, with stops that move."""
    import importlib, numpy as np
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    fr = importlib.import_module("flash_replay")
    first, _ = fr.span("202603")
    def compare(cfg, seed, **falls):
        base, rows = _falls(seed, 24000, first, **falls)
        folder = tempfile.mkdtemp()
        for name in rows:
            wave = [1 + (0.015 * math.sin(i / 60) if name not in hb.FLASH_MAJORS else 0) for i in range(24001)]      # the coins go on moving while the majors are quiet, so adds fall due there too
            rows[name] = [tuple(map(float, np.float32((o * a, max(h * a, h * b), min(l * a, l * b), c * b, v * c)))) for (o, h, l, c, v), a, b in zip(rows[name], wave, wave[1:])]
            month = np.full((fr.span("202603")[1], 5), np.nan, np.float32)
            month[:24000] = rows[name]
            month[24000:, :4], month[24000:, 4] = rows[name][-1][3], 0
            np.save(fr.path_of(folder, name, "202603"), month)
        book, _, closed = fr.run(folder, ["202603"], cfg, log=lambda *a: None)
        whole, plain = hb.HourBook(cfg, 0.0012), []
        for i in range(24000):
            plain += whole.step(base + i, {n: (*r[:4], r[4] / r[3]) for n, r in ((n, rows[n][i]) for n in rows)})[1]
        read = lambda got, at: {(at.sets[r.set_i].id, r.symbol, r.entry_hour): (r.exit_hour, round(r.net, 9), r.volume, r.raised, tuple(r.sizes)) for r in got if first + 9000 <= r.entry_hour < first + 21000}
        a, b = read(closed, book), read(plain, whole)
        adds = sum(any(x[3] for x in row[4]) for row in b.values())
        return (a.keys() == b.keys() and all(len(a[k][4]) == len(b[k][4]) and a[k][:2] == b[k][:2] for k in b) and len(b) > 200 and adds > 20, {whole.group[whole.by_id[x]] for x, *_ in b}, f"{len(a)} orders of the replay, {len(b)} of every candle, {adds} with adds, {sum(a.get(k) != b[k] for k in b)} differ")
    cfg = {**FLASH_CFG, "flash": {"trade": [2, 4, 6, 10], "tradeStops": [0.3, 0.5], "far": {"steps": [12, 40], "stops": [0.5, 1]}}, "block": {"auto": {"relations": ["overall"], "last": 5, "votes": 1, "ask": "strong", "atLeast": 0.1}, "sizes": [0.5, 1, 3]}}
    wide = {**cfg, "flash": {**cfg["flash"], "run": {}, "lock": {}, "again": {}, "rush": {}}}
    (ok, _, text), (fine, groups, more) = compare(cfg, 5), compare(wide, 7, lasts=(6, 17), second=95)
    return ok and fine and groups == {7, 9, 10, 11}, f"{text}; with second turns and rushes: {more}"

def a_size_by_target_is_only_a_size():
    """`byTarget` (owner 2026-12-31, "vol ratios for configs to equalize"): an order opens with (1 % / its TP) to this power, raises and Block adds with it. The orders, their results and every window stay the same; the live bundles
    and the replay's figures carry the same size; a trailing order and a book without the key keep their volume."""
    import importlib
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    fr = importlib.import_module("flash_replay")
    base, rows = _falls(5, 9000)
    cfg = {**FLASH_CFG, "flash": {"trade": [2, 4, 10], "tradeStops": [0.5], "far": {"steps": [40], "stops": [0.5]}}, "block": {"auto": {"relations": ["overall"], "last": 5, "votes": 1, "ask": "strong", "atLeast": 0.1}, "sizes": [0.1, 0.5]}}
    frames, kept, wrong, seen = [hl.HourLive(tempfile.mkdtemp(), lambda batch: [], tf=-10) for _ in range(2)], ([], []), 0, 0
    for f, c in zip(frames, (cfg, {**cfg, "byTarget": 0.5})):
        f.book = hb.HourBook(c)
    size = lambda set_id: (10 / round(hl.parse(set_id).target * 10 - 1.2, 6)) ** 0.5
    for i in range(9000):
        got = []
        for f, out in zip(frames, kept):
            opened, closed = f.book.step(base + i, {n: rows[n][i] for n in rows})
            out += closed
            got.append({b.set_id: b.volume for b in f.bundles(opened) + f.add_bundles()})
        wrong += got[0].keys() != got[1].keys() or any(abs(got[1][k] - got[0][k] * size(k)) > 1e-9 for k in got[0])
        seen += len(got[0])
    same = [tuple(r) for r in map(lambda r: r[:], kept[0])] == [tuple(r) for r in kept[1]] if isinstance(kept[0][0], tuple) else repr(kept[0]) == repr(kept[1])
    share = frames[1].book.share
    f = frames[1]
    b = next(iter([hl.Bundle(hl.bundle_id(1, 0.62, 77, False, -10, 4.12), "AAA-USDT", 1, 0.62, 1440, 77, ("x",), -1, -10, share(4.12))]))
    f.due = {(b.symbol, b.set_id): b}
    small = f.volume_of(b.symbol, b.set_id)
    a, c = (fr.figures(x.book, y, True) for x, y in zip(frames, kept))
    ok = not wrong and same and seen > 50 and abs(share(0.32) - 5 ** 0.5) < 1e-9 and share(0) == 1 and frames[0].book.share(0.32) == 1 and abs(small - 0.5) < 1e-9 and a["orders"] == c["orders"] and a["net"] != c["net"] and hb.HourBook({**cfg, "byTarget": 2}).tilt == 0
    return ok, f"{seen} positions, {wrong} of another size than their target gives; the same orders {same}; TP 4 % opens {small:.2f} volumes, 0.2 % {share(0.32):.2f}; net {a['net']} -> {c['net']}"


def block_overall_learns_only_from_orders_that_opened():
    """Owner 2026-12-31 ("each block count independent"): with a window behind Block (`after`) the orders on paper are raised too, for that window. They lose nothing, so no procedure learns from them. Every order's level per block count
    against a plain reading of the orders that opened, results of one candle in the book's order. Until 2026-12-31 paper losses sank every count for good: six counts, one state."""
    base, rows = _falls(5, 20000)
    names, counts = sorted(rows), [1, 2, 3, 6]
    cfg = {**FLASH_CFG, "flash": {"trade": [2, 4, 6, 10], "tradeStops": [0.3, 0.5]}, "overall": {"relations": ["type", "symbol+side+step"], "counts": counts, "levels": 3, "auto": False}, "relate": {"relations": ["set"], "active": [0], "ratio": "back", "most": 3, "last": 10, "votes": 1},
           "block": False, "lanes": [[{"n": 0}], [{"n": 12, "atLeast": 1, "by": "side", "after": True}]]}
    book, state = hb.HourBook(cfg), {}
    wrong = paper = opened = 0
    levels, seen, lost, fresh = {}, set(), {}, lambda: {n: [0, 0.0, 0.0, 0] for n in counts}
    groups = lambda i, symbol: (book.sets[i].side, (symbol, book.sets[i].side, book.sets[i].stop, book.sets[i].step))
    for i in range(20000):
        new, done = book.step(base + i, {s: rows[s][i] for s in names})
        for o in new:                                                     # opened before this candle's results are booked
            if o.judged or o.volume:
                want = tuple(levels.setdefault(g, fresh())[n][0] for g in groups(o.set_i, o.symbol) for n in counts)
                paper += not o.volume
                opened += bool(o.volume)
                wrong += (o.blocks != want) if o.volume else bool(o.blocks or o.backs)
                seen.add(want)
        for r in done:
            if r.volume:
                for n, x in (y for g in groups(r.set_i, r.symbol) for y in levels.setdefault(g, fresh()).items()):      # level, the open block's sum, the net since the losing block, results in the block
                    x[1] += r.net
                    x[3] += 1
                    if x[0]:
                        x[2] += r.net
                        if x[2] > 0:
                            x[:] = [0, 0.0, 0.0, 0]
                            continue
                    if x[3] == n:
                        if x[0]:
                            x[0] = min(3, x[0] + 1)
                        elif x[1] < 0:
                            x[0], x[2] = 1, x[1]
                        x[1], x[3] = 0.0, 0
                lost[r.set_i] = lost.get(r.set_i, 0) + 1
    fed = sum(got.losses > lost.get(key[2], 0) for key, got in book._backs.items())      # Relate: no Set carries more losses than its opened orders had
    apart = sum(len(set(x[:4])) > 1 or len(set(x[4:])) > 1 for x in seen)
    return not wrong and not fed and paper > 200 and opened > 100 and apart > 3, f"{opened} opened and {paper} on paper, {wrong} differ from the plain reading; {apart} moments at which the counts stand apart; {fed} Relate procedures with a loss that was none"


def a_procedure_picks_how_many_results_judge_it():
    """`windows`, `every` (owner 2026-12-31: "optimal N samples and recalc optimally after N samples"): Block -Overall and every size of a Block add follow each length on paper and judge by the one whose verdicts let through the
    most of the last sixty, chosen anew after `every` results. Both against a plain reading; the size of a raise after its own results (`weigh`); without the keys nothing changes."""
    rnd = random.Random(5)
    lengths, every, wrong, moved, before = (5, 10, 40), 7, 0, set(), 20
    pf = lambda rows: sum(x for x in rows if x > 0) >= 1.1 * -sum(x for x in rows if x < 0)
    passes = lambda rows, n: len(rows[-n:]) >= 5 and pf(rows[-n:])
    a, b = hb._Windowed(2, 1, 20, lengths, every), hb._Chosen(20, lengths, every)
    rows, let, last = [], {n: [] for n in lengths}, 20
    for k in range(3000):
        x = rnd.gauss(0.2 if k // 90 % 2 else -0.15, 1)
        parts = [x + d for d in ((0,) if k % 3 else (-0.5, 0.5))]
        wrong += a.works(1.1) != passes(rows, last)
        for part in parts:                                               # results of one hour are one
            b.push(k, part, 1.1)
        a.note(x, 1.1)
        for n in lengths:
            let[n].append(x if passes(rows, n) else 0.0)
        rows.append(x)
        if (k + 1) % every == 0:
            last = max(lengths, key=lambda n: (round(sum(let[n][-60:]), 9), -n))
        moved.add(last)
        if (k + 1) % every == 0:                                         # the hours' own choice comes one hour later: the last one is still open
            wrong += b.works(1.1, False) != passes(rows, before)
        else:
            wrong += b.last != last or b.works(1.1, False) != passes(rows, last)
            before = last
    edge = [round(hb._edge(x), 9) for x in ([2, -1], [1.5, -1], [3, -1], [1, -1], [1, -2], [], [1])]
    ok = not wrong and moved == {*lengths, 20} | set(lengths) and edge == [1.0, round(2 / 3, 9), round(4 / 3, 9), 0.0, 0.0, 0.0, 2.0]
    plain = hb.HourBook({**CONFIG, "overall": True})
    old = plain.overall[0][8] == () and hb.overall_of({"windows": [5, "x", 3, 600, 40]})[8:] == ((5, 40), 12, False, False, 0.0, False, 0.0, (0,), 0.0, None) and type(hb._Overall(1, 1, 30)) is hb._Overall
    return ok and old, f"3,000 results, {wrong} verdicts or lengths differ; lengths used {sorted(moved)}; worth {edge}; absent keys as before {old}"


def block_adds_come_at_once_and_with_room():
    """Owner 2026-12-31 ("Work out Block for consistent success"): `within` and `room` of `block`. An add is made, and followed, only so many candles after its order and only while its target is that far away after the cost; `times` is
    a size only. Everything else of an order stays."""
    base, rows = _falls(5, 14000)
    names = sorted(rows)
    def run(block):
        book, closed = hb.HourBook({**FLASH_CFG, "flash": {"trade": [2, 4, 6, 10], "tradeStops": [0.3, 0.5], "far": {"steps": [20], "stops": [0.5]}}, "block": {"auto": {"relations": ["overall"], "last": 5, "votes": 1, "ask": "strong", "atLeast": 0.1}, "sizes": [0.1, 0.25, 0.5], **block}}, 0.0012), []
        for i in range(14000):
            closed += book.step(base + i, {s: rows[s][i] for s in names})[1]
        return book, closed
    (book, free), (_, soon), (_, near), (_, twice) = run({}), run({"within": 2}), run({"within": 2, "room": 0.3}), run({"times": 2})
    same = all([r[:7] for r in x] == [r[:7] for r in free] for x in (soon, near, twice))
    wrong = late = tight = 0
    for a, b, c in zip(free, soon, near):
        early = [x[:3] for x in a.sizes if x[1] - a.entry_hour <= 2]
        wrong += [x[:3] for x in b.sizes] != early
        late += len(a.sizes) - len(early)
        s, e = book.sets[a.set_i], rows[a.symbol][a.entry_hour - base][3]
        want = []
        for x in early:
            if s.target / 100 - s.side * (rows[a.symbol][x[1] - base][3] / e - 1) < 0.0042:
                break
            want.append(x)
        wrong += [x[:3] for x in c.sizes] != want
        tight += len(early) - len(want)
    doubled = all(abs(x[3] - 2 * y[3]) < 1e-12 for a, b in zip(twice, free) for x, y in zip(a.sizes, b.sizes))
    return same and not wrong and doubled and late > 50 and tight > 20, f"{len(free)} orders, the same {same}; {late} adds too late, {tight} without room, {wrong} orders differ; twice the size {doubled}"


def small_steps_open_when_enough_coins_turn():
    """`flash.together` (2026-12-31): with one or two coins turning, the smallest TP steps lost in both years. They open only on a candle at which that many coins turn; on paper every order stays, and so do the larger steps."""
    base, rows = _falls(5, 14000)
    for s in sorted(rows)[:4]:                                            # a coin that goes on alone: its fall comes two candles later than the others'
        rows[s] = rows[s][:2] + rows[s][:-2]
    names = sorted(rows)
    def run(rule):
        book, out, closed = hb.HourBook({**FLASH_CFG, "flash": {"trade": [2, 4, 6, 10], "tradeStops": [0.3, 0.5], **rule}}, 0.0012), {}, []
        for i in range(14000):
            new, done = book.step(base + i, {s: rows[s][i] for s in names})
            closed += done
            if new:
                out[i] = [(o.symbol, book.sets[o.set_i].id, book.sets[o.set_i].step, o.volume) for o in new]
        return book, out, closed
    (_, free, all_), (_, held, some) = run({}), run({"together": {"steps": 4, "coins": 2}})
    shut = wrong = 0
    for i, rows_ in free.items():
        few = len({s for s, *_ in rows_}) < 2
        want = [(s, k, n, 0 if few and n <= 4 else v) for s, k, n, v in rows_]
        wrong += held.get(i) != want
        shut += sum(few and n <= 4 and v > 0 for _, _, n, v in rows_)
    ok = not wrong and shut > 5 and sum(v > 0 for x in held.values() for *_, n, v in x if n <= 4) > 5 and [r[:5] for r in all_] == [r[:5] for r in some]
    off = [hb.together_of(x) for x in (None, {}, {"together": {"enabled": False}}, {"together": {"coins": 1}}, {"together": {}})]
    return ok and off == [(0.0, 0)] * 4 + [(4.0, 3)], f"{len(free)} candles with orders, {wrong} differ, {shut} small orders kept on paper; settings {off}"


def a_fall_opens_as_no_more_positions_than_a_venue_takes():
    """`bundle` (owner 2026-12-31: "Bundle positions first"): what a candle asks for beyond that number opens as fewer. Every volume is in exactly one of them, the loss at the stops stays the same, a coin's parts never join another's, the one that
    stands for the others is a configured pair with the largest target, and up to the limit nothing changes. In the live book the Sets' own results stay untouched."""
    rnd, bad, less = random.Random(3), 0, 0
    pairs = [(n, x + 0.12) for n in (1.5, 2, 2.5, 3, 4, 5, 6, 8, 10) for x in (0.4, 0.45, 0.5)] + [(n, x + 0.12) for n in (12, 15, 18, 20, 25, 30, 35, 40) for x in (0.4, 0.5, 0.75, 1)]
    for turn in range(200):
        coins = rnd.choice((1, 3, 20, 58, 90))
        due = [((f"C{c}", 1, a), n, x, rnd.uniform(0.1, 5)) for c in range(coins) for a in (False, True) for n, x in pairs if rnd.random() < 0.5]
        got = hb.packed(due, 60, 0.0012)
        parts = sorted(k for _, _, ks in got for k in ks)
        bad += parts != list(range(len(due)))
        if len(due) <= 60:
            bad += [(k, v) for k, v, _ in got] != [(k, r[3]) for k, r in enumerate(due)]
            continue
        less += 1
        bad += len(got) > max(60, len({r[0] for r in due}))
        for lead, volume, ks in got:
            bad += any(due[k][0] != due[lead][0] for k in ks) or any((due[k][1], due[k][2]) > (due[lead][1], due[lead][2]) for k in ks)
            bad += abs(volume * (due[lead][2] + 0.12) - sum(due[k][3] * (due[k][2] + 0.12) for k in ks)) > 1e-9
    trail = hb.packed([(("A", 1, False), 0, 3.0, 1.0)] * 70, 60, 0.0012)
    base, rows = _falls(5, 9000)
    names = sorted(rows)
    cfg = {**FLASH_CFG, "flash": {"trade": [2, 4, 6, 10], "tradeStops": [0.3, 0.4, 0.5], "far": {"steps": [12, 20, 40], "stops": [0.5, 1]}}, "block": {"auto": {"relations": ["overall"], "last": 5, "votes": 1, "ask": "strong", "atLeast": 0.1}, "sizes": [0.1, 0.5]}}
    live = hl.HourLive(tempfile.mkdtemp(), lambda batch: [], tf=-10)
    live.book, plain = hb.HourBook({**cfg, "bundle": 20}), hb.HourBook(cfg)
    most = asked = adds = 0
    for i in range(9000):
        candles = {s: rows[s][i] for s in names}
        a, b = live.book.step(base + i, candles), plain.step(base + i, candles)
        bad += repr(a[1]) != repr(b[1])
        whole = live.bundles(a[0]) + live.add_bundles()
        due = live.fewer(whole)
        most, asked, adds = max(most, len(due)), max(asked, len(whole)), adds + sum(x.at >= 0 for x in due)
        bad += {x.set_id for x in due} - {x.set_id for x in whole} != set() or sorted(y for x in due for y in x.sets) != sorted(y for x in whole for y in x.sets) or any(hl.parse(x.set_id).stop - 0.12 > 4 * (hl.parse(x.set_id).target - 0.12) + 1e-9 for x in due)
    return not bad and less > 60 and len(trail) == 70 and asked > 40 and most <= 20 and adds and live.packed[0] > live.packed[1] > 0, f"200 candles, {less} over the limit; live at most {most} of {asked} positions at once, {adds} adds among them, {bad} wrong; {live.packed}"


def ten_second_block_adds_open_live():
    """The Block adds of the 10-second book reach the trader, on the candle they fall due and for twenty seconds. (Until 2026-12-31 its live book handed on the entries only: 63,820 adds of the replay, none of them live.) An add leaves
    with the orders it follows: its stop and its target at the venue are theirs, not its own distance from where it opened."""
    base, rows = _falls(5, 9000)
    cfg = {**FLASH_CFG, "block": {"at": 0.25, "volume": 1}}
    want, due = hb.HourBook(cfg), {}
    for i in range(9000):
        want.step(base + i, {s: rows[s][i] for s in rows})
        if want.adds:
            due[base + i] = {(o.symbol, want.sets[o.set_i].stop, want.sets[o.set_i].target, o.entry_hour) for o in want.adds}
    clock = [0.0]
    def fetch(batch):
        out = []
        for path, e in batch:
            a, b = int(e["startTime"]) // 10000, int(e["endTime"]) // 10000
            out.append((path, e, {"code": 0, "data": [[h * 10000, *rows[e["symbol"]][h - base]] for h in range(max(a, base), min(b, base + 8999, int(clock[0]) // 10 - 1) + 1)]}))
        return out
    live = hl.HourLive(tempfile.mkdtemp(), fetch, pause=lambda s: None, history_h=2000, tf=-10)
    live.configure(cfg, 0.0012)
    first, bad, seen, late = min(due) - 5, 0, 0, 0
    first = max(first, base + 1500)
    for h in range(first, min(first + 5000, base + 9000)):
        clock[0] = h * 10 + 13.0
        live.tick(list(rows), clock[0])
        now = [b for b in live.candidates(clock[0]) if b.at == h]
        got = {(b.symbol, b.stop, hl.parse(b.set_id).target, b.hour) for b in now}
        if h > first:
            bad += got != due.get(h, set())
            seen += len(got)
            bad += h > first + 1 and {(b.symbol, b.stop, hl.parse(b.set_id).target, b.hour) for b in live.candidates(clock[0]) if b.at == h - 1} != due.get(h - 1, set())      # a candle later they still wait
        if now:
            late += any(b.at == h for b in live.candidates(h * 10 + 29.0)) and not any(b.at == h for b in live.candidates(h * 10 + 31.0))
    def run(price):
        venue = HedgeVenue()
        p, _ = _pulse(venue, (1,))
        p.open.clear()
        hour = int(time.time()) // 10 - 3
        b = hl.Bundle(hl.bundle_id(1, 0.62, hour, 0.25, -10, 1.12), SYM, 1, 0.62, 1440, hour, ("a",), hour + 2, -10, 1.0)
        p.hours.due = {(SYM, b.set_id): b}
        p.hours.stop, p.hours.goal = (lambda *a: (hour + 2, price * 0.9938)), (lambda *a: price * 1.0112)
        p.place(SYM, 1, "t", 1.0, b.set_id)
        x = next(iter(p.open.values()), None)
        return x and (round(float(x.sl) / price, 4), round(float(x.tp) / price, 4))
    entry = 100.0
    ends = _isolated(lambda: run(entry / 1.004)), _isolated(lambda: run(entry / 1.02))      # its orders entered 0.4 % lower: theirs are 0.62 % under and 1.12 % over that; 2 % lower: their target is behind
    ok = bad == 0 and seen > 30 and late > 3 and ends[0] and abs(ends[0][0] - 0.9938) < 0.0004 and abs(ends[0][1] - 1.0112) < 0.0004 and ends[1] is None
    return ok, f"{seen} adds due live, {bad} candles differ from the replay, open 19 s and not 21 s {late} times; stop and target against their orders' entry {ends}"


def the_live_stop_of_a_ten_second_order_moves_as_in_the_replay():
    """The id of a position names how its stop moves, and the live stop of every open order stands after each candle where the replay has it: one that ran past its target follows, one that was 0.5 % ahead locks. Asked twice a candle, and
    again by an engine that started in between, which reads the whole way from the candles. One that runs on has no target at the venue."""
    base, rows = _falls(5, 9000)
    cfg = {**FLASH_CFG, "flash": {"trade": [2, 4, 6], "tradeFast": [], "tradeStops": [0.3, 0.5], "far": {"steps": [12, 60], "stops": [0.3, 0.5]}, "run": {"steps": 5, "give": 0.15, "ratio": 0.5}, "lock": {"above": 10, "from": 0.5, "at": 0.3}}}
    want, clock = hb.HourBook(cfg), [0.0]
    def fetch(batch):
        return [(path, e, {"code": 0, "data": [[h * 10000, *rows[e["symbol"]][h - base]] for h in range(max(int(e["startTime"]) // 10000, base), min(int(e["endTime"]) // 10000, base + 8999, int(clock[0]) // 10 - 1) + 1)]}) for path, e in batch]
    def start():
        live = hl.HourLive(tempfile.mkdtemp(), fetch, pause=lambda s: None, history_h=2000, tf=-10)
        live.configure(cfg, 0.0012)
        return live
    live, ids, bad, seen, kinds, first = start(), {}, 0, 0, set(), base + 1650
    for h in range(base, base + 4200):
        for o in want.step(h, {s: rows[s][h - base] for s in rows})[0]:
            ids[o.symbol, o.set_i, o.entry_hour] = want.sets[o.set_i]
        if h < first:
            continue
        if h == first + 1300:
            live = start()
        clock[0] = h * 10 + 13.0
        live.tick(list(rows), clock[0])
        for b in live.candidates(clock[0]):
            if b.hour == h and b.at < 0:
                kinds.add((hl.parse(b.set_id).move, hl.parse(b.set_id).closes, hl.state_of(b.set_id, pt.SetState).tp_pct < 1))
        for symbol, book in want._open.items():
            for i, row in book.items():
                s = want.sets[i]
                if s.step and row.entry_hour >= first - 1400:
                    name = hl.bundle_id(s.side, s.stop, row.entry_hour, False, -10, s.target, want.own_hours(s.stop, s.target), want.move_of(i))
                    for _ in range(2):
                        got = live.stop(symbol, name, row.entry)
                        bad += got is None or abs(got[1] - row.entry * (1 + s.side * row.level)) > row.entry * 1e-9
                    seen += row.level > 0
    shapes = {(m, c) for m, c, _ in kinds}
    ok = bad == 0 and seen > 2000 and shapes == {((0.15,), False), ((0.2,), False), ((), True), ((0.62, 0.42), True)} and all(near == closes for _, closes, near in kinds)
    return ok, f"{seen} moved stops compared, {bad} off; kinds of positions opened {sorted(shapes)}, a target at the venue only where the order closes there {all(near == closes for _, closes, near in kinds)}"


class BatchVenue(HedgeVenue):
    """A venue that takes up to five orders in one request, counts requests and keeps the moment each was sent."""
    TRAIL_BATCH = ENTRY_BATCH = 5
    LISTS_FIRED_ORDERS = True

    def __init__(self, px=100.0):
        super().__init__(px)
        self.sent = []

    def post(self, path, body):
        self.sent.append(("post", body["symbol"]))
        return super().post(path, body)

    def batch_place(self, orders):
        self.sent.append(("batch", *(o["type"] for o in orders)))
        self.batches.append(list(orders))
        rows = []
        for o in orders:
            row = self._new(o)
            if o["type"] == "MARKET":
                self._fill(row, self.px)
            rows.append({"orderId": row["orderId"], "clientOrderId": row["clientOrderId"], "symbol": row["symbol"], "code": 0})
        return {"code": 0, "data": {"orders": rows}}

    def delete(self, path, extra=None):
        self.sent.append(("delete", str(extra["orderId"])))
        return super().delete(path, extra)

    def batch_cancel(self, symbol, ids):
        self.sent.append(("cancel", symbol, *ids))
        return {i for i in ids if HedgeVenue.delete(self, "", {"orderId": i})["code"] == 0}

    def get(self, path, extra=None):
        if path.endswith("/trade/allOrders"):
            return {"code": 0, "data": {"orders": [dict(o) for o in self.orders.values()]}}
        return super().get(path, extra)


def active_ten_second_orders_are_handled_together():
    """Thirty ten-second positions (2027-01-01, "low latency .. for active orders handlings, updatings, closings"): every stop moves before the first old one is cancelled, five in a request; each old one is gone afterwards and none of ours
    is left unknown. The closes of one pass go out five in a request, the smallest targets first, before any stop moves; what they leave working is cancelled behind them, and at once for a coin that opens again. (Until then each position
    waited for the answers of the one before it: 60 of them were flat after 75 seconds, now after 4.)"""
    def run():
        venue, names = BatchVenue(), [f"C{i:02d}-USDT" for i in range(30)]
        p, _ = _pulse(venue, (1,))
        p.open.clear()
        pt.SYMBOLS[:] = names
        for n in names:
            p.contracts[n] = pt.Contract(n, 0.001, 0.001, 3, 2, 0.1, 150)
            p.px[n] = 100.0
        p.available = p.equity = 1e6
        p.ingest_ws_px = lambda: None
        hour, level = int(time.time()) // 10 - 1, [None]
        frame = p.hours.frames[-10] = hl.HourLive(tempfile.mkdtemp(), lambda b: [], tf=-10)
        bundles = [hl.Bundle(hl.bundle_id(1, 0.52, hour, False, -10, 1.32 + 0.1 * (i % 7), 0, (0.62, 0.42)), n, 1, 0.52, 1440, hour, ("a",), -1, -10, 1.0) for i, n in enumerate(names)]
        frame.due, frame.ready = {(b.symbol, b.set_id): b for b in bundles}, True
        for h in (p.hours, frame):
            h.stop, h.goal = (lambda s, i, e: (hour + (level[0] is not None), e * (1 - 0.0052 if level[0] is None else 1 + level[0]))), lambda *a: None
        for b in bundles:
            p.place(b.symbol, 1, "t", 1.0, b.set_id)
        opened = len(p.open)
        for n in names:
            p.px[n] = 100.7
        venue.px, level[0], venue.sent = 100.7, 0.0042, []
        t0 = time.time()
        while sum(float(x.sl or 0) > 100 for x in p.open.values()) < opened and time.time() - t0 < 20:
            p.manage()
        moves = [x for x in venue.sent if x[0] == "batch"]
        early = sum(x[0] in ("delete", "cancel") for x in venue.sent[:max(k for k, x in enumerate(venue.sent) if x[0] == "batch")]) if moves else -1
        for _ in range(opened + 5):
            p.manage()
        owned = {x.sl_oid for x in p.open.values()} | {x.tp_oid for x in p.open.values()}
        tidy = {o["orderId"] for o in venue.working()} == owned and all(x.sl_oid == x.sec_sl_oid for x in p.open.values())
        for n in names:
            p.px[n] = 100.1
        venue.px, venue.sent = 100.1, []
        last = {n: b for n, b in zip(names, bundles)}
        p.manage()
        flat = not p.open and not any(venue.net.values())
        closes = [x for x in venue.sent if x[0] == "batch"]
        first = [hl.parse(last[o["symbol"]].set_id).target for rows_ in venue.batches[-len(closes):] for o in rows_]
        single = sum(x[0] == "post" for x in venue.sent)
        left = len(venue.working())
        symbol = names[7]
        venue.sent = []
        again = hl.Bundle(hl.bundle_id(1, 0.52, hour + 1, False, -10, 1.32), symbol, 1, 0.52, 1440, hour + 1, ("a",), -1, -10, 1.0)
        frame.due = {(symbol, again.set_id): again}
        level[0] = None
        p.px[symbol] = venue.px = 100.0
        p.slot_rest = {}
        p.sweep_leftovers(symbol)
        swept = venue.sent[0][:2] == ("cancel", symbol) and not any(o["symbol"] == symbol for o in venue.working())
        for _ in range(len(names) + 3):
            p.manage()
        return opened, len(moves), early, tidy, flat, len(closes), single, first == sorted(first), left, swept, len(venue.working())
    opened, moves, early, tidy, flat, closes, single, smallest, left, swept, after = _isolated(run)
    ok = opened == 30 and moves == 6 and early <= 2 and tidy and flat and closes == 6 and single == 0 and smallest and left == 60 and swept and after == 0
    return ok, f"{opened} positions: stops moved in {moves} requests with {early} cancels before the last, old ones gone {tidy}; closed {flat} in {closes} requests and {single} single ones, smallest target first {smallest}; {left} orders left behind, a coin's own go at once {swept}, {after} at the end"


def an_open_loss_is_asked_back_once():
    """`relate.once` and `overall.volumes` (2027-01-01, owner: Relate and -Overall rest on the processed orders only, others run in between, "correct volumes .. relying to prev pos and losses .. back to positive"). Every volume an executed order asks for and
    every Block -Overall level against a plain reading kept beside the book: closed orders alone make the loss, what running orders ask for is not asked again, the orders of one candle share the rest; -Overall is back at zero when
    its orders are with the volume they had. Without the keys fifty orders of one candle each ask for the whole loss, and the loss of a raised order counts as one volume."""
    _, rows = _falls(11, 9000)
    base = {**FLASH_CFG, "flash": {"trade": [2, 4], "tradeStops": [0.3, 0.5]}, "relate": {"relations": ["step", "overall"], "active": [0, 1], "ratio": "back", "most": 6, "votes": 1, "last": 5, "atLeast": 0.1, "ask": "strong", "once": True},
            "overall": {"relations": ["type", "symbol+side+step"], "counts": [1, 3], "raise": ["type"], "levels": 3, "ratio": 0.5, "volumes": True}}
    def run(cfg):
        book = hb.HourBook(cfg)
        loss, count, out, mine, wrong, over, asked_, shared = {}, {}, {}, {}, 0, 0, 0, 0
        rounds, levels_wrong, raised_levels = {}, 0, 0
        once, volumes = cfg["relate"].get("once"), cfg["overall"].get("volumes")
        for i in range(9000):
            new, done = book.step(5_000_000 + i, {s: rows[s][i] for s in rows})
            new = [x for x in new if x.volume]
            keys = lambda x: [(name, active, (lambda s: (s.step, s.stop, s.side, 0) if name == "step" else 0)(book.sets[x.set_i])) for name in ("overall", "step") for active in (0, 1)]
            reach = lambda x: book.sets[x.set_i].step * 0.001
            together, claim = {}, {}
            for x in new:
                for k in keys(x):
                    together[k] = together.get(k, 0) + 1
            for x in new:
                want = [(min(6.0, max(0.0, loss.get(k, 0.0) - (out.get(k, 0.0) if once else 0)) / (together[k] if once else 1) / reach(x)) if count.get(k, 0) > k[1] else 0.0) for k in keys(x)]
                wrong += any(abs(a - b) > 1e-9 for a, b in zip(want, x.backs)) or len(x.backs) != 4
                asked_ += any(x.backs)
                for k, v in zip(keys(x), x.backs):
                    claim[k] = claim.get(k, 0.0) + v * reach(x)
                    shared += v > 0 and together[k] > 1
                s = book.sets[x.set_i]
                groups = [("type", n, (s.group, s.side)) for n in (1, 3)] + [("one", n, (x.symbol, s.side, s.stop, s.step)) for n in (1, 3)]
                levels_wrong += tuple(rounds.get(g, [0, 0, 0.0, 0.0])[0] for g in groups) != tuple(x.blocks)
                raised_levels += any(v > 1 for v in x.blocks)
                mine[x.symbol, x.set_i] = tuple(x.backs), tuple(x.blocks), groups
            over += sum(v + out.get(k, 0.0) > loss.get(k, 0.0) + 1e-9 for k, v in claim.items() if v)
            for k, v in claim.items():
                out[k] = out.get(k, 0.0) + v
            for x in done:
                if not x.volume:
                    continue
                backs, blocks, groups = mine.pop((x.symbol, x.set_i))
                for k, v in zip(keys(x), backs):
                    out[k] -= v * reach(x)
                    if x.net < 0:
                        count[k] = count.get(k, 0) + 1
                        loss[k] = loss.get(k, 0.0) - x.net * (1 + v)
                    elif count.get(k):
                        loss[k] -= x.net * (1 + v)
                        if loss[k] <= 0:
                            count[k], loss[k] = 0, 0.0
                for g, v in zip(groups, blocks):                       # level, results of the block, their sum, the net since the losing block
                    r, net = rounds.setdefault(g, [0, 0, 0.0, 0.0]), x.net * (1 + 0.5 * v if volumes else 1)
                    r[1], r[2] = r[1] + 1, r[2] + net
                    if r[0]:
                        r[3] += net
                        if r[3] > 0:
                            r[:] = [0, 0, 0.0, 0.0]
                            continue
                    if r[1] == g[1]:
                        if r[0]:
                            r[0] = min(3, r[0] + 1)
                        elif r[2] < 0:
                            r[0], r[3] = 1, r[2]
                        r[1], r[2] = 0, 0.0
        return wrong, levels_wrong, over, asked_, shared, raised_levels, book
    got = run(base)
    shut = run({**base, "lanes": [[{"n": 0, "atLeast": 1}], [{"n": 6, "atLeast": 1.0, "by": "symbol", "after": True}]]})      # a window that reads results after Relate: the orders it leaves on paper ask for nothing and teach nothing
    plain = run({**base, "relate": {k: v for k, v in base["relate"].items() if k != "once"}, "overall": {k: v for k, v in base["overall"].items() if k != "volumes"}})
    book = hb.HourBook(base)                                          # a coin that leaves with its order open: nobody brings that part back any more
    for i in range(9000):
        book.step(5_000_000 + i, {s: rows[s][i] for s in rows})
        if any(got_.out > 0 for got_ in book._backs.values()):
            break
    for s in list(book.bars):
        book.forget(s)
    gone = all(abs(x.out) < 1e-12 for x in book._backs.values()) and bool(book._backs)
    rest = hb._Back(5)                                                # 0.3 is the loss and 0.1 + 0.2 is asked for already, or the other way round: nothing is left, not 5e-17 of it
    rest.losses, asks = 1, []
    for rest.net, rest.out in ((-(0.1 + 0.2), 0.3), (-0.3, 0.1), (-1e-12, 0.0)):
        asks.append(rest.wants(0, 0.0, 1, 6.0, 0.01))
    crumbs = asks[0] == 0 and asks[1] == 6.0 and asks[2] > 0
    ok = crumbs and got[:3] == (0, 0, 0) and shut[:3] == (0, 0, 0) and shut[3] > 20 and plain[:2] == (0, 0) and plain[2] > 5 and got[3] > 40 and got[4] > 50 and got[5] > 50 and gone
    return ok, f"(asked otherwise than the plain reading, levels otherwise, candles asking for more than the loss, orders asking, of them together, raised twice and more): {got[:6]}, behind a window that shuts {shut[:6]}, without the two keys {plain[:6]}; a coin that left gives its part back {gone}, a loss all asked for leaves nothing {crumbs}"


def a_second_plain_book_finds_the_same_orders():
    """`scripts/flash_audit.py` (2027-01-01, owner: "audit for whole progresses .. all independent types and sets and relations .. calcs, volumes are fully correct"): the 10-second frame both demo overlays ship, once by the engine and once by
    a plain book without its code: the same orders, volumes, exits, results, Block sizes with their volumes, Relate and -Overall raises. A plain book with one rule read otherwise must not agree."""
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import flash_audit
    _, rows = _falls(7, 20000, lasts=(17, 30), second=95)
    for name, like in zip(("EEE", "FFF", "GGG", "HHH", "III", "JJJ", "KKK", "LLL"), ("AAA", "BBB", "CCC", "DDD") * 2):      # more coins that turn together
        rows[name + "-USDT"] = rows[like + "-USDT"]
    frames = []
    for name in ("overlay-bingx-x02.json", "overlay-bybit-x02.json"):
        with open(os.path.join(ROOT, "server", "pulse", name)) as f:
            frame = next(x for x in json.load(f)["hourSets"]["frames"] if x.get("tf") == "10s")
        frames.append({**frame, "enabled": True, "flash": {k: v for k, v in frame["flash"].items() if k != "rush"}})
    config, heard, closed = frames[0], {}, []
    # the falls of the test are few and small: windows short enough to open on them, and every second turn among them
    config = {**config, "flash": {**config["flash"], "together": {"steps": 50, "coins": 1}}, "lanes": [[{"n": 3, "below": 9, "by": "exit+side"}, {"n": 20, "atLeast": 1.0, "by": "all"}], [{"n": 20, "below": 9, "by": "side", "after": True}, {"n": 10, "atLeast": 1.0, "by": "exit+side", "after": True, "pause": 3, "next": 2}]],
              "relate": {**config["relate"], "ask": "strong", "atLeast": 0.1, "runs": [[0, 20]], "relations": ["overall", "type", "step", "set"]}, "axis": {**config["axis"], "last": [1, 2, 3], "judge": 5, "atLeast": 1.0, "proof": 0, "raise": ["type", "symbol", "step", "set"]}, "block": {**config["block"], "auto": {**config["block"]["auto"], "atLeast": 0.3, "votes": 1}}}

    class Heard(hb.HourBook):
        def _entries(self, symbol):
            got = super()._entries(symbol)
            if got:
                heard[symbol] = list(got)
            return got
    book = Heard(config, 0.0012)
    plain, other = flash_audit.PlainBook(config, book.sets), flash_audit.PlainBook({**config, "block": {**config["block"], "times": 2}}, book.sets)
    for i in range(20000):
        heard.clear()
        candles = {s: tuple(rows[s][i]) for s in rows}
        closed += book.step(5_000_000 + i, candles)[1]
        for x in (plain, other):
            x.step(5_000_000 + i, candles, dict(heard))
    bad, wrong = flash_audit.compare(book, closed, plain.closed, 0), flash_audit.compare(book, closed, other.closed, 0)
    lane, proven = hb._Axis(1, 40), []                                # a lane adds volume once it has ten hours of its own at PF 1.2, and while the newest forty read it
    for hour, net in enumerate([-1.0, *[1.0] * 9, *[-1.0] * 8, *[1.0] * 3]):
        lane.seen[0].push(hour, net)
        lane.open = 1
        proven.append(lane.working(1.2, 10) + 2 * lane.working(1.2, 0))
    good = [*[1] * 16, 0, 0, 0, 1, 1]                                # 9 hours of gain against 1 + 6 losses read 1.29, against 8 no more
    proofs = [x & 1 for x in proven] == [0] * 9 + good[9:] and [x >> 1 for x in proven] == good
    seed, results = random.Random(5), []                              # asked at result t: all of the last n lost = open for `next` results, else asked again after `pause` more
    lanes, states, due, shown = hb._Axis(2, 40), [], [0, 0], [0, 0]
    for t in range(400):
        results.append(seed.choice((-1.0, -1.0, 1.0)))
        lanes.push(t, results[-1], 0, (1, 2), 3, 2)
        for k, n in enumerate((1, 2)):
            if t == due[k]:
                shown[k] = int(len(results) >= n and max(results[-n:]) < 0)
                due[k] = t + (3 if shown[k] else 2 + 1)
        states.append(lanes.open == shown[0] + 2 * shown[1])
    one, sets = hb.HourBook(config), []                               # an open lane that lost adds nothing, its neighbours go on adding
    for got in one._axis_of(0, "AAA-USDT"):
        got.open = 0b101
        for hour in range(6):
            got.seen[0].push(hour, -1.0)
            got.seen[2].push(hour, 1.0)
        sets.append(round(one._lanes_of(0, "AAA-USDT")[1], 9))
    proofs = proofs and all(states) and sets == [round(config["axis"]["ratio"] * n, 9) for n in (0, 1, 1, 2, 3, 4)]
    partials, stats = book.partial[0], flash_audit.statistics(book, plain)
    opened, adds, raised = sum(x.volume > 0 for x in closed), sum(z[3] > 0 for x in closed if x.volume for z in x.sizes), sum(x.raised > 0 for x in closed if x.volume)
    ok = frames[0] == frames[1] and not stats and proofs and partials > 100 and not any(bad.values()) and wrong["Block sizes"] > 0 and opened > 100 and adds > 10 and raised > 10
    return ok, f"{len(closed)} orders, {opened} opened, {adds} adds, {raised} raised, {partials} with a partial of Axis, proof as written {proofs} {proven}: statistics that differ {stats}, orders {bad}; with another Block volume {wrong}; both overlays ship the same frame {frames[0] == frames[1]}"


def _opened(cfg, base, rows):
    book, out = hb.HourBook(cfg), []
    for i in range(len(next(iter(rows.values())))):
        out += book.step(base + i, {s: rows[s][i] for s in rows})[0]
    return out


def ten_second_candles_live_equal_the_replay():
    """The 10-second frame in the engine: what is due after each candle is what the replay opened on it, for 20 seconds and no longer; a coin outside the universe lends its candles as a major and opens
    nothing; a restart weeks later keeps the results the windows judge by; Gate's answers are read in BingX's shape, 1000PEPE as a thousand PEPE; the id names seconds and the four-hour hold."""
    base, rows = _falls(5, 9000)
    cfg = {**FLASH_CFG, "lanes": [[{"n": 30, "atLeast": 1.0, "by": "exit+side"}, {"n": 20, "below": 1.0, "by": "all"}]]}
    mine = ["AAA-USDT", "BBB-USDT", "BTC-USDT"]
    want, due = hb.HourBook(cfg), {}
    for i in range(9000):
        for o in want.step(base + i, {s: rows[s][i] for s in rows}, set(mine))[0]:
            if o.volume:
                due.setdefault(base + i, set()).add((o.symbol, want.sets[o.set_i].id))
    clock, asked = [0.0], set()
    def fetch(batch):
        out = []
        for path, e in batch:
            a, b = int(e["startTime"]) // 10000, int(e["endTime"]) // 10000
            asked.add((e["interval"], e["symbol"]))
            out.append((path, e, {"code": 0, "data": [[h * 10000, *rows[e["symbol"]][h - base]] for h in range(max(a, base), min(b, base + 8999, int(clock[0]) // 10 - 1) + 1)]}))
        return out
    folder, first = tempfile.mkdtemp(), base + 1600
    def start():
        live = hl.HourLive(folder, fetch, history_h=8640, pause=lambda s: None, tf=-10)
        live.configure(cfg, 0.0012)
        return live
    live, bad, seen, late = start(), 0, 0, 0
    for h in range(first, base + 9000):
        clock[0] = h * 10 + 13.0
        live.tick(mine, clock[0])
        now = live.candidates(clock[0])
        new = {(b.symbol, i) for b in now if b.hour == h for i in b.sets}
        bad += new != due.get(h, set()) and h > first
        seen += len(new)
        if new:
            b = next(b for b in now if b.hour == h)
            late += (b.symbol, b.set_id) in {(x.symbol, x.set_id) for x in live.candidates(h * 10 + 29.0)} and not live.candidates(h * 10 + 31.0)
            got = hl.parse(b.set_id)
            bad += got.tf != -10 or got.hold != 1440 or hl.state_of(b.set_id, pt.SetState).hold_bars != 240 or live.stop(b.symbol, b.set_id, rows[b.symbol][h - base][3]) is None
    windows = lambda book: {k: list(v.rows) for k, v in book._groups.items()}
    live._keep()
    kept, again = windows(live.book), start()
    far = base + 8999 + 60480                                             # a week later: another day of quiet candles
    calm = {s: [(100.0, 100.01, 99.99, 100.0, 30.0)] * 1 for s in rows}
    def quiet(batch):
        return [(p, e, {"code": 0, "data": [[h * 10000, *calm[e["symbol"]][0]] for h in range(int(e["startTime"]) // 10000, min(int(e["endTime"]) // 10000, far) + 1)]}) for p, e in batch]
    again.fetch, again.history_h = quiet, 8640
    again.tick(mine, far * 10 + 13.0)
    stays = again.ready and windows(again.book) == kept and sum(map(len, kept.values())) > 30 and again.book.hour == far
    names, get = {"BTC_USDT", "PEPE_USDT"}, hl._get
    hl._LISTED.update(at=time.time(), names=names)
    try:
        hl._get = lambda url, *a: [{"t": 5000, "o": "1", "h": "3", "l": "0.5", "c": "2", "sum": "700"}] if "contract=PEPE_USDT" in url and "interval=10s" in url else []
        answers = {e["symbol"]: a for _, e, a in hl.gate_fetch([(hl.PATH, {"symbol": x, "interval": "10s", "startTime": "5000000", "endTime": "5009999"}) for x in ("1000PEPE-USDT", "XYZ-USDT")])}
    finally:
        hl._get = get
        hl._LISTED.update(at=0.0, names=set())
    gate = hl.rows_of(answers["1000PEPE-USDT"].get("data"), -10) == {500: [1000.0, 3000.0, 500.0, 2000.0, 0.35]} and bool(answers["XYZ-USDT"].get("error"))
    total = sum(len(v) for k, v in due.items() if k > first)
    files = [f for f in os.listdir(folder) if not f.endswith(".state")]
    alien = not any(s in str(due) for s in ("ETH-USDT", "SOL-USDT")) and ("10s", "ETH-USDT") in asked
    return bad == 0 and seen >= total > 20 and late and stays and gate and not files and alien, \
        f"{seen} orders due live, {total} in the replay, {bad} candles differ; open 19 s and not 21 s after {late} times; results kept over a week {stays}; Gate read {gate}; candle files {files}; majors only lend candles {alien}"


def a_young_position_is_booked_by_its_own_fill():
    """A 10-second position whose own stop or target filled leaves the book with the next read of the venue, not after three minutes; without such a fill it waits: a new one can be missing from the list."""
    def run(fill, others, age):
        venue = HedgeVenue()
        p, _ = _pulse(venue, (1,))
        p.open.clear()
        hour = int(time.time()) // 10 - 1
        b = hl.Bundle(hl.bundle_id(1, 0.62, hour, tf=-10, target=0.52), SYM, 1, 0.62, 1440, hour, ("a",), tf=-10)
        p.hours.due = {(SYM, b.set_id): b}
        p.place(SYM, 1, "t", 1.0, b.set_id)
        pos = next(iter(p.open.values()))
        pos.opened_at = time.time() - age
        if fill:
            venue.trigger(pos.tp_oid if fill == "tp" else pos.sl_oid, 100.52 if fill == "tp" else 99.38)
        venue.net[SYM, "LONG"] = 0.0
        if others:
            venue.net["OTHER-USDT", "LONG"] = 1.0                      # the list is not empty, only this side is gone
        for _ in range(3):
            p.adopt_exchange_positions()
        last = p.closed[-1] if p.closed else None
        return len(p.open), last and last.reason
    got = [_isolated(lambda f=f, o=o, a=a: run(f, o, a)) for f, o, a in (("tp", True, 30), ("sl", True, 30), ("tp", False, 30), ("", True, 30), ("", False, 30), ("tp", True, 2))]
    want = [(0, "tp"), (0, "sl"), (0, "tp"), (1, None), (1, None), (1, None)]
    return got == want, f"(open, reason) {got}"


def an_entry_never_runs_after_a_price_that_left():
    """The replay enters at the candle's close. More than half the target worse than it, the order waits; back within, or better, it opens; a trailing order and a Block add have no target to lose."""
    def run():
        out = []
        for side, price, target, add in ((1, 100.4, 0.62, 0), (1, 100.3, 0.62, 0), (1, 99.0, 0.62, 0), (-1, 99.6, 0.62, 0), (-1, 99.7, 0.62, 0), (-1, 101.0, 0.62, 0), (1, 100.4, 0.0, 0), (1, 100.4, 0.62, 1)):
            venue = HedgeVenue()
            p, _ = _pulse(venue, (1,))
            p.open.clear()                                             # nothing of the case before
            hour, book = 500000, hb.HourBook({"enabled": True})
            p.hours.book, p.hours.ready = book, True
            book.bars[SYM], book.last[SYM], book.hour = tuple([100.0] for _ in range(4)) + ([1.0],), hour, hour
            b = hl.Bundle(hl.bundle_id(side, 3.0, hour, bool(add), 60, target), SYM, side, 3.0, 240, hour, ("a",))
            p.hours.due = {(SYM, b.set_id): b}
            p.px[SYM] = venue.px = price
            late = p.hours.too_late(SYM, b.set_id, price)
            if not add:
                p.place(SYM, side, "t", 1.0, b.set_id)
            out.append((late, len(p.open) if not add else 0))
            if late:
                p.px[SYM] = venue.px = 100.0
                p.place(SYM, side, "t", 1.0, b.set_id)
                out[-1] += (len(p.open),)
        return out
    got = _isolated(run)
    want = [(True, 0, 1), (False, 1), (False, 1), (True, 0, 1), (False, 1), (False, 1), (False, 1), (False, 0)]
    return got == want, f"(late, opened, opened once the price is back) {got}"


def the_newest_signals_are_read_without_the_older_ones():
    """last_states of every extra source equals the tail of the whole series, and takes no window sums of bars nobody asks for."""
    import signal_sources as ss
    rows = _history(9, 700, 2)
    same, signals, sums, real = True, 0, [0, 0], ss.math
    for data in rows.values():
        for end in range(90, 700, 23):
            t, o, h, l, c, v = map(list, zip(*data[max(0, end - 300):end]))
            times = [x * 900000 for x in t]
            for source in sorted(ss.EXTRA_SOURCES):
                for name in ss.RANGES:
                    whole = ss.states(c, source, name, h, l, v, o, times)
                    for count in (1, 2, 9):
                        same = same and ss.last_states(c, source, name, h, l, v, o, times, count) == whole[-count:]
                    signals += any(whole[-9:])
    t, o, h, l, c, v = map(list, zip(*rows["S0"][:300]))
    for k, read in enumerate((ss.states, ss.last_states)):
        ss.math = types.SimpleNamespace(**{x: getattr(real, x) for x in dir(real) if x != "fsum"}, fsum=lambda x, k=k: (sums.__setitem__(k, sums[k] + 1), real.fsum(x))[1])
        try:
            read(c, "trend-eff", "medium", h, l, v, o, t)
        finally:
            ss.math = real
    return same and signals > 100 and sums[1] <= 2 < sums[0], f"equal {same}, {signals} tails with a signal, window sums of trend-eff {sums[0]} -> {sums[1]}"


def a_book_is_marked_with_the_rules_that_made_it():
    """x02 2026-12-26 04:40: hour_book.py changed while the engine ran; it kept its book under the key of the NEW file, the next engine went on from a book without the new attributes and
    stood still. The key is of the rules this process loaded, whatever the file says now."""
    live = hl.HourLive(tempfile.mkdtemp(), lambda *a: None)
    before, there = live._state_key(), hb.__file__
    changed = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False)
    changed.write("# another version")
    changed.close()
    try:
        hb.__file__ = changed.name
        after = live._state_key()
    finally:
        hb.__file__ = there
        os.unlink(changed.name)
    rules, hl.RULES = hl.RULES, b"another version"
    try:
        other = live._state_key()
    finally:
        hl.RULES = rules
    return before == after != other, f"the file changed under it: same key {before == after}; other rules loaded: other key {other != before}"


def a_restart_goes_on_from_the_kept_book():
    """The book kept on disk and read again after a gap gives the orders of a book that never stopped, without replaying; other settings, a torn file or too long a gap replay."""
    history = _history(5, 1300)
    end = history["S0"][-1][0] + 1
    one = {**CONFIG, "lanes": [[{"n": 6, "below": 1.0}]]}
    names = sorted(history)
    folders = []

    def run(gap=0, other=None, torn=False):
        folder = tempfile.mkdtemp()
        folders.append(folder)
        venue = _Klines(history)
        make = lambda: hl.HourLive(folder, venue, history_h=5000, pause=lambda s: None)
        live, out, cost, cfg, stop = make(), [], None, one, end - 250
        for hour in range(end - 300, end + 1):
            if stop <= hour < stop + gap:
                continue
            venue.now = hour * 3600 + 10
            again = gap and hour == stop + gap
            if again:
                if torn:
                    with open(live._state_file(), "rb") as f:
                        body = f.read()
                    with open(live._state_file(), "wb") as f:
                        f.write(body[:len(body) // 2])
                live, cfg = make(), other or one
            live.configure(cfg, 0.0012)
            step, steps = hb.HourBook.step, [0]
            hb.HourBook.step = lambda self, *a, **k: (steps.__setitem__(0, steps[0] + 1), step(self, *a, **k))[1]
            try:
                live.tick(names, venue.now)
            finally:
                hb.HourBook.step = step
            cost = steps[0] if again else cost
            live.tick(names, venue.now + 30)                               # the quiet part of the candle: the book is kept
            out.append((hour, sorted((b.symbol, b.set_id, b.sets) for b in live.candidates(venue.now))))
        return out, cost, live.ready
    try:
        whole = run()[0]
        kept, short, other, torn = run(7), run(1), run(7, {**one, "stops": [3.0]}), run(7, torn=True)
    finally:
        for f in folders:
            shutil.rmtree(f, ignore_errors=True)
    late = lambda rows, gap: [x for x in rows if x[0] >= end - 250 + gap]
    orders = sum(len(x) for _, x in late(whole, 7))
    same = [late(kept[0], 7) == late(whole, 7), late(short[0], 1) == late(whole, 1), late(torn[0], 7) == late(whole, 7)]
    ok = all(same) and kept[2] and orders > 10 and (kept[1], short[1]) == (8, 2) and other[1] > 900 and torn[1] > 900
    return ok, f"equal after 7 / 1 missed candles and a torn file {same}, {orders} positions after the restart, candles stepped {kept[1]} / {short[1]}, other settings {other[1]}, torn file {torn[1]}"


def a_symbol_the_venue_does_not_list_is_never_asked_for():
    """x02, 2026-12-25: ICP is not on the demo venue; each request for it was an error and five of them closed the candle path for 15 minutes."""
    def run():
        p, venue = _pulse(HedgeVenue(), (1,))
        asked, names = [], pt.SYMBOLS[:]
        pt.SYMBOLS[:] = [SYM, "GONE-USDT"]
        try:
            p.api = types.SimpleNamespace(path_cd={}, gather_public=lambda batch, *a, **k: asked.extend(x[1]["symbol"] for x in batch) or [])
            p.ensure_max_leverage = lambda s, **k: asked.append(s)
            p._load_lev_file = lambda: None
            p.lev_map, p.lev_max = {SYM: 100}, {SYM: 100}
            p.target_leverage = lambda *a: 100
            for k in range(4):
                p._lev_rot_ts, real = 0, pt.time.time
                pt.time.time = lambda k=k, real=real: real() + 90 * k
                try:
                    p.set_leverage()
                finally:
                    pt.time.time = real
            p.kline_ban, p.kline_ts_tf = 0, {tf: {} for tf in pt.TF_EVERY}
            p.refresh_klines()
        finally:
            pt.SYMBOLS[:] = names
        return asked
    asked = _isolated(run)
    return SYM in asked and "GONE-USDT" not in asked, f"{len(asked)} requests, symbols {sorted(set(asked))}"


def frames_run_beside_the_hour():
    """The hour and a five-minute frame in one engine: each asks for its own candles and opens what its own replay opens, with one volume per path that passed; stops, targets and
    taken orders go to the frame the id names; a frame switched off opens nothing and still trails what is open; an unknown frame never answers from another one's candles."""
    history = _history(5, 2900, 4)
    end = history["S0"][-1][0] + 1
    frame = {"tf": 5, "volumes": [3, 5], "stops": [3], "steps": [12], "slRatios": [2], "lanes": [[{"n": 6, "below": 1.0}]], "paths": [[[{"n": 8, "below": 1.0, "by": "stop+side"}]]]}
    cfg = {**CONFIG, "lanes": [[{"n": 6, "below": 1.0}]], "frames": [frame, {"tf": 15, "enabled": False}, {"tf": 7}]}
    want, opened, _ = _runs({**frame, "enabled": True}, history)
    due = {}
    for o in want.executable(opened):
        due.setdefault(o.entry_hour, []).extend([(o.symbol, want.sets[o.set_i].id, False)] * o.volume)
        if o.add:
            due.setdefault(o.add_hour, []).extend([(o.symbol, want.sets[o.set_i].id, True)] * o.volume)
    venue = _Klines(history)
    live = hl.HourLive(tempfile.mkdtemp(), venue, history_h=5000, pause=lambda s: None)
    live.configure(cfg, 0.0012)
    names, bad, seen, held, routed = sorted(history), 0, 0, None, 0
    five = live.frames[5]
    for candle in range(end - 300, end - 99):
        venue.now = candle * 300 + 10
        five.tick(names, venue.now)
        now = live.candidates(venue.now)
        bad += sorted((b.symbol, i, hl.is_add(b.set_id)) for b in now for i in b.sets) != sorted(due.get(candle - 1, [])) or any(b.tf != 5 for b in now)
        seen += sum(len(b.sets) for b in now)
        for b in now:
            got = hl.parse(b.set_id)
            entry = history[b.symbol][b.hour - 1000][4]
            at = live.stop(b.symbol, b.set_id, entry)
            fixed = got.target > 0
            routed += at is not None and at[0] == candle - 1 and live.sets_of(b.symbol, b.set_id) == b.sets and (not fixed or abs(at[1] / entry - 1 + b.side * b.stop / 100) < 1e-9)
            routed -= hl.state_of(b.set_id, pt.SetState).hold_bars != 1200
            held = held or (b if not b.at >= 0 else None)
            live.take(b.symbol, b.set_id)
        bad += len(live.candidates(venue.now))
        bad += held is not None and live.stop(held.symbol, held.set_id.replace(":5m:", ":15m:"), 100.0) is not None
    asked = {i for i, _ in venue.kinds}
    fresh = hl.Bundle(hl.bundle_id(1, 3.0, five.book.hour, False, 5), names[0], 1, 3.0, 240, five.book.hour, ("x",))
    five.due = {(fresh.symbol, fresh.set_id): fresh}
    waiting = len(live.candidates(venue.now)) == 1                        # an order is due at the moment the frame is switched off
    keep, live.book, live.ready = (live.book, live.ready), five.book, True
    alien = live.stop(held.symbol, held.set_id.replace(":5m:", ":15m:"), 100.0) is None      # the hour's own book is ready, and still does not answer for a frame that does not run
    live.book, live.ready = keep
    live.configure({**cfg, "frames": []}, 0.0012)
    five.tick(names, venue.now)
    silent = not live.candidates(venue.now) and sum(len(v) for k, v in due.items() if end - 101 < k < end) > 5
    for candle in range(end - 99, end + 1):                               # it goes on reading candles, and orders its Sets would open stay unopened
        venue.now = candle * 300 + 10
        five.tick(names, venue.now)
        silent = silent and not live.candidates(venue.now)
    off = waiting and alien and silent and five.closing and live.stop(held.symbol, held.set_id, 100.0) is not None
    live.configure(cfg, 0.0012)
    again = not five.closing and five.phase == "history"
    count = sum(len(v) for k, v in due.items() if end - 301 <= k <= end - 101)
    return bad == 0 and seen == count > 20 and routed > 10 and asked == {"5m"} and list(live.frames) == [5] and off and again, \
        f"{seen} volumes of {count} due, {bad} candles differ, {routed} routed to their frame, asked for {asked}, off keeps its stops {off}, on again {again}"


def an_order_left_working_is_no_close_by_hand():
    """Two parts on one side: the stop of the first fills and, before it is cancelled, its target takes the second part's quantity. The second closes at that fill, scored, and the
    symbol keeps trading; a part that leaves with no order of ours filled is still a close by hand."""
    def run(ours):
        venue = HedgeVenue()
        p, _ = _pulse(venue, (1,))
        p.__dict__.pop("manual_rest", None)
        hour = 500000
        bundles = [hl.Bundle(hl.bundle_id(1, x, hour, target=1.92), SYM, 1, x, 240, hour, ("a",)) for x in (2.0, 4.0)]
        p.hours.due = {(b.symbol, b.set_id): b for b in bundles}
        for conf, s, d, why, sid in p.hour_candidates((hour + 1) * 3600 + 20).values():
            p.place(s, d, why, conf, sid)
        first, second = (next(x for x in p.open.values() if x.set_id == b.set_id) for b in bundles)
        venue.trigger(first.sl_oid, 98.0)
        if ours:
            venue.trigger(first.tp_oid, 101.92)
        else:
            venue.net[SYM, "LONG"] = 0.0
        p.close_from_venue(first, "stale")
        p.drop_ghost(second, "stale")
        last = p.closed[-1] if p.closed else None
        return len(p.open), last and (last.set_id == second.set_id, last.reason, round(last.exit, 2)), bool(p.__dict__.get("manual_rest"))
    try:
        ours, hand = _isolated(lambda: run(True)), _isolated(lambda: run(False))
    finally:
        if os.path.exists(pt.MANUAL_REST_PATH):
            os.remove(pt.MANUAL_REST_PATH)                                 # the rest it asked for would hold the next check's entries
    return ours == (0, (True, "tp", 101.92), False) and hand[0] == 0 and hand[2], f"our own order took it {ours}; by hand {hand}"


def a_moved_stop_survives_a_crash():
    """The process dies right after a trailing stop moved; the new order fills while nothing runs. The next process knows its number: a stop, not a close by hand."""
    def run():
        venue = HedgeVenue()
        p, _ = _pulse(venue, (1,))
        b = hl.Bundle(hl.bundle_id(1, 3.0, 500000), SYM, 1, 3.0, 240, 500000, ("a",))
        p.hours.due = {(b.symbol, b.set_id): b}
        for conf, s, d, why, sid in p.hour_candidates(500001 * 3600 + 20).values():
            p.place(s, d, why, conf, sid)
        pos = next(x for x in p.open.values() if x.set_id == b.set_id)
        p.px[SYM] = venue.px = 110.0
        p._trail_control_next = pos.ctrl_sync_after = 0
        moved = p.replace_sl(pos, 106.0)
        kept = next(x for x in json.load(open(pt.OPEN_PATH)).values() if x["set_id"] == b.set_id)
        return moved, kept["sl_oid"] == pos.sl_oid, venue.orders[str(kept["sl_oid"])]["status"], kept["sl"], list(kept) == list(pt.Position.__dataclass_fields__)
    got = _isolated(run)
    return got == (True, True, "NEW", 106.0, True), f"moved, saved number, its order, saved level, every field kept: {got}"


def a_part_that_left_gets_no_new_stop():
    """Two parts on one side. The first one's stop fills on the venue; the trail then moves it, before or while the fill happens: no new stop may work for it, the second part's quantity
    stays whole. And a part whose quantity another order did take holds, after a minute, what the venue holds, so its stop can move again."""
    def run(late):
        venue = HedgeVenue()
        p, _ = _pulse(venue, (1,))
        hour = 500000
        bundles = [hl.Bundle(hl.bundle_id(1, x, hour), SYM, 1, x, 240, hour, ("a",)) for x in (2.0, 4.0)]
        p.hours.due = {(b.symbol, b.set_id): b for b in bundles}
        for conf, s, d, why, sid in p.hour_candidates((hour + 1) * 3600 + 20).values():
            p.place(s, d, why, conf, sid)
        first, second = (next(x for x in p.open.values() if x.set_id == b.set_id) for b in bundles)
        old, whole = first.sl_oid, second.qty
        if late:                                                           # it fills after the new stop is accepted, before the old one is cancelled
            real = venue.delete
            def delete(path, extra=None):
                if str(extra["orderId"]) == old and venue.orders[old]["status"] == "NEW":
                    venue.trigger(old, 98.0)
                return real(path, extra)
            venue.delete = delete
        else:
            venue.trigger(old, 98.0)
        p.px[SYM] = venue.px = 110.0
        p._trail_control_next = first.ctrl_sync_after = 0
        sent = len(venue.posts)
        moved = p.replace_sl(first, 106.0)
        sent = len(venue.posts) - sent
        stops = [o for o in venue.working() if o["type"].startswith("STOP") and abs(float(o["quantity"]) - first.qty) < 1e-9 and o["orderId"] != second.sl_oid]
        booked = p.close_from_venue(first, "partial-reconcile") and (p.closed[-1].reason, p.closed[-1].exit)
        held = round(venue.net[SYM, "LONG"] / whole, 6)
        venue.net[SYM, "LONG"] = round(whole * 0.75, 9)                      # another order took a quarter of the second part
        p.reconcile_parts(SYM, "LONG", venue.net[SYM, "LONG"], 0.0, "")
        soon = round(second.qty / whole, 6)
        p.short_since = {k: v - 61 for k, v in p.short_since.items()}
        p.reconcile_parts(SYM, "LONG", venue.net[SYM, "LONG"], 0.0, "")
        return moved, sent, len(stops), booked, held, soon, round(second.qty / whole, 6), round(second.close_filled_qty / whole, 6), p.is_open(second)
    got = [_isolated(lambda: run(late)) for late in (False, True)]
    return got == [(False, n, 0, ("sl", 98.0), 1.0, 1.0, 0.75, 0.25, True) for n in (0, 1)], f"moved, orders sent, stops left for it, booked, second part held, after a second, after a minute, taken, open: {got}"


def a_left_over_order_explains_the_parts_it_closed():
    """The stop of one part fills and so does its target before it is cancelled: the target took other parts' quantity. The parts it took are out at that price at once, the others keep a
    whole quantity and nothing reads as closed by hand (which held symbol and direction for four hours). It may close several smaller parts or a piece of one, also when nothing is left
    on the side; a part opened after it was cancelled never lost anything to it."""
    def run(case):
        venue = HedgeVenue()
        p, _ = _pulse(venue, (1,))
        hour = 500000
        bundles = [hl.Bundle(hl.bundle_id(1, stop, hour, False, 60, target, 0), SYM, 1, stop, 240, hour, ids) for stop, target, ids in
                   ((2.0, 1.0, ("a", "b") if case in ("small", "piece") else ("a",)), (4.0, 0.0, ("a",)), (6.0, 0.0, ("a",)))]
        p.hours.due = {(b.symbol, b.set_id): b for b in bundles}
        for conf, s, d, why, sid in p.hour_candidates((hour + 1) * 3600 + 20).values():
            p.place(s, d, why, conf, sid)
        first, second, third = (next(x for x in p.open.values() if x.set_id == b.set_id) for b in bundles)
        q = third.qty
        if case == "piece":
            for x in (second, third):
                venue.net[SYM, "LONG"] += x.qty * 2
                x.qty *= 3
        venue.trigger(first.sl_oid, 98.0)
        if case != "later":
            venue.trigger(first.tp_oid, 101.0)
        else:                                                              # nothing was left over: the shortage is another's, the order's own fill is older than the parts
            venue.orders[first.tp_oid].update(status="FILLED", avgPrice="101", executedQty=str(q))
            venue.net[SYM, "LONG"] = round(venue.net[SYM, "LONG"] - q, 9)
            for x in (second, third):
                x.opened_at = time.time() + 60
        if case == "flat":
            venue.trigger(venue._new({"symbol": SYM, "positionSide": "LONG", "side": "SELL", "type": "MARKET", "quantity": venue.net[SYM, "LONG"]})["orderId"], 101.0)
            venue.orders[first.tp_oid]["executedQty"] = str(2 * q)
        if case in ("flat", "small"):
            for x in (third, second, first):                              # the book's order is not the order of the fills
                p.drop_ghost(x, "stale")
        else:
            p.reconcile_parts(SYM, "LONG", venue.net[SYM, "LONG"], 0.0, "")
        left = sum(x.qty for x in p.parts(SYM, "LONG"))
        return [(x.reason, x.exit) for x in p.closed], round(left / q, 6), round(venue.net[SYM, "LONG"] / q, 6), sorted(getattr(p, "manual_rest", {}))
    got = {case: _isolated(lambda: run(case)) for case in ("one", "flat", "small", "piece", "later")}
    sl, tp = ("sl", 98.0), ("tp", 101.0)
    want = {"one": ([sl, tp], 1.0, 1.0, []), "flat": ([sl, tp, tp], 0.0, 0.0, []), "small": ([sl, tp, tp], 0.0, 0.0, []), "piece": ([sl], 4.0, 4.0, []), "later": ([sl], 2.0, 1.0, [])}
    return got == want, "; ".join(f"{k}: {v}" + ("" if v == want[k] else f" WANTED {want[k]}") for k, v in got.items())


def an_engine_can_sign_with_a_tag_of_its_own():
    """Another program on the account signs with Gx01. With PULSE_ORDER_TAG the engine signs otherwise and never takes that program's orders for its own; a bad tag changes nothing."""
    code = "import pulse_trader as t; p = t.Pulse.__new__(t.Pulse); print(t.TAG, p.cid_ours('gx01ktb9f5sg35bp'), p.cid_ours(t.TAG + 'oabc'))"
    got = [subprocess.run([sys.executable, "-B", "-c", code], cwd=os.path.dirname(os.path.abspath(pt.__file__)), capture_output=True, text=True,
                          env={**os.environ, "PULSE_CONN": "bingx-x01", "PULSE_ORDER_TAG": tag}).stdout.split()[-3:] for tag in ("", "Gh01", "bad tag")]
    return got == [["Gx01", "True", "True"], ["Gh01", "False", "True"], ["Gx01", "True", "True"]], f"{got}"


def trailing_stops_move_together():
    """Eight parts on one side want a higher stop in the same pass. Two requests place the new stops and two take the old ones away, instead of sixteen; one part whose old stop fills on the
    way, one the venue refuses and one whose answer is lost end exactly as they do one by one: no second stop for a part that left, the refused one alone, the lost one looked up."""
    class Venue(HedgeVenue):
        TRAIL_BATCH = 5
        def __init__(self):
            super().__init__()
            self.cancels, self.late, self.refuse, self.lost = [], "", False, False
        def batch_place(self, orders):
            r = super().batch_place(orders)
            if self.late:
                self.trigger(self.late, 98.0)
                self.late = ""
            if self.refuse:
                self.refuse = False
                row = r["data"]["orders"][0]
                self.orders[row["orderId"]]["status"] = "REJECTED"
                r["data"]["orders"][0] = {"code": 101400, "msg": "stop price", "clientOrderID": row["clientOrderID"], "symbol": row["symbol"]}
            return {"code": -1, "error": True, "msg": "timeout"} if self.lost else r
        def batch_cancel(self, symbol, ids):
            self.cancels.append(list(ids))
            return {i for i in ids if self.delete("", {"orderId": i})["code"] == 0}
    def run(case):
        venue = Venue()
        p, _ = _pulse(venue, (1,))
        hour = 500000
        bundles = [hl.Bundle(hl.bundle_id(1, x, hour), SYM, 1, x, 240, hour, ("a",)) for x in (2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0, 8.0)]
        p.hours.due = {(b.symbol, b.set_id): b for b in bundles}
        for conf, s, d, why, sid in p.hour_candidates((hour + 1) * 3600 + 20).values():
            p.place(s, d, why, conf, sid)
        parts = [next(x for x in p.open.values() if x.set_id == b.set_id) for b in bundles]
        p.px[SYM] = venue.px = 110.0
        old = {x.set_id: x.sl_oid for x in parts}
        posts, first = len(venue.posts), max(parts, key=lambda x: 106.0 - x.sl)
        venue.batches.clear()
        venue.late = first.sl_oid if case == "late" else ""
        venue.refuse, venue.lost = case == "refused", case == "lost"
        for _ in range(4 if case == "refused" else 2):
            p._trail_control_next = 0
            for x in parts:
                x.ctrl_sync_after = 0
            for x in parts:
                p.reconcile_control_requests(x)
            p.flush_trails([(x, 106.0 - 0.1 * i) for i, x in enumerate(parts)])
            venue.lost = False
        level = {x.set_id: round(106.0 - 0.1 * i, 1) for i, x in enumerate(parts)}
        stops = [o for o in venue.working() if o["type"].startswith("STOP")]
        right = [x for x in parts if x.sl_oid != old[x.set_id] and venue.orders[x.sl_oid]["status"] == "NEW" and abs(float(venue.orders[x.sl_oid]["stopPrice"]) - level[x.set_id]) < 1e-9 and abs(x.sl - level[x.set_id]) < 1e-9]
        named = {i for x in parts for i in (x.sl_oid, x.sec_sl_oid)}
        unknown = [o for o in stops if o["orderId"] not in named]
        return len(right), len(stops), len(unknown), [len(b) for b in venue.batches], len(venue.posts) - posts, len(venue.cancels), sum(bool(x.control_pending) for x in parts), first.sl_oid == old[first.set_id]
    got = {case: _isolated(lambda: run(case)) for case in ("plain", "late", "refused", "lost")}
    ok = (got["plain"] == (8, 8, 0, [5, 3], 0, 2, 0, False) and got["late"][:3] == (7, 7, 0) and got["late"][7] and got["refused"][:3] == (8, 8, 0) and got["refused"][4] == 1
          and got["lost"][:3] == (8, 8, 0) and got["lost"][6] == 0)
    return ok, f"moved, stops working, unknown to the book, batches, single orders, cancel requests, pending, first part unmoved: {got}"


def a_working_stop_is_never_moved_away_from_the_price():
    """2027-01-01: the price came within 0.15 percent of a stop that worked at the venue, and it was replaced by a wider one (the distance a venue asks of a NEW stop). Whichever way the stops of a
    pass are moved (together, alone, by the check of the controls), long and short: the working one stays; a better one still takes its place. And the orders that run on from their target do what
    their replay does after a stop within seconds: the symbol is not banned, as it is for any other."""
    class Venue(HedgeVenue):
        TRAIL_BATCH = 5
        def batch_cancel(self, symbol, ids):
            return {i for i in ids if self.delete("", {"orderId": i})["code"] == 0}
    def run(side, way):
        venue = Venue()
        p, _ = _pulse(venue, (1,))
        hour, name = 500000, "LONG" if side > 0 else "SHORT"
        two = [hl.Bundle(hl.bundle_id(side, stop, hour, False, 60, 0.22, 24, (2.0,)), SYM, side, stop, 24, hour, ("a",)) for stop in ((0.52, 3.0) if way == "together" else (0.52,))]
        p.hours.due = {(b.symbol, b.set_id): b for b in two}
        for conf, s, d, why, sid in p.hour_candidates((hour + 1) * 3600 + 20).values():
            p.place(s, d, why, conf, sid)
        x, *other = sorted(p.open.values(), key=lambda o: abs(o.sl - o.entry))
        first, level = x.sl_oid, x.sl
        out = []
        for price, goal in ((level * (1 + side * 0.0005), level), (level * (1 + side * 0.03), level * (1 + side * 0.01))):      # half a tenth of a percent away; then far ahead with a better stop
            p.px[SYM] = venue.px = price
            for _ in range(3):
                p._trail_control_next, x.ctrl_sync_after = 0, 0
                p.ctrl_skip.clear()
                if way == "together":                                  # a second part moves with it: one request for both
                    other[0].ctrl_sync_after = 0
                    p.flush_trails([(x, goal), (other[0], other[0].sl * (1 + side * 0.002))])
                elif way == "alone":
                    p.replace_sl(x, goal)
                else:
                    x.ctrl_verified = False
                    x.trail = goal
                    p._oo_cache.clear()
                    p.ensure_controls(x)
            works = [float(o["stopPrice"]) for o in venue.working() if o["type"].startswith("STOP") and o["orderId"] not in {y.sl_oid for y in other}]
            out.append((x.sl_oid == first, len(works) == 1 and abs(works[0] / goal - 1) < 1e-4 and abs(x.sl / goal - 1) < 1e-4))
        return out, name == x.side
    got = {(side, way): _isolated(lambda: run(side, way)) for side in (1, -1) for way in ("together", "alone", "checked")}
    def banned(set_id):
        p, _ = _pulse(HedgeVenue(), (1,))
        p.symbol_backoff(SYM, -0.005, 20.0, "sl", set_lane=True, set_id=set_id)
        return SYM in p.ignore_syms
    bans = [_isolated(lambda: banned(x)) for x in (hl.bundle_id(1, 0.52, 7, False, 1, 0.22, 24, (2.0,)), hl.bundle_id(1, 0.52, 7, False, 1, 0.22), hl.bundle_id(1, 0.52, 7, False, -10, 0.22))]
    return all(v == ([(True, True), (False, True)], True) for v in got.values()) and bans == [False, True, False], f"(same order, right price) near and after a better one: {got}; banned {bans}"


def orders_of_one_candle_open_together():
    """Seven orders of one candle go out in two entry requests instead of seven, their stops in few; every part ends as it does one by one: own quantity, stop, target, client id. A refused
    order concerns only itself, an answer that is lost is looked up and never sent twice, a batch refused as a whole goes one by one, and margin that two orders would share is used once."""
    class Venue(HedgeVenue):
        ENTRY_BATCH, LISTS_FIRED_ORDERS = 5, True
        def __init__(self, case):
            super().__init__()
            self.case, self.entries, self.lists, self.lock = case, [], 0, threading.Lock()
        def post(self, path, body):
            with self.lock:
                return super().post(path, body)
        def batch_place(self, orders):
            time.sleep(0.01)
            with self.lock:
                opening = [o for o in orders if o["type"] == "MARKET"]
                if opening:
                    self.entries.append(len(opening))
                if opening and self.case == "whole":
                    return {"code": 109400, "msg": "minimum order amount is 9999"}
                r = super().batch_place(orders)
                rows = r["data"]["orders"]
                for i, (o, row) in enumerate(zip(orders, rows)):
                    if o["type"] == "MARKET" and self.case == "refused" and len(self.entries) == 1 and i == 0:
                        self.orders[row["orderId"]]["status"] = "REJECTED"
                        rows[i] = {"code": 101400, "msg": "refused", "clientOrderID": o["clientOrderID"]}
                    elif o["type"] == "MARKET":
                        self._fill(self.orders[row["orderId"]], self.px)
                return {"code": -1, "error": True, "msg": "timeout"} if opening and self.case == "lost" else r
        def get(self, path, extra=None):
            if path.endswith("/trade/allOrders"):
                self.lists += 1
                return {"code": 0, "data": {"orders": [dict(o) for o in self.orders.values() if o["status"] != "NEW"]}}
            return super().get(path, extra)
    def run(case, together=True):
        venue = Venue(case)
        p, _ = _pulse(venue, (1,))
        hour = 500000
        bundles = [hl.Bundle(hl.bundle_id(1, x, hour), SYM, 1, x, 240, hour, ("a",)) for x in (2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0)]
        p.hours.due = {(b.symbol, b.set_id): b for b in bundles}
        rows = list(p.hour_candidates((hour + 1) * 3600 + 20).values())
        if case == "margin":
            p.available = p.size_qty(p.contracts[SYM], venue.px) * venue.px / max(1, p.leverage_for(p.contracts[SYM])) * 2.5
        if together:
            p.place_together([(conf, s, d, why, sid) for conf, s, d, why, sid in rows])
        else:
            for conf, s, d, why, sid in rows:
                p.place(s, d, why, conf, sid)
        parts = list(p.open.values())
        good = all(venue.orders[o]["status"] == "NEW" and abs(float(venue.orders[o]["origQty"]) - x.qty) < 1e-9 for x in parts for o in (x.sl_oid, x.sec_sl_oid))
        book, held = _quantities(p, venue)
        kinds = sorted((x.set_id, x.qty, x.sl, x.tp) for x in parts)
        cids = [o["clientOrderId"] for o in venue.orders.values()]
        return len(parts), venue.entries, good, book == held, len(cids) == len(set(cids)), len(p.exec_intents), type(p.api) is Venue, kinds, len(p.hours.taken)
    got = {case: _isolated(lambda: run(case)) for case in ("plain", "refused", "lost", "whole", "margin")}
    alone = _isolated(lambda: run("plain", False))
    ok = (got["plain"][:7] == (7, [5, 2], True, True, True, 0, True) and got["plain"][7] == alone[7] and got["plain"][8] == 7
          and got["refused"][0] == 6 and got["refused"][2:7] == (True, True, True, 0, True)
          and got["lost"][0] == 0 and got["lost"][5] == 7 and sum(got["lost"][1]) == 7
          and got["whole"][0] == 7 and got["whole"][2:7] == (True, True, True, 0, True)
          and 1 <= got["margin"][0] <= 2 and got["margin"][2:7] == (True, True, True, 0, True))
    return ok, f"parts, entry requests, stops right, book = venue, ids once, unresolved, client back: { {k: v[:7] for k, v in got.items()} }"


def a_group_asks_for_the_account_once():
    """x02 2026-12-26 04:06: ten orders opening together each asked for the positions, the venue closed that list for four minutes and with it every entry. And its answer names the end of
    the ban in another form ("retry after <ms> (in 211s)"), which was not read, so it was asked again every 8 s."""
    from bingx_fast import FastBingX
    import order_group
    class Api:
        def __init__(self):
            self.reads, self.lock = [], threading.Lock()
        def get(self, path, extra=None):
            with self.lock:
                self.reads.append(path)
            time.sleep(0.05)
            return {"code": 0, "data": [path, extra]}
    api, group, got = Api(), None, []
    group = order_group.Together(api, 5)
    rows = list(range(10))
    def work():
        while rows:
            rows.pop()
            got.append((group.get("/openApi/swap/v2/user/positions")["data"][0], group.get("/openApi/swap/v2/trade/order", {"orderId": len(got)})["code"]))
    group.run(work, 10)
    x = FastBingX.__new__(FastBingX)
    x.stats, x.path_cd, x.cooldown_until, x.err = {"rl": 0}, {}, 0.0, types.SimpleNamespace(write=lambda *a, **k: None)
    waits = []
    for text in ("Please retry after %d (in 211s).", "retry after time: %d", "unblocked after %d"):
        x._trip("/p", {"code": 100410, "msg": "Rate limit exceeded. " + text % int((time.time() + 211) * 1000)})
        waits.append(round(x.path_cd["/p"] - time.time()))
    lists = api.reads.count("/openApi/swap/v2/user/positions")
    return len(got) == 10 and lists == 1 and len(api.reads) == 11 and all(210 <= w <= 212 for w in waits), f"{len(got)} orders, positions read {lists} times, ban read as {waits} s"


def a_fired_stop_nobody_was_charged_with_is_no_close_by_hand():
    """x02 2026-12-26, VIRTUAL: the stops of five parts fired within a second. One part had got a second stop meanwhile, which took a sibling's quantity: that sibling read as closed by hand,
    unscored, and its side rested four hours. Now the forgotten fill explains it; a part that really was closed by hand still rests."""
    class Venue(ListVenue):
        def _fill(self, row, px, share=1.0):
            super()._fill(row, px, share)
            row["updateTime"] = int(time.time() * 1000)
    def run(case):
        venue = Venue()
        p, _ = _pulse(venue, (1,))
        hour = 500000
        bundles = [hl.Bundle(hl.bundle_id(1, x, hour), SYM, 1, x, 240, hour, ("a",)) for x in (2.0, 4.0)]
        p.hours.due = {(b.symbol, b.set_id): b for b in bundles}
        for conf, s, d, why, sid in p.hour_candidates((hour + 1) * 3600 + 20).values():
            p.place(s, d, why, conf, sid)
        first, second = (next(x for x in p.open.values() if x.set_id == b.set_id) for b in bundles)
        if case == "own":
            old = first.sl_oid
            venue.trigger(old, 98.0)
            again = venue._new({"symbol": SYM, "side": "SELL", "positionSide": "LONG", "type": "STOP_MARKET", "quantity": first.qty, "stopPrice": "97", "clientOrderID": p.cid("u", pos=first)})
            first.sl_oid = first.sec_sl_oid = again["orderId"]          # the reconciler replaced the stop that had just fired
            venue.trigger(again["orderId"], 97.0)
        else:
            venue.net[SYM, "LONG"] = 0.0
        p.__dict__.pop("_fired", None)
        for x in (first, second):
            x.opened_at -= 120
            p.drop_ghost(x, "stale")
        return sorted((r.reason, round(r.exit, 1)) for r in p.closed), bool(p.manual_rest)
    got = _isolated(lambda: run("own")), _isolated(lambda: run("hand"))
    return got[0] == ([("sl", 97.0), ("sl", 98.0)], False) and got[1][1] and all("unverified" in r for r, _ in got[1][0]), f"own fills {got[0]}, by hand {got[1]}"


def our_own_stop_that_beats_the_close_is_no_close_by_hand():
    """x02 2027-01-01, ATH: the stop fired in the second it was replaced, the close sent after it read "No position to close", and the symbol rested four hours as closed by hand."""
    class Venue(ListVenue):
        def _fill(self, row, px, share=1.0):
            super()._fill(row, px, share)
            row["updateTime"] = int(time.time() * 1000)
        def post(self, path, params=None):
            if path.endswith("/trade/order") and (params or {}).get("type") == "MARKET" and (params or {}).get("side") == "SELL":
                return {"code": 101205, "msg": "No position to close"}
            return super().post(path, params)
    def run(own):
        venue = Venue()
        p, _ = _pulse(venue, (1,))
        hour = 500000
        b = hl.Bundle(hl.bundle_id(1, 2.0, hour), SYM, 1, 2.0, 240, hour, ("a",))
        p.hours.due = {(b.symbol, b.set_id): b}
        for conf, s, d, why, sid in p.hour_candidates((hour + 1) * 3600 + 20).values():
            p.place(s, d, why, conf, sid)
        pos = next(iter(p.open.values()))
        if own:
            old = pos.sl_oid
            venue.trigger(old, 98.0)
            pos.sl_oid = pos.sec_sl_oid = "987654321"                  # the one that should replace it, cancelled by the venue at once
        else:
            venue.net[SYM, "LONG"] = 0.0
        p.__dict__.pop("_fired", None)
        asked = []
        p.verified_position_settlement = lambda pos, external=True: asked.append(external) or None
        ok, price = p.market_close(pos)
        return ok, round(price, 2), bool(pos.exit_price_estimated), asked
    own, hand = _isolated(lambda: run(True)), _isolated(lambda: run(False))
    return own == (True, 98.0, False, []) and hand[0] and hand[2] and hand[3] == [True], f"own stop {own}, nobody's {hand}"


def the_fill_sync_asks_for_the_last_minutes():
    """BingX answers the order list without a start with orders of the day before: the sync of our own fills never saw a new one."""
    asked = []
    def run():
        venue = ListVenue()
        p, _ = _pulse(venue, (1,))
        real = venue.get
        venue.get = lambda path, extra=None: (asked.append(dict(extra or {})) if path.endswith("allOrders") else None, real(path, extra))[1]
        p.sync_own_fills()
    _isolated(run)
    start = asked[0].get("startTime", 0) / 1000 if asked else 0
    return 60 <= time.time() - start <= 3600, f"asked {asked[:1]}"


def no_entry_on_the_wrong_account():
    """Wallet and hedge mode are read again while the engine runs: a one-way account, a mainnet wallet behind the demo and an account never read open nothing; one missed answer changes nothing."""
    def run():
        venue = HedgeVenue()
        p, _ = _pulse(venue, (1,))
        answers, real, n = {"dual": "true", "asset": "VST"}, venue.get, [0]
        def get(path, extra=None):
            if answers.get("down"):
                return {"code": -1, "error": True}
            if path.endswith("/positionSide/dual"):
                return {"code": 0, "data": {"dualSidePosition": answers["dual"]}}
            if path.endswith("v2/user/balance"):
                return {"code": 0, "data": {"balance": {"asset": answers["asset"]}}}
            return real(path, extra)
        venue.get = get
        def tries(state, **now):
            answers.clear()
            answers.update({"dual": "true", "asset": "VST", **now})
            p.account_state = (*state, time.time() - 1e6)
            p.refresh_balance()
            p.available = 1e6
            n[0] += 1
            b = hl.Bundle(hl.bundle_id(1, 2.0, 500000 + n[0]), SYM, 1, 2.0, 240, 500000 + n[0], ("a",))
            p.hours.due = {(b.symbol, b.set_id): b}
            before = len(p.open)
            for conf, s, d, why, sid in p.hour_candidates((500001 + n[0]) * 3600 + 20).values():
                p.place(s, d, why, conf, sid)
            return len(p.open) - before
        import conn_guard
        good = (conn_guard.VST_DEMO, "", True)
        return [tries(good), tries(good, dual="false"), tries(good, asset="USDT"), tries(good, down=True), tries((good[0], "", False), down=True), tries((good[0], "", False))]
    got = _isolated(run)
    return got == [1, 0, 0, 1, 0, 1], f"opened with hedge mode, one-way, mainnet wallet, one missed answer, never read, then read: {got}"


def a_refused_size_is_asked_once():
    """A stop refused for its size is sent once and rests; a refusal for the price still tries further prices. Twenty size refusals in eight minutes close the venue's order path for every coin."""
    def run(msg):
        venue = HedgeVenue()
        p, _ = _pulse(venue, (1,))
        b = hl.Bundle(hl.bundle_id(1, 3.0, 500000), SYM, 1, 3.0, 240, 500000, ("a",))
        p.hours.due = {(b.symbol, b.set_id): b}
        for conf, s, d, why, sid in p.hour_candidates(500001 * 3600 + 20).values():
            p.place(s, d, why, conf, sid)
        pos = next(x for x in p.open.values() if x.set_id == b.set_id)
        had, sent = pos.sl_oid, []
        venue.post = lambda path, body: sent.append(body) or {"code": 110424, "msg": msg}
        p.place_ctrl(pos, "sec-sl", 98.0)
        first = len(sent)
        p.place_ctrl(pos, "sec-sl", 98.0)
        return first, len(sent) - first, pos.sl_oid == had and venue.orders[had]["status"] == "NEW"
    size, price = (_isolated(lambda: run(m)) for m in ("The order size must be less than the available amount of 5 BTC", "Stop Loss price should be greater than the current price"))
    return size == (1, 0, True) and price[0] > 1 and price[2], f"size refused: sent, again at once, old stop still working {size}; price refused {price}"


def a_trailing_order_needs_no_target_at_the_venue():
    """The account's number of TP / SL orders is limited: a trailing position keeps one order there (its stop), a fixed target both, a target that already works is followed until it is cancelled (its own only, never after a fill or without a working stop); after a refusal
    for the limit nothing opens for five minutes (counted), then again, and stops of open positions are asked for meanwhile."""
    def run():
        venue = HedgeVenue()
        p, _ = _pulse(venue, (1,))
        n = [500000]
        def enter(stop=3.0, target=0.0):
            n[0] += 1
            b = hl.Bundle(hl.bundle_id(1, stop, n[0], False, 60, target), SYM, 1, stop, 240, n[0], ("a",))
            p.hours.due = {(b.symbol, b.set_id): b}
            if p.entries_blocked():
                p.maybe_entries()
                return None
            for conf, s, d, why, sid in p.hour_candidates((n[0] + 1) * 3600 + 20).values():
                p.place(s, d, why, conf, sid)
            return next((x for x in p.open.values() if x.set_id == b.set_id), None)
        kinds = lambda pos: sorted(o["type"] for o in venue.working() if o["orderId"] in (pos.sl_oid, pos.tp_oid))
        trails, fixed = enter(), enter(2.0, 4.0)
        opened = kinds(trails), kinds(fixed), [p.missing_controls(x) for x in (trails, fixed)], [x.controls_ok for x in (trails, fixed)]
        p.ensure_controls(trails)
        p.priority_controls()
        checked = kinds(trails), len(venue.working()), trails.controls_ok, trails.ctrl_verified
        old = p.api._new({"symbol": SYM, "side": "SELL", "positionSide": "LONG", "type": "TAKE_PROFIT_MARKET", "quantity": trails.qty, "stopPrice": trails.tp, "clientOrderID": p.cid("v", pos=trails)})
        trails.tp_oid = trails.sec_tp_oid = old["orderId"]
        p.ctrl_skip.clear()
        p.ensure_controls(trails)
        stays = trails.tp_oid == old["orderId"] and old["status"] == "NEW"
        old["status"] = "FILLED"
        p.release_target(trails)
        stays = stays and trails.tp_oid == old["orderId"]                          # filled meanwhile: followed until its fill is read
        old["status"], sl = "NEW", trails.sl_oid
        p.ctrl_skip.clear()
        trails.sl_oid = ""
        stays = stays and not p.release_target(trails)                             # never without a working stop
        trails.sl_oid = sl
        p.priority_controls()
        stays = stays and (old["status"], trails.tp_oid, trails.sl_oid, p.missing_controls(trails), kinds(fixed)) == ("CANCELED", "", sl, False, ["STOP_MARKET", "TAKE_PROFIT_MARKET"])
        post, batch, refusal, asked = venue.post, venue.batch_place, {"code": 110206, "msg": "The number of your TP/SL orders has exceeded the limit."}, []
        venue.batch_place = lambda orders: refusal
        venue.post = lambda path, body: post(path, body) if body.get("type") == "MARKET" else asked.append(body) or refusal
        book = len(p.open)
        refused = enter() is None and len(p.open) == book and p.entries_blocked()
        markets = len(venue.markets())
        waits = enter() is None and len(venue.markets()) == markets
        p.ctrl_skip["__order_cap__"] = 0                                            # the short pause of all control orders is over: a bare position asks again, an entry does not
        venue.orders[trails.sl_oid]["status"] = "CANCELED"
        trails.sl_oid = trails.sec_sl_oid = ""
        p.ctrl_skip.pop(p.control_slot(trails), None)
        p._oo_cache.clear()
        before = len(asked)
        p.ensure_controls(trails)
        still = len(asked) > before and p.entries_blocked()
        p._mirror_due = (0, p._mirror_due[1])
        p.mirror_note()
        told = p.exec_n.get("notMirrored"), p.execution_snapshot()["entriesSkipped"]["venueOrderLimit"] >= 1
        venue.post, venue.batch_place = post, batch
        rest = p.ctrl_skip["__entry_cap__"] - time.time()
        p.ctrl_skip.clear()
        p.ensure_controls(trails)
        p.ctrl_cap = (len(venue.working()), time.time())
        p._oo_cache.clear()
        p.list_orders()
        full = p.entries_blocked()
        next(o for o in venue.working() if o["orderId"] == fixed.tp_oid)["status"] = "CANCELED"          # one order fewer than at the refusal
        p._oo_cache.clear()
        full = full, p.entries_blocked()
        fixed.tp_oid = fixed.sec_tp_oid = ""
        p.ctrl_cap = (0, 0.0)
        p.ensure_controls(fixed)
        return full, opened, checked, stays, refused, waits, still, told, 200 < rest <= 300, enter() is not None
    full, *got = _isolated(run)
    got = tuple(got)
    want = ((["STOP_MARKET"], ["STOP_MARKET", "TAKE_PROFIT_MARKET"], [False, False], [True, True]), (["STOP_MARKET"], 3, True, True), True, True, True, True, (1, True), True, True)
    return got == want and full == (True, False), f"blocked with as many orders as at the refusal, with one fewer {full}; venue orders of a trailing and a fixed position, missing, ok {got[0]}; after a check {got[1]}; an old target is released {got[2]}; at the limit: closed again {got[3]}, no entry {got[4]}, stops asked for {got[5]}, not mirrored and told {got[6]}, five minutes {got[7]}, then opens {got[8]}"


def a_trail_that_starts_later_follows_the_rule():
    """The stop stands still until the order is `from` stop distances ahead, follows at one distance and from `tightFrom` on at `tight` of it: every order walked again, and the
    live stop of a position is the replay's at every candle."""
    history = _history(3)
    trail = {"from": 1, "tightFrom": 2, "tight": 0.5}
    book, _, closed = _runs({**CONFIG, "trail": trail}, history)
    at, wrong, reasons, moved = {s: {r[0]: r for r in rows} for s, rows in history.items()}, 0, {}, 0
    for r in closed:
        s, e = book.sets[r.set_i], at[r.symbol][r.entry_hour][4]
        d, best, got = s.stop / 100, 0.0, None
        for hour in range(r.entry_hour + 1, r.exit_hour + 1):
            level = -d if best < d else best - d if best < 2 * d else best - d / 2
            bars = [[at[r.symbol][h][k] for h in range(r.entry_hour + 1, hour)] for k in range(1, 5)]
            live = hb.stop_price(e, s.side, s.stop, bars, len(bars[0]), book.trail)
            wrong += abs(live - e * (1 + s.side * level)) > 1e-9
            _, o, h, l, c, _ = at[r.symbol][hour]
            low, high = (l / e - 1, h / e - 1) if s.side > 0 else (1 - h / e, 1 - l / e)
            if low <= level:
                got = min(level, s.side * (o / e - 1)), "sl"
            elif high >= (1.0 if s.side > 0 else 0.5):
                got = 1.0 if s.side > 0 else 0.5, "tp"
            elif hour - r.entry_hour >= s.hold:
                got = s.side * (c / e - 1), "time"
            if got:
                break
            best = max(best, high)
        moved += best >= 2 * d
        reasons[r.reason] = reasons.get(r.reason, 0) + 1
        wrong += got is None or hour != r.exit_hour or got[1] != r.reason or abs(got[0] - 0.0012 - r.net) > 1e-12
    venue, live = _Klines(history), None                                   # and the engine's own answer: the stop of every open Order, from the trail of its settings
    live = hl.HourLive(tempfile.mkdtemp(), venue, history_h=5000, pause=lambda s: None)
    live.configure({**CONFIG, "trail": trail}, 0.0012)
    venue.now, asked = (history["S0"][-1][0] + 1) * 3600 + 10, 0
    live.tick(sorted(history), venue.now)
    for symbol, orders in live.book._open.items():
        for i, o in orders.items():
            s = live.book.sets[i]
            got = live.stop(symbol, hl.bundle_id(s.side, s.stop, o.entry_hour), o.entry)
            asked += o.level > -s.stop / 100
            wrong += got is None or abs(got[1] - o.entry * (1 + s.side * o.level)) > 1e-9
    settings = [hb.trail_of(x) for x in (None, True, trail, {"from": -1, "tight": 0.5}, {"from": 2, "tightFrom": 99})]
    same = [tuple(r) for r in _runs({**CONFIG, "trail": {"from": 0}}, history)[2]] == [tuple(r) for r in _runs(CONFIG, history)[2]]
    good = wrong == 0 and len(closed) > 300 and moved > 20 and asked > 0 and same and settings == [(0, 0, 1), (0, 0, 1), (1, 2, 0.5), (0, 0, 1), (2, 0, 1)]
    return good, f"{len(closed)} orders {reasons}, {moved} on the close trail, {asked} open ones moved live, {wrong} differ; from 0 = the earlier rule {same}, settings {settings}"


def _plain_state(kind, k, q, closes, i):
    """One of the owner's indications at candle i, read from its description."""
    c = closes[i]
    if kind == "turn":
        return 1 if c > closes[i - k] >= closes[i - 1] else -1 if c < closes[i - k] <= closes[i - 1] else 0
    if kind == "rsi":
        d = [closes[j] - closes[j - 1] for j in range(i - k + 1, i + 1)]
        up, down = sum(x for x in d if x > 0), -sum(x for x in d if x < 0)
        rsi = 100 * up / (up + down)
        return 1 if rsi > q else -1 if rsi < 100 - q else 0
    r = [math.log(closes[j] / closes[j - 1]) for j in range(i - 719, i + 1)]
    sd = math.sqrt(sum((x - sum(r) / 720) ** 2 for x in r) / 720)
    now, before = math.log(c / closes[i - k]), math.log(closes[i - k] / closes[i - 2 * k])
    side = 1 if now > 0 else -1
    if kind == "move":
        return side if abs(now) > q * sd * math.sqrt(k) else 0
    least = max(0.001 if kind == "direction" else 0.005, q * sd * math.sqrt(k))
    if abs(now) < least:
        return 0
    if kind == "direction":
        return side if side * before <= -least else 0
    old, new = closes[i - 2 * k:i - k + 1], closes[i - k:i + 1]
    path = [sum(abs(b - a) for a, b in zip(w, w[1:])) for w in (old, new)]
    edge = max(closes[i - 2 * k:i]) * 1.0005 if side > 0 else min(closes[i - 2 * k:i]) * 0.9995
    tail = closes[i - (k + 1) // 2:i + 1]
    votes = sum((b > a) - (b < a) for a, b in zip(tail, tail[1:]))
    return side if path[1] >= path[0] and side * (c - edge) > 0 and votes * side >= 0 else 0


def micro_sets_and_the_stop_ceiling_per_step():
    """The micro patterns from a plain reading of the candles, their orders walked again with their own trail and holding time, live ids and stops beside the frame's own distances;
    the other Sets as without them; and per TP step only the stop ratios its ceiling allows."""
    def reading(rows, at, kind, k, q):
        o, h, l, c = ([r[j] for r in rows[at - 60:at + 1]] for j in (1, 2, 3, 4))
        turn = [r[4] * r[5] for r in rows[at - 239:at + 1]]
        mean, now, body, before = sum(turn) / 240, turn[-1], c[-1] - o[-1], c[-2] - o[-2]
        if sum(math.log(a / b) for a, b in zip(h[-15:], l[-15:])) / 15 <= 0.002 or mean <= 2000:
            return 0
        if kind in ("rsi", "psar", "adx"):
            H, L, C = ([r[j] for r in rows[at - 239:at + 1]] for j in (2, 3, 4))
            smooth = lambda xs: [sum(x / k * (1 - 1 / k) ** (len(xs) - 1 - i) for i, x in enumerate(xs[:e])) / (1 - 1 / k) ** (len(xs) - e) for e in (len(xs) - 1, len(xs))]
            if kind == "rsi":
                g, f = smooth([max(b - a, 0) for a, b in zip(C, C[1:])]), smooth([max(a - b, 0) for a, b in zip(C, C[1:])])
                was, is_ = (100 - 100 / (1 + a / b) for a, b in zip(g, f))
                return 1 if was < q <= is_ else -1 if was > 100 - q >= is_ else 0
            if kind == "adx":
                dx, state, p, m = 0.0, [0, 0], 0.0, 0.0
                for i in range(1, 240):
                    u, d = H[i] - H[i - 1], L[i - 1] - L[i]
                    p, m = p * (k - 1) / k + (u / k if u > max(d, 0) else 0), m * (k - 1) / k + (d / k if d > max(u, 0) else 0)
                    dx = dx * (k - 1) / k + (100 * abs(p - m) / (p + m) / k if p + m else 0)
                    state = [state[1], (1 if p > m else -1) if dx > q else 0]
                return state[1] if state[1] != state[0] else 0
            way, stop, far, a = 1, L[0], H[0], k / 100
            for i in range(1, 240):
                stop, turned = stop + a * (far - stop), 0
                near = [(L if way > 0 else H)[j] for j in (i - 1, max(i - 2, 0))]
                stop = min([stop] + near) if way > 0 else max([stop] + near)
                against, ahead = (L[i], H[i]) if way > 0 else (H[i], L[i])
                if way * (against - stop) < 0:
                    way, stop, far, a, turned = -way, far, against, k / 100, -way
                elif way * (ahead - far) > 0:
                    far, a = ahead, min(q / 100, a + k / 100)
            return turned
        size = h[-1] - l[-1]
        up, down = (h[-1] - max(o[-1], c[-1])) / size, (min(o[-1], c[-1]) - l[-1]) / size
        top, low = max(h[-k - 1:-1]), min(l[-k - 1:-1])
        side = 1 if body > 0 else -1
        if kind == "engulf":
            return side if now > 2 * mean and body * before < 0 and abs(body) > 1.5 * abs(before) and side * (c[-1] - o[-2]) > 0 and side * (o[-1] - c[-2]) <= 0 else 0
        if kind == "inside":
            return 0 if h[-2] >= h[-3] or l[-2] <= l[-3] else (c[-1] > h[-3]) - (c[-1] < l[-3])
        if kind == "run":
            moves = {(b > a) - (b < a) for a, b in zip(c[-k - 1:], c[-k:])}
            return moves.pop() if len(moves) == 1 else 0
        if kind == "pin":
            return 1 if down > 0.6 and l[-1] == min(l[-k:]) else -1 if up > 0.6 and h[-1] == max(h[-k:]) else 0
        if kind == "burst":
            return ((c[-1] > top) - (c[-1] < low)) * (now > q * mean)
        return -1 if h[-1] > top > c[-1] and up > 0.5 else 1 if l[-1] < low < c[-1] and down > 0.5 else 0
    history = _history(11, 2600, 4)
    cfg = {"enabled": True, "tf": 5, "volumes": [3], "stops": [3], "hold": 48, "lanes": CONFIG["lanes"], "block": False}
    plain_book, plain, _ = _runs(cfg, history)
    book, opened, closed = _runs({**cfg, "micro": {"stops": [1, 2]}, "groups": {"micro": {"lanes": [[{"n": 5, "atLeast": 0.5, "by": "symbol"}]]}}}, history)
    row = lambda b, o: (o.symbol, b.sets[o.set_i].id, o.entry_hour, o.volume)
    alone = [row(book, o) for o in opened if book.sets[o.set_i].group != 5] == [row(plain_book, o) for o in plain]
    wrong, kinds, reasons, held = 0, set(), {}, set()
    for r in closed:
        s, rows = book.sets[r.set_i], history[r.symbol]
        if s.group != 5:
            continue
        at, e = r.entry_hour - 1000, rows[r.entry_hour - 1000][4]
        kind, k, q = hb.ALL_SIGNALS[s.signal]
        wrong += reading(rows, at, kind, k, q) != (-s.side if s.fade else s.side)
        kinds.add((kind, k, q))
        stop, level, best, got = s.stop / 100, -s.stop / 100, 0.0, None
        for j in range(at + 1, at + 241):
            low, high = sorted((s.side * (rows[j][2] / e - 1), s.side * (rows[j][3] / e - 1)))
            got = (j, min(level, s.side * (rows[j][1] / e - 1)), "sl") if low <= level else (j, s.side * (rows[j][4] / e - 1), "time") if j - at == 240 else None
            if got:
                break
            best = max(best, high)
            level = max(level, best - stop * (0.5 if best >= 3 * stop else 1)) if best >= stop else level
        reasons[r.reason] = reasons.get(r.reason, 0) + 1
        wrong += got is None or got[0] + 1000 != r.exit_hour or got[2] != r.reason or abs(got[1] - 0.0012 - r.net) > 1e-9
    missing = sum(1 for i in range(hb.MICRO_FROM, hb.CLIMAX_AT) for symbol, rows in history.items() for at in range(2100, 2300)
                  if reading(rows, at, *hb.ALL_SIGNALS[i]) and not any(r.symbol == symbol and book.sets[r.set_i].signal == i and r.entry_hour <= at + 1000 <= r.exit_hour for r in closed))
    for s in book.sets:
        held.add((s.group == 5, hl.parse(hl.bundle_id(s.side, s.stop, 5000, False, 5, 0, book.own_hours(s.stop))).hold == s.hold, s.hold))
    apart = held == {(True, True, 240), (False, True, 576)} and book.trails(1.0) == (1.0, 3.0, 0.5) and book.trails(3.0) == book.trail
    steps = hb.HourBook({"enabled": True, "tf": 30, "stops": [], "steps": [1, 6, 7, 12, 13, 100], "slRatios": [2, 3], "slMaxByStep": [[6, 3], [12, 2], [100, 1]]})
    ratios = {n: sorted({s.ratio for s in steps.sets if s.step == n}) for n in (1, 6, 7, 12, 13, 100)}
    ceiling = ratios == {1: [2, 3], 6: [2, 3], 7: [2], 12: [2], 13: [1], 100: [1]}
    return wrong == 0 and missing == 0 and alone and len(kinds) == len(hb.MICRO) and sum(reasons.values()) > 300 and apart and ceiling, f"{sum(reasons.values())} orders of {len(kinds)} patterns {reasons}, {wrong} differ, {missing} missing; the others as without {alone}, live ids and trails {apart}; ratios per step {ratios}"


def indications_run_every_range_as_sets_of_their_own():
    """Direction, Move, Active, RSI and Turn in Short, Medium and Long and the Signal sources: every entry of a run from the plain reading of its indication, none without a Set."""
    import signal_sources as ss
    history = _history(8, 1500, 4)
    book, opened, _ = _runs({**CONFIG, "volumes": [3], "indications": True, "stops": [3]}, history)
    first = {}
    for o in opened:
        s = book.sets[o.set_i]
        first.setdefault((s.signal, o.symbol), {})[o.entry_hour] = s.side
    wrong = missing = checked = 0
    fired = set()
    for i in range(len(hb.SIGNALS), hb.MICRO_FROM):
        kind, k, q = hb.ALL_SIGNALS[i]
        for symbol, rows in history.items():
            closes = [r[4] for r in rows]
            for hour, side in first.get((i, symbol), {}).items():
                at = hour - 1000
                if kind in hb.SOURCES:
                    name = ss.RANGES[k]
                    a = max(0, at + 1 - 6 * ss.warmup_bars(kind, name) - 2)
                    o, h, l, c, v = (([r[j] for r in rows[a:at + 1]]) for j in (1, 2, 3, 4, 5))
                    before, now = ss.states(c, kind, name, h, l, v, o)[-2:]
                elif kind == "channel":
                    before, now = (1 if closes[j] > max(r[2] for r in rows[j - k:j]) else -1 if closes[j] < min(r[3] for r in rows[j - k:j]) else 0 for j in (at - 1, at))
                else:
                    before, now = _plain_state(kind, k, q, closes, at - 1), _plain_state(kind, k, q, closes, at)
                wrong += now != side or before == now
                checked += 1
                fired.add((kind, k))
    # and the other way round: an onset with enough turnover that opened nothing although no order of that Set was open
    if checked:
        for i in range(len(hb.SIGNALS), hb.MICRO_FROM):
            kind, k, q = hb.ALL_SIGNALS[i]
            if kind in hb.SOURCES or kind == "channel":
                continue
            for symbol, rows in history.items():
                closes = [r[4] for r in rows]
                got = first.get((i, symbol), {})
                for at in range(760, len(rows)):
                    if rows[at][5] < 500 or any(1000 + at - 241 <= h <= 1000 + at for h in got):
                        continue
                    now = _plain_state(kind, k, q, closes, at)
                    missing += bool(now) and now != _plain_state(kind, k, q, closes, at - 1)
    ranges = [len(hb.indications_of(x)) for x in (None, True, {"rsi": ["long"]}, {"ema-trend": ["short", "medium"], "none": True}, {"active": True})]
    want = [0, hb.MICRO_FROM - len(hb.SIGNALS) - 3 * (len(hb.FOUR) + 1), 2, 2, 6]      # true: all but the ones that need volumes of their own
    return wrong == 0 and missing == 0 and checked > 500 and len(fired) > 60 and ranges == want, f"{checked} entries of {len(fired)} indications and ranges, {wrong} differ, {missing} missing; switches {ranges}"


def a_group_runs_its_paths_beside_the_books():
    """groups.signals {"beside": true}: its strict paths stand beside the book's, every order keeps the volume it had, and no other group moves."""
    history = _history(9, 1500, 8)
    cfg = {"enabled": True, "volumes": [3], "stops": [3], "block": False, "lanes": [[{"n": 6, "atLeast": 0.6, "by": "side"}], [{"n": 2, "below": 2}]],
           "indications": {"rsi": True, "ema-trend": True, "ema-cross": True, "donchian": True, "macd-cross": True, "obv-trend": True, "trend-eff": True, "wick-reject": True}, "signalsOff": ["hour-wick-reject-short:L"]}
    strict = {"lanes": [[{"n": 3, "atLeast": 0.7, "by": "signal+side"}], [{"n": 1, "below": 1}]], "paths": [[[{"n": 3, "atLeast": 1.1, "by": "signal+side"}]]]}
    plain, beside, alone = (_runs({**cfg, **({"groups": {"signals": x}} if x else {})}, history) for x in (None, {**strict, "beside": True}, strict))
    row = lambda run, mine: {(run[0].sets[r.set_i].id, r.symbol, r.entry_hour): r.volume for r in run[2] if (run[0].sets[r.set_i].group == 2) == mine}
    a, b, c = (row(x, True) for x in (plain, beside, alone))
    adds = a.keys() == b.keys() == c.keys() and all(b[k] == a[k] + c[k] for k in a)
    others = row(plain, False) == row(beside, False)
    wick = {(s.pack, s.side) for s in beside[0].sets if "wick" in s.pack}
    own = all(s.group == 3 for s in beside[0].sets if "wick" in s.pack) and len(wick) == 5 and ("hour-wick-reject-short", 1) not in wick
    return adds and others and own and 0 < sum(a.values()) < sum(b.values()) and sum(c.values()) > 0, f"{len(a)} signal orders, volumes {sum(a.values())} + {sum(c.values())} = {sum(b.values())}; other groups the same {others}; wick-reject in its own group {own}"


def an_order_is_passed_over_only_while_nothing_can_happen():
    """A candle between an order's stop and its best price (or target) changes nothing about it, so the book does not look at it: the orders, exits, adds and every figure are those of a book that looks at each of them on
    every candle, with the fixed Block add, the Auto sizes, TP steps and both directions; most looks are saved."""
    history = _history(9, 1500, 6)
    same, looked, all_ = True, 0, 0
    common = {"enabled": True, "volumes": [3], "stops": [3, 8], "steps": [5, 20], "slRatios": [1, 2], "trail": {"from": 1, "tightFrom": 3, "tight": 0.5}, "lanes": [[{"n": 4, "below": 1}]], "indications": {"donchian": True, "turn": True}}
    for extra in ({}, {"block": {"auto": True, "sizes": [0.5, 1, 2]}}, {"block": False}):
        runs = []
        for every in (False, True):
            book, out = hb.HourBook({**common, **extra}), []
            rows = {s: {r[0]: r[1:] for r in h} for s, h in history.items()}
            for hour in sorted({h for r in rows.values() for h in r}):
                candles = {s: r[hour] for s, r in rows.items() if hour in r}
                for s, c in candles.items():
                    for row in book._open.get(s, {}).values():
                        if every:
                            row.low, row.high = math.inf, 0.0
                        else:
                            all_ += 1
                            looked += not (row.low < c[2] and c[1] < row.high and hour < row.end)
                opened, closed = book.step(hour, candles)
                out.append(([(o.set_i, o.symbol, o.volume) for o in opened], closed, [(o.symbol, o.set_i) for o in book.adds], [(o.symbol, o.set_i, x, v) for o, x, v in book.sized_adds]))
            runs.append((out, book.report()))
        same = same and runs[0] == runs[1] and sum(len(x[1]) for x in runs[0][0]) > 100
    return same and looked < 0.5 * all_, f"the same as a look at every order {same}; looked at {looked} of {all_}"


def the_trend_sources_start_the_same_way_in_c_and_in_python():
    """signal_sources.starts reads all trend sources in one native call: on candles with turnover bursts, trends, flat and repeated prices it answers what the Python states answer, for every source and range; a
    start is a state the candle before did not have; a source that C does not make, and a list it cannot read, go the Python way."""
    import fastcore
    import signal_sources as ss
    names = [(source, name) for source in hb.SOURCES if source not in hb.FOUR for name in ss.RANGES]
    differ, hits, asked, plain = set(), {}, 0, True
    for seed, size in ((5, 1000), (11, 760)):
        for symbol, rows in _history(seed, size, 3).items():
            for end in range(size - 260, size, 37):
                _, o, h, l, c, v = map(list, zip(*rows[max(0, end - 900):end]))
                if end % 2:                                           # a stretch without any movement
                    for column in (o, h, l, c):
                        column[-60:-20] = [column[-60]] * 40
                turn = [a * b for a, b in zip(c, v)]
                got = ss.starts(names, o, h, l, c, turn)
                with fastcore.python_only():
                    want = ss.starts(names, o, h, l, c, turn)
                asked += 1
                for key, a, b in zip(names, got, want):
                    hits[key[0]] = hits.get(key[0], 0) + (b != 0)
                    if a != b:
                        differ.add(key)
                k = end % len(names)
                n = min(len(c), 6 * ss.warmup_bars(*names[k]) + 2)
                whole = ss.states(c[-n:], *names[k], h[-n:], l[-n:], [x / y for x, y in zip(turn[-n:], c[-n:])], o[-n:])
                plain = plain and want[k] == (whole[-1] if whole[-1] != whole[-2] else 0)
    ints = ss.starts([("donchian", "short")], [1] * 70, [2] * 70, [1] * 70, [1] * 69 + [3], [1.0] * 70)
    silent = sorted(x for x in ss.NATIVE if not hits.get(x))
    return not differ and plain and ints == [1] and len(silent) <= 3, f"{asked} windows x {len(names)} sources and ranges, differ {sorted(differ)}, as the whole series {plain}, a list of whole numbers {ints}, never started here {silent}, native {fastcore.why}"


def three_types_share_the_windows_of_a_coin():
    """groups.signals {"ranges": {...}, "together": true}: short, medium and long are types of their own in the report, with stops of their own where set, and their windows over a coin or a direction read all three: with
    nothing set apart the very orders of a book without ranges. Without the key nothing is shared."""
    history = _history(9, 1500, 8)
    cfg = {"enabled": True, "volumes": [3], "stops": [3, 5], "block": False, "indications": {x: True for x in ("donchian", "kama", "cci-trend", "chandelier", "obv-trend")}}
    lanes = [[{"n": 4, "atLeast": 0.8, "by": "symbol+side"}], [{"n": 3, "below": 1}]]
    paths = [[[{"n": 3, "below": 1, "by": "signal+side"}], [{"n": 6, "atLeast": 0.8, "by": "side"}]]]
    group = {"lanes": lanes, "paths": paths}
    ranges = {"short": {}, "medium": {}, "long": {}}
    row = lambda run: {(run[0].sets[r.set_i].id, r.symbol, r.entry_hour): (r.stage, r.volume) for r in run[2] if run[0].sets[r.set_i].group == 2}
    one, types, apart, own = (_runs({**cfg, "groups": {"signals": x}}, history) for x in (group, {**group, "ranges": ranges, "together": True}, {**group, "ranges": ranges}, {**group, "ranges": {**ranges, "long": {"stops": [5]}}, "together": True}))
    spans = types[0].report()["groups"]["signals"].get("ranges", {})
    quiet = {own[0].sets[r.set_i].stop for r in own[2] if r.volume and own[0].sets[r.set_i].group == 2 and own[0].sets[r.set_i].range == "long"}
    traded = [sum(v for _, v in row(x).values()) for x in (one, types, apart, own)]
    return row(one) == row(types) != row(apart) and sorted(spans) == ["long", "medium", "short"] and quiet == {5.0} and min(traded) > 0, f"the same orders as one type {row(one) == row(types)}, apart other ones {row(types) != row(apart)}, types reported {sorted(spans)}, long trades {sorted(quiet)} only; volumes {traded}"


def the_shipped_signals_follow_coins_that_trend():
    """Demo overlays (six years, 2027-01-01): every path of the Signals asks for a strong window of the coin and direction (last 20 - 120) and for a weak one over the configuration, the direction or all, none for a strong
    window of the configuration itself (the worst of all windows in every year); all trend sources run in all three ranges, which share those windows; 3 % and the narrow range break are on paper; and the volumes are the sum of the paths run alone."""
    import signal_sources as ss
    said, good = [], True
    for name in ("bingx-x02", "bybit-x02"):
        with open(os.path.join(os.path.dirname(os.path.abspath(hb.__file__)), f"overlay-{name}.json"), encoding="utf-8") as f:
            cfg = {k: v for k, v in json.load(f)["hourSets"].items() if k != "frames"}
        book = hb.HourBook(cfg)
        at = [p for n, (group, span) in enumerate(book._parts) if group == "signals" and span for p in book._uses[n]]
        mine = [book.paths[k] for k in dict.fromkeys(at) if k not in book._auto_paths]
        pooled = {book.paths[k] for group in ("shock", "indications") for k in book._uses[hb.GROUPS.index(group)]}
        lanes = [[lane for stage in p for lane in stage] for p in mine]
        strong = all([(x[5], 20 <= x[0] <= 120, x[1] >= 1) for x in p if not x[2]] == [("symbol+side", True, True)] for p in lanes)
        weak = all([(x[5] if len(x) > 5 else "set") in ("set", "side", "all", "signal+side") and x[1] == 1 for x in p if x[2]] == [True] for p in lanes)
        sets = [s for s in book.sets if s.group == 2]
        kinds = {(hb.ALL_SIGNALS[s.signal][0], s.range) for s in sets}
        whole = all((x, r) in kinds for x in ss.NATIVE if x not in hb.REVERSALS and x != "narrow-range-break" for r in ss.RANGES)
        shared = {book._pool[i] for i, s in enumerate(book.sets) if s.group == 2} == {2} and len({book.part[i] for i, s in enumerate(book.sets) if s.group == 2}) == 3
        off = set(cfg["paperOnly"])
        quiet = all(paper == (s.stop == 3.0 or s.pack in off) for s, paper in zip(book.sets, book.paper) if s.group == 2) and off <= {s.pack for s in book.sets}
        good = good and strong and weak and whole and shared and quiet and len(mine) == 12 and not pooled & set(mine)
        said.append(f"{name}: {len(mine)} paths, strong {strong}, weak {weak}, {len(kinds)} source ranges {whole}, shared {shared}, 3 % on paper {quiet}")
    history = _history(9, 1500, 8)
    small = {"enabled": True, "volumes": [3], "stops": [3], "block": False, "indications": {"kama": True, "ema-trend": True, "ema-cross": True, "donchian": True, "obv-trend": True}}
    paths = [[[{"n": 4, "atLeast": 0.7, "by": "symbol+side"}], [{"n": 6, "below": 1, "by": "side"}]], [[{"n": 3, "atLeast": 0.7, "by": "symbol+side"}], [{"n": 2, "below": 1}]], [[{"n": 2, "below": 1}], [{"n": 3, "atLeast": 0.7, "by": "symbol+side"}]]]
    row = lambda run: {(run[0].sets[r.set_i].id, r.symbol, r.entry_hour): r.volume for r in run[2] if run[0].sets[r.set_i].group == 2}
    all_, *one = (row(_runs({**small, "groups": {"signals": {"lanes": ps[0], "paths": ps[1:]}}}, history)) for ps in (paths, *([p] for p in paths)))
    adds = all(v == sum(o.get(k, 0) for o in one) for k, v in all_.items()) and set(all_) == {k for o in one for k in o}
    return good and adds and all(sum(o.values()) for o in one), f"{'; '.join(said)}; volumes {sum(all_.values())} = {[sum(o.values()) for o in one]}"


def a_frame_holds_its_trailing_sets_as_long_as_it_says():
    """A frame's `stopVolumes`, `stopModes` and `hold` are the trailing Sets' own: the TP steps keep `volumes`, `modes` and FRAME_HOLD; orders leave by time exactly then, and a position's id
    carries the hours, so a changed setting or a restart never moves an open position's time exit. Absent = the Sets and ids of before."""
    history = _history(5, 2900, 4)
    base = {"enabled": True, "tf": 5, "volumes": [3], "modes": ["follow", "fade"], "stops": [8], "steps": [50], "slRatios": [2], "block": False, "lanes": [[{"n": 1, "below": 10}]]}
    book, opened, closed = _runs({**base, "stopVolumes": [4, 200], "stopModes": ["follow"], "hold": 10}, history)
    kinds = {(bool(s.step), s.volume, s.fade, s.hold) for s in book.sets}
    want = {(True, 3.0, False, hb.FRAME_HOLD), (True, 3.0, True, hb.FRAME_HOLD), (False, 4.0, False, 120), (False, 200.0, False, 120)}
    late = [r for r in closed if r.reason == "time" and not book.sets[r.set_i].step]
    timed = bool(late) and all(r.exit_hour - r.entry_hour == 120 for r in late)
    live = hl.HourLive("", lambda b: [], tf=5)
    live.book = book
    rows = live.bundles(opened)
    ids = {(hl.parse(b.set_id).hold, b.hold, bool(hl.parse(b.set_id).target)) for b in rows}
    kept = hl.parse("hour:L:5m:d8h10:@1"), hl.parse("hour:L:5m:d8h10b:@1"), hl.parse("hour:L:5m:d8:@1"), hl.parse("hour:S:1h:d3:@7")
    same = [k.hold for k in kept] == [120, 120, hb.FRAME_HOLD, hb.hold_of(3.0)] and kept[1].add and hl.state_of("hour:L:5m:d8h10:@1", pt.SetState).hold_bars == 600
    old = hb.HourBook(base)
    plain = {(s.volume, s.hold) for s in old.sets} == {(3.0, hb.FRAME_HOLD)} and all("h" not in b.set_id.split(":")[3] for b in _bundles(old, history))
    return kinds == want and timed and ids == {(120, 120, False), (hb.FRAME_HOLD, hb.FRAME_HOLD, True)} and same and plain, f"{len(late)} orders left by time after 120 candles; Sets {len(book.sets)}; holds in ids {sorted(ids)}"


def the_pretest_keeps_losing_indications_on_paper():
    """An indication and direction opens orders only on days before which its paper orders of the last days reached the PF, recomputed here from the plain list of closed orders. The paper orders,
    the windows and the orders of all others stay the same, and a setting that cannot be read is off."""
    history = _history(6, 2600, 9)
    base = {"enabled": True, "volumes": [3], "stops": [2, 4], "lanes": [[{"n": 5, "below": 1.0, "by": "side"}]], "paths": [[[{"n": 8, "atLeast": 0.6, "by": "signal+side"}]]]}
    plain, opened0, closed0 = _runs(base, history)
    book, opened, closed = _runs({**base, "pretest": {"days": 10, "atLeast": 0.9}}, history)
    day, bad, refused, kept = lambda h: h // 24, 0, 0, 0
    before = {(o.set_i, o.symbol, o.entry_hour): o.volume for o in opened0}
    for o in opened:
        s, first = book.sets[o.set_i], day(o.entry_hour) * 24
        nets = [r.net for r in closed0 if (book.sets[r.set_i].signal, book.sets[r.set_i].side) == (s.signal, s.side) and first - 240 <= r.exit_hour < first]
        fails = sum(x for x in nets if x > 0) < 0.9 * -sum(x for x in nets if x < 0)
        was = before[o.set_i, o.symbol, o.entry_hour]
        bad += o.volume != (0 if fails else was)
        refused += fails and was > 0
        kept += o.volume > 0
    same = [(r.set_i, r.symbol, r.exit_hour, r.net) for r in closed] == [(r.set_i, r.symbol, r.exit_hour, r.net) for r in closed0]
    report = book.report()
    counted = sum(t[k][-1][0] for t in book._totals for k in range(2)) == sum(r.volume for r in closed)
    off = [hb.pretest_of(x) for x in (None, 3, {"days": 0}, {"days": True}, {"days": 10, "atLeast": 0}, {"days": 10, "enabled": False})]
    ok = not bad and refused > 20 and kept > 20 and same and counted and set(off) == {(0, 0.0)} and "pretest" not in plain.report() and report["pretest"]["days"] == 10
    return ok, f"{len(opened)} orders, {bad} differ, {refused} refused, {kept} opened; paper orders the same {same}, counted {counted}, off today {len(report['pretest']['off'])} of {report['pretest']['configs']}"


def the_auto_minimum_pf_is_learned_by_every_group_alone():
    """`autoPf` against a plain reading: for every order that passes all stages each relation reads the PF of its own last n results and looks up what followed such readings before. What it learned holds
    only when both halves of that past have the samples, earned and beat the default; else the default holds. Refused orders stay on paper and teach on; another group's orders, and every result, stay."""
    from fractions import Fraction as F
    history = _history(8, 2600, 9)
    base = {"enabled": True, "volumes": [3], "stops": [2, 4], "indications": {"move": True, "ema-trend": ["short", "medium"]},
            "lanes": [[{"n": 5, "below": 1.6, "by": "side"}]], "paths": [[[{"n": 8, "atLeast": 0.4, "by": "signal+side"}]]]}
    _, opened0, closed0 = _runs(base, history)
    before = {(o.set_i, o.symbol, o.entry_hour): o.volume for o in opened0}
    notes, ok = [], True
    for asks, default, samples in (("range", 0.0, 8), ("least", 0.6, 8), ("range", 0.0, 1000), ("range", 1.2, 1000)):
        rule = {"last": 6, "by": ["source", "type", "source+type"], "need": 2, "ask": asks, "memory": 60, "samples": samples, "better": 0.05, "default": default}
        book, opened, closed = _runs({**base, "groups": {"indications": {"autoPf": rule}}}, history)
        ends = {(r.set_i, r.symbol, r.entry_hour): (r.exit_hour, n, r.net) for n, r in enumerate(closed)}
        rows, kept, waiting, bad, refused, traded, learned, capped = {}, {}, [], 0, 0, 0, 0, 0
        def choice(past):
            past = past[-60:]
            half = len(past) // 2
            best, at_default = None, None
            for a in range(8):
                for b in range(1, 9):
                    if a >= b or not (b == 8 or asks == "range" and a == 0):
                        continue
                    marks = []
                    for part in (past[:half], past[half:]):
                        nets = [net for k, net in part if a <= k < b]
                        gain, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
                        pf = min(5.0, gain / loss) if loss else 5.0 if gain else 0.0
                        marks.append((pf - 1) * len(nets) / (len(nets) + samples) if len(nets) >= samples else 0.0)
                    score = max(0.0, min(marks))
                    if b == 8 and a == min(k for k in range(8) if hb.FLOORS[k] >= default):
                        at_default = score
                    if best is None or (score, b - a, -a) > best[0]:
                        best = (score, b - a, -a), (a, b)
            return best[1] if len(past) >= 2 * samples and best[0][0] > at_default * 1.05 + 1e-12 else None
        for o in opened:
            s, was = book.sets[o.set_i], before[o.set_i, o.symbol, o.entry_hour]
            for w in sorted(w for w in waiting if w[0] < o.entry_hour):
                waiting.remove(w)
                _, _, net, keys, reads = w
                for key, pf in zip(keys, reads):
                    if pf >= 0:
                        kept.setdefault(key, []).append((max(k for k in range(8) if pf >= hb.FLOORS[k]), net))
                    rows.setdefault(key, []).append(int(net * hb.SCALE))
            if s.group != 1 or not was:
                bad += o.volume != was
                continue
            source, reads, says = hb.ALL_SIGNALS[s.signal][0], [], 0
            keys = [("source", source, s.side), ("type", s.range, s.side), ("source+type", s.signal, s.side)]
            for key in keys:
                last = rows.get(key, [])[-6:]
                gain, loss = sum(x for x in last if x > 0), -sum(x for x in last if x < 0)
                pf = -1.0 if len(last) < 6 else float(F(gain, loss)) if loss else 99.0 if gain else 0.0
                reads.append(pf)
                got = choice(kept.get(key, [])) if pf >= 0 else None
                learned += got is not None
                capped += got is not None and got[1] < 8
                says += pf < 0 or (pf >= default if got is None else got[0] <= max(k for k in range(8) if pf >= hb.FLOORS[k]) < got[1])
            lets = says >= 2
            bad += o.volume != (was if lets else 0) or o.asked != ((tuple(reads), lets) if reads else ())
            refused += not lets
            traded += lets
            end = ends.get((o.set_i, o.symbol, o.entry_hour))
            if end:
                waiting.append((*end, keys, reads))
        same = [(r.set_i, r.symbol, r.exit_hour, r.net) for r in closed] == [(r.set_i, r.symbol, r.exit_hour, r.net) for r in closed0]
        said = book.report()["autoPf"]
        counted = sum(x["orders"] + x["paper"] for x in said) == sum(1 for o in opened if o.asked and (o.set_i, o.symbol, o.entry_hour) in ends)
        few = samples == 1000
        ok = ok and not bad and traded > 30 and same and counted and (learned > 30) == (not few) and (capped > 10) == (asks == "range" and not few) and (refused > 20) == (not few or default > 0)
        notes.append(f"{asks} from {default} with {samples} samples: {bad} differ, {learned} learned, {refused} refused, {traded} opened, same {same}, counted {counted}")
    off = [hb.floor_of(x) for x in (None, 3, {"enabled": False}, {"by": ["none"]}, {"by": []})]
    wild = hb.floor_of({"last": True, "need": 99, "better": 9, "memory": 1, "samples": 0, "default": -1, "by": ["symbol", "symbol", 3]})
    usual = (12, 2, True, 400, 20, 0.05, 0.0)
    return ok and set(off) == {None} and wild == (("symbol",), 12, 1, *usual[2:]) and hb.floor_of({}) == (("source", "type", "source+type"), *usual), "; ".join(notes)


def reversal_sources_run_without_turnover_and_on_four_candles():
    """A group with `volumes` of its own: its Sets exist once per such multiple, the Sets and orders of all other groups stay. 0 asks for no turnover. The -x4 sources start exactly where the plain source starts on
    bars of four candles that end on this candle, asked anew on every candle."""
    import signal_sources as ss
    history = _history(6, 2600, 7)
    gone = list(history)[0]
    history = {**history, gone: [r for r in history[gone] if r[0] % 97]}                                       # a coin with holes
    plain = {"enabled": True, "volumes": [3, 5], "stops": [3, 5], "indications": {"move": True, "rsi-reversal": ["medium"]}}
    base = {**plain, "indications": {**plain["indications"], "range-sweep": ["short"], "wick-reject-x4": ["medium"], "range-sweep-x4": ["short"], "rsi-reversal-x4": ["short"]}, "groups": {"reversal": {"volumes": [0], "stops": [3], "lanes": [[{"n": 0}]]}}}
    book0, opened0, _ = _runs(plain, history)
    book, opened, _ = _runs(base, history)
    key = lambda b, o: (b.sets[o.set_i].id, o.symbol, o.entry_hour, o.volume)
    others = sorted(key(book, o) for o in opened if book.sets[o.set_i].group != 3) == sorted(key(book0, o) for o in opened0 if book0.sets[o.set_i].group != 3)
    volumes = {s.volume for s in book.sets if s.group == 3} == {0.0} and {s.volume for s in book.sets if s.group != 3} == {3.0, 5.0}
    traded = {book.sets[o.set_i].stop for o in opened if o.volume and book.sets[o.set_i].group == 3} == {3.0}
    want, got = set(), {(book.sets[o.set_i].pack, book.sets[o.set_i].side, o.symbol, o.entry_hour) for o in opened if "-x4-" in book.sets[o.set_i].pack and book.sets[o.set_i].stop == 3.0}
    for symbol, rows in history.items():
        for n in range(book.warmup, len(rows)):
            back = [rows[max(0, n + 1 - book.keep):n + 1][::-1][k:k + 4][::-1] for k in range(0, min(n + 1, 4 * 130), 4)]
            bars = [(x[0][1], max(y[2] for y in x), min(y[3] for y in x), x[-1][4], sum(y[4] * y[5] for y in x)) for x in back if len(x) == 4][::-1]
            o, h, l, c, t = ([x[k] for x in bars] for k in range(5))
            for source, name in (("wick-reject", "medium"), ("range-sweep", "short"), ("rsi-reversal", "short")):
                d = ss.starts([(source, name)], o, h, l, c, t)[0]
                if d:
                    want.add((f"hour-{source}-x4-{name}", d, symbol, rows[n][0]))
    plain_want, plain_got = set(), {(book.sets[o.set_i].pack, book.sets[o.set_i].side, o.symbol, o.entry_hour) for o in opened if book.sets[o.set_i].pack == "hour-rsi-reversal-medium" and book.sets[o.set_i].stop == 3.0}
    for symbol, rows in history.items():
        for n in range(book.warmup, len(rows)):
            part = rows[max(0, n + 1 - book.keep):n + 1]
            d = ss.starts([("rsi-reversal", "medium")], *([x[k] for x in part] for k in (1, 2, 3, 4)), [x[4] * x[5] for x in part])[0]
            if d:
                plain_want.add(("hour-rsi-reversal-medium", d, symbol, rows[n][0]))
    seen = {(p, d, s, h) for p, d, s, h in want if (p, d, s, h) in got}
    busy = want - got                                                     # the Set still held an order of that coin
    held = {}
    for o in opened:
        held.setdefault((book.sets[o.set_i].pack, book.sets[o.set_i].side, o.symbol), []).append(o)
    explained = all(any(x.entry_hour < h for x in held.get((p, d, s), ())) for p, d, s, h in busy)
    plain_busy = plain_want - plain_got
    plain_ok = plain_got <= plain_want and len(plain_got) > 60 and all(any(x.entry_hour < h for x in held.get((p, d, s), ())) for p, d, s, h in plain_busy)
    ok = others and volumes and traded and got <= want and len(seen) > 60 and explained and plain_ok
    return ok, f"other groups the same {others}, volumes {volumes}, stops {traded}, {len(got)} x4 starts, {len(got - want)} not in the plain reading, {len(busy)} while one was open; plain rsi-reversal {len(plain_got)} starts, all due ones open {plain_ok}"


def ranges_paper_sets_and_carrying_on():
    """(1) A group split into ranges: every range trades exactly as in a book that holds nothing but its own indications. (2) Distances and indications on paper open nothing; all other orders
    and every paper order stay the same. (3) `carry` adds to a chain exactly the chains that let everything through from Real on, never at Base or Main."""
    history = _history(8, 1700, 12)
    lane = lambda n, by=None, **kw: [{"n": n, **kw, **({"by": by} if by else {})}]
    a, b, c, d = lane(8, "side", atLeast=0.8), lane(5, "all", below=1.3), lane(4, below=1.2), lane(3, "side", below=1.5)
    kinds, spans = ("move", "ema-trend"), ("short", "medium", "long")
    def cfg(names, groups, **kw):
        return {"enabled": True, "volumes": [2], "stops": [3, 5], "block": False, "lanes": [a, b], "indications": {k: list(names) for k in kinds}, "groups": groups, **kw}
    key = lambda book, o: (book.sets[o.set_i].id, o.symbol, o.entry_hour)
    def orders(conf):
        book, opened, _ = _runs(conf, history)
        return book, {key(book, o): o.volume for o in opened if book.sets[o.set_i].range}
    test = {"days": 6, "atLeast": 0.9}
    own = {"short": {"pretest": test}, "medium": {"lanes": [lane(6, "signal+side", below=1.4)]}, "long": {}}
    book, split = orders(cfg(spans, {g: {"ranges": own} for g in ("indications", "signals")}))
    _, whole = orders(cfg(spans, {}))
    apart = {}
    for name in spans:
        apart.update(orders(cfg((name,), {}, **{k: v for k, v in own[name].items()}))[1])
    wrong = sum(split[k] != v for k, v in apart.items()) + (set(split) != set(apart))
    named = sorted(book.report()["groups"]["signals"]["ranges"])
    base = cfg(spans, {}, paths=[[b, a]])
    _, free = orders(base)
    quiet, paper = orders({**base, "groups": {"indications": {"stops": [5]}}, "paperOnly": ["ema-cross", "ema-trend-short:L", 7]})
    silent = lambda s: s.group == 1 and s.stop == 3 or s.pack == "ema-trend-short" and s.side > 0
    ids = {s.id: silent(s) for s in quiet.sets}
    held = sum(v > 0 for k, v in free.items() if ids[k[0]])
    differ = sum(paper[k] != (0 if ids[k[0]] else v) for k, v in free.items()) + (set(free) != set(paper))
    chain = lambda *stages: orders({**base, "lanes": list(stages), "paths": []})[1]
    more, carried = orders({**base, "lanes": [a, b, c, d], "paths": [], "carry": True})
    parts = [chain(a, b, c, d), chain(a, b, c), chain(a, b, d), chain(a, b)]
    added = sum(v != sum(p[k] for p in parts) for k, v in carried.items())
    early = sum(hb.CARRY in stage for path in more.paths for stage in path[:2])
    zero = hb.lanes_of([a, [{"n": 0}]])[1]
    ok = (not wrong and split != whole and named == ["long", "medium", "short"] and not differ and held > 20 and quiet.report()["paperOnly"] == sum(ids.values())
          and not added and sum(carried.values()) > sum(parts[0].values()) and len(more.paths) == 4 and not early and zero == (hb.CARRY,))
    return ok, (f"{len(split)} orders of {named}, {wrong} differ from each range alone, as one pool the same {split == whole}; {differ} differ with {sum(ids.values())} Sets on paper ({held} orders held back); "
                f"carry: {len(more.paths)} chains, {added} differ, volume {sum(parts[0].values())} -> {sum(carried.values())}, at Base or Main {early}")


def _bundles(book, history):
    live = hl.HourLive("", lambda b: [], tf=book.tf)
    live.book = book
    return live.bundles(hb.replay(book, history)[0])


def a_small_account_opens_what_enough_chains_agree_on():
    """`agree` N: live opens a position with one volume when at least N orders ask for it, none under it; its add follows the same count. The book itself does not change."""
    def order(symbol, volume, set_i=0, hour=7):
        return hb.Order(set_i, symbol, hour, 100.0, 0.03, 240, (3,), volume)
    def live_of(agree):
        live = hl.HourLive("", lambda b: [], tf=60)
        live.book = hb.HourBook({"enabled": True, **({} if agree is None else {"agree": agree})})
        live.book.hour = 9
        return live
    sets = live_of(None).book.sets
    twin = next(i for i, s in enumerate(sets) if i and (s.side, s.stop, s.target) == (sets[0].side, sets[0].stop, sets[0].target))      # another signal with the same stop: the same position
    rows = [order("A", 3), order("A", 2, twin), order("B", 4), order("C", 5)]
    def seen(live):
        live.book.adds = rows
        return [{b.symbol: len(b.sets) for b in got} for got in (live.bundles(rows), live.add_bundles())]
    plain, five, bad = seen(live_of(None)), seen(live_of(5)), seen(live_of(True))
    ok = plain == [{"A": 5, "B": 4, "C": 5}] * 2 and five == [{"A": 1, "C": 1}] * 2 and bad == plain and live_of(5).book.report()["agree"] == 5 and "agree" not in live_of(None).book.report()
    return ok, f"every volume {plain[0]}, five must agree {five[0]}, adds {five[1]}"


def a_pack_on_paper_is_judged_and_opens_nothing():
    """`packsOnPaper`: the pack keeps its Sets and its valid ones, only the list live mirrors is empty; the other packs are untouched and a broken value changes nothing."""
    from set_engine import SetBook
    out = {}
    for name, raw in (("none", None), ("general", ["general"]), ("bad", "general")):
        b = SetBook()
        b.load({**overlay(), "stageLastN": {"enabled": True}, "execAllSets": True, **({} if raw is None else {"packsOnPaper": raw})})
        b.lane_rank_key = lambda st: st.id
        b._eligible_exec = lambda pack, kind, side, b=b: [s for s in b.sets.values() if s.pack == pack and s.kind == kind and s.side in (0, side)]
        out[name] = (len(b.sets), *(len(b.exec_orders(pack, 1)) for pack in ("general", "indications")))
    ok = out["none"] == out["bad"] and min(out["none"]) > 0 and out["general"] == (out["none"][0], 0, out["none"][2])
    return ok, f"Sets, orders of general, of indications: {out}"


def a_larger_account_opens_more_by_itself():
    """`byEquity`: the largest level the account reaches replaces `agree` and its windows, the hour and every frame on its own; back only under 80 % of a level, no change while the equity is unknown, and no
    level (or no such key) leaves the settings as they are, so the book is not built anew. The trader hands its own equity over."""
    raw = {"enabled": True, "agree": 100, "stops": [5], "byEquity": [{"from": 50, "agree": 20}, {"from": 20, "agree": 50, "agreeLanes": [{"n": 9, "below": 1, "by": "side"}]}, {"from": -1, "agree": 1}, "x"],
           "frames": [{"tf": 30, "stops": [5], "agree": 40, "byEquity": [{"from": 30, "agree": 5}]}]}
    at, got = {}, []
    for equity in (1.6, 20.0, 17.0, 15.9, 31.0, 0.0, 60.0, 41.0, 39.0, 1.0):
        out = hl.for_account(raw, equity, at)
        got.append((out["agree"], out["frames"][0]["agree"], len(out.get("agreeLanes", ()))))
    want = [(100, 40, 0), (50, 40, 1), (50, 40, 1), (100, 40, 0), (50, 5, 1), (50, 5, 1), (20, 5, 0), (20, 5, 0), (50, 5, 1), (100, 40, 0)]
    plain = {"enabled": True, "agree": 3, "frames": [{"tf": 5}]}
    live = hl.HourLive("", lambda b: [], tf=60)
    live.configure(hl.for_account(raw, 1.6, live.levels), 0.001)
    first = live.book
    live.configure(hl.for_account(raw, 2.6, live.levels), 0.001)
    same = live.book is first
    live.configure(hl.for_account(raw, 66.0, live.levels), 0.001)
    ok = got == want and hl.for_account(plain, 99.0, {}) == plain and hl.for_account(None, 9.0, {}) is None and same and live.book.agree == 20 and live.frames[30].book.agree == 5 \
        and "for_account((getattr(self, \"overlay\", None) or {}).get(\"hourSets\"), self.equity" in inspect.getsource(pt.Pulse._hour_loop)
    return ok, f"agree of the hour, of the frame, windows: {got}"


def agreed_positions_have_windows_of_their_own():
    """`agreeLanes`: a position enough orders agree on opens when one of the windows over the earlier ones reads the wanted result. Against a plain reading of the whole list, on random orders;
    the ones that did not open count in the windows too, a later close never moves an entry, and live opens exactly those. A TP step outside `tradeSteps` is judged and opens nothing."""
    rng = random.Random(5)
    spec = [{"n": 4, "below": 1.0, "by": "stop+side"}, {"n": 3, "atLeast": 1.5, "by": "symbol"}]
    book = hb.HourBook({"enabled": True, "agree": 5, "agreeLanes": spec + [{"n": 0, "below": 1}, {"n": 5, "by": "side"}, {"n": 5, "below": 1, "by": "signal+side"}]})
    sets = [i for i, s in enumerate(book.sets) if s.stop in (3.0, 5.0)][:24]
    history, running, wrong, opened_n = [], [], 0, 0
    live = hl.HourLive("", lambda b: [], tf=60)
    live.book = book
    pf = lambda nets: (sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0))
    for hour in range(1, 400):
        done = [x for x in running if x["end"] <= hour]
        running = [x for x in running if x["end"] > hour]
        closed = [hb.Closed(i, x["key"][0], x["key"][4], hour, x["net"], 3, "sl", None, -1, v) for x in done for i, v in x["orders"]]
        history += done
        taken, rows = {x["key"][:4] for x in running}, {}
        for i in rng.sample(sets, 5):
            s, symbol = book.sets[i], rng.choice("AB")
            key = (symbol, s.side, s.stop, s.target, hour)
            if key[:4] not in taken:
                rows.setdefault(key, []).append((i, rng.choice((0, 2, 3, 6))))
        fresh = [hb.Order(i, k[0], hour, 100.0, 0.03, 240, (3,), v) for k, v_ in rows.items() for i, v in v_]
        book._agree(fresh, closed)
        for key, orders in rows.items():
            if sum(v for _, v in orders) < 5:
                wrong += key in book.agreed
                continue
            a = [x["net"] for x in history if x["key"][1:3] == key[1:3]][-4:]
            b = [x["net"] for x in history if x["key"][0] == key[0]][-3:]
            want = not a or pf(a)[0] < pf(a)[1] or bool(b) and pf(b)[0] >= 1.5 * pf(b)[1]
            wrong += book.agreed.get(key) is not want
            opened_n += want
            wrong += want is not (key[:3] in {(b.symbol, b.side, b.stop) for b in live.bundles(fresh)})
            running.append({"key": key, "orders": [(i, v) for i, v in orders if v], "end": hour + rng.randint(1, 9), "net": rng.choice((-1.0, -0.5, 0.4, 1.3))})
    steps = hb.HourBook({"enabled": True, "tf": 30, "stops": [], "steps": [3, 50, 100], "slRatios": [1], "tradeSteps": [50, 100]})
    quiet = {s.step for s, paper in zip(steps.sets, steps.paper) if paper}
    ok = not wrong and len(book.agree_lanes) == 2 and 50 < opened_n < len(history) + len(running) and quiet == {3} and {s.step for s in steps.sets} == {3, 50, 100}
    return ok, f"{len(history) + len(running)} agreed, {opened_n} opened, {wrong} unlike the plain reading, in the book or live; steps on paper {quiet}"


def the_new_sources_equal_their_plain_reading():
    """Supertrend, TEMA cross, wick rejection and narrow-range break, every candle of random series against loops written from their definitions; a later candle never moves an earlier state."""
    import signal_sources as ss
    rng = random.Random(77)
    wrong, fired, later = {}, {}, 0
    for _ in range(3):
        rows, c = [], 100.0
        for _ in range(420):
            o, c = c, c * math.exp(rng.gauss(0, 0.012))
            if len(rows) in (70, 71, 72):                                 # opens and closes beyond the extreme with a long wick: not back inside, no rejection
                o = c = min(r[2] for r in rows[-51:]) * 0.99
                rows.append((o, o, o * 0.9, c, 5.0))
                continue
            rows.append((o, max(o, c) * (1 + abs(rng.gauss(0, 0.015))), min(o, c) * (1 - abs(rng.gauss(0, 0.015))), c, rng.uniform(1, 9)))
        O, H, L, C, V = (list(x) for x in zip(*rows))
        for name, n in (("short", 10), ("medium", 20), ("long", 50)):
            def smooth(xs, k, first):
                out = [None] * len(xs)
                for i in range(first + k - 1, len(xs)):
                    out[i] = sum(xs[first:first + k]) / k if i == first + k - 1 else xs[i] * 2 / (k + 1) + out[i - 1] * (1 - 2 / (k + 1))
                return out
            def tema(k):
                a = smooth(C, k, 0); b = smooth(a, k, k - 1); d = smooth(b, k, 2 * k - 2)
                return [None if z is None else 3 * x - 3 * y + z for x, y, z in zip(a, b, d)]
            fast, slow = tema(n // 2), tema(n)
            want = {"tema-cross": [0 if x is None or y is None else (x > y) - (x < y) for x, y in zip(fast, slow)], "wick-reject": [0] * len(C), "narrow-range-break": [0] * len(C), "supertrend": [0] * len(C)}
            atr, up, down, side = H[0] - L[0], None, None, 0
            for i in range(1, len(C)):
                atr = atr * (1 - 1 / n) + max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1])) / n
                if up is None:
                    up, down = (H[0] + L[0]) / 2 + 3 * (H[0] - L[0]), (H[0] + L[0]) / 2 - 3 * (H[0] - L[0])
                mid = (H[i] + L[i]) / 2
                up = mid + 3 * atr if C[i - 1] > up else min(up, mid + 3 * atr)
                down = mid - 3 * atr if C[i - 1] < down else max(down, mid - 3 * atr)
                side = 1 if C[i] > up else -1 if C[i] < down else side
                want["supertrend"][i] = side if i >= n else 0
                if i >= n:
                    share = (C[i] - L[i]) / (H[i] - L[i])
                    top, low = max(H[i - n:i]), min(L[i - n:i])
                    want["wick-reject"][i] = 1 if L[i] < low and C[i] > low and share > 0.75 else -1 if H[i] > top and C[i] < top and share < 0.25 else 0
                if i > n and all(H[i - 1] - L[i - 1] <= H[j] - L[j] for j in range(i - 1 - n, i - 1)):
                    want["narrow-range-break"][i] = 1 if C[i] > H[i - 1] else -1 if C[i] < L[i - 1] else 0
            for source, w in want.items():
                got = ss.states(C, source, name, H, L, V, O)
                wrong[source] = wrong.get(source, 0) + sum(x != y for x, y in zip(got, w))
                fired.setdefault(source, set()).update((name, x) for x in got if x)
                later += got[:300] != ss.states(C[:300], source, name, H[:300], L[:300], V[:300], O[:300])
    return not any(wrong.values()) and not later and all(len(v) == 6 for v in fired.values()), f"states that differ {wrong}, moved by a later candle {later}, ranges and sides that fired {({k: len(v) for k, v in fired.items()})}"


def groups_are_judged_on_their_own():
    """Every order's stages from nothing with four groups in one book, the reversal sources on paths of their own and scopes over the exit: a pooled window reads its own group only,
    and the volume-shock Sets trade exactly as without the others."""
    history = _history(9, 1500, 8)
    lane = lambda n, by=None, **kw: [{"n": n, **kw, **({"by": by} if by else {})}]
    chains = [[lane(8, "side", atLeast=0.9), lane(5, "exit+side", below=1.4)], [lane(6, "step+side", below=1.3), lane(4, "all", atLeast=0.8)]]
    mine = [[lane(3, "side", atLeast=0.3), lane(2, "side", below=6.0)]]
    cfg = {"enabled": True, "volumes": [3], "stops": [3], "steps": [25], "block": False, "lanes": chains[0], "paths": chains[1:],
           "indications": {"move": True, "rsi": True, "ema-trend": True, "rsi-reversal": True}, "groups": {"reversal": {"lanes": mine[0]}}}
    book, opened, closed = _runs(cfg, history)
    name = lambda s: "steps" if s.step else "shock" if s.signal < len(hb.SIGNALS) else {"ema-trend": "signals", "rsi-reversal": "reversal"}.get(hb.ALL_SIGNALS[s.signal][0], "indications")
    level_of, wrong, per = {}, 0, {}
    orders = {(o.symbol, o.set_i, o.entry_hour): o for o in opened}
    everything = chains + mine
    for r in sorted(closed, key=lambda x: x.entry_hour):
        s, got = book.sets[r.set_i], []
        for k, chain in enumerate(everything):
            if (name(s) == "reversal") != (k == 2):
                got.append(-1)
                continue
            done = 0
            for level, (rule,) in enumerate(chain):
                by = rule.get("by", "set")
                nets = [x.net for x in closed if x.exit_hour < r.entry_hour and name(book.sets[x.set_i]) == name(s) and level_of[x.symbol, x.set_i, x.entry_hour][k] >= level
                        and _scope(by, book.sets[x.set_i], x) == _scope(by, s, r)]
                if not _open_now(nets, rule):
                    break
                done += 1
            got.append(done)
        level_of[r.symbol, r.set_i, r.entry_hour] = got
        wrong += tuple(got) != orders[r.symbol, r.set_i, r.entry_hour].levels or r.volume != got.count(2)
        per.setdefault(name(s), [0, 0])[0] += 1
        per[name(s)][1] += r.volume
    alone = _runs({**cfg, "indications": None, "steps": None, "groups": None}, history)
    key = lambda b, rows: [(b.sets[r.set_i].id, *r[1:5], r.volume) for r in rows if name(b.sets[r.set_i]) == "shock"]
    apart = key(book, closed) == key(alone[0], alone[2]) and "groups" not in alone[0].report()
    figures = {k: (g["base"]["orders"], g["exec"]["orders"]) for k, g in book.report()["groups"].items()} == {k: tuple(v) for k, v in per.items()}
    many = hb.paths_of({"lanes": chains[0], "paths": [[lane(n, below=1.0)] for n in range(1, 40)]})
    return wrong == 0 and apart and figures and len(per) == 5 and all(v[1] for v in per.values()) and len(many) == 40, f"{len(closed)} orders, {wrong} differ, orders and volumes {per}; shock Sets as alone {apart}, figures {figures}, {len(many)} paths"


def long_and_short_never_read_each_other():
    """Owner 2026-12-25: long and short are processed and judged apart. With the shipped x01 settings no window reads both directions, and taking every Set of one direction out of the book leaves the
    other's orders, their volumes and what a small account opens of them exactly as they were."""
    with open(os.path.join(os.path.dirname(os.path.abspath(hb.__file__)), "overlay-bingx-x01.json"), encoding="utf-8") as f:
        cfg = json.load(f)["hourSets"]
    mixed = []

    def look(o, at=""):
        if isinstance(o, dict):
            if "n" in o and ("atLeast" in o or "below" in o) and o.get("by") in ("all", "symbol"):
                mixed.append(at)
            for k, v in o.items():
                look(v, f"{at}/{k}")
        elif isinstance(o, list):
            for k, v in enumerate(o):
                look(v, f"{at}/{k}")

    look(cfg)
    few = {**{k: v for k, v in cfg.items() if k not in ("frames", "byEquity")}, "paths": cfg["paths"][:16], "agree": 2}
    few["groups"] = {**few["groups"], "signals": {**few["groups"]["signals"], "paths": few["groups"]["signals"]["paths"][:4]}, "indications": {**few["groups"]["indications"], "paths": few["groups"]["indications"]["paths"][:16]}}
    history = _history(3, 1500, 6)

    def run(sides):
        book = hb.HourBook(few)
        book._of = {k: [i for i in v if book.sets[i].side in sides] for k, v in book._of.items()}
        rows, let = [], set()
        for k in range(1500):
            _, closed = book.step(1000 + k, {s: c[k][1:6] for s, c in history.items()})
            rows += [(book.sets[r.set_i].id, r.symbol, r.entry_hour, r.exit_hour, r.net, r.volume) for r in closed]
            let |= set(book.agreed.items())
        return rows, let

    both, let = run((1, -1))
    same, counts = True, []
    for side in (1, -1):
        rows, own = run((side,))
        ids = {s.id for s in hb.HourBook(few).sets if s.side == side}
        same = same and rows == [r for r in both if r[0] in ids] and own == {x for x in let if x[0][1] == side}
        counts.append((len(rows), sum(r[5] for r in rows), len(own)))
    return not mixed and same and all(min(c) > 0 for c in counts), f"windows over both directions {mixed[:3]}; long / short orders, volumes, agreed positions {counts}, unchanged without the other {same}"


def _own_walk(history, symbol, side, stop, entry_hour, price, hold):
    """An order with a trailing stop, candle by candle from the rule alone: (exit candle, result before the cost, the best each candle before the exit had reached); None while it is open."""
    at, best, tops = {r[0]: r for r in history[symbol]}, 0.0, {}
    for hour in range(entry_hour + 1, entry_hour + 5000):
        if hour not in at:
            return None
        _, o, h, l, c, _ = at[hour]
        level = best - stop
        low, high = (l / price - 1, h / price - 1) if side > 0 else (1 - h / price, 1 - l / price)
        if low <= level:
            return hour, min(level, side * (o / price - 1)), tops
        if hour >= entry_hour + hold:
            return hour, side * (c / price - 1), tops
        best = max(best, high)
        tops[hour] = high
    return None


def what_is_traded_waits_for_its_confirmation():
    """2027-01-01: `confirm` changes no window: the signals are judged as without it, to the order. What is traded opens at the first close in its band, never after a candle that hit the signal's stop, with its own stop from
    its own price, one a Set and coin at a time. Each traded order again from the candles alone; and Relate learns from traded orders only."""
    history, rnd = _history(5, 1400), random.Random(7)
    for rows in history.values():                                         # wicks: a candle may hit the signal's stop and still close in the band
        for r in rows:
            k = rnd.choice((0, 0, 0, 0, 0, 1, 2))
            r[2], r[3] = r[2] * (1.06 if k == 1 else 1), r[3] * (0.94 if k == 2 else 1)
    done = [_confirmed_as_written(history, low, high) for low, high in ((0, 0.3), (-0.3, 0.1), (-0.95, 0))]      # behind the signal's price a traded order may outlive it
    return all(x[0] for x in done), " | ".join(x[1] for x in done)


def _confirmed_as_written(history, low, high):
    base = {**CONFIG, "lanes": [[{"n": 4, "below": 1.0}]], "paths": [], "block": False, "overall": False}
    plain, opened, before = _runs(base, history)
    book, got, closed = _runs({**base, "confirm": {"from": low, "to": high, "within": 3}, "relate": {"relations": ["set"], "active": [0], "ratio": "back", "last": 8, "votes": 1}}, history)
    key = lambda r: (r.set_i, r.symbol, r.entry_hour, r.exit_hour, r.net)
    signals = [r for r in closed if not r.volume]
    same = sorted(map(key, signals)) == sorted(map(key, before)) and [x.report()["stages"] for x in (book,)][0][0] == plain.report()["stages"][0]
    at = {x: {r[0]: r for r in rows} for x, rows in history.items()}
    want, wrong = {}, 0
    for r in sorted((r for r in opened if r.volume), key=lambda r: r.entry_hour):
        s, e = plain.sets[r.set_i], at[r.symbol][r.entry_hour][4]
        slot = want.setdefault((r.set_i, r.symbol), [-1, -1, {}])          # waits until, runs until, its orders
        if r.entry_hour <= slot[0] or r.entry_hour < slot[1]:
            continue
        slot[0] = r.entry_hour + 3
        for hour in range(r.entry_hour + 1, r.entry_hour + 4):
            if hour not in at[r.symbol]:
                break
            _, _, h, l, c, _ = at[r.symbol][hour]
            if s.side * ((l if s.side > 0 else h) / e - 1) <= -s.stop / 100:
                slot[0] = hour - 1
                break
            if low * s.stop / 100 <= s.side * (c / e - 1) < high * s.stop / 100:
                out = _own_walk(history, r.symbol, s.side, s.stop / 100, hour, c, s.hold)
                slot[0], slot[1] = hour - 1, out[0] if out else 1 << 60
                if out:
                    slot[2][hour] = out[:2]
                break
    traded = [r for r in closed if r.volume]
    for r in traded:
        out = want.get((r.set_i, r.symbol), (0, 0, {}))[2].pop(r.entry_hour, None)
        wrong += out is None or out[0] != r.exit_hour or abs(out[1] - 0.0012 - r.net) > 1e-9
    missing = sum(len(x[2]) for x in want.values())
    taught = sum(len(g.seen.rows) for g in book._backs.values())
    return bool(same and not wrong and not missing and len(traded) > 30 and len(signals) > len(traded) and taught and book.confirms[1] >= len(traded) and not plain.confirm), f"{len(signals)} signals as before, {len(traded)} traded, {wrong} wrong, {missing} missing; windows unchanged {same}"


def a_direct_group_opens_at_once_and_leaves_whole():
    """`groups.<name>.direct` (2027-01-01): beside groups that wait for `confirm`, part with `half` and follow the `majority`, its orders are those of a book without these three; "parts" keeps only the parts. The other groups do not
    change. Live, orders of both kinds with one entry and stop are one family of positions: only the volume of the others is parted, together it is the volume of all."""
    history = _history(6, 1500)
    base = {**CONFIG, "lanes": [[{"n": 4, "below": 1.0}]], "paths": [], "block": False, "overall": False, "indications": {"move": True, "rsi": True}}
    rules = {"confirm": {"from": 0, "to": 0.2, "within": 3}, "half": {"at": [0.5, 1], "part": 0.3}, "majority": {"against": 0.25, "raise": 0.7, "last": 200}}
    def run(config, group):
        book, _, closed = _runs(config, history)
        return book, sorted((book.sets[r.set_i].id, r.symbol, r.entry_hour, r.exit_hour, round(r.net, 12), r.volume, round(r.raised, 12), r.half) for r in closed if r.volume and book.sets[r.set_i].group == group)
    groups = lambda say: {**base, **rules, "groups": {"indications": {"direct": say}}}
    bare, ruled = run(base, 1)[1], run({**base, **rules}, 1)[1]
    whole, parts, halved = run(groups(True), 1)[1], run(groups("parts"), 1)[1], run({**base, "half": rules["half"]}, 1)[1]
    others = [run(x, 0)[1] for x in (groups(True), {**base, **rules})]
    book, _ = run(groups(True), 0)
    live = hl.HourLive(lambda *a: None, lambda *a: None)
    live.book = book
    a, b = (next(i for i, x in enumerate(book.sets) if x.group == g and not x.step and x.side > 0 and x.stop == book.sets[0].stop) for g in (0, 1))
    def order(i, volume):
        row = hb.Order(i, "S0", 900, 100.0, 0.05, 50, (1,), volume)
        row.levels = () if i == a else (1,)
        return row
    got = [sorted(round(x.volume, 9) for x in live.bundles(rows)) for rows in ([order(a, 1), order(b, 2)], [order(a, 1)], [order(b, 2)])]
    hand = got == [[0.3, 0.3, 2.4], [0.3, 0.3, 0.4], [2.0]]
    return whole == bare and parts == halved and others[0] == others[1] and len(bare) > 60 and len(others[0]) > 30 and ruled != bare and parts != bare and hand, (
        f"{len(bare)} orders as without the three rules {whole == bare}, with parts {parts == halved}, {len(others[0])} of the other groups unchanged {others[0] == others[1]}; positions live {got}")


def half_of_an_order_leaves_early():
    """Owner 2027-01-01 ("half out at 2 stop distances"): the same orders, exits and adds as without; a part of each trailing order, and of its Block adds from their own price, leaves at its gain on the candle that reached it, and no result
    that judges a Block size changes. Live the two parts are positions of their own with one stop, and their volumes add up."""
    history = _history(3, 1500)
    block = {"auto": {"last": 6, "ask": "strong", "atLeast": 0.5, "votes": 1}, "sizes": [0.25, 0.5]}
    base = {**CONFIG, "steps": [20], "slRatios": [1], "lanes": [[{"n": 0}]], "paths": [], "overall": False, "block": block}
    _, _, plain = _runs(base, history)
    book, opened, closed = _runs({**base, "half": {"at": [0.5, 1], "part": 0.3, "add": 0.3, "addPart": 0.4}}, history)
    wrong, left, cut, fixed = 0, 0, 0, 0
    at = {x: {r[0]: r for r in rows} for x, rows in history.items()}
    for a, b in zip(plain, closed):
        s = book.sets[b.set_i]
        net, half = a.net, ()
        if s.step:
            fixed += 1
        else:
            out = _own_walk(history, b.symbol, s.side, s.stop / 100, b.entry_hour, at[b.symbol][b.entry_hour][4], s.hold)
            for at_ in (0.5, 1):
                half += tuple(hour for hour, top in sorted(out[2].items()) if top >= at_ * s.stop / 100)[:1]
            net = sum(0.3 * (x * s.stop / 100 - 0.0012) for x, _ in zip((0.5, 1), half)) + (1 - 0.3 * len(half)) * a.net
            left += len(half)
        wrong += (a.set_i, a.symbol, a.entry_hour, a.exit_hour, half) != (b.set_i, b.symbol, b.entry_hour, b.exit_hour, b.half) or abs(net - b.net) > 1e-9
        wrong += [(x[0], x[1], x[3]) for x in a.sizes] != [(x[0], x[1], x[3]) for x in b.sizes]
        for k, (x, hour, whole, much) in enumerate(a.sizes):
            price, gone = at[b.symbol][hour][4], -1
            for later in range(hour + 1, b.exit_hour) if not s.step else ():
                _, _, h, l, _, _ = at[b.symbol][later]
                if s.side * ((h if s.side > 0 else l) / price - 1) >= 0.3 * s.stop / 100:
                    gone = later
                    break
            cut += gone >= 0
            want = 0.4 * (0.3 * s.stop / 100 - 0.0012) + 0.6 * whole if gone >= 0 else whole
            wrong += b.parts[k][0] != gone or abs(b.parts[k][1] - whole) > 1e-12 or abs(b.sizes[k][2] - want) > 1e-9
    live = hl.HourLive(lambda *a: None, lambda *a: None)
    live.book = book
    trail = next(i for i, s in enumerate(book.sets) if not s.step)
    step = next(i for i, s in enumerate(book.sets) if s.step)
    def order(i):
        row = hb.Order(i, "S0", 900, 100.0, 0.05, 50, (1,), 2)
        row.raised = 0.5
        return row
    two, one = live.bundles([order(trail)]), live.bundles([order(step)])
    book.sized_adds, book.adds = [(order(trail), 0.25, 0.8), (order(trail), -0.5, 0.6)], []
    adds = live.add_bundles()
    ids = [hl.parse(b.set_id) for b in two]
    parts = len(two) == 3 and abs(sum(b.volume for b in two) - 3) < 1e-9 and [round(b.volume, 6) for b in two] == [1.2, 0.9, 0.9] and [x.closes for x in ids] == [False, True, True] and all(abs(x.out - k * book.sets[trail].stop) < 1e-9 for x, k in zip(ids[1:], (0.5, 1)))
    again = all(hl.bundle_id(x.side, x.stop, x.hour, False, 60, x.target, 0, x.move, x.out) == b.set_id for x, b in zip(ids, two)) and hl.state_of(two[1].set_id, hb_state).tp_pct == ids[1].out / 100
    down = [hl.parse(b.set_id) for b in adds]
    small = len(adds) == 3 and all(x.add for x in down) and sum(x.closes for x in down) == 1 and abs(sum(b.volume for b in adds) - 2.8) < 1e-9
    whole = len(one) == 1 and abs(one[0].volume - 3) < 1e-9 and hl.parse(one[0].set_id).out == 0
    return bool(len(plain) == len(closed) and not wrong and left > 50 and cut > 20 and fixed > 20 and parts and again and small and whole), f"{len(closed)} orders, {left} left in part, {cut} adds in part, {fixed} with a TP step whole, {wrong} wrong; live parts {parts} {again} {small} {whole}"


def hb_state(**kw):
    return type("State", (), kw)()


def what_works_on_an_order_works_at_stage_real():
    """Owner 2027-01-01 ("Axis, Block, Relate, DCA on stage Real only .. for the validated ones .. no base pool"): no add, no raise and no partial of an order that did not pass every stage is ever made for the trader, and nothing but
    such orders teaches: every DCA volume again from the opened orders that closed before it, one result per hour. DCA never widens a stop and keeps two costs of room. With `validated` the same holds for a Block size behind an `after` window."""
    history, rnd = _history(3, 1500), random.Random(4)
    auto = {"relations": ["type", "symbol"], "last": 8, "atLeast": 0.7, "votes": 1}
    base = {**CONFIG, "volumes": [3, 5], "lanes": [[{"n": 4, "below": 1.0, "by": "side"}]], "paths": [], "overall": False}
    book, _, closed = _runs({**base, "block": False, "dca": {"sizes": [0.25, 0.5], "times": 0.8, "auto": auto}}, history)
    plain = _runs({**base, "block": False}, history)[2]
    same = [(r.set_i, r.symbol, r.entry_hour, r.exit_hour, r.net, r.volume) for r in closed] == [(r.set_i, r.symbol, r.entry_hour, r.exit_hour, r.net, r.volume) for r in plain]
    at = {x: {r[0]: r for r in rows} for x, rows in history.items()}
    wrong, made, held, base_pool = 0, 0, 0, sum(bool(r.dca) for r in closed if not r.volume)
    for r in closed:
        s, want, best = book.sets[r.set_i], [], 0.0
        e = at[r.symbol][r.entry_hour][4]
        for hour in range(r.entry_hour + 1, r.exit_hour) if r.volume else ():
            _, _, h, l, c, _ = at[r.symbol][hour]
            best, ahead = max(best, h / e - 1 if s.side > 0 else 1 - l / e), s.side * (c / e - 1)
            while len(want) < 2 and ahead < 0 and -ahead >= (0.25, 0.5)[len(want)] * s.stop / 100 and ahead > best - s.stop / 100 + 0.0024:
                want.append(((0.25, 0.5)[len(want)], hour, s.side * (e * (1 + s.side * (r.net + 0.0012)) / c - 1) - 0.0012))
        wrong += len(want) != len(r.dca) or any(a[:2] != b[:2] or abs(a[2] - b[2]) > 1e-9 for a, b in zip(want, r.dca))
        for k, (_, hour, _, much) in enumerate(r.dca):
            votes = 0
            for key in (lambda x: (book.sets[x.set_i].group, book.sets[x.set_i].side), lambda x: (x.symbol, book.sets[x.set_i].side)):
                hours = {}
                for x in closed:
                    if x.volume and x.exit_hour < hour and len(x.dca) > k and key(x) == key(r):
                        hours.setdefault(x.exit_hour, []).append(x.dca[k][2])
                means = [sum(v) / len(v) for _, v in sorted(hours.items())][-8:]
                votes += len(means) >= 5 and sum(x for x in means if x > 0) >= 0.7 * -sum(x for x in means if x < 0)
            wrong += abs(much - 0.8 * (votes >= 1)) > 1e-12
            made += much > 0
            held += much == 0
    rule = {"sizes": [0.25, 0.5], "auto": {"last": 5, "votes": 1}}
    late = {**base, "lanes": [[{"n": 5, "atLeast": 0.6, "by": "side"}], [{"n": 6, "atLeast": 1.0, "by": "side", "after": True}]], "dca": {"sizes": [0.25]}, "relate": {"relations": ["set"], "active": [0], "ratio": "back", "last": 8, "votes": 1}}
    taught, kept = [], []
    for only in (False, True):
        x = hb.HourBook({**late, "block": {**rule, "auto": {**rule["auto"], "validated": only}}})
        seen = []
        for hour in range(1000, 2500):
            _, out = x.step(hour, {n: at[n][hour][1:] for n in at if hour in at[n]})
            seen += out
            kept += [row for row, _, _ in x.sized_adds if not row.volume]
        follows = sum(len(r.dca) for r in seen if r.volume)
        base_pool += x.report()["dca"]["sizes"][0]["followed"] != follows or not follows or not any(r.dca for r in seen if not r.volume)
        rows = lambda q: {(r.symbol, x.sets[r.set_i].side, k, r.exit_hour) for r in q for k in range(len(r.sizes))}
        taught.append((sum(len(g.rows) for key, g in x._sizes.items() if key[0] == "symbol"), len(rows(seen)), len(rows([r for r in seen if r.volume]))))
    fewer = taught[1][0] < taught[0][0] and taught[1][2] < taught[1][1]
    return bool(same and not wrong and not base_pool and not kept and made > 20 and held > 20 and fewer and not book.report()["dca"]["sizes"][0]["followed"] == 0), f"{made} DCA adds made, {held} held back, {wrong} wrong, {base_pool} of unvalidated orders; Block behind Real learns {taught}"


def an_active_block_grows_until_it_wins():
    """Owner 2027-01-01 ("parallel -Active subtypes of Block"): beside its own judgement a size is made larger once its adds lost on so many candles in a row in the relation, by more with each, up to a limit, and is back after the first
    win. Every volume against the closed adds before it; nothing else of the book changes."""
    history = _history(3, 1500)
    auto = {"last": 6, "ask": "strong", "atLeast": 1.2, "votes": 2}
    base = {**CONFIG, "lanes": [[{"n": 4, "below": 1.0, "by": "side"}]], "paths": [], "overall": False, "block": {"auto": auto, "sizes": [0.25, 0.5]}}
    _, _, plain = _runs(base, history)
    book, _, closed = _runs({**base, "block": {**base["block"], "active": {"by": "indication", "from": 2, "step": 0.5, "most": 1}}}, history)
    wrong, grown, lost_to = 0, 0, {}
    who = lambda r: (book.sets[r.set_i].signal, book.sets[r.set_i].side)
    for r in closed:
        for k, z in enumerate(r.sizes if r.volume else ()):
            by = lost_to.setdefault((who(r), k), {})
            by[r.exit_hour] = by.get(r.exit_hour, 0.0) + z[2] * r.volume / book.sets[r.set_i].stop
    for a, b in zip(plain, closed):
        wrong += a._replace(sizes=(), parts=()) != b._replace(sizes=(), parts=()) or len(a.sizes) != len(b.sizes)
        for k, (x, y) in enumerate(zip(a.sizes, b.sizes)):
            run = 0
            for hour, net in sorted(lost_to.get((who(b), k), {}).items()):
                if hour < y[1]:
                    run = run + 1 if net < 0 else 0
            more = min(1.0, 0.5 * (run - 1)) if run >= 2 and b.volume else 0.0
            wrong += abs(y[3] - x[3] - more) > 1e-9 or abs(b.parts[k][2] - more) > 1e-12
            grown += more > 0
    loud = {**base, "overall": {"raise": ["type"], "levels": 2, "last": 30}, "relate": {"relations": ["set"], "active": [0], "ratio": "back", "last": 8, "votes": 1}, "dca": {"auto": {"votes": 1, "atLeast": 0.5}},
            "block": {**base["block"], "active": {"from": 1}}}
    raised, quiet = (_runs({**loud, "groups": {"shock": {"plain": flat}}}, history)[2] for flat in (False, True))      # a plain group is followed by all of them and enlarged by none
    touched = lambda rows: (sum(r.raised != 0 for r in rows), sum(z[3] > 0 for r in rows for z in r.sizes), sum(z[3] > 0 for r in rows for z in r.dca))
    still = min(touched(raised)) > 0 and touched(quiet) == (0, 0, 0)
    return bool(still and len(plain) == len(closed) and not wrong and grown > 20 and book.report()["block"]["active"]["adds"] > 0 and not hb.active_of({"active": False})), f"{len(closed)} orders, {grown} adds enlarged, {wrong} wrong; raised, Block adds, DCA adds {touched(raised)}, in a plain group {touched(quiet)}"


CHECKS = [
    ("hour-sets.a-direct-group-opens-at-once-and-leaves-whole", a_direct_group_opens_at_once_and_leaves_whole),
    ("hour-sets.what-is-traded-waits-for-its-confirmation", what_is_traded_waits_for_its_confirmation),
    ("hour-sets.half-of-an-order-leaves-early", half_of_an_order_leaves_early),
    ("hour-sets.what-works-on-an-order-works-at-stage-real", what_works_on_an_order_works_at_stage_real),
    ("hour-sets.an-active-block-grows-until-it-wins", an_active_block_grows_until_it_wins),
    ("hour-sets.long-and-short-never-read-each-other", long_and_short_never_read_each_other),
    ("hour-sets.a-trailing-position-needs-no-target-at-the-venue-and-a-full-venue-opens-nothing", a_trailing_order_needs_no_target_at_the_venue),
    ("hour-sets.a-trail-that-starts-later-follows-the-rule-live-and-replayed", a_trail_that_starts_later_follows_the_rule),
    ("hour-sets.the-shipped-signals-follow-coins-that-trend", the_shipped_signals_follow_coins_that_trend),
    ("hour-sets.the-pretest-keeps-losing-indications-on-paper", the_pretest_keeps_losing_indications_on_paper),
    ("hour-sets.a-frame-holds-its-trailing-sets-as-long-as-it-says", a_frame_holds_its_trailing_sets_as_long_as_it_says),
    ("hour-sets.a-group-runs-its-strict-paths-beside-the-books", a_group_runs_its_paths_beside_the_books),
    ("hour-sets.the-new-sources-equal-their-plain-reading", the_new_sources_equal_their_plain_reading),
    ("hour-sets.micro-patterns-trail-on-their-own-and-high-steps-get-short-stops", micro_sets_and_the_stop_ceiling_per_step),
    ("hour-sets.a-sell-off-is-bought-on-its-first-rising-candle", a_sell_off_is_bought_on_its_first_rising_candle),
    ("hour-sets.a-move-of-hours-is-traded-against-on-its-first-turn", a_move_of_hours_is_traded_against_on_its_first_turn),
    ("hour-sets.a-sudden-fall-is-bought-as-coin-and-market-turn", a_sudden_fall_is_bought_as_coin_and_market_turn),
    ("hour-sets.ten-second-candles-live-equal-the-replay", ten_second_candles_live_equal_the_replay),
    ("hour-sets.an-order-is-passed-over-only-while-nothing-can-happen", an_order_is_passed_over_only_while_nothing_can_happen),
    ("hour-sets.the-trend-sources-start-the-same-way-in-c-and-in-python", the_trend_sources_start_the_same_way_in_c_and_in_python),
    ("hour-sets.short-medium-and-long-are-types-that-share-the-windows-of-a-coin", three_types_share_the_windows_of_a_coin),
    ("hour-sets.the-newest-signals-are-read-without-the-older-ones", the_newest_signals_are_read_without_the_older_ones),
    ("hour-sets.a-book-is-marked-with-the-rules-that-made-it", a_book_is_marked_with_the_rules_that_made_it),
    ("hour-sets.a-restart-goes-on-from-the-kept-book", a_restart_goes_on_from_the_kept_book),
    ("hour-sets.an-entry-never-runs-after-a-price-that-left", an_entry_never_runs_after_a_price_that_left),
    ("hour-sets.indications-run-every-range-as-sets-of-their-own", indications_run_every_range_as_sets_of_their_own),
    ("hour-sets.groups-are-judged-on-their-own", groups_are_judged_on_their_own),
    ("hour-sets.a-refused-size-is-asked-once", a_refused_size_is_asked_once),
    ("hour-sets.no-entry-on-the-wrong-account", no_entry_on_the_wrong_account),
    ("hour-sets.a-part-that-left-gets-no-new-stop", a_part_that_left_gets_no_new_stop),
    ("hour-sets.orders-of-one-candle-open-together", orders_of_one_candle_open_together),
    ("hour-sets.a-group-asks-for-the-account-once", a_group_asks_for_the_account_once),
    ("hour-sets.reversal-sources-run-without-turnover-and-on-four-candles", reversal_sources_run_without_turnover_and_on_four_candles),
    ("hour-sets.the-auto-minimum-pf-is-learned-by-every-group-alone", the_auto_minimum_pf_is_learned_by_every_group_alone),
    ("hour-sets.our-own-stop-that-beats-the-close-is-no-close-by-hand", our_own_stop_that_beats_the_close_is_no_close_by_hand),
    ("hour-sets.a-fired-stop-nobody-was-charged-with-is-no-close-by-hand", a_fired_stop_nobody_was_charged_with_is_no_close_by_hand),
    ("hour-sets.the-fill-sync-asks-for-the-last-minutes", the_fill_sync_asks_for_the_last_minutes),
    ("hour-sets.a-left-over-order-explains-the-parts-it-closed", a_left_over_order_explains_the_parts_it_closed),
    ("hour-sets.an-engine-can-sign-with-a-tag-of-its-own", an_engine_can_sign_with_a_tag_of_its_own),
    ("hour-sets.a-larger-account-opens-more-by-itself", a_larger_account_opens_more_by_itself),
    ("hour-sets.agreed-positions-have-windows-of-their-own", agreed_positions_have_windows_of_their_own),
    ("hour-sets.a-pack-on-paper-is-judged-and-opens-nothing", a_pack_on_paper_is_judged_and_opens_nothing),
    ("hour-sets.trailing-stops-move-together", trailing_stops_move_together),
    ("hour-sets.a-working-stop-is-never-moved-away-from-the-price", a_working_stop_is_never_moved_away_from_the_price),
    ("hour-sets.a-small-account-opens-what-enough-chains-agree-on", a_small_account_opens_what_enough_chains_agree_on),
    ("hour-sets.ranges-paper-sets-and-carrying-on", ranges_paper_sets_and_carrying_on),
    ("hour-sets.a-moved-stop-survives-a-crash", a_moved_stop_survives_a_crash),
    ("hour-sets.an-order-left-working-is-no-close-by-hand", an_order_left_working_is_no_close_by_hand),
    ("hour-sets.parallel-paths-and-scopes-judge-their-own-sets", parallel_paths_and_scopes_follow_the_rule),
    ("hour-sets.relate-raises-after-every-loss-of-its-own-set", relate_raises_after_every_loss_of_its_own_set),
    ("hour-sets.a-young-position-is-booked-by-its-own-fill", a_young_position_is_booked_by_its_own_fill),
    ("hour-sets.shared-beginnings-count-as-each-path-alone", shared_beginnings_count_as_each_path_alone),
    ("hour-sets.block-sizes-run-only-where-they-work", block_sizes_run_only_where_they_work),
    ("hour-sets.real-reads-results-after-block-and-relate", real_reads_results_after_block_and_relate),
    ("hour-sets.the-larger-steps-reach-nothing-of-the-smaller-ones", the_larger_steps_reach_nothing_of_the_smaller_ones),
    ("hour-sets.the-ten-second-replay-steps-only-the-busy-hours-and-loses-nothing", the_ten_second_replay_steps_only_the_busy_hours_and_loses_nothing),
    ("hour-sets.a-size-by-target-is-only-a-size", a_size_by_target_is_only_a_size),
    ("hour-sets.a-slow-sell-off-is-bought-only-while-the-falls-lose", a_slow_sell_off_is_bought_only_while_the_falls_lose),
    ("hour-sets.relate-goes-back-to-net-positive", relate_goes_back_to_net_positive),
    ("hour-sets.every-block-size-is-a-position-of-its-own", every_block_size_is_a_position_of_its_own),
    ("hour-sets.block-overall-judges-every-relation-and-count", block_overall_judges_every_relation_and_count),
    ("hour-sets.each-block-count-steps-up-until-it-is-net-positive", each_block_count_steps_up_until_it_is_net_positive),
    ("hour-sets.relate-asks-for-what-a-win-brings", relate_asks_for_what_a_win_brings),
    ("hour-sets.every-shipped-setting-takes-effect", every_shipped_setting_takes_effect),
    ("hour-sets.the-open-orders-of-a-group-decide-how-large-the-next-one-is", the_open_orders_of_a_group_decide_how_large_the_next_one_is),
    ("hour-sets.a-block-count-is-judged-over-all-its-lanes", a_block_count_is_judged_over_all_its_lanes),
    ("hour-sets.every-part-and-add-walks-again-from-the-candles", every_part_and_add_walks_again_from_the_candles),
    ("hour-sets.the-parts-of-an-order-are-together-the-order", the_parts_of_an_order_are_together_the_order),
    ("hour-sets.even-volumes-lift-good-configs-with-few-orders", even_volumes_lift_good_configs_with_few_orders),
    ("hour-sets.many-windows-at-once-equal-each-alone", many_windows_at_once_equal_each_alone),
    ("hour-sets.auto-lanes-are-chosen-by-earlier-days", auto_lanes_are_chosen_by_earlier_days),
    ("hour-sets.block-rounds-raise-by-the-results-before-an-order", block_rounds_follow_the_rule),
    ("hour-sets.block-counts-one-to-twelve-run-in-steps-until-net-positive", block_counts_run_in_steps),
    ("hour-sets.steps-and-frames-follow-the-rule", steps_and_frames_follow_the_rule),
    ("hour-sets.frames-run-beside-the-hour-and-answer-for-their-own", frames_run_beside_the_hour),
    ("hour-sets.a-symbol-the-venue-does-not-list-is-never-asked-for", a_symbol_the_venue_does_not_list_is_never_asked_for),
    ("hour-sets.each-stage-judges-its-own-set-on-earlier-closes", each_stage_judges_its_own_set),
    ("hour-sets.exits-follow-the-rule-candle-by-candle", exits_follow_the_rule),
    ("hour-sets.block-adds-follow-the-rule-and-no-stage-reads-them", block_adds_follow_the_rule),
    ("hour-sets.nothing-reads-the-future-and-sets-are-independent", nothing_reads_the_future),
    ("hour-sets.late-symbols-and-the-stable-reference-configuration", late_symbols_and_reference),
    ("hour-sets.live-steps-equal-the-replay-over-restart-and-missed-hours", live_steps_equal_the_replay),
    ("hour-sets.missing-answers-never-shift-a-symbols-candles", missing_answers_never_shift_a_symbol),
    ("hour-sets.the-trader-closes-every-position-as-the-replay-does", the_trader_equals_the_replay),
    ("hour-sets.the-demo-reads-the-real-markets-candles", the_demo_reads_the_real_markets_candles),
    ("hour-sets.ten-second-orders-open-coin-by-coin", ten_second_orders_open_coin_by_coin),
    ("hour-sets.block-overall-learns-only-from-orders-that-opened", block_overall_learns_only_from_orders_that_opened),
    ("hour-sets.a-procedure-picks-how-many-results-judge-it", a_procedure_picks_how_many_results_judge_it),
    ("hour-sets.block-adds-come-at-once-and-with-room", block_adds_come_at_once_and_with_room),
    ("hour-sets.small-steps-open-when-enough-coins-turn", small_steps_open_when_enough_coins_turn),
    ("hour-sets.a-fall-opens-as-no-more-positions-than-a-venue-takes", a_fall_opens_as_no_more_positions_than_a_venue_takes),
    ("hour-sets.ten-second-block-adds-open-live", ten_second_block_adds_open_live),
    ("hour-sets.the-live-stop-of-a-ten-second-order-moves-as-in-the-replay", the_live_stop_of_a_ten_second_order_moves_as_in_the_replay),
    ("hour-sets.active-ten-second-orders-are-handled-together", active_ten_second_orders_are_handled_together),
    ("hour-sets.a-small-target-runs-on-and-a-larger-one-locks-its-gain", a_small_target_runs_on_and_a_larger_one_locks_its_gain),
    ("hour-sets.a-second-plain-book-finds-the-same-orders", a_second_plain_book_finds_the_same_orders),
    ("hour-sets.an-open-loss-is-asked-back-once", an_open_loss_is_asked_back_once),
    ("hour-sets.second-turns-and-rushes-are-groups-of-their-own", second_turns_and_rushes_are_groups_of_their_own),
    ("hour-sets.live-opens-one-position-per-bundle-and-trails-it", live_opens_one_position_per_bundle),
]
