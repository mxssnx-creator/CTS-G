import unittest
import numpy as np
from stage_overlap import signals, pf, audit


class OverlapTests(unittest.TestCase):
    def setUp(self):
        self.rows = np.array([
            [10,0,2,1,9,13,.1],
            [11,0,1,1,9,14,-.2],
            [10,0,3,1,9,16,.3],
            [10,1,2,1,9,15,-.1],
            [10,0,1,-1,9,15,-.1],
            [11,0,4,1,10,15,-.1],
        ])

    def test_vote_does_not_count_future_siblings_or_other_signals(self):
        first,votes,weights = signals(self.rows)
        np.testing.assert_allclose(weights,[1/3,1/3,1/3,1,1,1])
        self.assertAlmostEqual(pf(self.rows,weights),.3636)
        self.assertEqual(len(first),4)
        np.testing.assert_array_equal(votes,[2,1,2,1,1,1])
        np.testing.assert_array_equal(first,signals(self.rows[::-1])[0])
        self.assertAlmostEqual(pf(first),.3333)

    def test_portfolio_and_memberships_are_different(self):
        r = audit(self.rows,0,0)
        self.assertEqual(r['memberships'],6)
        self.assertEqual(r['uniqueSignals'],4)
        self.assertEqual(r['book']['orders'],2)
        self.assertEqual(r['sameMinutePeers'],2)
