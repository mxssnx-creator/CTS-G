# Hourly sizing audit on prior simulations

Run `python scripts/hourly_lane_audit.py EARLIER LATER` on adjacent six-week
exports containing sim_orders.csv, hourly.csv and identical selected.json.
The two inputs were earlier and study. Each strategy is a separate hypothetical
portfolio. Never sum their counts as independent venue fills.

October 4 to November 15, 2026 at 17:00 UTC was the initial calibration period.
November 15 to December 27 at 17:00 UTC was the comparison period. The source
simulations were already studied, so this is not a new blind test. The diagnostic
resizes recorded simulated orders only. It cannot change entry availability,
exchange size minimums or liquidation risk. The source strategy state is not
retrained. The stress case subtracts another five basis points per unit exposure.
Drawdown and net use additive percent of one reference order, not account equity.
Close timestamps at exact hour boundaries belong to the preceding hour.
Simultaneous exits settle together. No exit at the entry timestamp trains a size.

| Strategy | Variant | Orders | PF | Stress PF | Max DD | Positive | Negative | Zero |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Axis+Block | Original | 1132 | 0.9928 | 0.9025 | 102.84 | 313 | 246 | 449 |
| Axis+Block | Fixed | 1132 | 0.9345 | 0.8483 | 56.41 | 320 | 239 | 449 |
| Axis+Block | Weekly | 1132 | 1.0049 | 0.9143 | 76.64 | 311 | 248 | 449 |
| Axis+Block | Same TP | 1132 | 0.9626 | 0.8751 | 80.91 | 309 | 250 | 449 |
| Relate | Original | 1371 | 1.0190 | 0.9261 | 80.69 | 346 | 288 | 374 |
| Relate | Fixed | 1371 | 1.0171 | 0.9247 | 76.41 | 349 | 285 | 374 |
| Relate | Weekly | 1371 | 1.0107 | 0.9180 | 74.61 | 345 | 289 | 374 |
| Relate | Same TP | 1371 | 0.9825 | 0.8933 | 59.74 | 342 | 292 | 374 |

The fixed screen selects among 180 combinations per strategy by positive hours
then stressed PF, net and drawdown. It retains at least 65% of calibration exposure.
The weekly selector uses only prior four-week data and freezes sizes at entry.
It requires better positive hours, non-decreasing stressed PF and net, no higher
drawdown and at least 75% of prior exposure. Otherwise it keeps original size.
The same-TP test reduces new sizes by a factor of 2 divided by concurrent positions
on that step when more than two overlap. It never increases size.

Seven of nine Axis+Block closes in its worst hour (Dec 3 05:00 UTC) were TP 12.
All six Relate closes in its worst hour (Dec 14 22:00 UTC) were TP 12.
The same-TP experiment was designed after observing this concentration.
No variant passed both the positive-hours and stressed-profitability objectives.
No live defaults changed. See hourly-lane-audit.json for the weekly breakdown.
