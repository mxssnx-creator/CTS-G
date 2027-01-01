"""Causal Last-N stage sets backed by ordered references to their Base tape."""
from __future__ import annotations

from array import array
from bisect import bisect_left
from collections import OrderedDict
import hashlib
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from itertools import product
import math
import re
import weakref
from typing import Callable, NamedTuple, Sequence

import auto_set_pf
import fastcore

try:
    import numpy as np
except ImportError:
    np = None

STAGES = ("base", "main", "real", "exec")
BASE_LONG = (10, 20, 30, 40, 50)
BASE_SHORT = (4, 6, 8, 9, 12, 15, 16)  # accept existing saved profiles as well as the current default
BASE_SHORT_DEFAULT = (6, 9, 12, 15)
SHORT = (4, 8, 12, 16)
LATE_SHORT = (*SHORT, 20, 24, 28, 30)
EXEC_SHORT = (20,)
EXEC_CHOICES = tuple(sorted((*LATE_SHORT, 5, 10, 15)))
LAST = tuple(range(1, 11))        # the newest results a window may ask for on their own (owner 2026-12-25: 1-10, was 1-5)
LAST_DEFAULT = LAST[:5]           # without a list of its own: all ten would be sixteen times the paths of the 1-minute grid
SIGN_MODES = ("positive", "negative")
NEG_EPS = 1e-12
BLOCK_NAMES = ("long", "short", "last")
# Bound each fit on busy Sets. Both halves still need independent sample support.
MAX_WINDOW_OBSERVATIONS = 256
# Fits a shared (simulator) floor cache keeps per Set: every entry hour of the history of every block rule of every parent
# (performance 2026-12-17: 128 evicted fits that the next slot asked again; with the 1-minute execution cycle 2048 still thrashed: a walk
# asks every entry hour of a Set in order, so an LRU smaller than one walk serves nothing. 300 sampled Sets x 20 minutes: 2048 -> 206,678
# fits / 24.1 s, unbounded -> 76,566 / 14.6 s, identical verdicts, largest Set 11,188 entries).
FLOOR_CACHE_SIZE = 16384
# Child tapes (and with them their masks) kept per StageHistory. The engine keeps 128; the simulator, which evaluates one
# history at every query minute, raises it (stage_eval): a walk of the x01 grid touches more than 128 children per query.
CHILD_CACHE_SIZE = 128


class Window(NamedTuple):
    long: int
    short: int
    last: int
    last_mode: str
    short_mode: str

    @property
    def need(self) -> int:
        return self.long + self.short + self.last


Path = tuple[Window, ...]


class StageOptions(NamedTuple):
    long_modes: tuple[str, ...]
    shorts: tuple[int, ...]
    lasts: tuple[int, ...]
    last_modes: tuple[str, ...]
    short_modes: tuple[str, ...]
    long_only: bool = False


