"""Chronological sizing diagnostic for two adjacent unchanged sim_orders.csv panels."""
import csv
import heapq
import json
from itertools import groupby
import math
import sys
from collections import defaultdict,deque
from datetime import datetime,timezone
from pathlib import Path


def minute(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()/60)


def panel(path):
    path=Path(path)
    with (path/'hourly.csv').open() as f:
        hours=sorted({minute(r['UTC']) for r in csv.DictReader(f)})
    if hours!=list(range(hours[0],hours[0]+1008*60,60)):
        raise ValueError('expected six complete weeks')
    book=defaultdict(list)
    ids=set()
    with (path/'sim_orders.csv').open() as f:
        for r in csv.DictReader(f):
            t,x=minute(r['entryUTC']),minute(r['exitUTC'])
            v,m=float(r['net']),float(r['factor'])
            if r['simID'] in ids or not hours[0]<=t<x<=hours[-1]+60 or not math.isfinite(v+m) or m<=0:
                raise ValueError('invalid simulated close')
            ids.add(r['simID'])
            book[r['strategy']].append((t,x,v,m,r['profile'],r['TP'],r['symbol']))
    return hours[0],book


def replay(rows,key,n,floor,low):
    history=defaultdict(lambda:deque(maxlen=n))
    pending=[]
    out=[]
    for i,(t,x,v,m,p,tp,s) in enumerate(sorted(rows,key=lambda r:r[0])):
        while pending and pending[0][0]<t:
            _,_,k,val=heapq.heappop(pending)
            history[k].append(val)
        k={'profile':p,'tp':tp,'symbol':s,'market':None,'pair':(p,s)}[key]
        h=history[k]
        weak=len(h)==n and sum(max(0,z) for z in h)<=floor*sum(max(0,-z) for z in h)
        ratio=low if weak else 1.
        heapq.heappush(pending,(x,i,k,v/m))
        out.append((x,v*ratio,m*ratio,t))
    return sorted(out,key=lambda a:a[0])


def cluster_brake(rows):
    """Treat simultaneous admissions as a batch. Keep every modeled position."""
    active=defaultdict(list)
    out=[]
    for t,batch in groupby(sorted(rows,key=lambda r:r[0]),key=lambda r:r[0]):
        by_tp=defaultdict(list)
        for row in batch:
            by_tp[row[5]].append(row)
        for tp,group in by_tp.items():
            exits=active[tp]
            while exits and exits[0]<t:
                heapq.heappop(exits)
            ratio=min(1.,2/(len(exits)+len(group)))
            for _,x,v,m,*_ in group:
                out.append((x,v*ratio,m*ratio,t))
                heapq.heappush(exits,x)
    return sorted(out,key=lambda a:a[0])


def summary(rows,start,hours):
    buckets=[0.]*hours
    exposure=g=l=sg=sl=equity=peak=dd=0.
    by_time=defaultdict(float)
    for x,v,m,_ in rows:
        buckets[(x-1-start)//60]+=v
        by_time[x]+=v
        exposure+=m
        g+=max(0,v)
        l+=max(0,-v)
        sg+=max(0,v-.05*m)
        sl+=max(0,.05*m-v)
    for x in sorted(by_time):
        equity+=by_time[x]
        peak=max(peak,equity)
        dd=max(dd,peak-equity)
    return dict(orders=len(rows),pf=round(g/l,4) if l else None,
                stressPF=round(sg/sl,4) if sl else None,net=round(equity,4),dd=round(dd,4),
                exposure=round(exposure,4),positive=sum(v>0 for v in buckets),
                negative=sum(v<0 for v in buckets),zero=buckets.count(0.),worst=round(min(buckets),4),
                worstHourUTC=datetime.fromtimestamp(60*(start+60*buckets.index(min(buckets))),timezone.utc).isoformat())


def weekly(rows,ref,cut):
    week=168*60
    starts=range(cut,cut+6*week,week)
    picks={}
    baseline={}
    def train(tape,t):
        # Exclude settlements stamped exactly at the decision boundary.
        return summary([r for r in tape if t-4*week<r[0]<t],t-4*week,672)
    for t in starts:
        baseline[t]=train(ref,t)
    for key in ('profile','tp','symbol','market','pair'):
        for n in (20,40,80,120):
            for floor in (1.,1.1,1.25):
                cfg=(key,n,floor,.5)
                tape=replay(rows,*cfg)
                for t in starts:
                    stats=train(tape,t)
                    base=baseline[t]
                    if (stats['exposure']<.75*base['exposure'] or stats['dd']>base['dd']
                        or stats['stressPF']<base['stressPF'] or stats['net']<base['net']
                        or stats['positive']<=base['positive']):
                        continue
                    score=(stats['stressPF'],stats['positive'],-stats['dd'])
                    if t not in picks or score>picks[t][0]:
                        picks[t]=(score,cfg,tape)
    result=[]
    reports=[]
    for t in starts:
        _,choice,tape=picks.get(t,(None,None,ref))
        # Freeze the multiplier at entry, even for closes in the following week.
        result.extend(r for r in tape if t<=r[3]<t+week)
        reports.append(dict(config=choice))
    result.sort(key=lambda r:r[0])
    for t,report in zip(starts,reports):
        report.update(summary([r for r in result if t<r[0]<=t+week],t,168))
    return dict(total=summary(result,cut,1008),weeks=reports)


def compare(a,b):
    if (Path(a)/'selected.json').read_bytes()!=(Path(b)/'selected.json').read_bytes():
        raise ValueError('different selections')
    first,left=panel(a)
    cut,right=panel(b)
    if first+1008*60!=cut:
        raise ValueError('nonadjacent periods')
    report={}
    for name in sorted(left.keys()&right.keys()):
        rows=left[name]+right[name]
        ref=replay(rows,'market',20,1,1)
        def period(trades,t,h):
            return summary([r for r in trades if t<r[0]<=t+60*h],t,h)
        base=period(ref,first,1008)
        best=None
        for key in ('profile','tp','symbol','market','pair'):
            for n in (20,40,80,120):
                for floor in (1.,1.1,1.25):
                    for low in (.25,.5,.75):
                        cfg=(key,n,floor,low)
                        stats=summary(replay(left[name],*cfg),first,1008)
                        if stats['exposure']<.65*base['exposure'] or stats['dd']>base['dd']:
                            continue
                        score=(stats['positive'],stats['stressPF'],stats['net'],-stats['dd'])
                        if best is None or score>best[0]:
                            best=(score,cfg,stats)
        cfg=best[1] if best else ('market',20,1,1)
        adjusted=replay(rows,*cfg)
        weeks=[dict(baseline=period(ref,t,168),candidate=period(adjusted,t,168))
               for t in range(cut,cut+1008*60,168*60)]
        cluster=cluster_brake(rows)
        report[name]=dict(cluster=period(cluster,cut,1008),
                          clusterWeeks=[period(cluster,t,168) for t in range(cut,cut+1008*60,168*60)],
                          weekly=weekly(rows,ref,cut),config=cfg,trainBaseline=base,trainCandidate=period(adjusted,first,1008),
                          baseline=period(ref,cut,1008),candidate=period(adjusted,cut,1008),weeks=weeks)
    return report


if __name__=='__main__':
    print(json.dumps(compare(*sys.argv[1:]),indent=2))
