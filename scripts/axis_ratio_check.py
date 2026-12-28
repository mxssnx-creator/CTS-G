"""Chronological Axis volume sensitivity. Profile and TP are proxies, never Core evidence."""
import heapq, json, sys
from pathlib import Path
from hourly_lane_audit import panel,summary
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server/pulse'))
from exec_core import axis_factor

def run(rows, high, symbol_scope=True):
    pending, histories, out = [], {}, []
    for i,(entry,close,net,mult,profile,step,symbol) in enumerate(sorted(rows)):
        while pending and pending[0][0]<entry:
            _,_,key,cash=heapq.heappop(pending)
            h=histories.setdefault(key,[0.,0.,[]])
            h[0]+=max(0.,cash)
            h[1]+=max(0.,-cash)
            h[2].append(cash)
            del h[2][:-20]
        key=(profile,step,symbol if symbol_scope else None)
        gain,loss,recent=histories.get(key,(0,0,[]))
        ratio=axis_factor(recent,gain>loss and gain>=loss*1.05,high)
        heapq.heappush(pending,(close,i,key,net*ratio))
        out.append((close,net*ratio,mult*ratio,entry,ratio))
    return out

if __name__=='__main__':
    start,book=panel(sys.argv[1])
    split=start+504*60
    report={}
    for name in ('Axis','Axis+Block'):
        rows=[r for r in book[name] if r[1]<=split or r[0]>=split]
        for exact in (True,False):
            group=report[name+(' symbol' if exact else ' pooled diagnostic')]={}
            for high in (1,1.05,1.1,1.2,1.3,1.4,1.5):
                data=run(rows,high,exact)
                group[high]=[]
                for t in (start,split):
                    period=[r for r in data if t<r[0]<=t+504*60]
                    group[high].append(dict(summary([r[:4] for r in period],t,504),
                                            raised=sum(r[4]>1 for r in period),reduced=sum(r[4]<1 for r in period)))
    print(json.dumps(report,indent=2))
