"""Signals as Set-engine packs (owner 2026-11-14: "Signals ... for each source, symbol, type, range independent ... own coordination through the stages").

Every (source, range, timeframe) of `signal_sources` (the CTS-A-O sources ported in, see that module) is its own pack ``sig-<source>-<range>-t<tf>``:
it builds its own Sets (SL ratio x TP step, Exit Sets, trailing pairs, both directions) and every Set runs the same stage chain, last-N windows, lanes,
Auto floor and execution check as any other pack. ``set_engine.is_signal_pack`` already gives these packs the Signals floor (``minPfSignals``).

The signal of a pack on 1m bar i: the 1m bars up to and including i are aggregated into completed UTC-aligned timeframe bars
(``signal_sources.completed_bars``); a signal exists only on the 1m bar that completes a timeframe bar, and only when the source's state changed on that
bar to a non-zero side (the onset ``signal_sources.onsets`` reads). Bars after i are never read.

``signalConfigs`` entries: {"sources", "ranges", "timeframes", "stepMin", "stepMax", "slRatios", "types", "trailStepMin", "trailStepMax", "enabled", "label"};
each entry gives its packs their own TP-step range, SL ratios and Set types (the same geometry ``indicationConfigs`` uses).
"""
from __future__ import annotations

import bisect
import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from signal_sources import DEFAULT_SOURCES, RANGES, SOURCES, TIMEFRAMES, completed_bars, states, warmup_bars

from trend_reversal import SOURCES as REVERSAL_SOURCES, reversal_at, signal_period

PREFIX = "sig-"
KINDS = ("base", "exit", "trail")
MAX_ENTRIES = 32
MAX_PACKS = len(SOURCES) * len(RANGES) * len(TIMEFRAMES)
WINDOW_CAP = 1920              # 1m rows a Signals pack reads at most on the 1 / 5 min timeframes (the Set history's default lookback)
WINDOW_CAP_SLOW = 4320         # on 15 / 30 min: three days, so the slow EMAs warm up (64 bars of 30 min starved them; owner 2026-11-14 "make also 15, 30 min work")
CONF = 0.6


def pack_name(source: str, range_name: str, tf: int) -> str:
    return f"{PREFIX}{source}-{range_name}-t{int(tf)}"


def parse(pack: str) -> Optional[Tuple[str, str, int]]:
    """(source, range, timeframe) of a Signals pack name, None for any other name."""
    if not isinstance(pack, str) or not pack.startswith(PREFIX):
        return None
    body = pack[len(PREFIX):]
    head, sep, tf = body.rpartition("-t")
    if not sep or not tf.isdigit() or int(tf) not in TIMEFRAMES:
        return None
    for rng in RANGES:
        suffix = "-" + rng
        if head.endswith(suffix) and head[: -len(suffix)] in SOURCES:
            return head[: -len(suffix)], rng, int(tf)
    return None


def window_minutes(pack: str) -> int:
    """Return the bounded minute history for a settled signal bar."""
    p = parse(pack)
    if p is None:
        return 0
    source, rng, tf = p
    if source in REVERSAL_SOURCES:
        return (warmup_bars(source, rng) + 1) * tf
    return int(min(WINDOW_CAP_SLOW if tf >= 15 else WINDOW_CAP, (6 * warmup_bars(source, rng) + 2) * tf))


def _blocks(rows: Sequence[Tuple[float, ...]], tf: int) -> List[List[float]]:
    """signal_sources.completed_bars for contiguous minute rows, by slices: the complete UTC-aligned tf blocks, [open time, first open, max high,
    min low, last close, volume summed left to right] -- the same numbers in the same order (check signals-pack.blocks-equal-completed-bars)."""
    width = tf * 60000
    n = len(rows)
    s = 0
    while s < n and rows[s][0] % width:
        s += 1
    out: List[List[float]] = []
    while s + tf <= n:
        blk = rows[s:s + tf]
        out.append([rows[s][0], blk[0][1], max(r[2] for r in blk), min(r[3] for r in blk), blk[-1][4], sum(r[5] for r in blk)])
        s += tf
    return out


