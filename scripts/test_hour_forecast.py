import unittest
import numpy as np
from hour_forecast import inputs, forecasts


class ForecastTests(unittest.TestCase):
    def test_strict_boundary(self):
        rows = np.zeros((4,9))
        rows[:,5] = [59,60,61,120]
        rows[:,6] = [.01,-.02,-.04,.08]
        close = np.ones((3,180))
        for interval in (60,15):
            h = 60//interval
            x,y = inputs(rows,close,0,interval)
            self.assertAlmostEqual(y[0],-1)
            self.assertAlmostEqual(y[h],4)
            later = close.copy()
            later[:,59:] *= 2
            changed = rows.copy()
            changed[1:,6] *= -2
            future,_ = inputs(changed,later,0,interval)
            np.testing.assert_array_equal(x[:h+1],future[:h+1])
            self.assertFalse(np.array_equal(x[h+1],future[h+1]))

    def test_refit_excludes_overlapping_targets(self):
        rng = np.random.default_rng(42)
        for interval in (60,15):
            h = 336*60//interval
            x = rng.normal(size=(h+8,4))
            y = rng.normal(size=len(x))
            first = forecasts(x,y,interval)
            y[h-60//interval:] *= -1
            second = forecasts(x,y,interval)
            self.assertTrue(np.isnan(first[:,:h]).all())
            self.assertTrue(np.isfinite(first[:,h:]).all())
            np.testing.assert_array_equal(first,second)
