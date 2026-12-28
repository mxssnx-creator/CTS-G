"""Sensitivity on the same 30-minute momentum probes as relate_loss_check.
One independent training history per symbol, direction and step. No Core claims.
"""
import io, json, sys, zipfile
import numpy as np
from relate_loss_check import figures
from auto_set_pf import RollingFloors, adjusted_floor

def check(path):
    factors=(.95,.98,1.,1.02,1.05)
    out={}
    learned={}
    with zipfile.ZipFile(path) as z:
        for name in sorted(z.namelist()):
            if not name.endswith('.npz'): continue
            with np.load(io.BytesIO(z.read(name))) as d:
                a=d['a'];t=d['t']//1000
            assert len(a)==64800 and np.all(np.diff(t)==60)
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
                cases=out.setdefault(step,{f:[] for f in factors})
                learned.setdefault(step,0)
                for sign in (-1,1):
                    sample=np.flatnonzero(side==sign)
                    closes=ix[sample]+j[sample]
                    vals=net[sample]
                    model=RollingFloors(t[closes]+60,t[ix[sample]],vals,10,20,1.12,
                                        tuple(x/100 for x in range(102,128)),.05,0)
                    gain=np.r_[0,np.cumsum(np.maximum(vals,0))]
                    loss=np.r_[0,np.cumsum(np.maximum(-vals,0))]
                    for i in range(max(10,int(np.searchsorted(ix[sample],34560))),len(sample)):
                        g=gain[i]-gain[i-10];l=loss[i]-loss[i-10]
                        if g<1.02*l: continue
                        fit=model.learned(t[ix[sample[i]]])
                        learned[step]+=int(fit is not None)
                        for f in factors:
                            floor=1.12 if fit is None else adjusted_floor(fit,f,1.02,1.27)
                            if g>=floor*l:
                                cases[f].append((closes[i],vals[i],1.))
    return dict(learned=learned,results={s:{f:figures(data) for f,data in cases.items()} for s,cases in out.items()})

if __name__=='__main__':
    print(json.dumps(check(sys.argv[1]),indent=2))
