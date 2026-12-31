# Gate.io 10-second TP1–4 evaluation

The corrected 15-symbol December replay closed **1,345 paper positions at PF 0.374**, with **one positive hour out of 20**. The highest PF with at least 100 closes in either ten-day archive evaluation was 0.559. The two shortlisted price-action signals produced zero Real-stage passes and zero executed positions through the full stage pipeline in both archive windows.

## Corrected December replay

The replay now requires positive volume on the 10-second candle that originates a shadow or Exec entry. Verified empty intervals still advance the replay clock and contribute to indicator history. Running the previous and corrected engines with identical candle hashes and settings removed 11,375 signals and 1,416 closes. Real Core PF increased from 9.614 to 10.430 on the selected Real windows, while settled Exec PF dropped. Each replay charges 0.075% on each simulated fill's notional and assumes zero added slippage. Net and drawdown use the notional of one base position as their unit. [Candle manifest](recent/inputs.json) · [Signal counts](signal-counts.csv)

| December 30–31 UTC | Closes | Settled PF | Positive hours | Negative hours | Closed drawdown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mirrored Sets before the correction | 2,761 | 0.404 | 2 | 12 | 336.25% |
| Mirrored Sets after the correction | 1,345 | 0.374 | 1 | 12 | 190.52% |
| Corrected mirror with 150 End/Pause/Next combinations | 410 | 0.320 | 1 | 7 | 74.87% |
| Corrected best-ranked Set, Axis off | 318 | 0.282 | 2 | 11 | 50.37% |
| Corrected best-ranked Set, Axis on | 303 | 0.277 | 2 | 11 | 49.16% |

The End arm checked Last 1–6, Pause 1–5 and Next 1–5. It counted 39,672 qualifying lane admissions across 410 closed parents. The replay capped each parent at one volume unit. Axis was tested in the existing best-ranked mode with the same settings on both arms. The Block and Relate Overall comparison used the 1,345 corrected mirrored parents. Block raised zero positions. Relate raised six and moved weighted PF from 0.37359 to 0.37415, with one positive hour in both arms. [December HTML with orders, stops, targets and stages](recent/index.html) · [Four-hour CSV](recent/four-hour.csv) · [Block and Relate ledger](overall-sizing.csv)

| TP step | Corrected mirrored closes | Settled PF | Closed net |
| --- | ---: | ---: | ---: |
| 1 | 123 | 0.156 | −24.11% |
| 2 | 56 | 0.064 | −13.92% |
| 3 | 370 | 0.313 | −51.91% |
| 4 | 796 | 0.461 | −94.51% |

## Archived market coverage

Gate's public archive supplied complete BTC, NEAR and SUI candles for October 1–20. Five of eight audited symbols still have unresolved intervals. November 1–20 uses verified BTC and NEAR candles. Each staged run uses ten days of prehistory and ten trading days. UTC dates below include the last trading day listed. [October reconciliation](october/inputs.json) · [November reconciliation](november/inputs.json) · [Other sources for longer 10-second history](../gate-10s-tp-low/historical-data.md)

## TP1–4 entry screen

The pre-Base screen compares 288 configurations on each ten-day interval. It uses four signal families with two parameterizations each, TP1–4, absolute stops of 0.15%, 0.30% and 0.55%, and holds of 4, 12 and 30 minutes. The TP1 cost-adjusted target is 0.25% and TP2–4 use 0.20%, 0.30% and 0.40%. The engine uses stop-first handling when both levels are reached in one bar. Each configuration permits one open position per symbol. Each random control matches eligible signal counts by symbol, side and UTC entry hour and uses the same exit rules. Controls use seeds 31, 57 and 91. Both signals and controls need a traded entry candle. The final configured hold duration of each interval is reserved for settlements.

| Window | Symbols | Best PF at TP1 | TP2 | TP3 | TP4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| November 1–10 development | 2 | 0.318 | 0.206 | 0.408 | 0.483 |
| November 11–20 separate evaluation | 2 | 0.317 | 0.195 | 0.415 | 0.502 |
| October 11–20 separate evaluation | 3 | 0.355 | 0.212 | 0.485 | 0.559 |

Each best-PF cell requires at least 100 closed orders. The best development cell under that rule was shock continuation at TP4. It closed 652 positions at PF 0.483. Its three controls reached 0.554, 0.652 and 0.574. Wick reclaim and shock reversal each beat all three development controls and were carried into both separate windows with unchanged TP4, 0.55% SL and 30-minute hold.

| Signal | Window | Closed | PF | Best of 3 random controls | Positive hours of 240 | Negative hours |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Wick reclaim | November 1–10 | 341 | 0.479 | 0.419 | 60 | 78 |
| Wick reclaim | November 11–20 | 506 | 0.502 | 0.429 | 81 | 103 |
| Wick reclaim | October 11–20 | 659 | 0.559 | 0.399 | 90 | 114 |
| Shock reversal | November 1–10 | 403 | 0.467 | 0.388 | 48 | 68 |
| Shock reversal | November 11–20 | 612 | 0.495 | 0.397 | 61 | 93 |
| Shock reversal | October 11–20 | 888 | 0.550 | 0.428 | 69 | 118 |

[Full development screen](november-development-screen.json.gz) · [November evaluation screen](november-forward-screen.json.gz) · [October evaluation screen](october-forward-screen.json.gz)

## Full-stage results

Each signal and direction ran as an independent Set. At Base the passing-window PF for the two candidates combined was 1.198 in October and 1.069 in November. The corresponding forward validated Base positions settled at PF 0.357 and 0.625. October had three passing Base Set-hours and zero passing Main Set-hours. November had three passing Base Set-hours and two passing Main Set-hours. Both windows produced zero Real passes with End lanes on or off. The ratio controls also closed zero positions.

The existing Micro compression breakout at TP4 was profitable in the December subset, with 155 closes at PF 1.075. A separate replay of that unchanged signal and its seven existing absolute stops closed 11 positions at PF 0.207 in October and zero in November. October Real Core PF reached 2.634 on 48 observations in the qualifying windows. [October stage and four-hour HTML](october/index.html) · [November stage and four-hour HTML](november/index.html) · [All replay results](replay-results.csv)

## Reproduction

Build the verified symbol datasets using the dates and source files in the candle manifests. The ratio control, shorter-window profile and compression breakout test are saved as offline replay overlays. The replay script applies the local base overlay before those inputs. The shortlisted study signals are scoped to the research process. [Ratio overlay](ratio-profile.json) · [Shorter-window overlay](shorter-window-profile.json) · [Compression breakout overlay](compression-tp4-profile.json)

```sh
python -B scripts/subminute_price_action_study.py --data gate-november \
  --offset-days 10 --days 10 --out screen-november.json

python -B scripts/replay_subminute_candidates.py \
  --profile reports/gate-10s-forward-check/shorter-window-profile.json \
  --data gate-november --symbols 2 --last-hours 240 --eval-every 3600 \
  --stage-details --end-lanes --cache candidates-november.pkl --out candidates-november.json
```

Use `--offset-days 0` for November development. Use the verified October dataset and `--symbols 3` for the October stage replay. Omit `--end-lanes` for the paired ordinary execution path. The Python study reproduced all 288 October result rows and the staged November replay reproduced all candidate stage results.
