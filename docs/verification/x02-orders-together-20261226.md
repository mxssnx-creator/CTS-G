# x02: orders of one candle together, forgotten fills, size (2026-12-26)

Demo connection x02 only (100 symbols, TP steps from 1). x01 was not started or changed from this session.

## 1. Orders of one candle open together

| Before (live closes since 2026-12-25) | |
|---|---|
| first order after a 1-minute candle | 21.4 s (median) |
| each further order | 1.5 s (1 min), 2.1 s (5 min), 1.7 s (30 min) |
| most orders of one candle | 18 (1 min), 41 (5 min) |

The order path allows 2.4 requests a second in our client and one order took two (entry, stop / target), so sending in parallel alone would not have helped much. `order_group.Together` stands in for the
client while a group of up to 10 due orders opens. `Pulse.place` runs in a worker for each, only the one that holds the turn runs, and it gives the turn away only while it waits for the venue. Entries and
stop pairs that wait at the same moment share a batchOrders request of up to five orders. A refused order concerns only itself, a batch refused as a whole goes one by one, an answer that is
lost is looked up by its id and never sent again, margin under way is reserved. Stub venue: seven orders in two entry requests, the same parts, stops and targets as one by one.

**Live, 04:00:17 UTC:** four AERO orders of the hourly book were in the book within 0.21 s and all had their stop at 04:00:18. One by one that took 1.5 - 2.2 s for each. Accounts with little margin (under 8 USDT of room) and Bybit open one by one as before.

## 2. Fills of our own that nobody was charged with

VIRTUAL, 00:51 UTC: the stops of five parts fired within a second. One part got a second stop because the order list was up to a second old; that stop took a sibling's quantity. Two parts then read as
closed by hand: unscored, and the side rested 240 minutes. Now the list is read again (at most 0.2 s old) before a stop is replaced beside other parts, and a filled stop or target of ours that no part was
charged with (last 15 minutes, since the start of the engine) explains a vanished part with its real price.

`sync_own_fills` asked for the order list without a start time. BingX then answers with orders of the day before (newest 09:10 UTC, 18 hours old), so it never saw a new fill. It asks for the last ten minutes now.

## 3. Closed from outside

At 03:31:31 UTC seven market orders without a client id closed every x02 position within one second, both sides of CATI included. The engine has no call that does this. The engine recorded 27 parts as
`stale-unverified-exit` (priced by the ticker, not scored), and symbol and direction rest 240 minutes.

## 4. Live against the replay (since 2026-12-25 18:00 UTC)

| Book | due | opened | closed in both | remark |
|---|---|---|---|---|
| 1 hour | 19 | 3 | 1 (live -5.35 %, replay -5.00 %) | 15 of the missing ones fell into the time x02 was stopped (until 22:52) |
| 30 minutes | 28 | 8 | 0 | same; entry on average 0.04 % better than the replay |
| 5 minutes | 4 | 0 | 0 | |
| 1 minute | 0 | 0 | 0 | the 39 live positions are of the looser gate that was replaced at about 01:07 |

Since x02 runs again (22:52 UTC) one due order is missing: VIRTUAL long at 01:00 (30 minutes). The part that wrongly read as closed by hand at 00:51 (section 2) had banned the symbol.

One pair closed on both sides is no evidence in either direction.

## 5. Size

The volume factor is at its minimum (0.05). An order was 50 USDT because the demo account holds 470,000 VST; `sizePctOfBalance` 1.06 -> 0.21 makes it 9.87 USDT.

## 6. No orders after the restart (owner 03:49 UTC: "no orders yet .. fix performance issues")

All four books stepped on every candle; nothing was refused. The 1-minute book was silent since the strict gate of the steps (about 01:07), the hour before it had opened 24.

**Where the time goes (1 minute, 100 coins):** settling 2.0 s, asking for the candles 2.0 s (all there and final at the first request), the book 0.01 - 0.06 s, a wait of up to 1 s in the loop, now 0.2 s. The engine uses 9 % of one core.

**Micro gates, 14 days to 2026-12-25, 100 coins, 8 days before them, cost 0.12 %, no slippage:**

| Gate | orders | a day | PF | week 1 / 2 | without the best coin | positive hours |
|---|---|---|---|---|---|---|
| on paper, no gate | 258,800 | | 0.99 | | | |
| symbol last 300 >= 2.0, set last 5 < 1, symbol + side last 10 < 1 | 419 | 30 | 1.57 | 2.23 / 1.23 | 1.33 | 21 of 40 |
| symbol last 300 >= 2.0 | 1,969 | 141 | 1.24 | 1.53 / 1.00 | 1.17 | 30 of 77 |
| **symbol last 300 >= 1.2, symbol + side last 10 < 1** | 23,208 | 1,658 | 1.08 | 1.08 / 1.07 | 1.04 | 151 of 323 |
| side last 1,000 >= 1, signal + side last 300 >= 1.2, symbol + side last 10 < 1 | 14,693 | 1,050 | 0.99 | 0.80 / 1.11 | 0.94 | 102 of 235 |

