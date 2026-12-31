# x01 · TP1–4 and ten-second execution

31 December 2026. Comparison with 080839d2. This is a paper study. The BingX worker retains its screened profile, position limits and exchange data source. Gate prices never place or manage a BingX order.

## Execution

* The new optional integer `stopBps` accepts 10 through 80 in increments of five. These are absolute price stops of 0.10% through 0.80%. Existing ratio exits keep their 0.20% minimum. The suffix `~b15` separates a 15 bp Set from all other stops. New profiles use zero for the unused ratio.
* At 10 bp round-trip costs TP steps 1–4 have reference moves of 20, 30, 40 and 50 bp. The grid therefore tests up to 4, 2.667, 2 and 1.6 times the reference move. Trailing-only variants use that reference for activation and distance. Their exits have no fixed target.
* Indicators in staged replay see fully closed minutes. The next open is the first possible entry. Stops precede targets on ambiguous bars. A new trailing peak applies to subsequent bars. Holds and pauses remain in minutes. A zero-volume frame cannot open a new position or a DCA leg. The separate signal study also evaluates native ten-second signals.
* A Set can override its parallel End windows using `stageFit.additionalEndN`. The 532 signed rules retain separate Last, Next, Pause and direct histories. Multiple votes on one entry produce at most one order. Block aligns current and previous count windows with whole settlement events when complete groups are enabled. Relate includes a whole simultaneous settlement at the first qualifying sample boundary. Each relation fits on its own history.

## Signal research

