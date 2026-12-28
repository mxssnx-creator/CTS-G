import unittest
import numpy as np
from residual_hour_probe import take,exits,CUT,HOLD,filtered


class TestResidual(unittest.TestCase):
    def test_priority_and_symbol_exclusion(self):
        rows=[(0,1,'X','other',1,5,1),(0,0,'X','base',4,-1,1),
              (1,1,'Y','later',3,10,1),(4,1,'X','fresh',6,1,1)]
        for order in (rows,rows[::-1]):
            self.assertEqual([x[-1] for x in take(order,1)],['base','fresh'])

    def test_adverse_first_and_open_gap(self):
        candles=np.tile([0.,100.,100.,100.,100.,1.],(80,1))
        candles[1,2:4]=[103,97]
        for side in (-1,1):
            t,x,v=exits(candles,np.array([1]),side,.01,.015)[0]
            self.assertEqual((t,x),(1,2))
            self.assertAlmostEqual(v,-1.6)
        candles[3,1:5]=[96,97,96,96]
        self.assertAlmostEqual(exits(candles,np.array([2]),1,.01,.015)[0][-1],-4.1)

    def test_screen_needs_twenty_prior_closes_per_symbol_and_lane(self):
        rows=[(2*i,1,'X','a',2*i+1,1,1) for i in range(20)]
        rows.extend([(39,1,'X','a',41,-100,1),(40,1,'Y','a',42,1,1),
                     (40,1,'X','b',42,1,1),(40,1,'X','a',41,-100,1),
                     (42,1,'X','a',43,1,1)])
        self.assertEqual(list(filtered(rows,0)),[(40,1,'X','a',41,-100,1)])

    def test_boundary_and_full_timeout(self):
        candles=np.tile([0.,100.,100.,100.,100.,1.],(HOLD,1))
        self.assertEqual(exits(candles,np.array([CUT-1]),1,.01,.015),[])
        self.assertEqual(exits(candles,np.array([0]),1,.01,.015),[(0,HOLD,-.1)])


if __name__=='__main__':
    unittest.main()
