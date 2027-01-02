#!/usr/bin/env python3
"""Offline checks of the strategy core: exit parity, no look-ahead, and the
independence of live lots against a fake exchange."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import threading

import numpy as np
from dataclasses import replace
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "server", "pulse"))
import core_engine as ce
import lane_book
import core_hour as ch  # noqa: E402
import hour_book as hb  # noqa: E402
import core_live as cl  # noqa: E402
import strategy_core as sc  # noqa: E402

FAILS = 0


def check(name: str, cond: bool, info: str = "") -> None:
    global FAILS
    FAILS += 0 if cond else 1
    print(("PASS " if cond else "FAIL ") + name + (f"  {info}" if info and not cond else ""))


def synth(n: int = 6000, seed: int = 1, t0: int = 1_700_000_040_000) -> sc.Bars:
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.0012, n)))
    o = np.concatenate([[100.0], c[:-1]])
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.0008, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.0008, n)))
    t = t0 // 60_000 * 60_000 + np.arange(n) * 60_000
    return sc.Bars(t, o, h, l, c, rng.uniform(1, 9, n))


def exit_parity() -> None:
    b = synth()
    trails = (*sc.TRAILS, "bf50-25", "bd50-30", "of80-35", "od80-30")
    specs = [sc.ExitSpec(s, r, t, 120) for s in (1, 4, 11) for r in (0.6, 1.5) for t in trails]
    idx = np.arange(300, 5800, 41)
    dirs = np.where(np.arange(len(idx)) % 2 == 0, 1, -1).astype(np.int8)
    tr = sc.simulate(b, idx, dirs, specs, cost=0.0015)
    bad = checked = 0
    for row in tr[::7]:
        spec = specs[int(row["cfg"])]
        tp, sl, arm, give = spec.fracs(0.0015)
        d, i = int(row["dir"]), int(row["entry_i"])
        entry = float(b.o[i])
        stop = entry * (1 - d * sl)
        target = entry * (1 + d * tp) if tp > 0 else 0.0
        peak, anchor, out, px = entry, 0.0, -1, 0.0
        for k in range(i, len(b)):
            why, stop, peak, anchor = sc.exit_step(d, entry, stop, target, arm, give, peak, float(b.h[k]), float(b.l[k]),
                                                   spec.ratio(), anchor)
            if why:
                out = k
                level = stop if why == "sl" else target
                px = float(b.o[k]) if (float(b.o[k]) - level) * d * (1 if why == "sl" else -1) < 0 and k > i else level
                break
            if k - i + 1 >= spec.hold_min:
                out, px = k, float(b.c[k])
                break
        checked += 1
        ret = (px - entry) / entry * d
        if out != int(row["exit_i"]) or abs(ret - float(row["ret"])) > 3e-4:
            bad += 1
    check("live exit rule equals the simulation kernel", checked > 100 and bad == 0, f"{bad}/{checked}")


def no_lookahead() -> None:
    b = synth(4000, 3)
    cut = 3000
    pre = sc.Bars(b.t[:cut], b.o[:cut], b.h[:cut], b.l[:cut], b.c[:cut], b.v[:cut])
    full, part = sc.LaneSet(b, sc.LANES), sc.LaneSet(pre, sc.LANES)
    bad = []
    for ind in sc.INDICATIONS:
        for lane in sc.LANES:
            for mode in sc.MODES:
                s = sc.Stream(ind, lane, mode)
                i1, d1 = full.signals(s)
                i2, d2 = part.signals(s)
                keep = i1 < cut - 1
                keep2 = i2 < cut - 1
                if not (np.array_equal(i1[keep], i2[keep2]) and np.array_equal(d1[keep], d2[keep2])):
                    bad.append(s.id)
    check("signals never use future candles", not bad, ",".join(bad[:6]))


class FakeExchange:
    def __init__(self) -> None:
        self.orders: dict = {}
        self.n = 0
        self.lock = threading.Lock()
        self.fail = None  # fn(body) -> bool
        self.px = 100.0
        self.fail_msg = "forced failure"
        self.positions: list = []

    def public(self, path, extra=None):
        return {"code": 0, "data": []}

    def post(self, path, body):
        if "leverage" in path:
            return {"code": 0}
        with self.lock:
            if self.fail and self.fail(body):
                return {"code": 1, "msg": self.fail_msg}
            self.n += 1
            oid = str(self.n)
            market = body["type"] == "MARKET"
            self.orders[oid] = dict(body, orderId=oid, status="FILLED" if market else "NEW",
                                    avgPrice=self.px if market else 0, executedQty=body["quantity"] if market else 0)
        return {"code": 0, "data": {"order": {"orderId": oid}}}

    def get(self, path, extra=None):
        if path == cl.POSITIONS:
            return {"code": 0, "data": self.positions}
        if path == cl.OPEN_ORDERS:
            return {"code": 0, "data": {"orders": [o for o in self.orders.values() if o["status"] == "NEW"]}}
        return {"code": 0, "data": {"order": self.orders.get((extra or {}).get("orderId"), {})}}

    def delete(self, path, extra=None):
        o = self.orders.get(extra["orderId"])
        if o and o["status"] == "NEW":
            o["status"] = "CANCELLED"
            return {"code": 0}
        return {"code": 1, "msg": "order not exist"}

    def resting(self):
        return {k for k, o in self.orders.items() if o["status"] == "NEW"}


def make(ex, path, closed):
    core = cl.CoreLive(
        ex, path, "T", symbols=lambda: ["AAA-USDT", "BBB-USDT"], size=lambda s, p, m: round(1.0 * m, 4),
        fmt_px=lambda s, p: f"{p:.6f}", fmt_qty=lambda s, q: f"{q:.4f}", price=lambda s: ex.px,
        log=lambda m: None, on_close=closed.append,
    )
    core.bars = {"AAA-USDT": synth(600, 5), "BBB-USDT": synth(600, 6)}
    return core


def valid_set(name: str, step: int = 2, tp: float = 0.0045, sl: float = 0.0045) -> ce.ValidSet:
    return ce.ValidSet(id=f"{name}@1m:follow|s{step}", ind=name, lane=1, mode="follow", spec=f"s{step}",
                       step=step, tp=tp, sl=sl, arm=0.0, give=0.0, hold_min=60, score=2.0, n=60,
                       pf_long=2.0, avg_long=0.001)


def independence() -> None:
    ex, closed = FakeExchange(), []
    with tempfile.TemporaryDirectory() as d:
        core = make(ex, os.path.join(d, "lots.json"), closed)
        a = core.open_lot(ce.Candidate("AAA-USDT", 1, valid_set("macd"), 1))
        b = core.open_lot(ce.Candidate("AAA-USDT", 1, valid_set("sar", 4), 1))
        c = core.open_lot(ce.Candidate("AAA-USDT", -1, valid_set("bb"), 1))
        e = core.open_lot(ce.Candidate("BBB-USDT", 1, valid_set("macd"), 1))
        check("several sets and both sides open on one symbol", all((a, b, c, e)) and len(core.lots) == 4)
        check("each lot has its own stop and target", len(ex.resting()) == 8)
        check("protective orders are per quantity, never close-the-position",
              all("closePosition" not in o for o in ex.orders.values()))

        others = {x.id: (x.sl_oid, x.tp_oid, x.stop, x.qty) for x in (b, c, e)}
        core.close_lot(a, "time")
        check("closing one lot leaves every other lot untouched",
              {k: (v.sl_oid, v.tp_oid, v.stop, v.qty) for k, v in core.lots.items()} == others)
        check("its own orders are cancelled, the others keep resting",
              a.sl_oid not in ex.resting() and a.tp_oid not in ex.resting() and len(ex.resting()) == 6)

        ex.orders[b.tp_oid].update(status="FILLED", avgPrice=100.45)
        core.sync()
        check("a filled target settles only its lot", b.id not in core.lots and len(core.lots) == 2
              and closed[-1]["reason"] == "tp" and b.sl_oid not in ex.resting())
        check("result is net of the round trip cost",
              abs(closed[-1]["pnl"] - (0.0045 - core.cfg.cost) * b.qty * b.entry) < 1e-9, str(closed[-1]["pnl"]))

        ex.fail = lambda body: body["type"] == "MARKET" and body["positionSide"] == "SHORT"
        ok = core.close_lot(c, "time")
        check("a rejected close keeps the lot for retry", not ok and c.id in core.lots and c.closing == "time")
        f = core.open_lot(ce.Candidate("BBB-USDT", 1, valid_set("sar"), 2))
        core.manage()
        check("a stuck close blocks nothing else", f is not None and e.id in core.lots and len(core.lots) == 3)
        ex.fail = None
        core._last_repair = 0.0
        core.repair()
        check("the stuck close completes on the next pass", c.id not in core.lots and len(core.lots) == 2)

        ex.fail = lambda body: body["type"] == "STOP_MARKET" and body["symbol"] == "AAA-USDT"
        g = core.open_lot(ce.Candidate("AAA-USDT", 1, valid_set("bb"), 3))
        check("a lot that cannot be protected is closed at once", g is None and len(core.lots) == 2)
        ex.fail = None

        ex.positions = [{"symbol": "AAA-USDT", "positionSide": "LONG", "positionAmt": "500"},
                        {"symbol": "BBB-USDT", "positionSide": "LONG", "positionAmt": str(sum(
                            x.qty for x in core.lots.values() if x.symbol == "BBB-USDT" and x.side == "LONG"))}]
        core.scan_foreign()
        check("a foreign position is detected, our own quantity is not",
              core.foreign == {("AAA-USDT", "LONG")}, str(core.foreign))

        x = core.open_lot(ce.Candidate("AAA-USDT", 1, valid_set("macd", 3), 4))
        y = core.open_lot(ce.Candidate("AAA-USDT", 1, valid_set("sar", 3), 4))
        ex.orders[x.sl_oid].update(status="FILLED", avgPrice=99.4)
        sells = sum(1 for o in ex.orders.values() if o["type"] == "MARKET" and o["side"] == "SELL")
        core.close_lot(x, "sl")
        check("a lot whose stop already filled sends no second close",
              sells == sum(1 for o in ex.orders.values() if o["type"] == "MARKET" and o["side"] == "SELL")
              and x.id not in core.lots and y.id in core.lots)
        check("it settles at the exchange fill price", closed[-1]["exit"] == 99.4 and x.tp_oid not in ex.resting())
        ex.orders[y.sl_oid].update(status="FILLED", avgPrice=99.5)
        before = ex.resting()
        core._move_stop(y, y.entry * 0.999)
        check("moving an already filled stop settles the lot and leaves no order behind",
              y.id not in core.lots and not (ex.resting() - before))

        ex.positions = []
        n = len(core.lots)
        core.scan_foreign()
        check("one short read drops nothing", len(core.lots) == n)
        for lot in core.lots.values():
            lot.opened_ms -= 60_000
        ex.positions = [{"symbol": l.symbol, "positionSide": l.side, "positionAmt": str(l.qty)}
                        for l in list(core.lots.values())[1:]]
        first = list(core.lots.values())[0]
        core.scan_foreign()
        core.scan_foreign()
        left = sum(l.qty for l in core.lots.values() if (l.symbol, l.side) == (first.symbol, first.side))
        have = sum(float(p["positionAmt"]) for p in ex.positions
                   if (p["symbol"], p["positionSide"]) == (first.symbol, first.side))
        check("quantity missing on the exchange is settled after two reads", left <= have * 1.001 and len(core.lots) < n)

        ex.fail = lambda body: body["type"] == "MARKET" and float(body["quantity"]) < 50
        ex.fail_msg = "The minimum order amount is 50 AAA."
        m = core.open_lot(ce.Candidate("AAA-USDT", -1, valid_set("ema", 3), 9))
        check("an order below the exchange minimum is resent at the minimum", m is not None and m.qty >= 50)
        ex.fail = None

        ex.fail = lambda body: body["type"] == "STOP_MARKET"
        ex.fail_msg = "The number of your TP/SL orders has exceeded the limit."
        n = len(core.lots)
        m = core.open_lot(ce.Candidate("BBB-USDT", -1, valid_set("ema", 5), 11))
        held = core.open_lot(ce.Candidate("BBB-USDT", -1, valid_set("bb", 5), 11))
        sent = sum(1 for o in ex.orders.values() if o["type"] == "MARKET")
        check("a full stop-order book stops new entries instead of churning",
              m is None and held is None and core.room() == 0 and len(core.lots) == n)
        ex.fail = None

        core.save_state()
        again = make(ex, os.path.join(d, "lots.json"), closed)
        check("lots survive a restart", sorted(again.lots) == sorted(core.lots))
        core.close()
        again.close()

    with tempfile.TemporaryDirectory() as d2:  # stops fill together: the race that left a position unguarded
        ex2, closed2 = FakeExchange(), []
        race = make(ex2, os.path.join(d2, "lots.json"), closed2)
        old = race.open_lot(ce.Candidate("AAA-USDT", 1, valid_set("macd"), 1))
        new = race.open_lot(ce.Candidate("AAA-USDT", 1, valid_set("sar"), 1))
        old.opened_ms -= 120_000
        new.opened_ms -= 60_000
        ex2.orders[old.sl_oid].update(status="FILLED", avgPrice=99.0)
        ex2.positions = [{"symbol": "AAA-USDT", "positionSide": "LONG", "positionAmt": str(new.qty)}]
        race.scan_foreign()
        race.scan_foreign()
        check("the lot whose stop filled is settled, the newer one keeps its stop",
              old.id not in race.lots and new.id in race.lots and new.sl_oid in ex2.resting()
              and closed2[-1]["reason"] == "sl" and closed2[-1]["exit"] == 99.0)


def block_levels() -> None:
    cfg = ce.CoreConfig()
    s = valid_set("macd")
    s.tape = [(i, "AAA-USDT", 1, 0.002) for i in range(20)]
    blk = ce.BlockOverall(cfg, [s])
    check("block stacks one level per winning relation", blk.multiplier(s, "AAA-USDT", 1) == (2.5, 6))
    check("relations without history add nothing", blk.level(s, "BBB-USDT", -1)[0] == 4)
    s.tape = [(i, "AAA-USDT", 1, -0.002) for i in range(20)]
    check("losing relations never raise volume", ce.BlockOverall(cfg, [s]).multiplier(s, "AAA-USDT", 1) == (1.0, 0))


def auto_floor() -> None:
    """Each TP step's automatic floor is the one whose Sets earned most after
    passing it; a step no floor makes profitable is switched off."""
    cfg = ce.CoreConfig(auto_hours=24, long_hours=72, base_closes=25, windows=((10, 1.0),),
                        auto_min_trades=20, auto_min_pf=1.05)
    now = 200 * ce.HOUR_MS
    ex = np.arange(1, 201) * ce.HOUR_MS

    def tape(win: float, loss: float, later: float):
        past = np.array([win if i % 2 == 0 else -loss for i in range(176)])
        return np.concatenate([past, np.full(24, later)])

    acc: dict = {}
    ce._auto_add(acc, cfg, 4, ex, tape(0.004, 0.001, 0.002), now)   # PF 4 before, then wins
    ce._auto_add(acc, cfg, 4, ex, tape(0.0022, 0.002, -0.002), now)  # PF 1.1 before, then loses
    got = ce.auto_floors(acc, cfg)[4]
    check("the automatic floor leaves out the Sets that lost afterwards", got["on"] and got["floor"] > 1.1 + 1e-9
          and ce.passes_auto({got["samples"]: 4.0}, got) and not ce.passes_auto({got["samples"]: 1.1}, got), str(got))
    bad: dict = {}
    ce._auto_add(bad, cfg, 6, ex, tape(0.004, 0.001, -0.002), now)
    check("a TP step that only lost afterwards is switched off", not ce.auto_floors(bad, cfg)[6]["on"])


def evaluation_is_causal() -> None:
    """Floors, sample counts, holds and pauses come only from candles before now."""
    b = synth(6000, 11)
    cut = 5000
    cfg = ce.CoreConfig(indications=("move", "ema-9-21", "laguerre"), lanes=(1, 5), history_min=4000,
                        auto_min_trades=5, auto_min_pf=0.0, long_hours=48, min_green=0.0, sub_share=0.0,
                        windows=((10, 0.5),), base_closes=10, cost=0.0002)
    now = int(b.t[cut - 1]) + 60_000
    pre = sc.Bars(b.t[:cut], b.o[:cut], b.h[:cut], b.l[:cut], b.c[:cut], b.v[:cut])
    x, y = ce.evaluate({"AAA-USDT": b}, cfg, now), ce.evaluate({"AAA-USDT": pre}, cfg, now)

    def key(r):
        return (r.passed, r.auto, [(s.id, s.spec, s.pause_lost, s.pause_won, s.pfn, s.score) for s in r.valid])

    check("evaluation reads nothing after its decision time", key(x) == key(y) and len(x.valid) > 0, f"{x.passed} {len(x.valid)}")
    check("long and short are separate Sets", all(s.side in (1, -1) and s.id.endswith(("|L", "|S")) for s in x.valid))
    check("trailing starts at the configured TP step", all(s.step >= 5 or s.spec.split(":")[2] == "off" for s in x.valid))


def balance_sizing() -> None:
    from pulse_trader import Pulse
    t = SimpleNamespace(overlay={"coreBalanceShare": 0.06}, balance=200.0, equity=180.0)
    low = Pulse._core_notional(t)
    t.balance, t.equity = 400.0, 420.0
    check("position size follows the balance", abs(low - 10.8) < 1e-9 and abs(Pulse._core_notional(t) - 24.0) < 1e-9)


def sl_caps() -> None:
    cfg = ce.CoreConfig()
    widest = [max(cfg.ratios_for(s)) for s in cfg.steps]
    check("the higher the TP step, the narrower the widest stop", widest == sorted(widest, reverse=True)
          and widest[0] == 3.0 and widest[-1] == 1.0, str(widest))
    check("the grid keeps only the allowed ratios", all(x.sl_ratio in cfg.ratios_for(x.step) for lane in cfg.lanes for x in cfg.grid(lane)))


def micro_coordination() -> None:
    cfg = ce.CoreConfig()
    check("Micro indications trade only TP steps 1 to 3 on the short lanes", cfg.trades("micro-rsi2", 1, 3)
          and not cfg.trades("micro-rsi2", 1, 4) and not cfg.trades("micro-psar-mid", 60, 2) and not cfg.trades("axis", 1, 2))
    check("Micro has fixed exits on steps 1 to 3", {s.step for s in cfg.grid(1) if s.step <= 3 and s.trail == "off"} == {s for s in cfg.steps if s <= 3})


def micro_base_floor() -> None:
    cfg = ce.CoreConfig()
    now = 2_000 * ce.HOUR_MS
    ex = np.arange(now - 60 * 60_000, now, 60_000, dtype=np.int64)
    net = np.where(np.arange(len(ex)) % 2, 0.0009, -0.001)  # PF 0.9
    check("a Base floor under 1 lets PF 0.9 pass Base but no later stage", ce.judge(ex, net, cfg, now, 1.27, 0.8)[0] != "net"
          and ce.judge(ex, net, cfg, now, 1.27, 0.8)[0] is not None and ce.judge(ex, net, cfg, now, 1.27)[0] == "net")


def timeframe_confirmation() -> None:
    n = 6000
    close = 100 + np.cumsum(np.random.default_rng(3).normal(0, 0.05, n))
    t = np.arange(n, dtype=np.int64) * 60_000
    bars = sc.Bars(t, close, close + 0.03, close - 0.03, close, np.ones(n))
    stream = sc.Stream("micro-rsi3", 5, "follow")
    full = sc.LaneSet(bars, (5,))
    idx, d = full.signals(stream, (5, 15, 60))
    cut = sc.Bars(bars.t[:4000], bars.o[:4000], bars.h[:4000], bars.l[:4000], bars.c[:4000], bars.v[:4000])
    i2, d2 = sc.LaneSet(cut, (5,)).signals(stream, (5, 15, 60))
    check("confirmation keeps a subset of the signals", 0 < len(idx) < len(full.signals(stream)[0]))
    check("confirmation never reads later candles", np.array_equal(idx[idx < 3995], i2[i2 < 3995]) and np.array_equal(d[idx < 3995], d2[i2 < 3995]))
    cfg = ce.CoreConfig()
    check("only small steps on short lanes need it", cfg.confirm(5, 8) == (5, 15, 60) and cfg.confirm(5, 12) == () and cfg.confirm(60, 3) == ())


def lane_book_parity() -> None:
    def bars(upto):
        n = 9000
        out = {}
        for k in range(4):
            close = 100 * np.exp(np.cumsum(np.random.default_rng(k).normal(0, 0.0015, n)))
            t = np.arange(n, dtype=np.int64) * 60_000
            out[f"C{k}-USDT"] = sc.Bars(t[:upto], close[:upto], close[:upto] * 1.001, close[:upto] * 0.999, close[:upto], np.ones(upto))
        return out
    key = lambda r: (r["t"], r["symbol"], r["set"])
    full = {key(r): r for r in lane_book.entries(bars(9000))}
    cut = lane_book.entries(bars(7000))
    check("the lane book takes entries", len(cut) > 0, str(len(cut)))
    check("an entry never depends on later candles", all(key(r) in full for r in cut)
          and all(full[key(r)]["net"] == r["net"] for r in cut if r["net"] is not None))


def lane_audit() -> None:
    """Every gated entry, recomputed trade by trade; every Set and lane on its own."""
    def walk(k, n=9000):
        close = 100 * np.exp(np.cumsum(np.random.default_rng(k).normal(0, 0.0015, n)))
        return sc.Bars(np.arange(n, dtype=np.int64) * 60_000, close, close * 1.001, close * 0.999, close, np.ones(n))
    bars = {f"C{k}-USDT": walk(k) for k in range(5)}
    key = lambda r: (r["t"], r["symbol"], r["set"])
    wrong, alone, total = 0, True, 0
    for base in lane_book.BOOKS:
        book = dict(base, inds=("move", "rvi", "micro-adx7"))
        keep, lane_book.MIN_CLOSES = lane_book.MIN_CLOSES, 0
        every = lane_book.entries(bars, book=dict(book, windows=(), after_loss=False, min=0))  # no gate at all
        lane_book.MIN_CLOSES = keep
        want = set()
        for r in every:
            done = sorted((o["exit"], o["net"]) for o in every
                          if o["set"] == r["set"] and (not book.get("per_coin") or o["symbol"] == r["symbol"])
                          and o["exit"] is not None and o["exit"] <= r["t"])
            nets = [n for _, n in done]
            if len(nets) < book.get("min", keep):
                continue
            ok = True
            for last, floor in book["windows"]:
                v = nets[-last:]
                win, loss = sum(x for x in v if x > 0), -sum(x for x in v if x <= 0)
                ok = ok and win > 0 and win >= floor * loss
            if ok:
                want.add(key(r))
        got = {key(r) for r in lane_book.entries(bars, book=book)}
        wrong += len(got ^ want)
        total += len(got)
        for ind in book["inds"]:
            one = {key(r) for r in lane_book.entries(bars, book=dict(book, inds=(ind,)))}
            alone = alone and one == {k for k in got if k[2].startswith(ind + "@")}
    check("lane entries match the trade-by-trade gate", total > 0 and wrong == 0, f"{total} entries, {wrong} differ")
    check("a Set's entries do not depend on other Sets or lanes", alone)


def lane_entries() -> None:
    import core_lane as cl
    c = cl.candidate({"set": "axis@5m:fade|s10|S", "symbol": "A-USDT", "side": -1, "step": 15, "t": 1}, 0.001)
    check("a lane entry trails from a stop with no fixed target", c.dir == -1 and c.set.tp == 0 and abs(c.set.sl - 0.024) < 1e-9
          and c.set.arm > c.set.give > 0 and c.set.id.startswith("lane|"))
    low = cl.candidate({"set": "axis@15m:follow|s3.5|L", "symbol": "A-USDT", "side": 1, "step": 3.5, "t": 1,
                        "lane": 15, "ratio": 8.0, "trail": "only"}, 0.001)
    check("a low-step lane entry takes its book's lane and stop", low.set.lane == 15 and abs(low.set.sl - 0.036) < 1e-9 and low.set.tp == 0)
    r = cl.LaneRunner(lambda *a: {}, lambda m: None)
    r.load({"laneBook": {"enabled": True, "symbols": ["A-USDT"], "low": True}}, 0.001)
    check("the low TP steps join the lane only on request", [(b["lane"], b["steps"]) for b in r.books] == [(1, (15, 21)), (5, (15, 21)), (15, (15, 21)), (15, (4,))])
    r.load({"laneBook": {"enabled": True, "symbols": ["A-USDT"], "micro": True}}, 0.001)
    check("Micro steps 1 to 3 join on request, without trailing",
          [(b["lane"], b["steps"], b["trail"]) for b in r.books][3:] == [(1, (1, 2, 3), "off"), (5, (1, 2, 3), "off")])
    n = np.arange(3000, dtype=np.int64) * 60_000
    close = 100 * np.exp(np.cumsum(np.random.default_rng(3).normal(0, 0.0015, 3000)))
    bar = {"A-USDT": sc.Bars(n, close, close * 1.001, close * 0.999, close, np.ones(3000))}
    got = lane_book.entries(bar, book=dict(lane_book.BOOKS[0], steps=(1, 4), windows=(), min=0, inds=("move",)))
    check("trailing starts at TP step 4", {(e["step"], e["trail"]) for e in got} == {(1, "off"), (4, "only")})
    micro = lane_book.MICRO_LOW[0]
    rec: list = []
    rows = lane_book.entries(bar, book=dict(micro, windows=(), min=0, axis=True), tape=rec)
    check("Micro entries carry their Set's earlier closes for Axis",
          bool(rows) and all(x["nets"] == [t[4] for t in sorted(rec) if t[1] == x["set"] and t[0] <= x["t"]][-60:] for x in rows[-20:]))
    run = cl.LaneRunner(None, lambda *_: None)
    run.books = [dict(micro, block=True)]
    c = cl.candidate(rows[-1], 0.001)
    now = rows[-1]["t"]
    key = rows[-1]["set"]
    run.cfg = replace(run.cfg, block_max_mult=3.0)

    def hist(nets, sym="A-USDT"):  # each order closed before the next one opened
        return [(now - 100_000 + 10 * i + 5, key, sym, c.dir, n, now - 100_000 + 10 * i) for i, n in enumerate(nets)]

    def sized(nets, **flags):
        run.books, run.mult = [dict(micro, axis=False, **flags)], {}
        run._block([c], [[rows[-1]]], hist(nets), now)
        return run.mult[("A-USDT", c.set.id)][0]

    up = sized([-0.002], block=True)
    check("Block raises after a losing block and is back at one volume with the net positive",
          up > 1 and sized([-0.002, 0.003] + [0.002] * 30, block=True) == 1.0, str(up))
    check("Relate raises after a loss only while its record earns",
          lane_book.relate_mult([0.002] * 40, [0.002, -0.002]) == 1.5
          and lane_book.relate_mult([0.002] * 40, [-0.002, -0.002, -0.002]) == 2.0
          and lane_book.relate_mult([0.002] * 40, [-0.002, 0.002]) == 1.0
          and lane_book.relate_mult([-0.002] * 40, [-0.002]) == 1.0)
    overlap = [(10, "s", "A", 1, -0.01, 1), (20, "s", "A", 1, 0.02, 5), (30, "s", "A", 1, 0.03, 25), (40, "s", "A", 1, 0.04, 15)]
    check("Relate counts a result only if the loss was known at its entry", lane_book.relate_record(overlap) == [0.04])
    mixed = [0.004, -0.001] * 30  # the orders after a loss win: Relate holds a ratio
    alone = {k: sized(mixed, **{k: True}) for k in ("block", "relate")}
    both = sized(mixed, block=True, relate=True)
    check("Block and Relate each size alone and add up together",
          alone["block"] > 1 and alone["relate"] > 1 and abs(both - min(3.0, alone["block"] + alone["relate"] - 1)) < 1e-9,
          f"{alone} {both}")
    run.load({"laneBook": {"enabled": True, "micro": True, "block": True, "relate": False}}, 0.001)
    check("Axis, Block and Relate switch separately on every book",
          all((b["axis"], b["block"], b["relate"]) == (True, True, False) for b in run.books) and len(run.books) == 5)
    run.load({"laneBook": {"enabled": True, "relate": [5]}}, 0.001)
    check("Relate runs on the named lanes only", [(b["lane"], b["relate"]) for b in run.books] == [(1, False), (5, True), (15, False)])
    import source_guard as sg

    def fill(t, side, px, cid="", q=1.0, ps="LONG"):
        return {"orderId": t, "updateTime": t, "symbol": "A-USDT", "side": side, "positionSide": ps,
                "executedQty": q, "avgPrice": px, "commission": 0, "clientOrderId": cid, "type": "MARKET"}

    got = sg.trades([fill(1, "BUY", 10, "gx01oi1"), fill(2, "BUY", 10, "gx01kc2"), fill(3, "SELL", 9), fill(4, "SELL", 12)], "Gx01")
    check("source record books each close to its own entry", got == [(3, "i", -1.0)])
    rows = [(1000 + i, "i", -1.0) for i in range(30)]
    check("a source losing live is held, others and old results are not",
          sg.held(rows, "i", 2000, 30, 1.0) and not sg.held(rows, "g", 2000, 30, 1.0)
          and not sg.held(rows, "i", 2000 + sg.DAY_MS, 30, 1.0) and not sg.held(rows[:29], "i", 2000, 30, 1.0))
    run.guard_n, run.guard_pf = 30, 1.0
    bad = [(10 ** 12 - i * 60_000, "lane|micro-rsi2@1m:follow|s2|L", "A-USDT", 1, -0.001) for i in range(30)]
    check("lots of one coin closing together count once", run.paused([bad[0]] * 40, 10 ** 12 + 1) == set())
    check("Micro is paused apart from the other lanes", run.paused(bad, 10 ** 12 + 1) == {"micro"})
    check("Long and short screened Sets are guarded apart",
          cl.group_of(cl.PREFIX + "x:src:a:b#1.5off@5m:follow|s4|L") == "screen-long-5m-tp4"
          and cl.group_of(cl.PREFIX + "x:src:a:b#1.5off@5m:follow|s4|S") == "screen-short-5m-tp4")
    n2 = np.arange(4000, dtype=np.int64) * 60_000
    c2 = 100 * np.exp(np.cumsum(np.random.default_rng(7).normal(0, 0.002, 4000)))
    wave = sc.Bars(n2, c2, c2 * 1.001, c2 * 0.999, c2, np.ones(4000))
    cut = sc.Bars(*[getattr(wave, f)[:3000] for f in ("t", "o", "h", "l", "c", "v")])
    full_i, full_d = lane_book.signal_edges("S-USDT", wave, "direction")
    lane_book._SIGNALS.clear()
    cut_i, cut_d = lane_book.signal_edges("S-USDT", cut, "direction")
    check("Signals edges do not look ahead", len(cut_i) > 0 and np.array_equal(cut_i, full_i[full_i < 3000])
          and np.array_equal(cut_d, full_d[:len(cut_d)]))
    got = lane_book.entries({"S-USDT": wave}, book=dict(lane_book.SIGNAL_BOOKS[0], windows=(), min=0))
    c3 = cl.candidate(got[-1], 0.001)
    check("Signals book trades short with its own stop, target and hold",
          {x["side"] for x in got} == {-1} and abs(c3.set.tp - 0.024) < 1e-9 and abs(c3.set.sl - 0.012) < 1e-9
          and c3.set.hold_min == 360 and cl.group_of("lane|" + got[-1]["set"]) == "lane")
    check("Axis strong needs 4 closes at PF 3", lane_book.axis_strong([.01, .01, .01, -.01])
          and not lane_book.axis_strong([.01, .01, -.01, -.01]) and not lane_book.axis_strong([.01, .01, .01]))
    coordination_auto()
    import core_hour as ch
    pg = ch.PositionGate({"lastN": 3, "lastPf": 1.0, "axis": False, "setPfN": 8})
    for h, net in enumerate((-0.01, -0.01, 0.005)):
        pg.close("A-USDT", 1, "s", h, net, None)
    held = pg.ok("B-USDT", 1, "s", 10)
    for h in range(3, 6):
        pg.close("A-USDT", 1, "s", h, 0.01, None)
    check("Hourly lane holds while the book's last closes lose", not held and pg.ok("B-USDT", 1, "s", 10))
    gr = cl.LaneRunner(None, lambda *_: None)
    t_now = 10 ** 12
    bad = [(t_now - i * 60_000, "lane|x@1m:fade|s15|L", "A-USDT", 1, -0.01) for i in range(40)]
    gr.load({"laneBook": {"enabled": True, "guardSince": 0}}, 0.001)
    held = gr.paused(bad, t_now)
    gr.load({"laneBook": {"enabled": True, "guardSince": t_now}}, 0.001)
    check("the guard counts only closes after guardSince", "lane" in held and not gr.paused(bad, t_now))
    bar2 = {"A-USDT": wave}
    shared: dict = {}
    same = all(lane_book.entries(bar2, book=dict(b, windows=(), min=0), cache=shared) == lane_book.entries(bar2, book=dict(b, windows=(), min=0))
               for b in (lane_book.BOOKS[0], lane_book.MICRO_LOW[0], lane_book.BOOKS[0]))
    check("shared indicators give the same entries", same)
    full = lane_book.entries(bar2, book=dict(lane_book.BOOKS[0], windows=(), min=0))
    cut = full[len(full) // 2]["t"] if full else 0
    check("`since` only drops older entries", bool(full) and lane_book.entries(
        bar2, book=dict(lane_book.BOOKS[0], windows=(), min=0), since=cut) == [x for x in full if x["t"] >= cut])
    now = 10 ** 12
    lost = [(now - 1000 - i * 60_000, "lane|x", "A", 1, -0.01) for i in range(30)]
    check("the guard pauses on a losing day and releases after it", r.paused(lost, now) and not r.paused(lost, now + 2 * 86_400_000)
          and not r.paused(lost[:29], now))


def lane_order_path() -> None:
    """A due lane signal ends as a market order with a stop behind it."""
    import core_lane as cl
    with tempfile.TemporaryDirectory() as d:
        ex, closed = FakeExchange(), []
        core = make(ex, os.path.join(d, "lots.json"), closed)
        cand = cl.candidate({"set": "axis@5m:fade|s10|L", "symbol": "AAA-USDT", "side": 1, "step": 10, "t": 1}, 0.001)
        core.lane.enabled, core.lane.symbols = True, ["AAA-USDT"]
        core.lane.tick = lambda now: [cand]
        core.enter_lane(True)
        types = [o["type"] for o in ex.orders.values()]
        check("a due lane signal opens a position with a stop", len(core.lots) == 1 and types.count("STOP_MARKET") == 1
              and "LIMIT" not in types, f"{len(core.lots)} {types}")
        core.close()


def maker_entry() -> None:
    """A post-only entry rests; only what the exchange reports filled becomes a lot."""
    import core_lane as cl

    class Maker(FakeExchange):
        def by_cid(self, cid):
            return next((o for o in self.orders.values() if o.get("clientOrderID") == cid), None)

        def get(self, path, extra=None):
            if extra and "clientOrderID" in extra:
                o = self.by_cid(extra["clientOrderID"])
                return {"code": 0, "data": {"order": o}} if o else {"code": 80016, "msg": "order not exist"}
            return super().get(path, extra)

        def delete(self, path, extra=None):
            if "clientOrderID" in extra:
                extra = {"orderId": self.by_cid(extra["clientOrderID"])["orderId"]}
            return super().delete(path, extra)

    for case, fill, lots in (("filled", "all", 1), ("partly filled", "part", 1), ("unfilled", "none", 0)):
        with tempfile.TemporaryDirectory() as d:
            ex, closed = Maker(), []
            core = make(ex, os.path.join(d, "lots.json"), closed)
            core.maker_entry = True
            cand = cl.candidate({"set": "axis@5m:fade|s3|L", "symbol": "AAA-USDT", "side": 1, "step": 3, "t": 1}, 0.001)
            core.open_lot(cand)
            entry = next(iter(ex.orders.values()))
            resting = entry["type"] == "LIMIT" and entry["timeInForce"] == "PostOnly" and float(entry["price"]) < ex.px
            check(f"maker entry {case}: a post-only limit rests below the price, no lot yet", resting and not core.lots)
            it = next(iter(core.pending.values()))
            if fill == "all":
                entry.update(status="FILLED", executedQty=entry["quantity"], avgPrice=entry["price"])
            elif fill == "part":
                entry.update(status="PARTIALLY_FILLED", executedQty=0.4, avgPrice=entry["price"])
            it["at"] -= 60_000
            core.recover()
            if fill == "part":
                entry["status"] = "CANCELLED"  # the rest was cancelled above; the fill stays
                core.recover()
            elif fill == "none":
                core.recover()
            stops = [o for o in ex.orders.values() if o["type"] == "STOP_MARKET"]
            check(f"maker entry {case}: {lots} lot with a stop of the filled size, nothing left resting",
                  len(core.lots) == lots and len(stops) == lots and not core.pending and entry["status"] != "NEW"
                  and (not lots or float(stops[0]["quantity"]) == float(entry["executedQty"])),
                  f"{len(core.lots)} {len(stops)} {entry['status']}")
            core.close()


def connection_and_load() -> None:
    """The live process: text pings, an unknown order is no rate limit, and no full collection every cycle."""
    import gzip
    import bingx_fast as bf
    import load_engine as le

    check("the server's gzip text ping is recognised, to be answered with Pong",
          bf._decode_ws(gzip.compress(b"Ping")) == {"ping": "text"})
    check("an unknown order is not a rate limit (it would close the order endpoint)",
          109421 not in bf.RATE_CODES and 100410 in bf.RATE_CODES)
    governor = le.LoadGovernor()
    first, again = governor.free(force=True), governor.free(force=True)
    check("a forced cleanup runs once, not on every cycle", not first["skipped"] and again["skipped"])
    check("a 200-coin universe with 700 MB on a 16 GB machine is not overload",
          le.machine_mb() < 8000 or governor.observe(n_sym=200, rss_mb=700).level in ("normal", "busy"))


def lane_independence() -> None:
    """Screened lanes take Block and Relate when switched on, a broken Set does not stop the others, and the
    warm-up survives a restart."""
    import core_lane as cl
    r = cl.LaneRunner(None, lambda *_: None)
    r.load({"laneBook": {"enabled": True, "base": False, "screen": True, "screenSet": "low_sl", "block": True,
                         "relate": True}}, 0.001)
    check("screened books take Block and Relate when switched on", r.books and all(b["block"] and b["relate"] for b in r.books))
    bars = synth(3000, 5)
    now = int(time.time() * 1000) // 60_000 * 60_000
    rows = [{"time": int(t), "open": float(o), "high": float(h), "low": float(low), "close": float(c), "volume": float(v)}
            for t, o, h, low, c, v in zip(now - 60_000 * np.arange(3000, 0, -1), bars.o, bars.h, bars.l, bars.c, bars.v)]

    def market(_path, params):
        return {"code": 0, "data": [x for x in rows if x["time"] <= params["endTime"]][-params["limit"]:]}

    with tempfile.TemporaryDirectory() as folder:
        old = os.environ.get("PULSE_DIR")
        os.environ["PULSE_DIR"] = folder
        try:
            a = cl.LaneRunner(market, lambda *_: None)
            a.load({"laneBook": {"enabled": True, "base": False, "screen": True, "screenSet": "low_sl", "days": 2,
                                 "symbols": ["AAA-USDT"]}}, 0.001)
            a.books = [{**a.books[0], "screen": ("lib", "no_such_signal", 1, 1)}] + a.books
            a._work()
            check("a broken Set is reported and the other lanes still run",
                  "no_such_signal" in a.stats.get("bookError", "") and a._ready and a.stats["coins"] == 1)
            b = cl.LaneRunner(market, lambda *_: None)
            b._restore()
            check("candles and signal states are restored after a restart",
                  "AAA-USDT" in b.bars and len(b.bars["AAA-USDT"]) == len(a.bars["AAA-USDT"]))
        finally:
            os.environ.pop("PULSE_DIR") if old is None else os.environ.__setitem__("PULSE_DIR", old)


def screen_parity() -> None:
    """A screened row trades the exit it names on every TP step, and families read against BTC work live."""
    import screen_book
    row = ["lib", "ker_n55_t5", 5, 1, 1, 0.8, 1, "od30-30"]
    check("a screened short step keeps its trailing", screen_book.books(0.001, [row])[0]["trail_from"] == 0)
    b, btc = synth(4000, 3), synth(4000, 4)
    gap = sc.Bars(*(np.delete(getattr(btc, k), 1500) for k in ("t", "o", "h", "l", "c", "v")))  # one minute missing
    old = screen_book.REFERENCE
    try:
        screen_book.REFERENCE = gap
        screen_book._GROUPS.clear()
        s, _ = screen_book.states("B-USDT", b, "research", "btc-lead:8", 5)
    finally:
        screen_book.REFERENCE = old
        screen_book._GROUPS.clear()
    check("a BTC-relative family still signals with a minute missing in BTC", np.count_nonzero(s) > 0)


def coordination_auto() -> None:
    """Block and Relate by main's rules, Axis by its record; nothing sees the future."""
    import coord_auto as ca
    import core_lane as cl
    r = ca.Round(4)
    for x in (-1, -1, 0.5, 0.5):
        r.push(x)
    check("a losing block of four raises the next by one step", r.level == 1)
    for x in (0.1, 0.1, 0.1, 0.1):
        r.push(x)
    check("every further block without a positive net raises once more, held at the last step", r.level == 2)
    r.push(5.0)
    check("a positive net brings back one volume and a new block", r.level == 0 and r.count == 0)
    rel = ca.Relate()
    for x in (0.02, -0.01, 0.02, -0.01, 0.02, -0.01):
        rel.push(x, rel.volumes())
    k = rel.choose()
    check("Relate takes the ratio that pays and raises after the open loss", k >= 0 and rel.volumes()[k] > 1.0, str(k))
    rel.push(0.5, rel.volumes())
    check("recovered: back to one volume", rel.volumes() == (1.0, 1.0, 1.0))
    minute, rows = 60_000, []
    for i in range(400):
        good = i % 2 == 0
        net = (0.01 if i % 6 else -0.004) if good else (-0.01 if i % 6 else 0.004)
        rows.append(((i + 1) * minute, f"x:lib:{'good' if good else 'bad'}#0.8off@5m:follow|s4|L", f"C{i % 5}-USDT", 1, net,
                     i * minute))
    c = ca.CoordAuto().replay(rows)
    good_id = rows[0][1]
    tags = {"block": {1: 2, 4: 1}, "overall": {2: 1}, "relate": ((1.25, 1.5, 2.0), -1), "axis": 0}
    fresh = ca.CoordAuto()
    got = fresh.added(good_id, tags, use=("block",))
    check("each count adds ratio x level", got == {("block", 1): 0.2, ("block", 4): 0.1}, str(got))
    check("the types add up under the ceiling",
          abs(fresh.volume(good_id, tags) - 1.4) < 1e-9
          and fresh.volume(good_id, {**tags, "block": {n: 2 for n in ca.COUNTS}}) == fresh.max_mult)
    c = fresh
    c.said[("block", 1, good_id)] = [-0.01] * ca.AUTO_MIN
    c.paid.clear()
    check("Auto: a count whose raises lost stops raising", ("block", 1) not in c.added(good_id, tags, use=("block",)))
    many = ca.CoordAuto(steps=8)
    for i in range(12 * 12):
        many.settle("s", f"C{i % 7}-USDT", 1, -0.01, many.tags("s", f"C{i % 7}-USDT", 1))
    up = many.tags("s", "NEW-USDT", 1)["block"]
    check("every block count raises on its own, up to the highest step, per Set across coins",
          up[1] == 7 and up[4] == 7 and up[12] == 7 and all(up[n] >= up[n + 1] for n in range(1, 12)), str(up))
    for i in range(60):
        many.settle("s", "C1-USDT", 1, -0.0001, many.tags("s", "C1-USDT", 1))
    held = many.tags("s", "C1-USDT", 1)["block"][1]
    many.settle("s", "C1-USDT", 1, 99.0, many.tags("s", "C1-USDT", 1))
    check("the highest step is held until the net is positive", held == 7 and not many.tags("s", "C1-USDT", 1)["block"])
    part = ca.CoordAuto().replay(rows[:200])
    again = ca.CoordAuto().replay(rows, until=rows[199][0])
    check("a replay never reads results that closed later",
          part.said == again.said and part.tags(good_id, "C0-USDT", 1) == again.tags(good_id, "C0-USDT", 1) and part.said)
    check("statistics show per type and count what was raised and what it earned",
          any(x["raised"] > 0 and x["tag"] == "overall" for x in ca.CoordAuto().replay(rows).summary()["counts"]))
    once = ca.CoordAuto(relate_once=True)
    for i in range(30):
        t = once.tags("s", "A", 1)
        once.settle("s", "A", 1, -0.01 if i % 2 == 0 else 0.02, t)
    once.settle("s", "A", 1, -0.01, once.tags("s", "A", 1))
    first, again2 = once.multiplier("s", "A", 1, use=("relate",)), once.multiplier("s", "B", 1, use=("relate",))
    check("one order asks a loss back; the next only after the Set has closed again",
          first[0] > 1.0 and again2[0] == 1.0, f"{first} {again2}")
    r2 = cl.LaneRunner(None, lambda *_: None)
    r2.load({"laneBook": {"enabled": True, "base": False, "screen": True, "screenSet": "low_sl", "block": True,
                          "relate": True, "axis": True, "axisVolume": 1.5}}, 0.001)
    due = [cl.candidate({"set": rows[1][1], "symbol": "C1-USDT", "side": 1, "step": 4, "t": 401 * minute, "lane": 5,
                         "ratio": 0.8, "trail": "off"}, 0.001)]
    r2._block(due, [[{"set": rows[1][1]}]] + [[] for _ in r2.books[1:]], rows, 500 * minute)
    got = r2.mult[("C1-USDT", due[0].set.id)]
    check("the lane sizes a due entry from the history", got[0] >= 1.0 and "coord" in r2.stats, str(got))


