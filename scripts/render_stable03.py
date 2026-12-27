"""Generate the standalone Stable-03 and Block follow-up report."""

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
NAMES = {
    "broad": "stable03-steps",
    "confirmed": "stable03-confirmed-steps",
    "broadConfigs": "stable03-configs",
    "confirmedConfigs": "stable03-confirmed-configs",
    "broadPortfolios": "stable03-portfolios",
    "confirmedPortfolios": "stable03-confirmed-portfolios",
    "blocks": "block-recovery-25-symbols",
    "counts": "block-recovery-counts",
    "cost": "tp-cost-portfolios",
    "focused": "tp-2-4-steps",
    "focusedConfigs": "tp-2-4-configs",
    "focusedDiagnostics": "tp-2-4-diagnostics",
    "focusedPortfolios": "tp-2-4-portfolios",
    "commission": "tp-commission-steps",
    "commissionConfigs": "tp-commission-configs",
    "commissionDiagnostics": "tp-commission-diagnostics",
    "commissionPortfolios": "tp-commission-portfolios",
    "passive": "tp-passive-target-steps",
    "passiveConfigs": "tp-passive-target-configs",
    "passiveDiagnostics": "tp-passive-target-diagnostics",
    "passivePortfolios": "tp-passive-target-portfolios",
    "microCommission": "stable03-micro-commission-steps",
    "microCommissionConfigs": "stable03-micro-commission-configs",
    "microCommissionDiagnostics": "stable03-micro-commission-diagnostics",
    "microCommissionPortfolios": "stable03-micro-commission-portfolios",
    "microPassive": "stable03-micro-passive-steps",
    "microPassiveConfigs": "stable03-micro-passive-configs",
    "microPassiveDiagnostics": "stable03-micro-passive-diagnostics",
    "microPassivePortfolios": "stable03-micro-passive-portfolios",
    "microCommissionWide": "stable03-micro-commission-wide-sl-steps",
    "microCommissionWideConfigs": "stable03-micro-commission-wide-sl-configs",
    "microCommissionWideDiagnostics": "stable03-micro-commission-wide-sl-diagnostics",
    "microCommissionWidePortfolios": "stable03-micro-commission-wide-sl-portfolios",
    "microPassiveWide": "stable03-micro-passive-wide-sl-steps",
    "microPassiveWideConfigs": "stable03-micro-passive-wide-sl-configs",
    "microPassiveWideDiagnostics": "stable03-micro-passive-wide-sl-diagnostics",
    "microPassiveWidePortfolios": "stable03-micro-passive-wide-sl-portfolios",
}
data = {}
for key, filename in NAMES.items():
    with (REPORTS / (filename + ".csv")).open() as stream:
        data[key] = list(csv.DictReader(stream))

template = Path(__file__).with_name("stable03-followup.html").read_text()
payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
(REPORTS / "stable03-followup.html").write_text(template.replace("__RESULTS__", payload))
