# CTS-G x01 · 30 December 2026

See [the matched sizing, trend and rest trials](X01-RELATIONS.md) for the subsequent comparison against 54174451.

The 28-Set profile increased simulated entries and profit factor (PF) on the three-day and seven-day windows. It traded less on the other five windows. Both older ten-day checks lost money. Five extra basis points per round trip make the 7-day and 30-day results negative. These measurements do not establish profitability or a reliable advantage out of sample.

## Matched replays

Each comparison uses identical closed 1-minute BingX candles within its row, the same symbol order, three days of warm-up, two available positions, one position per symbol and direction, and a 0.10% round trip. End times are exclusive UTC, all in 2026. Warm-up does not consume slots. Default lists use the first N symbols in the overlay. Longer windows use the first N complete histories in overlay order. The 100-market 30-day and November 27 baskets match. Their two recently listed replacements differ from the 3-day basket. Each run starts flat. Rows overlap and must not be added together.

PF uses volume-weighted winning returns divided by absolute losing returns. Only settled trades count. Drawdown (DD) is the biggest drop in cumulative weighted price returns in base notional units, with simultaneous settlements grouped. It is not a USDT balance or an account percentage. Open P&L, liquidation, funding, exchange minimums, network latency, depth and intrabar slippage can change actual results. The extra-cost column subtracts 0.05% from each closed return with entries held fixed.

| End UTC | Markets × days | Entries before → after | Closed before → after | PF before → after | DD before → after | After PF +5 bp | Positive hours / hours with closes |
|---|---:|---:|---:|---:|---:|---:|---:|
| Dec 30 03:33 | 100 × 3 | 81 → 83 | 79 → 81 | 1.979 → 2.058 | .033 → .040 | 1.720 | 25/38 |
| Dec 30 03:33 | 15 × 21 | 178 → 100 | 178 → 100 | 1.192 → 1.684 | .112 → .087 | 1.455 | 51/75 |
| Dec 30 07:45 | 200 × 7 | 210 → 240 | 208 → 239 | .840 → 1.027 | .210 → .158 | .866 | 58/114 |
| Dec 30 07:45 | 100 × 30 | 768 → 642 | 768 → 640 | .892 → 1.069 | .591 → .336 | .941 | 212/363 |
| Nov 27 07:45 | 100 × 14 | 379 → 325 | 377 → 325 | .899 → 1.059 | .351 → .203 | .918 | 105/164 |
| Nov 10 07:45 | 100 × 10 | 225 → 212 | 225 → 210 | .789 → .542 | .231 → .528 | .466 | 64/126 |
| Oct 28 07:45 | 100 × 10 | 202 → 199 | 202 → 199 | .893 → .933 | .183 → .127 | .763 | 66/105 |

The baseline is d34f3a58. The first 63-Set attempt returned 0.863 on the November 27 check. The November 27 and December results subsequently informed selection, including the seven-day period originally reserved for testing. They are development evidence. November 10 also informed rejected alternatives. The unchanged 28-Set profile failed the October check. Multiple comparisons, correlated exits, overlapping assets and a current-symbol basket introduce selection bias.

## Earlier positive results and branches

Each cell gives unique entries, closed trades and PF. Both time windows end Dec 30 at 03:33 UTC. The legacy adapter imposes the same two-slot and one-per-symbol-side limits, preserving each revision's breadth rule, guard, sizing and book order. It estimates strategy opportunities without an order book. The two older Stable branches pass timestamp-first rows to a five-column library, shifting OHLCV inputs. Their historical formulas are preserved for measurement only. Earlier revisions can also use longer Axis histories than the current three-day limit.

| Revision | 100 markets × 3 days | 15 markets × 21 days |
|---|---:|---:|
| Stable-03 · 881d33f6 | 178 / 176 / 1.112 | 740 / 738 / 1.091 |
| Stable-03-top# · ba1353c4 | 136 / 135 / .626 | 597 / 595 / .937 |
| Stable-03# · 1b9ea02f | 79 / 77 / 1.563 | 180 / 180 / 1.326 |
| Stable-03# · 13cec7ff | 79 / 77 / 1.905 | 180 / 180 / 1.350 |
| Stable-03# · d34f3a58 | 81 / 79 / 1.979 | 178 / 178 / 1.192 |
| Signed lanes | 83 / 81 / 2.058 | 100 / 100 / 1.684 |

