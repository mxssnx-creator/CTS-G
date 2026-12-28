# Intrahour settled-loss stop audit

## Scope

This paper-only replay tests whether blocking new admissions for the rest of a
UTC hour after realized losses improves the saved Axis+Block plus Relate
portfolio. It reads `sim_orders.csv` from the supplied
`/workspace/x01-micro-test.zip`. The portfolio has an eight-position cap and
one active position per symbol. The first 504 hours are the development slice;
the next 504 hours are the later test slice. The input overlaps earlier
research and is not an untouched market sample.

The replay settles positions before admissions at the same timestamp. A close
exactly on an hour boundary is counted in the preceding hour. A stop only
blocks future admissions; already-open positions remain managed to their
recorded exits. The screen does not recalculate later signals after a skipped
entry or model account capital, venue fills, price impact or minimum order
sizes. Stress PF subtracts another 0.05 of the saved normalized position-size
unit from each trade, matching the prior portfolio audit.

The replayed baseline matches the stored portfolio audit exactly:

| Window | Orders | Positive hours | Negative hours | PF | Stress PF | Net | Max DD |
|---|---:|---:|---:|---:|---:|---:|---:|
| Dev | 822 | 170 | 135 | 0.9671 | 0.8859 | -2.1908 | 12.1675 |
| Later test | 792 | 198 | 158 | 1.0907 | 0.9847 | 5.5217 | 3.5300 |

## Screen and result

I tested 150 settled-net limits from 0.01 to 1.50. Each rule pauses the
remaining admissions in an hour when that hour's already-settled net drops
below the negative limit. I also tested five rules that pause after one to
five negative exits have settled in the hour.

No candidate met all development requirements: at least 95% of baseline
orders, no fewer positive hours, no more negative hours, and PF, stress PF,
net and maximum drawdown all no worse than baseline.

The strongest Dev-only activity trade-off was a 1.47 loss limit. It increased
positive hours by one, cut negative hours by three and retained 96.6% of
orders, but weakened the other development metrics. The same fixed rule then
underperformed the baseline on the later slice:

| Window / rule | Orders | Positive hours | Negative hours | PF | Stress PF | Net | Max DD |
|---|---:|---:|---:|---:|---:|---:|---:|
| Dev baseline | 822 | 170 | 135 | 0.9671 | 0.8859 | -2.1908 | 12.1675 |
| Dev, 1.47 limit | 794 | 171 | 132 | 0.9605 | 0.8800 | -2.5461 | 12.5229 |
| Later baseline | 792 | 198 | 158 | 1.0907 | 0.9847 | 5.5217 | 3.5300 |
| Later, 1.47 limit | 788 | 197 | 157 | 1.0815 | 0.9761 | 4.9468 | 3.6788 |

The modest reduction in later negative hours came with one fewer positive
hour, four fewer orders, lower PF, stress PF and net, plus higher drawdown.
The stop did not improve the overall result and cannot make every hour
positive. No rule was enabled or added to runtime defaults.

## Reproduction

Run the offline screen with:

```sh
python3 scripts/intrahour_stop_screen.py /workspace/x01-micro-test.zip
```

The script has no exchange connection and makes no runtime or account changes.
