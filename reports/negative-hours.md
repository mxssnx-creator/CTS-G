# Reducing negative hours without dropping simulated orders

Use `python scripts/negative_hours.py EARLIER LATER` on the panels described in
[the sizing audit](hourly-lane-audit.md). Results are in
[negative-hours.json](negative-hours.json). Each strategy is a separate
scenario, not an independent contribution to total account returns.

A later causal screen of settled-loss pauses is documented in the
[intrahour stop audit](intrahour-stop-audit.md). None of its 155 rules met the
development gates for activity, PF, stress PF, net and drawdown together.

## Sizing result

The initial 216-rule training screen for each of Axis+Block and Relate favored
reducing size through the entire profitable hour. On the later panel this
reduced losing hours by 10 and 14 respectively but worsened PF. The narrower
rule below was chosen after reviewing these results and is exploratory.

For entries at UTC minute 45 through 59, use 25% of original size if the
current hour's strictly prior realized net exceeds 0.5 percentage points of
one reference notional. Keep all other sizes. Closes exactly on the hour belong
to the preceding hour. No pending result contributes to a decision. A new
hour starts with zero realized net. This is post-processing of existing
simulated parents, with fixed exits, no feedback into subsequent signals,
no minimum-lot rounding and no live account changes.

| Nov 15 to Dec 27, 2026 UTC | Orders | Negative hours before → after | Positive hours | PF | Max drawdown |
|---|---:|---:|---:|---:|---:|
| Base | 1371 | 292 → 286 | 342 → 348 | 0.9948 → 1.0031 | 79.27 → 73.57 |
| Block | 1371 | 292 → 290 | 342 → 344 | 0.9835 → 0.9942 | 77.56 → 71.06 |
| Axis | 1132 | 250 → 246 | 309 → 313 | 0.9879 → 0.9939 | 103.23 → 98.85 |
| Axis+Block | 1132 | 246 → 244 | 313 → 315 | 0.9928 → 0.9983 | 102.84 → 98.47 |
| Relate | 1371 | 288 → 283 | 346 → 351 | 1.0190 → 1.0256 | 80.69 → 75.00 |
| DCA | 1371 | 292 → 287 | 342 → 347 | 0.9947 → 1.0023 | 81.80 → 76.09 |
| DVA | 1371 | 287 → 284 | 347 → 350 | 0.9897 → 0.9948 | 83.69 → 79.69 |

Each week had equal or fewer negative hours. The 1008-hour panel includes
374 zero hours for Relate and 449 for Axis+Block. Drawdowns use additive
percentage points of reference notional, not account percentages.
With an additional five basis points per exposure unit all seven PFs were
below 1. The earlier six weeks also improved for Axis+Block (235 to 233
negative hours) and Relate (312 to 302), but both remained unprofitable.

## Additional signals

Run `python scripts/residual_hour_probe.py MINUTE_BIN_DIR LATER`.
[Results](residual-hour-probe.json) cover 32 markets and 84 days.
Test 72 variants of market-relative 0.6% moves at 5, 15 and 60 minutes,
volume surge or ordinary volume, both signs and continuation or reversal,
TP 0.5%, 0.8% or 1.1%, SL 1.5 times TP. Enter next minute open, hold at most
60 minutes, charge 0.10% round trip, adverse first on ambiguous OHLC.
Rank by the weakest stressed PF of three initial 14-day slices. None exceeded
1 on all three. No additional signals were enabled by default.

The last six weeks combine historical simulated entries with supplemental
signals subject to four concurrent positions and one per symbol. Priority
goes to original entries at ties. A supplement may displace a later entry.
This cannot reconstruct signals already skipped by the original simulation.
The screened variant needs 20 prior closed shadow trades and PF at least 1.05
per symbol and configuration. It does not certify Executed Core. At 0.05
nominal supplementary size Relate reached 2379 orders and 464 positive hours,
but also 393 losing hours versus 288 originally. Axis+Block reached 2261 orders
and 454 positive hours but 381 losing hours versus 246. This fails the
absolute negative-hour objective even where the overall net improves.