def longer_history_is_fetched_once() -> None:
    import core_lane as cl
    asked: list = []
    now = int(__import__("time").time() * 1000) // 60_000 * 60_000

    def market(path, params):
        asked.append(params)
        end, n = params["endTime"] // 60_000 * 60_000, params["limit"]
        return {"data": [{"time": end - i * 60_000, "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}
                         for i in range(n) if end - i * 60_000 >= now - 3000 * 60_000]}

    r = cl.LaneRunner(market, lambda *_: None)
    r.days = 1.0
    r._fetch("A-USDT")
    r.days, r._filled = 2.0, set()
    r._fetch("A-USDT")
    first = len(r.bars["A-USDT"])
    asked.clear()
    r._fetch("A-USDT")
    check("a raised history range is fetched whole, then only what is new",
          first >= 2800 and sum(p["limit"] for p in asked) < 20, f"{first} {asked[:2]}")


def max_leverage_is_read_not_assumed() -> None:
    import pulse_trader as pt
    calls: list = []

    class Api:
        path_cd: dict = {}

        def get(self, path, params):
            return {"code": 0, "data": {"maxLongLeverage": 25, "maxShortLeverage": 25, "longLeverage": 10, "shortLeverage": 25}}

        def post(self, path, params):
            calls.append(params)
            return {"code": 0}

    t = SimpleNamespace(contracts={}, lev_map={"A-USDT": 150}, lev_max={"A-USDT": 150}, api=Api(), use_max_leverage=True,
                        ok=lambda r: r.get("code") == 0, _persist_lev=lambda: None)
    got = pt.Pulse.ensure_max_leverage(t, "A-USDT")
    sent = [(c.get("side"), c.get("leverage")) for c in calls if "leverage" in c]
    check("a cached 150x is corrected to the exchange's maximum, and the low side is raised",
          got == 25 and t.lev_map["A-USDT"] == 25 and sent == [("LONG", 25)], f"{got} {sent}")
    calls.clear()
    check("it is not asked again within the hour", pt.Pulse.ensure_max_leverage(t, "A-USDT") == 25 and not calls)


def cascaded_stages() -> None:
    """Each stage judges a Set on the orders that passed the stage before, at the moment of each entry."""
    import core_lane as cl
    # one Set on one coin, orders 10 minutes apart, each closed before the next: + + - + + - ...
    got = [(i * 600_000, "A", i * 600_000 + 60_000, 0.01 if i % 3 != 2 else -0.012, 1.0) for i in range(60)]
    depth = lane_book.cascade(got, ((4, 1.0), (2, 0.5)))
    first = [j for j, d in enumerate(depth) if d >= 1]
    check("stage 1 judges every earlier close, from the fourth on", bool(first) and min(first) >= 4)
    second = [j for j, d in enumerate(depth) if d >= 2]
    def passed_before(j):
        tail = [got[k][3] for k in first if k < j][-2:]
        return len(tail) == 2 and sum(x for x in tail if x > 0) >= 0.5 * -sum(x for x in tail if x <= 0) > -1
    ok = second == [j for j in first if passed_before(j)]
    check("stage 2 judges only the closes of orders that passed stage 1", bool(second) and ok)
    same = lane_book.cascade([(0, "A", 1, -0.01, 1.0), (0, "B", 1, 0.01, 1.0), (10, "A", None, None, 1.0)], ((1, 1.0),))
    check("an entry never sees a result that was not closed yet", same[:2] == [0, 0])
    book = {"lane": 5, "screen": ("lib", "ker_n55_t5", 1, 1), "steps": (3,), "ratio": 0.8, "trail": "off", "hold": 240,
            "stop_cap": 0.025, "confirm": (), "windows": (), "after_loss": False, "min": 0, "axis": False,
            "block": False, "relate": False}
    bars = {"A-USDT": synth(6000, 21), "B-USDT": synth(6000, 22)}
    free, tape = lane_book.entries(bars, 0.001, book), []
    staged = lane_book.entries(bars, 0.001, {**book, "stages": ((5, 1.0), (3, 1.0))}, tape)
    check("staged entries are a subset, and Block / Relate learn only from them",
          len(staged) < len(free) and {(r["t"], r["symbol"]) for r in staged} <= {(r["t"], r["symbol"]) for r in free}
          and sorted(x[5] for x in tape) == sorted(r["t"] for r in staged if r["exit"] is not None),
          f"{len(staged)} of {len(free)}, tape {len(tape)}")
    r = cl.LaneRunner(None, lambda *_: None)
    r.load({"laneBook": {"enabled": True, "base": False, "screen": True, "screenSet": "low_sl",
                         "stages": [[10, 1.1], [5, 1.0]]}}, 0.001)
    check("the stages apply to every lane", bool(r.books) and all(b["stages"] == ((10, 1.1), (5, 1.0)) for b in r.books))
    import strategy_core as score
    floor = score.MIN_SL
    r.load({"laneBook": {"enabled": True, "base": False, "screen": True, "screenSet": "staged", "minStop": 0.004,
                         "maxStop": 0.006}}, 0.001)
    stops = [cl.candidate({"set": "x:lib:a#1off@5m:follow|s4|L", "symbol": "A-USDT", "side": 1, "step": st, "t": 0, "lane": 5,
                           "ratio": lane_book.capped_ratio(b, st, 0.001), "trail": "off"}, 0.001).set.sl
             for b in r.books for st in b["steps"]]
    score.MIN_SL = floor
    check("every lane stop lies in the set range", bool(stops) and all(0.004 - 1e-9 <= x <= 0.006 + 1e-9 for x in stops),
          f"{min(stops)} {max(stops)}")
    r.load({"laneBook": {"enabled": True, "base": False, "screen": True, "screenSet": "low_sl", "volume": 2}}, 0.001)
    due = [cl.candidate({"set": f"x:lib:{n}#0.8off@5m:follow|s4|L", "symbol": "A-USDT", "side": 1, "step": 4, "t": 0,
                         "lane": 5, "ratio": 0.8, "trail": "off"}, 0.001) for n in ("one", "two")]
    r.mult = {("A-USDT", due[0].set.id): (1.5, 2)}
    r._scale(due, {due[1].set.id[len(cl.PREFIX):]: 2.0})
    check("the lane volume doubles every order, on top of Block and a Set's own factor",
          [r.mult[("A-USDT", c.set.id)] for c in due] == [(3.0, 2), (4.0, 0)], str(r.mult))
    import screen_book
    rows = screen_book.books(0.001, [["micro", "failed-drive:4", 30, -1, 3, 5.0, -1, "only", {"weight": 2, "hold": 120}]])
    check("a screened row carries its own volume factor and hold", rows[0]["weight"] == 2.0 and rows[0]["hold"] == 120)


def step_exit_and_dynamic_trail() -> None:
    import core_lane
    book = {"lane": 15, "steps": (3,), "ratio": 0, "trail": "", "hold": 240}
    own = {"lane": 15, "steps": (12,), "ratio": 0.4, "trail": "only", "hold": 240}
    table = {"3": {"ratio": 1.8, "trail": "bd50-30"}, "12": {"ratio": 0.8, "trail": "of80-50"},
             "8": {"ratio": 1.0, "trail": "nonsense"}}
    got = core_lane.step_exits([book, own], table, False)
    check("a Set without its own exit takes its step's default, others keep theirs",
          [(b["ratio"], b["trail"]) for b in got] == [(1.8, "bd50-30"), (0.4, "only")] and got[0]["trail_from"] == 0, str(got))
    got = core_lane.step_exits([book, own], table, True)
    check("step exits for every Set override the Sets' own", [(b["ratio"], b["trail"]) for b in got]
          == [(1.8, "bd50-30"), (0.8, "of80-50")], str(got))
    check("a broken step row is ignored", core_lane.step_exits([own], {"12": {"ratio": "x", "trail": "a"}}, True)[0]["ratio"] == 0.4)

    def walk(ratio: float, prices: list, side: int = 1) -> tuple:
        stop, peak, anchor, why = 100.0 - side, 100.0, 0.0, None
        for x in prices:
            why, stop, peak, anchor = sc.exit_step(side, 100.0, stop, 0.0, 0.006, 0.006, peak, x, x, ratio, anchor)
        return why, round(stop, 3)

    check("fixed trailing follows every new high at the same distance",
          walk(0.0, [101.0]) == (None, 100.4) and walk(0.0, [101.0, 102.0]) == (None, 101.4))
    check("dynamic trailing sits ratio x (peak - open) behind the peak",
          walk(0.3, [101.0]) == (None, 100.7) and walk(0.3, [101.0, 102.0]) == (None, 101.4))
    check("dynamic trailing mirrors for shorts", walk(0.3, [99.0, 98.0], -1) == (None, 98.6))
    check("a price back inside the gap leaves the dynamic stop where it is", walk(0.3, [102.0, 101.5]) == (None, 101.4))
    check("the dynamic stop closes the trade when the price reaches it", walk(0.3, [102.0, 101.3])[0] == "sl")
    # first calculation at 102: gap 0.6, so the next one needs the peak at 102.3 (0.5 x gap further)
    check("dynamic trailing recalculates only after the peak moved half the gap further",
          walk(0.3, [102.0, 102.2]) == (None, 101.4) and walk(0.3, [102.0, 102.2, 102.4]) == (None, 101.68))
    tp, sl, arm, give, = sc.ExitSpec(1, 1.0, "od30-50", 240).fracs(0.001)
    check("an armed dynamic trail never books a loss", tp == 0 and give == 0 and arm * (1 - 0.5) >= 0.001 - 1e-12, str((arm, give)))
    check("only real trail names are accepted", sc.is_trail("bd80-30") and sc.is_trail("only")
          and not any(sc.is_trail(x) for x in ("bd80-30-20", "od80-0", "od80-100", "xf1-2", "")))


def net_gate() -> None:
    """A relation is ordered only while its own closed results in the window are positive."""
    b = synth(5000, 11)
    book = {"lane": 5, "screen": ("lib", "ker_n55_t5", 1, 1), "steps": (3,), "ratio": 1.5, "trail": "off",
            "hold": 240, "stop_cap": 0.025, "confirm": (), "windows": (), "after_loss": False, "min": 0,
            "axis": False, "block": False, "relate": False}
    free = lane_book.entries({"A-USDT": b}, 0.001, book)
    held = lane_book.entries({"A-USDT": b}, 0.001, {**book, "net_hours": (24.0,)})

    def window(t):
        return [r["net"] for r in free if r["exit"] is not None and t - 86_400_000 < r["exit"] <= t]

    check("the net gate only orders after a positive 24 h of that relation", 0 < len(held) < len(free)
          and all(sum(window(r["t"])) > 0 for r in held), f"{len(held)} of {len(free)}")
    check("every entry of a positive window stays", [r["t"] for r in held]
          == [r["t"] for r in free if window(r["t"]) and sum(window(r["t"])) > 0])


def low_sl_preset() -> None:
    """The "Low SL Ratio 0.8" preset: its own Sets, stops at most 0.8 x the target distance, a last-N gate each."""
    import json
    import core_lane as cl
    preset = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "presets", "low-sl-ratio-0.8.json")))
    r = cl.LaneRunner(None, lambda *_: None)
    r.load(preset["overlay"], 0.001)
    check("the preset loads its own Sets, long and short, every stop ratio at most 0.8, each with a last-N gate",
          len(r.books) >= 5 and {b["screen"][3] for b in r.books} == {1, -1}
          and all(b["ratio"] <= 0.8 and b.get("last_lanes") for b in r.books))
    b = synth(5000, 11)
    book = {"lane": 5, "screen": ("lib", "ker_n55_t5", 1, 1), "steps": (3,), "ratio": 0.8, "trail": "off",
            "hold": 240, "stop_cap": 0.025, "confirm": (), "windows": (), "after_loss": False, "min": 0,
            "axis": False, "block": False, "relate": False}
    free = lane_book.entries({"A-USDT": b}, 0.001, book)
    gated = lane_book.entries({"A-USDT": b}, 0.001, {**book, "last_lanes": ((10, 1.0),)})

    def passes(t):
        v = [x for _, x in sorted((r["exit"], r["net"]) for r in free if r["exit"] is not None and r["exit"] <= t)][-10:]
        return len(v) == 10 and sum(x for x in v if x > 0) >= -sum(x for x in v if x <= 0) and any(x > 0 for x in v)

    check("a last-N lane orders exactly after its last 10 closes read at or over the floor",
          [r["t"] for r in gated] == [r["t"] for r in free if passes(r["t"])] and len(gated) < len(free),
          f"{len(gated)} of {len(free)}")


