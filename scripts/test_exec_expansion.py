"""Cross-check compact stage membership against explicit path enumeration."""
import random
import unittest
from unittest.mock import patch
from test_stage_grid import sg


def expanded(grid,rows,now,lookback):
    # Rebuild each path separately. No production masks, offsets, prefix
    # sums, parent grouping or equivalence caching.
    counts=[dict(evaluated=0,sample_full=0,qualified=0,requested=0,available=0,
                 max_usable=0,min_missing=None,orders=0,gain=0.,loss=0.) for _ in range(4)]
    streams={}
    def prior(ids,t):
        return [rows[i][2] for i in ids if t-lookback<=rows[i][0]<t]
    def gate(values,w,depth):
        n=w.long+w.short+w.last
        if not n or len(values)<n:
            return False
        obs=values[-n:]
        if depth==1 and grid.main_halves:
            if len(values)<10 or min(sum(values[-10:-5]),sum(values[-5:]))<=(.001 if grid.stress_2bp else 0):
                return False
        def ok(block,sign):
            for extra in ((0,.0002) if grid.stress_2bp and sign==1 else (0,)):
                vals=[sign*(v-extra) for v in block]
                g=sum(v for v in vals if v>0)
                l=-sum(v for v in vals if v<0)
                if g<=0 or g<1.05*l:
                    return False
            return True
        pos=0
        for size,mode in ((w.long,'positive'),(w.short,w.short_mode),(w.last,w.last_mode)):
            if size and not ok(obs[pos:pos+size],1 if mode=='positive' else -1):
                return False
            pos+=size
        return ok(obs,1)
    def visit(ids,path):
        depth=len(path)
        v=prior(ids,now)
        a=counts[depth]
        for w in grid.windows(depth,path[0].long if path else 0):
            n=w.long+w.short+w.last
            a['evaluated']+=1
            a['sample_full']+=len(v)>=n
            a['requested']+=n
            a['available']+=min(len(v),n)
            a['max_usable']=max(a['max_usable'],min(len(v),n))
            gap=max(0,n-len(v))
            a['min_missing']=gap if a['min_missing'] is None else min(a['min_missing'],gap)
            if not gate(v,w,depth):
                continue
            a['qualified']+=1
            a['gain']+=sum(x for x in v[-n:] if x>0)
            a['loss']-=sum(x for x in v[-n:] if x<0)
            a['orders']+=n
            child=tuple(i for i in ids if gate(prior(ids,rows[i][1]),w,depth))
            key=(*path,w)
            streams[key]=tuple(i for i in child if now-lookback<=rows[i][0]<now)
            if depth<3:
                visit(child,key)
    visit(range(len(rows)),())
    return counts,streams


