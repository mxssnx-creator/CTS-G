# CTS-G · Core PF at the end of Real

**30 December 2026. Keep the prior 28-Set route available.** The new Real route raises seven-day PF, but cuts entry count. Adding both routes to a common two-slot portfolio brings back most of the entries. That combination loses on the broad 191-market test. These results do not justify switching the live profile or adding exposure.

## Matched trials

Each cell gives unique simulated entries / weighted profit factor on settled positions. Every row uses the same market list, UTC end, candles and costs across variants. The control is the existing raw-close route. Real uses 25 completed Real outcomes per exact Set. Strict adds the matching-parent PF test. Combined adds the Real route with a 12-close confirmation alongside the original route, with the original first at the same timestamp. The last column counts positions actually allocated to the Real route in that portfolio.

| End UTC | Markets × days | Control | Real | Strict | Combined | From Real |
|---|---:|---:|---:|---:|---:|---:|
| Dec 30 03:33 | 100 × 3 | 83 / 2.058 | 70 / 0.969 | 59 / 1.030 | 83 / 1.970 | 1 |
| Dec 30 03:33 | 15 × 21 | 100 / 1.684 | 43 / 1.065 | 33 / 0.696 | 101 / 1.702 | 1 |
| Dec 30 07:45 | 200 × 7 | 240 / 1.027 | 173 / 1.108 | 149 / 1.453 | 237 / 1.091 | 12 |
| Dec 30 07:45 | 100 × 30 | 642 / 1.069 | 479 / 0.905 | 411 / 0.932 | 641 / 1.077 | 15 |
| Dec 30 07:45 | 191 × 30 | 846 / 0.834 | 607 / 0.848 | 521 / 0.902 | 848 / 0.807 | 40 |
| Dec 29 18:00 | 150 × 2 | 83 / 1.102 | 69 / 1.448 | 62 / 1.727 | 83 / 1.102 | 0 |
| Nov 27 07:45 | 100 × 14 | 325 / 1.059 | 249 / 1.005 | 241 / 0.945 | 334 / 1.108 | 23 |
| Sep 30 07:45 | 60 × 14 | 145 / 0.835 | 64 / 0.580 | 63 / 0.724 | 145 / 0.835 | 0 |

