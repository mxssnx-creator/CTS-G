"""Offline TP probes. Real trades only, with independent clocks and no candle interpolation."""
import hashlib
import json
from pathlib import Path
import sys
import zipfile
import numpy as np


def runs(path):
    if path.suffix=='.zip':
        with path.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=Path(str(path)+'.CHECKSUM').read_text().split()[0]:
                raise ValueError('bad archive checksum')
        with zipfile.ZipFile(path) as z, z.open(path.stem+'.csv') as f:
            if not f.readline().startswith(b'agg_trade_id,price,quantity,'):
                raise ValueError('not a futures aggregate trade archive')
            rows=np.loadtxt(f,delimiter=',',usecols=(0,5,1,2),ndmin=2)
    else:
        seen={}
        for line in path.read_text().splitlines():
            for r in json.loads(line):
                if r['s']!=path.name.split('.')[0]:
                    raise ValueError('symbol mismatch')
                key=int(r['id'])
                value=(int(r['T']),float(r['p']),float(r['q']))
                if value!=seen.setdefault(key,value):
                    raise ValueError('conflicting duplicate')
        rows=np.array([(k,*seen[k]) for k in sorted(seen)])
    if not len(rows) or not np.isfinite(rows).all() or np.any(rows<=0) or np.any(rows[:,:2]>=2**53) or np.any(rows[:,:2]%1):
        raise ValueError('invalid prints')
    # Never carry a trade or indicator through an unverified sequence.
    breaks=(np.diff(rows[:,0])!=1)|(np.diff(rows[:,1])<0)
    yield from np.split(rows,np.flatnonzero(breaks)+1)


def entries(t,p,q,ms,*,signal_clock=False):
    clock=t//ms
    i=np.r_[0,np.flatnonzero(np.diff(clock))+1]
    if len(i)<25:
        return np.empty(0,dtype=np.int64), np.empty(0,dtype=float)
    bars=clock[i]
    # Drop partial edges. One extra interval of latency after a completed signal.
    if signal_clock:
        # Require continuity only through the completed signal bar. Whether
        # subsequent bars trade is unknown when a delayed order is scheduled.
        j=np.arange(24,len(i))
        k=j[bars[j]-bars[j-23]==23]+2
    else:
        k=np.arange(26,len(i)-1)
        k=k[bars[k]-bars[k-25]==25]
    o=p[i]
    c=p[np.r_[i[1:],len(p)]-1]
    h=np.maximum.reduceat(p,i)
    l=np.minimum.reduceat(p,i)
    v=np.add.reduceat(q,i)
    flow=v*(2*c-h-l)/np.where(h==l,1,h-l)
    def before(a):
        sums=np.r_[0,np.cumsum(a)]
        return sums[k-2]-sums[k-22]
    vol=before(v)
    pressure=before(flow)
    j=k-2
    impulse=c[j]/o[j]-1
    d=np.sign(impulse)
    dev=c[j]*vol/before(v*(h+l+c)/3)-1
    prior=np.lib.stride_tricks.sliding_window_view
    ok=((abs(pressure)>.12*vol)&(d*pressure>0))|((abs(dev)>.003)&(dev*d<0))
    ok|=(v[j]>vol/10)&(abs(impulse)>.003)
    lo=prior(l,20)[k-22].min(axis=1)
    hi=prior(h,20)[k-22].max(axis=1)
    ok|=((l[j]<lo)&(c[j]>lo)&(d==1))|((h[j]>hi)&(c[j]<hi)&(d==-1))
    if signal_clock:
        return (bars[j[ok]]+1)*ms,d[ok]
    return i[k[ok]],d[ok]


def replay(t,p,candidates,targets,ratio=1.5,hold=300000,*,cost=.001,net_steps=False):
    # Candidate entry at first observed price. Time exits use the first print
    # at or after the actual deadline. Never use a stale last candle close.
    idx,directions=candidates
    deadlines=t.searchsorted(t[idx]+hold)
    out=[[] for _ in targets]
    free=np.full(len(targets),-1)
    for i,d,end in zip(idx,directions,deadlines):
        active=np.flatnonzero(free<t[i])
        if not len(active):
            continue
        r=d*(p[i:min(end+1,len(t))]/p[i]-1)
        high=np.maximum.accumulate(r)
        low=np.maximum.accumulate(-r)
        for k in active:
            tp=targets[k]+cost if net_steps else targets[k]
            stop_distance=cost+max(.001,targets[k]*ratio) if net_steps else tp*ratio
            a=high.searchsorted(tp-1e-14)
            b=low.searchsorted(stop_distance-1e-14)
            hit=min(a,b)
            if hit<len(r):
                x=t[i+hit]
                # All prints sharing the trigger millisecond are unordered.
                same=d*(p[max(i,t.searchsorted(x)):t.searchsorted(x,"right")]/p[i]-1)
                stop=same.min()<=-stop_distance+1e-14
                value=same.min() if stop else tp
                reason='sl' if stop else 'tp'
            elif end<len(t):
                x=t[end]
                value=r[-1]
                reason='time'
            else:
                free[k]=t[-1]
                out[k].append(None)
                continue
            free[k]=x
            out[k].append((int(x),float(value-cost),reason))
    return out


def metrics(events):
    rows=sorted((e for e in events if e),key=lambda e:e[0])
    v=np.array([r[1] for r in rows])
    g=v[v>0].sum()
    loss=-v[v<0].sum()
    hours={}
    for x,value,_ in rows:
        hours[(x-1)//3600000]=hours.get((x-1)//3600000,0)+value
    settled={}
    for x,value,_ in rows:
        settled[x]=settled.get(x,0.)+value
    eq=np.r_[0,np.cumsum(list(settled.values()))]
    return dict(n=len(rows),unresolved=events.count(None),pf=g/loss if loss else None,
                net=v.sum(),dd=max(np.maximum.accumulate(eq)-eq),
                positive=sum(x>0 for x in hours.values()),negative=sum(x<0 for x in hours.values()),
                **{reason:sum(e[2]==reason for e in rows) for reason in ('tp','sl','time')})


def main(root):
    paths=sorted(root.glob('*.zip')) or sorted(root.glob('*.ticks.ndjson'))
    if not paths:
        raise ValueError('no data')
    targets=np.arange(1,5)*.001
    combined={}
    coverage={}
    for path in paths:
        print(path.name,flush=True,file=sys.stderr)
        info=coverage[path.name]=dict(prints=0,segments=0,first=None,last=None)
        for data in runs(path):
            t=data[:,1].astype('int64')
            p,q=data[:,2:].T
            info['prints']+=len(t)
            info['segments']+=1
            info['first']=info['first'] or int(t[0])
            info['last']=int(t[-1])
            for sec in (1,5,10,15,20,60):
                if len(t)<28 or t[-1]-t[0]<26000*sec:
                    continue
                entries_at=entries(t,p,q,sec*1000)
                for sign,mode in ((1,'direct'),(-1,'reverse')):
                    for ratio in (.5,1.,1.5,2.,2.5):
                        cand=entries_at[0],sign*entries_at[1]
                        for k,events in enumerate(replay(t,p,cand,targets,ratio,cost=.0011,net_steps=True),1):
                            combined.setdefault(f'{mode}/{sec}s/TP{k}/SL{ratio}',[]).extend(events)
    print(json.dumps(dict(costPct=.11,holdSeconds=300,coverage=coverage,results={k:metrics(v) for k,v in combined.items()}),indent=2))


if __name__=='__main__':
    main(Path(sys.argv[1]))
