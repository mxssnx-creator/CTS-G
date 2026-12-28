"""Independent event queue and settlement reconciliation for the age study."""
import heapq
import math
from collections import defaultdict
import numpy as np


def check_selection(events,selected):
    live = []
    accepted = []
    for i in sorted(range(len(events)),key=lambda j:tuple(events[j,:4])):
        t,s,_,_,start,x,v = events[i]
        if not (start<=t<x<=start+60 and math.isfinite(v)):
            raise ValueError('Invalid entry, exit or outcome')
        while live and live[0][0]<t:
            heapq.heappop(live)
        if len(live)==4 or any(symbol==s for _,symbol in live):
            continue
        heapq.heappush(live,(x,s))
        accepted.append(i)
    if not np.array_equal(events[accepted],selected):
        raise ValueError('Portfolio admission mismatch')


def check_settlements(selected,report,fraction):
    closes = defaultdict(list)
    hours = [0.]*(report['positive']+report['negative']+report['zero'])
    fees = []
    volume = []
    for t,_,_,_,start,x,net in selected:
        size = fraction if t>=start+30 else 1.
        volume.append(size)
        value = net*size*100
        closes[x].append(value)
        # Match summary(): a close exactly at minute 60 belongs to hour 0.
        hours[(int(x)-1)//60] += value
        fees.append(value-.05*size)
    pos = sum(v>0 for v in hours)
    neg = sum(v<0 for v in hours)
    hourly = [math.fsum(vs) for _,vs in sorted(closes.items())]
    equity = peak = dd = 0.
    for stamp in sorted(closes):
        equity += math.fsum(closes[stamp])
        peak = max(peak,equity)
        dd = max(dd,peak-equity)
    def pf(values):
        loss = math.fsum(-x for x in values if x<0)
        return round(math.fsum(x for x in values if x>0)/loss,4) if loss else None
    expected = dict(orders=len(selected),net=round(math.fsum(hourly),4),
                    exposure=round(math.fsum(volume),4),dd=round(dd,4),
                    positive=pos,negative=neg,zero=2016-pos-neg,
                    pf=pf([x for vs in closes.values() for x in vs]),stressPF=pf(fees))
    for k,value in expected.items():
        if report[k]!=value:
            raise ValueError(f'Settlement mismatch for {k}: {value} vs {report[k]}')