class Series:
    """The completed UTC-aligned timeframe bars of one replay's minute series, built once per call (2026-11-24).

    Bar k opens at ``base - 60 + 60 k`` (the close time of bar i is ``base + 60 i``). A window's completed blocks are exactly the
    blocks of this whole-series list that lie inside it (same alignment, same numbers in the same order), so ``signal`` reads a
    slice instead of rebuilding every window's rows and blocks on each of the 1m bars. Only integral base times qualify (``ok``).
    """

    def __init__(self, bars: Sequence[Sequence[float]], base_ts: float):
        self.bars = bars
        self.base = float(base_ts)
        self.ok = self.base == int(self.base) and len(bars) > 0
        self._of: Dict[int, Tuple[List[int], List[int], List[List[float]]]] = {}

    def of(self, tf: int) -> Tuple[List[int], List[int], List[List[float]]]:
        """(start rows, end rows, aggregated bars) of timeframe tf, the same blocks _blocks would give on any window."""
        got = self._of.get(tf)
        if got is not None:
            return got
        starts: List[int] = []
        ends: List[int] = []
        aggs: List[List[float]] = []
        if tf == 1:
            for k, r in enumerate(self.bars):
                starts.append(k)
                ends.append(k)
                aggs.append([int(round((self.base - 60.0 + 60.0 * k) * 1000.0)), float(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4])])
        else:
            width = tf * 60000
            n = len(self.bars)
            rows = [(int(round((self.base - 60.0 + 60.0 * k) * 1000.0)), float(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]))
                    for k, r in enumerate(self.bars)]
            s = 0
            while s < n and rows[s][0] % width:
                s += 1
            while s + tf <= n:
                blk = rows[s:s + tf]
                starts.append(s)
                ends.append(s + tf - 1)
                aggs.append([rows[s][0], blk[0][1], max(r[2] for r in blk), min(r[3] for r in blk), blk[-1][4], sum(r[5] for r in blk)])
                s += tf
        got = (starts, ends, aggs)
        self._of[tf] = got
        return got


def signal(bars: Sequence[Sequence[float]], i: int, close_ts: float, pack: str,
           series: Optional[Series] = None) -> Tuple[int, float, str]:
    """The pack's signal on 1m bar i (rows [o, h, l, c, v]); close_ts = the close time of bar i in seconds.

    series (optional, a Series of the same bars): the same answer read from the whole-series blocks instead of this window's rows."""
    p = parse(pack)
    if p is None or i < 1:
        return (0, 0.0, "")
    source, rng, tf = p
    if tf > 1 and int(round(close_ts)) % (tf * 60) != 0:
        return (0, 0.0, "")                                  # bar i does not complete a timeframe bar
    w = window_minutes(pack)
    lo = max(0, i + 1 - w)
    if series is not None and series.ok and close_ts == series.base + 60.0 * i:
        starts, ends, aggs = series.of(tf)
        k_hi = bisect.bisect_right(ends, i) - 1
        if k_hi < 0 or ends[k_hi] != i:
            return (0, 0.0, "")                              # bar i does not complete a timeframe bar in the series
        agg = aggs[bisect.bisect_left(starts, lo):k_hi + 1]
        if len(agg) < 2 or agg[-1][0] + tf * 60000 != int(round(close_ts * 1000.0)):
            return (0, 0.0, "")
        try:
            st = states([b[4] for b in agg], source, rng, [b[2] for b in agg], [b[3] for b in agg], [b[5] for b in agg])
        except ValueError:
            return (0, 0.0, "")
        if st[-1] and st[-1] != st[-2]:
            return (int(st[-1]), CONF, f"{source}:{rng}:t{tf}")
        return (0, 0.0, "")
    open0 = close_ts - 60.0 - (i - lo) * 60.0
    rows = [(int(round((open0 + 60.0 * k) * 1000.0)), float(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]))
            for k, r in enumerate(bars[lo:i + 1])]
    agg = _blocks(rows, tf) if tf > 1 else [list(r) for r in rows]
    if len(agg) < 2 or agg[-1][0] + tf * 60000 != int(round(close_ts * 1000.0)):
        return (0, 0.0, "")                                  # the newest completed timeframe bar must end at bar i
    if source in REVERSAL_SOURCES:
        recent = [r[1:] for r in agg]
        tactic = source.removeprefix("trend-reversal-")
        period = signal_period(rng)
        i = len(recent) - 1
        direction = reversal_at(recent, i, period, tactic)
        if direction and direction != reversal_at(recent, i - 1, period, tactic):
            return direction, CONF, f"{source}:{rng}:t{tf}"
        return 0, 0.0, ""
    try:
        st = states([b[4] for b in agg], source, rng, [b[2] for b in agg], [b[3] for b in agg], [b[5] for b in agg], [b[1] for b in agg])
    except ValueError:
        return (0, 0.0, "")
    if st[-1] and st[-1] != st[-2]:
        return (int(st[-1]), CONF, f"{source}:{rng}:t{tf}")
    return (0, 0.0, "")


