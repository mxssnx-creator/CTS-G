# Ordinary progress, every TP step on 1-minute candles, 2027-01-01 (demo overlays only, nothing was started)

`[x]` done and verified · `[-]` measured and not shipped, or not reachable (with the reason) · `[ ]` open. Record: `docs/verification/ordinary-progress-20270101.md`. Page: `reports/ordinary_progress_20270101.html`.

- [x] New test rule in force: 1-minute candles, 30 coins, three weeks at a time, never over three months.
- [x] Every paper order computed again from the candles by code of its own (`scripts/order_audit.py`): 13.5 million, none wrong.
- [x] TP steps 1 - 32 all over PF 1 on entries against a move of hours (`rebound`), stop at most 4 targets, on in both demo overlays and in the desk.
- [x] Trailing stops booked at a price the candle had left: corrected in the demo overlays (`trailOnClose`).
- [x] Live: a working stop is never replaced by a wider one. Live and replay gave the same 33 positions.
- [-] The general, indication and Short Range entries: no better than random entries, whatever the stage or window. They stay off on the demo.
- [-] A fixed target at TP steps 1 - 7: under 1 even on the new entries; these steps trail on from their target.
- [-] Every hour and every day positive: about half the hours and two thirds of the days.
- [ ] x01 still runs without the two corrections above (`trailOnClose`, the stop that is moved away): only on the owner's word.
- [ ] The 1-hour book lost in three of the last four three-week periods on the 30 largest coins: to be looked at next.
- [ ] Demo run on x02: only on the owner's word.

# Reversal sources, Auto PF with proof, 90 days on 1-minute candles, 2027-01-01 (demo overlays)

`[x]` done and verified · `[-]` measured and not shipped, or not reachable · `[ ]` open. Record: `docs/verification/reversal-minutes-20270101.md`. Page: `reports/reversal_minutes_20270101.html`.

- [x] Auto minimum PF per source, type and source x type by the last 12 results; with too few samples or no proven gain the default holds, in every book.
- [x] 30 new candidate sources tested, one of them (range-sweep) and seven known reversal sources on; twelve trend sources on paper.
- [x] Every position computed on 1-minute candles, before and after, four stretches of three weeks.
- [x] Trailing without a TP cap: no order ever reached one.
- [x] Our own stop that fires while it is replaced is no close by hand.
- [-] Every day and almost every hour positive: 63 % of the days, 67 % of the hours.
- [-] Auto PF by symbol: no gain over source and type.

# Losing days, block counts that judge themselves, partial orders, 2027-01-01 (demo overlays only, nothing was started)

`[x]` done and verified · `[-]` measured and not shipped, or not reachable (with the reason) · `[ ]` open. Record: `docs/verification/losing-days-20270101.md`. Page: `reports/losing_days_20270101.html`.

- [x] Each block count decides itself whether it is worth raising: own number of samples (20 - 320), chosen anew after every 60. The same for Relate.
- [x] Losing days: an order against the side most open orders are on opens with a quarter; Block lanes, Relate and DCA add only with that side.
- [x] Block adds of longs on paper, those of shorts go on.
- [x] Partial orders live: together exactly their order (one lot had opened as four). Every part, Block add and DCA add walked again without the engine: no difference.
- [x] Main's Block steps and Signals merged.
- [-] Axis as volume: lower PF and larger drawdowns again. It goes on being followed and reported.
- [-] 2022 stays under PF 1. Every day positive: not reached by any setting.
- [ ] About 90 older planted faults of the minute engine test nothing any more and need repair.
- [ ] Demo run on x02: only on the owner's word.

# Steadier hours, back to net positive, 2027-01-01 (demo overlays only, nothing was started)

`[x]` done and verified · `[-]` measured and not shipped, or not reachable (with the reason) · `[ ]` open. Record: `docs/verification/steady-hours-20270101.md`. Page: `reports/steady_hours_20270101.html`.

**Block**
- [x] Block counts 1 - 12, each a lane of its own per Set: blocks of N orders, up to six steps, every step more than the one before, the last volume stays until net positive.
- [x] -Active: lanes that sit out the first one or two steps, beside the others, each judging itself.
- [x] Volume of a step calculated from the open loss, the lane's usual processed orders and the stop (risk limit). In both engines and in the desk.
- [x] Block adds from 0.5 stop distances, twice the volume, growing after lost adds.
- [-] More than six steps, lanes over pooled relations: no better.

