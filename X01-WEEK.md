# x01 · Seven-day TP and drawdown study

Paper results for BingX one-minute bars from 23 December 2026 07:45 UTC to 30 December 07:45 UTC exclusive. The first 100 markets in overlay order each have 10,080 test bars plus 4,320 warm-up bars. The second basket uses markets 101–200. The earlier week used the first 100 markets with 33 days of available data, 3–10 December at the same UTC boundaries.

## First basket

| Profile | Entries / closed | PF | Stress PF | Net | Max DD | Positive / negative hours |
|---|---:|---:|---:|---:|---:|---:|
| Branch default, 28 Sets | 184 / 182 | 1.043 | 0.885 | 0.017314 | 0.098122 | 54 / 41 |
| Previous weighted paper profile, 31 Sets | 189 / 187 | 1.256 | 1.083 | 0.075810 | 0.074399 | 54 / 45 |
| New paper profile, 41 Sets | 235 / 233 | 1.519 | 1.324 | 0.137203 | 0.046506 | 70 / 54 |
| New profile with hour risk | 235 / 233 | 1.367 | 1.202 | 0.049863 | 0.021356 | 78 / 46 |
| New profile with Real 25, DCA and legacy | 247 / 245 | 1.398 | 1.218 | 0.116408 | 0.055188 | 73 / 53 |

The 31-Set weights were independently rebuilt from the prior September, October and November reports alone and matched the previous preset. The new portfolio had 165 winning closes. The two open orders at the end contribute no P&L. Realized net and drawdown use base-notional units and group simultaneous settlements. Cost is 10 bp round trip. Stress subtracts another 5 bp from each close without changing fills. These are execution-model results without funding, exchange minimums, liquidation, order book depth or latency. Hour and day counts omit idle periods. The first and last UTC periods are partial.

[Hourly results](x01-week-hours.csv) · [Per-step results across baskets](x01-week-steps.csv)

| Target | Closed | Wins | PF | Stress PF |
|---|---:|---:|---:|---:|
| 1 | 4 | 4 | undefined | 21.396 |
| 5 | 56 | 43 | 1.629 | 1.390 |
| 6 | 14 | 9 | 1.051 | 0.897 |
| 7 | 12 | 8 | 1.712 | 1.569 |
| 8 | 8 | 4 | 2.132 | 1.838 |
| 9 | 43 | 30 | 2.016 | 1.837 |

PF is undefined without losses. TP1 has too little evidence. TP2 and TP15 lost money. After weak completed hours, results improved from 55 settlements at PF 1.349 to 83 at 2.677. After neutral hours PF fell from 1.527 to 0.704. The signal uses the preceding complete UTC hour of unweighted closes. This classification differs from the weighted profit in the hour a position closes. Loss hours increased even as loss days fell from three to two.

## Signal and execution changes

The [Aroon oscillator](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/aroon-oscillator) and [Williams %R](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/williams-r) motivated six variations on prior extremes, their age and volume. The current candle confirms or rejects a move. Its high and low never set its own prior channel.

The screen used 50 complete markets on 12–20 December, two four-day slices after three days of warm-up. It counted stage-qualified opportunities before portfolio allocation. Both halves required at least ten closes, positive net and PF above one after extra costs, allowing profitable samples without losses. Of 1,080 variants, ten passed in the 576 volume trials. None passed the 288 basic or 216 additional TP1 trials. The existing TP1 Set was retained. Ten passing Sets were run together. Their trailing-only exits use a maximum 120-minute hold, SL ratio 3 and the existing 2.5% absolute ceiling.

The optional Set entry floor takes the maximum of the shared and Set thresholds. Existing steps 5–8 in the research profile use 2.5. The optional exit ordering uses higher closed PF first for siblings sharing the signal, direction, time, market, lane and route. Other slots remain in place and ties retain their original order. This avoids unconditional preference for the shortest TP. The 41-Set replay evaluated 20,778 raw entries with 532 signed rules, including Pause and Next, and at most two concurrent positions. A separate strategy comparison reproduced identical configured orders.

| Strategy | Entries | PF | Max DD |
|---|---:|---:|---:|
| Ordinary | 269 | 1.070 | 0.100015 |
| Axis | 244 | 1.047 | 0.112834 |
| Block | 258 | 1.509 | 0.039982 |
| Relate | 269 | 1.075 | 0.100187 |
| Combined | 235 | 1.519 | 0.046506 |

The separate Real route executed five DCA additions. Forward stage PFs were Base 0.975, Main 0.975, Real 0.981, RealApproved 1.056, Exec 1.221 and End 1.086. Those cohorts differ from the final weighted portfolio.

## Limitations and controls

The basket results influenced entry floors, ranking and position weights. The new preset halves sizing for Micro TP5, new TP6 and older TP8 holds over 120 minutes relative to their initial study weights. Both December 23–30 baskets informed tuning. They cannot establish future profitability. On the second basket the branch default reached 238 entries, PF 1.131 and DD 0.185055. The new profile had 320 entries, PF 1.324 and DD 0.123159. TP5 there returned PF 0.734. Hour risk gave PF 1.423 and DD 0.040448.

On December 3–10 the default had 206 entries, PF 1.480 and DD 0.223388. The new profile gave 257 entries, PF 1.078, stress PF 0.983 and DD 0.157808. All six target steps lost money in that earlier week. The profile therefore stays opt-in. The live worker has not been restarted.

## Reproduction

Use aligned .npy files under dec, with the original overlay basket. The turn screen needs data beginning 9 December for its warm-up. Use separate output paths for each run.

```bash
python scripts/x01_turn_study.py dec basic.json --end 1797752700000
python scripts/x01_turn_study.py dec volume.json --end 1797752700000 --volume
python scripts/x01_turn_study.py dec short.json --end 1797752700000 --volume --short
python scripts/x01_replay.py dec --symbols 100 --minutes 10080 --profile scripts/x01_turns.json --paired --compare --report week.json
python scripts/x01_audit.py week.json
```

Append --hour-risk for reduced risk or use --real-core 25 --real-dca --retain-legacy without --compare for the separate Real route.
