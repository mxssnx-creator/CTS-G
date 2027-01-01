"""Axis, Block, Block -Overall and Relate volume, each with its own evaluation.

Every order carries tags read from what had closed when it was opened:

  level  the number of relations (Set, overall, coin, side, indication, type) whose last `window` results are net
         positive: block counts 1..level apply to the order
  relate the Set's run of consecutive losses (1, or 2 for two and more); with relate_once one order asks a Set's loss run back
  axis   the Set's last closes are strong (lane_book.axis_strong)

Four independent types, each count with a record of the orders that carried it:

  block    one record per (count, Set): a Set earns its own counts
  overall  Block -Overall: one record per (count, stop ratio) across all Sets, and per count across everything while
           a stop ratio has too few results
  relate   per (run, Set), else across all Sets
  axis     per Set, else across all Sets

A count adds volume only while its record passes: PF of its last N results at or over the floor. N is chosen from
`sizes` as the one whose gate would have earned the most on that record so far, and is chosen again after every N new
results. Every count that passes adds its own step, and the types add up:

  volume = 1 + block_ratio x passing Set counts + overall_ratio x passing -Overall counts
             + 0.5 x run (Relate) + (axis_volume - 1),  never over max_mult

Replayed in time order, so an order never sees a result that closed after it was opened. `stats` keeps, per type and
count, the orders it raised and what the added volume earned.
"""
from __future__ import annotations

import heapq
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import lane_book

SIZES = (10, 20, 40, 80)   # longer windows adapted too slowly: on Nov and Dec they earned about half
RELATE_STEP = 0.5
OVERALL = "*"
TYPES = ("block", "overall", "relate", "axis")
_STOP = re.compile(r"#([0-9.]+)")


def stop_of(set_id: str) -> str:
    """The Set's stop ratio as named ("x:lib:name#0.8only@15m:follow|s21|S"), or "" without one."""
    got = _STOP.search(set_id)
    return got.group(1) if got else ""


