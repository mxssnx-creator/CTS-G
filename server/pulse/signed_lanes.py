"""Last/Pause/Next expansion shared by the x01 worker and replay.

One Set is one signal, timeframe, side, mode, step, ratio and exit. Long and
signed decisions are local to the symbol. Evidence for each decision path
pools matching paths of that exact Set across markets, never other configs.
"""

from functools import lru_cache
import ctypes
import math
import numpy as np
import strategy_core as sc

DAY = 86400000
OPEN = np.iinfo(np.int64).max
RULES = tuple(
    (long, n, sign, mode, span)
    for long in (0, 4, 8, 12)
    for n in range(7)
    for sign in ((1, -1) if n else (0,))
    for mode, span in (
        [("direct", 0)]
        if not n
        else [("last", 1)] + [(kind, h) for kind in ("pause", "next") for h in range(1, 6)]
    )
)
WINDOWS = (4, 8, 12)
END = 128 | 256 | 512
assert len(RULES) == 532


@lru_cache(maxsize=2)
def _kernel(rising=False):
    fn = sc.lib().screen_rising_mask if rising else sc.lib().screen_stages_mask

    def arr(dtype):
        return np.ctypeslib.ndpointer(dtype, ndim=1, flags="C_CONTIGUOUS")

    fn.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        arr(np.int64),
        arr(np.int64),
        arr(np.int32),
        arr(np.int32),
        arr(np.float64),
        ctypes.c_uint64,
        ctypes.c_double,
        ctypes.c_int64,
        np.ctypeslib.ndpointer(np.uint16, ndim=2, flags="C_CONTIGUOUS"),
    ]
    fn.restype = ctypes.c_int
    return fn


def end_mask(lengths):
    values = lengths if isinstance(lengths, (list, tuple)) else (lengths,)
    if not values or any(type(n) is not int or not 1 <= n <= 60 for n in values):
        raise ValueError("End windows must be integers from 1 to 60")
    return sum(1 << (n - 1) for n in set(values))


def evaluate(rows, end_n=5, floor=1.0, max_ddt=18.0, *, rising=False):
    """Rows are (entry_ms, symbol, exit_ms or None, return or None), one exact Set.

    Sorting ties by entry and symbol prevents future P&L deciding event order.
    No missing exit is guessed. All entries get a decision on arrival.
    """
    mask = end_mask(end_n)
    if not (
        1 <= floor < math.inf and 0 <= max_ddt <= 720
    ):
        raise ValueError("invalid End or PF/DDT")
    flags = np.zeros((len(rows), len(RULES)), np.uint16)
    if not rows:
        return flags
    market_ids = {}
    last = {}
    opens, closes, codes, nets = [], [], [], []
    for t, symbol, x, n in rows:
        if (
            (opens and t < opens[-1])
            or t < last.get(symbol, 0)
            or (x is None) != (n is None)
            or (x is not None and (x <= t or not math.isfinite(n)))
        ):
            raise ValueError("overlap, out of order or invalid close")
        last[symbol] = OPEN if x is None else x
        opens.append(t)
        closes.append(last[symbol])
        codes.append(market_ids.setdefault(symbol, len(market_ids)))
        nets.append(0.0 if n is None else n)
    closes = np.asarray(closes, dtype=np.int64)
    status = _kernel(rising)(
        len(rows),
        len(market_ids),
        np.asarray(opens, dtype=np.int64),
        closes,
        np.asarray(codes, dtype=np.int32),
        np.argsort(closes, kind="stable").astype(np.int32),
        np.asarray(nets, dtype=np.float64),
        mask,
        floor,
        int(max_ddt * 3600000),
        flags,
    )
    if status:
        raise RuntimeError(f"lane calculation failed {status}")
    return flags


def step_params(settings, step):
    values = settings.get("steps", {}).get(f"{step:g}", {})
    return values.get("endN", settings.get("endN", 5)), values.get(
        "minPf", settings.get("minPf", 1.0)
    )


def parameters(book, settings):
    end, floor = step_params(settings, book["steps"][0])
    fit = book.get("stageFit", {})
    primary = fit.get("endN", end)
    step = settings.get("steps", {}).get(f'{book["steps"][0]:g}', {})
    extra = fit.get("additionalEndN", step.get("additionalEndN", settings.get("additionalEndN", [])))
    if not isinstance(extra, list):
        raise ValueError("additionalEndN requires a list")
    return ((primary, *extra) if extra else primary), fit.get("minPf", floor)


def validate(settings, books, ddt):
    if not books or not 0 <= settings.get("maxBarRange", 0) < 1:
        raise ValueError("invalid books or market range")
    for book in books:
        if len(book["steps"]) != 1 or not book.get("per_coin") or not book.get("screen"):
            raise ValueError("signed lanes require independent screened Sets")
        evaluate([], *parameters(book, settings), ddt)


def decisions(tape, pending, at, params, ddt=18.0, days=3):
    """Deterministic daily reconstruction. Prior two UTC days warm the active day.

    Each entry/exit appears once per Set even if several lanes qualify. The
    four flags arrays in the result are counts, not additional orders.
    """
    if not pending:
        return {}
    begin = (at // DAY - int(days) + 1) * DAY
    last = max(r["t"] for r in pending)
    rows = [
        (t, s, x if x <= last else None, n if x <= last else None)
        for x, _, s, _, n, t in tape
        if begin <= t <= last
    ]
    rows.extend((r["t"], r["symbol"], None, None) for r in pending if r["exit"] is None)
    rows.sort(key=lambda r: r[:2])
    bits = evaluate(rows, *params, ddt)
    wanted = {(r["t"], r["symbol"]) for r in pending}
    keep = {}
    for idx, (t, s, _, _) in enumerate(rows):
        if (t, s) not in wanted:
            continue
        masks = bits[idx]
        result = masks >> 7
        # Main has one bit per tactic. Each of the next stages has
        # three independent window bits per tactic.
        counts = tuple(
            sum(int(np.count_nonzero(masks & (1 << bit))) for bit in group)
            for group in ((0,), (1, 2, 3), (4, 5, 6), (7, 8, 9))
        )
        keep[t, s] = counts, tuple((int(i), int(result[i])) for i in np.flatnonzero(result))
    return keep


def stable_market(bars, at, limit):
    """Only ranges of completely closed bars before the signal may gate an entry."""
    if not limit:
        return True
    j = int(np.searchsorted(bars.t, at))
    if j < 5 or int(bars.t[j - 1]) + 60000 != at or not np.all(np.diff(bars.t[j - 5 : j]) == 60000):
        return False
    lows, highs = bars.l[j - 5 : j], bars.h[j - 5 : j]
    return bool(np.all((lows > 0) & (highs >= lows) & (highs <= lows * (1 + limit))))


def apply(rows, tape, book, settings, ddt, days, bars):
    """Select all passing paths, then coalesce identical economic entries."""
    if not settings.get("enabled") or not rows:
        return rows
    if len({x[1] for x in tape}.union(r["set"] for r in rows)) != 1:
        raise ValueError("mixed configuration tapes")
    groups = {}
    for row in rows:
        groups.setdefault(row["t"] // DAY, []).append(row)
    params = parameters(book, settings)
    kept = []
    for day, group in groups.items():
        by_key = decisions(tape, group, day * DAY, params, ddt, days)
        for row in group:
            counts, paths = by_key[row["t"], row["symbol"]]
            row["stageCounts"] = counts
            row["paths"] = paths
            if paths and (
                not settings.get("maxBarRange")
                or stable_market(bars[row["symbol"]], row["t"], settings["maxBarRange"])
            ):
                kept.append(row)
    return kept
