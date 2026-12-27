# Post-Main evaluation and 10-second replay

All modules here are offline or public market data only. Existing execution policies and Last/Pause/Next defaults stay intact.

## Core Results

In ExecutionPipeline supply a policy such as
```js
{check:'reference', sizing:'unit', coreResults:{
  stageOnly:true, baseN:4, mainN:4, minBase:1, minMain:1.05, auto:false
}}
```
This is an experimental comparison. Without coreResults the legacy Final decision applies. For the panel comparison use a null lifetime edge and stage floor 1.05. An enabled account edge or end check can additionally reject orders.

Each exact source book records a unique result per admission. Active Base paths must clear their configured stage filters. Unless stageOnly is true an additional raw PF test applies. Main requires a Base admission, a Main path and adequate PF from prior Base settlements. The Core decision uses the trailing PF of prior Main settlements. Real and Final remain shadow comparisons. Auto raises the Main threshold by 0.15 if its recent PF after 5 bp extra cost is below one. Full samples required. Skipped entries cannot train deeper levels. Core Relate uses accepted shadow outcomes per set rather than Final path multiplicity.

## Panels

Use scanBTC([januaryText,februaryText],stageOnly) with hourly-panel.json inputs and scan(files,stageOnly) with the 20 CSV texts described in MICRO-PANEL.md. Both test the 24-hour reversal with a one-hour hold, one book per instrument and daily time slot. The 20-market panel uses 12 consecutive five-minute bars per hour and inherits the source's 40-minute offset. Different sides of this reversal share the time-slot history. These are comparison panels, not TP1–4 results. Costs 10 bp round trip, stress 15 bp. Fixed equal unit entries with no account cap. Positive and negative hours group by exit. Core is the subset passing the post-Main check. Final is the original independent reference repeated for each comparison. Intervals use days 1–42 and 43–60 for BTC and days 1–21 and 22–30 for the multi-market panel. These data have been inspected before. No forward validation or live promotion.

## Public trade capture

Use Node 22+ in this directory. The recorder subscribes only to public linear swap trades. It is not started by the engine. Protocol reference [CCXT BingX adapter](https://github.com/ccxt/ccxt/blob/master/ts/src/pro/bingx.ts).

```sh
node record-bingx.mjs BTC-USDT > btc-session.ndjson
node run-ten.mjs btc-session.ndjson
```

Record one symbol per file. Never concatenate disconnected sessions. First and incomplete buckets are discarded. Windows use trade timestamps and 3 seconds of allowed lateness. Discard a session if a late-trade error occurs. Missing intervals reset signal history and abort replay if an order straddles the gap. Trade IDs are not assumed available. Duplicates and completeness cannot be independently verified. Timing, packet order and subscription behavior still need exchange verification. The replay uses the last 24 complete ten-second bars and a one-bar delay. It compares 60/300/900 seconds and SL ratios 1/1.5/2. Opposing signals cancel, one position at a time, unresolved positions excluded. No interpolation from minute bars.
