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

## TP 1–3 cost sensitivity and Axis allocation

Run the following against the same pinned monthly data used by the frequency study.

```sh
python3 -B scripts/tp_cost_sensitivity.py --data /path/to/archives
python3 -B scripts/tp_axis_backfill.py --data /path/to/archives
```

The cost sweep holds candle signals and gross TP and SL prices fixed at the original 12 basis point geometry. Each hypothetical round-trip cost recalculates net returns, stage admission, ranking, type gates and sizing. Each month still selects on days 2–16 and evaluates on days 17–28. See the [per-step counts](../../reports/tp-cost-steps.csv) and [portfolio results](../../reports/tp-cost-portfolios.csv). The 0–8 basis point scenarios are sensitivities. The replay uses the same candle fills across scenarios and has no model for maker fill probability.

The [Axis allocation comparison](../../reports/tp-axis-backfill.csv) uses the original monthly training selections. Both variants cap exposure at three open orders in total and one per symbol. In the fill-unused-slots variant, positions skipped by Axis leave room for other qualifying candidates in the same minute. Type gates still learn from the original ranking's highest-priority candidate for each family, side, minute and symbol. On the lowest-TP-first strategy with Axis plus Auto Block and no type gate, this raised orders from 335 to 563 and positive hours from 161 to 221 of 3,168. Profit factor fell from 0.836 to 0.771, and the worst monthly marked drawdown rose from 0.179 to 0.281 units. The allocation remains a paper comparison.

## Block recovery and CTS branch checks

The Settings panel exposes **Hold top level** per block count. An enabled procedure keeps the approved increase once an entry uses the top step. It keeps that increase even if the latest Auto window subsequently rejects a raise. The procedure releases it after its own weighted net exceeds zero and applies its configured pause. Each Set, lane, relation and count has its own recovery state. Existing maximum-volume caps still apply. The test covers loss, exact breakeven, an Auto rejection, another count and restart. A changed policy gets a distinct recovery book.

Run the 25-symbol comparison with `python3 -B scripts/block_recovery_study.py --data /path/to/archives`. The expanded [archive manifest](../../presets/block-recovery-archives.json) covers ten additional contracts. Five 12-day periods evaluate frozen monthly selections from the earlier 15-symbol study. The three caps on the number of Block steps are 2, 3 and 5. Per-level increases are 5%, 10% and 20%. All six independent counts participate, with maximum combined volume 1.5 times base. Auto uses the last 30 observations, at least 15 and minimum PF 1.15, independently for each count. The comparison includes fixed sizing, manual and Auto raises and the optional top hold. [Portfolio comparison](../../reports/block-recovery-25-symbols.csv) · [Per-count recovery](../../reports/block-recovery-counts.csv).

The [branch inventory](../../reports/cts-stable-branch-inventory.json) records 1,966 advertised heads across 37 sibling projects and the 79 branch tips inspected for post-Base policy, reported indications and shared Trend/Breakout logic. Sixty of those tips use the same Trend/Breakout source blob previously screened. That inventory is a starting point for provenance, since branch names and performance claims do not establish comparability across execution engines.

The shared branch Last-25 policy is reproduced as an extra paper gate after Exec, requiring a full 25 strictly earlier closes from the same Set and the step-specific Exec PF floor. The [CTS-C bracket adaptation](../../reports/cts-c-bracket-adaptation.csv) additionally replays selected 15- and 30-minute exit limits with corresponding CTS-G trend-efficiency, Bollinger and RSI sources. It uses CTS-G candle fills and stage rules. CTS-C's cited evidence is its own replay-candidate manifest, where none of the 39 setups had ten trades in both reported folds. [CTS-C branch report](https://github.com/mxssnx-creator/CTS-C/blob/codex/post-base-indications-20261208/docs/POST-BASE-INDICATIONS-20261208.md).

## CTS-G Stable-03 Micro, Minimal and Short

