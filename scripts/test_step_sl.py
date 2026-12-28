import unittest
from types import SimpleNamespace
import stage_eval as sg


def state(i,step=36,pack='a',side=1,kind='base',price=0):
    return SimpleNamespace(idx=i,id=str(i),step=step,pack=pack,kind=kind,side=side,
                           sl_ratio=1.,price_sl_pct=price)


class Stops(unittest.TestCase):
    def test_isolation(self):
        b=sg.se.SetBook()
        b.sl_auto_min=2
        sets=[state(0),state(1,37),state(2,pack='b'),state(3,side=-1),state(4,kind='exit'),
              state(5,kind='trail'),state(6,price=1),state(7,38)]
        learned,report=sg.se.fit_sl_groups(b,((s,[2,-1] if s.idx!=7 else [1,-2]) for s in sets))
        self.assertEqual(set(learned),{sg.se.sl_group(s) for s in sets[:5]})
        self.assertEqual(len(report),6)

    def test_boundary(self):
        b=sg.se.SetBook()
        b.sl_auto_min=2
        b.by_idx=[state(0)]
        now=1000*3600
        lo=now-b.history_bars()*60
        hi=now-b.lookback*60
        tapes=SimpleNamespace(by_set={0:([lo-1,lo,hi-1,hi],[],[-7.,2.,-1.,-7.])},cf=0)
        sg.AutoFloors(b,tapes)._apply_sl(b,now)
        self.assertEqual(b.step_sl_report[0]['orders'],2)
        self.assertEqual(b.step_sl_report[0]['pfIn'],2.)

    def test_reload_caps(self):
        b=sg.se.SetBook()
        cfg=dict(stratIndications=False,stratGeneral=True,setMinStep=2,setStepMax=4,
                 setSlRatios=[.5,1,1.5],slMaxByStep={'3':1})
        for limit in (1,1.5):
            cfg['slMaxByStep']={'3':limit}
            b.load(cfg)
            for kind in ('base','exit'):
                for step in (3,4):
                    self.assertEqual(max(s.sl_ratio for s in b.by_idx if s.step==step and s.kind==kind),
                                     limit if step==3 else 1.5)
