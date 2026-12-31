# TP1–4 and TP2 execution follow-up

This offline sensitivity replay uses the same 100 verified Gate USDT perpetuals and the same October 18–20, 2026 UTC evaluation period as the prior study. The universe contains crypto and equity-linked contracts. October 17 supplies development and prehistory. All simulations use ten-second data, 0.075% taker fees on each modeled fill's notional, and zero added slippage. [Input manifest and replay settings](inputs.json) · [Prior 100-symbol study](../gate-100-symbols-3-days/README.md)

## Last N and End/Pause/Next fixes

The display retained the newest 200 orders per stage. That same truncated tape initialized Pause/Next, so trimming away an earlier close could shift the lane's state even when its newest results stayed the same. End now reads the full visible Exec tape of the selected path. Main, Real and Exec displays retain their existing limits. The replay and the engine use the same stream rule. Regression coverage includes a TP2 execution, a 201-close counterexample, tied closes, and all 150 independent End combinations.

The settings parser now accepts a TP1-specific PF floor and PF floors for thin SL ratios. The offline runner saves each explicit PF through the configuration's `lastNLanes` policy. In the fixed-floor runs, Base-only caps and later floors use the values below. The stage engine still applies its configured later-stage PF increments.

| TP step | Base cap | Starting later-stage PF |
| --- | ---: | ---: |
| 1 | 0.86 | 1.04 |
| 2 | 0.80 | 1.02 |
| 3 | 0.86 | 1.06 |
| 4 | 0.90 | 1.08 |

## TP2 economics and measured qualification

The two development screens evaluated 432 nominal-target cells and 468 fee-adjusted cells. They cover six signal families, three hold lengths, and effective stops tested from 0.05% through 0.40% where the step allowed them. Candidate choices were made on October 17. The subsequent three-day replay is a same-period sensitivity comparison against the earlier report.

On identical shock-reclaim signals with a 0.21% stop and 25-minute hold, the TP2 gross target moved from 0.20% to 0.35% when the replay added cost to TP2. The nominal target produced 3,430 closes at PF 0.115 before Base. The wider target produced 3,416 at PF 0.307. Both had 72 losing hours. The separately tuned 0.35% profile used a 0.399% stop and reached pre-Base PF 0.380 on 3,353 closes. Its qualifying Base windows passed 18 Set-hours, its Main windows passed two, and Real passed zero. [Matched TP2 geometry](matched-tp2.json) · [Step and stop comparisons](pre-base-screen.csv) · [Stage attribution](stages.csv)

The prior TP1–4 configuration reproduced 945 closes at PF 0.368, with two positive hours and 34 losing hours. Its paired corrected End run closed 119 positions at PF 0.311, with four positive hours and 11 losing hours. The End pair held geometry, Last N and floors fixed. [Profile totals](profile-summary.csv) · [Step totals and stop caps](steps.csv) · [Hourly results](hourly.csv) · [Four-hour results](four-hour.csv) · [Trade-by-trade HTML](index.html)

## TP2 execution with independent signal lanes

The higher-frequency arm ran shock reclaim and burst fade as four independent Sets, one per indication and direction. It used the responsive Last N windows, a 0.35% gross target, a maximum stop/target ratio of 1.14, a 0.399% stop, and a 25-minute hold. It recorded 73 passing Base Set-hours, 23 at Main, two at Real, and one at Exec. All 78 closed positions came from burst fade. Settled PF was 0.308, with one positive hour and 12 losing hours. The selected Real windows contained six observations with gains and zero recorded losses. The paired End replay opened zero positions. At each of the 78 reference entry clocks, the exact selected Exec path had zero prior closed paper orders. All 150 End lanes therefore stayed closed. The 0.301% tighter stop closed eight TP2 orders at PF 0.266. Every tested execution profile with closed positions had settled PF below 1. Drawdown figures use the notional of one base position as their unit. [TP2 End admission trace](tp2-end-admission.csv) · [TP2 profile and risk settings](profiles/tp2-throughput.json) · [Stage and closed-order results](profile-summary.csv)

## Reproduction

Build the verified October 17–20 data from the earlier 100-symbol manifest and use the exclusive end date `2026-10-21`. The previous profile and the tuned research configurations are saved in `profiles/`. This command runs the isolated, fee-adjusted TP2 configuration through the responsive gates.

```sh
python -B scripts/replay_subminute_tp.py \
  --study reports/gate-100-tp2-followup/profiles/tp2-responsive-fee.json \
  --profile reports/gate-100-tp2-followup/profiles/tp2-responsive-overlay.json \
  --shorter-windows --data gate-100 --symbols 100 --last-hours 72 \
  --eval-every 3600 --stage-details --jobs 2 --eval-workers 2 \
  --cache tp2-responsive.pkl --out tp2-responsive.json
```
