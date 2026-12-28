# Short raw-trade capture: sub-minute TP probe

This replay checks whether the newer captured trade prints support sub-minute
evidence for TP 1–4. It does not qualify a production strategy or replace the
multi-week 1-minute holdouts.

The capture covers ten symbols from roughly 23:15 UTC on Dec 27 to 00:49 UTC
on Dec 28, 2026. Per-symbol continuity is much shorter: nine symbols have about
9–23 minutes, while BCH has about 93 minutes. ADA also contains four separated
trade-ID segments. At 60-second bars, only BCH has enough continuous data for
the probe's minimum warmup.

The probe builds 1, 5, 10, 15, 20 and 60-second bars from real trade prints,
uses a one-interval signal latency, targets 0.2–0.5%, a 1.5× stop and a
five-minute maximum hold, and charges 10 bp round-trip costs. It runs each
symbol/TP independently, without CTS-G's stage gates or a shared portfolio
position cap. Several final positions remain unresolved because the capture
ends before their five-minute deadline.

| Bar | Best TP | Orders | PF | Net | Positive / negative hours | Unresolved |
|---|---:|---:|---:|---:|---:|---:|
| 1 s | 0.2% | 11 | 0.114 | -0.01389 | 0 / 1 | 5 |
| 5 s | 0.2% | 26 | 0.266 | -0.01489 | 0 / 1 | 8 |
| 10 s | 0.5% | 36 | 0.264 | -0.02967 | 0 / 2 | 7 |
| 15 s | 0.5% | 29 | 0.453 | -0.01383 | 0 / 2 | 9 |
| 20 s | 0.4% | 26 | 0.180 | -0.02669 | 0 / 2 | 9 |
| 60 s | 0.5% | 10 | 0.831 | -0.00115 | 1 / 1 | 0 |

All six timeframes have negative net. The best 60-second result is only ten
orders from one symbol; it is not evidence for a durable edge. No configuration
is enabled by default. A multi-week high-resolution dataset with complete
positions and executable bid/ask data is still needed before treating sub-minute
signals as candidates.

Detailed per-TP metrics and per-symbol coverage are in
[tick-stress-dec28.json](tick-stress-dec28.json). Reproduce with
`python scripts/tick_stress.py /workspace/stress22/ticks` in this workspace.
