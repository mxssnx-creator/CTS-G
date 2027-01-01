"""Profile isolation at every TP including widened manual grids."""
import json
from pathlib import Path
import unittest

import stage_eval as sim
import stage_grid as sg
import os, tempfile; os.environ.setdefault("CTSG_RUNTIME_DIR", tempfile.mkdtemp(prefix="ctsg-test-"))      # never the log and state files of a live engine
import pulse_trader as pulse

se=sim.se


def config():
    return dict(stageLastN=dict(enabled=True,parallel=['activity','stable03']),
                stratGeneral=True,stratIndications=False,stratSignals=False,
                setMinStep=2,setStepMax=6,setSlRatios=[1,1.5],directionMode='split',
                setGateConsistencyPf=0,minPfByStep=False,minPfStepAuto=False,
                positionCostPct=.1,histLookbackBars=10080)


class Profiles(unittest.TestCase):
    def test_exact_step_identity(self):
        book=sim.make_book()
        seen=set()
        cells=set()
        for st in book.by_idx:
            self.assertNotIn(st.id,seen)
            seen.add(st.id)
            cells.add(book.relation_cell(st))
            self.assertEqual(pulse.side_of_set_id(st.id),st.side)
            if st.source_idx<0:
                continue
            root=book.by_idx[st.source_idx]
            self.assertEqual(root.stage_profile,'primary')
            for attr in ('pack','side','kind','step','sl_ratio','trail_arm','trail_give','tp_pct','price_sl_pct'):
                self.assertEqual(getattr(st,attr),getattr(root,attr))
            self.assertIsNot(st.live,root.live)
            self.assertIsNot(st.hist,root.hist)
            self.assertNotEqual(se.sl_group(st),se.sl_group(root))
        self.assertEqual(len(seen),len(cells))
        self.assertEqual(len(seen),3*sum(s.source_idx<0 for s in book.by_idx))
        for step in range(2,33):
            names={s.stage_profile for s in book.by_idx if s.kind=='base' and s.step==step}
            self.assertEqual(names,{'primary','activity','stable03'})

    def test_stable_score_and_rolling_prefix(self):
        book=se.SetBook()
        book.load(config())
        s=next(st for st in book.by_idx if st.kind=='base' and st.stage_profile=='stable03')
        cf=se.cost_as_frac(book.cost_pct)
        values=[4*cf]*15+[.1*cf]*120
        times=[60*i for i in range(len(values))]
        h=book.grid_history(s,closes=times,entries=[t-1 for t in times],nets=values)
        self.assertEqual(h.lookback,480*60)
        w=h.grid.windows(0,0)[0]
        self.assertEqual((w.long,w.short,w.last),(12,0,0))
        mask=h.root.child_mask(w,0)
        for i in range(len(values)):
            prior=values[max(0,i-15):i]
            ok=i>=12 and round(1+.1*sum(v/cf for v in prior)/len(prior),4)>=1.27
            self.assertEqual(h.root.passes(w,0,times[i]),ok)
            self.assertEqual(bool(mask>>i & 1),ok)

    def test_evidence_and_reload(self):
        book=se.SetBook()
        c=config()
        book.load(c)
        root=next(s for s in book.by_idx if s.kind=='base' and s.source_idx<0)
        variants={s.stage_profile:s for s in book.by_idx if s.source_idx==root.idx}
        activity=variants['activity']
        legacy=variants['stable03']
        lane=book.grid_for(activity)
        self.assertEqual((lane.stress_bps,lane.half_size),(.5,4))
        self.assertEqual([lane.windows(k,10)[0].need for k in range(4)],[10,4,4,5])
        x=list(range(1,151))
        for st in (activity,legacy):
            h=book.grid_history(st,closes=x,entries=[t-.5 for t in x],nets=[.001]*len(x))
            st.exec_grid=h.evaluate(151,streams=True)
        self.assertTrue(activity.exec_grid.ready)
        self.assertFalse(legacy.exec_grid.ready)
        self.assertTrue(book.exec_lane_id(activity).startswith(activity.id+'/'))
        self.assertFalse(book.grid_for(legacy).path(legacy.id,book.exec_lane_id(activity)))
        activity.live.append(dict(pnl=-1.))
        book.register_exec_position(activity.id,book.exec_lane_id(activity),1)
        self.assertNotIn(root.id,book._held_exec_paths)
        self.assertNotIn(legacy.id,book._held_exec_paths)
        self.assertEqual(root.live,[])
        self.assertEqual(legacy.live,[])
        book.load(dict(c,stageLastN=dict(parallel=['stable03'])))
        self.assertNotIn(activity.id,book.sets)
        self.assertIn(activity.id,book.retired)
        book.load(c)
        self.assertIs(book.sets[activity.id],activity)
        self.assertTrue(activity.active)
        self.assertEqual(legacy.live,[])
        self.assertEqual(len(activity.live),1)

    def test_invalid_reload_is_atomic(self):
        book=se.SetBook()
        book.load(config())
        ids=list(book.sets)
        for bad in (['activity','activity'],['unknown'],True):
            with self.assertRaises(ValueError):
                book.load(dict(stageLastN=dict(parallel=bad)))
            self.assertEqual(ids,list(book.sets))

    def test_sl_calibration_by_tp_and_profile(self):
        book=se.SetBook()
        book.load(config())
        book.sl_auto_min=2
        sets=[s for s in book.by_idx if s.kind=='base' and s.side==1 and s.pack=='general']
        groups,_=se.fit_sl_groups(book,((s,[3,-1] if s.stage_profile=='activity' and s.step==5 else [-3,1]) for s in sets))
        self.assertTrue(groups)
        self.assertEqual({(k[0],k[-1]) for k in groups},{(5,'activity')})

    def test_variant_lock_and_positive_path_per_tp(self):
        book=se.SetBook()
        c=dict(config(),setStepMax=32)
        book.load(c)
        times=list(range(1,81))
        seen=set()
        for st in book.by_idx:
            k=(st.stage_profile,st.step,st.side)
            if st.kind!='base' or st.source_idx<0 or k in seen:
                continue
            h=book.grid_history(st,closes=times,entries=[t-.5 for t in times],nets=[.005]*len(times))
            st.exec_grid=h.evaluate(81,streams=True)
            self.assertTrue(st.exec_grid.ready,k)
            self.assertTrue(book.exec_lane_id(st).startswith(st.id+'/'))
            seen.add(k)
        self.assertEqual(seen,{(name,n,d) for name in ('activity','stable03') for n in range(2,33) for d in (-1,1)})
        locked=next(st.id for st in book.by_idx if st.stage_profile=='activity')
        book.load(dict(c,setLocks={locked:True}))
        self.assertEqual([st.id for st in book.by_idx if st.locked],[locked])
