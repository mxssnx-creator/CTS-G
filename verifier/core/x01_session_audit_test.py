"""Offline restart checks use matched history, settled outcomes and actual size."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import x01_session_audit as sa


class SessionAudit(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.state = self.root / "core-lots-bingx-x01.json"
        self.state.write_text("{}")
        self.journal = self.root / "settlements.jsonl"

    def test_exact_checkpoint_overlap_and_gaps(self):
        a = np.ones((6, 12))
        a[0] = np.arange(12) * 60000
        last = a[:, 4:].copy()
        last[1:] = 3
        clip = sa.combine(a[:, :7], last, 6 * 60000, 3, warm=5)
        np.testing.assert_array_equal(clip[0], a[0, 1:9])
        self.assertTrue(np.all(clip[1:, 3:] == 3))
        for bad in (a[:, 8:], a[:, 6:8], a[:, [6, 8, 9]]):
            with self.assertRaises(ValueError):
                sa.combine(a[:, :7], bad, 6 * 60000, 3, warm=5)
        with self.assertRaises(ValueError):
            sa.stamp("2026-12-30T14:00")
        self.assertEqual(
            sa.stamp("2026-12-30T14:00+01:00"), sa.stamp("2026-12-30T13:00Z")
        )

    def test_signal_cohort_does_not_count_future_outcomes(self):
        rows = [
            dict(signal_ms=t, symbol="A", set_id="x", hold_s=1.0, t=t / 1000 + 2)
            for t in (0, 60000, 120000, 180000)
        ]
        self.journal.write_text("".join(json.dumps(r) + "\n" for r in rows))
        result = sa.observations(self.root, 60000, 121000)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[60000, "A", "x"]["closed_ms"], 62000)
        self.assertIsNone(result[120000, "A", "x"]["closed_ms"])
        self.state.write_text(
            json.dumps(dict(lots=[dict(symbol="A", set_id="x")], taken={"A|x": 60000}))
        )
        with self.assertRaises(ValueError):
            sa.observations(self.root, 60000, 121000)

    def test_matching_requires_full_set_and_symbol(self):
        obs = dict(
            signal_ms=60000,
            opened_ms=60900,
            closed_ms=95000,
            entry=10.0,
            qty=2,
            estimated_net_usdt=-0.02,
            reason="test",
        )
        live = {(60000, "A", "x"): obs, (60000, "B", "z"): dict(obs, closed_ms=None)}
        sim = [
            dict(t=60000, symbol=s, set="x", exit=120000, net=0.002) for s in ("A", "B")
        ]
        with patch.object(
            sa,
            "compare",
            return_value=dict(status="paired", sim_entry=10.0, adverse_entry_bps=0),
        ):
            out = sa.diff(self.root, sim, live)
        self.assertEqual(out["matchedEntries"], 1)
        self.assertEqual(out["localEstimatedUsdt"]["n"], 1)
        self.assertEqual(out["matchedSimSameQtyUsdt"]["net"], 0.04)
        self.assertEqual(
            [r["presence"] for r in out["positions"]],
            ["both", "simulation-only", "local-only"],
        )
        pair = out["positions"][0]
        self.assertEqual(pair["entryDelayMs"], 900)
        self.assertAlmostEqual(pair["deltaUsdt"], -0.06)

    def test_shadow_uses_separate_portfolio_and_same_cutoff(self):
        names = [str(i) for i in range(200)]
        (self.root / "overlay-bingx-x01.json").write_text(
            json.dumps({"laneBook": {"symbols": names}})
        )
        (self.root / "log").write_text("")
        data = np.ones((6, 2))
        data[0] = np.arange(2) * 60000
        with (
            patch.object(sa, "PULSE", self.root),
            patch.object(sa.np, "load", return_value=data),
            patch.object(sa.np, "save"),
            patch.object(sa, "combine", return_value=data),
            patch.object(sa, "rolling", return_value={"configured": []}) as roll,
        ):
            out = sa.run(self.root, self.root, 0, 3, True, 25, True)
            self.assertEqual(out["replayedMinutes"], 2)
            self.assertEqual(roll.call_count, 2)
            control, shadow = roll.call_args_list
            self.assertEqual(control.args, shadow.args)
            self.assertEqual(control.kwargs, {})
            self.assertEqual(shadow.kwargs, {"real_n": 25, "rising": True})
            self.assertEqual(out["realShadow"]["simEntries"], 0)
            self.assertIsNone(out["realShadow"]["localEstimatedUsdt"]["pf"])
            with self.assertRaises(ValueError):
                sa.run(self.root, self.root, 0, 3, True, None, True)

    def test_sampled_equity_window(self):
        start = sa.stamp("2026-12-30T13:01Z")
        (self.root / "log").write_text(
            "".join(
                f"2026-12-30T13:0{i}:01Z ACCOUNT balance=1.5 equity={e} available=1.1\n"
                for i, e in enumerate((5, 1.7, 1.4, 1.5, 0.2))
            )
        )
        summary = sa.health(self.root, start, start + 180000)
        self.assertEqual(summary["accountSamples"], 3)
        self.assertEqual(summary["sampledEquityDrawdownUsdt"], 0.3)
        self.assertEqual(summary["lastAccount"]["equity"], 1.5)

    def test_missing_heartbeat_is_not_proof_of_uptime(self):
        start = sa.stamp("2026-12-30T13:01Z")
        record = dict(lane=dict(coins=200), allowed=True, protected=0, lots=1)
        (self.root / "log").write_text(
            "2026-12-30T13:01:10Z " + json.dumps(record) + "\n"
        )
        h = sa.health(self.root, start, start + 60000)
        self.assertEqual((h["unprotectedRecords"], h["maxGapSeconds"]), (1, 50))
        self.assertEqual(
            sa.health(self.root, start + 60000, start + 120000)["records"], 0
        )


if __name__ == "__main__":
    unittest.main()
