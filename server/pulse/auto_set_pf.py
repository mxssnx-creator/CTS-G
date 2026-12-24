"""Causal minimum-PF training for one independent Exec Set."""

from bisect import bisect_left, bisect_right
from itertools import islice
import math
from array import array
from typing import Iterable, Iterator, Sequence

TRAINING_HOURS = 48
REFIT_SECONDS = 3600
DEFAULT_MIN_ADMITTED = 20
DEFAULT_FALLBACKS = {"minimal": 1.24, "short": 1.42}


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


def fit_slices(np, bins, nets, slices, floors, min_admitted: int, fallback: float, tolerance: float, orders_factor: float) -> list[float | None]:
    """_fit of many slices [a, b) of one observation list at once, bit-identical to the scalar rule: bincount and cumsum add in the scalar order.

    bins[i] = the highest index of `floors` (sorted, the fallback among them) that observation i reaches, -1 for none; nets[i] = its result."""
    minimum = max(3, (min_admitted + 1) // 2)
    out: list[float | None] = [None] * len(slices)
    todo = [(k, a, b) for k, (a, b) in enumerate(slices) if b - a >= 2 * minimum]
    if not todo:
        return out
    width = len(floors) + 1                                   # column 0 takes the observations under every floor
    starts = np.array([a for _, a, _ in todo])
    sizes = np.array([b - a for _, a, b in todo])
    group = np.repeat(np.arange(len(todo)), sizes)
    within = np.arange(len(group)) - np.repeat(np.cumsum(sizes) - sizes, sizes)
    rows = np.repeat(starts, sizes) + within
    fold = within >= np.repeat(sizes // 2, sizes)             # the earlier half, then the recent half
    cell = (group * 2 + fold) * width + bins[rows] + 1
    net = nets[rows]
    shape, cells = (len(todo), 2, width), len(todo) * 2 * width

    def table(weights=None):
        got = np.bincount(cell, weights=weights, minlength=cells).reshape(shape)[:, :, 1:]
        return np.cumsum(got[:, :, ::-1], axis=2)[:, :, ::-1]
    counts, gains, losses = table(), table(np.where(net > 0, net, 0.0)), table(np.where(net < 0, -net, 0.0))
    ratio = np.where(gains > 0, 5.0, 0.0)
    np.divide(gains, losses, out=ratio, where=losses > 0)
    scores = ((np.minimum(5.0, ratio) - 1) * counts / (counts + min_admitted)).min(axis=1)
    allowed = (counts.min(axis=1) >= minimum) & (scores > 0)
    admitted = counts.sum(axis=1)
    for j in np.flatnonzero(allowed.any(axis=1)):
        k, a, b = todo[j]
        best, fallback_score = None, 0.0
        for f in np.flatnonzero(allowed[j]):
            floor, score, count = floors[f], float(scores[j, f]), int(admitted[j, f])
            if orders_factor > 0:
                score *= (count / (b - a)) ** orders_factor
            if floor == fallback:
                fallback_score = score
            candidate = (score, count, -floor)
            if best is None or candidate > best:
                best = candidate
        if best[0] > fallback_score * (1 + tolerance) + 1e-12:
            out[k] = -best[2]
    return out
