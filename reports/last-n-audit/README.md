# Last-N audit and forward results

All results below are offline simulations. No exchange orders. PF uses sums of gains and absolute losses after costs. A missing PF means no measurable loss denominator. Repeated stage checks, alternative lanes and parallel TP targets must never be added up as unique fills.

## Native window audit

Long uses the oldest part of the selected sample, followed by Short and the newest Last. Each active window consumes distinct earlier settled outcomes. Zero consumes nothing and creates no separate sign variants. No all-zero lane qualifies. Long / 0 / 0 is additive by default for stages with no explicit menu. Saved menus can enable it independently. Long zero cannot be inherited as a distinct copy of None. Real still requires PF above 1. Exec Short length and the Core requirement of 20 settled outcomes are separate settings.

The short native replay used the final 360 consecutive minutes on ten BingX symbols, a 120-minute lookback and the last hour for reporting. Both runs matched the engine in 60 of 60 gate and ranking checks on 6,668 sets. Only 300 of the requested 2,970 minutes of context were available. Numbers are **passing evaluations**, including repeated checks and paths.

|Stage|Previous|With Long / 0 / 0|Difference|
|---|---:|---:|---:|
|Base|2564|5957|+3393|
|Main|7472|20644|+13172|
|Real|3080|8868|+5788|
|Exec|0|0|0|

There were zero full Exec samples in both runs. The separate 35-day baseline was launched before the grid change and is excluded.

## Sequential tactics

Run `python scripts/sequential_audit.py /path/to/minutes` for [the stage comparison](stages.json). The input is 84 days of aligned public BingX minute bars on 32 symbols. The first 42 days provide prior observations. The following 42 days are scored in UTC hours. This is exploratory testing on reused data. The 256 streams separate symbol, direction and target. The flow signal uses 20 earlier bars and the most recent closed candle. Gross targets are 0.2%, 0.3%, 0.4% and 0.5%, SL ratio 1.5, maximum hold five minutes and cost 10 bp. Ambiguous minute bars use the adverse exit first.

The native StageHistory replays Base, Main and Real with Long 10 alone. Exec uses the indicated positive Short alone or Long 10 alone. Seven days of evidence per stage, manual floor 1.05. The diagnostic End check requires the last eight Exec returns to reach PF 1.10. Core needs at least 20 prior End closes of the same stream and lifetime PF of 1.05. No stream reached Core admission. Metrics describe subsequent outcomes. Hourly DD is the peak-to-trough drop in summed unit returns at hour closes, without account sizing. The full live overlay and venue execution are outside this isolated experiment.

|Exec Short|Exec closes|PF|Positive / negative hours|End closes|End PF|
|---|---:|---:|---:|---:|---:|
|20|89|0.644|6 / 21|14|0.627|
|15|117|0.579|7 / 27|17|0.572|
|10|211|0.586|14 / 44|36|0.501|
|5|330|0.553|22 / 73|52|0.408|

Long 10 alone produced the same outcomes as positive Short 10 alone for these Exec settings. Both optional tactics are off by default. The cost filter requires positive windows to clear their floors after an extra two basis points per historical position. The Main filter requires two consecutive profitable groups of five prior Base outcomes. The combined policy applies extra costs to both halves. Forward metrics always use original net returns.

|Short 5 variant|Exec PF|Exec closes|Positive / negative hours|End PF|End closes|
|---|---:|---:|---:|---:|---:|
|Reference|0.553|330|22 / 73|0.408|52|
|Cost|0.487|130|6 / 33|0.175|10|
|Halves|0.755|127|13 / 24|0.376|16|
|Both|0.877|66|6 / 11|1.647|9|

The strongest End result has nine observations across all streams and only two active hours. It does not establish a profitable strategy.

## Separate Core sensitivity

