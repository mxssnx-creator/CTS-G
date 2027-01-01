import os, tempfile; os.environ.setdefault("CTSG_RUNTIME_DIR", tempfile.mkdtemp(prefix="ctsg-test-"))      # never the log and state files of a live engine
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

    def test_auto_minimal_pf_ratio(self):
        for ratio, exponent in [(1,.9),(4,.6),(10,0.)]:
            book=se.SetBook()
            book.load(dict(minPfRatio=ratio,minPfAutoOrdersFactor=.8))
            self.assertEqual(book.pf_auto_factor,exponent)
            self.assertEqual(book.pf_ratio,ratio)
            self.assertEqual(book.step_choice_tolerance(), 0 if ratio == 10 else book.pf_step_auto_tol)

    def test_static_and_auto_are_independent(self):
        for raw, expected in [(None,3), (False,3), ("bad",3), (0,1), (3.1,3.2), (12,10)]:
            self.assertEqual(auto_set_pf.static_ratio(raw), expected)
        book = se.SetBook()
        for ratio in [3, 3.2, 1, 10]:
            for auto in [1, 4, 10]:
                book.load(dict(staticMinimalPfRatio=ratio, minPfRatio=auto, minPfStepAutoHigh=1.27))
                for step in range(1,51):
                    st = SimpleNamespace(kind="base", step=step)
                    expected = min(1.27, round(1 + step * ratio / 100, 4))
                    self.assertAlmostEqual(book.manual_step_floor_for(st), expected)
                self.assertAlmostEqual(book.pf_auto_factor, 1-auto/10)