def recovery() -> None:
    """Manual closes, partial closes, restarts and lost order replies."""
    import core_lane as cl
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "lots.json")
        ex, closed = FakeExchange(), []
        core = make(ex, path, closed)

        def cand(t):
            return cl.candidate({"set": "axis@5m:fade|s10|L", "symbol": "AAA-USDT", "side": 1, "step": 10, "t": t}, 0.001)

        lot = core.open_lot(cand(1000))
        ex.positions = []  # closed by hand on the exchange
        lot.opened_ms -= 60_000
        core.scan_foreign()
        core.scan_foreign()
        check("a position closed by hand is settled and its stop removed", not core.lots and not ex.resting(), f"{len(core.lots)} {ex.resting()}")
        check("the same signal is not opened again", core.open_lot(cand(1000)) is None)
        core.close()
        core = make(ex, path, closed)
        check("nor after a restart", core.open_lot(cand(1000)) is None)
        lot = core.open_lot(cand(2000))
        check("the following signal is opened", lot is not None)
        ex.positions = [{"symbol": "AAA-USDT", "positionSide": "LONG", "positionAmt": str(lot.qty * 0.4)}]
        lot.opened_ms -= 60_000
        core.scan_foreign()
        core.scan_foreign()
        stops = [o for o in ex.orders.values() if o["status"] == "NEW" and o["type"] == "STOP_MARKET"]
        check("a partly closed position keeps a stop of the remaining size", len(core.lots) == 1 and abs(lot.qty - 0.4) < 1e-6
              and len(stops) == 1 and abs(float(stops[0]["quantity"]) - 0.4) < 1e-6, f"{lot.qty} {[o['quantity'] for o in stops]}")
        core.close()
        ex2 = FakeExchange()
        p2 = os.path.join(d, "crash.json")
        core = make(ex2, p2, closed)
        book, core._book_lot = core._book_lot, lambda *a: None  # dies right after the fill
        core.open_lot(cand(3000))
        core.close()
        core = make(ex2, p2, closed)
        check("an unbooked fill survives the restart", len(core.pending) == 1 and core.holds("AAA-USDT", "LONG"))
        real = ex2.get
        ex2.get = lambda path, extra=None: ({"code": 0, "data": {"order": next(o for o in ex2.orders.values() if o.get("clientOrderID") == extra["clientOrderID"])}}
                                            if extra and "clientOrderID" in extra else real(path, extra))
        for it in core.pending.values():
            it["at"] -= 10_000
        core.recover()
        check("it becomes a lot with a stop", len(core.lots) == 1 and not core.pending and len(ex2.resting()) == 1,
              f"{len(core.lots)} {core.pending} {ex2.resting()}")
        core.close()


