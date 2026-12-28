"""Offline next-open study. Raw return outliers relative to the simultaneous market median."""
from pathlib import Path
import sys
import json
import numpy as np
from hourly_lane_audit import summary,panel

DAY=1440
CUT=42*DAY
SPAN=2*CUT
COST=.001
HOLD=60


def paths(folder):
    files=sorted(Path(folder).glob('*-USDT.bin'))
    if len(files)<4:
        raise ValueError('need at least four markets')
    bars={}
    origin=None
    for p in files:
        a=np.memmap(p,mode='r',dtype='<f8').reshape(-1,6)
        if origin is None:
            origin=int(a[0,0])
        if (len(a)!=SPAN or not np.all(a[:,0]==origin+60000*np.arange(SPAN))
            or not np.isfinite(a).all() or np.any(a[:,3]<=0) or np.any(a[:,5]<0)
            or np.any(a[:,3]>np.minimum(a[:,1],a[:,4])) or np.any(a[:,2]<np.maximum(a[:,1],a[:,4]))):
            raise ValueError('unaligned or invalid candles')
        bars[p.stem]=a
    return origin//60000,bars


def triggers(bars,window):
    closes=np.array([b[:,4] for b in bars.values()])
    returns=closes[:,window:]/closes[:,:-window]-1
    returns-=np.median(returns,axis=0)
    for symbol,r in zip(bars,returns):
        b=bars[symbol]
        vol=b[:,5]
        prefix=np.r_[0.,vol.cumsum()]
        indices=np.flatnonzero(abs(r)>=.006)
        i=indices+window
        valid=(i>=60)&(i+1<SPAN)
        i=i[valid]
        shock=vol[i]*60>=2*(prefix[i]-prefix[i-60])
        yield symbol,i+1,r[indices[valid]],shock


def exits(bars,indices,side,tp,sl):
    # Split the six-week panels before reading future prices. Never discard
    # a trade because of its eventual outcome or duration.
    starts=indices[(indices+HOLD<=SPAN)&((indices+HOLD<=CUT)|(indices>=CUT))]
    if not len(starts):
        return []
    p=bars[starts,1]
    result=np.empty(len(starts))
    ends=np.zeros(len(starts),dtype=int)
    for j in range(HOLD):
        k=np.flatnonzero(ends==0)
        if not len(k):
            break
        b=bars[starts[k]+j]
        adverse=side*(b[:,3 if side>0 else 2]/p[k]-1)
        good=side*(b[:,2 if side>0 else 3]/p[k]-1)
        gap=side*(b[:,1]/p[k]-1)
        ret=np.select([gap<=-sl,gap>=tp,adverse<=-sl,good>=tp],
                      [gap,tp,-sl,tp],default=side*(b[:,4]/p[k]-1) if j==HOLD-1 else np.nan)
        hit=np.isfinite(ret)
        ends[k[hit]]=starts[k[hit]]+j+1
        result[k[hit]]=100*(ret[hit]-COST)
    return list(zip(starts.tolist(),ends.tolist(),result.tolist()))


def take(events,cap):
    # Priority depends only on information at entry. Earlier exit cannot win a tie.
    active={}
    filled=[]
    for t,priority,s,label,x,v,size in sorted(events,key=lambda e:e[:4]):
        if active.get(s,-1)>t:
            continue
        if len(active)>=cap:
            active={k:end for k,end in active.items() if end>t}
            if len(active)>=cap:
                continue
        active[s]=x
        filled.append((x,v,size,t,label))
    return sorted(filled,key=lambda f:f[0])


def stats(filled,begin,days):
    subset=[f for f in filled if begin<f[0]<=begin+days*DAY]
    data=summary([r[:4] for r in subset],begin,days*24)
    hourly=np.zeros(24*days)
    for x,v,m,_,_ in subset:
        hourly[(x-1-begin)//60]+=v-.05*m
    data['positiveStressHours']=int((hourly>0).sum())
    data['supplement']=sum(r[4]!='base' for r in subset)
    return data


def filtered(events,cut):
    # Independent non-overlapping shadow entries per exact symbol/config.
    # This is an extra source screen, never a substitute for Executed Core.
    states={}
    for event in sorted(events,key=lambda e:e[:4]):
        t,_,symbol,label,x,v,_=event
        key=symbol,label
        closed,gain,loss,pending=states.get(key,(0,0.,0.,None))
        if pending:
            if pending[0]>=t:
                continue
            closed+=1
            gain+=max(0,pending[1])
            loss+=max(0,-pending[1])
        states[key]=closed,gain,loss,(x,v)
        if t>=cut and closed>=20 and gain>loss and gain>=1.05*loss:
            yield event


def scan(folder,source):
    start,bars=paths(folder)
    cut,orders=panel(source)
    if start+CUT!=cut:
        raise ValueError('wrong comparison panel')
    lanes={}
    for window in (5,15,60):
        for symbol,t,r,shock in triggers(bars,window):
            for sign in (-1,1):
                for strong in (False,True):
                    q=t[(r*sign>=.006)&(shock==strong)]
                    if not len(q):
                        continue
                    idx=q[np.r_[True,np.diff(q)>5]]
                    for direction in (-1,1):
                        for step in (5,8,11):
                            label=f'{window}/{sign}/{int(strong)}/{direction}/{step}'
                            tp=step*.001
                            events=exits(bars[symbol],idx,sign*direction,tp,tp*1.5)
                            lanes.setdefault(label,[]).extend((start+j,1,symbol,label,start+x,v,1.) for j,x,v in events)
    ranked=[]
    for label,events in lanes.items():
        fills=take([r for r in events if r[0]<cut],4)
        folds=[stats(fills,start+i*14*DAY,14) for i in range(3)]
        if min(f['orders'] for f in folds)<30 or any(f['stressPF'] is None for f in folds):
            continue
        ranked.append((min(f['stressPF'] for f in folds),label,folds))
    ranked.sort(reverse=True)
    if not ranked:
        raise ValueError('insufficient training orders')
    screened=[e for _,label,_ in ranked[:6] for e in filtered(lanes[label],cut)]
    test={}
    for name in ['Axis+Block','Relate']:
        base=[(t,0,s,'base',x,v,m) for t,x,v,m,_,_,s in orders[name]]
        test[name]={}
        for n in (0,1,3,6,"screened","low"):
            add=screened if n in ("screened","low") else [r for _,label,_ in ranked[:n] for r in lanes[label] if r[0]>=cut]
            if n=="low":
                add=[(t,p,s,k,x,v*.05,m*.05) for t,p,s,k,x,v,m in add]
            fills=take(base+add,4)
            test[name][n]=dict(total=stats(fills,cut,42),
                weeks=[stats(fills,cut+i*7*DAY,7) for i in range(6)])
    return dict(markets=len(bars),tested=len(lanes),eligible=len(ranked),
                passing=sum(pf>1 for pf,_,_ in ranked),top=ranked[:6],test=test)


if __name__=='__main__':
    print(json.dumps(scan(*sys.argv[1:]),indent=2))
