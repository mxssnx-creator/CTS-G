#!/usr/bin/env python3
"""OrangeX USDT perpetuals (JSON-RPC over HTTPS) with the interface of FastBingX; see venue_base.

BingX call -> OrangeX: entries and closes -> /private/buy and /private/sell with position_side LONG or SHORT; a stop -> the same with condition_type STOP, a target -> IF_TOUCHED, both
reduce-only market orders on their own quantity. An order keeps its id when it fires. The venue has no way to move an order (`cancel_replace_ok` is False: the trader places the new stop, then
cancels the old one) and no way to read the position mode: it is taken from the account's own positions and orders (position_side BOTH = one-way), and until one shows it, the operator confirms
hedge mode in the credential file (`hedge_confirmed`). No request limits are published; the budget here is a careful one. There is no demo host: this client trades real money."""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import uuid
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from bingx_fast import loads
from venue_base import NOT_FOUND, STOPS, TARGETS, Reply, SocketHub, Transport, VenueClient, average, contract, fmt_dec, fnum, urllib_transport

BASE = "https://api.orangex.com"
WS_URL = "wss://api.orangex.com/ws/api/v1"
SUFFIX = "-PERPETUAL"
MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "2h": 120, "4h": 240, "6h": 360, "12h": 720}
STATES = {"open": "NEW", "filled": "FILLED", "canceled": "CANCELED", "cancelled": "CANCELED", "rejected": "REJECTED"}
WORDS_OF = (("insufficient", ("insufficient", "not enough", "balance")), ("auth", ("authentication", "unauthorized", "token", "permission", "signature", "whitelist")), ("liquidation", ("liquidat",)),
            ("not-found", ("order not", "order does not", "order_not")), ("flat", ("position not", "no position", "position does not")), ("trigger", ("trigger",)), ("cap", ("too many order", "max order", "exceed")),
            ("qty-filter", ("amount", "quantity", "size", "notional")), ("price-filter", ("price",)), ("duplicate", ("duplicate", "custom_order_id")))


def to_bx(s: Any) -> str:
    return str(s or "").removesuffix(SUFFIX)


def to_ox(s: Any) -> str:
    return str(s or "").upper() + SUFFIX


def is_perp(s: Any) -> bool:
    return str(s or "").endswith("-USDT" + SUFFIX)


def classify(msg: str) -> str:
    """The error codes are not documented: the trader's class is read from the words of the message."""
    low = msg.lower()
    return next((cls for cls, words in WORDS_OF if any(w in low for w in words)), "param")


def contract_rows(rows: List[Dict[str, Any]], want: Optional[set] = None) -> List[Dict[str, Any]]:
    out = []
    for r in rows:
        if not is_perp(r.get("instrument_name")) or not r.get("is_active", True) or (want is not None and to_bx(r["instrument_name"]) not in want):
            continue
        step = fmt_dec(Decimal(1).scaleb(-int(fnum(r.get("quantityPrec")))))
        out.append(contract(to_bx(r["instrument_name"]), step, r.get("tick_size") or "0.0001", max(fnum(r.get("min_qty")), fnum(r.get("min_trade_amount"))), r.get("min_notional"), r.get("leverage"),
                            r.get("maker_commission"), r.get("taker_commission")))
    return out


