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
