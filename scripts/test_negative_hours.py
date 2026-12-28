import unittest
from negative_hours import walk,measure


def order(t,x,value):
    return t,x,value,1,'p',12,'BTC'


class TestNegativeHours(unittest.TestCase):
    def test_only_prior_settled_closes_and_last_quarter(self):
        rows=[order(0,44,1),order(44,55,1),order(45,55,-1),order(60,70,-1)]
        out=walk(rows,'protect',15,.5,.25)
        self.assertEqual([x[2] for x in out],[1,1,.25,1])
        self.assertEqual(measure(out,0,2)['negative'],1)

    def test_tied_exit_and_threshold_do_not_reduce(self):
        for first in [order(0,45,1),order(0,44,.5),order(0,46,3)]:
            out=walk([first,order(45,50,-1)],'protect',15,.5,.25)
            self.assertEqual(out[-1][2],1)

    def test_close_at_hour_boundary_belongs_to_previous_bucket(self):
        out=walk([order(0,60,1),order(105,115,-1)],'protect',15,.5,.25)
        self.assertEqual(out[-1][2],1)
        self.assertEqual(measure(out,0,3)['zero'],1)


if __name__=='__main__':
    unittest.main()
