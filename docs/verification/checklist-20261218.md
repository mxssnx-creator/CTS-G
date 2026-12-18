# Checklist 2026-12-18 (owner requests of this session)

- [x] Merge main into `Stable-02-01-03#` (twice), keep PR mxssnx-creator/CTS-G#244 mergeable; main's grid caches kept,
      `grid_at` history reuse added on top (exact: 0 mismatches on 11,184 Set x minute pairs). CI `verify`: 2 TypeScript
      tests in `src/lib/config-model.test.ts` fail on main as well (commented on the PR).
- [x] 1-minute cycles: execution decides per order minute (`--refresh 0`); `--eval-every 60` samples the reporting gate pass.
- [ ] Full current x01 grid (6,668 Sets) at 1-minute cycles: not feasible here (out of memory at 3 workers; about 4 min per
      minute slot in the late hours). Needs incremental stage masks.
- [ ] TP steps 2-4 configurations (no global step cap): baseline, hold Auto, without trailing; by step / pack / type / SL / trailing pair.
- [ ] Steps 2-4: range-specific settings (micro / minimal SL ratios, min PF, last N, step holds, short trailing arms, volume by range),
      extra indications / micro tactics.
- [ ] Steps 2-4 combined with Axis, Block, hold Auto and DCA (`stack_eval` axis / block2 / dca12).
- [ ] Signal sources: every source x range x timeframe, executed PF, orders, max drawdown; select low-drawdown sources and set their configs.
- [ ] 20-day trade sim on 20 symbols with the selected configurations (owner override of the 3-day rule), detailed HTML report.
- [ ] Base-stage floor cap for TP steps 1-4 (`baseMinPfByStep`, Base only; Main / Real / Exec keep their floors): measure caps 1.01 / 1.05 / 1.10
      against none. Built and tested (`test_base_floor_cap_*`); measurement pending.
- [ ] Micro range research: new breakout techniques built (`mbrk`, `mbrkv` = several breakout definitions agreeing; `brkfollow`, `thrust`,
      `ignite`; group `microbrk`, no voted group changed; check `indication.micro-breakout-research-families-fire-on-their-pattern`).
      Pre-Base screen (`scripts/micro_break_screen.py`, 12 symbols, 72 h): every breakout family PF 0.38-0.40 at TP 0.2-0.4 % (the zero-edge
      level at 0.12 % cost); inverted breakouts best; SL 2.5-3 lifts the best cell to 0.84. Set-engine run (stages, executed PF) pending.
- [x] Micro SL ratios up to 3.5 (owner): an entry's own `slRatios` now reaches 3.5 (it snapped to 2.5 before; check
      `grid.micro-entry-sl-lists-reach-three-and-a-half`); the global grid is unchanged.
- [ ] Relate with Micro / Minimal without losing: policy keys `ranges` (only those TP ranges raise and teach) and `guard` (a policy's own raises
      may not be in deficit; paused and followed on paper until they earn it back) built in engine and desk parser (checks
      `relate.ranges-restrict-raises-and-learning`, `relate.guard-pauses-...`); study `scripts/relate_study.py` over executed parents.
      Measurement on a large Micro / Minimal parent set pending.
- [ ] Docs, CLAUDE.md entry, regression run, commit and push.

Rule for every choice: executed PF better than the current setting on both halves of the window, more orders preferred; report orders next to every PF.
