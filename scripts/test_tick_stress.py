import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from tick_stress import entries, replay, runs


class Prints(unittest.TestCase):
    def play(self,t,p,d=1):
        return replay(np.array(t),np.array(p),([0],[d]),[.002])[0][0]

    def test_net_steps(self):
        for d in (-1,1):
            t=np.array([1,2,3])
            for move,reason,net in ((.21,'tp',.001),(-.26,'sl',-.0037)):
                p=np.array([100.,100.+.2*d,100.+move*d])
                result=replay(t,p,([0],[d]),[.001],1.5,cost=.0011,net_steps=True)
                x,v,why=result[0][0]
                self.assertEqual((x,why),(3,reason))
                self.assertAlmostEqual(v,net)

    def test_short_excursion_inside_second(self):
        for d in (-1,1):
            x,v,why=self.play([100,101,102],[100,100+.2*d,100-d],d)
            self.assertEqual((x,why),(101,'tp'))
            self.assertAlmostEqual(v,.001)

    def test_adverse_tie_and_gap(self):
        x,v,why=self.play([100,101,101],[100,101,99])
        self.assertEqual((x,why),(101,'sl'))
        self.assertAlmostEqual(v,-.011)

    def test_timeout_and_unfinished(self):
        self.assertIsNone(self.play([200,300199],[100,100]))
        self.assertEqual(self.play([200,300199,300500],[100,100,100]),(300500,-.001,'time'))

    def test_overlap_and_missing_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'X.ticks.ndjson'
            a=[dict(s='X',id=i,T=i,p=1,q=1) for i in [1,2,4]]
            p.write_text(json.dumps(a[:2])+'\n'+json.dumps(a[1:]))
            self.assertEqual([len(x) for x in runs(p)],[2,1])
            with p.open('a') as f:
                f.write('\n'+json.dumps([dict(a[1],q=2)]))
            with self.assertRaises(ValueError):
                list(runs(p))

    def test_no_invented_candles(self):
        t=np.arange(160)*500
        p=100+t*.00001
        i,_=entries(t,p,np.ones(len(p)),1000)
        self.assertGreater(len(i),0)
        self.assertEqual(len(entries(t*4,p,np.ones(len(p)),1000)[0]),0)

    def test_deadline_tie(self):
        x,v,why=self.play([1,300001,300001],[100,101,99])
        self.assertEqual((x,why),(300001,'sl'))
        self.assertAlmostEqual(v,-.011)

    def test_one_interval_latency(self):
        t=np.arange(160)*500
        p=100+t*.00001
        idx,d=entries(t,p,np.ones(len(p)),1000)
        changed=p.copy()
        changed[idx[0]-2:]=1
        ii,dd=entries(t,changed,np.ones(len(p)),1000)
        self.assertEqual((idx[0],d[0]),(ii[0],dd[0]))
