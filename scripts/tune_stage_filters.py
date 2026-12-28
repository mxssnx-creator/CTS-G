"""Chronological calibration of two optional filters on isolated money-flow streams."""
import sys
import json
import numpy as np
from sequential_audit import CUT,SPAN,panel,qualify

def previous(x,t,v,n):
    # All rows are nonoverlapping. The current trade is never evidence.
    j=np.arange(n,len(t))
    prior=v[:max(0,len(t)-1)]
    if not len(j):
        return j
    samples=np.lib.stride_tricks.sliding_window_view(prior,n)
    g=np.maximum(samples,0).sum(axis=1)
    l=np.maximum(-samples,0).sum(axis=1)
    return j[(x[j-n]>=t[j]-10080)&(g>0)&(g>=1.05*l)]


def replay(t,x,v,cost,half,main_n=10,real_n=10):
    w=v-cost/10000
    base=previous(x,t,w,10)
    bx,bt,bv=x[base],t[base],w[base]
    main=previous(bx,bt,bv,main_n)
    if len(main):
        main=main[main>=2*half]
        a=main[:,None]-np.arange(1,2*half+1)
        main=main[(main>=2*half)&(bx[a[:,-1]]>=bt[main]-10080)&
                  (bv[a[:,:half]].sum(axis=1)>0)&(bv[a[:,half:]].sum(axis=1)>0)]
    main=base[main]
    real=main[previous(x[main],t[main],w[main],real_n)]
    ids=real[previous(x[real],t[real],w[real],5)]
    end,core=qualify(ids,v)
    return ids,np.array(end,dtype=int),np.array(core,dtype=int)


def stats(records,period):
    h=np.zeros(CUT//60)
    values=[]
    for t,x,v in records:
        if period*CUT<=t<(period+1)*CUT:
            values.append(v)
            h[(x-1-period*CUT)//60]+=v
    v=np.asarray(values)
    gain=v[v>0].sum()
    loss=-v[v<0].sum()
    eq=np.r_[0,h.cumsum()]
    return dict(n=len(v),pf=float(gain/loss) if loss else None,positive=int((h>0).sum()),
                negative=int((h<0).sum()),net=float(v.sum()),hourlyDD=float(max(np.maximum.accumulate(eq)-eq)))


def score(row):
    # Pre-specified balance. Require broad support and penalize concentrations.
    a,b=row['exec'],row['end']
    if a['n']<50 or b['n']<10 or a['pf'] is None or b['pf'] is None:
        return -1
    return (min(2,a['pf'])*min(2,b['pf'])*(a['positive']+1)/(1+a['negative'])*
            (1+b['positive'])/(1+b['negative'])*(a['n']*b['n'])**.15/
            (1+a['hourlyDD']+b['hourlyDD']))


def study(folder):
    candidates={(cost,half,m,r):[[],[],[]] for cost in (.5,1.,1.5,2.) for half in (2,3,4,5)
                for m,r in ((10,10),(4,10),(10,4),(4,4))}
    for _,rows in panel(folder):
        if not rows:
            continue
        t,x,v=map(np.asarray,zip(*rows))
        if (x[:-1]>=t[1:]).any() or x.max()>SPAN:
            raise ValueError('bad source stream')
        for params,dest in candidates.items():
            for out,ids in zip(dest,replay(t,x,v,*params)):
                out.extend(zip(t[ids],x[ids],v[ids]))
    def measure(dest,period):
        return {k:stats(rows,period) for k,rows in zip(('exec','end','core'),dest)}
    train={k:measure(dest,0) for k,dest in candidates.items()}
    best=max(train,key=lambda k:score(train[k]))
    if score(train[best])<0:
        best=(2.,5,10,10)
    return dict(selected=best,grid=[dict(bp=k[0],half=k[1],main=k[2],real=k[3],train=train[k],score=score(train[k]),
               later=measure(dest,1)) for k,dest in candidates.items()])


if __name__=='__main__':
    print(json.dumps(study(sys.argv[1]),indent=2))
