import unittest
import numpy as np
from admission_exits import reprice, choose


class NewBracket(unittest.TestCase):
    def setUp(self):
        self.bars = np.full((1,90,4),100.)
        self.rows = np.array([[10,0,9,1,1,22,-.003,99,100.]])

    def settle(self,direction=1):
        return reprice(self.rows,self.bars,direction,60,1,1)[0]

    def test_deadline_and_admission_price(self):
        self.bars[0,60,3] = 100.5
        row = self.settle()
        self.assertEqual(row[5],61)
        self.assertAlmostEqual(row[6],.004)
        self.assertAlmostEqual(self.settle(-1)[6],-.006)

    def test_same_minute_both_hits_stop_first(self):
        self.bars[0,10] = [100,102,98,100]
        for direction in (1,-1):
            row = self.settle(direction)
            self.assertEqual(row[5],11)
            self.assertAlmostEqual(row[6],-.011)

    def test_gap_and_old_exit_irrelevant(self):
        self.bars[0,12] = [98,99,97,98]
        prior = self.settle()
        self.rows[0,5:7] = [11,.3]
        np.testing.assert_array_equal(prior,self.settle())
        self.assertAlmostEqual(prior[6],-.021)

    def test_slots_refresh_after_new_exit(self):
        second = np.array([[12,0,9,1,12,16,.003,100,100.]])
        both = np.vstack((self.rows,second))
        self.assertEqual(len(choose(both)),1)
        self.bars[0,10,1] = 102
        self.assertEqual(len(choose(reprice(both,self.bars,1,60,1,1))),2)
