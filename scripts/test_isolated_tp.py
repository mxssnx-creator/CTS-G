import unittest
import numpy as np
from isolated_tp import analyze
from admission_exits import CUT


class IndependentTP(unittest.TestCase):
    def test_tp_has_independent_position_capacity(self):
        rows = np.array([
            [10,0,1,1,10,15,.01],
            [10,0,2,1,10,15,-.02],
            [11,1,2,-1,11,16,.01],
            [20,0,2,1,20,25,.01],
        ])
        result = analyze(0,dict(exec=rows))
        one = result['steps']['1']['sides']['both']['full']
        two = result['steps']['2']['sides']['both']['full']
        self.assertEqual(one['orders'],1)
        self.assertEqual(two['orders'],3)
        self.assertAlmostEqual(two['net'],0)
        self.assertEqual(result['steps']['2']['sides']['long']['full']['orders'],2)
        self.assertEqual(result['steps']['2']['sides']['short']['full']['orders'],1)