**Relate, Axis, DCA**
- [x] Relate raises for each Set on its own: last 100 samples, at most four losses in a row, back to net positive with what its own winners usually bring, limited by the stop.
- [x] DCA at stage Real, half a volume, where its own results pay.
- [x] Axis, Block, Relate and DCA read and touch only orders that passed every stage; no Base pool.
- [-] Axis volume: still followed only, it lowered the PF.

**Hours, days, configurations**
- [x] More configurations: twelve indications back from paper, every TP step judged.
- [x] Negative days looked at by type, side, stop and age: losses come from orders stopped within two days, in all types. Orders now wait for confirmation and give a fifth away at 0.5, 1 and 2 stop distances.
- [x] Positive hours on 330 unseen coins 38 -> 69 %, days 36 -> 47 %.
- [-] The raises on the unseen coins: about two points more positive hours and days, but PF 1.18 -> 1.04 and half the net. On by the owner's word; watch it on the demo.
- [-] Every hour and every day positive: not reached by any setting.
- [-] PF on the unseen coins 0.92 -> 1.04: about break even, no proven gain yet.

**Checks**
- [x] Every shipped setting takes effect: each of the 274 changed on its own, the engine's rules change each time.
- [x] Live = replay; x01 bit-identical; second plain book agrees on 41,739 orders.
- [x] Stages compared with `Stable-22`: the same engine as main, all lanes and Sets process, no limit on paths.

**Open**
- [ ] Demo run on x02: only on the owner's word.

# Block steps systemwide, Signals over six years, 2027-01-01 (demo overlays only, nothing was started)

`[x]` done and verified · `[-]` measured and not shipped, or not reachable (with the reason) · `[ ]` open. Records: `docs/verification/block-steps-20270101.md`, `docs/verification/signals-six-years-20270101.md`. Page: `reports/signals_block_steps_20270101.html`.

**Block steps**
- [x] Counts 1 - 12, each a lane of its own; count 4 with 3 steps is 4, 4, 4 = 12 positions, each block over the one before, the last volume held until net positive.
- [x] Hourly, 10-second and classic books, the second plain book, studies, settings page, demo overlays and presets.
- [x] Before and now on the same orders, six years: -Overall PF 1.030 -> 1.063, drawdowns a quarter smaller; classic rounds 1.028 -> 1.054.
- [-] Block above no Block: 1.063 against 1.068. It adds net and drawdown, no edge.

**Signals**
- [x] 16 new sources from research and the other CTS projects, 27 on; Short / Medium / Long as types of one group with shared coin windows.
- [x] New gate, PF 0.949 -> 1.302 over six years on the top 120 coins, better in every year.
- [-] Better on every coin group: on x02's own coins in 2025 / 2026 and on coins 121 - 240 in 2024 and 2026 it is worse.
- [-] Removing sources by their past PF: the better half was the worse one in the year after, three times of three. Only wick-reject is on paper.
- [-] Higher share of positive hours: 40 - 46 %, no setting moved it.
- [-] New trailing distances: the shipped rule was already the best of those measured.
- [x] Sources read in one native call (11.1 -> 1.35 ms a bar), the book 17 - 30 % faster, same results.

**Open**
- [ ] Demo run on x02, and the new step rule on real-money engines: only on the owner's word.

# Axis, audit, seven weeks with 100 coins, 2027-01-01 (demo overlays only, nothing was started)

`[x]` done and verified · `[-]` measured and not shipped, or not reachable (with the reason) · `[ ]` open. Record: `docs/verification/axis-audit-seven-weeks-20270101.md`. Page: `reports/trade_sim_7weeks_20270101.html`.

**Trade sim**
- [x] Seven weeks, 100 coins, all five books, with and without Block and Relate, every TP step, stop and trailing distance, every hour: PF 1.27 -> 1.32, 48 % of the hours and 26 of 49 days with a gain.
- [x] Read again on 77 coins no setting had seen: 1-hour book PF 1.32 over 18 months, 1-minute book 2.49 on few orders, 30-minute book 0.76, 5-minute book 0.54.
- [x] What does not perform: the 5-minute book is on paper, -Overall no longer raises the 30-minute book.
- [-] Every hour and day positive: not reached by any setting measured.
- [-] The fall of 4 December 2026 lost (PF 0.15). 109 candles searched, no rule tells the bad first turns from the good ones.

**Axis**
- [x] At stage Real, four lanes beside every base Set, each judging itself; statistics and desk fields.
- [-] Volume for the lanes: more net, lower PF and more drawdown on both coin groups. They report and add nothing; `raise` switches it on.

**Audit**
- [x] A second book without the engine's code agrees on every order, volume, exit, result, raise and figure.
- [x] Relate asked the same loss back many times, a crumb of rounding halved a raise, -Overall counted raised orders as one volume, the PF with adds mixed volumes: fixed, each with a check and a mutant.
- [x] Live = replay, hourly books of x01 bit-identical.

