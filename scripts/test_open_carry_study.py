import unittest
import numpy as np
from open_carry_study import advance, Trade, COST


class DelayedEntry(unittest.TestCase):
    def setUp(self):
        self.prices = np.full((2, 100, 4), 100.)
        self.parents = [Trade(0,t,t+1,t,.01) for t in range(0,54,2)]

    def test_wait_for_fifth_real_close_then_mark(self):
        rows = self.parents + [Trade(1,51,58,51,.02)]
        self.prices[1,54,0] = 101
        self.assertFalse(advance(rows,self.prices,1,'entry')[-1])
        for mode in ('exec','all'):
            admitted, = advance(rows,self.prices,1,mode)[-1]
            self.assertEqual(admitted.admitted,54)
            self.assertAlmostEqual(admitted.net,102.1/101-1-COST)

    def test_no_promotion_at_or_after_exit(self):
        for end in (53,54):
            rows = self.parents + [Trade(1,51,end,51,.02)]
            self.assertFalse(advance(rows,self.prices,1,'all')[-1])

    def test_short_net_depends_only_on_price_after_promotion(self):
        rows = self.parents + [Trade(1,51,58,51,.02)]
        self.prices[1,54,0] = 97
        admitted, = advance(rows,self.prices,-1,'exec')[-1]
        self.assertAlmostEqual(admitted.net,1-97.9/97-COST)
        self.assertLess(admitted.net,0)

    def test_prefix_independent_of_future_net(self):
        for outcome in (.015,-.03):
            rows = self.parents + [Trade(1,51,58,51,outcome)]
            admitted, = advance(rows,self.prices,1,'all')[-1]
            self.assertEqual(admitted.admitted,54)

    def test_control_reproduces_native_stage_membership(self):
        from open_carry_study import GRID, StageHistory
        rows = self.parents + [Trade(1,51,58,51,.02), Trade(0,54,55,54,-.01)]
        rows.sort(key=lambda r:r.end)
        history = StageHistory(GRID,[r.end*60 for r in rows],[r.start*60 for r in rows],
                               [r.net for r in rows],604800,lambda _:1.05)
        path = tuple(GRID.windows(i,10)[0] for i in range(4))
        ids = history.stream_ids(path,0,6000)
        expected = [[rows[i] for i in group] for group in ids]
        self.assertEqual(advance(rows,self.prices,1,'entry'),expected)
