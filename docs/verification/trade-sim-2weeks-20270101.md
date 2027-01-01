# Trade sim, two weeks, 100 coins (2027-01-01)

Owner: "Do 2 weeks trade sim with 10p symbols and enabled configs.. show detailed html results and stages and tp steps and additional strategies details." ("10p" read as 100.)
Paper only; no setting changed, nothing was started. Page: `reports/trade_sim_2weeks_100coins_20270101.html`.

## 1. What ran

- Window 18 - 31 December 2026 (UTC). 100 coins by turnover before 13 November, so fixed before the window; the 10-second book has the 97 of them Gate lists.
- Engine and overlays of `main` after PR #266. x02's five books (1 h, 30 min, 5 min on paper, 1 min, 10 s), built like `HourLive.configure` builds them; x01's agreement books (1 h, 30 min) beside them.
- Candle books read the history live reads (hourly two years, 30 min 120 days, 5 min 35, 1 min 14); the 10-second book June to December (June and July only warm it). Cost 0.12 % an order.

## 2. Result (open orders marked at the last close; net and drawdown in order sizes)

| book | orders | positions | PF by volume | PF equal positions | PF closed only | net | drawdown |
|---|---|---|---|---|---|---|---|
| 1 h | 11,091 + 1,598 Block adds | 1,928 | 0.83 | 0.78 | 0.72 | -401 | 919 |
| 30 min | 5,730 | 1,047 | 1.19 | 0.99 | 1.28 | 215 | 482 |
| 1 min | 49 | 35 | 2.21 | 1.74 | 2.21 | 0.9 | 0.2 |
| 10 s | 0 | 0 | - | - | - | 0 | 0 |
| all | 16,870 + 1,598 | 3,010 | **0.95** | **0.85** | 0.89 | **-186** | 827 |

- 6 of 14 days up; 58 of 100 coins fell (median -1.9 %). 4,709 orders were open at the end; peak open volume 41,678 order sizes.
- x01's agreement settings on the same coins: PF 1.45 on 473 positions (1 h 1.12 on 176, 30 min 1.60 on 297), net 5.8, 8 of 14 days up.
- The volume strategies lowered the result on the hour book: one volume PF 0.85, what -Overall added 0.64, what the Block sizes added 0.75. Relate and Axis only watch on the candle books.
- TP steps: the 30-minute book may open steps 50 / 75 / 100 only (executed PF 0.15 / 1.22 / 1.23); every step from 1 to 100 reads under 1 on paper. The same on the 1-minute book's steps 1 - 10.
- 10 s: one day of signals (20 December, 420 paper orders, all out by their stop), none executed, also with seven months of warm-up.

## 3. Limits

- **No day of the window was unseen by today's settings.** It says what they do on it, not what to expect.
- Entries at the candle's close, stops at their level or the gap. No request-rate or margin limit on the candle books. No random-entry control in this run.

## 4. Checks

- Every executed candle-book order walked again on the raw candles (`scripts/audit_candle_books.py`): 34,757 orders in five books, 0 differ. No Set opened a coin it still held.
- 10 s: `scripts/flash_audit.py`, the second book without the engine's code, June to December: 17,812 orders, no difference in orders, volumes, exits, results or Block sizes.

## 5. Again

```sh
python3 scripts/candle_books_sim.py --data DIR --config server/pulse/overlay-bingx-x02.json --tf 60 --out h60.pkl --start 2026-12-18 --end 2027-01-01     # also 30, 5, 1; x01: 60, 30
python3 scripts/candle_books_sim.py --data TAPES --config server/pulse/overlay-bingx-x02.json --tf -10 --out h10.pkl --start 2026-12-18 --end 2027-01-01 --months 202606,202607,202608,202609,202610,202611,202612
python3 scripts/two_week_report.py --data DIR --main h60.pkl,h30.pkl,h5.pkl,h1.pkl,h10.pkl --agree x01_60.pkl,x01_30.pkl --out data.json
python3 scripts/books_report.py data.json reports/trade_sim_2weeks_100coins_20270101.html
```

DIR as `scripts/fetch_candle_books.py` writes it; TAPES as `scripts/flash_replay.py --fetch` writes it, with Gate's names for the 1000x coins (PEPE, BONK, SATS) and their prices scaled to ours.
