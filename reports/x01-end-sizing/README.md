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

- [November replay, stage evidence and every close](index.html)
- [November four-hour ledger](four-hour.csv)
- [September–November reweighting at 1, 2, 4 and 8 units](same-fills.csv)
- [End sample-size diagnostics by TP step](end-warmup.csv)
- [Inputs and exact replay comparison](inputs.json)
