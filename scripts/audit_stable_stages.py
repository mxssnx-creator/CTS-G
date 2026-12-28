"""Run with PYTHONPATH set to the chosen Stable branch's server/pulse.
Controlled diagnostic: native TP and hit_exit, identical outer gates, not a portfolio.
"""
import json
from pathlib import Path
import math
import sys
import numpy as np
from set_engine import step_tp_pct,hit_exit,STEP_MIN

class Stats:
    def __init__(self):
        self.g=self.l=self.n=self.dd=self.peak=0
        self.hours={}

    def add(self,r,t):
        self.g+=max(0,r)
        self.l+=max(0,-r)
        self.n+=1
        self.peak=max(self.peak,self.g-self.l)
        self.dd=max(self.dd,self.peak-(self.g-self.l))
        h=int(t//3600000)
        self.hours[h]=self.hours.get(h,0)+r

    def report(self):
        return dict(n=self.n,pf=self.g/self.l if self.l else None,
                    positive=sum(r>0 for r in self.hours.values()),negative=sum(r<0 for r in self.hours.values()))

def run(folder,step,fixed):
    cost=.0015
    tp=.0045 if fixed else step_tp_pct(step,cost*100)
    result={name:Stats() for name in ['gross','net','Base','Main','Real','Final','End','Core']}
    counts={}
    for name in ['BCH','BTC','ETH','XRP']:
        a=np.fromfile(Path(folder)/(name+'-USDT.bin'),'<f8').reshape(-1,6)
        assert np.all(np.diff(a[:,0])==60000) and len(a)==84*1440
        bars=a[:,1:].tolist()
        delta=a[15:,4]/a[1:-14,1]-1
        for direction in [-1,1]:
            windows=[[] for _ in range(5)]
            wins=losses=closed=0
            next_i=0
            for i in np.flatnonzero(direction*delta<=-.002)+16:
                if i<next_i or i+15>len(bars):
                    continue
                p=bars[i][0]
                for j in range(i,i+15):
                    reason,exit_price=hit_exit(direction,p,p*(1-direction*tp*1.5),p*(1+direction*tp),None,bars[j])
                    if reason:
                        break
                next_i=j+1
                gross=direction*(exit_price/p-1)
                r=gross-cost
                t=a[j,0]+59999
                measured=i>=56*1440
                if measured:
                    result['gross'].add(gross,t)
                    result['net'].add(r,t)
                for k,(label,n,floor) in enumerate([('Base',10,1.01),('Main',6,1.05),('Real',6,1.05),('Final',4,1.1),('End',8,1.1)]):
                    h=windows[k]
                    passed=len(h)==n and sum(max(0,x) for x in h)>=floor*sum(max(0,-x) for x in h) and sum(h)>0
                    h.append(r)
                    if len(h)>n:
                        h.pop(0)
                    if not passed:
                        break
                    if measured:
                        result[label].add(r,t)
                else:
                    if measured and closed>=20 and wins>losses and wins>=1.05*losses:
                        result['Core'].add(r,t)
                    closed+=1
                    wins+=max(r,0)
                    losses+=max(-r,0)
            counts[name+str(direction)]=closed
    return dict(tp=tp,step=None if fixed else step,closedPerLane=counts,stages={k:s.report() for k,s in result.items()})

if __name__=='__main__':
    print(json.dumps(dict(minStep=STEP_MIN,results=[run(sys.argv[1],s,False) for s in [3,4,5]]+[run(sys.argv[1],3,True)])))
