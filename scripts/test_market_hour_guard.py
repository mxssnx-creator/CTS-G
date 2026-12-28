import unittest
import numpy as np
from market_hour_guard import conditions,evaluate,robustness,train


class MarketGuard(unittest.TestCase):
    def test_strict_lag_and_breadth(self):
        names={'BTC-USDT':0,'A':1,'B':2,'C':3}
        p=np.ones((4,400))
        p[:3,258]=[1.1,1.3,1.2]
        decisions=[(0,'C'),(260,'A')]
        expected=dict(conditions(p,names,decisions))
        self.assertEqual(expected['15m broad rise'].tolist(),[False,True])
        self.assertEqual(expected['60m leading in rise'].tolist(),[False,True])
        p[:,259:]=.2
        for key,row in conditions(p,names,decisions):
            np.testing.assert_array_equal(row,expected[key])

    def test_unchanged_when_support_is_missing(self):
        rows=[(10,12,.8,1),(46,50,-.4,1)]
        self.assertEqual(train(rows,0,{'test':[True,False]}),(None,1.))
        original=evaluate(rows,0,[False,False],1)[0][0]
        trial=evaluate(rows,0,[True,False],.25)[0][0]
        self.assertEqual(trial['orders'],original['orders'])
        self.assertEqual(original['reduced'],1)
        self.assertEqual(trial['reduced'],0)
        self.assertAlmostEqual(trial['net'],-.2)
        with self.assertRaises(ValueError):
            evaluate(rows,0,[True],.25)

    def test_attribution(self):
        a=dict(exposure=100,dd=12)
        b=dict(exposure=75,dd=10)
        values=robustness(a,b,[-1]*1008,[1]+[-1]*1007)
        self.assertEqual(values['constantScaleDD'],9)
        self.assertEqual(values['weeklyPositiveDelta'],[1,0,0,0,0,0])
        self.assertEqual(values['pairedDayInterval'][0],0)