def _words(raw: Any) -> List[str]:
    if isinstance(raw, str):
        raw = raw.replace(";", ",").split(",")
    return [str(x).strip().lower() for x in (raw or []) if str(x).strip()]


def _ints(raw: Any) -> List[int]:
    out: List[int] = []
    for x in (raw if isinstance(raw, (list, tuple)) else _words(raw)):
        try:
            v = int(float(x))
        except (TypeError, ValueError):
            continue
        if v not in out:
            out.append(v)
    return out


def expand(configs: Any, step_lo: int, step_hi: int, snap_ratio: Callable[[float], float], default_ratios: Sequence[float]) -> Dict[str, Any]:
    """Expand ``signalConfigs`` into {"packs", "ranges", "dropped", "entries"}: packs in a stable order; ranges = pack -> geometry
    ({"lo", "hi", "ratios", "kinds", "trailLo", "trailHi", "source"}); an unknown source / range / timeframe is dropped and listed; a pack named by two
    entries keeps the first entry's geometry (one pack, one Set grid)."""
    packs: Dict[str, None] = {}
    ranges: Dict[str, Dict[str, Any]] = {}
    dropped: List[Dict[str, str]] = []
    entries: List[Dict[str, Any]] = []
    if not isinstance(configs, (list, tuple)):
        return {"packs": [], "ranges": {}, "dropped": [], "entries": []}
    for e_i, raw in enumerate(list(configs)[:MAX_ENTRIES]):
        if not isinstance(raw, dict) or raw.get("enabled", True) is False:
            continue
        label = str(raw.get("label") or f"signals {e_i + 1}")[:60]
        srcs = _words(raw.get("sources")) or list(DEFAULT_SOURCES)
        rngs = _words(raw.get("ranges")) or list(RANGES)
        tfs = _ints(raw.get("timeframes")) or list(TIMEFRAMES)
        lo = max(step_lo, min(step_hi, int(raw.get("stepMin") or step_lo)))
        hi = max(lo, min(step_hi, int(raw.get("stepMax") or step_hi)))
        ratios: List[float] = []
        for x in raw.get("slRatios") or default_ratios:
            try:
                v = snap_ratio(float(x))
            except Exception:
                continue
            if math.isfinite(v) and v not in ratios:
                ratios.append(v)
        kinds = [k for k in KINDS if k in (_words(raw.get("types")) or list(KINDS))] or list(KINDS)
        t_lo = _ints([raw.get("trailStepMin")]) if raw.get("trailStepMin") not in (None, "") else []
        t_hi = _ints([raw.get("trailStepMax")]) if raw.get("trailStepMax") not in (None, "") else []
        trail_lo = max(2, min(50, t_lo[0])) if t_lo else 0
        trail_hi = max(trail_lo, min(50, t_hi[0])) if t_hi else 0
        made = 0
        for s in srcs:
            for r in rngs:
                for tf in tfs:
                    if s not in SOURCES or r not in RANGES or tf not in TIMEFRAMES:
                        dropped.append({"entry": label, "name": f"{s}/{r}/t{tf}", "reason": "unknown source, range or timeframe"})
                        continue
                    name = pack_name(s, r, tf)
                    if name in packs:
                        continue
                    if len(packs) >= MAX_PACKS:
                        dropped.append({"entry": label, "name": name, "reason": "over the bound"})
                        continue
                    packs[name] = None
                    ranges[name] = {"lo": lo, "hi": hi, "ratios": sorted(set(ratios)) or list(default_ratios), "kinds": kinds,
                                    "trailLo": trail_lo, "trailHi": trail_hi, "source": f"{s}:{r}:t{tf}", "entry": e_i, "signals": True}
                    made += 1
        entries.append({"label": label, "packs": made, "stepMin": lo, "stepMax": hi, "ratios": len(ratios), "types": kinds,
                        "trailStepMin": trail_lo or None, "trailStepMax": trail_hi or None})
    return {"packs": list(packs), "ranges": ranges, "dropped": dropped, "entries": entries}
