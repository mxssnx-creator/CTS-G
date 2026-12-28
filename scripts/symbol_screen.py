"""Chronological symbol selection for the isolated short TP-30 lane."""
import json
import sys
import numpy as np
from rolling_target import measure,select
from stage_overlap import collect
from check_age_book import check_selection
from admission_exits import CUT
from independent_minutes import WIDE


def pf(values,cost=0.):
    v=np.asarray(values,dtype=float)-cost
    loss=-v[v<0].sum()
    return float(v[v>0].sum()/loss) if loss else None


def train_symbols(periods, minimum=20):
    grouped={s:[] for s in range(27)}
    detail={s:[] for s in range(27)}
    for _,data in periods:
        rows=data['exec']
        rows=rows[(rows[:,2]==30)&(rows[:,3]==-1)]
        for symbol in range(27):
            part=select(rows[rows[:,1]==symbol],np.zeros(sum(rows[:,1]==symbol)))
            values=part[:,6] if len(part) else np.empty(0)
            grouped[symbol].extend(values.tolist())
            detail[symbol].append(dict(n=len(values),pf=pf(values),stressPF=pf(values,.0005)))
    ranked=[]
    for symbol,values in grouped.items():
        detail[symbol].append(dict(n=len(values),pf=pf(values),stressPF=pf(values,.0005)))
        if len(values)>=minimum:
            ranked.append((pf(values),len(values),symbol))
    ranked.sort(key=lambda x:(x[0] if x[0] is not None else -1,x[1],-x[2]),reverse=True)
    symbols = [s for _,_,s in ranked]
    return symbols,detail,ranked


def test_portfolio(origin,events,symbols):
    rows=events[(events[:,2]==30)&(events[:,3]==-1)&np.isin(events[:,1],symbols)]
    chosen=select(rows,np.zeros(len(rows)))
    check_selection(rows,chosen)
    return dict(symbols=len(symbols),eligible=len(rows),selected=measure(chosen,origin,0,2*CUT),
                byWeek=[measure(chosen,origin,t,CUT//6) for t in range(0,2*CUT,CUT//6)])


def study(training_folders,test_folder):
    periods=[collect(folder) for folder in training_folders]
    names,detail,ranked=train_symbols(periods)
    origin,data=collect(test_folder)
    all_symbols=list(range(27))
    rules={'all':all_symbols}
    for n in (3,5,8,12,16,20,24):
        rules[f'top{n}'] = names[:n]
    for threshold in (1.,1.05,1.1):
        rules[f'trainPF>{threshold:g}']=[s for score,count,s in ranked
                                         if score is not None and score>threshold]
    portfolios={key:test_portfolio(origin,data['exec'],symbols) for key,symbols in rules.items()}
    return dict(trainingPeriods=[str(x) for x in training_folders],testPeriod=str(test_folder),
                minimumTrainingOrders=20,symbols=WIDE,
                training=[dict(symbol=WIDE[s],n=n,pf=score,stressPF=detail[s][-1]['stressPF'],
                               periods=detail[s][:-1]) for score,n,s in ranked],
                test=portfolios)


if __name__=='__main__':
    print(json.dumps(study(sys.argv[1:3],sys.argv[3]),indent=2))