## Entry lifecycle

- One Set fixes the source, parameters, timeframe, direction, mode, TP step, stop ratio, trailing scheme and hold. An early expiry has a distinct Set ID. A Set may enter on multiple symbols.
- The worker merges independent symbol batches before running each Set through the native evaluator. Only completed outcomes available by the entry timestamp update statistics. Simultaneous entries cannot read one another's outcomes.
- The long gate is bypassed or checks the last 4, 8 or 12 positive-average observations. Its accepted positions supply a separate per-symbol sequence to Last, Pause and Next. Each long setting has one direct route plus six Last lengths × two signs × eleven rules. The 532 choices run concurrently as logical paths. Pause skips and Next accepts the next 1–5 eligible opens from a matching trigger, including that open. No extension occurs while a span is active. Zero is neither sign.
- Each Main history accepts only that path's own positions. Real and Exec use linked 4, 8 or 12 close windows. Each child records only qualifying parent entries, at their eventual close. End checks 5, 10, 20 or 25 Exec closes. The path PF and drawdown-time tests pool only matching Set and rule evidence across symbols. An unresolved drawdown counts toward the 18-hour limit. Rolling gate evidence is recalculated at each eligible open. Histories are reconstructed from the current and preceding two UTC days, so boundary changes can retire old triggers.
- The selected Set must also pass the existing 25-close PF check, prior-hour floor, local Block support, Axis and live guards. A bar exceeding a 1.25% high/low range in the preceding five minutes disqualifies an entry. For simultaneous candidates the lower sum of TP step and maximum hold in hours comes first, then higher closed PF, Top book order and symbol. Top does not multiply size. Several qualifying windows cannot create duplicate orders.
- The live checks reject stale or drifting prices before allocating slots. They recheck the quote after leverage confirmation and reserve only affordable size. Estimated order notional stays capped at 4 USDT. Time exits run from the signal boundary. The first partially held live candle is excluded from trailing updates. The simulation assumes entry at its open, so stop and trailing executions can diverge.
- The worker reports per-cycle Set, step, signal, path and slot counts. Main counts rules and later counters count qualifying windows, up to three per rule. Path totals overlap. A zero between timeframe boundaries is normal. The 200 × 7 run saw 26,973 raw candidates, 9,867 after lane and initial PF eligibility and 240 occupied slots over the week. Direct, Last, Pause and Next supported 405, 589, 2,406 and 3,317 window votes among executed trades. Every reported entry had a path. No replay exceeded two simultaneous positions.

## Research and calibration

