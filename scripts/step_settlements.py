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


def step_settlements(sg, book, tapes, hours, trades, *, real_sets=None):
    """Count each closed Set observation once per stage passed at its entry.

    Rolling evidence windows overlap. Never sum their membership counts.
    Paper cohorts exclude portfolio selection, sizing and account limits.
    """
    if not book.stage_grid or hasattr(tapes, 'tape_source'):
        raise ValueError('Entry cohorts require fixed native StageGrid tapes')
    data = Settlements(hours)
    # Count decisions once per Set/clock even when several symbols enter.
    # A lane may recur on later clocks. Never treat its repeated tests as orders.
    active_sets = defaultdict(set)
    lane_tests = defaultdict(lambda: [0, 0, 0])
    owners = defaultdict(set)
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
                    result = sg.grid_at(book, tapes, st, entry, streams=False)
                    path = result.path
                    for stage, count in zip(sg.STAGES, result.counts):
                        totals = lane_tests[step, stage]
                        totals[0] += count.evaluated
                        totals[1] += count.sample_full
                        totals[2] += count.qualified
                    for stage in sg.STAGES[:len(path)]:
                        active_sets[step, stage].add(st.id)
                    last = entry
                net = gross[i] - tapes.cf
                if real_sets is not None and len(path) >= 3:
                    evidence = real_sets.setdefault(st.id, [0, 0., 0.])
                    evidence[0] += 1
                    evidence[1] += max(net, 0.)
                    evidence[2] += max(-net, 0.)
                for stage in sg.STAGES[:len(path)]:
                    data.add((step, stage), closes[i], net)
    for row in trades:
        if not row.get('open_at_end') and hours[0] <= row['t_in'] < end and row['t'] <= end:
            key = by_id[row['set']], 'executed'
            data.add(key, row['t'], row['net'])
            active_sets[key].add(row['set'])
            if row.get('execLaneId'):
                owners[key].add((row['set'], row['execLaneId'], row['symbol'], row['tr']['dir']))
    report = []
    for step in sorted(set(by_id.values())):
        for stage in (*sg.STAGES, 'executed'):
            summary = data.summary(step, stage)
            summary['active_sets'] = len(active_sets[step, stage])
            if stage == 'executed':
                summary['distinct_exec_owners'] = len(owners[step, stage])
            else:
                reached, full, valid = lane_tests[step, stage]
                summary.update(lane_checks=reached, full_window_checks=full, valid_checks=valid,
                               valid_pct_of_full=100*valid/full if full else None)
            report.append(summary)
    return report


def core_by_lane(trades, real_sets):
    """Report exact executed owners with a separate post-Real Set check."""
    from exec_core import ExecutedCore
    from types import SimpleNamespace
    core = ExecutedCore()
    for i, row in enumerate(trades):
        if row.get("open_at_end"):
            continue
        if not row.get("execLaneId"):
            raise ValueError("Missing Exec lane for settled order")
        parent = SimpleNamespace(client_id=i+1, set_id=row["set"], exec_lane_id=row["execLaneId"],
                                 symbol=row["symbol"], side=row["tr"]["dir"])
        core.close(parent, row["net"] * row.get("vol", 1.))
    rows = core.report()
    for item in rows:
        n, g, l = real_sets.get(item["setId"], (0, 0., 0.))
        item.update(realOrders=n, realPF=g/l if l else None, realNoLoss=g>0 and not l,
                    passedBoth=bool(item["qualified"] and g>l and n>=20))
    return rows