class Expansion(unittest.TestCase):
    def test_expanded(self):
        menu=dict(short=[0,4],last=[0],shortModes=['positive'])
        cfg=dict(base=dict(menu,long=[0,10]),main=menu,real=menu,
                 exec=dict(short=[0,5,10,15,20],last=[0,1],shortModes=['positive']))
        rng=random.Random(40)
        # Repeated exit times, overlapping trades, future records and boundary ties.
        rows=[(2*(i//2)+10,i-rng.randint(0,5),rng.choice((.0041,.0029,-.0023,.0013))) for i in range(132)]
        for filters in (False,True):
            grid=sg.StageGrid.from_settings(dict(cfg,stress2bp=filters,mainHalves=filters))
            for now in (10,12,52,111,144):
                wanted,streams=expanded(grid,rows,now,88)
                for numeric in (sg.np,None):
                    with patch.object(sg,'np',numeric):
                        hist=sg.StageHistory(grid,*zip(*rows),88,lambda n:1.05)
                        result=hist.evaluate(now,streams=True)
                        for depth,w in enumerate(wanted):
                            for k,v in w.items():
                                self.assertAlmostEqual(getattr(result.counts[depth],k),v,msg=(now,depth,k))
                        self.assertEqual(result.ready,any(len(key)==4 for key in streams))
                        for depth,ids in enumerate(result.row_ids,1):
                            self.assertEqual(ids,streams[result.path[:depth]])
                        for key,ids in streams.items():
                            if len(key)==4:
                                self.assertEqual(hist.stream_ids(key,now-88,now)[-1],ids)
    def test_tied_closes_and_independent_support(self):
        cfg={stage:dict(short=[0],last=[0]) for stage in sg.STAGES}
        cfg['base']['long']=[10]
        cfg['exec']=dict(short=[5,10,15,20],last=[0],longModes=['none'],shortModes=['positive'])
        grid=sg.StageGrid.from_settings(cfg)
        rows=[(i*2+1,i*2,.01) for i in range(52)]
        hist=sg.StageHistory(grid,*zip(*rows),200,lambda _:1.05)
        for n in range(21):
            # The next close at exactly now is excluded.
            tally=hist.evaluate((30+n)*2+1).counts[3]
            self.assertEqual(tally.requested,50)
            self.assertEqual(tally.available,sum(min(n,x) for x in (5,10,15,20)))
            self.assertEqual(tally.max_usable,n)
            self.assertEqual(tally.min_missing,max(0,5-n))
            self.assertEqual(tally.qualified,n//5)
            self.assertEqual(tally.sample_full,n//5)

    def test_native_matches_filter_search_on_all_64_paths(self):
        import numpy as np
        from tune_stage_filters import replay
        from sequential_audit import qualify
        rng=random.Random(44)
        t=np.arange(360)*60
        x=t+1
        v=np.asarray([rng.choice((.0021,.0013,-.0017,-.00066,.0032)) for _ in t])
        def block(n):
            return dict(short=[0 if n==10 else n],last=[0],shortModes=['positive'],
                        longModes=['inherit' if n==10 else 'none'])
        for bp in (.5,1,1.5,2):
            for half in (2,3,4,5):
                for m,r in ((4,4),(4,10),(10,4),(10,10)):
                    grid=sg.StageGrid.from_settings(dict(base=dict(long=[10],short=[0],last=[0]),
                        main=block(m),real=block(r),exec=block(5),stress2bp=True,stressBps=bp,
                        mainHalves=True,mainHalfSize=half))
                    self.assertEqual(sg.StageGrid.from_settings(grid.settings()),grid)
                    hist=sg.StageHistory(grid,x,t,v,10080,lambda _:1.05)
                    path=tuple(grid.windows(k,10)[0] for k in range(4))
                    ids=hist.stream_ids(path,0,999999)[-1]
                    selected=replay(t,x,v,bp,half,m,r)
                    self.assertEqual(ids,tuple(selected[0]),(bp,half,m,r))
                    end,core=qualify(ids,v)
                    self.assertEqual(end,list(selected[1]))
                    self.assertEqual(core,list(selected[2]))

    def test_x01_configuration_and_parameter_validation(self):
        from pathlib import Path
        import json
        cfg=json.loads((Path(sg.__file__).parent/'overlay-bingx-x01.json').read_text())['stageLastN']
        grid=sg.StageGrid.from_settings(cfg)
        self.assertTrue(grid.stress_2bp and grid.main_halves)
        self.assertEqual((grid.stress_bps,grid.half_size),(2.,5))
        self.assertTrue(set(sg.StageGrid.from_settings({}).windows(3,10))<=set(grid.windows(3,10)))
        self.assertIn(sg.Window(0,5,0,'positive','positive'),grid.windows(3,10))
        for bad in (dict(stressBps=True),dict(mainHalfSize=1),dict(stressBps=-1)):
            with self.assertRaises(ValueError):
                sg.StageGrid.from_settings(bad)

    def test_all_shipped_stage_overlays_use_continuous_progress(self):
        from pathlib import Path
        import json
        root=Path(sg.__file__).parent
        overlays=sorted(root.glob('overlay-*.json'))
        enabled=[]
        for path in overlays:
            raw=json.loads(path.read_text()).get('stageLastN')
            if raw and raw.get('enabled',True):
                grid=sg.StageGrid.from_settings(raw)
                enabled.append(path.name)
                self.assertTrue(grid.continuous,path.name)
        self.assertEqual(len(enabled),4,enabled)
