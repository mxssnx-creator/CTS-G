# Low TP steps: one month minute by minute, RSI / PSAR combinations, a restart in seconds (2026-12-26)

Owner: "für lower TP steps, trade sim auf Basis 1 Monat wie live progress, 1min cycles", "funktionsfähig und erfolgreich machen", "RSI + PSAR Kombinationen und auch nur PSAR". Demo x02 only, x01 stays stopped.

## 1. One month of x02's 1-minute book

The engine's own `HourBook`, x02's settings, x02's coins of the recorded set, 43,200 one-minute steps after 21 days of history, one position per coin, direction, entry, stop and target, cost 0.12 %.
Not in it: slippage and delay of live orders. Page: `reports/low_steps_month_20261226.html`.

| traded | orders of all Sets | entries | PF |
|---|---|---|---|
| step 1 | 2,801 | 1,302 | 0.35 |
| step 2 | 12,991 | 4,541 | 0.47 |
| step 3 | 29,772 | 8,044 | 0.61 |
| step 4 | 42,820 | 10,310 | 0.68 |
| step 5 | 49,753 | 11,661 | 0.72 |
| micro | 697 | 268 | 0.96 (paper 0.99 on 570,880; without the best coin 0.81) |
| climax 3 / 4 / 5 | 16 / 13 / 13 | the same | 0.79 / 0.60 / 0.76 |

x02 ran a loose gate for the steps (the Set's last 50 at 1.5, then the last 10 weak), put there to see steps 1 - 5 live. It let 72,381 positions through at PF 0.65.
**No gate repairs them:** ten scopes x five windows (30 - 5,000) x five bounds, and pairs of them; best single window 0.83, best pair chosen on 25 days 0.92, on the 15 days after it 0.30.

**Changed on x02:** steps gate `exit+side` last 6,000 at 1.2, `step+side` last 3,000 at 1.2, the Set's last 50 at 1.2. Every step is still judged on paper every minute. The same month: 15 step entries;
the whole book 576 positions, PF 0.82, -132 % points instead of -10,845, drawdown 192 instead of 10,865. Fewer losses, **not** a profit. The repo's overlay already had a gate of this kind.

## 2. RSI, PSAR, ADX and turnover

120 / 112 coins, two separate years of single months, 27 triggers (PSAR flips of three speeds, RSI 3 / 7 / 14 back from 20 / 30, on 1, 5 and 15 minutes), 15 conditions and every pair of them (PSAR of the same series, of 15 and
60 minutes, a slow PSAR, RSI side and extremes, ADX, turnover), with and against, steps 1 - 5 and 8 with stops of 2 / 4 / 8 / 16 targets, trails 1 / 2 / 3 / 5 %.

- Steps 1 - 8: **0 of 4,980 cells over 1 in all three periods** for any target exit; with wide stops 0 of 3,106. Medians 0.34 / 0.50 / 0.60 / 0.67 / 0.71 / 0.77 (steps 1, 2, 3, 4, 5, 8, stop 2 targets).
- PSAR alone does not beat the median of its exits. Trails 3 / 5 % reach a median of 0.90, 12 and 16 of 3,106 over 1 in all three periods, which is what chance gives.
- The one connected lead: RSI14 (5 minutes) back from under 20 with the hourly PSAR in its direction on low turnover, 1.01 - 1.17 on 940 orders in the newest year, **0.41 - 0.54 in the year before**. The deeper the RSI
  extreme the better, and PSAR in its direction helps (RSI14 back from 12, step 5: 0.93 and 1.09), against 0.2 - 0.5 of random entries of the same coin and day. Better than random, not over the cost: not added.

## 3. A restart goes on from the kept book

The container restarted twice within the hour, and each time the 1-minute book replayed 14 days for 10 - 15 minutes with no entry. `HourLive` now keeps the finished book on disk every 15 minutes, never beside
the orders of a new candle, and a start with the same settings, the same rules and less than 1,000 missed candles goes on from it (`_keep`, `_restore`; write 0.3 s, read 0.3 s for the 55 MB of the 1-minute book).
Orders and lanes are those of a book that never stopped. Check `hour-sets.a-restart-goes-on-from-the-kept-book`, two mutants.

## 4. Speed

`signal_sources.last_states` built the whole series of an extra source for its newest two values; the window sums of older bars are not taken any more (66,744 comparisons on live candles equal, check
`hour-sets.the-newest-signals-are-read-without-the-older-ones`). The hour book, 1,290 hours of 100 coins: 20.0 s -> 12.5 s. At a start the shorter books no longer wait for the hour's two years.
