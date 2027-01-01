#!/usr/bin/env python3
"""Live runner for the shared strategy core.

Every validated Set trades its own *lot*: own entry order, own stop and target
orders (quantity based, never closePosition), own trailing and time exit. Lots
of different Sets, symbols and sides are fully independent: closing, trailing
or failing one of them never touches, delays or blocks another. There is no
loss-streak pause and no book-wide block; only the operator STOP/PAUSE and the
equity halt stop NEW entries, and open lots keep being managed then.

The host (Pulse, or a test harness) provides the exchange client and a few
callbacks; nothing here depends on the legacy position book.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
from collections import Counter
import random
import re
import string
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

import core_engine as ce
import core_hour as ch
import core_lane as cl
import strategy_core as sc

KLINES = "/openApi/swap/v3/quote/klines"
ORDER = "/openApi/swap/v2/trade/order"
OPEN_ORDERS = "/openApi/swap/v2/trade/openOrders"
POSITIONS = "/openApi/swap/v2/user/positions"
MINUTE = 60_000
MAKER_WAIT_MS = 30_000    # an unfilled post-only entry is cancelled after this
MAKER_OFFSET = 0.0001     # limit this far inside the current price, so it rests


MIN_STOP_GAP = 0.001  # first distance from the current price a rejected stop is moved to
STOP_TOO_CLOSE = re.compile(r"stop loss price should be (greater|lower|less|higher)", re.I)
TOO_LARGE = re.compile(r"insufficient margin|maximum position value", re.I)


def nearest_stop(stop: float, price: float, direction: int, gap: float) -> float:
    """The stop, moved just far enough that the exchange takes it at this price."""
    return min(stop, price * (1 - gap)) if direction > 0 else max(stop, price * (1 + gap))


def smaller_qty(msg: str, qty: float) -> float:
    """Half the quantity when the exchange finds the order too large, else 0.
    The exchange minimum then holds through its own minimum message."""
    return qty / 2 if TOO_LARGE.search(msg) else 0.0


@dataclass
class Lot:
    id: str
    symbol: str
    side: str  # LONG / SHORT
    set_id: str
    ind: str
    lane: int
    step: int
    qty: float
    entry: float
    tp: float  # price, 0 = trailing only
    stop: float  # current stop price
    initial_stop: float
    peak: float
    arm: float
    give: float
    opened_ms: int
    expires_ms: int
    last_bar_ms: int  # last 1m bar already applied to the exit rule
    sl_oid: str = ""
    tp_oid: str = ""
    cid: str = ""
    mult: float = 1.0
    level: int = 0
    closing: str = ""
    pause_lost: int = 0  # the Set's own rest after this lot, minutes
    pause_won: int = 0
    entry_hour: int = 0  # hourly Sets only: trail by completed hours, software target
    trail: float = 0.0  # hourly Sets: trailing distance as a fraction, 0 = fixed stop
    ratio: float = 0.0  # dynamic trailing: the stop sits ratio x (peak - entry) behind the peak, 0 = fixed gap
    anchor: float = 0.0  # dynamic trailing: the peak of the last calculation


def _now_ms() -> int:
    return int(time.time() * 1000)


def _nonce(n: int = 10) -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=n))


def parse_bars(data: Any, now_ms: int) -> List[Tuple[float, ...]]:
    """BingX klines payload -> closed (t, o, h, l, c, v) rows, oldest first."""
    rows = []
    for k in data or []:
        try:
            t = int(k["time"])
            if t + MINUTE > now_ms:
                continue  # still forming
            rows.append((t, float(k["open"]), float(k["high"]), float(k["low"]), float(k["close"]), float(k["volume"])))
        except Exception:
            continue
    rows.sort()
    return rows


class CoreLive:
    def __init__(
        self,
        api: Any,
        state_path: str,
        tag: str,
        *,
        symbols: Callable[[], Sequence[str]],
        size: Callable[[str, float, float], float],
        fmt_px: Callable[[str, float], str],
        fmt_qty: Callable[[str, float], str],
        price: Callable[[str], float],
        log: Callable[[str], None],
        on_close: Callable[[Dict[str, Any]], None],
        leverage: Callable[[str], None] = lambda s: None,
        lower_leverage: Callable[[str], bool] = lambda s: False,
        market: Optional[Callable[..., Dict[str, Any]]] = None,
    ) -> None:
        self.api = api
        self.market = market or api.public  # candles; orders always go through api
        self.state_path = state_path
        self.tag = tag
        self.symbols_fn = symbols
        self.size = size
        self.fmt_px = fmt_px
        self.fmt_qty = fmt_qty
        # coins outside the host's scan list are priced by the hourly runner
        self.price = lambda s: price(s) or self.hour.prices.get(s, 0.0)
        self.log = log
        self.on_close = on_close
        self.leverage = leverage
        self.lower_leverage = lower_leverage
        self.cfg = ce.CoreConfig()
        self.bars: Dict[str, sc.Bars] = {}
        self.lots: Dict[str, Lot] = {}
        self.live_closes: List[Tuple[int, str, str, int, float]] = []
        self.result: Optional[ce.Result] = None
        self.lock = threading.RLock()
        self.stats = {"entries": 0, "exits": 0, "rejected": 0, "errors": 0, "evals": 0, "evalErrors": 0,
                      "protectFail": 0, "lastError": "", "warm": 0.0, "candidates": 0}
        self.cool: Dict[str, float] = {}  # per symbol, after an exchange rejection only
        self.last_signal_bar: Dict[Tuple[str, str], int] = {}
        self._pool: Optional[ProcessPoolExecutor] = None
        self._future = None
        self._io = ThreadPoolExecutor(max_workers=6, thread_name_prefix="core-io")
        # orders run on their own workers: a slow or failing lot never delays another
        self._orders = ThreadPoolExecutor(max_workers=8, thread_name_prefix="core-ord")
        self._save_lock = threading.Lock()
        self._candles = ThreadPoolExecutor(max_workers=1, thread_name_prefix="core-candles")
        self._refresh = None
        self._short: Dict[Tuple[str, str], int] = {}
        self.capacity = 0
        self.capacity_until = 0.0
        self.maker_entry = False  # post-only entries (laneBook.makerEntry)
        self.one_side = False  # set once the exchange refuses a coin both ways (trial funds)
        self._size_lock = threading.Lock()
        self._last_eval = 0.0
        self._last_sync = 0.0
        self._last_positions = 0.0
        self._last_repair = 0.0
        # (symbol, side) holding quantity no lot accounts for: another bot or
        # desk. Its close-the-position stops would take our lots with them, so
        # no new lots there while it lasts (re-read every 20s).
        self.foreign: set = set()
        self._last_minute = 0
        self._block: Optional[ce.BlockOverall] = None
        self.hour = ch.HourRunner(api, log)
        self.lane = cl.LaneRunner(self.market, log)
        self.minute_on = True
        self._last_hour_check = 0.0
        # (symbol, set) -> earliest next entry, as the simulator's 2-minute cooldown
        self.rest: Dict[Tuple[str, str], int] = {}
        self._closed_since_eval = 0
        self.opening: set = set()
        self._lane_volume: Dict[Tuple[str, str], int] = {}  # open Exec End lanes per entry
        # what the exchange last reported as held, and when (ms)
        self._held: Dict[Tuple[str, str], float] = {}
        self._held_at = 0
        # "symbol|set" -> signal bar of the newest entry taken: that signal is
        # never traded again (closed by hand, stopped or seen again after a
        # restart); the Set's following signals are
        self.taken: Dict[str, int] = {}
        # entry orders sent and not yet booked, by symbol|set; kept on disk so a
        # crash or a lost reply cannot leave a filled position without a lot
        self.pending: Dict[str, Dict[str, Any]] = {}
        self._last_recover = 0.0
        self.load_state()

    # ------------------------------------------------------------- state
    def load(self, overlay: Dict[str, Any]) -> None:
        self.cfg = ce.CoreConfig.from_overlay(overlay)
        self.minute_on = bool(overlay.get("coreMinuteSets", True))
        self.hour.load(overlay, self.cfg.cost)
        self.lane.cfg = self.cfg  # Axis and Block of the Micro books
        self.lane.load(overlay, self.cfg.cost)
        self.maker_entry = bool((overlay.get("laneBook") or {}).get("makerEntry"))

    def load_state(self) -> None:
        try:
            with open(self.state_path) as f:
                raw = json.load(f)
        except Exception:
            return
        for row in raw.get("lots") or []:
            try:
                lot = Lot(**row)
                self.lots[lot.id] = lot
            except TypeError:
                continue
        self.live_closes = [tuple(x) for x in raw.get("closes") or []][-2000:]
        self.rest = {(a, b): int(t) for a, b, t in raw.get("rest") or []}
        self.taken = {str(k): int(v) for k, v in (raw.get("taken") or {}).items()}
        self.pending = dict(raw.get("pending") or {})

    def save_state(self) -> None:
        tmp = f"{self.state_path}.tmp"
        with self._save_lock:
            with self.lock:
                now = _now_ms()
                body = {"lots": [asdict(l) for l in self.lots.values()], "closes": list(self.live_closes[-2000:]),
                        "rest": [[a, b, t] for (a, b), t in self.rest.items() if t > now],
                        "taken": dict(list(self.taken.items())[-3000:]),
                        "pending": dict(self.pending)}
            with open(tmp, "w") as f:
                json.dump(body, f)
            os.replace(tmp, self.state_path)

    @staticmethod
    def ok(r: Dict[str, Any]) -> bool:
        return isinstance(r, dict) and r.get("code") in (0, "0")

    def _err(self, what: str, msg: Any) -> None:
        self.stats["errors"] += 1
        self.stats["lastError"] = f"{what}: {str(msg)[:180]}"
        self.log(f"CORE ERR {self.stats['lastError']}")

    # ------------------------------------------------------------ candles
    def _fetch(self, symbol: str) -> None:
        now = _now_ms()
        have = self.bars.get(symbol)
        want = self.cfg.history_min
        try:
            if have is None or len(have) == 0 or now - int(have.t[-1]) > 900 * MINUTE:
                rows: Dict[int, Tuple[float, ...]] = {}
                end = now
                while len(rows) < want:
                    r = self.market(KLINES, {"symbol": symbol, "interval": "1m", "limit": 1440, "endTime": end})
                    got = parse_bars(r.get("data"), now)
                    if not got:
                        break
                    rows.update({x[0]: x for x in got})
                    if got[0][0] >= end:
                        break
                    end = got[0][0] - MINUTE
                if rows:
                    a = [rows[k] for k in sorted(rows)][-want:]
                    self.bars[symbol] = sc.Bars(*(np.array(col) for col in zip(*a)))
            else:
                gap = int((now - int(have.t[-1])) // MINUTE) + 2
                r = self.market(KLINES, {"symbol": symbol, "interval": "1m", "limit": max(3, min(1440, gap))})
                got = parse_bars(r.get("data"), now)
                if got:
                    self.bars[symbol] = have.append(got, want)
        except Exception as exc:
            self._err(f"klines {symbol}", exc)

    def refresh_bars(self) -> None:
        """Once a minute, right after the close, for every symbol (and lot symbol)."""
        names = list(dict.fromkeys(list(self.symbols_fn()) + [l.symbol for l in self.lots.values()]))
        list(self._io.map(self._fetch, names))
        for s in list(self.bars):
            if s not in names:
                self.bars.pop(s, None)
        ready = sum(1 for s in names if len(self.bars.get(s) or ()) >= 240)
        self.stats["warm"] = round(ready / max(1, len(names)), 3)

    # --------------------------------------------------------- evaluation
    def evaluate_tick(self) -> None:
        now = time.time()
        if self._future is not None:
            if not self._future.done():
                return
            try:
                self.result = self._future.result()
                self.stats["evals"] += 1
                self._block = None
                self.log(f"CORE eval #{self.stats['evals']} symbols={self.result.symbols} passed={self.result.passed} "
                         f"valid={len(self.result.valid)} took={self.result.took_ms / 1000:.1f}s")
            except Exception as exc:
                self.stats["evalErrors"] += 1
                self._err("eval", exc)
                self._pool = None
            self._future = None
        age = now - self._last_eval
        # longer between recalculations while there is nothing new to learn from
        enough = self._closed_since_eval >= self.cfg.refresh_closes or age >= 4 * self.cfg.refresh_s
        if age < self.cfg.refresh_s or not enough or self.stats["warm"] < 0.9 or not self.bars:
            return
        self._last_eval = now
        self._closed_since_eval = 0
        if self._pool is None:
            # one evaluation per worker: its few hundred MB go back to the
            # system between runs instead of staying resident
            self._pool = ProcessPoolExecutor(max_workers=1, max_tasks_per_child=1, mp_context=mp.get_context("spawn"))
        self._future = self._pool.submit(ce.evaluate, dict(self.bars), self.cfg, _now_ms())

    def block(self) -> ce.BlockOverall:
        if self._block is None:
            valid = self.result.valid if self.result else []
            # hourly lots are their own book: they never feed the 1m Sets' relations
            closes = [c for c in self.live_closes[-500:] if not c[1].startswith("hour|")]
            self._block = ce.BlockOverall(self.cfg, valid, closes)
        return self._block

    # ------------------------------------------------------------ orders
    def _order(self, body: Dict[str, Any], tries: int = 1) -> Dict[str, Any]:
        """A locally cooled (never sent) request is safe to send again."""
        r = self.api.post(ORDER, body)
        for _ in range(tries - 1):
            if not r.get("cooled"):
                break
            time.sleep(1.0)
            r = self.api.post(ORDER, body)
        return r

    def _cid(self, kind: str) -> str:
        return f"{self.tag}k{kind}{_nonce()}"

    def _protect_body(self, lot: Lot, is_sl: bool, price: float) -> Dict[str, Any]:
        body = {
            "symbol": lot.symbol,
            "side": "SELL" if lot.side == "LONG" else "BUY",
            "positionSide": lot.side,
            "quantity": self.fmt_qty(lot.symbol, lot.qty),
            "clientOrderID": self._cid("s" if is_sl else "t"),
        }
        if is_sl:
            body.update(type="STOP_MARKET", stopPrice=self.fmt_px(lot.symbol, price), workingType="MARK_PRICE")
        else:
            # a resting limit: the exchange caps stop/target trigger orders per
            # account, so only the stop uses one of those slots
            body.update(type="LIMIT", price=self.fmt_px(lot.symbol, price), timeInForce="GTC")
        return body

    def _place_protect(self, lot: Lot, is_sl: bool, price: float) -> str:
        r = self._order(self._protect_body(lot, is_sl, price), tries=10)
        gap = MIN_STOP_GAP
        for _ in range(4):
            # the price has moved up to the stop: take the closest one the exchange accepts
            if self.ok(r) or not is_sl or not STOP_TOO_CLOSE.search(str(r.get("msg") or "")):
                break
            now = self.price(lot.symbol)
            if now <= 0:
                break
            price = nearest_stop(price, now, 1 if lot.side == "LONG" else -1, gap)
            gap *= 2
            lot.stop = price
            r = self._order(self._protect_body(lot, is_sl, price), tries=10)
        if not self.ok(r):
            said = str(r.get("msg") or "").lower()
            if "exceeded the limit" in said or "upper limit" in said:  # either wording of a full order book
                self._stop_slots_full()
            self._err(f"{'sl' if is_sl else 'tp'} {lot.symbol}", r.get("msg"))
            return ""
        d = r.get("data") or {}
        d = d.get("order") or d
        return str(d.get("orderId") or d.get("orderID") or "")

    def _stop_slots_full(self) -> None:
        """The account has no stop-order slot left: hold the lot count where it
        is, and probe for more room again after ten minutes."""
        self.capacity = sum(1 for l in list(self.lots.values()) if l.sl_oid)
        self.capacity_until = time.time() + 600

    def room(self) -> int:
        """How many more lots can be given a stop."""
        if self.capacity and time.time() >= self.capacity_until:
            # probe for more room a few lots at a time: opening a whole batch into
            # a full account would churn every one of them at a loss
            self.capacity += 2
            self.capacity_until = time.time() + 120
        limit = self.cfg.max_lots or 10_000
        if self.capacity_until > time.time():
            limit = min(limit, self.capacity)
        self.stats["capacity"] = limit
        return max(0, limit - len(self.lots))

    def _cancel(self, symbol: str, oid: str) -> bool:
        if not oid:
            return True
        r = self.api.delete(ORDER, {"symbol": symbol, "orderId": oid})
        return self.ok(r)

    def _fill(self, r: Dict[str, Any], symbol: str, px: float, qty: float) -> Tuple[float, float]:
        """(average fill price, filled quantity) of a market order. The place
        response often carries no fill yet, then the order itself is read."""
        d = r.get("data") or {}
        d = d.get("order") or d
        avg, done = float(d.get("avgPrice") or 0), float(d.get("executedQty") or 0)
        oid = d.get("orderId") or d.get("orderID")
        if (avg <= 0 or done <= 0) and oid:
            q = self.api.get(ORDER, {"symbol": symbol, "orderId": str(oid)})
            o = (q.get("data") or {}).get("order") or q.get("data") or {}
            avg, done = float(o.get("avgPrice") or 0) or avg, float(o.get("executedQty") or 0) or done
        return avg or px, done or qty

    def holds(self, symbol: str, side: str) -> bool:
        """This position belongs to the core: a lot of ours, or an entry under way."""
        if any(p["symbol"] == symbol and p["side"] == side for p in list(getattr(self, "pending", {}).values())):
            return True
        return (symbol, side) in self.opening or any(l.symbol == symbol and l.side == side for l in list(self.lots.values()))

    def open_lot(self, cand: ce.Candidate, volume: float = 0.0, entry_hour: int = 0) -> Optional[Lot]:
        # marked from before the order to after the lot is booked, so no other
        # part of the engine takes the fill for an unguarded position
        mark = (cand.symbol, "LONG" if cand.dir > 0 else "SHORT")
        self.opening.add(mark)
        try:
            return self._open_lot(cand, volume, entry_hour)
        finally:
            self.opening.discard(mark)

    def _open_lot(self, cand: ce.Candidate, volume: float = 0.0, entry_hour: int = 0) -> Optional[Lot]:
        s, sym = cand.set, cand.symbol
        key = f"{sym}|{s.id}"
        if key in self.pending or (cand.bar_ms and cand.bar_ms <= self.taken.get(key, -1)):
            return None  # this very signal was already traded (or its order is unresolved)
        if self.order_blocked():
            return None  # a new lot could not be given its stop
        if self.capacity_until > time.time() and len(self.lots) >= self.capacity:
            return None
        px = self.price(sym) or (float(self.bars[sym].c[-1]) if sym in self.bars else 0.0)
        if px <= 0:
            return None
        # trial funds: the exchange holds one side per coin, so the other side
        # goes to the coins that are free
        if self.one_side and any(l.symbol == sym and l.side != ("LONG" if cand.dir > 0 else "SHORT")
                                 for l in list(self.lots.values())):
            return None
        lane = s.id.startswith(cl.PREFIX)
        mult, level = ((volume, 0) if entry_hour else self.lane.mult.get((sym, s.id), (1.0, 0)) if lane
                       else self.block().multiplier(s, sym, cand.dir))
        if not entry_hour and not lane:
            mult *= self._lane_volume.get((sym, s.id), 1)
        self.leverage(sym)  # first, so the size and its margin count with the leverage that is really on
        with self._size_lock:
            self.sizing_hour = bool(entry_hour)  # the hourly rule may use the reserved margin
            self.sizing_side = "LONG" if cand.dir > 0 else "SHORT"
            qty = self.size(sym, px, mult)
            if mult != 1.0:
                base = self.size(sym, px, 1.0)
                if qty <= 0 and mult > 1.0:  # the raised order does not fit the margin: the signal still trades
                    qty = base
                if qty > 0 and base > 0:
                    mult = round(qty / base, 3)  # what the quantity steps really gave, for the statistics
        if qty <= 0:
            return None
        side = "LONG" if cand.dir > 0 else "SHORT"
        cid = self._cid("o")
        body = {
            "symbol": sym, "type": "MARKET", "side": "BUY" if cand.dir > 0 else "SELL",
            "positionSide": side, "quantity": self.fmt_qty(sym, qty), "clientOrderID": cid,
        }
        intent = {"symbol": sym, "side": side, "dir": cand.dir, "set_id": s.id, "ind": s.ind, "lane": s.lane,
                  "step": s.step, "sl": s.sl, "tp": s.tp, "arm": s.arm, "give": s.give, "ratio": s.ratio, "hold_min": s.hold_min,
                  "pause_lost": s.pause_lost, "pause_won": s.pause_won, "mult": round(mult, 3), "level": level,
                  "entry_hour": entry_hour, "bar_ms": cand.bar_ms, "cid": cid, "qty": qty, "px": px, "at": _now_ms()}
        if self.maker_entry and not entry_hour:
            # a resting post-only limit just inside the price; recover() books or cancels it
            limit = px * (1 - cand.dir * MAKER_OFFSET)
            body.update(type="LIMIT", price=self.fmt_px(sym, limit), timeInForce="PostOnly")
            intent.update(maker=True, px=limit)
        with self.lock:
            self.pending[key] = intent
        self.save_state()  # before the order: a crash after it is recovered
        r = self._order(body)
        for _ in range(6):
            if self.ok(r):
                break
            # the exchange states what it will accept: follow it
            msg = str(r.get("msg") or "")
            low = re.search(r"minimum order amount is ([0-9.]+)", msg)
            less = smaller_qty(msg, float(body["quantity"]))
            if ((str(r.get("code")) == "101222" or "maximum leverage" in msg.lower())
                    and self.lower_leverage(sym)):  # leverage too high
                pass
            elif low and float(low.group(1)) > float(body["quantity"]):
                # the minimum follows the price, so add 1% headroom
                body["quantity"] = self.fmt_qty(sym, float(low.group(1)) * 1.01)
                qty = float(body["quantity"])
            elif less and float(self.fmt_qty(sym, less)) > 0:
                # too large for the margin or the position limit: go down towards the minimum
                body["quantity"] = self.fmt_qty(sym, less)
                qty = float(body["quantity"])
            else:
                break
            cid = body["clientOrderID"] = self._cid("o")
            intent.update(cid=cid, qty=qty)
            self.save_state()
            r = self._order(body)
        if not self.ok(r):
            self.stats["rejected"] += 1
            self.cool[sym] = time.time() + 30
            if "long and short position concurrently" in str(r.get("msg") or ""):
                self.one_side = True
            self._err(f"entry {sym} {side}", r.get("msg"))
            return None  # recover() asks the exchange whether it filled after all
        if intent.get("maker"):
            self.stats["makerPlaced"] = self.stats.get("makerPlaced", 0) + 1
            return None  # booked by recover() once the exchange reports a fill
        avg, filled = self._fill(r, sym, px, qty)
        return self._book_lot(key, intent, avg, filled)

    def _book_lot(self, key: str, it: Dict[str, Any], avg: float, filled: float) -> Optional[Lot]:
        """A filled entry becomes a lot with its stop."""
        sym, side, dirn, entry_hour = it["symbol"], it["side"], it["dir"], it["entry_hour"]
        stop = avg * (1 - dirn * it["sl"])
        now = _now_ms()
        if entry_hour and it["set_id"].endswith("|add"):
            # a Block add keeps the stop of the order it follows
            shared = self.hour.stop_for(sym, dirn, avg, it["sl"], entry_hour, now // ch.HOUR_MS - 1)
            if shared is not None and (avg - shared) * dirn > 0:
                stop = shared
        lot = Lot(
            id=_nonce(8), symbol=sym, side=side, set_id=it["set_id"], ind=it["ind"], lane=it["lane"], step=it["step"],
            qty=filled, entry=avg, tp=avg * (1 + dirn * it["tp"]) if it["tp"] > 0 else 0.0, stop=stop,
            initial_stop=stop, peak=avg, arm=it["arm"], give=it["give"], opened_ms=now,
            expires_ms=now + it["hold_min"] * MINUTE,
            # the bar that contains the fill is partly before it: start with the next one
            last_bar_ms=now // MINUTE * MINUTE, cid=it["cid"], mult=it["mult"], level=it["level"],
            entry_hour=entry_hour, trail=it["give"] if entry_hour else 0.0, pause_lost=it["pause_lost"],
            pause_won=it["pause_won"], ratio=it.get("ratio", 0.0),
        )
        if entry_hour:
            lot.give = 0.0
        with self.lock:
            self.lots[lot.id] = lot
            self.pending.pop(key, None)
            if it["bar_ms"]:
                self.taken[key] = it["bar_ms"]
        self.save_state()  # on disk before the stop order: a restart repairs it
        lot.sl_oid = self._place_protect(lot, True, lot.stop)
        if not lot.sl_oid:
            # never hold an unprotected lot
            self.stats["protectFail"] += 1
            self.close_lot(lot, "no-stop")
            return None
        if lot.tp > 0 and not entry_hour:
            lot.tp_oid = self._place_protect(lot, False, lot.tp)
        self.stats["entries"] += 1
        self.log(f"CORE OPEN {sym} {side} q={filled} px={avg} sl={lot.stop:.8g} tp={lot.tp:.8g} x{lot.mult} {lot.set_id}")
        self.save_state()
        return lot

    def recover(self) -> None:
        """Resolve entry orders whose reply never arrived (crash, restart or a
        lost connection): a filled one becomes a lot with a stop."""
        now = _now_ms()
        for key, it in list(self.pending.items()):
            maker = bool(it.get("maker"))
            if now - it["at"] < (2_000 if maker else 5_000) or (it["symbol"], it["side"]) in self.opening:
                continue
            r = self.api.get(ORDER, {"symbol": it["symbol"], "clientOrderID": it["cid"]})
            o = (r.get("data") or {}).get("order") or r.get("data") or {} if isinstance(r, dict) else {}
            status = str(o.get("status") or "").upper()
            filled = float(o.get("executedQty") or 0)
            if maker and (status == "PARTIALLY_FILLED" or
                          (status in ("NEW", "PENDING") and now - it["at"] >= MAKER_WAIT_MS)):
                # a partial fill needs its stop now, an unfilled order has waited long enough: cancel the rest,
                # the next pass reads what was filled
                self.api.delete(ORDER, {"symbol": it["symbol"], "clientOrderID": it["cid"]})
                continue
            gone = status in ("CANCELLED", "CANCELED", "EXPIRED", "FAILED") and filled <= 0
            if maker and gone:
                self.stats["makerUnfilled"] = self.stats.get("makerUnfilled", 0) + 1
            missing = "not exist" in str(r.get("msg") or "").lower() or str(r.get("code")) == "80016"
            if filled > 0 and status in ("FILLED", "PARTIALLY_FILLED", "CANCELLED", "CANCELED"):
                if not any(l.cid == it["cid"] for l in list(self.lots.values())):
                    self.log(f"CORE recovered {it['symbol']} {it['side']} q={filled} {it['set_id']}")
                    self._book_lot(key, it, float(o.get("avgPrice") or 0) or it["px"], filled)
                    continue
            elif not (gone or missing or now - it["at"] > 86_400_000):
                continue  # not known yet: ask again
            with self.lock:
                self.pending.pop(key, None)
            self.save_state()

    def _shrink(self, lot: Lot, qty: float) -> None:
        """Part of a lot was closed by hand: keep managing the rest, with a stop
        of its size (the new one goes up before the old one comes off)."""
        old = lot.sl_oid
        lot.qty = qty
        new = self._place_protect(lot, True, lot.stop)
        if not new:
            return  # the old, larger stop stays
        state, px = self._release(lot, "sl")
        if state == "filled":
            lot.sl_oid = new
            self._settle(lot, px, self._filled_reason(lot, "sl"), filled_oid=old)
            return
        if state == "unknown":
            self._cancel(lot.symbol, old)
        lot.sl_oid = new
        if lot.tp_oid and self._release(lot, "tp")[0] == "free":
            lot.tp_oid = ""  # sync() places it again for the new size
        self.save_state()

    def _release(self, lot: Lot, kind: str) -> Tuple[str, float]:
        """Take one resting order of this lot off the book.

        ("free", 0) cancelled or never there, ("filled", price) it already
        closed the lot, ("unknown", 0) cannot tell yet: try again later.
        """
        oid = getattr(lot, f"{kind}_oid")
        if not oid:
            return "free", 0.0
        if self._cancel(lot.symbol, oid):
            setattr(lot, f"{kind}_oid", "")
            return "free", 0.0
        q = self.api.get(ORDER, {"symbol": lot.symbol, "orderId": oid})
        o = (q.get("data") or {}).get("order") or q.get("data") or {}
        status = str(o.get("status") or "").upper()
        if status == "FILLED":
            return "filled", float(o.get("avgPrice") or o.get("stopPrice") or 0) or self.price(lot.symbol)
        # an order the venue does not know is not resting: without this the lot would wait on it for good
        if status in ("CANCELLED", "CANCELED", "EXPIRED", "FAILED") or "order not exist" in str(q.get("msg") or "").lower():
            setattr(lot, f"{kind}_oid", "")
            return "free", 0.0
        return "unknown", 0.0

    def _filled_order(self, lot: Lot) -> Optional[Tuple[str, float]]:
        """("sl" or "tp", fill price) when one of the lot's resting orders has
        filled; reads only, nothing is cancelled."""
        for kind in ("sl", "tp"):
            oid = getattr(lot, f"{kind}_oid")
            if not oid:
                continue
            q = self.api.get(ORDER, {"symbol": lot.symbol, "orderId": oid})
            o = (q.get("data") or {}).get("order") or q.get("data") or {}
            if str(o.get("status") or "").upper() == "FILLED":
                return kind, float(o.get("avgPrice") or o.get("stopPrice") or 0) or self.price(lot.symbol)
        return None

    def _filled_reason(self, lot: Lot, kind: str) -> str:
        return "tp" if kind == "tp" else ("trail" if lot.stop != lot.initial_stop else "sl")

    def order_blocked(self) -> bool:
        """The venue locks the order endpoint for minutes after repeated errors
        (e.g. 20 closes of positions that no longer exist)."""
        return (getattr(self.api, "path_cd", None) or {}).get(ORDER, 0.0) > time.time()

    def _already_gone(self, lot: Lot) -> bool:
        """The last position read, taken after this lot was opened, holds nothing
        on its side: sending a close would only earn an error."""
        return (self._held_at > lot.opened_ms + 5_000 and _now_ms() - self._held_at < 25_000
                and self._held.get((lot.symbol, lot.side), 0.0) <= 0)

    def close_lot(self, lot: Lot, reason: str) -> bool:
        """Close exactly this lot's quantity.

        Its own orders come off first: a market close sent while the stop had
        already filled would sell the quantity of another lot on the same side.
        """
        for kind in ("sl", "tp"):
            state, px = self._release(lot, kind)
            if state == "filled":
                self._settle(lot, px, self._filled_reason(lot, kind), filled_oid=getattr(lot, f"{kind}_oid"))
                return True
            if state == "unknown":
                lot.closing = reason
                return False
        if self._already_gone(lot):
            self._settle(lot, self.price(lot.symbol) or lot.entry, f"{reason}-gone")
            return True
        r = self._order({
            "symbol": lot.symbol, "type": "MARKET", "side": "SELL" if lot.side == "LONG" else "BUY",
            "positionSide": lot.side, "quantity": self.fmt_qty(lot.symbol, lot.qty), "clientOrderID": self._cid("c"),
        }, tries=10)
        if not self.ok(r):
            msg = str(r.get("msg") or "")
            if "position not exist" in msg.lower() or "no position" in msg.lower():
                self._settle(lot, self.price(lot.symbol) or lot.entry, f"{reason}-gone")
                return True
            lot.closing = reason  # retried on the next pass
            self._err(f"close {lot.symbol}", msg)
            return False
        px, _ = self._fill(r, lot.symbol, self.price(lot.symbol) or lot.entry, lot.qty)
        self._settle(lot, px, reason)
        return True

    def _settle(self, lot: Lot, exit_px: float, reason: str, filled_oid: str = "") -> None:
        now = _now_ms()
        d = 1 if lot.side == "LONG" else -1
        gross = (exit_px - lot.entry) / lot.entry * d
        net = gross - self.cfg.cost
        with self.lock:
            if self.lots.pop(lot.id, None) is None:
                return
            if not reason.endswith("gone"):  # no fill price known: not evidence for the loss guard
                self.live_closes.append((now, lot.set_id, lot.symbol, d, net))
            self.rest[(lot.symbol, lot.set_id)] = now + (2 + (lot.pause_won if net > 0 else lot.pause_lost)) * MINUTE
            self._closed_since_eval += 1
            del self.live_closes[:-2000]
            self._block = None
            self.stats["exits"] += 1
        for oid in (lot.sl_oid, lot.tp_oid):
            if oid and oid != filled_oid:
                self._cancel(lot.symbol, oid)
        self.on_close({
            "t": now / 1000, "symbol": lot.symbol, "side": lot.side, "qty": lot.qty, "entry": lot.entry,
            "exit": exit_px, "pnl": net * lot.qty * lot.entry, "pnl_pct": gross, "reason": reason,
            "hold_s": (now - lot.opened_ms) / 1000, "set_id": lot.set_id, "client_id": lot.cid,
            "sl_pct": abs(lot.entry - lot.initial_stop) / lot.entry,
            "tp_pct": abs(lot.tp - lot.entry) / lot.entry if lot.tp else 0.0,
            "pack": "core", "ours": True,
        })
        self.log(f"CORE CLOSE {lot.symbol} {lot.side} {reason} {gross * 100:+.3f}% {lot.set_id}")
        self.save_state()

    # --------------------------------------------------------- management
    def manage(self) -> None:
        """Exit rule on every newly closed candle + time exit. Per lot."""
        now = _now_ms()
        self._each("manage", lambda lot: self._manage_lot(lot, now), list(self.lots.values()))

    def _each(self, what: str, fn: Callable[[Any], Any], items: List[Any]) -> None:
        """Run fn on every item in parallel; one failure never affects the rest."""
        def safe(item: Any) -> None:
            try:
                fn(item)
            except Exception as exc:
                self._err(f"{what} {getattr(item, 'symbol', '')}", exc)

        list(self._orders.map(safe, items))

    def repair(self) -> None:
        """Every pass: retry pending closes and restore any missing stop."""
        now = time.time()
        if now - self._last_repair < 2:
            return
        self._last_repair = now
        todo = [l for l in list(self.lots.values()) if l.closing or not l.sl_oid]
        self._each("repair", self._repair_lot, todo)

    def _repair_lot(self, lot: Lot) -> None:
        if lot.closing:
            if self.close_lot(lot, lot.closing) or lot.sl_oid:
                return
            # still open and its stop already released: protect it until the
            # next attempt
            lot.sl_oid = self._place_protect(lot, True, lot.stop)
            return
        lot.sl_oid = self._place_protect(lot, True, lot.stop)
        if not lot.sl_oid:
            self.close_lot(lot, "no-stop")
        else:
            self.save_state()

    def _manage_lot(self, lot: Lot, now: int) -> None:
        if lot.closing:
            self.close_lot(lot, lot.closing)
            return
        if now >= lot.expires_ms:
            self.close_lot(lot, "time")
            return
        if lot.entry_hour:
            self._manage_hour(lot)
            return
        b = self.bars.get(lot.symbol)
        if b is None:
            return
        d = 1 if lot.side == "LONG" else -1
        start = int(np.searchsorted(b.t, lot.last_bar_ms, side="right"))
        stop, peak = lot.stop, lot.peak
        for i in range(start, len(b)):
            why, stop, peak, lot.anchor = sc.exit_step(d, lot.entry, stop, lot.tp, lot.arm, lot.give, peak,
                                                       float(b.h[i]), float(b.l[i]), lot.ratio, lot.anchor)
            lot.last_bar_ms = int(b.t[i])
            if why:
                # The resting order normally filled already (sync() settles it).
                # If the price gapped past it or it is missing, close now.
                px = self.price(lot.symbol)
                crossed = px > 0 and ((why == "sl" and (px - stop) * d <= 0) or (why == "tp" and (px - lot.tp) * d >= 0))
                if crossed:
                    self.close_lot(lot, why)
                    return
        lot.peak = peak
        px = self.price(lot.symbol)
        if px > 0 and (px - lot.stop) * d <= 0 and not lot.sl_oid:
            self.close_lot(lot, "sl")
            return
        if (stop - lot.stop) * d > lot.entry * 0.0002:
            self._move_stop(lot, stop)

    def _manage_hour(self, lot: Lot) -> None:
        d = 1 if lot.side == "LONG" else -1
        px = self.price(lot.symbol)
        if px > 0 and lot.tp > 0 and (px - lot.tp) * d >= 0:
            self.close_lot(lot, "tp")
            return
        if not lot.trail:
            return
        filled = lot.opened_ms // ch.HOUR_MS - 1 if lot.set_id.endswith("|add") else -1
        stop = self.hour.stop_for(lot.symbol, d, lot.entry, lot.trail, lot.entry_hour, filled)
        if stop is not None and (stop - lot.stop) * d > lot.entry * 0.0002:
            self._move_stop(lot, stop)

    def _move_stop(self, lot: Lot, stop: float) -> None:
        d = 1 if lot.side == "LONG" else -1
        px = self.price(lot.symbol)
        if px > 0 and (px - stop) * d <= 0:
            self.close_lot(lot, "trail")
            return
        old = lot.sl_oid
        new = self._place_protect(lot, True, stop)
        if not new:
            return  # the old stop stays in place
        state, fill = self._release(lot, "sl")  # the old stop
        if state == "filled":
            lot.sl_oid = new  # the lot is gone: _settle removes the new stop
            self._settle(lot, fill, self._filled_reason(lot, "sl"), filled_oid=old)
            return
        if state == "unknown":
            self._cancel(lot.symbol, new)  # keep the old one, move later
            return
        lot.sl_oid, lot.stop = new, stop
        self.save_state()

    def sync(self) -> None:
        """Detect filled stop/target orders and repair missing protection."""
        if not self.lots:
            return
        r = self.api.get(OPEN_ORDERS)
        if not self.ok(r):
            return
        data = r.get("data") or {}
        rows = data.get("orders") if isinstance(data, dict) else data
        live = {str(o.get("orderId") or o.get("orderID")) for o in rows or []}
        self._each("sync", lambda lot: self._sync_lot(lot, live), list(self.lots.values()))
        self.save_state()

    def _sync_lot(self, lot: Lot, live: set) -> None:
        gone = [(k, oid) for k, oid in (("sl", lot.sl_oid), ("tp", lot.tp_oid)) if oid and oid not in live]
        settled = False
        for kind, oid in gone:
            q = self.api.get(ORDER, {"symbol": lot.symbol, "orderId": oid})
            o = (q.get("data") or {}).get("order") or q.get("data") or {}
            status = str(o.get("status") or "").upper()
            if status == "FILLED":
                px = float(o.get("avgPrice") or o.get("stopPrice") or 0) or self.price(lot.symbol)
                reason = "tp" if kind == "tp" else ("trail" if lot.stop != lot.initial_stop else "sl")
                self._settle(lot, px, reason, filled_oid=oid)
                settled = True
                break
            if status in ("CANCELLED", "CANCELED", "EXPIRED", "FAILED"):
                setattr(lot, f"{kind}_oid", "")
        if settled or lot.closing or lot.id not in self.lots:
            return
        if not lot.sl_oid:
            self._repair_lot(lot)
        if lot.id in self.lots and lot.tp > 0 and not lot.tp_oid and not lot.entry_hour:
            lot.tp_oid = self._place_protect(lot, False, lot.tp)

    def scan_foreign(self) -> None:
        r = self.api.get(POSITIONS)
        if not self.ok(r) or not isinstance(r.get("data"), list):
            return
        mine: Dict[Tuple[str, str], float] = {}
        for lot in list(self.lots.values()):
            mine[(lot.symbol, lot.side)] = mine.get((lot.symbol, lot.side), 0.0) + lot.qty
        found = set()
        for p in r["data"]:
            try:
                key = (str(p.get("symbol")), str(p.get("positionSide") or "").upper())
                amt = abs(float(p.get("positionAmt") or 0))
            except Exception:
                continue
            if amt > mine.get(key, 0.0) * 1.001 + 1e-9:
                found.add(key)
        self.foreign = found
        self.stats["foreign"] = len(found)
        held = {(str(p.get("symbol")), str(p.get("positionSide") or "").upper()): abs(float(p.get("positionAmt") or 0))
                for p in r["data"]}
        self._held, self._held_at = held, _now_ms()
        self._drop_missing(mine, held)

    def _drop_missing(self, mine: Dict[Tuple[str, str], float], held: Dict[Tuple[str, str], float]) -> None:
        """Lots whose quantity is gone from the exchange (closed by hand,
        liquidated) are settled after two reads in a row, newest first."""
        now = _now_ms()
        short = {}
        for key, qty in mine.items():
            have = held.get(key, 0.0)
            if have >= qty * 0.999:
                continue
            short[key] = self._short.get(key, 0) + 1
            if short[key] < 2:
                continue
            rows = sorted((l for l in list(self.lots.values()) if (l.symbol, l.side) == key), key=lambda l: -l.opened_ms)
            # first the lots whose own order filled: they are what is missing, and
            # the others keep their stops
            for lot in rows:
                got = self._filled_order(lot)
                if got:
                    self._settle(lot, got[1], self._filled_reason(lot, got[0]), filled_oid=getattr(lot, f"{got[0]}_oid"))
                    qty -= lot.qty
            for lot in (l for l in rows if l.id in self.lots):
                if qty <= have * 1.001:
                    break
                if now - lot.opened_ms < 15_000:
                    continue
                left = lot.qty - (qty - have)
                if have > 0 and left > lot.qty * 0.001 and float(self.fmt_qty(lot.symbol, left)) > 0:
                    self.log(f"CORE {lot.symbol} {lot.side} partly closed outside: {lot.qty} -> {left:.8g}")
                    self._shrink(lot, float(self.fmt_qty(lot.symbol, left)))
                    qty = have
                    continue
                state, px = "free", 0.0
                for kind in ("sl", "tp"):
                    state, px = self._release(lot, kind)
                    if state == "filled":
                        self._settle(lot, px, self._filled_reason(lot, kind), filled_oid=getattr(lot, f"{kind}_oid"))
                        break
                    if state == "unknown":
                        break
                if state == "free":
                    self._settle(lot, self.price(lot.symbol) or lot.entry, "gone")
                if lot.id not in self.lots:
                    qty -= lot.qty
        self._short = short

    # ------------------------------------------------------------ entries
    def enter(self) -> None:
        if not self.result or not self.result.valid:
            return
        cands = ce.candidates(self.bars, self.result.valid, self.cfg, _now_ms())
        self.stats["candidates"] = len(cands)
        held = {(l.symbol, l.set_id) for l in list(self.lots.values())}
        open_n = Counter(l.set_id for l in list(self.lots.values()))
        since: Dict[str, List[Tuple[int, float]]] = {}
        for t, sid, _, _, net in list(self.live_closes):
            since.setdefault(sid, []).append((t, net))
        axis: Counter = Counter()
        todo = []
        for c in cands:  # best score first
            key = (c.symbol, c.set.id)
            if key in held or self.last_signal_bar.get(key) == c.bar_ms or _now_ms() < self.rest.get(key, 0):
                continue
            self.last_signal_bar[key] = c.bar_ms
            if time.time() < self.cool.get(c.symbol, 0):
                continue
            if (c.symbol, "LONG" if c.dir > 0 else "SHORT") in self.foreign:
                continue
            # the Set's tape from the evaluation, then what it closed live since
            tape = c.set.tape
            last = tape[-1][0] if tape else 0
            nets = [x[3] for x in tape] + [net for t, net in since.get(c.set.id, []) if t > last]
            why = ce.axis_block(self.cfg, nets, open_n[c.set.id])
            if not why:
                lanes_open = ce.exec_open(self.cfg, nets)
                if not lanes_open:
                    why = "exec-end"
                else:
                    self._lane_volume[(c.symbol, c.set.id)] = min(lanes_open, self.cfg.exec_volume_max)
            if not why and self.cfg.block_min_gate and self.block().level(c.set, c.symbol, c.dir)[0] < self.cfg.block_min_gate:
                why = "block"
            if why:
                axis[why] += 1
                continue
            open_n[c.set.id] += 1
            held.add(key)
            todo.append(c)
        self.stats["axisHeld"] = dict(axis)
        todo = todo[: self.room()]  # best score first, only what can be protected
        self.block()  # build the shared relation tapes once, before the workers
        self._each("open", self.open_lot, todo)

    def enter_lane(self, allow: bool) -> None:
        """Lane book entries; their lots trail on the lane runner's candles."""
        due = self.lane.tick(_now_ms())
        if due is None:
            return
        mine = [l for l in list(self.lots.values()) if l.set_id.startswith(cl.PREFIX)]
        # their candles keep coming even when a coin leaves the lane list
        self.lane.extra = {l.symbol for l in mine}
        for l in mine:
            if l.symbol in self.lane.bars:
                self.bars[l.symbol] = self.lane.bars[l.symbol]
        if mine:
            self.manage()
        paused = self.lane.paused(self.live_closes, _now_ms())
        self.lane.stats["paused"] = sorted(paused)
        due = [c for c in due if cl.group_of(c.set.id) not in paused]
        if not (allow and due):
            return
        held = {(l.symbol, l.set_id) for l in mine}
        todo = [c for c in due if (c.symbol, c.set.id) not in held and time.time() >= self.cool.get(c.symbol, 0)
                and (c.symbol, "LONG" if c.dir > 0 else "SHORT") not in self.foreign]
        # Sets stack on a coin, up to the limit; the rest of the room goes to
        # other coins
        stack: Dict[Tuple[str, str], int] = {}
        for l in mine:
            stack[(l.symbol, l.side)] = stack.get((l.symbol, l.side), 0) + 1
        spread = []
        open_n = Counter(l.set_id for l in mine)  # Axis: positions of one Set across coins
        stopped: Counter = Counter()
        for c in todo:
            k = (c.symbol, "LONG" if c.dir > 0 else "SHORT")
            if self.lane.max_stack and stack.get(k, 0) >= self.lane.max_stack:
                continue
            nets = self.lane.nets.get((c.symbol, c.set.id))
            why = ce.axis_block(self.cfg, nets, open_n[c.set.id]) if nets is not None else ""
            if why:
                stopped[why] += 1
                continue
            open_n[c.set.id] += 1
            stack[k] = stack.get(k, 0) + 1
            spread.append(c)
            if c.symbol in self.lane.bars:
                self.bars[c.symbol] = self.lane.bars[c.symbol]
        todo = spread[: self.room()]
        self.log(f"LANE entries: {len(todo)} due ({len(mine)} open)"
                 + (f", Axis held {dict(stopped)}" if stopped else ""))
        self._each("open", self.open_lot, todo)

    def enter_hour(self, allow: bool) -> None:
        if self.hour.enabled or any(l.entry_hour for l in list(self.lots.values())):
            self.hour.refresh_prices(max_age=5.0)
        due = self.hour.tick(list(self.symbols_fn()), _now_ms())
        if self.hour.book is not None:
            self._each("manage", self._manage_hour, [l for l in list(self.lots.values()) if l.entry_hour])
        if not (allow and due):
            return
        todo = [x for x in due if (x[0].symbol, "LONG" if x[0].dir > 0 else "SHORT") not in self.foreign
                and time.time() >= self.cool.get(x[0].symbol, 0)]
        held = sum(1 for l in list(self.lots.values()) if l.entry_hour)
        free = max(0, self.hour.limit("maxPositions", 100) - held)
        todo = sorted(todo, key=lambda x: -x[0].set.score)[: min(self.room(), free)]  # most agreeing paths first
        self.log(f"HOUR entries: {len(todo)} lots ({held} open)")
        self._each("open", lambda x: self.open_lot(*x), todo)

    # --------------------------------------------------------------- loop
    def step(self, allow_entries: bool = True) -> None:
        """One pass; call it about every second from a single thread."""
        now = _now_ms()
        minute = now // MINUTE
        resting = any(it.get("maker") for it in list(self.pending.values()))
        if self.pending and time.time() - self._last_recover >= (2 if resting else 5):
            self._last_recover = time.time()
            self.recover()
        if time.time() - self._last_positions >= 20:
            self._last_positions = time.time()
            self.scan_foreign()
        # lane lots trail on the lane runner's candles, not on the minute Sets'
        minute_work = self.minute_on or any(not l.entry_hour and not l.set_id.startswith(cl.PREFIX)
                                            for l in list(self.lots.values()))
        self.enter_lane(allow_entries)
        if time.time() - self._last_hour_check >= 5:
            self._last_hour_check = time.time()
            self.enter_hour(allow_entries)
        if not minute_work:
            self.manage()  # time exits of the hourly lots
        if minute_work and minute != self._last_minute and now % MINUTE >= 1500 and self._refresh is None:
            self._last_minute = minute
            self._refresh = self._candles.submit(self.refresh_bars)
        if self._refresh is not None and self._refresh.done():
            done, self._refresh = self._refresh, None
            if done.exception() is not None:
                self._err("candles", done.exception())
            self.manage()
            if allow_entries and self.minute_on:
                self.enter()
            if len(self.last_signal_bar) > 4000:
                self.last_signal_bar = {k: v for k, v in self.last_signal_bar.items() if v > now - 120 * MINUTE}
        if self.minute_on:
            self.evaluate_tick()
        self.repair()
        if time.time() - self._last_sync >= 5:
            self._last_sync = time.time()
            self.sync()

    def close(self) -> None:
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
        self._io.shutdown(wait=False)
        self._orders.shutdown(wait=True)
        self._candles.shutdown(wait=False, cancel_futures=True)

    def snapshot(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "enabled": self.cfg.enabled, "stats": dict(self.stats), "lots": [asdict(l) for l in list(self.lots.values())[:200]],
            "openLots": len(self.lots), "symbols": len(self.bars),
            "config": {"lanes": list(self.cfg.lanes), "windows": [list(w) for w in self.cfg.windows],
                       "longHours": self.cfg.long_hours, "ranges": [list(r) for r in self.cfg.ranges],
                       "subShare": self.cfg.sub_share, "minGreen": self.cfg.min_green,
                       "baseCloses": self.cfg.base_closes, "minStep": self.cfg.min_step,
                       "topPerRange": self.cfg.top_per_range,
                       "refreshS": self.cfg.refresh_s, "historyMin": self.cfg.history_min,
                       "blockRatio": self.cfg.block_ratio, "blockMinLevel": self.cfg.block_min_level},
            "eval": ce.summary(self.result) if self.result and self.minute_on else None,
            "minuteSets": self.minute_on,
            "hourSets": self.hour.snapshot(),
            "laneBook": {"enabled": self.lane.enabled, **self.lane.stats},
        }
        closes = self.live_closes
        nets = [x[4] for x in closes]
        gp = sum(x for x in nets if x > 0)
        gl = -sum(x for x in nets if x < 0)
        out["live"] = {"n": len(nets), "netPct": round(sum(nets) * 100, 4),
                       "pf": round(gp / gl, 3) if gl > 0 else (99.0 if gp > 0 else 0.0),
                       "wr": round(sum(1 for x in nets if x > 0) / len(nets) * 100, 1) if nets else 0.0}
        return out