class Record:
    """Closed results of one (type, count, scope), and the evaluation window that fits them."""

    __slots__ = ("nets", "n", "since", "earns", "sizes")

    def __init__(self, sizes: Sequence[int] = SIZES) -> None:
        self.nets: List[float] = []
        self.sizes = tuple(sizes)
        self.n = 0          # chosen window, 0 = none earns
        self.since = 0      # results since it was chosen
        self.earns = False

    def add(self, net: float, floor: float) -> None:
        self.nets.append(net)
        keep = 4 * self.sizes[-1]
        if len(self.nets) > keep:
            del self.nets[:len(self.nets) - keep]
        self.since += 1
        if len(self.nets) > self.sizes[0] and self.since >= (self.n or self.sizes[0]):
            self.choose(floor)

    def choose(self, floor: float) -> None:
        """The window whose gate earned the most on the results that followed it."""
        won, lost = [0.0], [0.0]
        for x in self.nets:
            won.append(won[-1] + (x if x > 0 else 0.0))
            lost.append(lost[-1] - (x if x <= 0 else 0.0))
        best, size = 0.0, 0
        for n in self.sizes:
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
                 axis_volume: float = 1.5, overall_ratio: Optional[float] = None, sizes: Sequence[int] = SIZES,
                 own_min: int = 0, relate_once: bool = False) -> None:
        self.floor = floor if floor > 0 else 1.1
        self.window, self.block_ratio, self.max_mult = max(3, window), block_ratio, max_mult
        self.overall_ratio = block_ratio if overall_ratio is None else overall_ratio
        self.axis_volume = max(1.0, axis_volume)
        self.sizes = tuple(sorted(int(n) for n in sizes)) or SIZES
        self.own_min = own_min or 2 * self.sizes[0]  # results before a scope's own record decides
        # a Set's loss is asked back by one order: until that Set closes again, further orders get no Relate volume
        self.relate_once, self.asked = relate_once, set()
        self.records: Dict[Tuple[str, int, str], Record] = {}
        self.tapes: Dict[Tuple[str, str], List[float]] = {}   # relation -> its latest results
        self.sets: Dict[str, List[float]] = {}                 # Set -> its latest results
        self.stats: Dict[Tuple[str, int], List[float]] = {}    # (type, count) -> orders, won, lost on added volume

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

    def _keys(self, set_id: str, tags: Dict[str, int]) -> List[Tuple[str, int, Tuple[str, ...]]]:
        """(type, count, scopes) the order belongs to; the first scope with enough results decides."""
        stop = "sl" + stop_of(set_id)
        out: List[Tuple[str, int, Tuple[str, ...]]] = []
        for k in range(1, tags["block"] + 1):
            out.append(("block", k, (set_id,)))
            out.append(("overall", k, (stop, OVERALL)))
        if tags["relate"]:
            out.append(("relate", tags["relate"], (set_id, OVERALL)))
        if tags["axis"]:
            out.append(("axis", 1, (set_id, OVERALL)))
        return out

    def _record(self, tag: str, count: int, scope: str) -> Record:
        rec = self.records.get((tag, count, scope))
        if rec is None:
            rec = self.records[(tag, count, scope)] = Record(self.sizes)
        return rec

    def settle(self, set_id: str, symbol: str, d: int, net: float, tags: Dict[str, int],
               added: Optional[Dict[Tuple[str, int], float]] = None) -> None:
        """One closed result, under the tags its order carried and the volume each type added to it."""
        for tag, count, scopes in self._keys(set_id, tags):
            for scope in scopes:
                self._record(tag, count, scope).add(net, self.floor)
        for key, extra in (added or {}).items():
            row = self.stats.setdefault(key, [0.0, 0.0, 0.0])
            row[0] += 1
            row[1 if net > 0 else 2] += abs(net) * extra
        for key in self.relations(set_id, symbol, d):
            tail = self.tapes.setdefault(key, [])
            tail.append(net)
            del tail[:-self.window]
        self.asked.discard(set_id)
        nets = self.sets.setdefault(set_id, [])
        nets.append(net)
        del nets[:-60]

    # -- evaluation ----------------------------------------------------------
    def active(self, tag: str, count: int, scopes: Sequence[str]) -> bool:
        for i, scope in enumerate(scopes):
            rec = self.records.get((tag, count, scope))
            if rec is not None and (len(rec.nets) >= self.own_min or i == len(scopes) - 1):
                return rec.passes(self.floor)
        return False

    def added(self, set_id: str, tags: Dict[str, int],
              use: Sequence[str] = TYPES) -> Dict[Tuple[str, int], float]:
        """Volume each passing (type, count) adds to an order with these tags, cut off at the ceiling."""
        steps = {"block": self.block_ratio, "overall": self.overall_ratio,
                 "relate": RELATE_STEP * tags["relate"], "axis": self.axis_volume - 1.0}
        out: Dict[Tuple[str, int], float] = {}
        room = self.max_mult - 1.0
        for tag, count, scopes in self._keys(set_id, tags):
            if tag == "relate" and self.relate_once and set_id in self.asked:
                continue
            step = min(steps[tag], room)
            if tag in use and step > 0 and self.active(tag, count, scopes):
                out[(tag, count)] = step
                room -= step
        return out

    def _ask(self, set_id: str, added: Dict[Tuple[str, int], float]) -> None:
        if self.relate_once and any(tag == "relate" for tag, _ in added):
            self.asked.add(set_id)

    def volume(self, set_id: str, tags: Dict[str, int], use: Sequence[str] = TYPES) -> float:
        return 1.0 + sum(self.added(set_id, tags, use).values())

    def multiplier(self, set_id: str, symbol: str, d: int, use: Sequence[str] = TYPES) -> Tuple[float, int]:
        """(volume, block counts that add to it) of an order opened now."""
        got = self.added(set_id, self.tags(set_id, symbol, d), use)
        self._ask(set_id, got)
        return 1.0 + sum(got.values()), sum(1 for tag, _ in got if tag in ("block", "overall"))

    # -- history -------------------------------------------------------------
    def replay(self, rows: Iterable[Tuple], until: Optional[int] = None, on_entry: Any = None,
               use: Sequence[str] = TYPES) -> "CoordAuto":
        """rows: (exit_ms, set_id, symbol, dir, net, entry_ms), in any order; only what had closed by `until`."""
        if until is not None:
            rows = [r for r in rows if r[0] <= until]
        open_: List[tuple] = []

        def settle_to(t: float) -> None:
            while open_ and open_[0][0] <= t:
                _, _, row, tags, added = heapq.heappop(open_)
                self.settle(row[1], row[2], row[3], row[4], tags, added)

        for k, row in enumerate(sorted(rows, key=lambda r: (r[5], r[0]))):
            settle_to(row[5])
            tags = self.tags(row[1], row[2], row[3])
            added = self.added(row[1], tags, use)
            self._ask(row[1], added)
            if on_entry is not None:
                on_entry(row, tags, added)  # the order as it is sized, before its own result exists
            heapq.heappush(open_, (row[0], k, row, tags, added))
        settle_to(float("inf"))
        return self

    def summary(self) -> Dict[str, Any]:
        """Per type and count: the orders it raised, the PF and net of the added volume, and what is passing now."""
        counts = []
        for tag, count in sorted({(t, c) for t, c, _ in self.records} | set(self.stats)):
            scoped = [(s, r) for (t, c, s), r in self.records.items() if (t, c) == (tag, count)]
            orders, won, lost = self.stats.get((tag, count), (0.0, 0.0, 0.0))
            counts.append({"tag": tag, "count": count, "raised": int(orders), "addedNet": round((won - lost) * 100, 3),
                           "addedPf": round(won / lost, 3) if lost > 0 else None,
                           "passing": sum(1 for s, r in scoped if r.passes(self.floor)), "scopes": len(scoped),
                           "results": max((len(r.nets) for _, r in scoped), default=0),
                           "window": max((r.n for _, r in scoped), default=0)})
        return {"floor": self.floor, "counts": counts, "sizes": list(self.sizes),
                "sets": len({s for t, _, s in self.records if t == "block"})}
