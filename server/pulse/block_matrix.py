"""Entry-time, closed-only Block evaluations for screened x01 configurations."""
from collections import defaultdict, Counter
from itertools import chain
import numpy as np


def keys(sid, symbol, direction):
    # The full set id includes TP, exit, side, timeframe and tactic. The
    # indication relation deliberately shares observations across exits.
    head = sid.split("|", 1)[0]
    name = head.split("@", 1)[0].split("#", 1)[0]
    return (("config", sid), ("overall", "*"), ("symbol", symbol),
            ("direction", str(direction)), ("indication", name),
            ("type", head.rsplit(":", 1)[-1]))


def step_period_key(sid, direction):
    """Separate TP and side even when indications share the Overall matrix."""
    parts = sid.rsplit("|", 2)
    if len(parts) != 3 or not parts[-2].startswith("s") or not parts[-2][1:].replace(".", "", 1).isdigit():
        return None
    return ("step-side", f"{parts[-2]}:{direction}")


def supported(cfg, step, nets, pf):
    """Check the exact symbol/config/side before allocating a live slot.

    TP5 requires its own observations. Other steps can start on sufficiently
    strong pooled configuration evidence. Neither can override a losing window.
    """
    n = cfg.block_local_n
    if not (cfg.block_enabled and cfg.block_auto and n):
        return True
    if len(nets) < n:
        return step != 5 and pf >= cfg.block_cold_pf
    return sum(nets[-n:]) > 1e-12


def risk_edge(sample, timestamps=None):
    """Bound each count by its weaker half and its peak-to-trough loss."""
    mid = len(sample) // 2
    increments = sample
    if timestamps is not None:
        # Simultaneous closes are one equity event. Do not divide a single
        # event between the training and confirmation halves.
        cuts = np.flatnonzero(np.diff(timestamps)) + 1
        if not len(cuts):
            return 0.
        mid = int(cuts[np.argmin(abs(cuts - mid))])
        increments = np.add.reduceat(sample, np.r_[0, cuts])
    halves = (sample[:mid], sample[mid:])
    edge = min(float(part.sum()) / max(float(abs(part).sum()), 1e-12) for part in halves)
    curve = np.r_[0., increments.cumsum()]
    drawdown = float((np.maximum.accumulate(curve) - curve).max())
    net = float(curve[-1])
    return max(0., edge) * max(0., net) / max(net + drawdown, 1e-12)


