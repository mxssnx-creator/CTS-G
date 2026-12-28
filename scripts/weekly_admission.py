"""Chronological screening of Exec candidates with a weekly model refit."""
import json
import sys
import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

from remaining_target import candidates
from residual_hour_probe import paths, CUT, COST
from rolling_target import measure, select
from hourly_lane_audit import summary

WEEK = CUT//6


def verify(events,bars):
    """Independently walk every original bracket and reprice from admission."""
    for t,s,n,d,start,end,net,initial,mark in events:
        t,s,start,end = map(int,(t,s,start,end))
        data = bars[s]
        if not (start<=t<end<=start+60 and initial==data[start,1] and mark==data[t,1]):
            raise ValueError('Entry clock mismatch')
        distance = (n+1)*.001
        for i in range(start,start+60):
            o,h,l,c = data[i,1:5]
            gap = d*(o/initial-1)
            adverse = d*((l if d>0 else h)/initial-1)
            favorable = d*((h if d>0 else l)/initial-1)
            if gap<=-distance:
                exit_price = o
            elif gap>=distance:
                exit_price = initial*(1+d*distance)
            elif adverse<=-distance:
                exit_price = initial*(1-d*distance)
            elif favorable>=distance:
                exit_price = initial*(1+d*distance)
            elif i==start+59:
                exit_price = c
            else:
                continue
            if end!=i+1 or abs(d*(exit_price/mark-1)-COST-net)>1e-10:
                raise ValueError('Settlement mismatch')
            break


def features(events,bars):
    t,s,n,d,start = events.T[:5].astype(int)
    i = t-1
    if i.min()<60:
        raise ValueError('Insufficient feature history')
    close = bars[:,:,4]
    price = close[s,i]
    high,low = bars[s,i,2],bars[s,i,3]
    fields = [d,n,t-start,d*(price/close[s,start-1]-1),
              (high-low)/price,d*(2*price-high-low)/np.maximum(high-low,1e-12)]
    for length in (1,5,20,60):
        ret = close[:,i]/close[:,i-length]-1
        median = np.median(ret,axis=0)
        own = price/close[s,i-length]-1
        fields.extend([d*own,d*median,d*(own-median),np.std(ret,axis=0),
                       d*((ret>0).mean(axis=0)-.5)])
    volumes = bars[:,:,5]
    recent = np.mean([volumes[s,i-k] for k in range(1,61)],axis=0)
    fields.append(np.log1p(volumes[s,i]/np.maximum(recent,1e-12)))
    return np.column_stack(fields)


def predict(events,x):
    clock,symbol,_,_,_,end,net = events.T[:7]
    scores = np.full((2,len(events)),np.nan)
    for week in range(2,12):
        boundary = week*WEEK
        train = (end<boundary)&(clock>=boundary-6*WEEK)
        test = (clock>=boundary)&(clock<boundary+WEEK)
        if not test.any():
            continue
        if not train.any():
            raise ValueError('No settled training history')
        # One unit of training weight per symbol-minute across sibling targets.
        _,groups,counts = np.unique(events[train,:2],axis=0,return_inverse=True,return_counts=True)
        weights = 1/counts[groups]
        scale = StandardScaler().fit(x[train],sample_weight=weights)
        models = [Ridge(alpha=200),HistGradientBoostingRegressor(max_iter=40,max_leaf_nodes=7,
                  min_samples_leaf=100,l2_regularization=20,early_stopping=False,random_state=42)]
        for idx,model in enumerate(models):
            model.fit(scale.transform(x[train]),net[train]*10000,sample_weight=weights)
            scores[idx,test] = model.predict(scale.transform(x[test]))
    return scores


def periods(selected,origin,start,stop):
    return dict(total=measure(selected,origin,start,stop-start),
                weeks=[measure(selected,origin,t,WEEK) for t in range(start,stop,WEEK)])


def weighted(rows,origin,start,stop,threshold,fraction):
    orders = [(origin+int(x),float(value)*100*size,size,origin+int(t))
              for t,_,_,_,_,x,value,_,_,score in rows if start<x<=stop
              for size in [fraction if score<threshold else 1.]]
    return summary(orders,origin+start,(stop-start)//60)


def sizing(events, scores, origin):
    options = []
    for model,signal in zip(('ridge','trees','average'),[*scores,scores.mean(axis=0)]):
        use = np.isfinite(signal)
        rows = select(np.column_stack((events[use],signal[use])),signal[use])
        for threshold in (0,2,5,10,15):
            for fraction in (.05,.1,.25,.5):
                weeks = [weighted(rows,origin,t,t+WEEK,threshold,fraction)
                         for t in range(2*WEEK,CUT,WEEK)]
                train = weighted(rows,origin,2*WEEK,CUT,threshold,fraction)
                options.append((min(w['stressPF'] or 0 for w in weeks),train['stressPF'],
                                train['positive'],model,threshold,fraction,train,rows))
    worst,_,_,model,threshold,fraction,train,rows = max(options,key=lambda r:r[:6])
    test = weighted(rows,origin,CUT,2*CUT,threshold,fraction)
    equal_size = test['exposure']/test['orders']
    matched = weighted(rows,origin,CUT,2*CUT,float('inf'),equal_size)
    return dict(tested=len(options),model=model,threshold=threshold,fraction=fraction,matched=matched,
                worstTrainingStressPF=worst,train=train,test=test,
                weeks=[weighted(rows,origin,t,t+WEEK,threshold,fraction)
                       for t in range(CUT,2*CUT,WEEK)])


def study(origin,events,bars):
    verify(events,bars)
    scores = predict(events,features(events,bars))
    usable = events[:,0]>=2*WEEK
    reference = select(events[usable],np.zeros(usable.sum()))
    # Keep positions from the preceding week in the capacity check.
    base = periods(reference,origin,2*WEEK,CUT)
    later = periods(reference,origin,CUT,2*CUT)
    train = base['total']
    options = []
    for model,score in zip(('ridge','trees'),scores):
        for floor in (-10000,-10,-5,0,2,5,10,15):
            keep = usable & (score>=floor)
            rows = select(events[keep],score[keep])
            fit = periods(rows,origin,2*WEEK,CUT)
            r = fit['total']
            passes = (r['orders']>=.9*train['orders'] and r['positive']>=train['positive']
                      and r['negative']<=train['negative'] and r['dd']<=train['dd']
                      and (r['pf'] or 0)>train['pf'] and r['net']>=train['net'])
            options.append((passes,r['orders']>=.9*train['orders'],r['positive'],r['stressPF'] or 0,
                            model,floor,fit,rows))
    passed,_,_,_,model,floor,fit,rows = max(options,key=lambda row:row[:6])
    test = periods(rows,origin,CUT,2*CUT)
    return dict(sizing=sizing(events,scores,origin),audited=len(events),tested=len(options),eligible=sum(x[0] for x in options),
                model=model,minimumBp=floor,base=base,fit=fit,reference=later,test=test,
                training=[dict(model=m,floor=f,metrics=result['total']) for *_,m,f,result,_rows in options])


if __name__=='__main__':
    folder = sys.argv[1]
    origin,events = candidates(folder)
    first,markets = paths(folder)
    if first!=origin:
        raise ValueError('Origin mismatch')
    print(json.dumps(study(origin,events,np.stack(list(markets.values()))),indent=2))
