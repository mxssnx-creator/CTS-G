import unittest
import numpy as np
from late_admission import reset, timeout, weighted, choose, sensitivity


class LateAdmission(unittest.TestCase):
    def setUp(self):
        self.bars = np.full((1,120,4),100.)
        self.rows = np.array([[45,0,9,1,1,61,-.001,100,100.]])

    def test_new_clock_preserves_original_age(self):
        self.bars[0,70] = [100,102,100,101]
        new = reset(self.rows,self.bars,60)[0]
        self.assertEqual(new[4],1)
        self.assertEqual(new[5],71)
        self.assertAlmostEqual(new[6],.009)
        self.assertEqual(self.rows[0,5],61)

    def test_earlier_close_and_same_bar_stop(self):
        self.bars[0,49,3] = 100.3
        new = timeout(self.rows,self.bars,5)[0]
        self.assertEqual(new[5],50)
        self.assertAlmostEqual(new[6],.002)
        self.rows[0,5:7] = [50,-.011]
        np.testing.assert_array_equal(timeout(self.rows,self.bars,5),self.rows)

    def test_extension_blocks_later_position(self):
        next_order = np.array([[65,0,9,1,65,68,.009,100,100.]])
        self.assertEqual(len(choose(np.vstack([self.rows,next_order]))),2)
        self.assertEqual(len(choose(np.vstack([reset(self.rows,self.bars,60),next_order]))),1)

    def test_age_threshold_is_inclusive(self):
        scaled = weighted(self.rows,0,0,44,.25,120)
        self.assertEqual(scaled['exposure'],.25)
        self.assertAlmostEqual(scaled['net'],-.025)
        self.assertEqual(weighted(self.rows,0,0,45,.25,120)['exposure'],1)

    def test_empty_period_has_no_division(self):
        result = sensitivity(np.empty((0,9)),0)
        self.assertEqual(result['first']['equal']['orders'],0)
        self.assertEqual(result['later']['equal']['exposure'],0)
