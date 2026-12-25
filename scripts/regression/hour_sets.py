"""Volume-shock Sets on hourly candles (server/pulse/hour_book.py): the rules read a second time in plain code, and the stable reference's configuration."""
from __future__ import annotations

import json
import math
import os
import random

import subprocess
import sys
import tempfile
import types

from common import ROOT
import hour_book as hb
import hour_live as hl
import pulse_trader as pt
from exec_mirror import HedgeVenue, SYM, _isolated, _pulse, _quantities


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

    def __call__(self, batch):
        out = []
        for path, extra in batch:
            self.asked += 1
            s = extra["symbol"]
            if s in self.down or s == self.torn and int(extra["startTime"]) <= self.history[s][200][0] * 3600000 <= int(extra["endTime"]):
                out.append((path, extra, {"code": 100410, "msg": "rate"}))
                continue
            a, b = int(extra["startTime"]), int(extra["endTime"])
            rows = [{"time": r[0] * 3600000, "open": str(r[1]), "high": str(r[2]), "low": str(r[3]), "close": str(r[4]), "volume": str(r[5])}
                    for r in self.history[s] if a <= r[0] * 3600000 <= b and r[0] * 3600 < self.now]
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
        return opened, again, moved, kept, left == [], _quantities(p, venue), named, after_fall, gone
    opened, again, moved, kept, left, q, named, after_fall, gone = _isolated(run)
    good = (opened[0] == 2 and opened[1] == 3.0 and opened[2:5] == (0.03, 0.05, 1.0) and opened[5][0] == opened[5][1] and opened[6:] == (97.0, 95.0) and again == 0 and moved == 1.07 == kept and left
            and q[0] == q[1] and named and after_fall == 103.0 and gone == (True, "sl", 1.09, (1.07, True)))
    return good, f"opened {opened}, again {again}, stop {moved} then {kept}, both closed {left} {q}, order id names its bundle {named}; a short's stop after a fall {after_fall}; a candle closing beyond its stop {gone}"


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
    import urllib.request
    asked, saved = [], urllib.request.urlopen

    class Answer:
        def __init__(self, url, **_):
            asked.append(url)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b'{"code": 0, "data": []}'
    def run():
        p, _ = _pulse(HedgeVenue(), (1,))
        calls = []
        p.api = types.SimpleNamespace(base="https://open-api-vst.bingx.com", gather_public=lambda batch, timeout: calls.append(batch) or [])
        demo = p._hour_fetch([(hl.PATH, {"symbol": SYM, "limit": "1"})])
        p.api.base = "https://open-api.bingx.com"
        p._hour_fetch([(hl.PATH, {"symbol": SYM, "limit": "1"})])
        return demo, len(calls)
    urllib.request.urlopen = Answer
    try:
        demo, own = _isolated(run)
    finally:
        urllib.request.urlopen = saved
    good = asked == [f"https://open-api.bingx.com{hl.PATH}?symbol={SYM}&limit=1"] and demo[0][2] == {"code": 0, "data": []} and own == 1
    return good, f"demo asked {asked}, a live connection its own client {own} time(s)"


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


CHECKS = [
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
    ("hour-sets.live-opens-one-position-per-bundle-and-trails-it", live_opens_one_position_per_bundle),
]
