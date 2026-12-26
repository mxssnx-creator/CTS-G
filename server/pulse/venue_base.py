#!/usr/bin/env python3
"""What the Pionex and OrangeX clients share. The live trader speaks BingX (paths, symbols such as BTC-USDT, order bodies, answers); a client here takes those calls and answers in that shape, so
nothing in the trader's order logic differs by venue. A venue class supplies the reads and writes marked "venue:" below.

Rules every client keeps:
- Writes come first. Public reads leave a reserve of the request budget to orders, stops and cancels, and one answer about the account serves everyone who asks within a second or two.
- A create whose answer is not certain is looked up by its client id and never sent twice; if it cannot be found it stays "unknown" (code -1), which the trader reconciles by itself.
- Candles come from the real BingX market, where the Sets were measured, for every coin that trades there at the same price (within 3 %); only the others are read from the venue.
- The position mode is read, never switched."""
from __future__ import annotations

import concurrent.futures
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from bingx_fast import ErrorLog, dumps, loads
from bybit_fast import P_ALL, P_BAL2, P_BAL3, P_CONTRACTS, P_DEPTH, P_DUAL, P_FILLS, P_INCOME, P_KL2, P_KL3, P_LEV, P_MARGIN, P_OPEN, P_ORDER, P_POS, P_REPLACE, P_TICK, decimals, fmt_dec, fnum, on_step
from bybit_limits import WORDS

try:
    import websocket as _ws
except Exception:
    _ws = None

P_FEE = "/openApi/swap/v2/user/commissionRate"
STOPS = ("STOP_MARKET", "STOP", "TRIGGER_MARKET")
TARGETS = ("TAKE_PROFIT_MARKET", "TAKE_PROFIT", "TP_MARKET")
GATED = (P_ORDER, P_OPEN, P_LEV, P_ALL)          # the paths the trader watches in path_cd
SAME_COIN = 0.03                                  # a coin whose price differs more from BingX's is another coin under the same name
BREAKER_FAILS, BREAKER_S = 6, 15.0
NOT_FOUND = {"code": 109421, "msg": "order not exist"}

Reply = Dict[str, Any]
Transport = Callable[[str, str, Dict[str, str], Optional[bytes]], Tuple[int, Dict[str, str], bytes]]


