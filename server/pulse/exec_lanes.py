"""End last N, Pause and Next: the last evaluation of the Exec stage (owner 2026-12-24: "stage Exec .. End last N evals" / "last N Pause and Next lanes ... every
lane parallel").

Input is one Set's Exec stream: its orders opened while the Exec stage passed, (entry, close, net). A lane is (window w, pause p, next n) and reads that stream alone:

  End     after a completed position the newest w results must reach the floor;
  Next n  a passed End opens the lane for the next n completed positions, then it is judged again (CTS-K-N `cont`: the actual one + the next n - 1);
  Pause p a failed End keeps it shut, and the next p completed positions are not judged at all.

Positions are counted when they complete, on the whole stream, so a shut lane keeps reading its paper results and can recover, and an entry is decided only from what had
closed before it. A lane that is open must also hold the floor on its OWN newest w orders (those that entered while it was open); a lane that has none yet stands on End.
There is no minimum number of orders; without one completed order there is no verdict.

Every open lane contributes one unit to its Set order. Lanes of one Set share stop, target and time exit, so k open lanes are one entry of up to k units.
An optional cap only changes the combined volume. One pure module for the engine and the simulator (off without the overlay key `execEnd`)."""
from __future__ import annotations

from array import array
from bisect import bisect_left
from collections import deque
from typing import Any, List, NamedTuple, Sequence, Tuple

import fastcore

WINDOWS = tuple(range(1, 51))
PAUSES = tuple(range(0, 9))
NEXTS = tuple(range(1, 9))
MAX_VOLUME_UNITS = len(WINDOWS) * len(PAUSES) * len(NEXTS)


class Lane(NamedTuple):
    window: int
    pause: int
    next: int

    @property
    def key(self) -> str:
        return f"e{self.window}p{self.pause}n{self.next}"


def _choice(raw: Any, allowed: Sequence[int], default: Sequence[int]) -> Tuple[int, ...]:
    if raw is None:
        return tuple(default)
    values = raw if isinstance(raw, (list, tuple)) else (raw,)
    kept = sorted({v for v in values if type(v) is int and v in allowed})
    return tuple(kept) or tuple(default)


def config_of(raw: Any) -> Tuple[Lane, ...]:
    """The overlay's `execEnd` object {enabled, windows, pause, next}: every combination is a lane. Off or unreadable: no lanes (the Exec stage alone decides)."""
    if not isinstance(raw, dict) or raw.get("enabled") is not True:
        return ()
    return tuple(Lane(w, p, n) for w in _choice(raw.get("windows"), WINDOWS, (20,)) for p in _choice(raw.get("pause"), PAUSES, (0,))
                 for n in _choice(raw.get("next"), NEXTS, (1,)))


def volume_limit_of(raw: Any) -> int:
    value = raw.get("maxVolumeUnits") if isinstance(raw, dict) and raw.get("enabled") is True else None
    return value if type(value) is int and 1 <= value <= MAX_VOLUME_UNITS else 0


def volume_units(open_lanes: int, maximum: int) -> int:
    """An admitted Set uses at least one unit, including when End is disabled."""
    units = max(1, open_lanes)
    return min(units, maximum) if maximum else units


def _passes(nets: Sequence[float], floor: float) -> bool:
    gain = loss = 0.0
    for x in nets:
        if x > 0:
            gain += x
        else:
            loss -= x
    return gain + 1e-12 >= floor * loss if loss > 0 else gain > 0


def _open_after(nets: Sequence[float], lane: Lane, floor: float) -> List[bool]:
    """Whether the lane is open after each count of completed positions (index 0: none)."""
    out, is_open, left = [False], False, 0
    for done in range(1, len(nets) + 1):
        if left:
            left -= 1
        else:
            is_open = _passes(nets[max(0, done - lane.window):done], floor)
            left = lane.next - 1 if is_open else lane.pause
        out.append(is_open)
    return out


def admitted(entries: Sequence[float], closes: Sequence[float], nets: Sequence[float], lane: Lane, floor: float) -> List[int]:
    """The stream's orders this lane opened (positions in the stream, which is ordered by close)."""
    state = _open_after(nets, lane, floor)
    return [i for i, at in enumerate(entries) if state[bisect_left(closes, at)]]


def open_lanes(entries: Sequence[float], closes: Sequence[float], nets: Sequence[float], lanes: Sequence[Lane], floor: float) -> Tuple[Lane, ...]:
    """The lanes that open an order now, from a stream ordered by close whose orders have all closed."""
    if not nets:
        return ()
    if fastcore.lib is not None:
        flat = array("i", [v for lane in lanes for v in lane])
        mask = fastcore.lib.exec_lanes(array("d", entries), array("d", closes), array("d", nets), flat, float(floor))
        return tuple(lane for lane, hit in zip(lanes, mask) if hit)
    out = []
    for lane in lanes:
        if not _open_after(nets, lane, floor)[-1]:
            continue
        own = admitted(entries, closes, nets, lane, floor)
        if not own or _passes([nets[i] for i in own[-lane.window:]], floor):
            out.append(lane)
    return tuple(out)


def replay_lanes(entries: Sequence[float], closes: Sequence[float], nets: Sequence[float],
                 query_entries: Sequence[float], lanes: Sequence[Lane], floor: float) -> dict[Lane, list[int]]:
    """Return each lane's admitted query indices, using the same evidence as open_lanes.

    The tape is ordered by close and queries are ordered by entry. Each close
    crosses the query boundary only once. Own paper results include the orders
    admitted by the raw End/Pause/Next cycle so a lane can recover after a loss.
    """
    tape_prefixes = [bisect_left(closes, entry) for entry in entries]
    query_prefixes = [bisect_left(closes, entry) for entry in query_entries]
    accepted = {}
    for lane in lanes:
        state = _open_after(nets, lane, floor)
        own = deque(maxlen=lane.window)
        settled = 0
        own_passes = True
        admitted_queries = accepted[lane] = []
        for index, count in enumerate(query_prefixes):
            changed = False
            while settled < count:
                if state[tape_prefixes[settled]]:
                    own.append(nets[settled])
                    changed = True
                settled += 1
            if changed:
                own_passes = _passes(own, floor)
            if state[count] and own_passes:
                admitted_queries.append(index)
    return accepted


def after_exec(result: Any, lanes: Sequence[Lane], floor: float) -> Tuple[Lane, ...]:
    """End sees the child of Exec, never the Real results used to qualify Exec."""
    if not lanes or result is None or not result.ready or len(result.streams) != len(result.path):
        return ()
    # Preserve the Set minimum and any stricter whole-window Exec requirement.
    if result.selected_floors and result.selected_floors[-1]:
        floor = max(floor, result.selected_floors[-1][-1])
    settled = result.streams[-1]
    if not settled:
        return ()
    closes, entries, nets = zip(*settled)
    return open_lanes(entries, closes, nets, lanes, floor)
