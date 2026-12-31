"""Axis, Block and Relate volume with their own evaluation.

Every order carries tags read from what had closed when it was opened:

  block  the number of relations (Set, overall, coin, side, indication, type) whose last `window` results are net
         positive: block counts 1..level
  relate the Set's run of consecutive losses (1, or 2 for two and more)
  axis   the Set's last closes are strong (lane_book.axis_strong)

Each (tag, count) keeps the results of the orders that carried it, per Set and across all Sets (-Overall). A count
adds volume only while its own record passes: PF of its last N results at or over the floor. N is chosen from SIZES
as the one whose gate would have earned the most on that record so far, and is chosen again after every N new
results. A Set with too few results of its own for a count is judged by the -Overall record. Replayed in time order,
so an order never sees a result that closed after it was opened.
"""
from __future__ import annotations

import heapq
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import lane_book

SIZES = (10, 20, 40, 80)
KEEP = 400            # results a record holds
OWN_MIN = 20          # results of its own before a Set's record decides instead of -Overall
RELATE_STEP = 0.5
OVERALL = "*"


class Record:
    """Closed results of one (tag, count, scope), and the evaluation window that fits them."""

    __slots__ = ("nets", "n", "since", "earns")

    def __init__(self) -> None:
        self.nets: List[float] = []
        self.n = 0          # chosen window, 0 = none earns
        self.since = 0      # results since it was chosen
        self.earns = False

    def add(self, net: float, floor: float) -> None:
        self.nets.append(net)
        if len(self.nets) > KEEP:
            del self.nets[:len(self.nets) - KEEP]
        self.since += 1
        if len(self.nets) > SIZES[0] and self.since >= (self.n or SIZES[0]):
            self.choose(floor)

    def choose(self, floor: float) -> None:
        """The window whose gate earned the most on the results that followed it."""
        won, lost = [0.0], [0.0]
        for x in self.nets:
            won.append(won[-1] + (x if x > 0 else 0.0))
            lost.append(lost[-1] - (x if x <= 0 else 0.0))
        best, size = 0.0, 0
        for n in SIZES:
            gain = 0.0
            for i in range(n, len(self.nets)):
                if won[i] > won[i - n] and won[i] - won[i - n] >= floor * (lost[i] - lost[i - n]):
                    gain += self.nets[i]
            if gain > best + 1e-12:
                best, size = gain, n
        self.n, self.earns, self.since = size, size > 0, 0

    def passes(self, floor: float) -> bool:
        if not self.earns or len(self.nets) < self.n:
            return False
        tail = self.nets[-self.n:]
        won, lost = sum(x for x in tail if x > 0), -sum(x for x in tail if x <= 0)
        return won > 0 and won >= floor * lost