**Open**
- [ ] Demo run on x02: only on the owner's word.

# 10-second book, 2027-01-01: every TP step, trailings, crashes, speed (demo overlays only, nothing was started)

`[x]` done and verified · `[-]` measured and not shipped, or not reachable (with the reason) · `[ ]` open. Record: section 0000 of `docs/verification/ten-second-flash-relate-block-20261231.md`.

**TP steps, stops, trailings**
- [x] Every TP step 0.10 - 4.0 % over PF 2 in both years; TP 0.10 / 0.15 / 0.20 / 0.25 / 0.30 at 2.33 / 2.51 / 2.59 / 2.68 / 2.93, over 1 with 0.2 % more cost an order too.
- [x] Small steps run on with a trailing stop instead of closing at the target; larger ones lock a gain.
- [x] Stops 0.30 - 0.50 % trade, 0.75 and 1.00 % on paper.
- [x] The lowest steps weigh most (`byTarget` 1): drawdown 40 -> 28.

**Hours and days**
- [x] Second turns as a group of their own: days with orders 32 -> 39, days with a gain 20 -> 26.
- [x] PF 4.82 -> 5.86, positive hours 68.3 -> 75.0 %, positions 78,614 -> 106,596, drawdown 92 -> 44; live estimate PF 5.05 -> 9.64.
- [-] Every hour and every day positive: 54 of 72 hours, 26 of 40 days. The 14 losing days cost 74 against a net of 4,918.
- [-] Orders every day: the signal needs a market fall; 41 days in two years have one, the last on 2026-12-04, and that one lost (PF 0.15).

**New indications**
- [-] Breakouts (62 rules, 5.9 million entries, nine exits): under PF 1 in both years together. Not built.
- [-] Crash shorts: PF 2.05, but three days carry them and they do not even out the losing days. Built (`flash.rush`), judged on paper, one setting switches them on.

**Auto calculations**
- [x] Samples, pause, next, hold, Base and Real PF: 22 settings measured; Real of the small steps reads 400, the larger steps ask Base for PF 1, a passed window holds for 10.
- [x] Checked on random halves of the coins and with worse fills.

**Speed**
- [x] 60 positions closed at the venue in 4 s (75 s), 60 stops moved in 7 s (34 s), smallest targets first.
- [x] Defects: a gain within 30 s banned the coin; the replay exited a candle too late after a moved stop.

**Open**
- [ ] Demo run on x02: only on the owner's word.

# 10-second book, night of 2026-12-31: bundles, Block, every TP step (demo overlays only, nothing was started)

`[x]` done and verified · `[-]` measured and not shipped, or not reachable · `[ ]` open. Record: section 000 of `docs/verification/ten-second-flash-relate-block-20261231.md`.

- [x] Bundle positions: a big fall opens as at most 60 a candle, the loss at the stops unchanged. Live estimate PF 1.27 -> 3.59, with everything below 5.53.
- [x] Block adds open live (they never did on 10-second candles) and leave with the target of their orders.
- [x] Block adds only on the first candle and with room to the target, three times the volume: PF 2.76 -> 7.94.
- [x] Every block size x relation judges itself by its own number of samples (20 - 160), chosen anew after 12 results; the volume follows its own PF and the stop distance.
- [x] Block -Overall: its six counts were one state (paper orders taught it); only opened orders teach it and Relate now.
- [x] Statistics on the desk: the size by target counted, the samples each procedure uses shown.
- [x] All TP steps 0.10 - 4.00 % over PF 1 in both years (TP 0.20 and 0.25 only just in 2026: 1.01 and 1.00).
- [x] Positive hours 57 -> 68 %: orders only when at least 4 coins turn together.
- [-] Every hour positive: 70 of 103 hours. Orders exist on 38 days in two years.
- [-] More hours from smaller market falls (0.5 - 2 %): 106,114 turns, nothing over 1 in both years.
- [-] Block per Set, per configuration and symbol, best count only, pause after a win (CTS-A-O, CTS-C, CTS-K-N): measured, weaker than the type relation.
- [ ] Demo run on x02: only on the owner's word.

# 10-second book, TP 0.10 - 4.0 % (2026-12-31; demo overlays only, nothing was started)

`[x]` done and verified · `[-]` measured and not shipped, or not reachable (with the reason) · `[ ]` open. Record: `docs/verification/ten-second-flash-relate-block-20261231.md`, page: `reports/ten_second_sim_20261231.html`.

