"""Admission-time target distance and risk test on chronological paper signals."""
from itertools import product
import json
import sys
import numpy as np
from hourly_lane_audit import summary
from open_carry_study import run, COST, CUT


def candidates(folder):
    start, prices, rows = run(folder, include_candidates=True)
    return start, np.array([(t,s,n,d,r.start,r.end,r.net,prices[s,r.start,0],prices[s,t,0])
                            for t,s,n,d,r in rows])


def distances(events):
    # The target and stop are fixed at the original parent entry price.
    _,_,step,side,_,_,_,initial,mark = events.T
    distance = initial * (step+1)*.001 / mark
    move = side*(mark-initial)/mark
    return distance-move, distance+move


def portfolio(events, origin, lo, rule):
    clock,symbol,step,side,entry,exit_time,net,_,_ = events.T
    mask = (entry>=lo) & (entry<lo+CUT)
    reward, risk = distances(events)
    if rule:
        min_bp, min_ratio, max_age = rule
        ok = ((reward >= min_bp/10000 - 1e-12) & (risk>0)
              & (reward-COST >= min_ratio*(risk+COST)-1e-12)
              & (clock-entry<=max_age))
        mask &= (entry==clock) | ok
    booked = {}
    trades = []
    late = 0
    for i in np.flatnonzero(mask):
        t = int(clock[i])
        s = int(symbol[i])
        booked = {k:v for k,v in booked.items() if v>=t}
        if s in booked or len(booked)>=4:
            continue
        booked[s] = int(exit_time[i])
        trades.append((origin+booked[s],float(net[i])*100,1.,origin+t))
        late += int(clock[i]>entry[i])
    return dict(summary(trades,origin+lo,1008),delayed=late)


def improves(row, ref):
    return (row['orders']>=.9*ref['orders'] and row['positive']>=ref['positive']
            and row['negative']<=ref['negative'] and row['pf']>ref['pf']
            and row['stressPF']>=ref['stressPF'] and row['dd']<=ref['dd']
            and row['net']>=ref['net'])


def rank_targets(events, preference, penalty):
    """Only choose among simultaneous signals for the same symbol."""
    t,symbol,step,side,entry = events.T[:5]
    reward,risk = distances(events)
    preference_values = {
        'room': reward,
        'ratio': (reward-COST)/np.maximum(risk+COST,1e-10),
        'near_stop': -risk,
        'net_room': reward-risk,
        'remaining_rate': (reward-COST)/np.maximum(1,60-t+entry),
    }
    priority = preference_values[preference] - penalty*(t-entry)/60
    return events[np.lexsort((side,step,-np.round(priority,14),symbol,t))]


def ranking_study(events, origin, base, later):
    options = []
    for key in ('room','ratio','near_stop','net_room','remaining_rate'):
        for penalty in (0,.001,.005,.01,.05,.5,5):
            ordered = rank_targets(events,key,penalty)
            row = portfolio(ordered,origin,0,None)
            options.append((improves(row,base),row['positive'],row['stressPF'],key,penalty,row))
    ok,_,_,key,penalty,train = max(options)
    test = portfolio(rank_targets(events,key,penalty),origin,CUT,None)
    return dict(tested=len(options),eligible=sum(x[0] for x in options),
                preference=key,penalty=penalty,train=train,later=test,
                improved=ok and improves(test,later),
                viable=ok and improves(test,later) and min(train['stressPF'],test['stressPF'])>1)


def study(origin, events):
    events = events[np.lexsort((events[:,3],events[:,2],events[:,1],events[:,0]))]
    base = portfolio(events,origin,0,None)
    later = portfolio(events,origin,CUT,None)
    options = []
    for rule in product((10,15,20,30,50,80,100,150), (0,.25,.5,.75,1,1.25,1.5,2), (5,15,30,60)):
        train = portfolio(events,origin,0,rule)
        options.append((improves(train,base),train['positive'],train['stressPF'],rule,train))
    ok,_,_,rule,train = max(options)
    test = portfolio(events,origin,CUT,rule)
    return dict(tested=len(options),eligible=sum(x[0] for x in options),
                ranking=ranking_study(events,origin,base,later),
                rule=rule,trainBase=base,train=train,laterBase=later,later=test,
                improved=ok and improves(test,later),
                viable=ok and improves(test,later) and min(train['stressPF'],test['stressPF'])>1)


if __name__ == '__main__':
    print(json.dumps(study(*candidates(sys.argv[1])),indent=2))