class CoordAuto:
    def __init__(self, floor: float = 1.1, window: int = 10, block_ratio: float = 0.25, max_mult: float = 2.5,
                 axis_volume: float = 1.5) -> None:
        self.floor = floor if floor > 0 else 1.1
        self.window, self.block_ratio, self.max_mult = max(3, window), block_ratio, max_mult
        self.axis_volume = max(1.0, axis_volume)
        self.records: Dict[Tuple[str, int, str], Record] = {}
        self.tapes: Dict[Tuple[str, str], List[float]] = {}   # relation -> its latest results
        self.sets: Dict[str, List[float]] = {}                 # Set -> its latest results

    # -- what an order carries when it is opened ----------------------------
    @staticmethod
    def relations(set_id: str, symbol: str, d: int) -> Tuple[Tuple[str, str], ...]:
        head = set_id.split("|")[0]
        return (("config", set_id), ("overall", OVERALL), ("symbol", symbol), ("direction", str(d)),
                ("indication", head.split("@")[0]), ("type", head.rsplit(":", 1)[-1]))

    def tags(self, set_id: str, symbol: str, d: int) -> Dict[str, int]:
        level = 0
        for key in self.relations(set_id, symbol, d):
            tail = self.tapes.get(key, ())[-self.window:]
            if len(tail) >= self.window and sum(tail) > 0:
                level += 1
        nets = self.sets.get(set_id, [])
        run = 0
        for x in reversed(nets):
            if x > 0:
                break
            run += 1
        return {"block": level, "relate": min(run, 2), "axis": int(lane_book.axis_strong(nets[-4:]))}

    def settle(self, set_id: str, symbol: str, d: int, net: float, tags: Dict[str, int]) -> None:
        """One closed result, under the tags its order carried."""
        carried = [("block", k) for k in range(1, tags["block"] + 1)]
        carried += [("relate", tags["relate"])] if tags["relate"] else []
        carried += [("axis", 1)] if tags["axis"] else []
        for tag, count in carried:
            for scope in (set_id, OVERALL):
                rec = self.records.get((tag, count, scope))
                if rec is None:
                    rec = self.records[(tag, count, scope)] = Record()
                rec.add(net, self.floor)
        for key in self.relations(set_id, symbol, d):
            tail = self.tapes.setdefault(key, [])
            tail.append(net)
            del tail[:-self.window]
        nets = self.sets.setdefault(set_id, [])
        nets.append(net)
        del nets[:-60]

    # -- evaluation ----------------------------------------------------------
    def active(self, tag: str, count: int, set_id: str) -> bool:
        own = self.records.get((tag, count, set_id))
        if own is not None and len(own.nets) >= OWN_MIN:
            return own.passes(self.floor)
        overall = self.records.get((tag, count, OVERALL))
        return overall is not None and overall.passes(self.floor)

    def volume(self, set_id: str, tags: Dict[str, int], use: Sequence[str] = ("axis", "block", "relate")) -> float:
        mult = 1.0
        if "block" in use:
            count = next((k for k in range(tags["block"], 0, -1) if self.active("block", k, set_id)), 0)
            mult *= 1.0 + self.block_ratio * count
        if "relate" in use and tags["relate"] and self.active("relate", tags["relate"], set_id):
            mult *= 1.0 + RELATE_STEP * tags["relate"]
        if "axis" in use and tags["axis"] and self.active("axis", 1, set_id):
            mult *= self.axis_volume
        return min(self.max_mult, mult)

    def multiplier(self, set_id: str, symbol: str, d: int,
                   use: Sequence[str] = ("axis", "block", "relate")) -> Tuple[float, int]:
        tags = self.tags(set_id, symbol, d)
        return self.volume(set_id, tags, use), tags["block"]

    # -- history -------------------------------------------------------------
    def replay(self, rows: Iterable[Tuple], until: Optional[int] = None, on_entry: Any = None) -> "CoordAuto":
        """rows: (exit_ms, set_id, symbol, dir, net, entry_ms), in any order; only what had closed by `until`."""
        if until is not None:
            rows = [r for r in rows if r[0] <= until]
        open_: List[Tuple[int, int, Tuple, Dict[str, int]]] = []

        def settle_to(t: float) -> None:
            while open_ and open_[0][0] <= t:
                _, _, row, tags = heapq.heappop(open_)
                self.settle(row[1], row[2], row[3], row[4], tags)

        for k, row in enumerate(sorted(rows, key=lambda r: (r[5], r[0]))):
            settle_to(row[5])
            tags = self.tags(row[1], row[2], row[3])
            if on_entry is not None:
                on_entry(row, tags)  # the order as it is sized, before its own result exists
            heapq.heappush(open_, (row[0], k, row, tags))
        settle_to(float("inf"))
        return self

    def summary(self, top: int = 12) -> Dict[str, Any]:
        out = []
        for (tag, count, scope), rec in self.records.items():
            if scope == OVERALL:
                out.append({"tag": tag, "count": count, "results": len(rec.nets), "window": rec.n,
                            "active": rec.passes(self.floor)})
        return {"floor": self.floor, "counts": sorted(out, key=lambda r: (r["tag"], r["count"]))[:top],
                "sets": len({s for _, _, s in self.records if s != OVERALL})}
