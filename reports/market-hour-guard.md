# Market breadth and positive hours

Run `python scripts/market_hour_guard.py MINUTES EARLIER LATER` with the aligned
84-day panel and two exports from [the sizing audit](hourly-lane-audit.md).
[Full results](market-hour-guard.json) include training scores and cost sensitivity.
The source strategy profiles and markets were previously studied. This is exploratory.

Only Axis+Block and Relate have exports in both six-week periods. Compare each
independently to [the late-hour size rule](negative-hours.md). A market signal
scales the recorded size first. The hourly rule then uses strictly earlier
settlements from that resized simulation. All entries and exits remain fixed.
Counts exclude no orders for exchange minimum sizes. These are hypothetical
positions and cannot establish venue execution or a change to native Core PF.

For the first 42 days, screen 8 market states across 5, 15, 60 and 240 minutes
and fractions of 25%, 50% and 75% of recorded size. Require at least 20 matching
entries, retain at least 70% of volume, and preserve or improve positive hours,
PF, net, drawdown and worst hour at both normal and 5 bp higher costs.
Also require no reduction in positive hours in either three-week training half.
Freeze the selection for the next 42 days. Each decision uses only minute bars
through t−2 for entry minute t, leaving one full minute for data latency.

* Axis+Block scales to 25% when at least 24 of 32 markets rose over 15 minutes.
* Relate scales to 25% when the 60-minute market median is positive and the
  symbol's return exceeds that median.

| Later 42 days | Orders | Positive | Negative | Flat | PF | Extra 5 bp PF | Max DD |
|---|---:|---:|---:|---:|---:|---:|---:|
| Axis+Block reference | 1132 | 315 | 244 | 449 | 0.9983 | 0.9068 | 98.47 |
| Axis+Block breadth | 1132 | 320 | 239 | 449 | 1.0108 | 0.9180 | 90.04 |
| Relate reference | 1371 | 351 | 283 | 374 | 1.0256 | 0.9331 | 75.00 |
| Relate relative strength | 1371 | 348 | 286 | 374 | 1.0377 | 0.9451 | 70.15 |

Eight Axis+Block hours turned positive and three turned negative. The weekly
changes in positive hours were +2, +2, 0, +1, 0, 0. For Relate, three turned
positive and six turned negative. Neither directional improvement is established.
The central 95% ranges of 10,000 paired daily resamples were −2 to +12 hours
and −8 to +2 hours respectively. The resampling treats days as independent,
so it does not capture dependence across days or selection effects.

Max DD uses additive percentage points of one reference order. Aggregate
notional fell to 86.36% and 89.29% of the respective references. Simply scaling
each reference curve to the same total volume gives DD of 85.04 and 66.97.
Both are lower than the dynamic rules. This matched-volume check uses future
aggregate exposure solely for attribution. It is not a trading instruction.
Neither rule qualifies for activation. Both lose under higher costs, and sizing
alone cannot turn an hour without settlements into a profitable one.
