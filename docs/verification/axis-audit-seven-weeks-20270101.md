# Axis at stage Real, audit of the books, trade sim over seven weeks (2027-01-01)

Owner: "audit for whole progresses .. all independent types and sets and relations .. calcs, volumes"; "Block .. within Real stage .. Axis, Relate and type -Overall at stage Exec .. rely onto the processed orders .. back to positive"; "overwork Axis, move it to stage Real .. multiple lanes, sets
related to base set .. optimal vol ratio for the partials"; "trade sim 7 weeks and 100 symbols .. detailed html and multigraph .. each TP step .. with Block, Relate and without .. SL values and trailings"; "correct auto calcs and N samples and long enough prehist data".
Demo overlays only (`bingx-x02`, `bybit-x02`). Nothing was started. Page: `reports/trade_sim_7weeks_20270101.html`, made by `scripts/books_report.py`.

## 1. In short

- **The 1-hour book holds.** 18 months, PF 1.67 on 144,674 orders of its 100 coins and **1.32 on 79,836 orders of 77 coins no setting had read** (four of five quarters over 1). 43 % and 41 % of its hours are positive.
- **The 30-minute book earns on its own coins only**: 1.07 over five months, 0.76 on the 77 others. It goes on trading (owner, 2026-12-26).
- **The 5-minute book is on paper now** (`"paper": true`): 1.02 on its coins, 0.54 on the others.
- **The 1-minute book** (Micro): 1.35 and 1.20 in the two windows, 2.49 on 252 orders of the 77 others. Few orders.
- **The 10-second book lost in the one fall nobody had seen while choosing: 4 December 2026, PF 0.15 on 2,556 orders.** Over 24 months it reads 5.96, on the months its settings were chosen on.
- **Axis at stage Real is built and runs, and adds no volume by default**: a partial raised the net and lowered the PF.
- Not every hour and not every day is positive: all books together 48 % of 1,035 hours and 26 of 49 days.

## 2. Seven weeks, 100 coins

Before = commit `1a12daa2`, after = what ships. 13 November to 31 December 2026, and the seven weeks before that. Cost 0.12 % an order.

| book | window | orders | PF before -> after | positive hours | positive days | drawdown |
|---|---|---|---|---|---|---|
| 1 h | before | 9,401 | 2.35 -> 2.37 | 43 % of 565 | 34 of 66 | 125,138 -> 118,841 |
| 1 h | newest | 27,094 | 1.44 -> 1.44 | 42 % of 848 | 23 -> 24 of 49 | 271,311 |
| 30 min | before | 22,021 | 0.98 -> 1.01 | 53 -> 54 % of 754 | 30 -> 32 of 53 | 113,207 -> 86,539 |
| 30 min | newest | 26,095 | 0.98 -> 1.02 | 48 % of 854 | 23 -> 25 of 49 | 204,722 -> 104,882 |
| 5 min | before | 688 -> 0 | 0.98 | 37 % of 89 | 13 of 28 | 1,757 |
| 5 min | newest | 5,218 -> 0 | 1.03 | 30 % of 358 | 15 of 47 | 16,899 |
| 1 min | before | 834 | 1.35 | 48 % of 64 | 12 of 20 | 637 |
| 1 min | newest | 1,078 | 1.20 | 50 % of 74 | 13 of 21 | 518 |
| 10 s | newest | 2,224 -> 2,556 | 0.23 -> 0.15 | 1 of 2 | 0 of 1 | |

10-second book, 24 months, 188 coins, December 2026 complete: PF 5.81 (4.27 / 6.84) -> **5.96 (4.66 / 6.74)**, orders 98,627 -> 152,712, net 4,851 -> 8,125, positive hours 54 -> 53 of 74, positive days 25 -> 24 of 41. Live estimate PF 10.05 (7.03 / 11.97), 70.4 % of 71 hours. The gain is the thinner stops 0.35 and 0.45 %: more orders, one hour and one day less positive.

**Correction of older figures.** An earlier seven-week run of this day is not valid: my candle files had holes (the venue gives at most 1,000 rows, 1,400 were asked for). The engine's own loader asks for 1,000. And December 2026 is in the recording now, with the fall of 4 December.

