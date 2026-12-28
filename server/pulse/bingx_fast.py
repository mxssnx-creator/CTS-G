#!/usr/bin/env python3
"""Fast BingX swap client: pooled HTTP, WS prices, token-bucket limits, batch orders."""
from __future__ import annotations

import gzip
import concurrent.futures
import hmac
import hashlib
import json
import re
import threading
import time
import traceback
import urllib.parse
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

try:
    import orjson

    def dumps(obj: Any) -> str:
        return orjson.dumps(obj).decode()

    def loads(raw: Any) -> Any:
        if isinstance(raw, (bytes, bytearray)):
            return orjson.loads(raw)
        return orjson.loads(raw)
except Exception:
    def dumps(obj: Any) -> str:  # type: ignore
        return json.dumps(obj, separators=(",", ":"))

    def loads(raw: Any) -> Any:  # type: ignore
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode()
        return json.loads(raw)

try:
    import asyncio
except Exception:
    asyncio = None  # type: ignore

try:
    import httpx
except Exception:
    httpx = None  # type: ignore

try:
    import websocket as _ws
except Exception:
    _ws = None
import market_store

BASE = "https://open-api.bingx.com"
WS_URL = "wss://open-api-swap.bingx.com/swap-market"
# VST account reads can take over five seconds. Keep the signed receive window
# aligned with the bounded synchronous transport budget; never retry a write.
HTTP_TIMEOUT_S = 10.0
RECV = int(HTTP_TIMEOUT_S * 1000)
UA = "grok-x01-pulse/2.0"

# CTS connector numbers (UID / IP)
LIMITS = {
    "public": (12.0, 20.0),
    "private": (5.0, 10.0),
    "order": (2.4, 5.0),
}

RATE_CODES = {418, 429, 100410, 100421, 109421, 109429, 100429, 101209}
SKIP_API_LOG = {110424, 101204, 100421, 101209, 109429}


class TokenBucket:
    def __init__(self, rate: float, burst: float) -> None:
        self.rate = rate
        self.burst = burst
        self.tokens = burst
        self.ts = time.monotonic()
        self.lock = threading.Lock()

    def reserve(self) -> float:
        """Take one token without sleeping: the seconds the caller must wait before using it (0.0 when free).
        Used by the event loop, which must never block."""
        with self.lock:
            now = time.monotonic()
            self.tokens = min(self.burst, self.tokens + (now - self.ts) * self.rate)
            self.ts = now
            if self.tokens >= 1:
                self.tokens -= 1
                return 0.0
            wait = (1.0 - self.tokens) / self.rate
            self.tokens = 0.0
            self.ts = now + wait
            return wait

    def take(self) -> float:
        wait = self.reserve()
        if wait > 0:
            time.sleep(wait)
        return wait


class ErrorLog:
    def __init__(self, path: str) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.ring: Deque[Dict[str, Any]] = deque(maxlen=80)
        self.n = 0
        self._last: Dict[str, float] = {}
        self._more: Dict[str, int] = {}

    def write(self, kind: str, **kw: Any) -> None:
        rec = {"t": round(time.time(), 3), "kind": kind}
        rec.update(kw)
        self.ring.appendleft(rec)
        self.n += 1
        if kind in ("api", "rate-limit", "ws-session"):
            key = kind + str(kw.get("code") or kw.get("msg") or "")[:48]
            now = time.time()
            if now - self._last.get(key, 0.0) < 8.0:
                self._more[key] = self._more.get(key, 0) + 1
                return
            self._last[key] = now
            if self._more.get(key):
                rec["unwritten"] = self._more.pop(key)        # how often the same answer came since the last line: a flood reads as one
        line = dumps(rec) + "\n"
        with self.lock:
            try:
                with open(self.path, "a") as f:
                    f.write(line)
                if self.n % 80 == 0:
                    self._rotate()
            except Exception:
                pass

    def _rotate(self) -> None:
        try:
            import os
            if os.path.getsize(self.path) < 120_000:
                return
            with open(self.path, "rb") as f:
                f.seek(-min(160_000, os.path.getsize(self.path)), 2)
                f.readline()
                tail = f.read()
            tmp = self.path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(tail)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def recent(self, n: int = 12) -> List[Dict[str, Any]]:
        return list(self.ring)[:n]


