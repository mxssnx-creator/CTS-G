# TP1–4 with the x01 Last N engine

These are paper replays of 16 Sets, using mean stretch reversal and Micro ignition with trend. Each source uses both directions and TP steps 1–4. The first ten days of each month supply candle history. The next ten days run the engine at one-minute intervals and record hourly stage samples. The engine deducts a fixed 0.10% round-trip paper cost and models zero slippage. This comparison covers the strict Exec parent stream and its End lanes. Exchange lots, available margin, fills and the separate Axis, Block and Relate strategies are outside this replay. [Candle source](https://data.binance.vision/?prefix=data/futures/um/monthly/klines/)

The October comparison keeps the x01 Base windows, the TP1–4 Base PF caps of 0.80, 0.83, 0.86 and 0.90, factor 3 and Auto PF settings across four profiles. The shorter profile uses Main Long 6 or 10, Real Long 4 or 8, and Exec Short 4, 8 or 12. The two End profiles add all 150 combinations of End 1–6, Pause 1–5 and Next 1–5. The September and November cases use the shorter profile with End, frozen after October. The symbol universes also differ across months. The input files record the full patch and archive hashes.

At this paper cost, TP1 and TP2 both have a modeled gross target of 0.20% because of the engine's cost floor. They retain separate Base PF caps. TP3 and TP4 use gross targets of 0.30% and 0.40%. The modeled stops are 0.40% for TP1–3 and 0.50% for TP4 at the tested SL ratio of 1.25.

The native engine used to include a zero-count Short or Last block when forming a child Set. The block failed with zero gain, so the engine silently omitted the child. In the October x01 replay with End off, the number of closes changed from zero to 76 after the repair. Native and Python now agree on the disabled block and empty lane cases.

Stage tables show the input tape, passing window observations and the paper closes admitted after each stage. The four-hour ledger groups simulated closes by settlement time. It shows parent counts, nominal End lane orders and volume-weighted PF. Drawdown uses closed results and units of one base order's notional.

| Month, shorter profile with End | Symbols | Closed positions | Exec PF | Lane-weighted PF | Positive hours | Negative hours | TP4 PF |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| September | 25 | 279 | 1.217 | 1.124 | 30 / 240 | 25 | 1.713 |
| October | 15 | 35 | 1.126 | 1.130 | 6 / 240 | 6 | 2.296 |
| November | 30 | 907 | 0.592 | 0.589 | 52 / 240 | 58 | 0.729 |

TP1–3 had no profitable month in the frozen profile. TP4 led in September and October and lost in November. No profile qualified for live defaults.

| November control | Closed positions | Exec PF | Positive hours | Negative hours | Closed drawdown at one unit per parent |
| --- | ---: | ---: | ---: | ---: | ---: |
| x01, End off | 1,035 | 0.563 | 46 | 52 | 98.93% |
| Shorter windows, End off | 3,413 | 0.621 | 93 | 104 | 255.31% |
| Shorter windows, End bank | 907 | 0.592 | 52 | 58 | 77.23% |

Full lane sizing in November's End profile pushed closed drawdown to 8,790.20% of one base order's notional, with 107,168 nominal lane units across the window and up to 150 units at one entry.

- [September frozen profile](2026-09/index.html) · [four-hour CSV](2026-09/four-hour.csv) · [inputs](2026-09/inputs.json)
- [October four-profile replay](2026-10/index.html)
- [October four-hour CSV](2026-10/four-hour.csv)
- [October archive hashes, exact profile settings and TP/SL geometry](2026-10/inputs.json)
- [November replay with same-candle controls](2026-11/index.html) · [four-hour CSV](2026-11/four-hour.csv) · [inputs](2026-11/inputs.json)
