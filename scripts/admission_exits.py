"""Reprice fixed Exec signals at admission, with causal capacity and settlement."""
import json
import sys
from itertools import product

import numpy as np

from residual_hour_probe import paths
from remaining_target import CUT, COST, candidates, improves
from rolling_target import measure, select


def reprice(events, prices, direction, hold, target, ratio):
    """Start a new bracket on the actionable bar. Respect the original 60-minute deadline."""
    clock, symbol, step, side, start = events.T[:5].astype(int)
    entry = prices[symbol, clock, 0]
    if not np.allclose(entry, events[:,8], rtol=1e-12, atol=0):
        raise ValueError('Admission prices differ from the signal panel')
    deadline = np.minimum(start+60,clock+hold)
    if np.any(deadline<=clock) or np.any(deadline>prices.shape[1]):
        raise ValueError('Invalid remaining holding time')
    sign = direction*side
    tp = (step+1)*.001*target
    sl = tp*ratio
    out = events.copy()
    pending = np.arange(len(events))
    for age in range(hold):
        if not len(pending):
            break
        t = clock[pending]+age
        bars = prices[symbol[pending],t]
        returns = sign[pending,None]*(bars/entry[pending,None]-1.)
        gap = returns[:,0]
        low = returns[:,1:3].min(axis=1)
        high = returns[:,1:3].max(axis=1)
        stop = -sl[pending]
        goal = tp[pending]
        value = np.select([gap<=stop,gap>=goal,low<=stop,high>=goal,t+1==deadline[pending]],
                          [gap,goal,stop,goal,returns[:,3]],default=np.nan)
        done = np.isfinite(value)
        out[pending[done],5] = t[done]+1
        out[pending[done],6] = value[done]-COST
        pending = pending[~done]
    if len(pending):
        raise ValueError('Unresolved position')
    return out


def describe(rows,origin,begin):
    panel = rows[(rows[:,5]>begin)&(rows[:,5]<=begin+CUT)]
    result = measure(panel,origin,begin)
    result['breakEvenBp'] = round(float(np.mean(panel[:,6]+COST))*10000,4)
    result['weeks'] = [measure(panel,origin,t,CUT//6) for t in range(begin,begin+CUT,CUT//6)]
    return result


def choose(events):
    return select(events,np.zeros(len(events)))


def study(origin, events, prices):
    control = choose(events)
    first = describe(control,origin,0)
    later = describe(control,origin,CUT)
    development = events[events[:,0]<CUT]
    scored = []
    for rule in product((1,-1),(5,10,15,30,45,60),(.75,1,1.5,2),(.5,1,1.5)):
        selected = choose(reprice(development,prices,*rule))
        train = measure(selected,origin,0)
        folds = [measure(selected,origin,i*CUT//3,CUT//3) for i in range(3)]
        minimum = min(f['stressPF'] for f in folds)
        scored.append((improves(train,first),minimum,train['positive'],rule))
    qualified,minimum,_,best = max(scored)
    ranked = choose(reprice(events,prices,*best))
    train = describe(ranked,origin,0)
    test = describe(ranked,origin,CUT)
    comparison = {}
    for direction in (1,-1):
        for hold in (5,15,30,60):
            rows = choose(reprice(events,prices,direction,hold,1,1))
            comparison[f'{direction}/{hold}'] = measure(rows,origin,CUT)
    # Matched marks isolate the effect of direction without changing any occupied slots.
    opposite = control.copy()
    opposite[:,6] = -control[:,6]-2*COST
    matched = {}
    for label,begin in [('first',0),('later',CUT)]:
        matched[label] = {'reverse':measure(opposite,origin,begin)}
        for bp in (0,2,4,5,8,10,15):
            rows = control.copy()
            rows[:,6] += COST-bp/10000
            matched[label][str(bp)] = measure(rows,origin,begin)
    return dict(tested=len(scored),eligible=sum(x[0] for x in scored),rule=best,
                worstTrainingStressPF=minimum,baseFirst=first,baseLater=later,
                train=train,test=test,comparison=comparison,matched=matched,
                viable=qualified and minimum>1 and improves(test,later) and test['stressPF']>1)


def load_prices(folder,origin):
    first,bars = paths(folder)
    if first!=origin:
        raise ValueError('Different origin')
    return np.stack([a[:,1:5] for a in bars.values()])


if __name__ == '__main__':
    origin,events = candidates(sys.argv[1])
    print(json.dumps(study(origin,events,load_prices(sys.argv[1],origin)),indent=2))