**The third one on stretches not used for the choice: 14 days before 0.97, 90 days before 0.87, 180 days before 0.86, the year before 0.87** (26,000 - 30,000 orders each). It has no edge. It runs on the live demo overlay only, as a third
path beside the two strict ones, so that live orders can be compared with the replay at about 10 USDT each. It is not a default in the repo and nothing for real money.

**04:06 UTC, the first ten due orders were refused by our own reads:** ten orders opening together each asked for the account's positions; BingX closed that list for five minutes, and without it nothing may open.
Two defects: every order of a group read the account for itself (now one read answers all that ask at the same moment, `Together._once`), and the end of the ban came in a form that was not read
("retry after <ms> (in 211s)"), so it was asked again every 8 s (`FastBingX._trip`). Check `hour-sets.a-group-asks-for-the-account-once`, two mutants caught.

## 7. Micro: fewer orders, several lanes, Block / DCA / Relate -Active (owner 04:09 - 04:14 UTC)

**The lanes count right and independently.** Four chains with different scopes at once, 25 coins, ten days of real 1-minute candles, 14,650 orders: 0 verdicts differ from a plain recount (lists and slices), 0 differ between a chain alone and beside the other three.
(A close books after the entries of its own candle; a recount that books it before gets 1,246 other verdicts.)

**Nine chains on five stretches of 14 days** (100 coins; two coin groups; 0 / 60 / 90 / 180 days back): none holds over 1. The best is "symbol last 300 >= 1.5, symbol + side last 10 < 1" with a third lane "the last 4 orders of the symbol all lost":

| Stretch | live gate until now (>= 1.2, no third lane) | >= 1.5 | >= 1.5 and 4 losses in a row |
|---|---|---|---|
| newest, 100 coins (used for the choice) | 1.08 / 23,208 | 1.22 / 11,764 | 1.28 / 5,110 |
| 60 days back, other coins (choice) | 0.87 / 26,522 | 0.95 / 9,488 | 1.07 / 3,991 |
| 90 days back (choice) | 0.87 / 29,509 | 0.87 / 11,283 | 1.00 / 4,182 |
| 180 days back (**not read before**) | 0.86 / 28,096 | 0.96 / 8,684 | 0.94 / 3,199 |
| newest, other coins (**not read before**) | not run | 0.85 / 9,364 | 0.72 / 3,790 |

All five: PF 1.02 on 20,272 orders (290 a day), 440 of 994 hours positive. **On the two unread stretches the third lane made it worse**, so it is no edge and no default. It replaced the previous demo gate in the live x02 overlay only: better on all four stretches both were
read on, a sixth of the orders. Patterns, sides, stops or coins chosen on three stretches read 0.31 - 1.33 on the other two, mostly under 1.

**-Active** (the first 2 - 4 losing steps are counted and not raised), 100 settings on each of three stretches, on that chain: Relate 0 of 40, Block 0 of 40, DCA 0 of 20 keep the PF of the plain orders on all three. Without the third lane Relate reaches 13 of 40 (symbol,
Active 2, x 2.5: 1.26 / 1.00 / 0.94 against 1.22 / 0.95 / 0.87), at 2.2 - 2.4 times the volume and about twice the drawdown: the gain is the choice of orders after a run of losses, which the third lane gives without a larger volume. Nothing switched on for Micro.

## 8. Relate and Block -Overall (owner 04:26 - 04:38 UTC)

**Relate** (`relate`, `hour_book._Relate`): every losing Exec order of a Set raises its next ones by a ratio, until a win brings that Set back to net plus; each Set on its own; `active` skips the first losses; `auto` picks 0.25 / 0.5 / 1 / 1.5 by the Set's own last 100 orders or none.
**Block -Overall** (`overall`, `hour_book._Overall`): indication, type, symbol + direction + step and all, each x block counts 1 - 6, are 24 procedures of their own per group, always followed on paper. Auto: a procedure adds volume only while the newest 30 orders it had raised read PF >= 1.
**On by default since the owner's word** (absent = on, `false` = off; not on an account with `agree`, which opens one volume whatever is raised). Only "type" (type and direction) raises.

Micro, "symbol >= 1.5, 4 losses" chain, five stretches of 14 days (0 / 60 / 90 / 180 / 0 days back):

| | PF per stretch | net %, sum | drawdown, mean | volume |
|---|---|---|---|---|
| plain | 1.28 1.07 1.00 0.94 0.72 | 507 | 747 | 1.0 |
| Block -Overall | 1.34 1.07 1.22 0.92 0.65 | 2,555 | 1,418 | 1.69 |
| Relate, Auto | 1.25 1.16 1.00 0.88 0.72 | 1,867 | 1,243 | 1.60 |
| **both (x02 now)** | 1.30 1.13 1.19 0.88 0.66 | 3,915 | 1,800 | 2.29 |

