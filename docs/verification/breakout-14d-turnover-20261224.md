# 14-day breakout with high turnover (R3): long-history check, 2026-12-24

Rule frozen before the confirming data was read. A candle closes above the highest high (long) or below the lowest low (short) of the
prior 14 days, and its turnover is over 3 x its 7-day mean. TP 8 %, stop 3.2 %, hold 5 days, one position per symbol and side, stop first
within a candle, 0.12 % cost per order. **Funding is not deducted.** This is signal research on candles, not a trade simulation: no stages, no
execution. It reads years of history, unlike a trade sim (at most 3 days by the standing rule), because the signal is rare.

| Data | PF / orders |
|---|---|
| 16 coins, hourly, 2 years (the rule was found here) | 1.38 / 894 |
| 16 coins, 4 h candles, older years | 1.28 / 400 |
| 60 other coins, hourly, 2 years | 1.17 / 1,582 |

60 other coins, resampled in two-week blocks: 5 % quantile 0.84, share of samples above 1: 77 %. 9 of 24 blocks of 30 days are above 1; last 100 days 0.82
on 188 orders; long 0.90, short 1.49; with 0.22 % cost 1.13. Drawdown on daily blocks 277 points (sum of order results). An earlier
reading of 142 used blocks of 1,440 candles (60 days on hourly data) and was too low; the "last 100 d" and quarter figures of that reading
were equally coarse.

Sibling rules frozen at the same time, 60 other coins: no turnover filter 1.13 / 6,771; candle over 2 x its volatility 1.15 / 4,711; TP 5 % / stop 5 % / 3 days
1.05 / 7,232 and 1.10 / 4,873. In the older years the first of them read below 1 (0.96 / 1,155).

## End last N on R3 (floor 1.1, orders closed before the entry, pooled over all coins per side)

| N | 60 coins | 16 coins, 2 years | 16 coins, older years |
|---|---|---|---|
| none | 1.17 / 1,582 | 1.38 / 894 | 1.28 / 400 |
| 5 | 1.33 / 825 | 1.28 / 381 | 1.02 / 197 |
| 10 | 1.36 / 637 | 1.58 / 396 | 1.00 / 193 |
| 15 | 1.55 / 662 | 1.50 / 436 | 0.95 / 221 |
| 20 | 1.40 / 627 | 1.28 / 458 | 0.88 / 239 |
| 25 | 1.34 / 632 | 1.36 / 470 | 1.01 / 262 |
| 30 | 1.40 / 590 | 1.43 / 498 | 0.90 / 258 |
| 50 | 1.34 / 583 | 1.27 / 567 | 1.01 / 280 |
| 100 | 1.25 / 622 | 1.26 / 667 | 1.08 / 339 |

Every N is better on the 60 coins and every N is worse in the older years: no window holds on all three. Judged per coin and side, the gate changes nothing on
the 60 coins (1.17 .. 1.22).

Status: best candidate so far, positive on all three data sets but lumpy. Not in the engine and in no default yet.
