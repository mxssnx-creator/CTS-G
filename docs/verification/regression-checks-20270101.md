# The 25 old regression checks (2027-01-01)

Owner: "Update the old checks". `main` (32c7b358) had 862 checks passing and 25 failing. No connection was started and no setting changed.

## Two faults in the engine, fixed (each its own commit)

- **A kept stage history crashed when it grew with the stress test on** (`stage_grid._Tape.grow`): gains and losses grew, the stress sums did not, so the next query read past
  their end (`IndexError`). `overlay-bingx-x01.json` has `stress2bp` on. Found by `replay-provenance.the-event-driven-gate-equals-judging-every-set-every-cycle`, which passes unchanged now;
  the direct check is in `processing.reused-stage-histories-answer-as-fresh-ones` (grown against freshly built histories).
- **The C kernel counted no sample coverage below Base** (requested / available slots, largest usable, smallest missing): these are figures for the desk, no decision reads them.
  `native.stage-walk-equals-python` passes unchanged now. The shipped `continuous` grids do not use this kernel.

## Checks brought to the rules of 27 and 28 December

| Rule | Checks |
|---|---|
| Target and stop = the cost once + the step distance, the ratio on the step alone (ade9b79e) | `calc.cost-inputs-are-percent`, `calc.set-floors-follow-cost`, `calc.trail-stop-named-constant`, `units.tp-is-k-tenths-of-a-percent`, `grid.trail-limit-replay-levels`, `grid.trailing-families-are-their-own-sets`, `grid.step-one-earns-its-step-after-the-cost`, `protection.absolute-price-grid`, `protection.geometry-grid-step-scan`, `stages.every-tp-range-...`, `golden.replay-fingerprint` |
| The same rule, only the synthetic data had stopped showing the case | `processing.forked-lane-scans-...` (Sets sharing a tape), `relations.*` (three checks, passing lanes) |
| Block belongs to one symbol; a raise ends above zero; one parent at a time (cd8af973, 8f2b8ab7) | `correctness.block-adds-...`, `correctness.block-relations-...`, `trader.block-rounds-...` |
| Long-only stage lanes | `native.a-set-with-very-many-stage-paths-...` (2,758,000 -> 2,870,246 paths; without these lanes still 2,758,000) |
| A Set opens above one volume only after 20 own closes at PF 1.05 (2d0f1f4c) | `exec-mirror.every-validated-set-...` (unproven 1 / 1 / 1, proven 1 / 3 / 1, another Set's proof does not count) |
| Tests of the trader name a private directory | three `scripts/test_*.py` |

**Golden:** with only the cost taken out of the distances, today's engine gives the old fingerprint to the hash (all three variants). Nothing else had moved it.
`tpAddCost` has no effect any more: every step earns its distance after the cost.

Fault injection: seven new mutants, and the mutants of the changed checks are caught. 102 older mutants no longer find their line in the engine; that was so before and is not part of this.

## Left failing on purpose: two checks of the hour books

`hour-sets.live-opens-one-position-per-bundle-and-trails-it` and `hour-sets.a-left-over-order-explains-the-parts-it-closed` ask for the owner's rule "one position with the volume of all its Sets".
The rule of 27 December allows that only after 20 closes of the same id, and the id of an hour position holds its hour (`hour:L:1h:d3:@500000`): it closes once. So no hour position can ever qualify,
and live opens every one at a single volume, while the replay counts the volume of all. With the proof given by hand both checks pass. Which rule holds is the owner's decision; it changes order sizes.
