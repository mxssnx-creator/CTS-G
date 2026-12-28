import unittest
import tempfile
from pathlib import Path
from relate_engine import RelateBook, clean_configs

ID=dict(config='exec1',symbol='BTC-USDT',side='LONG',indication='trend',strategy='base',
        coordination='Exec',lane='pos',range='micro',step=1,set='a')
CFG=dict(id='auto',enabled=True,autoLoss=True,trigger='loss',steps=5,ratio=.4,minTrades=200,
         lastN=200,minPf=1.1,sources=['config'],maxSlRatio=1.25,maxLossRun=5)

class Recovery(unittest.TestCase):
    def setUp(self):
        self.book=RelateBook([CFG])
        self.i=0

    def ask(self, identity=ID, sl=.005, core=True):
        return self.book.decide(identity,2*self.i,sl,.01,qualified=True,core_qualified=core)

    def settle(self,v):
        rec=self.ask()
        self.assertTrue(self.book.close(rec,str(self.i),2*self.i+1,v,accepted=True,final=True))
        self.i+=1
        return rec['total']

    def test_exact_window_cap_and_reset(self):
        for v in ([.02,-.01]*100):
            self.assertEqual(self.settle(v),1.)
        self.assertEqual(self.ask(core=False)['total'],1.)
        self.assertAlmostEqual(self.ask()['total'],1.4)
        self.assertAlmostEqual(self.ask(sl=.01)['total'],1.2)
        for k,v in [('symbol','ETH-USDT'),('side','SHORT'),('lane','rev'),('config','exec2'),('set','b'),('step',2)]:
            self.assertEqual(self.ask(dict(ID,**{k:v}))['total'],1.)
        for _ in range(5): self.settle(-.001)
        self.assertEqual(self.ask()['total'],1.)
        self.settle(.02)
        self.settle(-.001)
        self.assertEqual(self.ask()['total'],1.)  # historical six still in the window

    def test_active_parallel_and_restart(self):
        configs=[CFG,dict(CFG,id='skip',active=1)]
        self.book=RelateBook(configs)
        for v in [-.001,-.001,.03,.03]*50: self.settle(v)
        self.settle(-.001)
        self.assertEqual(sum(p['parts']['config']['extra']>0 for p in self.ask()['policies'].values()),1)
        self.settle(-.001)
        self.assertEqual(sum(p['parts']['config']['extra']>0 for p in self.ask()['policies'].values()),2)
        with tempfile.TemporaryDirectory() as d:
            self.book.path=str(Path(d)/'state.json')
            self.book.save()
            before=self.ask()
            self.book=RelateBook(configs,self.book.path)
            self.assertEqual(before,self.ask())
            self.book.path=None
        self.settle(.03)
        self.assertEqual(self.ask()['total'],1.)

    def test_unknown_and_insufficient_conditional_evidence(self):
        for v in [.01]*199+[-.002]: self.settle(v)
        self.assertEqual(self.ask()['total'],1.)
        self.settle(None)
        for v in [.02,-.01]*30: self.settle(v)
        self.assertEqual(self.ask()['total'],1.)

    def test_legacy_loss_keeps_full_pre_run_window(self):
        self.book=RelateBook([dict(CFG,autoLoss=False)])
        for v in [.01]*200+[-.002]: self.settle(v)
        self.assertAlmostEqual(self.ask()['total'],1.4)

    def test_refuse_pooled_short_or_unsafe_policy(self):
        for patch in [dict(sources=['overall']),dict(minTrades=199),dict(maxLossRun=6),dict(maxLossRun=0),dict(active=5)]:
            with self.assertRaises(ValueError): clean_configs([dict(CFG,**patch)])
