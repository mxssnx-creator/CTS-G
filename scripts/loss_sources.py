"""Explore closed-bar sources separately per target and losing parent scenario."""
import json,sys
import numpy as np
from loss_signal_study import paths,panel,loss_mask,resolve,book,metrics,CUT,DAY,SPAN


def sources(bars):
    o,h,l,c,v=[np.asarray([a[:,k] for a in bars.values()]) for k in range(1,6)]
    def past(x,n):
        z=np.cumsum(x,axis=1)
        return (z-np.roll(z,n,axis=1))/n
    ret=c/np.roll(c,1,1)-1
    for n in (8,32):
        vol=np.maximum(past(v,n),1e-10)
        vwap=past(c*v,n)/vol
        drift=c/np.roll(c,n,1)-1
        efficiency=drift/np.maximum(past(abs(ret),n)*n,1e-10)
        pressure=past(v*(2*c-h-l)/np.maximum(h-l,c*1e-9),n)/vol
        leader=np.median(drift,axis=0)
        for d in (-1,1):
            rules={
                'vwapReclaim':(d*(c-vwap)>0)&(d*np.roll(c-vwap,1,1)<0)&(v>vol*1.5),
                'moneyFlowDivergence':(d*pressure>.25)&(d*drift<-.001),
                'efficientPullback':(d*efficiency>.4)&(d*ret<0)&(d*(c-o)<0),
                'marketLag':(d*leader>.001)&(d*drift<0)&(d*ret>0),
                'pressureBreak':(d*pressure>.2)&(d*efficiency>.2)&(v>vol*2)}
            for name,valid in rules.items():
                score=np.where(valid,abs(drift-leader)+abs(ret),0.)
                sym=score.argmax(0)
                t=np.flatnonzero(score.max(0)>.001)
                t=t[(t>80)&(t+1<SPAN)]
                yield [name,n,d],t+1,sym[t]


def run(folder,early,late):
    start,bars=paths(folder)
    a,train=panel(early)
    b,test=panel(late)
    if a!=start or b!=start+CUT:
        raise ValueError('misaligned dates')
    parents=('Axis+Block','Relate')
    masks={k:np.r_[loss_mask(train[k],a),loss_mask(test[k],b)] for k in parents}
    either=masks[parents[0]]|masks[parents[1]]
    price=np.stack([x[:,1:5] for x in bars.values()])
    top={k:{} for k in parents}
    for spec,t,s in sources(bars):
        for hold,ratio in ((10,.75),(30,1.25),(60,1.)):
            valid=either[t] & (t+hold<=SPAN) & ((t+hold<=CUT)|(t>=CUT))
            e,y=t[valid],s[valid]
            for step in range(1,33):
                x,v=resolve(price,e,y,spec[2],hold,(step+1)*.001,ratio)
                for k in parents:
                    use=masks[k][e] & (e<CUT)
                    rows=book(e[use],x[use],y[use],v[use])
                    folds=[metrics([z for z in rows if j*14*DAY<z[1]<=(j+1)*14*DAY],j*14*DAY,14) for j in range(3)]
                    score=(min(f['n'] for f in folds)>=20,min(f['stress'] or 0 for f in folds),sum(f['net'] for f in folds))
                    if step in top[k] and score<=top[k][step]['score']:
                        continue
                    use=masks[k][e] & (e>=CUT)
                    later=book(e[use],x[use],y[use],v[use])
                    top[k][step]=dict(source=spec,hold=hold,sl=ratio,score=score,folds=folds,later=metrics(later,CUT,42),
                        eligible=score[0] and score[1]>1)
    return top


if __name__=='__main__':
    print(json.dumps(run(*sys.argv[1:]),indent=1))
