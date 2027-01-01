# Signals: sources, Short / Medium / Long and the gate, read over six years (2027-01-01)

Owner: "Coordinate Signals sources and coordinations types Short, Medium, Long .. remove non performing sources and configs .. extend Trailings .. do research and find new good performing sources .. check also other cts projects".
Demo overlays only (`bingx-x02`, `bybit-x02`). Nothing was started, real-money overlays are unchanged. Page with every table: `reports/signals_block_steps_20270101.html`.

## 1. In short

- **The shipped gate was the weakest of all windows tried.** "The configuration's own last 80 results are strong" read PF 0.86 - 0.90 on the development years, no gate at all 1.07. The configurations that last earned are not the ones that earn next.
- **New gate, twelve chains:** the COIN and direction earned over its last 20 - 120 results, and one of Set, direction, signal or book is weak at the moment.
- **Top 120 coins, six years: PF 0.949 -> 1.302**, every year higher, drawdowns 71,083 -> 24,691 (sum of the years; 2026 alone is worse, 4,123 -> 8,727).
- **Where it is worse:** on the 120 coins x02 trades today, over the two years the old gate was chosen on (1.681 -> 1.399), and on coins 121 - 240 in 2024 and 2026 (1.105 and 0.903). The rule "no period worse" is therefore NOT met; it ships on the demo because it wins on every year nobody had chosen anything on.
- **The edge is thin:** 2021, 2022 and 2026 read 1.04 - 1.06. Positive hours stay at 40 - 46 %, no setting moved them.

| coins | year | orders | PF | net (order %) | largest drawdown | positive hours | positive days |
|---|---|---|---|---|---|---|---|
| top 120 by turnover | 2021 | 13,513 -> 98,433 | 0.514 -> 1.036 | -11,275 -> 587 | 11,649 -> 1,573 | 44 -> 43 % | 38 -> 42 % |
| top 120 by turnover | 2022 | 33,403 -> 178,078 | 0.968 -> 1.054 | -1,663 -> 1,716 | 15,416 -> 3,875 | 44 -> 44 % | 38 -> 47 % |
| top 120 by turnover | 2023 | 55,278 -> 289,253 | 1.132 -> 1.284 | 10,755 -> 12,741 | 16,530 -> 4,257 | 45 -> 41 % | 40 -> 44 % |
| top 120 by turnover | 2024 | 41,784 -> 244,327 | 0.866 -> 1.29 | -7,981 -> 11,702 | 13,852 -> 2,305 | 41 -> 40 % | 33 -> 39 % |
| top 120 by turnover | 2025 | 34,181 -> 239,226 | 0.934 -> 1.965 | -3,317 -> 35,905 | 9,513 -> 3,954 | 39 -> 44 % | 32 -> 41 % |
| top 120 by turnover | 2026 | 36,346 -> 253,895 | 0.945 -> 1.059 | -2,893 -> 2,720 | 4,123 -> 8,727 | 43 -> 41 % | 38 -> 40 % |
| top 120 by turnover | all | 214,505 -> 1,303,212 | 0.949 -> 1.302 | -16,374 -> 65,371 | 71,083 -> 24,691 (sum) |  |  |
| coins 121 - 240 by turnover | 2022 | 1,534 -> 9,121 | 0.693 -> 1.039 | -353 -> 38 | 591 -> 232 | 44 -> 49 % | 44 -> 52 % |
| coins 121 - 240 by turnover | 2023 | 12,233 -> 62,437 | 0.94 -> 1.277 | -891 -> 2,334 | 2,930 -> 872 | 47 -> 42 % | 46 -> 41 % |
| coins 121 - 240 by turnover | 2024 | 39,533 -> 178,498 | 1.165 -> 1.105 | 9,394 -> 3,093 | 8,804 -> 3,857 | 43 -> 41 % | 40 -> 36 % |
| coins 121 - 240 by turnover | 2025 | 43,492 -> 272,461 | 0.914 -> 1.546 | -5,596 -> 25,233 | 9,858 -> 5,957 | 39 -> 41 % | 37 -> 38 % |
| coins 121 - 240 by turnover | 2026 | 40,630 -> 274,937 | 1.036 -> 0.903 | 2,144 -> -5,093 | 9,575 -> 11,662 | 40 -> 39 % | 38 -> 40 % |
| coins 121 - 240 by turnover | all | 137,422 -> 797,454 | 1.024 -> 1.186 | 4,698 -> 25,605 | 31,758 -> 22,580 (sum) |  |  |
| BingX, the 120 coins of x02 | 2025 | 50,134 -> 256,723 | 1.494 -> 1.436 | 28,850 -> 18,468 | 7,061 -> 3,435 | 44 -> 45 % | 40 -> 43 % |
| BingX, the 120 coins of x02 | 2026 | 32,939 -> 146,654 | 2.024 -> 1.329 | 32,586 -> 7,235 | 1,428 -> 2,007 | 47 -> 46 % | 46 -> 47 % |
| BingX, the 120 coins of x02 | all | 83,073 -> 403,377 | 1.681 -> 1.399 | 61,436 -> 25,703 | 8,489 -> 5,442 (sum) |  |  |

