# Losing days, block counts that judge themselves, partial orders (2027-01-01)

Demo overlays only (`overlay-bingx-x02.json`, `overlay-bybit-x02.json`). **Nothing was started.** Page: `reports/losing_days_20270101.html`.
Owner: "Auto eval block counts if worth proceeding by optimal last N pos samples and recalcs samples", "optimize both Block, Relate and also DCA and Axis to perform on losing days", "make sure that all partial orders of each Set are calculated, processed, stacked and handled correctly".
This replaces the volume settings of `steady-hours-20270101.md`. It also contains main's Block step rule and its Signals group (`block-steps-20270101.md`, `signals-six-years-20270101.md`), merged on the same day.

## 1. Before and after

Trade sims of the 1-hour book, costs included, each part of an order at the candle it left. 18 months for the coin groups; the years are the coins listed then (Binance archive). The same orders open before and after, only their volumes differ.

| | orders | PF | positive hours | positive days | net | largest drawdown | lost on losing days |
|---|---|---|---|---|---|---|---|
| 100 coins, main alone | 266,496 | 1.59 | 42.4 % | 41.4 % | 30,251 | 2,625 | 20,962 |
| 100 coins, merged, before this round | 90,067 | 2.43 | 72.1 % | 52.2 % | 46,058 | 1,928 | 14,880 |
| 100 coins, **after** | 90,067 | 3.07 | 71.2 % | 50.7 % | 40,384 | 1,631 | 10,809 |
| 77 coins, main alone | 148,357 | 1.28 | 40.1 % | 37.5 % | 7,862 | 2,383 | 14,394 |
| 77 coins, merged, before this round | 49,220 | 1.41 | 71.4 % | 52.2 % | 7,052 | 1,508 | 9,733 |
| 77 coins, **after** | 49,220 | 1.62 | 71.0 % | 53.5 % | 6,996 | 1,241 | 6,986 |
| 330 coins, main alone | 358,150 | 1.00 | 38.6 % | 33.8 % | 245 | 6,000 | 33,633 |
| 330 coins, merged, before this round | 84,097 | 1.13 | 68.5 % | 45.4 % | 3,677 | 2,224 | 13,876 |
| 330 coins, **after** | 84,097 | 1.38 | 68.5 % | 48.3 % | 6,868 | 1,759 | 10,205 |
| 2021, main alone | 229,145 | 0.90 | 39.6 % | 34.3 % | -5,265 | 7,365 | 23,535 |
| 2021, merged, before this round | 59,033 | 0.94 | 74.5 % | 48.6 % | -2,122 | 6,243 | 19,050 |
| 2021, **after** | 59,033 | 1.25 | 73.0 % | 51.2 % | 3,493 | 1,000 | 7,699 |
| 2022, main alone | 351,473 | 0.87 | 40.6 % | 33.7 % | -11,422 | 18,474 | 43,823 |
| 2022, merged, before this round | 99,516 | 0.94 | 70.1 % | 44.9 % | -4,343 | 15,957 | 37,695 |
| 2022, **after** | 99,516 | 0.91 | 69.9 % | 48.2 % | -2,870 | 8,720 | 21,180 |
| 2023, main alone | 580,066 | 1.25 | 38.3 % | 38.4 % | 36,064 | 16,992 | 62,616 |
| 2023, merged, before this round | 162,390 | 1.39 | 71.9 % | 54.0 % | 42,352 | 10,669 | 49,825 |
| 2023, **after** | 162,390 | 1.54 | 69.5 % | 51.8 % | 25,885 | 5,252 | 24,783 |
| 2024, main alone | 505,841 | 1.34 | 36.6 % | 34.2 % | 40,841 | 9,634 | 49,247 |
| 2024, merged, before this round | 131,513 | 1.09 | 68.7 % | 46.2 % | 7,942 | 13,654 | 45,620 |
| 2024, **after** | 131,513 | 1.17 | 67.0 % | 46.7 % | 6,829 | 4,556 | 20,555 |

**One day carries much of it.** 10 October 2025 brings 33,134 of the 40,384 on the 100 coins and 5,498 of the 6,868 on the 330. PF without the best day of each set, before -> after: 100 coins 1.43 -> 1.38; 77 coins 1.27 -> 1.42; 330 coins 0.93 -> 1.08; 2021 0.90 -> 1.17; 2022 0.88 -> 0.83; 2023 1.25 -> 1.34; 2024 1.00 -> 1.06.

**Limits.** The rules below were picked by reading all seven sets, so none of them is unseen any more. 2022 stays under PF 1. About half of the days end with a gain; no setting measured makes every hour or day positive. Main alone opens three to four times the orders (`confirm` leaves most out here) and is still better in 2024 (PF 1.34 against 1.17). The net is lower than before this round on the 100 coins, in 2023 and in 2024, because fewer and smaller raises are made; positive hours are 0 - 2.4 points lower.

## 2. Why losing days were so dear

On losing days of the 330 coins the orders lost 6,357 and what Block lanes and Relate had added another 11,845. The raises came on the days on which everything of one kind went against its side. PF of each part, with its net:

