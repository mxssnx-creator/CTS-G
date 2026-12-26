"""Signals as Set-engine packs (owner 2026-11-14: "Signals ... for each source, symbol, type, range independent ... own coordination through the stages").

Every (source, range, timeframe) of `signal_sources` (the CTS-A-O sources ported in, see that module) is its own pack ``sig-<source>-<range>-t<tf>``:
it builds its own Sets (SL ratio x TP step, Exit Sets, trailing pairs, both directions) and every Set runs the same stage chain, last-N windows, lanes,
Auto floor and execution check as any other pack. ``set_engine.is_signal_pack`` already gives these packs the Signals floor (``minPfSignals``).

The signal of a pack on 1m bar i: the 1m bars up to and including i are aggregated into completed UTC-aligned timeframe bars
(``signal_sources.completed_bars``); a signal exists only on the 1m bar that completes a timeframe bar, and only when the source's state changed on that
bar to a non-zero side (the onset ``signal_sources.onsets`` reads). Bars after i are never read.

``signalConfigs`` entries: {"sources", "ranges", "timeframes", "stepMin", "stepMax", "slRatios", "types", "trailStepMin", "trailStepMax", "holdMinutes",
"trailTimeExit", "enabled", "label"} (ranges short / medium / long, absent = short + medium; holdMinutes = the base / Exit Sets' own max hold;
trailTimeExit false = the entry's trailing Sets leave only by stop / trail / target);
each entry gives its packs their own TP-step range, SL ratios and Set types (the same geometry ``indicationConfigs`` uses).
"""
from __future__ import annotations

from array import array
from bisect import bisect_left
import math
import threading
from functools import lru_cache
from operator import itemgetter
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

_local = threading.local()

from signal_sources import DEFAULT_RANGES, DEFAULT_SOURCES, RANGES, SOURCES, TIMEFRAMES, completed_bars, last_states, states, warmup_bars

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


@lru_cache(maxsize=1024)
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
    w = warmup_bars(source, rng)
    cap = WINDOW_CAP_SLOW if tf >= 15 else WINDOW_CAP
    return int(min(max(cap, (2 * w + 2) * tf), (6 * w + 2) * tf))      # never under two warm-ups (the long range on 30 min needs more than the cap)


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


def signal(bars: Sequence[Sequence[float]], i: int, close_ts: float, pack: str) -> Tuple[int, float, str]:
    """The pack's signal on 1m bar i (rows [o, h, l, c, v]); close_ts = the close time of bar i in seconds."""
    p = parse(pack)
    if p is None or i < 1:
        return (0, 0.0, "")
    source, rng, tf = p
    if tf > 1 and int(round(close_ts)) % (tf * 60) != 0:
        return (0, 0.0, "")                                  # bar i does not complete a timeframe bar
    w = window_minutes(pack)
    lo = max(0, i + 1 - w)
    # Packs of one bar share the timestamped windows, the timeframe aggregation and its columns, keyed by the window's first bar. The entry holds the bars
    # themselves (an address alone could belong to another, later list) and the newest row's values (a bar replaced in place is read again).
    gen = (i, len(bars), float(close_ts), tuple(bars[i]))
    cache = getattr(_local, "bar", None)
    if cache is None or cache[0] is not bars or cache[1] != gen:
        cache = _local.bar = (bars, gen, {}, {}, {})
    _bars, _gen, rows_at, agg_at, states_at = cache
    # A window inside a wider one of this bar is its tail: the same timestamped rows and the same UTC-aligned blocks (whole-second clocks only, so every
    # timestamp is exact).
    exact = float(close_ts).is_integer()
    widest = _local.__dict__.setdefault("widest", {})            # per timeframe the widest window asked so far: built first, every other one is its tail
    if w > widest.get(tf, 0):
        widest[tf] = w
    wide = max(0, i + 1 - widest[tf]) if exact else lo
    if exact and rows_at:
        wide = min(wide, min(rows_at))
    agg = agg_at.get((lo, tf))
    if agg is None:
        whole = agg_at.get((wide, tf))
        if whole is None:
            rows = rows_at.get(wide)
            if rows is None:
                open0 = close_ts - 60.0 - (i - wide) * 60.0
                rows = rows_at[wide] = [(int(round((open0 + 60.0 * k) * 1000.0)), float(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]))
                                        for k, r in enumerate(bars[wide:i + 1])]
            whole = agg_at[(wide, tf)] = _blocks(rows, tf) if tf > 1 else rows
        agg = whole
        if wide < lo:
            first = int(round((close_ts - 60.0 - (i - lo) * 60.0) * 1000.0))
            cut = bisect_left(whole, first, key=itemgetter(0))
            agg = agg_at[(lo, tf)] = whole[cut:]
            cols = states_at.get((wide, tf))
            if cols is None and whole:
                cols = states_at[(wide, tf)] = list(map(list, zip(*whole)))
            if cols is not None and agg:
                states_at[(lo, tf)] = [c[cut:] for c in cols]
    if len(agg) < 2 or agg[-1][0] + tf * 60000 != int(round(close_ts * 1000.0)):
        return (0, 0.0, "")                                  # the newest completed timeframe bar must end at bar i
    if source in REVERSAL_SOURCES:
        recent = states_at.get((lo, tf, "ohlcv"))
        if recent is None:
            recent = states_at[(lo, tf, "ohlcv")] = [r[1:] for r in agg]
        tactic = source.removeprefix("trend-reversal-")
        period = signal_period(rng)
        i = len(recent) - 1
        direction = reversal_at(recent, i, period, tactic)
        if direction and direction != reversal_at(recent, i - 1, period, tactic):
            return direction, CONF, f"{source}:{rng}:t{tf}"
        return 0, 0.0, ""
    try:
        cols = states_at.get((lo, tf))
        if cols is None:
            cols = states_at[(lo, tf)] = list(map(list, zip(*agg)))
        times, opens, highs, lows, closes, volumes = cols
        st = last_states(closes, source, rng, highs, lows, volumes, opens, times)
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
        rngs = _words(raw.get("ranges")) or list(DEFAULT_RANGES)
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
        hold = _ints([raw.get("holdMinutes")]) if raw.get("holdMinutes") not in (None, "", 0) else []
        hold_min = max(1, min(720, hold[0])) if hold else 0                 # base / Exit Sets' own max hold (minutes); 0 = the engine's
        trail_te = raw.get("trailTimeExit")                                 # false: this entry's trailing Sets have no time exit; absent = the engine's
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
                    if hold_min:
                        ranges[name]["holdMinutes"] = hold_min
                    if isinstance(trail_te, bool):
                        ranges[name]["trailTimeExit"] = trail_te
                    made += 1
        entries.append({"label": label, "packs": made, "stepMin": lo, "stepMax": hi, "ratios": len(ratios), "types": kinds,
                        "trailStepMin": trail_lo or None, "trailStepMax": trail_hi or None, "holdMinutes": hold_min or None,
                        "trailTimeExit": trail_te if isinstance(trail_te, bool) else None})
    return {"packs": list(packs), "ranges": ranges, "dropped": dropped, "entries": entries}
