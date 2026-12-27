# CTS-G post-Base paper replay

Use Python 3.11 or later with the project dependencies installed. Run from the repository root.

```sh
npm run test:postbase
npm run study:postbase
```

The second command fetches 75 public monthly Binance USD-M one-minute archives. It checks every archive against the pinned SHA-256 list and rejects missing minutes, invalid OHLC values or inconsistent taker volume. Pass `-- --data /path/to/archives` to reuse a local cache. No exchange keys or trading process are needed.

Open [the standalone HTML](../../reports/postbase-15-symbols.html) in a browser. Select a period, portfolio, signal, TP range, direction and SL ratio. Click a four-hour interval or Set ID to inspect its individual trades. The download button exports the filtered ledger. The [portfolio CSV](../../reports/postbase-15-symbols.csv) includes one row per sample and portfolio. A blank profit factor means there were no realized losses to divide by.

## Reading the results

- **All** includes every Exec order. Related variants can enter together. Symbol minutes count unique entry times per symbol across directions. The HTML range table further separates the two directions.
- **Eligible** includes all training passes. **Chosen** keeps one configuration per signal, direction and TP range, ranked by the lowest delivered Main, Real or Exec PF and then Exec count. **Validated** and **confirmed** describe the subsets of eligible and chosen that also passed the later sample. These subsets use hindsight. Active Sets are those with at least one order in the displayed portfolio.
- **Fixed**, **Axis**, the two **Block** ratios, **Auto Block** and **Axis + Auto Block** use a separate adaptive filter over all paper Exec orders. Their decisions never use training shortlist membership. They remain research comparisons even when individual results are positive.
- Marked hours use the change in equity between hourly boundaries, including open positions. Realized hours count results on exit. Net and drawdown use units of notional, with one unit per fixed order. They are not account percentages. The simulations exclude exchange lot rounding, funding, liquidation and additional slippage.
- The first two studies overlap. August and September use the coordinated signals and an additional parallel stage path. The earlier studies use the original six research signals and a single path. Comparing these months cannot isolate the effect of adding a path.

## Scope

The research preset is `presets/postbase-paper.json`. The report starts with Axis + Auto Block because it had the highest guarded PF in both coordinated 12-day periods. This is a retrospective display choice. The paper guard requires complete windows and merges simultaneous votes into one position. The existing operational Exec End overlay keeps its own partial-window and volume semantics. The shared engine and simulator now feed that overlay settled Exec outcomes. The standalone replay uses the engine's rolling lane primitive and separate simulation fills. It does not represent confirmed exchange activity.

No candidate cleared all three post-Base requirements in both samples of its study. Keep the experimental configurations and sizing comparisons paper-only. No x01 account settings changed.

## Cross-project follow-up

Run `npm run study:cts` with Node 22.12 or later and g++ on Linux. Pass `-- --data /path/to/archives` to reuse the monthly and daily ZIP files. The command checks the October and November monthly archives and 360 December daily archives against the pinned manifests. The source branch revisions examined are in `presets/cts-shared-revisions.txt`. All 37 shared the Git blob `b0d035293b778ce1f58f58b5164c24b6d0bfd628` for `shared/cts-trend-breakout/signals.mjs`.

The [entry audit](../../reports/cts-lane-audit.html) covers 648 shared trend and breakout profiles and 39 other sources or adaptations. The 39 include the 25 short profiles in `signal_sources.py`, three CTS-C technical rules, eight related CTS-S, CTS-K-N and CTS-C adaptations, and three experimental flow and compression signals. This inventory does not include every private feed or strategy from those projects. The [full screening table](../../reports/cts-screen.csv.gz) includes rejections. An empty validation section means the configuration failed selection. Screening uses the compiled training scan with Python checks on all advancing paths. No test-period result enters selection.

[Forward results](../../reports/cts-forward.html) compare the 69 October passes under four type-gate choices and six sizing methods. Each choice uses exactly the same priority order, one slot per symbol and three slots overall. Losing and blocked trades continue to update their respective paper histories. Type judgments use the highest-priority entry for a family, side, minute and symbol. Sizing retains separate per-Set histories. No December scores were used to pick the paths or settings. The [96-row summary](../../reports/cts-forward.csv) includes marked drawdown, order counts and all hours including idle hours.

The November and December follow-up is separate from the May–September study. It uses higher minimum PF thresholds, tighter links between parent and child lanes, different signals and distinct entry policies. The 69 October passes were all short. None passed all four October and November periods. None of the 24 portfolios made money in the last December period. No strategy qualified for live promotion.

## Minute-frequency study for TP steps 1 through 15

Run `npm run study:frequency` with g++ and Python. The [hourly report](../../reports/tp-frequency.html) and [portfolio results](../../reports/tp-frequency.csv) use the settings in `presets/tp-frequency.json`. Training runs on days 2–16, followed by validation on days 17–28 of each month. All 15 instruments are USD-M perpetuals. The 26 signal families include flow, volatility, cross-market breadth, relative strength, mean reversion and breakouts. Each direction is scored independently. Every advancing path is checked against the reference replay.

The screen prioritizes positive marked hours within each step, then closed order count, lower marked drawdown and minimum delivered post-Base PF. The portfolio comparison includes Micro-only selection, lowest step first and highest training hour count first. A blocked signal can continue to learn in paper mode. Every new sample starts with empty lanes. The first four months determined the default report comparison. May through November apply the same procedure to dates also used for other research. The repeat table follows the initially successful individual paths without reselecting them. Neither the ranking nor the report opens positions.

The first January–April sweep informed the addition of ten shock variants. Those months are development data. One-minute entries and exits cannot prove high-frequency execution quality. The 0.12% fee assumption is larger than a step 1 net gain. All screening thresholds and risk rules are research choices.

Across the 11 months, 507,936 configuration tests produced 1,825 training passes. Of the 300 selected paths, seven passed validation. All seven used TP steps 8–14. The same seven were replayed on December 1–12 and 13–24 using the 360 pinned daily archives and November 30 for indicator warmup. No path cleared every stage in either December period. The type filter and sizing defaults remain paper comparisons. No live promotion was supported.
