#!/usr/bin/env python3
"""Independent, causal oracle for disjoint windows and Exec attribution."""
from dataclasses import asdict
from collections import OrderedDict
from datetime import date
import json
import math
from pathlib import Path
import pickle
import bisect
import random
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "pulse"))
import os, tempfile; os.environ.setdefault("CTSG_RUNTIME_DIR", tempfile.mkdtemp(prefix="ctsg-test-"))      # never the log and state files of a live engine
import pulse_trader as pt
import set_engine as se
import stage_grid as sg
import auto_set_pf
import fastcore
from indication_extra import (CTS_C_TECHNICAL, THIN_INDICATOR_SETTINGS, bollinger_reclaim, keltner_cross,
                              resolve, rsi_trend_reclaim, sar_retest, sar_signal, sar_state)
from stage_eval import AutoFloors, Tapes, execute, fill_net, gate_metrics, grid_at, lane_cfg, relation_rows, replay_lane


def plain(grid, rows, now, lookback, floor):
    counts = [[0, 0, 0, 0.0, 0.0, 0] for _ in sg.STAGES]
    choices = {}

    def evidence(tape, decision, w):
        seen = [rows[i][2] for i in tape if decision - lookback <= rows[i][0] < decision]
        if len(seen) < w.need:
            return False, None
        long = seen[-w.need:len(seen)-w.short-w.last] if w.long else []
        short = seen[len(seen)-w.short-w.last:len(seen)-w.last]
        last = seen[-w.last:] if w.last else []

        def meets_floor(block, negative=False):
            gain = math.fsum(x for x in block if x > 0)
            loss = math.fsum(-x for x in block if x < 0)
            if negative:
                gain, loss = loss, gain
            threshold = floor(decision) if callable(floor) else floor
            return gain > 0 and gain >= threshold * loss

        if long and not meets_floor(long):
            return True, None
        negative_short = w.short_mode == "negative"
        if short and not meets_floor(short, negative_short) or (negative_short and math.fsum(short) >= -1e-12):
            return True, None
        net = math.fsum(last)
        negative_last = w.last_mode == "negative"
        if last and (not meets_floor(last, negative_last) or
                not (net < -1e-12 if negative_last else net > 1e-12)):
            return True, None
        values = long + short + last
        if not meets_floor(values):
            return True, None
        return True, (len(values), math.fsum(x for x in values if x > 0), math.fsum(-x for x in values if x < 0))

    def walk(tape, path):
        depth = len(path)
        for w in grid.windows(depth, path[0].long if path else 0):
            n, full, passes, gain, loss, orders = counts[depth]
            counts[depth][0] += 1
            complete, ev = evidence(tape, now, w)
            counts[depth][1] += complete
            if ev is None:
                continue
            counts[depth][2] += 1
            counts[depth][3] += ev[1]
            counts[depth][4] += ev[2]
            counts[depth][5] += ev[0]
            next_path = (*path, w)
            history = tuple(i for i in tape if evidence(tape, rows[i][1], w)[1] is not None)
            choices[next_path] = tuple(rows[i] for i in history if now - lookback <= rows[i][0] < now)
            if len(next_path) < len(sg.STAGES):
                walk(history, next_path)
    walk(tuple(range(len(rows))), ())
    return counts, choices


