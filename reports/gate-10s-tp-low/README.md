# Gate.io 10-second TP1–4 replay

The December figures on this page precede the correction for entries on empty ten-second candles. The follow-up contains the corrected 15-symbol comparison and two independent ten-day archive replays. [Corrected results](../gate-10s-forward-check/README.md)

CTS-G can now qualify and replay native 10-second USDT futures candles with separate timeframe identities. Entry and exit clocks use the completed ten-second bar. Last N, Exec End, Pause and Next keep their order-count semantics, while time holds, cooldown and drawdown use elapsed time. The absolute stop grid accepts 0.10%–0.80% in 0.05% steps alongside the per-TP ratio grid.

## December 30–31 UTC

The sample has 15 symbols, four hours of prehistory and twenty trading hours. The replay charged Gate's published 0.075% taker rate separately on each simulated fill's notional, with zero added slippage. It tested Micro compression breakout, Micro impulse retest and failed breakout reversal. The 12-minute profile also tested CTS-A-O Axis reversal. Shorter-window and longer-hold runs use the same sample as engineering diagnostics. [Method, capture and fee snapshot](inputs.json)

| Profile | Closes | Real Core PF | Exec PF | Positive hours | Negative hours |
| --- | ---: | ---: | ---: | ---: | ---: |
| Standard ratio and absolute-stop profiles | 0 | — | — | 0 / 20 | 0 |
| Shorter windows, narrow caps | 48 | 393.360 | 0.081 | 0 / 20 | 2 |
| Shorter windows, wider caps | 58 | 216.348 | 0.085 | 0 / 20 | 2 |
| Shorter windows, narrow caps with End | 0 | 393.360 | — | 0 / 20 | 0 |
| 12-minute holds including CTS-A-O | 2,761 | 9.614 | 0.404 | 2 / 20 | 12 |

The narrow run had five passing Real Set-hour samples. Its high in-window PF came from very little observed loss. The strategy reads execution decisions every ten seconds, so the hourly stage sample can miss brief periods of Exec eligibility. The 12-minute profile increased frequency and settled at −315.22% of one base order's notional, with 336.25% closed drawdown in the same units. The 15-symbol one-minute November comparison settled 3,015 positions at PF 0.407, with 27 positive hours out of 240. [Detailed Gate closes](index.html) · [November one-minute replay](november-1m/index.html)

The Overall sizing comparison evaluated each parent on strictly earlier settlements. In the 12-minute Gate profile, the combined Block and Relate policy raised 37 entries and changed PF from 0.40416 to 0.40445 while increasing closed drawdown. It raised 23 entries in the November minute comparison and reduced PF. The research policies stay opt-in. [Sizing ledger](overall-sizing.csv) · [Policy settings](../../presets/tp-low-overall-research.json)

- [Four-hour Gate settlements](four-hour.csv) · [Profile results](profiles.csv) · [Signal counts](signals.csv)
- [Longer 10-second data options and coverage audit](historical-data.md)