| | the orders, one volume | raised volume | Block adds | DCA adds |
|---|---|---|---|---|
| 100 coins | 1.76 (8,982) | 2.00 (15,048) -> 2.54 (11,756) | 5.93 (21,814) -> 9.79 (21,690) | 1.21 (214) -> 1.28 (226) |
| 77 coins | 1.32 (2,115) | 1.43 (3,201) -> 1.65 (3,095) | 1.67 (1,646) -> 2.02 (1,393) | 1.16 (89) -> 1.42 (172) |
| 330 coins | 1.14 (1,728) | 0.93 (-848) -> 1.24 (1,629) | 1.68 (2,659) -> 2.47 (3,258) | 1.13 (138) -> 1.11 (78) |
| 2021 | 1.03 (226) | 0.91 (-1,768) -> 1.63 (2,968) | 0.78 (-817) -> 0.88 (-76) | 1.17 (237) -> 1.18 (234) |
| 2022 | 0.98 (-442) | 0.95 (-1,892) -> 0.87 (-2,066) | 0.75 (-1,661) -> 1.46 (726) | 0.75 (-348) -> 0.66 (-400) |
| 2023 | 1.53 (12,593) | 1.43 (29,986) -> 1.60 (13,042) | 1.00 (-14) -> 1.42 (1,940) | 0.93 (-214) -> 0.96 (-127) |
| 2024 | 1.10 (2,152) | 1.15 (7,677) -> 1.24 (3,720) | 0.80 (-2,206) -> 0.93 (-403) | 1.12 (320) -> 1.20 (430) |

## 3. What changed

- **`overall.judge` / `relate.judge` "count"**: all lanes of one block count x -Active in a group of orders are one record, a candle one sample. Each record picks the number of samples it is judged by (20, 40, 80, 160, 320) by what each would have let through, anew after 60. A lane by itself has too few raised orders to say anything.
  PF of the raised volume, lane by itself -> count together: 77 coins 1.71 -> 2.21, 330 coins 0.90 -> 1.35, 2021 1.06 -> 1.18, 2022 0.89 -> 0.97. Other lengths and intervals for a single lane made no difference.
- **`majority`** (`against` 0.25, `raise` 0.7, `last` 1000, `dca` true): an order against the side most open orders of its group are on opens with a quarter of its volume. Block lanes, Relate and Axis raise only an order that goes with them and whose coin and side hold at least the 70 % quantile of what the newest 1,000 orders found. DCA adds volume only to orders with the majority. Counted per group of orders: over all groups the Signals outvote the rest.
- **`block.sides` ["short"]**: Block adds of longs are followed on paper. On longs they read 1.08 1.32 0.56 0.70 0.43 0.68 0.58 in the seven sets, on shorts 12.4 2.4 2.94 0.83 1.75 1.63 0.90. Only the adds: long orders open, rise and are judged as before.
- **Signals may be raised** (`groups.signals.plain` "adds"): they still get no adds.

## 4. Partial orders

**Defect found and fixed (live).** An order leaves in parts (a fifth each at 0.5, 1 and 2 stop distances, the rest with its stop). Each part was rounded up to a lot, and lifted to the venue's smallest order, by itself. Through the trader, in lots:

| order | opened before | opened now |
|---|---|---|
| 1 | 4 | 1 |
| 3 | 5 | 3 |
| 7 | 9 | 7 |
| 23 | 25 | 23 |

Now the order is rounded once and shared out (`hour_live.portions`); a part under the venue's smallest order leaves with the next one. The live sim compared positions but never quantities; with `--lots` it uses real lot sizes and does (70 hours, 14 coins: 31 of 31 compared positions as in the replay, 16,285 control orders without a fault, no side on which book and venue differ).
**`scripts/part_audit.py`** walks every order again on the raw candles without the engine's code: entry, trailing stop, parts, Block adds with their part, DCA adds and the result of all. 40 coins, 18 months: 22,456 orders, 62,715 parts, 35,598 Block adds, 26,416 DCA adds, no difference.

## 5. Measured and not shipped

- **Axis as volume**, with the new rules: PF 2.01 -> 1.97 and 1.24 -> 1.22 on two thirds of the 330 coins, 1.62 unchanged on the 77, larger drawdowns everywhere. `raise` stays [].
- A throttle by the recent results of a group, side or indication (3 - 120 days): no consistent gain. Judging Block adds together before they are made: it removed the good adds of the crashes. DCA judged together: mixed.
- Block count, interval and length chosen for each lane alone: no difference.

## 6. Checks

- New: `hour-sets.the-open-orders-of-a-group-decide-how-large-the-next-one-is`, `a-block-count-is-judged-over-all-its-lanes`, `every-part-and-add-walks-again-from-the-candles`, `the-parts-of-an-order-are-together-the-order`. Eleven planted faults, all found. The last check fails on the code before.
- x01's hourly book is the same as main's to the bit (22 coins, 42,151 orders). `scripts/flash_audit.py`: 41,739 orders of the 10-second book, no difference.
- **Open:** about 90 older planted faults, nearly all of the minute engine, no longer match the code they were written for and test nothing. 15 of the hour books were repaired here; the rest need a round of their own.
