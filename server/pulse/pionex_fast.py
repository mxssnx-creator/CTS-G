#!/usr/bin/env python3
"""Pionex USDT perpetuals (Futures API, `/uapi/v1`) with the interface of FastBingX; see venue_base.

BingX call -> Pionex: balance and positions -> account/detail (one answer for both); stops and targets -> trigger orders (weight 1, at most 200 working in the account), moved in place by
modifyTrigger; everything else as named. A trigger order's id is handed to the trader as "T<triggerId>", so it is never mixed up with an order id; once fired it answers with the fill of the order
it sent. Pionex allows 10 weight a second and most calls cost 5, which is why candles come from BingX and account reads are shared. There is no demo host: this client trades real money."""
from __future__ import annotations

import hashlib
import hmac
import json
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from bingx_fast import loads
from venue_base import NOT_FOUND, STOPS, TARGETS, Reply, SocketHub, Transport, VenueClient, average, contract, fmt_dec, fnum, urllib_transport

BASE = "https://api.pionex.com"
WS_URL = "wss://ws.pionex.com/wsPub"
INTERVALS = {"1m": "1M", "5m": "5M", "15m": "15M", "30m": "30M", "1h": "60M", "4h": "4H", "8h": "8H", "12h": "12H", "1d": "1D"}
CLASSES = {"TRADE_OPEN_ORDER_OVER_LIMIT": "cap", "TRADE_DUPLICATE_HANDLE": "duplicate", "TRADE_ORDER_NOT_FOUND": "not-found", "TRADE_TRIGGER_IS_RUNNING": "not-found", "TRADE_SIZE_FILTER_DENIED": "qty-filter",
           "TRADE_AMOUNT_FILTER_DENIED": "qty-filter", "TRADE_PRICE_FILTER_DENIED": "price-filter", "TRADE_INVALID_SYMBOL": "restricted", "TRADE_TYPE_DENIED": "param", "INVALID_TIMESTAMP": "time"}
AUTH = ("APIKEY", "SIGNATURE", "PERMISSION", "IP_NOT")
STATES = {"WAITING": "NEW", "CANCELED": "CANCELED", "REJECTED": "REJECTED"}


def to_bx(s: Any) -> str:
    return str(s or "").removesuffix("_PERP").replace("_", "-")


def to_px(s: Any) -> str:
    return str(s or "").upper().replace("-", "_") + "_PERP"


def is_perp(s: Any) -> bool:
    return str(s or "").endswith("_USDT_PERP")


def classify(code: str, msg: str, trigger: bool) -> str:
    """The trader's class of a Pionex error code; codes the documentation does not list are read by their words."""
    text = f"{code} {msg}".lower()
    if code == "TRADE_INVALID_PRICE":
        return "trigger" if trigger else "price-filter"
    if code in CLASSES:
        return CLASSES[code]
    if any(w in code for w in AUTH):
        return "auth"
    if "not enough" in text or "not_enough" in text or "insufficient" in text or "balance" in text:
        return "insufficient"
    if "position" in text and any(w in text for w in ("not found", "not exist", "not_found", "no position")):
        return "flat"
    return "param"


def contract_rows(symbols: List[Dict[str, Any]], tiers: Dict[str, List[Dict[str, Any]]], want: Optional[set] = None) -> List[Dict[str, Any]]:
    out = []
    for r in symbols:
        name = to_bx(r.get("symbol"))
        if not is_perp(r.get("symbol")) or str(r.get("status") or "TRADING") != "TRADING" or (want is not None and name not in want):
            continue
        most = max((fnum(t.get("maxLeverage")) for t in tiers.get(str(r.get("symbol")), ())), default=0)
        out.append(contract(name, r.get("baseStep") or "1", r.get("quoteStep") or "0.0001", r.get("minSizeMarket") or r.get("baseStep"), r.get("minNotional"), most or 1))
    return out


