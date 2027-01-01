"""Forward results after a losing run or full recovery, per independent relation."""

from collections import Counter
import numpy as np
from block_matrix import keys, risk_edge


def states(values):
    """Signed run length. Positive codes mark losses, negative codes their recovery.

    The first positive settlement must clear the entire run. Runs beyond six
    are ineligible, never treated as another six. Index zero is the cold state.
    """
    codes = np.zeros(len(values) + 1, dtype=np.int8)
    if not len(values):
        return codes
    nonnegative = values >= -1e-12
    i = np.arange(1, len(codes))
    last = np.maximum.accumulate(np.where(nonnegative, i, 0))
    run = i - last
    codes[1:] = np.where(run <= 6, run, 0)
    prior = np.r_[0, run[:-1]]
    curve = np.r_[0.0, values.cumsum()]
    recovered = (
        nonnegative
        & (prior >= 1)
        & (prior <= 6)
        & (curve[i] - curve[i - prior - 1] > 1e-12)
    )
    codes[1:][recovered] = -prior[recovered]
    return codes


class RelateMatrix:
    """Share closed tapes with Block, but keep separate decisions and statistics."""

    def __init__(self, history):
        self.data = history
        self.cfg = history.cfg
        self.memo = {}
        self.fits = {}
        self.stats = Counter()
        self.passed = Counter()

    def evaluate(self, key, at):
        series = self.data.history(key)
        if not series:
            return 0, 0, 0.0
        closed, opened, values = series
        lo, hi = np.searchsorted(closed, (at - self.data.horizon, at), side="right")
        if hi - lo < self.cfg.relate_samples:
            return 0, 0, 0.0
        old = self.memo.get(key)
        if old and old[:2] == (lo, hi):
            return old[2]
        stress = getattr(self.cfg, "strategy_edge_stress_bps", 0.)/10000
        ts = closed[lo:hi]
        starts = np.r_[0, np.flatnonzero(np.diff(ts)) + 1]
        stamps = ts[starts]
        codes = states(np.add.reduceat(values[lo:hi] - stress, starts))
        code = int(codes[-1])
        decision = (code, 0, 0.0)
        if code:
            # Label each observation at its own entry, not by the outcome
            # immediately preceding settlement of an overlapping position.
            idx = np.searchsorted(stamps, opened[lo:hi], side="right")
            selected = np.flatnonzero(codes[idx] == code) + lo
            n = len(selected)
            ratio = 0.0
            if n >= self.cfg.relate_samples:
                step = self.cfg.relate_stride
                end = n - (n - self.cfg.relate_samples) % step
                # Neither refresh cuts nor training windows split simultaneous closes.
                if end < n and closed[selected[end - 1]] == closed[selected[end]]:
                    # At cold start, a complete event can straddle the minimum.
                    # Include it once observed instead of waiting a whole stride.
                    ts_selected = closed[selected]
                    cut = np.searchsorted(ts_selected, ts_selected[end], side="left")
                    end = (cut if cut >= self.cfg.relate_samples else
                           np.searchsorted(ts_selected, ts_selected[end], side="right"))
                first = max(0, end - 200)
                if first and closed[selected[first - 1]] == closed[selected[first]]:
                    first = np.searchsorted(
                        closed[selected], closed[selected[first]], side="right"
                    )
                if end - first >= self.cfg.relate_samples:
                    train = selected[first:end]
                    cache_key = (key, code)
                    cached = self.fits.get(cache_key)
                    if cached is None or not np.array_equal(cached[0], train):
                        net = values[train] - stress
                        gain = net.clip(0).sum()
                        loss = (-net).clip(0).sum()
                        edge = 0.0
                        if gain > loss and gain >= self.cfg.relate_min_pf * loss:
                            edge = risk_edge(net, closed[train])
                        bonus = (
                            self.cfg.relate_budget
                            * min(1.0, 2 * edge)
                            * len(net)
                            / (len(net) + self.cfg.relate_samples)
                        )
                        cached = self.fits[cache_key] = (train.copy(), float(bonus))
                        self.stats["refits"] += 1
                    # A slower fit cannot authorize a stale failing recent window.
                    # Include the entire first event at the recent PF boundary.
                    # Which symbol sorts first must never change this decision.
                    start = n - self.cfg.relate_samples
                    if start and closed[selected[start - 1]] == closed[selected[start]]:
                        start = np.searchsorted(
                            closed[selected], closed[selected[start]], side="left"
                        )
                    latest = values[selected[start:]] - stress
                    if (
                        latest.sum() > 0
                        and latest.clip(0).sum()
                        >= self.cfg.relate_min_pf * (-latest).clip(0).sum()
                    ):
                        ratio = cached[1]
            decision = (code, n, ratio)
        self.memo[key] = (lo, hi, decision)
        return decision

    def multiplier(self, sid, symbol, direction, at):
        relations = keys(sid, symbol, direction)
        active = []
        total = 0.0
        for key in relations:
            code, _, bonus = self.evaluate(key, at)
            self.stats["evaluations"] += 1
            if bonus > 0 and self.data.period_scale(key, at) == 1.:
                tag = (key[0], abs(code), "recovery" if code < 0 else "loss")
                self.passed[tag] += 1
                active.append(tag)
                total += bonus
        return 1.0 + total / len(relations), tuple(active)
