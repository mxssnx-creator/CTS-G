import unittest
import numpy as np
from rolling_target import features, select


class RollingTarget(unittest.TestCase):
    def test_strict_close_and_no_future_result(self):
        rows = np.array([[0,1,3,1,0,9,.01,1,1],
                         [1,2,3,1,1,4,-.01,1,1],
                         [9,1,3,1,9,15,.10,1,1],
                         [10,3,3,1,10,19,-.5,1,1]])
        score = features(rows,'pooled',1)
        np.testing.assert_array_equal(score[0],[0,0,-1,1])
        rows[2:,6] *= -1
        np.testing.assert_array_equal(features(rows,'pooled',1),score)

    def test_history_isolation_and_warmup(self):
        rows = np.array([[0,1,3,1,0,2,.01,1,1],
                         [3,2,3,1,3,4,.02,1,1],
                         [5,1,3,-1,5,6,.01,1,1],
                         [7,1,4,1,7,9,.04,1,1],
                         [10,1,3,1,8,11,.05,1,1]])
        np.testing.assert_array_equal(features(rows,'symbol',1)[0],[0,0,0,0,1])
        np.testing.assert_array_equal(features(rows,'pooled',2)[0],[0,0,0,0,1])
        np.testing.assert_array_equal(features(rows,'delay',1)[0],[0,1,0,0,0])

    def test_ranking_only_breaks_ties_on_same_symbol(self):
        rows = np.array([[0,1,3,1,0,2,.01,1,1],
                         [0,1,5,1,0,4,.02,1,1],
                         [3,1,8,1,3,6,.01,1,1],
                         [3,2,4,1,3,9,.04,1,1]])
        chosen = select(rows,np.array([1.,2.,3.,1.]))
        np.testing.assert_array_equal(chosen[:,2],[5,4])
