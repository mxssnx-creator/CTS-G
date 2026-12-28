from types import SimpleNamespace
import unittest
from stage_eval import entry_match
from hour_budget import resize


class EntryAudit(unittest.TestCase):
    def test_only_permitted_pack_lane_and_side(self):
        ranks={('a','base','pos'):[(1,SimpleNamespace(side=-1))],
               ('a','trail','neg'):[(1,SimpleNamespace(side=0))]}
        seq=[('pos',('base','exit'))]
        self.assertEqual(entry_match(ranks,'b',1,seq),'no_rank')
        self.assertEqual(entry_match(ranks,'a',1,seq),'wrong_side')
        self.assertEqual(entry_match(ranks,'a',-1,seq),'matched')
        self.assertEqual(entry_match(ranks,'a',1,seq+[('neg',('trail',))]),'matched')

    def test_batch_and_open_exposure(self):
        rows=[(0,5,1.5,1),(1,20,-1,1),(10,15,-1,1),(10,16,1,1)]
        out=list(resize(rows,0,0,1,.1,0))
        self.assertEqual([x[3] for x in out],[1,1,.25,.25])

    def test_no_same_clock_or_prior_hour_leak(self):
        rows=[(0,5,.25,1),(5,60,1,1),(61,62,1,1)]
        self.assertEqual([x[3] for x in resize(rows,0,0,1,.1,0)],[1,1,1])

    def test_stress_changes_available_profit(self):
        rows=[(0,5,.25,1),(6,60,1,1)]
        self.assertAlmostEqual(list(resize(rows,0,0,1,.1,5))[1][3],.20)
