# TP steps 1-4 on 10-second candles, Block and Relate per relation, speed (2026-12-31)

Owner: "Make TP 1-4 fully work", stops 0.10 - 0.80 % in 0.05 steps on Gate's 10-second candles, "max SL ratio related to TP: 4 (additionally to costs)", answered **"Cap is absolute"**; Block and Relate for every size,
relation, type and Set on their own with auto evals, back to net positive, +Active; "fix all mem and performance issues"; then "trade sims by the 10seconds gate.io frames over 24 hours with 100 symbols", "optimize for lower SL values".
No engine was started. Only the demo overlays (`bingx-x02`, `bybit-x02`) got new settings; x01 is unchanged.

PF = gains over losses of the closed orders after costs (0.12 %). TP and SL are the named distance plus the cost once.

**Section 0000 is the state that ships; its settings replace those of 000, 00 and 0. The PF 4.97 and the live estimate 5.53 of section 000 read 4.82 and 5.05 on a clean recording. Sections 1 - 5 are the first pass of the day and describe the settings before it.**

## 0000. Orders that run on, second turns, crash shorts, faster closes (2027-01-01, newest, shipped)

**Later the same day** (`axis-audit-seven-weeks-20270101.md`): stops 0.30 - 0.50 in 0.05 steps trade for every step, Relate asks a loss back once, and December 2026 is in the recording complete. PF 5.96 (4.66 / 6.74) on 152,712 orders. **There was a fall on 4 December 2026, unseen while choosing: PF 0.15 on 2,556 orders.** Where this section says that no order came after 2026-10-30, that is out of date.

Owner: "equalizing negative hours by new indications .. all TP steps fully work .. optimize trailings, more thin settings .. avoid high SL distances .. every day positive by vol ratios .. lowest TP steps to dominate"; "indications which perform on crashes, adjust their
relational volume ratio"; "new breakout indications, multi configs, fast reactions"; "fix all performance and cycles issues .. lowest TP, shortest distances .. active orders handlings, updatings, closings"; "adjust auto calcs, pauses, samples, max hold times, auto PF".
Demo overlays only (`bingx-x02`, `bybit-x02`). Nothing was started.

**Correction.** 156 of the 616,314 orders of the recording behind section 000 were held too long (my extract, not the engine). On a clean one that version reads PF **4.82 (4.88 / 4.78)**, not 4.97, and the live estimate **5.05**, not 5.53. The table compares on the clean recording.

| 188 coins, 24 months | before (section 000) | now |
|---|---|---|
| PF (2025 / 2026) | 4.82 (4.88 / 4.78) | **5.86 (4.02 / 7.21)** |
| without the three best days | 2.61 | 3.15 |
| positions | 78,614 | **106,596** |
| net / largest drawdown | 3,868 / 92 | 4,918 / **44** |
| positive hours | 68.3 % of 104 | **75.0 % of 72** |
| positive days | 58 % of 36 | **65 % of 40** |
| live estimate: PF (2025 / 2026) | 5.05 (4.86 / 5.21) | **9.64 (5.97 / 12.57)** |
| live estimate: positions, drawdown, positive hours | 4,281, 150, 65.0 % of 100 | 7,207, 79, 72.5 % of 69 |
| 0.1 % / 0.2 % more cost an order, live estimate | | 7.84 / 6.41, every TP step over 1 in both years |

2025 reads lower in the book (4.02 against 4.88) and higher in the live estimate. The count of positive hours is smaller (54 of 72 against 71 of 104): the wide stops that kept orders open for hours are on paper now, so fewer hours have a close at all.

PF per TP step, the weaker year behind it: 0.10 2.33 / 2.06, 0.15 2.51 / 2.35, 0.20 2.59 / 2.47, 0.25 2.68 / 2.54, 0.30 2.93 / 2.75, 0.40 3.47 / 2.89, 0.50 3.98 / 3.70, 0.60 4.86 / 4.80, 0.80 6.38 / 6.00, 1.0 7.75 / 7.69, 1.2 4.91 / 2.73, 1.5 6.12 / 3.66, 1.8 7.30 / 4.27, 2.0 8.09 / 4.93,
2.5 9.12 / 6.09, 3.0 10.94 / 7.58, 3.5 12.56 / 7.79, 4.0 14.29 / 8.86. Stops 0.30 6.68, 0.40 5.65, 0.45 4.42, 0.50 6.00.