class StageGridTest(unittest.TestCase):
    def test_dated_replay_and_stage_scores_only_repeat_changed_work(self):
        window = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        book = se.SetBook()
        book.load({
            "stageLastN": {"base": {**window, "long": [10]},
                           **{s: {**window, "longModes": ["none"]} for s in sg.STAGES[1:]}},
            "histKeepLastComplete": True, "histLookbackAuto": False, "histLookbackBars": 120,
            "histMinBars": 60, "minPfStepAuto": False, "setMinStep": 4, "setStepMax": 5,
            "stratIndications": False, "stratTrailing": False, "exitSets": False,
            "setSlRatios": [1.0], "directionMode": "both",
        })
        names = "AAA-USDT", "BBB-USDT"
        now = 48 * 3600.0 + 120
        bars = [[100.0, 102.0, 99.0, 100.0 + i * .01, 1.0] for i in range(120)]
        for symbol in names:
            book.ingest_bars(symbol, bars, last_t=now - 60)
        first, second = book.by_idx
        replayed, scheduled = [], []

        def replay(symbol, output, decision, on_step=None):
            replayed.append(symbol)
            market, _ = book._replay_market()
            for st in book.by_idx:
                gross = .02 if st is second else .02 * market[symbol][70][4]
                output[st.id].extend(
                    dict(t=now - 50 * i - names.index(symbol), symbol=symbol, side="LONG",
                         pnl=gross, pnl_pct=gross, hold_s=15, reason="fixture", set_id=st.id)
                    for i in range(40, 0, -1)
                )
            return {}

        book._replay_symbol = replay
        book._prefetch_replay = lambda view, symbols, when: scheduled.append(tuple(symbols))
        with patch.object(book, "grid_history", wraps=book.grid_history) as scoring:
            book.replay_all(now=now)
            self.assertTrue(book.progress.ready)
            self.assertTrue(first.exec_grid.ready)
            previous = first.exec_grid
            book.replay_all(now=now + 2)
            self.assertEqual(replayed, list(names))
            self.assertEqual(scoring.call_count, 2)
            self.assertIs(first.exec_grid, previous)
            self.assertEqual(first.score_at, now + 2)

            corrected = [list(row) for row in bars]
            corrected[70][4] = 2.0
            book.ingest_bars(names[0], corrected, last_t=now - 60)
            book.replay_all(now=now + 3)
            self.assertEqual(replayed, [*names, names[0]])
            self.assertEqual([call.args[0] for call in scoring.call_args_list[2:]], [first])
            self.assertNotEqual(first.exec_grid.evidence, previous.evidence)
            self.assertEqual(scheduled, [names, (), names[:1]])

            book.replay_all(now=now + 3 * 3600)
            self.assertEqual(replayed, [*names, names[0]])
            self.assertEqual(scoring.call_count, 5)
            self.assertFalse(first.exec_grid.ready)
            self.assertEqual(first.n, 0)

    def test_grid_query_reuses_the_same_visible_evidence_until_it_expires(self):
        small = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        book = se.SetBook()
        book.load({"histLookbackBars": 120, "histLookbackAuto": False,
                   "stageLastN": {"base": {**small, "long": [10]},
                                  **{s: {**small, "longModes": ["none"]} for s in sg.STAGES[1:]}}})
        st = book.by_idx[0]
        now = 48 * 3600.0
        closes = [now - 60 * i for i in range(73, 0, -1)]
        entries = [t - 30 for t in closes]
        gross = [.01] * len(closes)
        tapes = SimpleNamespace(by_set={st.idx: (closes, entries, gross)}, cf=.001)

        with patch.object(book, "grid_history", wraps=book.grid_history) as history:
            first = grid_at(book, tapes, st, now)
            self.assertTrue(first.ready)
            self.assertIs(grid_at(book, tapes, st, now + 1, streams=False), first)
            self.assertEqual(history.call_count, 1)
            shifted = grid_at(book, tapes, st, now + 3 * 3600)
            self.assertFalse(shifted.ready)
            self.assertEqual(shifted.counts[0].sample_full, 0)
            self.assertEqual(history.call_count, 1)
            tapes.by_set[st.idx] = closes, entries, [-.01] * len(closes)
            self.assertFalse(grid_at(book, tapes, st, now).ready)
            self.assertEqual(history.call_count, 2)

    def test_grid_query_reuses_auto_fits_across_hourly_history_rebuilds(self):
        small = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        book = se.SetBook()
        book.load({"histLookbackBars": 3000, "histLookbackAuto": False,
                   "minPfStepAuto": True, "setMinStep": 4, "setStepMax": 4,
                   "stageLastN": {"base": {**small, "long": [10]},
                                  **{s: {**small, "longModes": ["none"]} for s in sg.STAGES[1:]}}})
        self.assertTrue(book.grid_auto_enabled())
        st = book.by_idx[0]
        now = 48 * 3600.0
        closes = [now - 60 * i for i in range(73, 0, -1)]
        entries = [t - 30 for t in closes]
        gross = [.02 if i % 7 else -.001 for i in range(len(closes))]
        tapes = SimpleNamespace(by_set={st.idx: (closes, entries, gross)}, cf=.001)
        fit_calls = []
        original = auto_set_pf.fit

        def record(pairs, *args):
            fit_calls.append(tuple(pairs))
            return original(pairs, *args)

        with patch.object(auto_set_pf, "fit", side_effect=record), fastcore.python_only():      # counts the Python walk's fits
            grid_at(book, tapes, st, now)
            first_count = len(fit_calls)
            self.assertGreater(first_count, 0)
            # The next hourly query rebuilds StageHistory, but these exact
            # training rows and their policy are unchanged.
            grid_at(book, tapes, st, now + 3600)
            self.assertEqual(len(fit_calls), first_count)

    def test_grid_query_keeps_the_history_while_no_order_closes_at_minute_cycles(self):
        """Once the oldest visible close is older than the drawdown limit the clock key is the time itself, so the query
        cannot be reused at 1-minute cycles; the StageHistory (closed slice and rules only) is kept and evaluated again,
        and every answer equals a history built from nothing."""
        small = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        book = se.SetBook()
        book.load({"histLookbackBars": 3000, "histLookbackAuto": False, "setMaxDdtHours": 2,
                   "stageLastN": {"base": {**small, "long": [10]},
                                  **{s: {**small, "longModes": ["none"]} for s in sg.STAGES[1:]}}})
        st = book.by_idx[0]
        now = 48 * 3600.0
        closes = [now - 60 * i for i in range(200, 0, -1)]
        entries = [t - 30 for t in closes]
        gross = [.02 if i % 5 else -.012 for i in range(len(closes))]
        tapes = SimpleNamespace(by_set={st.idx: (closes, entries, gross)}, cf=.001)
        params = book.stage_params(st.pack, st)
        self.assertEqual(book.grid_clock_key(params, now, closes[0])[1], now, "the probe needs the per-minute clock")

        def summary(result):
            return (tuple(asdict(c) for c in result.counts), str(result.path), result.ready)

        with patch.object(book, "grid_history", wraps=book.grid_history) as history:
            answers = [grid_at(book, tapes, st, now + 60 * k, streams=False) for k in range(3)]
            self.assertEqual(history.call_count, 1)
        for k, answer in enumerate(answers):
            fresh = SimpleNamespace(by_set=tapes.by_set, cf=tapes.cf)
            self.assertEqual(summary(answer), summary(grid_at(book, fresh, st, now + 60 * k, streams=False)))

    def test_shared_auto_fit_survives_closes_appended_after_its_training_stop(self):
        """A fit reads the tape's members before its training stop only; a rebuilt history with later closes appended
        reuses it from the shared cache and gets the floor a history without the cache fits."""
        rng = random.Random(1218)
        rows = [(i * 300.0, i * 300.0 - 10, rng.choice((.022, .019, -.010, -.041, .015, -.005))) for i in range(140)]
        grid = sg.StageGrid.from_settings({})
        policy = sg.WindowAuto(1.12, 12, (1.1, 1.25, 1.5, 2.0, 3.0), .01, 0.0)
        when = 11 * 3600 + 30                      # training stop: the 132 closes before 11:00
        cache, fit_calls, original = OrderedDict(), [], auto_set_pf.fit

        def record(pairs, *args):
            fit_calls.append(tuple(pairs))
            return original(pairs, *args)

        with patch.object(auto_set_pf, "fit", side_effect=record):
            shorter = sg.StageHistory(grid, *zip(*rows[:134]), 4 * 3600, lambda _: 1.12, window_auto=policy,
                                      floor_cache=cache, floor_offset=0)
            value = shorter.root.floor(4, 2, "pf", when)
            self.assertEqual(len(fit_calls), 1)
            longer = sg.StageHistory(grid, *zip(*rows), 4 * 3600, lambda _: 1.12, window_auto=policy,
                                     floor_cache=cache, floor_offset=0)
            self.assertEqual(longer.root.floor(4, 2, "pf", when), value)
            self.assertEqual(len(fit_calls), 1)
        alone = sg.StageHistory(grid, *zip(*rows), 4 * 3600, lambda _: 1.12, window_auto=policy)
        self.assertEqual(alone.root.floor(4, 2, "pf", when), value)

    def test_base_floor_cap_lowers_only_the_base_stage(self):
        """baseMinPfByStep: the Base windows (the walk's root tape) ask at most the cap, every later stage keeps the Set's own floor, and a
        history without the cap answers exactly as before."""
        rng = random.Random(1220)
        rows = [(i * 300.0, i * 300.0 - 60, rng.choice((.010, .009, .008, -.012, -.010))) for i in range(400)]
        grid = sg.StageGrid.from_settings({})
        now = 400 * 300.0 + 30
        plain = sg.StageHistory(grid, *zip(*rows), 30 * 3600, lambda _: 1.5).evaluate(now)
        again = sg.StageHistory(grid, *zip(*rows), 30 * 3600, lambda _: 1.5, base_floor_cap=None).evaluate(now)
        self.assertEqual([asdict(c) for c in plain.counts], [asdict(c) for c in again.counts])
        seen = []
        original = sg._Tape.floor

        def record(tape, *args):
            value = original(tape, *args)
            seen.append((tape.base_cap is not None and args[2] != "negative", value))   # a negative window asks no minimum PF: it keeps the Set's floor
            return value

        with patch.object(sg._Tape, "floor", record):
            capped = sg.StageHistory(grid, *zip(*rows), 30 * 3600, lambda _: 1.5, base_floor_cap=1.05).evaluate(now)
        self.assertGreater(capped.counts[0].qualified, plain.counts[0].qualified, "the probe must let more Base windows pass")
        self.assertTrue(any(base for base, _ in seen) and any(not base for base, _ in seen), "both stages must be asked")
        self.assertTrue(all(value <= 1.05 for base, value in seen if base))
        self.assertTrue(all(value == 1.5 for base, value in seen if not base))

    def test_ten_second_tapes_keep_physical_holds_ids_and_exact_fill_cost(self):
        book = se.SetBook(frame="10s")
        book.load({"stratGeneral": True, "stratIndications": False, "stratTrailing": False,
                   "exitSets": False, "setMinStep": 1, "setStepMax": 1, "setPriceDistanceGrid": True,
                   "setPriceSlDistances": [.1, .15, .55, .8, .83], "slPriceFloorByStep": {1: .1}})
        self.assertEqual(book.price_sl_distances, [.1, .15, .55, .8])
        self.assertTrue(all(st.tf == "10s" and ":10s:" in st.id for st in book.by_idx))
        st = book.by_idx[0]
        st.hold_bars = 1
        candles = [[100, 100.01, 99.99, 100, 1]] * 9
        cfg = lane_cfg(book, 10)
        got = replay_lane(st, "BTC-USDT", 10).scan(0, 9, candles, [1] * 9, [1.0] * 9, True, cfg, (0,), se.BarIndex(candles))[0]
        self.assertEqual((got["entry_i"], got["exit_i"], got["hold_s"]), (0, 6, 60))
        with patch.dict(os.environ, {"CTS_REPLAY_BAR_SECONDS": "10"}):
            tapes = Tapes(book, ["BTC-USDT"], {"BTC-USDT": list(range(0, 90, 10))},
                          {"BTC-USDT": (0, {}, {}, {s.idx: ([0], [6], [0.0]) for s in book.by_idx})})
        self.assertEqual(tuple(map(list, tapes.by_set[st.idx])), ([70.0], [10.0], [0.0]))
        self.assertEqual(len(tapes.window(st.idx, 70, 3600, 1)[0]), 0)
        self.assertEqual(len(tapes.window(st.idx, 80, 3600, 1)[0]), 1)
        self.assertAlmostEqual(fill_net(.01, 100, 101, .0015, .00075), .01 - .00075 * 2.01)

    def test_gate_archive_only_restores_proven_empty_intervals(self):
        from fetch_10s_archive import epoch, read_gate
        day, end = date(2026, 11, 1), date(2026, 11, 2)
        t = epoch(day)
        observed = {t: [t * 1000, 100, 102, 99, 101, 2],
                    t + 20: [(t + 20) * 1000, 101, 103, 100, 102, 4]}
        minute = {t: [t * 1000, 100, 103, 99, 102, 6]}
        cases = ((6, 4), (7, 0))
        for volume, want in cases:
            with self.subTest(volume=volume):
                minute[t][-1] = volume
                with patch("fetch_10s_archive.gate_rows", side_effect=[(dict(observed), []), (minute, [])]):
                    got, _, confirmed = read_gate(Path("."), "BTC-USDT", day, end)
                self.assertEqual(confirmed, want)
                if want:
                    self.assertEqual(got[t + 10], [(t + 10) * 1000, 101, 101, 101, 101, 0.0])
                else:
                    self.assertNotIn(t + 10, got)

    def test_base_floor_cap_reaches_only_the_listed_steps(self):
        small = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        grid = {"stageLastN": {"base": {**small, "long": [10]}, **{s: {**small, "longModes": ["none"]} for s in sg.STAGES[1:]}}}
        book = se.SetBook()
        book.load({**grid, "setStepMax": 6, "baseMinPfByStep": {"2": 1.03, "4": 0.5, "x": 2}})
        self.assertEqual(book.base_pf_by_step, {2: 1.03, 4: 1.01})
        seen = {}
        original = sg.StageHistory.__init__

        def record(history, *args, **kwargs):
            original(history, *args, **kwargs)
            seen[id(history)] = history.base_floor_cap

        base = [st for st in book.by_idx if st.kind == "base"]
        with patch.object(sg.StageHistory, "__init__", record):
            for st in base:
                cap = book.grid_history(st, closes=[1.0], entries=[0.5], nets=[0.01]).base_floor_cap
                self.assertEqual(cap, book.base_pf_by_step.get(book.step_bucket(st)))
        self.assertTrue(any(book.step_bucket(st) == 2 for st in base) and any(book.step_bucket(st) == 5 for st in base))
        book.load({**grid, "setStepMax": 6})
        self.assertEqual(book.base_pf_by_step, {})

    def test_signal_cache_compresses_and_skips_an_unchanged_write(self):
        with tempfile.TemporaryDirectory() as dirname:
            file = Path(dirname) / "signal.pkl"
            entries = {i: {"same-pack": (1, .8, "identical signal")} for i in range(400)}
            data = {"BTC-USDT": entries}
            legacy = pickle.dumps({"v": se.SIG_CACHE_VERSION, "salt": 7, "symbols": data}, protocol=5)
            file.write_bytes(legacy)
            self.assertEqual(se.load_signal_cache(str(file), 7), data)
            book = se.SetBook()
            book.sig_cache_path = str(file)
            book._sig_meta["salt"] = 7
            book._sig_cache.update(data)
            writes = []

            def queued(*, target, **options):
                writes.append(target)
                return SimpleNamespace(start=lambda: None)

            with patch.object(se.threading, "Thread", side_effect=queued):
                book._save_sig_cache_maybe(force=True)
                book._save_sig_cache_maybe(force=True)
                self.assertEqual(len(writes), 1)
                writes[0]()
                self.assertLess(file.stat().st_size, len(legacy) / 2)
                self.assertEqual(se.load_signal_cache(str(file), 7), data)
                with patch.object(se.time, "time", return_value=book._sig_meta["saved_at"] + 601):
                    book._save_sig_cache_maybe()
                    self.assertEqual(len(writes), 1)
                    book._publish_signal_cache("BTC-USDT", entries, {0: entries[0]})
                    book._save_sig_cache_maybe()
                self.assertEqual(len(writes), 2)
                writes[1]()
            self.assertEqual(se.load_signal_cache(str(file), 7), {"BTC-USDT": {0: entries[0]}})
            file.write_bytes(file.read_bytes()[:-4])
            self.assertEqual(se.load_signal_cache(str(file), 7), {})

    def test_rule_reload_discards_in_flight_tape_and_scores_the_complete_universe(self):
        block = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        config = {"stageLastN": {"base": {**block, "long": [10]},
                                  **{s: {**block, "longModes": ["none"]} for s in sg.STAGES[1:]}},
                  "histKeepLastComplete": True, "histLookbackAuto": False, "histLookbackBars": 240,
                  "histMinBars": 60, "minPfStepAuto": False, "setMinStep": 4, "setStepMax": 4,
                  "stratIndications": False, "stratTrailing": False, "exitSets": False,
                  "setSlRatios": [1.0], "directionMode": "both"}
        changed = {**config, "lastNBasis": "count"}
        book = se.SetBook()
        book.load(config)
        names = ("AAA-USDT", "BBB-USDT")
        now = 48 * 3600.0
        book.bars = {s: [[100.0, 102.0, 99.0, 101.0, 1.0]] * 120 for s in names}
        calls = []
        change_during_replay = False

        def replay(symbol, rows, decision, on_step=None):
            calls.append(symbol)
            for st in book.by_idx:
                rows[st.id].extend(dict(t=decision - 120 * i - names.index(symbol) * 60,
                                        symbol=symbol, side="LONG", pnl=.019, pnl_pct=.02,
                                        hold_s=30, reason="fixture", set_id=st.id)
                                   for i in range(40, 0, -1))
            if change_during_replay:
                book.load(changed)
            return {}

        book._replay_symbol = replay
        book.replay_all(now=now, expected_symbols=names)
        st = book.by_idx[0]
        self.assertTrue(st.exec_grid.ready)
        self.assertTrue(book.progress.ready)

        change_during_replay = True
        book.replay_all(now=now, expected_symbols=names)
        change_during_replay = False
        self.assertEqual(calls, [*names, names[0]])
        self.assertFalse(book._hist_rows)
        self.assertIsNone(st.exec_grid)
        self.assertTrue(book._lookback_pending)

        book.replay_all(now=now, symbols=names[:1], expected_symbols=names)
        self.assertFalse(book.progress.ready)
        self.assertEqual(book.progress.sets_done, 0)
        self.assertIsNone(book.pick_any(st.pack))
        book.load(changed)  # A routine reload must leave the fixed-window rebuild pending.
        self.assertTrue(book._lookback_pending)
        book.replay_all(now=now, symbols=names[1:], expected_symbols=names)
        self.assertFalse(book.progress.ready)
        book.replay_all(now=now, symbols=names[:1], expected_symbols=names)
        self.assertTrue(book.progress.ready)
        self.assertFalse(book._lookback_pending)
        self.assertEqual(st.n, 80)
        self.assertTrue(st.exec_grid.ready)

    def test_auto_pf_refits_when_late_training_closes_arrive(self):
        book = se.SetBook()
        book.load({"stageLastN": {}, "minPfByStep": True, "minPfStepAuto": True,
                   "setMinStep": 4, "setStepMax": 4, "stratIndications": False, "setSlRatios": [1.0]})
        st = next(st for st in book.by_idx if st.kind == "base")
        symbol, hour = "BTC-USDT", float(48 * 3600)
        rows = [(hour - (100 - i) * 60, symbol, "LONG", .005, .006, 30, "tp", st.id) for i in range(103)]
        book._hist_rows[symbol] = {st.id: rows[:70]}
        book._hist_replay_bar_at[symbol] = rows[69][0] - se.BAR_S
        with book._lock:
            book._learn_grid_floors((symbol,), hour + 15)
            incomplete = book._grid_auto_models[st.id]
            book._hist_rows[symbol] = {st.id: rows[:100]}
            book._hist_replay_bar_at[symbol] = hour - 2 * se.BAR_S
            book._learn_grid_floors((symbol,), hour + 30)
            complete = book._grid_auto_models[st.id]
            self.assertGreater(len(complete.closes), len(incomplete.closes))
            self.assertLess(complete.closes[-1], hour)
            book._hist_rows[symbol] = {st.id: rows}
            book._hist_replay_bar_at[symbol] = hour + se.BAR_S
            book._learn_grid_floors((symbol,), hour + 130)
            self.assertIs(book._grid_auto_models[st.id], complete)

    def test_auto_pf_invalidates_for_a_training_correction_with_the_same_bar_clock(self):
        book = se.SetBook()
        book.load({"stageLastN": {}, "minPfByStep": True, "minPfStepAuto": True,
                   "setMinStep": 4, "setStepMax": 4, "stratIndications": False, "setSlRatios": [1.0]})
        st = next(st for st in book.by_idx if st.kind == "base")
        symbol = "BTC-USDT"
        hour = 48 * 3600
        before = [dict(t=hour - (100 - i) * 60, symbol=symbol, side="LONG", pnl=.005,
                       pnl_pct=.006, hold_s=30, reason="tp", set_id=st.id) for i in range(100)]
        later = dict(before[-1], t=hour)
        book._hist_replay_source[symbol] = ("recorded frame",)
        book._hist_replay_bar_at[symbol] = hour - 60
        with book._lock:
            book._replace_paper_rows(symbol, {st.id: se.RowCols(before)})
            book._learn_grid_floors((symbol,), hour + 1)
            original = book._grid_auto_models[st.id]
            book._replace_paper_rows(symbol, {st.id: se.RowCols([*before, later])})
            book._learn_grid_floors((symbol,), hour + 2)
            self.assertIs(book._grid_auto_models[st.id], original)
            corrected = [*before, later]
            corrected[50] = dict(corrected[50], pnl_pct=.021)
            book._replace_paper_rows(symbol, {st.id: se.RowCols(corrected)})
            book._learn_grid_floors((symbol,), hour + 3)
            rebuilt = book._grid_auto_models[st.id]
            self.assertIsNot(rebuilt, original)
            self.assertEqual(rebuilt.closes, original.closes)
            self.assertNotEqual(rebuilt._net_returns, original._net_returns)

    def test_exec_replay_uses_the_live_kind_policy_and_stable_set_rank(self):
        win = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        book = se.SetBook()
        book.load({"stageLastN": {"base": {**win, "long": [10]},
                                  **{s: {**win, "longModes": ["none"]} for s in sg.STAGES[1:]}},
                   "minPfStepAuto": False, "setMinStep": 4, "setStepMax": 4, "histEnabled": True,
                   "stratIndications": False, "stratTrailing": False, "exitSets": False,
                   "setSlRatios": [.5, 1.0], "directionMode": "split",
                   "blockEnabled": False, "dcaEnabled": False})
        choices = [st for st in book.by_idx if st.kind == "base" and st.side == 1]
        self.assertEqual(len(choices), 2)
        first, second = choices
        symbol, hour = "BTC-USDT", 200 * 3600
        dates = list(range(hour, hour + 3600, 60))
        past = [hour - 60 * i for i in range(160, 0, -1)]
        entries = [t - 30 for t in past]
        gross = [.02] * len(past)
        tapes = SimpleNamespace(by_set={st.idx: (past, entries, gross) if st in choices else ([], [], [])
                                        for st in book.by_idx}, cf=se.cost_as_frac(book.cost_pct))
        # The second Set becomes ready first in the live candidate index.
        for st in (second, first):
            rows = [(t, symbol, "LONG", .019, .02, 30, "tp", st.id) for t in past]
            book.set_processed(st, rows, hour + 60)
            book._score_one(st, now=hour + 60)
        self.assertEqual(first.exec_grid.rank, second.exec_grid.rank)
        self.assertIs(book.pick_any(first.pack, side=1), first)
        self.assertEqual(gate_metrics(book, tapes, first, hour + 60)[1], book.lane_rank_key(first))
        # An old Negative-lane preference must not hide the new Exec stage.
        book.lane_order = ("neg",)
        bars = [[100.0, 102.0, 100.0, 100.0] for _ in dates]
        signals = {first.pack: [1] * len(dates)}
        confidence = {first.pack: [.9] * len(dates)}
        shadow = {symbol: (0, signals, confidence, {})}
        report = execute(book, [symbol], {symbol: bars}, {symbol: dates}, shadow, tapes, [hour])
        self.assertEqual({r["set"] for r in report if "set" in r}, {first.id})
        self.assertTrue(all(r["execLaneId"] == book.exec_lane_id(first) for r in report if "set" in r))
        book.processing_overlay.update(stratNormal=False, axisPrevEnabled=False, axisLastEnabled=False,
                                       axisContEnabled=False, axisPauseEnabled=False)
        self.assertIsNone(book.pick_any(first.pack, side=1))
        self.assertFalse(gate_metrics(book, tapes, first, hour + 60)[0])
        disabled = execute(book, [symbol], {symbol: bars}, {symbol: dates}, shadow, tapes, [hour])
        self.assertFalse([r for r in disabled if "set" in r])

    def test_replay_only_rechecks_signalled_packs_between_hourly_snapshots(self):
        win = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        book = se.SetBook()
        book.load({"stageLastN": {"base": {**win, "long": [10]},
                                  **{stage: {**win, "longModes": ["none"]} for stage in sg.STAGES[1:]}},
                   "minPfStepAuto": False, "setMinStep": 4, "setStepMax": 4, "stratIndications": True,
                   "stratGeneral": True, "stratTrailing": False, "exitSets": False,
                   "setSlRatios": [1.0], "directionMode": "split"})
        names, hour = ["AAA-USDT", "BBB-USDT"], 200 * 3600
        self.assertEqual(len(book.packs), 2)
        active, quiet = book.packs
        history = [hour - 60 * i for i in range(160, 0, -1)]
        tapes = SimpleNamespace(
            by_set={st.idx: (history, [t - 30 for t in history], [.02] * len(history)) for st in book.by_idx},
            cf=se.cost_as_frac(book.cost_pct),
        )
        times = {s: [hour, hour + 60, hour + 120] for s in names}
        bars = {s: [[100, 102, 99.9, 100]] * 3 for s in names}
        shadow = {s: (0, {active: [0, 1, 0], quiet: [0, 0, 0]},
                      {pack: [.9] * 3 for pack in book.packs}, {}) for s in names}
        with patch("stage_eval.gate_metrics", wraps=gate_metrics) as gates:
            rows = execute(book, names, bars, times, shadow, tapes, [hour], refresh_s=0, include_open=True)
        evaluated = [(call.args[2].idx, call.args[3]) for call in gates.call_args_list]
        self.assertEqual(evaluated, [(st.idx, hour + 60) for st in book.by_idx]
                         + [(st.idx, hour + 120) for st in book.by_idx if st.pack == active and st.side in (0, 1)])   # only the signal's direction
        self.assertEqual({row["symbol"] for row in rows if "symbol" in row}, set(names))

    def test_replay_position_cap_counts_open_slots_and_releases_closed_ones(self):
        block = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        book = se.SetBook()
        book.load({"stageLastN": {"base": {**block, "long": [10]},
                                  **{s: {**block, "longModes": ["none"]} for s in sg.STAGES[1:]}},
                   "minPfStepAuto": False, "setMinStep": 4, "setStepMax": 4, "minSlDistancePct": .1,
                   "stratIndications": False, "stratTrailing": False, "exitSets": False,
                   "setSlRatios": [1.0], "directionMode": "both", "timeStopS": 3600})
        st = book.by_idx[0]
        now, names = 200 * 3600, ["AAA-USDT", "BBB-USDT"]
        history = [now - 60*i for i in range(90, 0, -1)]
        tapes = SimpleNamespace(by_set={st.idx: (history, [t-30 for t in history], [.02]*len(history))},
                                cf=se.cost_as_frac(book.cost_pct))
        bars = {s: [[100, 100.1, 99.9, 100]]*8 for s in names}
        times = {s: [now + 60*i for i in range(8)] for s in names}
        shadow = {s: (0, {st.pack: [1,0,0,0,1,0,0,0]}, {st.pack: [.9]*8}, {}) for s in names}

        def replay(cap):
            return [r for r in execute(book, names, bars, times, shadow, tapes, [now],
                                       include_open=True, max_open=cap) if 'symbol' in r]

        self.assertEqual({r['symbol'] for r in replay(0)}, set(names))
        self.assertEqual([(r['symbol'],r['open_at_end']) for r in replay(1)], [(names[0],True)])
        bars[names[0]][2] = [100, 102, 99.9, 101]
        shadow[names[0]][1][st.pack][4]=0
        final = replay(1)
        self.assertEqual([r['symbol'] for r in final], names)
        self.assertLess(final[0]['t'], final[1]['t_in'])

    @patch.object(auto_set_pf, "REFIT_SECONDS", 3600)       # the rule is per refit slot; this fixture is laid out in hourly slots
    def test_auto_pf_independence_and_strict_boundaries(self):
        early = 72 * 3600
        rows = [(early + i * 60, early + i * 60 - 30, net)
                for i, net in enumerate([.01, .02, -.034, .01, .02, -.026, .05] * 15)]
        close, entry, net = zip(*rows)
        past = auto_set_pf.observations(close, entry, net, 3, early, early + 80 * 60)
        later_changed = [v if c < early + 80 * 60 else 500 for c, v in zip(close, net)]
        self.assertEqual(past, auto_set_pf.observations(close, entry, later_changed, 3, early, early + 80 * 60))
        repeated = [(1.08, -.02), (1.4, .03), (1.4, .025), (1.4, -.006)] * 8
        self.assertEqual(auto_set_pf.fit(repeated, 10, 1.04, (1.1, 1.2, 1.4), .05, .5), 1.1)
        self.assertIsNone(auto_set_pf.fit(repeated[:7], 10, 1.04, (1.1, 1.2, 1.4), .05, .5))
        self.assertIsNone(auto_set_pf.fit(repeated[:16] + [(1.4, -.03)] * 16, 10, 1.04, (1.1, 1.2, 1.4), .05, .5))

        book = se.SetBook()
        book.load({"stageLastN": {}, "minPfByStep": True, "minPfStepAuto": True, "minPfStepAutoScope": "step",
                   "setMinStep": 4, "setStepMax": 4, "stratIndications": False, "setSlRatios": [1.0],
                   "autoPfDefaultByRange": {"minimal": 1.24}})
        base = next(st for st in book.by_idx if st.kind == "base")
        empty = next(st for st in book.by_idx if st.id != base.id)
        self.assertTrue(book.auto_pf_per_set(base))
        self.assertEqual(book.floor_of(base), (1.24, "auto-range-default"))
        cost = se.cost_as_frac(book.cost_pct)
        gross = [x + cost for x in net]
        by_set = {st.idx: (close, entry, gross) if st == base else ((), (), ()) for st in book.by_idx}
        symbol = "TEST-USDT"
        book._hist_rows[symbol] = {base.id: [(c, symbol, "LONG", g, g, c - e, "tp", base.id)
                                             for c, e, g in zip(close, entry, gross)]}
        now = early + 3 * 3600
        with book._lock:
            book._learn_grid_floors((symbol,), now)
        native = dict(book.set_floor_auto)
        AutoFloors(book, SimpleNamespace(by_set=by_set, cf=cost)).apply(book, now)
        self.assertEqual(book.set_floor_auto, native)
        self.assertNotIn(empty.id, book.set_floor_auto)
        model = book._grid_auto_models[base.id]
        self.assertEqual(model.at(early), 1.24)
        updated = auto_set_pf.RollingFloors(close, entry, [*net[:80], *([500] * (len(net) - 80))],
                                           book.pf_step_auto_n, book.pf_set_auto_min, 1.24,
                                           book.step_auto_candidates(), book.pf_step_auto_tol, book.pf_auto_factor)
        self.assertEqual(model.at(early + 3600), updated.at(early + 3600))

    @patch.object(auto_set_pf, "REFIT_SECONDS", 3600)       # the rule is per refit slot; this fixture is laid out in hourly slots
    def test_set_auto_refit_pause_by_samples_is_causal_order_free_and_cheaper(self):
        rng = random.Random(71)
        closes = [60 * i for i in range(70 * 60)]
        entries = [c - rng.randrange(1, 350) for c in closes]
        nets = [(.012 if rng.random() < .6 else -.008) for _ in closes]
        options = (20, 1.04, (1.08, 1.15, 1.35, 1.70, 2.5, 3.5), .05, .3)
        hours = list(range(0, 70))
        plain = auto_set_pf.RollingFloors(closes, entries, nets, 12, *options)
        every = auto_set_pf.RollingFloors(closes, entries, nets, 12, *options, 400)
        forward = [every.learned(h * 3600) for h in hours]
        again = auto_set_pf.RollingFloors(closes, entries, nets, 12, *options, 400)
        backward = [again.learned(h * 3600) for h in reversed(hours)][::-1]
        self.assertEqual(forward, backward)                       # the fit depends on the data alone, not on the order of calls
        for h in hours:
            plain.learned(h * 3600)
        self.assertLess(every.fits, plain.fits)                   # the pause cuts the fits
        zero = auto_set_pf.RollingFloors(closes, entries, nets, 12, *options, 0)
        self.assertEqual([zero.learned(h * 3600) for h in hours], [plain.learned(h * 3600) for h in hours])
        quiet = auto_set_pf.RollingFloors(closes[:20 * 60], entries[:20 * 60], nets[:20 * 60], 12, *options)
        before = [quiet.learned(h * 3600) for h in range(21, 41)]
        self.assertEqual(quiet.fits, 1)                           # no order closed in those hours: one fit serves them all
        self.assertEqual(len(set(before)), 1)
        # no fit before the minimal samples exist, and a fit never reads a close at or after the hour
        self.assertIsNone(every.learned(0))

    def test_shipped_refit_is_every_eight_hours_on_seventy_two(self):
        """Owner 2026-12-19: 72 h of training, refit every 8 h. Nothing may move inside a slot, and a slot reads only closes before it."""
        self.assertEqual((auto_set_pf.TRAINING_HOURS, auto_set_pf.REFIT_SECONDS), (72, 8 * 3600))
        slot = 100 * 8 * 3600
        self.assertEqual(auto_set_pf.training_window(slot - 1)[1], slot - 8 * 3600)
        for now in (slot, slot + 1, slot + 8 * 3600 - 1):
            self.assertEqual(auto_set_pf.training_window(now), (slot - 72 * 3600, slot))
        closes = [slot - 60.0 * k for k in range(400, 0, -1)]
        rng = random.Random(71)
        nets = [(.012 if rng.random() < (.75 if i % 90 >= 35 else .31) else -.008) for i in range(400)]
        args = (12, 20, 1.04, (1.08, 1.15, 1.35, 1.70, 2.5, 3.5), .05, .3)
        base = auto_set_pf.RollingFloors(closes, [c - 30 for c in closes], nets, *args)
        later = auto_set_pf.RollingFloors(closes + [slot + 60.0 * k for k in range(200)], [c - 30 for c in closes] + [slot + 60.0 * k - 30 for k in range(200)],
                                          nets + [.5] * 200, *args)
        self.assertIsNotNone(base.learned(slot))
        self.assertEqual(later.learned(slot + 7 * 3600), base.learned(slot))

    def test_packed_auto_pf_matches_training_window_observations(self):
        rng = random.Random(53)
        closes = [60 * i for i in range(64 * 60)]
        entries = [close - rng.randrange(1, 350) for close in closes]
        nets = []
        for i in range(len(closes)):
            if i % 90 >= 35:
                nets.append(.012 if rng.random() < .75 else -.005)
            else:
                nets.append(.006 if rng.random() < .31 else -.011)
        previous = 12
        options = (20, 1.04, (1.08, 1.15, 1.35, 1.70, 2.5, 3.5), .05, .3)
        model = auto_set_pf.RollingFloors(closes, entries, nets, previous, *options)
        results = []
        for hour in (0, 1, 14, 27, 48, 49, 52, 64, 71):
            now = hour * 3600
            lower, upper = auto_set_pf.training_window(now)
            values = auto_set_pf.observations(closes, entries, nets, previous, lower, upper)
            expected = auto_set_pf.fit(values, *options)
            self.assertEqual(model.learned(now), expected)
            self.assertEqual(model.at(now), 1.04 if expected is None else expected)
            results.append(expected)
        self.assertIsNone(results[0])
        self.assertTrue(any(floor is not None for floor in results))

    @patch.object(auto_set_pf, "REFIT_SECONDS", 3600)       # the rule is per refit slot; this fixture is laid out in hourly slots
    def test_auto_hold_set_learns_only_from_processed_hold_tape(self):
        book = se.SetBook()
        book.load({"stageLastN": {}, "minPfByStep": True, "minPfStepAuto": True,
                   "holdAuto": True, "setMinStep": 4, "setStepMax": 4, "stratIndications": False})
        st = next(st for st in book.by_idx if st.kind == "base")
        self.assertTrue(book.auto_holds(st))
        symbol = "TEST-USDT"
        cost = se.cost_as_frac(book.cost_pct)
        rows = [(100 + i * 60, symbol, "LONG", .01, .01 + cost, 30, "time", st.id) for i in range(200)]
        book._hist_rows[symbol] = {st.id: [row[:4] + (-.01,) + row[5:] for row in rows]}
        now = 4 * 3600
        with book._lock:
            book._learn_grid_floors((symbol,), now)
            self.assertNotIn(st.id, book._grid_auto_models)
            book._learn_held_grid_floor(st, rows, now)
        model = book._grid_auto_models[st.id]
        self.assertEqual(model._entry_pfs[-1], math.inf)
        self.assertAlmostEqual(model._net_returns[-1], .01)
        self.assertTrue(book.grid_history(st, rows).evaluate(now, streams=True).counts[0].qualified)

    def test_cts_c_technical_packs(self):
        bars = [[100 + i * .02, 100.05 + i * .02, 99.95 + i * .02, 100 + i * .02, 100] for i in range(160)]
        final = [103.2, 105.2, 103.1, 105.0, 200]
        self.assertEqual(len(CTS_C_TECHNICAL), 27)
        self.assertEqual(resolve("ctsc_efficiency_n6_t1")(bars), (1, .75))
        self.assertEqual(resolve("ctsc_volume_break_n6_t1")([*bars, final]), (1, .75))
        self.assertIsNone(resolve("ctsc_volume_break_n6_t1")([*bars, [*final[:4], 100]]))
        self.assertEqual(resolve("ctsc_atr_break_n6_t1")([*bars, final]), (1, .75))

        path = Path(__file__).resolve().parents[1] / "presets" / "exec-indication-profiles.json"
        presets = json.loads(path.read_text())
        book = se.SetBook()
        book.load({"stageLastN": {}, "stratGeneral": False, "stratIndications": False, "directionMode": "split",
                   "exitSets": True, "exitIgnoreTp": True, "setTrailingDistance": "both",
                   "indicationConfigs": presets["ctsC"] + presets["common"]})
        self.assertEqual(len(book.packs), 11)
        self.assertEqual(book.config_report["dropped"], [])
        self.assertEqual({st.side for st in book.by_idx}, {-1, 1})
        self.assertEqual({st.kind for st in book.by_idx}, {"base", "exit", "trail"})
        self.assertEqual(len({st.id for st in book.by_idx}), len(book.by_idx))

    def test_rsi_and_sar_thin_variants_are_causal_and_directional(self):
        warm = [[100 + i * 0.2, 100.1 + i * 0.2, 99.9 + i * 0.2, 100 + i * 0.2, 20] for i in range(18)]
        side, stop, flip = sar_state(warm, .02, .02, .2)
        self.assertEqual((side, flip), (1, False))
        self.assertLessEqual(stop, warm[-2][2])
        bearish = [103.4, 103.5, 101.0, 101.1, 20]
        side, stop, flip = sar_state(warm + [bearish], .02, .02, .2)
        self.assertEqual((side, flip), (-1, True))
        self.assertGreaterEqual(stop, max(bearish[1], warm[-1][1]))
        self.assertEqual(sar_signal(warm + [bearish], .02, .02, .2, True), (-1, .72))
        self.assertIsNone(sar_signal([[10, 10, 10, 10, 0]] * 18, .02, .02, .2, False))
        prices = [100 - i * 0.2 for i in range(80)] + [90]
        bars = [[c, c + .03, c - .03, c, 20] for c in prices]
        self.assertIsNone(resolve("rsi_reclaim_n5_b25_t1")(bars[:-1]))
        self.assertEqual(resolve("rsi_reclaim_n5_b25_t1")(bars), (1, .72))
        mirror = [[200 - c, 200 - l, 200 - h, 200 - c, v] for _, h, l, c, v in bars]
        self.assertEqual(resolve("rsi_reclaim_n5_b25_t1")(mirror), (-1, .72))
        self.assertEqual(len(THIN_INDICATOR_SETTINGS), 57)

        path = Path(__file__).resolve().parents[1] / "presets" / "exec-indication-profiles.json"
        book = se.SetBook()
        book.load({"stageLastN": {}, "stratGeneral": False, "stratIndications": False, "directionMode": "split",
                   "indicationConfigs": json.loads(path.read_text())["rsiSar"]})
        self.assertEqual(len(book.packs), 30)
        self.assertEqual(book.config_report["dropped"], [])
        self.assertTrue(all({st.side for st in book.by_idx if st.pack == pack} == {-1, 1} for pack in book.packs))

    def test_trend_retest_and_channel_signals_mirror_and_require_the_last_close(self):
        def rows(prices, width):
            return [[c, c + width, c - width, c, 25] for c in prices]

        rising = [100 + i * .2 for i in range(75)]
        top = rising[-1]
        sar = [100 + i * .05 for i in range(80)]
        cases = (
            (lambda b: rsi_trend_reclaim(b, 7, 24), rows(rising + [top - .7, top - .98, top - 1.33, top + .4], .16)),
            (lambda b: sar_retest(b, .01, .01, .1), rows(sar + [sar[-1] - .25, sar[-1] - .2, sar[-1] + .14], .1)),
            (lambda b: bollinger_reclaim(b, 12), rows([99, 101] * 6 + [97, 99], .16)),
            (lambda b: keltner_cross(b, 12), rows([100 + .08 * i for i in range(60)] + [105.72], .16)),
        )
        for fn, bars in cases:
            self.assertIsNone(fn(bars[:-1]))
            self.assertEqual(fn(bars), (1, .72))
            self.assertEqual(fn([[250 - o, 250 - lo, 250 - hi, 250 - c, v] for o, hi, lo, c, v in bars]), (-1, .72))
            self.assertIsNone(fn([[100] * 4 + [10] for _ in range(len(bars))]))

        profiles = json.loads((Path(__file__).resolve().parents[1] / "presets/exec-indication-profiles.json").read_text())
        names = {name for row in profiles["rsiSar"] + profiles["confirmed"] for name in row["names"]}
        self.assertEqual(names, set(THIN_INDICATOR_SETTINGS))
        book = se.SetBook()
        book.load({"stageLastN": {}, "stratGeneral": False, "stratIndications": False,
                   "directionMode": "split", "indicationConfigs": profiles["confirmed"]})
        self.assertEqual(book.config_report["dropped"], [])
        self.assertEqual(len(book.packs), 27)
        self.assertEqual(set(st.side for st in book.by_idx), {-1, 1})

    def test_inverse_exec_profiles_build_distinct_directional_sets(self):
        profiles = json.loads((Path(__file__).resolve().parents[1] / "presets/exec-indication-profiles.json").read_text())
        book = se.SetBook()
        book.load({"stageLastN": {}, "stratGeneral": False, "stratIndications": False,
                   "directionMode": "split", "indicationConfigs": profiles["inverseExec"]})
        self.assertEqual(book.config_report["dropped"], [])
        self.assertEqual(len(book.packs), 4)
        self.assertEqual(len(book.by_idx), 8)
        self.assertTrue(all({st.side for st in book.by_idx if st.pack == pack} == {-1, 1} for pack in book.packs))
        self.assertTrue(all("@I~cfg" in st.id and st.kind == "base" for st in book.by_idx))

    def test_shared_thin_frames_match_separate_profile_calculations(self):
        rng = random.Random(71)
        prices = [100.0]
        for _ in range(1_864):
            prices.append(prices[-1] * rng.uniform(0.996, 1.005))
        bars = [[o, max(o, c) * 1.0004, min(o, c) * .9996, c, 20.0]
                for o, c in zip(prices, prices[1:])]
        packs = [f"extra.{name}" for name in THIN_INDICATOR_SETTINGS]
        for index in (0, 21, 78, 190, 491, 900, 1_800, 1_863):
            expected = {p: se._variant_signal(bars[:index + 1], [p.removeprefix("extra.")]) for p in packs}
            self.assertEqual(se.bar_signal(bars, index, packs, {}, 60.0 * (index + 1)), expected)

    def test_real_and_exec_short_thirty_read_their_own_parents(self):
        base = {"long": [10], "short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        child = {"short": [4], "last": [1], "longModes": ["none"],
                 "shortModes": ["positive"], "lastModes": ["positive"]}
        grid = sg.StageGrid.from_settings({"base": base, "main": child, "real": {**child, "short": [30]},
                                           "exec": {**child, "short": [28, 30]}})
        rows = [(60.0 * t, 60.0 * t - 1, .005) for t in range(95)]
        actual = sg.StageHistory(grid, *zip(*rows), 2400, lambda _: 1.1).evaluate(95 * 60, streams=True)
        counts, expected = plain(grid, rows, 95 * 60, 2400, 1.1)
        self.assertTrue(actual.ready)
        self.assertEqual(actual.path[-2].short, 30)
        self.assertEqual(actual.path[-1].short, 30)
        self.assertEqual(actual.counts[-1].qualified, counts[-1][2])
        self.assertEqual(actual.streams[-1], expected[actual.path])
        self.assertEqual(actual.selected_blocks[-1][1].count, 30)
        self.assertEqual(actual.selected_blocks[-1][2].count, 1)

    def test_decision_context_keeps_all_parent_memberships_and_original_ids(self):
        class FullHistory(sg.StageHistory):
            def _decision_tape(self, now):
                return self.root

        grid = sg.StageGrid.from_settings({"base": {"long": [10, 20], "short": [4, 8], "last": [1, 2]},
                                           "main": {"short": [4, 8], "last": [1, 2]},
                                           "real": {"short": [4, 8], "last": [1, 2]},
                                           "exec": {"short": [4, 8, 20, 30], "last": [1, 2]}})
        rng = random.Random(18)
        closes = [i // 2 for i in range(2_600)]
        entries = [t - (180 if i % 45 == 0 else rng.randrange(0, 9)) for i, t in enumerate(closes)]
        net = [rng.choice((.004, .006, .008, -.003, -.005)) for _ in closes]
        settings = (grid, closes, entries, net, 85, lambda _n: 1.08)
        bounded, full = sg.StageHistory(*settings), FullHistory(*settings)
        for now in (1150, 1225, 1090, 1280):
            self.assertLess(len(bounded._decision_tape(now).ids), len(closes))
            self.assertEqual(bounded._decision_tape(now), bounded._decision_tape(now))
            new, old = (x.evaluate(now, streams=True, limit=9) for x in (bounded, full))
            self.assertEqual((new.path, new.row_ids, new.streams, new.validated_base_ids),
                             (old.path, old.row_ids, old.streams, old.validated_base_ids))
            for a, b in zip(new.counts, old.counts):
                self.assertEqual((a.evaluated, a.sample_full, a.qualified, a.orders), (b.evaluated, b.sample_full, b.qualified, b.orders))
                self.assertAlmostEqual(a.gain, b.gain)
                self.assertAlmostEqual(a.loss, b.loss)
            for a, b in zip((*new.post_evidence, new.validated_base), (*old.post_evidence, old.validated_base)):
                self.assertEqual(a.count, b.count)
                self.assertAlmostEqual(a.gain, b.gain)
                self.assertAlmostEqual(a.loss, b.loss)
            if new.ready:
                self.assertEqual(bounded.active_real(new.path, now, 14), full.active_real(old.path, now, 14))

    def test_all_seven_nonempty_window_shapes_against_sequential_oracle(self):
        for bits in range(1,8):
            long,short,last=(10 if bits&4 else 0,4 if bits&2 else 0,2 if bits&1 else 0)
            raw={s:dict(short=[short],last=[last],shortModes=["positive"],lastModes=["positive"])
                 for s in sg.STAGES}
            raw["base"]["long"]=[long]
            for s in sg.STAGES[1:]:
                raw[s]["longModes"]=["inherit"]
            grid=sg.StageGrid.from_settings(raw)
            rows=[(2*i+1,2*i,(-.004 if i%7==1 else .01+i*.00001)) for i in range(180)]
            hist=sg.StageHistory(grid,*zip(*rows),300,lambda n:1.05)
            self.assertNotIn(0,hist.floors)
            for now in (100,319,350):
                _,paths=plain(grid,rows,now,300,1.05)
                result=hist.evaluate(now,streams=True)
                self.assertEqual(result.ready,any(len(k)==4 for k in paths))
                for i,stream in enumerate(result.streams,1):
                    self.assertEqual(stream,paths[result.path[:i]])
                for i,blocks in enumerate(result.selected_blocks):
                    vals=[r[2] for r in (rows if not i else paths[result.path[:i]]) if now-300<=r[0]<now]
                    vals=vals[-(long+short+last):]
                    for n,ev in zip((long,short,last),blocks):
                        self.assertEqual(ev.count,n)
                        self.assertAlmostEqual(ev.gain-ev.loss,math.fsum(vals[:n]))
                        vals=vals[n:]
                    self.assertFalse(vals)

    def test_mixed_long_menu_count_and_identity(self):
        g=sg.StageGrid.from_settings(dict(base=dict(long=[0,10],short=[4],last=[0])))
        self.assertEqual(len(g.windows(1,0)),len(set(g.windows(1,0))))
        self.assertEqual(g.capacities()[1],2*(len(g.windows(1,0))+len(g.windows(1,10))))
        self.assertFalse(any(w.need==0 for opts in g.rules.values() for w in opts))

    def test_tactics_keep_original_returns_and_strict_earlier_closes(self):
        raw={s:dict(short=[0],last=[0]) for s in sg.STAGES}
        raw["base"]["long"]=[10]
        for extra in (False,True):
            grid=sg.StageGrid.from_settings(dict(raw,stress2bp=extra,mainHalves=True))
            self.assertEqual(sg.StageGrid.from_settings(grid.settings()),grid)
            rows=[(2*i+1,2*i,.0001 if i<100 else .001) for i in range(180)]
            hist=sg.StageHistory(grid,*zip(*rows),10000,lambda _:1.05)
            self.assertEqual(hist.evaluate(200).ready,not extra)
            self.assertTrue(hist.evaluate(360).ready)
            self.assertFalse(hist.main_filter([.001]*5+[-.0001]*5))
            self.assertFalse(hist.main_filter([.001]*9))
            self.assertEqual(hist.main_filter([.0001]*10),not extra)
            w=grid.windows(0,0)[0]
            m=hist.root.child_mask(w,0)
            for i,r in enumerate(rows):
                self.assertEqual(bool((m>>i)&1),hist.root.passes(w,0,r[1]))
            self.assertAlmostEqual(hist.evaluate(360,streams=True).selected_evidence[0].gain,.01)

    def test_long_only_identity_and_memberships(self):
        for size in (10,20,30,40,50):
            cfg={stage:dict(short=[0],last=[0]) for stage in sg.STAGES}
            cfg["base"]["long"]=[size]
            grid=sg.StageGrid.from_settings(cfg)
            self.assertEqual(grid.capacities(),(1,1,1,1))
            rows=[(2*i+1,2*i,.01 if i%5 else -.003) for i in range(4*size+3)]
            hist=sg.StageHistory(grid,*zip(*rows),10000,lambda n:1.05)
            self.assertFalse(hist.evaluate(8*size-1).ready)
            result=hist.evaluate(8*size,streams=True)
            self.assertTrue(result.ready)
            self.assertEqual(grid.path("abc",sg.lane_id("abc",result.path)),result.path)
            self.assertEqual(hist.stream_ids(result.path,0,10000),
                             tuple(tuple(range(size*k,len(rows))) for k in (1,2,3,4)))
            for w in result.path:
                self.assertEqual((w.long,w.short,w.last),(size,0,0))
            self.assertTrue(all(c.qualified==1 and c.orders==size for c in result.counts))

    def test_zero_and_active_blocks(self):
        with self.assertRaises(ValueError):
            sg.StageGrid.from_settings({"main":dict(longModes=["none"],short=[0],last=[0])})
        g=sg.StageGrid.from_settings({"exec":dict(short=[0,5,10,15,20],last=[0,6])})
        windows=g.windows(3,10)
        self.assertEqual(len(windows),len(set(windows)))
        self.assertTrue(all(w.need>0 for w in windows))
        self.assertEqual({w.short for w in windows},{0,5,10,15,20})
        self.assertEqual(sum(w.short==w.last==0 for w in windows),1)

    def test_default_paths_and_signed_windows(self):
        grid = sg.StageGrid.from_settings({})
        self.assertEqual(grid.options[0].shorts, (6, 9, 12, 15))
        self.assertEqual(sg.StageGrid.from_settings({"base": {"short": [4, 8, 16]}}).options[0].shorts,
                         (4, 8, 16))
        self.assertEqual(grid.options[-1].shorts, (20,))
        self.assertEqual(grid.capacities(), (405, 65205, 20930805, 858163005))
        for depth in range(4):
            choices = grid.windows(depth, 30)
            self.assertEqual({(w.last, w.last_mode) for w in choices},
                             {(0,"positive")} | {(size, sign) for size in (1, 2, 3, 4, 5) for sign in ("positive", "negative")})
            shorts = (sg.BASE_SHORT_DEFAULT if depth == 0 else sg.SHORT if depth == 1
                      else sg.LATE_SHORT if depth == 2 else sg.EXEC_SHORT)
            self.assertEqual({w.short for w in choices if w.short_mode == "negative"},
                             set(shorts))
            self.assertEqual({w.short for w in choices if w.short_mode == "positive"},
                             {0, *shorts})
            if depth:
                self.assertEqual({w.long for w in choices}, {0, 30})
        grid_setting = grid.settings()
        self.assertEqual(sg.StageGrid.from_settings(grid_setting), grid)
        negative = sg.StageGrid.from_settings({"exec": {"short": [30], "shortModes": ["negative"]}})
        self.assertTrue(all(w.short == 30 and w.short_mode == "negative" for w in negative.windows(3, 40)))
        extended = sg.StageGrid.from_settings({"exec": {"short": [12, 20, 24, 28, 30]}})
        self.assertEqual({w.short for w in extended.windows(3, 40) if w.short_mode == "negative"}, {12, 20, 24, 28, 30})
        self.assertEqual({w.short for w in extended.windows(3, 40) if w.short_mode == "positive"}, {12, 20, 24, 28, 30})
        self.assertEqual(sg.StageGrid.from_settings({"real": {"short": [30]}}).options[2].shorts, (30,))
        with self.assertRaises(ValueError):
            sg.StageGrid.from_settings({"main": {"short": [30]}})

    @patch.object(auto_set_pf, "REFIT_SECONDS", 3600)       # the rule is per refit slot; this fixture is laid out in hourly slots
    def test_auto_floor_is_local_to_parent_window_sign_and_training_prefix(self):
        rng = random.Random(730)
        rows = [(i * 300.0, i * 300.0 - 10, rng.choice((.022, .019, -.010, -.041, .015, -.005)))
                for i in range(128)]
        policy = sg.WindowAuto(1.12, 12, (1.1, 1.25, 1.5, 2.0, 3.0), .01, 0.0)
        at = 11 * 3600
        lookback = 3600 * 4
        grid = sg.StageGrid.from_settings({})
        sg_auto = sg.StageHistory(grid, *zip(*rows), lookback, lambda _: 1.12, window_auto=policy)
        observed_fits = []
        original = auto_set_pf.fit
        def record(pairs, *args):
            observed_fits.append(tuple(pairs))
            return original(pairs, *args)
        def reference(ids, n, offset, kind):
            pairs = []
            for i in ids:
                close, entry, net = rows[i]
                if close >= at:
                    break
                visible = [rows[j][2] for j in ids if entry - lookback <= rows[j][0] < entry]
                if len(visible) < n + offset:
                    continue
                block = visible[len(visible)-offset-n:len(visible)-offset]
                gain = math.fsum(max(0.0, v) for v in block)
                loss = math.fsum(max(0.0, -v) for v in block)
                numerator, denominator = (loss, gain) if kind == "negative" else (gain, loss)
                if numerator > 0 and (kind not in sg.SIGN_MODES or numerator > denominator + sg.NEG_EPS):
                    pairs.append((numerator/denominator if denominator else math.inf, net))
            return pairs
        probe = []
        with patch.object(auto_set_pf, "fit", side_effect=record):
            for ids in (range(len(rows)), tuple(i for i in range(len(rows)) if i % 3 != 1)):
                tape = sg._Tape(sg_auto, ids)
                for n, offset, kind in ((4, 2, "pf"), (4, 3, "pf"), (5, 0, "positive"), (5, 0, "negative")):
                    actual = tape.floor(n, offset, kind, at + 30)
                    expected = reference(ids, n, offset, kind)
                    self.assertEqual(len(observed_fits[-1]), len(expected))
                    for (x, nx), (y, ny) in zip(observed_fits[-1], expected):
                        self.assertEqual(nx, ny)
                        self.assertAlmostEqual(x, y, places=10)
                    probe.append(actual)
                self.assertEqual(tape.floor(1, 0, "positive", at), 1.12)
                self.assertEqual(tape.floor(1, 0, "negative", at), 1.12)
        self.assertEqual(len(observed_fits), 8)
        self.assertGreater(len(set(observed_fits)), 4)
        future = [v if c < at else 900.0 for c, _, v in rows]
        unaffected = sg.StageHistory(grid, sg_auto.closes, sg_auto.entries, future, lookback,
                                     lambda _: 1.12, window_auto=policy)
        self.assertEqual(unaffected.root.floor(4, 2, "pf", at + 30), probe[0])
        self.assertEqual(sg._Tape(sg_auto, tuple(range(10))).floor(4, 2, "pf", at), 1.12)

    def test_auto_floor_cache_survives_history_rebuild_for_identical_rows(self):
        rng = random.Random(731)
        rows = [(i * 300.0, i * 300.0 - 10, rng.choice((.022, .019, -.010, -.041, .015, -.005)))
                for i in range(128)]
        grid = sg.StageGrid.from_settings({})
        policy = sg.WindowAuto(1.12, 12, (1.1, 1.25, 1.5, 2.0, 3.0), .01, 0.0)
        cache = OrderedDict()
        fit_calls = []
        original = auto_set_pf.fit

        def record(pairs, *args):
            fit_calls.append(tuple(pairs))
            return original(pairs, *args)

        with patch.object(auto_set_pf, "fit", side_effect=record):
            first = sg.StageHistory(grid, *zip(*rows), 4 * 3600, lambda _: 1.12,
                                    window_auto=policy, floor_cache=cache, floor_offset=500)
            value = first.root.floor(4, 2, "pf", 11 * 3600 + 30)
            rebuilt = sg.StageHistory(grid, *zip(*rows), 4 * 3600, lambda _: 1.12,
                                      window_auto=policy, floor_cache=cache, floor_offset=500)
            self.assertEqual(rebuilt.root.floor(4, 2, "pf", 12 * 3600 + 30), value)
            self.assertEqual(len(fit_calls), 1)

            different_source = sg.StageHistory(grid, *zip(*rows), 4 * 3600, lambda _: 1.12,
                                               window_auto=policy, floor_cache=cache, floor_offset=501)
            different_source.root.floor(4, 2, "pf", 12 * 3600 + 30)
            self.assertEqual(len(fit_calls), 2)

    def test_shared_auto_floor_cache_never_serves_a_fit_from_other_training_bounds(self):
        """A shared floor cache (the simulator's) must answer as no cache does (the engine's) at every decision time: a later hour with more
        closed training outcomes is a different fit (defect found 2026-12-16: trade_sim self-check 49/60 on Main / Real stage counts)."""
        rng = random.Random(97)
        rows = [(i * 300.0, i * 300.0 - 10, rng.choice((.022, .019, -.010, -.041, .015, -.005, .03, -.02)))
                for i in range(400)]
        grid = sg.StageGrid.from_settings({})
        policy = sg.WindowAuto(1.12, 12, (1.1, 1.25, 1.5, 2.0, 3.0), .01, 0.0)
        cache = OrderedDict()
        shared = sg.StageHistory(grid, *zip(*rows), 48 * 3600, lambda _: 1.12, window_auto=policy, floor_cache=cache, floor_offset=0)
        fits = []
        for hour in range(8, 34, 2):
            when = hour * 3600 + 30
            plain = sg.StageHistory(grid, *zip(*rows), 48 * 3600, lambda _: 1.12, window_auto=policy)
            fits.append(plain.root.floor(4, 2, "pf", when))
            self.assertEqual(shared.root.floor(4, 2, "pf", when), fits[-1], hour)
        self.assertGreater(len(set(fits)), 1)

    def test_clock_key_with_aged_closes_never_joins_two_different_verdicts(self):
        """grid_clock_key's drawdown part counts the visible closes at or before now - max_dd_s instead of keying on now: equal keys at different
        minutes must give the same stage verdict (the drawdown rule flips only when now reaches a close time + max_dd_s), and the key must change."""
        book = se.SetBook()
        book.load({"stageLastN": {}, "setMinStep": 4, "setStepMax": 4, "stratIndications": False, "minPfStepAuto": False, "setMaxDdtHours": 2})
        st = next(st for st in book.by_idx if st.kind == "base")
        params = book.stage_params(st.pack, st)
        self.assertLessEqual(params.max_dd_s, params.lookback_s)
        cost = se.cost_as_frac(book.cost_pct)
        rng = random.Random(41)
        tape = [(600.0 * i, "BTC-USDT", "LONG", 0.0, cost + rng.choice((.02, .015, -.01, -.03, .025, -.02)), 300, "tp", st.id) for i in range(1, 90)]
        closes = [row[0] for row in tape]
        seen, keys = {}, set()
        for now in range(int(closes[-1]) + 60, int(closes[-1]) + 6 * 3600, 60):
            visible = bisect.bisect_left(closes, now - params.lookback_s)
            aged = bisect.bisect_right(closes, now - params.max_dd_s, visible) - visible
            key = (visible, book.grid_clock_key(params, float(now), closes[visible], aged))
            got = book.grid_history(st, tape).evaluate(float(now), streams=True)
            verdict = (got.ready, got.path, got.counts)
            keys.add(key)
            self.assertEqual(seen.setdefault(key, verdict), verdict, now)
        self.assertGreater(len(keys), 3)

    def test_base_low_steps_floor_reaches_the_stage_grid_base_only(self):
        """basePfLowSteps lowers only the Base tape's PF windows in the stage grid (the shipped path): a step-4 Set's root tape asks 0.9 for pf / risk / positive,
        its negative windows and every child stage keep the Set's floor, a Set above step 4 is untouched, and Base qualifies more windows at PF 0.95."""
        def book_with(low):
            b = se.SetBook()
            b.load({"stageLastN": {}, "setMinStep": 3, "setStepMax": 6, "stratIndications": False, "minPfStepAuto": False, "minPfStageIncrease": 0,
                    **({"basePfLowSteps": low} if low else {})})
            return b
        on, off = book_with({"maxStep": 4, "pf": 0.9}), book_with(None)
        low = next(st for st in on.by_idx if st.kind == "base" and on.step_bucket(st) <= 4)
        high = next(st for st in on.by_idx if st.kind == "base" and on.step_bucket(st) > 4)
        cost = se.cost_as_frac(on.cost_pct)
        rng = random.Random(5)
        # Base PF about 0.95: wins of 1.0 and losses of 1.0526 alternate around a sample
        tape = [(60.0 * i, "BTC-USDT", "LONG", 0.0, cost + (0.01 if rng.random() < 0.5 else -0.0105), 30, "tp", low.id) for i in range(1, 400)]
        now = 400 * 60.0
        h_on, h_off = on.grid_history(low, tape), off.grid_history(low, tape)
        root_on, root_off = h_on._decision_tape(now), h_off._decision_tape(now)
        floor = off.stage_params(low.pack, low).floor_for(10)
        self.assertEqual(root_on.floor(10, 0, "pf", now), 0.9)
        self.assertEqual(root_on.floor(10, 0, "risk", now), 0.9)
        self.assertEqual(root_on.floor(10, 0, "negative", now), floor)
        self.assertEqual(root_off.floor(10, 0, "pf", now), floor)
        child = h_on.child(root_on, (1 << len(root_on.ids)) - 1)
        self.assertIsNone(child.base_cap)
        self.assertEqual(child.floor(10, 0, "pf", now), floor)
        self.assertEqual(on.stage_params(high.pack, high).base_floor, 0.0)
        q_on = h_on.evaluate(now).counts[0].qualified
        q_off = h_off.evaluate(now).counts[0].qualified
        self.assertGreater(q_on, q_off)

    def test_base_cap_holds_on_the_vector_path_without_auto(self):
        """Tapes of 96 or more orders take the vectorised mask; with Auto off it read the Set's floor and ignored the Base cap, so the history a
        child stage is built from was admitted at another floor than the one the current verdict asked."""
        if sg.np is None:
            self.skipTest("numpy not installed")
        rng = random.Random(77)
        rows = [(i * 300.0, i * 300.0 - 60, rng.choice((.010, .009, .008, -.012, -.010))) for i in range(300)]
        for cap in (0.9, 1.05, None):
            args = (sg.StageGrid.from_settings({}), *zip(*rows), 30 * 3600, lambda _: 1.5)
            fast, slow = (sg.StageHistory(*args, base_floor_cap=cap) for _ in range(2))
            for kind in ("pf", "risk", "positive", "negative"):
                vector = fast.root.mask(10, 2, kind)
                with patch.object(sg, "np", None):
                    self.assertEqual(vector, slow.root.mask(10, 2, kind), (cap, kind))

    def test_restricted_auto_floors_equal_the_full_pass(self):
        """The verdict workers learn only their chunk's Sets and read the pooled SL ranges back; both must equal the full hourly pass."""
        rng = random.Random(8)
        book = se.SetBook()
        book.load({"stageLastN": {}, "setStepMax": 5, "stratIndications": False, "minPfStepAuto": True, "minPfStepAutoScope": "set",
                   "minPfSetAutoMin": 6, "slAutoRange": True, "slAutoMin": 5, "histLookbackBars": 720})
        now, by_set = 3600.0 * 60, {}
        for st in book.by_idx:
            t = sorted(rng.uniform(0, now) for _ in range(120))
            by_set[st.idx] = (t, [x - 300 for x in t], [rng.choice((.02, .01, -.012)) for _ in t])
        tapes = SimpleNamespace(by_set=by_set, cf=se.cost_as_frac(book.cost_pct))
        share, hours, full = book.by_idx[3:9], [now - 7200, now - 3600, now], {}
        auto = AutoFloors(book, tapes)
        for h in hours:
            auto.apply(book, h)
            full[h] = dict(book.set_floor_auto), dict(book.step_sl_auto)
        self.assertTrue(full[now][0] and full[now][1])
        for _ in range(2):                                    # a second chunk walks the same hours again
            auto.restrict(share)
            for h in hours:
                auto.apply(book, h)
                self.assertEqual(dict(book.set_floor_auto), {st.id: full[h][0][st.id] for st in share if st.id in full[h][0]})
                self.assertEqual(dict(book.step_sl_auto), full[h][1])

    def test_base_caps_combine_as_the_lower_one(self):
        book = se.SetBook()
        book.load({"stageLastN": {}, "setStepMax": 6, "stratIndications": False, "minPfStepAuto": False,
                   "basePfLowSteps": {"maxStep": 3, "pf": 1.02}, "baseMinPfByStep": {"2": 1.01, "3": 1.04, "5": 1.03}})
        seen = {book.step_bucket(st): (book.base_low_floor(st), book.grid_history(st, closes=[1.0], entries=[.5], nets=[.01]).base_floor_cap)
                for st in book.by_idx if st.kind == "base"}
        self.assertEqual(seen, {1: (1.02, 1.02), 2: (1.01, 1.01), 3: (1.02, 1.02), 4: (0.0, None), 5: (1.03, 1.03), 6: (0.0, None)})

    def test_shared_auto_floor_cache_reused_by_a_growing_tape_answers_as_no_cache(self):
        """The shared fit is keyed by the members before its training bound, so a tape that grows by later closes reuses it: every floor asked of the growing
        tape (new StageHistory per close, as the simulator builds them) equals the floor of a history without any cache, and the fit is reused."""
        rng = random.Random(23)
        rows = [(i * 300.0, i * 300.0 - 10, rng.choice((.022, .019, -.010, -.041, .015, -.005, .03, -.02))) for i in range(500)]
        grid = sg.StageGrid.from_settings({})
        policy = sg.WindowAuto(1.12, 12, (1.1, 1.25, 1.5, 2.0, 3.0), .01, 0.0)
        cache = OrderedDict()
        fits = []
        original = auto_set_pf.fit
        with patch.object(auto_set_pf, "fit", side_effect=lambda pairs, *a: (fits.append(1), original(pairs, *a))[1]):
            for end in range(300, 500, 3):
                part = rows[:end]
                when = part[-1][0] + 30
                shared = sg.StageHistory(grid, *zip(*part), 48 * 3600, lambda _: 1.12, window_auto=policy, floor_cache=cache, floor_offset=0)
                got = [shared.root.floor(size, off, "pf", when) for size, off in ((4, 2), (8, 0), (12, 4))]
                n_shared = len(fits)
                plain = sg.StageHistory(grid, *zip(*part), 48 * 3600, lambda _: 1.12, window_auto=policy)
                want = [plain.root.floor(size, off, "pf", when) for size, off in ((4, 2), (8, 0), (12, 4))]
                del fits[n_shared:]
                self.assertEqual(got, want, end)
        self.assertLess(len(fits), 3 * len(range(300, 500, 3)) // 2)

    @patch.object(auto_set_pf, "REFIT_SECONDS", 3600)       # the rule is per refit slot; this fixture is laid out in hourly slots
    def test_shared_auto_floor_cache_never_serves_a_fit_of_another_training_window(self):
        """The shared cache is keyed by the exact tape membership, but a fit also depends on the training window (the hour boundary `upper`) and on the
        fallback floor. Orders that closed inside the current hour are left out of the fit until the next hour boundary: the tape (ids) is the same
        at both calls, the training samples are not, so the second call must refit and equal a history that never saw the cache. Simulator and
        engine disagreed on 23 of 60 sampled Sets (x01 overlay) before the key held the training slice."""
        rng = random.Random(907)
        rows = [(i * 300.0, i * 300.0 - 10, rng.choice((.022, .019, -.010, -.041, .015, -.005))) for i in range(120)]
        # 10 big winners closing right after the hour boundary 36000 and before the first call at 36030: fitted from 11:00 on only
        rows += [(36000.0 + .5 * k, 36000.0 + .5 * k - 5, .09) for k in range(1, 11)]
        grid = sg.StageGrid.from_settings({})
        policy = sg.WindowAuto(1.12, 12, (1.1, 1.25, 1.5, 2.0, 3.0), .01, 0.0)
        before, after = 10 * 3600 + 30, 11 * 3600 + 30
        cache = OrderedDict()
        shared = lambda: sg.StageHistory(grid, *zip(*rows), 4 * 3600, lambda _: 1.12, window_auto=policy, floor_cache=cache, floor_offset=500)
        alone = lambda: sg.StageHistory(grid, *zip(*rows), 4 * 3600, lambda _: 1.12, window_auto=policy)
        h1, h2, h3, h4 = shared(), alone(), alone(), shared()      # the tape holds its owner weakly: keep the histories alive
        first = h1.root.floor(4, 2, "pf", before)
        self.assertEqual(first, h2.root.floor(4, 2, "pf", before))
        want = h3.root.floor(4, 2, "pf", after)
        self.assertNotEqual(first, want, "the two training windows must fit differently or this probe proves nothing")
        self.assertEqual(h4.root.floor(4, 2, "pf", after), want)
        # a different fallback is a different Set of rules: never the other's floor
        other = sg.WindowAuto(1.30, 12, (1.1, 1.25, 1.5, 2.0, 3.0), .01, 0.0)
        probe = sg.StageHistory(grid, *zip(*rows), 4 * 3600, lambda _: 1.30, window_auto=other, floor_cache=cache, floor_offset=500)
        reference = sg.StageHistory(grid, *zip(*rows), 4 * 3600, lambda _: 1.30, window_auto=other)
        self.assertEqual(probe.root.floor(4, 2, "pf", after), reference.root.floor(4, 2, "pf", after))

    def test_shared_floor_cache_keeps_a_fit_while_newer_closes_join_and_refits_another_prefix(self):
        """The shared key reads the tape prefix before the training cut (performance 2026-12-17): closes after the cut join the tape without a refit and
        give the uncached floor; a tape whose earlier membership differs (one training row left out) is refitted and equals its own uncached floor."""
        rng = random.Random(911)
        rows = [(i * 300.0, i * 300.0 - 10, rng.choice((.022, .019, -.010, -.041, .015, -.005))) for i in range(130)]
        later = rows + [(39000.0 + 60 * k, 38990.0 + 60 * k, rng.choice((.03, -.02))) for k in range(8)]
        grid = sg.StageGrid.from_settings({})
        policy = sg.WindowAuto(1.12, 12, (1.1, 1.25, 1.5, 2.0, 3.0), .01, 0.0)
        at = 10 * 3600 + 30
        cache = OrderedDict()
        make = lambda r, shared: sg.StageHistory(grid, *zip(*r), 4 * 3600, lambda _: 1.12, window_auto=policy,
                                                 **({"floor_cache": cache, "floor_offset": 0} if shared else {}))
        fits = []
        real_fit = auto_set_pf.fit
        def counting(*a, **k):
            fits.append(1)
            return real_fit(*a, **k)
        with patch.object(auto_set_pf, "fit", counting):
            h1 = make(rows, True)
            first = h1.root.floor(4, 2, "pf", at)
            n = len(fits)
            h2 = make(later, True)
            self.assertEqual(h2.root.floor(4, 2, "pf", at), first)
            self.assertEqual(len(fits), n, "closes after the training cut must not refit")
            h3 = make(later, False)
            self.assertEqual(h3.root.floor(4, 2, "pf", at), first)
            # a child tape without one training row: another prefix, its own fit, equal to the uncached reading
            h4 = make(rows, True)
            ids = tuple(i for i in range(len(rows)) if i != 40)
            fitted = len(fits)
            got = h4.child(h4.root, sum(1 << j for j in range(len(rows)) if j != 40)).floor(4, 2, "pf", at)
            self.assertGreater(len(fits), fitted)
            h5 = make(rows, False)
            self.assertEqual(got, sg._Tape(h5, ids).floor(4, 2, "pf", at))

    def test_positive_and_negative_last_require_configured_pf(self):
        grid = sg.StageGrid.from_settings({})
        for kind, sign in (("positive", 1), ("negative", -1)):
            for floor, allowed in ((1.2, True), (1.4, False)):
                owner = sg.StageHistory(grid, (1, 2), (.5, 1.5), (.01 * sign, -.008 * sign),
                                        100, lambda n: floor)
                self.assertEqual(owner.root.test(2, 2, kind, 3) is not None, allowed)

    def test_negative_blocks_cannot_pass_a_losing_total_or_seed_a_child(self):
        grid = sg.StageGrid.from_settings({})
        w = sg.Window(0, 4, 1, "negative", "negative")
        rows = [(i, i - .1, -.01) for i in range(1, 12)]
        history = sg.StageHistory(grid, *zip(*rows), 100, lambda _: 1.1)
        tape = history.root
        self.assertIsNotNone(tape.test(4, 10, "negative", 12))
        self.assertIsNotNone(tape.test(1, 11, "negative", 12))
        for depth in (1, 2, 3):
            self.assertFalse(tape.passes(w, depth, 12))
            self.assertEqual(tape.child_mask(w, depth), 0)
        mixed = [(.02 if i % 5 else -.002) for i in range(1, 13)]
        owner = sg.StageHistory(grid, tuple(range(1, 13)), tuple(i-.1 for i in range(1, 13)),
                                mixed, 100, lambda _: 1.1)
        eligible = sg.Window(0, 4, 1, "negative", "positive")
        self.assertTrue(owner.root.passes(eligible, 3, 11))
        self.assertTrue(owner.root.child_mask(eligible, 3) & (1 << 10))

    def test_each_parent_and_sign_matches_plain_walk(self):
        downstream = {"short": [4], "last": [1], "longModes": ["none", "inherit"]}
        grid = sg.StageGrid.from_settings({"base": {"long": [10, 20], "short": [4], "last": [1, 2]},
                                         "main": downstream, "real": downstream, "exec": downstream})
        rng = random.Random(8)
        rows = [sg.StageOrder(i // 2, i // 2 - i % 4, (.004 if i >= 130 and i % 10 else rng.choice([.002, .003, .004, -.001, -.002, -.003])))
                for i in range(220)]
        history = sg.StageHistory(grid, *zip(*rows), 80, lambda _: 1.05)
        examples = []
        for now in (27, 58, 96, 106, 111):
            expected, paths = plain(grid, rows, now, 80, 1.05)
            got = history.evaluate(now, streams=True)
            base_positions = {row for path, stream in paths.items() if len(path) == 1 for row in stream}
            expected_base = tuple(i for i, row in enumerate(rows) if row in base_positions)
            self.assertEqual(got.validated_base_ids, expected_base)
            self.assertEqual(got.validated_base.count, len(expected_base))
            for tally, (n, full, qualified, gain, loss, orders) in zip(got.counts, expected):
                self.assertEqual((tally.evaluated, tally.sample_full, tally.qualified, tally.orders), (n, full, qualified, orders))
                self.assertAlmostEqual(tally.gain, gain)
                self.assertAlmostEqual(tally.loss, loss)
            self.assertEqual(got.ready, any(len(k) == 4 for k in paths))
            if got.path:
                self.assertEqual(got.streams, tuple(paths[got.path[:i]] for i in range(1, len(got.path) + 1)))
                for w, total, blocks in zip(got.path, got.selected_evidence, got.selected_blocks):
                    self.assertEqual(tuple(e.count for e in blocks), (w.long, w.short, w.last))
                    self.assertEqual(total, sum(blocks, sg.Evidence()))
                    for ev, sign in zip(blocks[1:], (w.short_mode, w.last_mode)):
                        self.assertEqual(ev.gain < ev.loss, sign == "negative")
                for i, (evidence, stream) in enumerate(zip(got.post_evidence, got.streams), 1):
                    self.assertEqual(evidence.count, len(stream))
                    self.assertAlmostEqual(evidence.gain, math.fsum(max(0, r.net) for r in stream))
                    self.assertAlmostEqual(evidence.loss, math.fsum(max(0, -r.net) for r in stream))
                    if i > 1:
                        self.assertLessEqual(set(got.row_ids[i - 1]), set(got.row_ids[i - 2]))
            if got.ready:
                examples.append(got.path)
            for key in paths:
                self.assertEqual(history.stream(key, now - 80, now)[-1], paths[key])
        self.assertTrue(examples, "fixture must qualify at Exec")
        expected, paths = plain(grid, rows, 111, 80, 1.05)
        finals = [path for path in paths if len(path) == 4]
        self.assertGreater(len(finals), 1)
        best = history.evaluate(111).path
        other = next(path for path in finals if path != best)
        identity = sg.lane_id("set1", other)
        self.assertEqual(grid.path("set1", identity), other)
        self.assertEqual(grid.path("set2", identity), ())
        this_real = tuple((row.close, row.net) for row in paths[other[:3]])
        self.assertEqual(history.active_real(other, 111, 200), this_real)
        self.assertIsNone(history.active_real(other, 1, 200))
        short_output = history.evaluate(111, streams=True, limit=2)
        self.assertEqual(short_output.post_evidence, history.evaluate(111, streams=True).post_evidence)
        report = short_output.report(grid, "set1")
        self.assertEqual(report["parentIds"]["base"], "set1")
        self.assertEqual(report["parentIds"]["exec"], report["setIds"]["real"])
        self.assertTrue(all(report["selectedBlocks"][stage]["last"]["orders"] for stage in sg.STAGES))
        self.assertGreater(short_output.validated_base.count, len(short_output.row_ids[0]))

    def test_native_and_replay_relations_read_every_qualified_base_lane_once(self):
        book = se.SetBook()
        book.load({"stageLastN": {"base":{"long":[10,20],"short":[4],"last":[1,2]}},
                   "setMinStep": 4, "setStepMax": 4, "stratIndications": False,
                   "minPfStepAuto":False})
        st = next(st for st in book.by_idx if st.kind == "base")
        cost = se.cost_as_frac(book.cost_pct)
        rng = random.Random(8)
        tape = [(60*i, "ADA-USDT" if i%2 else "BTC-USDT", "LONG", 0.0,
                 cost+rng.choice((.014,.02,.028,-.003,-.016)), 30, "tp", st.id)
                for i in range(1,160)]
        now = 160*60
        got = book.grid_history(st,tape).evaluate(now,streams=True,limit=2)
        self.assertTrue(got.validated_base_ids)
        self.assertGreater(len(got.validated_base_ids),len(got.row_ids[0]))
        seen = []
        book.set_processed(st,tape,now,relations=SimpleNamespace(add=lambda cell,rows: seen.extend(rows)),
                           grid_result=got)
        self.assertEqual(st.exec_grid.validated_base, got.validated_base)
        self.assertEqual(st.exec_grid.validated_base_ids, ())
        self.assertEqual((st.exec_grid.row_ids, st.exec_grid.streams), ((), ()))
        self.assertEqual(st.exec_grid.report(book.stage_grid, st.id), got.report(book.stage_grid, st.id))
        tx = [row[0] for row in tape]
        te = [row[0]-row[5] for row in tape]
        tapes = SimpleNamespace(by_set={st.idx:(tx,te,[row[4] for row in tape])},cf=cost,
                                symbols_by_set={st.idx:tuple(row[1] for row in tape)})
        self.assertEqual(seen, relation_rows(book,tapes,st,now))
        self.assertEqual(len(seen),got.validated_base.count)
        self.assertEqual(len({(r[0],r[1],r[2]) for r in seen}),len(seen))

    def test_rolling_thresholds_do_not_change_older_memberships(self):
        downstream = {"short": [4], "last": [1], "longModes": ["none"]}
        grid = sg.StageGrid.from_settings({"base": {"long": [10], "short": [4], "last": [1]},
                                         "main": downstream, "real": downstream, "exec": {**downstream, "short": [20, 30]}})
        rng = random.Random(32)
        rows = [sg.StageOrder(i, i - (i % 4), rng.choice((.01, .02, .04, -.017))) for i in range(760)]
        at = lambda decision: 1.10 if decision < 420 else 1.65
        now, lookback = 650, 550
        history = sg.StageHistory(grid, *zip(*rows), lookback, lambda _: 1.65, entry_floor=at)
        full = history.evaluate(now, streams=True)
        _, paths = plain(grid, rows, now, lookback, at)
        self.assertTrue(full.ready)
        self.assertEqual(full.streams, tuple(paths[full.path[:i]] for i in range(1, 5)))
        self.assertNotEqual(full.streams[0], sg.StageHistory(grid, *zip(*rows), lookback, lambda _: 1.65).stream(
            full.path, now - lookback, now)[0])
        shortened = [r for r in rows if r.close < now]
        older = sg.StageHistory(grid, *zip(*shortened), lookback, lambda _: 1.65, entry_floor=at)
        self.assertEqual(full, older.evaluate(now, streams=True))

    def test_equal_clock_and_insufficient_lanes(self):
        grid = sg.StageGrid.from_settings({"base": {"long": [10], "short": [4], "last": [1]}})
        rows = [sg.StageOrder(i, i-1, .01) for i in range(1, 16)]
        history = sg.StageHistory(grid, *zip(*rows), 60, lambda _: 1.05)
        self.assertEqual(history.evaluate(15).counts[0].sample_full, 0)
        result = history.evaluate(16)
        self.assertEqual(result.counts[0].sample_full, 4)   # one L10/S4/Last1 combination, four sign pairs
        self.assertEqual(result.counts[0].qualified, 1)
        self.assertEqual(result.counts[1].sample_full, 0)
        self.assertFalse(result.ready)
        self.assertEqual(sg.Evidence(2, 0, 0).report()["pf"], 1.0)
        self.assertIsNone(sg.Evidence().report()["pf"])

    @unittest.skipIf(sg.np is None, "optional vector operations unavailable")
    def test_vector_mask_matches_scalar(self):
        grid = sg.StageGrid.from_settings({})
        rng = random.Random(23)
        rows = [sg.StageOrder(i // 2, i // 2 - i % 4, rng.choice([.001, -.001, -.003, .003150000000001, 0, 2e-13]))
                for i in range(500)]
        without = lambda xs: len(xs) >= 3 and math.fsum(xs) < .001
        vector = sg.StageHistory(grid, *zip(*rows), 99, lambda _: 1.05, main_filter=without, filter_need=3)
        with patch.object(sg, "np", None):
            scalar = sg.StageHistory(grid, *zip(*rows), 99, lambda _: 1.05,
                                     main_filter=without, filter_need=3).evaluate(238, streams=True)
        self.assertEqual(vector.evaluate(238, streams=True), scalar)

    @unittest.skipIf(sg.np is None, "optional vector operations unavailable")
    def test_scoped_auto_vector_mask_matches_scalar_at_hour_boundaries(self):
        block = {"short": [4, 8], "last": [1, 2]}
        grid = sg.StageGrid.from_settings({"base": {**block, "long": [10, 20]},
                                           **{s: {**block, "longModes": ["none"]} for s in sg.STAGES[1:]}})
        policy = sg.WindowAuto(1.14, 10, (1.1, 1.25, 1.5), .05, 0.0)
        rng = random.Random(61)
        closes = [float(i * 60 + 60) for i in range(540)]
        entries = [t - rng.choice((1, 60, 61, 290)) for t in closes]
        nets = [rng.choice((.003, .005, .007, -.001, -.004, -.006)) for _ in closes]
        args = grid, closes, entries, nets, 6 * 3600, lambda _: 1.14
        vector = sg.StageHistory(*args, window_auto=policy)
        scalar = sg.StageHistory(*args, window_auto=policy)
        for minute in (479, 480, 481, 540):
            now = minute * 60.0
            with patch.object(sg, "np", None):
                expected = scalar.evaluate(now, streams=True)
            self.assertEqual(vector.evaluate(now, streams=True), expected)

    def test_exec_gate_mirror_sides_and_settlement(self):
        book = se.SetBook()
        book.load({"stageLastN": {"enabled": True}, "histEnabled": True, "setStepMax": 3, "setMinStep": 3})
        st = book.by_idx[0]
        rows = [(60.0*i, "TEST-USDT", "LONG", .01, .011, 1.0, "tp", st.id) for i in range(1, 161)]
        st.hist = [dict(zip(se._ROW_KEYS, row)) for row in rows]
        book._score_one(st, 161*60.0)
        lane = book.exec_lane_id(st)
        self.assertEqual(book.gate_reason(st), "")
        self.assertTrue(lane.startswith(st.id + "/base:"))
        rejected = book.by_idx[1]
        rejected.hist = st.hist[:25]
        book._score_one(rejected, 161*60.0)
        self.assertEqual(book.exec_lane_id(rejected), "")
        self.assertTrue(book.gate_reason(rejected))
        pulse = pt.Pulse.__new__(pt.Pulse)
        pulse.sets, pulse.open, pulse.owned_syms, pulse.seen_fill_cids = book, {}, set(), set()
        pulse.volume_factor, pulse.equity, pulse.size_pct = 1, 1000, 1
        self.assertEqual(pulse.sized_notional(), 2)
        pulse.strict_size_cap, pulse.size_max = True, 25
        self.assertEqual(pulse.strict_entry_budget(), 2)
        book.group_gate = book.config_gate = True
        gate = SimpleNamespace(scope_allows=lambda *_: (False, "stale-real-scope"), axes={"last": SimpleNamespace(enabled=True)})
        with patch.object(pulse, "coord", gate, create=True), patch.object(se.time, "time", return_value=161*60.0):
            self.assertEqual(pulse._scope_choice(st.pack), (st, "pos", ""))
        book.group_gate = book.config_gate = False
        long = pt.Position("TEST-USDT", "LONG", 1, 100, 1, 99, 102, 100, exec_lane_id=lane, order_id="101", set_id=st.id)
        short = pt.Position("TEST-USDT", "SHORT", 1, 100, 1, 101, 98, 100, exec_lane_id=lane, order_id="201", set_id=st.id)
        pulse.track_position(long)
        pulse.track_position(short)
        self.assertEqual(len(pulse.open), 2)
        self.assertEqual(book._held_exec_paths[st.id][lane], 2)
        self.assertTrue(pulse.quantity_controls_only())
        self.assertIs(pulse.tracked_position(long.symbol, "SHORT"), short)
        long.fee_legs = {"101": {}, "102": {}}
        long.control_fill_state = {"102": {}, "103": {}}
        self.assertEqual(pt.count_position_orders(long), 3)
        with tempfile.TemporaryDirectory() as tmp, patch.object(pt, "OPEN_PATH", str(Path(tmp) / "open.json")):
            self.assertTrue(pulse.save_open_book())
            pulse.forget_position(long)
            pulse.forget_position(short)
            pulse._load_open_book()
        restored = pulse.tracked_position(long.symbol, "LONG")
        self.assertEqual(restored.exec_lane_id, lane)
        pulse.forget_position(restored)
        self.assertEqual(book._held_exec_paths[st.id][lane], 1)
        self.assertEqual(len(pulse.open), 1)
        settled = pt.Closed(161*60.0, long.symbol, long.side, 1, 100, 101, .9, .01, "tp", 60,
                            exec_lane_id=lane, filled_orders=3, set_id=st.id, net_pnl_pct=.009)
        loss = pt.Closed(162*60.0, long.symbol, long.side, 1, 100, 99, -.6, -.01, "sl", 60,
                         exec_lane_id=lane, filled_orders=2, set_id=st.id, net_pnl_pct=-.006)
        pulse._exec_note(settled)
        pulse._exec_note(loss)
        report = pulse.execution_snapshot()["exec"]
        self.assertEqual((report["activePositions"], report["activeFilledOrders"], report["closedFilledOrders"]), (1, 1, 5))
        self.assertEqual(report["pf"], 1.5)
        before = st.exec_grid
        book.on_live_close(loss)
        self.assertIs(st.exec_grid, before)

    def test_exec_reentry_rests_only_its_side_and_uses_settled_net(self):
        pulse = pt.Pulse.__new__(pt.Pulse)
        pulse.sets = SimpleNamespace(stage_grid=True, pause_minutes=lambda *_: 9, cooldown_bars=2)
        pulse.cooldown, pulse.ignore_syms = {}, {}
        pulse.position_cost_pct = .176
        pos = pt.Position("TEST-USDT", "LONG", 1, 100, 601, 99, 102, 100, exec_lane_id="lane")
        with patch.object(pt.time, "time", return_value=609):
            pulse.rest_position_slot(pos, 0)
            self.assertTrue(pulse.entry_slot_rests(pos.symbol, "LONG", 609))
            self.assertFalse(pulse.entry_slot_rests(pos.symbol, "LONG", 660))
            self.assertFalse(pulse.entry_slot_rests(pos.symbol, "SHORT", 609))
            pause = pulse.symbol_backoff(pos.symbol, .0014, 62, "tp", True, "general", 1,
                                         net_pnl_pct=.0003)
            self.assertEqual(pause, 540)
            pulse.rest_position_slot(pos, pause)
            pulse.rest_position_slot(pos, 90)
            self.assertTrue(pulse.entry_slot_rests(pos.symbol, "LONG", 1000))
            self.assertFalse(pulse.entry_slot_rests(pos.symbol, "SHORT", 1000))
            pulse.cooldown[pos.symbol] = 1200
            self.assertTrue(pulse.entry_slot_rests(pos.symbol, "SHORT", 1000))

    def test_exec_cash_pf_includes_reported_funding_on_restart(self):
        pulse = pt.Pulse.__new__(pt.Pulse)
        win = pt.Closed(1795254001, "BTC-USDT", "LONG", 1, 100, 101, .9, .01, "tp", 60,
                        funding_usdt=-.3, exec_lane_id="lane", filled_orders=2, net_pnl_pct=.009)
        loss = pt.Closed(1795254002, "BTC-USDT", "SHORT", 1, 100, 101, -.6, -.01, "sl", 60,
                         funding_usdt=.1, exec_lane_id="lane", filled_orders=2, net_pnl_pct=-.006)
        for row in (win, loss):
            pulse._exec_note(row)
        before = pulse.exec_scope["stage:exec"].copy()
        self.assertAlmostEqual(before["cash_gain"] / before["cash_loss"], 1.2)
        self.assertAlmostEqual(before["return_gain"] / before["return_loss"], 1.5)
        self.assertAlmostEqual(before["reported_funding"], -.2)
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "closed.jsonl"
            ledger.write_text("".join(json.dumps(asdict(row)) + "\n" for row in (win, loss)))
            with patch.object(pt, "TRADES_PATH", str(ledger)), patch.object(pt, "downtime_intervals", return_value=()), \
                    patch.object(pt.time, "time", return_value=1795254090):
                pulse._exec_boot()
        self.assertEqual(pulse.exec_scope["stage:exec"], before)

    def test_flat_probe_preserves_one_way_and_hedge_slots(self):
        pulse = pt.Pulse.__new__(pt.Pulse)
        pos = pt.Position("TEST-USDT", "SHORT", 1, 100, 601, 101, 98, 100)
        for side, qty in (("BOTH", "-1"), ("SHORT", "1"), ("SHORT", "NaN")):
            response = {"code": 0, "data": [{"symbol": pos.symbol, "positionSide": side, "positionAmt": qty}]}
            pulse.api = SimpleNamespace(get=lambda _: response)
            self.assertFalse(pulse._exchange_flat(pos))
        response["data"][0].update(positionSide="LONG", positionAmt="1")
        self.assertTrue(pulse._exchange_flat(pos))

    def test_exec_entry_scan_reuses_pack_side_ranks_across_200_symbols(self):
        pulse = pt.Pulse.__new__(pt.Pulse)
        book = se.SetBook()
        book.stage_grid = sg.StageGrid.from_settings({})
        pulse.sets, pulse.open, pulse.cooldown = book, {}, {}
        symbols = [f"TEST{i}-USDT" for i in range(200)]
        pulse.cooldown[pulse.position_key(symbols[0], "LONG")] = 1000
        signals = [("scoped", 1, .9, "test"), ("general", 1, .8, "test"), ("general", -1, .7, "test")]
        pulse._entry_sig = {symbol: (540, signals) for symbol in symbols}
        with patch.object(pt, "SYMBOLS", symbols), patch.object(book, "entry_signals_pending", return_value=False), \
                patch.object(book, "symbol_allows", side_effect=lambda pack, sym: pack != "scoped" or sym == symbols[-1]), \
                patch.object(pulse, "_scope_choice", return_value=(object(), "pos", "")) as pick:
            candidates = pulse.set_entry_candidates(now=610)
        self.assertEqual(len(candidates), 399)
        self.assertEqual(pick.call_count, 3)
        self.assertIn("set:scoped:", candidates[pulse.position_key(symbols[-1], "LONG")][3])
        self.assertIn("set:general:", candidates[pulse.position_key(symbols[1], "LONG")][3])


    def test_extended_history_matches_a_history_built_from_the_longer_slice(self):
        """A close that stays inside the history window appends to the kept StageHistory. The next evaluate must match a history built from the longer slice."""
        rng = random.Random(19)
        rows = [(i * 60.0, i * 60.0 - 30.0, rng.choice((0.02, -0.01, 0.015, -0.02))) for i in range(80)]
        grid = sg.StageGrid.from_settings({"enabled": True})
        closes, entries, nets = zip(*rows)
        kept = sg.StageHistory(grid, closes[:60], entries[:60], nets[:60], 4 * 3600, lambda _: 1.12)
        before = kept.evaluate(rows[59][0] + 1, streams=False)
        self.assertTrue(kept.extend(closes, entries, nets))
        after = kept.evaluate(rows[-1][0] + 1, streams=True)
        fresh = sg.StageHistory(grid, closes, entries, nets, 4 * 3600, lambda _: 1.12)
        self.assertEqual(after, fresh.evaluate(rows[-1][0] + 1, streams=True))
        self.assertNotEqual(before.counts, after.counts)
        # The stress test and the continuous promotion keep figures per row too: they must grow with the tape (the simulator crashed on it).
        for extra in ({"stress2bp": True}, {"stress2bp": True, "stressBps": .5, "mainHalves": True}, {"continuous": True}):
            strict = sg.StageGrid.from_settings({"enabled": True, **extra})
            grown = sg.StageHistory(strict, closes[:60], entries[:60], nets[:60], 4 * 3600, lambda _: 1.12)
            grown.evaluate(rows[59][0] + 1)
            self.assertTrue(grown.extend(closes, entries, nets))
            whole = sg.StageHistory(strict, closes, entries, nets, 4 * 3600, lambda _: 1.12)
            self.assertEqual(grown.evaluate(rows[-1][0] + 1, streams=True), whole.evaluate(rows[-1][0] + 1, streams=True), extra)
        # A changed prefix is a different tape: extend refuses and the caller rebuilds.
        mutated = list(closes)
        mutated[3] += 1
        self.assertFalse(kept.extend(mutated, entries, nets))

    def test_grid_publishes_main_real_and_exec_streams_separately(self):
        """Each stage set holds only the orders that passed the stage before it. Main, Real and Exec are different tapes."""
        small = {"short": [4], "last": [1], "shortModes": ["positive"], "lastModes": ["positive"]}
        book = se.SetBook()
        book.load({"histLookbackBars": 200, "histLookbackAuto": False, "minPfStepAuto": False,
                   "stageLastN": {"base": {**small, "long": [10]},
                                  **{stage: {**small, "longModes": ["none"]} for stage in sg.STAGES[1:]}}})
        st = next(item for item in book.by_idx if item.kind == "base")
        tape = [(60.0 * i, "BTC-USDT", "LONG", 0.0, 0.02 if i % 5 else -0.004, 30, "tp", st.id) for i in range(1, 120)]
        now = 120 * 60
        got = book.grid_history(st, tape).evaluate(now, streams=True)
        self.assertTrue(got.ready)
        self.assertEqual(len(got.streams), 4)
        book.set_processed(st, tape, now, grid_result=got)
        self.assertEqual(len(st.proc), len(got.streams[0]))
        self.assertEqual(len(st.real), len(got.streams[1]))
        self.assertEqual(len(st.exe), len(got.streams[2]))
        self.assertEqual([row[0] for row in st.proc], [row.close for row in got.streams[0]])
        self.assertEqual([row[0] for row in st.real], [row.close for row in got.streams[1]])
        self.assertEqual([row[0] for row in st.exe], [row.close for row in got.streams[2]])
        self.assertGreater(len(st.proc), len(st.real))
        self.assertGreater(len(st.real), len(st.exe))
        main, real, _neg, _short = book._streams(st, now=now)
        self.assertEqual(len(main), len(st.proc))
        self.assertEqual(len(real), len(st.real))
        row = next(item for item in book.snapshot()["index"] if item["id"] == st.id)
        self.assertEqual(row["mainN"], len(st.proc))
        self.assertEqual(row["realN"], len(st.real))



class RatioFloorTests(unittest.TestCase):
    """minPfRatio (owner 2026-12-24): CTS-K-N's take-profit ladder, one meaning for manual and Auto, re-fits after N results."""
    # reference values computed with CTS-K-N lib/main-trade-profit-factor.ts stageThresholdsFromTakeProfit (step x 0.1 %, factor, increase 1)
    LADDER = {(1, 4): (1.04, 1.044, 1.0484, 1.0532), (2, 4): (1.08, 1.088, 1.0968, 1.1065), (5, 4): (1.2, 1.22, 1.242, 1.2662),
              (10, 4): (1.4, 1.44, 1.484, 1.5324), (18, 4): (1.72, 1.792, 1.8712, 1.9583), (2, 1): (1.02, 1.022, 1.0242, 1.0266),
              (50, 10): (6.0, 6.5, 7.05, 7.655)}

    def test_the_same_ratio_moves_auto_from_orders_to_pf(self):
        self.assertEqual([auto_set_pf.ratio_orders_factor(r) for r in (1, 4, 7, 10)], [.9, .6, .3, 0.0])

    def test_ladder_equals_cts_k_n(self):
        for (step, ratio), want in self.LADDER.items():
            base = auto_set_pf.ratio_floor(step * .1, ratio)
            self.assertEqual(tuple(sg.stage_floor(base, d, .1) for d in range(4)), want, (step, ratio))
        self.assertEqual([auto_set_pf.ratio_of(v) for v in (None, 0, "4", 10, 11, 4.5, "x", math.inf)], [0, 0, 4, 10, 0, 0, 0, 0])
        self.assertEqual(sg.stage_floor(1.4, 3, .1, 1.45), 1.45)
        self.assertEqual(sg.stage_floor(1.4, 0, .1, 1.27), 1.4)

    def rows(self, n=700, seed=5):
        rng, now, out = random.Random(seed), 0.0, []
        for i in range(n):
            now += rng.choice((60, 120, 300))
            out.append((now, now - rng.choice((30, 90, 600)), rng.gauss(.0012 if (i // 60) % 2 else -.0002, .006)))
        return sorted(out)

    def test_each_stage_asks_its_own_floor(self):
        grid, rows = sg.StageGrid.from_settings({"enabled": True}), self.rows()
        for policy in (None, sg.WindowAuto(1.12, 100000, (1.1, 1.3), .01, 0.0)):
            asked, real = {}, sg._Tape.floor
            def spy(tape, size, offset, kind, when):
                value = real(tape, size, offset, kind, when)
                asked.setdefault(tape.depth, set()).add(round(value, 6))
                return value
            with patch.object(sg._Tape, "floor", spy), fastcore.python_only():      # the spy sits in the Python walk
                history = sg.StageHistory(grid, *zip(*rows), 30 * 3600, lambda _: 1.12, window_auto=policy, stage_increase=.1)
                staged = history.evaluate(rows[-1][0] + 1)
            self.assertGreaterEqual(len(asked), 3)
            for depth, values in asked.items():
                self.assertEqual(values, {sg.stage_floor(1.12, depth, .1)}, depth)
            plain = sg.StageHistory(grid, *zip(*rows), 30 * 3600, lambda _: 1.12, window_auto=policy).evaluate(rows[-1][0] + 1)
            self.assertEqual(staged.counts[0], plain.counts[0], "Base keeps its floor")
            self.assertNotEqual(staged.counts[1:], plain.counts[1:])

    def test_refit_follows_results_not_the_clock(self):
        """With refit_every N the floor moves exactly every N closed results, reads only earlier ones, and the vector and scalar paths agree."""
        rows = self.rows()
        policy = sg.WindowAuto(1.12, 12, (1.02, 1.1, 1.25, 1.5, 2.0), .01, 0.6, 25)
        grid = sg.StageGrid.from_settings({"enabled": True})
        history = sg.StageHistory(grid, *zip(*rows), 30 * 3600, lambda _: 1.12, window_auto=policy)
        base = 20 + 12
        seen = [history.root.floor(20, 0, "pf", rows[k][0] + 1e-3) for k in range(len(rows))]
        moves = [k + 1 for k in range(1, len(rows)) if seen[k] != seen[k - 1]]
        self.assertTrue(moves)
        self.assertTrue(all((k - base) % 25 == 0 for k in moves), moves)
        self.assertTrue(any(int(rows[k - 1][0] // auto_set_pf.REFIT_SECONDS) == int(rows[k - 26][0] // auto_set_pf.REFIT_SECONDS) for k in moves))
        k = moves[-1]
        future = [r if i < k else (r[0], r[1], -r[2]) for i, r in enumerate(rows)]
        other = sg.StageHistory(grid, *zip(*future), 30 * 3600, lambda _: 1.12, window_auto=policy)
        self.assertEqual(other.root.floor(20, 0, "pf", rows[k - 1][0] + 1e-3), seen[k - 1])
        for size, offset, kind in ((20, 0, "pf"), (10, 3, "pf"), (8, 0, "negative")):
            scalar = 0
            for i in range(len(rows)):
                lo, hi = history.root.indices(history.entries[i])
                if hi - offset - lo >= size and history.root.test(size, hi - offset, kind, history.entries[i], offset) is not None:
                    scalar |= 1 << i
            if sg.np is not None:                 # without numpy only the scalar path exists
                self.assertEqual(history.root.vector_mask(size, offset, kind), scalar, (size, offset, kind))


if __name__ == "__main__":
    unittest.main()
