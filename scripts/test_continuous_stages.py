"""Cross-check every child against an independent chronological expansion."""
import math
import random
import unittest
from test_stage_grid import sg


def oracle(grid, rows, now):
    counts = [[0,0,0] for _ in sg.STAGES]
    admitted = {}

    def walk(path, parent):
        depth = len(path)
        tally = counts[depth]
        for window in grid.windows(depth, path[0].long if path else 0):
            tally[0] += 1
            if len(parent)<window.need:
                continue
            tally[1] += 1

            def passes(t):
                values = [rows[i][2] for i in parent if rows[i][0]<t]
                if len(values)<window.need:
                    return False
                def enough(block):
                    return sum(max(v,0) for v in block)>0 and sum(max(v,0) for v in block)>=1.05*sum(max(-v,0) for v in block)
                tail = values[-window.need:]
                start = 0
                for n in (window.long,window.short,window.last):
                    if n and not enough(tail[start:start+n]):
                        return False
                    start += n
                return enough(tail)

            if not passes(now):
                continue
            tally[2] += 1
            child = {}
            pending = set()
            clocks = sorted(set(parent.values()) | {math.nextafter(rows[i][0],math.inf) for i in parent})
            for t in clocks:
                pending.update(i for i,entered in parent.items() if entered==t)
                pending = {i for i in pending if t<rows[i][0]}
                if pending and passes(t):
                    child.update(dict.fromkeys(pending,t))
                    pending.clear()
            key = path+(window,)
            admitted[key] = child
            if depth<3:
                walk(key,dict(sorted(child.items())))
    walk((),{i:r[1] for i,r in enumerate(rows)})
    return counts, admitted


class Continuous(unittest.TestCase):
    def grid(self):
        block = dict(short=[0,4],last=[0,1],shortModes=['positive'],lastModes=['positive'])
        return sg.StageGrid.from_settings(dict(continuous=True,base=dict(block,long=[10]),
            **{s:dict(block,longModes=['inherit','none']) for s in sg.STAGES[1:]}))

    def test_expansion(self):
        grid = self.grid()
        self.assertEqual(grid.capacities(), (4,28,196,1372))
        rng = random.Random(7731)
        for losses in (False,True):
            rows = [(i*60,i*60-rng.randint(1,8)*60, -.003 if losses and rng.random()<.22 else .005)
                    for i in range(1,40)]
            history = sg.StageHistory(grid,*zip(*rows),36000,lambda _:1.05)
            expected,paths = oracle(grid,rows,2500)
            result = history.evaluate(2500,streams=True)
            self.assertEqual([[r.evaluated,r.sample_full,r.qualified] for r in result.counts],expected)
            for path,member in paths.items():
                tape = list(history.related_tapes(path))[-1]
                self.assertEqual({i:tape.admission(j) for j,i in enumerate(tape.ids)},member)
            self.assertEqual(len(paths),sum(c.qualified for c in result.counts))

    def test_existing_open_then_settled(self):
        grid = self.grid()
        rows = [(i*60,i*60-1,.005) for i in range(1,40)]
        before = sg.StageHistory(grid,*zip(*rows),36000,lambda _:1.05)
        result = before.evaluate(2400,streams=True)
        self.assertTrue(result.ready)
        self.assertEqual(before.open_progress(result.path,[300],2400),(1,1,1,1))
        after = sg.StageHistory(grid,*zip(*rows,(2460,300,-.002)),36000,lambda _:1.05)
        for tape in after.related_tapes(result.path):
            self.assertEqual(tape.ids.count(39),1)
            self.assertGreater(tape.admission(len(tape.ids)-1),300)
        self.assertEqual(after.stream_ids(result.path,0,2400),before.stream_ids(result.path,0,2400))
