"""Causal minimum-PF training for one independent Exec Set."""

from bisect import bisect_left, bisect_right
from itertools import islice
import math
from array import array
from typing import Iterable, Iterator, Sequence

import fastcore

TRAINING_HOURS = 72
REFIT_SECONDS = 8 * 3600
DEFAULT_MIN_ADMITTED = 20
RATIO_MIN, RATIO_MAX, RATIO_DEFAULT = 1, 10, 4
STATIC_RATIO_DEFAULT = 3.0
STAGE_INCREASE_DEFAULT = 1.0      # factor: every later stage raises the part above 1 by factor x 10 %
DEFAULT_FALLBACKS = {"minimal": 1.24, "short": 1.42}


def static_ratio(value) -> float:
    """Static TP ladder, 1..10 on a 0.2 grid. Missing or invalid input uses 3."""
    if isinstance(value, bool):
        return STATIC_RATIO_DEFAULT
    try:
        v = float(value)
    except (TypeError, ValueError):
        return STATIC_RATIO_DEFAULT
    if not math.isfinite(v):
        return STATIC_RATIO_DEFAULT
    return math.floor(min(10., max(1., v)) * 5 + .5 + 1e-9) / 5


def ratio_of(value) -> int:
    """minPfRatio: a whole number 1 .. 10; anything else is off (0). Low = more orders at a lower PF, high = fewer orders at a higher PF."""
    try:
        ratio = float(value)
    except (TypeError, ValueError):
        return 0
    return int(ratio) if ratio == int(ratio if math.isfinite(ratio) else 0) and RATIO_MIN <= ratio <= RATIO_MAX else 0


def ratio_floor(tp_pct: float, ratio: float) -> float:
    """The Base-stage minimum PF of a TP distance (percent of price), CTS-K-N's baseMinPfFromTakeProfit: 1 + ratio / 10 x TP %. Ratio 4: 1.08 at 0.2 %."""
    return min(10.0, max(1.0, round(1.0 + ratio / 10.0 * tp_pct + 2.220446049250313e-16, 4)))


def ratio_orders_factor(ratio: float) -> float:
    """The same ratio for the Auto choice: how much the share of admitted orders weighs against the PF (1 -> 0.9, 4 -> 0.6, 10 -> 0 = the PF alone)."""
    return round((RATIO_MAX - ratio) / 10.0, 4)


def training_window(now: float) -> tuple[float, float]:
    end = math.floor(now / REFIT_SECONDS) * REFIT_SECONDS
    return end - TRAINING_HOURS * 3600, end


def observations(closes: Sequence[float], entries: Sequence[float], nets: Sequence[float],
                 previous: int, lower: float, upper: float) -> list[tuple[float, float]]:
    """A trade has a label only after it closes. Its signal uses only earlier closes."""
    return [(entry_pf, net) for _, entry_pf, net in dated_observations(closes, entries, nets, previous, lower, upper)]


def dated_observations(closes: Sequence[float], entries: Sequence[float], nets: Sequence[float],
                       previous: int, lower: float, upper: float) -> Iterator[tuple[float, float, float]]:
    end = bisect_left(closes, upper)
    start = bisect_left(closes, lower, 0, end)
    gains, losses = [0.0], [0.0]
    for i in range(end):
        gains.append(gains[-1] + max(0.0, nets[i]))
        losses.append(losses[-1] + max(0.0, -nets[i]))
    for i in range(start, end):
        before = bisect_left(closes, entries[i], 0, i)
        if before < previous:
            continue
        gain = gains[before] - gains[before - previous]
        loss = losses[before] - losses[before - previous]
        if losses[before] > 0 and loss <= 1e-10 * losses[before]:
            loss = math.fsum(-x for x in nets[before - previous:before] if x < 0)
        if gains[before] > 0 and gain <= 1e-10 * gains[before]:
            gain = math.fsum(x for x in nets[before - previous:before] if x > 0)
        if gain > 0:
            yield closes[i], gain / loss if loss > 0 else math.inf, nets[i]


