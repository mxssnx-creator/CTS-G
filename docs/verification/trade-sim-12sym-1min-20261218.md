# Trade sim, 12 symbols, 3 days, 1-minute cycles (2026-12-18)

Owner request: "Fix all performance issues, do trade sim 12 symbols 3 days ... cycles interval of 1 min ... detailed html
results ... ensure everything is processing ... list lanes of last N and stages and TP steps".

## Data and settings

- BingX public 1m history, the 12 most traded crypto USDT perpetuals at fetch time (`fetch_audit_market.py --top-symbols 12
  --hours 72`): 1000PEPE, BTC, ENA, ETH, HYPE, LTC, NEAR, SOL, WLD, XAUT, XRP, ZEC. 72 h = the owner's three-day limit.
- x01's lookback is 2880 bars (48 h), so the simulated window is the last 24 h (12-16 21:00 .. 12-17 21:00 UTC) after 48 h of
  pre-history (`--last-hours 24`). No connection was started and no order was sent.
- Cycle: the gate and stage figures are sampled every 60 s (`--eval-every 60`; it was 600 s by default) and every executed
  entry is validated at its own 1-minute bar (`--refresh 0`, unchanged).

## Performance fixes (exact)

> **Superseded by the merge with main (same day).** Main had meanwhile added its own exact caches (`grid_at` reuses a
> query while the closed slice, the visible window and the clock key - Auto training hour, drawdown reach - are unchanged;
> `StageHistory(floor_cache=)` shares Auto fits keyed by tape membership, training slice and fallback) and replaced the
> gate pool with `--eval-workers`. Items 1, 2 and 4 below were dropped in favour of main's code; the results section was
> measured on the pre-merge branch. The `steps` dimension was kept.

Profile of the 1-minute gate pass on the x01 grid (644 Sets): about 20 s per minute slot, all of it in
`stage_grid.StageHistory` (`_Tape.floor`, `_Tape.evidence`, `vector_mask`). `stage_eval.grid_at` built a new stage history
for every Set at every slot, and each new history re-fitted every hourly Auto window floor of its whole 2-day history.

1. **History reuse** (`stage_eval.grid_at`, cache `_exec_grid_history`): a Set's `StageHistory` depends only on its closed
   slice and the rules, not on the clock, so it is kept while no order of that Set closed or aged out (key: slice bounds,
   tape identity, stage grid, `StageParams`, cost, SL range, stop cap, Auto policy). The hourly Auto model objects were in an
   earlier key and forced an hourly rebuild; they are not read by the history and were removed from the key.
2. **Floor memo** (`stage_grid.StageHistory(floor_memo=)`, opt-in, engine default `None`): a learned window floor reads only
   the tape's member orders before its training boundary and the tape's sign. Histories of one Set rebuilt with more closes
   share the fits through a memo keyed by (size, offset, kind, training hour, sign, prefix length, signature of the member
   prefix). Only the simulator passes a memo; the live engine is unchanged.
3. **Memory bound** (`CTSG_SIM_HISTORY_CACHE_MB`, default 2000): past the budget the cache is dropped (exact, only slower) and
   is dropped again only after a further quarter of the budget of growth (freed memory is not always returned to the
   system; an absolute limit made one worker rebuild every history every half slot).
4. **Gate chunks** (`trade_sim.py --gate-chunks`, default 3 x `--gate-jobs`): later hours hold more history and cost more, so
   contiguous chunks are queued on the workers. A pooled worker reports only its own chunk's increments (a worker that ran two
   chunks would otherwise have counted the first chunk twice).

Equality (scratchpad `eqcheck.py`: every Set, `grid_at(summary=True)` with the caches against a fresh history, all counts,
gains, losses, path, evidence, post-stage and validated-Base figures):

| slots | where | pairs | mismatches | cached s | fresh s |
|---|---|---|---|---|---|
| 15 | first 15 min | 9,660 | 0 | 80.6 | 340.8 |
| 30 | first 30 min, + memo | 19,320 | 0 | 52.4 | 630.0 |
| 30 | 21:30 .. 22:00 (densest hours, across an hour boundary) | 19,320 | 0 | 123.7 | 1,657.2 |
| 4 | 300 MB budget (constant clearing) | 2,576 | 0 | 14.7 | 52.3 |

Checks: `scripts/test_stage_grid.py` 31 OK (new `test_shared_floor_memo_equals_fresh_histories_as_closes_append`: 107
decision times, a fresh history, a memo-sharing history and a history reused across times give identical results; it fails
on the previous code, which has no `floor_memo`). Regression `run.py`: 775 pass, 0 fail, 1 skip (1,088 s).

