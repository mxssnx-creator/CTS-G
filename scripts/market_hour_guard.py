"""Offline sizing experiment. No orders, live settings or retraining on test data."""
from pathlib import Path
import json
import sys
import numpy as np
from hour_guard import buckets
from hourly_lane_audit import panel
from residual_hour_probe import paths,CUT


def conditions(prices, index, entries):
    """Decision at the start of minute t can use only bars ending before t."""
    t=np.array([r[0] for r in entries],dtype=int)
    ids=np.array([index[r[-1]] for r in entries],dtype=int)
    if np.any(t<0) or np.any(t>=prices.shape[1]):
        raise ValueError('time outside market history')
    # One full minute of additional latency.
    for n in (5,15,60,240):
        valid=t>=n+2
        k=np.maximum(t-2,n)
        if prices.shape[1]<=n:
            continue
        ret=prices[:,k]/prices[:,k-n]-1
        up=(ret>0).mean(axis=0)
        median=np.median(ret,axis=0)
        relative=ret[ids,np.arange(len(ids))]-median
        btc=ret[index['BTC-USDT']]
        flags={'broad decline':up<=.25,'broad rise':up>=.75,
               'lagging in decline':(relative<0)&(median<0),
               'leading in decline':(relative>0)&(median<0),
               'lagging in rise':(relative<0)&(median>0),
               'leading in rise':(relative>0)&(median>0),
               'BTC and median down':(btc<0)&(median<0),
               'BTC and median up':(btc>0)&(median>0)}
        for name,flag in flags.items():
            yield f'{n}m {name}',valid&flag


def evaluate(rows,start,flag,ratio):
    if len(flag)!=len(rows) or not 0<ratio<=1:
        raise ValueError("invalid sizing inputs")
    adjusted=[(t*60,x*60,v*f,m*f) for (t,x,v,m,*_),f in
              zip(rows,np.where(flag,ratio,1.).tolist())]
    metrics=[]
    for cost in (0,5):
        h,data=buckets(adjusted,start*60,1008,.25,cost)
        data['worst']=round(min(h),6)
        metrics.append((data,h))
    return metrics


def train(rows,start,flags):
    base=evaluate(rows,start,no_flags(len(rows)),1)
    best=None
    for name,flag in flags.items():
        if sum(flag)<20:
            continue
        for ratio in (.25,.5,.75):
            trial=evaluate(rows,start,flag,ratio)
            ok=True
            for (r,h),(ref,b) in zip(trial,base):
                if (r['exposure']<.7*ref['exposure'] or not r['pf'] or not ref['pf'] or r['pf']<ref['pf'] or
                    r['net']<ref['net'] or r['dd']>ref['dd'] or r['positive']<ref['positive'] or
                    r['worst']<ref['worst']):
                    ok=False
                # Both 21-day blocks must preserve the count of positive hours.
                for j in (0,504):
                    if sum(x>0 for x in h[j:j+504])<sum(x>0 for x in b[j:j+504]):
                        ok=False
            if ok:
                normal,stress=(pair[0] for pair in trial)
                rank=(min(normal['positive']-base[0][0]['positive'],stress['positive']-base[1][0]['positive']),
                      stress['pf'],normal['net'],-normal['dd'])
                if best is None or rank>best[0]:
                    best=rank,name,ratio
    return (best[1],best[2]) if best else (None,1.)


def no_flags(n):
    return np.zeros(n,dtype=bool)


def robustness(base,trial,h,v):
    # Match aggregate notional after both simulations, for attribution only.
    # This counterfactual is never available to an entry-time decision.
    scale=trial['exposure']/base['exposure']
    change=(np.asarray(v)>0).astype(int)-(np.asarray(h)>0).astype(int)
    daily=change.reshape(42,24).sum(axis=1)
    rng=np.random.default_rng(42)
    samples=rng.choice(daily,(10000,42),replace=True).sum(axis=1)
    return dict(exposureRatio=round(scale,6),constantScaleDD=round(base['dd']*scale,6),
                weeklyPositiveDelta=change.reshape(6,168).sum(axis=1).tolist(),
                pairedDayInterval=np.percentile(samples,[2.5,97.5]).tolist())


def study(folder,first,second):
    origin,bars=paths(folder)
    prices=np.stack([a[:,4] for a in bars.values()])
    index={s:i for i,s in enumerate(bars)}
    a,early=panel(first)
    b,late=panel(second)
    if (origin!=a or a+CUT!=b or not early or not early.keys()<=late.keys() or
        (Path(first)/'selected.json').read_bytes()!=(Path(second)/'selected.json').read_bytes()):
        raise ValueError('need aligned unchanged profiles')
    report={}
    for strategy in sorted(early):
        output=report[strategy]={}
        for period,start,book in [('early',a,early),('later',b,late)]:
            rows=sorted(book[strategy],key=lambda r:r[0])
            flags=dict(conditions(prices,index,[(r[0]-origin,r[-1]) for r in rows]))
            if period=='early':
                name,ratio=train(rows,start,flags)
                output.update(condition=name,ratio=ratio)
            flag=flags.get(name,no_flags(len(rows)))
            output[period]={}
            reference=evaluate(rows,start,flag,1.)
            result=evaluate(rows,start,flag,ratio)
            for label,(base,h),(trial,v) in zip(('standard','extra5bp'),reference,result):
                output[period][label]=dict(reference=base,trial=trial,matched=int(flag.sum()),
                    **robustness(base,trial,h,v),
                    rescued=sum(x<0<y for x,y in zip(h,v)),spoiled=sum(y<0<x for x,y in zip(h,v)),
                    betterWeeks=sum(sum(v[j:j+168])>sum(h[j:j+168]) for j in range(0,1008,168)))
    return report


if __name__=='__main__':
    print(json.dumps(study(*sys.argv[1:]),indent=2))
