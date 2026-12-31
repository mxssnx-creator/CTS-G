# CTS-G 100-symbol, three-day TP1–15 replay

The evaluation covers October 18–20, 2026 UTC on 100 Gate USDT perpetuals at ten-second cadence. October 17 supplies development and prehistory. The cohort consists of the first 100 verified contracts in the audited turnover rankings, including perpetuals linked to equities, ETFs and crypto. The ranking snapshot is from December 31 UTC. Data availability and the later ranking affect which contracts are represented. Native candles supplied 47 complete contracts, and public raw trades resolved the gaps for the other 53. [Symbol list, source files and capture hashes](inputs.json) · [Gate raw archive reconciliation](../gate-trade-archive-10s/README.md)

## Indications and stop tuning

The development screen compared 530 configurations over TP1–15. It tested one-minute compression breakouts with volume confirmation, a trend-aligned breakout variant, quiet-market wick reclaims, short impulse reversals, and the previous wick control. Each configuration used a 6- or 18-minute hold and an effective stop from 0.10% to 0.80%, according to the step's modeled target. The stop ratio uses the engine's two-decimal precision. The gross target at TP1 includes 0.15% budgeted cost, giving a 0.25% target. The replay charges 0.075% on both simulated fill notionals with zero added slippage.

One configuration per step was frozen using October 17 data. The selection preferred at least 100 closes and PF at least 1, with positive-hour coverage, PF, drawdown and order count in the ranking. The held-out simulation also applied the next tighter screened stop to each selected signal. The three matched random controls keep symbol, side, eligible entry hour, exits and hold fixed. The screen permits one position per symbol within each configuration. The stage study uses the selected geometry, reads prior settlements at each decision clock, and keeps long and short Sets independent. [Per-step screen and stop comparison](tp-screen.csv) · [All development cells and frozen selections](study.json.gz)

The microstructure research on queue imbalance and price impact uses quote queues and best bid/ask order flow. The replay here uses observable price, range and traded volume in completed candles. [Queue imbalance study](https://arxiv.org/abs/1512.03492) · [Order-book events study](https://arxiv.org/abs/1011.6402)

All 72 pre-Base hours lost money at TP1–9 under the selected configurations. TP13 had the highest settled PF in the pre-Base screen, 0.632 on 9,348 closes, with five positive hours and 67 losing hours. The best matched random TP13 control reached 0.618. The next tighter TP13 stop reduced PF to 0.617 and left two positive hours. [Per-step closes, profit factor and drawdown](tp-screen.csv)

A separate loss-hour diagnostic applied the quiet reclaim, quick breakout and trend breakout to TP1–4 with the same stops and holds. These 12 configurations closed 13,338 to 41,209 paper positions each. Every configuration had 72 losing hours, with PF between 0.078 and 0.314. [Alternative indications by TP step](alternative-indications.csv)

The TP1–2 sensitivity sweep also evaluated all 15 absolute stops from 0.10% to 0.80% at 0.05% intervals on the same three days. The strongest diagnostic PF was 0.269 for TP1 and 0.159 for TP2, both at 0.80%. Those distances exceeded the selected ratio ceilings. All 30 cases had 72 losing hours. [Complete TP1–2 stop grid](micro-stop-grid.csv)

## Stage qualification and settled results

Each indication and direction runs as an independent Set within its TP step. The standard path uses the configured Last N windows with the TP1–2 Base PF caps at 0.90. The End arm adds 150 independent combinations of Last 1–6, Pause 1–5 and Next 1–5, capped to one nominal volume unit per parent. The tighter arm uses the next narrower development grid stop at each step. [Stage PF and passing Set-hours](stage-summary.csv)

The tighter arm lowered closed drawdown from 350.01 to 265.27 percentage points of one base position's notional. Its settled PF increased from 0.631 to 0.673 while closes fell from 1,980 to 1,600. TP1–3 closed zero positions in both arms. Their Real Core PF values were 1.777 and 1.831 on the qualifying windows. Block and Relate Overall raised zero positions in the standard and tighter-stop replays. The combined sizing policy raised 41 positions in the full shorter-window arm, moved weighted PF from 0.60885 to 0.60871, and left both hourly counts unchanged.

The 0.90 Base PF cap admitted three TP1 Set-hours and one TP2 Set-hour on standard stops. Both steps had zero Main passes. TP3 passed Main in five Set-hours and Real in one, with zero Exec passes. The TP4 arm settled 133 orders at PF 0.299 on standard stops and 15 at PF 0.295 on tighter stops.

The full shorter-window arm closed 16,155 positions at PF 0.609, with three positive hours and 68 losing hours. Its 945 TP1–4 closes were identical to the isolated TP1–4 run. The shorter-window TP1–4 test closed 945 positions at PF 0.368. It had two positive hours and 34 losing hours. The individual steps closed 7 at TP1, 0 at TP2, 218 at TP3 and 720 at TP4. Real Core PF reached 13.150 on its qualifying windows.

The 150 End combinations credited 48,857 lane admissions across 403 closed parents at the one-unit cap. This arm settled at PF 0.302, with five losing hours and zero positive hours. Its stage qualification totals matched the standard replay. The prior wick control closed 464 positions at PF 0.226. Tighter stops with End closed 354 orders at PF 0.428, with one positive hour, five losing hours and closed drawdown of 99.72 percentage points. [Settled profile results](simulation-summary.csv) · [Block and Relate comparison](overall-sizing.csv)

[Full trade-by-trade HTML](index.html) · [Every settled hour](hourly.csv) · [Four-hour results](four-hour.csv) · [Four-hour results by TP](tp-by-four-hour.csv) · [Actual costs and drawdown by TP](executed-tp-economics.csv)

## Reproduction

Use the manifest's symbol list and the Gate archive importer for October 17 through October 20. The importer takes an exclusive `--end 2026-10-21`. The commands below assume the verified inputs are in `gate-100`.

```sh
python -B scripts/subminute_tp_study.py --data gate-100 --workers 3 --out study.json
python -B scripts/replay_subminute_tp.py --study study.json \
  --profile reports/gate-10s-forward-check/shorter-window-profile.json \
  --data gate-100 --symbols 100 --last-hours 72 --eval-every 3600 \
  --stage-details --jobs 2 --eval-workers 2 --cache stages.pkl --out stages.json
```

The saved offline configs can also be passed directly to `--study`. Use `--end-lanes` with the same cache for the paired End/Pause/Next replay. Use `--tight-stops` with a separate cache for the tighter-stop arm. [Selected and tighter configurations for TP1–15](selected-offline-configs.json)
