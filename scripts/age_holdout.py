"""Frozen 30-minute/25% rule, tested on an independent venue and period."""
from pathlib import Path
import json
import sys
import numpy as np
from independent_minutes import START, SYMBOLS, WIDE
from late_admission import sensitivity, choose, CUT, measure, weighted
from stage_overlap import collect
from check_age_book import check_selection, check_settlements
from weekly_admission import verify
from residual_hour_probe import paths


def hourly(rows,origin):
    hour = (rows[:,5].astype(int)-1)//60
    late = rows[:,0]-rows[:,4]>=30
    plain = np.bincount(hour,100*rows[:,6],minlength=2*CUT//60)
    scaled = np.bincount(hour,100*rows[:,6]*np.where(late,.25,1),minlength=len(plain))
    return dict(lossToProfit=int(sum((plain<0)&(scaled>0))),
                profitToLoss=int(sum((plain>0)&(scaled<0))),
                lossToFlat=int(sum((plain<0)&(scaled==0))),
                flatToProfit=int(sum((plain==0)&(scaled>0))),
                late=int(sum(late)),lateStats=measure(rows[late],origin,0,2*CUT),
                earlierStats=measure(rows[~late],origin,0,2*CUT))


def evaluate(rows,origin):
    comparison = sensitivity(rows,origin)
    base = measure(rows,origin,0,2*CUT)
    scaled = weighted(rows,origin,0,30,.25,2*CUT)
    equal = weighted(rows,origin,0,0,scaled['exposure']/base['orders'] if base['orders'] else 0.,2*CUT)
    if base['orders']!=len(rows) or abs(equal['exposure']-scaled['exposure'])>1e-6:
        raise ValueError('Count or exposure mismatch')
    check_settlements(rows,base,1.)
    check_settlements(rows,scaled,.25)
    by_tp = {}
    for step in range(1,33):
        group = rows[rows[:,2]==step]
        by_tp[str(step)] = dict(base=measure(group,origin,0,2*CUT),
                                scaled=weighted(group,origin,0,30,.25,2*CUT))
    return dict(total=dict(base=base,scaled=scaled,equal=equal),byTP=by_tp,
                transitions=hourly(rows,origin),**comparison)


def stages(data,origin):
    result = {}
    for key,rows in data.items():
        book = choose(rows)
        check_selection(rows,book)
        groups = np.unique(rows[:,2:4],axis=0,return_counts=True)[1]
        result[key] = dict(memberships=len(rows),sets=len(groups),atLeast20=int(sum(groups>=20)),
                           distinctSignals=len(np.unique(rows[:,[1,3,4]],axis=0)),
                           portfolio=measure(book,origin,0,2*CUT))
    return result


def study(folder,symbols=SYMBOLS,start=START):
    origin,bars = paths(folder)
    if origin*60000!=start or sorted(bars)!=[s+'-USDT' for s in symbols]:
        raise ValueError('Expected fixed test panel')
    start,data = collect(folder)
    if origin!=start:
        raise ValueError('Inconsistent time origins')
    events = data['exec']
    prices = np.stack(list(bars.values()))
    s = events[:,1].astype(int)
    verify(np.column_stack((events,prices[s,events[:,4].astype(int),1],
                            prices[s,events[:,0].astype(int),1])),prices)
    rows = choose(events)
    return dict(symbols=sorted(bars),startMinute=origin,candidates=len(events),stages=stages(data,origin),
                **evaluate(rows,origin))


if __name__=='__main__':
    import argparse
    from datetime import datetime,timezone
    parser = argparse.ArgumentParser()
    parser.add_argument('folder')
    parser.add_argument('--wide',action='store_true')
    parser.add_argument('--start',default='2025-04-01')
    args=parser.parse_args()
    start=int(datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc).timestamp()*1000)
    print(json.dumps(study(Path(args.folder),WIDE if args.wide else SYMBOLS,start),indent=2,allow_nan=False))
