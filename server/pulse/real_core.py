"""Optional Real-close Core PF routing for the signed Set engine.

A Real evaluation has passed when its own Main and Real windows both pass.
It enters the evidence stream once regardless of the number of supporting
paths. Only subsequent entries can use its outcome. Neither Core PF nor
the portfolio's open slots censor that evidence. Exec and End stay per path.
"""

from bisect import bisect_left
from collections import defaultdict, deque
from functools import lru_cache
import ctypes
import math
import numpy as np
from block_matrix import supported
import core_engine
import real_dca
import signed_lanes as sl

STAGES = ("Base", "Main", "Real", "RealApproved", "Exec", "End")
END_CHOICES = (0, 5, 10, 12, 20, 25)


def validate(settings, books):
    if settings.get("paperDca") or "paperDcaTriggers" in settings:
        raise ValueError("DCA is available in the offline replay only")
    if type(settings.get("nondecreasingPF", False)) is not bool:
        raise ValueError("nondecreasingPF must be boolean")
    if (
        type(settings.get("confirmEndN", 0)) is not int
        or settings.get("confirmEndN", 0) not in END_CHOICES
    ):
        raise ValueError("invalid Real End check")
    for book in books:
        samples(settings, book["steps"][0])


def samples(settings, step):
    value = (
        settings.get("steps", {})
        .get(f"{step:g}", {})
        .get("coreN", settings.get("coreN", 25))
    )
    if type(value) is not int or not 4 <= value <= 60:
        raise ValueError("Core PF requires 4 to 60 Real outcomes")
    return value


@lru_cache(maxsize=1)
def _end():
    f = sl.sc.lib().real_exec_end_mask

    def col(dtype):
        return np.ctypeslib.ndpointer(dtype, ndim=1, flags="C_CONTIGUOUS")

    f.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        col(np.int64),
        col(np.int64),
        col(np.int32),
        col(np.float64),
        col(np.uint8),
        ctypes.c_uint64,
        ctypes.c_double,
        ctypes.c_int64,
        np.ctypeslib.ndpointer(np.uint16, ndim=2, flags=("C_CONTIGUOUS", "WRITEABLE")),
    ]
    f.restype = ctypes.c_int
    return f


def finish(rows, bits, approved, end_n, floor, ddt, rising=False):
    if (
        bits.shape != (len(rows), len(sl.RULES))
        or len(approved) != len(rows)
        or np.ndim(approved) != 1
    ):
        raise ValueError("incompatible Real masks")
    exits = np.asarray([r[2] if r[2] is not None else sl.OPEN for r in rows], np.int64)
    status = _end()(
        int(rising),
        len(rows),
        np.asarray([r[0] for r in rows], np.int64),
        exits,
        np.argsort(exits, kind="stable").astype(np.int32),
        np.asarray([r[3] if r[3] is not None else 0 for r in rows], np.float64),
        np.ascontiguousarray(approved, np.uint8),
        sl.end_mask(end_n),
        floor,
        int(ddt * 3600000),
        bits,
    )
    if status:
        raise ValueError(f"Exec mask calculation failed {status}")


def qualify(rows, real, step, n, minimum, cfg, book):
    """Stream signed Real-approved exits in settlement order at each opening.

    Retain the complete tied group at the sample boundary. Real outcomes
    rejected at Core are still observable, so an inactive Set can recover.
    """
    if len(real) != len(rows) or not math.isfinite(minimum) or minimum < 1:
        raise ValueError("invalid Real eligibility")
    order = sorted(
        (x, t, s, i) for i, (t, s, x, _) in enumerate(rows) if real[i] and x is not None
    )
    closed = deque()
    symbols = defaultdict(lambda: deque(maxlen=60))
    approved = np.zeros(len(rows), dtype=np.uint8)
    scores = {}
    cursor = 0
    for i in np.flatnonzero(real):
        t, s, _, _ = rows[i]
        while cursor < len(order) and order[cursor][0] <= t:
            x, _, sym, k = order[cursor]
            value = rows[k][3]
            closed.append((x, value))
            symbols[sym].append(value)
            cursor += 1
        if len(closed) < n:
            continue
        cut = closed[-n][0]
        while closed[0][0] < cut:
            closed.popleft()
        gain = sum(max(0, v) for _, v in closed)
        loss = -sum(min(0, v) for _, v in closed)
        if gain <= loss + 1e-12 or gain < minimum * loss:
            continue
        pf = gain / max(loss, 1e-10)
        local = list(symbols[s])
        if book.get("axis") and core_engine.axis_block(cfg, local, 0):
            continue
        if book.get("block") and not supported(cfg, step, local, pf):
            continue
        approved[i] = 1
        scores[i] = (pf, local, len(closed))
    return approved, scores


