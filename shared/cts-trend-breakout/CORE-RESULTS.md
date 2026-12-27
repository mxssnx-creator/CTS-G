# Core Results after Exec End

ExecutionPipeline now requires the Final admission and the configured EndCheck. Core qualification is based on the cumulative net PF of **all** earlier completed modeled executions for that exact identity. Minimum 20 positions and default PF 1.05. Rejected shadow signals, partial fills and duplicate settlements do not increment the ledger. An all-flat history cannot pass. All-gain histories with at least 20 outcomes pass. Recheck on each entry, including after a prior qualification expires due to losses.

Use one engine per account and fee model. Supply distinct meta.set and meta.lane for each configuration and source lane. Symbol, side, family, range and mode also form part of the key. Simultaneous matching window paths count only once for a source order. The model continues observing eligible Exec trades during warm-up and after gate failures, so it can recover. Only a passing prior ledger releases a simulated intent. The separate confirmed ledger uses completed venue fills. Use coreResults: false only for baseline comparisons.

Example policy for the shared replay

```js
{check:'last8', sizing:'axisRelate', coreResults:{minPF:1.05}}
```

Axis+Relate combines the set Axis factor with the Relate plan and caps the combined multiplier at 2. Relate requires 60 observations to select a plan and retains 250. Pulse uses its separate Relate policy with defaults 120 of up to 1000, respecting explicit existing overrides.

In Pulse, independent confirmed ledgers rebuild from the account journal. Each verified closed Exec parent contributes cash after commissions and reported funding. The Core decision gates **increases** from Exec Axis, Block carry and Relate at entry. It does not replace the ordinary validated parent entry or disable risk reduction. The unqualified parent remains able to build a record. Historical simulation and account PF are separate. Python trade_sim reports Core membership from preceding weighted simulated closes within its input history, excluding tied timestamps. No recent-window cap is applied.

## One-minute and ten-second checks

Run `node minute-exec.mjs DIRECTORY` with aligned *.bin little-endian float64 UTC-ms/open/high/low/close/volume rows. The committed minute-results.json uses 32 BingX markets, 84 days and the last 28 days for scoring. Fixed reversal probe, independent side, TP and maximum hold. Four fixed stage windows (10, 6, 6, 4), then last8 EndCheck, then the cumulative Core gate. It runs one configuration per lane rather than enumerating all possible Last/Pause/Next combinations. It is not a full account simulation. The same candidate can occur under multiple settings. Do not sum comparisons as independent orders. Net and realized drawdown use a fixed nominal unit. Fees 10 bp round trip, stress 15 bp. Stop first for ambiguous bars, gap losses at the worse open. No funding, spread, queue or minimum lot model.

Public trade snapshots can also be taken with `python recent-trades.py DIRECTORY > trades.ndjson`, then `node recent-replay.mjs trades.ndjson`. Snapshot lengths depend on trade intensity. Use this short check only for timing and bracket validation. Each gap starts a fresh segment. Unresolved trades are listed separately. It does not estimate long-run returns.

## Historical Post-Main reference

The older CoreResults helper and core-panels.csv below are retained for offline comparisons only. They are no longer the execution decision.

## Panels

Use scanBTC([januaryText,februaryText],stageOnly) with hourly-panel.json inputs and scan(files,stageOnly) with the 20 CSV texts described in MICRO-PANEL.md. Both test the 24-hour reversal with a one-hour hold, one book per instrument and daily time slot. The 20-market panel uses 12 consecutive five-minute bars per hour and inherits the source's 40-minute offset. Different sides of this reversal share the time-slot history. These are comparison panels, not TP1–4 results. Costs 10 bp round trip, stress 15 bp. Fixed equal unit entries with no account cap. Positive and negative hours group by exit. Core is the subset passing the post-Main check. Final is the original independent reference repeated for each comparison. Intervals use days 1–42 and 43–60 for BTC and days 1–21 and 22–30 for the multi-market panel. These data have been inspected before. No forward validation or live promotion.

## Public trade capture

Use Node 22+ in this directory. The recorder subscribes only to public linear swap trades. It is not started by the engine. Protocol reference [CCXT BingX adapter](https://github.com/ccxt/ccxt/blob/master/ts/src/pro/bingx.ts).

```sh
node record-bingx.mjs BTC-USDT > btc-session.ndjson
node run-ten.mjs btc-session.ndjson
```

Record one symbol per file. Never concatenate disconnected sessions. First and incomplete buckets are discarded. Windows use trade timestamps and 3 seconds of allowed lateness. Discard a session if a late-trade error occurs. Missing intervals reset signal history and abort replay if an order straddles the gap. Trade IDs are not assumed available. Duplicates and completeness cannot be independently verified. Timing, packet order and subscription behavior still need exchange verification. The replay uses the last 24 complete ten-second bars and a one-bar delay. It compares 300/600/900 seconds and SL ratios 1/1.5/2. Opposing signals cancel, one position at a time, unresolved positions excluded. No interpolation from minute bars.
