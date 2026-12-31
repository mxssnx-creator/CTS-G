"""Settlement ties, risk sizing, history cutoffs and pressure timing."""

from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server/pulse"), str(ROOT / "scripts")]
from core_lane import closed_pf
from x01_replay import risk_weight, score_entries
from x01_step_study import historical_profile, profile, capped
from x01_fill_replay import label_for
from screen_book import selected
from pressure_patterns import pressure


class StepStudy(unittest.TestCase):
    def test_no_partial_first_settlement(self):
        for loss in ("A", "B"):
            tape = [
                (1, "id", symbol, 1, -1.0 if symbol == loss else 0.01, 0)
                for symbol in ("A", "B")
            ]
            tape += [(i, "id", "A", 1, 0.01, i - 1) for i in range(2, 26)]
            tape += [(26, "id", "B", 1, 5.0, 24)]
            self.assertAlmostEqual(closed_pf(tape, 25), 0.25)
            self.assertEqual(closed_pf(tape, 25, since=1), 0)
            rows = [dict(t=25, symbol="A", set="id")]
            self.assertFalse(
                list(
                    score_entries(
                        rows, tape, 26, 0, SimpleNamespace(days=3, entry_pf=1)
                    )
                )
            )

    def test_causal_signals(self):
        rng = np.random.default_rng(42)
        c = 100 + rng.normal(size=1400).cumsum()
        o = np.r_[c[0], c[:-1]]
        a = [
            np.arange(len(c)),
            o,
            np.maximum(o, c) + 0.2,
            np.minimum(o, c) - 0.2,
            c,
            rng.lognormal(size=len(c)),
        ]
        for n in (8, 14):
            prefix = pressure(*(x[:1100] for x in a), n)
            for name, b in pressure(*a, n).items():
                np.testing.assert_array_equal(prefix[name], b[:1100])
                self.assertFalse(b[: n + 1].any())
                self.assertTrue(np.isin(b, [-1, 0, 1]).all())
        a[-1] *= 0
        self.assertFalse(any(x.any() for x in pressure(*a, 8).values()))

    def test_hour_budget(self):
        self.assertAlmostEqual(risk_weight(1, 0.015, 0.001, 0, 0, []), 0.5)
        self.assertAlmostEqual(risk_weight(1, 0.007, 0.001, 0.005, 0.005, []), 0.25)
        for a, b in [(1, -4), (-4, 1)]:
            self.assertEqual(
                risk_weight(1, 0.007, 0.001, 0, 0, [(1, a), (1, b), (2, 1), (3, 1)]),
                0.5,
            )

    def test_cap_does_not_widen(self):
        r = next(r for r in profile() if r.get("stopBps") == 80)
        self.assertEqual(capped([r], 120), [r])
        self.assertEqual(capped([r], 40)[0]["stopBps"], 40)
        self.assertEqual(r["stopBps"], 80)

    def test_only_earlier_settlements(self):
        r = profile()[0]
        sid = label_for(selected(0.001, {}, [r])[0])
        trades = [
            dict(
                t=i,
                symbol="A",
                set=sid,
                step=r["config"][4],
                group="g",
                weight=1,
                exit=i + 1,
                net=v,
                paths=[(0, 1)],
            )
            for i, v in enumerate([-0.01, 0.02])
        ]
        self.assertEqual(historical_profile([r], [trades], 1, 1, 0.5)[0]["weight"], 0.5)
        self.assertEqual(historical_profile([r], [trades], 2, 1, 0.5), [r])
        with self.assertRaises(ValueError):
            historical_profile([r], [trades, trades], 2, 1, 0.5)


if __name__ == "__main__":
    unittest.main()
