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

## 6. Overall sim, 80 symbols, 72 hours

The run is not finished; the report is added when it is.
