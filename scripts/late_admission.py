"""Explore age-dependent exits, fresh holding budgets and exposure on fixed paper signals."""
import json
import sys
import numpy as np
from admission_exits import candidates, choose, CUT, COST, load_prices, measure, reprice, improves
from hourly_lane_audit import summary


def timeout(rows,prices,hold):
    """Keep original bracket through the final allowed bar, including same-bar hits."""
    out = rows.copy()
    t,s,_,d = rows[:,:4].T.astype(int)
    end = t+hold
    change = end<rows[:,5]
    out[change,5] = end[change]
    out[change,6] = d[change]*(prices[s[change],end[change]-1,3]/rows[change,8]-1)-COST
    return out


def reset(rows,prices,hold):
    # Start the 60-minute budget at admission, without rewriting signal age in reports.
    fresh = rows.copy()
    fresh[:,4] = rows[:,0]
    out = reprice(fresh,prices,1,hold,1,1)
    out[:,4] = rows[:,4]
    return out


def weighted(rows,origin,begin,age,fraction,length=CUT):
    entries = [(origin+int(x),100*float(v)*size,size,origin+int(t))
               for t,_,_,_,start,x,v,*_ in rows if begin<x<=begin+length
               for size in [fraction if t-start>=age else 1.]]
    return summary(entries,origin+begin,length//60)


def sensitivity(control,origin):
    # Descriptive comparison after inspecting both periods, not a held-out choice.
    def panel(begin,length):
        scaled = weighted(control,origin,begin,30,.25,length)
        base = measure(control,origin,begin,length)
        equal = weighted(control,origin,begin,0,scaled['exposure']/base['orders'] if base['orders'] else 0.,length)
        return dict(base=base,scaled=scaled,equal=equal)
    return dict(first=panel(0,CUT),later=panel(CUT,CUT),
                weeks=[panel(i,CUT//6) for i in range(0,2*CUT,CUT//6)])


def study(origin,events,prices):
    # Same last actionable minute for every rule, even the 60-minute reset.
    t = events[:,0]
    keep = (t+60<=CUT)|((t>=CUT)&(t+60<=2*CUT))
    rows = events[keep]
    delay = rows[:,0]-rows[:,4]
    control = choose(rows)
    base = measure(control,origin,0)
    later = measure(control,origin,CUT)
    delay_book = control[:,0]-control[:,4]
    cohorts = {f'{a}-{b-1}':[measure(control[(delay_book>=a)&(delay_book<b)],origin,lo)
                                for lo in (0,CUT)] for a,b in [(0,1),(1,5),(5,15),(15,30),(30,60)]}
    options = []
    def evaluate(kind,age,param,orders,fraction=1.):
        train = weighted(orders,origin,0,age,fraction)
        options.append((improves(train,base),train['orders']>=.9*base['orders'],
                        train['stressPF'],train['positive'],kind,age,param,train,orders,fraction))
    ages = (1,5,10,15,20,25,30,35,40,45,50)
    for age in ages:
        for fraction in (.1,.25,.5,.75):
            evaluate('size',age,fraction,control,fraction)
        evaluate('skip',age,0,choose(rows[delay<age]))
    for kind,fn,holds in [('timeout',timeout,(5,10,15,20,30)),('reset',reset,(5,10,15,30,45,60))]:
        for hold in holds:
            changed = fn(rows,prices,hold)
            for age in ages:
                mixed = np.where((delay>=age)[:,None],changed,rows)
                evaluate(kind,age,hold,choose(mixed))
    results = {}
    for family in ('size','skip','timeout','reset'):
        variants = [o for o in options if o[4]==family]
        best = max(variants,key=lambda o:o[:7])
        ok,_,_,_,_,age,param,train,orders,fraction = best
        test = weighted(orders,origin,CUT,age,fraction)
        results[family] = dict(tested=len(variants),eligible=int(sum(o[0] for o in variants)),
             age=age,param=param,first=train,later=test,
             equalExposure=weighted(control,origin,CUT,0,test['exposure']/later['orders']),
             weeks=[weighted(orders,origin,i,age,fraction,CUT//6) for i in range(CUT,2*CUT,CUT//6)])
    return dict(sensitivity=sensitivity(control,origin),excluded=int(sum(~keep)),first=base,later=later,cohorts=cohorts,results=results,
                grid=[dict(family=o[4],age=o[5],param=o[6],first=o[7]) for o in options])


if __name__=='__main__':
    origin,events = candidates(sys.argv[1])
    print(json.dumps(study(origin,events,load_prices(sys.argv[1],origin)),indent=2))
