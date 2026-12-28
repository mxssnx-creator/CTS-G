"""Public historical market persistence. No network or account reads."""
import os
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"/"pulse"))
import market_store as store


class StoreTest(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env=patch.dict(os.environ,CTS_MARKET_DB=directory.name+"/test.db")
        env.start()
        self.addCleanup(env.stop)
        self.calls=[]

    def fetch(self,path,**query):
        start,end=query["startTime"],query["endTime"]+1
        self.calls.append((start,end))
        return [dict(time=t,open=1,high=2,low=.5,close=1,volume=1) for t in range(start,end,60000)]

    def test_only_holes_and_tail(self):
        store.history("A",60000,120000,self.fetch)
        store.history("A",180000,240000,self.fetch)
        self.calls.clear()
        expected=store.history("A",0,300000,self.fetch)
        self.assertEqual(self.calls,[(0,60000),(120000,180000),(240000,300000)])
        self.assertEqual(expected,store.history("A",0,300000,None))
        with store.database() as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(),("ok",))

    def test_partial_failure_resumes(self):
        def partial(*args,**kwargs):
            return self.fetch(*args,**kwargs)[:-1]
        with self.assertRaises(ValueError):
            store.history("A",0,240000,partial)
        store.history("A",0,240000,self.fetch)
        self.assertEqual(self.calls[-1],(180000,240000))
        with self.assertRaises(ValueError):
            store.history("A",0,240001,self.fetch)

    def test_shared_rate_gate(self):
        with ThreadPoolExecutor(4) as pool:
            stamps=sorted(pool.map(lambda _: (store.acquire(),time.monotonic())[1],range(5)))
        self.assertGreater(stamps[-1]-stamps[0],.30)
        store.throttle("60")
        store.throttle("2")
        with self.assertRaises(TimeoutError):
            store.acquire()
        with store.database() as db:
            self.assertGreater(db.execute("select cooldown from budget").fetchone()[0],time.time()+55)

    def test_tick_brackets_match_across_engines(self):
        import json
        from set_engine import SetLane,SetState,BarIndex
        ticks=[dict(id=str(i),s="A",T=t,p=p,q=1) for i,(t,p) in enumerate(
            [(100,100),(61000,100),(63000,102),(67000,98),(69000,100),(123000,100)])]
        path=Path(os.environ["CTS_MARKET_DB"]).with_suffix(".ndjson")
        path.write_text(json.dumps(ticks)+"\n")
        bars=[[100,100,100,100,1],[100,102,98,100,4]]
        self.assertEqual(store.attach_ticks(path,"A",bars,[0,60]),1)
        cfg=dict(entry_conf=.1,time_bars=5,scratch_bars=10,scratch_min=0,
                 cooldown=0,cost_pct=.1,honor_tp=True)
        for step,expected in [(3,"tp"),(5,"sl")]:
            st=SetState("s","general","1m",1,"",0,0,step=step,tp_pct=step*.001)
            for index in (None,BarIndex(bars)):
                row=SetLane(st,"A").scan(0,2,bars,[1,0],[1,0],True,cfg,[0],index)[0]
                self.assertEqual(row["reason"],expected)
            lane=SetLane(st,"A")
            lane.step(0,bars[0],1,1,True,cfg)
            self.assertEqual(lane.step(1,bars[1],0,0,True,cfg)["reason"],expected)
        bars[1]=[100,102,98,100,7]
        self.assertEqual(store.attach_ticks(path,"A",bars,[0,60]),0)

    def test_history_page(self):
        class Fake:
            def public(inner,path,params):
                return {"code":0,"data":self.fetch(path,**params)}
        query=dict(symbol='BTC-USDT',limit='3')
        page=store.closed_page(Fake(),'a',query,240000)
        self.assertEqual([x['time'] for x in page[2]['data']],[60000,120000,180000])
        store.closed_page(Fake(),'a',query,300000)
        self.assertEqual(self.calls[-1],(240000,300000))

if __name__=="__main__":
    unittest.main()