def lane_stacking() -> None:
    """Sets stack on a coin and side only up to the limit."""
    import core_lane as cl
    with tempfile.TemporaryDirectory() as d:
        ex, closed = FakeExchange(), []
        core = make(ex, os.path.join(d, "lots.json"), closed)
        cands = [cl.candidate({"set": f"axis@5m:fade|s{s}|L", "symbol": "AAA-USDT", "side": 1, "step": s, "t": 1}, 0.001)
                 for s in (6, 8, 10, 12, 15)]
        core.lane.enabled, core.lane.symbols, core.lane.max_stack = True, ["AAA-USDT"], 3
        core.lane.tick = lambda now: cands
        core.enter_lane(True)
        check("no more than the stack limit on one coin and side", len(core.lots) == 3, str(len(core.lots)))
        core.close()


def both_pipelines() -> None:
    from pulse_trader import Pulse
    p = Pulse.__new__(Pulse)
    p.overlay, p.core_on, p.open, p._legacy_opening = {}, True, {"A-USDT": SimpleNamespace(side="LONG")}, {("B-USDT", "SHORT")}
    off = p.legacy_on
    p.overlay = {"legacyAlongside": True}
    check("the original pipeline runs beside the core only on request", not off and p.legacy_on)
    p.open, p.lev_map = {"A-USDT": SimpleNamespace(side="LONG", qty=10.0, entry=2.0)}, {"A-USDT": 50}
    check("its margin is counted from the open positions", abs(p.legacy_margin() - 0.4) < 1e-9)
    from pulse_trader import interleave
    check("General and Signals take turns", interleave(["g1", "g2", "g3"], ["s1"]) == ["g1", "s1", "g2", "g3"])
    check("its positions and entries under way are its own", p.legacy_holds("A-USDT", "LONG") and not p.legacy_holds("A-USDT", "SHORT")
          and p.legacy_holds("B-USDT", "SHORT") and not p.legacy_holds("B-USDT", ""))


