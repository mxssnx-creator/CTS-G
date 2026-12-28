# Stable replay comparison

No account connection or order submission. These are historical simulations.

## Reproducing a previously profitable set

The first entry of candidates.json is Short, trend/10/5+15+30/efficiency-strict,
Last 1 after the 10 and 6 windows. The third archive fold on BCH, XRP and SOL
scored 12 closes from Nov 5 to Nov 8 2026 UTC exclusive. At 0.11% costs the
replay reproduced net PF 1.264798. BCH contributed 5 closes and XRP 7.
The equivalent Dec 24–27 fold scored **zero** closes, so its PF is undefined.
Neither period establishes 20 executed closes per configuration and market.

Use replay.mjs with archive on Oct 25–Nov 8 and rolling14 on Dec 13–27.
The breadth runs of Stable-20 cafe994, Stable-21 54b1719 and Stable-22 2d0f1f4
produced byte-identical JSON within each of two four-day windows on BCH, BTC,
ETH and XRP starting Nov 7 17:01 and Dec 23 17:00 UTC. Stable-03# cddf11a
does not contain that JS replay.

## Where PF falls

Run scripts/audit_stable_stages.py with the minute binary directory and
PYTHONPATH pointing to each branch's server/pulse. Stable-03# is distinct
from Stable-03-top#. See stable-stage-audit.json for the full results.

This diagnostic uses the branch's step_tp_pct and hit_exit and common outer
filters, not four complete live engines. BCH, BTC, ETH, XRP, Oct 4 17:00 to
Dec 27 17:00 UTC 2026, 56 days warm-up and 28 scored days. Long and short
15-minute reversal, threshold 0.2%, next open, SL 1.5 times TP, hold 15 minutes,
0.15% total cost. No portfolio limits. Each market and direction has its own
history. The filters require 10, 6, 6, 4 and 8 prior closes respectively.
The final Core decision uses all previous End closes, at least 20 and PF 1.05.

| Step 3 | Gross PF | Net PF | Base | Main | Real | Final closes | End closes |
|---|---:|---:|---:|---:|---:|---:|---:|
| Stable-03# TP 0.45% | 0.980 | 0.360 | 0.375 | 0.415 | 0.538 | 3 | 0 |
| Stable-20 to 22 TP 0.30% | 0.965 | 0.287 | 0.303 | 0.299 | 0.333 | 0 | 0 |

The largest loss of PF happens before Base. Gross PF already falls below one.
The three later branches agree on every tested step. Fixing the target at
0.45% also reproduces the older branch across all four. This is a poor
standalone signal. Lowering admission floors does not establish an edge.

## Replay data

The minute-exec.mjs research ladder uses (index + 1) × 0.1% targets.
Do not equate its index 1 with a live 0.1% target. Native Pulse currently
starts at 0.2%. The saved minute-results.json used indices 1,2,3,4,5,14,15,16.
Its low steps use the minute fallback. Index 15 and above use aligned five-minute
groups. The native trade_sim keeps one-minute signals and per-order execution
checks by default. It checks brackets on matching ticks for native steps up to
4 and falls back to adverse-first OHLC when ticks are unavailable. Trailing
updates and native stage timestamps remain on the minute clock.

Use recent-trades.py with a directory of market binaries or JSON files and
an optional second directory for SYMBOL-USDT.ticks.ndjson next to native
minute data. Each line is a separate public trade snapshot. Complete interior
minutes must match OHLC and volume. The separate recent-replay.mjs uses
ten-second signals and individual trade crossings. Trade prints do not prove
order fills, queue priority or liquidity. Do not extrapolate snapshots over weeks.

[BingX API documentation](https://developers.bingx.com/api-docs/en) lists
500 requests per 10 seconds per IP for swap v3 klines and v2 recent trades.
The local shared public budget is 12 per second. It covers Pulse public calls
and the audit and recent-trade fetchers on the same host and database.
CTS_MARKET_DB overrides ~/.cache/cts-g/market-v1.sqlite. The store retains
closed minutes, re-fetches gaps and shares cooldowns. Changed signals, inputs
or peer dependencies can require recalculating full symbol histories to
preserve causal state. Never reuse incompatible pickle files.