**TP steps**
- [x] TP 0.15, 0.20, 0.25, 0.30 %: trade, PF 1.34 / 1.26 / 1.30 / 1.49 over 24 months, over 1 in both years.
- [x] TP 0.40 - 1.00 %: trade, PF 1.84 - 2.92.
- [x] TP 1.2 - 4.0 % (steps 12 - 40): trade, PF 2.39 - 3.23, over 2 in both years; own group, so the small steps did not change by one order.
- [-] TP 0.10 %: PF 0.86, judged on paper only.
- [x] Stops at most 4 x TP, the cost on top, nothing wider opens an order.

**Block, Relate, Axis**
- [x] Block: 1,488 -> 63,820 adds in 24 months at PF 2.75 (before 2.79). Each size and relation judges itself.
- [x] Relate back to net positive, up to 7 volumes: raised orders PF 2.90.
- [x] Real judges after Block and Relate at PF 1, Base from 0.8.
- [-] Relate -Active on runs of 3 - 6 losses: a setting; the small steps got worse with it (TP 0.15 % 1.33 -> 0.97).
- [x] Axis measured beside Block and Relate in the 24-hour simulation (0.97 - 0.99 against 0.95 without).
- [x] Other branches searched for a stronger Block: none (best 1.43 on 124 orders, about 1.0 on longer runs).

**24 hours, 100 symbols, every indication**
- [x] 125,184 Sets, 259 million paper orders, every TP, stop, stage, trailing, Axis, Block, Relate; the page has all of it.
- [-] Direction, move, active, RSI, PSAR, ADX and the combinations as defaults: PF 0.98 after all stages that day, 0.46 - 0.92 per TP group on four other days; no group over 1 on all five days. Off.
- [-] Every hour positive: 7 of 24 hours on that day. The 24-month book: 111 of 194 hours (57 %), before 45 of 73 (62 %).

**Losing and neutral hours**
- [x] 28 new rules x mirror x 7 larger and 10 smaller TP steps, chosen on 2025, read on 2026.
- [-] None holds in neutral hours (0.71 - 0.98 in 2026). The turn after an hour's sell-off is built and off (2025 0.39, 2026 3.08 behind the stages).
- [x] Sizes that even the TP steps out (`byTarget` 0.5): positive hours of the small steps 61.6 -> 65.8 %, of all 55.7 -> 57.2 %.

**Engine**
- [x] Orders of a 10-second candle open coin by coin in turn, largest target first.
- [x] Replay defect fixed: Block adds due at a quiet candle were left out.
- [x] Settings page: larger steps, their stops, size by target; a new 10-second frame starts with the shipped settings.
- [ ] Start on the x02 demo: needs the owner's word.
- [ ] Fewer, larger positions in a big fall (19 moments ask for more than 1,000 positions each and bring 85 % of the net): the largest open gain.

# CTS-G work checklist (updated 2026-11-15 10:15 UTC)

`[x]` done and verified · `[~]` running or partly done · `[ ]` open · `[-]` measured and not shipped (with the reason).
Ship rule for every setting (owner): better than the shipped setting on BOTH the development and the sealed window; an owner instruction is shipped as asked and its measurement reported next to it.
Shipped x02 reference (4 symbols, x02 overlay): executed PF / orders / net **1.054 / 127 / +5.82 % dev, 1.082 / 51 / +3.72 % sealed**.

## Live connections
- [x] x01 stopped by the owner (marker `/var/lib/cts-g/x01-stopped-by-owner`; nothing restarts it).
- [x] x02 (VST demo) runs 150 symbols on the current code (restarted 05:37 UTC); hourly keep-alive reports pid, stats age, valid Sets, positions, PF.
- [x] x02 executed PF recount: plain reading of the trades file equals the engine on every scope (132 closes, PF 0.695 per close, 0.612 USDT).
- [~] x02 loop speed: 0.56 s after the fixes, 6.8 s again at 67 open positions (06:23) -> profile the open-position path (`manage`, controls) next.
- [ ] x02 stage / last-N audit after a full replay rotation (`audit_current_stages.py`) and a live-vs-sim diff per TP step and SL ratio at 150 symbols.

