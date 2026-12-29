# x01 End lane sizing

`execEnd.maxVolumeUnits` caps the combined End volume for one admitted Set before venue sizing. All passing End, Pause and Next lanes still contribute to the decision and appear in the replay. A value of `0` or an omitted field uses every passing lane's unit. Each concurrently admitted Set retains its own budget. This control covers the normal Last N Exec mirror. The separate Hour Sets book uses its own sizing.

## November engine replay

The 30-symbol test uses 10 days of prehistory and 10 days of one-minute candles, a fixed 0.10% round-trip paper cost and zero modeled slippage. It preserves the same shorter-window configuration and 16 TP1–4 Sets from the Last N audit. Setting the limit to one preserved all 907 entries, closes, passing lane lists, selected paths, stage figures, and equal-size hourly settlements in the uncapped comparison. Actual fills, margin and exposure limits are outside the paper model.

| November measure | All passing lane units | One unit per Set |
| --- | ---: | ---: |
| Closed parent positions | 907 | 907 |
| Passing lane units | 107,168 | 107,168 |
| Sized lane units | 107,168 | 907 |
| Peak gross concurrent volume | 6,600 | 46 |
| Peak concurrent volume on one symbol and side | 465 | 4 |
| Volume-weighted closed drawdown | 8,790.20% | 77.23% |
| Volume-weighted PF | 0.589 | 0.592 |
| Positive settlement hours | 51 / 240 | 52 / 240 |
| Negative settlement hours | 59 / 240 | 58 / 240 |

Volumes use one base order's notional as the unit. Drawdown is cumulative closed P&L in the same unit. The September and October comparisons reweight their previously recorded fills. They show lower position concentration from the same control and mixed changes in volume-weighted PF. The x01 End bank remains disabled. No candidate earned a live default.

## End sample-size comparison

Two November diagnostics require a minimum number of already-settled rows in the selected Exec child before evaluating End. Both use the one-unit cap and the same candles. The extra history requirement lowered PF and reduced the number of positive settlement hours.

| Minimum settled Exec rows | Closed positions | Exec PF | Positive hours | Negative hours |
| --- | ---: | ---: | ---: | ---: |
| Existing rule | 907 | 0.592 | 52 | 58 |
| 6 | 308 | 0.487 | 26 | 28 |
| 12 | 161 | 0.396 | 12 | 14 |

## Axis, Block and Relate on the same parents

Each month starts with an empty sizing history. The comparison reads strictly earlier closes from the same End-admitted parents. The Axis and Block histories use the exact Exec path as part of the Set identity. This is a paper sizing comparison. The strict live mirror continues to use its original Exec decision.

The tested Axis rule admitted zero parents in each month with its minimum per-path evidence. Auto Block made no raises on these parents. The combination consequently admitted zero. Relate alone used the effective TP and stop distances. Its weighted PF was 1.243 in September, 1.168 in October, and 0.590 in November. The November one-unit control was 0.592.

The effective stop-to-target ratio exceeded 1.25 for all 568 November TP1–3 parents. Nominal ratios would have allowed the tested Relate policy to raise 71 of those parents. The effective distances admitted zero of those raises. Live Relate now includes the TP step bucket in its sizing identity. Already recorded receipts retain their original identity.

## Causal entry screen

Sixteen price and volume conditions were compared on the September parent ledger using only candles available at entry. The strongest rule under the stated September selection criteria required the price move within the preceding 20 candles to oppose the trade direction. It was then applied to October and November with the rule frozen. October matched the control. November PF changed from 0.592 to 0.594 as closes fell from 907 to 862 and positive hours fell from 52 to 51. These comparisons filter recorded parents and keep the original position schedule. The rule remained a diagnostic.

## Fill-by-fill fee sensitivity

Using the same November prices, the gross edge averaged 1.78 basis points per position. Charging the configured taker rate separately on both fill notionals gave PF 0.592, with zero added slippage. Hypothetical maker fees on both fills gave PF 0.875. TP4 had the strongest gross edge at 3.79 basis points and PF 0.990 under those maker fees. TP2 lost even at zero fees. The fee scenarios keep the same admissions and fills, so they leave maker fill availability and alternate stage decisions unmeasured.

- [November replay, stage evidence and every close](index.html)
- [November four-hour ledger](four-hour.csv)
- [September–November reweighting at 1, 2, 4 and 8 units](same-fills.csv)
- [End sample-size diagnostics by TP step](end-warmup.csv)
- [Axis, Block and Relate comparison](coordination.csv)
- [Relate stop eligibility by TP step](relate-stop-eligibility.csv)
- [Causal entry screen and frozen rule](entry-screen.csv)
- [Exact per-fill fee sensitivity by TP step](fee-sensitivity.csv)
- [Inputs and exact replay comparison](inputs.json)
