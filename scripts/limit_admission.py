"""Conservative resting limit entry sensitivity for the fixed Exec shortlist."""
import sys
import json
from itertools import product
import numpy as np
from admission_exits import candidates, describe, load_prices, choose, measure, CUT, improves


def replay(events, prices, bp, wait):
    clock,symbol,step,side,start,end = events.T[:6].astype(int)
    initial,mark = events.T[7:9]
    limit = mark*(1-side*bp/10000)
    stop = initial*(1-side*(step+1)*.001)
    pending = np.flatnonzero(side*(limit-stop)>0)
    filled_at = np.full(len(events),-1)
    for age in range(wait):
        t = clock[pending]+age
        valid = t<end[pending]
        pending,t = pending[valid],t[valid]
        bars = prices[symbol[pending],t]
        adverse = np.where(side[pending]>0,bars[:,2],bars[:,1])
        through = side[pending]*(adverse-limit[pending])<0
        filled_at[pending[through]] = t[through]
        pending = pending[~through]
    # A resting order reserves its slot immediately. A missed order occupies
    # the slot through expiry or the parent's earlier close.
    booked = {}
    selected = []
    attempts = 0
    for i in np.lexsort((side,step,symbol,clock)):
        t,s = clock[i],symbol[i]
        if side[i]*(limit[i]-stop[i])<=0:
            continue
        booked = {k:x for k,x in booked.items() if x>=t}
        if s in booked or len(booked)>=4:
            continue
        attempts += 1
        if filled_at[i]<0:
            booked[s] = min(t+wait,end[i])
            continue
        booked[s] = end[i]
        selected.append(i)
    idx = np.array(selected,dtype=int)
    rows = events[idx].copy()
    exit_price = mark[idx]*(1+side[idx]*(events[idx,6]+.001))
    gross = side[idx]*(exit_price/limit[idx]-1)
    same_bar = filled_at[idx]+1==end[idx]
    close = prices[symbol[idx],filled_at[idx],3]
    # For unresolved TP-vs-fill ordering cap the gain at the closing mark.
    gross[same_bar] = np.minimum(gross[same_bar],(side[idx]*(close/limit[idx]-1))[same_bar])
    rows[:,0] = filled_at[idx]
    rows[:,6] = gross-.001
    return rows,attempts


def study(origin,events,prices):
    ref = choose(events)
    first = describe(ref,origin,0)
    later = describe(ref,origin,CUT)
    development = events[events[:,0]<CUT]
    scored = []
    for bp,wait in product((1,2,3,5,8,10,15,20,30,40),(1,2,3,5,10,15)):
        rows,attempts = replay(development,prices,bp,wait)
        train = measure(rows,origin,0)
        scored.append((improves(train,first),train['orders']>=.9*first['orders'],
                       train['stressPF'],train['positive'],bp,wait,attempts))
    ok,_,_,_,bp,wait,tries = max(scored)
    rows,attempts = replay(events,prices,bp,wait)
    train = describe(rows,origin,0)
    test = describe(rows,origin,CUT)
    return dict(tested=len(scored),eligible=sum(r[0] for r in scored),rule=[bp,wait],
                trainAttempts=tries,testAttempts=attempts-tries,train=train,test=test,
                viable=ok and improves(test,later) and min(train['stressPF'],test['stressPF'])>1)


if __name__=='__main__':
    origin,events = candidates(sys.argv[1])
    print(json.dumps(study(origin,events,load_prices(sys.argv[1],origin)),indent=2))
