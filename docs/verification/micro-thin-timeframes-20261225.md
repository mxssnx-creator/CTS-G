# Micro group, thin settings, limit orders, timeframe combinations, stop ceiling, latency (2026-12-25, night)

Owner: "Update Indications coordination Micro", "RSI / PSAR / ADX thin", "thin trailings, TP, SL", "TP steps 1-3 under min PF 1 from Base, from 0.8", "limit orders, low latency",
"as higher the TP steps, as lower the max SL ratio", "timeframe combinations". 1-minute candles, 0.12 % cost, one position per Set and coin, positions counted once. "2026 / 2025" = October to December
of each year, month by month. Demo x02 only. x01 is stopped by the owner and was not changed.

## 1. Stop ceiling per TP step (`slMaxByStep`)
Best stop ratio on 1-minute candles: steps 1-6 a wide one (step 1: ratio 1.5 PF 0.25, 5 PF 0.30), 8-12 about 1.5-2, 15 and up 1 or less. `[[6, 4], [12, 2], [100, 1]]` = up to step 6 at most 4 targets, up to 12
at most 2, beyond at most 1; a step whose ratios are all over its ceiling takes the ceiling itself, so none is without a Set. 30-minute book, steps 50 / 75 / 100, 5 x 30 days: PF per volume 1.12 -> 1.28,
per position 1.23 = 1.23, positive hours 51 -> 54 %, net per drawdown 0.7 -> 3.6, **positions 33,392 -> 12,371**. Absent key = as before, bit for bit.

## 2. TP steps 1-3, Base floor from 0.6 to 1.2, then Main, Real, Exec (first half chooses, second half reads)
| Step | no stage | Base 0.8, best | Main | Real | second half of the best chain |
|---|---|---|---|---|---|
| 1 | 0.28 / 0.28 | 0.67 on 145 | 0.93 on 63 | - | 0.00 on 3-17 orders |
| 2 | 0.44 / 0.44 | 0.52 on 2,037 | 1.03 on 108 | 1.64 on 65 | 0.00 on 19 |
| 2, Base 0.6 | | 0.49 on 191,908 | 0.52 | 0.56, Exec 0.60 | 0.47 -> 0.49 -> 0.54 -> 0.59 on 5,276 |
| 3, Base 0.6 | 0.54 / 0.54 | 0.59 | 0.63 | 0.65, Exec 0.68 | 0.57 -> 0.60 -> 0.62 -> 0.61 on 6,548 |

A floor under 1 lets the stages work and each adds 0.03 - 0.05, on unread days too; it does not reach 1. A higher floor leaves a handful of orders that do not repeat.

## 3. RSI, PSAR, ADX with thin settings
PSAR (18 settings), RSI (15) and ADX (12) on 1 / 3 / 5 / 15 minutes, with and against, TP 0.1 - 1.2 %, SL 0.12 - 1.5 %, trails 0.1 - 3 %: pooled each equals random entries in every cell (trail 0.5 % 0.61, 1 % 0.81, 2 % 0.91,
3 % 0.93). No target under 0.8 % and no trail under 1 % is above 1 in all months. Best against random: **RSI against its direction, short** (RSI 7, 30 / 70, 1 minute, trail 3 % from 1: 0.97 1.07 1.03 1.03 1.09 1.02 on
22,428 orders, random 0.94 1.00 1.01 0.95 1.09 0.92).

## 4. Limit orders
Entry resting 0 - 0.8 % better for 5 minutes, filled only when traded through, target maker, stop taker: PF 0.16 - 0.73, 0 of 3,638 cells over 1 in both months; the 50 best of month one 0.91 read 0.72 in month two. Resting 1 - 8 % away
to catch wicks: 0 of 378 cells over 1 in all eight months, the deeper the worse (1 % 0.71, 8 % 0.26). It fills when the price runs on. Not built.

## 5. Micro group (`micro` of a frame, `hour_book.MICRO`)
17 patterns: engulf, inside, run, pin, burst, sweep and RSI 3 / 7 / 7 / 14, PSAR 1 / 5 %, ADX 5 / 14, each with and against, both directions, only where the coin moves (15-candle range over 0.2 %) and trades (over 2,000 a candle). Own
trail (from 1, from 3 at half the distance) and hold, judged only among themselves. Stops 2 and 3 % run (0.5 % read 0.80 - 0.85, 1 % 0.90 - 0.94, 2 % 0.90 - 0.99, 3 % 0.90 - 1.00).

| chain (symbol 300 >= 2, then weak windows) | 60-90 days back, unread | 30-60 | newest 30 |
|---|---|---|---|
| no stage | 0.89 | 0.94 | 0.97 |
| Base | 0.91 | 1.07 on 3,909 | 1.10 on 6,242 |
| Main (Set last 5 under 1) | 0.90 | 1.22 on 2,166 | 1.17 on 3,241 |
| Real (symbol + side last 10 under 1) | 0.96 (2 and 3 % only: 0.77 on 703) | 1.51 on 825 | 1.58 on 1,367 |
| the same behind "all micro orders, last 1,000, PF >= 1" | **0 orders** | 2.57 on 153 | 1.86 on 208 |

