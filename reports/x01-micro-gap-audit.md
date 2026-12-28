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

Across all 108 non-baseline variants, the best stress PF is 0.9820: TP 3.5, one micro slot at 25% size, 885 orders, 209 positive hours and 163 negative hours. It still underperforms the baseline stress PF of 0.9847. No micro candidate passes a stress-PF floor of 1, so none is promoted or enabled.

## Decision

The micro-gap blend can raise order throughput and positive-hour count, but it does not improve robust profitability and cannot make every hour positive. Its candidate screen also used an overlapping research period. It remains a paper-only result; no runtime, exchange configuration, live order, or X01 process was changed.
