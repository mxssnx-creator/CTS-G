"""Exec to live (owner 2026-12-24): every validated Exec Set opens, its End / Pause / Next lanes are orders of their own, and live mirrors all of them without a further
evaluation: one part of the venue's position per Set, each with its own quantity, stop, target and exit. The venue is a stub that nets fills per symbol and side."""
from __future__ import annotations

import os
import random
import time
import types

import exec_lanes as el
import fastcore
import trader as T
from common import PULSE  # noqa: F401
from stage_grid import StageGrid

pt = T.pt
SYM = "BTC-USDT"
CHECKS = []


def check(name):
    return lambda fn: CHECKS.append(("exec-mirror." + name, fn)) or fn


def _isolated(fn):
    """The trader checks' private state files, with the symbol listed for this check only (the list is the trader's module state)."""
    saved = list(pt.SYMBOLS)
    pt.SYMBOLS[:] = [SYM]
    try:
        return T._isolated(fn)
    finally:
        pt.SYMBOLS[:] = saved


class HedgeVenue(T._StubExchange):
    """Nets market fills per symbol and side, keeps conditional orders, answers every order by id and by client id."""

    def __init__(self, px=100.0):
        super().__init__()
        self.px, self.orders, self.net, self.next, self.fill, self.lose = px, {}, {}, 100, 1.0, set()

    def _new(self, body):
        self.next += 1
        row = {**body, "orderId": str(self.next), "clientOrderId": body.get("clientOrderID", ""), "origQty": str(body.get("quantity")), "executedQty": "0",
               "avgPrice": "0", "status": "NEW"}
        self.orders[row["orderId"]] = row
        return row

    def _fill(self, row, px, share=1.0):
        q = float(row["origQty"]) * share
        slot = (row["symbol"], row["positionSide"])
        opens = (row["side"] == "BUY") == (row["positionSide"] == "LONG")
        q = q if opens else min(q, self.net.get(slot, 0.0))
        self.net[slot] = round(self.net.get(slot, 0.0) + (q if opens else -q), 9)
        row.update(status="FILLED", executedQty=f"{q:.6f}", avgPrice=str(px))

    def trigger(self, oid, px):
        self._fill(self.orders[oid], px)

    def post(self, path, body):
        self.posts.append((path, dict(body)))
        if not path.endswith("/trade/order"):
            return {"code": 0, "data": {}}
        row = self._new(body)
        if body["type"] == "MARKET":
            self._fill(row, self.px, self.fill)
            if len(self.markets()) in self.lose:
                return {"code": -1, "error": True, "msg": "timeout"}
        return {"code": 0, "data": {"order": dict(row)}}

    def batch_place(self, orders):
        self.batches.append(list(orders))
        return {"code": 0, "data": {"orders": [{**self._new(o), "code": 0} for o in orders]}}

    def delete(self, path, extra=None):
        row = self.orders[str(extra["orderId"])]
        if row["status"] == "FILLED":
            return {"code": 109421, "msg": "order not exist"}            # a filled order cannot be cancelled
        row["status"] = "CANCELED"
        return {"code": 0}

    def get(self, path, extra=None):
        extra = extra or {}
        if path.endswith("/user/positions"):
            return {"code": 0, "data": [{"symbol": s, "positionSide": d, "positionAmt": str(q), "avgPrice": str(self.px), "leverage": 150} for (s, d), q in self.net.items() if q > 0]}
        if path.endswith("/trade/openOrders"):
            return {"code": 0, "data": {"orders": [dict(o) for o in self.orders.values() if o["status"] == "NEW"]}}
        if path.endswith("/trade/order"):
            hit = self.orders.get(str(extra.get("orderId"))) or next((o for o in self.orders.values() if o["clientOrderId"] == extra.get("clientOrderId")), None)
            return {"code": 0, "data": {"order": dict(hit)}} if hit else {"code": 109421, "msg": "order not exist"}
        return super().get(path, extra)

    def markets(self):
        return [b for p, b in self.posts if p.endswith("/trade/order") and b["type"] == "MARKET"]

    def working(self):
        return [o for o in self.orders.values() if o["status"] == "NEW"]