def block_adds() -> None:
    from pulse_trader import Pulse
    p = Pulse.__new__(Pulse)
    p.overlay, p.core_on, p.equity, p.lev_map = {"coreHourMarginShare": 0.5}, True, 2.0, {"A": 50}
    p.open = {"A": SimpleNamespace(symbol="A", side="LONG", qty=20.0, entry=2.0)}  # margin 0.8
    check("a Block add stays inside the margin half", p.block_add_fits(0.2) and not p.block_add_fits(0.21))
    p.overlay = {"coreHourMarginShare": 0.5, "laneBook": {"enabled": True}}
    check("the lane book keeps half of the free half", abs(p.legacy_limit(0.5) - 0.5) < 1e-9)
    cancelled = []
    p.ctrl_skip = {}
    p.cancel_order = lambda s, oid, cid="": cancelled.append(oid)
    pos = SimpleNamespace(symbol="A", sl_oid="111111111", tp_oid="222222222", sec_sl_oid="", sec_tp_oid="", ctrl_verified=True)
    p.ensure_controls = lambda x: (setattr(x, "sl_oid", "333333333"), setattr(x, "tp_oid", "444444444"))
    p.renew_controls(pos)
    check("new stops replace the old ones", sorted(cancelled) == ["111111111", "222222222"], str(cancelled))
    cancelled.clear()
    p.ensure_controls = lambda x: None  # the new stop could not be placed
    p.renew_controls(pos)
    check("the old stop stays while there is no new one", not cancelled)


