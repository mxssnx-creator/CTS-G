# Steadier hours, back to net positive: partial exits, Block lanes, Relate, DCA (2027-01-01)

Demo overlays only (`overlay-bingx-x02.json`, `overlay-bybit-x02.json`). **Nothing was started.** Page: `reports/steady_hours_20270101.html`.
Trade sims: 1-hour book, 18 months to 31 December 2026. Three groups of coins: **100** the settings were chosen on, **77** that were read along the way, **330** no setting had seen (read once, at the end, in three runs of 110).
Every figure counts each part of an order at the candle it left, in volumes for the same loss at the stop.

## 1. What came out

| | parts of orders | PF | positive hours | positive days | net | largest drawdown |
|---|---|---|---|---|---|---|
| 100 coins (chosen on), before | 144,674 | 1.66 | 42.3 % | 43.9 % | 39,878 | 3,092 |
| **100 coins, after** | 119,426 | 2.38 | 73.7 % | 56.6 % | 71,871 | 2,119 |
| 77 coins, before | 79,836 | 1.30 | 40.6 % | 37.9 % | 9,865 | 2,290 |
| **77 coins, after** | 64,441 | 1.45 | 73.3 % | 52.8 % | 14,173 | 2,494 |
| 330 coins (unseen), before | 206,388 | 0.92 | 38.0 % | 36.0 % | -7,328 | 8,958 |
| **330 coins, after** | 107,931 | 1.04 | 69.3 % | 47.4 % | 1,826 | 4,507 |

What Block lanes and Relate add, the same orders (each run started from empty lanes here, so the last line is a little better than the book itself):

| | parts of orders | PF | positive hours | positive days | net | largest drawdown |
|---|---|---|---|---|---|---|
| 100 coins, no raise | 119,426 | 2.65 | 71.8 % | 53.1 % | 37,874 | 1,392 |
| 100 coins, Block lanes | 119,426 | 2.40 | 73.5 % | 55.5 % | 54,739 | 1,303 |
| 100 coins, Relate | 119,426 | 2.54 | 72.7 % | 54.8 % | 46,961 | 1,143 |
| 100 coins, both | 119,426 | 2.37 | 73.7 % | 56.2 % | 63,826 | 1,708 |
| 77 coins, no raise | 64,441 | 1.47 | 71.1 % | 48.5 % | 6,827 | 975 |
| 77 coins, Block lanes | 64,441 | 1.47 | 72.3 % | 50.6 % | 10,700 | 1,817 |
| 77 coins, Relate | 64,441 | 1.52 | 72.0 % | 50.4 % | 9,798 | 1,275 |
| 77 coins, both | 64,441 | 1.50 | 72.9 % | 51.9 % | 13,670 | 2,278 |
| 330 coins, no raise | 107,931 | 1.18 | 67.3 % | 45.8 % | 4,255 | 2,098 |
| 330 coins, Block lanes | 107,931 | 1.11 | 68.3 % | 46.3 % | 3,896 | 2,891 |
| 330 coins, Relate | 107,931 | 1.13 | 67.8 % | 46.3 % | 4,020 | 2,462 |
| 330 coins, both | 107,931 | 1.09 | 68.7 % | 46.7 % | 3,661 | 3,538 |

- **Hours and days**: 38 % -> 69 % and 36 % -> 47 % on the 330 unseen coins taken as one account.
- **PF on the 330 unseen coins: 0.92 -> 1.04.** That is about break even. Two of the three runs are over 1, one is under 1.
- **Every hour and every day positive is not reached by any setting measured.** The share of positive hours rises mostly because an order takes small gains early; the share says how often, not how much.
- **On the unseen coins the raises cost money**: without any raise the PF is 1.18 and the net 4,255, with them 1.04 and 1,826, for 2.0 points more positive hours and 1.7 points more positive days, at twice the drawdown. On the 100 and 77 coins they earned. The owner accepted that ("Drawdowns can grow, important is continuous back to net positive").

## 2. Block steps (`overall`, every relation x block count x -Active a lane of its own)

Owner: "Block counts 1-12 .. like block count 4 .. 4, 4, 4 (3 steps) = 12 pos .. each to further increase vol related to previous .. and keep it at the last one until net positive", "up to 6 steps", "type -Active means to skip the first N steps", "optimal auto calcs (related to SL and prev processed and risk)".

A lane counts the processed orders of its Set in blocks of N. A block that leaves it behind is a step, won or lost (`steps` "block"); the next block opens with more. At most six steps; the last volume stays until the lane is net positive at the volumes it really opened.
-Active lanes (`active` [0, 1, 2]) skip their first one or two steps, with six steps after them. Only a lane whose own last 100 raised orders paid adds volume; an order gets the mean of the lanes that raise it (`full`).

