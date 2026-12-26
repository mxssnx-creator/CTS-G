# Lowest TP steps with new information, holds and pauses per step and side (2026-12-25)

120 demo coins, 360 days of real 1-minute candles in 18 blocks of 20 days. Cost 0.12 % unless said otherwise. Nothing of this is in the engine.

**New information.** 48 features known at a candle's close: the coin's move against the market (beta x median coin) over 1 - 240 minutes, BTC's lead, breadth, turnover, close position in the candle, volatility, clock and
funding minute. Gradient-boosted trees trained on older blocks, read on the newest two. With clock and market level in it the model fits single days (30 - 240 minutes: no relation on new days). With the coin's own data only, the rank
relation is stable (correlation 0.08 at 3 minutes, 0.05 at 10, 0.03 at 30, both blocks): a coin that left the market comes back a little. Gross 0.01 - 0.04 % an order: under the cost.

**Best hold and pause per step and side**, 3,960 settings (11 steps x 3 stops x 5 holds x 4 pauses x 3 thresholds x 2 sides), chosen on 80 older days, read on the newest 40 (PF / orders):

| step | long | short | no cost, long / short |
|---|---|---|---|
| 1 | 0.00 / 35,243 | 0.00 / 25,939 | 0.79 / 0.67 |
| 2 | 0.27 / 5,378 | 0.24 / 3,076 | 0.89 / 0.76 |
| 4 | 0.60 / 5,564 | 0.56 / 3,238 | 0.99 / 0.92 |
| 8 | 0.81 / 5,388 | 0.77 / 617 | 1.02 / 1.17 |
| 12 | 0.86 / 5,026 | 0.73 / 314 | 1.01 / 0.85 |
| 18 | 0.74 / 877 | 0.97 / 316 | 0.82 / 1.07 |
| 30 | 0.87 / 1,382 | 1.02 / 601 | 0.94 / 1.14 |
| 50 | 1.26 / 303 | 1.09 / 275 | 1.38 / 1.14 |
| 80 | 1.15 / 271 | 1.20 / 251 | 1.20 / 1.25 |

The ranking of the settings is the same in both periods (0.96), so this is not bad luck. A pause of 30 minutes after a win and 240 after a loss was chosen for nearly every step; a stop of twice the target for steps 2 - 12.
A candle that touches stop and target counts as the stop, which understates steps 1 - 3.

**Limit orders** at entry and target (0.04 % when the target fills, filled only when traded through; one block, 192 cells): steps 1 - 2 at most 0.41, step 4 0.58, step 8 0.70, step 18 0.83.

**A find that did not survive its control.** "Moved 3 % against the market in one minute on 5 x turnover, then long, target 5 %, stop 2.5 %": PF 1.27 / 408 orders in the older and 1.28 / 684 in the newer half year, 15 of 18 blocks over 1.
Random long entries on the same coins and days: 1.22 and 1.28. The coins are today's list, so looking back a long on them wins by itself. **Rule: a new indication is compared with random entries of the same coin, side, stop and hold
before it is called one.**

**The same control on the hourly Sets that run on x02** (Exec orders by volume, eight paths, 120 coins; walker equal to the replay on 4,000 of 4,000 orders in each group):

| group | side | newest year: signal / random hour | older year: signal / random hour |
|---|---|---|---|
| shock | long | 2.13 / 0.95 | 0.91 / 0.89 |
| shock | short | 1.61 / 1.21 | 3.09 / 1.24 |
| indications | long | 1.42 / 0.91 | 0.74 / 0.86 |
| indications | short | 1.41 / 1.29 | 4.41 / 1.28 |

Better than random in seven of eight cells. Longs of the older year are under 1, and against random hours of the ten days after the signal the newest shorts are level (shock 1.58, indications 1.29).

**Demo account's order limit.** 110206 refused stops because every position kept a stop and a target 50 - 100 % away; another system on the same account holds 44 - 54 orders. A trailing position now keeps its stop only; the target
is left to the engine. While the venue is full nothing opens (`venueOrderLimit`, `notMirrored`), instead of opening and closing at once. Real trader over recorded candles after the change: 222 of 222 positions as in the replay
(that window itself: PF 0.32, 20 coins, the newest three weeks).
