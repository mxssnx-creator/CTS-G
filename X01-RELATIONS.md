# x01 trial results on 30 December 2026

See [the Real Core PF trials](X01-REAL-CORE.md) for the later stage, portfolio and latency checks.

**Decision — retain the 28-Set profile and existing sizing defaults.** The new sizing trial had the same entries as revision 54174451. It reduced drawdown in most windows but missed the profit factor (PF), net return and cost checks. Adding screened signals increased entry count while weakening performance in longer tests. No trial demonstrated consistent gains across all steps or all hours.

## Matched sizing comparison

Each row holds the candles, market order, entry rules, available slots, signal profile and costs fixed. The left side is 54174451 and the right side is the optional `--overall` trial. Each pair matched entry by entry on timestamp, symbol, Set, path masks, exit and unweighted return. Only weights differ. The unchanged defaults also reproduced the original entries and weights on the broad 30-day run. See [earlier controls](X01-STAGES.md) for Stable-03, Stable-03-top# and older Stable-03# results.

| End UTC in 2026 | Markets × days | Entries / closed | PF | Weighted net | Max DD | Trial PF +5 bp | Positive hours before → after / active |
|---|---:|---:|---:|---:|---:|---:|---:|
| Dec 30 03:33 | 100 × 3 | 83 / 81 | 2.058 → 2.067 | 0.1688 → 0.1635 | 0.0404 → 0.0372 | 1.726 | 25 → 25 / 38 |
| Dec 30 03:33 | 15 × 21 | 100 / 100 | 1.684 → 1.724 | 0.1836 → 0.1832 | 0.0872 → 0.0807 | 1.491 | 51 → 51 / 75 |
| Dec 30 07:45 | 200 × 7 | 240 / 239 | 1.027 → 1.034 | 0.0211 → 0.0247 | 0.1580 → 0.1583 | 0.872 | 58 → 58 / 114 |
| Dec 30 07:45 | 100 × 30 | 642 / 640 | 1.069 → 1.074 | 0.1835 → 0.1896 | 0.3361 → 0.3283 | 0.946 | 212 → 214 / 363 |
| Dec 30 07:45 | 191 × 30 | 846 / 845 | 0.834 → 0.836 | -0.6619 → -0.6243 | 0.9212 → 0.8594 | 0.731 | 226 → 225 / 431 |
| Dec 29 18:00 | 150 × 2 | 83 / 81 | 1.102 → 1.156 | 0.0311 → 0.0442 | 0.0911 → 0.0738 | 1.007 | 20 → 20 / 34 |
| Nov 27 07:45 | 100 × 14 | 325 / 325 | 1.059 → 1.058 | 0.0739 → 0.0681 | 0.2029 → 0.1881 | 0.917 | 105 → 106 / 164 |
| Nov 10 07:45 | 100 × 10 | 212 / 210 | 0.542 → 0.541 | -0.5139 → -0.4922 | 0.5283 → 0.5047 | 0.465 | 64 → 64 / 126 |
| Oct 28 07:45 | 100 × 10 | 199 / 199 | 0.933 → 0.939 | -0.0412 → -0.0351 | 0.1273 → 0.1175 | 0.769 | 66 → 66 / 105 |
| Sep 30 07:45 | 60 × 14 | 145 / 144 | 0.835 → 0.826 | -0.1134 → -0.1137 | 0.2738 → 0.2565 | 0.726 | 54 → 54 / 91 |

Each run starts flat, uses closed BingX 1-minute candles and ends at the listed exclusive UTC time. Three days of warm-up precede each run except the matched Dec 29 basket, which used one day and the historical market list from a5b77224. Nine of the current 200 markets lacked the full 33 days for the broad test. The windows overlap. The December and November results informed research. September was reserved for checking the frozen sizing choice and was rerun after the timestamp fix. A current market list can introduce survivorship bias.

Each close pays 10 bp round trip once. PF divides the sum of weighted gains by the absolute sum of weighted losses. Net and peak-to-trough drawdown (DD) use cumulative weighted returns in units of base notional, with simultaneous settlements grouped. They have no account currency or leverage conversion. The stress check charges another 5 bp per close without changing fills. A close exactly on the hour belongs to the hour ending then. Only hours with closes count. Simulations omit funding, liquidity, liquidation, order minimums, latency and live fill drift.

