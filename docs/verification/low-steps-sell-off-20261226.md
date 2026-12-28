# TP steps 1 - 5: buying a sell-off (2026-12-26)

Owner: "check history, adjust configs and vals for TP step 1-3, make it work". Demo x02 only. 1-minute candles, cost 0.12 %, stop before target in one candle, one position per coin and step.

**History.** Live, hour Sets of the 1-minute book: steps 3, 4 and 5 closed 1, 2 and 1 orders, all at the target; steps 1 and 2 none; steps 8 - 18 44 orders, 10 to 18 under PF 1. On paper every earlier rule stays under 1 at steps 1 - 3
(`low-steps-new-information-20261225.md`, `micro-thin-timeframes-20261225.md`). An entry without any information reads 0.38 / 0.54 / 0.62 / 0.67 / 0.71 at steps 1 - 5: the cost has to be earned by the entry.

**Search.** 120 coins, twelve 30-day months: moves of 2 - 12 % (60 minutes: 5 - 30 %) over 1 - 60 minutes, turnover 0 / 5 / 20 times, with or against, with or without a turning candle, three steps, stops of 2 - 16 targets: 7,090 cells, none over 1 in both half years.
One family stood out, and was refined on the year and read on the year before (112 coins, not used for the search): **long, when the price fell and the first rising candle comes on 30 times the mean turnover.**

Fall >= 3 % over any of 10 / 15 / 30 / 60 minutes, turnover >= 30 x the mean of 240 minutes, stop 16 targets, held 240 minutes at most. PF search year / year before, 512 signals together:

| step | at the close | 0.05 % worse | 0.10 % worse | one minute late | wins |
|---|---|---|---|---|---|
| 1 | 0.53 / 0.76 | 0.42 / 0.49 | 0.40 / 0.28 | 0.43 / 0.42 | 95 % |
| 2 | 0.87 / 0.52 | 0.76 / 0.52 | 0.63 / 0.52 | 0.68 / 1.13 | 94 % |
| 3 | 1.08 / 1.55 | 1.04 / 1.15 | 0.98 / 0.90 | 1.01 / 1.60 | 93 % |
| 4 | 1.27 / 1.11 | 1.16 / 1.11 | 1.10 / 1.10 | 1.11 / 1.73 | 92 % |
| 5 | 1.40 / 1.35 | 1.36 / 1.12 | 1.19 / 1.11 | 1.28 / 1.09 | 91 % |

A stop of 4 or 8 targets is worse (step 3: 0.80 / 0.68 and 0.97 / 0.79). Shorts after a rise do not show it.

**Limits.** 188 days with a signal in two years; PF of step 3 on both years 1.16, resampled by days 0.77 - 1.95 (5 - 95 %); one day has 57 of 512 signals. Several 30-day months are under 1. Wins are small and the stop is large (6.7 % at step 3): 93 % wins, and one stop
costs about 23 wins. The definition was chosen on the search year; the coins are today's list. No edge at steps 1 and 2.

**Stages.** The signal is too rare for long windows. Last 3 of the same step at PF >= 1: 1.20 / 1.21 on 870 / 238 orders (steps 3 - 5 together), no window 1.26 / 1.30 on 1,085 / 334. Base has to judge, so this one window is the chain; it costs a little and lifts nothing.

**Built.** `climax` {"steps", "trade", "ratio", "fall", "volume"} on a frame, group "climax" with lanes of its own, on in x02's 1-minute book: steps 1 - 5 judged, 3 - 5 traded. Its stop is not bound by `slMaxByStep` (that ceiling is for the turnover Sets).
Engine against the measurement on 24 coins x 30 days: 100 of 100 orders the same in time and result. Check `hour-sets.a-sell-off-is-bought-on-its-first-rising-candle`, four mutants. Desk: fields in each shorter frame. Revert: take `climax` out of the frame.
