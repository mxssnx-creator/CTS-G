"""One causal supplementary probe in hours with no settlements yet."""
from pathlib import Path
import json
import sys
import numpy as np
from hour_guard import buckets
from hourly_lane_audit import panel
from residual_hour_probe import paths, CUT, SPAN
from loss_signal_study import resolve


def picks(close,volume,times,window,sign):
    # At minute t, the latest feature is the close of t-2. Exclude warmup.
    i=times-2
    if np.any(i<max(window,60)):
        raise ValueError('incomplete history')
    change=close[:,i]/close[:,i-window]-1
    relative=sign*(change-np.median(change,axis=0))
    symbol=relative.argmax(axis=0)
    k=np.arange(len(times))
    avg=np.mean([volume[symbol,i-j] for j in range(1,61)],axis=0)
    burst=volume[symbol,i]>2*avg
    # Compare latest two candles with the direction of the earlier move.
    turn=sign*(close[symbol,i]/close[symbol,i-2]-1)<0
    return symbol,relative[symbol,k],burst,turn


def signals(bars):
    names=list(bars)
    prices=np.stack([a[:,1:5] for a in bars.values()])
    volumes=np.stack([a[:,5] for a in bars.values()])
    for minute in (16,31,46):
        t=np.arange(4*60+minute,SPAN,60)
        for window in (15,60,240):
            for sign in (-1,1):
                symbol,edge,burst,turn=picks(prices[:,:,3],volumes,t,window,sign)
                for side in (-1,1):
                    for step in (6,12):
                        end,net=resolve(prices,t,symbol,side,60-minute,step*.001,1.5)
                        rows=[(int(a),int(b),float(v),1.,names[s]) for a,b,v,s in zip(t,end,net,symbol)]
                        for mode,mask in [('turn',turn),('burst',burst),('extension',~turn)]:
                            for threshold in (.006,.015):
                                ids=np.flatnonzero(mask&(edge>=threshold))
                                yield (minute,window,sign,side,step,mode,threshold),[rows[j] for j in ids]


def replay(base,probes,start,scale=.25,require_pf=False):
    """Four positions. A subsequent baseline event may be displaced, never anticipated."""
    stop=start+CUT
    active=[]
    kept=[]
    displaced=0
    additions=[]
    closed=set()
    last_hour=None
    # Every exact signal policy offers at most one probe per hour and closes
    # at or before its boundary. Earlier shadow returns are observable.
    stats={}
    events=[(r[0],0,r) for r in base]+[(r[0],1,r) for r in probes if r[0]<stop]
    for t,extra,row in sorted(events,key=lambda z:z[:2]):
        _,x,v,m,s=row
        hour=t//60
        if not t<x<=stop:
            raise ValueError('bad interval')
        if extra:
            if x>(hour+1)*60 or last_hour==hour:
                raise ValueError('overlapping or cross-hour probe')
            last_hour=hour
            n,g,l,last=stats.get(s,(0,0.,0.,[]))
            cost=.02*m if require_pf=="strict" else 0.
            stats[s]=(n+1,g+max(0,v-cost),l+max(0,cost-v),(last+[v-cost])[-10:])
            if require_pf=="strict" and (len(last)<10 or min(sum(last[:5]),sum(last[5:]))<=0):
                continue
            if require_pf and (n<20 or not g or g<1.05*l):
                continue
        if t<start:
            continue
        remaining=[]
        for exit_time,market in active:
            if exit_time<t:
                closed.add((exit_time-1)//60)
            else:
                remaining.append((exit_time,market))
        active=remaining
        if extra:
            if hour in closed or len(active)>=4 or any(market==s for _,market in active):
                continue
            v*=scale
            m*=scale
            additions.append((t,x,v,m,s))
        else:
            # Preserve the source export's tied-close convention for original orders.
            if sum(e>t for e,_ in active)>=4 or any(e>t and market==s for e,market in active):
                displaced+=1
                continue
        active.append((x,s))
        kept.append((t*60,x*60,v,m))
    return kept,additions,displaced


def measure(rows,start,bps):
    return buckets(rows,start*60,1008,.25,bps)


def rank(rows):
    # Require additional stand-alone net evidence in every calibration fortnight.
    out=[]
    for j in range(3):
        v=np.asarray([r[2]/r[3]-.05 for r in rows if j*CUT//3<=r[0]<(j+1)*CUT//3])
        if len(v)<20 or not np.any(v<0):
            return None
        out.append(float(v[v>0].sum()/-v[v<0].sum()))
    return out


def evaluate(base,probes,screen):
    original,_,d=replay(base,[],CUT)
    if d:
        raise ValueError('baseline not preserved')
    orders,extra,displaced=replay(base,probes,CUT,require_pf=screen)
    result=dict(added=len(extra),displaced=displaced)
    for cost in (0,5):
        h,ref=measure(original,CUT,cost)
        v,trial=measure(orders,CUT,cost)
        result[str(cost)]=dict(reference=ref,trial=trial,
            flatToWin=sum(x==0 and y>0 for x,y in zip(h,v)),
            flatToLoss=sum(x==0 and y<0 for x,y in zip(h,v)),
            winToLoss=sum(x>0>y for x,y in zip(h,v)),
            lossToWin=sum(x<0<y for x,y in zip(h,v)))
    return result


def study(folder,first,second):
    start,bars=paths(folder)
    a,early=panel(first)
    b,later=panel(second)
    if a!=start or b!=start+CUT or (Path(first)/'selected.json').read_bytes()!=(Path(second)/'selected.json').read_bytes():
        raise ValueError('invalid panel')
    def book(data,key):
        return [(t-start,x-start,v,m,s) for t,x,v,m,_,_,s in data[key]]
    report={}
    for key in ('Axis+Block','Relate'):
        reference=book(early,key)
        if replay(reference,[],0)[2]:
            raise ValueError('calibration baseline changed')
        report[key]=dict(tested=0,eligible=0,profitable=0)
    best={}
    for config,rows in signals(bars):
        train=[r for r in rows if r[0]<CUT]
        for key,r in report.items():
            r['tested']+=1
            _,extra,_=replay(book(early,key),train,0)
            folds=rank(extra)
            if folds is None:
                continue
            r['eligible']+=1
            r['profitable']+=min(folds)>1
            score=(min(folds),len(extra))
            if key not in best or score>best[key][0]:
                best[key]=score,config,folds,rows
    for key,(_,cfg,folds,rows) in best.items():
        base=book(later,key)
        report[key].update(rule=cfg,calibrationStressPF=folds,
            unrestricted=evaluate(base,rows,False),priorPF=evaluate(base,rows,True),strict=evaluate(base,rows,"strict"))
    return report


if __name__=='__main__':
    print(json.dumps(study(*sys.argv[1:]),indent=2))