def urllib_transport(method: str, url: str, headers: Dict[str, str], body: Optional[bytes]) -> Tuple[int, Dict[str, str], bytes]:
    req = urllib.request.Request(url, method=method, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read()


class Gate:
    """A request budget in the venue's weight units. A write takes its weight at once, if need be on credit, and waits until it is earned; a public read waits until `keep` stays free beside it."""

    def __init__(self, rate: float, burst: float, keep: float, clock: Callable[[], float], sleep: Callable[[float], None]) -> None:
        self.rate, self.burst, self.keep, self.clock, self.sleep = rate, burst, keep, clock, sleep
        self.tokens, self.at, self.until = burst, clock(), 0.0
        self.lock = threading.Lock()

    def _fill(self) -> None:
        now = self.clock()
        self.tokens, self.at = min(self.burst, self.tokens + max(0.0, now - self.at) * self.rate), now

    def take(self, weight: float, first: bool) -> Optional[float]:
        """Seconds waited; None while the venue holds us off."""
        waited = 0.0
        while True:
            with self.lock:
                if self.clock() < self.until:
                    return None
                self._fill()
                short = weight + (0.0 if first else self.keep) - self.tokens
                if short <= 1e-9 or first:
                    self.tokens -= weight
            wait = max(0.0, short) / self.rate
            if wait > 0:
                self.sleep(wait)
                waited += wait
            if first or short <= 1e-9:
                return waited


class SocketHub:
    """Public price stream with the surface of bingx_fast.PriceHub. `subscribe(symbols, on)` gives the messages to send, `read(message)` the (symbol, price, change or None) rows in one, and
    `answer(message)` a reply the venue asks for (a ping)."""

    def __init__(self, url: str, on_px: Callable, err: ErrorLog, subscribe: Callable, read: Callable, answer: Callable, pace: float, ping: Any = None, per: int = 100) -> None:
        self.per = per                              # symbols one connection may carry
        self.url, self.on_px, self.err, self.subscribe, self.read, self.answer, self.pace, self.ping = url, on_px, err, subscribe, read, answer, pace, ping
        self.symbols: List[str] = []
        self.stop = self.ok = False
        self.last_msg, self.n = 0.0, 0
        self.live: Dict[int, bool] = {}
        self.threads: Dict[int, threading.Thread] = {}

    def start(self, symbols: List[str]) -> None:
        self.symbols, self.stop = list(symbols), False
        if _ws is None:
            self.err.write("ws", msg="websocket-client missing")
            return
        for i in range((len(set(symbols)) + self.per - 1) // self.per):
            if i not in self.threads or not self.threads[i].is_alive():
                self.threads[i] = threading.Thread(target=self._run, args=(i,), name=f"venue-ws{i}", daemon=True)
                self.threads[i].start()

    def set_symbols(self, symbols: List[str]) -> None:
        self.symbols = list(symbols)
        if self.threads and not self.stop:
            self.start(symbols)

    def shard(self, i: int) -> set:
        return set(sorted(set(self.symbols))[i * self.per:(i + 1) * self.per])

    def _state(self, i: int, up: bool) -> None:
        self.live[i] = up
        self.ok = any(self.live.values())

    def _run(self, i: int) -> None:
        while not self.stop and (self.shard(i) or i == 0):
            try:
                self._session(i)
            except Exception as e:
                self.err.write("ws-session", msg=str(e)[:240])
            self._state(i, False)
            time.sleep(1.2)

    def _session(self, i: int) -> None:
        ws = _ws.create_connection(self.url, timeout=8, enable_multithread=True)
        have: set = set()
        queue: List[Any] = []
        sent = heard = pinged = time.time()
        self._state(i, True)
        try:
            while not self.stop:
                want, now = self.shard(i), time.time()
                if not want and i:
                    return
                if want != have:
                    queue += self.subscribe(sorted(have - want), False) + self.subscribe(sorted(want - have), True)
                    have = want
                if queue and now - sent >= self.pace:
                    ws.send(dumps(queue.pop(0)))
                    sent = now
                if self.ping is not None and now - pinged >= 15.0:
                    ws.send(dumps(self.ping))
                    pinged = now
                ws.settimeout(max(0.05, self.pace) if queue else 5.0)
                try:
                    raw = ws.recv()
                except _ws.WebSocketTimeoutException:
                    if now - heard > 45.0:
                        raise ConnectionError("no message for 45 s")
                    continue
                if not raw:
                    break
                self.last_msg = heard = time.time()
                try:
                    msg = loads(raw)
                except Exception:
                    continue
                reply = self.answer(msg)
                if reply is not None:
                    ws.send(dumps(reply))
                for row in self.read(msg):
                    self.n += 1
                    self.on_px(*row)
        finally:
            ws.close()


class VenueClient:
    commission_scope = "symbol"
    name = "venue"
    cancel_replace_ok = True
    TRAIL_BATCH = 5                 # stops moved together: each its own request here, sent side by side
    ENTRY_BATCH = 5                 # orders of one candle opened side by side
    RATE = (10.0, 20.0, 5.0)        # weight a second, burst, what public reads leave free
    BAN_S = 60.0

    def __init__(self, key: str, secret: str, err: ErrorLog, base: str, transport: Optional[Transport] = None, sleep: Optional[Callable[[float], None]] = None,
                 clock: Optional[Callable[[], float]] = None, market: Optional[Callable] = None) -> None:
        self.key, self.secret, self.err, self.base = key, secret, err, base.rstrip("/")
        self.transport, self.sleep, self.clock = transport or urllib_transport, sleep or time.sleep, clock or time.time
        self.gate = Gate(*self.RATE, self.clock, self.sleep)
        self.buckets = {"all": self.gate}
        self.path_cd: Dict[str, float] = {}
        self.px: Dict[str, float] = {}
        self.chg: Dict[str, float] = {}
        self.on_event = self.bridge = None
        self.stats = {"rest": 0, "ws": 0, "wait": 0.0, "rl": 0, "err": 0, "asyncN": 0, "asyncP50": 0.0, "breaker": 0}
        self.inst: Dict[str, Dict[str, Any]] = {}
        self._inst_at = -1e9
        self._market = market
        self._abroad: Tuple[float, set] = (-1e9, set())
        self._cache: Dict[str, Tuple[float, Reply]] = {}
        self._cache_locks: Dict[str, threading.Lock] = {}
        self._written = 0
        self._lock, self._inst_lock, self._abroad_lock = threading.Lock(), threading.Lock(), threading.Lock()
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=6, thread_name_prefix="venue")
        self._fails, self._fail_at, self.breaker_until = 0, 0.0, 0.0
        self._leverage: Dict[str, Tuple[float, int]] = {}
        self.hub = self._hub()

    # -- venue: what a subclass supplies -------------------------------------------------------------------------------

    def _hub(self) -> Any: raise NotImplementedError
    def _instruments(self) -> List[Dict[str, Any]]: raise NotImplementedError       # contract rows (symbol, min_qty, step, qty_step, tick, qprec, pprec, min_usdt, max_lev, maker, taker)
    def _tickers(self) -> Reply: raise NotImplementedError                          # every symbol
    def _ticker(self, symbol: str) -> Reply: raise NotImplementedError              # one symbol with its best bid and ask
    def _depth(self, symbol: str, limit: int) -> Reply: raise NotImplementedError
    def _own_klines(self, extra: Dict[str, Any]) -> Reply: raise NotImplementedError
    def _account(self) -> Reply: raise NotImplementedError                          # {"code": 0, "balance": {...}, "positions": [...]}
    def _open(self) -> Reply: raise NotImplementedError                             # {"code": 0, "data": {"orders": [...]}}
    def _history(self, symbol: str, limit: int, start: int) -> Reply: raise NotImplementedError
    def _find(self, symbol: str, oid: str, cid: str) -> Reply: raise NotImplementedError      # one order with its fill; NOT_FOUND when the venue does not know it
    def _settled(self, symbol: str, oid: str, qty: str) -> Reply:                             # the market order just placed
        return self._find(symbol, oid, "")
    def _send_order(self, body: Dict[str, Any]) -> Reply: raise NotImplementedError           # {"code": 0, "id": order id}
    def _cancel(self, symbol: str, oid: str, cid: str) -> Reply: raise NotImplementedError
    def _move(self, symbol: str, oid: str, price: str, qty: str) -> Reply: raise NotImplementedError
    def _dual(self) -> Reply: raise NotImplementedError
    def _lev_get(self, symbol: str) -> Reply: raise NotImplementedError
    def _lev_set(self, symbol: str, side: str, leverage: int) -> Reply: raise NotImplementedError
    def _cross(self, symbol: str) -> Reply: raise NotImplementedError

    # -- answers -------------------------------------------------------------------------------------------------------

    def cooled(self, why: str = "") -> Reply:
        return {"code": 101209, "msg": f"cooling {why}".strip(), "error": True, "cooled": True}

    def refused(self, cls: str, code: Any, msg: str) -> Reply:
        """A definite refusal in the words the trader reads, the venue's own text after them."""
        self.err.write("api", code=code, msg=str(msg)[:200], cls=cls)
        text = f"{WORDS.get(cls, '')} ({self.name} {code}) {msg}".strip()[:260]
        return {"code": 109421 if cls == "not-found" else 80001, "msg": text, "cls": cls}

    def unknown(self, msg: Any) -> Reply:
        """No certain answer: a write may have arrived."""
        now = self.clock()
        self.stats["err"] += 1
        self._fails = 1 if now - self._fail_at > 30.0 else self._fails + 1
        self._fail_at = now
        if self._fails >= BREAKER_FAILS and now >= self.breaker_until:
            self.breaker_until = now + BREAKER_S
            self.stats["breaker"] += 1
        self.err.write("http", msg=str(msg)[:220])
        return {"code": -1, "msg": str(msg)[:300], "error": True, "cls": "transient"}

    def limited(self, code: Any, msg: str) -> Reply:
        self.gate.until = self.clock() + self.BAN_S
        for path in GATED:
            self.path_cd[path] = self.gate.until
        self.stats["rl"] += 1
        self.err.write("rate-limit", code=code, msg=str(msg)[:160], wait=self.BAN_S)
        return {"code": 100410, "msg": f"rate limit ({self.name} {code}): nothing is sent for {self.BAN_S:.0f} s", "cls": "rate"}

    def http(self, method: str, url: str, headers: Dict[str, str], body: Optional[bytes], weight: float, first: bool) -> Tuple[Optional[Dict[str, Any]], Reply]:
        """(decoded answer, {}) or (None, the failure)."""
        waited = self.gate.take(weight, first)
        if waited is None:
            return None, self.cooled("rate limit")
        self.stats["wait"] += waited
        self.stats["rest"] += 1
        try:
            status, _h, raw = self.transport(method, url, {"User-Agent": "cts-g/1.0", "Accept": "application/json", **headers}, body)
        except Exception as e:
            return None, self.unknown(e)
        if status == 429:
            return None, self.limited(status, "too many requests")
        try:
            data = loads(raw)
        except Exception:
            data = None
        if not isinstance(data, dict):
            return None, self.unknown(f"HTTP {status}: {raw[:120]!r}")
        if status >= 500:
            return None, self.unknown(f"HTTP {status}")
        return data, {}

    # -- shared reads --------------------------------------------------------------------------------------------------

    def shared(self, key: str, age: float, read: Callable[[], Reply]) -> Reply:
        """One request for everybody who asks within `age` seconds. A write makes every kept answer old, also one that was on its way meanwhile."""
        with self._lock:
            lock = self._cache_locks.setdefault(key, threading.Lock())
        with lock:
            hit = self._cache.get(key)
            if hit and self.clock() - hit[0] < age:
                return hit[1]
            before = self._written
            reply = read()
            if reply.get("code") == 0 and before == self._written:
                self._cache[key] = (self.clock(), reply)
            return reply

    def wrote(self) -> None:
        self._written += 1
        self._fails, self.breaker_until = 0, 0.0
        for key in ("account", "open", "triggers"):
            self._cache.pop(key, None)

    def load_instruments(self) -> Dict[str, Dict[str, Any]]:
        if self.clock() - self._inst_at > 3600:
            with self._inst_lock:
                if self.clock() - self._inst_at > 3600:
                    self._inst_at = self.clock() - 3570.0                    # if it fails: again in half a minute, with the rows known so far
                    try:
                        rows = {c["symbol"]: c for c in self._instruments()}
                    except Exception as e:
                        rows = {}
                        self.err.write("contracts", msg=str(e)[:200])
                    if rows:
                        self.inst, self._inst_at = rows, self.clock()
        return self.inst

    def step_qty(self, symbol: str, q: Any) -> str:
        return on_step(q, self.load_instruments().get(symbol, {}).get("qty_step", "0"))

    def tick_px(self, symbol: str, p: Any) -> str:
        return on_step(p, self.load_instruments().get(symbol, {}).get("tick", "0"))

    # -- candles -------------------------------------------------------------------------------------------------------

    def _fetch_abroad(self, batch: List[Tuple[str, Dict[str, Any]]]) -> List[Tuple[str, Dict[str, Any], Reply]]:
        if self._market is None:
            from hour_live import market_fetch
            self._market = market_fetch
        return self._market(batch)

    def same_abroad(self, symbol: str) -> bool:
        """The coin trades on BingX too, at the same price (read once an hour, both venues at the same moment)."""
        if self.clock() - self._abroad[0] > 3600.0:
            with self._abroad_lock:
                if self.clock() - self._abroad[0] > 3600.0:
                    self._abroad = (self.clock() - 3540.0, self._abroad[1])  # if it fails: again in a minute, with the coins known so far
                    ours, theirs = self.shared("tickers", 5.0, self._tickers), self._fetch_abroad([(P_TICK, {})])[0][2]
                    if theirs.get("code") == 0 and ours.get("code") == 0:
                        there = {r.get("symbol"): fnum(r.get("lastPrice")) for r in theirs.get("data") or []}
                        coins = {r["symbol"] for r in ours["data"] if fnum(r["lastPrice"]) > 0 and abs(there.get(r["symbol"], 0.0) / fnum(r["lastPrice"]) - 1.0) <= SAME_COIN}
                        self._abroad = (self.clock(), coins)
        return symbol in self._abroad[1]

    def gather_public(self, reqs: List[Tuple[str, Dict[str, Any]]], timeout: float = 4.2) -> List[Tuple[str, Dict[str, Any], Reply]]:
        reqs = list(reqs)
        out: List[Any] = [None] * len(reqs)
        abroad = [i for i, (p, e) in enumerate(reqs) if p in (P_KL2, P_KL3) and self.same_abroad(str(e.get("symbol")))]
        futures = [(i, self._pool.submit(self.public, *r)) for i, r in enumerate(reqs) if i not in set(abroad)]
        for i, row in zip(abroad, self._fetch_abroad([reqs[i] for i in abroad]) if abroad else ()):
            out[i] = row
        end = time.monotonic() + max(0.5, timeout) + 5.0
        for i, f in futures:
            try:
                reply = f.result(timeout=max(0.05, end - time.monotonic()))
            except Exception as e:
                reply = {"error": True, "msg": f"gather: {str(e)[:80]}"}
            out[i] = (*reqs[i], reply)
        return out

    def public(self, path: str, extra: Optional[Dict[str, Any]] = None) -> Reply:
        extra = dict(extra or {})
        symbol = str(extra.get("symbol") or "")
        if path in (P_KL2, P_KL3):
            return self._fetch_abroad([(path, extra)])[0][2] if self.same_abroad(symbol) else self._own_klines(extra)
        if path == P_TICK:
            return self._ticker(symbol) if symbol else self.shared("tickers", 1.5, self._tickers)
        if path == P_DEPTH:
            return self._depth(symbol, int(fnum(extra.get("limit"), 100)))
        if path == P_CONTRACTS:
            return {"code": 0, "data": list(self.load_instruments().values())}
        return {"code": -1, "msg": f"{self.name}: unsupported public call {path}", "error": True}

    def reserve_public(self, path: str) -> Optional[float]:
        return None if self.clock() < self.gate.until else 0.0

    # -- orders --------------------------------------------------------------------------------------------------------

    @staticmethod
    def closes(body: Dict[str, Any]) -> bool:
        return (str(body.get("side")).upper() == "SELL") == (str(body.get("positionSide")).upper() == "LONG")

    def order(self, body: Dict[str, Any]) -> Reply:
        """Place one order. A market order comes back with its fill, price and fee as far as the venue names them already."""
        body = {**body, "type": str(body.get("type") or "MARKET").upper(), "clientOrderID": str(body.get("clientOrderID") or body.get("clientOrderId") or "")}
        symbol, cid, working = str(body.get("symbol") or ""), body["clientOrderID"], str(body.get("type")).upper() in STOPS + TARGETS
        if not working and not self.closes(body) and self.clock() < self.breaker_until:
            return self.cooled("circuit breaker")
        if fnum(body.get("quantity")) <= 0 and (working or self.closes(body)):
            held = self._positions()
            rows = [p for p in held.get("data") or [] if p["symbol"] == symbol and p["positionSide"] == str(body.get("positionSide")).upper()]
            if held.get("code") != 0:
                return held
            if not rows:
                return self.refused("flat", "-", "no such position")
            body["quantity"] = rows[0]["availableAmt"]
        body["quantity"] = self.step_qty(symbol, body.get("quantity"))
        if fnum(body["quantity"]) <= 0:
            return self.refused("qty-filter", "-", "quantity under one step")
        reply = self._send_order(body)
        if reply.get("cooled"):
            return reply
        oid = str(reply.get("id") or "")
        if reply.get("code") != 0:
            if not cid or reply.get("cls") not in ("transient", "duplicate"):
                return reply
            for wait in (0.3, 1.0):                                        # it may have arrived: asked for by its client id, never sent again
                self.sleep(wait)
                found = self._find(symbol, "", cid)
                if found.get("code") == 0:
                    oid = found["data"]["order"]["orderId"]
                    break
            if not oid:
                return reply
        self.wrote()
        row = {"symbol": symbol, "orderId": oid, "clientOrderID": cid, "type": str(body.get("type")).upper(), "side": str(body.get("side")).upper(), "positionSide": str(body.get("positionSide")).upper(),
               "origQty": body["quantity"], "quantity": body["quantity"], "stopPrice": str(body.get("stopPrice") or "")}
        if not working:
            for wait in (0.0, 0.25, 0.6):
                if wait:
                    self.sleep(wait)
                seen = self._settled(symbol, oid, body["quantity"])
                if seen.get("code") == 0 and seen["data"]["order"]["status"] in ("FILLED", "CANCELED", "REJECTED"):
                    row.update(seen["data"]["order"])
                    break
            self.wrote()                                                   # an account read between the order and its fill is old
        return {"code": 0, "data": {"order": row, "orderId": oid}}

    def batch_place(self, orders: List[Dict[str, Any]]) -> Reply:
        """The orders side by side, one answer row each. An order whose fate is unknown has neither an id nor a code: the trader asks for it by its client id."""
        replies = list(self._pool.map(self.order, orders)) if len(orders) > 1 else [self.order(o) for o in orders]
        rows = []
        for o, r in zip(orders, replies):
            row = {"symbol": str(o.get("symbol") or ""), "clientOrderID": str(o.get("clientOrderID") or ""), "type": str(o.get("type") or ""), "side": str(o.get("side") or ""), "positionSide": str(o.get("positionSide") or "")}
            if r.get("code") == 0:
                row.update({**r["data"]["order"], "code": 0, "msg": ""})
            elif r.get("cooled"):
                row.update({"code": 101209, "msg": "cooling", "cooled": True})
            elif r.get("code") != -1:
                row.update({"code": r["code"], "msg": r["msg"]})
            rows.append(row)
        if rows and all(r.get("cooled") for r in rows):
            return {**self.cooled(), "data": {"orders": rows}}
        return {"code": 0, "data": {"orders": rows}}

    def cancel(self, symbol: str, oid: str, cid: str = "") -> Reply:
        r = self._cancel(symbol, oid, cid)
        if r.get("code") == 0:
            self.wrote()
            return {"code": 0, "data": {"order": {"orderId": oid, "symbol": symbol}}}
        return r

    def batch_cancel(self, symbol: str, order_ids: List[str]) -> set:
        """The ids that are certainly cancelled. One that is not there any more is left out: it may have filled, which the trader checks."""
        ids = [str(x) for x in order_ids]
        return {oid for oid, r in zip(ids, self._pool.map(lambda x: self.cancel(symbol, x), ids)) if r.get("code") == 0}

    def cancel_replace(self, extra: Optional[Dict[str, Any]] = None) -> Reply:
        """Move a stop in place, where the venue can: its id stays."""
        body = dict(extra or {})
        symbol, oid = str(body.get("symbol") or ""), str(body.get("cancelOrderId") or "")
        if not self.cancel_replace_ok:
            return {"code": 100400, "msg": "cancelReplace unsupported on this venue", "error": True, "unsupported": True}
        r = self._move(symbol, oid, self.tick_px(symbol, body.get("stopPrice")), self.step_qty(symbol, body.get("quantity") or 0))
        if r.get("code") != 0:
            return r
        self.wrote()
        return {"code": 0, "data": {"order": {"orderId": oid}, "orderId": oid}}

    # -- the BingX surface ---------------------------------------------------------------------------------------------

    def _positions(self) -> Reply:
        r = self.shared("account", 1.0, self._account)
        return {"code": 0, "data": [dict(p) for p in r["positions"]]} if r.get("code") == 0 else r

    def get(self, path: str, extra: Optional[Dict[str, Any]] = None) -> Reply:
        extra = dict(extra or {})
        symbol = str(extra.get("symbol") or "")
        if path in (P_BAL2, P_BAL3):
            r = self.shared("account", 1.0, self._account)
            return {"code": 0, "data": {"balance": dict(r["balance"])}} if r.get("code") == 0 else r
        if path == P_POS:
            r = self._positions()
            return {"code": 0, "data": [p for p in r["data"] if p["symbol"] == symbol]} if symbol and r.get("code") == 0 else r
        if path == P_OPEN:
            r = self.shared("open", 1.5, self._open)
            rows = [dict(o) for o in r["data"]["orders"] if not symbol or o["symbol"] == symbol] if r.get("code") == 0 else []
            return {"code": 0, "data": {"orders": rows}} if r.get("code") == 0 else r
        if path == P_ORDER:
            return self._find(symbol, str(extra.get("orderId") or ""), str(extra.get("clientOrderID") or extra.get("clientOrderId") or ""))
        if path in (P_ALL, P_FILLS):
            r = self._history(symbol, int(fnum(extra.get("limit") or extra.get("pageSize"), 50)), int(fnum(extra.get("startTime"))))
            return {"code": 0, "data": {"fill_orders": r["data"]["orders"]}} if path == P_FILLS and r.get("code") == 0 else r
        if path == P_LEV:
            return self._lev_get(symbol)
        if path == P_DUAL:
            return self._dual()
        if path == P_FEE:
            c = self.load_instruments().get(symbol) or {}
            if c.get("taker") is not None:
                return {"code": 0, "data": {"commission": {"takerCommissionRate": c["taker"], "makerCommissionRate": c["maker"]}}}
            return {"code": 100400, "msg": f"{self.name} does not publish its fee rate"}
        if path == P_INCOME:                                             # unknown is never taken for a transfer
            return {"code": 100400, "msg": f"{self.name} has no income list"}
        self.err.write("unsupported", method="GET", path=path)
        return {"code": -1, "msg": f"{self.name}: unsupported call {path}", "error": True}

    def post(self, path: str, extra: Optional[Dict[str, Any]] = None) -> Reply:
        extra = dict(extra or {})
        symbol = str(extra.get("symbol") or "")
        if path == P_ORDER:
            return self.order(extra)
        if path == P_REPLACE:
            return self.cancel_replace(extra)
        if path == P_LEV:
            lev = int(fnum(extra.get("leverage"), 1))
            r = self._lev_set(symbol, str(extra.get("side") or "").upper(), lev)
            return {"code": 0, "data": {"leverage": lev}} if r.get("code") == 0 else r
        if path == P_MARGIN:
            r = self._cross(symbol)
            return {"code": 0, "data": {}} if r.get("code") == 0 else r
        self.err.write("unsupported", method="POST", path=path)
        return {"code": -1, "msg": f"{self.name}: unsupported call {path}", "error": True}

    def delete(self, path: str, extra: Optional[Dict[str, Any]] = None) -> Reply:
        extra = dict(extra or {})
        return self.cancel(str(extra.get("symbol") or ""), str(extra.get("orderId") or ""), str(extra.get("clientOrderID") or "")) if path == P_ORDER else {"code": -1, "msg": "unsupported", "error": True}

    # -- stream and state ----------------------------------------------------------------------------------------------

    def start_ws(self, symbols: List[str]) -> None:
        self.hub.start(symbols)

    def _on_px(self, symbol: str, px: float, chg: Optional[float] = None) -> None:
        self.px[symbol] = px
        if chg is not None:
            self.chg[symbol] = chg
        self.stats["ws"] += 1
        if self.on_event:
            try:
                self.on_event("tick")
            except Exception:
                pass

    def snapshot(self) -> Dict[str, Any]:
        age = time.time() - self.hub.last_msg
        return {"rest": self.stats["rest"], "ws": self.stats["ws"], "wsOk": bool(self.hub.ok and age < 8), "wsAgeMs": round(age * 1000) if self.hub.last_msg else None, "rateWaits": round(self.stats["wait"], 3),
                "rateTrips": self.stats["rl"], "httpErr": self.stats["err"], "asyncN": 0, "asyncP50": 0.0, "breakerOpen": self.clock() < self.breaker_until,
                "ipBanSeconds": max(0, round(self.gate.until - self.clock())), "errors": self.err.recent(8), "errorN": self.err.n}


def contract(symbol: str, step: Any, tick: Any, min_qty: Any, min_usdt: Any, max_lev: Any, maker: Any = None, taker: Any = None) -> Dict[str, Any]:
    return {"symbol": symbol, "min_qty": fnum(min_qty), "step": fnum(step) or 1.0, "qty_step": str(step), "tick": str(tick), "qprec": decimals(step), "pprec": decimals(tick),
            "min_usdt": fnum(min_usdt) or 5.0, "max_lev": int(fnum(max_lev)) or 1, "maker": maker, "taker": taker}


def average(fills: Iterable[Tuple[float, float, float]]) -> Tuple[float, float, float]:
    """(quantity, average price, fee) of (quantity, price, fee) rows."""
    fills = list(fills)
    qty = sum(f[0] for f in fills)
    return qty, sum(f[0] * f[1] for f in fills) / qty if qty > 0 else 0.0, sum(f[2] for f in fills)