class FastPionex(VenueClient):
    name = "pionex"
    RATE = (9.0, 24.0, 11.0)

    def __init__(self, key: str, secret: str, err: Any, base: str = BASE, **kw: Any) -> None:
        self.tiers: Dict[str, List[Dict[str, Any]]] = {}
        self._fired: Dict[str, Dict[str, Any]] = {}
        super().__init__(key, secret, err, base, **kw)

    def _hub(self) -> SocketHub:
        def subscribe(symbols: List[str], on: bool) -> List[Any]:
            return [{"op": "SUBSCRIBE" if on else "UNSUBSCRIBE", "topic": "TRADE", "symbol": to_px(s)} for s in symbols]

        def read(m: Any) -> List[Tuple]:
            rows = m.get("data") if isinstance(m, dict) and m.get("topic") == "TRADE" else None
            rows = [r for r in rows or () if fnum(r.get("price")) > 0]
            newest = max(rows, key=lambda r: fnum(r.get("timestamp")), default=None)
            return [(to_bx(m["symbol"]), fnum(newest["price"]), None)] if newest else []

        def answer(m: Any) -> Any:
            return {"op": "PONG", "timestamp": int(self.clock() * 1000)} if isinstance(m, dict) and m.get("op") == "PING" else None

        return SocketHub(WS_URL, self._on_px, self.err, subscribe, read, answer, pace=0.25)

    # -- requests ------------------------------------------------------------------------------------------------------

    def sign(self, method: str, path_url: str, body: str) -> str:
        return hmac.new(self.secret.encode(), f"{method}{path_url}{body}".encode(), hashlib.sha256).hexdigest()

    def call(self, method: str, path: str, params: Optional[Dict[str, Any]] = None, weight: float = 5, signed: bool = True) -> Reply:
        """{"code": 0, "data": ...} or a failure in the trader's words. GET parameters go in the query, a write's in its JSON body; the timestamp is always in the query."""
        params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        query = dict(params) if method == "GET" else {}
        if signed:
            query["timestamp"] = int(self.clock() * 1000)
        path_url = path + ("?" + "&".join(f"{k}={query[k]}" for k in sorted(query)) if query else "")
        body = "" if method == "GET" else json.dumps(params, separators=(",", ":"))
        headers = {"PIONEX-KEY": self.key, "PIONEX-SIGNATURE": self.sign(method, path_url, body)} if signed else {}
        if body:
            headers["Content-Type"] = "application/json"
        data, bad = self.http(method, self.base + path_url, headers, body.encode() if body else None, weight, first=signed)
        if data is None:
            return bad
        if data.get("result") is True:
            return {"code": 0, "data": data.get("data") or {}}
        code, msg = str(data.get("code") or ""), str(data.get("message") or "")
        if "TOO_MANY" in code or "RATE" in code.split("_"):
            return self.limited(code, msg)
        return self.refused(classify(code, msg, "rigger" in path), code or "?", msg)

    # -- market --------------------------------------------------------------------------------------------------------

    def _instruments(self) -> List[Dict[str, Any]]:
        symbols = self.call("GET", "/api/v1/common/symbols", {"type": "PERP"}, signed=False)
        risk = self.call("GET", "/api/v1/common/riskTable", signed=False)
        if symbols.get("code") != 0 or risk.get("code") != 0:
            raise RuntimeError(f"contracts: {symbols.get('msg') or risk.get('msg')}")
        self.tiers = {str(r["symbol"]): r.get("rows") or [] for r in risk["data"].get("symbols") or []}
        return contract_rows(symbols["data"].get("symbols") or [], self.tiers)

    def _tickers(self) -> Reply:
        last = self.call("GET", "/api/v1/market/tickers", {"type": "PERP"}, signed=False)
        book = self.call("GET", "/api/v1/market/bookTickers", {"type": "PERP"}, signed=False)
        if last.get("code") != 0:
            return last
        best = {r["symbol"]: r for r in (book.get("data") or {}).get("tickers") or []}
        rows = []
        for t in last["data"].get("tickers") or []:
            if not is_perp(t.get("symbol")):
                continue
            b, close, start = best.get(t["symbol"], {}), fnum(t.get("close")), fnum(t.get("open"))
            rows.append({"symbol": to_bx(t["symbol"]), "lastPrice": str(t.get("close") or "0"), "markPrice": str(t.get("close") or "0"), "priceChangePercent": str((close / start - 1) * 100 if start > 0 else 0.0),
                         "quoteVolume": str(t.get("amount") or "0"), "volume": str(t.get("volume") or "0"), "highPrice": str(t.get("high") or "0"), "lowPrice": str(t.get("low") or "0"),
                         "bidPrice": str(b.get("bidPrice") or "0"), "askPrice": str(b.get("askPrice") or "0"), "bidQty": str(b.get("bidSize") or "0"), "askQty": str(b.get("askSize") or "0")})
        return {"code": 0, "data": rows}

    def _ticker(self, symbol: str) -> Reply:
        r = self.call("GET", "/api/v1/market/bookTickers", {"symbol": to_px(symbol)}, signed=False)
        rows = (r.get("data") or {}).get("tickers") or []
        if r.get("code") != 0 or not rows:
            return r if r.get("code") != 0 else self.refused("restricted", "-", f"no ticker for {symbol}")
        bid, ask = fnum(rows[0].get("bidPrice")), fnum(rows[0].get("askPrice"))
        px = str(min(max(self.px.get(symbol) or (bid + ask) / 2, bid), ask) if bid > 0 and ask > 0 else self.px.get(symbol) or 0.0)      # the last trade, never outside the book as it is now
        return {"code": 0, "data": {"symbol": symbol, "lastPrice": px, "markPrice": px, "bidPrice": str(bid), "askPrice": str(ask), "bidQty": str(rows[0].get("bidSize")), "askQty": str(rows[0].get("askSize"))}}

    def _depth(self, symbol: str, limit: int) -> Reply:
        return self.call("GET", "/api/v1/market/depth", {"symbol": to_px(symbol), "limit": max(1, min(limit, 100))}, signed=False)

    def _own_klines(self, extra: Dict[str, Any]) -> Reply:
        iv = INTERVALS.get(str(extra.get("interval") or "1m"))
        if not iv:
            return self.refused("param", "-", f"no {extra.get('interval')} candles")
        r = self.call("GET", "/api/v1/market/klines", {"symbol": to_px(extra.get("symbol")), "interval": iv, "endTime": extra.get("endTime"), "limit": max(1, min(500, int(fnum(extra.get("limit"), 200))))}, signed=False)
        return {"code": 0, "data": sorted(r["data"].get("klines") or [], key=lambda k: k["time"])} if r.get("code") == 0 else r

    # -- account -------------------------------------------------------------------------------------------------------

    def _account(self) -> Reply:
        r = self.call("GET", "/uapi/v1/account/detail")
        if r.get("code") != 0:
            return r
        d = r["data"]
        coin = next((b for b in d.get("balances") or [] if b.get("coin") == "USDT"), {})
        wallet, open_pnl = fnum(coin.get("assets")), fnum(coin.get("unrealizedPnL"))
        rows = []
        for p in d.get("positions") or []:
            size, side = fnum(p.get("netSize")), str(p.get("positionSide") or "BOTH").upper()
            if not size or not is_perp(p.get("symbol")):
                continue
            side = side if side in ("LONG", "SHORT") else "LONG" if size > 0 else "SHORT"
            qty = fmt_dec(abs(Decimal(str(p["netSize"]))))
            rows.append({"symbol": to_bx(p["symbol"]), "positionSide": side, "positionAmt": qty if side == "LONG" else "-" + qty, "availableAmt": qty, "avgPrice": str(p.get("avgPrice") or "0"), "entryPrice": str(p.get("avgPrice") or "0"),
                         "leverage": str(p.get("leverage") or "0"), "liquidationPrice": str(p.get("liquidationPrice") or "0"), "markPrice": str(p.get("markPrice") or "0"), "unrealizedProfit": str(p.get("unrealizedPnL") or "0"),
                         "positionId": str(p.get("positionId") or ""), "createTime": int(fnum(p.get("createdTime"))), "updateTime": int(fnum(p.get("updatedTime")))})
        return {"code": 0, "positions": rows, "balance": {"asset": "USDT", "balance": str(wallet), "equity": str(wallet + open_pnl), "availableMargin": str(coin.get("available") or "0"),
                                                          "usedMargin": str(coin.get("totalInitialMargin") or "0"), "unrealizedProfit": str(open_pnl)}}

    def _dual(self) -> Reply:
        r = self.call("GET", "/uapi/v1/account/positionMode")
        if r.get("code") != 0:
            return r
        mode = str(r["data"].get("positionMode") or "")
        return {"code": 0, "data": {"dualSidePosition": {"OPENCLOSE": "true", "BUYSELL": "false"}.get(mode, "")}}

    def _lev_get(self, symbol: str) -> Reply:
        r = self.call("GET", "/uapi/v1/account/leverage", {"symbol": to_px(symbol)})
        if r.get("code") != 0:
            return r
        lev, most = int(fnum(r["data"].get("leverage"))), int((self.load_instruments().get(symbol) or {}).get("max_lev") or 0)
        room = max((fnum(t.get("notionalLimit")) for t in self.tiers.get(to_px(symbol), ()) if fnum(t.get("maxLeverage")) >= lev), default=0.0)
        return {"code": 0, "data": {"maxLongLeverage": most, "maxShortLeverage": most, "longLeverage": lev, "shortLeverage": lev, "maxPositionLongVal": room, "maxPositionShortVal": room}}

    def _lev_set(self, symbol: str, side: str, leverage: int) -> Reply:
        """One leverage for both directions: the trader's second call, for the other side, is already answered."""
        at, was = self._leverage.get(symbol, (-1e9, 0))
        if was == leverage and self.clock() - at < 5.0:
            return {"code": 0}
        r = self.call("POST", "/uapi/v1/account/leverage", {"symbol": to_px(symbol), "leverage": str(leverage)})
        if r.get("code") == 0:
            self._leverage[symbol] = (self.clock(), leverage)
        return r

    def _cross(self, symbol: str) -> Reply:
        return self.call("POST", "/uapi/v1/trade/isolatedMode", {"symbol": to_px(symbol), "isolatedMode": "CROSS"})

    # -- orders --------------------------------------------------------------------------------------------------------

    def _fills(self, symbol: str, oid: Any) -> Tuple[Optional[Reply], Dict[str, Any]]:
        r = self.call("GET", "/uapi/v1/trade/fillsByOrderId", {"symbol": to_px(symbol), "orderId": oid})
        if r.get("code") != 0:
            return r, {}
        qty, price, fee = average((fnum(f.get("size")), fnum(f.get("price")), abs(fnum(f.get("fee")))) for f in r["data"].get("fills") or [])
        return None, {"executedQty": fmt_dec(Decimal(str(round(qty, 12)))), "avgPrice": str(price), "commission": str(fee), "commissionAsset": "USDT"} if qty > 0 else {}

    def _bx_order(self, o: Dict[str, Any]) -> Dict[str, Any]:
        size, filled, amount = fnum(o.get("size")), fnum(o.get("filledSize")), fnum(o.get("filledAmount"))
        done = o.get("status") == "CLOSED"
        status = ("FILLED" if filled > 0 and filled >= size * (1 - 1e-9) else "CANCELED") if done else ("PARTIALLY_FILLED" if filled > 0 else "NEW")
        return {"symbol": to_bx(o.get("symbol")), "orderId": str(o.get("orderId") or ""), "clientOrderID": str(o.get("clientOrderId") or ""), "type": "MARKET" if str(o.get("type")).startswith("MARKET") else "LIMIT",
                "side": str(o.get("side") or ""), "positionSide": str(o.get("positionSide") or ""), "price": str(o.get("price") or ""), "stopPrice": "", "origQty": str(o.get("origSize") or o.get("size") or ""), "quantity": str(o.get("size") or ""),
                "executedQty": str(o.get("filledSize") or "0"), "avgPrice": str(amount / filled if filled > 0 else 0), "status": status, "time": int(fnum(o.get("createTime"))), "updateTime": int(fnum(o.get("updateTime")))}

    def _bx_trigger(self, t: Dict[str, Any]) -> Dict[str, Any]:
        """A trigger order; a fired one with the fill of the order it sent, which is read once."""
        long, falls = t.get("positionSide") == "LONG", t.get("triggerType") == "LESS_EQUAL"
        symbol, tid = to_bx(t.get("symbol")), str(t.get("triggerId") or "")
        row = {"symbol": symbol, "orderId": "T" + tid, "clientOrderID": str(t.get("clientTriggerId") or ""), "type": "STOP_MARKET" if long == falls else "TAKE_PROFIT_MARKET", "side": str(t.get("side") or ""),
               "positionSide": str(t.get("positionSide") or ""), "stopPrice": str(t.get("triggerPrice") or ""), "origQty": str(t.get("size") or ""), "quantity": str(t.get("size") or ""), "executedQty": "0", "avgPrice": "0",
               "status": STATES.get(str(t.get("state")), "TRIGGERED"), "closePosition": "true" if t.get("type") == "CLOSE" else "false", "workingType": "MARK_PRICE" if t.get("triggerPriceType") == "MARKPRICE" else "CONTRACT_PRICE",
               "time": int(fnum(t.get("createdTime"))), "updateTime": int(fnum(t.get("updatedTime")))}
        if t.get("state") == "TRIGGERED" and t.get("orderId"):
            if tid not in self._fired:
                bad, fill = self._fills(symbol, t["orderId"])
                full = fill and fnum(fill["executedQty"]) >= fnum(row["quantity"]) * (1 - 1e-9)
                if fill and not full:                                      # part of it: still working, or cut to what was left of the position
                    sent = self.call("GET", "/uapi/v1/trade/order", {"symbol": to_px(symbol), "orderId": t["orderId"]})
                    full = sent.get("code") == 0 and sent["data"].get("status") == "CLOSED"
                fill = {**fill, "status": "FILLED" if full else "PARTIALLY_FILLED", "fillOrderId": str(t["orderId"])} if fill else {}
                if not full:
                    return {**row, **fill}
                self._fired[tid] = fill
            row.update(self._fired[tid])
        return row

    def _triggers(self) -> Reply:
        """Every trigger order of the account, newest first, in one request of weight 1: the working ones and the last thousand."""
        def read() -> Reply:
            r = self.call("GET", "/uapi/v1/trade/allTriggers", {"triggerFunction": "NORMAL,POSITION", "limit": 1000}, weight=1)
            return {"code": 0, "rows": [t for t in r["data"].get("triggers") or [] if is_perp(t.get("symbol"))]} if r.get("code") == 0 else r
        return self.shared("triggers", 1.0, read)

    def _open(self) -> Reply:
        listed, plain = self._triggers(), self.call("GET", "/uapi/v1/trade/openOrders", {"limit": 500})
        if listed.get("code") != 0 or plain.get("code") != 0:
            return listed if listed.get("code") != 0 else plain
        rows = [self._bx_trigger(t) for t in listed["rows"] if t.get("state") in ("WAITING", "SUBMITTED")]
        return {"code": 0, "data": {"orders": rows + [self._bx_order(o) for o in plain["data"].get("orders") or [] if is_perp(o.get("symbol"))]}}

    def _history(self, symbol: str, limit: int, start: int) -> Reply:
        listed, plain = self._triggers(), self.call("GET", "/uapi/v1/trade/historyOrders", {"symbol": to_px(symbol) if symbol else None, "startTime": start or None, "limit": max(1, min(limit, 200))})
        if listed.get("code") != 0 or plain.get("code") != 0:
            return listed if listed.get("code") != 0 else plain
        done = [t for t in listed["rows"] if t.get("state") != "WAITING" and (not symbol or to_bx(t["symbol"]) == symbol) and fnum(t.get("updatedTime")) >= start]
        orders = {str(o.get("orderId")): self._bx_order(o) for o in plain["data"].get("orders") or [] if is_perp(o.get("symbol"))}
        rows = []
        for t in done[:limit]:
            sent = orders.pop(str(t.get("orderId") or ""), None)
            if sent is None or self.clock() * 1000 - fnum(t.get("updatedTime")) < 600_000:
                if sent is not None or t.get("state") != "TRIGGERED":
                    rows.append(self._bx_trigger(t))                       # with the exact fee, one more request: only for what fired in the last ten minutes
            else:
                rows.append({**self._bx_trigger({**t, "state": "SUBMITTED"}), **{k: sent[k] for k in ("executedQty", "avgPrice", "status")}})
        rows += orders.values()
        return {"code": 0, "data": {"orders": sorted(rows, key=lambda o: -o["updateTime"])[:limit]}}

    def _find(self, symbol: str, oid: str, cid: str) -> Reply:
        if oid.startswith("T") or (not oid and cid):
            listed = self._triggers()
            if listed.get("code") != 0:
                return listed
            t = next((t for t in listed["rows"] if (str(t.get("triggerId")) == oid[1:] if oid else str(t.get("clientTriggerId") or "") == cid)), None)
            if t is None and oid:
                r = self.call("GET", "/uapi/v1/trade/trigger", {"symbol": to_px(symbol), "triggerId": oid[1:]}, weight=1)
                if r.get("code") != 0:
                    return r
                t = r["data"].get("trigger") or r["data"]
            if t is not None:
                return {"code": 0, "data": {"order": self._bx_trigger(t)}} if t.get("triggerId") else dict(NOT_FOUND)
        r = self.call("GET", "/uapi/v1/trade/order", {"symbol": to_px(symbol), "orderId": oid}) if oid else self.call("GET", "/uapi/v1/trade/orderByClientOrderId", {"symbol": to_px(symbol), "clientOrderId": cid})
        if r.get("code") != 0:
            return r
        o = r["data"].get("order") or r["data"]
        if not o.get("orderId"):
            return dict(NOT_FOUND)
        row = self._bx_order(o)
        if row["status"] == "FILLED":
            row.update({k: v for k, v in self._fills(symbol, row["orderId"])[1].items() if k.startswith("commission")})
        return {"code": 0, "data": {"order": row}}

    def _settled(self, symbol: str, oid: str, qty: str) -> Reply:
        bad, fill = self._fills(symbol, oid)                               # price, quantity and fee in one request; the order itself is asked for only when a part is missing
        if fill and fnum(fill["executedQty"]) >= fnum(qty) * (1 - 1e-9):
            return {"code": 0, "data": {"order": {**fill, "status": "FILLED"}}}
        return bad or self._find(symbol, oid, "")

    def _send_order(self, body: Dict[str, Any]) -> Reply:
        symbol, kind, side = str(body["symbol"]), body["type"], str(body["positionSide"]).upper()
        req = {"symbol": to_px(symbol), "side": str(body["side"]).upper(), "positionSide": side, "size": body["quantity"]}
        if kind in STOPS + TARGETS:
            falls = (side == "LONG") == (kind in STOPS)
            r = self.call("POST", "/uapi/v1/trade/trigger", {**req, "clientTriggerId": body["clientOrderID"], "type": "MARKET_QTY", "triggerType": "LESS_EQUAL" if falls else "GREATER_EQUAL",
                          "triggerPriceType": "LASTPRICE" if body.get("workingType") == "CONTRACT_PRICE" else "MARKPRICE", "triggerPrice": self.tick_px(symbol, body.get("stopPrice"))}, weight=1)
            return {"code": 0, "id": f"T{r['data']['triggerId']}" if r["data"].get("triggerId") else ""} if r.get("code") == 0 else r
        limit = {"type": "LIMIT", "price": self.tick_px(symbol, body.get("price"))} if kind == "LIMIT" else {"type": "MARKET_QTY"}
        r = self.call("POST", "/uapi/v1/trade/order", {**req, **limit, "clientOrderId": body["clientOrderID"]})
        return {"code": 0, "id": str(r["data"].get("orderId") or "")} if r.get("code") == 0 else r

    def _cancel(self, symbol: str, oid: str, cid: str) -> Reply:
        if not oid:
            found = self._find(symbol, "", cid)
            if found.get("code") != 0:
                return found
            oid = found["data"]["order"]["orderId"]
        if oid.startswith("T"):
            return self.call("DELETE", "/uapi/v1/trade/trigger", {"symbol": to_px(symbol), "triggerId": oid[1:]}, weight=1)
        return self.call("DELETE", "/uapi/v1/trade/order", {"symbol": to_px(symbol), "orderId": int(oid)})

    def _move(self, symbol: str, oid: str, price: str, qty: str) -> Reply:
        size = {"type": "MARKET_QTY", "size": qty} if fnum(qty) > 0 else {}
        return self.call("POST", "/uapi/v1/trade/modifyTrigger", {"symbol": to_px(symbol), "triggerId": oid.removeprefix("T"), "triggerPrice": price, **size}, weight=1)


def fetch_contract_rows(base: str = BASE, want: Optional[set] = None, transport: Optional[Transport] = None) -> List[Dict[str, Any]]:
    """The trader's contract fields of every USDT perpetual (pulse_trader.load_contracts)."""
    parts = []
    for path in ("symbols?type=PERP", "riskTable"):
        status, _h, raw = (transport or urllib_transport)("GET", f"{base.rstrip('/')}/api/v1/common/{path}", {"User-Agent": "cts-g/1.0"}, None)
        data = loads(raw) if status == 200 and raw else {}
        if data.get("result") is not True:
            raise RuntimeError(f"pionex {path} HTTP {status} {data.get('code')}")
        parts.append(data["data"].get("symbols") or [])
    return contract_rows(parts[0], {str(r["symbol"]): r.get("rows") or [] for r in parts[1]}, want)
