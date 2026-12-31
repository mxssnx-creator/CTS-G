"""Offline-only checks for lane identity and journal reconstruction."""
import os, tempfile; os.environ.setdefault("CTSG_RUNTIME_DIR", tempfile.mkdtemp(prefix="ctsg-test-"))      # never the log and state files of a live engine
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch, mock_open

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'/'pulse'))
import pulse_trader as pt
from exec_core import annotate_executions
import set_engine as se


class ExecTest(unittest.TestCase):
    def test_journal(self):
        desk=pt.Pulse.__new__(pt.Pulse)
        key=('set-A','path-A','BTC-USDT','LONG')
        now=time.time()-1000
        def row(i,pnl=1,**kwargs):
            return json.dumps(dict(t=now+i,symbol=key[2],side=key[3],set_id=key[0],
                                 exec_lane_id=key[1],client_id=str(i),pnl=pnl,**kwargs))
        rows=[row(i) for i in range(19)]+[row(1),row(55,ours=False)]
        def rebuild():
            with patch.object(pt,'downtime_intervals',return_value=[]), patch.object(pt.os.path,'exists',return_value=True), patch.object(desk,'cid_ours',return_value=True), patch('builtins.open',mock_open(read_data='\n'.join(rows))):
                desk._exec_boot()
            return desk.executed_core.verdict(key)
        self.assertEqual(rebuild()['closed'],19)
        self.assertFalse(rebuild()['qualified'])
        rows.append(row(20,-1,funding_usdt=-1))
        self.assertTrue(rebuild()['qualified'])
        self.assertEqual(rebuild()['loss'],2)
        self.assertEqual(desk.executed_core.verdict((*key[:3],'SHORT'))['closed'],0)
        rows.append(row(21,-30))
        self.assertFalse(rebuild()['qualified'])

    def test_prior_only(self):
        rows=[dict(t_in=i,t=i+1,symbol='BTC',set='A',execLaneId='a',tr={'dir':1},net=.1) for i in range(23)]
        rows[0]['t']=22
        annotate_executions(rows)
        self.assertFalse(rows[21]['coreResults']['qualified'])
        self.assertEqual(rows[22]['coreResults']['closed'],20)
        self.assertTrue(rows[22]['coreResults']['qualified'])

    def test_hold(self):
        self.assertEqual(se.parse_step_hold([True]*12,[1]*12)[1],5)
        self.assertEqual(min(se.HOLD_AUTO_LOW),5)
        self.assertEqual(min(se.HOLD_AUTO_HIGH),5)

if __name__=='__main__':
    unittest.main()
