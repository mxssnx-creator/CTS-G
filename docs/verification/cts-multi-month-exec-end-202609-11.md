# Multi-month CTS-G walk-forward check

## Method

The September, October and November 2026 studies each use 10 training days and
10 held-out days, public Binance USD-M 1m candles, 5 bp taker fee on entry and
each exit, and zero modeled slippage. Symbol counts are 25, 15 and 30,
respectively, based on the complete monthly archives present for each month.
Each month is selected and evaluated independently; the changing symbol
universes are not treated as one pooled 100-symbol test.

The training decision for Exec End is made without held-out data. Deployment
also requires the held-out candidate to meet the configured PF, order, net and
drawdown checks. The Micro TP1–3 tests compare the research gate with
TP-specific 1.01/1.02/1.03 floors, flat 1.01 floors, smaller stage increments,
and two engine-parity cases where the same per-step floor is applied at Base,
Main, Real and Exec with no extra increment.

## Results

| Month | Symbols | End train choice | End held-out choice | Off: test orders / PF / net / DD / positive hours | E1/P0/N1: test orders / PF / net / DD / positive hours |
|---|---:|---|---|---|---|
| 2026-09 | 25 | E1/P0/N1 | E1/P0/N1 | 343 / 1.394 / +54.005% / 12.435% / 100 of 240 | 262 / 1.627 / +61.271% / 12.309% / 91 of 240 |
| 2026-10 | 15 | E1/P0/N1 | Off | 228 / 0.724 / -28.218% / 44.218% / 58 of 240 | 107 / 0.772 / -11.722% / 24.400% / 28 of 240 |
| 2026-11 | 30 | Off | Off | 283 / 1.137 / +12.950% / 11.432% / 85 of 240 | 136 / 1.153 / +8.555% / 12.731% / 47 of 240 |

E1/P0/N1 passed in September, but it failed the held-out rule in October and
was not selected in November. The month-to-month sign changes do not support
making it a default. The positive-hour counts also show that positive aggregate
net does not mean every hour was positive.

All five lower-floor variants produced zero training-qualified Stable-03 Micro
TP1–3 configs in each month, including the engine-parity cases that apply each
TP's own 1.01/1.02/1.03 floor equally at every stage. The strongest Base
candidates remained below PF 1 with negative net in each month: TP1 PF 0.389,
0.435, 0.450; TP2 PF 0.541, 0.603, 0.640; TP3 PF 0.678, 0.701, 0.723
(September, October, November order). The active CTS-G generic TP1–3 training
screen also produced zero qualified configs in all three months. Lowering a
PF gate cannot rescue candidates whose measured Base net is negative.

CTS-G already computes a distinct causal Auto PF floor by 0.1% TP bucket and
direction from closed evidence, with each Set's own historical floor taking
priority. The x01 Micro fallback is already 1.01. This study does not justify
lowering that default or expanding the Auto search below its current minimum:
that would admit more negative-net candidates without creating a validated
config. The report tests identical floors at all four stages to verify this
against the engine's resolution order. TP1–3 and their Axis/Block/Relation
coordinations therefore remain unqualified by these walk-forwards.

The relation-lane study in
[`relation-lanes-axis-block-20261110.md`](relation-lanes-axis-block-20261110.md)
found no stable lift. Axis and Block results varied by window; they are not
evidence for a reliable combined positive result. No live defaults were
changed from these studies.

## Artifacts

- [`reports/cts-multi-month-summary.html`](../../reports/cts-multi-month-summary.html) compares all three months, every Exec End setting, and Micro gate cases.
- [`reports/cts-2026-09/cts-25symbol-10day.html`](../../reports/cts-2026-09/cts-25symbol-10day.html) and [`reports/cts-2026-09/micro-gate-sensitivity-25symbol-2026-09.html`](../../reports/cts-2026-09/micro-gate-sensitivity-25symbol-2026-09.html)
- [`reports/cts-2026-10/cts-15symbol-10day.html`](../../reports/cts-2026-10/cts-15symbol-10day.html) and [`reports/cts-2026-10/micro-gate-sensitivity-15symbol-2026-10.html`](../../reports/cts-2026-10/micro-gate-sensitivity-15symbol-2026-10.html)
- [`reports/cts-30symbol-10day.html`](../../reports/cts-30symbol-10day.html) and [`reports/micro-gate-sensitivity.html`](../../reports/micro-gate-sensitivity.html)

These are historical paper results, not guaranteed performance or actual
BingX fills. The x01 service was not started from this Cloud environment.