**Nothing else is switched off.** Volume-shock longs lose in both windows (0.89 and 0.74), but over 18 months longs earn in the quarters in which shorts lose (shock long by quarter 0.93 1.10 1.70 3.31 0.76, short 5.30 1.06 0.47 0.23 2.93). Without one side the other stands alone in its bad quarters.

## 3. Axis

`"axis": {"relations": [six], "raise": [], "last": [1, 2, 3, 4], "next": 3, "pause": 3, "ratio": 0.25, "from": "exec", "judge": 40, "atLeast": 1.2, "proof": 10}` on the 10-second and 30-minute books. Beside each base Set every length is a lane. It opens when so many processed orders of its relation in a row lost, stays for three
results, and is otherwise asked again after three more. Each keeps its own record of what it let through. A relation named in `raise` adds `ratio` volume a lane, once ten hours of its own read PF 1.2.

After losses the next order is better than after gains in every book, so the lanes look after losses. As volume it did not hold:

| | orders | PF without -> with | net | drawdown |
|---|---|---|---|---|
| 1 h, 18 months, 100 coins | 144,674 | 1.67 -> 1.62 | +4 % | +17 % |
| 1 h, 18 months, 77 unread coins | 79,836 | 1.32 -> 1.31 | +7 % | -2 % |
| 30 min, 100 coins | 48,116 | 1.01 -> 1.04 | 14,798 -> 56,823 | +36 % |
| 30 min, 77 unread coins | 7,110 | 0.76 -> 0.71 | worse | +27 % |
| 10 s, 24 months | 152,712 | 5.96 -> 5.89 | the same | +9 % |

The first version (step and Set, no proof) read 1.07 and 1.06 on the 30-minute book and looked finished; on the unread coins it read 0.73. Learning from every order of stage Real instead of the traded ones was worse in both windows.

## 4. Audit

`scripts/flash_audit.py` is a second 10-second book written without the engine's code: windows, Block votes and volumes, Relate, -Overall, Axis, exits. Against the engine: December 41,739 orders and January / February 2025 129,410 orders with no difference, and no difference in any figure of `report()`. Over 24 months 779,943 orders agreed in orders, volumes, exits, results and Block, and 66 raises differed. That led to the third defect below; after the fix there is no difference in any of them, net 812,472.96 in both.

Defects found and fixed:
- **Relate asked for one loss many times.** Fifty orders of one candle each asked for the whole open loss. `"once": true`: what running orders ask for is not asked again, the orders of one candle share the rest, a closed order or a coin that leaves gives its part back.
- **A crumb of rounding had a vote.** Where running orders asked for a whole loss already, about 1e-17 of it was left. It counted as a procedure that asks and halved the raise of the others. It is nothing now.
- **-Overall was back at zero too early or too late**: it counted each order as one volume. `"volumes": true` counts what was opened.
- **The PF "with Block adds"** mixed one-volume orders with adds of real volume.
- **-Overall raises on the 30-minute book lowered its PF** (1.01 / 1.02 without, 0.98 / 0.98 with): it is followed there now.

Where each rests: Block is judged at stage Real on every order that reached it, traded or not. Relate, -Overall and Axis read closed, traded orders only.

**Samples.** At the end of the run nearly every pooled relation (whole book, type, indication, step) holds its full number of samples. Thinner are the single coins and Sets: 1-hour Block 13 % of the coins and 18 % of the Sets have all 50 hours, 75 % and 85 % the five a verdict needs; 30-minute Relate 5 % and 21 %. What has too few says nothing.

Live = replay (`hour_live_sim.py --tf=-10`, an open gate, 17 coins, 108 positions due): 93 opened, 15 refused because the price had already gone more than half way to the target, none only live, no control fault, the same with Axis volume. The hourly books with the settings of x01: the same bits as before (268,636 orders).

## 5. Do not run again
- A guard over the whole book (last 200 - 1,000 orders over PF 1 - 1.2) for the 5- and 30-minute books: better in the newest window, worse in the one before, 0.49 - 0.62 on the unread coins.
- Pre-tests of 3 - 14 days for the 5-minute book: 1.41 - 1.67 in the newest window, 0.62 - 0.89 before it, 0.59 - 0.65 on the unread coins.
- Axis without proof, per Set or coin, or on every order of Real.
- **A choice on these books is read on coins that were not in it.** The 77 coins are used up now.
