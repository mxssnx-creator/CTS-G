"""Public closed-minute signal probes on negative and all hours. No live execution."""
from collections import defaultdict
from pathlib import Path
import json
import sys
import numpy as np
from hourly_lane_audit import panel
from residual_hour_probe import paths,CUT,SPAN,DAY


def loss_mask(rows,begin):
    # A close exactly on the hour belongs to the hour ending there.
    # A simultaneous exit never triggers an entry.
    delta=np.zeros(CUT)
    for _,x,v,*_ in rows:
        k=x-begin
        if k%60 and k+1<CUT and (k+1)%60:
            delta[k+1]+=v
    return np.cumsum(delta.reshape(-1,60),axis=1).reshape(-1)<0


def signals(bars):
    # One strongest symbol per observation, ranked only on prior close data.
    o,h,l,c,v=[np.array([a[:,k] for a in bars.values()]) for k in range(1,6)]
    span=np.maximum(h-l,c*1e-10)
    flow=(2*c-h-l)/span
    prefix=np.cumsum(v,axis=1)
    volume=v*30/np.maximum(prefix-np.roll(prefix,30,axis=1),1e-12)
    strength=np.minimum(volume,8)
    for length in (5,20):
        ret=c/np.roll(c,length,axis=1)-1
        breadth=(ret>0).mean(axis=0)
        median=np.median(ret,axis=0)
        residual=ret-median
        for sign in (-1,1):
            pressure=sign*flow
            side=breadth if sign==1 else 1-breadth
            move=sign*ret
            wick=((np.minimum(o,c)-l) if sign==1 else (h-np.maximum(o,c)))/span
            for name,valid,score in (
                ('breadthTurn',(np.roll(side,2)<.30)&(side>.45)&(pressure>.45)&(move<0),-move*strength),
                ('cascade',(side>.72)&(pressure>.65)&(move>.003)&(volume>1.3),move*strength),
                ('wickReturn',(sign*residual<-.004)&(wick>.43)&(volume>1.5),-sign*residual*wick*strength)):
                scores=np.where(valid,score,0.)
                best=scores.argmax(axis=0)
                picked=scores[best,np.arange(len(best))]
                for thin in (.001,.006):
                    idx=np.flatnonzero(picked>thin)
                    idx=idx[(idx>=60)&(idx<len(best)-1)]
                    yield f'{name}/{length}/{sign}/{thin}',idx+1,best[idx],sign


def resolve(prices,entries,symbols,side,hold,tp,ratio):
    p=prices[symbols,entries,0]
    end=np.zeros(len(entries),dtype=int)
    net=np.zeros(len(entries))
    sl=tp*ratio
    for j in range(hold):
        k=np.flatnonzero(end==0)
        if not len(k):
            break
        b=prices[symbols[k],entries[k]+j]
        gap=side*(b[:,0]/p[k]-1)
        low=side*(b[:,2 if side>0 else 1]/p[k]-1)
        high=side*(b[:,1 if side>0 else 2]/p[k]-1)
        value=np.select([gap<=-sl,gap>=tp,low<=-sl,high>=tp],
                        [gap,tp,-sl,tp],default=side*(b[:,3]/p[k]-1) if j+1==hold else np.nan)
        ok=np.isfinite(value)
        end[k[ok]]=entries[k[ok]]+j+1
        net[k[ok]]=100*(value[ok]-.001)
    return end,net


def book(t,x,syms,ret):
    next_t=-1
    out=[]
    for i,entry in enumerate(t):
        if entry<=next_t:
            continue
        next_t=int(x[i])
        out.append((int(entry),next_t,int(syms[i]),float(ret[i])))
    return out


def metrics(rows,begin,days):
    h=np.zeros(days*24)
    g=l=gs=ls=dd=eq=peak=0.
    for t,x,s,v in rows:
        h[(x-1-begin)//60]+=v
        g+=max(0.,v)
        l+=max(0.,-v)
        gs+=max(0.,v-.05)
        ls+=max(0.,.05-v)
        eq+=v
        peak=max(peak,eq)
        dd=max(dd,peak-eq)
    daily=h.reshape(-1,24).sum(axis=1)
    return dict(n=len(rows),pf=round(g/l,5) if l else None,stress=round(gs/ls,5) if ls else None,
                positiveHours=int((h>0).sum()),negativeHours=int((h<0).sum()),
                positiveDays=int((daily>0).sum()),negativeDays=int((daily<0).sum()),
                net=round(eq,5),dd=round(dd,5))


def study(folder,a,b,export):
    start,bars=paths(folder)
    first,train=panel(a)
    cut,test=panel(b)
    if start!=first or cut!=start+CUT:
        raise ValueError('incompatible dates')
    mask=np.r_[loss_mask(train['Relate'],first),loss_mask(test['Relate'],cut)]
    prices=np.stack([a[:,1:5] for a in bars.values()])
    selected={}
    tested=0
    for name,t,sym,d in signals(bars):
        for hold in (5,15,30):
            ok=(t+hold<=SPAN)&((t+hold<=CUT)|(t>=CUT))
            e,s=t[ok],sym[ok]
            for step in range(1,33):
                tp=(step+1)*.001
                for ratio in (.75,1.5):
                    tested+=1
                    end,v=resolve(prices,e,s,d,hold,tp,ratio)
                    learn=(e<CUT)&mask[e]
                    rows=book(e[learn],end[learn],s[learn],v[learn])
                    folds=[metrics([z for z in rows if j*14*DAY<z[1]<=(j+1)*14*DAY],j*14*DAY,14) for j in range(3)]
                    if min(f['n'] for f in folds)<20 or any(f['stress'] is None for f in folds):
                        continue
                    score=(min(f['stress'] for f in folds),sum(f['positiveDays'] for f in folds),
                           sum(f['net'] for f in folds))
                    if step in selected and score<=selected[step][0]:
                        continue
                    selected[step]=score,dict(name=name,hold=hold,ratio=ratio,target=tp,nativeStep=step+1,folds=folds),e,s,end,v
    report={}
    with open(export,'w') as stream:
        for step,(score,cfg,e,s,end,v) in sorted(selected.items()):
            for mode,use in [('all',np.ones(len(e),dtype=bool)),('loss',mask[e])]:
                rows=book(e[use],end[use],s[use],v[use])
                cfg[mode]=metrics([z for z in rows if z[0]>=CUT],CUT,42)
                if mode=='loss':
                    hourly=np.zeros(1008)
                    for _,x,ret,*_ in test['Relate']:
                        hourly[(x-cut-1)//60]+=ret
                    combined=hourly.copy()
                for t,x,i,value in rows:
                    if mode=='loss' and t>=CUT:
                        combined[(x-CUT-1)//60]+=value
                    print(json.dumps([step,mode,list(bars)[i],t,x,value]),file=stream)
                if mode=='loss':
                    cfg['combined']=dict(rescued=int(((hourly<0)&(combined>0)).sum()),
                        spoiled=int(((hourly>=0)&(combined<0)).sum()),
                        negative=int((combined<0).sum()),positive=int((combined>0).sum()),
                        positiveDays=int((combined.reshape(-1,24).sum(axis=1)>0).sum()))
            report[step]=cfg
    return dict(tested=tested,markets=len(bars),selected=report)


if __name__=='__main__':
    print(json.dumps(study(*sys.argv[1:]),indent=2))
