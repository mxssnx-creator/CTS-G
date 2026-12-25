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