class PriceHub:
    def __init__(self, on_px: Callable[[str, float], None], err: ErrorLog, ws_url: str = WS_URL) -> None:
        self.on_px = on_px
        self.err = err
        self.ws_url = ws_url
        self.symbols: List[str] = []
        self.stop = False
        self.ok = False
        self.last_msg = 0.0
        self.n = 0
        self.thread: Optional[threading.Thread] = None

    def start(self, symbols: List[str]) -> None:
        self.symbols = list(symbols)
        if _ws is None:
            self.err.write("ws", msg="websocket-client missing")
            return
        self.stop = False
        self.thread = threading.Thread(target=self._run, name="bx-ws", daemon=True)
        self.thread.start()

    def set_symbols(self, symbols: List[str]) -> None:
        self.symbols = list(symbols)

    def _run(self) -> None:
        while not self.stop:
            try:
                self._session()
            except Exception as e:
                self.ok = False
                self.err.write("ws-session", msg=str(e)[:240])
            time.sleep(1.2)

    def _session(self) -> None:
        ws = _ws.create_connection(
            self.ws_url,
            timeout=8,
            header=[f"User-Agent: {UA}"],
            enable_multithread=True,
        )
        self.ok = True
        for i, s in enumerate(self.symbols):
            ws.send(dumps({"id": f"{i}-t", "reqType": "sub", "dataType": f"{s}@ticker"}))
            if i and i % 80 == 0:
                time.sleep(0.04)
        ws.settimeout(15)
        while not self.stop:
            raw = ws.recv()
            if raw is None:
                break
            if isinstance(raw, (bytes, bytearray)) and raw[:2] != b"\x1f\x8b":
                try:
                    txt = raw.decode("utf-8", "ignore")
                except Exception:
                    txt = ""
            elif isinstance(raw, str):
                txt = raw
            else:
                txt = ""
            if txt.lower() in ("ping", "pong"):
                try:
                    ws.send("Pong")
                except Exception:
                    break
                self.last_msg = time.time()
                continue
            data = _decode_ws(raw)
            if data is None:
                continue
            if isinstance(data, dict) and data.get("ping") is not None:
                try:
                    ping = data.get("ping")
                    # BingX's heartbeat is a gzip-compressed "Ping" (decoded to {"ping": True}) and wants the text "Pong" back; answering JSON left it
                    # unanswered and the venue dropped the session every ~30 s (x02, 2026-11-03: about 100 "connection lost" an hour). A JSON ping with an
                    # id gets its id back as JSON.
                    ws.send("Pong" if ping is True or ping is False else dumps({"pong": ping}))
                except Exception:
                    break
                self.last_msg = time.time()
                continue
            self.last_msg = time.time()
            self.n += 1
            _apply_px(data, self.on_px)
        try:
            ws.close()
        except Exception:
            pass
        self.ok = False


def _decode_ws(raw: Any) -> Optional[Any]:
    try:
        if isinstance(raw, bytes):
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            raw = raw.decode("utf-8", "ignore")
        if not raw or raw == "Ping" or raw == "ping":
            return {"ping": True}
        return loads(raw)
    except Exception:
        return None


def _apply_px(data: Any, on_px: Callable[[str, float], None]) -> None:
    if not isinstance(data, dict):
        return
    if data.get("ping") or data.get("ping") is True:
        return
    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    if not isinstance(payload, dict):
        if isinstance(data.get("data"), list) and data["data"]:
            payload = data["data"][0] if isinstance(data["data"][0], dict) else {}
        else:
            payload = {}
    sym = payload.get("s") or payload.get("symbol") or data.get("s") or ""
    dtype = str(data.get("dataType") or data.get("e") or "")
    if not sym and "@" in dtype:
        sym = dtype.split("@", 1)[0]
    px = payload.get("c") or payload.get("p") or payload.get("lastPrice") or payload.get("markPrice") or payload.get("lp")
    try:
        f = float(px or 0)
    except Exception:
        f = 0.0
    if sym and f > 0:
        on_px(str(sym), f)


