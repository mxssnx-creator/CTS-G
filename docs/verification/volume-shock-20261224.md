# Volume-shock Sets: the stable reference (2026-12-24)

The owner marked this result as correct and good and asked to keep it as the stable state for later work.

**Rule** (`server/pulse/hour_book.py`). Signal: an hourly candle whose turnover is more than 5x / 8x its own 7-day mean closes out of a channel (24-720 h), out of a Bollinger band
(20-200 h, 2.5 / 3 sd) or after a move of 2-5 sd over 1-24 h; the trade follows it. Stop 3 / 5 / 8 / 12 % trailing from the entry, moved once per completed candle; time exit after
240 / 480 / 720 / 720 h. 26 signals x 2 multiples x 4 stops x 2 directions = 416 Sets, each on one tape over all symbols.

**Stages.** Every stage has its own Set per Base Set and judges that Set's closed orders only: Base last 30, Main last 15, Real last 15, each asking for a **weak** window (PF under 1).
On these signals an order after a weak stretch pays more than one after a strong stretch; asking for a strong window lowered the delivered PF at every stage (1.32 -> 1.08 -> 0.94 -> 0.77).

**Reference run** (80 BingX perpetuals, hourly candles 2024-12-05 .. 2026-12-24, cost 0.12 % per order, one unit per order, no funding, no extra slippage):

| Stage | Sets with orders | Orders | Delivered PF |
|---|---|---|---|
| Base (every order) | 416 | 141,802 | 1.415 |
| Main | 402 | 65,842 | 1.614 |
| Real | 321 | 35,048 | 1.823 |
| Exec | 257 | 18,533 | **2.269** |

Executed orders: each entry counted once PF 1.84 on 3,236 entries; six equal periods 1.26 / 1.49 / 3.69 / 3.36 / 2.34 / 1.01; positive hours 49.6 %, positive days 44.9 %, winning orders 45.5 %;
net +508 units, largest drawdown of the whole stack 65 units, at most 1,144 orders open at once.

**Reproduce:** `python3 scripts/hour_sim.py --data DIR --check docs/verification/volume-shock-reference.json` (symbols, hours and a hash of the data are in the file). Checks: `hour-sets.*`.

**Limits, to be read with the figures**
- The stage windows were chosen on this period. On unread 4 h candles of 2022-2024 (20 coins) the signal family held (PF 1.53 on 15,044 orders) and so did Base (1.80 on 2,093); Main
  and Real read 1.03 on 392 and 1.09 on 47: too few to confirm them.
- The newest period (about 3.5 months, the most orders) is at break-even: 1.01.
- One crash week (October 2025) carries about half of the net. The symbols are those listed today.
- 1,144 open orders need far more margin and far more venue orders than a small account has.
- Costs of 0.25 % and 0.5 % stop slippage lower the family's PF (every order, above 5x) from 1.57 to 1.18.

**Outer target.** Live needs a target order on the venue. With +100 % long / 50 % short the same run reads 2.70 on 18,560 orders; the whole gain sits in the crash period (3.69 -> 5.67), so the
reference stays the run without it (`{"target": false}`).

**For later changes:** a change to these Sets ships only when PF, order count and the share of positive hours are each at least as good as this table, on every period.

## Read on 2026-12-25: small targets, limit entries, low TP steps

**Small targets on the same Sets** (same 80 coins, two years, target = figure + cost). A near target raises the share of winning orders to about 80 % and turns the result into a loss,
because the few large moves that pay for the many small stops are cut:

| Target | Exec PF | Orders | Winning orders | Hours with closes positive | Net (units) |
|---|---|---|---|---|---|
| none (reference) | **2.27** | 18,533 | 45.5 % | 38.2 % | **+508** |
| 5 % | 1.06 | 18,886 | 49.5 % | 36.1 % | +24 |
| 1.8 % | 0.78 | 23,460 | 65.7 % | 45.6 % | -80 |
| 1.0 % | 0.64 | 26,849 | 73.2 % | 53.4 % | -113 |
| 0.8 % | 0.61 | 30,309 | 77.8 % | 58.3 % | -119 |
| 0.4 % | 0.40 | 38,585 | 80.9 % | 65.3 % | -185 |

