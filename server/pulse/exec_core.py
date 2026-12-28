"""Per-desk verified Exec parent outcomes. Rebuild from the complete local journal."""
import math


class ExecutedCore:
    def __init__(self):
        self.rows = {}
        self.seen = set()
        self.recent = {}

    def close(self, rec, cash):
        if not rec.exec_lane_id or not rec.set_id or getattr(rec, "ours", True) is False:
            return
        if cash is None or not math.isfinite(cash):
            return
        key = (rec.set_id, rec.exec_lane_id, rec.symbol, rec.side)
        identity = getattr(rec, "client_id", "") or (key, rec.t)
        if identity in self.seen:
            return
        self.seen.add(identity)
        totals = self.rows.setdefault(key, [0, 0., 0.])
        window = self.recent.setdefault(key, [])
        window.append(cash)
        del window[:-20]
        totals[0] += 1
        totals[1] += max(0., cash)
        totals[2] += max(0., -cash)

    def verdict(self, key, floor=1.05):
        n, gain, loss = self.rows.get(key, (0, 0., 0.))
        return dict(closed=n, gain=gain, loss=loss, pf=gain/loss if loss else None,
                    noLoss=not loss and gain > 0, minPF=floor,
                    qualified=n >= 20 and gain > loss and gain >= floor * loss)

    def axis_ratio(self, key, high):
        return axis_factor(self.recent.get(key, ()), self.verdict(key)["qualified"], high)

    def report(self):
        return [dict(setId=k[0], lane=k[1], symbol=k[2], side=k[3], **self.verdict(k))
                for k in tuple(self.rows)]


def annotate_executions(trades, floor=1.05, axis_high=1.):
    """Apply the same lifetime ledger to simulated final parents in event time.
    No open marks, fills, paper candidates or future returns may train a decision.
    """
    import heapq
    from types import SimpleNamespace
    book = ExecutedCore()
    pending = []
    for i, row in enumerate(sorted(trades, key=lambda x: x['t_in'])):
        while pending and pending[0][0] < row['t_in']:
            _, _, parent, cash = heapq.heappop(pending)
            book.close(parent, cash)
        key = (row['set'], row.get('execLaneId') or row.get('lane') or 'pos',
               row['symbol'], row['tr']['dir'])
        row['coreResults'] = book.verdict(key, floor)
        if axis_high > 1 and row.get("execLaneId"):
            ratio = axis_factor(book.recent.get(key, ()), row["coreResults"]["qualified"], axis_high)
            row.setdefault("_beforeAxisRecovery", row.get("vol", 1.))
            row["axisRecoveryRatio"] = ratio
            row["vol"] = row["_beforeAxisRecovery"] * ratio
        if not row.get('open_at_end'):
            parent = SimpleNamespace(set_id=key[0], exec_lane_id=key[1], symbol=key[2],
                                     side=key[3], client_id=i+1)
            heapq.heappush(pending, (row['t'], i, parent, row['net']*row.get('vol', 1.)))


def axis_factor(recent, qualified, high):
    """Bounded correction after one or two losses, with a profitable full and recent window."""
    if len(recent)<20 or not isinstance(high,(int,float)) or not math.isfinite(high) or high<=1:
        return 1.
    gain=sum(v for v in recent if v>0)
    loss=-sum(v for v in recent if v<0)
    if qualified and all(v<0 for v in recent[-3:]):
        return .5
    if qualified and gain>1.2*loss and recent[-1]<0:
        return min(high,1.5)
    return 1.
