"""Simulated hourly outcomes. Never calls a venue or changes the parent tape."""
from collections import defaultdict
import heapq
import math


def buckets(rows, start, hours, factor, bps):
    """Rows are sorted (entry second, exit second, weighted net percent, exposure)."""
    if not (0 < factor <= 1 and math.isfinite(bps) and bps >= 0 and hours > 0 and start%3600 == 0):
        raise ValueError('bad guard parameters')
    hourly=[0.]*hours
    pending=[]
    gain=loss=equity=peak=dd=exposure=0.
    reduced=0
    prev=start
    def settle(before):
        nonlocal equity,peak,dd
        while pending and pending[0][0]<before:
            stamp=pending[0][0]
            vals=[]
            while pending and pending[0][0]==stamp:
                vals.append(heapq.heappop(pending)[1])
            delta=math.fsum(vals)
            hourly[math.ceil((stamp-start)/3600)-1]+=delta
            equity+=delta
            peak=max(peak,equity)
            dd=max(dd,peak-equity)
    for entry,exit_time,net,vol in rows:
        if not (prev<=entry<exit_time<=start+hours*3600 and math.isfinite(net)
                and math.isfinite(vol) and vol>0):
            raise ValueError('invalid closed parent')
        prev=entry
        settle(entry)
        h=int((entry-start)//3600)
        scale=factor if entry%3600>=2700 and hourly[h]>.5 else 1.
        reduced+=scale<1
        exposure+=vol*scale
        value=(net-bps*.01*vol)*scale
        gain+=max(0.,value)
        loss+=max(0.,-value)
        heapq.heappush(pending,(exit_time,value))
    settle(math.inf)
    return hourly,dict(orders=len(rows),reduced=reduced,exposure=round(exposure,6),
                       positive=sum(x>0 for x in hourly),negative=sum(x<0 for x in hourly),
                       zero=sum(x==0 for x in hourly),net=round(equity,6),dd=round(dd,6),
                       pf=round(gain/loss,6) if loss else None)


def compare(rows,start,hours,costs=(0,5),factors=(.25,),detail=False):
    ordered=sorted(rows,key=lambda a:a[0])
    report=[]
    for bps in costs:
        raw,base=buckets(ordered,start,hours,1,bps)
        for factor in factors:
            adjusted,guard=buckets(ordered,start,hours,factor,bps)
            changes=defaultdict(int)
            changed=[]
            for h,(a,b) in enumerate(zip(raw,adjusted)):
                left='win' if a>0 else 'loss' if a<0 else 'flat'
                right='win' if b>0 else 'loss' if b<0 else 'flat'
                if left!=right:
                    changes[left+'To'+right.title()]+=1
                    if detail:
                        changed.append([int(start+h*3600),round(a,6),round(b,6)])
            r=dict(extraBps=bps,factor=factor,baseline=base,guard=guard,transitions=dict(changes))
            if detail:
                r['changedHours']=changed
            report.append(r)
    return report


def native(trades,run_hours):
    first=run_hours[0]
    if any(h!=first+i*3600 for i,h in enumerate(run_hours)):
        raise ValueError('incomplete hourly grid')
    end=first+len(run_hours)*3600
    rows=[]
    for r in trades:
        if r.get('open_at_end') or not first<=r['t_in']<end or r['t']>end:
            continue
        v=r.get('vol',1.)
        if v==0:
            continue
        rows.append((r['t_in'],r['t'],100*r['net']*v,v))
    return dict(scope='Simulated positive-size parents entered and settled within this panel. '
                'At minute 45–59 reduce new size to 25% when previously settled hourly net exceeds '
                '0.5% of reference notional. Entry and exit times fixed. No exchange minimums or portfolio feedback.',
                excluded=len(trades)-len(rows),scenarios=compare(rows,first,len(run_hours),detail=True))


if __name__=='__main__':
    import sys,json
    from hourly_lane_audit import panel
    result=[]
    for folder in sys.argv[1:]:
        start,books=panel(folder)
        result.append(dict(startUTC=start*60,strategies={
            name:compare([(t*60,x*60,v,m) for t,x,v,m,*_ in orders],start*60,1008,
                         costs=(0,2,5,10),factors=(.05,.25,.5))
            for name,orders in sorted(books.items())}))
    print(json.dumps(result,indent=2))