`grow` "auto": the volume of a step is what one more block of the lane's usual orders needs to earn the open loss, never less than the step before. `risk` 60: an order and its raise lose at most 60 % of one volume's value at the stop,
so a 3 % stop may open 20 volumes and a 12 % stop 5. **Without that limit one lane asked for eleven million volumes and the book lost everything**; "auto" therefore always has one (40 when none is named).

**What the lanes read**: on the 100 and 77 coins the added volume earns at every count (PF 1.4 - 1.7) and step. **On the 330 unseen coins it reads under 1 at every count and step** (0.87 - 0.98), and a loss stretch comes back less often the longer its block is (64 % at a count of 1, 33 % at 12).

**Before**: counts 1 - 6, one step, one volume, shared by all counts, so an order got a sixth. `_Round` stepped up only after a block that lost by itself.

The same rule is in the 1-minute engine (`server/pulse/block_rounds.py`, `blockRounds.grow`, counts 7 - 12 when named, its own ceiling `maxMult` up to 32) and in the desk. There it is off: the 1-minute Sets open nothing on the demo, and a setting without `grow` behaves as before.

## 3. Relate (`relate`)

Before, it was followed on paper. Now each Set asks its own open loss back (`relations` ["set"]), actives 0 - 2, last 100 samples, only while its longest run of losses in the last 20 is at most 4.
- `usual`: what a win brings back is read from the Set's own newest winners. Before, a whole stop distance was assumed; a trailing order that gives parts away early earns far less, so the loss was never asked back in full.
- `risk` 60 as above, `most` 20 volumes. Each Set alone was better than every pooled relation (six relations together: PF 1.43, each Set 1.52 on the 77 coins).

## 4. What opens and closes an order

- `confirm`: an order waits up to three candles for a close between 0 and 0.1 stop distances in its favour. Signals it does not open still teach the windows.
- `half`: a fifth leaves at 0.5, 1 and 2 stop distances, the rest trails. (The owner chose the part at 2; the two earlier ones were added for the negative days.) Of a Block add 90 % leaves at 0.1.
- Block adds at 0.5, 1, 1.5, 2, 3 stop distances with twice the volume; after two lost adds of an indication the next one grows by half a volume up to two (`active`).
- `dca` at stage Real: 0.25 and 0.5 stop distances against the order, half a volume, only while the adds of type, symbol and Set paid.
- Twelve indications that had been on paper open orders again; the rule was PF 1.3 or more and four of five quarters on the 100 coins.
- 30-minute book on paper, as decided.

All of Axis, Block, Relate and DCA read and touch only orders that passed every stage; no Base pool teaches them. Checks `hour-sets.what-works-on-an-order-works-at-stage-real`, `hour-sets.block-overall-learns-only-from-orders-that-opened`.

## 5. 10-second book (24 months, 41 days with orders, in-sample)

| | PF | positive hours | positive days | net | largest drawdown | live estimate PF, hours |
|---|---|---|---|---|---|---|
| before | 5.96 | 71.6 % | 59 % | | | 10.05 |
| + DCA | 5.95 | 73.0 % | 61 % | 8,160 | 111 | 10.36, 70.0 % |
| **+ Block lanes (risk 4), adds x 4: shipped** | **5.96** | **74.7 %** | **66 %** | 11,041 | 181 | 10.43, 73.2 % |
| the same with risk 6 | 5.77 | 74.7 % | 66 % | 11,186 | 206 | 9.84, 71.8 % |
| the same with Relate per Set | 5.66 | 74.7 % | 68 % | 11,271 | 238 | 10.09, 71.8 % |

Relate keeps its setting there.

## 6. Checks

- **All settings take effect**: `hour-sets.every-shipped-setting-takes-effect` changes each of the 274 settings of the five shipped books on its own; the rules the engine runs by change every time. A key nobody reads is found.
- `hour-sets.each-block-count-steps-up-until-it-is-net-positive`, `hour-sets.relate-asks-for-what-a-win-brings`, `block_structure.block-rounds-grow-step-by-step-until-net-positive`: every volume of every order again in plain code, and worked by hand. 16 planted faults, all found.
- `scripts/flash_audit.py`, the second book without the engine's code, knows lanes and DCA: 41,739 orders of December 2026, 0 differ, 0 statistics differ.
- Live = replay (`hour_live_sim.py`, 1 hour): 87 of 87 compared positions the same, 7,581 stop and target orders audited, 0 faults.
- x01's hourly book: the same bits (`21a32e21e49b8051`); the old x02 settings too, apart from the new field `steps` in the report.

## 7. Not again

- A lane volume without a risk limit.
- Relate over all relations together, more than 60 % risk (hours + 0.1, drawdown + 20 to 40 %), six relations raising lanes at once (PF 1.41 against 1.47).
- Twelve steps: no better than six.
- Fixed TP steps on 1-hour candles (all under 1 on paper), funding, new listings, 4 - 12 h trend, Micro on 5- and 15-minute candles (random shorts as good), an automatic return of the 30-minute book.
- Reading positive hours as an edge: on the 330 unseen coins 69 % of the hours are positive at a PF of about 1.
