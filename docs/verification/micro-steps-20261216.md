# Micro steps, flow tactics, 1-minute cycle: checklist and results (2026-12-16)

Owner requests (2026-12-16): web research for new Micro / Minimal indications and tactics; Base minimum PF 0.9 for TP steps 1-4; trade sims on a
1-minute cycle; performance, memory and disk; Axis / Block / DCA / Relate, last-N lanes and stages working and independent.

## Checklist

| # | Item | State | Evidence |
|---|---|---|---|
| 1 | Fresh market data, 12 liquid BingX USDT perpetuals, 3 days of 1m bars | done | `scripts/fetch_audit_market.py --hours 72` (4,320 bars per symbol) |
| 2 | Web research, 1-minute crypto microstructure | done | see "Research" |
| 3 | New flow tactics `absorb`, `imbfade`, `cvdgo` (own micro groups, no voted group changes) | done | check `indication.micro-tactics-fire-...` (21 patterns), golden unchanged |
| 4 | Screen of the new and existing micro tactics, dev and sealed, gross move after 5 / 15 / 30 bars | done | see "Screen" |
| 5 | Replay speed: profile, fix the hottest bit-identical path | done | `f_hull` tail; check `indication.hull-tail-equals-the-full-series` |
| 6 | `basePfLowSteps` {maxStep 4, pf 0.9}: Base floor only, engine = simulator, shipped x01 / x02 | done | check `step-pf.base-low-steps-lower-only-the-base-floor-of-the-lowest-steps` |
| 7 | Trade sim, 1-minute evaluation cycle (`--eval-every 60`, gates per order), with / without the 0.9 floor, dev then sealed | see "Trade sims" | |
| 8 | Regression suite (Axis, Block, DCA, Relate, lanes, stages, volumes) | see "Regression" | |
| 9 | Memory and disk of a sim run | see "Trade sims" | |
| 10 | Ports from other CTS projects (CTS-A-O, CTS-C, CTS-H, CTS-K-N read) | done | `crsimom` (CTS-C RSI(n) 35/65 momentum onset), `treff` (CTS-C Trend Efficiency onset); see "Other projects" |
| 11 | **Defect: simulator Auto-floor cache** (trade_sim self-check 49/60) | fixed | `stage_grid` shared fit keyed by its training bounds; test `test_shared_auto_floor_cache_never_serves_a_fit_from_other_training_bounds` |
| 12 | Defect: a port reused the name `rsimom` and shadowed the existing trend family | fixed before commit | renamed `crsimom`; golden unchanged |
| 14 | **Defect: `basePfLowSteps` did not reach the stage grid** (the shipped path; only the older stage chain read it) | fixed | the Base (root / decision) tape asks the low-step floor for pf / risk / positive windows; a full-membership child gets its own view; test `test_base_low_steps_floor_reaches_the_stage_grid_base_only` |
| 15 | Execution walk speed: hourly diagnostic ranking optional (`--no-listing`), per-signal ranking only of the signal's direction | done | check `processing.the-walk-ranks-only-what-entries-need-and-opens-the-same-positions` (identical positions) |
| 16 | Session restarts killed every multi-hour sim (detached processes too) | open | runs must finish inside about an hour, or be resumable |
| 13 | 10-day, 15-symbol trade sim (owner request, above the 3-day rule by instruction) | see "Trade sims" | data: 15 x 14,400 bars, 12-06 .. 12-16 |

## Research

- Order-book imbalance at the top of book predicts very short returns, but at a 1-minute bar the effect is weak and maker-side profit needs a contrarian
  stance (Albers et al. 2025, arXiv 2502.18625; Bieganowski and Slepaczuk 2026, arXiv 2602.00776). A 1-minute snapshot cannot recover queue position or
  sub-second impact (arXiv 2607.09230).
- Binance perpetuals show volume / volatility spikes at the :00 / :15 / :30 / :45 minute marks (arXiv 2607.09426). Not built: the indication rows carry
  no timestamp.
- Bitcoin intraday momentum (first half-hour predicts the last, Shen, Urquhart and Wang 2022) and session reversal on hourly BTC / ETH (MDPI JRFM).
  These are hourly effects, not 1-minute ones.

## Screen (average signed gross move in %, cost per order 0.12 %)

| name | dev orders | +5 | +15 | +30 | sealed orders | +5 | +15 | +30 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| absorb_n14_t5 | 441 | -0.031 | -0.003 | -0.026 | 234 | -0.003 | -0.005 | -0.010 |
| imbfade_n14_t5 | 278 | +0.010 | +0.045 | +0.123 | 139 | -0.034 | -0.056 | -0.078 |
| cvdgo_n14_t5 | 837 | -0.014 | -0.043 | -0.073 | 381 | -0.051 | -0.019 | +0.056 |
| sweep_n14_t1 | 1,042 | +0.001 | +0.020 | +0.030 | 463 | +0.039 | +0.012 | -0.018 |
| donch_n21_t5 | 1,879 | +0.002 | +0.015 | -0.012 | 954 | -0.026 | -0.028 | -0.002 |
| kelt_n8_t5 | 1,079 | -0.012 | -0.029 | -0.106 | 511 | -0.055 | -0.053 | -0.038 |