The audit requires at least as many entries and closes, positive net at least as high as before, no larger DD, PF above one and above the control, and stressed PF above one. The historical Dec 29 sample passed for this comparison but remained below the original a5b77224 result of 89 entries at 1.202 PF. See the [earlier matched reproduction](X01-STAGES.md#reproduction-of-the-december-29-positive-run).

## Broad 191-market breakdown

These numbers come from the 30-day sizing trial. Standalone modes replay the same staged candidates under their own eligibility and position limits. All other rows are subsets of the combined trial. A single position can belong to several subsets. Do not sum them.

| Mode or subset | Entries | Closed | Wins | PF | Net | DD | PF +5 bp |
|---|---:|---:|---:|---:|---:|---:|---:|
| ordinary | 960 | 959 | 624 | 0.784 | -0.9180 | 1.2847 | 0.685 |
| axis | 919 | 918 | 608 | 0.779 | -0.8817 | 1.1086 | 0.676 |
| block | 866 | 865 | 557 | 0.797 | -0.7849 | 1.2209 | 0.695 |
| relate | 960 | 959 | 624 | 0.783 | -0.9262 | 1.2936 | 0.684 |
| configured | 846 | 845 | 561 | 0.836 | -0.6243 | 0.8594 | 0.731 |
| hour neutral | 233 | 233 | 140 | 0.688 | -0.3356 | 0.3734 | 0.597 |
| hour strong | 385 | 385 | 270 | 0.866 | -0.2187 | 0.4514 | 0.751 |
| hour weak | 228 | 227 | 151 | 0.935 | -0.0700 | 0.2450 | 0.835 |
| group Long/General | 26 | 26 | 9 | 0.465 | -0.2022 | 0.2822 | 0.443 |
| group Long/Top | 23 | 23 | 8 | 0.674 | -0.0911 | 0.1203 | 0.644 |
| group Medium/General | 53 | 53 | 30 | 1.027 | 0.0123 | 0.1440 | 0.967 |
| group Medium/Top | 112 | 112 | 56 | 0.694 | -0.2119 | 0.3034 | 0.627 |
| group Micro/Top | 215 | 215 | 154 | 0.759 | -0.1543 | 0.2295 | 0.604 |
| group Short/General | 144 | 144 | 103 | 1.009 | 0.0042 | 0.1071 | 0.852 |
| group Short/Top | 273 | 272 | 201 | 1.021 | 0.0185 | 0.2015 | 0.869 |
| tp 2 | 99 | 99 | 73 | 1.238 | 0.0376 | 0.0390 | 0.911 |
| tp 3 | 116 | 116 | 81 | 0.602 | -0.1919 | 0.2100 | 0.498 |
| tp 4 | 191 | 191 | 149 | 0.943 | -0.0334 | 0.1309 | 0.784 |
| tp 5 | 113 | 113 | 80 | 0.896 | -0.0406 | 0.0864 | 0.756 |
| tp 6 | 113 | 112 | 75 | 1.261 | 0.0968 | 0.1089 | 1.102 |
| tp 7 | 2 | 2 | 0 | 0.000 | -0.0349 | 0.0349 | 0.000 |
| tp 8 | 63 | 63 | 34 | 0.732 | -0.0974 | 0.1845 | 0.658 |
| tp 9 | 35 | 35 | 18 | 0.783 | -0.0433 | 0.1083 | 0.707 |
| tp 12 | 53 | 53 | 30 | 1.027 | 0.0123 | 0.1440 | 0.967 |
| tp 15 | 12 | 12 | 4 | 0.613 | -0.0363 | 0.0456 | 0.567 |
| tp 55 | 49 | 49 | 17 | 0.554 | -0.2933 | 0.3396 | 0.528 |
| signal micro:s-failure:16 | 164 | 164 | 111 | 0.890 | -0.0662 | 0.1411 | 0.760 |
| signal micro:s-failure:20 | 125 | 125 | 100 | 1.347 | 0.1049 | 0.0517 | 1.128 |
| signal micro:s-failure:24 | 152 | 152 | 113 | 0.811 | -0.0749 | 0.1563 | 0.629 |
| signal regime:channel-failure:16 | 76 | 76 | 38 | 0.893 | -0.0788 | 0.2293 | 0.844 |
| signal regime:shock-retreat:16 | 13 | 13 | 9 | 0.478 | -0.0259 | 0.0332 | 0.364 |
| signal regime:shock-retreat:8 | 86 | 86 | 47 | 0.715 | -0.1938 | 0.2760 | 0.659 |
| signal src:rsi-momentum:short | 230 | 229 | 143 | 0.720 | -0.2897 | 0.4012 | 0.623 |

The combined run had 117,869 raw candidates. Its 846 distinct entries had 1,089 direct, 1,321 Last, 5,342 Pause and 7,669 Next window votes. These overlap. Two positions can occupy slots simultaneously and a symbol cannot have two of the same side. The prior-hour label uses only the last complete UTC hour of the portfolio's unweighted settled returns. A sum below −0.001 is weak and above 0.001 is strong. The balance of hours, including those without a close, is neutral.

## Extra signals and exits

Ten new families cover trend resumption, late price and volume pressure, relative drive and reversal against synchronous BTC, recovery after drawdown, low activity breakouts, split trends, failed moves and two combined votes. Both sides and follow/fade are separate Sets. The last minute uses its own open and volume. A missing or misaligned reference fails the trend calculation. Three additional trail modes test tight profit locking, extension without a fixed target and early activation. SL ratio, hold, exit and post-win and post-loss rest times are part of the Set. Live entry also checks actual rest per symbol and side after delayed exits.

The 100-market scan used 46,080 trend variants covering integer TP1–70 plus 2.5 and 3.5. Of these 160 passed the raw screen. Another 8,640 Micro combinations used 3- and 5-minute frames, 6/12/30-bar histories, TP1–4 including half steps, and six exit/rest combinations. None cleared the raw criteria. Staged tests covered 216 trend selections, 36 Micro selections, 349 pause/exit variants and 312 hold variants. No TP1 winner passed. The fit compares End sizes 5, 10, 20 and 25 and PF floors 1.00, 1.10 or 1.20 across chronological 8/8/7-day slices. Each exact Set keeps its fitted pair. Multiple tests increase the risk of fitting noise.

On the November confirmation basket a weak or neutral specialist needed at least 12 qualifying closes and PF above 1.10 in the chosen state. Across its permitted states it needed 25 closes, PF above 1.25 and PF above one with 5 extra bp. This screen uses the reference portfolio's previous hour before competition for slots. The portfolio replay recalculates those hours from its own settlements. [The optional candidate list](scripts/x01_candidates.json) contains 5 trend, 10 pause and 13 hold selections after removing correlated alternatives and duplicates.

| Extra Sets | Markets × days | Entries before → after | PF before → after | DD before → after | Trial PF +5 bp |
|---|---:|---:|---:|---:|---:|
| 28 | 200 × 7 | 240 → 258 | 1.027 → 0.886 | 0.1580 → 0.1808 | 0.754 |
| 28 | 100 × 30 | 642 → 733 | 1.069 → 0.821 | 0.3361 → 0.8870 | 0.725 |
| 28 | 150 × 2 | 83 → 89 | 1.102 → 1.273 | 0.0911 → 0.1013 | 1.113 |

A smaller exploratory 10-Set expansion reached 255 entries and PF 1.081 on the 200-market week. It lowered PF from 1.684 to 1.231 on 15 markets over 21 days and from 1.069 to 1.014 on 100 markets over 30 days. This earlier experiment used full unconfirmed Block weight and preceded the simultaneous-close correction. It was rejected.

## Parallel rules and resource use

- Per Set, four long choices (direct or positive 4/8/12) each feed 133 independent choices. Each has a direct route and both signs of Last 1–6. Matching Pause skips the next 1–5 eligible entries. Matching Next admits the next 1–5. A span includes the triggering opening opportunity, does not retrigger mid-span and is local to the symbol. The 532 rules each have three downstream windows for 1,596 logical routes. Each child records only its parent's accepted entries when they close. End PF and drawdown-time tests use the linked history. Multiple approvals support one economic order.
- The native evaluator reuses simultaneous PF decisions without sharing the per-symbol counters. Block caches one horizon boundary per relation and releases the temporary lists when arrays are ready. Block and Relate share closed arrays only for identical pools. In a 200-market snapshot with 28 Sets, one worker and three workers returned the same candidates, masks, sizing and stage counts. The first computations took 7.57 and 4.12 seconds respectively during concurrent research. This snapshot had no entries due. It does not establish a latency guarantee. A separate rolling 60-minute candle replay reproduced three historical simulated entries including masks, weights and outcomes. This was an offline check.
- The sizing trial checks Axis on 4, 8 and 12 closes. The shortest must pass, then the share passing controls the increment. Block evaluates positive and recovery states per relation and count 1–6, drops a partial timestamp at the edge of its 200-sample training set and uses 0.9 weight without confirmation. Relate independently tests runs of 1–6 losing settlements and the first positive settlement that clears an entire such run. A longer run receives no bonus.
- The six relations are exact Set, overall, symbol, direction, indication and follow/fade. Each follower is classified by the state at its own entry. Settlements at a shared timestamp form one state transition. Relate uses at least 30 matched samples, up to 200 for fitting and refreshes in steps of eight. Each new decision still checks the recent PF floor of 1.27 with ties included. A relation with weak or missing evidence earns zero. The 15% Relate budget is split across the six relations and the combined multiplier is capped at 2. In the 191-market replay Axis boosted 239 entries, Block boosted 664 and reduced 182, and Relate boosted 172. Counts overlap.
- The default overlay and active signal list are unchanged. The replay's `--overall` option sets `coreRelateOverall`, `coreBlockCompleteGroups`, `coreBlockUnconfirmed` and `coreAxisWindows` in memory. Running the research commands sends no orders.

## Reproduction

Use aligned, complete minute arrays with rows for UTC timestamp in milliseconds, open, high, low, close and volume. The broad archive needs 33 days per symbol. The matching utility and previous branch comparisons are described in [X01-STAGES.md](X01-STAGES.md). The reference for the confirmation step must be a separate replay on the confirmation basket.

```bash
python scripts/x01_replay.py "$BARS" --minutes 43200 --symbols 191 --full-history-symbols --paired --overall --compare --report /tmp/x01.json
python scripts/x01_audit.py /tmp/x01.json
python scripts/x01_replay.py "$BARS" --minutes 43200 --symbols 100 --full-history-symbols --paired --overall --additions scripts/x01_candidates.json --report /tmp/extra.json
python scripts/x01_audit.py /tmp/extra.json

python scripts/x01_regime_study.py "$BARS" /tmp/trends.json --trend
python scripts/x01_stage_study.py "$BARS" /tmp/trends.npy /tmp/fit.json --trend --width 3
python scripts/x01_regime_study.py "$BARS" /tmp/micro.json --micro
python scripts/x01_stage_study.py "$BARS" /tmp/micro.npy /tmp/micro-fit.json --micro --width 6
python scripts/x01_pause_study.py "$BARS" /tmp/trends.npy /tmp/rest.json
python scripts/x01_pause_study.py "$BARS" server/pulse/x01_screen.json /tmp/holds.json --holds
python scripts/x01_replay.py "$NOV" --minutes 20160 --symbols 100 --full-history-symbols --report /tmp/reference.json
python scripts/x01_confirm.py "$NOV" /tmp/reference.json /tmp/confirmed.json /tmp/fit.json --diverse
```

The audit emits both realized statistics by UTC closing hour and performance by prior-hour state. It reports failed conditions individually. It never writes strategy defaults. Use fresh output filenames for new fits. The candidate catalogue combines the three independently confirmed trend, rest and hold lists with duplicate Sets removed.

[Intraday momentum and reversal evidence](https://www.sciencedirect.com/science/article/pii/S1062940822000833) motivated testing continuation and reversal together. [The Probability of Backtest Overfitting](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf) describes the selection risk in large searches. The results here are specific to these replays.

## First-hour live comparison

For a flat restart save a private copy of the complete candle cache immediately before starting. Keep the same market order, pulse code and profile throughout the comparison. Supply the first intended minute boundary in UTC, including the timezone. The read-only audit uses the saved prefix and the later cache. It requires all 4,320 warm-up minutes and every comparison minute on all 200 markets. It rejects duplicates and gaps. If a final checkpoint is missing, `--allow-partial` reports only the shared interval, including its length. A snapshot of the worker is normally written about every five minutes.

```bash
python scripts/x01_session_audit.py "$RUNTIME" "$SNAPSHOT" --start "$FIRST_UTC_MINUTE" --minutes 60
```

The report matches signal timestamp, symbol and full directional Set. It separates local-only and simulation-only entries. Settlement times and entry delays use local confirmation timestamps. A positive entry drift in basis points means a worse price. Matched P&L uses the live quantity on both sides, a fixed round-trip cost and only outcomes closed by the cutoff. The full simulated book uses weighted returns. Account drawdown uses periodic equity samples and can miss intraperiod lows. Local journal entries and recorded stop IDs require separate exchange verification. Check heartbeat coverage and gaps before attributing a missing entry to strategy logic. No data here confirms operation outside the measured interval.
