"""Chronological Real vs Exec evidence for a fixed activity lane per TP and side."""
import json
import sys
import numpy as np
from rolling_target import measure, select
from stage_overlap import collect, CUT


def evidence(history, candidates, window=None):
    """Bounded PF score (G-L)/(G+L) and sample size before each decision."""
    scores = np.zeros(len(candidates))
    sizes = np.zeros(len(candidates),dtype=int)
    for step,side in np.unique(candidates[:,2:4],axis=0):
        indices = np.flatnonzero((candidates[:,2]==step)&(candidates[:,3]==side))
        tape = history[(history[:,2]==step)&(history[:,3]==side)]
        tape = tape[np.argsort(tape[:,5],kind='stable')]
        end = np.searchsorted(tape[:,5],candidates[indices,0],side='left')
        begin = np.zeros_like(end) if window is None else np.maximum(end-window,0)
        sizes[indices] = end-begin
        net = tape[:,6]
        sums = np.r_[0.,net.cumsum()]
        gross = np.r_[0.,np.abs(net).cumsum()]
        scores[indices] = (sums[end]-sums[begin])/np.maximum(gross[end]-gross[begin],1e-14)
    return np.round(scores,12),sizes


def matched(rows,real,own,mask):
    """First eligible admission batch per original signal, before portfolio constraints."""
    t,s,n,d,start = rows.T[:5]
    batches = {}
    for i in np.lexsort((n,t)):
        if mask[i] and t[i]>=CUT:
            group = batches.setdefault((s[i],d[i],start[i]),[])
            if not group or t[i]==t[group[0]]:
                group.append(i)
    choices = [(max(group,key=real.__getitem__),max(group,key=own.__getitem__))
               for group in batches.values() if len(group)>1]
    different = [(r,e) for r,e in choices if r!=e]
    def delta(pairs):
        diff = np.array([rows[e,6]-rows[r,6] for r,e in pairs])
        return dict(n=len(diff),execBetter=int(sum(diff>1e-12)),realBetter=int(sum(diff< -1e-12)),
                    meanBp=float(diff.mean()*10000) if len(diff) else None)
    return dict(signals=len(batches),multiple=len(choices),different=delta(different),
                weeks=[delta([(r,e) for r,e in different if i<=t[r]<i+CUT//6])
                       for i in range(CUT,2*CUT,CUT//6)])


def compare(origin, data):
    rows = data['exec']
    real,nreal = evidence(data['real'],rows,5)
    own,nown = evidence(rows,rows)
    if np.any(nreal<5):
        raise ValueError('Missing Real history for Exec admission')
    all_rows = np.ones(len(rows),bool)
    supported = nown>=20
    # Compare both rankings on exactly the same eligible candidates.
    qualified = supported & (own>round(.05/2.05,12))
    rules = {
        'fixed': (all_rows,np.zeros(len(rows))),
        'real5': (all_rows,real),
        'supportFixed': (supported,np.zeros(len(rows))),
        'supportReal': (supported,real),
        'supportExec': (supported,own),
        'supportDifference': (supported,own-real),
        'pfFixed': (qualified,np.zeros(len(rows))),
        'pfReal': (qualified,real),
        'pfExec': (qualified,own),
        'pfDifference': (qualified,own-real),
    }
    out = {}
    for name,(mask,priority) in rules.items():
        chosen = select(rows[mask],priority[mask])
        out[name] = dict(first=measure(chosen,origin,0),later=measure(chosen,origin,CUT),
                         weeks=[measure(chosen,origin,i,CUT//6) for i in range(CUT,2*CUT,CUT//6)])
    # Non-overlapping eligibility buckets. Each portfolio gets independent capacity.
    groups = {}
    for name,mask in [('under20',~supported),('below',supported&~qualified),('above',qualified)]:
        late = rows[mask&(rows[:,0]>=CUT)]
        groups[name] = dict(candidates=len(late),sets=len(np.unique(late[:,2:4],axis=0)),
                            portfolio=measure(select(late,np.zeros(len(late))),origin,CUT))
    return dict(eligibility=groups,results=out,
                paired=dict(supported=matched(rows,real,own,supported),
                            qualified=matched(rows,real,own,qualified)))


if __name__=='__main__':
    print(json.dumps(compare(*collect(sys.argv[1])),indent=2))