On 1m: absorb_n8 / n14 / n21 -0.015 / -0.014 / -0.025 (+5), imbfade_n14 / n21 +0.011 / +0.014 (+5) and negative after 15, cvdgo_n8 / n14 -0.009 /
-0.025. No name moves the price by the cost, and the one dev leader (imbfade 5m, +0.12 % after 30 bars) is -0.08 % sealed: none is wired into a pack.

## Other projects

- **CTS-C** (`docs/EXEC-INDICATIONS-20261122.md`): RSI Momentum + DCA (RSI 5 / 8, 35 / 65, follow) Exec PF 1.98 / 28, 4.88 / 13, 1.60 / 42, 2.49 / 34 on four windows
  (positive everywhere, 13-42 positions each); Trend Efficiency (period 10, efficiency >= 0.30) 152.6 / 2, 4.96 / 3, 1.44 / 34, 1.81 / 23. Ported as `crsimom` and `treff`.
  Screen here (signed gross move after 5 / 15 / 30 / 60 bars, %): crsimom_n5_t1 dev -0.012 / -0.021 / +0.003 / +0.008, sealed -0.022 / -0.011 / +0.019 / +0.000;
  crsimom_n8_t1 dev -0.017 / -0.027 / +0.011 / +0.009, sealed -0.015 / +0.010 / +0.055 / +0.047; treff_n14_t1 dev -0.012 / -0.019 / +0.027 / +0.015, sealed
  -0.027 / -0.000 / +0.026 / +0.039; treff_n8_t5 dev +0.014 / +0.042 / +0.089 / +0.145, sealed -0.019 / -0.012 / -0.017 / -0.009. All under the 0.12 % cost; the 5m lead flips.
- **CTS-A-O** (`docs/micro-10d-study-20261127.md`): 206 Micro profiles on 50 symbols over 10 days; zero met its own selection rule (PF >= 1.05 and 20 onsets in each half).
  Its best lane (1m ADX >= 22 pullback reclaiming EMA 9) settled 11 positions at PF 1.648 with 4 of 240 hours positive. Its "Micro 792 closes at PF 2.37" is a 6-hour
  smoke run carried by one side (Short 732 orders at PF 5.94). Not ported as an edge.
- **CTS-H**: 185 indication / bracket / direction groups over two 24 h folds, zero net positive in both. **CTS-K-N**: no out-of-sample PF record found.

## Trade sims (resumable walk, 1-minute entry gating, 12 symbols, 3 days 12-13 .. 12-16, x01 overlay, code 2a036af5)

Development window (26 h, 12-15 03:00 .. 12-16 05:00 UTC), executed positions:

| arm | executed PF | orders | net % | first / second half PF (65 / 65 orders) | weaker half | hours with positive net |
|---|---:|---:|---:|---|---:|---:|
| `basePfLowSteps` 0.9 (shipped) | 0.496 | 130 | -31.14 | 0.553 / 0.415 | 0.415 | 7 of 26 |
| without (`enabled` false) | 0.496 | 130 | -31.14 | 0.553 / 0.415 | 0.415 | 7 of 26 |

**Identical.** Only 24 of the 6,668 shipped Sets have a TP step of 1-4 (all base Sets), the floor they ask without the key is 1.01 for 16 of them
(the Micro range's own floor) and 1.24 for 8, and Main / Real / Exec keep that floor: lowering the Base floor to 0.9 admitted no order that
reached execution on this data. By type: trailing 0.639 on 105 orders, base 0.465 on 12, Exit 0.0 on 5 (plus 0.084 on 8 of one more type).
Simulator self-check 60/60 against the engine; replay 12 x 4,320 bars, peak RSS 650 MB.

Sealed window (14 h, 12-16 05:00 .. 19:00 UTC, read once; code 1b52a493, which carries main's bit-identical Auto-floor cache fix and parallel
verdicts: the walk on 46f8fdc8 spent its time refitting Auto floors and was restarted from scratch):

| arm | executed PF | orders | net % | first / second half PF | weaker half | hours with positive net |
|---|---:|---:|---:|---|---:|---:|
| `basePfLowSteps` 0.9 (shipped) | 0.891 | 75 | -3.35 | 0.622 (37) / 1.087 (38) | 0.622 | 7 of 14 |
| without | 0.902 | 71 | -2.99 | 0.531 (35) / 1.177 (36) | 0.531 | 7 of 14 |

Here the floor does reach execution: 4 Short Range orders at TP step 4 (`shortrange:S:sl1.25:st4`, PF 1.43) open only with it, and through the
occupancy (the shipped simulator path rests a slot of symbol and direction, not the symbol alone) they move 5 other short entries (reversion, multi, flow,
one MACD signal pack). Recounted from the two trade files: 9 short entries open only with the floor and 5 open only without it (14 differing rows,
all side -1; no long entry differs). Net: 4 more orders, PF 0.891 against
0.902, net -3.35 % against -2.99 %, the weaker half 0.622 against 0.531. By type with / without: reversion trail 3.88 / 3.88 (15), reversion base
0.60 (34) / 0.54 (33), general base 4.37 / 4.37 (7), multi trail 0.14 / 0.34 (10). **Verdict by the ship rule: not better on both windows**
(equal on development, a little lower PF and net on sealed at 4 more orders, a better weaker half); a difference of 4 - 9 orders out of 71 - 75 is
inside the noise. It stays shipped because the owner asked for it, not as a finding; revert = `basePfLowSteps` {"enabled": false}.
Peak RSS 638 MB per arm; walk 18 min per arm once the verdicts were built (2 workers each).
