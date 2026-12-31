# x01 · TP 6–9, 15 and parallel order allocation

The 30-day BingX comparison is matched to X01-MONTH.md: 100 complete
markets, 2026-11-30 07:45 UTC to 2026-12-30 07:45 UTC, plus 3 days
warm-up. Older windows use the first 100 complete markets for each
archive (October 18–28 and November 13–27). No live overlay or account
configuration changed.

## Portfolio comparison

| Paper configuration | Orders / closes | PF | Stress PF (+5 bp) | Net | DD |
|---|---:|---:|---:|---:|---:|
| Prior Real-25, 2 slots | 780 / 778 | 1.292 | 1.156 | .441053 | .176376 |
| Same prior profile, 4 slots | 1254 / 1253 | 1.367 | 1.229 | .460348 | .125881 |
| Same prior profile, 6 slots | 1607 / 1606 | 1.199 | 1.074 | .230663 | .112253 |
| Broad added signals, 4 slots, raw Core | 1751 / 1748 | 1.081 | .970 | .126476 | .246590 |
| Target replacement, 4 slots, Real | 1646 / 1643 | 1.109 | .994 | .153209 | .218817 |
| 28-Set diverse profile, max 2 per TP | 1850 / 1847 | 1.142 | 1.017 | .210045 | .236967 |
| 28-Set balanced profile, max 2 per TP, cohort risk | 1675 / 1672 | 1.139 | 1.016 | .145105 | .139859 |
| 24-Set thin profile, independent caps and risk | 1527 / 1525 | 1.250 | 1.122 | .263223 | .141856 |
| Balanced with target pool capped at 2 slots | 1529 / 1527 | 1.150 | 1.026 | .155508 | .126998 |

Four-slot sizing halves each position's nominal cap, six slots use one
third, preserving the theoretical maximum combined notional. This does
not imply equal realized risk or the same results at an exchange. The
audit checks the reduced per-entry maximum and rejects duplicate
symbol/side allocations. Cohort risk uses the past N closed samples
of the same TP/side, includes settlement ties and reduces (never
increases) sizing on negative stressed evidence. It does not open or
close extra positions. The optional per-TP and shared TP-pool caps
avoid monopolizing allocation by one high-frequency target.

The balanced max-2-per-TP risk variant is the one where all requested
TPs are positive at the stated cost in December:

| TP | Prior PF | New closes | PF | Stress PF |
|---|---:|---:|---:|---:|
| 6 | .726 | 287 | 1.011 | .890 |
| 7 | .635 | 139 | 1.379 | 1.220 |
| 8 | .788 | 62 | 1.051 | .946 |
| 9 | .948 | 174 | 1.103 | 1.001 |
| 15 | .860 | 266 | 1.292 | 1.183 |

This is 928 target-step closes versus 190 previously, and +114.7%
total orders. DD is 20.7% lower. However, aggregate PF and net are
lower, and TP6 and TP8 fail extra 5 bp stress. TP1, TP4, TP5 and TP12
also regress below PF 1 in this allocation. 14 positive and 17 negative
UTC settlement dates, 284 positive and 257 negative settlement hours.
The target-pool variant also reaches PF >1 in every requested step (1.026,
1.363, 1.014, 1.006, 1.415 respectively) with less DD, but fewer
orders; earlier-period pool replay has not been run. The four-slot baseline
is preferable for aggregate PF/net/DD, but
still loses on TP6, TP7 and TP15. No production promotion.

## Earlier-period replay

| 100 markets | Prior same 4 slots | Balanced, cap2/risk | Thin, risk |
|---|---:|---:|---:|
| Oct 10 days | 423 orders, PF .882 | 585 orders, PF .920 | 571 orders, PF .959 |
| Nov 14 days | 625 orders, PF 1.307 | 848 orders, PF 1.301 | 797 orders, PF 1.320 |

The balanced variant loses on October TP8 (only 2 samples) and
November TP6/9. The thin variant loses on October TP8/9 and November
TP7. Neither study is a fully independent future holdout, because
the two earlier periods and December informed the selection.

## Indications and Real-stage evidence

Research references: [CCI](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/commodity-channel-index-cci),
[MFI](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/money-flow-index-mfi),
[Keltner](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-overlays/keltner-channels).
Eight causal families: CCI return, CCI trend, MFI return,
ATR retest, CCI slope return, MFI slope return, rolling VWAP reclaim,
efficiency pull. The ATR channel uses a finite weighted center,
not the conventional exponential Keltner channel. Follow/reverse modes,
both sides, 5/10 minute bars, 10/20 lookbacks, 5 target steps, and two
exit/SL/hold combinations: 1,280 variants screened in two November
four-day halves on 50 complete markets. 43 passed both halves at
5 bp stress; only one (efficiency-pull:20, TP9, Reverse short) passed
both additional October halves. Another 75 archived target variants
were screened. Aggregate-positive but not four-half-qualified candidates
remain exploratory. See x01-high-tp-cross-scores.json.

The balanced profile's pooled forward stages were Base 1.067 (100,410
closes), Main 1.067, Real 1.073 (91,023), RealApproved 1.121 (70,117),
Exec 1.501 (17,896), End 1.720 (3,839); allocated risk-profile execution
PF 1.139. Distinct populations, not a promise of future returns.

[x01-high-tp-results.csv](x01-high-tp-results.csv) contains per-TP,
per-Set, per-side, prior hour regime and coordination details.
[x01-high-tp-days.csv](x01-high-tp-days.csv) contains actual settlement
date results.

## Reproduction

```sh
export PYTHONPATH=server/pulse:scripts
python scripts/x01_high_tp_study.py nov first.json --end 1795765500000
python scripts/x01_high_tp_study.py nov extended.json --end 1795765500000 --extended
python scripts/x01_high_tp_study.py oct checked.json --end 1793173500000 --candidates extended.json
python scripts/x01_replay.py dec --symbols 100 --full-history-symbols --minutes 43200 --profile scripts/x01_high_tp_balanced.json --hour-floors 1 1.15 1.5 --block-step-periods --block-stress-bps 5 --real-core 25 --retain-legacy --real-dca --nondecreasing-pf --confirm-end 25 --paper-slots 4 --paper-per-step 2 --paper-cohort-n 4 --report balanced.json
python scripts/x01_audit.py balanced.json --max-open 4
# To reproduce the target pool, add --paper-pool 2 6 7 8 9 15 to the balanced command.
```

All P&L values are normalized base-notional units; 10 bp round-trip
cost, plus 5 bp stress without changing fills. Not modeled: actual
funding, liquidation, exchange minimum, slippage dynamics, liquidity,
latency. Not an exchange account P&L. C kernel syntax, offline core
regressions and new causal signal/slot/pool checks passed.
