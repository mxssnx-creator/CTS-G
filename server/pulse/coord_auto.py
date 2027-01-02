"""Axis, Block, Block -Overall and Relate volume, Block and Relate by the rules of the main branch.

Every order carries what had closed when it was opened. Four independent types:

  block    rounds per Set (or per Set and coin), block counts 1..12 (main: block_rounds / hour_book._Round): results of n orders
           form a block; a first block that lost raises the next orders by one step, every further block that ends
           while the lane is not net positive raises by one more (at most steps - 1, the highest is held), and it is back at one volume with
           the result that makes the net since that block positive
  overall  Block -Overall: the same rounds per coin, side, TP step and stop, across Sets
  relate   per Set (main: hour_book._Relate): the losses since the last recovery and the net since then; volume
           1 + ratio x min(RELATE_STEPS, losses); recovered when that net is zero or above. The ratio is the one of
           RELATE_RATIOS whose orders of this Set had the best PF, and none while none beats no raise. With
           relate_once one order asks a loss back until the Set closes again
  axis     the Set's last closes are strong (lane_book.axis_strong)

A Block count raises while the PF of what its raises brought (newest AUTO_N) is at least AUTO_PF; with fewer than
AUTO_MIN results it is on. Every count that raises adds step x level, and the types add up:

  volume = 1 + block steps + overall steps + relate + (axis_volume - 1),  never over max_mult

Replayed in time order, so an order never sees a result that closed after it was opened. `stats` keeps, per type and
count, the orders it raised and what the added volume earned.
"""
from __future__ import annotations

import heapq
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import lane_book

SIZES = (10, 20, 40, 80)   # Axis evaluation windows
COUNTS = tuple(range(1, 13))
STEPS = 3                  # Block: one volume and two raised steps
AUTO_N, AUTO_MIN, AUTO_PF = 30, 15, 1.0
RELATE_RATIOS = (0.25, 0.5, 1.0)
RELATE_STEPS, RELATE_MIN, RELATE_SEEN = 2, 5, 60
OVERALL = "*"
TYPES = ("block", "overall", "relate", "axis")
_STOP = re.compile(r"#([0-9.]+)")
_STEP = re.compile(r"\|s([0-9.]+)\|")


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


class Round:
    """One Block procedure (main's hour_book._Round): blocks of n closed results."""

    __slots__ = ("n", "top", "count", "sum", "net", "level")

    def __init__(self, n: int, top: int = STEPS - 1) -> None:
        self.n, self.top, self.count, self.sum, self.net, self.level = n, top, 0, 0.0, 0.0, 0

    def push(self, net: float) -> None:
        self.sum += net
        self.count += 1
        if self.level:
            self.net += net
            if self.net > 0:  # net positive: one volume again, and a new block
                self.level, self.net, self.sum, self.count = 0, 0.0, 0.0, 0
                return
        if self.count == self.n:
            if self.level:
                self.level = min(self.top, self.level + 1)
            elif self.sum < 0 and self.top:
                self.level, self.net = 1, self.sum
            self.sum, self.count = 0.0, 0


class Relate:
    """The Relate state of one Set (main's hour_book._Relate)."""

    __slots__ = ("losses", "net", "seen", "said")

    def __init__(self) -> None:
        self.losses = [0] * len(RELATE_RATIOS)
        self.net = [0.0] * len(RELATE_RATIOS)
        self.seen: List[Tuple[float, Tuple[float, ...]]] = []
        self.said: Optional[int] = None  # the chosen ratio, until the next result

    def volumes(self) -> Tuple[float, ...]:
        return tuple(1.0 + r * min(RELATE_STEPS, n) for r, n in zip(RELATE_RATIOS, self.losses))

    def choose(self) -> int:
        """The ratio this Set uses now, -1 = none."""
        if self.said is None:
            self.said = self._choose()
        return self.said

    def _choose(self) -> int:
        if len(self.seen) < RELATE_MIN:
            return -1

        def pf(k: int) -> float:
            rows = [net * (vols[k] if k >= 0 else 1.0) for net, vols in self.seen]
            return sum(x for x in rows if x > 0) / max(-sum(x for x in rows if x < 0), 1e-12)

        best = max(range(len(RELATE_RATIOS)), key=pf)
        return best if pf(best) > max(1.0, pf(-1)) else -1

    def push(self, net: float, vols: Tuple[float, ...]) -> None:
        self.said = None
        self.seen.append((net, vols))
        del self.seen[:-RELATE_SEEN]
        for k, volume in enumerate(vols):
            if net < 0:
                self.losses[k] += 1
                self.net[k] += net * volume
            elif self.losses[k]:
                self.net[k] += net * volume
                if self.net[k] >= 0:
                    self.losses[k], self.net[k] = 0, 0.0


