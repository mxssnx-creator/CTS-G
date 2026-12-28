"""Offline sequential StageHistory audit. Report settled outcomes, never qualifying PF as forward PF."""
from collections import defaultdict
from pathlib import Path
import json
import sys
import numpy as np
from loss_signal_study import resolve,paths,book,CUT,SPAN
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'/'pulse'))
import stage_grid as sg


def accepted(values,floor):
    return sum(max(v,0) for v in values)>0 and sum(max(v,0) for v in values)>=floor*sum(max(-v,0) for v in values)


def qualify(ids,values):
    end=[]
    core=[]
    for j,k in enumerate(ids):
        if j<8 or not accepted([values[i] for i in ids[j-8:j]],1.1):
            continue
        if len(end)>=20 and accepted([values[i] for i in end],1.05):
            core.append(k)
        end.append(k)
    return end,core


def panel(folder):
    _,bars=paths(folder)
    for symbol,a in bars.items():
        # Prior 20-bar money flow aligned with the last completed candle.
        o,h,l,c,v=a[:,1:].T
        z=v*(2*c-h-l)/np.where(h==l,1,h-l)
        sums=np.r_[0,np.cumsum(z)]
        vol=np.r_[0,np.cumsum(v)]
        idx=np.arange(21,SPAN-5)
        flow=sums[idx-1]-sums[idx-21]
        for side in (-1,1):
            e=idx[(side*flow>.12*(vol[idx-1]-vol[idx-21])) & (side*(c[idx-1]-o[idx-1])>0)]
            e=e[(e+5<=CUT)|(e>=CUT)]
            for step in (1,2,3,4):
                x,vv=resolve(a[None,:,1:5],e,np.zeros(len(e),dtype=int),side,5,.001*(step+1),1.5)
                rows=book(e,x,np.zeros(len(e),dtype=int),vv)
                yield (symbol,side,step),[(t,x,r/100) for t,x,_,r in rows]


class Stats:
    def __init__(self):
        self.hours=np.zeros((SPAN-CUT)//60)
        self.n=0
        self.g=self.l=0.
    def add(self,rows,ids):
        for i in ids:
            t,x,v=rows[i]
            if t<CUT:
                continue
            self.hours[(x-CUT-1)//60]+=v
            self.n+=1
            self.g+=max(v,0)
            self.l+=max(-v,0)
    def report(self):
        h=self.hours
        eq=np.r_[0,h.cumsum()]
        return dict(n=self.n,pf=self.g/self.l if self.l else None,net=self.g-self.l,
                    positive=int((h>0).sum()),negative=int((h<0).sum()),hourlyDD=max(np.maximum.accumulate(eq)-eq))


def audit(data):
    # Every trace is a distinct, positive, exact window path. No sibling mixing.
    options={s:dict(short=[0],last=[0]) for s in sg.STAGES}
    options['base']['long']=[10]
    options['exec']['short']=[0,5,10,15,20]
    grid=sg.StageGrid.from_settings(options)
    prefix=tuple(grid.windows(k,10)[0] for k in range(3))
    stats=defaultdict(lambda:defaultdict(Stats))
    support=defaultdict(lambda:dict(reached=0,full=0,passed=0,setsReached=0,setsFull=0,setsPassed=0,maxPrior=0))
    count=0
    for key,rows in data:
        if not rows:
            continue
        count+=1
        t,x,net=zip(*rows)
        if any(a>=b for a,b in zip(x,t[1:])):
            raise ValueError('overlapping set')
        for tactic in ('reference','cost2bp','halves','combined'):
            policy=sg.StageGrid.from_settings(dict(options,stress2bp=tactic in ('cost2bp','combined'),
                                                   mainHalves=tactic in ('halves','combined')))
            hist=sg.StageHistory(policy,x,t,net,10080,lambda _:1.05)
            parents=list(hist.related_tapes(prefix))
            for w in grid.windows(3,10):
                if w.short_mode!='positive' or (w.short and w.long):
                    continue
                label=tactic+'/'+('short'+str(w.short) if w.short else 'long10')
                result=stats[label]
                for stage,parent in zip(sg.STAGES,parents):
                    result[stage].add(rows,parent.ids)
                real=parents[-1]
                ids=hist.child(real,real.child_mask(w,3)).ids
                # Independent binary searches on the exact Real parent. Check
                # every positive terminal decision using sums of raw net.
                prior=np.asarray(real.times)
                candidates=[i for i in real.ids if t[i]>=CUT]
                windows=support[label]
                full=passed=0
                for i in candidates:
                    begin=prior.searchsorted(t[i]-10080)
                    end=prior.searchsorted(t[i])
                    windows['maxPrior']=max(windows['maxPrior'],int(end-begin))
                    if end-begin<w.need:
                        continue
                    full+=1
                    values=real.values[end-w.need:end]
                    if accepted(values,1.05) and (not policy.stress_2bp or accepted([v-.0002 for v in values],1.05)):
                        passed+=1
                if passed!=sum(t[i]>=CUT for i in ids):
                    raise AssertionError((key,label,passed,len(ids)))
                windows['reached']+=len(candidates)
                windows['full']+=full
                windows['passed']+=passed
                windows['setsReached']+=bool(candidates)
                windows['setsFull']+=full>0
                windows['setsPassed']+=passed>0
                result['exec'].add(rows,ids)
                end,core=qualify(ids,net)
                result['end'].add(rows,end)
                result['core'].add(rows,core)
    return dict(sets=count,support=support,results={label:{k:v.report() for k,v in row.items()} for label,row in stats.items()})


if __name__=='__main__':
    print(json.dumps(audit(panel(sys.argv[1])),indent=2))
