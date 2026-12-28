"""Minute-clock paper replay of delayed admission to a fixed Last-N lineage."""
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import sys

import numpy as np

from hourly_lane_audit import summary
from residual_hour_probe import paths, triggers, COST, CUT, DAY, SPAN
from loss_signal_study import resolve

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "pulse"))
from stage_grid import StageGrid, StageHistory, STAGES

GRID = StageGrid.from_settings({"parallel": ["activity"]}).profiles()["activity"]


@dataclass(frozen=True)
class Trade:
    symbol: int
    start: int
    end: int
    admitted: int
    net: float


def advance(rows, prices, direction, mode):
    """Retest while open. A late paper leg uses only the return after admission."""
    parent = sorted(rows, key=lambda row: row.end)
    stages = []
    for depth in range(4):
        window = GRID.windows(depth, 10)[0]
        history = StageHistory(GRID, [r.end*60 for r in parent], [r.admitted*60 for r in parent],
                               [r.net for r in parent], 7*DAY*60, lambda size: 1.05)

        @lru_cache(maxsize=4096)
        def allowed(t):
            return history.root.passes(window, depth, t*60)

        promoted = []
        for row in parent:
            retry = mode == 'all' or (mode == 'exec' and depth == 3)
            stop = row.end if retry else row.admitted+1
            for clock in range(row.admitted, stop):
                if not allowed(clock):
                    continue
                value = row.net
                if clock > row.admitted:
                    # Reconstruct the existing parent's liquidation price, including gaps.
                    opening = prices[row.symbol,row.admitted,0]
                    exit_price = opening * (1 + direction*(row.net+COST))
                    value = direction*(exit_price/prices[row.symbol,clock,0]-1)-COST
                promoted.append(Trade(row.symbol,row.start,row.end,clock,float(value)))
                break
        stages.append(promoted)
        parent = promoted
    return stages


def results(stages, origin, lo, hi):
    data = {}
    for name, rows in zip(STAGES, stages):
        sample = [r for r in rows if lo <= r.start < hi]
        closes = [(origin+r.end,100*r.net,1.,origin+r.admitted) for r in sample]
        data[name] = dict(summary(closes,origin+lo,(hi-lo)//60),
                          delayed=sum(r.admitted > r.start for r in sample))
    return data


def run(folder, *, include_candidates=False, collect_stages=None):
    origin, bars = paths(folder)
    prices = np.stack([a[:,1:5] for a in bars.values()])
    events = list(triggers(bars, 20))
    report = {}
    portfolios = {name: [] for name in ('entry','exec','all')}
    for side in (-1,1):
        times, symbols = [], []
        for i, (_, t, relative, shock) in enumerate(events):
            valid = (side*relative < 0) & shock & ((t+60<=CUT)|(t>=CUT)) & (t+60<=SPAN)
            times.extend(t[valid])
            symbols.extend([i]*sum(valid))
        events_t = np.asarray(times,dtype=int)
        events_s = np.asarray(symbols,dtype=int)
        for step in range(1,33):
            ends, net = resolve(prices,events_t,events_s,side,60,(step+1)*.001,1.)
            rows = []
            busy = {}
            for symbol,t,x,v in zip(symbols,times,ends,net):
                if busy.get(symbol,-1)>=t:
                    continue
                busy[symbol] = x
                rows.append(Trade(symbol,int(t),int(x),int(t),float(v/100)))
            if collect_stages is not None:
                collect_stages(side,step,[rows,*advance(rows,prices,side,"all")])
                continue
            group = report[f'{side}/{step}'] = {}
            for mode in ('entry','exec','all'):
                stages = advance(rows,prices,side,mode)
                portfolios[mode].extend((r.admitted, r.symbol, step, side, r) for r in stages[-1])
                group[mode] = dict(first=results(stages,origin,0,CUT),
                                   later=results(stages,origin,CUT,SPAN))
    if collect_stages is not None:
        return origin
    if include_candidates:
        return origin, prices, portfolios["all"]
    # Freeze target selection before combining the later panel.
    for mode,candidates in list(portfolios.items()):
        selected_targets = set()
        for key, runs in report.items():
            first = runs[mode]['first']['exec']
            if first['orders'] >= 20 and (first['stressPF'] or 0.) > 1:
                selected_targets.add(key)
        portfolios[mode + '_screened'] = [
            event for event in candidates if f'{event[3]}/{event[2]}' in selected_targets
        ]
    combined = {}
    for mode,candidates in portfolios.items():
        booked = {}
        selected = []
        # Earliest admission wins. Ties use fixed symbol, target and side order.
        for clock,symbol,step,side,row in sorted(candidates,key=lambda x:x[:4]):
            booked = {s:end for s,end in booked.items() if end>=clock}
            if symbol in booked or len(booked)>=4:
                continue
            booked[symbol] = row.end
            selected.append(row)
        combined[mode] = dict(first=results([[],[],[],selected],origin,0,CUT)['exec'],
                              later=results([[],[],[],selected],origin,CUT,SPAN)['exec'])
    return dict(targets=report, combined=combined)


if __name__ == '__main__':
    print(json.dumps(run(sys.argv[1]),separators=(',',':')))
