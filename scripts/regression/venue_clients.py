"""Pionex and OrangeX: each client against a stub of its venue, and the live trader on top of both.

The stubs are transport functions built from the venues' documentation, not from the clients: they verify the signature or token of every private request, refuse a quantity off the step or an order in
the wrong position mode, and answer in the documented shape. Every check runs on both venues. No account of either venue has been used, so these checks prove the translation, not the venue."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
import tempfile
import time
import urllib.parse
from decimal import Decimal

from common import PULSE
import conn_guard
import orangex_fast as ox
import pionex_fast as px
import pulse_trader as pt
import venue_base as vb
from bingx_fast import ErrorLog
from venues import VENUES

_DIR = tempfile.mkdtemp(prefix="ctsg-venues-test-")
_LOAD_CONTRACTS = pt.load_contracts            # the trader suite replaces it when it is imported; this suite is imported first
KEY, SECRET, SYM = "TESTKEY", "TESTSECRET", "BTC-USDT"


class Exchange:
    """Hedge-mode book shared by both stubs. A conditional order fires at its trigger price and cannot close more than there is."""

    def __init__(self):
        self.mid, self.pos, self.orders, self.calls, self.n = {SYM: 100.0, "ETH-USDT": 50.0}, {}, {}, [], 1000
        self.hedge, self.lose, self.drop, self.refuse, self.leverage = True, 0, 0, [], {}      # lose: the write arrives, its answer does not; drop: neither
        self.bad_auth = 0

    def create(self, symbol, side, ps, qty, cid, trigger=None, stop=False, reduce=False):
        """(order, "") or (None, why not)."""
        if (ps in ("LONG", "SHORT")) != self.hedge:
            return None, "mode"
        if Decimal(str(qty)) <= 0 or Decimal(str(qty)) % Decimal("0.001"):
            return None, "step"
        if any(o["cid"] == cid for o in self.orders.values()):
            return None, "duplicate"
        closes = ps != "BOTH" and (side == "SELL") == (ps == "LONG")
        if closes and self.held(symbol, ps) <= 0:
            return None, "flat"
        if trigger is not None and ((float(trigger) < self.mid[symbol]) != ((ps == "LONG") == stop) or Decimal(str(trigger)) % Decimal("0.1")):
            return None, "trigger"
        self.n += 1
        o = {"id": str(self.n), "symbol": symbol, "side": side, "ps": ps, "qty": Decimal(str(qty)), "cid": cid, "trigger": trigger, "stop": stop, "state": "open", "filled": Decimal(0), "px": 0.0, "at": self.now(), "reduce": reduce}
        self.orders[o["id"]] = o
        if trigger is None:
            self.fill(o, self.mid[symbol])
        return o, ""

    def now(self):
        return int(time.time() * 1000)

    def held(self, symbol, ps):
        return self.pos.get((symbol, ps), [Decimal(0), 0.0])[0]

    def fill(self, o, price):
        row = self.pos.setdefault((o["symbol"], o["ps"]), [Decimal(0), price])
        if (o["side"] == "SELL") == (o["ps"] == "LONG"):
            qty = min(o["qty"], row[0])
            row[0] -= qty
        else:
            qty = o["qty"]
            row[1] = (float(row[0]) * row[1] + float(qty) * price) / float(row[0] + qty)
            row[0] += qty
        o.update(state="filled", filled=qty, px=price, at=self.now(), sent=str(self.n + 5000))

    def move(self, symbol, price):
        self.mid[symbol] = price
        for o in self.orders.values():
            if o["symbol"] == symbol and o["state"] == "open" and o["trigger"] is not None and (price <= float(o["trigger"]) if (o["ps"] == "LONG") == o["stop"] else price >= float(o["trigger"])):
                self.fill(o, float(o["trigger"]))

    def __call__(self, method, url, headers, body):
        u = urllib.parse.urlsplit(url)
        params = json.loads(body) if body else dict(urllib.parse.parse_qsl(u.query))
        write = self.is_write(method, u.path)
        self.calls.append((method, u.path, params))
        if self.refuse and write:
            return 200, {}, json.dumps(self.refuse.pop(0)).encode()
        if write and self.drop:
            self.drop -= 1
            raise OSError("timed out")
        out = self.answer(method, u, params, headers, (body or b"").decode())
        if write and self.lose:
            self.lose -= 1
            raise OSError("timed out")
        return 200, {}, json.dumps(out).encode()

    def sent(self, end):
        return [p for _m, path, p in self.calls if path.endswith(end)]


class StubPionex(Exchange):
    client, kind = px.FastPionex, "pionex"
    limit_reply = {"result": False, "code": "TOO_MANY_REQUESTS", "message": "slow down"}
    broke = {"result": False, "code": "TRADE_NOT_ENOUGH_MONEY", "message": "available balance is not enough"}

    def is_write(self, method, path):
        return method != "GET"

    def ok(self, data=None):
        return {"result": True, "timestamp": self.now(), **({"data": data} if data is not None else {})}

    def no(self, code):
        return {"result": False, "code": code, "message": code.lower(), "timestamp": self.now()}

    def plain(self, o):
        return {"orderId": int(o["id"]), "symbol": px.to_px(o["symbol"]), "type": "MARKET_QTY", "side": o["side"], "positionSide": o["ps"], "price": "0", "origSize": str(o["qty"]), "size": str(o["qty"]), "filledSize": str(o["filled"]),
                "filledAmount": str(float(o["filled"]) * o["px"]), "status": "CLOSED", "clientOrderId": o["cid"], "source": "API", "createTime": o["at"], "updateTime": o["at"]}

    def trig(self, o):
        return {"triggerId": o["id"], "symbol": px.to_px(o["symbol"]), "clientTriggerId": o["cid"], "triggerType": "LESS_EQUAL" if (o["ps"] == "LONG") == o["stop"] else "GREATER_EQUAL", "triggerPriceType": "MARKPRICE", "triggerPrice": str(o["trigger"]),
                "triggerFunction": "NORMAL", "orderId": int(o["sent"]) if o["state"] == "filled" else 0, "side": o["side"], "positionSide": o["ps"], "type": "MARKET_QTY", "size": str(o["qty"]),
                "state": {"open": "WAITING", "filled": "TRIGGERED", "canceled": "CANCELED"}[o["state"]], "createdTime": o["at"], "updatedTime": o["at"]}

    def answer(self, method, u, p, headers, body):
        path = u.path
        if path.startswith("/uapi"):
            query = "&".join(sorted(u.query.split("&")))                # signed over the sorted query, then the body
            want = hmac.new(SECRET.encode(), f"{method}{path}?{query}{body}".encode(), hashlib.sha256).hexdigest()
            stamp = dict(urllib.parse.parse_qsl(u.query)).get("timestamp", "0")
            if headers.get("PIONEX-KEY") != KEY or headers.get("PIONEX-SIGNATURE") != want or abs(int(stamp) - self.now()) > 20_000:
                self.bad_auth += 1
                return self.no("INVALID_SIGNATURE")
        symbol = px.to_bx(p.get("symbol"))
        end = path.split("/v1/")[1]
        if end == "common/symbols":
            row = {"type": "PERP", "status": "TRADING", "baseStep": "0.001", "quoteStep": "0.1", "minSizeMarket": "0.001", "minNotional": "5"}
            return self.ok({"symbols": [{**row, "symbol": px.to_px(s)} for s in self.mid] + [{**row, "symbol": "OLD_USDT_PERP", "status": "HALT"}, {**row, "symbol": "BTC_USDT"}]})
        if end == "common/riskTable":
            return self.ok({"symbols": [{"symbol": px.to_px(s), "rows": [{"notionalLimit": "50000", "maxLeverage": "100"}, {"notionalLimit": "900000", "maxLeverage": "20"}]} for s in self.mid]})
        if end == "market/tickers":
            return self.ok({"tickers": [{"symbol": px.to_px(s), "open": str(v / 1.05), "close": str(v), "high": str(v), "low": str(v), "volume": "1", "amount": "9"} for s, v in self.mid.items()]})
        if end == "market/bookTickers":
            return self.ok({"tickers": [{"symbol": px.to_px(s), "bidPrice": str(v), "askPrice": str(v), "bidSize": "500", "askSize": "500"} for s, v in self.mid.items() if symbol in ("", s)]})
        if end == "market/depth":
            return self.ok({"bids": [[str(self.mid[symbol]), "500"]], "asks": [[str(self.mid[symbol]), "500"]]})
        if end == "account/detail":
            return self.ok({"balances": [{"coin": "USDT", "assets": "100", "available": "88.25", "unrealizedPnL": "1.5", "totalInitialMargin": "13.25"}],
                            "positions": [{"symbol": px.to_px(s), "positionId": s + ps, "positionSide": ps, "netSize": str(q if ps == "LONG" else -q), "avgPrice": str(a), "leverage": "20", "markPrice": str(self.mid[s])} for (s, ps), (q, a) in self.pos.items() if q > 0]})
        if end == "account/positionMode":
            return self.ok({"positionMode": "OPENCLOSE" if self.hedge else "BUYSELL"})
        if end == "account/leverage":
            if method == "POST":
                self.leverage[symbol] = p["leverage"]
            return self.ok({"symbol": p["symbol"], "leverage": self.leverage.get(symbol, "10")})
        if end == "trade/isolatedMode":
            return self.ok()
        if end == "trade/order" and method == "POST":
            o, why = self.create(symbol, p["side"], p["positionSide"], p["size"], p["clientOrderId"])
            return self.ok({"orderId": int(o["id"])}) if o else self.refusal(why)
        if end == "trade/trigger" and method == "POST":
            assert p["type"] == "MARKET_QTY" and p["triggerPriceType"] in ("LASTPRICE", "MARKPRICE")
            o, why = self.create(symbol, p["side"], p["positionSide"], p["size"], p["clientTriggerId"], p["triggerPrice"], (p["positionSide"] == "LONG") == (p["triggerType"] == "LESS_EQUAL"))
            return self.ok({"triggerId": o["id"]}) if o else self.refusal(why)
        if end in ("trade/trigger", "trade/modifyTrigger"):
            o = self.orders.get(str(p.get("triggerId")))
            if o is None or (method != "GET" and o["state"] != "open"):
                return self.no("TRADE_ORDER_NOT_FOUND")
            if method == "GET":
                return self.ok(self.trig(o))
            o.update(state="canceled") if method == "DELETE" else o.update(trigger=p["triggerPrice"], qty=Decimal(p.get("size") or o["qty"]))
            return self.ok({})
        if end == "trade/allTriggers":
            return self.ok({"triggers": [self.trig(o) for o in reversed(self.orders.values()) if o["trigger"] is not None], "nextPageCursor": ""})
        if end == "trade/openOrders":
            return self.ok({"orders": []})
        if end == "trade/historyOrders":
            return self.ok({"orders": [self.plain(o) if o["trigger"] is None else {**self.plain({**o, "id": o["sent"], "cid": ""}), "source": "TRIGGER"} for o in self.orders.values() if o["state"] == "filled" and symbol in ("", o["symbol"])]})
        if end == "trade/fillsByOrderId":
            o = next((o for o in self.orders.values() if str(p["orderId"]) == (o["id"] if o["trigger"] is None else o.get("sent"))), None)
            half = o["filled"] / 2 if o else 0                          # in two parts, as a market order fills
            return self.ok({"fills": [{"orderId": p["orderId"], "price": str(o["px"]), "size": str(half), "fee": str(float(half) * o["px"] * 0.0005), "feeCoin": "USDT", "timestamp": o["at"]}] * 2 if o else []})
        if end in ("trade/order", "trade/orderByClientOrderId"):
            o = next((o for o in self.orders.values() if o["trigger"] is None and (o["id"] == str(p.get("orderId")) or o["cid"] == p.get("clientOrderId"))), None)
            return self.ok(self.plain(o)) if o else self.no("TRADE_ORDER_NOT_FOUND")
        raise AssertionError(f"{method} {path} is not in the documentation")

    def refusal(self, why):
        return self.no({"mode": "TRADE_POSITION_MODE_MISMATCH", "step": "TRADE_SIZE_FILTER_DENIED", "duplicate": "TRADE_DUPLICATE_HANDLE", "flat": "TRADE_POSITION_NOT_FOUND", "trigger": "TRADE_INVALID_PRICE"}[why])


class StubOrangeX(Exchange):
    client, kind = ox.FastOrangeX, "orangex"
    limit_reply = {"jsonrpc": "2.0", "id": "1", "error": {"code": 10028, "message": "too many requests"}}
    broke = {"jsonrpc": "2.0", "id": "1", "error": {"code": 3001, "message": "insufficient available funds"}}

    def __init__(self):
        super().__init__()
        self.token, self.logins = "", 0

    def is_write(self, method, path):
        return path.split("/")[-1] in ("buy", "sell", "cancel")

    def order(self, o):
        return {"kind": "perpetual", "direction": o["side"].lower(), "amount": str(o["qty"]), "price": "0", "order_id": o["id"], "order_state": o["state"], "instrument_name": ox.to_ox(o["symbol"]), "filled_amount": str(o["filled"]),
                "average_price": str(o["px"]), "order_type": "market", "reduce_only": o["reduce"], "condition_type": "NORMAL" if o["trigger"] is None else "STOP" if o["stop"] else "IF_TOUCHED", "trigger_price": str(o["trigger"] or 0),
                "trigger_price_type": 1, "trigger_touch": o["state"] == "filled", "position_side": o["ps"], "custom_order_id": o["cid"], "creation_timestamp": o["at"], "last_update_timestamp": o["at"]}

    def answer(self, method, u, p, headers, body):
        end, reply = u.path.split("/api/v1")[1], lambda r: {"jsonrpc": "2.0", "id": "1", "usIn": 1, "usOut": 2, "result": r}
        no = lambda code, msg: {"jsonrpc": "2.0", "id": "1", "error": {"code": code, "message": msg}}
        q = p.get("params", p)
        if body:
            assert p["method"] == end and p["jsonrpc"] == "2.0"
        symbol = ox.to_bx(q.get("instrument_name"))
        if end == "/public/auth":
            want = hmac.new(SECRET.encode(), f"{q['client_id']}\n{q['timestamp']}\n{q['nonce']}\n".encode(), hashlib.sha256).hexdigest()
            assert SECRET not in body, "the secret is never sent"
            if q["client_id"] != KEY or q["signature"] != want:
                self.bad_auth += 1
                return no(10000, "Authentication failure.")
            self.logins += 1
            self.token = f"tok{self.logins}"
            return reply({"access_token": self.token, "expires_in": 3600})
        if end.startswith("/private/") and headers.get("Authorization") != f"bearer {self.token}":
            self.bad_auth += 1
            return no(10000, "Authentication failure.")
        name = end.split("/")[-1]
        if name == "get_instruments":
            row = {"quantityPrec": 3, "tick_size": "0.1", "min_qty": "0.001", "min_trade_amount": "0.001", "min_notional": "10", "leverage": 100, "maker_commission": "0.0002", "taker_commission": "0.0006", "is_active": True}
            return reply([{**row, "instrument_name": ox.to_ox(s)} for s in self.mid] + [{**row, "instrument_name": "OLD-USDT-PERPETUAL", "is_active": False}, {**row, "instrument_name": "BTC-USDC-PERPETUAL"}])
        if name == "tickers":
            return reply([{"instrument_name": ox.to_ox(s), "last_price": str(v), "mark_price": str(v), "best_bid_price": str(v), "best_ask_price": str(v), "best_bid_amount": "500", "best_ask_amount": "500", "stats": {"price_change": "0.05", "turnover": "9"}}
                          for s, v in self.mid.items() if symbol in ("", s)])
        if name == "get_order_book":
            return reply({"bids": [[str(self.mid[symbol]), "500"]], "asks": [[str(self.mid[symbol]), "500"]]})
        if name == "get_assets_info":
            return reply({"PERPETUAL": {"wallet_balance": "100", "total_upl": "1.5", "total_margin_balance": "101.5", "available_funds": "88.25", "total_initial_margin_cross": "13.25", "total_initial_margin_isolated": "0"}})
        if name == "get_positions":
            return reply([{"instrument_name": ox.to_ox(s), "size": str(q_ if ps == "LONG" else -q_), "direction": "buy" if ps == "LONG" else "sell", "average_price": str(a), "leverage": "20", "mark_price": str(self.mid[s]), "kind": "perpetual"}
                          for (s, ps), (q_, a) in self.pos.items() if q_ > 0])
        if name == "get_perpetual_user_config":
            return reply({"leverage": self.leverage.get(symbol, 10), "margin_type": "cross"})
        if name == "adjust_perpetual_leverage":
            self.leverage[symbol] = q["leverage"]
            return reply("ok")
        if name == "adjust_perpetual_margin_type":
            return reply("ok")
        if name in ("buy", "sell"):
            cond = q.get("condition_type", "NORMAL")
            o, why = self.create(symbol, name.upper(), q["position_side"], q["amount"], q["custom_order_id"], q.get("trigger_price") if cond != "NORMAL" else None, cond == "STOP", bool(q.get("reduce_only")))
            if o and cond != "NORMAL" and not o["reduce"]:
                return no(9, "a conditional order that may open a position")
            return reply({"order": {"order_id": o["id"]}}) if o else no(3000, {"mode": "position_side does not fit", "step": "amount precision", "duplicate": "custom_order_id is used", "flat": "position not exist", "trigger": "trigger price is wrong"}[why])
        if name == "cancel":
            o = self.orders.get(q["order_id"])
            if o is None or o["state"] != "open":
                return no(3010, "order not found")
            o["state"] = "canceled"
            return reply({"order_id": o["id"]})
        if name == "get_open_orders_by_currency":
            return reply([self.order(o) for o in self.orders.values() if o["state"] == "open"])
        if name.startswith("get_order_history_by"):
            return reply([self.order(o) for o in reversed(self.orders.values()) if o["state"] != "open" and symbol in ("", o["symbol"])])
        if name == "get_order_state":
            o = self.orders.get(q["order_id"])
            return reply(self.order(o)) if o else no(3010, "order not found")
        if name == "get_user_trades_by_order":
            o = self.orders[q["order_id"]]
            return reply({"count": 1, "trades": [{"amount": str(o["filled"]), "price": str(o["px"]), "fee": str(float(o["filled"]) * o["px"] * 0.0006), "fee_coin_type": "USDT"}]})
        raise AssertionError(f"{end} is not in the documentation")


def _market(batch):
    """The real BingX market as the client reads it: BTC at the same price, ETH as another coin under the same name."""
    return [(p, e, {"code": 0, "data": [{"symbol": SYM, "lastPrice": "100.4"}, {"symbol": "ETH-USDT", "lastPrice": "80"}] if p == vb.P_TICK else [{"time": 1, "close": "from-bingx"}]}) for p, e in batch]


def _api(stub, **kw):
    ahead = [0.0]                                                         # waiting only moves the client's clock
    kw = {"market": _market, "clock": lambda: time.time() + ahead[0], "sleep": lambda s: ahead.__setitem__(0, ahead[0] + s), **({"hedge_confirmed": True} if stub.kind == "orangex" else {}), **kw}
    return stub.client(KEY, SECRET, ErrorLog(os.path.join(_DIR, "err.jsonl")), transport=stub, **kw)


_N = [0]


def _cid(kind="o"):
    _N[0] += 1
    return f"Gp01{kind}g060308000{_N[0]:05d}"


def _entry(ps="LONG", qty="0.4", **kw):
    return {"symbol": SYM, "type": "MARKET", "side": "BUY" if ps == "LONG" else "SELL", "positionSide": ps, "quantity": qty, "clientOrderID": _cid(), **kw}


def _ctrl(kind, price, ps="LONG", qty="0.4"):
    return pt.ctrl_payload(SYM, ps, kind, price, qty, _cid("u" if kind == "sl" else "v"))


def both(fn):
    """The check on both venues; its detail names the venue that failed."""
    def run():
        out = []
        for kind in (StubPionex, StubOrangeX):
            stub = kind()
            ok, detail = fn(stub, _api(stub))
            out.append((ok, f"{stub.kind}: {detail}"))
        return all(ok for ok, _ in out), " | ".join(d for _ok, d in out)
    return run


@both
def reads_come_back_in_the_bingx_shape(stub, api):
    api.post(vb.P_ORDER, _entry())
    api.post(vb.P_ORDER, _entry("SHORT", "0.3"))
    bal = api.get(vb.P_BAL2)["data"]["balance"]
    pos = {p["positionSide"]: p for p in api.get(vb.P_POS, {"symbol": SYM})["data"]}
    tick, rows, depth = api.public(vb.P_TICK, {"symbol": SYM})["data"], api.public(vb.P_TICK)["data"], api.public(vb.P_DEPTH, {"symbol": SYM, "limit": 20})["data"]
    contracts = api.load_instruments()
    ok = (bal["equity"] == "101.5" and bal["availableMargin"] == "88.25" and pos["LONG"]["positionAmt"] == "0.4" and pos["SHORT"]["positionAmt"] == "-0.3" and tick["askQty"] == "500" and abs(float(rows[0]["priceChangePercent"]) - 5) < 1e-6
          and depth["asks"] == [["100.0", "500"]] and sorted(contracts) == [SYM, "ETH-USDT"] and contracts[SYM]["step"] == 0.001 and contracts[SYM]["max_lev"] == 100 and stub.bad_auth == 0)
    return ok, f"equity {bal['equity']}, long {pos['LONG']['positionAmt']} and short {pos['SHORT']['positionAmt']} apart, contracts {sorted(contracts)}, refused signatures {stub.bad_auth}"


@both
def candles_come_from_bingx_only_for_the_same_coin(stub, api):
    asked = []
    api._own_klines = lambda e: asked.append(e["symbol"]) or {"code": 0, "data": [{"time": 1, "close": "own"}]}
    got = [r["data"][0]["close"] for _p, _e, r in api.gather_public([(vb.P_KL3, {"symbol": SYM, "interval": "1m"}), (vb.P_KL3, {"symbol": "ETH-USDT", "interval": "1m"})])]
    return got == ["from-bingx", "own"] and asked == ["ETH-USDT"], f"{SYM} {got[0]}; ETH-USDT, 60 % off BingX's price, {got[1]}"


@both
def an_entry_reports_its_fill_and_fee(stub, api):
    o = api.post(vb.P_ORDER, _entry(qty="0.4004"))["data"]["order"]
    rate = 0.0005 if stub.kind == "pionex" else 0.0006
    ok = o["status"] == "FILLED" and float(o["executedQty"]) == 0.4 and float(o["avgPrice"]) == 100.0 and abs(abs(float(o["commission"])) - 40 * rate) < 1e-9 and pt.real_oid(pt.extract_oid({"data": {"order": o}}))
    return bool(ok), f"0.4004 sent on the step as {o['origQty']}, filled {o['executedQty']} at {o['avgPrice']}, fee {o.get('commission')}"


@both
def stops_and_targets_are_typed_and_only_close(stub, api):
    api.post(vb.P_ORDER, _entry())
    api.post(vb.P_ORDER, _entry("SHORT"))
    placed = api.batch_place([_ctrl("sl", "98.5"), _ctrl("tp", "103"), _ctrl("sl", "101.5", "SHORT"), _ctrl("tp", "97", "SHORT")])["data"]["orders"]
    rows = {(o["positionSide"], o["type"]): float(o["stopPrice"]) for o in api.get(vb.P_OPEN, {"symbol": SYM})["data"]["orders"]}
    stub.move(SYM, 103.0)
    api.wrote()                                                     # a second later the shared list is old
    fired = {o["type"]: o["status"] for o in (api.get(vb.P_ORDER, {"symbol": SYM, "orderId": r["orderId"]})["data"]["order"] for r in placed[:2])}
    want = {("LONG", "STOP_MARKET"): 98.5, ("LONG", "TAKE_PROFIT_MARKET"): 103.0, ("SHORT", "STOP_MARKET"): 101.5, ("SHORT", "TAKE_PROFIT_MARKET"): 97.0}
    ok = rows == want and all(r["code"] == 0 for r in placed) and fired == {"STOP_MARKET": "NEW", "TAKE_PROFIT_MARKET": "FILLED"} and not stub.held(SYM, "LONG") and not stub.held(SYM, "SHORT")
    return ok, f"working {rows}; at 103 the long's target {fired.get('TAKE_PROFIT_MARKET')}, its stop {fired.get('STOP_MARKET')}"


@both
def an_answer_that_was_lost_never_makes_a_second_order(stub, api):
    stub.lose = 1
    first = api.post(vb.P_ORDER, _entry())
    n, held = len(stub.orders), stub.held(SYM, "LONG")
    stub.drop = 1
    second = api.post(vb.P_ORDER, _entry())
    stub.drop = 1
    batch = api.batch_place([_ctrl("sl", "98.5")])["data"]["orders"][0]
    ok = first["code"] == 0 and n == 1 and held == Decimal("0.4") and second["code"] == -1 and second["error"] and not pt.never_sent(second) and len(stub.orders) == 1 and "code" not in batch and not batch.get("orderId")
    return ok, f"answer lost: found by its client id, {n} order; request lost: code {second['code']} (unknown), still {len(stub.orders)} order; in a batch the row has neither id nor code"


@both
def refusals_carry_the_words_the_trader_reads(stub, api):
    api.post(vb.P_ORDER, _entry())
    trigger = api.post(vb.P_ORDER, _ctrl("sl", "101"))
    flat = api.post(vb.P_ORDER, _ctrl("sl", "101", "SHORT"))
    gone = api.delete(vb.P_ORDER, {"symbol": SYM, "orderId": "T9" if stub.kind == "pionex" else "9"})
    stub.refuse = [stub.broke]
    broke = api.post(vb.P_ORDER, _entry())
    kinds = [pt.ctrl_err_kind(trigger["msg"]), pt.ctrl_err_kind(flat["msg"]), gone["code"], "insufficient margin" in broke["msg"]]
    return kinds == ["px", "flat", 109421, True] and all(pt.never_sent(r) for r in (trigger, flat, broke)), f"wrong trigger, no position, order gone, no money -> {kinds}; all known as never placed"


@both
def a_rate_limit_stops_every_request(stub, api):
    api.load_instruments()
    stub.refuse = [stub.limit_reply]
    first = api.post(vb.P_ORDER, _entry())
    n = len(stub.calls)
    after = [api.post(vb.P_ORDER, _entry()), api.public(vb.P_TICK), api.batch_place([_entry(), _entry()])]
    ok = first["code"] == 100410 and len(stub.calls) == n and all(r["cooled"] for r in after) and pt.never_sent(after[0]) and api.path_cd[vb.P_ORDER] > time.time()
    return ok, f"code {first['code']}, then {len(stub.calls) - n} requests in the pause; held back orders count as never sent"


@both
def the_position_mode_is_read_and_never_switched(stub, api):
    states = {}
    states["hedge"] = pt.read_account(api, conn_guard.LIVE_MAINNET)
    if stub.kind == "orangex":
        fresh = _api(stub, hedge_confirmed=False)
        states["unconfirmed"] = pt.read_account(fresh, conn_guard.LIVE_MAINNET)
        api.post(vb.P_ORDER, _entry())
        api.batch_place([_ctrl("sl", "98.5")])
        states["own orders show it"] = pt.read_account(fresh, conn_guard.LIVE_MAINNET) if not fresh._cache.clear() else None
    one_way = type(stub)()
    one_way.hedge = False
    if stub.kind == "orangex":
        one_way.create(SYM, "BUY", "BOTH", "0.4", "x")
        one_way.orders["1001"].update(state="open", filled=Decimal(0))
    states["one-way"] = pt.read_account(_api(one_way), conn_guard.LIVE_MAINNET)
    switched = [p for m, p, _ in stub.calls + one_way.calls if "ositionMode" in p and m == "POST"]
    ok = states["hedge"] == ("", True) and "one-way" in states["one-way"][0] and not switched
    if stub.kind == "orangex":
        ok = ok and states["unconfirmed"] == ("", False) and states["own orders show it"] == ("", True)
    return ok, f"{states}"


@both
def the_live_trader_opens_protects_and_closes(stub, api):
    """One entry with its stop and target, the target filled at the venue, then an entry the trader closes itself."""
    names = ("BLOCK_PATH", "LEV_PATH", "OPEN_PATH", "TRADES_PATH", "STATS_PATH", "STOP_PATH", "PAUSE_PATH", "LOG_PATH", "OVERLAY_PATH", "CTS_PATH", "ERR_PATH", "START_EQ_PATH", "RESET_EQ_PATH", "UNIVERSE_PATH")
    saved = {n: getattr(pt, n) for n in names + ("dump_cts_settings",)}
    pt.dump_cts_settings = lambda: {}
    for n in names:
        setattr(pt, n, os.path.join(_DIR, f"{stub.kind}-{n}"))
    try:
        rows = VENUES[stub.kind + "-x01"].load().fetch_contract_rows(want={SYM}, transport=stub)
        p = pt.Pulse(api, {c["symbol"]: pt.Contract(c["symbol"], c["min_qty"], c["step"], c["qprec"], c["pprec"], c["min_usdt"], c["max_lev"]) for c in rows})
        p.boot_ts, p.available, p.halted = 0.0, 50.0, False
        p.px[SYM] = p.last_px[SYM] = 100.0
        p.entry_sense = lambda *a, **k: None
        p.sets.use_historic_gate = False
        p.place(SYM, 1, "ind:state:tf_combined:0.60:a2:src", 0.7)
        pos = p.open.get(SYM)
        working = {o["stop"]: float(o["trigger"]) for o in stub.orders.values() if o["trigger"] is not None}
        opened = pos is not None and float(pos.qty) == float(stub.held(SYM, "LONG")) > 0 and pos.controls_ok and working[True] < 100 < working[False]
        before = p._exchange_flat(pos)
        stub.move(SYM, working[False] + 0.5)
        api.wrote()                                                 # a second later the shared account answer is old
        seen = p.venue_exit(pos)
        took = not before and p._exchange_flat(pos) and seen is not None and seen[0] == "tp" and abs(seen[1] - working[False]) < 1e-9
        stub.mid[SYM] = 100.0
        p.cooldown.clear()
        p.open.clear()
        p.place(SYM, 1, "ind:state:tf_combined:0.60:a2:src", 0.7)
        done, price = p.market_close(p.open[SYM])
        closed = done and price == 100.0 and stub.held(SYM, "LONG") == 0
    finally:
        for n, v in saved.items():
            setattr(pt, n, v)
    return opened and took and closed and stub.bad_auth == 0, f"opened with stop and target {sorted(working.values())} ({opened}); target filled at the venue {seen} ({took}); closed by the trader at {price} ({closed})"


def a_stop_moves_in_place_where_the_venue_can():
    stub = StubPionex()
    api = _api(stub)
    api.post(vb.P_ORDER, _entry())
    oid = api.batch_place([_ctrl("sl", "98.5")])["data"]["orders"][0]["orderId"]
    moved = api.cancel_replace({"symbol": SYM, "cancelOrderId": oid, "stopPrice": "99.26", "quantity": "0.4"})
    order = stub.orders[oid[1:]]
    other = StubOrangeX()
    unsupported = _api(other).cancel_replace({"symbol": SYM, "cancelOrderId": "1", "stopPrice": "99"})
    ok = moved["code"] == 0 and moved["data"]["orderId"] == oid and order["trigger"] == "99.3" and len(stub.sent("modifyTrigger")) == 1 and unsupported["unsupported"] and not other.calls
    return ok, f"Pionex: {oid} now at {order['trigger']}, same id, one request; OrangeX says it cannot and asks nothing"


def orangex_renews_a_token_the_venue_no_longer_takes():
    stub = StubOrangeX()
    api = _api(stub)
    api.get(vb.P_BAL2)
    stub.token = "expired-at-the-venue"
    r = api.post(vb.P_ORDER, _entry())
    return r["code"] == 0 and stub.logins == 2 and len(stub.orders) == 1, f"{stub.logins} logins, {len(stub.orders)} order"


def one_account_answer_serves_everyone_for_a_second():
    stub = StubPionex()
    now = [time.time()]
    api = _api(stub, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    reads = lambda: len(stub.sent("account/detail"))
    for path in (vb.P_BAL2, vb.P_POS, vb.P_BAL3):
        api.get(path)
    shared = reads()
    api.post(vb.P_ORDER, _entry())
    held = api.get(vb.P_POS)["data"]
    fresh = reads()
    gate = vb.Gate(10.0, 10.0, 8.0, lambda: now[0], lambda s: now.__setitem__(0, now[0] + s))
    waits = [gate.take(2, False), round(gate.take(2, False), 3), gate.take(5, True)]
    return shared == 1 and fresh == 2 and held[0]["positionAmt"] == "0.4" and waits[0] == 0 and waits[1] == 0.2 and waits[2] == 0, f"three reads, {shared} request; after an order a new one ({fresh}); a public read waits {waits[1]} s, an order {waits[2]} s"


def venue_connections_have_their_own_tag_host_and_lane():
    tags, bad = {}, []
    for conn, v in VENUES.items():
        base, mode = conn_guard.resolve_base(conn)
        api = pt.make_api(conn, "k", "s", base)
        tags[conn] = v.tag
        if type(api).__name__ != v.client or api.base != base or not hasattr(api, "ENTRY_BATCH") or not hasattr(api, "TRAIL_BATCH") or mode != (conn_guard.VST_DEMO if conn == "bybit-x02" else conn_guard.LIVE_MAINNET):
            bad.append(conn)
    import pulse_http
    old = pulse_http.DIR
    with tempfile.TemporaryDirectory() as td:
        for conn in ("pionex-x01", "orangex-x01"):
            open(os.path.join(td, f"cred-{conn}.json"), "w").write("{}")
        pulse_http.DIR = td
        try:
            lanes = [(l["id"], l["type"]) for l in pulse_http._extra_lanes()]
        finally:
            pulse_http.DIR = old
    saved, sent = (pt.VENUE, pt.BASE, vb.urllib_transport, ox.urllib_transport), StubOrangeX()
    ox.urllib_transport = sent
    pt.VENUE, pt.BASE = VENUES["orangex-x01"], "https://api.orangex.com"
    try:
        c = _LOAD_CONTRACTS({SYM})[SYM]
    finally:
        pt.VENUE, pt.BASE, vb.urllib_transport, ox.urllib_transport = saved
    ok = not bad and len(set(tags.values()) | {"Gx01", "Gx02", "Gh01"}) == len(tags) + 3 and lanes == [("pionex-x01", "pionex"), ("orangex-x01", "orangex")] and c.taker_fee == 0.0006 and c.min_usdt == 10.0
    return ok, f"tags {tags}, wrong clients {bad}, lanes {lanes}, OrangeX taker fee {c.taker_fee}"


def the_bring_up_script_keeps_the_key_private_and_starts_nothing():
    sh = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "deploy", "venue-up.sh")
    seen = {}
    for conn, name in (("pionex-x01", "PIONEX"), ("orangex-x01", "ORANGEX")):
        with tempfile.TemporaryDirectory() as td:
            env = {**os.environ, f"{name}_API_KEY": "KEY-NEVER-PRINT", f"{name}_API_SECRET": "SECRET-NEVER-PRINT", "HEDGE_CONFIRMED": "1", "PULSE_DIR": td, "LOG_DIR": os.path.join(td, "log"), "REPO": os.path.abspath(os.path.join(os.path.dirname(sh), ".."))}
            out = subprocess.run(["bash", sh, conn], capture_output=True, text=True, env=env, timeout=120)
            path = os.path.join(td, f"cred-{conn}.json")
            data = json.load(open(path)) if os.path.exists(path) else {}
            private = os.path.exists(path) and os.stat(path).st_mode & 0o777 == 0o600
            seen[conn] = (out.returncode == 0 and private and "NEVER-PRINT" not in out.stdout + out.stderr and data == {"api_key": "KEY-NEVER-PRINT", "api_secret": "SECRET-NEVER-PRINT", "is_testnet": "0", "hedge_confirmed": "1"}
                          and os.path.exists(os.path.join(td, f"overlay-{conn}.json")) and not os.listdir(os.path.join(td, "log")))
    wrong = subprocess.run(["bash", sh, "pionex-x02"], capture_output=True, text=True, timeout=30).returncode
    return all(seen.values()) and wrong == 2, f"{seen}; a connection that does not exist exits {wrong}"


def venue_overlays_run_the_tested_books_on_coins_the_venue_has():
    bad = []
    for conn in VENUES:
        ov = json.load(open(os.path.join(PULSE, f"overlay-{conn}.json")))
        tested = json.load(open(os.path.join(PULSE, f"overlay-bingx-{conn[-3:]}.json")))                # real money runs the books of x01, a demo those of x02
        if not (ov.get("hourSets") == tested["hourSets"] and ov["volumeFactor"] == 0.05 and ov["ddHaltPct"] == 18 and (conn == "bybit-x02" or ov["sizePctOfBalance"] == 0) and ov["setUseHistoricGate"] and ov["symbolCap"] == len(set(ov["symbols"])) == len(ov["symbols"]) > 0
                and ov["positionCostPct"] / 100 > 2 * ov["takerFeeRate"]):
            bad.append(conn)
    return not bad, f"{len(VENUES)} overlays, not as tested: {bad}"


CHECKS = [
    ("venue-clients.reads-in-the-bingx-shape", reads_come_back_in_the_bingx_shape),
    ("venue-clients.candles-from-bingx-only-for-the-same-coin", candles_come_from_bingx_only_for_the_same_coin),
    ("venue-clients.entry-reports-fill-and-fee", an_entry_reports_its_fill_and_fee),
    ("venue-clients.stops-and-targets-typed-and-only-close", stops_and_targets_are_typed_and_only_close),
    ("venue-clients.a-lost-answer-never-makes-a-second-order", an_answer_that_was_lost_never_makes_a_second_order),
    ("venue-clients.refusals-carry-trader-words", refusals_carry_the_words_the_trader_reads),
    ("venue-clients.a-rate-limit-stops-every-request", a_rate_limit_stops_every_request),
    ("venue-clients.position-mode-read-never-switched", the_position_mode_is_read_and_never_switched),
    ("venue-clients.trader-opens-protects-and-closes", the_live_trader_opens_protects_and_closes),
    ("venue-clients.a-stop-moves-in-place-where-the-venue-can", a_stop_moves_in_place_where_the_venue_can),
    ("venue-clients.orangex-renews-its-token", orangex_renews_a_token_the_venue_no_longer_takes),
    ("venue-clients.one-account-answer-for-everyone", one_account_answer_serves_everyone_for_a_second),
    ("venue-clients.own-tag-host-and-lane", venue_connections_have_their_own_tag_host_and_lane),
    ("venue-clients.bring-up-script-private-and-starts-nothing", the_bring_up_script_keeps_the_key_private_and_starts_nothing),
    ("venue-clients.overlays-run-the-tested-books", venue_overlays_run_the_tested_books_on_coins_the_venue_has),
]
