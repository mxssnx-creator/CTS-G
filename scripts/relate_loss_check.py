"""Offline sizing diagnostic on scheduled, non-overlapping momentum parents.
These are unqualified probes, never Core evidence. Last 21 days scored.
"""
import io, json, sys, zipfile
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server/pulse'))
from relate_engine import clean_configs, loss_decision

def figures(rows):
    a=np.asarray(rows)
    t=a[:,0].astype(int)
    pnl=a[:,1]*a[:,2]
    h=np.bincount(t//60,pnl)
    curve=np.cumsum(np.bincount(t,pnl))
    return dict(orders=len(rows),raised=int(sum(a[:,2]>1)),pf=float(pnl[pnl>0].sum()/-pnl[pnl<0].sum()),
                net_pp=float(pnl.sum()*100),dd_pp=float((np.maximum.accumulate(curve)-curve).max()*100),
                positive=int(sum(h>0)),negative=int(sum(h<0)))

def check(path):
    results={}
    with zipfile.ZipFile(path) as z:
        for name in sorted(z.namelist()):
            if not name.endswith('.npz'): continue
            with np.load(io.BytesIO(z.read(name))) as d:
                a=d['a'];t=d['t']
            assert len(a)==64800 and np.all(np.diff(t)==60000) and np.all(np.isfinite(a))
            # Prior 30m momentum, entry at next open, 29m hold and 1m gap.
            ix=np.arange(4320,len(a),30)
            side=np.where(a[ix-1,3]>=a[ix-30,0],1,-1)
            px=a[ix,0,None]
            candles=a[ix[:,None]+np.arange(29)]
            hi,lo=[(candles[:,:,i]/px-1)*side[:,None] for i in (1,2)]
            for step in (1,4,12):
                fee=.0011
                tp=fee+.001*step
                sl=fee+max(.001,.00075*step)
                stop=np.minimum(hi,lo)<=-sl
                target=np.maximum(hi,lo)>=tp
                hit=stop|target
                j=np.where(hit.any(1),hit.argmax(1),28)
                k=np.arange(len(ix))
                net=np.where(stop[k,j],-sl,np.where(target[k,j],tp,(candles[:,-1,3]/px[:,0]-1)*side))-fee
                cases=results.setdefault(step,{'base':[]})
                for sign in (-1,1):
                    sample=np.flatnonzero(side==sign)
                    closes=ix[sample]+j[sample]
                    vals=net[sample]
                    run=0
                    rows=[]
                    for x,v in zip(closes,vals):
                        rows.append([int(x),float(v),1.,run if run<=5 else 0])
                        run=run+1 if v<0 else 0
                    scored=[i for i in range(len(rows)) if ix[sample[i]]>=34560]
                    cases['base'].extend((rows[i][0],rows[i][1],1.) for i in scored)
                    for n in (200,400):
                        for skip in (0,1,2):
                            c=clean_configs([dict(autoLoss=True,trigger='loss',sources=['config'],maxLossRun=5,
                                minTrades=n,lastN=n,active=skip,steps=5,maxSlRatio=1.25,ratio=.4,maxStack=2)])[0]
                            out=cases.setdefault(f'N{n} skip{skip}',[])
                            for i in scored:
                                extra=0.
                                if i>=n and rows[i][3]>skip:
                                    _,extra,_=loss_decision(rows[i-n:i],c,sl,tp,True,1.,2.)
                                out.append((rows[i][0],rows[i][1],1.+extra))
    return {'symbols':len([x for x in z.namelist() if x.endswith('.npz')]),'clock':'1m','holdoutDays':21,
            'steps':{step:{name:figures(data) for name,data in cases.items()} for step,cases in results.items()}}
if __name__=='__main__':
    print(json.dumps(check(sys.argv[1]),indent=2))