def outbreak_filter() -> None:
    import coord_engine as co
    c = co.Coordinator()
    bars = lambda r: [(100.0, 100.0 + r, 100.0, 100.0, 1.0)] * 12
    check("the noise filter reads its percentage", c.outbreak_ok(bars(0.2)) and not c.outbreak_ok(bars(0.02)))


def margin_slot_sizing() -> None:
    from pulse_trader import Pulse
    t = SimpleNamespace(overlay={"coreMarginSlots": 50}, balance=200.0, equity=180.0, volume_factor=20.0)
    check("a position is one margin slot at the pair's leverage", abs(Pulse._core_notional(t, 75) - 270.0) < 1e-9
          and abs(Pulse._core_notional(t, 20) - 72.0) < 1e-9)
    t.volume_factor = 40.0
    check("the volume factor is slots times 20", abs(Pulse._core_notional(t, 20) - 144.0) < 1e-9
          and abs(Pulse.vol_mult(SimpleNamespace(volume_factor=0.5)) - 0.025) < 1e-9)


def exchange_limits() -> None:
    import core_live as c
    check("a rejected stop moves to the closest accepted price", abs(c.nearest_stop(101.0, 102.0, -1, 0.001) - 102.102) < 1e-9
          and abs(c.nearest_stop(99.0, 98.0, 1, 0.001) - 97.902) < 1e-9 and c.nearest_stop(105.0, 100.0, -1, 0.001) == 105.0)
    check("a too large order is halved, other errors are not", c.smaller_qty("Insufficient margin", 8) == 4
          and c.smaller_qty("The maximum position value for this leverage is 5000 USDT.", 8) == 4
          and c.smaller_qty("position not exist", 8) == 0
          and bool(c.STOP_TOO_CLOSE.search("Stop Loss price should be greater than the current price")))


