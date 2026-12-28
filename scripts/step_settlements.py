"""Entry-time StageGrid cohorts and separately executed settlements by target."""
from collections import defaultdict
from bisect import bisect_right
import numpy as np


class Settlements:
    def __init__(self, hours):
        self.start = hours[0]
        self.minutes = len(hours) * 60
        self.pnl = defaultdict(lambda: np.zeros(self.minutes, dtype=np.float64))
        self.stats = defaultdict(lambda: [0, 0., 0.])

    def add(self, key, close, net):
        minute = int((close - self.start - 1) // 60)
        if not 0 <= minute < self.minutes:
            raise ValueError('Settlement outside report')
        self.pnl[key][minute] += net
        stats = self.stats[key]
        stats[0] += 1
        stats[1] += max(net, 0.)
        stats[2] += max(-net, 0.)

    def summary(self, step, stage):
        key = step, stage
        count, gain, loss = self.stats[key]
        minute = self.pnl[key]
        del self.pnl[key]
        hourly = minute.reshape(-1, 60).sum(axis=1)
        equity = np.r_[0., minute.cumsum()]
        dd = np.maximum.accumulate(equity) - equity
        return dict(step=step, stage=stage, orders=count, pf=gain/loss if loss else None,
                    gain=gain, loss=loss, net_pp=100*(gain-loss), max_dd_pp=100*float(dd.max()),
                    positive_hours=int((hourly > 1e-12).sum()),
                    negative_hours=int((hourly < -1e-12).sum()), hours=len(hourly))


def step_settlements(sg, book, tapes, hours, trades):
    """Count each closed Set observation once per stage passed at its entry.

    Rolling evidence windows overlap. Never sum their membership counts.
    Paper cohorts exclude portfolio selection, sizing and account limits.
    """
    if not book.stage_grid or hasattr(tapes, 'tape_source'):
        raise ValueError('Entry cohorts require fixed native StageGrid tapes')
    data = Settlements(hours)
    end = hours[-1] + 3600
    by_id = {st.id: book.step_bucket(st) for st in book.by_idx}
    # The longest observed duration only bounds the range scan. Future exits
    # never enter the verdict, which reads the strict prefix at entry.
    durations = {}
    for st in book.by_idx:
        closes, entries, _ = tapes.by_set[st.idx]
        durations[st.idx] = max((x-e for x,e in zip(closes,entries)), default=0)
    auto = sg.AutoFloors(book, tapes)
    for hour in hours:
        auto.apply(book, hour)
        for st in book.by_idx:
            step = by_id[st.id]
            closes, entries, gross = tapes.by_set[st.idx]
            left = bisect_right(closes, hour)
            right = bisect_right(closes, min(end, hour + 3600 + durations[st.idx]))
            indices = (i for i in range(left, right) if hour <= entries[i] < hour + 3600)
            last = None
            for i in sorted(indices, key=entries.__getitem__):
                entry = entries[i]
                if entry != last:
                    path = sg.grid_at(book, tapes, st, entry, streams=False).path
                    last = entry
                net = gross[i] - tapes.cf
                for stage in sg.STAGES[:len(path)]:
                    data.add((step, stage), closes[i], net)
    for row in trades:
        if hours[0] <= row['t_in'] < end and row['t'] <= end:
            data.add((by_id[row['set']], 'executed'), row['t'], row['net'])
    return [data.summary(step, stage) for step in sorted(set(by_id.values()))
            for stage in (*sg.STAGES, 'executed')]