[Gate USDT futures candles](https://www.gate.com/docs/futures/api/index.html) provided 8,640 closed 10s candles for each of 16 markets ending 31 December 14:19 UTC exclusive. This endpoint rejected historical requests beyond the latest 10,000 observations during this run. The longer series used 12 Binance USDT perpetual aggregate-trade archives per day from 21–28 December. The common interval ends one minute early. The archive converter verifies SHA-256 and continuous trade IDs. Empty intervals carry the previous trade price with zero volume.

The study adapted Keltner reset and drive, VWAP turn and money-flow trend from CTS-C 7add847, a volume-confirmed VWAP cross from CTS-A-O 7a74331, and buffered break and channel reclaim from CTS-S e98842a. See [Price Channels](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-overlays/price-channels) and [Keltner Channels](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-overlays/keltner-channels). Prior windows exclude the current bar.

The screen crossed seven patterns, three lookbacks, two resolutions, two sides, two modes, six TP steps, 15 stop distances, four exits and two holds. Of 120,960 combinations, none cleared PF 1 in both the first four days and the next two with at least 30 and 15 settlements. Ranking maximized the weaker of these two PFs. The last two days and Gate day were excluded from ranking. Two distinct minute signals per step advanced to a diagnostic portfolio replay regardless of qualification.

| Diagnostic portfolio | 1m entries / PF | 10s entries / closed / PF | 10s PF +5 bp |
|---|---:|---:|---:|
| Gate 16 markets, final 12h | 23 / 0.523 | 23 / 21 / 1.126 | 0.690 |
| Binance 12 markets, final 2,879 minutes | 96 / 0.528 | 112 / 112 / 0.865 | 0.667 |

The Gate replay had ten profitable hours with closes and one losing hour. The Binance replay had 19 and 23. With the previous 28 Sets alone the 10s replays had zero Gate entries and 25 Binance entries at PF 1.710. On BingX 200 markets × 7 days, the 12 additions reached 684 entries but PF fell to 1.050 and stress PF to 0.886. The channel candidates remain excluded from defaults.

## Selected paper portfolio

The `--tp-study` switch enables all three additions in [x01_tp_study.json](scripts/x01_tp_study.json) alongside the screened profile. It keeps two existing RSI TP3 Sets. Each addition uses a 5-minute signal, a 60-minute maximum hold and an 80 bp stop. TP1 uses short s-failure 24 with scalp trailing and End 20/30/45 at minimum PF 1.25. TP2 uses long RSI momentum and TP4 uses short s-failure 20, both trailing-only with End 10/30/45 at minimum PF 1.10. These are exploratory choices after comparing outcomes, including 24 Micro variants at 35, 55 and 80 bp. They are not verified live defaults.

BingX closed minute data, 3 days of warm-up and 10 bp round-trip costs. Changes below compare the parent revision and the full research portfolio. PF and drawdown use realized, weighted results in base-notional units. Entry counts include open positions. UTC periods with no settlements are omitted. The first and last days can be partial.

| Markets × days | Entries | PF | Max drawdown | Losing hours | Losing days | New PF +5 bp |
|---|---:|---:|---:|---:|---:|---:|
| 100 × 30 Dec | 733 → 786 | 1.231 → 1.346 | 0.27851 → 0.22321 | 154 → 170 | 18 → 14 | 1.190 |
| 200 × 7 Dec | 278 → 326 | 1.279 → 1.155 | 0.08784 → 0.05409 | 52 → 60 | 4 → 3 | 0.983 |
| 100 × 14 Nov | 358 → 373 | 1.068 → 1.143 | 0.1494 → 0.16828 | 68 → 68 | 10 → 9 | 1.005 |
| 60 × 14 Sep | 157 → 164 | 0.790 → 0.902 | 0.2144 → 0.16606 | 42 → 41 | 9 → 8 | 0.797 |

The December windows overlap and influenced selection. [Previous results and conventions](X01-DIRECTIONAL.md) apply. On unchanged books with only the new relation logic, the 30-day portfolio produced 733 entries, PF 1.234 and drawdown 0.27499. The 7-day control delivered 278 entries and PF 1.284. The new paper preset alone produced no Gate orders in the last 12h including the original books. Binance 10s showed 25 entries at PF 1.599 versus 25 at 1.710. The separate channel experiment above is excluded from this preset.

| TP | December 30d entries | Wins | PF | PF +5 bp | December 7d entries | PF |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 76 | 60 | 2.162 | 1.625 | 59 | 2.428 |
| 2 | 72 | 53 | 1.315 | 1.027 | 62 | 0.967 |
| 3 | 52 | 40 | 1.578 | 1.292 | 25 | 0.284 |
| 4 | 269 | 196 | 1.075 | 0.889 | 78 | 1.675 |

The 30-day audit counted 784 closes, 234 positive and 170 negative settlement hours. Two positions were open concurrently at most. Executed positions had 1,048 direct, 1,137 Last, 4,399 Pause and 6,975 Next votes. These overlap. The replay excludes funding, liquidation, latency, order book depth and exchange minimums. A 10s bar cannot reveal the sequence of trades inside the frame.

## Strategy comparison

The same 100-market, 30-day portfolio with `--compare` produced these results. Changing the allocation also changes which trades fit into the two slots. Standalone Relate still lost money. Block alone produced the smallest drawdown.

| Strategy | Entries | PF | Max drawdown | PF +5 bp |
|---|---:|---:|---:|---:|
| Ordinary | 921 | 0.905 | 0.70046 | 0.795 |
| Axis | 835 | 1.014 | 0.50386 | 0.893 |
| Block | 821 | 1.151 | 0.19619 | 1.017 |
| Relate | 921 | 0.906 | 0.70267 | 0.796 |
| Combined | 786 | 1.346 | 0.22321 | 1.190 |

## Reproduce

Run from the repository root with Python, NumPy, a C compiler, httpx for Gate and pandas for archive conversion. Use a fresh folder per exchange snapshot. New downloads cover a later period. The study writes raw results and a separate candidate file for offline replay.

```bash
python scripts/x01_gate.py gate BTC_USDT ETH_USDT SOL_USDT XRP_USDT DOGE_USDT BNB_USDT ADA_USDT LINK_USDT AVAX_USDT SUI_USDT NEAR_USDT ARB_USDT OP_USDT UNI_USDT INJ_USDT WLD_USDT
python scripts/x01_gate_study.py ticks gate study.npz --archives daily_aggTrades
python scripts/x01_replay.py gate --ten-second --minutes 720 --paired --additions study.candidates.json --report channels.json
python scripts/x01_replay.py ticks --ten-second --minutes 2879 --tp-study --paired --report fast.json
python scripts/x01_replay.py bingx --full-history-symbols --symbols 100 --minutes 43200 --tp-study --paired --report paper.json
python scripts/x01_audit.py paper.json
python verifier/core/gate_frames_test.py
```

The Binance basket comprised ADA, ARB, AVAX, ENA, INJ, LINK, NEAR, ONDO, OP, SUI, UNI and WLD USDT perpetuals. The paired command uses the current engine for both books. Historical parent results are tabulated separately above.
