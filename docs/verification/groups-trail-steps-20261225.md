# Independent groups, Signal ranges, trailing, Pause / Next and the lowest TP steps (2026-12-25)

Market data and paper replays only. Cost 0.12 % per order. Hourly results: 196 coins, two years, medians over random universes of 120 coins; "crash days" are 2025-10-10 and 2026-02-06. Many settings were compared on the
same two years, so every figure here is partly a selection; nothing in it promises a live PF above 1.

## 1. Lowest TP steps, minute by minute

Direction, Move, Active, Break, RSI and Turn, each short / medium / long, turnover above its mean, with and against the signal. Target = step x 0.1 % plus the cost. 120 coins, the newest three weeks, windows from the three weeks before:

| step, stop | wins needed / reached | PF without cost | PF | Main | Real | Exec | with Block rounds |
|---|---|---|---|---|---|---|---|
| 1, x1 | 78 % / 48 % | 0.83 | 0.25 | 0.26 | 0.09 | 0.08 | 0.25 |
| 1, x8 | 95 % / 85 % | 0.77 | 0.33 | 0.33 | 0.34 | 0.35 | 0.32 |
| 2, x4 | 88 % / 76 % | 0.84 | 0.48 | 0.49 | 0.51 | 0.51 | 0.48 |
| 3, x4 | 86 % / 76 % | 0.89 | 0.58 | 0.58 | 0.58 | 0.60 | 0.58 |
| 5, x4 | 84 % / 74 % | 0.92 | 0.70 | 0.67 | 0.69 | 0.71 | 0.69 |
| 8, x4 | 83 % / 69 % | 0.94 | 0.77 | 0.75 | 0.77 | 0.78 | 0.77 |

- Steps 1 - 8 lose even at no cost, so no window has a winning stretch that lasts. Block raises volume, it does not change the sign.
- Positive hours of these orders: 0 - 37 %.
- Best cell per step (indication x range x turnover x direction x stop) chosen on 40 older days, read on 40 newer (40 coins): steps 1 - 5 none above 1 to choose; steps 8 / 12 / 18 / 25 / 35 chosen at 1.11 - 1.37 read
  0.86 / 0.90 / 1.03 / 0.79 / 1.02; the ten best together 0.81 - 0.91. No range or source holds.
- Stage chains with strict gates, steps 1 - 18, 9.5 million Base orders in 40 days: 0.51 - 0.91. Pause 2 - 200 x Next 1 - 50 at Base, Main, Real and an End window: 0.78 - 0.84 against 0.81 without.
- 5-minute candles, steps 1 - 50: best chain 1.00. 30-minute candles in the engine (120 coins, 120 days): Exec 1.07 on 59,978 volumes; step 12 0.85, 18 1.10, 25 1.29, 35 0.92, 50 1.11; steps 1 - 6 never pass.

Shipped on the demo: every step always evaluated (1-minute steps 1 - 18 x stop 1 / 2 / 4, 30-minute steps 1 - 50), opening only on its own proof. In the engine the 1-minute book opened no order in 40 days on 30 coins.

## 2. Signal sources and ranges

Each source and range through the eight live paths in its own group, 15 random universes, the two years apart. Trend sources, Exec PF (without crash days), short / medium / long:

| | short | medium | long |
|---|---|---|---|
| rsi-momentum | 1.52 | 1.50 | 1.56 |
| trend-eff | 1.19 | 1.10 | 1.36 |
| ema-trend | 1.06 | 1.11 | 1.44 |
| ema-cross | 1.02 | 1.20 | 1.44 |
| macd-cross | 0.95 (off) | 1.16 | 1.41 |
| act-breakout | 1.16 | 1.22 | 1.12 |
| donchian | 1.03 | 1.14 | 1.10 |
| conf-breakout | 1.06 | 1.14 | 1.06 |
| obv-trend | 1.04 | 1.08 | 1.11 |

Indications: move 1.11 - 1.19, active 1.16 - 1.32, channel 1.11 - 1.20, rsi 1.08 - 1.28, turn 1.07 - 1.24. Direction: short 0.95 - 1.02, long 0.71 - 0.93 (off), medium 1.23.
Reversal sources: 0.98 as a group on 55,555 orders; the five best alone 0.99 - 1.04. All off.

## 3. Trailing

Seventeen rules through the same paths. Against the earlier rule (follow at once at one distance), 24 fresh universes, how often better in PF / PF without crash days / positive hours / net per drawdown (volume-shock group):

| rule | PF | without crash days | positive hours | net / drawdown | the 120 demo coins: PF, orders, positive hours |
|---|---|---|---|---|---|
| earlier | | | | | 2.19, 37,723, 36.7 % |
| start 1, from 3 half | 6 | 8 | 24 | 8 | 2.35, 43,012, 46.7 % |
| from 3 half | 14 | 18 | 16 | 13 | 2.21, 39,139, 37.5 % |
| start 1 | 9 | 7 | 24 | 10 | 1.95, 42,391, 46.5 % |

(The table reads Base tapes; the engine itself on the demo coins gives 2.24 -> 1.86, 69,076 -> 78,734 volumes, 37.1 -> 46.5 % positive hours.) The owner accepted the lower PF for the orders and the hours.
On 5-minute candles (30 coins, 40 days) the same rule reads 1.35 -> 1.25: not used there.

## 4. Pause / Next beside the eight paths

24 pairs at Base, Main, Real and a new End window (the direction's last 30 strong), on each of the eight paths; ranked in year 1, read in year 2, then on 18 fresh universes per group:

| | orders | PF | without crash days | positive hours |
|---|---|---|---|---|
| shock: eight paths / five new alone / together | 33,629 / 12,224 / 34,354 | 1.64 / 1.77 / 1.65 | 1.33 / 1.45 / 1.37 | 45.5 / 47.6 / 45.5 % |
| indications | 52,467 / 23,488 / 54,262 | 1.54 / 1.53 / 1.51 | 1.17 / 1.36 / 1.20 | 45.2 / 47.1 / 45.2 % |
| trend sources | 57,122 / 24,950 / 58,696 | 1.43 / 1.36 / 1.41 | 1.11 / 1.18 / 1.14 | 45.3 / 47.0 / 45.4 % |

Read with it: one of six periods is below 1 in every group (0.63 - 0.75), and net per drawdown does not improve. 80 % positive hours are not reachable on these signals.
