# Parallel paths, config scope and five-minute candles of the volume-shock Sets (2026-12-25)

Owner: "niedrigste timeframes ... 120 symbolen", "Last N Pause und Next lanes und stages komplett testen ... zusätzlich parallel", "Strategy Axis ... auch an anderen stage positionen",
"Block zusätzlich an anderen stages ... block counts auto evals", "config scope". Market data and paper replays only, costs 0.12 % per order (round trip, slippage allowance included).

## 1. The hourly reference does not generalise by itself

The stable reference (80 coins, PF 2.70 without adds, 18,560 Exec orders) was replayed on 102 coins that no study had read, two years each:

| | orders | PF | without 2025-10-10 and 2026-02-06 |
|---|---|---|---|
| shipped lanes (30 / 15 / 15, weak, per Set), the 80 coins | 18,560 | 2.70 | 1.41 |
| the same on 102 unseen coins | 16,516 | **0.88** | 0.82 |
| both groups as one universe of 182 | 44,202 | 1.50 | 1.01 |

414 + 110 of the 683 net units of the reference are those two crash days. The reference stays the regression anchor of the code (`hour_sim.py --check` gives it to the order); it is not
evidence for other coins.

## 2. Config scope: windows over a direction instead of over one Set

A stage of a path may judge by the results of another scope (`by`): symbol, symbol + direction, stop + direction, signal + direction, direction, all Sets. 505 chains, each on 15 random universes
of 120 out of the 182 coins: Base asks whether the direction's newest 10 - 30 results are **strong**, Main whether the newest 5 - 20 of all are **weak**, Real asks the Set (last 30 weak) or the symbol
(last 60 strong). 83 % of these chains have a median PF above 1 in the first 16 months without the crash days, 92 % in the newest 8 months. The rank inside the family does not carry over
(correlation -0.2), so no single member was picked: eight of them run side by side, each opening its own order.

40 other random universes of 120 coins, medians (10 % quantile):

| | orders | PF | first 16 months without the crash days | newest 8 months | net / drawdown | positive hours |
|---|---|---|---|---|---|---|
| shipped lanes | 22,821 | 1.52 (1.35) | 0.96 (0.85) | 1.28 (1.16) | 3.3 | 35 % |
| **eight paths** | **31,843** | **1.68 (1.35)** | **1.27 (1.14)** | **1.43 (1.18)** | **7.3** | **36 %** |

Of the 240 universe x period cells 85 % are above 1 (shipped lanes 95 %, on the strength of the crash days in the pooled windows): single periods below 1 do happen.

The engine itself on the 120 coins of the demo account (`hour_sim.py`): 26,848 orders PF 1.83 -> 39,126 orders PF 2.14 (2.24 by volume), positive hours 48.8 -> 50.0 %, positive days 42.6 -> 45.6 %; with
the Block add 1.92 -> 2.33. By volume the six periods read 2.34 1.34 3.82 2.45 2.90 1.15 against 1.14 1.45 2.19 2.71 1.60 1.11: one lower, one lower in the middle, four higher. 79 of the 120 coins belong to
the old group, so this row is partly in-sample; the table above is the evidence.

## 3. Five-minute candles

The same rule on 1 / 3 / 5 / 15 / 30 minutes, exits walked on one-minute candles, 120 coins. 100 days were used to choose, 40 older days were loaded afterwards and read once with the choice frozen.

- Distances under 2 % and TP steps 1 - 12 stay below 1 on every frame (steps 1 - 4: 0.40 - 0.48; steps 1 - 3 still 0.61 - 0.99 at no cost at all). They have no edge to select.
- 15 and 30 minutes change sign between months (Exec 0.98 - 1.19), trading against the shock too (5 minutes: 1.12 with months at 0.76). Not enabled.
- **5 minutes with the shock, trailing 2 / 3 / 5 / 8 %**: Exec 1.14 on 182,421 orders in 100 days. A window at the END of Exec (the newest 200 results of the direction weak) lifts it to 1.28 on 121,955,
  above 1 in 12 of 12 cells (three coin groups x four periods).
- With the choice frozen, over all 140 days: three paths side by side 1.21 / 1.15 / 1.17 per coin group; the seven 20-day periods, oldest first, group by group:
  0.59 1.74 0.76 1.26 1.32 1.02 1.55 / 0.82 1.21 0.84 1.43 1.07 1.21 1.25 / 0.64 1.22 0.71 1.79 1.37 1.17 1.27. Two of the three older periods are **below 1**. A small edge with losing months, not a stable high PF.
- **Older months, read after the choice was frozen** (200 days, ten 20-day periods, the three paths together; coin groups 1 / 2 / 3): 1.15 / 1.08 / 1.08 on 125,920 / 169,702 / 173,110 orders; periods oldest first
  1.04 0.96 0.96 0.91 1.84 0.75 1.25 1.33 0.98 1.54 / 1.02 1.23 1.24 0.62 1.21 0.83 1.47 1.08 1.22 1.25 / 0.85 0.98 1.49 0.60 1.16 0.71 1.74 1.33 1.20 1.25. 11 of 30 cells are below 1. Longer data lowers the figure
  (1.18 -> 1.10): for the demo, not evidence for real money.
- What it bears in costs (60 of the coins, 100 days): round trip 0.08 / 0.12 / 0.20 / 0.30 % reads PF 1.30 / 1.25 / 1.15 / 1.02. The live entry slippage decides whether anything is left.

## 4. Pause / Next, Axis at the end, Block at other stages

- Pause 0 - 8 x Next 1 - 8 at Base, Main and Real, and an Exec Axis (48 settings), on top of the eight paths, 15 random universes: 2 of 153 settings are better on early PF, late PF and net / drawdown in
  60 % of the universes: chance. The keys exist (`pause`, `next`, a fourth lane = End window); none is on for the hour. On five minutes the End window is on, one of its paths with Pause 50 / Next 50.
- Block rounds with the results of Base, Main, Real or Exec, seven groups, counts 3 - 40, every count fixed or judged by its own newest 30 raised results (Auto): 336 settings. On the 80 coins they read
  2.70 -> 3.14, on the unseen coins 0.88 -> 0.82. Over random universes the best (Main results, symbol + direction, count 5) reads 1.45 -> 1.52 with the drawdown at 1.7 times. Auto never helped.
  Implemented (`rounds`), **off**.
- The Block add (one more volume 1.5 stops in favour) stays on: adds PF 2.67 against 2.24 of the orders they follow.

## 5. Live equals replay

`hour_live_sim.py --tf 5`: the real trader over a stub venue on recorded candles. Two defects came out and are fixed: a position whose other order filled before it was cancelled took the quantity of a second
part, which was then read as a close by hand and rested the symbol for four hours; and the simulator counted a bundle's orders without their volumes.

A third defect came out with 40 coins: `replace_sl` did not save the number of the new stop order. A process that stopped right after a trailing stop moved came back with the old number, read the fill of the new order as a close
by hand and rested the coin (37 of 358 positions missing on 4 coins). It saves at once now; check `hour-sets.a-moved-stop-survives-a-crash`. After the fixes, 4 coins x 400 candles, a restart in the middle: 356 of 358
replay positions, none too many; the 2 missing are closed on the last candle; 13 fills differ, by at most 0.11 % of the price (the venue stop is kept a little away from the price, the engine closes itself). The run with 40 coins and pooled windows was made before this
fix (357 compared, 14 only live, 2 only in the replay, PF 0.290 against 0.291 on 33 hours, a losing stretch).
