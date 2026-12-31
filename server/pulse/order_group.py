"""The orders of one candle opened together.

`Together` stands in for the venue client while a group of entries opens. Each entry runs `Pulse.place` in a worker of its own, and only the worker that holds the turn runs: every rule of
`place` reads and writes the trader's books one after another, as before. A worker gives the turn away only while it waits for the venue. Entries and stop / target pairs that wait at the
same moment go out in one batchOrders request; every order still has its own client id, its own answer and its own error handling. One by one an order took two requests of the 2.4 a second
the order path allows, about 1.5 - 2.2 s each (x02 2026-12-26: 18 orders of one candle in half a minute)."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List

ORDER = "/openApi/swap/v2/trade/order"
SHARED = ("/openApi/swap/v2/user/positions", "/openApi/swap/v2/trade/openOrders")          # the whole account in one answer
GATHER_S = 0.06          # how long the first waiting order lets the next ones join its request
LOST = {"code": -1, "error": True, "msg": "batch answer names no such order"}


def prefer_entry_side(rows: list) -> list:
    """Keep the queue order within each side while preferring a clear majority side."""
    longs = sum(row[2] > 0 for row in rows)
    shorts = sum(row[2] < 0 for row in rows)
    side = -1 if shorts >= longs + 3 else (1 if longs >= shorts + 3 else 0)
    return [row for row in rows if row[2] == side] + [row for row in rows if row[2] != side] if side else rows


def client_id(row: Dict[str, Any]) -> str:
    return str(row.get("clientOrderID") or row.get("clientOrderId") or "").lower()


class _Ticket:
    def __init__(self, orders: List[Dict[str, Any]], single: bool) -> None:
        self.orders, self.single, self.taken, self.reply = orders, single, False, None


class Together:
    together = True

    def __init__(self, api: Any, size: int) -> None:
        self._api, self._size = api, max(2, int(size))
        self._turn, self._cv = threading.Lock(), threading.Condition()
        self._members: set = set()
        self._held: Dict[int, float] = {}
        self._queue: List[_Ticket] = []
        self._leading = False
        self._joining = 0
        self._reading: Dict[str, Dict[str, Any]] = {}

    def __getattr__(self, name: str) -> Any:
        value = getattr(self._api, name)
        if not callable(value):
            return value
        return lambda *a, **k: self._aside(value, *a, **k)

    def _mine(self) -> bool:
        return threading.get_ident() in self._members

    def _aside(self, call: Callable, *a, **k) -> Any:
        """The call without the turn, so the next worker goes on meanwhile. Threads outside the group pass straight through."""
        if not self._mine():
            return call(*a, **k)
        self._turn.release()
        try:
            return call(*a, **k)
        finally:
            self._turn.acquire()

    def run(self, work: Callable[[], None], workers: int) -> None:
        errors: List[BaseException] = []
        self._joining = max(1, workers)
        self._arrived = threading.local()

        def member() -> None:
            with self._turn:
                self._members.add(threading.get_ident())
                try:
                    work()
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    self._arrive()
                    self._members.discard(threading.get_ident())
                    self._held.pop(threading.get_ident(), None)

        threads = [threading.Thread(target=member, name=f"entry-{i}", daemon=True) for i in range(max(1, workers))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if errors:
            raise errors[0]

    def reserve(self, margin: float, room: float) -> bool:
        """Hold the margin of this order beside those still under way; False when they leave no room for it."""
        me = threading.get_ident()
        if margin + sum(v for k, v in self._held.items() if k != me) > room:
            return False
        self._held[me] = margin
        return True

    def post(self, path: str, body: Dict[str, Any]) -> Dict[str, Any]:
        opens = path == ORDER and body.get("type") == "MARKET" and (body.get("side") == "BUY") == (body.get("positionSide") == "LONG")
        if opens and client_id(body) and self._mine():
            return self._aside(self._send, _Ticket([body], True))
        return self._aside(self._api.post, path, body)

    def batch_place(self, orders: List[Dict[str, Any]]) -> Dict[str, Any]:
        if self._mine() and 0 < len(orders) < self._size and all(client_id(o) for o in orders):
            return self._aside(self._send, _Ticket(list(orders), False))
        return self._aside(self._api.batch_place, orders)

    def get(self, path: str, extra: Any = None) -> Dict[str, Any]:
        if self._mine() and path in SHARED and not extra:
            return self._aside(self._once, path)
        return self._aside(self._api.get, path, extra)

    def _once(self, path: str) -> Dict[str, Any]:
        """One request for all that ask for the same account list at the same moment. Ten orders each asking for the positions ran into the venue's limit, which closed the list for minutes and
        with it every entry (x02 2026-12-26 04:06)."""
        with self._cv:
            read = self._reading.get(path)
            first = read is None
            if first:
                read = self._reading[path] = {}
            else:
                while "reply" not in read:
                    self._cv.wait()
        if first:
            reply = {"code": -1, "error": True, "msg": "list unavailable"}
            try:
                reply = self._api.get(path)
            finally:
                with self._cv:
                    read["reply"] = reply
                    self._reading.pop(path, None)
                    self._cv.notify_all()
        return read["reply"]

    def _arrive(self) -> None:
        """A worker either submits its first entry or exits without one."""
        with self._cv:
            if self._joining and not getattr(self._arrived, "done", False):
                self._arrived.done = True
                self._joining -= 1
                self._cv.notify_all()

    def _send(self, ticket: _Ticket) -> Dict[str, Any]:
        with self._cv:
            self._queue.append(ticket)
            if ticket.single:
                self._arrive()
            self._cv.notify_all()
        while True:
            with self._cv:
                while ticket.taken and ticket.reply is None or not ticket.taken and self._leading:
                    self._cv.wait()
                if ticket.reply is not None:
                    return ticket.reply
                self._leading = True
                # A full first batch can return before the remaining workers even start.
                # Gather the first wave before dispatch, bounded for slow account reads.
                if ticket.single and self._joining and all(t.single for t in self._queue):
                    self._cv.wait_for(lambda: not self._joining or any(not t.single for t in self._queue), 0.25)
                elif not ticket.single:
                    self._cv.wait_for(lambda: sum(len(t.orders) for t in self._queue) >= self._size, GATHER_S)
                batch, n = [], 0
                while self._queue and n + len(self._queue[0].orders) <= self._size:
                    t = self._queue.pop(0)
                    t.taken = True
                    n += len(t.orders)
                    batch.append(t)
                self._leading = False
                self._cv.notify_all()
            try:
                replies = self._answers(batch)
            except Exception:
                replies = [{"code": -1, "error": True, "msg": "order response unavailable"} for _ in batch]
            with self._cv:
                for t, reply in zip(batch, replies):
                    t.reply = reply
                self._cv.notify_all()

    def _alone(self, t: _Ticket) -> Dict[str, Any]:
        try:
            return self._api.post(ORDER, t.orders[0]) if t.single else self._api.batch_place(t.orders)
        except Exception:
            return {"code": -1, "error": True, "msg": "order response unavailable"}       # it may have arrived: looked up by its id, never sent twice

    def _answers(self, batch: List[_Ticket]) -> List[Dict[str, Any]]:
        if len(batch) == 1:
            return [self._alone(batch[0])]
        r = self._api.batch_place([o for t in batch for o in t.orders])
        r = r if isinstance(r, dict) else dict(LOST)
        data = r.get("data") or {}
        rows = data.get("orders") if isinstance(data, dict) else data
        rows = {client_id(o): o for o in rows if isinstance(o, dict) and client_id(o)} if isinstance(rows, list) else {}
        if r.get("cooled") or r.get("error") or r.get("code") == -1:
            return [dict(r) for _ in batch]                     # held back by our own client, or unknown: the same for every order in it
        if r.get("code") not in (0, "0", None) and not rows:
            return [self._alone(t) for t in batch]              # refused as a whole: each alone, where a refusal has its rule and concerns nobody else
        self._fills(batch, rows)
        out = []
        for t in batch:
            mine = [rows[client_id(o)] for o in t.orders if client_id(o) in rows]
            if not t.single:
                out.append({**r, "code": 0, "data": {"orders": mine}})
            elif not mine:
                out.append(dict(LOST))
            elif mine[0].get("code") not in (0, "0", None, ""):
                out.append({"code": mine[0]["code"], "msg": str(mine[0].get("msg") or "")})
            else:
                out.append({"code": 0, "data": {"order": mine[0]}})
        return out

    def _fills(self, batch: List[_Ticket], rows: Dict[str, Dict[str, Any]]) -> None:
        """The batch answer names the orders, not their fills: one read of the newest orders tells them all. What it does not name yet, `place` asks for by its id."""
        want = {client_id(t.orders[0]) for t in batch if t.single} & {c for c, o in rows.items() if o.get("code") in (0, "0", None, "") and not float(o.get("avgPrice") or 0)}
        if not want or not getattr(self._api, "LISTS_FIRED_ORDERS", False):
            return
        try:
            reply = self._api.get("/openApi/swap/v2/trade/allOrders", {"limit": 500, "startTime": int((time.time() - 60) * 1000)})
            for o in (reply.get("data") or {}).get("orders") or ():
                if client_id(o) in want and str(o.get("status") or "").upper() == "FILLED":
                    rows[client_id(o)] = o
        except Exception:
            return
