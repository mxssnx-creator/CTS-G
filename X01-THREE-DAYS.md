# x01 · 100 markets over 72 hours

BingX minute candles for the first 100 markets in overlay order. The replay starts on 27 December 2026 at 03:33 UTC and ends on 30 December at 03:33 UTC exclusive. Each market has 4,320 warm-up candles and 4,320 evaluation candles. Standard cost is 10 bp per round trip. Stress subtracts an additional 5 bp per close without changing fills. Net and peak-to-trough drawdown are weighted base-notional units. Realized results exclude funding, liquidation, latency, market depth and unrealized P&L.

The recommended research comparison keeps all 31 Sets and the two-position limit. It halves ten Set weights after at least ten previously executed closes with nonpositive combined weighted net. Earlier reports covered 60 markets × 14 September days, 100 × 10 October days, 100 × 14 November days and 100 × 3 days immediately before evaluation. The original book and some previous research used overlapping December data. This is exploratory evidence. No live profile changed.

## Matched results

| Variant | Entries / closed | PF | Stress PF | Net | Max DD | Positive / negative hours |
|---|---:|---:|---:|---:|---:|---:|
| Parent 4dbb33a5 screened | 97 / 95 | 1.427 | 1.213 | 0.083052 | 0.065140 | 29 / 16 |
| Parent with TP study | 100 / 98 | 1.853 | 1.580 | 0.138904 | 0.044879 | 31 / 16 |
| Corrected screened | 97 / 95 | 1.430 | 1.214 | 0.083593 | 0.065140 | 29 / 16 |
| Corrected with TP study | 97 / 95 | 1.796 | 1.531 | 0.129582 | 0.054709 | 29 / 16 |
| Historical half weights | 97 / 95 | 1.973 | 1.710 | 0.122641 | 0.038084 | 29 / 16 |
| Historical half weights + hour risk | 97 / 95 | 1.641 | 1.363 | 0.023215 | 0.010436 | 32 / 13 |
| Same with Real 25, DCA and legacy | 94 / 92 | 1.323 | 1.098 | 0.012868 | 0.012029 | 29 / 15 |
| Remove ten losing Sets | 83 / 81 | 1.788 | 1.522 | 0.116274 | 0.042658 | 28 / 13 |
| Per-step stop trials combined | 104 / 102 | 1.478 | 1.266 | 0.098339 | 0.089099 | 28 / 18 |
| Stop trials plus weak-hour candidates | 151 / 150 | 1.436 | 1.201 | 0.080480 | 0.049249 | 34 / 29 |

The 25-close PF check now includes the entire oldest settlement group and uses the same expiry in worker and replay. The 31-Set run evaluated 7,622 raw entries. The executed positions had 166 direct, 188 Last, 827 Pause and 993 Next votes. Votes can overlap. The replay with standalone strategy comparisons and the separate configured replay produced identical orders. The optional Real route executed three DCA additions. Forward stage PFs on that route were Base 1.592, Main 1.592, Real 1.608, RealApproved 1.636, Exec 1.564 and End 1.362. These cohorts differ from the final weighted portfolio.

The optional hour risk setting caps modelled loss before gaps at 80 bp of base notional per order. A negative last-three Set result over the preceding day halves the size, including ties. When the current UTC hour is positive, 75% of realized surplus less risk on existing positions sets a further limit with a quarter-size floor. That floor and gaps can exceed the surplus. Reduced exposure explains part of the lower drawdown. It also reduced net substantially. The setting failed to make the prior three-day training period profitable.

## Weak-hour research

The [Money Flow Index](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/money-flow-index-mfi) and [Kaufman efficiency ratio](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-overlays/kaufmans-adaptive-moving-average-kama) inspired three variants with active-volume confirmation. The screen tested 144 configurations on the preceding three days. Six met ten total settlements, positive stressed edge and at least three trades with positive aggregate net after weak hours. They were tested at half weight after a fully settled weak hour only. Their joint results did not justify promotion. The hour classification uses prior unweighted portfolio returns and is distinct from realized P&L by closing hour.

## Reproduction

Use aligned input folders with the original overlay basket and a compiler for the native kernel. The training folder ends at the evaluation start. The step study writes isolated scores, a capped portfolio and an experimental pressure portfolio. Each step retains its original exits unless a tighter cap has 15 closes, stress PF above 1, no more negative hours and better net less drawdown and a 0.001 penalty per negative hour. Independent gains did not transfer to the combined stop portfolio. The frozen drawdown preset retains the original stops.

```bash
python scripts/x01_step_study.py train fit.json --pressure
python scripts/x01_step_study.py train weighted.json --reports sep.json oct.json nov.json train.json --before 1798342380000
python scripts/x01_replay.py bars --symbols 100 --minutes 4320 --profile scripts/x01_drawdown.json --hour-risk --paired --compare --report results.json
python scripts/x01_audit.py results.json
```

[Hourly results](x01-three-days-hourly.csv) include empty UTC buckets and both partial boundary hours. [Stop trials](x01-three-days-stops.csv) include all 50 distinct experiments. Undefined PF means no realized losses or no sample.

## Historical half weights with hour risk by TP

| TP | Entries | Closed | Wins | PF | Net |
|---|---:|---:|---:|---:|---:|
| 1 | 8 | 8 | 6 | 0.307 | -0.001382 |
| 2 | 14 | 14 | 10 | 1.079 | 0.000237 |
| 3 | 8 | 8 | 8 | — | 0.003876 |
| 4 | 41 | 40 | 32 | 1.32 | 0.004825 |
| 5 | 3 | 2 | 1 | 0.252 | -0.000752 |
| 6 | 8 | 8 | 6 | 0.779 | -0.000939 |
| 7 | 3 | 3 | 1 | 0.204 | -0.00534 |
| 8 | 1 | 1 | 0 | 0.0 | -0.002 |
| 9 | 0 | 0 | 0 | — | 0 |
| 12 | 4 | 4 | 3 | 64.182 | 0.012496 |
| 15 | 1 | 1 | 1 | — | 0.002055 |
| 55 | 6 | 6 | 5 | 6.069 | 0.010139 |
