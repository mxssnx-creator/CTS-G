# TP1–4 Base, Real Core PF and stop grid

The engine now accepts a Base PF of exactly 0.90 for x01 TP1 and TP2. The cap applies before Main. TP3 and TP4 keep their previous Base caps of 0.86 and 0.90. Settings supports independent 0.10–0.80 stop-ratio grids, effective ratio limits and price floors for TP1 and TP2. The per-step stop model measures the ratio against the gross modeled target. Auto SL deduplicates identical tapes within each step and direction so TP1 can no longer consume TP2's evidence.

Core PF uses the selected Real lane's entire qualifying Last N window at each evaluation. The report pools its gains and losses and shows the minimum PF weighted by the losses in those windows. The same paper close can appear in more than one hourly sample. Exec PF uses subsequent settled positions after the execution gates. Closed drawdown is expressed in units of one base order's notional.

## One-minute comparisons

The November 11–20 UTC replay used 30 symbols. The August 11–20 UTC replay used 15. Each used 10 days of prehistory, 10 trading days, two independent indications in both directions, a 0.10% round-trip paper cost and zero modeled slippage. Profiles with End enabled cap the combined size at one unit per Set and evaluate all 150 End, Pause and Next lanes. [Candle source](https://data.binance.vision/?prefix=data/futures/um/monthly/klines/)

| November profile | Sets | Closes | Real Core PF | Exec PF | Positive hours | Negative hours | Closed drawdown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Previous Base caps | 16 | 907 | 2.792 | 0.592 | 52 of 240 | 58 | 77.23% |
| TP1–2 Base cap 0.90 | 16 | 832 | 2.801 | 0.577 | 52 of 240 | 53 | 81.49% |
| TP1–2 thin stop grid and one-unit End cap | 128 | 620 | 2.596 | 0.664 | 47 of 240 | 52 | 52.62% |
| TP1–2 thin stop grid, End off | 128 | 2,352 | 2.596 | 0.669 | 91 of 240 | 100 | 169.88% |

The thin grid modeled 0.02%–0.16% price stops against 0.20% gross targets on TP1 and TP2. The 620 closes in its End profile came from TP3 and TP4. Every August profile had zero closes. The Real qualification figures and the subsequent settlements support keeping the optional grid out of the live default.

The independent sizing diagnostic used strictly earlier closes from the same Exec parents. On the November thin profile with End off, Auto Block made no raises. Relate raised 253 parents, reduced weighted PF from 0.669 to 0.667, and increased closed drawdown from 169.88% to 176.28%. Strict Axis took 18 parents at PF 0.114. The combined profile made the same 18 admissions. [Sizing diagnostic](2026-11/coordination.csv)

The previous branch's count-based Last N experiment used the same November candles with its original Base caps. It closed 5,123 positions at PF 0.645, with 98 positive hours and 110 negative hours. The frozen entry screen closed 862 at PF 0.594 and 51 positive hours. [Prior audit](../x01-exec-candidates/README.md)

- [November detailed replay](2026-11/index.html) · [four-hour CSV](2026-11/four-hour.csv) · [stop geometry](2026-11/set-geometry.csv) · [configuration and provenance](2026-11/inputs.json)
- [August detailed replay](2026-08/index.html) · [four-hour CSV](2026-08/four-hour.csv) · [stop geometry](2026-08/set-geometry.csv) · [configuration and provenance](2026-08/inputs.json)
