# 30-symbol Exec End holdout: November 2026

## Method

`scripts/cts_30symbol_10day.py` screened the active CTS-G indication set at TP
steps 1–15 and the six pinned Stable-03 Micro indications (follow and fade) at
TP steps 1–3. The first ten days selected configurations; the next ten days
were held out. The same 30 USD-M symbols were used in both windows. The report
includes the 1m archive hashes in its JSON manifest.

The fee model charges 5 bp taker on entry and 5 bp taker on TP, SL, or time
exit. It assumes zero slippage. Stage gates use the study’s existing minimum
orders and PF floors. Only configurations that passed all three training
stages entered the held-out portfolio. The portfolio allocator allowed one
open trade per symbol and three open trades total.

Exec End lanes were tested one at a time against the same eligible Exec-child
streams. Each decision used only results that had settled before the entry.
The training choice required at least 20 trades, PF ≥ 1.15, positive net, PF
above End Off, and drawdown no higher than End Off. The held-out check also
required at least 10 trades, PF ≥ 1.15, positive net, and drawdown no higher
than End Off.

## Results

The broad indication scan screened 46,176 configs; 102 passed the three
training stages, and 43 selected configs were carried to the holdout. Six
selected configs passed all three holdout stage checks. The Stable-03 Micro
scan screened 6,480 configs; none passed the three training stages. Micro
signal timestamps are candle offsets from the first input row; the runner now
keeps those offsets without subtracting the archive epoch.

| End lane | Train orders | Train PF | Train net % | Train DD % | Holdout orders | Holdout PF | Holdout net % | Holdout DD % | Positive hours |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Off | 277 | 1.219719 | 17.850314 | 12.456890 | 283 | 1.136877 | 12.950451 | 11.431960 | 85 / 240 |
| E1/P0/N1 | 150 | 0.966488 | -1.974827 | 15.963870 | 136 | 1.152757 | 8.554581 | 12.731370 | 47 / 240 |
| E5/P0/N1 | 166 | 0.890565 | -7.140125 | 21.285990 | 99 | 1.192537 | 8.187397 | 9.672400 | 37 / 240 |
| E10/P0/N1 | 155 | 0.592494 | -28.737432 | 35.339820 | 127 | 1.055659 | 2.779224 | 15.909470 | 41 / 240 |
| E20/P0/N1 | 168 | 0.869163 | -7.890741 | 17.827320 | 148 | 1.255209 | 12.353994 | 14.087500 | 55 / 240 |
| E20/P2/N1 | 163 | 0.811211 | -11.548101 | 20.123600 | 135 | 1.115092 | 5.568535 | 19.275540 | 45 / 240 |
| E20/P4/N1 | 162 | 0.874203 | -7.497282 | 16.072780 | 137 | 1.212654 | 9.729048 | 15.115030 | 50 / 240 |
| E20/P2/N2 | 170 | 0.839116 | -10.109202 | 20.288940 | 135 | 1.115092 | 5.568535 | 19.275540 | 45 / 240 |

No End lane met the training selection rule, so the resulting deployment choice
is **off**. E5/P0/N1 and E20/P0/N1 look better on this single holdout, but their
training PF and net were negative. Those holdout figures do not justify making
either one the default. The present `execEnd` behavior and defaults are left
unchanged pending additional independent windows.

The report contains all 18 TP-step rows, per-config stage PF/order counts,
signal, side, SL ratio and distance, gross TP distance, hold, coordination
path, and 60 four-hour holdout rows for every End value. Four-hour details name
the signal, TP step, SL distance, and coordination path for each allocated
trade group.

## TP1–3 Micro floor sensitivity

`scripts/micro_gate_sensitivity.py` compares the research floor with five
lower schedules: TP1/2/3 at 1.01/1.02/1.03, those same floors with the stage
increment reduced from 0.05 to 0.02, a flat 1.01 floor, and two engine-parity
cases that apply those per-step or flat floors identically to Base, Main, Real
and Exec (zero stage increment). Each case uses the same 30 symbols, ten-day
training window, ten-day holdout, fee model and per-stage minimum order counts.
All five lower cases produced zero training-qualified Micro configs. The
strongest training candidate at each step under the research-default case was
still negative:

| TP | Best training PF | Best training net % | Base orders |
|---:|---:|---:|---:|
| 1 | 0.449734 | -11.880700 | 13,042 |
| 2 | 0.640102 | -7.771463 | 9,668 |
| 3 | 0.723427 | -5.444187 | 7,307 |

The engine already has a Micro range floor of 1.01. Lowering its stage screen
did not create a positive-net candidate, so TP1–3 and their coordination paths
remain unqualified. The zero-count result in the earlier report came from an
epoch-offset bug; this corrected run now processes the Micro events and records
their negative net results.

The engine also learns independent causal PF floors by 0.1% TP bucket and
direction from closed evidence, and prefers each Set's own learned floor when
enough evidence exists. No new lower static floor is supported here: every
TP1–3 Base candidate remains below PF 1 with negative net after entry and exit
fees.

Axis and Block portfolios require training-qualified parents, so no Axis or
Block portfolio could be selected from this Micro run. Relation lanes remain
off: the two-window comparison in
[`relation-lanes-axis-block-20261110.md`](relation-lanes-axis-block-20261110.md)
found no stable lift. The independent 30-symbol Exec End comparison also left
Exec End off.

## Runtime status

The uploaded x01 credential file is present with mode 0600. No credential
values are included in these reports. This Cloud workspace is not an x01 host:
the x01 installation and state directories are absent, the user is not root,
systemd reports offline, and Redis is not installed. No live process or order
was started. The tested research universe is 30 symbols; the shipped x01
overlay records `symbolCap: 100` and `volumeFactor: 0.05`.

A read-only BingX snapshot with 100 symbols and 72 hours (4,320 complete 1m
candles per symbol) was fetched. The full engine relation replay was stopped
during shadow construction after measuring 3,838 Set configurations per symbol;
that snapshot is not counted as a completed 100-symbol strategy test.

## Artifacts and checks

- `reports/cts-30symbol-10day.html`: standalone report with policy selector,
  config filters, and four-hour ledger.
- `reports/cts-30symbol-10day-results.json`: complete result payload and data
  hashes.
- `reports/cts-30symbol-10day-steps.csv`: TP-step selection counts.
- `reports/cts-30symbol-10day-configs.csv`: selected config gates and distances.
- `reports/cts-30symbol-10day-four-hour.csv`: every four-hour row for each End lane.
- `reports/micro-gate-sensitivity.html`: lower Micro TP1–3 floor comparisons.
- `reports/micro-gate-sensitivity-steps.csv`: best training evidence per gate and TP step.
- `reports/micro-gate-sensitivity-configs.csv`: per-config holdout details where a config qualified.

Checks passed: the Micro/native replay parity suite (9 tests), logistics
regression (31 checks), and full project regression (888 checks). Both report
scripts completed on the frozen 30-symbol archive set.

These are offline historical results with the stated fee model. They do not
establish actual fills, and the ten-day holdout does not show positive results
in every hour.
