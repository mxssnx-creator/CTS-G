"""Independent event-clock replay of the X01 lane menu on a fixed paper fixture."""
import csv
import json
import math
from itertools import product
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'server/pulse'))
import stage_grid as sg


def windows(grid,depth,base):
    opt = grid.options[depth]
    longs = grid.longs if depth==0 else sorted({base if mode=='inherit' else 0 for mode in opt.long_modes})
    for n in longs:
        pairs = set(product(opt.shorts,opt.lasts))
        if opt.long_only:
            pairs.add((0,0))
        for s,l in sorted(pairs):
            if n+s+l:
                for short,last in product(opt.short_modes if s else ['positive'],opt.last_modes if l else ['positive']):
                    yield sg.Window(n,s,l,last,short)


def enough(values,mode,cost):
    for fee in ((0,cost) if mode=='positive' else (0,)):
        adjusted = [(v-fee) if mode=='positive' else -v for v in values]
        gain = math.fsum(v for v in adjusted if v>0)
        loss = math.fsum(-v for v in adjusted if v<0)
        if not gain or gain<1.05*loss:
            return False
    return True


def valid(values,w,depth,grid):
    if len(values)<w.need:
        return False
    if depth==1 and grid.main_halves:
        h = grid.half_size
        if len(values)<2*h or min(math.fsum(values[-2*h:-h]),math.fsum(values[-h:]))<=h*grid.stress_cost:
            return False
    tail = values[-w.need:]
    cost = grid.stress_cost if grid.stress_2bp else 0
    if not enough(tail,'positive',cost):
        return False
    pos = 0
    for size,mode in ((w.long,'positive'),(w.short,w.short_mode),(w.last,w.last_mode)):
        if size and not enough(tail[pos:pos+size],mode,cost):
            return False
        pos += size
    return True


def replay(rows,parent,w,depth,grid):
    # At equal timestamps decide before appending the whole settlement batch.
    clocks = sorted(set(parent.values())|{math.nextafter(rows[i][0],math.inf) for i in parent})
    child = {}
    for t in clocks:
        pending = [i for i in parent if i not in child and parent[i]<=t<rows[i][0]]
        if pending and valid([rows[i][2] for i in parent if rows[i][0]<t],w,depth,grid):
            child.update(dict.fromkeys(pending,t))
    return dict(sorted(child.items()))


def audit(rows,grid):
    now = rows[-1][0]+1
    history = sg.StageHistory(grid,*zip(*rows),1e9,lambda _:1.05)
    result = history.evaluate(now,streams=True)
    # Settle both probes together after the decision. Neither can qualify
    # the other. The second probe must enter at once on every valid path.
    probes = [(now+60,now-60,.007),(now+60,now,-.003)]
    future = sg.StageHistory(grid,*zip(*(rows+probes)),1e9,lambda _:1.05)
    stats = [dict(reached=0,full=0,passed=0,memberships=0,delayed=0,maxSamples=0,min20=0) for _ in sg.STAGES]
    distinct = [set() for _ in sg.STAGES]
    def walk(path,parent):
        depth = len(path)
        tally = stats[depth]
        values = [rows[i][2] for i in parent]
        for w in windows(grid,depth,path[0].long if path else 0):
            tally['reached']+=1
            if len(parent)<w.need:
                continue
            tally['full']+=1
            if not valid(values,w,depth,grid):
                continue
            tally['passed']+=1
            key = path+(w,)
            child = replay(rows,parent,w,depth,grid)
            tape = list(history.related_tapes(key))[-1]
            actual = {i:tape.admission(j) for j,i in enumerate(tape.ids)}
            if actual!=child or len(actual)!=len(tape.ids):
                raise ValueError((key,actual,child))
            after = list(future.related_tapes(key))[-1]
            added = tuple(after.ids[len(child):])
            if (tuple(after.ids[:len(child)])!=tuple(child) or added!=(len(rows),len(rows)+1)
                    or after.admission(len(child)+1)!=now or after.admission(len(child))>now):
                raise ValueError(('failed immediate admission',key,added))
            tally['maxSamples'] = max(tally['maxSamples'],len(child))
            tally['min20'] += int(len(child)>=20)
            tally['memberships']+=len(child)
            tally['delayed']+=sum(t>parent[i] for i,t in child.items())
            distinct[depth].update(child)
            if depth<3:
                walk(key,child)
    walk((),{i:r[1] for i,r in enumerate(rows)})
    for tally,c,ids in zip(stats,result.counts,distinct):
        if (tally['reached'],tally['full'],tally['passed'])!=(c.evaluated,c.sample_full,c.qualified):
            raise ValueError((tally,c))
        tally['distinct'] = len(ids)
        net = [rows[i][2] for i in sorted(ids)]
        loss = math.fsum(-v for v in net if v<0)
        tally['distinctPF'] = math.fsum(v for v in net if v>0)/loss if loss else None
    if set(result.validated_base_ids)!=distinct[0]:
        raise ValueError('Base union mismatch')
    return dict(capacity=grid.capacities(),counts=dict(zip(sg.STAGES,stats)),
                selected=[tuple(w) for w in result.path],
                openProbe=history.open_progress(result.path,[now-60,now,now+60],now))


def fixture():
    with (ROOT/'reports/lane-history.csv').open() as f:
        rows = [(int(r['closeMinute'])*60,int(r['entryMinute'])*60,float(r['net'])) for r in csv.DictReader(f)]
    config = json.loads((ROOT/'server/pulse/overlay-bingx-x01.json').read_text())
    return rows,sg.StageGrid.from_settings(config['stageLastN'])


if __name__=='__main__':
    rows,grid = fixture()
    print(json.dumps({name:audit(rows[-70:],g) for name,g in grid.profiles().items()},indent=2))
