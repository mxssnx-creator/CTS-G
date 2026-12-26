"""Live record per order source, taken from the exchange's own fills, and the
guard on it: a source whose last closed trades read under the floor PF places
no new entries until those results age out.

The fills are the only record that sees every close: exchange-side stops,
closes while the engine was down and manual closes included.
"""
from __future__ import annotations

import collections
from typing import Any, Dict, Iterable, List, Tuple

DAY_MS = 86_400_000


def source(cid: str, tag: str) -> str:
    """"i" Signals, "g" General, "" anything else (core lots, foreign)."""
    c, t = str(cid or "").lower(), tag.lower()
    if not c.startswith(t) or len(c) < len(t) + 2 or c[len(t)] not in "ob":
        return ""
    return c[len(t) + 1] if c[len(t) + 1] in "ig" else ""


def trades(orders: Iterable[Dict[str, Any]], tag: str) -> List[Tuple[int, str, float]]:
    """(close ms, source, net USDT) of every closed part, first in first out."""
    rows = sorted((o for o in orders if float(o.get("executedQty") or 0) > 0),
                  key=lambda o: (int(o.get("updateTime") or 0), str(o.get("orderId"))))
    book: Dict[tuple, List[list]] = collections.defaultdict(list)
    out: List[Tuple[int, str, float]] = []
    for o in rows:
        q, px = float(o["executedQty"]), float(o["avgPrice"])
        fee, side = abs(float(o.get("commission") or 0)), o["positionSide"]
        key = (o["symbol"], side)
        if (o["side"] == "BUY") == (side == "LONG"):
            # core lots are booked too, so their closes never consume a source's
            book[key].append([q, q, px, fee, source(o.get("clientOrderId") or o.get("clientOrderID"), tag)])
            continue
        left = q
        while left > 1e-9 and book[key]:
            lot = book[key][0]
            take = min(left, lot[0])
            net = (px - lot[2]) * take * (1 if side == "LONG" else -1) - lot[3] * take / lot[1] - fee * take / q
            if lot[4]:
                out.append((int(o["updateTime"]), lot[4], net))
            lot[0] -= take
            left -= take
            if lot[0] <= 1e-9:
                book[key].pop(0)
    return out


def held(rows: List[Tuple[int, str, float]], src: str, now_ms: int, n: int, floor: float) -> bool:
    """The last `n` closes of this source in the last 24 h read under `floor`."""
    nets = [net for t, s, net in rows if s == src and t > now_ms - DAY_MS]
    if n <= 0 or len(nets) < n:
        return False
    nets = nets[-n:]
    win, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x <= 0)
    return win < floor * loss
