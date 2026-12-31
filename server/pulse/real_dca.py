"""Fixed-budget DCA evaluation on completed Real entries, for paper replay.

The add reserves a third of the original notional. Entry and stop do not
move. A closed execution bar must reach the trigger and the next open must remain
beyond it and above the stop in signed coordinates. No same-bar hindsight.
"""

from collections import deque
import numpy as np
from strategy_core import ExitSpec


def addon(row, bars, cost, frame_ms=60000):
    """Return the standalone added leg net return, or None for no add."""
    if row["exit"] is None:
        return None
    t, x, s = row["t"], row["exit"], row["side"]
    i = int(np.searchsorted(bars.t, t))
    j = int(np.searchsorted(bars.t, x))
    if i >= len(bars) or bars.t[i] != t or j <= i or bars.t[j - 1] + frame_ms != x:
        raise ValueError("DCA requires aligned closed execution bars")
    if j <= i + 1:
        return None
    spec = ExitSpec(row["step"], row["ratio"], row["trail"], row["hold"], stop_bps=row.get("stopBps", 0))
    _, stop, arm, _ = spec.fracs(cost)
    entry = float(np.float32(bars.o[i]))
    trigger = min(0.02, 0.4 * stop)
    for k in range(i + 1, j):
        # A trailed stop is already in profit. An adverse open would exit.
        peak = bars.h[k - 1] if s > 0 else bars.l[k - 1]
        if arm and s * (float(np.float32(peak)) / entry - 1) >= arm:
            break
        if s * (bars.c[k - 1] / entry - 1) > -trigger:
            continue
        price = float(np.float32(bars.o[k]))
        adverse = s * (1 - price / entry)
        if adverse >= stop:
            break
        if frame_ms < 60000 and bars.v[k] <= 0:
            continue
        if adverse >= trigger:
            exit_price = entry * (1 + s * (row["net"] + cost))
            return s * (exit_price / price - 1) - cost
    return None


def assess(rows, cost, bars, minimum=15, *, frame_ms=60000):
    """Select the plan before entry, based only on previously settled legs."""
    legs = []
    for r in rows:
        leg = addon(r, bars[r["symbol"]], cost, frame_ms)
        if leg is not None:
            legs.append((r["exit"], r["t"], r["symbol"], leg, r["net"]))
    legs.sort()
    prior = deque()
    lookup = {(t, s): v for x, t, s, v, _ in legs}
    cursor = 0
    for r in rows:
        now = r["t"]
        while cursor < len(legs) and legs[cursor][0] <= now:
            prior.append(legs[cursor])
            cursor += 1
        while prior and prior[0][0] <= now - 3 * 86400000:
            prior.popleft()
        if len(prior) < minimum:
            continue
        cutoff = prior[-minimum][0]
        while prior[0][0] < cutoff:
            prior.popleft()
        gain = sum(max(0, x[3]) for x in prior)
        loss = -sum(min(0, x[3]) for x in prior)
        if (
            gain <= loss
            or gain < 1.10 * loss
            or gain - loss <= sum(x[4] for x in prior)
        ):
            continue
        r["dcaPlanned"] = True
        if r["exit"] is not None:
            leg = lookup.get((now, r["symbol"]))
            r["dcaAdded"] = leg is not None
            r["dcaNet"] = (2 * r["net"] + (leg or 0.0)) / 3
