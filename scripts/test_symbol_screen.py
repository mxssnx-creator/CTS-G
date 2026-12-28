import unittest
import numpy as np
from symbol_screen import pf,train_symbols,test_portfolio


def rows(symbol,values,step=30,side=-1):
    return np.array([[10+10*i,symbol,step,side,10+10*i,15+10*i,v]
                     for i,v in enumerate(values)])


class SymbolScreen(unittest.TestCase):
    def test_fee_adjusted_pf(self):
        self.assertAlmostEqual(pf([.02,-.01]),2)
        self.assertAlmostEqual(pf([.02,-.01],.0005),.0195/.0105)
        self.assertIsNone(pf([.01,.02]))

    def test_training_rank_is_earlier_only_and_sample_gated(self):
        first=np.vstack([rows(0,[.02,-.01,.02,-.01]),rows(1,[-.02,-.01,-.02,-.01])])
        second=first.copy()
        names,_,ranked=train_symbols([(0,{'exec':first}),(1,{'exec':second})],minimum=4)
        self.assertEqual(names[0],0)
        self.assertEqual(ranked[0][1],8)
        self.assertAlmostEqual(ranked[0][0],2)

    def test_empty_symbol_selection_has_empty_portfolio(self):
        events=np.array([[10,0,30,-1,10,15,-.01]])
        result=test_portfolio(0,events,[])
        self.assertEqual(result['eligible'],0)
        self.assertEqual(result['selected']['orders'],0)