def confirmed(part, eligible, count, minimum):
    """Optional independent confirmation on previous End admissions.

    Check a second cost scenario on the last count settled positions. Keep
    rejected positions observable for recovery. Never recurse on publication.
    """
    if type(count) is not int or count not in END_CHOICES:
        raise ValueError("invalid Real End check")
    if not count:
        return eligible
    mask = np.zeros(len(part), dtype=bool)
    ordered = sorted(
        (x, t, s, net)
        for (t, s, x, net), ok in zip(part, eligible)
        if ok and x is not None
    )
    history = deque()
    pos = 0
    for i in np.flatnonzero(eligible):
        stamp = part[i][0]
        while pos < len(ordered) and ordered[pos][0] <= stamp:
            history.append(ordered[pos])
            pos += 1
        if len(history) < count:
            continue
        first = history[-count][0]
        while history[0][0] < first:
            history.popleft()
        net = [x[3] for x in history]
        mask[i] = sum(net) > len(net) * 0.0005 and sum(
            max(v, 0.0) for v in net
        ) >= minimum * sum(max(-v, 0.0) for v in net)
    return mask


def route(entries, tape, book, settings, cfg, bars, since, entry_pf, ledger=None, *, execution=None):
    """Build one causal UTC history per exact Set. Return trade rows and Real tape."""
    if not settings.get("enabled") or not book.get("per_coin"):
        raise ValueError("Real Core PF needs signed per-coin Sets")
    (step,) = book["steps"]
    n = samples(settings, step)
    end_n, floor = sl.parameters(book, settings)
    keys = {r["set"] for r in entries}.union(r[1] for r in tape)
    if len(keys) > 1:
        raise ValueError("mixed Real Sets")
    if not entries:
        return [], []
    limit = settings.get("maxBarRange", 0)
    # Decide market eligibility at entry. Failing Base candidates cannot
    # occupy a Main/Real/Exec history slot, even if they later close well.
    for r in entries:
        if r["t"] >= since:
            r["stageCounts"] = (0, 0, 0, 0)
    active = sorted(
        (r for r in entries if sl.stable_market(bars[r["symbol"]], r["t"], limit)),
        key=lambda r: (r["t"], r["symbol"]),
    )
    rows = [(r["t"], r["symbol"], r["exit"], r["net"]) for r in active]
    times = [r[0] for r in rows]
    valid = []
    real_tape = []
    real_rows = []
    if not rows:
        return valid, real_tape
    # Warm earlier days for relation evidence, using only the slice
    # observable on each opening day. Never carry a mask across midnight.
    for day in range(times[0] // sl.DAY, times[-1] // sl.DAY + 1):
        low = bisect_left(times, (day - 2) * sl.DAY)
        first = bisect_left(times, day * sl.DAY)
        high = bisect_left(times, (day + 1) * sl.DAY)
        if first == high:
            continue
        part = rows[low:high]
        rising = settings.get("nondecreasingPF", False)
        bits = sl.evaluate(part, end_n, floor, cfg.max_ddt_h, rising=rising)
        real = np.any(bits & 112, axis=1)
        for k in np.flatnonzero(real[first - low :]):
            r = active[first + k]
            if settings.get("paperDca"):
                real_rows.append(r)
            if r["exit"] is not None:
                real_tape.append(
                    (r["exit"], r["set"], r["symbol"], r["side"], r["net"], r["t"])
                )
        if times[high - 1] < since:
            continue
        allowed, scores = qualify(part, real, step, n, max(floor, entry_pf), cfg, book)
        finish(part, bits, allowed, end_n, floor, cfg.max_ddt_h, rising)
        end_pass = np.any(bits & sl.END, axis=1)
        approved = confirmed(part, end_pass, settings.get("confirmEndN", 0), floor)
        bits[end_pass & ~approved] &= np.uint16(127)
        for j in range(max(first, bisect_left(times, since)), high):
            row = active[j]
            i = j - low
            masks = bits[i]
            end = masks >> 7
            passes = bool(end.any())
            if ledger is not None and row["exit"] is not None:
                labels = (
                    True,
                    bool(masks.any()),
                    bool((masks & 14).any()),
                    real[i],
                    allowed[i],
                    passes,
                )
                for name, keep in zip(STAGES, labels):
                    if keep:
                        ledger[name].append((row["exit"], row["net"]))
            counts = tuple(
                sum(int(np.count_nonzero(masks & (1 << bit))) for bit in group)
                for group in ((0,), (1, 2, 3), (4, 5, 6), (7, 8, 9))
            )
            row["stageCounts"] = counts
            row["realApproved"] = bool(real[i])
            if not passes:
                continue
            pf, nets, count = scores[i]
            paths = tuple((int(p), int(end[p])) for p in np.flatnonzero(end))
            row.update(
                pf=pf, nets=nets, realSamples=count, stageCounts=counts, paths=paths
            )
            valid.append(row)
    if real_rows:
        if execution is None:
            real_dca.assess(real_rows, cfg.cost, bars, ratios=settings.get("paperDcaTriggers", (.4,)))
        else:
            real_dca.assess(real_rows, cfg.cost, execution, frame_ms=10000, ratios=settings.get("paperDcaTriggers", (.4,)))
    return valid, real_tape
