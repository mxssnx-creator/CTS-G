"""Block recovery and Auto are isolated by exact Set, lane, relation and count."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server' / 'pulse'))
from block_rounds import RoundsBook, config_of, keys_of


def keys(set_id, relation_lane='pos', symbol='BTC-USDT'):
    return keys_of(symbol, 1, 'trend', 'base', 3, relation_lane, set_id)


class BlockSetScope(unittest.TestCase):
    def config(self, relation='step', auto=False):
        return config_of({'enabled': True, 'relations': [relation], 'maxMult': 4,
                          'auto': auto, 'autoN': 3, 'autoMin': 1, 'autoPf': 1.0,
                          'counts': {'1': {'on': True, 'ratio': 1.0},
                                     '2': {'on': True, 'ratio': .5}}})

    @staticmethod
    def trade(book, key, pid, result):
        mult = book.ask(key)[0]
        book.opened(pid, key, mult)
        book.closed(pid, result)
        return mult

    def test_serial_active_independent_recovery(self):
        for relation in ('set', 'overall'):
            cfg = self.config(relation)
            cfg.counts[1].active = 1
            book = RoundsBook(cfg=cfg)
            key = keys('one')
            book.opened('a', key)
            book.opened('b', key)
            book.closed('b', -1)
            book.closed('a', -1)
            self.assertEqual(book.ask(key)[0], 1.5)
            self.trade(book, key, 'c', -1)
            self.assertEqual(book.ask(key)[0], 2.5)
            book.opened('d', key, 2.5)
            self.assertEqual(book.ask(key)[0], 1.)
            book.closed('d', 1)
            one = book.groups[book.gid(relation, key[relation], 1)]
            self.assertEqual((one['level'], one['net']), (1, 0.))
            self.trade(book, key, 'e', .01)
            self.assertEqual(one['level'], 0)
            self.assertEqual(book.ask(key)[0], 1.5)
            self.assertEqual(one['skippedOpen'], 1)

    def test_parallel_counts_wait_only_on_their_own_full_block(self):
        for relation in ('set','overall','step','symbol','direction','indication','type','symbol+direction'):
            with self.subTest(relation=relation):
                cfg = self.config(relation)
                book = RoundsBook(cfg=cfg)
                btc, eth = keys('same'), keys('same',symbol='ETH-USDT')
                book.opened('a',btc)
                book.opened('b',btc)
                book.opened('c',btc)
                book.opened('eth',eth)
                def state(key,n):
                    return book.groups[book.gid(relation,key[relation],n)]
                for n in range(1,7):
                    self.assertEqual(len(state(btc,n)['open']),1)
                    self.assertEqual(state(btc,n)['open'][0]['n'],min(3,n))
                    self.assertEqual(state(eth,n)['open'][0]['n'],1)
                book.closed('b',-1)
                self.assertEqual(book.ask(btc)[0],1)
                book.closed('eth',-1)
                self.assertEqual(book.ask(eth)[0],2)
                book.closed('a',-1)
                self.assertEqual(book.ask(btc)[0],2.5)
                book.opened('d',btc,2.5)
                self.assertEqual(state(btc,3)['seq'],1)
                self.assertEqual(state(btc,2)['seq'],2)
                self.assertEqual(state(btc,1)['seq'],2)

    def test_restart_waits_only_for_unsettled_full_counts(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = self.config('overall')
            path = str(Path(td) / 'rounds.json')
            book = RoundsBook(path, cfg)
            btc = keys('same')
            book.opened('a', btc)
            book.opened('b', btc)
            book.closed('b', -1)
            book.save()
            restored = RoundsBook(path, cfg)
            restored.opened('c', btc)
            restored.opened('d', keys('same', symbol='ETH-USDT'))
            def waiting():
                return {(r['symbol'], r['count']) for r in restored.snapshot()['auto'] if r['waiting']}
            self.assertEqual(waiting(), {('BTC-USDT', 1), ('BTC-USDT', 2),
                                         ('BTC-USDT', 3), ('ETH-USDT', 1)})
            restored.closed('a', -1)
            self.assertEqual(waiting(), {('BTC-USDT', 3), ('ETH-USDT', 1)})
            self.assertEqual(restored.ask(btc)[0], 2.5)
            restored.closed('c', 4)
            self.assertEqual(waiting(), {('ETH-USDT', 1)})
            self.assertEqual(restored.ask(btc)[0], 2.5)

    def test_partial_delivery_allocates_only_received_extra(self):
        book = RoundsBook(cfg=self.config())
        key = keys('one')
        self.trade(book, key, 'a', -1)
        self.trade(book, key, 'b', -1)
        book.opened('c', key, 1.3)
        parts = book.members['c']['at']
        self.assertAlmostEqual(sum(x[3]-1 for x in parts), .3)
        self.assertAlmostEqual(parts[0][3], 1.2)
        self.assertAlmostEqual(parts[1][3], 1.1)

    def test_step_relation_never_borrows_sibling_set_or_lane(self):
        book = RoundsBook(cfg=self.config())
        a, b, negative = keys('trend:L:st3:sl1'), keys('trend:L:st3:sl2'), keys('trend:L:st3:sl1', 'neg')
        self.trade(book, a, 'a1', -1)
        self.assertEqual(book.ask(a)[0], 2)
        self.assertEqual(book.ask(b)[0], 1)
        self.assertEqual(book.ask(negative)[0], 1)
        self.trade(book, a, 'a2', -1)
        self.assertEqual(book.ask(a)[0], 2.5, 'count two is an independent procedure')
        self.assertEqual(book.ask(b)[0], 1)

    def test_overall_is_independent_per_symbol_and_set(self):
        book = RoundsBook(cfg=self.config('overall'))
        first = keys('same', symbol='BTC-USDT')
        second = keys('same', symbol='ETH-USDT')
        other = keys('other', symbol='ETH-USDT')
        self.trade(book, first, 'one', -1)
        self.assertEqual(book.ask(second)[0], 1)
        self.assertEqual(book.ask(first)[0], 2)
        self.assertEqual(book.ask(other)[0], 1)

    def test_scope_coverage_counts_what_is_working_per_set(self):
        book = RoundsBook(cfg=self.config('overall'))
        a, a2, b = keys('same', symbol='BTC-USDT'), keys('same', symbol='ETH-USDT'), keys('other')
        self.assertEqual(book.snapshot()['scopeCoverage'], {'procedures': 0, 'withBlock': 0, 'autoDecided': 0, 'raisingNow': 0, 'sets': 0})
        self.trade(book, a, 'x1', -1)               # Set "same" completes a losing block on BTC ...
        book.opened('y1', b, 1)                     # ... Set "other" has only an open position
        cov = book.snapshot()['scopeCoverage']
        self.assertEqual((cov['sets'], cov['raisingNow']), (2, 1))
        self.assertEqual(cov['withBlock'], 1)       # the block completed on BTC counts for the Set
        self.assertEqual(book.ask(a)[0], 2)
        self.assertEqual(book.ask(a2)[0], 1)        # but it raises only its own symbol

    def test_missing_or_legacy_scope_cannot_create_a_new_pooled_procedure(self):
        book = RoundsBook(cfg=self.config())
        book.opened('unscoped', {'step': 'trend|3|pos|L'}, 1)
        self.assertEqual(book.ask({'step': 'trend|3|pos|L'}), (1.0, []))
        self.assertFalse(book.groups)
        self.assertFalse(book.members)

    def test_auto_uses_only_that_sets_own_raise_results(self):
        for relation in ('set', 'step', 'overall'):
            with self.subTest(relation=relation):
                cfg = self.config(relation, auto=True)
                cfg.counts[2].on, cfg.counts[2].ratio = False, 0
                book = RoundsBook(cfg=cfg)
                a, b = keys('trend:L:st3:sl1'), keys('trend:L:st3:sl2')
                self.trade(book, a, 'a1', -1)
                self.trade(book, a, 'a2', .51)  # strict recovery requires a positive balance
                self.trade(book, a, 'a3', -1)
                self.trade(book, b, 'b1', -1)
                self.trade(book, b, 'b2', -.5)
                self.assertGreater(book.ask(a)[0], 1)
                self.assertEqual(book.ask(b)[0], 1, 'a profitable sibling cannot permit a losing Set')

    def test_unknown_close_does_not_turn_a_partial_block_into_a_win(self):
        cfg = self.config()
        cfg.counts[1].on = False
        book = RoundsBook(cfg=cfg)
        a = keys('trend:L:st3:sl1')
        self.trade(book, a, 'one', -1)
        self.trade(book, a, 'unknown', None)
        self.assertEqual(book.ask(a)[0], 1, 'an unscored block cannot start a recovery')
        self.trade(book, a, 'three', -1)
        self.trade(book, a, 'nonfinite', float('inf'))
        self.assertEqual(book.ask(a)[0], 1, 'a nonfinite return cannot score a block')

    def test_unknown_auto_result_is_not_replaced_by_older_wins(self):
        cfg = self.config('set', auto=True)
        cfg.auto_n = 2
        cfg.counts[2].on, cfg.counts[2].ratio = False, 0
        book = RoundsBook(cfg=cfg)
        a = keys('same')
        self.trade(book, a, 'initial-loss', -1)
        self.trade(book, a, 'unknown-raise', None)
        self.assertEqual(book.ask(a)[0], 1)
        row = next(r for r in book.snapshot()['auto'] if r['count'] == 1)
        self.assertEqual((row['source'], row['pf']), ('unknown', None))
        self.trade(book, a, 'observed-one', .2)
        self.assertEqual(book.ask(a)[0], 1)
        self.trade(book, a, 'observed-two', .2)
        self.assertEqual(book.ask(a)[0], 2, 'new own observations can age the unknown out')

    def test_restart_preserves_own_scope_and_does_not_import_old_pooled_evidence(self):
        cfg = self.config('set', auto=True)
        cfg.counts[2].on, cfg.counts[2].ratio = False, 0
        a, b = keys('trend:L:st3:sl1'), keys('trend:L:st3:sl2')
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / 'rounds.json')
            book = RoundsBook(path, cfg)
            self.trade(book, a, 'a1', -1)
            book.save()
            restored = RoundsBook(path, cfg)
            self.assertEqual(restored.ask(a)[0], 2)
            self.assertEqual(restored.ask(b)[0], 1)
            legacy = {'version': 1, 'groups': {}, 'members': {}, 'evidence': {'set\t1': [100, 100]}}
            Path(path).write_text(json.dumps(legacy))
            restored = RoundsBook(path, cfg)
            self.trade(restored, b, 'b1', -1)
            self.trade(restored, b, 'b2', -.5)
            self.assertEqual(restored.ask(b)[0], 1, 'pooled legacy Auto history cannot qualify this Set')

    def test_legacy_open_membership_can_finish_without_infecting_new_scope(self):
        cfg = self.config('step', auto=True)
        legacy_gid = 'step\ttrend|3|pos|L\t1'
        legacy_group = {'level': 1, 'net': -2., 'pause': 0, 'seq': 1, 'blocks': 1, 'lost': 1,
                        'raises': 1, 'recovered': 0, 'last': [],
                        'open': [{'id': 1, 'n': 1, 'closed': 0, 'unit': 0., 'weighted': 0.}]}
        data = {'version': 1, 'groups': {legacy_gid: legacy_group},
                'members': {'old-position': {'mult': 2., 'at': [[legacy_gid, 1, 1]]}},
                'evidence': {'step\t1': [2., 2.]}}
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'rounds.json';path.write_text(json.dumps(data))
            book = RoundsBook(str(path), cfg)
            book.closed('old-position', .25)
            self.assertEqual(book.ask(keys('new-set'))[0], 1)
            self.assertEqual(book.snapshot()['legacyGroups'], 1)
            book.save()
            self.assertEqual(json.loads(path.read_text())['version'], 3)
            self.assertEqual(RoundsBook(str(path), cfg).ask(keys('new-set'))[0], 1)

    def test_policy_change_keeps_open_members_and_unchanged_counts_in_their_own_histories(self):
        a = keys('same')
        old = self.config('set')
        old.counts[1].pause = 2
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / 'rounds.json')
            book = RoundsBook(path, old)
            self.trade(book, a, 'first', -1)
            self.trade(book, a, 'second', -1)
            old_id = book.gid('set', a['set'], 1)
            second_id = book.gid('set', a['set'], 2)
            book.opened('owned-by-old-policy', a, book.ask(a)[0])
            book.save()
            new = self.config('set')
            new.counts[1].ratio = .25
            restored = RoundsBook(path, new)
            self.assertEqual(restored.ask(a)[0], 1.5, 'only unchanged count two may raise')
            self.assertEqual(restored.gid('set', a['set'], 2), second_id)
            new_id = restored.gid('set', a['set'], 1)
            self.assertNotEqual(old_id, new_id)
            restored.closed('owned-by-old-policy', 3)
            self.assertEqual(restored.groups[old_id]['pause'], 2)
            self.assertNotIn(new_id, restored.groups)
            self.assertEqual(restored.snapshot()['inactivePolicyGroups'], 1)
            restored.cfg = old
            self.assertEqual(restored.groups[restored.gid('set', a['set'], 1)]['pause'], 2)

    def test_independent_recovery_ignores_actual_multiple_and_opposite_direction(self):
        cfg = self.config('overall')
        book = RoundsBook(cfg=cfg)
        long, short = keys('both'), keys_of('BTC-USDT', -1, 'trend', 'base', 3, 'pos', 'both')
        self.trade(book, long, 'one', -1)
        self.assertEqual(book.ask(short)[0], 1)
        self.trade(book, long, 'two', -1)
        self.assertEqual(book.ask(long)[0], 2.5)
        # The shared cap or lot rounding changes the aggregate result. The
        # count-one deficit is -3 and its own proposed x2 makes back 2.6.
        book.opened('three', long, 4)
        book.closed('three', 1.3)
        first = book.groups[book.gid('overall', long['overall'], 1)]
        self.assertEqual(first['level'], 1)
        self.assertAlmostEqual(first['net'], -.4)


if __name__ == '__main__':
    unittest.main()
