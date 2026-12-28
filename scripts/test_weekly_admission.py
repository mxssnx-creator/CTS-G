import unittest
import numpy as np
from weekly_admission import features, verify, predict, WEEK


class AdmissionTests(unittest.TestCase):
    def test_no_decision_bar_or_outcome_features(self):
        bars = np.full((2,150,6),100.)
        events = np.array([[70,0,9,1,70,90,.01,100.,100.],
                           [70,1,5,-1,65,90,.01,100.,100.]])
        before = features(events,bars)
        bars[:,70:,:] = 50
        events[:,5:] = 0
        np.testing.assert_array_equal(features(events,bars),before)

    def test_gap_and_delayed_fee(self):
        bars = np.full((1,90,6),100.)
        bars[0,21,1:5] = 100.5
        bars[0,22,1:5] = 98
        rows = np.array([[21,0,9,1,20,23,98/100.5-1-.001,100.,100.5]])
        verify(rows,bars)
        rows[0,6] -= .001
        with self.assertRaises(ValueError):
            verify(rows,bars)

    def test_train_stops_strictly_before_week(self):
        clock = np.arange(12)*WEEK+1
        events = np.zeros((12,9))
        events[:,0] = clock
        events[:,5] = clock+1
        events[1,5] = 2*WEEK
        x = np.arange(12).reshape(-1,1)
        original = predict(events,x)
        events[1:,6] = .05
        changed = predict(events,x)
        np.testing.assert_array_equal(changed[:,2],original[:,2])
        self.assertTrue(np.all(changed[:,3]>0))

    def test_sizing_scales_cost_and_preserves_count(self):
        from weekly_admission import weighted
        rows = np.array([[10,0,9,1,1,22,-.003,100,100.,0],
                         [10,1,9,1,1,22,.005,100,100.,5]])
        r = weighted(rows,0,0,60,5,.25)
        self.assertEqual(r['orders'],2)
        self.assertEqual(r['exposure'],1.25)
        self.assertAlmostEqual(r['net'],.425)
        self.assertAlmostEqual(r['stressPF'],round(.45/.0875,4))