def _set(p, k, ends=1, side=1):
    """A ready Exec Set: its own stop and target."""
    st = next(s for s in p.sets.by_idx if s.pack == "general" and s.kind == "base" and s.side == side and s.step == 4 + k and s.sl_ratio == 1.0)
    st.exec_grid = types.SimpleNamespace(path=(k,), ready=True)
    st.exec_ends = tuple(el.Lane(5, 0, n + 1) for n in range(ends))
    return st


def _pulse(venue, sets=(1, 1), side=1, end=None):
    p = pt.Pulse(venue, {SYM: pt.Contract(SYM, 0.001, 0.001, 3, 2, 0.1, 150)})
    p.boot_ts, p.halted, p.available, p.equity = 0.0, False, 1000.0, 1000.0
    p.size_pct, p.volume_factor, p.size_max = 1.0, 1.0, 1000.0
    p.px[SYM] = venue.px
    p.sets.load({"stageLastN": {}, "execAllSets": True, "directionMode": "split", "stratGeneral": True, "stratIndications": False, "execEnd": end})
    states = [_set(p, k, n, side) for k, n in enumerate(sets)]
    p.sets.exec_lane_id = lambda st: st.id + "|exec"
    p.sets.exec_orders = lambda pack, d: [s for s in states if s.side == d]
    p.sets.entry_signals = lambda s, t: [("general", side, 0.9, "sig")]
    p.sets.entry_signals_pending = lambda *_: False
    p.sets.symbol_allows = lambda *_: True
    p.sets.enabled = True
    p.entry_sense = p._scope_choice = lambda *a, **k: (_ for _ in ()).throw(AssertionError("live evaluated again"))
    return p, states