def screen_books() -> None:
    import core_lane
    import screen_book
    books = screen_book.books(0.001)
    check("the screened configs stay with stops up to 2.5 %", len(books) > 40
          and max(b["steps"][0] for b in books) <= 12
          and all(b["trail"] == "off" or b["steps"][0] >= 4 for b in books)
          and all(sc.ExitSpec(b["steps"][0], lane_book.capped_ratio(b, b["steps"][0], 0.001), "off", b["hold"]).fracs(0.001)[1]
              <= 0.025 + 1e-9 for b in books))
    kept = screen_book.kept_books()
    check("the kept former Sets all belong to a book, without Axis, Block and Relate",
          sum(len(b["only"]) for b in kept) == len(screen_book.KEPT) > 0
          and not any(b["axis"] or b["block"] or b["relate"] for b in kept))
    rng = np.random.default_rng(7)
    n = 5000
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.002, n)))
    opened = np.r_[100.0, close[:-1]]
    b = sc.Bars(np.arange(n, dtype=np.int64) * 60_000, opened, np.maximum(opened, close) * 1.001,
                np.minimum(opened, close) * 0.999, close, 50 + 100 * rng.random(n))
    cut = sc.Bars(*[getattr(b, f)[:4400] for f in ("t", "o", "h", "l", "c", "v")])
    for source, name, lane in (("src", "rsi-momentum:short", 15), ("lib", "ker_n55_t5", 5), ("libt", "emax_n55_t15", 15), ("micro", "s-failure:16", 5),
                               ("technical", "adx-cross:21", 5), ("regime", "channel-failure:16", 5)):
        screen_book._STATES.clear()
        whole = screen_book.edges("A-USDT", b, source, name, lane)
        screen_book._STATES.clear()
        part = screen_book.edges("A-USDT", cut, source, name, lane)
        keep = whole[0] < 4400
        check(f"a screened {name} signal never depends on later candles", len(part[0]) > 0
              and np.array_equal(whole[0][keep], part[0]) and np.array_equal(whole[1][keep], part[1]))
    r = core_lane.LaneRunner(None, lambda *_: None)
    r.load({"laneBook": {"enabled": True, "base": False, "screen": True, "axis": True, "block": True}}, 0.001)
    check("the screened configs run alone, with Axis, Block and Relate as switched",
          len(r.books) == len(books) and all(x["axis"] and x["block"] and not x["relate"] for x in r.books))
    every = [(b["screen"], b["lane"], b["steps"], b["ratio"], b["trail"]) for b in books]
    check("every screened exit has a Set name of its own", len(set(map(str, every))) == len(books))
    falling, rising = [sc.Bars(b.t, b.o, b.h, b.l, np.linspace(100, end, n), b.v) for end in (50, 150)]
    check("the market share counts the coins that rose in the last hour",
          lane_book.breadth_up({"A": rising, "B": falling, "C": falling, "D": rising}) == 0.5)
    check("an entry that runs with most coins is skipped, one against them is not",
          lane_book.crowded(0.8, 1, 0.5) and not lane_book.crowded(0.8, -1, 0.5)
          and lane_book.crowded(0.2, -1, 0.5) and not lane_book.crowded(0.8, 1, 0.0))
    top = "x:libt:ker_n55_t5#16.0off@5m:fade|s3|L"
    check("the Top Sets are the 11 first performers, by their own key, not their stop",
          screen_book.is_top(top) and screen_book.is_top(top.replace("16.0off", "5.0only"))
          and not screen_book.is_top(top.replace("fade", "follow"))
          and len(screen_book.TOP) == 11 and screen_book.TOP_MULT == 4.0)
    check("Top has a loss guard of its own", core_lane.group_of("lane|" + top).startswith(("top-long-", "top-short-")))
    check("screened configs have a loss guard of their own", core_lane.group_of("lane|x:lib:ker_n55_t5@5m:fade|s3|L") == "screen-long-5m-tp3"
          and core_lane.group_of("lane|move@1m:fade|s3|L") == "micro")