@dataclass(frozen=True)
class StageGrid:
    longs: tuple[int, ...]
    options: tuple[StageOptions, ...]
    stress_2bp: bool = False
    main_halves: bool = False
    stress_bps: float = 2.
    half_size: int = 5
    parallel: tuple[str, ...] = ()
    continuous: bool = False

    @property
    def stress_cost(self):
        return self.stress_bps / 10000 if self.stress_2bp else 0.

    @classmethod
    def from_settings(cls, raw) -> StageGrid | None:
        if raw is None or raw is False:
            return None
        if not isinstance(raw, dict):
            raise ValueError("stageLastN must be an object")
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("stageLastN.enabled must be a boolean")
        if not enabled:
            return None
        if any(type(raw.get(k, False)) is not bool for k in ("stress2bp","mainHalves","continuous")):
            raise ValueError("Invalid stage tactic")
        bp = raw.get("stressBps",2.)
        half = raw.get("mainHalfSize",5)
        if type(bp) not in (int,float) or bp not in (.5,1.,1.5,2.) or type(half) is not int or half not in (2,3,4,5):
            raise ValueError("Invalid stage filter parameters")
        profiles = raw.get("parallel", ())
        if (not isinstance(profiles,(tuple,list)) or
                any(k not in ("activity","stable03") for k in profiles) or len(set(profiles))!=len(profiles)):
            raise ValueError("Invalid parallel stage profiles")
        if set(raw) - {"continuous", "parallel", "enabled", "stress2bp", "mainHalves", "stressBps", "mainHalfSize", *STAGES}:
            raise ValueError("Unknown stageLastN field")

        def counts(config, key, choices, defaults=None):
            values = config.get(key, choices if defaults is None else defaults)
            if not isinstance(values, (tuple, list)) or not values or any(
                type(n) is not int or n not in choices for n in values
            ) or len(set(values)) != len(values):
                raise ValueError(f"Invalid {key} choices in stageLastN")
            return tuple(sorted(values))

        def modes(config, key, defaults, stage):
            values = config.get(key, defaults)
            if not isinstance(values, (list, tuple)) or not values or any(
                value not in defaults for value in values
            ) or len(values) != len(set(values)):
                raise ValueError(f"Invalid stageLastN.{stage}.{key}")
            return tuple(mode for mode in defaults if mode in values)

        longs, stages = BASE_LONG, []
        for stage in STAGES:
            config = raw.get(stage, {})
            is_base = stage == "base"
            if not isinstance(config, dict) or set(config) - {"longOnly", "short", "last", "lastModes", "shortModes", "long" if is_base else "longModes"}:
                raise ValueError(f"Invalid stageLastN.{stage} options")
            if is_base:
                longs = counts(config, "long", (0,12,*BASE_LONG), BASE_LONG)
            long_modes = () if is_base else modes(config, "longModes", ("none", "inherit"), stage)
            long_only = config.get("longOnly", not config)
            if type(long_only) is not bool:
                raise ValueError("Invalid longOnly option")
            if is_base:
                shorts = counts(config, "short", (0,*BASE_SHORT), BASE_SHORT_DEFAULT)
            elif stage == "exec":
                # The terminal short block is the owner's explicit final gate.
                # Keep the broader supported menu for custom policies, but use
                # only Short-20 when an enabled grid has no saved choice.
                shorts = counts(config, "short", (0,*EXEC_CHOICES), EXEC_SHORT)
            else:
                choices = LATE_SHORT if stage == "real" else SHORT
                shorts = counts(config, "short", (0,*choices), choices)
            short_modes = modes(config, "shortModes", SIGN_MODES, stage)
            lasts = counts(config, "last", (0,*LAST), LAST_DEFAULT)
            if shorts == lasts == (0,) and (long_modes == ("none",) or longs == (0,)):
                raise ValueError("A stage needs at least one active window")
            stages.append(StageOptions(long_modes, shorts, lasts,
                                       modes(config, "lastModes", SIGN_MODES, stage), short_modes, long_only))
        return cls(longs, tuple(stages), raw.get("stress2bp",False), raw.get("mainHalves",False),float(bp),half,tuple(profiles),raw.get("continuous",False))

    def profiles(self):
        """One primary policy and at most one copy of each fixed comparison."""
        out = {"primary": self}
        for name in self.parallel:
            # Stable-03# used 12..15 closes. Long 12 is the minimum
            # support. Its variable-length cost gate runs in grid_history.
            base = 10 if name == "activity" else 12
            child = dict(short=[4],last=[0],shortModes=["positive"],longModes=["none"])
            out[name] = StageGrid.from_settings(dict(
                continuous=self.continuous,base=dict(long=[base],short=[0],last=[0]),main=child,real=child,
                exec=dict(child,short=[5]),stress2bp=name=="activity",
                stressBps=.5 if name=="activity" else 2,
                mainHalves=name=="activity",mainHalfSize=4 if name=="activity" else 5))
        return out

    @lru_cache(maxsize=128)
    def windows(self, depth: int, base_long: int) -> tuple[Window, ...]:
        modes, shorts, lasts, last_modes, short_modes, long_only = self.options[depth]
        longs = self.longs if depth == 0 else tuple(dict.fromkeys(base_long if mode == "inherit" else 0 for mode in modes))
        # Disabled blocks have exactly one identity and consume no evidence.
        # Custom menus keep their explicit choices. Never admit 0/0/0.
        windows = [Window(long, short, last, lm, sm)
                   for long, short, last in product(longs, shorts, lasts)
                   if long or short or last
                   for lm in (last_modes if last else ("positive",))
                   for sm in (short_modes if short else ("positive",))]
        if long_only and not (0 in shorts and 0 in lasts):
            windows.extend(Window(n, 0, 0, "positive", "positive") for n in longs if n)
        return tuple(windows)

    def capacities(self) -> tuple[int, ...]:
        # Inheriting zero and choosing None are the same lane. Count
        # downstream paths per distinct Base Long instead of multiplying by
        # a representative parent whose Long may be disabled.
        parents = {n: 0 for n in self.longs}
        for window in self.windows(0, 0):
            parents[window.long] += 1
        counts = [sum(parents.values())]
        for depth in range(1, len(STAGES)):
            for n in parents:
                parents[n] *= len(self.windows(depth, n))
            counts.append(sum(parents.values()))
        return tuple(counts)

    @cached_property
    def rules(self) -> dict[tuple[int, int], tuple[Window, ...]]:
        return {(depth, long): self.windows(depth, long)
                for depth in range(len(STAGES)) for long in (self.longs if depth else (0,))}

    @cached_property
    def packed_rules(self) -> array:
        """The rules for the native walk: [sections, (stage, Base long, first window, windows) ..., (long, short, last, last negative, short negative) ...]."""
        heads, wins = array("i"), array("i")
        for (depth, long), choices in self.rules.items():
            heads.extend((depth, long, len(wins) // 5, len(choices)))
            for w in choices:
                wins.extend((w.long, w.short, w.last, w.last_mode == "negative", w.short_mode == "negative"))
        return array("i", (len(self.rules),)) + heads + wins

    @cached_property
    def sample_bounds(self) -> dict[tuple[int, int], tuple[int, int]]:
        bounds = {}
        for key, choices in self.rules.items():
            sizes = [window.need for window in choices]
            bounds[key] = (min(sizes), max(sizes)) if sizes else (0, 0)
        return bounds

    @cached_property
    def floor_sizes(self) -> frozenset[int]:
        sizes = {n for options in self.options for n in (*options.shorts, *options.lasts)}
        sizes.update(n for minimum, maximum in self.sample_bounds.values() for n in range(minimum, maximum + 1))
        return frozenset(sizes.union(self.longs) - {0})

    @lru_cache(maxsize=16384)
    def coverage(self, depth: int, long: int, usable: int):
        # Counts are lane slots, never an Executed PF sample pool.
        windows = self.rules[depth,long]
        requested = sum(w.need for w in windows)
        available = sum(min(w.need,usable) for w in windows)
        return requested,available

    def insufficient(self, nets: Sequence[float] = ()) -> GridResult:
        """The result of a Set with fewer orders in the lookback (nets) than any Base lane needs."""
        size = nets if isinstance(nets,int) else len(nets)
        if isinstance(nets,int): nets=()
        base = StageCount(evaluated=len(self.rules[0, 0]), all_orders=len(nets), all_gain=math.fsum(x for x in nets if x > 0),
                          all_loss=math.fsum(-x for x in nets if x < 0))
        base.observe(self,0,0,size)
        return GridResult((base, *(StageCount() for _ in STAGES[1:])))

    def path(self, base_id: str, identity: str) -> Path:
        prefix = base_id + "/"
        if not identity.startswith(prefix):
            return ()
        parts = identity[len(prefix):].split("/")
        if len(parts) != len(STAGES):
            return ()
        out = []
        for depth, (name, part) in enumerate(zip(STAGES, parts)):
            match = re.fullmatch(r"([a-z]+):([0-9]{1,2})-([0-9]{1,2})([pn])-([0-9])([pn])", part)
            if match is None or match[1] != name:
                return ()
            w = Window(int(match[2]), int(match[3]), int(match[5]),
                       "positive" if match[6] == "p" else "negative",
                       "positive" if match[4] == "p" else "negative")
            if w not in self.windows(depth, out[0].long if out else 0):
                return ()
            out.append(w)
        return tuple(out)

    def settings(self) -> dict:
        return {"enabled": True, "continuous": self.continuous, "parallel": list(self.parallel), "stress2bp": self.stress_2bp, "mainHalves": self.main_halves,
                "stressBps": self.stress_bps, "mainHalfSize": self.half_size, **{
            stage: {"longOnly": option.long_only, "short": option.shorts, "last": option.lasts, "lastModes": option.last_modes, "shortModes": option.short_modes,
                    **({"long": self.longs} if not option.long_modes else {"longModes": option.long_modes})}
            for stage, option in zip(STAGES, self.options)
        }}


def lane_id(base_set_id: str, path: Path) -> str:
    return base_set_id + "".join(
        f"/{stage}:{w.long}-{w.short}{w.short_mode[0]}-{w.last}{w.last_mode[0]}" for stage, w in zip(STAGES, path)
    )


def path_settings(path: Path) -> dict:
    return {stage: {"long": w.long, "short": w.short, "last": w.last, "lastMode": w.last_mode, "shortMode": w.short_mode}
            for stage, w in zip(STAGES, path)}


def pf(gain: float, loss: float) -> float:
    return gain / loss if loss > 0 else (99.0 if gain > 0 else 0.0)


class Evidence(NamedTuple):
    count: int = 0
    gain: float = 0.0
    loss: float = 0.0

    def __add__(self, other):
        return Evidence(self.count + other.count, self.gain + other.gain, self.loss + other.loss)

    def report(self) -> dict:
        return {"orders": self.count, "gain": self.gain, "loss": self.loss,
                "pf": round(self.gain / self.loss, 4) if self.loss else 1.0 if self.count and not self.gain else None}


def stage_floor(base: float, depth: int, increase: float, cap: float = math.inf) -> float:
    """The minimum PF of stage `depth` (0 = Base) from the Base floor: every later stage raises the part above 1 by `increase` (0.1 = 10 %), as CTS-K-N's
    nextStageMinPf does (same rounding), never above cap (nor lowered by it below the Base floor)."""
    floor = base
    for _ in range(depth if increase > 0 else 0):
        floor = max(floor, round(1.0 + (floor - 1.0) * (1.0 + increase) + 2.220446049250313e-16, 4))
    return min(floor, max(base, cap))


class WindowAuto(NamedTuple):
    fallback: float
    minimum: int
    candidates: tuple[float, ...]
    tolerance: float
    orders_factor: float
    refit_every: int = 0     # minPfSetAutoEvery: 0 = re-fit every hour; above 0 = only after this many new closed orders of the Set


@dataclass(slots=True)
class StageCount:
    evaluated: int = 0
    sample_full: int = 0
    qualified: int = 0
    negative_short: int = 0
    negative_last: int = 0
    orders: int = 0
    gain: float = 0.0
    loss: float = 0.0
    all_orders: int = 0        # every order of the stage's Sets in the lookback, before a lane of the stage judged them
    all_gain: float = 0.0
    all_loss: float = 0.0

    requested: int = 0
    available: int = 0
    max_usable: int = 0
    min_missing: int | None = None

    def observe(self, grid, depth, long, size):
        smallest, largest = grid.sample_bounds[depth,long]
        self.max_usable = min(size,largest)
        self.min_missing = max(0,smallest-size)
        self.requested,self.available = grid.coverage(depth,long,self.max_usable)

    def add(self, other: StageCount, copies: int = 1) -> None:
        self.requested += other.requested * copies
        self.available += other.available * copies
        self.max_usable = max(self.max_usable,other.max_usable)
        if other.min_missing is not None:
            self.min_missing = other.min_missing if self.min_missing is None else min(self.min_missing,other.min_missing)
        self.evaluated += other.evaluated * copies
        self.sample_full += other.sample_full * copies
        self.qualified += other.qualified * copies
        self.negative_short += other.negative_short * copies
        self.negative_last += other.negative_last * copies
        self.orders += other.orders * copies
        self.gain += other.gain * copies
        self.loss += other.loss * copies
        self.all_orders += other.all_orders * copies
        self.all_gain += other.all_gain * copies
        self.all_loss += other.all_loss * copies

    def same(self, other: StageCount) -> bool:
        """Equal counts and sums; the whole-stage sums may differ in the last bits, as a history that starts earlier adds them from another start."""
        names = [n for n in self.__slots__ if n not in ("all_gain", "all_loss")]
        return (all(getattr(self, n) == getattr(other, n) for n in names)
                and all(math.isclose(getattr(self, n), getattr(other, n), rel_tol=1e-9, abs_tol=1e-12) for n in ("all_gain", "all_loss")))

    def report(self, total: int) -> dict:
        return {"configured": total, "evaluated": self.evaluated, "sampleFull": self.sample_full,
                "requestedSlots": self.requested, "availableSlots": self.available,
                "maxUsable": self.max_usable, "minMissing": self.min_missing,
                "qualified": self.qualified, "negativeShort": self.negative_short, "negativeLast": self.negative_last,
                "samplePct": round(100 * self.sample_full / self.evaluated, 2) if self.evaluated else 0,
                "all": Evidence(self.all_orders, self.all_gain, self.all_loss).report(),
                **Evidence(self.orders, self.gain, self.loss).report()}


class StageOrder(NamedTuple):
    close: float
    entry: float
    net: float


@dataclass(frozen=True, slots=True)
class GridResult:
    counts: tuple[StageCount, ...]
    path: Path = ()
    evidence: Evidence = field(default_factory=Evidence)
    streams: tuple[tuple[StageOrder, ...], ...] = ()
    row_ids: tuple[tuple[int, ...], ...] = ()
    selected_evidence: tuple[Evidence, ...] = ()
    post_evidence: tuple[Evidence, ...] = ()
    selected_blocks: tuple[tuple[Evidence, ...], ...] = ()
    validated_base: Evidence = field(default_factory=Evidence)
    validated_base_ids: tuple[int, ...] = ()
    stream_sizes: tuple[int, ...] = ()
    selected_floors: tuple[tuple[float, ...], ...] = ()
    open_counts: tuple[int, ...] = ()

    @property
    def ready(self) -> bool:
        return len(self.path) == len(STAGES)

    @property
    def rank(self) -> tuple[float, int]:
        return evidence_rank(self.evidence)

    def report(self, grid: StageGrid, set_id: str) -> dict:
        ids = [lane_id(set_id, self.path[:depth]) for depth in range(len(self.path) + 1)]
        return {"stages": {s: n.report(total) for s, n, total in zip(STAGES, self.counts, grid.capacities())},
                "id": ids[-1] if self.path else None,
                "parentIds": dict(zip(STAGES, ids[:-1])),
                "setIds": dict(zip(STAGES, ids[1:])),
                "windows": path_settings(self.path),
                "selectedOrders": dict(zip(STAGES, self.stream_sizes or tuple(map(len, self.streams)))),
                "openPositions": dict(zip(STAGES, self.open_counts)),
                "selectedWindows": {s: ev.report() for s, ev in zip(STAGES, self.selected_evidence)},
                "selectedBlocks": {s: {name: ev.report() for name, ev in zip(BLOCK_NAMES, blocks) if ev.count}
                                   for s, blocks in zip(STAGES, self.selected_blocks)},
                "selectedFloors": {s: {name: floor for name, floor in zip((*BLOCK_NAMES, "total"), floors) if floor}
                                    for s, floors in zip(STAGES, self.selected_floors)},
                "validatedBase": self.validated_base.report(),
                "postStages": {s: ev.report() for s, ev in zip(STAGES, self.post_evidence)}}


def evidence_rank(evidence: Evidence) -> tuple[float, int]:
    count, gain, loss = evidence
    # Reduce the effect of very short, zero-loss samples on selection.
    return round((min(5.0, pf(gain, loss)) - 1) * count / (20 + count), 12), count


BYTE_BITS = tuple(tuple(bit for bit in range(8) if byte & (1 << bit)) for byte in range(256))
BaseRisk = Callable[[Sequence[float], Sequence[float], Sequence[float], Sequence[float], float, int, int], bool]


class _Tape:
    """An immutable history along one parent. Windows share its cumulative gains and losses."""
    __slots__ = ("overlaps", "admitted", "ids", "times", "values", "gains", "losses", "decisions", "owner", "masks", "sign", "numeric",
                 "learned_floors", "neg_n", "pos_n", "base_cap", "stress", "_floor_by_hour", "depth")

    def __init__(self, owner: StageHistory, ids: Sequence[int], base_cap: float | None = None, admitted=None, depth=0) -> None:
        self.overlaps = None
        self.admitted = admitted
        self.owner, self.ids = weakref.proxy(owner), ids
        # The stage whose windows this tape answers. Only set when the stages ask different floors (StageHistory.stage_increase); otherwise 0, so
        # equal memberships keep sharing one tape across the stages.
        self.depth = depth
        # Base-stage floor cap (StageHistory.base_floor_cap): only the walk's root tapes, which hold the Base windows, carry it.
        self.base_cap = base_cap
        self.times = times = tuple(owner.closes[i] for i in ids)
        self.values = values = tuple(owner.nets[i] for i in ids)
        self.gains, self.losses = [0.0], [0.0]
        # Prefix counts of losing and winning results: a window with none of one kind has exactly 0.0 of it,
        # which is what math.fsum of an empty selection returns, so the exact repair below can be skipped.
        self.neg_n, self.pos_n = [0], [0]
        for net in values:
            self.gains.append(self.gains[-1] + max(net, 0.0))
            self.losses.append(self.losses[-1] + max(-net, 0.0))
            self.neg_n.append(self.neg_n[-1] + (net < 0))
            self.pos_n.append(self.pos_n[-1] + (net > 0))
        self.sign = 1 if values and all(v > NEG_EPS for v in values) else (
            -1 if values and all(v < -NEG_EPS for v in values) else 0
        )
        self.decisions = None
        self.stress = self._stress_sums()
        self.numeric = None
        self.masks: dict[tuple[int, int, str], int] = {}
        self.learned_floors: dict[tuple[int, int, str, float], float] | None = None
        self._floor_by_hour: dict[tuple[int, int, str, float], float] = {}

    def _stress_sums(self):
        """Stress is an extra admission test only. Report and learn original net."""
        if not self.owner.grid.stress_2bp:
            return None
        cost = self.owner.grid.stress_cost
        g, l = [0.], [0.]
        for v in self.values:
            g.append(g[-1] + max(v-cost, 0.))
            l.append(l[-1] + max(cost-v, 0.))
        return (np.asarray(g), np.asarray(l)) if np is not None else (g, l)

    def grow(self) -> None:
        """Append the owner's new rows. Old mask bits stay valid; only the new rows are tested."""
        start = len(self.ids)
        stop = len(self.owner.closes)
        if stop <= start or tuple(self.ids) != tuple(range(start)):
            raise ValueError("only a root tape covering every row can grow")
        old_sign = self.sign
        ids = range(stop)
        times = self.times + tuple(self.owner.closes[i] for i in range(start, stop))
        values = self.values + tuple(self.owner.nets[i] for i in range(start, stop))
        self.ids, self.times, self.values = ids, times, values
        for net in values[start:]:
            self.gains.append(self.gains[-1] + max(net, 0.0))
            self.losses.append(self.losses[-1] + max(-net, 0.0))
            self.neg_n.append(self.neg_n[-1] + (net < 0))
            self.pos_n.append(self.pos_n[-1] + (net > 0))
        self.sign = 1 if values and all(v > NEG_EPS for v in values) else (
            -1 if values and all(v < -NEG_EPS for v in values) else 0
        )
        self.decisions = None
        self.numeric = None
        self.stress = self._stress_sums()      # covers the new rows too: with the old sums the next read ran past their end
        if self.learned_floors is not None:
            self.learned_floors.clear()
        self._floor_by_hour.clear()
        if self.sign != old_sign:
            self.masks.clear()
            return
        old_masks = dict(self.masks)
        self.masks.clear()
        if self.decisions is None:
            self.decisions = [self.indices(self.owner.entries[i]) for i in self.ids]
        for key, mask in old_masks.items():
            size, offset, kind = key
            if kind == "samples":
                for j in range(start, stop):
                    lo, hi = self.decisions[j]
                    if hi - lo >= size:
                        mask |= 1 << j
            else:
                for j in range(start, stop):
                    lo, hi = self.decisions[j]
                    hi -= offset
                    if hi - lo >= size and self.test(size, hi, kind, self.owner.entries[self.ids[j]], offset) is not None:
                        mask |= 1 << j
            self.masks[key] = mask

    def indices(self, now: float) -> tuple[int, int]:
        return bisect_left(self.times, now - self.owner.lookback), bisect_left(self.times, now)

    def evidence(self, size: int, end: int) -> Evidence:
        start = end - size
        gain = self.gains[end] - self.gains[start]
        loss = self.losses[end] - self.losses[start]
        # Avoid cancellation of a tiny but nonzero window after large earlier values.
        if self.losses[end] > 0 and loss <= 1e-10 * self.losses[end]:
            loss = (math.fsum(-v for v in self.values[start:end] if v < 0)
                    if self.neg_n[end] != self.neg_n[start] else 0.0)
        if self.gains[end] > 0 and gain <= 1e-10 * self.gains[end]:
            gain = (math.fsum(v for v in self.values[start:end] if v > 0)
                    if self.pos_n[end] != self.pos_n[start] else 0.0)
        return Evidence(size, gain, loss)

    def floor(self, size: int, offset: int, kind: str, when: float) -> float:
        if kind == "real_pf":
            return max(1.000001, self._floor(size, offset, "pf", when))
        block = self.owner.block_pf if offset or kind != "pf" else 0.0       # stageBlockPf: a part of the window; the whole window (offset 0, "pf") keeps the Set's floor
        value = block or self._floor(size, offset, kind, when)
        return value if self.base_cap is None else min(value, self.base_cap)

    def fallback(self, size: int, when: float) -> float:
        """The floor without a learned one: the Set's manual floor, raised for this tape's stage."""
        owner = self.owner
        value = owner.floor_at(size, when) if owner.window_auto is None else owner.window_auto.fallback
        return stage_floor(value, self.depth, owner.stage_increase, owner.stage_cap) if self.depth else value

    def _anchor(self, closed: int, base: int, every: int) -> int:
        return base + ((closed - base) // every) * every

    def _floor(self, size: int, offset: int, kind: str, when: float) -> float:
        policy = self.owner.window_auto
        fallback = self.fallback(size, when)
        if policy is None or self.sign or size == 1 or len(self.ids) < size + offset + policy.minimum:
            return fallback
        # Hourly Auto: every entry in the same completed hour reads the same training cut.
        # Cache that answer so a later mask or test of this tape does not bisect again.
        fast = None
        if not policy.refit_every:
            hour = math.floor(when / auto_set_pf.REFIT_SECONDS) * auto_set_pf.REFIT_SECONDS
            fast = (size, offset, kind, hour, fallback)
            hit = self._floor_by_hour.get(fast)
            if hit is not None:
                return hit
        lower, upper = auto_set_pf.training_window(when)
        first, stop = bisect_left(self.times, lower), bisect_left(self.times, upper)
        if policy.refit_every:
            # sample-paced re-fit: the fit sits on an anchor count of the orders closed before `when`, so it moves exactly every refit_every results
            # (not at the refit clock) and depends on the Set's data alone (never on call order)
            base = size + offset + policy.minimum
            stop = bisect_left(self.times, when)
            if stop < base:
                return fallback
            stop = self._anchor(stop, base, policy.refit_every)
            first = bisect_left(self.times, self.times[stop - 1] - auto_set_pf.TRAINING_HOURS * 3600)
            upper = float(stop)
        first = max(first, size + offset, stop - max(MAX_WINDOW_OBSERVATIONS, 2 * policy.minimum))
        if stop - first < policy.minimum:
            if fast is not None:
                self._floor_by_hour[fast] = fallback
            return fallback
        # A replay can rebuild StageHistory each hour over the same immutable
        # Set tape. Key shared fits by the exact parent tape membership and
        # block rule, so quiet hours reuse the causal fit without retaining a
        # separate history object for every Set. The fit also reads the
        # training slice [first, stop) (the hour boundary moves it while the
        # tape stays the same) and the fallback floor: both belong to the key,
        # or an earlier hour's fit is served (23 of 60 sampled Sets disagreed
        # with the engine, which fits without this cache).
        # Local cache first: this tape is immutable and these bounds identify the exact sample slice without storing its row
        # identities again (the fallback is part of the key: it can move between calls).
        local = size, offset, kind, first, stop, fallback
        if self.learned_floors is None:
            self.learned_floors = {}
        cached = self.learned_floors.get(local)
        if cached is not None:
            if fast is not None:
                self._floor_by_hour[fast] = cached
            return cached
        if self.owner.floor_cache is not None:
            # The fit reads only the tape rows before `stop` (training pairs, their decisions and windows): keying on that prefix keeps a fit
            # valid while newer closes join the tape (performance 2026-12-17: the whole membership in the key refitted every slot).
            prefix = self.learned_floors.get(("prefix", stop))
            if prefix is None:
                prefix = self.learned_floors[("prefix", stop)] = hashlib.blake2b(array("q", self.ids[:stop]).tobytes(), digest_size=16).digest()
            if self.admitted is not None:
                prefix = hashlib.blake2b(prefix + array("d", self.admitted[:stop]).tobytes(), digest_size=16).digest()
            key = size, offset, kind, self.owner.floor_offset, prefix, first, stop, fallback, policy
            cached = self.owner.floor_cache.get(key)
            if cached is not None:
                self.owner.floor_cache.move_to_end(key)
                self.learned_floors[local] = cached
                if fast is not None:
                    self._floor_by_hour[fast] = cached
                return cached
        if np is not None and stop - first >= 64 and len(self.ids) >= 96:
            self.ensure_numeric()
        if np is not None and self.numeric is not None and stop - first >= 64:
            pairs = self.vector_observations(first, stop, size, offset, kind)
        else:
            if self.decisions is None:
                self.decisions = [self.indices(self.admission(j)) for j in range(len(self.ids))]
            pairs = []
            for i in range(first, stop):
                lo, hi = self.decisions[i]
                hi -= offset
                if hi - lo < size:
                    continue
                _, gain, loss = self.evidence(size, hi)
                if kind == "negative":
                    gain, loss = loss, gain
                if gain > 0 and (kind not in SIGN_MODES or gain - loss > NEG_EPS):
                    pairs.append((gain / loss if loss > 0 else math.inf, self.values[i]))
        fit = auto_set_pf.fit(pairs, policy.minimum, fallback, policy.candidates, policy.tolerance,
                              policy.orders_factor)
        floor = fallback if fit is None else fit
        if self.owner.floor_cache is not None:
            self.owner.floor_cache[key] = floor
            self.owner.floor_cache.move_to_end(key)
            while len(self.owner.floor_cache) > FLOOR_CACHE_SIZE:
                self.owner.floor_cache.popitem(last=False)
        self.learned_floors[local] = floor
        if fast is not None:
            self._floor_by_hour[fast] = floor
        return floor

    def vector_observations(self, first: int, stop: int, size: int, offset: int, kind: str) -> list:
        """Reuse the mask's entry bounds and prefix sums for the causal fit."""
        starts, ends, gains, losses, _, _ = self.numeric
        included = np.flatnonzero(ends[first:stop] - starts[first:stop] >= size + offset) + first
        right = ends[included] - offset
        left = right - size
        gain, loss = gains[right] - gains[left], losses[right] - losses[left]
        # Repair small differences exactly as the scalar evidence reader.
        repair = ((losses[right] > 0) & (loss <= 1e-10 * losses[right])
                  | (gains[right] > 0) & (gain <= 1e-10 * gains[right]))
        for i in np.flatnonzero(repair):
            _, gain[i], loss[i] = self.evidence(size, int(right[i]))
        if kind == "negative":
            gain, loss = loss, gain
        qualified = gain > 0
        if kind in SIGN_MODES:
            qualified &= gain - loss > NEG_EPS
        gain, loss = gain[qualified], loss[qualified]
        ratios = np.full(len(gain), np.inf)
        np.divide(gain, loss, out=ratios, where=loss > 0)
        return list(zip(ratios.tolist(), (self.values[i] for i in included[qualified])))

    def test(self, size: int, end: int, kind: str, entry: float, offset: int = 0) -> Evidence | None:
        if self.stress is not None and kind != "negative":
            g, l = self.stress
            gain = g[end] - g[end-size]
            loss = l[end] - l[end-size]
            threshold = self.floor(size, offset, kind, entry)
            if math.isclose(gain, loss * threshold, rel_tol=1e-8, abs_tol=1e-12):
                cost = self.owner.grid.stress_cost
                block = self.values[end-size:end]
                gain = math.fsum(max(v-cost,0.) for v in block)
                loss = math.fsum(max(cost-v,0.) for v in block)
            if gain <= 0 or gain < loss * threshold:
                return None
        evidence = self.evidence(size, end)
        gain, loss = evidence.gain, evidence.loss
        if kind in SIGN_MODES:
            # PF above/below neutral, compared in return units to handle loss-free windows.
            net = gain - loss
            if abs(abs(net) - NEG_EPS) <= 1e-8 * max(gain, loss):
                net = math.fsum(self.values[end - size:end])
            if kind == "negative":
                net, gain, loss = -net, loss, gain
            if net <= NEG_EPS:
                return None
            if loss > 0:
                threshold = self.floor(size, offset, kind, entry)
                if math.isclose(gain, loss * threshold, rel_tol=1e-8):
                    values = self.values[end - size:end]
                    positive = math.fsum(v for v in values if v > 0)
                    negative = math.fsum(-v for v in values if v < 0)
                    gain, loss = (positive, negative) if kind == "positive" else (negative, positive)
                    evidence = Evidence(size, positive, negative)
                if gain < loss * threshold:
                    return None
            return evidence
        floor = self.floor(size, offset, kind, entry)
        if loss > 0:
            if math.isclose(gain, loss * floor, rel_tol=1e-8):
                # A borderline result must be independent of any older prefix.
                values = self.values[end - size:end]
                gain = math.fsum(v for v in values if v > 0)
                loss = math.fsum(-v for v in values if v < 0)
                evidence = Evidence(size, gain, loss)
            if gain < loss * floor:
                return None
        elif gain <= 0:
            return None
        if kind == "risk" and self.owner.base_risk and not self.owner.base_risk(
            self.times, self.values, self.gains, self.losses, entry, end, end - size
        ):
            return None
        return evidence

    def mask(self, size: int, offset: int, kind: str) -> int:
        key = (size, offset, kind)
        if key in self.masks:
            return self.masks[key]
        always = (self.sign > 0 and (kind in ("positive", "pf", "real_pf") or kind == "risk" and not self.owner.base_risk)
                  or self.sign < 0 and kind == "negative")
        if self.sign and not always and kind not in ("risk",):
            return 0
        if self.stress is not None and kind != "negative":
            always = False
        if always:
            # With a uniform sign the only remaining test is having all of the
            # disjoint blocks. Every equivalent mask reuses one count query.
            key = (size + offset, 0, "samples")
            if key in self.masks:
                return self.masks[key]
        if np is not None and len(self.ids) >= 96 and not always:
            mask = self.vector_mask(size, offset, kind)
            self.masks[key] = mask
            return mask
        if self.decisions is None:
            self.decisions = [self.indices(self.admission(j)) for j in range(len(self.ids))]
        bits = bytearray((len(self.ids) + 7) // 8)
        for j, (start, end) in enumerate(self.decisions):
            end -= offset
            if end - start >= size and (always or self.test(size, end, kind, self.admission(j), offset) is not None):
                bits[j // 8] |= 1 << (j % 8)
        mask = int.from_bytes(bits, "little")
        self.masks[key] = mask
        return mask

    def ensure_numeric(self) -> None:
        """Entry bounds and prefix sums shared by the mask and the floor fit."""
        if self.numeric is not None or np is None:
            return
        times = np.asarray(self.times)
        entries = np.fromiter((self.owner.entries[i] for i in self.ids), dtype=np.float64, count=len(self.ids))
        floors = self.owner.entry_floors
        local_floors = (np.fromiter((stage_floor(floors[i], self.depth, self.owner.stage_increase, self.owner.stage_cap) for i in self.ids),
                                    dtype=np.float64, count=len(self.ids))
                        if floors is not None else None)
        refit = auto_set_pf.REFIT_SECONDS
        entry_hours = (np.unique(np.floor(entries / refit) * refit, return_inverse=True)
                       if self.owner.window_auto is not None else None)
        self.numeric = (np.searchsorted(times, entries - self.owner.lookback),
                        np.searchsorted(times, entries), np.asarray(self.gains), np.asarray(self.losses),
                        local_floors, entry_hours)

    def vector_mask(self, size: int, offset: int, kind: str) -> int:
        if self.numeric is None:
            times = np.asarray(self.times)
            entries = np.fromiter(map(self.admission,range(len(self.ids))), dtype=np.float64, count=len(self.ids))
            floors = self.owner.entry_floors
            local_floors = (np.fromiter((floors[i] for i in self.ids), dtype=np.float64, count=len(self.ids))
                            if floors is not None else None)
            if self.admitted is not None and self.owner.entry_floor:
                local_floors = np.asarray([self.owner.entry_floor(t) for t in entries])
            refit = auto_set_pf.REFIT_SECONDS
            entry_hours = (np.unique(np.floor(entries / refit) * refit, return_inverse=True)
                           if self.owner.window_auto is not None else None)
            self.numeric = (np.searchsorted(times, entries - self.owner.lookback),
                            np.searchsorted(times, entries), np.asarray(self.gains), np.asarray(self.losses),
                            local_floors, entry_hours)
        first, ends, gains, losses, local_floors, entry_hours = self.numeric
        valid = ends - first >= offset + size
        rows = np.flatnonzero(valid)
        if not rows.size:
            return 0
        right = ends[rows] - offset
        left = right - size
        gain, loss = gains[right] - gains[left], losses[right] - losses[left]
        policy = self.owner.window_auto
        if self.owner.block_pf and (offset or kind != "pf"):
            floors = self.floor(size, offset, kind, 0.0)
        elif policy is not None and policy.refit_every:
            # Every entry between two re-fits reads the same fit: resolve it once per anchor.
            base = size + offset + policy.minimum
            anchors = np.where(ends[rows] < base, -1, (ends[rows] - base) // policy.refit_every)
            _, firsts, groups = np.unique(anchors, return_index=True, return_inverse=True)
            floors = np.array([self.floor(size, offset, kind, self.owner.entries[self.ids[rows[j]]]) for j in firsts])[groups]
        elif entry_hours is not None:
            # Every entry in this hour uses the same strict training prefix of
            # this parent and block. Resolve it once, even when it falls back.
            hours, hour_ids = entry_hours
            selected = hour_ids[rows]
            thresholds = np.empty(len(hours))
            for hour_id in np.flatnonzero(np.bincount(selected)):
                thresholds[hour_id] = self.floor(size, offset, kind, float(hours[hour_id]))
            floors = thresholds[selected]
        else:
            floors = local_floors[rows] if local_floors is not None else self.fallback(size, 0.0)
        if kind == "real_pf":
            floors = np.maximum(1.000001, floors)
        if kind in SIGN_MODES:
            margin = gain - loss
            good = margin > NEG_EPS if kind == "positive" else margin < -NEG_EPS
            borderline = np.abs(np.abs(margin) - NEG_EPS) <= 1e-8 * np.maximum(gain, loss)
            numerator, denominator = (gain, loss) if kind == "positive" else (loss, gain)
            threshold = denominator * floors
            good &= numerator >= threshold
            borderline |= np.abs(numerator - threshold) <= 1e-8 * np.maximum(numerator, threshold)
        else:
            threshold = loss * floors
            margin = gain - threshold
            good = (gain > 0) & (margin >= 0)
            borderline = np.abs(margin) <= 1e-8 * np.maximum(gain, threshold)
        borderline |= ((loss <= 1e-10 * losses[right]) & (losses[right] > 0)
                       | (gain <= 1e-10 * gains[right]) & (gains[right] > 0))
        if self.stress is not None and kind != "negative":
            g, l = self.stress
            gp, gl = g[right]-g[left], l[right]-l[left]
            target = gl*floors
            good &= (gp > 0) & (gp >= target)
            borderline |= np.isclose(gp,target,rtol=1e-8,atol=1e-12)
        verify = (good | borderline) if kind == "risk" and self.owner.base_risk else borderline
        for j in np.flatnonzero(verify):
            good[j] = self.test(size, int(right[j]), kind, self.admission(rows[j]), offset) is not None
        valid[rows] = good
        return int.from_bytes(np.packbits(valid, bitorder="little").tobytes(), "little")

    def admission(self, j):
        return self.admitted[j] if self.admitted is not None else self.owner.entries[self.ids[j]]

    def promotion(self, window, depth):
        """One membership per parent position, carrying its first valid decision forward."""
        mask = self.child_mask(window, depth)
        if not self.owner.grid.continuous:
            return mask, None
        # A failed gate can acquire evidence when an earlier position settles.
        # Only an overlapping position can enter later. Equal exits stay together.
        if self.overlaps is None:
            self.overlaps = []
            for j, close in enumerate(self.times):
                start = bisect_left(self.times, self.admission(j), 0, j)
                if start < j and self.times[start] < close:
                    self.overlaps.append((j, start))
        delayed = {}
        checks = {}
        for j, start in self.overlaps:
            if j < window.need or mask & (1 << j):
                continue
            for k in range(max(start, window.need - 1), j):
                decision = math.nextafter(self.times[k], math.inf)
                if decision >= self.times[j]:
                    break
                if decision not in checks:
                    checks[decision] = self.passes(window, depth, decision)
                if checks[decision]:
                    delayed[j] = decision
                    mask |= 1 << j
                    break
        if not delayed and self.admitted is None:
            return mask, None
        return mask, tuple(delayed.get(j, self.admission(j)) for j in range(len(self.ids)) if mask & (1 << j))

    def passes(self, w: Window, depth: int, now: float) -> bool:
        start, end = self.indices(now)
        if end - start < w.need:
            return False
        if depth == 1 and self.owner.main_filter and not self.owner.main_filter(
            self.values[max(start, end - self.owner.filter_need):end]
        ):
            return False
        return (all(self.test(n, end - offset, kind, now, offset) is not None
                    for n, offset, kind in window_blocks(w, depth) if n)
                and self.test(w.need, end, "real_pf" if depth == 2 else "pf", now) is not None)

    def child_mask(self, w: Window, depth: int) -> int:
        # The same disjoint offsets drive historical and current decisions.
        # A disabled block cannot ask for a mask, learned floor or sample.
        mask = None
        for size, offset, kind in window_blocks(w, depth):
            if not size:
                continue
            block = self.mask(size, offset, kind)
            mask = block if mask is None else mask & block
            if not mask:
                return 0
        if mask is None:
            return 0
        if mask:
            mask &= self.mask(w.need, 0, "real_pf" if depth == 2 else "pf")
        if mask and depth == 1 and self.owner.main_filter:
            mask &= self.owner.filter_mask(self)
        return mask


def _risk_stable_until(ts: Sequence[float], nets: Sequence[float], s0: int, e: int, now: float, max_dd: float) -> float:
    """How long `_base_tail_ok`'s drawdown bit stays put on a fixed window as `now` moves forward.

    A closed episode never shrinks. An open one fails at most once, at peak + max_dd, and then stays failed.
    """
    if e <= s0:
        return math.inf
    if now - ts[s0] < max_dd:
        return ts[s0] + max_dd
    eq = peak = 0.0
    peak_t = ts[s0]
    in_dd = False
    max_s = 0.0
    for k in range(s0, e):
        eq += nets[k]
        if eq >= peak - 1e-12:
            if in_dd:
                max_s = max(max_s, ts[k] - peak_t)
                in_dd = False
            peak = max(peak, eq)
            peak_t = ts[k]
        else:
            in_dd = True
    if in_dd:
        max_s = max(max_s, now - peak_t)
    if max_s >= max_dd:
        return math.inf
    if in_dd:
        return peak_t + max_dd
    return math.inf


def window_blocks(w: Window, depth: int) -> tuple:
    return ((w.long, w.short + w.last, "risk" if depth == 0 else "pf"),
            (w.short, w.last, "pf" if w.short_mode == "positive" else "negative"),
            (w.last, 0, w.last_mode))


class StageHistory:
    """Build only reachable paths at a decision. Equal parent memberships share calculations, while keeping their counts and identities."""
    def __init__(self, grid: StageGrid, closes: Sequence[float], entries: Sequence[float], nets: Sequence[float],
                 lookback: float, floor: Callable[[int], float], base_risk: BaseRisk | None = None,
                 main_filter: Callable[[Sequence[float]], bool] | None = None, filter_need: int = 0,
                 entry_floor: Callable[[float], float] | None = None,
                 window_auto: WindowAuto | None = None, *,
                 floor_cache: OrderedDict | None = None, floor_offset: int = 0,
                 base_floor_cap: float | None = None, stage_increase: float = 0.0, stage_cap: float = math.inf,
                 block_pf: float = 0.0) -> None:
        self.grid = grid
        # stageBlockPf: what each part of a window (long, short, last) asks; 0 = the Set's floor, like the whole window
        self.block_pf = block_pf
        self.stage_increase, self.stage_cap = max(0.0, stage_increase), stage_cap
        # Copies: a later append must not mutate the caller's tape columns.
        self.closes, self.entries, self.nets = list(closes), list(entries), list(nets)
        self.lookback, self.base_risk = lookback, base_risk
        self.floors = {n: floor(n) for n in grid.floor_sizes}
        self.entry_floor = entry_floor
        self.window_auto = window_auto
        self.floor_cache = floor_cache
        self.floor_offset = floor_offset
        self.base_floor_cap = base_floor_cap
        self._entry_floors = None
        if grid.main_halves:
            half, cost = grid.half_size, grid.stress_cost
            def halves(values):
                return (len(values) >= 2*half and math.fsum(values[-2*half:-half]) > half*cost
                        and math.fsum(values[-half:]) > half*cost
                        and (main_filter is None or main_filter(values[-filter_need:])))
            self.main_filter, self.filter_need = halves, max(2*half,filter_need)
        else:
            self.main_filter, self.filter_need = main_filter, filter_need
        self._root: _Tape | None = None
        self._views: OrderedDict[Sequence[int], _Tape] = OrderedDict()
        self._children: OrderedDict[tuple[_Tape, int], _Tape] = OrderedDict()
        self._filter_masks: OrderedDict[_Tape, int] = OrderedDict()
        self._decision: tuple[float, _Tape] | None = None
        self._span: tuple[tuple[int, int], _Tape] | None = None
        # Forward-only minute cache. A fixed closed slice does not change its
        # answer every minute: membership and PF stay put until a close enters
        # or ages out, auto floors move on the refit boundary, and an open drawdown can
        # fail only once. Queries earlier than the cached instant never reuse
        # it (a later failure must not be served backwards).
        self._slot = None
        self.max_dd_s: float | None = None
        # What base_risk computes, for the native walk: (max drawdown seconds, consistency floor), () = it always refuses, None = not stated (the walk stays
        # in Python when base_risk is set).
        self.risk_rule: tuple | None = None
        self._columns: tuple | None = None

    @property
    def root(self) -> _Tape:
        if self._root is None:
            self._root = _Tape(self, range(len(self.closes)), self.base_floor_cap)
        return self._root

    def _decision_tape(self, now: float) -> _Tape:
        """Find the raw closes the current gates and their history can reach."""
        if self._decision and self._decision[0] == now:
            return self._decision[1]
        end = first = bisect_left(self.closes, now)
        if self.window_auto is not None:
            tape = self.root if end == len(self.closes) else self._span_tape(0, end)
            self._decision = now, tape
            return tape
        earliest = now
        # A child can reach older evidence through the entry of a position
        # closed inside its window. Walk back once for each historical stage,
        # including the Exec closes reported after the four gates.
        for _ in STAGES:
            start = bisect_left(self.closes, earliest - self.lookback, 0, first)
            if start == first:
                break
            earliest = min(earliest, min(self.entries[i] for i in range(start, first)))
            first = start
        start = bisect_left(self.closes, earliest - self.lookback, 0, first)
        tape = self.root if start == 0 and end == len(self.closes) else self._span_tape(start, end)
        self._decision = now, tape
        return tape

    def extend(self, closes: Sequence[float], entries: Sequence[float], nets: Sequence[float]) -> bool:
        """Append rows when the new slice is this history plus a suffix. False means the caller must rebuild."""
        old = len(self.closes)
        if len(closes) <= old or len(entries) != len(closes) or len(nets) != len(closes):
            return False
        if list(closes[:old]) != self.closes or list(entries[:old]) != self.entries or list(nets[:old]) != self.nets:
            return False
        self.closes = list(closes)
        self.entries = list(entries)
        self.nets = list(nets)
        self._entry_floors = None
        self._decision = None
        self._span = None
        self._slot = None
        self._columns = None
        self._views.clear()
        self._children.clear()
        self._filter_masks.clear()
        if self._root is not None:
            self._root.grow()
        return True

    def _span_tape(self, start: int, end: int) -> _Tape:
        """Reuse one tape, and the masks built on it, while the reachable id span does not move."""
        key = (start, end)
        if self._span and self._span[0] == key:
            return self._span[1]
        tape = _Tape(self, range(start, end), self.base_floor_cap)
        self._span = (key, tape)
        return tape

    def _cached(self, now: float, streams: bool, limit: int | None):
        slot = self._slot
        if slot is None or self.entry_floor is not None:
            return None
        result, t0, t1, had_streams, lim, tape, bounds = slot
        if not (t0 <= now < t1):
            return None
        if streams and (not had_streams or lim != limit):
            return None
        if tape is None:                       # a native answer: its root is every close before now
            return result if (bisect_left(self.closes, now - self.lookback), bisect_left(self.closes, now)) == bounds else None
        root = self._decision_tape(now)
        if root is not tape or root.indices(now) != bounds:
            return None
        return result

    def _remember(self, now: float, root: _Tape, result: GridResult, streams: bool, limit: int | None) -> None:
        if self.entry_floor is not None:
            self._slot = None
            return
        lo, hi = root.indices(now)
        self._slot = (result, now, self._valid_until(now, root), bool(streams), limit, root, (lo, hi))

    def _valid_until(self, now: float, root: _Tape) -> float:
        """First instant the cached answer can change without the visible order span changing."""
        nxt = math.inf
        if self.window_auto is not None and not self.window_auto.refit_every:      # a sample-paced fit moves only with a new close
            nxt = (math.floor(now / auto_set_pf.REFIT_SECONDS) + 1.0) * auto_set_pf.REFIT_SECONDS
        if self.base_risk is not None and self.max_dd_s is not None:
            nxt = min(nxt, self._dd_until(now, root, self.max_dd_s))
        return nxt

    def _dd_until(self, now: float, root: _Tape, max_dd: float) -> float:
        """Earliest time a Base risk block of this fixed window can change its pass bit."""
        nxt = math.inf
        _start, end = root.indices(now)
        seen: set[tuple[int, int]] = set()
        for w in self.grid.rules[0, 0]:
            for n, offset, kind in window_blocks(w, 0):
                if kind != "risk" or not n or (n, offset) in seen:
                    continue
                seen.add((n, offset))
                e = end - offset
                s0 = e - n
                if s0 < 0 or e > len(root.values):
                    continue
                nxt = min(nxt, _risk_stable_until(root.times, root.values, s0, e, now, max_dd))
        return nxt

    def floor_at(self, n: int, at: float) -> float:
        return self.entry_floor(at) if self.entry_floor else self.floors[n]

    @property
    def entry_floors(self):
        if self.entry_floor and self._entry_floors is None:
            self._entry_floors = tuple(self.entry_floor(t) for t in self.entries)
        return self._entry_floors

    def filter_mask(self, tape: _Tape) -> int:
        if tape in self._filter_masks:
            self._filter_masks.move_to_end(tape)
            return self._filter_masks[tape]
        bits = bytearray((len(tape.ids) + 7) // 8)
        decisions = tape.decisions
        if decisions is None:
            decisions = [tape.indices(tape.admission(j)) for j in range(len(tape.ids))]
        for j, (start, end) in enumerate(decisions):
            if self.main_filter(tape.values[max(start, end - self.filter_need):end]):
                bits[j // 8] |= 1 << (j % 8)
        self._filter_masks[tape] = mask = int.from_bytes(bits, "little")
        if len(self._filter_masks) > 24:
            self._filter_masks.popitem(last=False)
        return mask

    def child(self, tape: _Tape, mask: int, admitted=None) -> _Tape:
        key = tape, mask, admitted
        view = self._children.get(key)
        if view is not None:
            self._children.move_to_end(key)
            return view
        size = mask.bit_count()
        staged = self.stage_increase > 0
        if size == len(tape.ids) and tape.base_cap is None and not staged and admitted == tape.admitted:
            return tape          # a capped (Base) tape is never reused as its own child: the next stage asks the Set's own floor
        end = mask.bit_length()
        if mask >> (end - size) == (1 << size) - 1:
            ids = tape.ids[end - size:end]
        else:
            ids = tuple(tape.ids[8 * b + i] for b, byte in enumerate(mask.to_bytes((end + 7) // 8, "little"))
                        for i in BYTE_BITS[byte])
        depth = tape.depth + 1 if staged else 0
        identity = depth, ids, admitted
        view = self._views.get(identity)
        if view is None:
            view = self._views[identity] = _Tape(self, ids, admitted=admitted, depth=depth)
            if len(self._views) > CHILD_CACHE_SIZE:
                self._views.popitem(last=False)
        else:
            self._views.move_to_end(identity)
        self._children[key] = view
        if len(self._children) > CHILD_CACHE_SIZE:
            self._children.popitem(last=False)
        return view

    @staticmethod
    def latest_members(tape: _Tape, mask: int, start: int, end: int, limit: int) -> tuple[int, ...]:
        """A terminal gate only has windows on the recent Real closes."""
        bits = mask & ((1 << end) - 1)
        latest = []
        while bits and len(latest) < limit:
            current = bits.bit_length() - 1
            if current < start:
                break
            latest.append(tape.ids[current])
            bits ^= 1 << current
        return tuple(reversed(latest))

    def related_tapes(self, path: Path, root: _Tape | None = None):
        tape = self.root if root is None else root
        for depth, w in enumerate(path):
            tape = self.child(tape, *tape.promotion(w, depth))
            yield tape

    def stream_ids(self, path: Path, cutoff: float, now: float, limit: int | None = None) -> tuple[tuple[int, ...], ...]:
        out = []
        for tape in self.related_tapes(path):
            start, end = bisect_left(tape.times, cutoff), bisect_left(tape.times, now)
            if limit is not None:
                start = max(start, end - limit)
            out.append(tuple(tape.ids[start:end]))
        return tuple(out)

    def selected_blocks(self, path: Path, now: float, root: _Tape | None = None):
        tape = self._decision_tape(now) if root is None else root
        evidence, floors = [], []
        for depth, w in enumerate(path):
            _, end = tape.indices(now)
            blocks = window_blocks(w, depth)
            evidence.append(tuple(tape.evidence(n, end - offset) if n else Evidence() for n, offset, _ in blocks))
            floors.append((*tuple(tape.floor(n, offset, kind, now) if n else 0.0 for n, offset, kind in blocks),
                           tape.floor(w.need, 0, "real_pf" if depth == 2 else "pf", now)))
            if depth + 1 < len(path):
                tape = self.child(tape, *tape.promotion(w, depth))
        return tuple(evidence), tuple(floors)

    def read_streams(self, row_ids: tuple[tuple[int, ...], ...]) -> tuple[tuple[StageOrder, ...], ...]:
        return tuple(tuple(StageOrder(self.closes[i], self.entries[i], self.nets[i]) for i in ids) for ids in row_ids)

    def stream(self, path: Path, cutoff: float, now: float, limit: int | None = None) -> tuple[tuple[StageOrder, ...], ...]:
        return self.read_streams(self.stream_ids(path, cutoff, now, limit))

    def open_progress(self, path: Path, entries: Sequence[float], now: float) -> tuple[int, ...]:
        """Count outstanding positions accepted by each selected stage."""
        active = [entry for entry in entries if entry <= now]
        counts = [0] * len(STAGES)
        tape = self.root
        for depth, window in enumerate(path):
            if not active:
                break
            if self.grid.continuous:
                # The selected path is qualified now, including positions still
                # open when its most recent gate first passed.
                if not tape.passes(window, depth, now):
                    break
            else:
                active = [entry for entry in active if tape.passes(window, depth, entry)]
            counts[depth] = len(active)
            if depth + 1 < len(path) and active:
                tape = self.child(tape, *tape.promotion(window, depth))
        return tuple(counts)

    def active_real(self, path: Path, now: float, limit: int) -> tuple[tuple[float, float], ...] | None:
        """Current Real evidence for a held position's exact Exec path."""
        if len(path) != len(STAGES):
            return None
        tape = self._decision_tape(now)
        for depth, w in enumerate(path):
            if not tape.passes(w, depth, now):
                return None
            if depth == len(STAGES) - 1:
                low, end = tape.indices(now)
                return tuple(zip(tape.times[max(low, end - limit):end],
                                 tape.values[max(low, end - limit):end]))
            tape = self.child(tape, *tape.promotion(w, depth))
        return None

    def _native(self, now: float, streams: bool, limit: int | None) -> GridResult | None:
        """The walk below in C, the same bits. None = a history it does not cover (no Auto floors, a filter, an entry floor or a custom risk rule)."""
        lib, auto = fastcore.lib, self.window_auto
        if (lib is None or auto is None or self.grid.continuous or self.grid.stress_2bp or self.main_filter is not None or self.entry_floor is not None
                or (self.base_risk is not None and self.risk_rule is None)):
            return None
        if self._columns is None:
            self._columns = (array("d", self.closes), array("d", self.entries), array("d", self.nets), array("d", (auto.fallback, *auto.candidates)))
        closes, entries, nets, floors = self._columns
        max_dd, consistency = self.risk_rule if self.base_risk is not None and self.risk_rule else (0.0, 0.0)
        end = bisect_left(self.closes, now)
        out = lib.grid(closes, entries, nets, end, self.grid.packed_rules, floors, float(now), float(self.lookback), float(self.stage_increase),
                       float(self.stage_cap), self.base_floor_cap is not None, float(self.base_floor_cap or 0.0),
                       0 if self.base_risk is None else 1 if self.risk_rule else 2, float(max_dd), float(consistency), auto.minimum, auto.tolerance,
                       auto.orders_factor, auto.refit_every, MAX_WINDOW_OBSERVATIONS, auto_set_pf.TRAINING_HOURS * 3600.0, float(auto_set_pf.REFIT_SECONDS),
                       streams, -1 if limit is None else limit, float(self.block_pf))
        if out is None:
            return None
        counts, picks, evidence, dd_until, along = out
        path: list[Window] = []
        for depth, pick in enumerate(picks):
            path.append(self.grid.rules[depth, path[0].long if path else 0][pick])
        result = GridResult(tuple(StageCount(*c) for c in counts), tuple(path), Evidence(*evidence))
        result.counts[0].observe(self.grid,0,0,end-bisect_left(self.closes,now-self.lookback,0,end))
        if along is not None:
            stages, base_ids, base = along
            row_ids = tuple(ids for ids, _, _, _ in stages)
            blocks = tuple(tuple(Evidence(*e) for e in group) for _, _, group, _ in stages)
            result = GridResult(result.counts, result.path, result.evidence, self.read_streams(row_ids), row_ids,
                                tuple(sum(group, Evidence()) for group in blocks), tuple(Evidence(*post) for _, post, _, _ in stages), blocks,
                                Evidence(*base), tuple(base_ids), selected_floors=tuple(asked for _, _, _, asked in stages))
        until = math.inf if auto.refit_every else (math.floor(now / auto_set_pf.REFIT_SECONDS) + 1.0) * auto_set_pf.REFIT_SECONDS
        if self.base_risk is not None and self.max_dd_s is not None:
            until = min(until, dd_until)
        self._slot = (result, now, until, bool(streams), limit, None, (bisect_left(self.closes, now - self.lookback), end))
        return result

    def evaluate(self, now: float, *, streams: bool = False, limit: int | None = None) -> GridResult:
        hit = self._cached(now, streams, limit)
        if hit is not None:
            return hit
        native = self._native(now, streams, limit)
        if native is not None:
            return native
        right = bisect_left(self.closes, now)
        if right - bisect_left(self.closes, now - self.lookback, 0, right) < self.grid.sample_bounds[0, 0][0]:
            root = self._decision_tape(now)
            low, high = root.indices(now)
            result = self.grid.insufficient(root.values[low:high])
            self._remember(now, root, result, streams, limit)
            return result
        validated_base_mask = 0
        root = self._decision_tape(now)
        bounds = self.grid.sample_bounds

        @lru_cache(maxsize=2048)
        def last_stage(ids: tuple[int, ...], base_long: int) -> GridResult:
            return walk(len(STAGES) - 1, _Tape(self, ids, depth=len(STAGES) - 1 if self.stage_increase > 0 else 0), base_long)

        @lru_cache(maxsize=128)
        def walk(depth: int, tape: _Tape, base_long: int) -> GridResult:
            nonlocal validated_base_mask
            counts = tuple(StageCount() for _ in STAGES[depth:])
            tally = counts[0]
            choices = self.grid.rules[depth, base_long]
            if not choices:
                return GridResult(counts)
            tally.evaluated = len(choices)
            start, end = tape.indices(now)
            size = end - start
            tally.observe(self.grid,depth,base_long,size)

            tally.all_orders, tally.all_gain, tally.all_loss = tape.evidence(size, end)     # manual floors hand Exec its newest orders only (last_stage)
            if size < bounds[depth, base_long][0]:
                return GridResult(counts)
            results: dict[tuple[int, int, str], Evidence | None] = {}
            paths: dict[tuple[int, int, tuple | None], tuple[Window, int]] = {}
            picked_path: Path = ()
            picked_evidence = Evidence()
            picked_key = (0, (0.0, 0))
            filter_ok = depth != 1 or not self.main_filter or self.main_filter(
                tape.values[max(start, end - self.filter_need):end]
            )

            for w in choices:
                if size < w.need:
                    continue
                tally.sample_full += 1
                if not filter_ok:
                    continue
                for n, offset, kind in window_blocks(w, depth):
                    if not n:
                        continue
                    key = (n, offset, kind)
                    if key not in results:
                        results[key] = tape.test(n, end - offset, kind, now, offset)
                    if results[key] is None:
                        break
                else:
                    key = (w.need, 0, "real_pf" if depth == 2 else "pf")
                    if key not in results:
                        results[key] = tape.test(w.need, end, key[2], now)
                    evidence = results[key]
                    if evidence is None:
                        continue
                    tally.qualified += 1
                    tally.negative_short += int(w.short_mode == "negative")
                    tally.negative_last += int(w.last_mode == "negative")
                    tally.orders += evidence.count
                    tally.gain += evidence.gain
                    tally.loss += evidence.loss
                    if depth == len(STAGES) - 1:
                        candidate_key = (1, evidence_rank(evidence))
                        if candidate_key > picked_key:
                            picked_path, picked_evidence, picked_key = (w,), evidence, candidate_key
                        continue
                    key = (w.long if depth == 0 else base_long, *tape.promotion(w, depth))
                    first, copies = paths.get(key, (w, 0))
                    paths[key] = (first, copies + 1)

            for (long, mask, admissions), (first, copies) in paths.items():
                if streams and depth == 0:
                    validated_base_mask |= mask
                if depth == len(STAGES) - 2 and self.window_auto is None:
                    max_window = bounds[depth + 1, long][1]
                    ids = self.latest_members(tape, mask, start, end, max_window)
                    next_result = last_stage(ids, long)
                else:
                    next_result = walk(depth + 1, self.child(tape, mask, admissions), long)
                for dest, source in zip(counts[1:], next_result.counts):
                    dest.add(source, copies)
                candidate_key = (1 + len(next_result.path), next_result.rank)
                if candidate_key > picked_key:
                    picked_path = (first, *next_result.path)
                    picked_evidence, picked_key = next_result.evidence, candidate_key
            return GridResult(counts, picked_path, picked_evidence)

        try:
            result = walk(0, root, 0)
        finally:
            walk.cache_clear()
            last_stage.cache_clear()
        if streams and result.path:
            row_ids, post = [], []
            for tape in self.related_tapes(result.path, root):
                start, end = tape.indices(now)
                post.append(tape.evidence(end - start, end))
                shown = start if limit is None else max(start, end - limit)
                row_ids.append(tuple(tape.ids[shown:end]))
            row_ids = tuple(row_ids)
            blocks, floors = self.selected_blocks(result.path, now, root)
            selected = tuple(sum(group, Evidence()) for group in blocks)
            low, high = root.indices(now)
            # A Base position can belong to several qualifying First Stage Sets.
            # Preserve its exact membership in each path, but contribute it once
            # to the Base Set's aggregate and let relations deduplicate signals.
            base_ids = self.latest_members(root, validated_base_mask, low, high, high - low)
            base_net = [self.nets[i] for i in base_ids]
            base = Evidence(len(base_ids), math.fsum(x for x in base_net if x > 0),
                            math.fsum(-x for x in base_net if x < 0))
            result = GridResult(result.counts, result.path, result.evidence, self.read_streams(row_ids), row_ids,
                              selected, tuple(post), blocks, base, base_ids, selected_floors=floors)
            self._remember(now, root, result, streams, limit)
            return result
        self._remember(now, root, result, streams, limit)
        return result
