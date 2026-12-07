import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import trade_sim_report as report


class TradeSimReportTest(unittest.TestCase):
    def run_data(self):
        return {
            "symbols": ["BTC-USDT"], "sets": 2, "hours": 1,
            "start_utc": 3600, "end_utc": 7200,
            "settled_hourly": [{"t": 3600, "orders": 1, "net_pct": 0.1}],
            "stage_evaluations": [{"t": 3600, "dimension": "indication", "group": "<pack>",
                "stage": "base", "evaluated": 2, "passed": 1, "samples_full": 1,
                "samples_insufficient": 1, "enough_samples_pct": 50,
                "post_paper": {"orders": 1, "pf": 1.2}}],
        }

    def test_payload_preserves_every_hour_and_nested_stage_evidence(self):
        simulation = self.run_data()
        strategies = {"block": {"shipped": {"pf": 1.2, "hourly": [{"t": 3600, "fills": 1}]}}}
        payload = report.build_payload(simulation, strategies)
        self.assertEqual(payload["simulation"]["stage_evaluations"], simulation["stage_evaluations"])
        self.assertEqual(payload["strategies"], strategies)
        rendered = report.render(payload, ROOT)
        self.assertIn("Exhaustive walk-forward audit", rendered)
        self.assertIn(r"\u003cpack\u003e", rendered)
        self.assertIn("post_paper", rendered)

    def test_payload_rejects_missing_hour_or_unreconciled_last_n_counts(self):
        simulation = self.run_data()
        simulation["hours"] = 2
        with self.assertRaisesRegex(ValueError, "one settled result"):
            report.build_payload(simulation)
        simulation = self.run_data()
        simulation["stage_evaluations"][0]["samples_full"] = 2
        with self.assertRaisesRegex(ValueError, "sample counts do not reconcile"):
            report.build_payload(simulation)


if __name__ == "__main__":
    unittest.main()
