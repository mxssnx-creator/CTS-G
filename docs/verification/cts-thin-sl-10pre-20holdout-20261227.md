# CTS-G thin SL and Exec End audit

## Scope and method

The x01 Set grid now includes SL/TP ratios 0.10, 0.15 and 0.20 alongside
0.25, 0.50, 0.75, 1.00 and 1.25. The Set SL grid applies across TP steps 1–32;
the offline study below screened steps 1–15 and the six pinned Stable-03 Micro
signals at steps 1–3. The simulation also evaluated all 150 End / Pause / Next
combinations (windows 1–6, Pause 1–5, Next 1–5), plus End Off.

Each study used one-minute USD-M candles, ten days for prehistory and training,
and the following twenty days as an untouched holdout. The October archive had
15 complete symbol tapes; November had 30. The entry and exit model charged
5 bp taker on both sides and assumed zero slippage. One open trade per symbol
and three total were allowed. The engine's separate Base-only TP1–4 caps are
shipped in x01, but this custom study uses its own fixed research stage floors;
its PF results do not directly validate those x01 cap values. The engine unit
and regression checks cover the actual Base-cap semantics.

## Holdout results

| Sample | End Off orders / PF / net / DD | Positive hours | Positive End lanes | Train-selected End lane's holdout |
|---|---:|---:|---:|---|
| October, 15 symbols | 487 / 0.902 / -19.285% / 53.663% | 138 / 480 | 0 / 150 | E1/P3/N3: 232 orders, PF 0.689, net -36.996%, DD 50.613% |
| November, 30 symbols | 537 / 0.861 / -28.744% / 53.784% | 152 / 480 | 20 / 150 | E4/P5/N3: 145 orders, PF 0.999, net -0.049%, DD 22.044% |

November's best holdout-only lane was E1/P5/N3 (149 orders, PF 1.315, net
+17.352%, DD 13.067%, 53 positive hours). It was not the training-selected
lane. Choosing it after seeing the holdout would leak test results into
selection. October had no positive holdout lane at all. The lane search
therefore does not support a reliable enabled default; x01 keeps the 150
choices available but disables them by default.

These positive-hour counts also show that a positive aggregate result did not
mean every hour won. No hourly-success guarantee follows from these replays.

## Review artifacts

- [October 15-symbol interactive holdout](../../reports/cts-15symbol-10pre-20test.html) includes each lane, every four-hour interval and its config / TP / SL detail.
- [November 30-symbol interactive holdout](../../reports/cts-30symbol-10pre-20test.html) includes the same detail.
- The adjacent `*-configs.csv`, `*-steps.csv`, `*-four-hour.csv` and `*-results.json` files hold the tabular config metrics, TP-step counts, hourly bins and full payloads.
- [15-symbol method and data hashes](../../reports/cts-15symbol-10pre-20test-results.json) and [30-symbol method and data hashes](../../reports/cts-30symbol-10pre-20test-results.json) record the source archives and fee assumptions.

No 100-symbol 20-day archive set was available for a completed replay. These are
offline candle simulations, not exchange fills. The x01 service was not running
in this workspace.
