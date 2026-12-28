# X01 micro-gap portfolio audit

## Scope and reproducibility

This paper audit checks the supplied `/workspace/x01-micro-test.zip` without copying its event rows into the repository. The archive describes a 42-day interval from 2026-11-15 17:00 UTC through 2026-12-27 17:00 UTC, 32 symbols, seven TP settings from 1 to 4, and 93 candidate indicator/TP profiles producing 54,603 event rows. The candidates are chiefly `impulse21` and `impulse55`, with `impulse8`, `volume-shock21`, `absorption8`, and `spring8` also present.

I reviewed the supplied `blend.py` and `gap.py`, then replayed them in a temporary directory with only their required CSV inputs. The regenerated 109-row `gap_results.csv` matched the archive exactly. The method screens candidate IDs on the first 504 hours and reports the later 504 hours. The archive notes that older profile optimization overlaps this interval, so this is not an untouched holdout. Results are fixed-reference-notional paper statistics, not account-equity returns or venue fills. The simulated book caps at eight open positions and one per symbol; it does not validate common account capital or real execution.

The baseline is the simulated `Axis+Block|Relate` combination with eight slots. The supplied costs are 10 bp round trip, with another 5 bp charged in the stress PF.

| Later 504 hours | Orders | Positive hours | Negative hours | Idle hours | PF | Stress PF | Net | Max DD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline | 792 | 198 | 158 | 148 | 1.0907 | 0.9847 | 5.5217 | 3.5300 |
| Top 5 dev-ranked micro candidates, 1 slot at 25% size | 1,015 | 238 | 170 | 96 | 1.0834 | 0.9762 | 5.2110 | 3.6547 |
| All candidates, 4 slots at 25% size | 2,301 | 266 | 216 | 22 | 1.0456 | 0.9238 | 3.1744 | 3.8126 |

The first micro blend raises activity by 28% and positive hours by 40, while also adding 12 negative hours; net falls and drawdown rises. The all-candidate blend nearly triples order count and adds 68 positive hours, but adds 58 negative hours, loses 42.5% of baseline net, and lowers stress PF to 0.9238.

The three individual 168-hour test weeks show the same trade-off. `+ / −` denotes positive and negative settled hours; idle hours are omitted here.

| Test week (UTC) | Baseline: orders, +/− hours, net | Top 5: orders, +/− hours, net | All: orders, +/− hours, net |
|---|---:|---:|---:|
| Dec 6–13 | 247, 65/55, +0.1493 | 308, 79/58, −0.0633 | 708, 91/65, −0.6337 |
| Dec 13–20 | 253, 59/52, +2.9267 | 327, 74/54, +3.2564 | 735, 84/76, +1.7913 |
| Dec 20–27 | 292, 74/51, +2.4456 | 380, 85/58, +2.0178 | 858, 91/75, +2.0168 |

Across all 108 non-baseline variants, the best stress PF is 0.9820: TP 3.5, one micro slot at 25% size, 885 orders, 209 positive hours and 163 negative hours. It still underperforms the baseline stress PF of 0.9847. No micro candidate passes a stress-PF floor of 1, so none is promoted or enabled.

## TP 1–4 six-week screen

The separate `micro_results.csv` in `/workspace/x01-offline.zip` contains 1,953 TP 1–4 signal/exit/Last-N variants. Its screen requires at least 25 closes in each week, PF ≥ 1.10 and stress PF > 1 in every week. Thirty-nine variants pass the first three development weeks; none passes the last three weeks, and none passes both halves.

Ninety-three variants have at least 25 closes in each of the six weeks. The best of them by minimum weekly stress PF has 874 total closes, minimum weekly PF 0.8980 and minimum weekly stress PF 0.7642. Its six weekly stress PFs are 0.9667, 1.9258, 1.8421, 0.7705, 0.7670 and 0.7642. The strong first-half weeks do not persist into the final three weeks. No TP 1–4 candidate from this screen qualifies for a default.

The archive contains the aggregate result CSV but not the full minute-bar inputs, so this verifies the saved screen outputs and thresholds, not a fresh replay of all 1,953 variants.

## Underlying strategy-combination grid

I also replayed the supplied `blend.py` against its `sim_orders.csv`. It evaluates 90 deduplicated strategy-group, slot-cap and sizing combinations. For each same-time/symbol/profile event, the script asserts that the overlapping strategy rows describe the same exit and normalized trade return, then counts that event once.

| Portfolio | Dev orders | Dev PF / stress PF | Later orders | Later positive / negative hours | Later PF / stress PF |
|---|---:|---:|---:|---:|---:|
| Axis, 4 slots | 598 | 0.8715 / 0.7974 | 534 | 169 / 131 | 1.1455 / 1.0340 |
| Axis+Block, 4 slots | 598 | 0.8871 / 0.8113 | 534 | 169 / 131 | 1.1267 / 1.0173 |
| Relate, 4 slots | 690 | 0.9570 / 0.8757 | 681 | 185 / 153 | 1.0824 / 0.9775 |
| Axis+Block + Relate, 8 slots | 822 | 0.9671 / 0.8859 | 792 | 198 / 158 | 1.0907 / 0.9847 |

None of the 90 combinations with at least 100 development trades passed both development PF ≥ 1 and development stress PF ≥ 1. Eighteen combinations passed stress PF ≥ 1 in the later segment, but the best one (Axis, 4 slots) had development stress PF 0.7974. These later successes are not train-qualified and are not candidates for default activation. A weekly selector using only prior data chose the Axis+Block + Relate, 8-slot mix at all three re-evaluation points; its complete 504-hour later segment remained below stress PF 1, with 198 positive, 158 negative and 148 idle hours.

## Decision

The micro-gap blend can raise order throughput and positive-hour count, but it does not improve robust profitability and cannot make every hour positive. Its candidate screen also used an overlapping research period. It remains a paper-only result; no runtime, exchange configuration, live order, or X01 process was changed.
