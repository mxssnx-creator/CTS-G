# New Signal sources, strict Signal paths, the 30-minute chain and the overall sim (2026-12-25)

Public market data and paper replays only. Cost 0.12 % per order. "Crash days" are 2025-10-10 and 2026-02-06. Figures chosen among many settings are partly a selection; nothing here promises a live PF above 1.

## 1. New Signal sources from TP step 8 on

34 source families x 3 ranges on 60 / 30 / 15-minute candles, 118 coins, 360 days, each against random entries of the same coin, side, stop and hold: 54,472 cells. 23 source x exit combinations were above 1 and
above random on both sides in both half years (supertrend, wick rejection, narrow-range break, TEMA cross, breadth fade, Ichimoku), all with at least three times the usual turnover.
Then through the real hour book on 196 coins and two years, the first year unread:

| source | result | state |
|---|---|---|
| wick-reject, short side | PF 1.34 / 1.21 per year without crash days, 1.24 with them, 2,408 orders, 51.1 % positive hours | on, its own group |
| supertrend, tema-cross, narrow-range-break | under 1 in the unread year | implemented, off, selectable |
| wick-reject, long side | under 1 | off (`signalsOff`) |

Mixed into the Signals group wick-reject lowered both, so it is judged in a group of its own.

## 2. A higher minimum PF for Signals

Raising the floor inside the multi-stage chains lowers the PF. One form helps: the last 80 results of one signal and direction at 1.2 / 1.35 / 1.5, then a weak last 10 of the Set. These three paths run
**beside** the 13 book paths (`groups.signals.beside`), each with its own Sets and orders:

| Signals | 13 paths | 13 + 3 |
|---|---|---|
| PF without crash days, year 1 / year 2 | 0.81 / 1.40 | 0.88 / 1.44 |
| PF with crash days | 1.57 | 1.50 |
| orders | 57,726 | 84,859 |
| positive hours | 45.4 % | 45.0 % |

Better without crash days in 14 of 16 and 11 of 16 random universes. It is a trade: more orders and a better ordinary day, a slightly lower total PF. For the indications and the volume shock the same paths are worse; unchanged.

### Later the same day: Signals judged only on their own results, with End / Pause / Next lanes

Owner: "For Signals .. use only Performing configs, adjust min PF calcs for better and consistent resulting .. last N and Exec End evals to avoid loosing pos .. multiple last N lanes independent, parallely .. Pause, Next".
Candidates were chosen on one year and one half of the coins and read on the other year and the other coins (8 splits):

- **Switching configurations off for good does not hold.** Keeping only source x range x direction that made money the year before: PF without crash days 1.37 -> 1.28 and 0.95 -> 0.96, orders -61 % / -7 %. Not done. A
  configuration is switched by its own newest results instead (below).
- **An End window picked for its PF the year before does not hold** (1.37 -> 1.36, 0.95 -> 0.88, half the orders or less).
- **What holds is the strict floor on the configuration's own results, in several windows at once**, instead of the 13 paths pooled over all Signals: last 40 / 80 / 160 of one source x range x direction at 1.2 - 1.5, then a weak
  short window of the Set, the symbol or the configuration, two of them with Pause / Next: 11 chains. Each also runs with three weak End windows (symbol + side last 10 and signal + side last 10 with Pause 50 / Next 12, Set last 5 with
  Pause 12 / Next 2): 44 paths, each with its own Sets and orders.

| Signals, 8 random universes of 120 coins | before (13 + 3) | now (44) | better in |
|---|---|---|---|
| PF without crash days, year 1 / year 2 | 0.86 / 1.31 | **0.97 / 1.40** | 8 of 8 / 6 of 8 |
| PF with crash days | 1.47 / 1.34 | 1.30 / 1.43 | 4 / 6 |
| worst half year | 0.57 / 1.27 | 0.70 / 1.24 | 8 / 5 |
| different orders | 30,620 / 55,354 | 32,218 / 55,848 | |
| positive hours % | 43.4 / 45.9 | 44.4 / 46.2 | 8 / 6 |
| positive days % | 36.2 / 43.5 | 40.1 / 46.6 | 8 / 7 |

