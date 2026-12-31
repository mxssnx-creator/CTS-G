# x01 · 30-day portfolio, Block and Real-stage study

Matched first 100 complete markets in overlay order, BingX one-minute OHLCV,
2026-11-30 07:45 UTC through 2026-12-30 07:45 UTC exclusive, 4,320 warm-up
minutes. All rows use the same end and market selection. The released screen
and production overlay are unchanged. The 31-Set study is the earlier
drawdown profile with exit rank disabled (time, shorter TP/hold, closed PF).
It remains an opt-in paper preset.

| Profile | Orders / closes | PF | Extra 5 bp PF | Net | DD | Pos / neg settlement hours | Neg UTC days |
|---|---:|---:|---:|---:|---:|---:|---:|
| Branch default 28 | 733 / 731 | 1.178 | 1.048 | .383382 | .306985 | 231 / 156 | 19 |
| Previous week 41 | 988 / 986 | 1.001 | .891 | .001520 | .239784 | 294 / 220 | 17 |
| 36 incl. rotation | 792 / 790 | 1.143 | 1.032 | .254940 | .331651 | 263 / 177 | 20 |
| 31, step-side Block | 774 / 772 | 1.288 | 1.149 | .461861 | .182359 | 228 / 171 | 17 |
| 31, PF priority + 5 bp Block stress | 665 / 663 | 1.279 | 1.165 | .449660 | .168674 | 229 / 153 | 16 |
| 31, strict Real 25 + legacy + DCA + Block stress | 780 / 778 | 1.292 | 1.156 | .441053 | .176376 | 228 / 172 | 18 |

The strict Real trial had +47 entries, +.114 PF and -42.5% DD relative to the branch default,
but fewer entries than the 41-Set profile. Not every day is positive. Earlier
100-market checks (same 31-Set non-Real settings, first complete markets per
window): October 18–28, 251 closes, PF .945, stress .781, DD .114961;
November 13–27, 384 closes, PF 1.154, stress .999, DD .093116. These do not
support production promotion. The December tuning is not a blinded test.

## Real / End qualifications

Strict Real 25 with independently qualified legacy route, DCA, nondecreasing
historical PF and End confirmation 25, forward cohort statistics:

| Stage | Closed samples | PF |
|---|---:|---:|
| Base | 74,437 | 1.236 |
| Main | 74,437 | 1.236 |
| Real | 65,772 | 1.246 |
| RealApproved | 48,331 | 1.357 |
| Exec | 15,007 | 1.844 |
| End | 2,415 | 1.864 |
| Allocated portfolio (weighted, including legacy) | 778 | 1.292 |

These forward cohorts are not realized executions. In the 7-day check,
strict End confirmation and nondecreasing historical PF improved the weighted
result from PF .900 (168 closes, DD .065630) to 1.199 (183 closes, DD .073034),
but End cohort PF still fell from Exec 1.269 to 1.152. No guarantee of positive
future hourly or daily returns. Block's optional period evaluation separates
TP step and side, only takes settled evidence, and adds a configurable cost
stress to the prior rolling 1h/24h samples. Existing six Block counts remain
independent per relation. The combined sizing cap remains unchanged.

## Independent stop ceilings and indications

On the last three days of November data, tested absolute stops 10–80 bp
in 5 bp increments for steps 1–4 (where tighter than existing), and 80,
120, 160, 200 bp for higher steps. Per-step evidence is in
[x01-month-sl-scores.json](x01-month-sl-scores.json).
Only steps 8 and 12 qualified for a 200 bp ceiling then. In December,
the combination with those caps and Block cost stress performed worse than
the uncapped study (PF 1.126, 768 orders, DD .256650); do not promote the
caps. Identical capped-input isolation: ordinary PF .833 / DD .742459;
Axis .954 / .529333; Block 1.150 / .186384; Relate .833 / .747456;
combined 1.126 / .256650. TP6/7/8/9 and weak earlier periods require
further work. Full per-step, side, hour regime, Set and strategy breakdown:
[x01-month-cohorts.csv](x01-month-cohorts.csv). Day/hour closes:
[x01-month-periods.csv](x01-month-periods.csv).

Four stochastic/directional movement families (stoch-reset, direction-retest,
quiet-break and range-divergence) use prior ranges, finite directional sums,
volume activity and follow/reverse modes. The directional calculation is
not Wilder's recursive ADX. 768 candidates tested on November 19–27
(50 markets, two four-day halves, 5 bp stress); 35 survived both halves.
None survived both additional October 20–28 halves. Five stochastic Reverse
variants had positive combined October stress outcomes with >=10 samples per
half; kept disabled for research. The 240 extra Micro TP1 cases yielded no
qualified two-half survivors. No profitable-only default is claimed.

## Reproduction (offline)

```sh
export PYTHONPATH=server/pulse:scripts
python scripts/x01_replay.py dec --symbols 100 --full-history-symbols --minutes 43200 --profile scripts/x01_month_study.json --hour-floors 1 1.15 1.5 --block-step-periods --report month.json
python scripts/x01_replay.py dec --symbols 100 --full-history-symbols --minutes 43200 --profile scripts/x01_month_study.json --hour-floors 1 1.15 1.5 --block-step-periods --block-stress-bps 5 --prefer-pf --report month-pf.json
python scripts/x01_replay.py dec --symbols 100 --full-history-symbols --minutes 43200 --profile scripts/x01_month_study.json --hour-floors 1 1.15 1.5 --block-step-periods --block-stress-bps 5 --real-core 25 --retain-legacy --real-dca --nondecreasing-pf --confirm-end 25 --stage-report stages.json --report real.json
python scripts/x01_step_study.py nov stop-study.json --profile scripts/x01_month_study.json --full-history-symbols --minutes 4320
python scripts/x01_rotation_study.py nov rotation.json --end 1795765500000
python scripts/x01_rotation_study.py oct october.json --end 1793173500000 --candidates rotation.json
python scripts/x01_rotation_study.py nov micro.json --end 1795765500000 --micro
```

All P&L and DD values are normalized base-notional units, not account equity.
Round-trip cost 10 bp; stress adds another 5 bp without changing fills.
Idle hours omitted; boundary UTC days are partial. Max concurrent positions
remain two in this paper allocator. No funding, liquidation, order-book depth,
live latencies or exchange minimums are modeled. No live x01 restart or
account changes made. One-minute results cannot establish 10-second execution
accuracy. The C kernel syntax check and offline core regression suite passed.
