import unittest
from hourly_lane_audit import replay,summary,cluster_brake


class TestHourly(unittest.TestCase):
    def test_strictly_earlier_closes_and_profile_isolation(self):
        rows=[(0,2,-1,1,'a',5,'A'),(2,3,-1,1,'a',5,'A'),
              (3,4,2,1,'b',5,'A'),(3,5,2,1,'a',5,'A')]
        out=replay(rows,'profile',1,1,.5)
        self.assertEqual([x[2] for x in out],[1,1,1,.5])
        self.assertEqual([x[1] for x in out],[-1,-1,2,1])

    def test_cluster_is_independent_of_batch_order(self):
        rows=[(10,11+i,1,1,'p',12,str(i)) for i in range(4)]
        rows.append((10,20,1,1,'p',11,'A'))
        self.assertEqual(cluster_brake(rows),cluster_brake(rows[::-1]))
        self.assertEqual([x[1] for x in cluster_brake(rows)],[.5,.5,.5,.5,1])

    def test_exit_boundaries_and_same_timestamp_drawdown(self):
        rows=[(60,4,1,1),(60,-6,1,2),(61,3,1,3)]
        stats=summary(rows,0,3)
        self.assertEqual(stats['dd'],2)
        self.assertEqual((stats['positive'],stats['negative'],stats['zero']),(1,1,1))
        self.assertEqual(stats['orders'],3)


if __name__=='__main__':
    unittest.main()
