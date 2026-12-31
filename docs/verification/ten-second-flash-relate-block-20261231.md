# TP steps 1-4 on 10-second candles, Block and Relate per relation, speed (2026-12-31)

Owner: "Make TP 1-4 fully work", stops 0.10 - 0.80 % in 0.05 steps on Gate's 10-second candles, "max SL ratio related to TP: 4 (additionally to costs)", answered **"Cap is absolute"**; Block and Relate for every size,
relation, type and Set on their own with auto evals, back to net positive, +Active; "fix all mem and performance issues"; then "trade sims by the 10seconds gate.io frames over 24 hours with 100 symbols", "optimize for lower SL values".
No engine was started. Only the demo overlays (`bingx-x02`, `bybit-x02`) got new settings; x01 is unchanged.

PF = gains over losses of the closed orders after costs (0.12 %). TP and SL are the named distance plus the cost once.

## 1. The answer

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