The chain was chosen on the two newest months. The gate was chosen on all three. On x02 the two gated chains run (the two without the gate were taken off after section 9). **Not proven; not for real money.**

Read once more on January 2026 (330 - 300 days back, unread; base universe 0.90): the two chains without the gate 1.39 on 622 and 1.33 on 722 positions (0.73 and 0.89 without the three best coins), the gate nearly shut (11 and 15 orders).
So three of four months are over 1, and a few coins carry it.

## 6. Timeframe combinations
Trend (close against EMA 20) and RSI of completed 5 / 15 / 60 / 240 minute candles as a filter of 1-minute entries. "15 minutes with, 240 minutes against": long / short 0.86 / 0.96 -> 0.96 / 1.10 on 28 coins and 0.93 / 1.10 on 73 others,
random entries the same (so it is the market, not the pattern). **Three earlier months: 0.86 / 0.81 against 0.92 / 0.85 without: it turns round.** Not added.

## 7. Latency
An entry of the 1-minute book came 21 s after its candle: 100 coins were asked six at a time, each request on a new connection, 0.5 s between batches. Now all at once over at most 16 open connections: **15.7 s -> 1.9 s**
(the venue's limit is 500 in 10 s); pages of history stay paced. The candle is taken 2 s after its end instead of 4 (100 of 100 candles unchanged from 0.3 s on, one minute read).

## 8. Checks
`hour-sets.micro-patterns-trail-on-their-own-and-high-steps-get-short-stops` (a second reading of all 17 patterns, 0 differ, 0 missing), `hour-sets.the-demo-reads-the-real-markets-candles` (a local server: one connection, reopened when closed), mutants `hour sets: micro ...`,
`... stop ceiling ...`, `... RSI ...`, `... PSAR ...`, `... newest candles ...`, `... opens a connection`.

## 9. Timeframe combinations as Sets of their own, windows, Pause and Next, higher targets (later the same night)
21 combinations (1; 1+5; 2+15; 1+5+15; 1+5+15+30; 1+15+60; 5+15; 5+30+60; 1+60+240, each with and against; four mixed) x 6 signals x 5 exits (trail 2 / 3 %, target 3 / 5 / 8 %) x both directions, every one a Set of its own. Ten separate 30-day months: four
choose (newest two of each year), six are read once. Chains of up to three stages over eleven scopes, also with Pause 5 / 12 and Next 2 / 4. PF per position:

| exits | no stage, 6 unread months | best chain of the four choosing months | the same on the 6 unread months | positive hours |
|---|---|---|---|---|
| trail 2 / 3 % | 0.83 - 0.92 | 0.97 / 0.96 / 1.02 / 0.96 | 0.90 / 0.82 / 0.79 / 0.85 / 1.01 / 0.88 | 30 - 36 % |
| target 5 / 8 % | 0.93 - 0.97 | 1.03 / 1.06 / 1.02 / 0.98 | 1.13 / 0.84 / 0.94 / 0.78 / 1.00 / 0.97 | 48 - 57 % |
| x02's chain of section 5 on these Sets, no gate | | 0.93 / 1.03 / 0.86 / 0.92 | 0.86 / 0.85 / 0.92 / 0.90 / 0.87 / 0.82 | 38 - 42 % |
| the same behind the gate | | 1.08 / 1.10 / 1.04 / 0.97 | 0.87 / 0.85 / 1.04 / 0.77 / 0.93 / 0.90 | 37 - 45 % |

**No combination, window, Pause or Next holds a PF over 1 on unread months, so none is added.** Fixed targets of 5 - 8 % come closest. The higher steps that do hold are those of the 30-minute and hourly books.

## 10. Live against replay
First hours of x02 (42 entries): the 1-minute book opened 22 s after its candle, on average 0.019 % worse than its close; the 30-minute book 0.10 % better. Three changes:
- **An entry never runs after its price** (`HourLive.too_late`): worse than the candle's close by more than half the target, the order waits in its entry window. Entered a minute late, every second coin, 30 days, targets 0.22 - 3.12 %: with this limit the PF is within
  -0.009 / +0.023 of the replay's in all twelve cells, 1 - 20 % fewer orders.
- Latency 15.7 s -> 1.9 s for the candles (section 7).
- **Defect:** a side whose position is too large refuses every change of its leverage (101201). It was asked every 12 s; the 20th answer banned the leverage path of the account for 400 s. Such a symbol rests 30 minutes now (`LEVERAGE_REST_S`).
`scripts/hour_live_diff.py` replays each book in a process of its own; `--tf 1` reads one book.
