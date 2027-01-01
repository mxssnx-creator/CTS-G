# Ordinary progress: every TP step on 1-minute candles (2027-01-01)

Owner: "continue work on ordinary progress .. all TP steps", "max 3 months, usual 3 weeks, 30 symbols .. 1min timeframes .. correct computations and every result".
Page: `reports/ordinary_progress_20270101.html`. Demo overlays only; no engine was started.

## Setting

1-minute candles without gaps, four periods of three weeks (A newest: 11 - 31 December 2026, then B, C, D back to 9 October), 30 coins each, by the turnover of the week before the period, seven days of
history in front. Coin groups: ranks 1 - 30 (d), 31 - 60 (e), 61 - 90 (f). Cost 0.11 % an order.

## 1. Every order computed again

`scripts/order_audit.py` walks every paper order again from the raw candles without the engine's exit code: **13,457,007 distinct orders of period A, none wrong** (one tie: the low was exactly the stop).
It found what the engine and the plain walk agreed on and is still wrong: without `trailOnClose` a trailing stop raised by a candle is booked at the stop although the candle closed beyond it,
a price that was gone. 4 % of the trailing orders, 0.40 % too good each; PF of all trailing Sets 0.94 -> 0.92, of arms up to 0.7 % 0.84 -> 0.80. The desk default had the key, the demo overlays did not; they do now.
**x01's overlay does not have it either** (another session runs it, not touched).

## 2. The ordinary entries are random entries

The general, indications and Short Range signals against as many entries at random minutes, same coin, side and exit: 0.60 / 0.61, 0.82 / 0.79, 0.99 / 0.94 and so on for each pack, side and exit.
With fixed targets the PF before cost is 1.00 at every step. PF per step (periods A - C, step 1 to 32): 0.33 0.49 0.59 0.66 0.71 0.74 0.79 0.81 0.83 0.86 0.87 0.89 0.90. No window, size or stage can repair entries without information.

Also read, and not followed:
- **Windows by side or step on such entries:** the best one (step + side, last 8,000 at PF 1, orders that run on) read 1.26 / 1.04 / 1.08 on D, C, B and 0.89 on A, where the market turned.
- **158 rules** (momentum, breaks, sweeps, pull-backs, turnover bursts, market and relative moves): against random entries of the same side, 7 were better on both sides of B and C; about 10 would be by chance. Shorts looked good only because the market fell.
- **The 1-hour book on the 30 largest coins:** delivered orders PF 0.27 / 1.12 / 0.75 / 0.56 (D, C, B, A; 49, 32, 147 and 54 entries, 400 days of history). Its entries with every TP step: no better than random.

## 3. What holds: against a move of hours, on its first turn

Two of those seven also held on both sides of the unused periods A and D. The clearer one is a plateau, better with a larger move (4 to 12 hours, two to four standard deviations).
Fixed then: **a move of 4 or 8 hours of more than three standard deviations (1-minute, over a day) and at least 1 %, entry against it on the first candle that closes beyond the candle before it.**
Read once on coins 31 - 90: 8 hours at three deviations 1.08 1.67 1.23 1.82 and 0.84 1.15 1.07 1.38, random entries 0.62 - 0.99.

**Exit, every TP step 1 to 32:** with a fixed target steps 1 - 7 stay under 1 here too (0.29 - 0.85 at step 1 - 5). An order that does not close at its target but trails from there on, 2 % behind (or the distance of its
target when that is more), is over 1 at every step. The stop is at most 4 targets, 2 at steps 7 - 12, 1 above, never over 2 %, the cost on top: the cap holds. 1 %, 2 % or 3 % behind, one or two days: no difference that matters.

**Stage:** a Set trades while its last 10 results are under PF 1. Every length from 3 to 30 does nearly the same (1.46 - 1.64 against 1.25 without); a strong window would be wrong (0.92).

## 4. In the engine

`rebound` of the 1-minute frame (`hour_book.rebound_of`), a group of its own, absent = no Set. Replayed by the engine with the demo's settings:

| coins | D | C | B | A | all | orders |
|---|---|---|---|---|---|---|
| 1 - 30 | 2.58 | 2.59 | 1.77 | 1.33 | 1.82 | 14,661 |
| 31 - 60 | 1.46 | 1.96 | 2.04 | 1.75 | 1.76 | 11,515 |
| 61 - 90 | 0.70 | 1.06 | 1.63 | 1.35 | 1.12 | 15,807 |

**All: PF 1.51 (1.50 by volume) on 41,983 orders of 5,885 entries; each entry counted once 1.35; 153 of 218 days and 53 % of 1,671 hours positive; without the best day of each cell 1.10.** Long 1.76, short 1.33. All signals on paper, no stage: 1.21.
With 0.05 / 0.10 / 0.20 % more cost an order: 1.42 / 1.34 / 1.20.

| TP step | 1 | 2 | 3 | 4 | 5 | 6 | 8 | 10 | 12 | 16 | 20 | 25 | 32 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| before (section 2) | 0.33 | 0.49 | 0.59 | 0.66 | 0.71 | 0.74 | 0.79 | 0.81 | 0.83 | 0.86 | 0.87 | 0.89 | 0.90 |
| now | 1.24 | 1.41 | 1.46 | 1.45 | 1.54 | 1.56 | 1.48 | 1.54 | 1.55 | 1.47 | 1.57 | 1.78 | 1.65 |

**Limits.** One entry opens up to 13 orders, so the orders are not independent. D on coins 61 - 90 lost. All steps trail at least 2 % behind: a small step differs by its thin stop and its early trail, it does not take 0.1 % and leave.
The stage was chosen on all twelve cells; the rule itself was read on coins 31 - 90 once. Twelve weeks, a falling and a turning market. Demo until live orders agree.

## 5. Live

`scripts/hour_live_sim.py --tf 1`: 33 positions, entry, exit and reason as in the replay. It had shown two defects, both for every book:
- **A working stop was moved away from the price.** When the price came within 0.15 - 0.2 % of it, the distance a venue asks of a NEW stop was applied to the one that worked, and it was replaced by a wider one (7 of 18 positions, up to
  0.15 % worse). `Pulse.looser`; the check of the controls leaves a working stop alone as well. x01 runs the old code until it is updated.
- An order of `rebound` stopped within 30 seconds banned its coin for 30 minutes (`hour_live.quick`), which its replay does not.

Checks: `hour-sets.a-move-of-hours-is-traded-against-on-its-first-turn` (857 signals and 460 orders against a plain reading), `hour-sets.a-working-stop-is-never-moved-away-from-the-price`,
`trader.lanes-every-paper-order-comes-out-again-without-the-engines-code`, `logistics.the-demo-books-a-trailing-stop-at-a-price-that-was-there`; 13 planted faults (`rebound:`, `stops:`), all caught.