Without the 4-losses lane Block -Overall is at least as good on all five (1.22 0.97 0.97 0.97 0.89 against 1.22 0.95 0.87 0.96 0.85; net -1,203 -> +1,798). Without Auto none of 180 settings helps. The engine itself gives the same (two stretches: 1.27 -> 1.30, 1.00 -> 1.19).
**Two of five stretches get worse, and a stretch under PF 1 loses more with a larger volume.**

**General (hourly) orders**, 60 coins, two years in four parts: plain 1.15 1.50 0.95 1.47; Block -Overall "type", one level: 1.06 1.57 0.97 1.42, net 110,783 -> about 140,000, drawdown 19,353 -> about 28,000. More net, not a better PF; on because the owner asked for it, one level only.
Checks `hour-sets.relate-raises-after-every-loss-of-its-own-set`, `hour-sets.block-overall-judges-every-relation-and-count`, six mutants caught.

## 9. Auto lanes at Base, even volumes, a stood-still engine, why an order was not mirrored

Owner: "Add at stage Base additionally a intelligent auto calc system for last N lanes creation additionally and parallely for Pause, Next logics", "Update Axis vol ratios to take overall
effect .. increase vol ratios of performing configs which have high pf but less orders". Engine runs on two years of hourly candles, volume-weighted PF of four quarters and in total, after 100 days:

| Coins | plain | Block -Overall | Block -Overall + Auto lanes | even volumes (first form) |
|---|---|---|---|---|
| 20 (a) | 0.63 2.69 1.50 1.24 / 1.39 | 0.59 2.68 1.46 1.42 / 1.41 | 0.60 2.60 1.46 1.43 / 1.41 | 0.55 2.60 1.33 1.07 / 1.24 |
| 20 (b) | 0.73 1.58 1.66 1.55 / 1.37 | 0.65 1.50 1.60 1.59 / 1.35 | 0.66 1.50 1.59 1.59 / 1.34 | 0.61 1.64 1.39 1.55 / 1.31 |
| 20 (c) | 0.69 1.51 0.94 1.11 / 1.03 | 0.59 1.55 0.96 1.14 / 1.03 | 0.59 1.55 0.96 1.14 / 1.03 | 0.64 1.46 0.80 0.97 / 0.93 |
| 20 (other) | 1.10 1.54 1.23 2.18 / 1.54 | 1.15 1.49 1.44 2.38 / 1.65 | 1.15 1.48 1.44 2.37 / 1.65 | 0.80 1.72 1.27 1.70 / 1.42 |
| orders | 142,817 | 142,817 | 165,864 | 142,817 |
| net / sum of drawdowns | 22,157 / 9,065 | 31,837 / 12,163 | 32,171 / 12,331 | 25,400 / 17,160 |

* **Auto lanes (`auto`)**: 160 windows (scope x length x weak or strong x Pause x Next) followed on every order; each day, per group and direction, the best one of the last 30 days, over 1 in both
  halves of them, is the Base lane of one more path (then: all Sets' last 5 under PF 1). 16 % more orders at the same PF, not a better one. On for the hourly book of x02. An order that only an Auto
  lane opened is neither raised by Block -Overall nor judged by it: before, those orders changed the verdicts and group four fell from 1.65 to 1.51. On the Micro tapes it does not work
  (newer halves 0.80 - 0.85): off there.
* **Even volumes (`even`)**: the offline study that looked good counted each order once; in the engine an order stands for up to 44 paths. The engine's figures are the table above: worse in most
  quarters. It counts volume now; the best of 48 settings (signal + stop + side, last 100, at most x 2) reads 1.38 1.35 1.03 1.56 against 1.39 1.37 1.03 1.54 with net x 1.23 and drawdown x 1.14, and
  with the two others 1.42 1.36 1.00 1.52 instead of 1.41 1.34 1.03 1.65. Built, checked, **off**; it ran on x02 for ten minutes without opening an order.
* **Defect: the hour books stood still after a restart (04:40 - 04:46 UTC).** The kept book was marked with the file on disk, not with the rules the process had loaded; with `hour_book.py` changed under
  the running engine the old book passed as the new one's. The mark is of the loaded rules now (`hour_live.RULES`).
* **`notMirrored` says why** (`execution.mirror.why`) and counts an order once; before, an order due for five minutes counted five times and nothing said which of 28 places had refused it.

Speed: 160 windows one by one made the book 7.7 times slower under the profiler; as one bank per scope with shared sums the replay takes 10.9 s instead of 8.3 s (17.5 s before), same bits on 29,226 orders.
