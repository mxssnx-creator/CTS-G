"""Forecast loss risk for the next hour, using an unchanged paper portfolio."""
import json
import sys
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from weekly_admission import WEEK, verify, periods
from remaining_target import candidates, improves
from residual_hour_probe import paths, CUT
from rolling_target import select




def inputs(rows, close, origin, interval=60):
    # Exclude settlements and bars ending exactly at the decision boundary.
    t = np.arange(0,close.shape[1],interval)
    hours = t/60
    end = rows[:,5].astype(int)
    value = rows[:,6]*100
    fields = []
    for period in (24,168):
        angle = 2*np.pi*(hours+origin//60)/period
        fields.extend([np.cos(angle),np.sin(angle)])
    for length in (60,240,1440):
        ret = close[:,np.maximum(0,t-2)]/close[:,np.maximum(0,t-2-length)]-1
        fields.extend([np.median(ret,axis=0),np.std(ret,axis=0),
                       (ret>0).mean(axis=0),np.abs(ret).mean(axis=0)])
        for weights in (np.ones(len(rows)),value,np.abs(value),(value<0).astype(float)):
            sums = np.r_[0,np.bincount(end,weights,minlength=close.shape[1]+1).cumsum()]
            fields.append(sums[t]-sums[np.maximum(0,t-length)])
    settled = np.r_[0,np.bincount(end,value,minlength=close.shape[1]+1).cumsum()]
    target = settled[np.minimum(t+60,close.shape[1])+1]-settled[t+1]
    return np.column_stack(fields),target


def forecasts(x,y,interval=60):
    steps = 60//interval
    week = WEEK//interval
    result = np.full((2,len(y)),np.nan)
    for h in range(2*week,len(y),week):
        # Exclude the last hour whose final settlement coincides with refitting.
        prior = np.arange(max(25*steps,h-6*week),h-steps)
        prior = prior[y[prior]!=0]
        models = [make_pipeline(StandardScaler(),LogisticRegression(C=.05)),
                  HistGradientBoostingClassifier(max_iter=30,max_leaf_nodes=5,
                    min_samples_leaf=30,l2_regularization=10,early_stopping=False,random_state=42)]
        for idx,model in enumerate(models):
            model.fit(x[prior],y[prior]<0)
            result[idx,h:h+week] = model.predict_proba(x[h:h+week])[:,1]
    return result


def study(origin,events,bars,interval=60):
    if interval not in (15,60):
        raise ValueError("Expected 15 or 60 minutes")
    if origin%60:
        raise ValueError('Expected UTC hour boundary')
    verify(events,bars)
    paper = select(events,np.zeros(len(events)))
    x,y = inputs(paper,bars[:,:,4],origin,interval)
    scores = forecasts(x,y,interval)
    base = periods(paper,origin,2*WEEK,CUT)['total']
    ref = periods(paper,origin,CUT,2*CUT)
    variants = []
    for name,p in zip(('logistic','trees','average'),[*scores,scores.mean(axis=0)]):
        for threshold in (.5,.55,.575,.6,.625,.65,.675,.7,.75):
            # Replay capacity from scratch. Open positions keep their original exits.
            risk = p[events[:,0].astype(int)//interval]
            keep = ~np.isfinite(risk) | (risk<threshold)
            trades = select(events[keep],np.zeros(keep.sum()))
            fit = periods(trades,origin,2*WEEK,CUT)['total']
            variants.append((improves(fit,base),fit['orders']>=.9*base['orders'],
                             fit['positive']-fit['negative'],fit['stressPF'],name,threshold,fit,trades,p))
    ok,_,_,_,name,threshold,train,chosen,p = max(variants,key=lambda v:v[:6])
    clock = np.arange(len(y))*interval
    active = (clock>=CUT)&(clock+60<=2*CUT)&(y!=0)
    flagged = active&(p>=threshold)
    return dict(interval=interval,activeWindows=int(active.sum()),model=name,threshold=threshold,eligible=sum(v[0] for v in variants),
                tested=len(variants),activeAUC=roc_auc_score(y[active]<0,p[active]),
                flaggedLoss=int(sum(flagged&(y<0))),flaggedWin=int(sum(flagged&(y>0))),
                trainingReference=base,training=train,reference=ref,
                comparison=periods(chosen,origin,CUT,2*CUT),
                grid=[dict(model=m,threshold=t,metrics=f) for *_,m,t,f,_,_ in variants])


if __name__=='__main__':
    origin,markets = paths(sys.argv[1])
    start,events = candidates(sys.argv[1])
    if start!=origin:
        raise ValueError('Wrong start')
    bars = np.stack(list(markets.values()))
    print(json.dumps([study(origin,events,bars,i) for i in (60,15)],indent=2))