## Performance (owner: "fix all performance issues .. async processings")
- [x] Stats snapshot cached and rebuilt in the background (was 61 % of the trading loop, under the book lock) -> 4 %.
- [x] Forked parallel lane scans (`scanWorkers` 3): one symbol 12.3 s -> 4.4 - 5.3 s, identical rows / aliases / pauses / verdicts.
- [x] Entry picks read a (pack, type) index instead of filtering 16,844 Sets per call.
- [x] Load-governor deadlock after a restart (slow cycles shed the history fetch for good) fixed.
- [ ] Per-Set verdict (`is_eligible` -> `gate_reason`) recomputed on every pick: now the top of the entry path (needs a freshness-aware cache). 2026-12-17: a per-overlay cache of `processing_allows` (gate_reason 5.9 -> 3.5 us) was tried and reverted: it broke `test_stage_grid` (`test_exec_replay_uses_the_live_kind_policy_and_stable_set_rank` mutates `processing_overlay` in place), and the gain was never measured on a running engine. Any cache here must see in-place overlay changes. NOTE: `scripts/test_*.py` are not run by `scripts/regression/run.py`; run them (`python3 -B -m unittest <module>` in `scripts/`) before pushing engine changes.
- [ ] Open-position path at 60+ positions (x02 06:23: 6.8 s per cycle).
- [x] 2026-12-17 trade_sim hotspots (py-spy on 8 symbols, 1 day prehistory + 1 day; every change bit-identical, pinned by `scripts/test_indicator_speedups.py` and `test_stage_grid`):
  Hull computed only the three values it reads (was 15 % of the replay, 70 - 110x faster per call); both N-minute aggregations build their columns once
  (1.6x); the gate and its rank query the stage grid without order streams, and with `--stage-details` the streams query runs first so the gate reuses it
  (the order had doubled the work); the shared Auto floor cache keys on the tape prefix before the training cut (closes after it no longer refit),
  a 16-byte digest of it, up to 16,384 fits per Set (2,048 still thrashed under the 1-minute cycle: a walk asks every entry hour in order; 300 Sets x 20
  minutes 206,678 fits / 24.1 s -> 76,566 / 14.6 s, identical verdicts), plus a per-tape memo (150 Sets x 12 slots 43,638 -> 15,954 fits); the gate pass deals
  whole hours round-robin to its workers (contiguous blocks left the last worker with about ten times the work). Execution was already per minute
  (cycle 1 min): with the stage grid a verdict is re-read every 60 s, lazily per pack that signals. The execution's verdicts are now computed ahead
  in forked workers (`stage_eval.precompute_verdicts`, `execute(verdict_workers=)`, trade_sim passes its eval worker count): the minutes it can ask are
  known (every hour's first minute, every minute a symbol signals a pack), workers claim chunks of Sets from a shared counter and return only the minutes a
  verdict changes. 2 hours, 8 symbols: rows identical, 1,451 s -> 798 s (a fixed split by estimated load left one worker with most of the work).
- [ ] Gate pass, late hours: each slot rebuilds every lane's masks over the whole history (the cost grows with the filled Main / Real / Exec lanes);
  an incremental mask per Set (append the new closes, keep earlier memberships) is the next step. `--eval-every 3600` cuts the listing 6x.

## Hold time (owner)
- [x] Max hold audited: replay = live, an open position keeps its hold, restarts credit the downtime.
- [x] Trailing max hold switched back ON (owner), positions opened while it was off get the hold again.
- [x] Options `trailHoldBars`, `trailHoldArmedFree` (default off) with checks.
- [-] No trailing time exit: 1.028 / 0.881 (worse on both). Armed-free: identical to it.
- [~] Trailing own holds 180 / 720 / 1440 min (rerun with the corrected base, chain10).

## Volume by type (owner: "increase their ratio for vol .. relationally")
- [x] Trailing Sets are the group above 1 everywhere (executed PF dev 1.76 / sealed 2.03 / live 1.99); `volumeByKind` {"trail": 2.0, "exit": 0.5} shipped x01 / x02
      (volume-weighted PF 1.054 -> 1.264 dev, 1.082 -> 1.533 sealed; live x02 USDT 0.505 -> 0.648). Revert = {}.
- [x] Rule documented (CLAUDE.md, every project): pool PF under 1 is normal; post-Base and executed PF decide.
- [x] Same note in the other projects: draft PRs CTS-A-O #274, CTS-K-N #573, CTS-C #25, CTS-X #11 (CTS-A: attaching was refused by the permission check).

## Grid / ranges / SL
- [x] Auto SL range per TP step (on): 1.054 / 1.082 against 0.962 / 0.890 off.
- [x] Min step 2, min trailing arm 3 (Settings).
- [-] Long / wide SL 0.5 - 1.0: 0.736 / 0.633. No Exit Sets: 0.806 dev. TP steps to 50 (Wide): 1.012 / 0.939. Trailing arms to 3.2 %: 0.682 / 0.752.

## Indications and signals (owner: Normal / Long / Wide, invert, other projects, web research)
- [x] Web research: hourly reversal concentrated in crypto, decays within ~4 h (arXiv 2608.21888); Bitcoin intraday time-series momentum (first half hour -> last half hour, Shen / Urquhart / Wang 2022); regime-switch rules: no out-of-sample evidence found.
- [-] Slow 30 min reversion families for Normal / Long: PF 2.0 on other symbols of the same hours, **0.097 on the sealed window**; as engine packs sealed 0.524 (`docs/verification/slow-indications-adaptive-20261115.md`).
- [-] Adaptive direction (follow / invert by the family's recent closes): >= 1 on three windows, **0.54 / 0.49 on the older independent window**; not built.
- [-] CTS-A-O Inverse catalogue (1,812 names, ported in CTS-G): pooled PF 0.37 - 0.85 on all four windows; 1 of 4,025 cells >= 1.1 on all four (10 - 14 trades: chance level); not enabled.
- [~] CTS-A-O Tactic catalogue (9,256 names): four-window screen running; survivors go through trade_sim on dev + sealed.
- [ ] Quarter-hour effect (arXiv 2607.09426) as a time-of-hour indication: not built yet.

## Queued by the owner (2026-11-15, "later")
- [ ] Indications completely for Normal / Long / Wide strategies: additional indications, ranges, tactics, configs, relations and specialities
      (after the 15 / 30 min x relation screen on 25 symbols; same rule: four windows where data exists, then trade_sim dev + sealed against the shipped setting).
- [ ] Trend and break indications calculated over longer distances and timeframes (owner, "later"): longer lookbacks (n 30 .. 120) and 15 / 30 / 60 min series for the
      trend / break families, for the Normal / Long / Wide targets (the CTS-A-O trend tactics on 5 min are the first lead).
- [ ] Axis like the projects where it works (owner): every position-window calculation (prev, last, ongoing / next, pause) and every configuration of them as its own
      independent processing, with a volume ratio relative to the base config Set, fully working and fast. Other projects' records: no Axis above 1 anywhere
      (CTS-C 0 - 28 closes per family at 0.44 - 0.56; CTS-A-O / CTS-X "Axis" is a funded-leg ladder, PF 0.065 - 0.22); here prev-only 1.227 / 1.084 is the best measured.
- [ ] Block strategy as in the projects where it works positively (owner, "later"): CTS-C's 50-symbol run shows Block below Normal for most families; read CTS-A-O / CTS-K-N
      Block records, port the logistic of any positive one, measure dev + sealed.
- [ ] Axis as in the other projects where it works (owner, "later"): re-read CTS-C / CTS-A-O / CTS-X / CTS-K-N Axis code and records, build the working form here
      with its full progression, measure against no Axis and the current Axis on both windows. Current grid: shipped all four 1.000 / 0.783, prev 4 alone 1.227 / 1.084,
      no Axis 1.054 / 1.082 (sealed cont / Block v2 arms rerunning).
- [ ] Micro strategy with trend / break / Low-Range / Inverse indications; Low-Range direction-change calculations (owner, "later").
- [x] 15 / 30 min x relations screen done (25 symbols): 623 of 22,388 cells >= 1.2 on dev and sealed; the top 120 pool to 0.80 (older) / 1.01 (fresh); 4 - 5 hold on all four
      windows (`ao_rvi_n14_t15@c`, `ibs_x14@c`, `macdh_n21_t30@B15`, `ao_frama_n21_t15@C`, `psar_n21_t15@c`) -> trade_sim 25 symbols against the shipped setting (running).
- [~] 15 / 30 min + combined votes x 21 time-activity / situation relations (13,728 names), 25 symbols x 3 days: screen running.
- [~] CTS-A-O trend tactics (`tactic-trend-s` / `-m` 5 min, `tactic-dca-trend-8-atr-1-2-0.25` 1 min; four-window screen PF >= 1.1 everywhere) through trade_sim.

## Tactics / coordinations (chain10, corrected base)
- [~] Trailing first (`trailPick` first-any), trailing + fixed together, Real Negative lane first, Base minimal window "newest negative",
      group gate off, Auto floor low 1.2, execution last-10 check, flow pack off, multi pack off.

## Minimum PF per configuration (owner: own values, Auto with fallback to the manual defaults, no collisions)
- [x] One resolver `floor_of`: own learned floor -> the configuration's own manual floor (Signals, Micro range, lane policy) -> step learned floor -> 1 + TP% x ratio.
- [x] Collisions fixed: Micro range / Signals floors overrode Auto; desk Short Range floor labelled unused under step floors; Signals floor out of the window-size section; window-size class names.
- [x] Check `step-pf.every-coordination-asks-its-own-floor-...`, mutants `own floor:` (3, all caught).
- [x] Old against new code on the x02 overlay (4 symbols, trade_sim, executed PF / orders / net): development **1.054 / 127 / +5.82 % -> 1.154 / 123 / +15.69 %**, sealed 1.082 / 51 / +3.72 % -> identical. Better on development, equal on sealed.

## Execution last-N check (owner: 10 .. 30 step 5, 50 symbols x 3 days, set best as default)
- [~] trade_sim, 50 symbols (fresh 3-day snapshot 11-12 10:00 .. 11-15 10:00 UTC), x02 overlay with its Axis, execGateN 0 / 10 / 15 / 20 / 25 / 30 on one shared replay (`--cache-shared execGateN`): running (chain18).

## Gates
- [x] Config gate (`configGate`, `configGateN` / `Pf` / `Hours` / `Min`, default off): the group gate's rule on one configuration Set's own executed results (Set x lane);
      live (both entry paths) and simulator share `set_engine.exec_gates_allow`. Check `trader.config-gate-blocks-a-losing-config-and-only-that-config`, mutant `config gate:`.
- [x] Measured (4 symbols, trade_sim, executed PF / orders): shipped 1.054 / 127 dev, 1.082 / 51 sealed; config gate N 3 / 5 / 10, floor 1.0 or 1.2, 12 h or 24 h: all **1.129 / 125 dev
      (net +13.3 % against +5.8 %), 1.082 / 51 sealed** (the gate never bound there); config gate without the group gate 1.076 / 127, **0.646 / 57 sealed**.
- [x] **x02: `configGate` on, N 5, PF 1.0, 24 h** (better on development, equal on sealed, two orders fewer); the group gate stays on.
- [-] Per-Set Axis choice (stack_eval axissets, 14 settings per Set): flat 25 / 8 1.064 / 122 dev, 1.307 / 68 sealed (beats no Axis on both, not prev 4's 1.227 dev); 15 / 5 1.208 dev, 0.904 sealed;
      volume by PF up to 3x 1.252 / 1.281 at drawdown 57 % (size, not edge). x02 keeps prev 4.

## Axis
- [x] Measured on the current grid (stack_eval, 4 symbols; dev / sealed): no Axis 1.054 (127) / 1.082 (51); all four 1.000 (127) / 0.783 (66); **prev 4 alone 1.227 (121) / 1.084 (51)**;
      cont 1 1.074 sealed; pause 4 0.970 / 1.420; last 1 0.864 sealed.
- [x] **x02 runs Axis prev 4 only** (better than the shipped all four on both windows, not worse than no Axis); copied to /opt, reload confirmed (`axes prev 1, last 0, cont 0, pause 0`).
- [~] Per-Set Axis setting (stack_eval axissets, dev + sealed): running (chain17).

## Block
- [x] Block rounds (count 5, ratio 1.0, step to level 2, ceiling x 3) shipped by the owner (2026-11-11); guard / target share / kinds rules on.
- [-] Block v2 on parents the Axis admits: 0.956 dev against 1.000 without adds: unchanged.

## DCA
- [x] x02: DCA on behind its own Axis gate (owner "run always all"); x01 / presets keep it off.
- [x] DCA add under the venue minimum now learns it (was re-sent every 25 s).
- [-] DCA on the current grid (10 arms, dev + sealed): none better than without on both (best dev rung 0.8 x stop 1.055 / sealed 1.046 against 1.054 / 1.082).

## Correctness / tests
- [x] Full regression 742 / 742 (20 min); npm test; tsc; engine self-test 109 / 109.
- [x] New checks: forked scans, snapshot cache, pack index, load governor, trailing hold (x2), unverified controls, DCA minimum.
- [x] Mutants caught: scan fork (3), load critical (1).
- [x] Mutants pack index (1) and trail hold (2): all 3 caught, 0 survived (2026-12-17, `mutate.py --only 'pack index|trail hold'`).
- [x] Full regression on main c838524: 769 pass, 0 fail, 1 skip (298 s, 4 workers), npm test 112/112, typecheck clean (2026-12-17). [ ] CLAUDE.md record of the chain10 / Tactic decisions: still to write.

## Session 2026-12-08: 30 symbols, 3 days, performance and PF retention (owner requests of the day)
Rules held: executed PF is measured, never forced; development chooses, sealed is read once; on a tie prefer more orders. The two earlier "still open" lists
above stay open and are carried here by reference (Axis / Block cross-project ports, Tactic catalogue, trend / break long lookbacks, quarter-hour effect,
Micro strategy, mutants pack index / trail hold, full regression + CLAUDE.md record).

### Done
- [x] Branch reloaded: `claude/compassionate-cannon-r4dbl4` = origin/main + checklist; draft PR #238 open, CI green, Vercel preview ready.
- [x] Data: 30 top-volume BingX USDT perps, 72 h of 1m bars (`fetch_audit_market.py`, public API only).
- [x] Cross-project read (CTS-K-N, CTS-A-O cloned read-only): CTS-K-N's Axis axes and ranges equal CTS-G's (prev 4-12, last 1-4, cont 1-8, pause 1-8); its 30-symbol
      paper report has Axis PF 3.6 on 901 Base-gated paper positions, Block 0.24 and Normal 0.44: no executed-PF evidence and no Block rule that lifts PF. Nothing to port yet.
- [x] **Per-Set Auto PF refit pause by samples** (owner): `minPfSetAutoEvery` (engine `SetBook.pf_set_auto_every`, `auto_set_pf.RollingFloors(refit_every)`, simulator
      `AutoFloors`, desk Settings slider "Auto per Set: re-fit after N new samples"). 0 = hourly (earlier behaviour, bit-identical); above 0 a Set fits once it has
      its minimal samples, then only after N new closed samples, on an anchor that depends on the data alone (order-free, causal). Check
      `test_stage_grid.test_set_auto_refit_pause_by_samples_is_causal_order_free_and_cheaper` (passes; zero equals the old fit, fewer fits, forward = backward).

- [x] **Only necessary calcs** (owner): per-Set / per-window Auto fits are keyed by the samples they read (`auto_set_pf.RollingFloors` `(start, end)`, `StageGrid.floor` `(first, stop)`), so an hour in which
      no order closed re-reads nothing and re-fits nothing (exact: same samples = same fit; 35 `test_stage_grid` tests pass, new check counts one fit over 20 quiet hours).
      `StageGrid.floor` also takes `WindowAuto.refit_every` (the sample pause) for the grid path that profiled hottest.
- [x] Other cts-* projects: CTS-A-O and CTS-K-N read: neither has the per-Set Auto PF path (no `minPfSetAutoMin` / `RollingFloors`), nothing to port; no sibling repo was changed.

### Measured performance problem (baseline, 30 symbols x 72 h, 6,668 Sets, 4 CPUs)
- Replay (signals + lane scans): 17 min. Hold Auto + self-check: about 4 min. **Hourly gate/execution pass: about 13-15 min per simulated hour per worker**
  (5 of 156 hours in 65 min with 4 forked workers) = projected 8 h: this is the hot path. The full baseline never finished; no executed PF was produced.
- [x] Sampling profile (8 symbols): of the evaluation, 71 % is `StageGrid.floor` (per-window Auto fit 792 samples + `vector_observations` 1,113) under `child_mask` -> `vector_mask`; a slot costs about 5 min.
- [ ] Re-measure one slot with the fit keyed by samples and with `minPfSetAutoEvery` 0 / 40 (cache rebuild 5 min first).

### Open (in order)
- [ ] Fix the evaluation-hour hot paths found by the profile; re-run 30 symbols x 3 days end to end and record the wall time against 17 + 4 + hours x 14 min.
- [ ] HTML report from the finished run: stages (Base / Main / Real / Real Neg) PF + orders, pack x type, TP step and SL ratio tables, winning / losing symbols.
- [ ] A/B `minPfSetAutoEvery` 0 / 10 / 20 / 40 on the same cache (executed PF / orders dev + sealed, fit count, wall time); ship a value only if not worse on both.
- [ ] Axis: arms prev 4 alone, disjoint windows, Axis Sets Auto, per-config scope; Block: rounds auto per count, config-wide scope.
- [ ] Raise limits where measured safe (symbolCap, maxMult, setStepMax); each one its own arm.
- [ ] Regression suite + mutants for touched code, `update_restore_pin.py` if `pulse_trader.py` changes, CLAUDE.md standing-rule entry, push, merge PR #238 once green.
- [ ] Positive executed PF on dev AND sealed: open; not promised, no arm yet shown to deliver it.

- [x] 2026-12-17 sim vs engine: `trade_sim` self-check read 37/60 and 42/60 on main with the x01 overlay. Cause: the shared Auto-PF fit cache in `stage_grid._Tape.floor` was keyed without the training slice (`first`, `stop`) and the fallback floor, so an hour boundary served the earlier hour's fit. Key fixed; test `test_shared_auto_floor_cache_never_serves_a_fit_of_another_training_window` fails on the old key. With the fix both windows read 60/60.