All tests started flat. The replay uses closed BingX one-minute bars, 10 bp round-trip costs, two slots and at most one position per symbol and direction. Drawdown (DD) and net are in units of base notional. Simultaneous settlements change equity together. The stress case adds 5 bp to every close with the same fills. Windows overlap and were inspected during development. These simulations exclude funding, liquidation, exchange minimums, queueing, network delays and live price differences. See [market selection and warm-up](X01-RELATIONS.md#matched-sizing-comparison) and [earlier matched controls](X01-STAGES.md#earlier-positive-results-and-branches).

| Markets × days | Route | Closed | Net | DD | PF +5 bp | Positive / active hours |
|---|---|---:|---:|---:|---:|---:|
| 200 × 7 | Control | 239 | 0.0211 | 0.1580 | 0.866 | 58 / 114 |
| 200 × 7 | Real | 173 | 0.0479 | 0.0873 | 0.903 | 53 / 87 |
| 200 × 7 | Strict | 149 | 0.1415 | 0.0495 | 1.183 | 51 / 76 |
| 200 × 7 | Combined | 236 | 0.0699 | 0.1201 | 0.927 | 60 / 117 |
| 100 × 30 | Control | 640 | 0.1835 | 0.3361 | 0.941 | 212 / 363 |
| 100 × 30 | Real | 479 | -0.1909 | 0.3320 | 0.786 | 144 / 255 |
| 100 × 30 | Strict | 411 | -0.1207 | 0.3664 | 0.814 | 135 / 225 |
| 100 × 30 | Combined | 639 | 0.2072 | 0.3054 | 0.950 | 207 / 357 |
| 191 × 30 | Control | 845 | -0.6619 | 0.9212 | 0.731 | 226 / 431 |
| 191 × 30 | Real | 607 | -0.4104 | 0.7260 | 0.738 | 189 / 325 |
| 191 × 30 | Strict | 521 | -0.2191 | 0.6290 | 0.786 | 176 / 282 |
| 191 × 30 | Combined | 847 | -0.7979 | 1.0430 | 0.707 | 227 / 435 |

## How PF changes through the engine

The first six rows count each closed position once per Set at unit weight before portfolio selection. Base includes market-eligible rows. The direct lane admits all of those to Main. Real counts admissions from Main. Real approved means the position passed Real evaluation on one or more matching paths. Exec requires the Core check. End counts positions passing at least one Exec window. The final row measures the actual replay portfolio after ranking, capacity, hour, pause and sizing decisions. Cells give close count / forward PF.

| Cohort | Real 200 × 7 | Strict 200 × 7 | Real 100 × 30 | Strict 100 × 30 |
|---|---:|---:|---:|---:|
| Base | 23,128 / 0.971 | 23,128 / 0.971 | 57,247 / 1.125 | 57,247 / 1.125 |
| Main | 23,128 / 0.971 | 23,128 / 0.971 | 57,247 / 1.125 | 57,247 / 1.125 |
| Real | 19,942 / 0.988 | 19,942 / 0.988 | 49,752 / 1.137 | 49,752 / 1.137 |
| Real approved | 15,890 / 1.072 | 15,051 / 1.082 | 37,254 / 1.206 | 35,211 / 1.237 |
| Exec | 4,994 / 1.350 | 4,836 / 1.289 | 11,326 / 1.690 | 10,830 / 1.711 |
| End | 3,183 / 1.313 | 2,318 / 1.274 | 6,039 / 1.644 | 4,461 / 1.731 |
| Weighted portfolio | 173 / 1.108 | 149 / 1.453 | 479 / 0.905 | 411 / 0.932 |

A qualifying PF describes earlier closes known at decision time. Strict compares Real to Main and Exec to Real on the same path and window. Each stage still has to meet its floor and maximum drawdown duration. Loss-free parents require a loss-free child. The comparison allows 64 machine epsilons of relative rounding error for sums in different orders. It cannot impose a lower bound on future returns. In particular, the strong End cohort on 100 × 30 did not survive the portfolio constraints.

## Indications, steps and strategy checks

The additions trial includes the 28 extra screened candidates from [the trend and Micro search](X01-RELATIONS.md#extra-signals-and-exits). The shorter history trial uses 12 Real closes. Overall uses the multi-window Axis and Block/Relate settings. DCA is a paper-only extension of Overall.

| Markets × days | Real 25 | Real 12 | With additions | Overall | Overall + DCA | Filled adds |
|---|---:|---:|---:|---:|---:|---:|
| 100 × 3 | 70 / 0.969 | 86 / 0.950 | 84 / 0.758 | 70 / 0.978 | 70 / 0.956 | 9 |
| 200 × 7 | 173 / 1.108 | 165 / 1.042 | 198 / 0.872 | 173 / 1.096 | 173 / 1.121 | 30 |
| 100 × 30 | 479 / 0.905 | 498 / 0.946 | 566 / 0.982 | 479 / 0.903 | 479 / 0.911 | 97 |

### 100 markets × 30 days by TP step

The columns show entries / PF. A dash means no entry, and n/a means no settled loss. Only steps with an entry in one of these runs appear. The absence of TP1 is a gap in measured coverage.

| TP step | Control | Real 25 | With additions | Strict | Combined |
|---|---:|---:|---:|---:|---:|
| 2 | 73 / 0.755 | 33 / 0.582 | 28 / 0.506 | 19 / 0.599 | 69 / 0.718 |
| 3 | 63 / 1.075 | 33 / 0.684 | 29 / 0.644 | 15 / 0.908 | 64 / 1.144 |
| 4 | 199 / 0.928 | 214 / 0.82 | 203 / 0.964 | 230 / 0.821 | 201 / 0.851 |
| 5 | 68 / 0.938 | 33 / 0.453 | 29 / 0.513 | 26 / 0.738 | 64 / 0.774 |
| 6 | 77 / 0.67 | 73 / 1.496 | 68 / 0.981 | 58 / 0.979 | 80 / 0.739 |
| 7 | 8 / 0.473 | — | 3 / 0.735 | — | 8 / 0.473 |
| 8 | 44 / 0.855 | 23 / 2.862 | 20 / 3.89 | 5 / n/a | 43 / 0.869 |
| 9 | 21 / 1.481 | 14 / 0.842 | 15 / 0.768 | 9 / 3.004 | 23 / 1.559 |
| 10 | — | — | 83 / 1.276 | — | — |
| 12 | 33 / 1.228 | 33 / 1.403 | 37 / 1.338 | 24 / 1.092 | 33 / 1.459 |
| 15 | 27 / 1.057 | 6 / 0.354 | 6 / 0.314 | 8 / 0.329 | 26 / 1.564 |
| 24 | — | — | 3 / 1.611 | — | — |
| 30 | — | — | 1 / n/a | — | — |
| 41 | — | — | 10 / 3.947 | — | — |
| 55 | 29 / 2.14 | 17 / 0.551 | 23 / 0.592 | 17 / 1.118 | 30 / 2.062 |
| 59 | — | — | 8 / 0.365 | — | — |

## Lane activity and order attribution

These are settled positions / weighted PF. Cohorts overlap. Boost means the component multiplier exceeded one before applying the common cap. A cohort is descriptive and cannot establish how profitable the strategy would be on its own. Small samples and loss-free samples give little evidence of consistency.

| Cohort | Strict 200 × 7 | Combined 200 × 7 | Strict 100 × 30 | Combined 100 × 30 |
|---|---:|---:|---:|---:|
| group/Long/General | 3 / 0.0 | 7 / 12.615 | 9 / 0.043 | 24 / 1.846 |
| group/Long/Top | — | — | 8 / 4.992 | 6 / 3.108 |
| group/Medium/General | 2 / 1.104 | 10 / 0.549 | 24 / 1.092 | 33 / 1.459 |
| group/Medium/Top | 15 / 1.94 | 18 / 2.217 | 22 / 1.264 | 98 / 1.1 |
| group/Micro/Top | 23 / 3.246 | 86 / 1.108 | 34 / 0.76 | 133 / 0.962 |
| group/Short/General | 52 / 2.088 | 56 / 1.079 | 142 / 0.915 | 123 / 1.181 |
| group/Short/Top | 54 / 1.194 | 59 / 0.783 | 172 / 0.808 | 222 / 0.69 |
| signal/micro:s-failure:16 | 31 / 1.438 | 54 / 1.343 | 78 / 1.233 | 111 / 0.699 |
| signal/micro:s-failure:20 | 60 / 3.078 | 38 / 0.812 | 167 / 0.935 | 124 / 1.227 |
| signal/micro:s-failure:24 | 27 / 1.611 | 62 / 1.348 | 70 / 0.598 | 119 / 0.517 |
| signal/regime:channel-failure:16 | 2 / 1.104 | 10 / 0.549 | 32 / 1.804 | 39 / 1.792 |
| signal/regime:shock-retreat:16 | 9 / 0.539 | 1 / n/a | 12 / 0.569 | 27 / 1.281 |
| signal/regime:shock-retreat:8 | 4 / 0.0 | 18 / 1.725 | 31 / 0.288 | 89 / 1.589 |
| signal/src:rsi-momentum:short | 16 / 1.169 | 53 / 0.872 | 21 / 0.853 | 130 / 0.932 |
| hour/neutral | 54 / 1.401 | 61 / 1.229 | 159 / 1.094 | 233 / 0.825 |
| hour/strong | 77 / 2.038 | 123 / 1.503 | 203 / 0.954 | 275 / 1.248 |
| hour/weak | 18 / 0.588 | 52 / 0.605 | 49 / 0.532 | 131 / 1.232 |
| boost/axis | 16 / 1.309 | 71 / 1.039 | 61 / 0.754 | 170 / 1.239 |
| boost/block | 124 / 1.425 | 175 / 1.127 | 344 / 0.971 | 517 / 1.041 |
| boost/relate | 6 / n/a | 12 / 0.707 | 9 / 0.623 | 12 / 0.819 |
| overlap/direct | 102 / 1.652 | 173 / 1.09 | 254 / 0.831 | 460 / 1.038 |
| overlap/last | 78 / 1.312 | 129 / 1.258 | 239 / 0.872 | 294 / 1.1 |
| overlap/next | 108 / 1.268 | 179 / 1.067 | 303 / 0.842 | 416 / 1.155 |
| overlap/pause | 90 / 1.368 | 147 / 1.378 | 285 / 0.969 | 335 / 1.138 |

Each vote below is one qualified path and window behind an allocated position. Votes include positions still open at the cutoff. The allocator reached two concurrent positions in all four trials. The audit found no duplicate order keys, timestamps out of sequence or simultaneous positions on the same side of one market.

| Votes | Strict 200 × 7 | Combined 200 × 7 | Strict 100 × 30 | Combined 100 × 30 |
|---|---:|---:|---:|---:|
| direct | 204 | 403 | 497 | 873 |
| last | 261 | 565 | 868 | 1011 |
| pause | 1034 | 2294 | 3689 | 4306 |
| next | 1654 | 3225 | 4826 | 5859 |

## Engine behavior

* Select the Real pathway with `laneBook.signedLanes.coreSource` set to `real`. The current default remains `raw`. Real requires signed per-coin Sets and a three-day cache. Each UTC day is reconstructed from that day and its two predecessors. Core uses `coreN` from 4 to 60, default 25. An individual `steps` entry can override it. The optional switches are `nondecreasingPF` and `confirmEndN`.
* Each exact indication, side, timeframe, exit and pause configuration keeps its own histories. Symbol-local Long 0/4/8/12, both signs of Last 1–6, Pause and Next 1–5, and direct paths form 532 rules. Each has 4/8/12 evaluation windows. There are 1,596 rule/window combinations per Set. A position may carry multiple votes but cannot turn into multiple Core samples or duplicate orders.
* Only settled Real approvals through the entry timestamp feed Core. The oldest included timestamp group stays whole. Failed Core decisions still contribute their later Real outcome so a Set can recover. Rejected rows cannot fill Exec history. Each Exec history is rebuilt from its own approved parents and End masks are recomputed. The optional confirmation checks an independent history of settled End candidates against the PF floor and a 5 bp mean net hurdle.
* Axis and local Block checks use the symbol's settled Real observations. The Block and Relate matrices receive the Real tape. Their multipliers are applied to eligible candidates within the existing sizing limit. DCA reserves one third of the original notional for one add. It checks at least 15 prior settled leg outcomes, PF ≥ 1.10 and improvement over the corresponding original legs. The trigger is 40% of stop distance capped at 2%, confirmed by a completed minute and the following open. The live loader rejects paper DCA.
* The combined replay gives both sources separate histories, then shares ranking, slots, cooldowns and position ownership. The original source has precedence at equal time. Its earlier trades can still be displaced by a Real trade that opened earlier. The stage report refers to the Real path. Its portfolio row includes both sources in a combined run.

## Verification

The native kernel passed strict C compilation and all 15 core verification programs passed. A scalar event simulation matched all 76,608 strict masks in the two-symbol fixture, including rejected parents. The tests also cover tied closes, missing markets, paper DCA sizing and unchanged earlier decisions after adding later closes. The original three-day control reproduced all fields for 83 entries. A separate rolling 200-market one-hour check on December 23 had one Real entry matching the batch replay.

On the December 30 13:20 UTC capture, live selected ALLO-USDT TP3 but its sizing check came after 30 seconds. On the same data with 450 ms simulated per-symbol reads, overlapping independent screening with candle reads took 12.4 s versus 22.1 s in the earlier code. Both returned 14 signals, eight stage passes, six candidates and identical path masks and weights. That is a single timing sample under load. Qualification waits for complete coverage, including any BTC reference. Actual fills still depend on market, exchange, freshness and account checks.

Stable-22 (ade9b79e) and Stable-23 (aa8e019b) gave the same distinct-position results on the 70-row paper fixture using the full lane verifier. Base had 38 at PF 1.303, Main 17 at 2.476, Real 11 at 3.930, and Exec six with no losses. This tests old lane behavior on a different input. Stable-02-01-05# used a different venue and replay. Neither is an equal-market execution comparison. The [Stable-03 family comparison](X01-STAGES.md#earlier-positive-results-and-branches) uses the matched baskets.

## Reproduction

Use aligned six-row candle arrays in market order ending at the UTC cutoff. The example uses 200 markets, seven days and the default three-day warm-up. Omit the combined options for the standalone Real portfolio. Add `--nondecreasing-pf` to that standalone run for Strict. Use `--full-history-symbols` for the broad 30-day tests.

```sh
export PYTHONPATH="$PWD/server/pulse:$PWD/scripts"
python scripts/x01_replay.py "$CANDLES" --minutes 10080 --symbols 200 --real-core 25 \
  --retain-legacy --confirm-end 12 --paired --report orders.json --stage-report stages.json
python scripts/x01_audit.py orders.json
cc -std=c11 -O3 -Wall -Wextra -Werror -fsyntax-only server/pulse/kernel.c
for test in verifier/core/*test.py; do python "$test" || exit 1; done
```
