"""Fixed ten-second signal clock, delayed first-print execution and position caps."""
from collections import defaultdict
from datetime import datetime, timezone
from itertools import product
import json
from pathlib import Path
import sys
import numpy as np
from tick_stress import entries, runs, metrics

HOLD = 300_000
LAGS = (1,10,60)
TARGETS = (.002,.003,.004,.005)
TP_LEVELS = np.array(TARGETS)-1e-14
SL_LEVELS = np.array(TARGETS)*1.5-1e-14


def proposals(data, symbol, day_end):
    t = data[:,1].astype(np.int64)
    p,q = data[:,2:].T
    times,directions = entries(t,p,q,10_000,signal_clock=True)
    output = defaultdict(list)
    for signal,direction in zip(times,directions):
        if signal+max(LAGS)*1000+HOLD+10_000>=day_end:
            continue
        for lag in LAGS:
            i = t.searchsorted(signal+lag*1000)
            if i>=len(t) or t[i]>=signal+lag*1000+10_000:
                continue
            end = t.searchsorted(t[i]+HOLD)
            for orientation in (1,-1):
                move = direction*orientation*(p[i:end+1]/p[i]-1)
                high = np.maximum.accumulate(move)
                low = np.maximum.accumulate(-move)
                hits = np.minimum(high.searchsorted(TP_LEVELS), low.searchsorted(SL_LEVELS))
                for step,(tp,hit) in enumerate(zip(TARGETS,hits),1):
                    if hit<len(move):
                        stamp = t[i+hit]
                        block = p[max(i,t.searchsorted(stamp)):t.searchsorted(stamp,'right')]
                        worst = (direction*orientation*(block/p[i]-1)).min()
                        stopped = worst<=-tp*1.5+1e-14
                        value,reason = (worst,'sl') if stopped else (tp,'tp')
                    elif end<len(t):
                        stamp,value,reason = t[end],move[-1],'time'
                    else:
                        stamp,value,reason = day_end,0.,'unresolved'
                    output[step,lag,orientation].append((int(t[i]),symbol,int(stamp),float(value-.001),reason))
    return output


def portfolio(rows):
    busy = {}
    selected = []
    for t,s,x,v,reason in sorted(rows,key=lambda r:r[:2]):
        busy = {k:end for k,end in busy.items() if end>=t}
        if s in busy or len(busy)>=4:
            continue
        busy[s] = x
        selected.append(None if reason=='unresolved' else (x,v,reason))
    result = metrics(selected)
    result['stressPF'] = metrics([(x,v-.0005,reason) for x,v,reason in filter(None,selected)])['pf']
    # Combine simultaneous settlements for drawdown, independently of symbol order.
    grouped = defaultdict(float)
    for x,v,_ in filter(None,selected):
        grouped[x]+=v
    equity = np.r_[0,np.cumsum([grouped[x] for x in sorted(grouped)])]
    result['dd'] = float(max(np.maximum.accumulate(equity)-equity))
    return result


def day(folder):
    files = sorted(Path(folder).glob('*.zip'))
    if len(files)!=10:
        raise ValueError('Expected ten verified archives')
    date = files[0].stem.split('aggTrades-')[1]
    begin = int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp()*1000)
    end = begin+86400000
    events = defaultdict(list)
    count = segments = 0
    for path in files:
        print(path.name,file=sys.stderr,flush=True)
        for data in runs(path):
            if data[0,1]<begin or data[-1,1]>=end:
                raise ValueError('Wrong trading day')
            count+=len(data)
            segments+=1
            if len(data)<28:
                continue
            for key,rows in proposals(data,path.name.split('-')[0],end).items():
                events[key].extend(rows)
    return dict(date=date,prints=count,segments=segments,
                results={f'{step}/{lag}/{sign}':portfolio(events[step,lag,sign])
                         for step,lag,sign in product(range(1,5),LAGS,(1,-1))})


def compare(days):
    dates = [d['date'] for d in days]
    if len(days)!=3 or dates!=sorted(set(dates)):
        raise ValueError('Expected three distinct days in chronological order')
    selected = {}
    for step in range(1,5):
        def score(key):
            rows = [d['results'][key] for d in days[:2]]
            return (min(r['stressPF'] or 0 for r in rows),
                    min(r['positive'] for r in rows),min(r['n'] for r in rows))
        key = max((k for k in days[0]['results'] if k.startswith(f'{step}/')),key=score)
        selected[key] = all((r['stressPF'] or 0)>1 and r['n']>=20 and
                            r['positive']==24 and not r['unresolved']
                            for r in (day['results'][key] for day in days))
    return dict(days=days,selectedMeetsHourlyTarget=selected)


if __name__=='__main__':
    days = [day(folder) for folder in sys.argv[1:]]
    print(json.dumps(days[0] if len(days)==1 else compare(days),indent=2))
