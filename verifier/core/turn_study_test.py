"""Entry evidence and ranking must use only data available at the time."""

import unittest
from pathlib import Path
import sys, json
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server/pulse"), str(ROOT / "scripts")]
from x01_turn_study import select, trials
from core_lane import rank_exits, entry_floor
from turn_patterns import turns, NAMES
from screen_book import selected
from signed_lanes import validate


class Study(unittest.TestCase):
    def test_prefix(self):
        rng = np.random.default_rng(814)
        c = 100 + rng.normal(0, 0.1, 1200).cumsum()
        o = np.r_[c[0], c[:-1]]
        a = [
            np.arange(len(c)),
            o,
            np.maximum(o, c) + 0.05,
            np.minimum(o, c) - 0.05,
            c,
            rng.lognormal(size=len(c)),
        ]
        for n in (10, 20):
            full = turns(*a, n)
            cut = turns(*(x[:830] for x in a), n)
            for k in NAMES:
                np.testing.assert_array_equal(full[k][:830], cut[k])
                self.assertFalse(full[k][:n].any())
                self.assertTrue(np.isin(full[k], [-1, 0, 1]).all())
        a[-1] *= 0
        self.assertFalse(any(x.any() for x in turns(*a, 10).values()))

    def test_separate_competition(self):
        book = dict(screen=("turn", "deep-sweep:10", 1, 1), lane=10, rankExits=True)
        books = [book, dict(book, lane=5), book, dict(book, rankExits=False)]
        due = [
            (1, -2, 0, "A", {}),
            (1, -4, 1, "A", {}),
            (1, -9, 2, "A", {}),
            (1, -10, 3, "A", {}),
            (1, -12, 0, "B", {}),
            (2, -15, 2, "A", {}),
            (2, -15, 0, "A", {}),
        ]
        ranked = rank_exits(due.copy(), books)
        self.assertEqual(ranked, [due[i] for i in [2, 1, 0, 3, 4, 5, 6]])
        self.assertEqual(rank_exits(due.copy(), [dict(book, rankExits=False)] * 4), due)

    def test_screen(self):
        row = next(trials("deep-sweep", 10))
        good = dict(n=12, net=0.03, stress=1.1, drawdown=0.01)
        for changes in (dict(stress=1), dict(n=9), dict(net=0.006, stress=None)):
            self.assertFalse(
                select([dict(row=row, stats=[good, dict(good, **changes)])])
            )
        self.assertEqual(select([dict(row=row, stats=[good, good])]), [row])
        for bad in (
            dict(entryMinPf=0.9),
            dict(entryMinPf=float("nan")),
            dict(rankExits="false"),
        ):
            with self.assertRaises(ValueError):
                selected(0.001, {}, [dict(row, **bad)])
        self.assertEqual(entry_floor(dict(entryMinPf=1.1), 1.5), 1.5)

    def test_portfolio(self):
        rows = json.loads((ROOT / "scripts/x01_turns.json").read_text())
        books = selected(0.001, {}, rows)
        validate({}, books, 18)
        self.assertEqual(len(books), 41)
        self.assertEqual(
            {b["steps"][0] for b in books if b["screen"][0] == "turn"}, {5, 6, 7, 8, 9}
        )


if __name__ == "__main__":
    unittest.main()