**What limits it.** 161 candles on 40 days in two years have orders, **the last one on 2026-10-30: in the nine weeks since, no fall of the market was large enough.** Three days bring 60 % of the net; the settings were chosen on these two years. **Not every day is positive:** 14 of 40 lose, together 74 against a net of 4,918
(largest 2025-10-10 -23, 2026-10-08 -19, 2025-02-12 -15). 1 - 11 December 2026 is not in the recording (Gate's archive keeps twenty days of a running month); `fetch` says so now.

### What ships
- **`flash.run`** {"steps": 10, "give": 0.15, "ratio": 0.5}: an order up to TP 1.0 % does not close at its target. From there its stop follows the highest price, half the target behind, at least 0.15 %. This is what carries the lowest steps. Neighbours (ratio 0.3 - 1, give 0.1 - 0.25) read 5.15 - 5.88.
- **`flash.lock`** {"above": 10, "from": 0.8, "at": 0.5}: a larger step that was 0.8 % ahead leaves with 0.5 % at least. Better than 0.5 / 0.3 in the whole run and on four of four random halves of the coins: live estimate 9.64 / 8.30, 7.97 / 7.45, 8.10 / 7.00, 8.13 / 6.56, 7.07 / 6.25, more positive hours each time. 1.0 / 0.6 has still more
  positive hours and orders, and half as much drawdown again.
- **Thin stops**: 0.30 / 0.40 / 0.50 trade for the larger steps too; 0.75 and 1.00 are judged on paper (`flash.far.tradeStops`).
- **`flash.again`**: a coin that falls 1 % under its first turn and turns again while the first rule rests. Bought after WEAK results of its own step and stop (last 30 under PF 1): 1.70 on 18,065 orders and adds, positive hours 66.7 % alone; after strong results it loses (0.33). It brings the days 32 -> 39.
- **`byTarget` 1**: size (1 % / TP): every step the same money at its target, so the lowest steps weigh most. Drawdown 40 -> 28, positive hours +1.6 points, PF 6.65 -> 5.47.
- **Samples and PF**: Real of the small steps reads the last 400 (was 200); the larger steps ask Base for PF 1 (0.8), one more chain at 100, a passed window holds for 10 results. 22 variants of samples, pause, next, hold (30 min - 4 h) and PF read 6.2 - 6.8 where the setting before reads 6.65 (one chain only for the larger steps: 5.1): no sharp optimum. Together against the setting before, five random halves
  of the coins, live estimate: 7.41 / 7.51, 6.94 / 6.89, 6.79 / 5.63, 6.36 / 5.79, 5.96 / 5.48. A hold of one hour instead of four reads 6.79 against 6.65 with fewer positive hours: not changed.
- **`groups.<name>.size`**: a volume ratio of a whole group (1 everywhere now). `flash.again.coins`, `flash.rush.coins`: how many coins must turn is asked of each group alone.

### Crashes and breakouts
62 rules over every candle of 24 months (5,882,411 entries), nine exits, at once and ten seconds late: breakouts of 5, 30 and 240 minutes on 3 x and 10 x turnover, with the market, with 10 and 30 % of the coins, a coin that leads or lags, pause and go, and riding a market move of 0.5 - 3 %, up and down.
- **Every breakout is under PF 1 in both years together** (0.50 - 0.80; with 30 % of the coins moving up to 1.07 in one year, 0.85 in the other). Not built.
- **Only riding a market move of 1.5 % in a minute or 2 % in three minutes holds** (1.2 - 2.5 in both years, also ten seconds late). Tested again with 42 versions of the rule and 22 exits, built as `flash.rush`.
- **It is judged on paper, not traded.** In the book the crash shorts read PF 2.05 but win on 7 of 20 days, without their three best days they lose, behind windows on their own results 0.5 - 1.6, and they do not even out the losing days: of twelve they helped on one (2025-10-10). At any size (x 0.1 - 1) PF and the share of positive
  hours fall. `"trade": [5, 10, ...]` switches it on.

### Live: closes, stops, cycles
Measured against a venue with BingX's budget (2.4 order requests a second, 5 in hand, 0.25 s an answer), 60 open positions of 60 coins:

| | before | now |
|---|---|---|
| all closed at the venue | 75 s | **4.2 s** |
| every stop moved | 34 s | **7.3 s** |

- The closes of one pass go out together, five in a request, the smallest targets first, before any stop moves (`Pulse.close_together`). Each used to wait for the answers of the one before.
- Every stop moves first, the old ones are cancelled when nobody waits (`sweep_old_stops`); a closed position's left-over orders go between the passes, and at once for a coin that opens again (`sweep_leftovers`).
- The stop of a position is read from the candles since the last look only; a pass over 200 positions takes under 17 ms.
- **Defect fixed:** a ten-second order that left within 30 s, with a gain too, banned its coin for 30 minutes; its second turn and its adds were lost.
- **Defect fixed (replay):** a candle that closes behind the stop it just made ends the order at that close, as live does. The replay waited for the next candle's open. PF 5.47 -> 5.45.

**Live = replay** (`hour_live_sim.py --tf=-10`, now with the venue's budget and ten real seconds a candle, 17 coins, open gate, a restart in the middle): 44 of 44 positions, 19 of them adds, 0 control faults, exits at most 0.15 % apart (the venue keeps a stop 0.2 % from the price; between candles the trader closes at the level itself).
With 226 positions due in a few minutes 197 open in time and the largest fall of a coin leaves up to 1.7 % apart: what the rate limit costs, and what the live estimate counts.

## 000. Block repaired, bundles, enough coins together: every TP step over 1 (before section 0000)

Owner, night of 2026-12-31: "Bundle positions first"; "axis, Block, Relate has to work for each set and relation and block count with auto evals .. optimal N samples and recalc after N samples .. Block type -Overall should work much better";
"check from other cts projects and branches"; "Work out Block for consistent success .. high N samples .. vol ratios optimal for each SL value .. correct volumes stackings, calculations, statistics"; "Make all TP steps work and every hour turn positive .. new indications and tactics".

| 188 coins, 24 months, same engine | before (section 00) | now |
|---|---|---|
| PF (2025 / 2026) | 2.65 (2.82 / 2.48) | **4.97 (4.89 / 5.02)** |
| PF without the three best days | 1.67 | 2.59 |
| orders | 92,533 | 80,362 |
| Block adds, their PF | 63,755, 2.76 | 51,611, **7.94** |
| positive hours | 57.2 % of 194 | **68.0 % of 103** |
| net / largest drawdown | 12 | 32 (hours: 44) |
| **live estimate** PF (2025 / 2026) | **1.27 (1.46 / 1.07)** | **5.53 (5.53 / 5.54)** |
| live estimate, positions / positive hours / without the three best days | 17,632 / 50.5 % / 0.97 | 3,802 / 64.6 % of 99 / 2.73 |

The live estimate opens a position when the exchange client can send it (2.4 order requests a second, 5 saved up, 0.7 a position, 20 seconds) at the price of that second; what comes later is lost. **The 1.86 "at 200 positions a candle" of section 00 was too good: the client gets about 75 positions out in 20 seconds.**

PF per TP step (2025 / 2026): 0.10 1.31 (1.33 / 1.29), 0.15 1.73 (1.58 / 2.07), 0.20 1.41 (1.93 / 1.01), 0.25 1.48 (2.34 / 1.00), 0.30 1.63 (2.40 / 1.19), 0.40 1.96, 0.50 2.28, 0.60 2.51, 0.80 3.28, 1.0 3.98, 1.2 4.55, 1.5 4.45, 1.8 5.89, 2.0 4.79,
2.5 5.95, 3.0 5.30, 3.5 5.11, 4.0 6.03. TP 0.20 and 0.25 only just reach 1 in 2026. Stops 0.40 5.66, 0.45 2.38, 0.50 5.44, 0.75 5.43, 1.00 3.81.

**What limits it.** 78 candles on 38 days in two years have orders at all, ten of them bring 94 % of the net, three days 63 %. The settings were chosen on these two years. Every hour positive is not reached (70 of 103).

### Defects fixed
1. **The live 10-second book never opened a Block add** (`HourLive.tick` handed on the entries only): 63,820 adds of the replay, none live. The stub comparison had been run without adds. Now 891 of 891 positions, 355 of them adds.
2. **An add's target order stood at its own distance** from where it opened, beyond that of the orders it follows; a short spike through theirs passed it by and it ran into its stop. Largest gap to the replay 1.93 % -> 0.19 %.
3. **Block -Overall had one state, not six counts:** since the evening of 12-31 orders on paper taught it too. Their losses sank every group for good (-27, -104 in units), 94.6 % of all orders stood on "raised", counts 1 - 3 and 1 - 6 gave the same result to the order.
   Only orders that opened teach it and Relate now. Hourly books never had this.
4. Hour, Block and Relate figures of the desk left the size by target out.

### Bundles (`bundle` 60, live only)
More than 60 positions on one candle open as fewer: a coin's neighbouring TP steps are carried by the one with the largest target and the widest stop, with the volume that loses at its stop what all would have lost. Always a configured pair, so never a stop over 4 x TP.
Live estimate on the old book: 1.27 -> 3.59. Limits 40 - 70 read 3.2 - 3.4, a client 25 % slower 3.3; the part nearest the group's mean target instead of the largest: 2.4 - 2.5. Adds go before entries (`ADDS_FIRST`): ten seconds cost them more.

### Block adds
| candles after the entry | PF 2025 / 2026 |
|---|---|
| 1 | 6.49 / 6.31 |
| 2 | 1.60 / 1.88 |
| 3 - 6 | 3.2 - 3.8 / 0.6 - 0.8 |
| 7 - 12 | 0.99 / 0.28 |

`within` 1 and `room` 0.3 (percent left to the target after the cost; under that 0.5 - 0.6 in both years); `times` 3: three times the volume that loses what the order loses. Opened 10 and 20 seconds late the adds still read 5.98 and 3.97. `windows` 20 / 40 / 80 / 160: every size x relation picks its own number of
samples, anew after 12 results; 5 - 40 read 3.66, 10 - 80 3.75, 20 - 160 3.86. `weigh`: the volume follows the procedure's own PF (3.75 -> 3.91). Votes 0 - 4 all between 3.6 and 3.8.

### Block -Overall and Relate
Scopes measured for the raise (PF of the book, extra PF): type 2.74 / 2.89, TP step and stop 2.43 / 2.00, Set 2.42 / 1.88, configuration x symbol 2.51 / 1.38, all six 2.61 / 2.42; best count only = all counts; blocks counted in candles instead of orders 2.32. So: type, one level, own number of samples (10 - 160).
On random halves of the coins three levels lowered the PF (first half, 2 coins: 3.57 against 4.93 without) and one level hardly (first half, 4 coins: 5.99 against 6.21 without, 13 % more net). Relate: 3.10 without, 3.10 with, more net.

### Enough coins together (`flash.together`)
| coins turning on the candle | positive hours | net of those hours |
|---|---|---|
| 1 | 43 % of 53 | -9 |
| 2 - 3 | 51 % of 37 | +9 |
| 4 and more | 66 % of 104 | all the rest |

From 4 coins on, for every TP step. Three random halves of the coins: PF 5.3 - 5.5, positive hours 66 - 74 % (old settings 2.6 - 2.7, 58 - 62 %). 2 coins: 63 % of 137 hours at 4.1; 6 coins: 74 % of 81. Set `coins` 2 for more orders.

### Smaller falls: nothing (do not run it again)
106,114 turns after a fall or rise of the majors of 0.5 - 2 %, 188 coins, 24 months, long and short, by the coin's own fall (1.5 - 2.5 - 4 % and over), 1 - 2 / 3 - 9 / 10 - 24 / 25 and more coins together, TP 0.2 - 3 %, stops 0.4 - 1 %: no cell with 100 hours or more is over 1 in both years. The edge begins at a market fall of 2 % with
the coin down 4 %; there is no way from here to more hours.

### Other CTS projects (main branches of 12-31 and the Block branches)
CTS-A-O (a Block book per configuration x symbol x direction, beside overall / symbol / direction / indication): six arms, no difference to Block off. CTS-C (Auto per level, 30 samples, at least 15, PF 1.1): over 1 in two of four windows. CTS-K-N (only the count with the best own PF, recalculated after 12 results, pause of
count x 4 after a win): off by default there, it lowered the live PF. Taken over: the recalculation after 12 results. Best count only, pause and configuration scope were measured here and brought nothing.

### Checks
Seven new or extended in `hour_sets.py`, 14 planted faults. Study: the replay on the busy hours of the recordings (92,533 of 92,593 orders of the full one, PF the same).

## 00. TP 1.2 - 4.0 %, sizes that even the steps out, all indications over 24 hours (replaced in part by 000)

Owner: "Make TP steps 10-30 completly and fully work too", "all TP steps up to 40 .. optimize vol ratios for indications and configs to equalize", "find where Block strategy works very effective", "create new indications .. which perform on loosing and
neutral hours", "intense trade sim .. 24hours .. 100 symbols on 10 sec". Demo overlays only (`bingx-x02`, `bybit-x02`); nothing was started. Page with charts: `reports/ten_second_sim_20261231.html`.

**What ships on top of section 0** (which stays as it is, order for order):

- **`flash.far`**: TP 1.2, 1.5, 1.8, 2.0, 2.5, 3.0, 3.5, 4.0 % with stops 0.40, 0.50, 0.75, 1.00 %, the same entry, at most four hours. A group of its own (`far`): it shares no window and no Block, Relate or -Overall procedure with the smaller steps.
  Pooled with them, TP 0.15 % fell to 0.84. Base: last 30 of the same TP and stop at 0.8. Real: the same TP and stop, last 10, 20, 30 and 50 at PF 1 after Block and Relate, four windows side by side, each an order of its own.
- **`byTarget` 0.5**: an order's size is (1 % / its TP) to this power: TP 0.20 % 2.2 times, TP 4 % half the usual size, raises and adds with it. A size only: orders and windows are the same with and without it.
- **Live: the 10-second orders open coin by coin in turn, the largest target first** (`HourLive.turns`).

**Before and after, the engine itself, 188 coins, 24 months:**

| | before (section 0) | now |
|---|---|---|
| PF (2025 / 2026) | 2.06 (2.44 / 1.71) | **2.65 (2.82 / 2.48)** |
| orders | 37,128 | **92,593** |
| Block adds, their PF | 1,488, 2.79 | **63,820, 2.75** |
| orders Relate raised, their PF at one volume | 21,424, 1.95 | 41,039, 2.90 |
| positive hours | **61.6 % of 73** (45) | 57.2 % of 194 (**111**) |
| positive days | 57.6 % of 59 | 55.1 % of 78 |
| net / drawdown | 8.4 | 12.0 |

| TP % | orders | PF | 2025 | 2026 | positive hours |
|---|---|---|---|---|---|
| 0.15 - 1.00 | 37,128 | as in section 0 | | | |
| 1.20 | 8,745 | 2.74 | 3.04 | 2.45 | 56 % |
| 1.50 | 8,570 | 3.08 | 4.04 | 2.27 | 53 % |
| 1.80 | 7,480 | 3.23 | 3.47 | 2.94 | 50 % |
| 2.00 | 6,144 | 2.39 | 2.36 | 2.41 | 47 % |
| 2.50 | 6,599 | 3.15 | 2.84 | 3.52 | 48 % |
| 3.00 | 6,781 | 3.02 | 2.88 | 3.18 | 48 % |
| 3.50 | 5,419 | 2.72 | 2.54 | 2.94 | 41 % |
| 4.00 | 5,727 | 2.42 | 2.50 | 2.36 | 48 % |

**Read with it.**
- Chosen on the 24 months it is shown on. **The three best days bring 65 % of the net; without them PF 1.67** (TP 3.5 1.15, TP 4.0 1.09).
- **The share of positive hours went down**, 61.6 -> 57.2 %: the larger targets win less often. In the 73 hours that had orders before it is 54.8 % now. There are 111 positive hours instead of 45.
- **A venue cannot take the big moments whole.** 19 candles in 24 months bring 85 % of the net, and each asks for more than 1,000 positions within 20 seconds (the largest 3,470; before 2,286). With 200 positions a candle: coin by coin PF 1.77 and 20 % of the
  net; in turn, largest target first 1.86 and 27 % (100: 1.58 -> 1.75, 400: 2.07 -> 2.25; better in both years at each). Smallest target first 1.41, largest volume first 1.50. **Expect about that live, not 2.65.**

**Sizes tried** (the final orders; PF / positive hours / positive days): no tilt 2.73 / 55.7 / 53.8 %, 0.25 2.70 / 57.2 / 53.8, **0.5 2.65 / 57.2 / 55.1**, 0.75 2.57 / 57.2 / 56.4, 1.0 2.46 / 58.2 / 56.4. The small steps alone: 61.6 -> 65.8 % of the hours. On a
sister configuration also: by stop 53.4 % hours; one volume per signal PF 2.23; smaller the more coins fall at once PF 1.24 - 1.69 (the big falls are the good ones); no raises 1.88.

**Variants tried and not shipped** (PF, positive hours, engine): four Real windows for the small steps too, -Active on runs of 3 - 6, Block with one vote 2.56, 57.5 % (TP 0.15 1.10, TP 0.25 2026 0.93); the same with one Real window 2.66, 56.0 % (TP 0.15 0.97);
only Block with one vote 2.61, 55.4 %. More than twice as many adds in each, at a lower PF, and the small steps got worse.

**Block in the other branches** (303 remote branches, documents and results): none is stronger. `Stable-03#` 1.425 on 124 orders, then 1.127 / 0.971 / 1.041 on longer runs, Block alone 0.79; Block rounds 0.648 -> 0.750; "Reversion Block only" 1.144 / 1.331
raised no entry later. Here the adds went from 1,488 to 63,820 at the same PF, because an order with a larger target has room for them.

**24 hours, 100 coins, 10-second candles, every indication** (`scripts/ten_second_grid.py`; to 2026-12-31 19:50 UTC): 47 variants (direction, move, active, channel, turn, RSI, PSAR, ADX and their combinations, Bollinger, EMA, MACD, Supertrend, burst, pin, sweep,
engulfing) x candles of 10 s, 30 s, 1 and 5 minutes x long, short x with, against x 16 TP steps with up to 12 stops and 16 trailing exits = 125,184 Sets, 259 million paper orders. `--check` reads Sets again in plain Python: 0 of 24 differ.

| | paper | Base | Main | Real | Axis prev | Block | Relate | -Active | Block + Relate | all three |
|---|---|---|---|---|---|---|---|---|---|---|
| PF | 0.65 | 0.79 | 0.88 | 0.95 | 0.99 | 0.97 | 0.96 | 0.97 | 0.98 | 0.99 |

- After Real with Block and Relate, TP 0.80 - 2.50 % read 1.02 - 1.16 that day, 0.10 - 0.60 % 0.36 - 0.93; 7 of 24 hours positive.
- **It does not hold on other days.** 12-29, 12-27, 12-24, 12-20: every TP step under 1 (0.21 - 0.98). Of 3,840 groups (indication x candle x direction x exit band) **none has a Base PF over 1 on all five days**. These indications stay off.

**New indications for neutral and losing hours** (28 rules x mirror, TP 0.1 - 4.0 %, 1.6 million events, chosen on 2025, read on 2026): in neutral hours (99.6 % of the time) the rules over 1 in both halves of 2025 read 0.71 - 0.98 in 2026, except the flash entry itself.
With the majors down only 1 - 2 %: 468 signals on 193 days, 1.12 / 0.97 at TP 2 %. The turn after an hour's sell-off in losing hours (`flash.slow`) reads 1.97 / 2.55 raw but on 22 days, and 0.39 / 3.08 behind the stages: built, a setting, **off**.

**Live = replay** (`hour_live_sim.py --tf=-10`, the shipped steps and stops behind an open gate, 17 coins): 536 of 536 positions, up to 269 at once, every one with its own working stop, 0 control faults, 23 exits at a slightly better or worse fill (at most
0.13 %). The tool had looked at the engine's last 80 closes only; it keeps all of them now.

**Defect fixed (replay only):** `flash_replay.py` left out Block adds due at a quiet candle. **Checks:** `the-larger-steps-reach-nothing-of-the-smaller-ones`, `a-slow-sell-off-is-bought-only-while-the-falls-lose`, `a-size-by-target-is-only-a-size`,
`the-ten-second-replay-steps-only-the-busy-hours-and-loses-nothing`, `ten-second-orders-open-coin-by-coin`; 13 planted faults, all caught. The hourly books of x01 and x02 give the same bits as before.

**Do not build again:** the 47 indications as plain 10-second to 5-minute entries, the 28 rules above, Block sizes over one stop distance (2.42 -> 2.30), one Real window for all large steps (2.43), sizes that shrink with the number of coins.

## 0. TP 0.10 - 0.30 % in 0.05 steps, Real judged after Block and Relate (shipped)

Owner: "Make TP steps 1-3 with step 0.05 (and SL steps from 0.15-0.5 with step 0.05) .. min PF can be from 0.8 away (on stages Base,Main and on Real always from 1+)", then "before stages val doesn't matter .. its about the performing
configs .. on stage Real (after Axis,Block,Relate additional strategies) the positive min PF eval does Matter".

**Settings** (`bingx-x02`, `bybit-x02`, frame `"10s"`; the desk starts a new 10-second frame with the same steps, stops and lanes):

| | |
|---|---|
| Entry | `flash`, long, unchanged (section 2) |
| TP judged | 0.10 0.15 0.20 0.25 0.30 0.40 0.50 0.60 0.80 1.00 % (`steps` 1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10; half steps are Sets of their own) |
| SL judged | 0.15 - 0.50 % in 0.05 steps, at most 4 x TP, the cost on top |
| TP that trades | 0.15, 0.20, 0.25 after the three-minute fall; 0.30 and up after both falls. **0.10 stays on paper** |
| SL that trades | 0.40, 0.45, 0.50 % |
| Base | last 30 of the same TP, SL and direction at PF 0.8, or the last 20 of all under 1 |
| Real | last 200 of the direction at PF 1, `"after": true` |
| Relate | per TP step and SL, and per Set: after every loss what brings the open loss back with one target, until the net is back; at most 7 volumes (1 + 6; 8 with Block -Overall), fewer the wider the stop is against the target; only while the last 20 hold no run of more than 2 losses |
| Block Auto | sizes 0.25 0.5 0.75 1, six relations, 4 votes; Block -Overall on |

The chain has two stages, Base and the one after it. With a Main of its own (last 40 per TP step at 0.8) and Real behind it: PF 2.46 on 20,038 orders, 51 % of the hours positive.

**`"after": true` is new** (`hour_book.lanes_of`, any stage behind Base): the window reads every order with its Relate volume and its Block adds. Both work on every order that reaches that stage, on paper too while the window is shut, so it
opens again by the same figures. Nothing on paper reaches the venue.

**Before and after, the engine itself, 188 coins, 24 months:**

| | orders | PF | positive hours | positive days | net / drawdown |
|---|---|---|---|---|---|
| morning (floor 1.0, Relate up to 2 volumes, no Real) | 45,877 | 1.81 | 53.8 % of 104 | 53.9 % | 4.1 |
| floor 0.8, Relate up to 7 volumes, no Real | 46,493 | 2.00 | 56.2 % of 105 | 56.6 % | 6.2 |
| **shipped: half steps, Real after Block and Relate** | **37,128** | **2.06** | **61.6 % of 73** | **56.9 %** | **11.9** |

19 % fewer orders than in the morning and 73 instead of 104 hours with orders: the owner asked for the Real floor.

| TP % | orders | PF | 2025 | 2026 | without its best 3 days | chance of PF under 1 (days drawn anew) |
|---|---|---|---|---|---|---|
| 0.15 | 2,115 | 1.34 | 1.09 | 1.70 | 1.13 | 4 % |
| 0.20 | 2,377 | 1.26 | 1.42 | 1.13 | 0.98 | 18 % |
| 0.25 | 2,384 | 1.30 | 1.70 | 1.10 | 0.95 | 20 % |
| 0.30 | 4,828 | 1.49 | 1.65 | 1.35 | 1.06 | 7 % |
| 0.40 | 5,039 | 1.84 | 2.16 | 1.38 | 1.27 | 1 % |
| 0.50 | 5,110 | 2.15 | 2.43 | 1.77 | 1.47 | 0 |
| 0.60 | 5,113 | 2.09 | 2.57 | 1.75 | 1.51 | 0 |
| 0.80 | 5,132 | 2.53 | 3.19 | 1.98 | 1.77 | 0 |
| 1.00 | 5,030 | 2.92 | 3.42 | 2.43 | 2.13 | 0 |

**Real windows tried** (same entry, TP 0.15 up): after Block and Relate, direction, last 100 / 200 / 300 / 400: PF 2.00 / 2.06 / 2.03 / 2.00, positive hours 54.5 / 61.6 / 62.5 / 63.0 % (every TP from 0.15 % over 1 in each); per TP step last 60: 1.95, TP 0.15 0.96; per TP and SL last 20: 1.61, TP 0.15 - 0.25
under 1; the bare result per TP step last 60: 2.01, 52.8 % positive hours. TP 0.10 % behind the shipped gate: PF 0.86 on 1,136 orders. SL 0.35 % as a fourth stop: 50,379 orders at PF 1.99 with TP 0.10 in it, the same positive hours; more parts of the same entries, left out.

**Read with it.**
- Chosen on the 24 months it is shown on; about 20 gate settings were compared on them. No unread data is left for this entry.
- It trades on 58 days in 24 months. The three best days carry much of TP 0.20 and 0.25 %.
- Changing only which TP and SL are judged on paper moved the PF of the same rule from 2.00 to 1.78: differences of that size are noise.
- At one volume the same orders read 1.49 (TP 0.15 - 0.30) and 2.68 (from 0.40); with Block and Relate 1.39 and 2.32, for twice the net. They raise the net, not the PF. Before the Real gate was there, the same volumes on
  random orders of the same days did as well and 91 % of the extra came from three days: Relate finds better days, not better orders.

**24 hours, 100 coins, 10-second candles (up to 2026-12-31 17:05 UTC).** The shipped entry had **no signal**: the ten majors fell 0.78 % within three minutes at most, it needs 2 %. One candle over 100 coins takes 0.4 ms (largest 2.3 ms).
All other entries, 15 signals with and against x direction x 6 TP x 8 SL = 2,668 Sets on the 59 coins over the turnover floor, Base 0.8, Main 0.8, Real 1 after Relate up to 7 volumes:

| TP % | every order | executed | after Relate | positive hours |
|---|---|---|---|---|
| 0.10 | 0.28 - 0.30 | 0.37 | 0.38 | 1 of 23 |
| 0.15 | 0.36 - 0.40 | 0.47 | 0.48 | 0 of 24 |
| 0.20 | 0.42 - 0.47 | 0.51 | 0.53 | 0 of 24 |
| 0.25 | 0.46 - 0.52 | 0.56 | 0.59 | 0 of 24 |
| 0.30 | 0.50 - 0.56 | 0.62 | 0.64 | 0 of 24 |
| 0.40 | 0.56 - 0.62 | 0.69 | 0.68 | 0 of 24 |

169 of 1,522 Sets with 30 executed orders ended the day over 1. **That does not last:** the Sets over 1 in the first 12 hours read 0.49 in the next 12, those under 0.5 read 0.45. Each stage adds 0.02 - 0.05, none reaches 1.

**New indications.** 45 features Gate's candles do not hold (Binance trades, book depth, open interest, long / short ratios, price gap between the venues; 41 days, 24 coins a day): a boosted model trained on Jan - Aug, stopped on Sep - Oct,
read on Nov and Dec, 19 TP x SL cells, entry at the first trade three seconds after the candle or later: **0 of 19 over 1** (TP 0.10 0.33, 0.20 0.52, 0.30 0.57, 0.40 0.67 at best). Nothing was added.
**A trap:** with Gate's candle close as the entry the same features read up to 1.76. That close is an old last trade on thin coins; the next real trade already took half of the gap. Never use it as an entry price for them. The `flash`
entry was checked for it: at the next real trade 1.83 instead of 1.83, ten seconds later 1.95, at the worst price of the next ten seconds 0.83.

**Does a loss run say when to raise?** 71 million orders of ordinary days: the PF of the next order after 0 to 7 losses in a row is flat (TP 0.10 0.3, 0.20 0.45, 0.30 0.55, 0.40 0.62), 0 of 16,945 cells over 1. Raising until won: a net of zero needs
x 5.4 after each loss at TP 0.10 / SL 0.20, x 3.2 at 0.20 / 0.20, x 2.5 at 0.30, x 2.1 at 0.40. At TP 0.20 / SL 0.20, 98.3 % of the runs end in a win within six steps, with orders up to 336 volumes, and the PF is 0.44. On the flash entry the raise
helps because the entry wins without it.

**Live = replay** with these rules (`hour_live_sim.py --tf=-10`): 108 of 108 positions, none only on one side, no control faults, 20 exits at a slightly better or worse fill (at most 0.13 %).

**Checks:** `hour-sets.real-reads-results-after-block-and-relate` (every order against a plain reading), half steps in `a-sudden-fall-is-bought-as-coin-and-market-turn`, loss bands and stop-dependent volumes in `relate-goes-back-to-net-positive`,
nine more planted faults, all caught. Eight older ones no longer found their line after the rework of the hour books; they are repaired and caught again. Full regression 901 pass, 0 fail.

**Do not build again:** TP 0.10 - 0.40 % on ordinary days from trades, depth, open interest or venue gaps; switching on the Sets that won the last hours; raising by the length of a loss run.

## 1. The answer (first pass)

| | |
|---|---|
| TP 1, TP 2 | under PF 1 at every stop up to 4 x TP, with every entry tried. On paper only |
| TP 3 | 1.13 at stop 0.50 % after the three-minute fall, two years; one half-year at 0.90. Trades there only |
| TP 4, 5, 6, 8, 10 | 1.27 / 1.43 / 1.60 / 1.89 / 2.15 at stop 0.50 %, every half-year over 1 |
| Every hour positive | **not possible.** The entry that works needs the whole market to fall about 2 % within minutes: 104 hours on about 75 days in 24 months. 54 - 57 % of those hours are positive |
| Relate, Block | they make a winning entry earn more (section 4). They cannot turn a losing entry (section 3) |

## 2. The entry (`flash`, 10-second frame)

Long when, within the last three minutes, the median of ten majors had fallen 2 % and the coin 4 % over three minutes (`flash18x4`), or 2 % and 5 % over eight (`flash48x5`), on three times the coin's mean turnover, and both have turned on
this candle. 188 coins, Gate candles 2025-01 .. 2026-12.

**The rules were chosen after seeing this data.** A first version with a calm-market limit was written down before 128 unread coins of Jan - Nov 2025 were read, and failed there (TP 3 0.67, TP 4 0.73). The shipped rules use all data, no
unread data is left, and random entries of the same coins and days read 0.44 - 0.60. At 0.22 % cost TP 4 reads 0.85, TP 5 1.02, TP 10 1.72. Shorts after a spike: 0.77, on paper. Demo only until live orders agree.

**Lower stops** (every signal, PF; second line the worst half-year):

| TP \ stop % | 0.10 | 0.20 | 0.30 | 0.40 | 0.45 | 0.50 | 0.60 | 0.80 |
|---|---|---|---|---|---|---|---|---|
| 1 | 0.26 | 0.32 | 0.37 | 0.42 | 0.44 | 0.45 | 0.46 | 0.49 |
| 2 | 0.49 | 0.59 | 0.67 | 0.76 | 0.79 | 0.81 | 0.83 | 0.85 |
| 3, three-minute fall | 0.71 | 0.84 | 0.93 | 1.06 (0.83) | 1.11 (0.86) | 1.13 (0.90) | 1.15 (0.93) | 1.17 (0.97) |
| 4 | 0.82 | 0.97 | 1.08 (0.85) | 1.19 (1.00) | 1.24 (1.10) | 1.27 (1.14) | 1.27 (1.16) | 1.26 (1.16) |
| 5 | 0.95 | 1.13 (0.84) | 1.25 (0.98) | 1.37 (1.14) | 1.42 (1.24) | 1.43 (1.27) | 1.44 (1.30) | 1.41 (1.25) |
| 6 | 1.08 (0.77) | 1.29 (0.96) | 1.41 (1.11) | 1.54 (1.29) | 1.59 (1.39) | 1.60 (1.41) | 1.60 (1.43) | 1.57 (1.39) |
| 8 | 1.31 (0.89) | 1.54 (1.12) | 1.69 (1.31) | 1.82 (1.50) | 1.85 (1.58) | 1.89 (1.62) | 1.90 (1.70) | 1.87 (1.64) |
| 10 | 1.52 (1.05) | 1.80 (1.34) | 1.95 (1.56) | 2.08 (1.68) | 2.12 (1.74) | 2.15 (1.78) | 2.17 (1.83) | 2.13 (1.92) |

(Stops wider than 4 x TP are shown for TP 1 and 2 only; the engine has no such Set.) Shipped: stops **0.40, 0.45 and 0.50 %**, three partial positions per signal and TP step. All stops 0.10 - 0.80 are judged on paper.

## 3. The last 24 hours, 100 symbols, 10-second candles

The 100 most traded coins listed at BingX and Gate, 8,640 candles, about 24 h up to 2026-12-31 17:05 UTC. **The shipped entry had no signal**: the majors' deepest move within minutes was -0.81 %, it needs -2 %.

So every other entry was tried: for each of 12 cells (TP 1-4 x small, middle and widest stop) a gradient-boosted model over 42 features (moves of the coin, the market and Bitcoin over 10 seconds to one hour, range position, turnover,
candle shape), trained on 24 days Jan - Aug 2026, stopped on 10 days Sep - Oct, picked on 7 days Nov - Dec, and the 24 hours read once. About 3,000 candidates a day and cell, one position a coin at a time:

| TP | stop chosen on Nov/Dec | orders Nov/Dec | PF | orders 24 h | PF 24 h | positive hours 24 h |
|---|---|---|---|---|---|---|
| 1 | 0.40 % | 3,919 | 0.39 | 1,485 | 0.30 | 1 of 11 |
| 2 | 0.20 % | 3,389 | 0.56 | 1,667 | 0.43 | 3 of 13 |
| 3 | 0.80 % | 2,564 | 0.65 | 880 | 0.70 | 7 of 22 |
| 4 | 0.80 % | 2,871 | 0.72 | 723 | 0.84 | 8 of 21 |

(Positive hours are those of the hours in which the cell closed orders.) Every candle of the filter without a model: 0.28 - 0.67. TP 1 needs 86 % wins at its widest stop.

**Relate on all 17,912 orders of these 24 hours** (per Set, symbol, type and overall x Active 0 / 1 / 2 x ratio 0.5, ratio 1, back to net positive x volume limits x Auto or always; without Relate PF 0.49, 0 of 24 hours positive):

| | PF Nov/Dec | PF 24 h | positive hours 24 h | largest order |
|---|---|---|---|---|
| best with a volume limit (type, ratio 1, Auto) | 0.56 | 0.53 | 0 of 24 | x 5 |
| most positive hours with a limit, hindsight (Set, ratio 0.5) | 0.55 | 0.48 | 0 of 24 | x 3 |
| back to net positive without a limit, hindsight (symbol) | 0.64 | 1.88 | 19 of 24 | **x 93,000,000** |

The last row is what "always back to net positive" means on a losing entry: volumes no account and no order book can carry. With any limit it only multiplies the loss. This is why the raise is bounded and judged by itself.

## 4. Block and Relate, every relation on its own

**Block Auto** (`block.auto`, `sizes`, `ratio`): every size (stop distances in favour) x relation (all orders, type, indication, symbol, TP step and stop, Set) is a procedure of its own. It follows what that add would have brought every
order, made or not. All results of one hour count as one, because a burst closes dozens of orders at once. `ask` weak = runs while its own last results are under the PF (back to net positive), strong = while they are at or over it.
`votes` 0 = every relation that works gives its share of the volume. `ratio` "stop": 1 / (1 + size), an add never risks more than its order. Every size is a live position of its own (`...b1.5:@hour`).

**Relate -Overall** (`relate.relations`, `active`, `ratio`, `most`, `votes`, `raise`): per relation x Active the losses since the net was last at zero; the next orders open with what brings the open deficit back with one target, at most
`most` volumes on top; Active n = the first n losses raise nothing; only procedures whose raised part earned are opened. `raise` false = all of it is followed and judged, no volume changes. The older Relate per Set stays as it is.

Hourly book, a year (2024-11-20 .. 2025-12-01) and 66 coins that no setting was chosen on, two halves of 33 coins:

| | orders | PF | adds, PF | PF of the adds by quarter | positive hours | net / drawdown |
|---|---|---|---|---|---|---|
| A before (one add at 1.5) | 26,965 | 1.226 | 4,775, 1.33 | 0.87 1.09 1.36 2.21 | 40.7 | 1.5 |
| A Block Auto | 26,965 | 1.244 | 15,172, 1.60 | 1.28 1.00 1.45 2.69 | 40.6 | 1.5 |
| B before | 24,813 | 1.543 | 6,163, 1.95 | 1.22 2.98 2.09 2.12 | 38.9 | 2.8 |
| B Block Auto | 24,813 | 1.545 | 13,554, 2.53 | 2.34 4.54 1.70 2.41 | 40.2 | 2.8 |

**Relate back to net positive fails there**: the extra volume earned PF 1.00 and 1.23 (quarters 0.38 - 2.50), net / drawdown fell 1.3 -> 0.8 and 1.9 -> 1.6. On this book it is followed on paper (`raise` false). Block -Overall (on since
2026-12-26) earned 1.18 and 1.79 with its extra volume.

**5-minute book, 59 unread coins, Jun - Nov 2026: PF 0.74** on 22,731 orders (quarters 0.91 0.40 1.01 0.70), 0.71 with one add and Block -Overall, 0.77 with Block Auto alone. No add or raise mends that. On the 60 large coins it had read 1.39.
It keeps running on the demo as decided on 2026-12-25; this is the figure to weigh that with. Block on the 30-minute book: a TP Set with a stop as wide as its target never gets one stop ahead, so there is no add.

Flash, 188 coins, 24 months, the engine itself (`scripts/flash_replay.py`):

| | orders | PF | positive hours | positive days | adds | net / drawdown |
|---|---|---|---|---|---|---|
| stop 0.50, no raise | 15,359 | 1.682 | 55.8 % of 104 | 59.2 % | 0 | 3.0 |
| + Relate -Overall | 15,359 | 1.816 | 54.8 | 59.2 | 0 | 3.2 |
| + Relate, Block Auto, Block -Overall | 15,359 | 1.793 | 56.7 | 59.2 | 1,468 | 3.4 |
| stops 0.40 / 0.45 / 0.50, no raise | 45,877 | 1.654 | 54.8 | 55.3 | 0 | 2.9 |
| **the same with all three (shipped)** | **45,877** | **1.814** | 53.8 | 53.9 | 3,359 | 4.1 |

Shipped PF per TP step: 3 1.15, 4 1.32, 5 1.54, 6 1.79, 8 2.09, 10 2.41. The Relate and Block values of this book were picked out of 512 settings on the same data: read them as in-sample. The three stops cost two positive hours
of 104 against one stop at 0.50; they were taken for the three times as many positions the owner asked for. The drawdown in volumes is 4.4 times that of the first row.

## 5. Live = replay, and one defect

`scripts/hour_live_sim.py`, the real trader over a stub venue on recorded candles: hourly 85 positions (30 of them Block sizes), 10-second 108, 5-minute 5: none only live, none only in the replay, every position with its own working stop.
Differences are fills at a gap (at most 0.11 %); the four on the hourly run are there without Block too.

**Defect fixed:** a position younger than 180 seconds that the venue no longer listed stayed in the book until it was three minutes old, whatever its own stop or target said. On hourly candles that never mattered. A 10-second position often
lives under a minute: its slot stayed taken and every cycle asked the venue to close what was gone. It is booked at once when its own order reads as filled (`Pulse.book_own_fill`); without that proof the 180 seconds stand.

## 6. Memory and speed of the hour books

The windows an order is judged by are looked up once per Set and kept, paths that begin with the same stages share their tapes, figures are built when asked for. Equality of old against new: every order, volume, window and report hashed.

| 20 coins | time before -> after | memory of the book | kept state file |
|---|---|---|---|
| x02 hourly, 5,000 candles | 20.2 -> 16.5 s | 132 -> 74 MB | 22.7 -> 10.3 MB |
| x01 hourly, 5,000 candles | 26.1 -> 23.7 s | 142 -> 85 MB | 24.8 -> 12.4 MB |
| x02 30-minute, 6,000 candles | 17.2 -> 13.4 s | 104 -> 59 MB | 16.6 -> 8.2 MB |
| x02 5-minute, 40 coins, 20,000 candles | 7.7 -> 8.3 s | 1 -> 1 MB | 4.3 -> 4.2 MB |

The stable volume-shock setup (default lanes, no overlay) on 75 of its 80 reference coins and 8,657 of its 17,983 hours, the rest is not on this machine: 67,543 orders identical, time the same within the noise (four runs each 9.8 - 13.6 s against
8.8 - 16.2 s): it has one path, the gain comes with many. `--check` against the recorded reference itself was not possible here.

Start of the 10-second book on live Gate candles, 72 coins: 83 -> 50 s.

## 7. Do not build again

Entries for TP 1 and 2 under the 4 x TP cap from price, turnover, market and Bitcoin moves on 10-second candles (12 cells, 42 features, 0 over 1). Recovery volumes on a losing entry, with or without Active. Relate back to net positive on
the hourly and 5-minute books. A calm-market limit on the flash entry.

## 8. Checks

New checks (`hour-sets.block-sizes-run-only-where-they-work`, `relate-goes-back-to-net-positive`, `every-block-size-is-a-position-of-its-own`, `shared-beginnings-count-as-each-path-alone`, `a-young-position-is-booked-by-its-own-fill`, beside those
of the flash group) and 30 planted faults, all caught. Two survived at first: an add beyond the stop it had just moved, and an order on paper that reached the last tape; the checks read those cases now.
Not touched: the Axis windows of the older Sets.