class RollingFloors:
    """One Set's floor at any entry clock, using only outcomes closed before that hour."""

    def __init__(self, closes: Sequence[float], entries: Sequence[float], nets: Sequence[float],
                 previous: int, min_admitted: int, fallback: float, candidates: Sequence[float],
                 tolerance: float, orders_factor: float, refit_every: int = 0) -> None:
        self.closes = array("d")
        self._entry_pfs = array("d")
        self._net_returns = array("d")
        if fastcore.lib is not None and previous >= 1:
            columns = (x if isinstance(x, array) and x.typecode == "d" else array("d", x) for x in (closes, entries, nets))
            for column, packed in zip((self.closes, self._entry_pfs, self._net_returns), fastcore.lib.dated(*columns, previous)):
                column.frombytes(packed)
        else:
            for close, entry_pf, net in dated_observations(closes, entries, nets, previous, -math.inf, math.inf):
                self.closes.append(close)
                self._entry_pfs.append(entry_pf)
                self._net_returns.append(net)
        self.fallback = fallback
        self.options = min_admitted, fallback, tuple(candidates), tolerance, orders_factor
        self._fit: dict[tuple[int, int], float | None] = {}
        # minPfSetAutoEvery: 0 = refit every hour (the earlier behaviour). Above 0 the Set is fitted once it has enough samples for two folds, then
        # only after that many NEW closed samples: the fit sits on an anchor index that depends on the data alone (never on the order of calls).
        self.refit_every = max(0, int(refit_every))
        self._anchored: dict[int, float | None] = {}
        self.fits = 0

    def learned(self, when: float) -> float | None:
        lower, upper = training_window(when)
        if self.refit_every:
            end = bisect_left(self.closes, upper)
            first = 2 * max(3, (self.options[0] + 1) // 2)
            if end < first:
                return None
            anchor = first + ((end - first) // self.refit_every) * self.refit_every
            if anchor not in self._anchored:
                lo = bisect_left(self.closes, self.closes[anchor - 1] - TRAINING_HOURS * 3600)
                pairs = zip(memoryview(self._entry_pfs)[lo:anchor], memoryview(self._net_returns)[lo:anchor])
                self._anchored[anchor] = _fit(pairs, anchor - lo, *self.options)
                self.fits += 1
            return self._anchored[anchor]
        start, end = bisect_left(self.closes, lower), bisect_left(self.closes, upper)
        if (start, end) not in self._fit:      # same samples as an earlier hour = same fit: nothing changed, nothing recomputed
            pairs = zip(memoryview(self._entry_pfs)[start:end], memoryview(self._net_returns)[start:end])
            self._fit[(start, end)] = _fit(pairs, end - start, *self.options)
            self.fits += 1
        return self._fit[(start, end)]

    def at(self, when: float) -> float:
        learned = self.learned(when)
        return self.fallback if learned is None else learned


def _outcomes(pairs: Iterable[tuple[float, float]], floors: tuple[float, ...]) -> list[tuple[int, float, float]]:
    """Bin each observation once, then accumulate the results at every floor."""
    buckets = [[0, 0.0, 0.0] for _ in floors]
    for entry_pf, net in pairs:
        index = bisect_right(floors, entry_pf + 1e-12) - 1
        if index >= 0:
            bucket = buckets[index]
            bucket[0] += 1
            bucket[1] += max(0.0, net)
            bucket[2] += max(0.0, -net)
    count = 0
    gain = loss = 0.0
    outcomes = []
    for n, g, l in reversed(buckets):
        count += n
        gain += g
        loss += l
        outcomes.append((count, gain, loss))
    return outcomes[::-1]


def fit(pairs: Sequence[tuple[float, float]], min_admitted: int, fallback: float,
        candidates: Sequence[float], tolerance: float, orders_factor: float) -> float | None:
    """Use a Set's own chronological folds to improve on its fallback.

    Give both folds enough admitted trades. Require positive net expectancy in
    both. Shrink short and loss-free samples before comparing PF and coverage.
    """
    return _fit(iter(pairs), len(pairs), min_admitted, fallback, candidates, tolerance, orders_factor)


def _fit(pairs: Iterator[tuple[float, float]], length: int, min_admitted: int, fallback: float,
         candidates: Sequence[float], tolerance: float, orders_factor: float) -> float | None:
    minimum = max(3, (min_admitted + 1) // 2)
    if length < 2 * minimum:
        return None
    floors = tuple(sorted({fallback, *candidates}))
    earlier = _outcomes(islice(pairs, length // 2), floors)
    recent = _outcomes(pairs, floors)
    best = None
    fallback_score = 0.0
    for floor, first, second in zip(floors, earlier, recent):
        if min(first[0], second[0]) < minimum:
            continue
        estimates = []
        for count, gain, loss in (first, second):
            pf = min(5.0, gain / loss) if loss > 0 else (5.0 if gain > 0 else 0.0)
            estimates.append((pf - 1) * count / (count + min_admitted))
        score = min(estimates)
        if score <= 0:
            continue
        count = first[0] + second[0]
        if orders_factor > 0:
            score *= (count / length) ** orders_factor
        if floor == fallback:
            fallback_score = score
        candidate = (score, count, -floor)
        if best is None or candidate > best:
            best = candidate
    if best is None or best[0] <= fallback_score * (1 + tolerance) + 1e-12:
        return None
    return -best[2]
