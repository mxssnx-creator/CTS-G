from types import SimpleNamespace
import unittest
from step_settlements import Settlements, step_settlements


class StepSettlementTest(unittest.TestCase):
    def test_core_never_pools_owners(self):
        import stage_eval
        from step_settlements import core_by_lane
        def row(lane):
            return dict(set='s', execLaneId=lane, symbol='BTC', tr={'dir':1}, net=.01)
        trades = [row('a')]*19 + [row('b')]*19
        real = {'s': [42, .20, .15]}
        self.assertFalse(any(x["passedBoth"] for x in core_by_lane(trades, real)))
        trades.append(dict(row('a'),open_at_end=True))
        self.assertFalse(any(x["passedBoth"] for x in core_by_lane(trades, real)))
        trades.append(row('a'))
        self.assertEqual([x['lane'] for x in core_by_lane(trades, real) if x['passedBoth']], ['a'])
        self.assertFalse(any(x['passedBoth'] for x in core_by_lane(trades, {'s':[42,.1,.2]})))

    def test_empty_stage(self):
        row = Settlements([0]).summary(4, 'exec')
        self.assertIsNone(row['pf'])
        self.assertEqual(row['orders'], 0)
        self.assertEqual(row['positive_hours'] + row['negative_hours'], 0)

    def test_cohorts(self):
        calls = []
        def grid(book, tapes, st, now, streams):
            calls.append(now)
            path = ('a','b','c','d') if now == 3600 else ('a',)
            return SimpleNamespace(path=path,counts=[SimpleNamespace(evaluated=5,sample_full=4,qualified=2) for _ in path])
        sg = SimpleNamespace(AutoFloors=lambda *_: SimpleNamespace(apply=lambda *_: None),
                             grid_at=grid, STAGES=('base','main','real','exec'))
        book = SimpleNamespace(stage_grid=True, step_bucket=lambda st: 4,
                               by_idx=[SimpleNamespace(id='a',idx=0)])
        tapes = SimpleNamespace(cf=.001, by_set={0:(
            [120,3600,3660,3780,7200,7260], [-60,60,3600,120,3600,7140],
            [.1,.011,.021,-.039,-.009,.8])})
        results = step_settlements(sg,book,tapes,[0,3600],
            [dict(set='a',t_in=3600,t=3660,net=.02)])
        self.assertEqual(calls, [60,120,3600])
        base, main, real, execution, settled = results
        self.assertEqual([r['orders'] for r in results], [4,2,2,2,1])
        self.assertEqual(base['lane_checks'],15)
        self.assertEqual(main['lane_checks'],5)
        self.assertEqual(main['valid_pct_of_full'],50)
        self.assertEqual(base['active_sets'],1)
        self.assertAlmostEqual(base['pf'], .6)
        self.assertAlmostEqual(base['max_dd_pp'],5.)
        self.assertEqual((base['positive_hours'], base['negative_hours']), (1,1))
        self.assertAlmostEqual(main['pf'],2.)
        self.assertIsNone(settled['pf'])
