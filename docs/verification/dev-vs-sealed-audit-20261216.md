# Development vs sealed audit of shipped settings (2026-12-16)

Read-only. No setting, overlay or engine file was changed and nothing was re-run: every figure is copied from a record in `CLAUDE.md`
(date given per row). Executed PF / orders; "dev" = development window, "sealed" = held-out window.
Rule applied (CLAUDE.md 2026-11-15): a setting passes only if it beats the alternative on dev AND sealed, and among passers the
one with more orders is preferred. Weak = sealed gain inside the noise (about +-0.1 at 50-130 orders).

## A. Passes both windows

| Setting | Without (dev / sealed) | With (dev / sealed) | Orders | Note |
|---|---|---|---|---|
| Block rounds, relation step, counts 1+2, ratio 1.0, Auto (11-15 b) | 1.630 / 1.019 | 1.669 / 1.152 | 694 dev, 392 sealed parents | Passes. Sealed still near 1; dev drawdown 20.7 -> 34.8. |
| Auto SL range (11-14 l) | 0.962 / 0.890 | 1.054 / 1.082 | 130 -> 127 dev, 62 -> 51 sealed | Passes; 18 % fewer sealed orders, 4-symbol sample. |
| Owned Auto-PF floors (11-15) | 1.054 / 1.082 | 1.154 / 1.082 | 127 -> 123 dev, 51 sealed | Weak: sealed unchanged. |
| Axis prev 4 only (11-15) | 1.054 / 1.082 | 1.227 / 1.084 | 121 dev, 51 sealed | Weak: sealed +0.002. Older all-four Axis was 1.000 / 0.783 (worse on both). |
| volumeByKind trail 2, exit 0.5 (11-15 b), volume-weighted | 1.054 / 1.082 | 1.264 / 1.533 | same orders | Passes, but a size tilt chosen with sealed visible; drawdown 20.9 -> 22.6; live x02 only 0.505 -> 0.648. |
| Signals 1 / 5 min entry vs default 5 / 15 (11-14 h) | 0.663 / 0.650 | 0.909 / 1.224 | 88 / 71 | Better than the default, but dev is still under 1. |

## B. Shipped but fails the rule (candidates to revisit)

| Setting | Evidence | Why it fails |
|---|---|---|
| `trailTimeExit` false (11-15) | with exit 1.054 / 1.082, without 1.028 / 0.881 | Worse on both; shipped on the owner's instruction, revert = true. |
| DCA on behind Axis, x02 (11-14 f, 11-15) | 10 arms; best dev 1.055 vs 1.054, sealed 1.046 vs 1.082 | No arm better on both; kept by "run always all". |
| Signals sources kept (11-25) | macd 0.64 / 1.41, bb-bounce 0.66 / 1.18, ema-cross 0.76 / 1.22, ema-trend 1.45 / 0.83 (dev / late) | Each is above 1 on one part only, so none passes dev AND late; only the removed ones were clearly worse. |
| Pause auto (11-02) | first read 0.796 / 151 and 0.848 / 102 vs off 0.572 / 294 and 0.540 / 227; later re-measure auto 0.351 / 313 vs off 0.568 / 464 | Sign flipped on the corrected simulator, and auto has fewer orders both times. Owner default. |
| Axis all-four on other overlays | 1.000 / 0.783 vs no Axis 1.054 / 1.082 | Worse on both; x01 / x02 now use prev 4, check the Bybit overlays and presets. |

## C. Not shipped or off, correctly (no arm beat the current setting on both)

`execGateN` 10 / 15 / 20 / 25 / 30 (best 15: 1.669 / 0.957 vs off 1.630 / 1.019), Relate (162 of 810 better on both, none without a raise of
about one position), `lastNBasis` count (dev better, sealed worse), `axisDisjoint`, relation lanes, group gate, trailing arms to 3.2 %,
TP steps to 50, slow reversion packs, adaptive follow / invert, hold Auto.

## D. Development only, sealed never read (cannot be judged)

Scratch off (0.584 / 199 vs 0.406 / 284), `rankByLane` (0.406 vs 0.351), Auto min PF (0.879 / 165 vs 0.584 / 199 and 0.953 / 81 vs 0.426 / 96),
Base window 50 / 25 (rankings flip between universes), step floor ratio 0.2 (ratio 0.5 executed 0.520 vs 0.351), `minPfStepAutoLow` 1.02.

## E. Gap observed outside the settings

| Run | Dev / selection | Held-out | Orders |
|---|---|---|---|
| Stable-B-01 direct post-Base, six compound choices | PF 1.473 - 1.614 | PF 0.300 - 0.454 | 68 - 88 closes |
| Stable-02 replay, 30 symbols | hour 1 PF 1.111 | 3-hour PF 0.778 (hours 0.508 / 1.118 / 1.414) | 72 -> 193 |
| Selection PF vs delivered (2026-11-02 audit) | 1.75 - 2.11 | 0.91 - 0.93 | pooled |
| Live x02 (11-15 audit) | simulated 0.38 | live 0.53; 0.507 per close on 284 | 82 / 284 |
| indication sweep (11-27), best frozen profile | 2.929 | 2.182 holdout, 9 of 72 hours profitable | 90 |

## F. Findings

1. Only Block rounds and Auto SL range pass cleanly and neither is above about 1.1 on sealed. No shipped setting delivers a sealed PF clearly above 1.
2. Three shipped settings fail the rule and are there by owner instruction (`trailTimeExit` false, x02 DCA, pause auto). Each is one key to revert.
3. Most evidence is 4-symbol, 50-130 order windows. A sealed gain under +-0.1 there is noise, so rows marked weak should not be read as a pass.
4. The dev-sealed gap is largest where selection is widest (B-01: 38 M configurations, 1.47 -> 0.32).

## G. Proposed next steps (none started)

1. Re-run the three rule failures and the section D settings on one fresh 50-symbol window with a frozen dev / sealed split, reporting orders.
2. Add a "weaker half" report to `trade_sim` (executed PF of each chronological half, minimum 60 closes, 20 per half) as the ship criterion.
3. Ask the owner whether to revert `trailTimeExit` and x02 DCA, which the data does not support.
