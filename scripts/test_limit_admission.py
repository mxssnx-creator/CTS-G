import unittest
import numpy as np
from limit_admission import replay


class LimitAdmission(unittest.TestCase):
    def setUp(self):
        self.bars = np.full((1,20,4),100.)
        self.rows = np.array([[1,0,9,1,1,8,.009,100,100.]])

    def test_strict_crossing_and_expiry(self):
        self.bars[0,1,2] = 99.9
        self.bars[0,2,2] = 99.8
        self.assertEqual(len(replay(self.rows,self.bars,10,1)[0]),0)
        rows,count = replay(self.rows,self.bars,10,2)
        self.assertEqual((count,len(rows),rows[0,0]),(1,1,2))
        self.assertAlmostEqual(rows[0,6],101/99.9-1-.001)

    def test_same_bar_profit_capped_and_short(self):
        self.rows[0,3] = -1
        self.rows[0,5] = 2
        self.bars[0,1] = [100,100.2,99,100]
        rows,_ = replay(self.rows,self.bars,10,1)
        self.assertAlmostEqual(rows[0,6],1-100/100.1-.001)

    def test_waiting_slot_blocks_next_order(self):
        other = self.rows.copy()
        other[0,0] = 2
        self.bars[0,3,2] = 99.6
        rows,count = replay(np.vstack([self.rows,other]),self.bars,10,2)
        self.assertEqual((count,len(rows)),(1,0))
