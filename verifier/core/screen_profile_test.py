"""Offline regression checks for the selected x01 profile."""
import json
from pathlib import Path
import sys
import unittest

PULSE = Path(__file__).resolve().parents[2] / "server/pulse"
sys.path.insert(0, str(PULSE))
import core_engine
import core_lane
import x01_local
from pulse_trader import Contract


class Profile(unittest.TestCase):
    def test_minimum_and_age_checked_before_slot_assignment(self):
        from types import SimpleNamespace as NS
        from core_live import CoreLive
        candidates = [NS(symbol=s, bar_ms=60000, dir=1, set=NS(id="lane|test"))
                      for s in ("large","stale","missing","good")]
        refs = {"large":(60000, 5.), "stale":(60000,3.), "good":(60000,4.)}
        opened = []
        lane = NS(tick=lambda now: candidates, bars={}, selected=True,
                  paused=lambda *_: set(), stats={}, hour_floors={}, max_stack=1, nets={})
        engine = NS(lane=lane, lots={}, live_closes=[], cool={}, foreign=set(), pending={},
                    room=lambda:1, log=lambda _:None, open_lot=opened.append,
                    _each=lambda _,fn,rows:[fn(row.symbol) for row in rows])
        engine.lane_precheck = lambda c: x01_local.slot_check(
            c, Contract(c.symbol,1.,1.,0,2,2.),refs.get(c.symbol),
            90001 if c.symbol=="stale" else 90000,4.)
        CoreLive.enter_lane(engine,True)
        self.assertEqual(opened,["good"])

    def test_drift_releases_slot_before_leverage_or_submission(self):
        from types import SimpleNamespace as NS
        from unittest.mock import patch
        from core_live import CoreLive
        offered = [NS(symbol=s, bar_ms=60000, dir=1, set=NS(id="lane|test",step=2))
                   for s in ("moved", "ready", "extra")]
        lane = NS(tick=lambda now: offered, bars={}, selected=True,
                  paused=lambda *_: set(), stats={}, hour_floors={}, max_stack=1, nets={})
        opens, quotes = [], []
        def market(_, params):
            symbol = params["symbol"]
            quotes.append(symbol)
            tick = dict(symbol=symbol,time=62000,ask_price=1.005 if symbol=="moved" else 1.)
            return dict(data=dict(book_ticker=tick))
        engine = NS(lane=lane, lots={}, live_closes=[], cool={}, foreign=set(), pending={},
                    room=lambda:1, log=lambda _:None, open_lot=opens.append, lane_precheck=None,
                    _each=lambda _,fn,rows:[fn(row.symbol) for row in rows],
                    lane_quote_check=lambda c:x01_local.executable_check(c,(60000,1.),market))
        with patch("x01_local.time.time",return_value=63):
            CoreLive.enter_lane(engine,True)
        self.assertEqual(quotes,["moved","ready"])
        self.assertEqual(opens,["ready"])
        self.assertEqual(lane.stats["slotChecksRejected"],{"price drift":1})

    def test_entry_deadline_survives_late_fill_and_recovery(self):
        from core_live import hold_deadline
        self.assertEqual(hold_deadline(85000,60000,1,True),120000)
        self.assertEqual(hold_deadline(190000,60000,1,True),120000)
        self.assertEqual(hold_deadline(85000,60000,1,False),145000)
        self.assertEqual(hold_deadline(85000,0,1,True),145000)

    def test_entry_priority_and_late_delivery(self):
        from types import SimpleNamespace as NS
        settings = {"enabled":True, "preferShort":True}
        quick = (60,-1.5,1,"q",dict(step=4, hold=60))
        slower = (60,-2.,0,"s",dict(step=4, hold=240))
        self.assertLess(core_lane.entry_order(settings,*quick),core_lane.entry_order(settings,*slower))
        self.assertLess(core_lane.entry_order({},*slower),core_lane.entry_order({},*quick))
        runner = core_lane.LaneRunner(None, print)
        self.addCleanup(runner.close)
        runner.symbols = ["A"]
        runner.enabled = runner._ready = True
        runner.stages = settings
        runner._due = [NS(bar_ms=60000)]
        self.assertEqual(runner.tick(90001), [])

    def test_live_quote_guard(self):
        from types import SimpleNamespace as NS
        c = NS(symbol="DRV", bar_ms=60000, dir=1, set=NS(step=10))
        tick = dict(symbol="DRV", time=82000, ask_price=.3079, bid_price=.3063)
        def price(now=83000, ref=(60000, .3064)):
            return x01_local.entry_price(c, ref, tick, now)[0]
        self.assertEqual(price(), 0.)  # 49 bp adverse long
        c.dir = -1
        self.assertEqual(price(), .3063)
        self.assertEqual(price(ref=None), 0.)
        self.assertEqual(price(ref=(0, .3064)), 0.)
        self.assertEqual(price(85100), 0.)
        tick.update(time=91000)
        self.assertEqual(price(91000), 0.)
        tick.update(time=82000, bid_price=.3062)
        c.set.step = 2
        self.assertEqual(price(), 0.)  # exceeds five bp
        tick.update(bid_price=.3065)
        self.assertEqual(price(), .3065)
        tick.update(bid_price=.309)
        self.assertEqual(price(), 0.)  # apparently favorable short, outside range
        c.dir = 1
        c.set.step = 4
        tick.update(ask_price=.02056)
        self.assertEqual(price(ref=(60000, .02064)), 0.)  # 38.76 bp cheaper long
        tick.update(ask_price=.02063)
        self.assertEqual(price(ref=(60000, .02064)), .02063)
        tick.update(symbol="OTHER")
        self.assertEqual(price(), 0.)

    def test_open_never_enters_history(self):
        from unittest.mock import patch
        rows = [dict(time=i*60000,open=i,high=9,low=1,close=3,volume=1) for i in [3,2,1]]
        r = core_lane.LaneRunner(lambda *_: {"data":rows}, print)
        r.days, r.selected = 2/1440, True
        with patch("core_lane.time.time", return_value=181):
            r._fetch("X")
        self.assertEqual(r.entry_opens["X"], (180000, 3.))
        self.assertEqual(list(r.bars["X"].t), [60000,120000])

    def test_screened_timeframes(self):
        from unittest.mock import patch
        import numpy as np
        import strategy_core as sc
        r = core_lane.LaneRunner(None, print)
        r.load(json.loads((PULSE / "overlay-bingx-x01.json").read_text()), .001)
        r.symbols = ["X"]
        r._fetch = lambda _: None
        size = len(r.books)
        for minute in (603, 604, 605, 606, 610, 660):
            count = size if minute == 603 else sum(minute % b["lane"] == 0 for b in r.books)
            times = np.arange(minute)*60000
            r.bars["X"] = sc.Bars(times, *[np.ones(minute) for _ in range(5)])
            with patch("core_lane.time.time", return_value=minute*60+3), patch(
                    "core_lane.lane_book.entries", return_value=[]) as entries:
                r._work()
                self.assertEqual(r.stats["error"], "")
                self.assertEqual(entries.call_count, count)
                self.assertEqual(r.stats["warmed"], size)
        r._io.shutdown()

    def test_selected(self):
        overlay = json.loads((PULSE / "overlay-bingx-x01.json").read_text())
        r = core_lane.LaneRunner(None, print)
        r.load(overlay, .001)
        self.assertEqual(len(set(r.symbols)), 200)
        self.assertEqual(set(r.symbols), set(overlay["symbols"]))
        self.assertTrue(r.stages['enabled'])
        self.assertEqual(r.stages['maxBarRange'], 0)
        self.assertEqual(r.hour_floors, {"weak":1., "neutral":1.15, "strong":1.5})
        self.assertEqual(overlay['coreMaxLots'], 2)
        self.assertEqual(r.max_stack, 1)
        self.assertGreaterEqual(len(r.books), 10)
        self.assertGreaterEqual(len({b['steps'] for b in r.books}), 4)
        self.assertGreaterEqual(len({b['screen'] for b in r.books}), 3)
        self.assertTrue(any(b['hold'] < 240 for b in r.books))
        self.assertTrue(any(b['screen'][0] == 'regime' for b in r.books))
        for book in r.books:
            self.assertTrue(all(book[k] for k in ("axis", "block", "relate", "per_coin")))
            self.assertIn(book['stageFit']['endN'], (5,10,20,25))
            self.assertGreaterEqual(book['stageFit']['minPf'], 1.)
        for row in json.loads((PULSE / "x01_screen.json").read_text()):
            if not row.get('enabled', True):
                continue
            self.assertGreaterEqual(row['confirmation'][0],25)
            self.assertGreater(row['confirmation'][1],1.25)
            if "validation" in row:
                for sample in ("prior", "validation"):
                    count, normal, stressed = row[sample]
                    self.assertGreaterEqual(count, 20 if sample == "prior" else 10)
                    self.assertGreater(normal, 1)
                    self.assertLessEqual(stressed, normal)
            n,p,m,q,overall,stress = row["results"]
            self.assertGreaterEqual(n,20)
            self.assertGreaterEqual(m,10)
            self.assertGreater(min(p,q),1)
            self.assertGreater(overall,1.1)

    def test_technical_prefix_and_wilder(self):
        import numpy as np
        import technical_patterns as tp
        values = np.array([10.,11.,10.,12.,14.,13.,15.])
        self.assertAlmostEqual(tp.rsi(values, 5)[5], 100*5/7)
        self.assertEqual(tp.rsi(np.ones(20), 5)[-1], 50.)
        rng = np.random.default_rng(42)
        c = 100 + rng.normal(size=235).cumsum()
        cols = (np.arange(len(c)), c, c+.5, c-.5, c, rng.lognormal(size=len(c)))
        for n in tp.PERIODS:
            full = tp.technical(*cols,n)
            cut = tp.technical(*(x[:180] for x in cols),n)
            for name in tp.NAMES:
                np.testing.assert_array_equal(full[name][:180], cut[name])
                self.assertFalse(full[name][:2*n].any())
                self.assertTrue(np.isin(full[name], [-1,0,1]).all())

    def test_subtypes_and_replay(self):
        import screen_book
        rows = json.loads((PULSE / "x01_screen.json").read_text())
        books = screen_book.selected(.001, {})
        self.assertEqual(books, screen_book.selected(.001, {}, rows))
        subtypes = [b["subtype"] for b in books]
        self.assertIn("Top", subtypes)
        self.assertIn("General", subtypes)
        self.assertEqual(subtypes, sorted(subtypes, reverse=True))
        self.assertEqual(len(books), sum(row.get("enabled", True) for row in rows))
        self.assertTrue({"Micro", "Short"} <= {b["coordination"] for b in books})
        for row in rows:
            if row.get("subtype")=="Top":
                self.assertGreaterEqual(min(row["results"][4],row["prior"][1],row["validation"][1]),1.1)

    def test_closed_only_and_independent_guards(self):
        tape = [(i, 'A', 'ETH', 1, .01, i-1) for i in range(1,26)]
        tape.append((26, 'A', 'ETH', 1, -1, 25))
        self.assertEqual(core_lane.closed_pf(tape,24),0.)
        self.assertGreater(core_lane.closed_pf(tape,25),1.1)
        self.assertLess(core_lane.closed_pf(tape,26),1.)
        r = core_lane.LaneRunner(None, print)
        r.load(json.loads((PULSE / "overlay-bingx-x01.json").read_text()), .001)
        closes = [(i,"lane|x:a","ETH",1,-.01) for i in range(1,11)]
        closes += [(i,"lane|x:b","ETH",1,.02) for i in range(1,11)]
        closes += [(i,"lane|x:a","ETH",-1,.01) for i in range(1,11)]
        closes += [(20,"lane|x:a","ETH",1,1.)]
        self.assertEqual(r.paused(closes,12),{"lane|x:a|LONG"})
        self.assertEqual(r.paused(closes,20),set())

    def test_independent_cross_set_loss_guard_and_expiry(self):
        r = core_lane.LaneRunner(None, print)
        self.addCleanup(r.close)
        r.load({"laneBook": {"guardBySide": True, "sideGuardN": 2,
                             "sideGuardMinutes": 60}}, .001)
        rows = [(1, "lane|a", "A", -1, -.02), (2, "lane|b", "B", -1, .01),
                (2, "lane|c", "C", 1, .5), (3, "lane|d", "D", -1, .1)]
        paused = r.paused(rows, 2)
        self.assertEqual(paused, {"SHORT"})
        self.assertTrue(r.guarded("lane|third", -1, paused))
        self.assertFalse(r.guarded("lane|third", 1, paused))
        self.assertFalse(r.paused(rows, 3))
        self.assertFalse(r.paused(rows[:2], 3600001))
        tied = rows[:2] + [(1, "lane|e", "E", -1, .02)]
        self.assertFalse(r.paused(tied, 2))
        self.assertFalse(r.paused(tied[::-1], 2))

    def test_equal_fills_and_overlapping_trades(self):
        cfg = core_engine.CoreConfig(block_window=1, block_performing=1.1)
        events = [(10, 'a', 'SOL', 1, .01, 1), (10, 'a', 'ETH', 1, .01, 1),
                  (11, 'a', 'SOL', 1, -.02, 9), (12, 'a', 'SOL', 1, .03, 10)]
        block = core_engine.BlockOverall(cfg, [], events)
        self.assertEqual(block.by_level, {0: [.01, .01, -.02], 6: [.03]})

    def test_reversal_cache_matches_cold_and_corrected_bars(self):
        import numpy as np
        import screen_book
        import signal_sources
        rng = np.random.default_rng(42)
        o = 100 + rng.normal(size=350)
        c = o + rng.normal(size=len(o))
        columns = [np.arange(len(o)),o,np.maximum(o,c)+.2,np.minimum(o,c)-.2,c,abs(c)]
        for kind in ('trend-reversal-impulse','trend-reversal-psar','trend-reversal-confluence'):
            for start,end in ((0,200),(1,201),(20,230),(20,230),(50,70)):
                t,a,h,l,b,v = cols = [col[start:end].copy() for col in columns]
                if start == 20:
                    b[-2] = a[-2]
                expected = signal_sources.states(b.tolist(),kind,'long',h.tolist(),l.tolist(),v.tolist(),a.tolist(),t.tolist())
                actual = screen_book._reversals(('TEST',kind,5),kind,'long',cols)
                np.testing.assert_array_equal(actual,expected)

    def test_cached_profiles_match_separate_signal_runs(self):
        import numpy as np
        import screen_book
        import strategy_core as sc
        rng = np.random.default_rng(42)
        c = 100 + rng.normal(0, .1, 1800)
        o = np.r_[100, c[:-1]]
        b = sc.Bars(np.arange(len(c))*60000, o, np.maximum(o,c)+.02,
                    np.minimum(o,c)-.02, c, rng.lognormal(size=len(c)))
        cache = {}
        for source, name in (("micro", "s-failure:20"), ("micro", "lr-break:20"),
                             ("src", "rsi-momentum:long"), ("src", "trend-reversal-pullback:long")):
            args = ("TEST", b, source, name, 15)
            expected = screen_book.edges(*args)
            got = screen_book.edges(*args, cache)
            for x, y in zip(expected, got):
                np.testing.assert_array_equal(x, y)
        self.assertEqual(len(cache), 2)

    def test_incomplete_minute_history_cannot_qualify(self):
        import time
        now = int(time.time()//60)*60000
        rows = [dict(time=now-i*60000,open=1,high=2,low=.5,close=1,volume=1)
                for i in [1,2,4]]
        r = core_lane.LaneRunner(lambda *_: {'data':rows},print)
        r.selected = True
        r.days = 3/1440
        r._fetch("A")
        self.assertNotIn("A",r.bars)
        self.assertIn("incomplete",r.stats["error"])

    def test_block_does_not_read_interim_closes(self):
        r = core_lane.LaneRunner(None,print)
        tape = [(10,"a","ETH",1,.01,8),(20,"a","ETH",1,-.03,12)]
        block, record = r._judge(dict(block=True,relate=True),tape,15)
        self.assertEqual(block.tapes[("overall","*")],[(10,.01)])
        self.assertEqual(record,[])

    def test_patterns_are_causal(self):
        import numpy as np
        import micro_patterns
        rng = np.random.default_rng(42)
        o = 100 + rng.normal(size=400)
        c = o + rng.normal(size=len(o))
        columns = [np.arange(len(o))*60000,o,np.maximum(o,c)+.02,np.minimum(o,c)-.02,c,rng.lognormal(size=400)]
        for n in (4, 6, 8, 12, 16, 18, 20, 24):
            full = micro_patterns.patterns(*columns,n)
            cut = micro_patterns.patterns(*(x[:213] for x in columns),n)
            self.assertEqual(set(full),set(micro_patterns.FAMILIES))
            for key, values in full.items():
                self.assertTrue(np.isin(values,[-1,0,1]).all())
                np.testing.assert_array_equal(values[:213],cut[key])
                self.assertFalse(values[:n].any())

    def test_strategy_floors_and_account_limits_are_independent(self):
        import time
        from types import SimpleNamespace
        r = core_lane.LaneRunner(None, print)
        r.load(json.loads((PULSE / "overlay-bingx-x01.json").read_text()), .001)
        self.assertEqual((r.entry_pf,r.guard_pf),(1.,1.))
        now = time.time()
        r.stats['coins']=150
        engine=SimpleNamespace(lane=r, pending={},foreign=set(),_held_at=now*1000)
        self.assertEqual(x01_local.entry_blocks(engine,True,True,0.,0.,now,150),['equity','margin'])
        self.assertFalse(x01_local.entry_blocks(engine,True,True,2.75,2.75,now,150))
        engine.foreign.add('external')
        self.assertIn('foreign',x01_local.entry_blocks(engine,True,True,2.75,2.75,now,150))

    def test_micro_streams_use_distinct_exit_keys(self):
        import numpy as np
        import strategy_core as sc
        import lane_book
        rng = np.random.default_rng(9)
        c = 100 * np.exp(np.cumsum(rng.normal(0,.00045,120000)))
        o = np.r_[100., c[:-1]]
        bars = sc.Bars(np.arange(len(c))*60000,o,np.maximum(o,c)+.02,np.minimum(o,c)-.02,c,rng.lognormal(sigma=2,size=len(c)))
        r = core_lane.LaneRunner(None, print)
        r.load(json.loads((PULSE / "overlay-bingx-x01.json").read_text()),.001)
        import screen_book
        r.books = screen_book.selected(.001,r.flags,include_disabled=True)
        keys=set()
        for book in r.books:
            if book['screen'][0] == 'micro':
                rows=lane_book.entries({'TEST':bars},.001,book)
                keys.update(row['set'] for row in rows)
        self.assertGreaterEqual(len(keys),6,keys)
        self.assertTrue(all(any(f"|s{step}|" in key for key in keys) for step in (2,3,6,8,10)))
        self.assertEqual(len({(b['screen'],b['lane'],b['steps'],b['ratio'],b['trail'],b['hold']) for b in r.books}),len(r.books))

    def test_relate_uses_only_completed_recoveries(self):
        import lane_book
        runner = core_lane.LaneRunner(None, print)
        tape = []
        for i in range(30):
            tape.extend([(2, "set", str(i), 1, -.01, 1),
                         (4+i, "set", str(i), 1, .01, 3)])
        book = dict(relate=True, block=False)
        _, early = runner._judge(book, tape, 32)
        _, ready = runner._judge(book, tape, 33)
        self.assertEqual(lane_book.relate_mult(early, [-.01]), 1)
        self.assertEqual(lane_book.relate_mult(ready, [.01]), 1)
        self.assertEqual(lane_book.relate_mult(ready, [-.01]), 1.5)
        self.assertEqual(lane_book.relate_mult(ready, [-.01, -.01]), 2)

    def test_maximum_is_confirmed_per_side(self):
        from unittest.mock import Mock
        api = Mock()
        quote = dict(symbol="A", maxLongLeverage=75, maxShortLeverage=25,
                     longLeverage=75, shortLeverage=10)
        api.get.return_value = dict(code=0, data=quote)
        read = lambda side: x01_local.maximum_quote(api, "A", side, lambda: True)
        self.assertEqual(read("LONG"), quote)
        api.post.assert_not_called()
        self.assertIsNone(x01_local.maximum_quote(api, "A", "SHORT", lambda: False))
        api.post.assert_not_called()
        self.assertIsNone(read("SHORT"))
        self.assertEqual(api.post.call_count, 1)
        self.assertEqual(api.post.call_args.args[1], dict(symbol="A", side="SHORT", leverage=25))
        confirmed = dict(quote, shortLeverage=25)
        api.get.side_effect = [dict(code=-1), dict(code=0,data=quote), dict(code=0,data=confirmed)]
        self.assertEqual(read("SHORT"), confirmed)
        self.assertEqual(api.post.call_count, 2)

    def test_order_affordability(self):
        contract = Contract("A", .01, .01, 2, 2, 2.)
        quote = dict(symbol="A", longLeverage=10, shortLeverage=1,
                     availableLongVal=10, availableLongVol=10,
                     availableShortVal=10, availableShortVol=10)
        def check(margin, side="LONG", book=quote):
            return x01_local.affordable_size(contract, 1., 2.7498, margin,
                                            .025, 3., 4., side, book, .001)
        qty, reserved = check(.3)
        self.assertTrue(2 <= qty < 3)
        self.assertLessEqual(reserved, .3)
        self.assertEqual(check(.3-reserved), (0.,0.))
        self.assertEqual(check(.3, "SHORT"), (0.,0.))
        self.assertEqual(check(2.7498)[0], 2.02)
        self.assertEqual(check(2.7498)[0], check(.3)[0])
        for invalid in (0., -1., float("nan"), float("inf")):
            self.assertEqual(check(invalid), (0.,0.))
        for bad in ({}, dict(quote,symbol="B"), dict(quote,availableLongVol=1),
                    dict(quote,longLeverage=0), dict(quote,availableLongVal="nan")):
            self.assertEqual(check(2.,book=bad), (0.,0.))

    def test_minimum_and_cap(self):
        contract = Contract('TEST', 1., 1., 0, 3, 2.)
        for px in (.001,.17,.99,1.,2.,3.,5.):
            for mult in (1.,1.5,2.):
                q = x01_local.size(contract,px,12.,.025,mult,4.)
                self.assertTrue(q == 0 or 2. <= q*px <= 4.)
        self.assertEqual(x01_local.size(contract,5.,12.,.025,1.,4.),0)
        self.assertGreater(x01_local.size(contract,.01,100.,.025,1.5,4.),
                           x01_local.size(contract,.01,100.,.025,1.,4.))


if __name__ == "__main__":
    unittest.main()
