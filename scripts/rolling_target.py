"""Chronological ranking of simultaneous paper targets using prior settled outcomes."""
from collections import defaultdict
import json
import sys
import numpy as np
from hourly_lane_audit import summary
from remaining_target import CUT, candidates, improves


def features(events, scope, count):
    """Last count shadow closes per side and TP, optionally split by symbol or delay."""
    clock, symbol, step, side, entry, end, net = events.T[:7]
    groups = defaultdict(list)
    for i in range(len(events)):
        detail = {'pooled': None, 'symbol': symbol[i], 'delay': clock[i]>entry[i]}[scope]
        groups[step[i],side[i],detail].append(i)
    scores = np.zeros((3,len(events)))
    for group in groups.values():
        idx = np.array(group)
        ordered = idx[np.argsort(end[idx],kind='stable')]
        stop = np.searchsorted(end[ordered],clock[idx],side='left')
        full = stop>=count
        stop = stop[full]
        observed = net[ordered]
        prefix = np.cumsum(np.vstack((np.maximum(observed,0),np.maximum(-observed,0),
                                     observed>0,observed**2)),axis=1)
        prefix = np.pad(prefix,((0,0),(1,0)))
        gain, loss, wins, squares = prefix[:,stop]-prefix[:,stop-count]
        target = idx[full]
        # Bounded transformations preserve rank without infinite scores on loss-free windows.
        scores[0,target] = (gain-loss)/np.maximum(gain+loss,1e-12)
        scores[1,target] = (gain-loss)/np.sqrt(np.maximum(count*squares,1e-12))
        scores[2,target] = wins/count-.5
    return np.round(scores,12)


def select(events,priority):
    order = np.lexsort((events[:,3],events[:,2],-priority,events[:,1],events[:,0]))
    busy = {}
    chosen = []
    for i in order:
        t, symbol = events[i,:2]
        if busy.get(symbol,-1)>=t:
            continue
        busy = {s:x for s,x in busy.items() if x>=t}
        if len(busy)<4:
            busy[symbol] = events[i,5]
            chosen.append(i)
    return events[chosen]


def measure(rows,origin,begin,length=CUT):
    tape = [(origin+int(x),float(value)*100,1.,origin+int(t))
            for t,_,_,_,_,x,value,*_ in rows if begin<x<=begin+length]
    return summary(tape,origin+begin,length//60)


def study(origin,events):
    events = events[np.lexsort((events[:,3],events[:,2],events[:,1],events[:,0]))]
    ref = select(events,np.zeros(len(events)))
    base = measure(ref,origin,0)
    prior = events[events[:,0]<CUT]
    models = ('pf','normalizedNet','winRate')
    tested = []
    for scope in ('pooled','symbol','delay'):
        for count in (5,10,15,20,30,50,80,120):
            for name,signal in zip(models,features(prior,scope,count)):
                for sign in (-1,1):
                    sample = select(prior,sign*signal)
                    train = measure(sample,origin,0)
                    rule = (scope,count,name,sign)
                    tested.append((improves(train,base),train['positive'],train['stressPF'],rule,train))
    def evaluate(options):
        ok,_,_,rule,train = max(options)
        scope,count,name,sign = rule
        rank = features(events,scope,count)[models.index(name)]
        picked = select(events,sign*rank)
        assert measure(picked,origin,0)==train
        later = measure(picked,origin,CUT)
        control = measure(ref,origin,CUT)
        weeks = [dict(base=measure(ref,origin,t,CUT//6),ranked=measure(picked,origin,t,CUT//6))
                 for t in range(CUT,2*CUT,CUT//6)]
        return dict(candidates=len(events),tested=len(options),qualified=sum(r[0] for r in options),
                    rule=rule,trainBase=base,train=train,laterBase=control,later=later,weeks=weeks,
                    improved=ok and improves(later,control),
                    viable=ok and improves(later,control) and min(train['stressPF'],later['stressPF'])>1)
    report = evaluate(tested)
    report['min20'] = evaluate([r for r in tested if r[3][1]>=20])
    return report


if __name__=='__main__':
    print(json.dumps(study(*candidates(sys.argv[1])),indent=2))