The real hour book on the 80 sim coins, eleven months without a crash day (Signals only):

| | year | Q1 | Q2 | Q3 | Q4 | orders | positive hours | positive days |
|---|---|---|---|---|---|---|---|---|
| before | 1.44 | 1.76 | **0.91** | 1.62 | 1.50 | 36,693 | 48.1 % | 49.8 % |
| now | 1.40 | 1.55 | **1.02** | 1.58 | 1.45 | 36,479 | 47.9 % | 51.0 % |

More even, not higher: the worst quarter gains, the good ones give some back. **The volume is 2.5 x and the drawdown in money 2.0 x**, because more paths pass per order (net per drawdown 4.7 -> 5.2). The strict paths are part of a
selection on these two years (BingX keeps no older hourly candles), so the live demo has to confirm it. The three End windows alone, on orders they were not chosen on, moved the PF of the indications by -0.03 / +0.03 and of the volume
shock by -0.02 / +0.02: they are used for the Signals only.

## 3. The 30-minute steps book

The shipped chain (exit + side last 12000 >= 1.1 -> side last 1500 -> symbol last 50, and one more) was close to dead or losing on the demo coins. Chosen on stored Base orders of 120 coins in three separate
120-day windows (a gate and its neighbours had to be above 1 in all three), then run through the real book on the 80 sim coins:

| 80 coins, Exec PF (volumes) | newest 120 days | 120 - 240 days ago | 240 - 360 days ago |
|---|---|---|---|
| earlier chains | 0.56 (8,026) | none opened | 0.00 (3) |
| new chains | 0.97 (121,274) | 0.94 (24,470) | 1.22 (191,189) |
| every 30-minute order of the 120 coins (Base, paper) | 0.68 | 0.65 | 0.70 |

New: step + side last 3000 >= 1.4 -> side last 1500 >= 1.2; the same gate -> all last 1000 >= 1.2; exit + side last 3000 >= 1.4 -> side last 200 < 1. On the pooled 120 coins the three read 1.10 - 1.41 in every window,
**but on these 80 coins two of three windows stay a little under 1**: better in PF and orders than before, not an edge. Demo only.

## 4. Live defects found on the demo (x02)