class CoordAuto:
    def __init__(self, floor: float = 1.1, window: int = 10, block_ratio: float = 0.1, max_mult: float = 2.5,
                 axis_volume: float = 1.5, overall_ratio: Optional[float] = None, sizes: Sequence[int] = SIZES,
                 own_min: int = 0, relate_once: bool = False, steps: int = STEPS, block_scope: str = "set") -> None:
        self.floor = floor if floor > 0 else 1.1  # Axis records
        self.steps = max(2, min(12, int(steps)))  # volume levels of a Block lane: one and steps - 1 raised
        self.block_scope = block_scope             # "set": one lane per Set across coins, "coin": per Set and coin
        self.paid: Dict[Tuple[str, int, str], bool] = {}  # Auto verdicts, until the next result of that record
        self.block_ratio, self.max_mult = block_ratio, max_mult
        self.overall_ratio = block_ratio if overall_ratio is None else overall_ratio
        self.axis_volume = max(1.0, axis_volume)
        self.sizes = tuple(sorted(int(n) for n in sizes)) or SIZES
        self.own_min = own_min or 2 * self.sizes[0]
        self.relate_once, self.asked = relate_once, set()
        self.rounds: Dict[Tuple[str, str], List[Round]] = {}   # (type, lane) -> one round per count
        self.said: Dict[Tuple[str, int, str], List[float]] = {}  # (type, count, scope) -> what its raises brought
        self.relates: Dict[str, Relate] = {}
        self.records: Dict[Tuple[str, int, str], Record] = {}   # Axis
        self.sets: Dict[str, List[float]] = {}
        self.stats: Dict[Tuple[str, int], List[float]] = {}     # (type, count) -> orders, won, lost on added volume

    # -- what an order carries when it is opened ----------------------------
    def lanes(self, set_id: str, symbol: str, d: int) -> Dict[str, Tuple[str, str]]:
        step = _STEP.search(set_id)
        return {"block": ("block", set_id if self.block_scope == "set" else f"{set_id}~{symbol}"),
                "overall": ("overall", f"{symbol}~{d}~{step.group(1) if step else ''}~{stop_of(set_id)}")}

    def tags(self, set_id: str, symbol: str, d: int) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for tag, key in self.lanes(set_id, symbol, d).items():
            rounds = self.rounds.get(key)
            out[tag] = {r.n: r.level for r in rounds if r.level} if rounds else {}
        rel = self.relates.get(set_id)
        out["relate"] = (rel.volumes(), rel.choose()) if rel else ((), -1)
        out["axis"] = int(lane_book.axis_strong(self.sets.get(set_id, [])[-4:]))
        return out

    # -- evaluation ----------------------------------------------------------
    def _scope(self, tag: str, set_id: str) -> str:
        return set_id if tag == "block" else OVERALL

    def raises(self, tag: str, count: int, set_id: str) -> bool:
        """Auto: a count raises while what its raises brought holds AUTO_PF."""
        key = (tag, count, self._scope(tag, set_id))
        got = self.paid.get(key)
        if got is None:
            rows = self.said.get(key, ())
            won, lost = sum(x for x in rows if x > 0), -sum(x for x in rows if x < 0)
            got = self.paid[key] = len(rows) < AUTO_MIN or won >= AUTO_PF * lost
        return got

    def added(self, set_id: str, tags: Dict[str, Any],
              use: Sequence[str] = TYPES) -> Dict[Tuple[str, int], float]:
        """Volume each (type, count) adds to an order with these tags, cut off at the ceiling."""
        out: Dict[Tuple[str, int], float] = {}
        room = self.max_mult - 1.0

        def add(key: Tuple[str, int], step: float) -> None:
            nonlocal room
            step = min(step, room)
            if step > 1e-12:
                out[key] = step
                room -= step

        for tag, ratio in (("block", self.block_ratio), ("overall", self.overall_ratio)):
            if tag in use and ratio > 0:
                for count, level in sorted(tags[tag].items()):
                    if self.raises(tag, count, set_id):
                        add((tag, count), ratio * level)
        vols, k = tags["relate"]
        if "relate" in use and k >= 0 and vols[k] > 1.0 and not (self.relate_once and set_id in self.asked):
            add(("relate", k + 1), vols[k] - 1.0)
        if "axis" in use and tags["axis"]:
            rec = self.records.get(("axis", 1, set_id))
            if rec is None or len(rec.nets) < self.own_min:
                rec = self.records.get(("axis", 1, OVERALL))
            if rec is not None and rec.passes(self.floor):
                add(("axis", 1), self.axis_volume - 1.0)
        return out

    def _ask(self, set_id: str, added: Dict[Tuple[str, int], float]) -> None:
        if self.relate_once and any(tag == "relate" for tag, _ in added):
            self.asked.add(set_id)

    def volume(self, set_id: str, tags: Dict[str, Any], use: Sequence[str] = TYPES) -> float:
        return 1.0 + sum(self.added(set_id, tags, use).values())

    def multiplier(self, set_id: str, symbol: str, d: int, use: Sequence[str] = TYPES) -> Tuple[float, int]:
        """(volume, block counts that add to it) of an order opened now."""
        got = self.added(set_id, self.tags(set_id, symbol, d), use)
        self._ask(set_id, got)
        return 1.0 + sum(got.values()), sum(1 for tag, _ in got if tag in ("block", "overall"))

    # -- results --------------------------------------------------------------
    def settle(self, set_id: str, symbol: str, d: int, net: float, tags: Dict[str, Any],
               added: Optional[Dict[Tuple[str, int], float]] = None) -> None:
        """One closed result, under what its order carried and the volume each type added to it."""
        for tag, key in self.lanes(set_id, symbol, d).items():
            for count, level in tags.get(tag, {}).items():  # judged raised or not: the count's own evidence
                mine = (tag, count, self._scope(tag, set_id))
                self.paid.pop(mine, None)
                rows = self.said.setdefault(mine, [])
                rows.append(level * net)
                del rows[:-AUTO_N]
            rounds = self.rounds.get(key)
            if rounds is None:
                rounds = self.rounds[key] = [Round(n, self.steps - 1) for n in COUNTS]
            for r in rounds:
                r.push(net)
        rel = self.relates.get(set_id)
        if rel is None:
            rel = self.relates[set_id] = Relate()
        vols = tags.get("relate", ((), -1))[0]
        rel.push(net, vols or (1.0,) * len(RELATE_RATIOS))
        if tags.get("axis"):
            for scope in (set_id, OVERALL):
                rec = self.records.get(("axis", 1, scope))
                if rec is None:
                    rec = self.records[("axis", 1, scope)] = Record(self.sizes)
                rec.add(net, self.floor)
        for key, extra in (added or {}).items():
            row = self.stats.setdefault(key, [0.0, 0.0, 0.0])
            row[0] += 1
            row[1 if net > 0 else 2] += abs(net) * extra
        self.asked.discard(set_id)
        nets = self.sets.setdefault(set_id, [])
        nets.append(net)
        del nets[:-60]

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
        """Per type and count: the orders it raised, the PF and net of the added volume, and what is raised now."""
        counts = []
        up: Dict[Tuple[str, int], int] = {}
        for (tag, _), rounds in self.rounds.items():
            for r in rounds:
                if r.level:
                    up[(tag, r.n)] = up.get((tag, r.n), 0) + 1
        for tag, count in sorted(set(up) | set(self.stats)):
            orders, won, lost = self.stats.get((tag, count), (0.0, 0.0, 0.0))
            counts.append({"tag": tag, "count": count, "raised": int(orders), "addedNet": round((won - lost) * 100, 3),
                           "addedPf": round(won / lost, 3) if lost > 0 else None, "passing": up.get((tag, count), 0)})
        return {"floor": self.floor, "counts": counts, "sets": len(self.relates)}
