# x01 · Daily consistency, independent strategies and fixed-budget DCA

Matched December replay: 100 complete BingX markets, 2026-11-30
07:45 UTC to 2026-12-30 07:45 UTC plus three days of warm-up.
All trials are offline. The live overlay, margin, leverage and account
configuration are unchanged.

## Independent Real qualification

Strategy flags are now set before Base/Main/Real/Exec qualification,
not just at the allocation stage. All rows use the same 31-Set profile,
four normalized paper slots, Real Core 25, End 25 confirmation, legacy
route, rising historical PF, previous-hour floors, +5 bp cost evidence
on Block/Relate/Axis volume decisions and on Block period risk.

| Strategy | Orders / closes | PF | Stress PF | Net | DD | Positive / negative dates |
|---|---:|---:|---:|---:|---:|---:|
| Ordinary | 1515 / 1514 | .995 | .883 | -.012476 | .339643 | 12 / 19 |
| Axis | 1406 / 1405 | 1.041 | .926 | .093723 | .405282 | 11 / 20 |
| Block | 1338 / 1337 | 1.244 | 1.117 | .321634 | .130634 | 13 / 18 |
| Relate | 1515 / 1514 | .996 | .885 | -.008855 | .339392 | 12 / 19 |
| Combined | 1254 / 1253 | 1.366 | 1.228 | .456555 | .125544 | 15 / 16 |
| Combined + corrected single-trigger DCA | 1254 / 1253 | 1.366 | 1.228 | .456555 | .125544 | 15 / 16 |

Axis boosts now optionally subtract cost stress from each historical
return before evaluating its separate windows. Block uses the same
configurable stress in its independent block count and recovery
classifications and forward conditional samples; Relate uses it in
run/recovery labels, training and recent confirmation. Fractional TP
step/side keys are included in Block period risk. All are opt-in.
The separate strategies do not all succeed; combined remains stronger.
DCA qualifies only when the complete fixed-budget policy is positive
and beats the base allocation. No DCA plans qualified in the 31-Set
single-trigger replay.

## Daily budget and indications

Historical shrinkage uses only completed October and November reports,
never December outcomes. It halves weight when at least ten settled
observations spanning two periods have negative net after stress.
No weight is increased and sparse/unobserved configurations remain.
The exact weights and evidence are saved in the daily profiles.

| Portfolio | Orders | PF | Stress PF | Net | DD | Positive / negative dates |
|---|---:|---:|---:|---:|---:|---:|
| Previous 31-Set, 4 slots | 1254 | 1.367 | 1.229 | .460348 | .125881 | 15 / 16 |
| Historical shrink, 31 Sets | 1254 | 1.388 | 1.262 | .396649 | .103721 | 14 / 17 |
| 31 Sets, daily budget .02 / retain .4 | 1060 | 1.287 | 1.143 | .235329 | .087949 | 17 / 14 |
| 31 Sets, daily budget .04 / retain .4 | 1210 | 1.447 | 1.293 | .461072 | .114559 | 16 / 15 |
| Previous balanced high TP | 1675 | 1.139 | 1.016 | .145105 | .139859 | 14 / 17 |
| Historical shrink, balanced | 1675 | 1.166 | 1.051 | .138346 | .129381 | 15 / 16 |
| Balanced daily budget .02 / retain .4 | 1576 | 1.191 | 1.062 | .165201 | .103466 | 14 / 17 |
| 32 Sets, shrink + efficiency-pull TP9, early lock | 1107 | 1.064 | .941 | .036304 | .054800 | 17 / 14 |

Daily planned loss budget constrains a new position with the current
UTC day's realized P&L, peak from complete settlement events, and
estimated stop exposure of all already open positions (including
prior-day positions). Optional lock preserves a fraction of the day's
realized peak once the trigger is reached. The floor is not a guaranteed
loss limit: gaps, fees, execution costs and existing open lots may exceed
it. This is paper-only, not a live alteration. Daily results count dates
with settlements; first and last UTC dates are partial.

A 31-Set .02/.4 budget reduced the worst December settlement date from
-.045148 to -.020000 and the number of loss dates from 16 to 14. The
.04/.4 variant had a better aggregate PF and net; its selection in
December is exploratory. More aggressive profit locking increased green
dates to 21, but lost money overall and failed stressed PF. Do not select
that by hit rate alone. The older 100-market archive grid (Oct 18–28,
Nov 13–27) was also tested. The .01/.4 candidate had PF 1.141 and 1.344
in those archives, but failed October stress and December stress
(PF 1.087, stressed .958). None validates every day. See the full grid.

The balanced daily variant improved TP6, TP7, TP9 and TP15 (PF 1.124,
1.798, 1.289, 1.280), but TP8 was .849. Historical shrinkage kept the
same 1675 orders, with some target-step regressions. None of the new
profiles is a proven live default.

## Data and reproduction

- [Daily results by cohort](x01-daily-results.csv)
- [Daily settlements](x01-daily-dates.csv)
- [Daily risk parameter grid](x01-daily-grid.csv)
- [Historical 31-Set evidence](x01-daily-month-evidence.json)
- [Historical balanced evidence](x01-daily-balanced-evidence.json)

```sh
export PYTHONPATH=server/pulse:scripts
python scripts/x01_daily_profile.py scripts/x01_month_study.json new-profile.json oct-orders.json nov-orders.json --before 1795765500000
python scripts/x01_replay.py dec --symbols 100 --full-history-symbols --minutes 43200 --profile scripts/x01_month_study.json --hour-floors 1 1.15 1.5 --block-step-periods --block-stress-bps 5 --real-core 25 --retain-legacy --real-dca --nondecreasing-pf --confirm-end 25 --paper-slots 4 --strategy-edge-stress-bps 5 --paper-daily-budget .04 --paper-daily-retain .4 --report daily.json
python scripts/x01_audit.py daily.json --max-open 4
```
For the independent runs remove `--real-dca` and daily budget arguments,
and add `--strategies axis`, `--strategies block`, `--strategies relate`,
`--strategies axis block relate`, or empty `--strategies`.

All net and DD values are normalized base-notional units, not account
USDT. 10 bp round-trip costs plus extra 5 bp stress. No liquidation,
funding, actual spread/depth, exchange minimum, or live latency
model. Older archive selection still does not establish a blinded
future validation. No guarantee of positive hours or dates.

- dca-multi: 1675 entries, 1672 closes, PF 1.137, stress PF 1.015, net 0.143257, DD 0.139494, 14/17 positive/negative dates, 1 DCA plans, 0 adds.

- fit-month-risk: 1235 entries, 1234 closes, PF 1.444, stress PF 1.31, net 0.41648, DD 0.099279, 14/17 positive/negative dates, 0 DCA plans, 0 adds.

Validation: 21 core test programs passed and the C kernel compiled in syntax-only mode.