[Core differences by sizing method](core.json) use a different experiment on 32 symbols with 4,608 candidate variants and 32 selected targets. Run `node shared/cts-trend-breakout/signal-audit.mjs selected.json tape.ndjson core.json` using output from `scripts/loss_signal_study.py`. The Edge checks on each stage use 12 prior closes. The minimum applies to earlier End outcomes only. Holding PF at 1.05 gave 66, 25, 3 and 0 forward outcomes at minimum counts of 5, 10, 15 and 20. Axis PF for the first three was 0.763, 0.375 and 0. No result justified lowering the Core minimum. Signal research used [market breadth](https://chartschool.stockcharts.com/table-of-contents/market-indicators/advance-decline-line) and [money flow](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/chaikin-money-flow-cmf).

## Fine clocks

Run `python scripts/tick_stress.py DIRECTORY` on public BingX snapshots from recent-trades.py or one day of [Binance USD-M aggregate trade archives](https://data.binance.vision/?prefix=data/futures/um/daily/aggTrades/) with matching .CHECKSUM files. Keep venues and days separate. Overlapping snapshots are deduplicated and gaps split the tape. A trade left open at a break is unresolved. Signals require consecutive populated intervals, one extra interval of latency and no invented prices. Shorter clocks change the physical duration of the indicator window. Execution uses reported prints with millisecond timestamps, adverse same-time conflicts, a five-minute hold and 10 bp round-trip costs. Signal probes do not simulate the full native stage grid, liquidity or queue position.

* [BingX](bingx.json) has 17,281 public prints on ten symbols over uneven short intervals.
* [Binance futures March 1, 2025](futures-0301.json) has 4,920,984 aggregate prints on ten symbols.
* [Binance futures March 2, 2025](futures-0302.json) has 14,643,128 aggregate prints on ten symbols.

All measured TP 1–4 probes on these clocks remained below PF 1. The experimental step labels 1–4 correspond to native gross steps 2–5.

## Exec sample audit

[Native coverage](native-coverage.json) shows requested and usable sample slots summed over reached lanes, the highest usable count of any one lane and the smallest shortfall. No lane borrows another's samples. The dashboard now exposes these quantities. Prior simulator reports incorrectly left both slot fields at zero for the grid. Existing full-window and qualification counters were separate.

* `count` is the Long-only expansion with the historical Short 20 plus Last menu and 60 evaluation clocks. The maximum usable support was five Real outcomes for a single Exec lane. At least five more were required by the closest eligible Long-only lane.
* `exec` holds the same 60 clocks, Base, Main and Real fixed. The isolated Exec menu uses positive Short 5, 10, 15 or 20 alone. All 460 full evaluations passed. Only Short 5 had enough evidence. There were zero executed orders. Counts include repeated checks and shared parent histories.
* `deeper` tests the 300-minute lookback at just the first reporting clock. Maximum Exec support there was two, as at the matching 120-minute clock. None of these short runs had full warmup.

The 84-day replay separately checked each terminal gate against binary searches and direct return sums on that exact Real parent. Among 1,122 reference Real observations in the later 42 days, 744 had five earlier closes within seven days, 501 had ten, 309 had fifteen and 200 had twenty. Only 48, 30, 17 and 9 of 256 streams respectively reached these sample sizes. The counts for five with both filters were 95 of 188 across nine streams. See the support field in stages.json. The path expansion tests compare explicit enumeration to compact scalar and vectorized masks, including overlapping positions and tied timestamps.

## Enabled X01 profile and settings

The saved X01 overlay now enables both checks on the Last-N grid. A running process is not required to edit this profile. No live orders were placed. Other profiles without explicit filter flags keep their previous behavior.

In Settings, open **Use independent Last-N lanes through Exec**.

|Control|Saved X01 value|Effect|
|---|---|---|
|Stress positive PF checks|On|Adds a second admission test to positive windows. The legacy flag is `stress2bp`. Reported outcomes and losses retain their real modeled costs.|
|Additional basis points|2|Choose 0.5, 1, 1.5 or 2. Two basis points deduct 0.02 percentage points per historical position only for qualification.|
|Two consecutive profitable groups|On|Before Main, evaluate the last two disjoint groups of settled outcomes from this exact Base path. Each group must remain net positive after the extra costs. Other Main checks still apply.|
|Positions per group|5|Choose 2, 3, 4 or 5. The shipped setting needs ten prior Base outcomes.|
|Exec Short|5 and 20|Keep existing lanes and allow Short 5. Last includes zero through five, so pure Short 5 is possible. The Long-only lane stays enabled.|
|Core|20 prior settled outcomes|No change to the minimum. Short 5 does not mean five observations are enough for Core.|

The full profile runs many paths. The following numbers describe isolated configurations, not the combined overlay. Run `python scripts/tune_stage_filters.py /path/to/minutes` for the [64-case comparison](filter-grid.csv). Each stream uses Base Long 10 and Exec Short 5. Main and Real use either inherited Long 10 alone or Short 4 alone. No pooling of Core evidence across streams. The two 42-day periods use the same previously examined 84-day data, so this is not a new independent validation sample.

Training scores combine capped PF, positive to negative hours, activity and hourly drawdown. A score of −1 denotes fewer than 50 Exec or 10 End outcomes, or no measurable loss denominator. Only four trials met those support conditions. The highest training score was 0.244 at 1 bp, two groups of four and Short 4 for Main and Real.

|Later period|Exec closes|Exec PF|Positive / negative hours|Hourly DD in unit returns|End closes|End PF|
|---|---:|---:|---:|---:|---:|---:|
|Both checks with 2 bp, 5 + 5, Long 10 twice|66|0.877|6 / 11|0.03983|9|1.647|
|Training leader with 1 bp, 4 + 4, Short 4 twice|176|0.685|18 / 36|0.14750|32|0.416|
|Higher activity with 0.5 bp, 4 + 4, Short 4 twice|259|0.747|24 / 48|0.15173|68|0.904|

The more active alternatives increased drawdown and fell below neutral after End. All 64 had zero later Core admissions. The original filter values are enabled at the owner's request. They did not clear the support conditions and are not a validated optimum. A lower absolute drawdown can result from fewer trades. There is no evidence of guaranteed hourly profits.

### Enabled-profile smoke test

The `enabled` entry in native-coverage.json uses the saved X01 filter values and expanded Exec menu with the same abbreviated 120-minute lookback and 300 minutes available before the reporting hour. The ten-symbol replay passed all 60 gate and rank comparisons. Of 411,180 reached Exec evaluations, 360 had sufficient samples and 180 qualified. Four sets were eligible at each of five consecutive minute checks. No simulated order executed, so no execution PF was available. This run checks routing and sampling. It does not validate the standard seven-day lookback or real execution.
