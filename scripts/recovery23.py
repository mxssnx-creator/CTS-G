"""Chronological sizing sensitivity on fixed executed parents, without live defaults."""
import heapq
import itertools
import json
from pathlib import Path
import sys
from hourly_lane_audit import panel, summary


def size(rows, last_n, weak, strong, skip):
    history, pending, result = {}, [], []
    for i, (entry, close, net, mult, profile, step, symbol) in enumerate(sorted(rows, key=lambda x:x[0])):
        while pending and pending[0][0] < entry:
            _, _, key, unit = heapq.heappop(pending)
            bucket = history.setdefault(key, [])
            bucket.append(unit)
            del bucket[:-last_n]
        key = profile, step
        values = history.get(key, [])
        factor = 1.
        if len(values) == last_n:
            loss = -sum(v for v in values if v < 0)
            gain = sum(v for v in values if v > 0)
            run = 0
            for v in reversed(values):
                if v >= 0:
                    break
                run += 1
            if gain <= loss or run >= 3:
                factor = weak
            elif gain > 1.2*loss and run == skip:
                factor = strong
        heapq.heappush(pending,(close,i,key,net/mult))
        result.append((close, net*factor, mult*factor, entry))
    return result


def compare(first, second):
    a, left = panel(first)
    b, right = panel(second)
    if a+1008*60 != b or (Path(first)/'selected.json').read_bytes() != (Path(second)/'selected.json').read_bytes():
        raise ValueError('Require adjacent panels and matching source selections')
    report = {}
    for strategy in sorted(right):
        if strategy in left:
            rows = left[strategy] + right[strategy]
            start_train, split, hours = a, b, 1008
        else:
            split = b + 504*60
            rows = [r for r in right[strategy] if r[1] <= split or r[0] >= split]
            start_train, hours = b, 504
        def period(cfg, start):
            return summary([r for r in size(rows,*cfg) if start < r[0] <= start+hours*60],start,hours)
        base = (20,1,1,0)
        ref = period(base,start_train)
        def improves(x,y):
            return (x['orders']==y['orders'] and x['pf']>=max(1.,y['pf']) and x['stressPF']>=y['stressPF']
                    and x['dd']<=y['dd'] and x['net']>=y['net'] and x['positive']>=y['positive']
                    and x['negative']<=y['negative'])
        options = list(itertools.product((20,40,80,120),(.5,.75,1.),(1.,1.05,1.1,1.2),(0,1,2)))
        train = [(cfg,period(cfg,start_train)) for cfg in options]
        cfg, best = max(train,key=lambda pair:(improves(pair[1],ref),pair[1]['stressPF'],pair[1]['pf'],-pair[1]['dd']))
        later = period(cfg,split)
        control = period(base,split)
        report[strategy] = dict(hoursPerPeriod=hours, config=cfg, trials=len(train), earlier=ref, earlierSized=best,
                                later=control, laterSized=later,
                                passed=improves(best,ref) and improves(later,control) and min(best['stressPF'],later['stressPF'])>1)
    return report


if __name__ == '__main__':
    Path(sys.argv[3]).write_text(json.dumps(compare(*sys.argv[1:3]),indent=2)+'\n')
