"""Measure repeated paper signals across simultaneous TP targets."""
import json
import sys
import numpy as np
from open_carry_study import run, CUT
from rolling_target import measure, select
from remaining_target import improves

NAMES = ('signal','base','main','real','exec')


def collect(folder):
    data = {key:[] for key in NAMES}
    def record(side,step,stages):
        for key,rows in zip(NAMES,stages,strict=True):
            data[key].extend((r.admitted,r.symbol,step,side,r.start,r.end,r.net) for r in rows)
    origin = run(folder,collect_stages=record)
    return origin,{key:np.asarray(rows) for key,rows in data.items()}


def signals(rows):
    # Sort by original signal, then earliest admission, then smallest TP.
    t,s,n,d,start = rows.T[:5]
    order = np.lexsort((n,t,d,s,start))
    ranked = rows[order]
    first = np.r_[True,np.any(np.diff(ranked[:,[4,1,3]],axis=0)!=0,axis=1)]
    # Only peers actually visible at this admission time may vote.
    batch = first.copy()
    batch[1:] |= np.diff(ranked[:,0])!=0
    sizes = np.diff(np.r_[np.flatnonzero(batch),len(rows)])
    votes = np.empty(len(rows),int)
    votes[order] = np.repeat(sizes,sizes)
    group = np.flatnonzero(first)
    weights = np.empty(len(rows))
    count = np.diff(np.r_[group,len(rows)])
    weights[order] = np.repeat(1/count,count)
    return ranked[first],votes,weights


def pf(rows,weights=1.):
    net = rows[:,6]*weights
    loss = -net[net<0].sum()
    return round(float(net[net>0].sum()/loss),4) if loss else None


def audit(rows,origin,begin):
    sample = rows[(rows[:,0]>=begin)&(rows[:,0]<begin+CUT)]
    unique,votes,weights = signals(sample)
    book = select(sample,np.zeros(len(sample)))
    sets = np.unique(sample[:,[2,3]],axis=0)
    return dict(sets=len(sets),memberships=len(sample),membershipPF=pf(sample),
                equalSignalPF=pf(sample,weights),uniqueSignals=len(unique),firstPF=pf(unique),sameMinutePeers=int(sum(votes>1)),
                delayed=int(sum(sample[:,0]>sample[:,4])),book=measure(book,origin,begin))


def screen(rows,origin):
    _,votes,_ = signals(rows)
    base = select(rows,np.zeros(len(rows)))
    ref = measure(base,origin,0)
    scores = []
    for minimum in (1,2,3,4,6,8,12,16):
        for maximum in (32,16,8,4,2,1):
            if maximum<minimum:
                continue
            for priority in ('small','large','middle'):
                if (minimum,maximum,priority)==(1,32,'small'):
                    continue
                mask = (votes>=minimum)&(votes<=maximum)
                sample = rows[mask]
                n = sample[:,2]
                rank = {'small':-n,'large':n,'middle':-abs(n-16)}[priority]
                chosen = select(sample,rank)
                train = measure(chosen,origin,0)
                if not train['orders'] or not train['pf']:
                    continue
                scores.append((improves(train,ref),train['orders']>=.9*ref['orders'],
                               train['positive']-train['negative'],train['stressPF'] or 0,
                               (minimum,maximum,priority),train,chosen))
    passed,active,_,_,key,train,chosen = max(scores,key=lambda a:a[:5])
    return dict(tested=len(scores),eligible=sum(a[0] for a in scores),rule=key,training=train,
                later=measure(chosen,origin,CUT),grid=[dict(rule=a[4],training=a[5]) for a in scores])


def study(origin,data):
    result = {}
    for key in NAMES:
        rows = data[key]
        if len(np.unique(rows[:,[1,2,3,4]],axis=0))!=len(rows):
            raise ValueError(f'Duplicate within one TP and direction at {key}')
        result[key] = dict(first=audit(rows,origin,0),later=audit(rows,origin,CUT))
    result['screen'] = screen(data['exec'],origin)
    return result


if __name__=='__main__':
    print(json.dumps(study(*collect(sys.argv[1])),indent=2))
