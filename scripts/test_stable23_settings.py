import json
from collections import OrderedDict
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
import pulse_trader as pt
import stage_grid as sg
import auto_set_pf
import set_engine as se
from exec_core import annotate_executions

class Settings(TestCase):
    def test_priority(self):
        defaults=pt.DEFAULT_FORCED_SYMBOLS
        self.assertEqual(len(set(defaults)),12)
        cfg=json.loads((Path(pt.__file__).parent/'overlay-bingx-x01.json').read_text())
        self.assertEqual(defaults,cfg['forcedSymbols'])
        names=['BTC-USDT',*reversed(defaults)]
        self.assertEqual(pt.prioritize_symbols(names,[]),names)
        desk=SimpleNamespace(universe=[dict(symbol=s,maxLeverage=1,vol1h=1) for s in names],
            symbol_sort='vol1h',symbols_dynamic=True,open={'a':SimpleNamespace(symbol='HELD-USDT')},
            symbol_cap=13,api=None,ensure_contracts=lambda:None)
        with patch.object(pt,'SYMBOLS',[]),patch.object(pt,'log'):
            pt.Pulse.apply_dynamic_symbols(desk,True)
            self.assertEqual(pt.SYMBOLS,['HELD-USDT',*defaults])
            desk.symbol_cap=2
            pt.Pulse.apply_dynamic_symbols(desk,True)
            self.assertEqual(pt.SYMBOLS,['HELD-USDT',defaults[0]])
        self.assertEqual(pt.prioritize_symbols(['BTC-USDT'],defaults),['BTC-USDT'])

    def test_axis_prior_only(self):
        rows=[dict(t_in=i*2,t=i*2+1,symbol='BTC',set='A',execLaneId='a',tr={'dir':1},net=x)
              for i,x in enumerate([1]*19+[-1,-1,-1,1,1])]
        annotate_executions(rows,axis_high=1.2)
        self.assertEqual([r['vol'] for r in rows[-4:]],[1.2,1.2,.5,1.])
        annotate_executions(rows,axis_high=1.2)
        self.assertEqual(rows[20]['vol'],1.2)

    def test_factor_learned_floors_and_shared_cache(self):
        grid=sg.StageGrid.from_settings({})
        rows=[(300*i,300*i-10,.01 if i%2 else -.005) for i in range(120)]
        cache=OrderedDict()
        def floor(factor,kind='pf'):
            policy=sg.WindowAuto(1.11,12,(1.1,1.2),.01,0.,0,factor,1.02,1.27)
            h=sg.StageHistory(grid,*zip(*rows),14400,lambda _:1.11,window_auto=policy,floor_cache=cache)
            return h.root.floor(4,2,kind,39600)
        with patch.object(auto_set_pf,'fit',return_value=1.2):
            self.assertAlmostEqual(floor(1),1.2)
            self.assertAlmostEqual(floor(1.05),1.26)
            self.assertEqual(floor(2),1.27)
            self.assertEqual(floor(.5,'real_pf'),1.02)
        with patch.object(auto_set_pf,'fit',return_value=None):
            self.assertEqual(floor(1.1),1.11)
