# Seven weeks, 100 coins, the candle books (2027-01-01)

Owner: "Do trade sim 7 weeks and 100 symbols with performing indications and strategy configs.. show detailed html and multigraph." (Longer than the one-month / three-day rule for tests, on the owner's explicit request.)
Public market data and paper replays only, no connection was started and no setting was changed. Page: `reports/candle_books_100sym_7w_20270101.html`.

## Setup

- Window 2026-11-13 00:00 to 2027-01-01 00:00 UTC, 49 days. The 100 coins with the highest turnover in the 20 days BEFORE it (500 of 521 contracts had at least 45 days of candles). Delisted coins are missing.
- The engine's own `HourBook` with the shipped x02 `hourSets` (hour, 30, 5 and 1 minute), cost 0.12 % per order; and the x01 settings (`agree` 90 / 45 with `agreeLanes`), one volume a position, on the same 100 coins.
- Units are order sizes (1 = the size of one order). Every chain that passed counts one volume; a Block add is an order of its own. Equity is marked every hour, open orders included.
- **The settings had seen these weeks up to 2026-12-25.** Only the days from 2026-12-26 are new to them.
- Not in it: thin books, delay, margin, liquidation, minimum sizes; the classic 1-minute Set grid (off on x02; 80 coins did not fit into memory on 2026-12-25).

## Results

| book | PF by volume | PF, positions of equal size | positions | net | deepest drawdown | most volume open | PF after funding | days in plus |
|---|---|---|---|---|---|---|---|---|
| All books | 1.31 | 1.11 | 10,870 | 8,473 | 16,421 | 211,938 | 1.32 | 23 of 49 |
| Hour | 1.37 | 1.19 | 4,863 | 7,431 | 15,016 | 194,192 | 1.37 | 24 of 49 |
| 30 min | 1.16 | 1.05 | 3,942 | 1,017 | 2,218 | 25,836 | 1.17 | 25 of 49 |
| 5 min | 1.02 | 0.92 | 1,233 | 10 | 232 | 3,494 | 1.01 | 15 of 48 |
| 1 min | 1.45 | 1.39 | 832 | 16 | 5 | 107 | 1.43 | 19 of 28 |
| **x01 agreement** | 1.32 | 1.35 | 1,556 | 16.8 | 7.4 | 167 | 1.33 | 30 of 49 |

PF by week of entry:

| | 13 Nov | 20 Nov | 27 Nov | 4 Dec | 11 Dec | 18 Dec | 25 Dec |
|---|---|---|---|---|---|---|---|
| All books | 5.63 | 1.13 | 2.20 | 0.75 | 0.48 | 0.75 | 1.05 |
| Hour | 6.35 | 1.07 | 2.37 | 0.66 | 0.22 | 0.70 | 0.82 |
| 30 min | 3.78 | 1.63 | 1.18 | 1.06 | 0.63 | 0.75 | 1.62 |
| 5 min | 2.93 | 0.49 | 4.07 | 0.63 | 1.12 | 2.22 | 0.07 |
| 1 min | 0.90 | 1.43 | 1.96 | 1.68 | 2.13 | 0.13 | 0.90 |
| x01 agreement | 4.33 | 1.06 | 1.19 | 1.25 | 1.11 | 1.27 | 1.63 |

- **Direction.** BTC -30.9 %, the median coin -30.2 %, 93 of 100 coins lower. Short PF 1.50 (52,730 orders), long 0.65 (12,375).
- **Concentration.** PF without the best coin 1.26, without the best 3 coins 1.18, without the best 5 coins 1.13, without the best 10 coins 1.03, without the best entry day 1.17, without the best 3 entry days 0.94. 59 of 99 coins in plus.
- **Agreement, the same.** PF without the best coin 1.28, without the best 3 coins 1.23, without the best 5 coins 1.19, without the best 10 coins 1.10, without the best entry day 1.24, without the best 3 entry days 1.10.
- **Days from 26 December.** All books 1.03 by volume (4,140 orders), agreement 1.68 (128). Six days: no evidence either way.
- **Groups by volume.** signals 1.94, indications 1.90, steps 1.16, micro 1.48, climax 0.49, shock 0.89, Block add 0.79.
- **Agreement by book and direction.** 30 min 1.46 (1,235), Hour 0.93 (395), short 1.57 (1,105), long 0.88 (525).

## Against random entries

Ten random entries per position with the same direction, stop, target and hold; positions of equal size.

| | positions | executed | other coin, same minute | same coin, other time |
|---|---|---|---|---|
| x02 Hour · long | 1,221 | 0.59 | 0.39 | 0.78 |
| x02 Hour · short | 3,642 | 1.51 | 1.41 | 1.64 |
| x02 30 min · long | 398 | 1.35 | 1.06 | 0.74 |
| x02 30 min · short | 3,544 | 1.02 | 1.03 | 1.31 |
| x01 agreement Hour · long | 250 | 0.55 | 0.43 | 0.91 |
| x01 agreement Hour · short | 71 | 6.62 | 3.51 | 1.58 |
| x01 agreement 30 min · long | 239 | 1.45 | 2.76 | 0.56 |
| x01 agreement 30 min · short | 996 | 1.46 | 1.76 | 1.16 |

Read: an entry rule is worth something only above BOTH. A control on the same coin in the same WEEK was tried first and dropped: the signal picks the week because the coin moved, so a random entry before the move collects it.

## Checks

- Every executed order was walked again on the raw candles by a program without the book's code (`scripts/audit_candle_books.py`): 160,822 orders in six runs, 0 differ. No Set opened a coin it still held.
- PF and hourly equity of the books recomputed by a plain second reading: equal to the digit.
- Paper orders are kept as tallies per Set and stage: the figures equal those with every row kept (hour, 30 and 5 minutes, both overlays).
- `scripts/regression/run.py`: 862 pass, 25 fail; the same 25 fail on a clean checkout of main (32c7b358), and CI shows the same 25.
- After PR #263 reached main (none of these checks fails there): the hour book and both 30-minute books repeated on the merged engine with the run's own settings (the overlays of 32c7b358) give the same rows to the last digit (26,868, 26,371 and 87,354).
  x02's settings of today differ (5-minute book on paper, a 10-second book, Block sizes): take the overlays from 32c7b358 to repeat this report.

## Again

```sh
python3 scripts/fetch_candle_books.py --out DIR --start 2026-11-13 --end 2027-01-01 --rate 20 --jobs 24
python3 scripts/fetch_funding.py DIR
python3 scripts/candle_books_sim.py --data DIR --config server/pulse/overlay-bingx-x02.json --tf 60 --out x02_60.pkl     # also 30, 5, 1; x01: 60, 30
python3 scripts/audit_candle_books.py --data DIR --config server/pulse/overlay-bingx-x02.json --in x02_60.pkl --sample 1000000
python3 scripts/candle_books_figures.py --data DIR --main x02_60.pkl,x02_30.pkl,x02_5.pkl,x02_1.pkl --agree x01_60.pkl,x01_30.pkl --fresh 2026-12-26 --out figures.json
python3 scripts/candle_books_report.py --figures figures.json --text text.json --out report.html
```

Times on 4 cores: candles about 12 minutes, hour book 4 - 5, 30 minutes 3, 5 minutes 15 seconds, 1 minute 19.