The [intraday momentum and reversal study](https://www.sciencedirect.com/science/article/pii/S1062940822000833) motivated testing both directions. [BingX's TP/SL FAQ](https://bingx.com/support/articles/21627055198873/) describes execution limitations. Neither source supplies these performance figures.

The new families cover pressure return, channel failure, shock retreat, range drive, RSI reclaim, dry retest, wick continuation and flow consensus. The initial 55,296 variants use integer TP steps 1–70 plus 2.5 and 3.5, 5/10/15 minute frames, two lookbacks, both sides, follow/fade and four exits. No unfiltered variant met all raw thresholds. A separate staged search tested shortlisted exits, earlier signals, 60/120/240 minute holds and short trailing variants. The 10-second test verifies frame handling only. All performance figures here use one-minute candles.

The fit compares six End/PF choices on chronological 8/8/7-day slices after three warm-up days. Each candidate requires at least 20/10/10 closes with PF above one on every slice and pooled PF above 1.10. The score rewards the weakest slice and its sample size. Top requires at least 1.10 on every slice. End and PF defaults are frozen per exact Set after fitting. Re-running the fit on 100 markets reproduced 26 chosen rows. The two 5-minute TP4 s-failure exits use the first 15 markets. The confirmation field stores candidate count and PF on Nov 27's basket before competition for slots. It exceeds 1.25 per active row. This is different from realized portfolio PF per step. No candidate for TP1 met the final selection standard.

## Portfolio breakdown

Each result lists entries, closes and weighted PF. PF is undefined without losses. A dash means no entries. All approved lanes compete at the same two-slot limit.

| TP step | Sets | End counts | Min PF choices | 200 × 7 | 100 × 30 |
|---|---:|---|---|---:|---:|
| 2 | 1 | 25 | 1.0 | 54 / 54 / 1.812 | 73 / 73 / 0.755 |
| 3 | 2 | 10 / 20 | 1.0 | 37 / 37 / 0.814 | 63 / 63 / 1.075 |
| 4 | 4 | 5 / 10 | 1.0 / 1.1 / 1.2 | 51 / 51 / 0.852 | 199 / 199 / 0.928 |
| 5 | 2 | 20 | 1.0 | 46 / 46 / 0.951 | 68 / 68 / 0.938 |
| 6 | 3 | 10 | 1.0 / 1.2 | 19 / 18 / 0.61 | 77 / 77 / 0.67 |
| 7 | 1 | 10 | 1.2 | — | 8 / 8 / 0.473 |
| 8 | 5 | 5 / 10 / 20 | 1.0 | 9 / 9 / 2.166 | 44 / 44 / 0.855 |
| 9 | 5 | 5 / 10 | 1.0 | 7 / 7 / 2.059 | 21 / 21 / 1.481 |
| 12 | 1 | 25 | 1.0 | 10 / 10 / 0.763 | 33 / 33 / 1.228 |
| 15 | 2 | 5 / 10 | 1.1 / 1.2 | 1 / 1 / undefined | 27 / 25 / 1.057 |
| 55 | 2 | 5 | 1.1 | 6 / 6 / 4.58 | 29 / 29 / 2.14 |

| Group | 200 × 7 | 100 × 30 |
|---|---:|---:|
| Long/General | 5 / 5 / 3.15 | 23 / 23 / 1.927 |
| Long/Top | 1 / 1 / undefined | 6 / 6 / 3.108 |
| Medium/General | 10 / 10 / 0.763 | 33 / 33 / 1.228 |
| Medium/Top | 17 / 17 / 2.191 | 100 / 98 / 0.976 |
| Micro/Top | 91 / 91 / 1.198 | 136 / 136 / 0.936 |
| Short/General | 51 / 51 / 0.717 | 125 / 125 / 1.373 |
| Short/Top | 65 / 64 / 0.907 | 219 / 219 / 0.693 |

| Signal | 200 × 7 | 100 × 30 |
|---|---:|---:|
| micro:s-failure:16 | 52 / 52 / 1.108 | 113 / 113 / 0.767 |
| micro:s-failure:20 | 38 / 38 / 0.743 | 126 / 126 / 1.33 |
| micro:s-failure:24 | 64 / 64 / 1.346 | 119 / 119 / 0.534 |
| regime:channel-failure:16 | 11 / 11 / 0.877 | 39 / 39 / 1.547 |
| regime:shock-retreat:16 | 3 / 3 / 6.977 | 27 / 27 / 1.281 |
| regime:shock-retreat:8 | 13 / 13 / 0.91 | 89 / 87 / 1.45 |
| src:rsi-momentum:short | 59 / 58 / 0.948 | 129 / 129 / 0.902 |

### Standalone runs on the same 200 markets over seven days

| Mode | Entries | Closed | PF | PF +5 bp | DD |
|---|---:|---:|---:|---:|---:|
| ordinary | 278 | 277 | 0.842 | 0.712 | 0.181005 |
| axis | 271 | 270 | 0.968 | 0.809 | 0.209995 |
| block | 240 | 239 | 0.788 | 0.668 | 0.197954 |
| relate | 278 | 277 | 0.817 | 0.691 | 0.201814 |
| configured | 240 | 239 | 1.027 | 0.866 | 0.158045 |

## Reproduction

Use aligned BingX minute files named by contract, each with rows for UTC milliseconds, open, high, low, close and volume. The first example needs 200 ten-day histories. The studies require 33-day histories. They write offline candidates and never modify the live profile. Run from the repository root with the worker's Python dependencies and C compiler.

```sh
export PYTHONPATH="$PWD/server/pulse:$PWD/scripts"
python scripts/x01_replay.py "$BARS" --symbols 200 --minutes 10080 --compare --report /tmp/replay.json
python scripts/x01_audit.py /tmp/replay.json
python scripts/x01_replay.py "$LONG_BARS" --symbols 100 --minutes 43200 --full-history-symbols
python scripts/x01_regime_study.py "$LONG_BARS" /tmp/raw.json
python scripts/x01_stage_study.py "$LONG_BARS" /tmp/raw.npy /tmp/staged.json
python scripts/x01_stage_study.py "$LONG_BARS" server/pulse/x01_screen.json /tmp/fit.json --profile
python scripts/x01_stage_study.py "$LONG_BARS" server/pulse/x01_screen.json /tmp/small.json --profile --symbols 15
python scripts/x01_branch_benchmark.py "$LEGACY_PULSE" "$MATCHED_BARS" --minutes 4320 --symbols 100
for check in verifier/core/*test.py; do python "$check" || exit 1; done
```

The audit checks duplicates, timestamps, simultaneous capacity, exposure weights and path identifiers and reports performance per signal, Set, TP and coordination. Historical data, exchange records and credentials remain outside source control.

## Rolling decision comparison

The long replays above generate indicator histories in a single batch. Live calculations rebuild them from the last 4,320 closed minutes. In a check of 12 historical decision times with the same preceding portfolio, the live code picked all 19 expected entries in order, including seven pairs. One snapshot had different supporting paths and another had a maximum absolute volume multiplier difference of 0.007167. Batch results are estimates of live decisions.

For a short comparison, use this separate offline process. It starts flat with no account history and rebuilds the exact candle window for each decision. It runs the worker and slot selector with exchange access disabled. Fills, fees and exits are simulated. The program cannot reproduce the live order book, margin constraints, existing holdings, rejected orders or network delays.

```sh
python scripts/x01_live_window.py "$BARS" --symbols 200 --minutes 60 --report /tmp/rolling.json
python scripts/x01_audit.py /tmp/rolling.json
```

With the files cut at Dec 23 08:45 UTC, the rolling check matched the first hour of the seven-day batch on all three entry times, symbols, Sets, multipliers and path masks. Both closed exits matched. The remaining ARB position was still open at the cutoff and contributes no realized return for that hour.

## Reproduction of the December 29 positive run

The exact 150 markets from a5b77224 include POWER and MAGMA, both outside today's 200. This check uses 4,320 minutes **total** per market, matching the trimmed reference in X01.md. The first 1,440 warm the model. The last 2,880 span Dec 27 18:00 to Dec 29 18:00 UTC exclusive. This is separate from the seven comparisons with longer warm-up. The original software reproduced all four published aggregate measures for the trimmed sample.

| Profile | Entries | Closed | PF | PF +5 bp | Positive hours / active hours |
|---|---:|---:|---:|---:|---:|
| Original a5b77224 | 89 | 87 | 1.202 | 1.069 | 21/37 |
| Previous d34f3a58 | 92 | 90 | 1.283 | 1.114 | 23/36 |
| Signed lanes | 83 | 81 | 1.102 | .960 | 20/34 |
| Signed lanes without short-target priority | 72 | 70 | 1.431 | 1.250 | 22/36 |
| Same 28 Sets without the signed-stage settings | 81 | 79 | 1.696 | 1.542 | 23/36 |

The new profile underperformed both prior revisions on this window. TP4 had 29 closes at 0.693 compared with 16 at 1.305 on d34f3a58. Changing just the slot ordering traded 11 fewer times. The final row disables stage gates, market range protection and short priority together. On the 200-market week this alternative returned 1.185 PF with 240 entries and .167 DD versus 1.027, 240 and .158 with stages. These alternatives were measured offline. No live guard was removed.

Use an archive that contains all 150 original markets. The slicing command rejects incomplete candles or an existing destination. Use the resulting directory with each revision, specifying the historical basket on the current code. In an isolated copy of d34f3a58 substitute just the original laneBook.symbols list. The legacy a5b77224 replay already has this list.

```sh
git show a5b77224:server/pulse/overlay-bingx-x01.json > /tmp/dec29-basket.json
python scripts/x01_match.py "$ARCHIVE" /tmp/dec29-bars --basket /tmp/dec29-basket.json --end 2026-12-29T18:00Z --minutes 2880 --warmup 1440
python scripts/x01_replay.py /tmp/dec29-bars --basket /tmp/dec29-basket.json --minutes 2880 --report /tmp/dec29.json
python scripts/x01_audit.py /tmp/dec29.json
```