The study pins `Stable-03` at `f407ffd5c7e6a79e59494f3d8321e2eb1ca47032`. The branch uses six dedicated Micro indicators and its x01 overlay names `confluence-break`, `axis` and `rsimom-10-25`. Branch signal calculations run from the pinned Python and C sources in an isolated temporary directory. The broad study also evaluates reverse direction, compression, activity, relative strength and combinations with the CTS-G flow tape. It uses the current CTS-G target/stop and Main, Real and Exec rules. The branch's own round-trip-cost units and its existing execution defaults do not carry over to CTS-G.

The second study uses the branch's Micro signals in the 1- and 5-minute lanes, requires prior completed 5-, 15- and 60-minute trend agreement, and tests SL ratios 1.5, 2, 2.5 and 3. Both studies use five 15-day selection and 12-day validation pairs with 25 symbols. Each band is represented through its own step rows.

```sh
git fetch --depth=1 origin Stable-03
python3 -B scripts/stable03_micro_study.py --data /path/to/archives
python3 -B scripts/stable03_micro_study.py --data /path/to/archives --confirm-micro
```

The runner uses NumPy and g++. Public indicator references for the wider CTS-G coordination families cover price-range normalization, money flow and oscillator extremes. [Fidelity ATR](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/average-true-range) · [Fidelity Money Flow Index](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/money-flow-index) · [Fidelity Williams %R](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/williams-r).

The cost sweep covered 96,096 configurations per cost assumption. The fixed-size 15-symbol Micro portfolio had 66 validation orders at PF 0.577 with 12 bp costs, 232 at PF 0.815 with 8 bp, and 1,617 at PF 0.797 with 4 bp. Zero-cost fills reached PF 1.044 with 7,742 orders, including positive returns in eight of the 11 validation periods. Costs affect both admission and fills' net returns, so this is a reselection sensitivity and does not isolate a universal break-even fee.

## Short holds and TP steps 2 through 4

The focused strategy studies twelve completed-bar patterns, including flow continuation, wick absorption, failed sweeps, range expansion and breakout retests. Directional flow uses taker-buy volume. Relative strength and breadth compare simultaneous completed bars. The independent settings grid combines TP steps 2–4 with 5-, 15- and 30-minute holds and four stop ratios from 0.6 to 2.5. Earlier closes qualify the same four Last N, Pause and Next schedules. Each close is counted once per path. The portfolio can hold at most one position per symbol and three overall. This study assumes 12 bp of round-trip cost.

```sh
python3 -B scripts/tp_2_4_study.py --data /path/to/archives
python3 -B scripts/render_stable03.py
```

[Step-level counts](../../reports/tp-2-4-steps.csv) · [Selected configurations](../../reports/tp-2-4-configs.csv) · [Portfolio outcomes](../../reports/tp-2-4-portfolios.csv).

The focused screen tested 17,280 configurations. None met all three training requirements. For the strongest November TP 4 diagnostic, short-side Range expansion with SL ratio 2.5, a 30-minute cap and Steady reached PF 1.356 on 470 training Exec orders. Main PF was 1.014 against a 1.15 minimum. The diagnostic replay retained the same settings for the next 12 days and delivered 224 Exec orders at PF 0.653, with four positive marked hours. It remained outside the qualified portfolio. [Stage-by-stage diagnostics](../../reports/tp-2-4-diagnostics.csv).

## Commission-only Micro replay

Run `python3 -B scripts/tp_2_4_study.py --data /path/to/archives --commission-only` for TP steps 1–4. This uses the taker/taker assumption and 0.0005 per side in `presets/signals-offline-research.json`. Fees apply to each fill's own notional. The target price solves for the requested net TP after both commissions. Open positions reserve entry commission and estimated exit commission at the current mark. No extra slippage is deducted. When the candle opens past a stop, the opening price represents the gap. This is a replay with a configured commission rate. Account-specific rates and actual exchange fills require account data.

The hourly target counts all 288 hours in each 12-day replay. A portfolio row passes the hourly target only when every marked hourly return is strictly positive.

