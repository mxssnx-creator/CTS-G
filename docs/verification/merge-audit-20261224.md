# Merge of main and audit (2026-12-24)

Main `4a7a943e` (28 commits, 85 files) merged into this branch (23 commits, 21 files). No engine or connection was started; no shipped default changed.

## Conflicts

| File | Resolution |
|---|---|
| `stage_grid.py`, `set_engine.py` | `basePfLowSteps` (branch) and `baseMinPfByStep` (main) are one Base cap: the lower of the two, never above the Set's own floor |
| `regression/indication.py` | both sides' checks kept; the micro family count is 24 (14 + 5 of each side) |
| `CLAUDE.md` | both sides' entries kept |

With one cap, `baseMinPfByStep` also reaches the older stage chain and the Set figures, which on main read the uncapped floor.
A negative window measures how clearly a stretch lost, so the cap does not touch it (main had lowered it too).

## Defects found and fixed

| # | From | Defect | Check |
|---|---|---|---|
| 1 | both | With Auto PF off, `_Tape.vector_mask` (96 or more orders) ignored the Base cap: Base history was admitted at another floor than the current verdict | `test_base_cap_holds_on_the_vector_path_without_auto` (fails with the fix removed) |
| 2 | main | `minPfSignalsBy` was not in the evaluation signature: a hot reload kept verdicts of the old floors | `signals_pack` floors check (signature must move with the floors) |
| 3 | main | `presets/secure-minimal.json` lacked `dcaAutoFracs` / `dcaAutoMult`; `npm test` was red | existing preset parity test |
| 4 | branch | a simulator checkpoint was discarded when only the worker counts changed | read, no separate check |

## Reviewed, no defect found

`axisOnExec`, Relate (`ranges`, `guard`, `gate`, `active`, `loss`), several DCA rungs, the new Signals sources and the long range (completed bars only), kept stage
histories and precomputed verdicts in the simulator, desk round-trip of every new key, no credentials in the overlay backups.

## Checks

Regression 787 pass / 0 fail; engine test 112 / 112; typecheck clean; trend-breakout tests 52 / 52; stage-grid tests 49.

## Second merge, 2026-12-26 (main at `f2708abd`, 92 commits)

Eight files conflicted. Main's C stage walk, growing histories and minute cache are the base; this branch's Base cap, resumable walk (`--checkpoint`), `--no-listing`,
4-Set verdict chunks and the evaluation signature were carried in.

- **Fixed:** main's cap also lowered the **negative** windows of the Base tape, in the C and the Python walk. A negative window asks how clearly a stretch lost, not a
  minimum PF: it keeps its own floor in both now (`native.grids` fails on 2 of 16 seeds when only the C side is reverted).
- **Fixed again:** without Auto PF, tapes of 96 or more orders ignored the cap on the vector path (`test_base_cap_holds_on_the_vector_path_without_auto`).
- **Dropped:** this branch's whole-tape history, batched hourly fits and `trade_sim --fixed-history-start`. Same 10 Sets x 2 hours: 3.7 s (fixed start) and 13 - 18 s (exact
  start) before, 2.1 s with the C walk on the exact start. The 10-day record of 2026-12-24 was made with the dropped option; its verdicts were checked against the exact start.
- **Equality on real data** (128 order times of the 10-day run, 15 symbols): cap off, merged = main; cap on, C = Python (16.1 s against 137.1 s). With the cap 115 of the
  128 are ready, without it 101.
- **Resumed walk:** 12 symbols, 8 hours, killed after 2.5 hours and started again: the same 488 positions as the uninterrupted run; simulator self-check 60/60.
- The secure-minimal preset takes main's values (the desk default it must equal).

Checks: regression 890 pass / 0 fail (305 s); engine test 112 / 112; stage-grid tests 57; typecheck clean. No engine was started, no default changed by this branch.

## Third merge, 2026-12-28 (main at `aa8e019b`, 88 commits)

Four files conflicted. Main itself failed 25 of 887 regression checks and two test scripts; the merge added one failure of its own (fixed).

| Defect | Effect | Check |
|---|---|---|
| C walk: a window block that is off (size 0) refused every order | child stages of "long only" lanes empty in C, correct in Python | `native.stage-walk-equals-python`, half its grids now use such lanes (8 of 16 seeds differ without the fix) |
| C walk: coverage counters of Main / Real / Exec missing | statistics only | same |
| `_Tape.grow` did not grow the stress sums | the simulator crashed with an IndexError when `stress2bp` is on | `test_extended_history_...`, `replay-provenance.the-event-driven-gate-...` |
| Set Block takes no new parent while one is pending, but nothing released a parent that left without a close record | Block off for good on that Set, symbol and side | `block_structure.a-lane-never-waits-for-a-parent-that-is-gone` |
| The Executed Core gate also capped hour bundles; their lane id names the hour | several Sets in one position opened the volume of one, for good | `hour-sets.live-opens-one-position-per-bundle-...` |
| `stage_eval` needed numpy | JSON replays failed where it is not installed (the CI job) | `test_audit_reporting.py` |

**Expectations updated, not defects:** TP and SL distances are step + PositionCost once (owner, `ade9b79e`): with that one change switched off the old golden matches to the bit, so nothing else moved
it. Block rounds and Set Block belong to one symbol. An Exec lane opens more than one volume only after its Core qualified. Two fixtures (relation lanes, shared tapes) got other seeds / arms because
no lane passed, or no tape was shared, on the new distances.

Real's whole-window floor (above 1) exists in Python only: the C walk steps aside when a floor of 1 or less could be asked.

Checks: regression 893 pass / 0 fail, with numpy and without it. No engine was started, no shipped default changed by this branch.