- 101209 (position value over the leverage's step) was read as a rate limit and stopped the whole order path; 20 - 31 due entries waited. It now concerns that symbol only: the leverage is halved until the side fits,
  never on a symbol with anything foreign on it.
- Order books of the next entries are read together (at most 2 s old, less our own quantity taken).
- At 13:04:13 UTC every position and order of the shared demo account, foreign ones included, was closed by market orders without a client id: a "close all" from the app or the other system, not this engine.
- Order-path bans ("over 20 error code 109421 / 101205 in 8 minutes") are account-wide. **The 109421 ones were ours:** BingX does not find a working stop or
  target by its id ("order not exist"), and the engine read those of ten parts on every pass; each ban held entries and closes for up to 8 minutes. Our error log wrote equal answers at most every 8 s, which hid the
  number (it counts them now, `unwritten`). They are read from the symbol's order list instead: no error, one request for all parts, and a fired order carries our id as `triggerOrderId` (`Pulse.control_row`).
  The positions had their stops and targets at the venue all the time.
  The second source was a circle: an entry our own client held back during a ban stayed "unknown" although nothing had been sent; 22 of them were asked for on every pass, renewed the ban and kept their symbol and side
  taken. A held-back order is a refused one now, and a lost answer is settled by the order list (there with its fill, or not there after 60 s: it never was). 101205 is not in our log; it comes from the account's other user.

## 5. No count limits

The number of parallel paths (24) and of Block rounds (6) is no longer capped in engine and desk. What still bounds orders is the venue (margin, order count, position value, minimum lot) and the protections
(drawdown halt, minimum equity).

## 6. Overall sim

The run of the classic 1-minute Set grid with 80 symbols and 72 hours was ended by the system for lack of memory (step 20 of 72 of the verdict pass, 11.6 GB): **there is no result of it.** The candle books
on 30 symbols and 30 days are in section 9; the grid itself is switched off on x02.

## 7. New 5-minute and 1-minute books (owner: "weniger Orders, dafür hoher PF")

New keys of a frame: `stopVolumes` / `stopModes` (turnover multiples and directions of the trailing Sets alone; the TP steps keep `volumes` / `modes`) and `hold` (hours a trailing Set may be held; part of the
position's id, so a restart or a changed setting never moves an open position's time exit). Turnover multiples go up to 1000. Absent = the earlier behaviour.

- **5 minutes:** turnover 60 / 120 / 240 times the mean, trailing 5 / 8 / 12 %, held up to 96 h; three parallel paths: symbol last 10 weak, direction last 10 >= 1.5, all last 200 weak.
- **1 minute:** turnover 250 / 500, trailing 5 / 8 / 12 %, up to 48 h; paths signal + side last 10 >= 1.2, stop + side last 50 >= 1.5, the same >= 1.2 with Pause 12 / Next 2. TP steps 1 - 18 stay evaluated on paper behind a strict gate
  (exit + side last 6000 at 1.5) and opened nothing.

Real book, Exec PF (paths without the Block add):

| | 120 coins | 30 large coins | 90 others |
|---|---|---|---|
| 5 minutes, 360 days | **1.51** on 23,654 orders; sixths 2.19 1.40 2.61 1.76 1.53 1.15 | 2.64 | 1.33 |
| 5 minutes, newest 30 days | | 0.85 | 1.36 |
| 1 minute, 60 days | 1.53 on 4,142 orders, but the sixths with orders read 0.82 0.93 0.83 and only the newest 3.76 | 0.27 | 1.75 |

The earlier 5-minute book read 0.89 on 16,404 orders in 72 hours. The chains were chosen on this year, so these figures are partly selection. **The 1-minute book is not proven**: one 30-day block 0.30, the next 2.31. Demo only.

## 8. The pre-test (owner: "alle nicht performende indications löschen ... mit weniger symbolen über 10 Tage vortesten")

One pre-test and then deleting for good does not work: chosen on 10 days and read on the following 30, over nine starts in a year on 30 coins, deleting whole indications gives PF 1.26 against 1.29 with all of them, and the deleted
ones read 1.32. By direction and **asked anew every day** it does. `pretest: {"days": 10, "atLeast": 1.0}`: an indication x range x direction whose paper orders of the last 10 days are under PF 1 opens nothing that day; its paper orders
go on, so it comes back by itself. All 30 indications on (Exec PF, about 300 days):

| | 30 coins | 90 other coins |
|---|---|---|
| none refused | 1.31, 31,695 orders, drawdown 511 | 1.52, 108,923, 902 |
| 5 days | 1.39 | 1.85 |
| **10 days** | **1.39, 20,286, 351** | **1.88, 68,504, 398** |
| 20 days | 1.65 | 1.75 |
| 30 days | 1.51 | 1.69 |

Every length helps on both groups; 10 days is the owner's figure, not the best cell. About 37 % fewer orders at nearly the same net, half the drawdown. With the shipped configuration in the real book on the 30 coins
(with Block adds): 1.33 -> 1.41, drawdown 407 -> 250, net 1,173 -> 957, orders 23,873 -> 15,316, newest 30 days 0.99 -> 1.18. Fewer orders and a lower net are the price.

Off for good, because they lose in at least three of four half-year x coin-group cells even with the pre-test: bb-bounce, cci-reversal and the trend-reversal sources impulse, psar, rsi. They were already out of the shipped configuration, as
every reversal source; their code stays, the classic engine and the checks use it.

## 9. Candle books, 30 coins, 30 days (`reports/overall_30sym_30d_20261225.html`)

The 30 coins with the highest turnover in the 20 days before the pre-test, configuration of x02 with sections 7 and 8, until 2026-12-25 00:00 UTC. Orders count every path that opened, with Block adds.

| book | orders | PF | hours in plus |
|---|---|---|---|
| hour | 15,767 | 1.18 | 93 of 226 |
| 30 minutes (TP steps) | 32,729 | 1.19 | 227 of 438 |
| 5 minutes | 1,034 | **0.60** | 27 of 90 |
| 1 minute | 528 | **0.45** | 12 of 46 |
| together | 50,058 | **1.16** | 261 of 499 |

The gain rests on few hours: without XRP the PF is **1.04** on 47,744 orders, one four-hour block brought +13,659 of the +16,376 net points, and the drawdown (17,206) is larger than the net.

## 10. Short, medium and long apart, last 1 - 10 as lanes of their own, 0/0/0 from Real on

Owner: "Für Signals nur performende configs ... Short, Medium, Long ... min PF evals erhöhen", "0/0/0 erst ab stage Real", "range last ... erhöhe auf 1-10 step 1", all of it additional and parallel.
Hourly candles, 360 days, read on 30 coins and on 90 other coins, each in two halves of time. PF counts each order once; net and drawdown count every path.

**Pre-test of the Signals** (days x lowest PF): 5 days at 1.5 instead of 10 days at 1.0: 1.47 / 1.51 / 1.69 / 2.60 against 1.41 / 1.45 / 1.26 / 2.21. Indications 5 days at 1.0. **Volume shock: no pre-test**; with one
it lost most of its net (30 coins 114 -> 42, 90 coins 474 -> 234).
**On paper, not removed:** the 3 % stop of the Signals (weakest distance in every range), ema-cross short / medium, ema-trend medium / long, wick-reject. Taking the 3 % Sets out lowered the PF of the others (1.43 -> 1.37),
because the windows per indication and direction lost results.

**Last 1 - 10, each N a lane asking for a weak result (PF under 1), after one strong Base window.** Lowest PF of the four cells over N = 1 - 10:

| group | own Set | symbol + direction | indication + direction | direction | all |
|---|---|---|---|---|---|
| Signals | 1.57 - 1.67 | 1.16 - 1.46 | 1.10 - 1.68 | 1.10 - 1.53 | |
| indications | 1.27 - 1.45 | 1.39 - 1.66 | | **0.87 - 1.18, not used** | 1.33 - 1.63 |
| volume shock | 0.72 - 1.06, not used | 0.88 - 1.09, not used | | 0.93 - 1.28, N 1 - 5 used | 0.92 - 1.22, N 1 - 6 used |

The used ones run beside every earlier path (81 paths for the Signals, 43 plus the carried ones for the indications).

| all groups | PF before -> now | orders | net per drawdown | hours in plus |
|---|---|---|---|---|
| 30 coins | 1.47 -> **1.87** | 15,316 -> 24,339 | 3.8 -> 8.6 | 49 -> 48 % |
| 90 other coins | 1.86 -> **1.91** | 50,499 -> 66,094 | 17 -> 19 | 48 -> 48 % |
| 30 coins, newest 30 days | 1.33 -> 1.58 | | | 45 -> 46 % |

By cell: 1.41 / 1.50 / 1.27 / 2.17 -> 1.64 / 2.04 / 1.52 / 2.18. Read with it: the volume is about five times as large, so the drawdown in money grows about fourfold; the lanes were chosen on these very cells; indications on the 90
coins fell from 1.84 to 1.77 for eleven times the net. Windows per range against one per group: Signals 1.57 / 2.36 against 1.55 / 2.39, no measurable difference; the owner asked for them apart. `carry` alone gave the
indications seven times the net at PF 2.09 instead of 2.25.
"Last" goes to 10 in the classic stage grid, the minimal windows and the Axis too. The 1-minute grid still takes 1 - 5 when no list is set: ten would be sixteen times its paths.

## 11. Live: stops in batches, the whole book

A stop took three round trips one after the other, about 2.3 s, so 150 positions needed more than five minutes after each candle (the lane's own stop held meanwhile, the venue's followed). `Pulse.flush_trails` now sends up to
five new stops in one request, symbol by symbol, and cancels the old ones of a symbol together; the pace of requests is unchanged. **Defect fixed:** when the answer to a new stop was lost and the order was found later, the
stop it replaced stayed at the venue and could have closed another part's quantity. **Thin book:** an entry was refused when the best row alone did not hold it (28 on 2026-12-25, one an ETH order of 0.093); now the whole book is
read and its average fill price decides by the same limit, and an hour position is asked again after 20 s instead of 300.

**30-minute TP steps.** Their Main stage admitted worse orders than it was given (0.69 against 0.83 on the newest 14 days of 20 coins). The strict Base window (step and direction, last 3000 at 1.4) followed by weak last 1 - 10
results reads, over two halves of 60 days, 1.53 - 2.18 on 30 coins and 0.90 - 1.48 on the 90 others; the three shipped chains 1.13 - 1.79 and 0.97 - 1.41. Added beside them: per symbol and direction N 1 - 5, per exit and
direction N 5 - 10 (the ones at about 1 or more in all four cells). Steps 1 - 6 stay under 1 behind every one of 31 chains (0.30 - 0.85 where there are orders to count); all their paper orders read 0.05 (step 1) to 0.56 (step 6).
They stay on, on paper.

**Speed.** Chains that begin alike share their windows (`HourBook._tree`): the hourly book with 140 chains takes half the time, orders and report bit for bit the same.

## 12. One week with 120 coins, the small account, control orders

**Week 2026-12-18 .. 12-25, 120 coins, every candle book, the shipped x02 settings** (`reports/overall_120sym_7d_20261225.html`): PF by volume 2.02 on 167,895 orders with adds, 75 of 167 hours positive.
**Without HOME-USDT 1.30** (155,644): one coin is 54 % of the hourly book's net. Hour 2.95, 5 minutes 1.76, 1 minute 2.05 (without HOME 0.85), 30 minutes 0.89. Long 4.10, short 0.59 (hour). 39 of 93 coins positive.
**Choosing coins by their past PF does not work:** the week after, coins with PF 1 or more over the last 14 / 30 / 60 / 120 days read 1.57 / 1.54 / 1.46 / 1.53, those under 1 2.07 / 2.07 / 2.12 / 2.21.
**20 coins, 14 days, stage by stage** (`reports/stage_report_20sym_14d_20261225.html`): executed PF hour 0.83 (510 orders; 1.18 by volume), 30 minutes 0.90 (7,152; 1.04), 5 minutes 1.72 (135), 1 minute 0.93 (18).

**Agreement (`hourSets.agree` N).** An account that cannot hold every volume opens a position with one volume, and only when at least N orders of the parallel chains ask for it. A year, each position counted once:

| N | 30 coins: PF, orders | 90 coins: PF, orders |
|---|---|---|
| 1 | 1.35 | 1.47 |
| 50 | 1.66, 2,054 | 1.66, 5,486 |
| 100 | 1.82, 1,108 | 1.82, 2,756 |
| 150 | 2.27 | 1.69 |

**x01, 1.62 USDT.** Every order is the venue's smallest one (about 2 USDT), at the contract's highest leverage. 22 of the 30 large coins are used; BTC, ETH, BNB, AAVE, AVAX, UNI, INJ and LTC ask 4 - 16 USDT for one order.
The hourly book run on exactly these 22 for a year: N 100 PF 1.59 (748), 150 1.77 (417), **200 2.04 (268 orders; half years 1.42 and 2.38; long 2.88, short 1.18)**, 250 1.86 (177). Thirty days from 1.62 USDT, started
every three days of the year, hour alone and without the windows below: with N 200 66 % end in plus, median x 1.56, **16 % reach the 80 % halt**; with N 100 43 % do. N was chosen on this same year. On 5 USDT the halt was next to never reached.

**1-minute book, only TP steps 1 - 10.** 84,744 combinations of shock size, pattern, step, stop and hold: none is over PF 1 in all four cells. The best chain (direction last 1000 at 1 -> own Set last 50 at 1.5 -> weak last 1) reads 0.79 / 0.97 /
1.40 / 1.47 over four weeks of 30 coins, 0.93 together (21,001 orders); step 10 alone 1.12, step 1 0.57. So every step stays judged on paper behind the strict gate. The steps 12 - 18 left this book (the 30-minute one has them) and its
trailing shocks went on paper. A single print of hundreds of times the turnover without a move is a block trade, not a signal: the lead "fade of 500 x turnover" was that.

**Defects fixed (control orders).** When a part of a side closed, its unused stop or target could fill before it was cancelled and take another part's quantity. That was only recognised for the last part of a side and for 15 minutes: the rest
read as "closed by hand", which kept symbol and direction from opening for four hours, or left a part with a stop of a quantity it no longer had, refused for good. Now such a fill closes the parts it took at its price, one or several, or
makes a part smaller and places its stop anew. The live test venue (`scripts/hour_live_sim.py`) audits every open position's stop and target after each candle: 0 faults in 43,900 controls, before 2 faults and 4 false closes.
Check `hour-sets.a-left-over-order-explains-the-parts-it-closed`.

**Windows over the agreed positions (`agreeLanes`).** Every position at least N orders agree on is followed to its end, opened or not; one opens when one of the windows over those that closed before it reads the wanted result. 1,200
windows were read on 22 coins over two years and on 90 others over one, so the best ones carry selection. What speaks for them is the plateau: with N 100 and "the last n of the same direction under PF 1", n 40 - 150 all read
2.05 - 2.94 and 1.74 - 2.51, against 1.54 and 1.82 without a window. Half years with n 50: 2.42 / 2.01 / 2.17 / 2.15 and 2.11 / 2.48. x01 runs n 40, 50, 60, 80 and 100 side by side: 1,135 positions at 2.06 (1.99 with the Block adds), the
90 others 2.12. Engine and study agree (1,515 positions at 1.82 against 1,541 at 1.81 for the variant that was compared). Demanding a good last result instead of a weak one was worse everywhere.

**30-minute book: only TP steps 50, 75, 100 trade (`tradeSteps`), all 13 go on being judged.** The earlier PF 6.03 on 202 orders (80 coins, 72 hours) was 199 orders of step 50. Over 130 days, by volume:

| step | 30 coins | 90 coins | newest three 30-day blocks |
|---|---|---|---|
| 6 - 18 | 0.41 - 0.84 | 0.53 - 0.98 | |
| 25 | 1.18 | 1.12 | 1.13 / 1.44 / 1.03, 1.19 / 1.26 / 0.59 |
| 35 | 1.66 | 1.12 | 2.04 / 1.92 / 1.16, 1.11 / 1.05 / 1.34 |
| **50** | 1.80 | 1.31 | 1.59 / 2.85 / 1.19, 1.25 / 1.22 / 1.39 |
| **75** | 1.63 | 1.52 | 1.60 / 2.14 / 1.20, 1.54 / 1.41 / 1.85 |
| **100** | 1.98 | 1.41 | 1.86 / 4.94 / 1.03, 1.50 / 1.48 / 1.74 |

For x01 on its 22 coins: N 50 with the last 20 / 30 (all, direction) under 1: 602 positions in 130 days at 2.11; without the windows one month reads 0.72.

**x01, thirty days from 1.6 USDT, starts inside the newest 125 days:** hour and 30 minutes together median x 3.1, 62 % end in plus, **35 % reach the 80 % halt**, about 159 orders; the hour alone (N 50) 71 % halt. From 20 USDT: no halt, 88 % in plus.
One smallest order is larger than the whole account, so luck decides at this size; 20 USDT take that away.

**General and indications (1-minute grid), 12 coins, 48 hours, x01 floors:** 9,065 orders, executed PF 0.58 (general 0.67, indications 0.53), net -978 % of one order: at two USDT an order twelve times the account. On x01 they run
through every stage and open nothing (`packsOnPaper`); the switch is per pack.

**How many orders an account carries (`byEquity`), owner: "Update x01, ensure many orders open".** Starts every two days over the newest 92 days, 14 days each, the open positions valued every hour, liquidation at 0.5 % of the volume, the halt at
80 %. Hour N / 30-minute N = orders of the parallel chains that have to agree. "Orders a day" are the ones that opened before a halt or liquidation.

| account | setting | orders a day | halt | of it liquidated | median |
|---|---|---|---|---|---|
| 1.6 | **100 / 50 (runs)** | **4.8** | 40 % | 38 % | x 3.46 |
| 1.6 | 50 / 50 | 4.7 | 52 % | 50 % | x 0.04 |
| 1.6 | 50 / 20 | 3.6 | 80 % | 78 % | 0 |
| 1.6 | 50 / 2 | 3.8 | 98 % | 98 % | 0 |
| 3 | **50 / 50** | **6.9** | 35 % | 32 % | x 2.87 |
| 15 | **50 / 30** | **14.2** | 12 % | 8 % | x 1.59 |
| 30 | **50 / 20** | **20.2** | 0 % | 0 % | x 1.37 |
| 40 | **50 / 5** | **33.7** | 0 % | 0 % | x 1.38 |

With 1.6 USDT asking for less agreement does not bring more orders: the account is gone first. So the settings follow the account by themselves: `byEquity` [{"from", "agree", "agreeLanes"}] for the hour and per frame, up at `from`, down again only
under 80 % of it (`hour_live.for_account`, check `hour-sets.a-larger-account-opens-more-by-itself`). PF of what opens then, 22 coins | 90 other coins: hour N 50 with the windows of direction and of stop + direction 1.64 on 2,457 | 1.72 on 3,746
(half years 1.72 / 1.53 / 1.65 / 1.82); 30 minutes N 30 1.87 on 1,117 | 1.39, N 20 1.95 on 1,527 | 1.43, N 5 1.59 on 2,773 | 1.45. Limits: the levels were chosen on these 92 days, starts overlap, fills are the replay's, and the third newest
30-day block of the 30-minute book is under 1 for N 5 - 30 (0.90 - 0.97).

**Switching off the hour indications under PF 1 (owner: "run only suceeding indications"), tested and not done.** The 33 of them (indication x direction, 264 of 1,344 Sets) under PF 1 on 90 coins in one year were taken out of the 22 coins of x01.
In the year they were chosen in it looked better (N 75: 582 positions at 2.61 against 400 at 2.04 for N 100); over the two years of the live candles it is not: N 100 903 at 1.88 against 1,143 at 2.04, N 75 1,271 at 1.82, the third
half year 1.25 against 1.98. What does select is recent and automatic: the 10-day pre-test, `paperOnly` and the windows of every lane.

### Long and short judged apart on x01 (2026-12-25, 20:30 UTC)

The Sets were always one per direction, but 14 of the 24 hour chains, some indication chains and two agreement windows of the 30-minute book read `all` or `symbol`, so the results of one direction could open or
close the other. On x01 these windows read `side` / `symbol+side` now, chains that became equal run once (140 -> 135 paths), and the agreement was lowered by the same share so the order count holds: hour 100 -> 90
(from 3 USDT 50 -> 45), 30 minutes 50 -> 45 (30 / 20 / 5 -> 27 / 18 / 4 by account size). Positions, PF with Block adds, share of positive hours (a, b = the 22 coins of x01 over two years / 120 days, 90 other coins over 360 / 160 days):

| Book | a before | a now | b before | b now |
|---|---|---|---|---|
| Hour, base level | 1,143 / 1.97 / 51.2 % | 1,206 / 1.91 / 50.4 % | 1,398 / 2.05 / 52.8 % | 1,367 / 2.12 / 52.4 % |
| Hour, from 3 USDT | 2,457 / 1.57 / 46.2 % | 2,553 / 1.52 / 46.5 % | 3,742 / 1.67 / 47.2 % | 3,682 / 1.67 / 47.2 % |
| 30 minutes, base level | 470 / 2.51 / 66.9 % | 495 / 2.43 / 64.6 % | 1,952 / 1.40 / 55.5 % | 1,998 / 1.43 / 55.6 % |

Neither better nor worse beyond the noise: done because the owner asked for it, not as a finding. The agreement counts were chosen on the same data. Weak spots that were there before: 30-minute longs on the 22 coins 0.89, the oldest
30-day block of the 30-minute book under 1. Check `hour-sets.long-and-short-never-read-each-other` (removing one direction leaves the other's orders identical; fails on the earlier settings).