(Hours counted by the closes inside them; the reference's 49.6 % marks every open order each hour.) A high hourly success share and a PF above 1 exclude each other here: no target is set.

**Limit entries on the same Sets** (maker 0.02 % in, taker 0.05 % + 0.02 % slippage out; filled only when a later candle trades through the price; the fill candle's whole adverse extreme counts):
at the close for 1 h PF 2.15 / 18,558; 0.25 % away for 2 h 2.04 / 15,900; 0.5 % for 3 h 2.11 / 13,665; 0.5 % for 24 h 2.04 / 14,828; 1 % for 6 h 1.89 / 9,883; 2 % for 12 h 1.58 / 6,855
(3 / 10 / 16 / 7 / 25 / 39 % of the orders never filled). Newest period 0.97 / 1.01 / 1.10 / 1.08 / 1.17 / 1.50. Lower PF or fewer orders overall, so market entries stay.

**Low TP steps** (18 coins, 97 days of 1m candles; chosen on the first 66 days, read on the middle 21 and the last 10; 354 signals on 1 / 3 / 5 / 15 min candles; target = step x 0.1 % + cost):
- Every order, market entry: step 1 PF 0.22-0.35, 2 0.36-0.51, 3 0.45-0.60, 4 0.52-0.66, 6 0.61-0.72, 8 0.67-0.75, 12 0.74-0.79, 18 0.80-0.82. The best 50 configurations of the first period
  read 0.36 / 0.53 / 0.60 / 0.64 / 0.74 / 0.75 / 0.79 / 0.85 on the last ten days.
- Limit entries lift every step by about 0.05-0.15 (step 1 up to 0.45, step 4 0.80, step 18 0.89), none above 1; of the configurations above 1.1 in both earlier periods, those with more than 100
  orders read 0.82-0.96 on the last ten days.
- Stage lanes: 90 Base lanes (last 3 / 5 / 8 / 10 / 12 / 15 / 20 / 25 / 30 / 50, asking for at least 1.0-3.0, for less than 1.0 / 0.5, or relative to the Set's own PF) x 30 Main lanes, on every
  signal and step, market and limit entry. The best pair per step delivers 0.37-0.90 (market) and 0.54-0.94 (limit) on the period it was chosen on and 0.36-0.76 / 0.53-0.88 on the last ten days.
  No short or long window makes steps 1-18 profitable on these candles: the signals' gross move is under the cost, and a window can only choose among losing orders.

## Axis, Pause / Next, Relate, Block and DCA on the Exec orders (2026-12-25)

The 18,533 Exec orders of the reference, each arm against the same orders without it. Every window reads only orders closed before the entry. "Better" = PF at least as good in total and in each of the
six periods. All arms were read on the period they are ranked on: a best arm among hundreds is a selection, not a proof. Hours are hours with closes unless marked hourly.

| Family | Settings | Better in all periods | Best of these: PF / orders / net / drawdown | Without |
| --- | --- | --- | --- | --- |
| Axis / End: open only while the newest N closed orders of a group are weak or strong (6 groups, 13 N) | 234 | 1 | all orders, last 50 weak: 2.88 / 12,456 / 474 / 35 | 2.27 / 18,533 / 508 / 38 |
| Pause 1 - 8 after a loss or a win, per Set | 16 | 0 | (pause 8 after a loss 3.07 / 8,452, newest period 0.93) | |
| Relate: volume x2 while a group's window is weak | 234 | 5 | all orders, last 50: 2.51 / 18,533 / 982 / 72 | |
| Block rounds: volume steps after losing blocks | 96 | 17 | stop + side, blocks of 5, ratio 0.5, 3 levels: 2.41 / 18,533 / 1,288 / 93 | |
| DCA (add against the position at .25 - 3 stops, fills inside the candle) | 14 | 8 | none above 2.29 / 18,533 / 542 / 39: no difference that counts | |
| Block add (add with the trend, exit with the parent), hourly closes, each hour marked | 14 | 8 | one volume at 1.5 stops: **2.54** / 18,533 + 4,538 adds / 626 / 86; hours 49.7 % | 2.27 / 508 / 65; 49.6 % |

- No order-dropping gate meets the owner's rule (it loses a third of the orders). Pause after a loss lifts the total and makes the newest period worse.
- Relate and Block rounds raise the volume; net and drawdown grow together (drawdown x1.9 to x2.5 for PF +6 % to +11 %).
- The trend add is a plateau, not a single cell: 0.5, 1, 1.5 stops and the pyramids read 2.50 - 2.65 and lift every period. Its drawdown is x1.3 at net x1.23; days in profit 45.1 % -> 42.9 %.
  **Shipped on by default (owner, 2026-12-25)**, `hourSets.block` (`at` 1.5, `volume` 1; `false` = off), in the replay, the simulator and live; no stage reads an add.
- **Two ways to count it.** The table nets each add with the order it follows (2.54). Counted as orders of their own, as live opens and scores them, Exec with adds reads **2.33** against 2.27: 3,791 adds at
  PF 2.65 (an add whose candle closed beyond its own new stop is left out), net 508 -> 628, drawdown 65 -> 86, hours 49.6 -> 49.7 %, days 44.9 -> 43.6 %; periods 1.25 1.50 3.62 3.63 2.18 1.05 against
  1.26 1.49 3.69 3.36 2.34 1.01: better on three, lower on three. Counted this way it does NOT meet the rule "as good on every period"; it is on by the owner's instruction.

## The newest 2,700 hours (112 days)

5,256 Exec orders at PF **1.01**; as positions of equal size (1,842, one per symbol, side, hour and stop) **0.84**. In blocks of 450 hours, per order: 0.29, 0.50, 1.25, 2.33, 0.50, 1.65. The two-year figure
(2.27) rests on earlier periods; the recent state is break-even at best. This is the figure to weigh before real money.

## The live path against the replay

`scripts/hour_live_sim.py`, 80 symbols, the same 2,700 hours, one restart in the middle, before the Block add: 1,836 of 1,836 positions as in the replay, 32 of them apart by at most 0.21 % (the venue takes no
stop closer than 0.2 %), PF 0.852 against 0.852 per position, 1.023 by volume; at most 277 open, book = venue, every stop working, none lost by the restart.

## Common indicators and researched sources through the same stages (2026-12-25)

Hourly candles, 80 symbols, two years, the same stops, trail, holding times, stage lanes (30 / 15 / 15, weak window) and cost as the volume-shock Sets; each with the turnover filter (over 3 x the 7-day mean)
and without. RSI 7 / 14 / 28 (reversal 20 / 30, trend 70), parabolic SAR, Supertrend, Bollinger fade and squeeze, ADX, EMA cross, MACD, Fibonacci pullbacks 0.382 / 0.618, sweeps of the range, engulfing, pin,
wide candles, stochastic; relative strength across the symbols, market breadth, the lead of BTC. 256 cells of source x direction x filter, 4.5 M Base orders.

| Read | Stage Main PF / orders | Exec PF / orders |
| --- | --- | --- |
| Indicators, no turnover filter, everything | 0.98 / 2,010,968 | 0.97 / 1,033,503 |
| Indicators, with it, everything | 1.05 / 218,231 | 1.06 / 82,224 |
| 94 cells chosen by Main PF on the first year: first year | 1.22 / 559,272 | 1.18 / 240,230 |
| the same cells: second year | 1.01 / 546,602 | 0.98 / 276,252 |
| 17 cells with Main over 1 in all four half-years and 500 orders, frozen, then read once on 2022-24 (4 h candles, 16 coins) | 0.76 / 25,675 (5 of 17 over 1) | 0.62 / 10,852 |
| the 5 cells of relative strength, breadth and BTC frozen the same way, 2022-24 | 0.94 / 5,281 (2 of 5 over 1) | 0.88 / 1,376 |

- Picked by a good year, an indicator delivers nothing in the next one: **none is switched on.** The low PF is the sources' own, the stages do not change it.
- Two held on 2022-24 as well: RSI 28 over 70 long with the turnover filter (Main 1.55 / 1,297, older 1.36 / 362) and **breadth 24 h long** (nine of ten symbols higher than a day before, and the symbol's own
  turnover over 3 x: Main 1.30 / 4,040, all four half-years over 1, older 1.78 / 244). Both are the volume shock's own kind of move.
- Breadth next to the reference Sets, Exec: 2.27 / 18,533 -> 2.21 / 20,386 (net 508 -> 532, drawdown 65 -> 71, newest period 1.01 -> 0.99); with the filter at 5 x 2.25 / 19,262. More orders and net, lower PF, more
  drawdown, a newest period at 0.61 on its own: under the owner's rule it does not ship. It is the first candidate to read again on later data.
- Short after BTC fell three standard deviations in 4 h read Exec 2.49 / 2,065 on the two years, all half-years over 1, and 0.69 on 2022-24: a feature of one falling market.

## The demo account (x02), 2026-12-25

- Before the first signal the order path was run on the demo venue itself with four bundles of 1, 10, 12 and 25 Sets: opened at the decision price, stop and target on the venue within seconds, the stop moved,
  the process restarted with the positions open, closed by the rule; no error, nothing left behind.
- Found there: `targetNotional` is bounded at 500 and `volumeFactor` 0.05 stands for a hundredth, so 1000 gave 5 USDT a Set, mostly the venue's minimum order. x02 sizes by `sizePctOfBalance` 1.06 now: 50 USDT
  a Set, and a bundle has the volume of its Sets.
- An order with its stop and target takes the venue about 3 s. The fullest of 2,206 entry hours had 152 positions (four over 90): entries may open for 10 minutes after the hour instead of 5, the largest first.
- `scripts/hour_live_diff.py` holds every position of the running connection against the replay of the candles it kept.
