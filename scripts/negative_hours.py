"""Loss-hour control experiments. No modifications to exchange or account settings."""
from collections import defaultdict
import heapq
import itertools
import json
import sys
from pathlib import Path
from hourly_lane_audit import panel,summary

WEEK=7*1440
MODES=('protect','brake','either','protectOrStreak','pauseAfterLoss','sameTP')


def walk(rows,mode,minutes,threshold,factor):
    # Every parent keeps its entry time, side and original exit.
    pending=[]
    closed=[]
    history=[]
    current=defaultdict(float)
    recent=0.
    cursor=0
    for i,(t,x,v,m,profile,tp,symbol) in enumerate(sorted(rows,key=lambda a:a[0])):
        while pending and pending[0][0]<t:
            end,_,value,step=heapq.heappop(pending)
            history.append((end,value,step))
            current[(end-1)//60]+=value
            recent+=value
        while cursor<len(history) and history[cursor][0]<=t-minutes:
            recent-=history[cursor][1]
            cursor+=1
        hour=current[t//60]
        profit=hour>threshold
        loss=recent < -threshold
        if mode=='protect':
            weak=profit and t%60>=60-minutes
        elif mode=='brake':
            weak=loss
        elif mode=='either':
            weak=profit or loss
        elif mode=='protectOrStreak':
            weak=profit or (len(history)-cursor>=2 and max(history[-1][1],history[-2][1])<0)
        elif mode=='pauseAfterLoss':
            weak=cursor<len(history) and history[-1][1]<-threshold
        elif mode=='sameTP':
            weak=sum(z for _,z,k in history[cursor:] if k==tp)<-threshold
        else:
            raise ValueError(mode)
        size=factor if weak else 1.
        heapq.heappush(pending,(x,i,v*size,tp))
        closed.append((x,v*size,m*size,t))
    return sorted(closed,key=lambda a:a[0])


def measure(rows,start,hours):
    result=summary(rows,start,hours)
    raw=[0.]*hours
    stressed=[0.]*hours
    for x,v,m,_ in rows:
        k=(x-start-1)//60
        raw[k]+=v
        stressed[k]+=v-.05*m
    result.update(lossHoursNet=round(sum(min(v,0.) for v in raw),5),
                  stressedNegative=sum(v<0 for v in stressed),
                  belowMinusOne=sum(v<-1 for v in raw))
    return result


def outcomes(rows,start):
    weeks=[measure([r for r in rows if t<r[0]<=t+WEEK],t,168)
           for t in range(start,start+6*WEEK,WEEK)]
    return dict(total=measure(rows,start,1008),weeks=weeks)


def choose(rows,start):
    base=measure(walk(rows,'protect',60,0,1.),start,1008)
    candidates=[]
    for config in itertools.product(MODES,(15,30,60),(0,.25,.5,1.),(.25,.5,.75)):
        r=measure(walk(rows,*config),start,1008)
        if (r['orders']==base['orders'] and r['negative']<base['negative']
            and r['positive']>=base['positive'] and r['pf']>=base['pf']
            and r['stressPF']>=base['stressPF'] and r['dd']<=base['dd']
            and r['exposure']>=.75*base['exposure'] and r['net']>=base['net']):
            candidates.append(((r['negative'],r['stressedNegative'],r['dd'],-r['net']),config,r))
    if candidates:
        _,choice,metrics=min(candidates)
    else:
        choice,metrics=('protect',60,0,1.),base
    return dict(config=choice,eligible=len(candidates),baseline=base,selected=metrics)


def run(a,b):
    if (Path(a)/'selected.json').read_bytes()!=(Path(b)/'selected.json').read_bytes():
        raise ValueError('different lane books')
    start,A=panel(a)
    cut,B=panel(b)
    if start+6*WEEK!=cut:
        raise ValueError('bad timeline')
    result={}
    for name in sorted(A.keys()&B.keys()):
        train=choose(A[name],start)
        baseline=outcomes(walk(B[name],'protect',60,0,1.),cut)
        adjusted=outcomes(walk(B[name],*train['config']),cut)
        result[name]=dict(train=train,baseline=baseline,adjusted=adjusted)
    # Exploratory, fixed after reviewing the comparison panel.
    final={}
    for name in sorted(B):
        rows=B[name]
        final[name]=dict(baseline=outcomes(walk(rows,'protect',60,0,1.),cut),
                         reduced=outcomes(walk(rows,'protect',15,.5,.25),cut))
        if name in A:
            final[name].update(earlierBaseline=outcomes(walk(A[name],'protect',60,0,1.),start),
                               earlierReduced=outcomes(walk(A[name],'protect',15,.5,.25),start))
    return dict(trainingScreen=result,lastQuarter=final)


if __name__=='__main__':
    print(json.dumps(run(*sys.argv[1:]),indent=2))
