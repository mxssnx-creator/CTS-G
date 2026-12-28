# Signal timing and simulated hourly risk

The ten-symbol one-minute replay for 2026-12-27 16:00 UTC used 300 minutes of warmup, below the requested 2,970. On the [parallel profiles](last-n-audit/parallel-profiles.md), 2,478 attempts across 25 packs reached ranking. All lacked an eligible ranked candidate for that pack. The only passing Exec checks in the minute diagnostic were shortrange long at TP 2 from 16:05 through 16:09. The 57 qualifying shortrange signals included none on the bars beginning at 16:04 through 16:08. Signals on the 16:09 bar are first actionable at 16:10. Carrying a previous verdict across that boundary would use expired evidence.

[Attempt counts](entry-attempts.json) are keyed by UTC replay hour and pack. trade_sim writes entry_attempts for each pack attempted while the symbol slot is free. no_rank, wrong_side and matched are mutually exclusive. selected is the subset chosen after additional controls. closed, open and no_entry describe the scan of each selection. Multiple attempts can occur per symbol-minute. These counts do not measure fills.

## Positive-hour sizing

Run `python scripts/hour_budget.py EARLIER LATER` on the [two previous panels](hourly-lane-audit.md). Retain the prior late-hour rule. When prior realized hourly P&L is positive, limit new exposure to profit divided by a risk assumption minus outstanding exposure, subject to a minimum size fraction. Simultaneous entries share a multiplier. Settlements at the entry timestamp are unavailable. This is a sizing heuristic with fixed simulated exits, without minimum lots or portfolio feedback.

[Results](hour-budget.json) include 140 combinations of starting minute, risk in percentage points per unit, and minimum size fraction per strategy. Require more positive hours, no worse PF, net, drawdown, worst hour or losing hours and at least 70% exposure on the first six weeks, including 5 bp stress. Among qualifying rules maximize the lower positive-hour count and break ties by lower of the two PF values. The PF-first sensitivity check was added after examining the later six weeks. Neither test is blind.

| Later six weeks | Orders | Positive hours | Negative hours | PF | Max drawdown in reference percentage points |
|---|---:|---:|---:|---:|---:|
| Axis+Block | 1132 | 315 → 324 | 244 → 235 | 0.9983 → 0.9562 | 98.47 → 95.18 |
| Relate | 1371 | 351 → 364 | 283 → 270 | 1.0256 → 0.9995 | 75.00 → 73.42 |

PF-first selection also reduced PF versus the existing rule (0.9721 and 1.0063). Neither strategy passed the later comparison. No changes to trading defaults.