## Results: x01 live overlay (644 Sets), 1-minute cycles

Executed PF **1.096 on 211 orders**, net +5.36 % (sum of per-order net, one notional), win 58.8 %, 12 of 24 hours positive;
volume-weighted PF 1.096; 9 positions open at the end (closed + marked PF 1.093). Exits: target 122, stop 85, time 4. All on
the positive lane. Post-Base effective PF 3.17 (in-sample), 17.05 % of Sets valid after Base, 0.67 % through every stage.

| group | exec PF | orders | net % |
|---|---|---|---|
| breakout / base | 3.435 | 42 | +26.14 |
| shortrange / base | 1.086 | 76 | +0.99 |
| reversion / base (short only) | 0.319 | 66 | -15.61 |
| flow / base (short only) | 0.027 | 15 | -6.58 |
| sig-cci-reversal-medium-t1 | 1.608 | 9 | +1.68 |
| sig-bb-bounce-short-t1 | 0.110 | 3 | -1.26 |
| TP range micro (steps 2-3) | 0.678 | 81 | -4.69 |
| TP range minimal (step 4) | 0.357 | 73 | -16.18 |
| TP range short (steps 8-12) | 1.844 | 36 | +9.08 |
| TP range normal (steps 14-16) | 4.073 | 21 | +17.15 |
| long | 2.044 | 130 | +27.55 |
| short | 0.253 | 81 | -22.19 |

Stages (pooled over all 1,381 samples; selection PF = the passing lanes' window orders, in-sample; post-stage = the orders
the stage's Set then holds): Base selection 3.30 / post 1.59 (3.53 M orders), Main 4.25 / 2.80, Real 5.78 / 3.81, Exec 5.37 /
1.37 (1,177 orders). The executed PF (1.10) is far under the selection PFs, as in every earlier measurement.

Processing: 40 of 40 packs that have Sets under the x01 overlay signalled and closed paper orders. 37 packs have no Sets on
x01 by configuration (indications L and S are in `packSidesOff`; the 15 / 30 min signal packs are trailing-only and
`trailRanges` are all off), so they cannot process there. The "everything on" arm below runs them.

One 24 h window, 211 orders: a PF of 1.10 is inside the noise of this sample (no edge claimed).

## "Everything on" arm (8,432 Sets): every indication, strategy, type, range and step processes

Patch (`reports/trade_sim_12sym_1min_20261218/all_on.json`): no TP step or pack side off, every TP and trailing range on,
trend / general / multi / reversion / flow / breakout / Short Range / Signals / Exit Sets on. 80 packs (7 indication packs,
Short Range, 72 signal packs = 18 source x range families x 4 timeframes), 8,432 Sets (2,520 base, 1,112 Exit, 4,800 trailing).

- **Paper processing** (`scripts/coverage_replay.py` on the replay cache, same 24 h): 80 of 80 packs closed paper orders,
  8,169 of 8,432 Sets closed at least one (648,373 orders, pool PF 0.908 before Base, as expected under 1). The 263 Sets with
  no order are all in rare-signal packs (rsi-momentum 1-14 signals in 24 h, rsi-reversal, bb-bounce-medium t30) and are always
  one direction of a pack whose signals that day all pointed the other way (34 of 68 / 8 of 16 / 7 of 14 Sets): no defect.
  Pool PF by type: base 0.79, Exit 1.22, trailing 0.92; by pack: breakout 1.16, trend 0.98, multi 0.95, general 0.93,
  indications 0.91, reversion 0.91, flow 0.88, Short Range 0.63. Wide has no Set (its steps lie above `setStepMax` 32).
- **Gate pass / execution not completed.** At 1-minute (and 5-minute) sampling the gate pass ran 1-20 minutes per slot per
  worker (later hours: thousands of Sets pass deep into the 4-stage grid) and was stopped twice: once by memory (a worker
  rebuilding every history, fixed above) and once by a container restart; at hourly sampling it still needed about 20
  minutes per slot. No executed figure is reported for this arm. The stage-grid walk on an all-on grid is the remaining cost.

## Files

- `reports/trade_sim_12sym_1min_20261218.html` (detailed report: comparison, KPIs, cumulative net, validation timeline, hourly,
  stages and last-N lanes by type / indication / TP range / TP step / direction, executed lanes by stage window, TP steps,
  TP ranges, SL, directions, exits, symbols, configurations, processing coverage, every trade).
- `reports/trade_sim_12sym_1min_20261218/` coverage JSON of both arms and the all-on patch.
- Tools: `scripts/trade_sim_report.py` (HTML from trade_sim JSON, `--coverage` for coverage JSON), `scripts/coverage_replay.py`.
