# Candidates from the other CTS projects, checked on fresh data (2026-12-24)

Data: 20 liquid USDT perpetuals, 480 h of 1-minute candles up to 2026-12-24 14:00 UTC (public BingX klines), first and last 10 days read
separately. One position per symbol and configuration, exits on each minute's high / low with the stop first, PositionCost 0.12 %. These are raw
signal results before Base; they are paper figures, not executions.

## CTS-K-N range bands (15m continuation, RSI-50 veto, recorded there as "PF 1.23, best family")

6 profiles x 6 TP / SL pairs = 36 cells. **First half: every cell is below 1 (0.602 .. 0.868). Second half: 0.822 .. 1.169.** At CTS-K-N's own cost
of 0.08 % the first half still reads 0.674 .. 0.913. No cell holds in both halves: not added.

## CTS-C default book (1,451 source x range x TP x SL pairs, screened there on 60 days)

Signals from CTS-C's own `portedStates`. **All pairs pooled: PF 1.008 on 27,562 orders in the first half, 0.893 on 22,162 in the second.** Of the 45
pairs with at least 50 orders in each half, 14 are above 1 in the first and 6 of those also in the second. All six are one signal, the reversed 48-bar
breakout (`low-range-48-breakout-move-reverse`, Wide, TP 3.1 % / SL 5.1 - 6.1 % with costs): 1.50 / 1.20 on 78 / 70 orders at its best stop. That is one
idea with 148 orders, picked out of 1,451: a lead to measure forward, not evidence. Not added.