class BlockMatrix:
    """One immutable cohort. Each count tests a different span of closed results.

    Positive and back-to-positive occurrences have separate forward samples.
    Both paths must show positive net in each half and pass the combined PF.
    """
    def __init__(self, cfg, tapes, days):
        self.cfg = cfg
        self.horizon = int(days * 86400000)
        self.counts = tuple(cfg.block_counts)
        self.spans = np.array(self.counts, dtype=np.int64) * cfg.block_window
        self.groups = defaultdict(list)
        self.arrays = {}
        self.memo = {}
        self.periods = {}
        self.stats = Counter()
        self.passed = Counter()
        for row in sorted(chain.from_iterable(tapes), key=lambda x: (x[0],x[5],x[1],x[2],x[3],x[4])):
            closed, sid, symbol, direction, net, opened = row
            if closed <= opened or not np.isfinite(net):
                raise ValueError("Invalid closed Block result")
            item = (closed, opened, net)
            for key in keys(sid, symbol, direction):
                if key[0] == "config" or cfg.block_overall:
                    self.groups[key].append(item)
            if getattr(cfg, "block_step_periods", False) and cfg.block_overall:
                key = step_period_key(sid, direction)
                if key is not None:
                    self.groups[key].append(item)

    def history(self, key):
        if key not in self.arrays:
            data = self.groups.pop(key, ())
            self.arrays[key] = tuple(np.asarray(col, dtype=dtype) for col, dtype in
                zip(zip(*data), (np.int64, np.int64, np.float64)))
        return self.arrays[key]

    def period_scale(self, key, at):
        """Reduce exposure on weak rolling 1h and 24h settled cohorts."""
        if not self.cfg.block_period_risk:
            return 1.
        arrays = self.history(key)
        if not arrays:
            return 1.
        closed, _, values = arrays
        day, hour, end = np.searchsorted(closed, (at-86400000, at-3600000, at), side="right")
        stamp = (day, hour, end)
        cached = self.periods.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
        scale = 1.
        for start, minimum, penalty in ((day, 24, .45), (hour, 6, .25)):
            if end - start >= minimum and closed[start] < closed[end-1]:
                sample = values[start:end]
                if sample.sum() - len(sample)*getattr(self.cfg, "block_stress_bps", 0.)/10000 < -1e-12:
                    scale *= 1. - penalty
        self.periods[key] = (stamp, scale)
        return scale

    def evaluate(self, key, at):
        # Cache one boundary per relation. Neither a later close nor expiry
        # can reuse earlier evidence, even when requests arrive out of order.
        a = self.history(key)
        if not a:
            return ()
        closed, opened, values = a
        lo, hi = np.searchsorted(closed, (at-self.horizon, at), side="right")
        cached = self.memo.get(key)
        if cached and cached[:2] == (lo, hi):
            return cached[2]
        if hi-lo < self.cfg.block_window:
            return ()
        # Up to 200 prior trades per relation. Use the same opening-time
        # boundaries for training and scoring. Equal timestamps remain distinct.
        first = max(lo, hi-200)
        # Exclude an incomplete timestamp at the edge of the training sample.
        if self.cfg.block_complete_groups and first > lo and closed[first] == closed[first-1]:
            first = np.searchsorted(closed, closed[first], side="right")
        if first == hi:
            return ()
        ends = np.searchsorted(closed[lo:hi], opened[first:hi], side="right")
        ends = np.append(ends, hi-lo)[:, None]
        # A window may expand to include all settlements at its left edge.
        # Move the preceding window back one *complete* block as well.
        stamps = closed[lo:hi]
        def boundary(index):
            if not self.cfg.block_complete_groups:
                return index
            return np.where(index < 0, index, np.searchsorted(stamps, stamps[index.clip(0)]))

        left = boundary(ends - self.spans)
        prior_end = boundary(ends - self.cfg.block_window)
        prior_left = boundary(prior_end - self.spans)
        stress = getattr(self.cfg, "strategy_edge_stress_bps", 0.)/10000
        prefix = np.r_[0., np.cumsum(values[lo:hi] - stress)]
        net = prefix[ends] - prefix[left.clip(0)]
        previous = prefix[prior_end.clip(0)] - prefix[prior_left.clip(0)]
        recent = prefix[ends] - prefix[prior_end.clip(0)]
        positive = (left >= 0) & (net > 1e-12) & (recent > 1e-12)
        recovery = positive & (prior_left >= 0) & (previous < -1e-12)
        outcomes = values[first:hi] - stress
        decisions = []
        for name, mask in (("positive",positive & ~recovery), ("recovery",recovery)):
            for j,count in enumerate(self.counts):
                sample = outcomes[mask[:-1,j]]
                gain = float(sample.clip(0).sum())
                loss = float((-sample).clip(0).sum())
                ratio = 0.
                if (mask[-1,j] and len(sample) >= self.cfg.block_samples and gain > loss
                    and gain >= max(1., self.cfg.block_performing)*loss
                    and (self.cfg.block_risk_adjust or
                         (sample[:len(sample)//2].sum() > 0 and sample[len(sample)//2:].sum() > 0))):
                    # Shrink small samples and cap each independent count's
                    # contribution. Never recover losses by increasing a loser.
                    edge = (risk_edge(sample, closed[first:hi][mask[:-1,j]]) if self.cfg.block_risk_adjust
                            else (gain-loss)/(gain+loss))
                    ratio = self.cfg.block_ratio * min(1., 2*edge) * len(sample)/(len(sample)+self.cfg.block_samples)
                decisions.append((count,name,len(sample),gain,loss,float(ratio)))
        self.memo[key] = (lo, hi, tuple(decisions))
        return self.memo[key][2]

    def multiplier(self, s, symbol, direction, at):
        if not self.cfg.block_enabled:
            return 1., 0
        increments = []
        scale = 1.
        relations = keys(s.id,symbol,direction)
        if getattr(self.cfg, "block_step_periods", False) and self.cfg.block_overall:
            key = step_period_key(s.id,direction)
            if key is not None:
                scale = self.period_scale(key, at)
        for key in relations:
            if key[0] != "config" and not self.cfg.block_overall:
                continue
            factor = self.period_scale(key, at)
            scale = min(scale, factor)
            rows = self.evaluate(key,at)
            self.stats["evaluations"] += len(rows)
            active = [r for r in rows if r[-1] > 0]
            if active and factor == 1.:
                # A relation gets at most one increment. Correlated horizons
                # contribute their mean rather than multiplying the position.
                increments.append(sum(r[-1] for r in active)/len(active))
                for count,mode,*_ in active:
                    self.passed[key[0],count,mode] += 1
        level = len(increments)
        if level < self.cfg.block_min_level:
            return self.cfg.block_unconfirmed * scale, level
        # Split one volume budget across relations. Even identical evidence
        # shared by all six groups cannot spend the budget six times.
        slots = len(relations) if self.cfg.block_overall else 1
        return scale * min(self.cfg.block_max_mult,1.+sum(increments)/slots),level
