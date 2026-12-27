#!/usr/bin/env python3
"""Render a compact comparison of the frozen September–November CTS studies."""

from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STUDIES = (
    ("2026-09", "reports/cts-2026-09", "cts-25symbol-10day", "micro-gate-sensitivity-25symbol-2026-09"),
    ("2026-10", "reports/cts-2026-10", "cts-15symbol-10day", "micro-gate-sensitivity-15symbol-2026-10"),
    ("2026-11", "reports", "cts-30symbol-10day", "micro-gate-sensitivity"),
)


def load(folder: str, prefix: str) -> dict:
    return json.loads((ROOT / folder / f"{prefix}-results.json").read_text())


def pf(value) -> str:
    return "—" if value is None else f"{value:.3f}"


def metric(policy: dict) -> str:
    row = policy["test"]
    return (f"{row['orders']} orders; PF {pf(row['pf'])}; net {row['netPct']:.2f}%; "
            f"DD {row['maxDrawdownPct']:.2f}%; positive hours {row['positiveHours']}/{row['hours']}")


def main() -> None:
    studies = []
    for month, folder, prefix, micro_prefix in STUDIES:
        result = load(folder, prefix)
        sensitivity = load(folder, micro_prefix)
        policies = {row["id"]: row for row in result["policies"]}
        studies.append((month, folder, prefix, result, sensitivity, policies))

    summary_rows, end_rows, micro_rows = [], [], []
    for month, folder, prefix, result, sensitivity, policies in studies:
        symbols = len(result["manifest"]["window"]["symbols"])
        micro_family = next(x for x in result["families"] if x["id"] == "Stable-03 Micro")
        step_pass = sum(x["trainingPasses"] for x in micro_family["steps"])
        summary_rows.append(
            "<tr><td>" + html.escape(month) + f"</td><td>{symbols}</td><td>{result['trainChoice']}</td>"
            f"<td>{result['deployedChoice']}</td><td>{metric(policies['off'])}</td><td>{metric(policies['e1-p0-n1'])}</td>"
            f"<td>{step_pass}</td></tr>"
        )
        for policy in result["policies"]:
            test = policy["test"]
            training = policy["training"]
            end_rows.append(
                f"<tr><td>{html.escape(month)}</td><td>{html.escape(policy['id'])}</td>"
                f"<td>{training['orders']}</td><td>{pf(training['pf'])}</td><td>{training['netPct']:.2f}%</td>"
                f"<td>{test['orders']}</td><td>{pf(test['pf'])}</td><td>{test['netPct']:.2f}%</td>"
                f"<td>{test['maxDrawdownPct']:.2f}%</td><td>{test['positiveHours']}/{test['hours']}</td></tr>"
            )
        for case in sensitivity["cases"]:
            floor_map = case["stepFloors"]
            floor_label = "research" if floor_map is None else ", ".join(f"{k}:{v:.2f}" for k, v in sorted(floor_map.items(), key=lambda x: int(x[0])))
            for step in case["steps"]:
                stages = step["bestTraining"]["stages"]
                base = stages[0]
                micro_rows.append(
                    f"<tr><td>{html.escape(month)}</td><td>{html.escape(case['name'])}</td>"
                    f"<td>TP{step['step']}</td><td>{html.escape(floor_label)} / +{case['stageIncrement']:.2f}</td>"
                    f"<td>{step['trainingPasses']}</td><td>{base[0]}</td><td>{pf(base[1])}</td><td>{base[2]:.3f}</td>"
                    f"<td>{html.escape(step['bestTraining']['signal'])} {html.escape(step['bestTraining']['side'])}</td></tr>"
                )

    links = []
    for month, folder, prefix, micro_prefix in STUDIES:
        rel = Path(folder).relative_to("reports")
        links.append(f'<li>{html.escape(month)}: <a href="{rel / (prefix + ".html")}">Exec End and four-hour report</a>; '
                     f'<a href="{rel / (micro_prefix + ".html")}">Micro gate report</a></li>')

    page = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CTS-G multi-month walk-forward review</title>
<style>body{font:15px/1.5 system-ui,sans-serif;max-width:1450px;margin:2rem auto;padding:0 1rem;color:#17212b}h1,h2{line-height:1.2}p.note{background:#f2f5f8;padding:1rem;border-left:4px solid #71869b}table{border-collapse:collapse;width:100%;margin:1rem 0 2rem}th,td{border:1px solid #cbd4dd;padding:.5rem;text-align:left;vertical-align:top}th{background:#edf2f6;position:sticky;top:0}section{overflow:auto}td:first-child{white-space:nowrap}code{font-size:.92em}</style>
<h1>CTS-G multi-month walk-forward review</h1>
<p class="note">Three independent month files, 10 training days plus 10 held-out days, public Binance USD-M 1m candles, 5 bp taker fee on entry and every exit, zero modeled slippage. Each month has a different archive-backed symbol universe (15, 25, or 30); comparisons across months are not a single pooled 100-symbol test. Positive-hour counts describe the held-out window and do not imply hour-by-hour profitability.</p>
<h2>Exec End selection and held-out result</h2><section><table><thead><tr><th>Month</th><th>Symbols</th><th>Train choice</th><th>Held-out choice</th><th>End Off</th><th>E1/P0/N1</th><th>Micro trained configs</th></tr></thead><tbody>__SUMMARY__</tbody></table></section>
<h2>All Exec End settings</h2><section><table><thead><tr><th>Month</th><th>End config</th><th>Train orders</th><th>Train PF</th><th>Train net</th><th>Test orders</th><th>Test PF</th><th>Test net</th><th>Test DD</th><th>Positive hours</th></tr></thead><tbody>__END__</tbody></table></section>
<h2>Micro TP1–3 floor sensitivity</h2><section><table><thead><tr><th>Month</th><th>Gate case</th><th>Step</th><th>PF floor / stage increment</th><th>Training configs passed</th><th>Best base orders</th><th>Best base PF</th><th>Best base net</th><th>Best indication and side</th></tr></thead><tbody>__MICRO__</tbody></table></section>
<h2>Detailed reports</h2><ul>__LINKS__</ul>
<p>Selection uses training data only. Exec End is enabled in the month report only when the training rule and held-out rule both pass. No Micro TP1–3 configuration qualified in any listed month, including the lowered floors.</p>
""".replace("__SUMMARY__", "\n".join(summary_rows)).replace("__END__", "\n".join(end_rows)).replace("__MICRO__", "\n".join(micro_rows)).replace("__LINKS__", "\n".join(links))
    out = ROOT / "reports/cts-multi-month-summary.html"
    out.write_text(page)
    print(out)


if __name__ == "__main__":
    main()
