# Parallel stage evaluation versus exchange orders

## Finding

The engine evaluates Last-N windows and stage profiles independently, but it does not place one live order for every qualifying window path.

`StageHistory.evaluate()` walks each reachable qualifying window and expands its child windows. `GridResult.counts` reports those lane evaluations. At the end it selects one `picked_path`, and `streams` contain that path. `SetBook.set_processed()` publishes one `exec_grid` per Set and adds that Set to the `(pack, kind)` execution candidate index when its selected path is ready. `SetBook.pick_any()` ranks the eligible candidate Sets and returns one Set for the signal. `Pulse.place()` then submits one entry with that Set ID and one immutable Exec lane ID.

The profile copies (`primary`, `activity`, `stable03`) therefore have independent paper histories and can each qualify, while entry selection still picks a single winning Set for a pack, signal direction and entry. Passing-window counts or PFs across sibling paths are not independent executed fills.

## Exchange position constraint

Before a new entry, `Pulse.place()` rejects a symbol/direction already tracked or represented by a pending Exec intent. BingX position mode aggregates exposure at that symbol/direction. Multiple same-side lane orders would therefore share one venue position while the current position record stores one Set and one Exec lane ID. Letting sibling lanes submit independently without changing ownership and sizing would make fills, fees, protective orders, exits and lane PF attribution ambiguous, and would risk overstating order counts.

Existing regression checks protect this ownership boundary: `trader.lanes-no-other-lane-touches-a-set-position` and `trader.lanes-set-position-gets-no-add-on-lane`. They verify that unrelated Block/DCA/rearrange lanes do not take over a Set-owned position. The stage end-to-end regression also checks that fills retain their originating lane.

## What remains measurable

- Every reachable configured stage window is scored as a separate paper candidate, with the current path chosen from qualified candidates.
- The `primary`, `activity` and `stable03` profile copies are distinct Sets with separate state and histories.
- Only a selected Set path can own an executed position. Actual fills must be counted by venue order/fill identity, not by repeated memberships across overlapping windows.
- A truly independent multi-lane order model needs explicit allocation for shared symbol/direction exposure: virtual lane quantities, one aggregate venue position and protective-order reconciliation, and per-lane realized-PnL attribution. That model must first pass deduplicated historical and paper replay with fees and partial fills.

A synthetic all-winning fixture made the distinction explicit: with configured lane capacities `4 / 28 / 196 / 1,372`, the replay counted `4 / 28 / 176 / 735` qualified windows, but returned one four-stage `GridResult.path` and one stream per stage (`29 / 28 / 27 / 12` closes). One open position was accepted at every stage in that same cycle. The window counts are overlapping candidates, not 735 positions or orders.

This audit makes no profitability claim. The recent short-interval trade-print replay remained net negative, and the historical data does not establish that running more candidate lanes would produce positive hourly results. This report does not start X01 and changes no runtime or exchange state.
