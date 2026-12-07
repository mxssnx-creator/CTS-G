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

    def test_stage_grid_payload_checks_every_config_and_overall_stage(self):
        simulation = self.run_data()
        simulation.update({
            "sets": 2,
            "stage_details_enabled": True,
            "stage_last_n": {"enabled": True},
            "evaluations": [{"t": 3600}],
            "configurations": [
                {"group": "set-1", "set_evaluations": 1},
                {"group": "set-2", "set_evaluations": 1},
            ],
            "stage_evaluations": [],
        })
        for stage in ("base", "main", "real", "exec"):
            is_base = stage == "base"
            simulation["stage_evaluations"].append({
                "t": 3600, "dimension": "all", "group": "all", "stage": stage,
                "configured_paths": 4, "sets_reached": 2 if is_base else 0,
                "sets_qualified": 1 if is_base else 0,
                "evaluated": 8 if is_base else 0, "passed": 2 if is_base else 0,
                "samples_full": 8 if is_base else 0,
                "samples_insufficient": 0,
            })
        report.build_payload(simulation)

        simulation["configurations"][1]["set_evaluations"] = 0
        with self.assertRaisesRegex(ValueError, "configuration Set was not sampled"):
            report.build_payload(simulation)

        simulation["configurations"][1]["set_evaluations"] = 1
        simulation["stage_evaluations"] = [
            row for row in simulation["stage_evaluations"] if row["stage"] != "exec"
        ]
        with self.assertRaisesRegex(ValueError, "overall Last-N stage rows are incomplete"):
            report.build_payload(simulation)


if __name__ == "__main__":
    unittest.main()