def _enter(p, now=None):
    now = now or (time.time() // 60) * 60 + 1
    p.sets.bar_t = {SYM: (now // 60) * 60 - 60}
    out = p.set_entry_candidates(now)
    for conf, s, d, why, set_id in out.values():
        p.place(s, d, why, conf, set_id)
    return out


def _quantities(p, venue, side="LONG"):
    return round(sum(x.qty for x in p.parts(SYM, side)), 9), venue.net.get((SYM, side), 0.0)


@check("every-validated-set-opens-its-own-part-without-a-further-evaluation")
def every_set_opens():
    def run():
        venue = HedgeVenue()
        p, sets = _pulse(venue, (1, 3, 1))
        p.size_max = 2.5                     # the ceiling of ONE order, just above the 2.0 of one lane: three lanes still open three
        _enter(p)
        parts = {x.set_id: x for x in p.open.values()}
        again = len(_enter(p))
        q = [round(parts[s.id].qty / parts[sets[0].id].qty, 2) for s in sets] if len(parts) == 3 else []
        stops = {round(x.sl_pct, 6) for x in parts.values()}
        ids = [x for part in parts.values() for x in (part.sl_oid, part.tp_oid)]
        covered = all(float(venue.orders[o]["origQty"]) == part.qty for part in parts.values() for o in (part.sl_oid, part.tp_oid))
        return len(parts), len(venue.markets()), q, len(stops), len(set(ids)), covered, _quantities(p, venue), again
    n, orders, q, stops, ids, covered, (book, held), again = _isolated(run)
    ok = n == orders == 3 and q == [1.0, 3.0, 1.0] and stops == 3 and ids == 6 and covered and book == held > 0 and again == 0
    return ok, f"parts {n}, orders {orders}, volume by open lanes {q}, own stops {stops}, control orders {ids} each of its part's quantity {covered}; book {book} = venue {held}; offered again {again}"


@check("strict-budget-applies-per-open-end-lane")
def strict_end_budget():
    def run():
        venue = HedgeVenue()
        p, sets = _pulse(venue, (1, 3))
        p.strict_size_cap = True
        p.size_max = 2.5
        budget = p.strict_entry_budget()
        _enter(p)
        parts = {part.set_id: part.qty for part in p.open.values()}
        notionals = [parts.get(st.id, 0.0) * venue.px for st in sets]
        return budget, notionals, len(venue.markets())
    budget, notionals, opened = _isolated(run)
    one, three = notionals
    ok = opened == 2 and 0 < one <= budget and 3 * one <= three + 1e-9 and three <= 3 * budget + 1e-9
    return ok, f"strict budget {budget}, one and three lane notionals {notionals}, venue orders {opened}"


@check("end-volume-limit-preserves-admitted-lanes-and-caps-the-whole-order")
def end_volume_limit():
    def run():
        venue = HedgeVenue()
        p, sets = _pulse(venue, (1, 3, 5), end={"enabled": True, "maxVolumeUnits": 2})
        p.strict_size_cap = True
        p.size_max = 2.5
        budget = p.strict_entry_budget()
        admitted = _enter(p)
        parts = {part.set_id: part for part in p.open.values()}
        notionals = [parts[st.id].qty * venue.px for st in sets]
        protected = all(float(venue.orders[oid]["origQty"]) == part.qty for part in parts.values() for oid in (part.sl_oid, part.tp_oid))
        return budget, notionals, len(admitted), len(venue.markets()), [len(st.exec_ends) for st in sets], protected
    budget, notionals, admitted, orders, lanes, protected = _isolated(run)
    ok = admitted == orders == 3 and lanes == [1, 3, 5] and notionals == [budget, 2 * budget, 2 * budget] and protected
    return ok, f"admitted {admitted}, venue orders {orders}, passing lanes {lanes}, single unit budget {budget}, notionals {notionals}, controls cover fills {protected}"


@check("closing-one-part-leaves-the-others-their-quantity-and-stops")
def closing_one():
    def run():
        venue = HedgeVenue()
        p, sets = _pulse(venue, (1, 1, 1))
        _enter(p)
        a, b, c = (next(x for x in p.open.values() if x.set_id == s.id) for s in sets)
        p.close_pos(a, 100.0, "time")
        after = ({x.set_id for x in p.open.values()} == {b.set_id, c.set_id}, _quantities(p, venue), {o["orderId"] for o in venue.working()} == {b.sl_oid, b.tp_oid, c.sl_oid, c.tp_oid})
        # b's own stop fills at the venue a moment before the engine closes it by time: no second order may take c's quantity
        venue.trigger(b.sl_oid, 99.0)
        sent = len(venue.markets())
        p.close_pos(b, 100.0, "time")
        reasons = [(r.set_id == b.set_id, r.reason) for r in p.closed][-1]
        p.ensure_controls(c)
        return after, len(venue.markets()) - sent, reasons, _quantities(p, venue), {o["orderId"] for o in venue.working()} == {c.sl_oid, c.tp_oid}, [x.set_id for x in p.open.values()] == [c.set_id]
    after, extra, last, (book, held), working, left = _isolated(run)
    ok = after[0] and after[1][0] == after[1][1] > 0 and after[2] and extra == 0 and last == (True, "sl") and book == held > 0 and working and left
    return ok, f"after a's close {after}; b stopped at the venue: {extra} further orders, recorded {last}; c keeps {book} = venue {held}, only its own controls work {working}"


@check("the-venue-quantity-is-the-sum-of-the-parts-after-partial-fills-and-a-restart")
def sums():
    def run():
        venue = HedgeVenue()
        venue.fill = 0.5
        p, sets = _pulse(venue, (2, 4))
        _enter(p)
        partial = _quantities(p, venue)
        q, _ = _pulse(venue, (2, 4))
        same = {(x.set_id, x.qty, x.sl_oid) for x in p.open.values()} == {(x.set_id, x.qty, x.sl_oid) for x in q.open.values()}
        first = next(iter(q.open.values()))
        venue.trigger(first.tp_oid, 101.0)
        q.adopt_exchange_positions()
        got = (len(q.open), _quantities(q, venue), q.closed[-1].reason if q.closed else "")
        venue.net[(SYM, "LONG")] = round(venue.net[(SYM, "LONG")] + 5.0, 9)           # somebody adds by hand: never ours
        q.adopt_exchange_positions()
        return partial, same, got, len(q.open), _quantities(q, venue)
    partial, same, got, n, (book, held) = _isolated(run)
    ok = partial[0] == partial[1] > 0 and same and got[0] == 1 and got[1][0] == got[1][1] > 0 and got[2] == "tp" and n == 1 and round(held - book, 6) == 5.0
    return ok, f"half fills {partial}; restart keeps every part {same}; one target filled -> {got}; foreign quantity stays outside the book: {n} part, book {book}, venue {held}"


class ListVenue(HedgeVenue):
    """BingX: a working stop or an order that never arrived is "not exist" by id, the order list names every finished one; `cool` = our own client holds the order path back."""
    LISTS_FIRED_ORDERS = True

    def __init__(self):
        super().__init__()
        self.cool, self.vanish, self.unknown, self.lists = False, False, 0, 0

    def post(self, path, body):
        if path.endswith("/trade/order") and self.cool:
            return {"code": 101209, "msg": "cooling", "error": True, "cooled": True}
        if path.endswith("/trade/order") and self.vanish:
            return {"code": -1, "error": True, "msg": "timeout"}
        return super().post(path, body)

    def get(self, path, extra=None):
        if path.endswith("/trade/allOrders"):
            self.lists += 1
            return {"code": 0, "data": {"orders": [dict(o) for o in self.orders.values() if o["status"] != "NEW"]}}
        reply = super().get(path, extra)
        if path.endswith("/trade/order") and (reply.get("code") or reply["data"]["order"]["status"] == "NEW"):
            self.unknown += 1
            return {"code": 109421, "msg": "order not exist"}
        return reply


@check("an-order-held-back-or-lost-never-floods-the-venue-with-unknown-ids")
def held_back():
    """Found live on x02 (2026-12-25): entries our own client held back during a ban stayed "unknown" (22 of them), were asked for on every pass and renewed the ban; their slots stayed taken."""
    def held():
        venue = ListVenue()
        venue.cool = True
        p, sets = _pulse(venue, (1, 1))
        _enter(p)
        kept = len(p.exec_intents), len(p.__dict__.get("unknown_entry") or {})
        venue.cool = False
        p.cooldown.clear()
        _enter(p)
        return kept, len(p.open), venue.unknown

    def lost():
        venue = ListVenue()
        venue.lose = {2}
        p, sets = _pulse(venue, (1, 1))
        _enter(p)
        for i in p.exec_intents.values():
            i["at"] -= 5
        p.__dict__.pop("_fired", None)
        p.adopt_exchange_positions()
        return len(p.open), len(p.exec_intents), venue.unknown

    def never():
        venue = ListVenue()
        venue.vanish = True
        p, sets = _pulse(venue, (1, 1))
        _enter(p)
        out = []
        for age in (5, 70):
            for i in p.exec_intents.values():
                i["at"] = time.time() - age
            p.__dict__.pop("_fired", None)
            before = len(p.exec_intents)
            p.adopt_exchange_positions()
            out.append((before, len(p.exec_intents)))
        return out, venue.unknown, venue.lists
    a, b, c = _isolated(held), _isolated(lost), _isolated(never)
    ok = a == ((0, 0), 2, 0) and b == (2, 0, 0) and c[0][0][0] == c[0][0][1] > 0 and c[0][1][1] == 0 and c[1] == 0 and c[2] == 2
    return ok, f"held back: open requests and unknown entries {a[0]}, then parts {a[1]}, unknown answers {a[2]}; lost answer: parts, open requests, unknown answers {b}; never arrived: requests before / after 5 s and 70 s {c[0]}, unknown answers {c[1]} with {c[2]} lists"


@check("a-lost-entry-answer-becomes-its-own-part")
def lost():
    def run():
        venue = HedgeVenue()
        venue.lose = {2}
        p, sets = _pulse(venue, (1, 1))
        _enter(p)
        before = len(p.open), len(p.exec_intents), _quantities(p, venue)
        for i in p.exec_intents.values():
            i["at"] -= 5
        p.adopt_exchange_positions()
        return before, sorted(x.set_id for x in p.open.values()) == sorted(s.id for s in sets), _quantities(p, venue), len(p.exec_intents)
    before, both, (book, held), pending = _isolated(run)
    ok = before[0] == 1 and before[1] == 1 and before[2][0] < before[2][1] and both and book == held > 0 and pending == 0
    return ok, f"parts, open requests, quantities before {before}; after: both Sets hold their part {both}, book {book} = venue {held}, open requests {pending}"


@check("what-live-cannot-open-is-counted-not-dropped")
def counted():
    def run():
        venue = HedgeVenue()
        p, sets = _pulse(venue, (1, 1))
        def minute(due=(), opened=""):
            p.mirror_note(due=due, opened=opened)
            p._mirror_due = (p._mirror_due[0] - 1, p._mirror_due[1])
        p.manual_rest = {f"{SYM}:LONG": time.time() + 600}
        p.place(SYM, 1, "set:hour:x", 1.0, "c")                    # the venue is never asked: the symbol rests
        c = p.position_key(SYM, "LONG", "c")
        minute(due={"a", "b", c})
        minute(opened="a")
        for _ in range(3):
            minute(due={"b", c})                                   # still due: the same order, not three more
        p.mirror_note()
        before = p.execution_snapshot().get("mirror")
        minute(due={"b"}, opened="b")
        p.mirror_note()
        return before, p.execution_snapshot().get("mirror")
    before, after = _isolated(run)
    rests = "closed from outside a moment ago"
    ok = before == {"mirrored": 1, "notMirrored": 2, "why": {"entries blocked": 1, rests: 1}} and after == {"mirrored": 2, "notMirrored": 1, "why": {rests: 1}}
    return ok, f"{before}; one of them opens later: {after}"


def _stream(rng, n):
    rows = sorted((c, c - rng.uniform(1, 900), rng.choice([0.02, -0.01, 0.0, rng.gauss(0.001, 0.01)])) for c in (rng.uniform(0, 1e4) for _ in range(n)))
    return [r[1] for r in rows], [r[0] for r in rows], [r[2] for r in rows]


@check("pause-skips-and-next-opens-exactly-their-count")
def counts():
    # one order at a time; floor 1, window 1: End passes after a win and fails after a loss
    def opened(nets, lane):
        n = len(nets)
        entries, closes = [10.0 * i for i in range(n)], [10.0 * i + 5 for i in range(n)]
        return el.admitted(entries, closes, nets, el.Lane(*lane), 1.0)
    w, l_ = 0.01, -0.01
    next3 = opened([w, l_, l_, l_, w, w], (1, 0, 3))          # the win opens 1, 2, 3 whatever they make; judged again after 3: shut; the win at 4 opens 5
    pause2 = opened([l_, w, w, w, l_, w, w, w], (1, 2, 1))    # the loss at 0 shuts it, 1 and 2 are not judged; 3 (a win) opens 4; 4 loses, 5 and 6 not judged, 7 judged after the end
    plain = opened([l_, w, w, l_, w], (1, 0, 1))
    none = el.open_lanes((), (), (), (el.Lane(5, 0, 1),), 1.0)
    ok = next3 == [1, 2, 3, 5] and pause2 == [4] and plain == [2, 3] and none == ()
    return ok, f"Next 3 opened {next3}, Pause 2 opened {pause2}, neither {plain}, an empty stream {none}"


@check("lanes-read-closed-orders-only-and-the-kernel-equals-python")
def causal():
    # The requested 1-6 last-N x 1-5 Pause x 1-5 Next bank must be usable as
    # 150 separate lanes in both the native engine and its plain reference.
    rng, lanes = random.Random(11), el.config_of({"enabled": True, "windows": list(range(1, 7)), "pause": list(range(1, 6)), "next": list(range(1, 6))})
    late = diff = seen = 0
    for _ in range(60):
        e, c, v = _stream(rng, rng.randrange(0, 90))
        floor = rng.choice([1.0, 1.1, 1.5])
        native = el.open_lanes(e, c, v, lanes, floor)
        with fastcore.python_only():
            python = el.open_lanes(e, c, v, lanes, floor)
        diff += native != python
        seen += len(python)
        if e:
            k = rng.randrange(len(e))
            for lane in lanes[::7]:
                was = k in el.admitted(e, c, v, lane, floor)
                turned = [x if at < e[k] else -x for at, x in zip(c, v)]             # every result that closes at or after the entry turns
                late += was != (k in el.admitted(e, c, turned, lane, floor))
    ok = len(lanes) == 150 and len(set(lanes)) == 150 and diff == 0 and late == 0 and seen > 100 and not el.config_of({"windows": [5]}) and not el.config_of(None)
    return ok, f"{len(lanes)} lanes, {seen} open: kernel and Python differ on {diff} streams; decisions moved by later results {late}; off without the key"


@check("batch-end-replay-matches-live-prefix-queries")
def end_batch_parity():
    from bisect import bisect_left
    rng = random.Random(811)
    lanes = el.config_of({"enabled": True, "windows": list(range(1, 7)),
                          "pause": list(range(1, 6)), "next": list(range(1, 6))})
    checked = 0
    for size in (0, 1, 31, 120, 450):
        closes = sorted(rng.randrange(900) for _ in range(size))
        entries = [close - rng.randrange(0, 90) for close in closes]
        nets = [rng.choice((-.003, -.001, 0., .001, .003)) for _ in closes]
        queries = sorted([*entries, *closes, -100, 1_000])
        for floor in (1., 1.132):
            batch = el.replay_lanes(entries, closes, nets, queries, lanes, floor)
            expected = {lane: [] for lane in lanes}
            for index, when in enumerate(queries):
                end = bisect_left(closes, when)
                for lane in el.open_lanes(entries[:end], closes[:end], nets[:end], lanes, floor):
                    expected[lane].append(index)
            if batch != expected:
                return False, f"batch differed on size {size} at PF {floor}"
            checked += len(queries)
    return True, f"{checked} close-prefix queries across {len(lanes)} independent lanes, including tied clocks"


@check("a-sets-lanes-ignore-every-other-set")
def independent():
    from set_engine import SetBook
    win = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive", "negative"]}

    def book_with(noise):
        b = SetBook()
        b.load({"stageLastN": {"base": {**win, "long": [10]}, **{s: {**win, "longModes": ["none"]} for s in ("main", "real", "exec")}}, "minPfStepAuto": False,
                "stratIndications": False, "directionMode": "split", "execAllSets": True, "execEnd": {"enabled": True, "windows": [5, 10], "pause": [0, 2], "next": [1, 3]}})
        now, cost = 200 * 3600.0, 0.0012
        for k, st in enumerate(b.by_idx[:12]):
            r = random.Random(5 if k == 0 else noise * 100 + k)
            rows = [(now - 60.0 * i, SYM, "LONG", g - cost, g, 30, "tp", st.id) for i in range(300, 0, -1) for g in (-0.01 if r.random() < 0.08 else 0.02,)]
            b.set_processed(st, rows, now + 60)
        first = b.by_idx[0]
        return first.exec_ends, first.exec_grid.ready, tuple(first.exe)
    a, b = book_with(1), book_with(2)
    return a == b and a[1] and len(a[0]) > 0, f"Set 0 ready {a[1]} with {len(a[0])} open lanes on {len(a[2])} Exec orders, unchanged when the other Sets' results change {a == b}"


@check("end-reads-the-settled-child-of-exec")
def end_child():
    from set_engine import SetBook
    from stage_grid import GridResult, StageCount, StageOrder
    b = SetBook()
    b.load({"stageLastN": {"enabled": True}, "execAllSets": True, "execEnd": {"enabled": True, "windows": [2]}})
    st = b.by_idx[0]
    b.floor_of = lambda _: (1.01, "manual")
    positive = (StageOrder(2, 1, -.01), StageOrder(4, 3, .012))
    negative = (StageOrder(2, 1, -.02), StageOrder(4, 3, -.01))
    counts = tuple(StageCount(sample_full=1, qualified=1) for _ in range(4))
    def run(parent, child, floor):
        result = GridResult(counts, path=(None,)*4, streams=((), (), parent, child), selected_floors=((floor,),)*4)
        b.set_processed(st, [], now=5, grid_result=result)
        return bool(st.exec_ends)
    decisions = [run(positive, negative, 1.01), run(negative, positive, 1.01),
                 run(positive, (), 1.01), run(positive, positive, 1.25)]
    st.exec_grid = GridResult(counts[:2], path=(None,)*2)
    partial = b.grid_gate_reason(st)
    return decisions == [False, True, False, False] and partial == "real-samples", f"End decisions {decisions}, incomplete path {partial}"