Across 22,320 commission-only tests, one TP 4 configuration advanced from training. June's short Breadth divergence with SL ratio 2.5, 30-minute hold and Pulse recorded 38 isolated validation orders at Exec PF 1.291, with 22 positive, seven losing and 259 flat marked hours. Its validation Main and Real PF were 0.914 and 1.151, below their respective floors of 1.15 and 1.20. No TP 1–3 configuration qualified for validation. No commission-only portfolio had 288 positive hours. [Commission-only stage results](../../reports/tp-commission-configs.csv) · [Interactive comparison](../../reports/stable03-followup.html).

The broad Stable-03 screen covered 297,360 configurations. It selected 48 following 229 training passes, and none of the 48 met all validation requirements. The additional 17,280 higher-timeframe-confirmed Micro configurations had no training pass. See the [Stable-03 step results](../../reports/stable03-steps.csv) and [confirmed Micro steps](../../reports/stable03-confirmed-steps.csv).

## Pinned Stable-03 Micro with fee tiers

Use `python3 -B scripts/stable03_micro_study.py --data /path/to/archives --micro-only --commission-only` for the six exact Micro sources from the pinned branch, with separate follow and fade directions at one minute. This excludes the branch's broader primary sources and its optional higher-timeframe confirmation. Five 15-day selection and 12-day validation pairs use 25 Binance USD-M symbols and TP steps 1–3. The taker/taker replay charges 5 bp per fill. `--passive-target` repeats it with 2 bp maker at an assumed filled resting TP and 5 bp taker for entry, stop and time exits. Both omit the extra slippage allowance. The maker-target queue and non-fill risk remains unmodeled.

Each fee model screened 17,280 configurations and produced zero training passes. The strongest isolated test Exec PF was 0.792 under taker/taker fees and 0.846 under the assumed maker TP, both on November TP 3. Their net results were negative, and the corresponding training Exec PFs were 0.829 and 0.869, below the 1.25 Exec floor. All 360 portfolio rows per model were empty, with 0 of 288 positive hours. Detailed best-per-step training and validation rows are in the [taker/taker diagnostics](../../reports/stable03-micro-commission-diagnostics.csv) and [maker-target diagnostics](../../reports/stable03-micro-passive-diagnostics.csv). Step counts and portfolio rows are also available for [taker/taker](../../reports/stable03-micro-commission-steps.csv) and [maker-target](../../reports/stable03-micro-passive-steps.csv). These results do not support enabling the Micro sources by default.

The expanded stop sweep adds ratios 0.5, 0.8, 1.0 and 1.2 while retaining 1.5, 2.0, 2.5 and 3.0. With duplicate stop distances collapsed, taker/taker screened 32,400 configurations and maker-target screened 31,680. Neither model produced a training pass or a nonempty portfolio. The best isolated November TP 3 diagnostics remained at ratio 3.0 with validation Exec PF 0.792 and 0.846. The [expanded stop results](../../reports/stable03-micro-commission-wide-sl-steps.csv) and [maker-target results](../../reports/stable03-micro-passive-wide-sl-steps.csv) include best-per-step diagnostics.

## TP 1–4 with maker-target fee tiers

Run `python3 -B scripts/tp_2_4_study.py --data /path/to/archives --passive-target` to replay the same TP 1–4 pattern family with a 5 bp taker entry, an assumed filled resting TP at 2 bp maker, and taker-priced stop and time exits. There is no added slippage. Each fee is charged on its own fill notional and the TP price is solved for the requested net step. The [fee-model preset](../../presets/tp-passive-target-research.json) records the assumptions. It is an offline scenario, not an authenticated account schedule, and does not model queue priority or missed maker fills. Open-position marks reserve the highest exit fee in the model until settlement.

Across five 25-symbol selection and validation pairs, the split-fee screen tested 21,600 configurations. None passed all three training stages. The strongest screened training Exec PF was 1.639 at November TP 4, but Main still failed its PF floor. Every portfolio remained empty, so none produced positive hours. This fee assumption did not qualify a default or establish hourly profitability. Results are in the [step counts](../../reports/tp-passive-target-steps.csv), [failed-stage diagnostics](../../reports/tp-passive-target-diagnostics.csv), and [portfolio table](../../reports/tp-passive-target-portfolios.csv). The [interactive report](../../reports/stable03-followup.html) includes this model beside the taker/taker replay.
