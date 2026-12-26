# Checklist 2026-12-18: every owner request of this session

Status: [x] done and verified, [~] built / running, measurement or decision open, [ ] not started.
Rule for every choice: executed PF better than the current setting on both halves of the window (dev AND sealed), more orders
preferred, order count next to every PF; pool PF under 1 is normal; a weighted PF is never quoted as a unit PF.

## 1. Performance and 1-minute trade sim (12 symbols, 3 days)
- [x] 1-minute cycles: `trade_sim.py --eval-every 60`, execution decides per order minute (`--refresh 0`).
- [x] x01 overlay, top-12 symbols, 24 h after 48 h: executed PF 1.096 / 211 orders, net +5.36 %; report
      `reports/trade_sim_12sym_1min_20261218.html`, record `docs/verification/trade-sim-12sym-1min-20261218.md`.
- [x] Everything-on grid (8,432 Sets, 80 packs): every pack processes on paper (`scripts/coverage_replay.py`).
- [ ] Everything-on grid executed at 1-minute cycles: too slow and out of memory here; needs incremental stage masks.
- [x] Speed fixes on main (mxssnx-creator/CTS-G#246, merged) and this branch: stage-history reuse in `grid_at`
      (56,736 queries, 0 differ; a mutant reusing across a changed slice differs on 14,668 and is caught by
      `processing.reused-stage-histories-answer-as-fresh-ones`), bounded child caches, `stack_eval --eval-workers / --verdict-checkpoint`
      (single-threaded > 45 min -> < 4 min, identical PF 1.021 / 245).
- [x] Floors share one replay: `minPf*` keys (manual, Signals, Auto) give byte-identical replay tapes (2 symbols x 48 h,
      2,826 Sets, both arms sha256 1cd690f3...), so floor arms run on one replay via `--cache-shared`.
- [x] Owner rules recorded in CLAUDE.md of CTS-G, CTS-A-O, CTS-K-N, CTS-C (performance without losing correctness;
      working indications / configs ON by default); PRs merged: CTS-A-O #369, CTS-K-N #620, CTS-C #79.
- [x] Other PR branches: not pushed to (other sessions' branches); they receive the speed fixes by merging main.

## 2. TP steps 2-4 (no global step cap, only those configurations)
- [~] Baseline A (steps 2-4 grid, 12 symbols, 24 h): executed PF 1.021 / 245 orders, net +0.96 %, max dd 15.76 %.
- [ ] Hold Auto (B) and without trailing (C) arms.
- [ ] Range-specific settings: micro / minimal SL ratios, last N, step holds, short trailing arms, volume by range.
- [x] Micro SL ratios up to 3.5 (an entry's `slRatios`; check `grid.micro-entry-sl-lists-reach-three-and-a-half`).
- [~] Base-stage floor cap for steps 1-4 (`baseMinPfByStep`, built + checks); caps 1.01 / 1.05 / 1.10 not yet measured.

## 3. Axis, Block, DCA, hold
- [x] Defect: under the stage grid the Axis was inert live and in the simulator (every arm = no Axis). `axisOnExec` (off by
      default) lets the Axis judge Exec candidates on their own Real stream (live `_scope_choice`, `stage_eval.exec_axis_coord`);
      check `lane_rank.axis-on-exec-judges-exec-candidates-live-and-in-the-simulator` (fails on the old code).
- [~] Axis arms with `axisOnExec` (prev 4, last 2 / 4, cont 2, pause 2, combos, all four): prev 4 = 1.021 / 245 (no change); rest running.
- [x] Block rounds on the steps 2-4 parents: 710 of 2,304 settings beat "without" on both A halves, 0 of the top 25 hold on the x01 parents;
      Set scope 864 settings: 331 pass dev, 0 confirm. No Block default changed.
- [ ] DCA (`stack_eval --part dca12`) on the steps 2-4 parents.
- [ ] Signals hold: max hold for base Sets, hold Auto, trailing without max hold (see 5).

## 4. Relate (Micro / Minimal)
- [x] `ranges`, `guard`, `gate` / `gatePf`, trigger `loss`, `active` k (skip the first k levels, raise from k+1) in engine + desk parser;
      checks `relate.*` (27 pass), TS tests 7 pass.
- [x] Measured: gate grid 3,168 policies, 0 pass both sets with raises; Active 3,564 policies, 24 pass both sets with >= 1 raise, 0 with >= 5.
      Relate stays off (nothing to switch on by the owner rule).

## 5. Signal sources (20 days x 20 symbols, owner override of the 3-day rule)
- [x] 20-day replay of every source x range x timeframe (8,448 Sets, 128 packs), post-Base read over the last 432 h
      (`coverage_replay --post-base`): 22 pack x type groups hold >= 1 on both halves per order AND per entry (almost all trailing
      on 1 / 5 min: ema-cross, macd-cross, donchian, bb-bounce, obv-trend, trend-reversal psar / pullback / reclaim / structure /
      impulse, cci-reversal, rsi-reversal short t5); 169 groups < 1 on both halves (mostly base Sets and 15 / 30 min).
- [~] Executed counterfactual on the untouched window 11-28 .. 11-30 (24 h pre + 24 h test): current x01 Signals vs + performers vs performers alone.
- [~] Owner 2026-12-18: Short / Medium / Long Signal ranges with their own min PF per range and type (`long` range to be added),
      Auto PF, max hold / hold Auto, trailing without max hold; before / after table.
- [~] `minPfSignals` 2.2 is a hard minimum in engine and desk; lower floors are measured in a scratch copy first.
- [ ] Ship the measured winners ON in x01 / x02 overlays, presets, desk default (owner rule); non-performers stay off.
- [ ] 20-day trade sim (executed) with the selected configs + HTML report.

## 6. Indications (20 days x 20 symbols)
- [~] allon20 (8,106 Sets, indicationConfigs + Micro) replay running; then post-Base per pack, keep performers on, disable
      both-halves < 1 after a 3-day executed counterfactual.
- [~] Micro research: `mbrk`, `mbrkv`, `brkfollow`, `thrust`, `ignite` (group `microbrk`) built; pre-Base screen PF 0.38-0.40;
      Set-engine run M_micro killed by OOM at 31/40, to resume from its checkpoints.

## 7. Other projects
- [ ] Port 20-day-proven indications / sources to CTS-A-O (`src/core/indications`), CTS-K-N and CTS-C (`shared/cts-indications`), PRs, merge.

## 8. Close-out
- [ ] CLAUDE.md entry, verification records, full regression (`scripts/regression/run.py`), `npm test`, typecheck, commit, push.

## Lighten the rules: enable on post-Base alone, disable without a counterfactual (2026-12-18)

Owner instruction ("Lighten the rules", answered as A and C): CLAUDE.md, the 2026-12-18 "Lighten the rules" entry.
- **Enabled** (both halves of the post-Base read above 1, orders beside it): 11 groups of the 18-day read, all `sig-*` with >= 300 orders,
  plus the long-range groups of the 432 h read (`sig-ema-trend-long-t1`, `sig-trend-reversal-structure/confluence/pullback-long-t5`).
- **Disabled** (both halves below 1): 33 groups of the 18-day read, e.g. the 15 / 30 minute bb-bounce and ema-cross groups, macd-cross medium 1 / 15 / 30, ema-trend short 15 / 30.
- **Kept as they were** (one half above, one below 1): every other group, so nothing is changed on a split read.
- Overlays `server/pulse/overlay-bingx-x01.json` / `-x02.json` (`signalConfigs`, 14 entries, 25 packs, none dropped) and the desk default
  (`SHIPPED_SIGNAL_CONFIGS`) carry the same entries; checked equal. Only `signalConfigs` changed in each overlay.
- Evidence level: post-Base reads only, on windows that overlap the selection days. **No executed PF is claimed for this change.** The live
  x01 engine is not changed by it. Revert = the previous `signalConfigs` (the single four-source entry pair).
- Checks: `signals-pack` 12 pass, `grid` 25 pass, `logistics` 30 pass; typecheck OK; `config-model.test.ts` 22 pass, the same 2 pre-existing
  failures as on main. The one desk assertion that pinned the old single shape now checks the new contract (enabled entries, known sources
  and ranges, long range on).
