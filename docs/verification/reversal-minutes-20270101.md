# Reversal sources, Auto minimum PF with proof, 90 days on 1-minute candles (2027-01-01)

Owner: "auto calc min PF for each coordinations and Source, Symbol, Type and eval by last N 12", "Auto PF nicht benutzen wenn nicht effektiv oder zu wenige samples, defaults fallback nutzen", "add new Signal sources, remove non
performing .. trailings with no TP caps", "tests over max 3 months and usual over 3 weeks and with 30 symbols .. 1min timeframes". Demo overlays only (`bingx-x02`, `bybit-x02`). Page: `reports/reversal_minutes_20270101.html`.

## 1. In short

`scripts/minute_sim.py`: the book decides, every position is computed again on 1-minute candles without its code. 30 coins with the most turnover BEFORE the window, 2026-10-03 to 2027-01-01, no minute missing, 0 orders over 0.05 % from the book.

| | x02 until today | main alone | now |
|---|---|---|---|
| PF, 90 days | 0.974 | 1.445 | 1.28 |
| PF, four stretches of 21 days, newest last | 0.239 / 2.474 / 1.03 / 0.54 | 1.09 / 2.293 / 1.692 / 0.395 | 1.423 / 1.153 / 1.5 / 1.058 |
| net per drawdown (marked every minute) | -0.04 | 0.56 | 2.9 |
| volumes opened | 107476 | 47600 | 55767 |
| positive days / hours | 35.2 / 40.3 % | 54.8 / 74.6 % | 63.3 / 67.1 % |

"now" = main's rules (`confirm`, `half`, `majority`, `dca`, lanes, Relate) for the trend groups, and the reversal group beside them. Main alone has the higher PF and more positive hours over the 90 days, and lost in the newest stretch.

**Not reached:** every day positive, almost every hour positive. **The newest 21 days are not unseen any more**: the reversal bundle was read on them once (1-hour 1.14, 4-hour 1.47), the rolling bars, sizes, the paper list and the combination with main came after. BTC fell from 84,800 to 49,400 in the window.

## 2. Reversal sources

- 62 sources (30 new) x 3 ranges x 15 / 30 / 60 / 240 minutes x 20 trailings. Random shorts read up to PF 6.8 in the first 69 days: only long and short weighed alike says anything. Only reversal sources were over zero in all three parts.
- **They need no turnover** (`groups.reversal.volumes` [0]); with the book's 5 x mean, rsi-reversal had 96 orders instead of 670.
- **`-x4`: bars of four candles that end on every candle.** Cut by the clock, wick-reject read 0.77 / 1.34 / 1.92 / 1.22 for the four cuts. Rolling 1.25 - 1.36.
- On: rsi-reversal, bb-bounce, trend-reversal-impulse, trend-reversal-structure; reclaim, structure, wick-reject, range-sweep as -x4; medium and long, stops 3 and 5 %. rsi-reversal-x4 stays off (0.96 / 0.99).
- The group earns when the trend groups lose and the other way round (21-day stretches 1.40 / 0.73 / 1.55 / 1.26). `size` 5 against 0.25: net per drawdown 0.09 -> 2.98 on the older 69 days.
- **On paper:** atr-thrust, bb-walk, cci-trend, conf-breakout, converging, direction, donchian, ema-cross, ichimoku, obv-trend, reg-trend, squeeze: under 1 in two of the first three stretches and in all three together; the newest stretch went 1.014 -> 1.045 with it.

- **`direct`** "parts": its orders open at once, without `confirm` and `majority`, and keep `half`. Under all of main's rules the group read 0.926; direct and whole 1.213 (book PF 1.295, hours 53.3 %), direct with parts 1.187 (book 1.28, hours 67.1 %): chosen for the hours and days. Live, orders of both kinds
  with one entry and stop are one family of positions; only the volume of the others is parted when `direct` is true.

## 3. Auto minimum PF (`groups.<name>.autoPf`)

Last 12 results per source, type and source x type, two of three agree. What was learned holds only when both halves of the past hold 20 results of it, earned, and beat the default by 5 %; else the default holds. On for shock, indications and
signals (older 69 days: 1.023 -> 1.147, drawdown - 22 %), off for reversal (1.08 -> 1.01). With main's rules, same book without it: PF 1.286 against 1.295, drawdown 29,372 against 20,524, newest stretch 0.988 against 1.035. The first version without that proof lost on the newest 21 days (signals 1.23 -> 0.76). The classic stage grid had such a proof already (`auto_set_pf.fit`);
the older step path has it now (`minPfStepAutoProof` 20, `set_engine.proven_floor`).

## 4. Trailing without a TP cap

None of 31,839 trailing orders ever reached the outer exit (100 % long, 50 % short): there is no cap in effect. `target` false changed PF by 0.000. Moving the stop every minute instead of every hour: the same within 0.02.

## 5. Live

- **Defect:** the stop of ATH fired in the second it was replaced; the close sent after it read "No position to close" and the symbol rested four hours as closed by hand. Our own fill is asked first now (`Pulse.market_close`).
- The trader against the replay (`hour_live_sim.py`, 8 coins, 100 candles, a restart in the middle): 476 of 476 positions, 4 differ by at most 0.09 %, quantities asked = opened, 52,953 control orders without a fault. 85 more closes are parts of orders still open at the end: the book alone counts the same 85.

## 6. Not again

Fixed 4-hour bars; an excess over random entries of the surrounding days (it knows the future and favours every reversal); a hedge with BTC and ETH (one source of 62 over zero after cost); equal day budgets for the reversal group.
