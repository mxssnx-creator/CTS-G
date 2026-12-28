"""Causal profit budget for fixed simulated entries, including outstanding exposure."""
import heapq
import itertools
import json
import sys
from hourly_lane_audit import panel
from hour_guard import buckets


def resize(rows, start, minute, risk, floor, bps):
    pending=[]
    settled=[0.]*1008
    exposure=0.
    for t,batch in itertools.groupby(rows,key=lambda row:row[0]):
        while pending and pending[0][0]<t:
            x,val,weight=heapq.heappop(pending)
            settled[(x-start-1)//60]+=val
            exposure-=weight
        group=list(batch)
        profit=settled[(t-start)//60]
        scale=.25 if t%60>=45 and profit>.5 else 1.
        if profit>0 and t%60>=minute:
            budget=max(0.,profit/risk-exposure)
            scale=min(scale,max(floor,budget/sum(r[3] for r in group)))
        for _,x,v,m,*rest in group:
            heapq.heappush(pending,(x,(v-.01*bps*m)*scale,m*scale))
            exposure+=m*scale
            yield t*60,x*60,v*scale,m*scale


def score(rows,start,params):
    result=[]
    for cost in (0,5):
        resized=list(resize(rows,start,*params,cost))
        hours,metrics=buckets(resized,start*60,1008,1.,cost)
        metrics.pop('reduced')
        result.append(dict(metrics,bps=cost,worst=round(min(hours),6)))
    return result


def qualifies(scores,ref):
    return all(a['positive']>=b['positive'] and a['negative']<=b['negative']
               and a['dd']<=b['dd'] and a['net']>=b['net'] and a['pf']>=b['pf']
               and a['worst']>=b['worst'] and a['exposure']>=.7*b['exposure']
               for a,b in zip(scores,ref)) and scores[0]['positive']>ref[0]['positive']


def study(first,last):
    t,early=panel(first)
    u,late=panel(last)
    if t+60480!=u:
        raise ValueError('panels must be contiguous')
    report={}
    for name in sorted(early.keys() & late.keys()):
        train=sorted(early[name])
        test=sorted(late[name])
        ref=score(train,t,(60,1,1))
        choices=[]
        for params in itertools.product((0,15,30,40,45,50,55),(.25,.5,1,2,4),(.1,.25,.5,.75)):
            res=score(train,t,params)
            choices.append((qualifies(res,ref),min(r['positive'] for r in res),min(r['pf'] for r in res),params,res))
        ok,_,_,params,res=max(choices)
        base=score(test,u,(60,1,1))
        later=score(test,u,params)
        report[name]=dict(tested=len(choices),eligible=sum(r[0] for r in choices),params=params,
                          trainBase=ref,train=res,laterBase=base,later=later,passed=ok and qualifies(later,base))
        # Sensitivity check after observing the first comparison.
        _,_,_,alt,train_alt=max(choices,key=lambda r:(r[0],r[2],r[1]))
        test_alt=score(test,u,alt)
        report[name]['pfPriority']=dict(params=alt,train=train_alt,later=test_alt,
                                        passed=ok and qualifies(test_alt,base))
    return report


if __name__=='__main__':
    print(json.dumps(study(*sys.argv[1:]),indent=2))
