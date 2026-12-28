import unittest
from unittest.mock import patch
import numpy as np
from tick_latency import entries, proposals, portfolio


class TickClock(unittest.TestCase):
    def test_signal_does_not_depend_on_next_bars(self):
        times = np.arange(60)*5000
        prices = 100+times*.00001
        clock,_ = entries(times,prices,np.ones(60),10000,signal_clock=True)
        self.assertIn(300000,clock)
        extended = np.r_[times,600000,601000]
        after,_ = entries(extended,np.r_[prices,500,500],np.ones(62),10000,signal_clock=True)
        np.testing.assert_array_equal(clock,after)

    def test_latency_changes_first_available_fill(self):
        data = np.array([[i,t,p,1] for i,(t,p) in enumerate(
            [(1001,100.),(1002,101.),(10001,101.),(10002,99.),(60002,100.),(60003,101.)])])
        with patch('tick_latency.entries',return_value=([0],[1])):
            out = proposals(data,'X',86400000)
        self.assertEqual([out[1,lag,1][0][-1] for lag in (1,10,60)],['tp','sl','tp'])
        self.assertAlmostEqual(out[1,10,1][0][-2],99/101-1-.001)

    def test_same_time_and_capacity(self):
        rows = [(0,s,1000,.01,'tp') for s in 'ABCDE']
        rows += [(500,'A',1500,.01,'tp'),(1000,'E',2000,.01,'tp'),
                 (1001,'A',2001,-.01,'sl')]
        result = portfolio(rows)
        self.assertEqual(result['n'],5)
        self.assertAlmostEqual(result['dd'],.01)

    def test_short_dense_segment(self):
        for mode in (False,True):
            t,d = entries(np.arange(30),np.ones(30),np.ones(30),10000,signal_clock=mode)
            self.assertEqual((len(t),len(d)),(0,0))

    def test_selection_ignores_holdout(self):
        from tick_latency import compare
        days = [dict(date=str(i),results={
            f'{step}/{lag}/1':dict(n=50,positive=24,stressPF=pf,unresolved=0)
            for step in range(1,5) for lag,pf in zip((1,10),pair)})
            for i,pair in enumerate([(2,3),(2,1.5),(.1,10)])]
        self.assertEqual(compare(days)['selectedMeetsHourlyTarget'],
                         {f'{step}/1/1':False for step in range(1,5)})