class FastOrangeX(VenueClient):
    name = "orangex"
    cancel_replace_ok = False
    RATE = (8.0, 16.0, 6.0)

    def __init__(self, key: str, secret: str, err: Any, base: str = BASE, hedge_confirmed: bool = False, **kw: Any) -> None:
        self.hedge_confirmed = hedge_confirmed
        self._token, self._token_until, self._token_lock = "", 0.0, threading.Lock()
        self._modes: set = set()
        self._reduce_only = True
        super().__init__(key, secret, err, base, **kw)

    def _hub(self) -> SocketHub:
        def subscribe(symbols: List[str], on: bool) -> List[Any]:
            return [{"jsonrpc": "2.0", "id": 1, "method": "/public/" + ("subscribe" if on else "unsubscribe"), "params": {"channels": [f"ticker.{to_ox(s)}.raw" for s in symbols]}}] if symbols else []

        def read(m: Any) -> List[Tuple]:
            p = m.get("params") if isinstance(m, dict) else None
            t = p.get("data") if isinstance(p, dict) and str(p.get("channel") or "").startswith("ticker.") else None
            if not isinstance(t, dict) or fnum(t.get("last_price")) <= 0:
                return []
            return [(to_bx(t.get("instrument_name")), fnum(t["last_price"]), fnum((t.get("stats") or {}).get("price_change")) * 100)]

        return SocketHub(WS_URL, self._on_px, self.err, subscribe, read, lambda m: None, pace=0.2, ping={"jsonrpc": "2.0", "id": 2, "method": "/public/ping", "params": {}}, per=30)     # the venue refuses the 31st channel of a connection

    # -- requests ------------------------------------------------------------------------------------------------------

    def _rpc(self, method: str, params: Dict[str, Any], token: str, first: bool) -> Reply:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, separators=(",", ":")).encode()
        headers = {"Content-Type": "application/json", **({"Authorization": f"bearer {token}"} if token else {})}
        data, bad = self.http("POST", f"{self.base}/api/v1{method}", headers, body, 1, first)
        if data is None:
            return bad
        if "result" in data and not data.get("error"):
            return {"code": 0, "data": data["result"]}
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        code, msg = error.get("code"), str(error.get("message") or data)[:200]
        if "too many request" in msg.lower() or "rate limit" in msg.lower() or "frequen" in msg.lower():
            return self.limited(code, msg)
        return self.refused("auth" if str(code) == "10000" else classify(msg), code, msg)

    def _login(self, old: str) -> Reply:
        """The access token, signed for: the secret itself is never sent. One thread asks, the others take its token."""
        with self._token_lock:
            if self._token and self._token != old and self.clock() < self._token_until:
                return {"code": 0}
            at, nonce = str(int(self.clock() * 1000)), uuid.uuid4().hex[:12]
            signature = hmac.new(self.secret.encode(), f"{self.key}\n{at}\n{nonce}\n".encode(), hashlib.sha256).hexdigest()
            r = self._rpc("/public/auth", {"grant_type": "client_signature", "client_id": self.key, "timestamp": at, "nonce": nonce, "signature": signature}, "", True)
            if r.get("code") == 0:
                self._token = str(r["data"].get("access_token") or "")
                self._token_until = self.clock() + 0.8 * (fnum(r["data"].get("expires_in")) or 3600.0)
            return r

    def private(self, method: str, params: Dict[str, Any]) -> Reply:
        """A signed call. A token the venue no longer takes is renewed once; such a call was refused, so asking again sends nothing twice."""
        params = {k: v for k, v in params.items() if v is not None}
        for attempt in range(2):
            token = self._token
            if not token or self.clock() >= self._token_until or attempt:
                r = self._login(token)
                if r.get("code") != 0:
                    return r
                token = self._token
            r = self._rpc("/private/" + method, params, token, True)
            if r.get("cls") != "auth":
                break
        return r

    def _public(self, method: str, params: Dict[str, Any]) -> Reply:
        return self._rpc("/public/" + method, params, "", False)

    # -- market --------------------------------------------------------------------------------------------------------

    def _instruments(self) -> List[Dict[str, Any]]:
        r = self._public("get_instruments", {"currency": "PERPETUAL"})
        if r.get("code") != 0:
            raise RuntimeError(f"contracts: {r.get('msg')}")
        return contract_rows(r["data"])

    def _rows(self, params: Dict[str, Any]) -> Reply:
        r = self._public("tickers", params)
        if r.get("code") != 0:
            return r
        rows = []
        for t in r["data"] or []:
            if is_perp(t.get("instrument_name")):
                s = t.get("stats") or {}
                rows.append({"symbol": to_bx(t["instrument_name"]), "lastPrice": str(t.get("last_price") or "0"), "markPrice": str(t.get("mark_price") or t.get("last_price") or "0"), "priceChangePercent": str(fnum(s.get("price_change")) * 100),
                             "quoteVolume": str(s.get("turnover") or "0"), "volume": str(s.get("volume") or "0"), "highPrice": str(s.get("high") or "0"), "lowPrice": str(s.get("low") or "0"),
                             "bidPrice": str(t.get("best_bid_price") or "0"), "askPrice": str(t.get("best_ask_price") or "0"), "bidQty": str(t.get("best_bid_amount") or "0"), "askQty": str(t.get("best_ask_amount") or "0")})
        return {"code": 0, "data": rows}

    def _tickers(self) -> Reply:
        return self._rows({"currency": "PERPETUAL"})

    def _ticker(self, symbol: str) -> Reply:
        r = self._rows({"instrument_name": to_ox(symbol)})
        if r.get("code") == 0 and not r["data"]:
            return self.refused("restricted", "-", f"no ticker for {symbol}")
        return {"code": 0, "data": r["data"][0]} if r.get("code") == 0 else r

    def _depth(self, symbol: str, limit: int) -> Reply:
        r = self._public("get_order_book", {"instrument_name": to_ox(symbol), "depth": max(1, min(limit, 100))})
        return {"code": 0, "data": {"bids": r["data"].get("bids") or [], "asks": r["data"].get("asks") or []}} if r.get("code") == 0 else r

    def _own_klines(self, extra: Dict[str, Any]) -> Reply:
        iv = str(extra.get("interval") or "1m")
        minutes, limit = MINUTES.get(iv, 1440 if iv == "1d" else 0), max(1, min(1500, int(fnum(extra.get("limit"), 200))))
        if not minutes:
            return self.refused("param", "-", f"no {iv} candles")
        end = int((fnum(extra.get("endTime")) or self.clock() * 1000) // 1000)
        r = self.private("get_tradingview_chart_data", {"instrument_name": to_ox(extra.get("symbol")), "start_timestamp": str(end - limit * minutes * 60), "end_timestamp": str(end), "resolution": "D" if minutes == 1440 else str(minutes)})
        if r.get("code") != 0:
            return r
        rows = [{"time": int(fnum(k.get("tick"))) * 1000, **{f: str(k.get(f)) for f in ("open", "high", "low", "close", "volume")}} for k in r["data"] or []]
        return {"code": 0, "data": sorted(rows, key=lambda k: k["time"])[-limit:]}

    # -- account -------------------------------------------------------------------------------------------------------

    def _side(self, row: Dict[str, Any], reduces: bool) -> str:
        side = str(row.get("position_side") or "").upper()
        if side in ("LONG", "SHORT", "BOTH"):
            self._modes.add(side)
        if side in ("LONG", "SHORT"):
            return side
        return "LONG" if (row.get("direction") == "buy") != reduces else "SHORT"

    def _account(self) -> Reply:
        money = self.private("get_assets_info", {"asset_type": ["PERPETUAL"]})
        held = self.private("get_positions", {"currency": "PERPETUAL", "kind": "perpetual"}) if money.get("code") == 0 else money
        if held.get("code") != 0:
            return held
        a = money["data"].get("PERPETUAL") or {}
        rows = []
        for p in held["data"] or []:
            qty = fmt_dec(abs(Decimal(str(p.get("size") or "0"))))
            if qty == "0" or not is_perp(p.get("instrument_name")):
                continue
            side = self._side(p, False)
            rows.append({"symbol": to_bx(p["instrument_name"]), "positionSide": side, "positionAmt": qty if side == "LONG" else "-" + qty, "availableAmt": qty, "avgPrice": str(p.get("average_price") or "0"),
                         "entryPrice": str(p.get("average_price") or "0"), "leverage": str(p.get("leverage") or "0"), "liquidationPrice": str(p.get("liquid_price") or "0"), "markPrice": str(p.get("mark_price") or "0"),
                         "unrealizedProfit": str(p.get("floating_profit_loss") or "0"), "positionId": f"{p['instrument_name']}:{p.get('pos_id') or side}"})
        upl = fnum(a.get("total_upl"))
        equity = fnum(a.get("total_margin_balance")) or fnum(a.get("total_margin_balance_cross")) + fnum(a.get("total_margin_balance_isolated")) or fnum(a.get("wallet_balance")) + upl
        return {"code": 0, "positions": rows, "balance": {"asset": "USDT", "balance": str(fnum(a.get("wallet_balance")) or equity - upl), "equity": str(equity), "availableMargin": str(a.get("available_funds") or "0"),
                                                          "usedMargin": str(fnum(a.get("total_initial_margin_cross")) + fnum(a.get("total_initial_margin_isolated"))), "unrealizedProfit": str(upl)}}

    def _dual(self) -> Reply:
        held, working = self.shared("account", 1.0, self._account), self.shared("open", 1.5, self._open)
        if held.get("code") != 0 or working.get("code") != 0:
            return held if held.get("code") != 0 else working
        one_way, hedge = "BOTH" in self._modes, bool(self._modes & {"LONG", "SHORT"})
        return {"code": 0, "data": {"dualSidePosition": "false" if one_way else "true" if hedge or self.hedge_confirmed else ""}}

    def _lev_get(self, symbol: str) -> Reply:
        r = self.private("get_perpetual_user_config", {"instrument_name": to_ox(symbol)})
        if r.get("code") != 0:
            return r
        lev, most = int(fnum(r["data"].get("leverage"))), int((self.load_instruments().get(symbol) or {}).get("max_lev") or 0)
        return {"code": 0, "data": {"maxLongLeverage": most, "maxShortLeverage": most, "longLeverage": lev, "shortLeverage": lev}}

    def _lev_set(self, symbol: str, side: str, leverage: int) -> Reply:
        return self.private("adjust_perpetual_leverage", {"instrument_name": to_ox(symbol), "leverage": leverage, "posId": {"LONG": 1, "SHORT": 2}.get(side, 0)})

    def _cross(self, symbol: str) -> Reply:
        return self.private("adjust_perpetual_margin_type", {"instrument_name": to_ox(symbol), "margin_type": "cross"})

    # -- orders --------------------------------------------------------------------------------------------------------

    def _bx_order(self, o: Dict[str, Any]) -> Dict[str, Any]:
        cond = str(o.get("condition_type") or "NORMAL")
        kind = {"STOP": "STOP_MARKET", "IF_TOUCHED": "TAKE_PROFIT_MARKET"}.get(cond, "MARKET" if o.get("order_type") == "market" else "LIMIT")
        filled, status = fnum(o.get("filled_amount")), STATES.get(str(o.get("order_state")), str(o.get("order_state") or "").upper())
        if status == "NEW" and (filled > 0 or o.get("trigger_touch") is True):
            status = "PARTIALLY_FILLED" if filled > 0 else "TRIGGERED"
        side = self._side(o, bool(o.get("reduce_only")) or cond != "NORMAL")
        return {"symbol": to_bx(o.get("instrument_name")), "orderId": str(o.get("order_id") or ""), "clientOrderID": str(o.get("custom_order_id") or ""), "type": kind, "side": "BUY" if o.get("direction") == "buy" else "SELL",
                "positionSide": side, "stopPrice": str(o.get("trigger_price") or "") if cond != "NORMAL" else "", "price": str(o.get("price") or ""), "avgPrice": str(o.get("average_price") or "0"),
                "origQty": str(o.get("amount") or ""), "quantity": str(o.get("amount") or ""), "executedQty": str(o.get("filled_amount") or "0"), "status": status, "closePosition": "false",
                "workingType": "CONTRACT_PRICE" if str(o.get("trigger_price_type")) == "2" else "MARK_PRICE", "time": int(fnum(o.get("creation_timestamp"))), "updateTime": int(fnum(o.get("last_update_timestamp")))}

    def _open(self) -> Reply:
        r = self.private("get_open_orders_by_currency", {"currency": "PERPETUAL", "kind": "perpetual"})
        return {"code": 0, "data": {"orders": [self._bx_order(o) for o in r["data"] or [] if is_perp(o.get("instrument_name"))]}} if r.get("code") == 0 else r

    def _history(self, symbol: str, limit: int, start: int) -> Reply:
        where = {"instrument_name": to_ox(symbol)} if symbol else {"currency": "PERPETUAL", "kind": "perpetual"}
        r = self.private("get_order_history_by_" + ("instrument" if symbol else "currency"), {**where, "count": max(1, min(limit, 100))})
        return {"code": 0, "data": {"orders": [self._bx_order(o) for o in r["data"] or [] if is_perp(o.get("instrument_name")) and fnum(o.get("last_update_timestamp")) >= start]}} if r.get("code") == 0 else r

    def _find(self, symbol: str, oid: str, cid: str) -> Reply:
        if not oid:                                                        # no lookup by client id at this venue: the working orders, then the newest finished ones
            for rows in (self._open(), self._history(symbol, 100, 0)):
                if rows.get("code") != 0:
                    return rows
                oid = next((o["orderId"] for o in rows["data"]["orders"] if o["clientOrderID"] == cid), "")
                if oid:
                    break
            if not oid:
                return dict(NOT_FOUND)
        r = self.private("get_order_state", {"order_id": oid})
        if r.get("code") != 0:
            return r
        o = r["data"][0] if isinstance(r["data"], list) and r["data"] else r["data"]
        if not isinstance(o, dict) or not o.get("order_id"):
            return dict(NOT_FOUND)
        row = self._bx_order(o)
        if row["status"] == "FILLED":
            paid = self.private("get_user_trades_by_order", {"order_id": oid, "count": 100})
            trades = (paid.get("data") or {}).get("trades") or [] if paid.get("code") == 0 else []
            qty, price, fee = average((fnum(t.get("amount")), fnum(t.get("price")), fnum(t.get("fee"))) for t in trades)
            if qty >= fnum(row["executedQty"]) * (1 - 1e-9) and qty > 0 and all(t.get("fee_coin_type") in (None, "", "USDT") for t in trades):
                row.update({"commission": str(fee), "commissionAsset": "USDT", "feeDebitNormalized": True, "avgPrice": str(price)})
        return {"code": 0, "data": {"order": row}}

    def _send_order(self, body: Dict[str, Any]) -> Reply:
        symbol, kind = str(body["symbol"]), body["type"]
        req: Dict[str, Any] = {"instrument_name": to_ox(symbol), "amount": body["quantity"], "type": "limit" if kind == "LIMIT" else "market", "position_side": str(body["positionSide"]).upper(), "custom_order_id": body["clientOrderID"] or None}
        if kind == "LIMIT":
            req.update({"price": self.tick_px(symbol, body.get("price")), "time_in_force": "good_til_cancelled"})
        if kind in STOPS + TARGETS:
            req.update({"condition_type": "STOP" if kind in STOPS else "IF_TOUCHED", "trigger_price": self.tick_px(symbol, body.get("stopPrice")), "trigger_price_type": 2 if body.get("workingType") == "CONTRACT_PRICE" else 1})
        side, closes = str(body["side"]).lower(), self.closes(body)
        r = self.private(side, {**req, "reduce_only": True} if closes and self._reduce_only else req)
        if closes and self._reduce_only and r.get("code") == 80001 and "reduce" in str(r.get("msg")).lower() and req["position_side"] != "BOTH":
            self._reduce_only = False                                      # in hedge mode position_side alone says that it closes; some venues refuse both together
            r = self.private(side, req)
        return {"code": 0, "id": str(((r["data"] or {}).get("order") or {}).get("order_id") or "")} if r.get("code") == 0 else r

    def _cancel(self, symbol: str, oid: str, cid: str) -> Reply:
        if not oid:
            found = self._find(symbol, "", cid)
            if found.get("code") != 0:
                return found
            oid = found["data"]["order"]["orderId"]
        return self.private("cancel", {"order_id": oid})


def fetch_contract_rows(base: str = BASE, want: Optional[set] = None, transport: Optional[Transport] = None) -> List[Dict[str, Any]]:
    """The trader's contract fields of every USDT perpetual (pulse_trader.load_contracts)."""
    status, _h, raw = (transport or urllib_transport)("GET", f"{base.rstrip('/')}/api/v1/public/get_instruments?currency=PERPETUAL", {"User-Agent": "cts-g/1.0"}, None)
    rows = (loads(raw) if status == 200 and raw else {}).get("result")
    if not isinstance(rows, list):
        raise RuntimeError(f"orangex instruments HTTP {status}")
    return contract_rows(rows, want)
