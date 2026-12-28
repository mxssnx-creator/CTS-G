import unittest
from types import SimpleNamespace
import numpy as np
from loss_signal_study import book,loss_mask,resolve,signals
from hour_guard import compare,native
from stage_eval import report_grid


class Audit(unittest.TestCase):
    def test_strict_settlement_and_reset(self):
        m=loss_mask([(0,2,-1),(0,5,1),(0,60,-2),(0,119,-1)],0)
        self.assertEqual(list(np.flatnonzero(m)),[3,4,5])
        self.assertEqual(book([1,4,5],[4,6,7],[0,1,1],[1,-1,2]),[(1,4,0,1.),(5,7,1,2.)])

    def test_indicators_never_see_entry_bar(self):
        rng=np.random.default_rng(42)
        candles={}
        for i in range(5):
            p=np.exp(np.cumsum(rng.normal(0,.01,500)))
            candles[i]=np.stack([np.arange(500),p,p*1.01,p*.99,p,rng.random(500)*10],axis=1)
        def early():
            return {k:list(zip(t[t<=200],s[t<=200])) for k,t,s,d in signals(candles)}
        before=early()
        self.assertTrue(any(before.values()))
        for a in candles.values():
            a[200:,1:]*=10
        self.assertEqual(early(),before)

    def test_stop_first_and_adverse_gap(self):
        prices=np.array([[[100.,103.,97.,100.],[100,100,100,100],[96,98,95,96]]])
        x,v=resolve(prices,np.array([0,1]),np.array([0,0]),1,2,.01,1.5)
        np.testing.assert_array_equal(x,[1,3])
        np.testing.assert_allclose(v,[-1.6,-4.1])

    def test_full_stage_history_before_report(self):
        book=SimpleNamespace(lookback=60,history_bars=lambda:180)
        times={'X':[0,5*3600-60]}
        self.assertEqual(report_grid(book,['X'],times),[10800,14400])
        times['X'][-1]-=60
        self.assertEqual(report_grid(book,['X'],times),[10800])

    def test_cost_changes_hour_guard_decision(self):
        rows=[(10,2600,.52,1),(2700,3400,-1.,1)]
        clean,stress=compare(rows,0,1)
        self.assertEqual(clean['transitions'],{'lossToWin':1})
        self.assertEqual(stress['guard']['reduced'],0)
        self.assertEqual(stress['transitions'],{})

    def test_hour_guard_tied_entries_and_exclusions(self):
        rows=[dict(t_in=10,t=2700,net=.01),dict(t_in=2700,t=3600,net=-.02),
              dict(t_in=100,t=3601,net=.4),dict(t_in=100,t=200,net=0,vol=0)]
        result=native(rows,[0])
        self.assertEqual(result['excluded'],2)
        self.assertEqual(result['scenarios'][0]['guard']['reduced'],0)


if __name__=='__main__':
    unittest.main()