BATCH_NUMERIC = ("price", "stopPrice", "quantity", "triggerPrice", "activationPrice")


def _batch_numbers(order: Dict[str, Any]) -> Dict[str, Any]:
    """batchOrders takes its JSON price and quantity fields as numbers (a numeric string is refused with 109400);
    the single-order endpoints take query strings. Other fields (closePosition "true", ids) stay as they are."""
    out = dict(order)
    for k in BATCH_NUMERIC:
        v = out.get(k)
        if isinstance(v, str):
            try:
                out[k] = float(v)
            except ValueError:
                pass
    return out


class FastBingX:
    LISTS_FIRED_ORDERS = True      # /trade/allOrders names a fired stop or target with the id it was placed under (triggerOrderId)
    commission_scope = 'account'
    def __init__(self, key: str, secret: str, err: ErrorLog, base: str = "", ws_url: Optional[str] = None) -> None:
        from conn_guard import resolve_bingx_price_stream
        # Resolve before constructing HTTP clients or starting background threads.
        if not base or not hasattr(err, "write"):
            raise ValueError("name the venue: base is mainnet or demo, never assumed")      # it fell back to mainnet, where the same key reads the real account
        selected_ws = resolve_bingx_price_stream(base, ws_url)
        self.key = key
        self.secret = secret
        self.err = err
        self.base = base.rstrip("/")
        self.buckets = {k: TokenBucket(*v) for k, v in LIMITS.items()}
        # These account reads have separate 5/s UID limits. Pace archives
        # below that because a VST account can also have another reader.
        self.path_buckets = {
            '/openApi/swap/v2/user/commissionRate': TokenBucket(4.0, 1.0),
            '/openApi/swap/v1/trade/positionHistory': TokenBucket(4.0, 1.0),
            '/openApi/swap/v2/trade/allOrders': TokenBucket(2.0, 1.0),
            '/openApi/swap/v2/trade/allFillOrders': TokenBucket(2.0, 1.0),
        }
        self.cooldown_until = 0.0
        self.path_cd: Dict[str, float] = {}
        self.http = None
        import urllib.request
        self._opener = urllib.request.build_opener(urllib.request.HTTPHandler())
        if httpx is not None:
            self.http = httpx.Client(
                base_url=self.base,
                timeout=httpx.Timeout(2.0, connect=1.0),
                headers={"User-Agent": UA, "X-BX-APIKEY": key},
                http2=False,
                limits=httpx.Limits(max_connections=32, max_keepalive_connections=16, keepalive_expiry=30),
            )
        self.px: Dict[str, float] = {}
        self.chg: Dict[str, float] = {}
        self.hub = PriceHub(self._on_px, err, ws_url=selected_ws)
        self.on_event = None
        self.stats = {"rest": 0, "ws": 0, "wait": 0.0, "rl": 0, "err": 0, "asyncN": 0, "asyncP50": 0.0}
        self.bridge = AsyncBridge(self.base, {"User-Agent": UA}, err, gate=self)
        self._ts_lock = threading.Lock()
        self._last_ts = 0

    def _next_ts(self) -> int:
        """BingX rejects bursts that reuse the same millisecond timestamp."""
        with self._ts_lock:
            t = int(time.time() * 1000)
            if t <= self._last_ts:
                t = self._last_ts + 1
            self._last_ts = t
            return t

    def start_ws(self, symbols: List[str]) -> None:
        self.hub.start(symbols)

    def _on_px(self, symbol: str, px: float) -> None:
        self.px[symbol] = px
        self.stats["ws"] += 1
        cb = getattr(self, "on_event", None)
        if cb:
            try:
                cb("tick")
            except Exception:
                pass

    def _lane(self, path: str, method: str) -> str:
        if "/trade/order" in path or "/trade/batchOrders" in path or "/trade/closePosition" in path:
            return "order"
        if path.startswith("/openApi/swap") and method != "PUBLIC":
            if "/quote/" in path:
                return "public"
            return "private"
        return "public"

    def _sign(self, params: Dict[str, Any]) -> str:
        """The signature covers the sorted parameters with their RAW values; the request carries the percent-encoded
        query. Signing the encoded text is only right while every value is plain, and a JSON value (batchOrders) is not:
        the exchange then answers 100001 signature mismatch."""
        items = sorted((k, params[k]) for k in params)
        raw = "&".join(f"{k}={v}" for k, v in items)
        sig = hmac.new(self.secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
        qs = urllib.parse.urlencode(items, quote_via=urllib.parse.quote)
        return qs + "&signature=" + sig

    def _take(self, lane: str, path: str = "") -> bool:
        now = time.time()
        until = self.path_cd.get(path, 0.0)
        gate = until
        if lane == "order":
            gate = max(self.cooldown_until, until)
        if now < gate:
            return False
        w = self.buckets[lane].take()
        endpoint = getattr(self, 'path_buckets', {}).get(path)
        if endpoint is not None:
            w += endpoint.take()
        # A concurrent response can begin cooling while this request waits.
        if time.time() < self.path_cd.get(path, 0.0):
            self.stats['wait'] += w
            return False
        self.stats["wait"] += w
        return True

    def _trip(self, path: str, body: Dict[str, Any]) -> None:
        code = body.get("code")
        msg = str(body.get("msg") or "")
        if code == 109421 and any(s in msg.lower() for s in ("order not exist", "order does not exist", "order not found")):
            return  # an absent order is not an API rate-limit refusal
        if "position value for this leverage" in msg.lower():
            return  # one symbol's value step (101209): the order path stays open for every other order
        if code not in RATE_CODES and "rate limit" not in msg.lower() and "100410" not in msg and "frequency limit" not in msg.lower():
            return
        self.stats["rl"] += 1
        wait = 1.2
        m = re.search(r"(?:unblocked after\s*|retry after\s*(?:time:\s*)?)(\d{10,})", msg)
        if m:
            raw = int(m.group(1))
            until = raw / 1000.0 if raw > 10_000_000_000 else float(raw)
            wait = max(0.8, min(900.0, until - time.time() + 0.4))
            self.path_cd[path] = time.time() + wait
        else:
            self.path_cd[path] = time.time() + 8.0
        if "/quote/" in path and getattr(self,"base",None)==BASE:
            market_store.throttle(body.get("retryAfter") or self.path_cd[path]-time.time())
        self.cooldown_until = max(self.cooldown_until, time.time() + min(wait, 12.0))
        self.err.write("rate-limit", path=path, code=code, msg=msg[:180], wait=round(wait, 2))

    def _req(self, method: str, path: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        lane = self._lane(path, method)
        if not self._take(lane, path):
            return {"code": 101209, "msg": "cooling", "error": True, "cooled": True}
        params: Dict[str, Any] = {"timestamp": str(self._next_ts()), "recvWindow": str(RECV)}
        if extra:
            for k, v in extra.items():
                if v is None:
                    continue
                if method == "GET" and path.endswith("/trade/order") and k == "clientOrderID":
                    k = "clientOrderId"  # lookup uses the canonical lower-camel spelling
                    v = str(v).lower()
                params[k] = v if isinstance(v, str) else str(v)
        qs = self._sign(params)
        url = f"{path}?{qs}"
        self.stats["rest"] += 1
        try:
            body = self._http(method, url)
        except Exception as e:
            self.stats["err"] += 1
            self.err.write("http", method=method, path=path, msg=str(e)[:220])
            return {"code": -1, "msg": str(e)[:400], "error": True}
        if isinstance(body, dict) and body.get("code") not in (0, None):
            if body.get("code") not in (100404, 109400, 100001, *SKIP_API_LOG) or "signature" in str(body.get("msg") or "").lower():
                if body.get("code") not in (109400, 100404, *SKIP_API_LOG):
                    self.err.write("api", method=method, path=path, code=body.get("code"), msg=str(body.get("msg"))[:220])
            self._trip(path, body)
        return body if isinstance(body, dict) else {"code": -1, "msg": "bad-json", "error": True}

    def _http(self, method: str, url: str) -> Dict[str, Any]:
        import urllib.request
        import urllib.error
        full = url if url.startswith("http") else self.base + url
        client = getattr(self, "http", None)
        if client is not None and httpx is not None:
            # The signed query is already encoded. Never supply it as params:
            # client-level parameter merging or a second encoding changes its
            # signature, particularly for attached/batch order JSON.
            prepared = None
            try:
                target = urllib.parse.urlsplit(full)
                expected = (target.path + ("?" + target.query if target.query else "")).encode("ascii")
                prepared = client.build_request(method, httpx.URL(full),
                    content=None if method in ("GET", "DELETE") else b"", timeout=HTTP_TIMEOUT_S)
            except Exception:
                pass  # No dispatch occurred; the legacy transport remains safe.
            if prepared is not None and prepared.url.raw_path == expected:
                try:
                    response = client.send(prepared)
                    if response.status_code in (418,429):
                        return {"code":response.status_code,"retryAfter":response.headers.get("Retry-After"),"error":True}
                    return loads(response.content)
                except Exception as exc:
                    # A write may have reached the venue. Return its unknown
                    # outcome for exact-ID reconciliation; never resend it on
                    # the other transport. Exception URLs may contain a signature.
                    return {"code": -1, "msg": type(exc).__name__, "error": True}
        req = urllib.request.Request(
            full,
            method=method,
            data=None if method in ("GET", "DELETE") else b"",
            headers={"X-BX-APIKEY": self.key, "User-Agent": UA},
        )
        try:
            with self._opener.open(req, timeout=HTTP_TIMEOUT_S) as resp:
                return loads(resp.read())
        except urllib.error.HTTPError as e:
            if e.code in (418,429):
                return {"code":e.code,"retryAfter":e.headers.get("Retry-After"),"error":True}
            try:
                return loads(e.read())
            except Exception:
                return {"code": e.code, "msg": str(e)[:400], "error": True}
        except Exception as e:
            return {"code": -1, "msg": str(e)[:400], "error": True}

    def get(self, path: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._req("GET", path, extra)

    def reported_fill_fee(self, leg, opened_at):
        """Read exact own-order commissions only after position settlement."""
        from venue_fill_fees import verified_bingx_fee
        reply = self.get("/openApi/swap/v2/trade/allFillOrders", {
            "tradingUnit": "COIN", "orderId": leg["orderId"],
            "startTs": int(max(0, opened_at-60)*1000), "endTs": int(time.time()*1000)})
        return verified_bingx_fee(reply, leg)

    def post(self, path: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._req("POST", path, extra)

    def delete(self, path: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._req("DELETE", path, extra)

    def reserve_public(self, path: str) -> Optional[float]:
        """A public-GET slot: None while the path is cooling (no request may be sent), else the wait in seconds."""
        if time.time() < self.path_cd.get(path, 0.0):
            return None
        return self.buckets["public"].reserve()

    def public(self, path: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        wait = self.reserve_public(path)
        if wait is None:
            return {"code": 101209, "msg": "cooling", "error": True, "cooled": True}
        if wait > 0:
            self.stats["wait"] += wait
            time.sleep(wait)
        qs = urllib.parse.urlencode(extra or {})
        url = path + (f"?{qs}" if qs else "")
        self.stats["rest"] += 1
        try:
            if self.base == BASE:
                market_store.acquire()
            body = self._http("GET", url)
        except Exception as e:
            self.stats["err"] += 1
            self.err.write("public", path=path, msg=str(e)[:220])
            return {"code": -1, "msg": str(e)[:400], "error": True}
        if isinstance(body, dict) and body.get("code") not in (0, None):
            self._trip(path, body)
        return body if isinstance(body, dict) else {"code": -1, "msg": "bad-json", "error": True}

    def batch_place(self, orders: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not orders:
            return {"code": 0, "data": {"orders": []}}
        chunk = [_batch_numbers(o) for o in orders[:5]]
        return self.post("/openApi/swap/v2/trade/batchOrders", {"batchOrders": dumps(chunk)})

    TRAIL_BATCH = 5                 # stops one batchOrders request may move together
    ENTRY_BATCH = 5                 # orders of one candle one batchOrders request may open together
    def batch_cancel(self, symbol: str, order_ids: List[str]) -> set:
        """Cancel up to ten orders of one symbol in one request: the ids the venue confirms as cancelled. The others are for the caller to ask one by one."""
        if not order_ids:
            return set()
        r = self._req("DELETE", "/openApi/swap/v2/trade/batchOrders", {"symbol": symbol, "orderIdList": "[" + ",".join(str(int(o)) for o in order_ids[:10]) + "]"})
        data = r.get("data") if isinstance(r, dict) and str(r.get("code")) == "0" else None
        rows = data.get("success") if isinstance(data, dict) else None
        return {str(o.get("orderId") or o.get("orderID") or "") for o in rows if isinstance(o, dict)} & set(order_ids) if isinstance(rows, list) else set()

    cancel_replace_ok = True        # False once the venue answered that the endpoint does not exist (BingX mainnet, x01 2026-11-03: 76 refusals in 12 minutes)

    def cancel_replace(self, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.cancel_replace_ok:
            return {"code": 100400, "msg": "cancelReplace unsupported on this venue", "error": True, "unsupported": True}
        r = self.post("/openApi/swap/v2/trade/order/cancelReplace", extra or {})
        if str(r.get("code")) == "100400" and "not exist" in str(r.get("msg") or "").lower():
            self.cancel_replace_ok = False            # never asked again this session: the callers move a stop by placing the new one and cancelling the old
        return r

    def gather_public(self, reqs: List[Tuple[str, Dict[str, Any]]], timeout: float = 4.2) -> List[Tuple[str, Dict[str, Any], Dict[str, Any]]]:
        if not getattr(getattr(self, "bridge", None), "ok", False):
            # no asyncio bridge (httpx is not installed): the same requests in parallel on a small thread pool, through
            # the sync client's own rate gate. Without this every batched public GET (klines, history) came back empty.
            return self._gather_threads(reqs, timeout)
        self.stats["rest"] += len(reqs)
        self.stats["asyncN"] += len(reqs)
        rows = self.bridge.gather(reqs, timeout=timeout)
        snap = self.bridge.latency()
        if snap:
            self.stats["asyncP50"] = snap
        return rows

    def _gather_threads(self, reqs: List[Tuple[str, Dict[str, Any]]], timeout: float) -> List[Tuple[str, Dict[str, Any], Dict[str, Any]]]:
        if not reqs:
            return []
        pool = getattr(self, "_pub_pool", None)
        if pool is None:
            pool = self._pub_pool = concurrent.futures.ThreadPoolExecutor(max_workers=6, thread_name_prefix="bx-pub")
        futs = [(p, e, pool.submit(self.public, p, e)) for p, e in reqs]
        out: List[Tuple[str, Dict[str, Any], Dict[str, Any]]] = []
        end = time.monotonic() + max(0.5, float(timeout)) + 5.0      # each GET has its own 5 s socket timeout
        for p, e, f in futs:
            try:
                out.append((p, e, f.result(timeout=max(0.05, end - time.monotonic()))))
            except Exception as exc:
                out.append((p, e, {"error": True, "msg": f"thread-gather: {str(exc)[:80]}"}))
        return out

    def snapshot(self) -> Dict[str, Any]:
        return {
            "rest": self.stats["rest"],
            "ws": self.stats["ws"],
            "wsOk": bool(self.hub.ok and time.time() - self.hub.last_msg < 8),
            "wsAgeMs": round((time.time() - self.hub.last_msg) * 1000) if self.hub.last_msg else None,
            "rateWaits": round(self.stats["wait"], 3),
            "rateTrips": self.stats["rl"],
            "httpErr": self.stats["err"],
            "asyncN": self.stats.get("asyncN", 0),
            "asyncP50": round(self.stats.get("asyncP50", 0.0), 1),
            "errors": self.err.recent(8),
            "errorN": self.err.n,
        }


class AsyncBridge:
    """Dedicated asyncio loop for parallel public GETs. Orders stay on the sync client."""

    def __init__(self, base: str, headers: Dict[str, str], err: ErrorLog, gate: Any = None) -> None:
        self.base = base.rstrip("/")
        self.headers = headers
        self.err = err
        # the owning FastBingX: its reserve_public (cooldown and token bucket) and trip gate every request
        self.gate = gate
        self.lat: Deque[float] = deque(maxlen=48)
        self.ok = False
        self.loop = None
        self.client = None
        if asyncio is None or httpx is None:
            return
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        t = threading.Thread(target=self._run, name="bx-async", daemon=True)
        t.start()
        self.ready.wait(2.5)

    def _run(self) -> None:
        assert asyncio is not None and httpx is not None and self.loop is not None
        asyncio.set_event_loop(self.loop)
        self.client = httpx.AsyncClient(
            base_url=self.base,
            timeout=httpx.Timeout(3.0, connect=1.4),
            headers=self.headers,
            http2=False,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=20),
        )
        self.ok = True
        self.ready.set()
        self.loop.run_forever()

    def latency(self) -> float:
        if not self.lat:
            return 0.0
        xs = sorted(self.lat)
        return xs[len(xs) // 2]

    def gather(self, reqs: List[Tuple[str, Dict[str, Any]]], timeout: float = 4.2) -> List[Tuple[str, Dict[str, Any], Dict[str, Any]]]:
        if not reqs:
            return []
        if not self.ok or self.loop is None:
            return [(p, e, {"error": True, "msg": "async-offline"}) for p, e in reqs]
        fut = asyncio.run_coroutine_threadsafe(self._gather(reqs), self.loop)
        try:
            return fut.result(timeout)
        except Exception as e:
            # Timed-out batches used to keep running while the caller submitted
            # replacements. Cancel both in-flight reads and queued semaphore work.
            fut.cancel()
            self.err.write("async-gather", msg=str(e)[:200])
            return [(p, e2, {"error": True, "msg": str(e)[:180]}) for p, e2 in reqs]

    async def _gather(self, reqs: List[Tuple[str, Dict[str, Any]]]):
        sem = asyncio.Semaphore(8)

        async def one(path: str, extra: Dict[str, Any]):
            async with sem:
                if self.gate is not None:
                    wait = self.gate.reserve_public(path)
                    if wait is None:   # the path is cooling: no request is sent
                        return path, extra, {"code": 101209, "msg": "cooling", "error": True, "cooled": True}
                    if wait > 0:
                        await asyncio.sleep(wait)   # wait on the loop; never block it
                qs = urllib.parse.urlencode(extra or {})
                url = path + (("?" + qs) if qs else "")
                t0 = time.perf_counter()
                try:
                    if self.base == BASE:
                        await asyncio.to_thread(market_store.acquire)
                    r = await self.client.get(url)
                    if r.status_code in (418,429):
                        body = {"code":r.status_code,"retryAfter":r.headers.get("Retry-After"),"error":True}
                    else:
                        body = loads(r.content) if r.content else {"code": r.status_code, "error": True}
                except Exception as e:
                    return path, extra, {"error": True, "msg": str(e)[:180]}
                self.lat.append((time.perf_counter() - t0) * 1000)
                if not isinstance(body, dict):
                    return path, extra, {"error": True, "msg": "bad-json"}
                if self.gate is not None and body.get("code") not in (0, None):
                    self.gate._trip(path, body)   # a rate-limit reply starts the path cooldown, as on the sync path
                return path, extra, body

        return await asyncio.gather(*[one(p, e) for p, e in reqs])