def core_ownership() -> None:
    core = cl.CoreLive.__new__(cl.CoreLive)
    core.lots, core.opening = {}, {("A-USDT", "LONG")}
    check("an entry under way already belongs to the core", core.holds("A-USDT", "LONG") and not core.holds("A-USDT", "SHORT"))


def hourly_positions() -> None:
    cfg = ch.settings({"enabled": True})
    check("the shipped hourly rule is the default", len(cfg["paths"]) > 1 and cfg["agree"] == 90 and cfg["maxDdtHours"] == 18)
    hist = [(h, 0.02 if h % 2 else -0.01) for h in range(20)]
    check("position gates read PF and drawdown time", ch.position_ok(hist, 20, {"minSetPf": 1.27, "setPfN": 20, "maxDdtHours": 18, "axis": False})
          and not ch.position_ok([(h, -x) for h, x in hist], 20, {"minSetPf": 1.27, "setPfN": 20, "axis": False})
          and not ch.position_ok(hist + [(20, -1.0)], 60, {"minSetPf": 0, "setPfN": 20, "maxDdtHours": 18, "axis": False}))
    mk = lambda d, n: (SimpleNamespace(dir=d, set=SimpleNamespace(score=n)), 1.0, 0)
    check("new positions per hour and side are capped, most agreed first",
          [(x[0].dir, x[0].set.score) for x in ch.per_hour([mk(1, 90), mk(1, 120), mk(-1, 95), mk(1, 100)], 2)] == [(1, 120), (1, 100), (-1, 95)])
    g = ch.PositionGate({"autoFloors": [1.27, 3.0], "autoN": 60, "setPfN": 2, "minSetPf": 0, "axis": False})
    for i in range(30):  # positions from weak coins lose, those from strong coins win
        g.close("W", 1, "S", i, -0.01, 1.5)
        g.close("G", 1, "S", i, 0.02, 4.0)
    check("a config Set raises its own floor when only strong coins paid", g.floor("S")[0] == 3.0
          and g.ok("G", 1, "S", 40) and not g.ok("W", 1, "S", 40))
    cfg = ch.settings({"enabled": True, "agree": 0, "minSetPf": 1.15})  # the older volume rule
    check("overlay keys replace single settings", ch.settings({"minVolume": 4})["minVolume"] == 4 and ch.settings({"minVolume": 4})["paths"] == cfg["paths"])
    book = ch.hb.HourBook(cfg, cost=0.001)
    check("parallel paths and indications build the grid", len(book.paths) > 1 and len(book.sets) > 1000)
    k = next(i for i, s in enumerate(book.sets) if s.side > 0 and not s.step)

    def closed(sym, hour, volume, add=None):
        return ch.hb.Closed(k, sym, hour, hour + 5, 0.01, 1, "time", add, hour + 1, volume)

    rows = [closed("A", 10, 20), closed("A", 10, 20, add=0.02), closed("B", 10, 4), closed("C", 11, 40)]
    gate = {"minSetPf": 1.15, "setPfN": 2}
    check("a Set needs its own PF over its newest closes", ch.set_ok([0.02, -0.01], gate) and not ch.set_ok([0.01, -0.01], gate)
          and not ch.set_ok([0.02], gate) and ch.set_ok(None, {"minSetPf": 0}))
    got = ch.positions(book, rows, {"minVolume": 32, "volumeMax": 2, "maxPositions": 100}, 0.001)
    check("a position needs enough agreeing volumes and is capped", [(r["symbol"], r["volume"], r["add"]) for r in got]
          == [("A", 2, False), ("A", 2, True), ("C", 2, False)])
    check("a blocked signal opens nothing", ch.positions(book, rows, {"minVolume": 1, "signalsBlocked": [book.sets[k].pack]}, 0.001) == [])
    one = ch.positions(book, rows, {"minVolume": 1, "maxPositions": 1}, 0.001)
    check("the position cap keeps the most agreed first", [r["symbol"] for r in one] == ["A"])


def exec_end_lanes() -> None:
    win, loss = 0.01, -0.01
    check("End: the newest results must reach the floor", ce.lane_open([win] * 5, 3, 0, 1, 1.0) and not ce.lane_open([loss] * 5, 3, 0, 1, 1.0))
    check("Next keeps a passed lane open", ce.lane_open([win, win, loss], 1, 0, 3, 1.0) is False
          and ce.lane_open([win, loss], 1, 0, 3, 1.0) is False and ce.lane_open([win, win], 1, 0, 3, 1.0))
    check("Pause keeps a failed lane shut", not ce.lane_open([loss, win], 1, 2, 1, 1.0) and ce.lane_open([loss, win, win, win], 1, 2, 1, 1.0))
    cfg = ce.CoreConfig.from_overlay({"coreExecEnd": {"enabled": True, "windows": [3, 5], "pause": [0, 1], "next": [1, 2]}})
    check("every combination is its own lane", len(cfg.exec_end) == 8 and ce.exec_open(cfg, [win] * 8) == 8 and ce.exec_open(cfg, [loss] * 8) == 0)
    check("off means one volume", ce.exec_open(ce.CoreConfig(), [loss] * 8) == 1)


def blocked_orders() -> None:
    """No new lot while the venue has the order endpoint locked, and no close
    order for a position it no longer holds."""
    import time as _t
    sent = []

    class Api:
        path_cd = {cl.ORDER: _t.time() + 60}
        public = None

        def post(self, path, body=None):
            sent.append(path)
            return {"code": 0, "data": {}}

        def get(self, path, extra=None):
            return {"code": 0, "data": {}}

        delete = post

    live = cl.CoreLive.__new__(cl.CoreLive)
    live.api = Api()
    check("a locked order endpoint is noticed", live.order_blocked())
    Api.path_cd = {}
    check("and released when the lock ends", not live.order_blocked())
    lot = cl.Lot(id="1", symbol="AAA-USDT", side="LONG", set_id="s", ind="i", lane=1, step=5, qty=1.0, entry=1.0, tp=0.0,
                 stop=0.9, initial_stop=0.9, peak=1.0, arm=0.0, give=0.0, opened_ms=cl._now_ms() - 60_000, expires_ms=0,
                 last_bar_ms=0, cid="c")
    live._held, live._held_at = {}, cl._now_ms()
    check("a lot the exchange no longer holds is recognised", live._already_gone(lot))
    live._held = {("AAA-USDT", "LONG"): 1.0}
    check("a held lot is not", not live._already_gone(lot))
    lot.opened_ms = cl._now_ms()
    live._held = {}
    check("a lot newer than the position read is left alone", not live._already_gone(lot))


def pauses() -> None:
    b = synth(6000, 7)
    spec = sc.ExitSpec(2, 1.0, "off", 120, pause_lost=45, pause_won=20)
    idx = np.arange(300, 5800, 3, dtype=np.int32)
    tr = sc.simulate(b, idx, np.ones(len(idx), np.int8), [spec], cost=0.001)
    gaps = tr["entry_i"][1:] - tr["exit_i"][:-1]
    need = np.where(tr["ret"][:-1] > 0.001, 20, 45)
    check("a Set rests after lost and won trades as configured", len(tr) > 20 and bool((gaps > need).all())
          and int((gaps - need).min()) < 6, f"{len(tr)} {int((gaps - need).min())}")


def hourly_lot() -> None:
    """A lot of the hourly Sets: no resting target, stop trails by completed
    hours in percentage moves from the fill (a demo venue's price can differ)."""
    with tempfile.TemporaryDirectory() as d:
        ex, closed = FakeExchange(), []
        core = make(ex, os.path.join(d, "lots.json"), closed)
        book = hb.HourBook({"enabled": True})
        book.seed("AAA-USDT", [[h, 50.0, 50.0, 50.0, 50.0, 1.0] for h in range(10)])
        core.hour.book = book
        vs = ce.ValidSet(id="hour|x|9", ind="hour-x", lane=60, mode="follow", spec="", step=0, tp=1.0, sl=0.05, arm=0.0,
                         give=0.05, hold_min=600, score=2.0, n=0, pf_long=0.0, avg_long=0.0)
        lot = core.open_lot(ce.Candidate("AAA-USDT", 1, vs, 9), 2.0, 9)
        types = [o["type"] for o in ex.orders.values()]
        check("an hourly lot gets a stop and no resting target", lot is not None and lot.qty == 2.0
              and types.count("STOP_MARKET") == 1 and "LIMIT" not in types and abs(lot.stop - 95.0) < 1e-6)
        book.step(10, {"AAA-USDT": [50.0, 55.0, 50.0, 54.0, 1.0]})  # +10 % on the market
        ex.px = 108.0
        core._manage_hour(lot)
        check("its stop trails the market move applied to the fill", abs(lot.stop - 105.0) < 1e-6, f"{lot.stop}")
        ex.px = 201.0
        core._manage_hour(lot)
        check("the outer target closes it", not core.lots and closed and closed[-1]["reason"] == "tp")
        check("hourly closes stay out of the candle Sets' relations", not core.block().tapes)
        core.close()


if __name__ == "__main__":
    exit_parity()
    balance_sizing()
    core_ownership()
    margin_slot_sizing()
    exchange_limits()
    screen_books()
    lane_book_parity()
    lane_audit()
    lane_entries()
    lane_order_path()
    maker_entry()
    net_gate()
    low_sl_preset()
    step_exit_and_dynamic_trail()
    connection_and_load()
    lane_independence()
    screen_parity()
    cascaded_stages()
    max_leverage_is_read_not_assumed()
    longer_history_is_fetched_once()
    recovery()
    lane_stacking()
    both_pipelines()
    outbreak_filter()
    block_adds()
    timeframe_confirmation()
    micro_base_floor()
    micro_coordination()
    sl_caps()
    hourly_positions()
    exec_end_lanes()
    blocked_orders()
    pauses()
    auto_floor()
    evaluation_is_causal()
    hourly_lot()
    no_lookahead()
    independence()
    block_levels()
    print("OK" if not FAILS else f"{FAILS} failed")
    sys.exit(1 if FAILS else 0)
