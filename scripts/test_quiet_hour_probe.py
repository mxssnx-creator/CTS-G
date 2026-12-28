import unittest
import numpy as np
from quiet_hour_probe import picks,replay,CUT


class Quiet(unittest.TestCase):
    def test_feature_clock(self):
        close=np.ones((4,400))
        close[1,298]=2
        q=np.ones_like(close)
        prior=picks(close,q,np.array([300]),60,1)
        close[2,299:]=12
        q[3,299:]=90
        actual=picks(close,q,np.array([300]),60,1)
        self.assertEqual(prior[0][0],1)
        for a,b in zip(prior,actual):
            np.testing.assert_array_equal(a,b)

    def test_only_settled_hours(self):
        probe=[(16,60,1,1,'X')]
        for end,expected in [(15,0),(16,1),(17,1)]:
            _,extra,_=replay([(5,end,-1,1,'Y')],probe,0)
            self.assertEqual(len(extra),expected)
        _,extra,d=replay([(20,30,-1,1,'X')],probe,0)
        self.assertEqual((len(extra),d),(1,1))

    def test_strict_separate_symbols_and_groups(self):
        rows=[(i*60+16,i*60+30,.1,1,'X')for i in range(20)]
        extra=(CUT+16,CUT+30,-.1,1,'X')
        self.assertEqual(len(replay([],rows+[extra],CUT,require_pf="strict")[1]),1)
        rows[-1]=(*rows[-1][:2],-1,1,'X')
        self.assertFalse(replay([],rows+[extra],CUT,require_pf="strict")[1])
        self.assertFalse(replay([],rows+[(*extra[:-1],'Y')],CUT,require_pf=True)[1])