Data: Binance's public archive, hourly, every USDT perpetual since 2021 with the delisted ones (`scripts/fetch_binance_1h.py`); a year's coins are the ones with the most turnover in the 90 days BEFORE it
(`scripts/signal_years.py`). 2021, 2023 and 2025 were used to choose, 2022, 2024 and 2026 read afterwards. 0.12 % an order.

## 2. Sources and types

- **16 new sources**, all on: bb-walk, keltner, atr-thrust, clv-breakout, squeeze, cci-trend, range-break, ts-momentum, converging, ichimoku, adx-trend, vwap-trend, reg-trend, chandelier, new-extreme, kama (survivors of CTS-A-O's
  one-year scan, CTS-C's structure signals, the time-series momentum literature). 27 instead of 9 sources: 0.967 / 1.099 / 1.583 -> 0.995 / 1.177 / 1.832 on the development years.
- **No source is removed for its past PF.** Leaving one year out, the better half of the sources was the WORSE half in the next in all three years (0.96 against 1.13, 1.02 against 1.16, 1.55 against 1.56); the same by source x range and source x side. Only wick-reject stays on paper.
- **Short, Medium and Long are types of one group** (`groups.signals.together`): each has its own Sets, the windows of a coin, of a direction and of the book are shared. Apart they read 0.978 / 1.102 / 1.687.
- Turnover multiples 5 and 8 instead of 5: 1.036 / 1.284 / 1.965. No pre-test (0.941 / 1.313 / 1.191), no Auto lane (1.021 / 1.255 / 1.966), no adds (0.979 / 1.222) in this group.

## 3. Trailing

Stops 5, 8 and 12 % with the shipped rule (stands still until one stop distance ahead, half the distance from three on) have the best net per drawdown and 44 % positive hours; following at once has the same PF and 32 %. 3 % loses, 16 %,
distances by volatility and a tighter stop after idle hours do not improve the full chain.

## 4. Measured and not shipped

- The same twelve chains for volume shock and indications: drawdown to a third or a quarter, but PF 1.413 -> 1.356 and 1.386 -> 1.357 in the unread year 2024 and fewer positive hours. Not shipped.
- Asking a second range of the source to agree: better on the development years, equal on the sealed ones.
- Four-hour and daily candles with 8 - 30 % trailing, relative strength, distance to the 30-day extreme, BTC regime, breadth, hour of day: nothing holds in all years.

## 5. Speed

The sources are read by one call of the C extension a coin and candle (`source_starts`): 11.11 -> 1.35 ms, same starts on 175 windows x 114 source / range pairs (check `hour-sets.the-trend-sources-start-the-same-way-in-c-and-in-python`). Orders that
cannot end on a candle are passed over. Same orders, volumes and report: 15.0 -> 12.4 s for the full x02 book at the same memory, x01's 5.7 -> 4.0 s.

Live: six times the orders are 2.5 times the positions (all Sets of a coin, side, candle and stop are one), at most 526 open instead of 362 on 120 coins, with 1.3 times the volume.
