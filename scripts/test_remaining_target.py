import unittest
import numpy as np
from remaining_target import distances, portfolio, rank_targets


class TargetRoom(unittest.TestCase):
    def setUp(self):
        self.events = np.array([
            [10,0,9,1,1,22,-.003,100,100.9],
            [10,0,19,1,1,25,.005,100,100.9],
            [12,1,9,-1,2,37,.009,100,99.1],
        ])

    def test_symmetric_price_distances(self):
        room,risk = distances(self.events)
        np.testing.assert_allclose(room*self.events[:,8],[.1,1.1,.1])
        np.testing.assert_allclose(risk*self.events[:,8],[1.9,2.9,1.9])

    def test_filter_checks_before_reserving_symbol(self):
        stats = portfolio(self.events,0,0,(15,0,60))
        self.assertEqual(stats['orders'],1)
        self.assertEqual(stats['net'],.5)

    def test_rank_is_independent_of_exit_and_return(self):
        changed = self.events.copy()
        changed[:,5:7] = changed[::-1,5:7]
        for name in ('ratio','net_room','remaining_rate','room','near_stop'):
            a = rank_targets(self.events,name,.05)
            b = rank_targets(changed,name,.05)
            np.testing.assert_array_equal(a[:,:5],b[:,:5])
            self.assertEqual(a[-1,0],12)
        self.assertEqual(rank_targets(self.events,'net_room',0)[0,2],9)
