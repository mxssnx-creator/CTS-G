import unittest
import numpy as np
from exec_evidence import evidence, matched, CUT


class ExecEvidence(unittest.TestCase):
    def test_strict_close_and_independent_tp_side(self):
        tape = np.array([[0,0,1,1,0,5,.02],[1,1,1,1,1,10,-.01],
                         [2,0,2,1,2,7,-.02],[0,1,1,-1,0,4,.04]])
        rows = np.array([[10,2,1,1,9,11,.03],[11,2,1,1,9,12,.03],
                         [10,0,2,1,9,11,.03],[10,0,2,-1,9,11,.03]])
        scores,sizes = evidence(tape[::-1],rows)
        np.testing.assert_array_equal(sizes,[1,2,1,0])
        np.testing.assert_allclose(scores,[1,1/3,-1,0])
        np.testing.assert_array_equal(evidence(tape,rows,1)[0],[1,-1,-1,0])

    def test_first_batch_no_future_sibling(self):
        rows = np.array([[CUT,0,2,1,CUT, CUT+2,.015],
                         [CUT,0,1,1,CUT, CUT+3,.01],
                         [CUT+1,0,3,1,CUT, CUT+4,.05],
                         [CUT,1,1,1,CUT, CUT+2,-.01]])
        report = matched(rows,[0,0,3,0],[1,0,4,0],[True]*4)
        self.assertEqual(report['signals'],2)
        self.assertEqual(report['multiple'],1)
        self.assertEqual(report['different']['execBetter'],1)
        self.assertAlmostEqual(report['different']['meanBp'],50)
        self.assertIsNone(report['weeks'][-1]['meanBp'])
