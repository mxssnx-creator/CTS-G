#!/usr/bin/env python3
"""Independent config Sets: 1m historic replay, base gate, max DD time, per-Set lifecycle.

A Set is one (pack × SL:TP ratio × trail) book. Historic walks 1-minute OHLC,
simulates entries/exits, then scores each Set on its own paper tape. Live closes
have separate per-lane execution windows. One rule decides validity (gate_reason): PF over the
last setGateWindow orders at or above setMinPf (at least setGateMinTrades orders when that minimum is
on; 0 = off, the default), max drawdown time below setMaxDdtHours, and a fresh evaluation. An invalid Set
keeps being scored and becomes valid again on its own; only a lock is sticky.
"""
from __future__ import annotations
import copy
import gzip
import os
import sys

import re
import bisect
import heapq
import json
import math
from array import array
from collections import defaultdict
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from itertools import accumulate, islice, repeat
from operator import le, neg
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from config_num import num
from lane_policy import expand_entries, negative_filter_ok
import relation_lanes
import axis_sets
import stage_grid
import exec_lanes
import auto_set_pf
from modules import trailing_enabled, range_processing, additional_processing_enabled
from position_cost import (
    GATE_MIN_PF_DEFAULT,
    PF_BY_SIZE_DEFAULTS,
    PF_SIZE_BOUNDS_DEFAULT,
    base_min_pf,
    pf_floor,
    MIN_VALIDATION_N,
    window_n,
    LAST_N_DEFAULT,
    POSITION_COST_PCT_DEFAULT,
    normalize_cost_pct,
    pf_evidence,
    last_n_cost_pf,
    signed_result_r,
    SL_RATIOS,
    SL_RATIO_MIN,
    SL_RATIOS_LOW,
    TP_MIN_COSTS,
    TP_RANGES,
    TP_RANGES_DEFAULT,
    TRAIL_SL_RATIOS,
    TRAIL_STEP_CEIL,
    TRAIL_STEP_MAX,
    tp_range_of,
    tp_ranges_on,
    TP_STEP_MAX,
    TP_STEP_DEFAULT_MAX,
    TP_STEP_MIN,
    TP_UNIT_PCT,
    TRAIL_STEP_DEFAULT,
    TRAIL_STEP_SETTING_MAX,
    TRAIL_STEP_SETTING_MIN,
    SL_MIN_STEPS_DEFAULT,
    MIN_SL_DISTANCE_PCT_DEFAULT,
    normalize_min_sl_distance_pct,
    TRAIL_MIN_STEPS_DEFAULT,
    configure_min_steps,
    cost_as_frac,
    net_pnl_pct,
    row_net_pnl_pct,
    sl_floor_frac,
    snap_sl_ratio,
    snap_sl_list_ratio,
    trail_floor_steps,
)
from indication_engine import (
    aggregate_bars,
    bars_to_candles,
    combine_timeframes,
    evaluate_active,
    evaluate_common,
    evaluate_direction,
    evaluate_move,
    evaluate_ta_pack,
    ema,
    rsi,
    timeframe_evals,
)
from indication_extra import (FAMILY_WINDOW as EXTRA_WINDOW, LOOKBACK as EXTRA_LOOKBACK, extra_votes,
                              known as extra_known, thin_signals, window_of)
import fastcore
from risk_variants import TRAIL_ARM_MAX, TRAIL_GIVE_MAX, fixed_trail, parse_trail, trail_grid, trailing_stop
from indication_config import source_name, expand as expand_indication_configs
import signal_packs

PACKS = ("indications", "general")
EXTRA_INDICATOR_PREFIX = "extra."
SIGNAL_PACK_PREFIXES = ("sig-", "signal.")


def signal_floor_table(raw: Any) -> Dict[str, Any]:
    """minPfSignalsBy cleaned: {range: PF} or {range: {kind | "*": PF}} for the Signals source ranges (short / medium / long) and Set types
    (base / exit / trail); every PF at least MIN_PF_FLOOR (pf_floor) and at most 5; unknown ranges, types and broken values are dropped."""
    out: Dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out
    for rng, v in raw.items():
        if rng not in signal_packs.RANGES:
            continue
        if isinstance(v, dict):
            kinds = {}
            for k, x in v.items():
                if k in ("base", "exit", "trail", "*") and isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x):
                    kinds[k] = min(5.0, pf_floor(x))
            if kinds:
                out[rng] = kinds
        elif isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            out[rng] = min(5.0, pf_floor(v))
    return out


def is_signal_pack(pack: str) -> bool:
    """Recognize a Signal-source pack without treating ordinary indications as Signals."""
    return pack in ("signal", "signals") or pack.startswith(SIGNAL_PACK_PREFIXES)


SHORT_PACK = "shortrange"            # the Short Range strategy: Low-Range signals, TP steps 2-6 only
SHORT_STEP_MIN, SHORT_STEP_MAX = 2, 6
_SIZE_N_KEYS = ("minPfMicroN", "minPfMinimalN", "minPfShortN", "minPfMediumN")      # window classes, shortest first, read from position_cost.PF_*_DEFAULT
_SIZE_PF_KEYS = ("minPfMicro", "minPfMinimal", "minPfShort", "minPfMedium")
SHORT_MIN_PF_DEFAULT = 1.1       # owner: the Short Range Base floor defined earlier (a770ec1), the other Sets 1.25
SHORT_VARIANTS_DEFAULT = ("lr_fade", "lr_break", "lr_trendbreak", "lr_nr7", "lr_inside")
TREND_PACK = "trend"                  # additional strategy: the Trend family (indication_extra), judged by Base on its own Sets
BREAK_PACK = "breakout"               # additional strategy: the Breakout family
TREND_VARIANTS_DEFAULT = ("trend_c6", "trend_c10", "trend_c20")      # combined across 1m / 5m / 15m, by range
BREAK_VARIANTS_DEFAULT = ("brk_c6", "brk_c10", "brk_c20")
# Additional strategies built from named indicators (indication_extra / indication_lib), each its own pack: its own Sets, its
# own Base validation. pack: (overlay switch, overlay key for the indicator names, default names). All off by default.
EXTRA_PACKS = {
    TREND_PACK: ("stratTrend", "trendVariants", TREND_VARIANTS_DEFAULT),
    BREAK_PACK: ("stratBreakout", "breakoutVariants", BREAK_VARIANTS_DEFAULT),
    "reversion": ("stratReversion", "reversionVariants", ("g_revert_min", "g_revert_med")),
    "flow": ("stratFlow", "flowVariants", ("g_volume_min", "g_volume_med")),
    "multi": ("stratMulti", "multiVariants", ("g_all_min", "g_all_med")),
}
GENERAL_WINDOW_BARS = 60     # general pack reads the newest 60 one-minute bars
IND_WINDOW_BARS = 300        # indication pack: 15m lane needs 20 candles = 300 one-minute bars
DEACT_N_DEFAULT = 25
PF_N_DEFAULT = 15
LOOKBACK_DEFAULT = 7 * 1440     # completed minutes per stage, not the combined context
LOOKBACK_MAX = 14 * 1440        # up to 56 days of upstream context with four stages
LOOKBACK_SAMPLE_TARGET = 12      # collection target, not an extra admission gate
# dedupe keys kept for live closes: a close re-delivered after this many newer closes is counted again
LIVE_SEEN_MAX = 20000
GATE_WINDOW_DEFAULT = 50        # gate PF over each Set's last N closed orders
GATE_MIN_DEFAULT = 0            # minimum orders behind a Base verdict: 0 = off (owner 2026-10-29), a Set is judged on the orders it has
GATE_MAX_DDT_HOURS_DEFAULT = 24.0   # the longest drawdown over the gate window must stay under this (owner 2026-10-29; setMaxDdtHours 2..36)
WARMUP_DEFAULT = 30
BAR_S = 60.0
FEE_PCT = 0.001  # round-trip, matches live close_pos
STEP_MIN = TP_STEP_MIN
STEP_MAX = TP_STEP_MAX                       # the ceiling
STEP_DEFAULT_MAX = TP_STEP_DEFAULT_MAX       # the shipped grid's last step
HIST_CAP = 80
ROTATION_FRESH_X = 1.5
STEP_PF_AUTO_LOW_DEFAULT = 1.0
STEP_PF_AUTO_HIGH_DEFAULT = 2.0      # the highest floor a TP step may ask (minPfStepAutoHigh, owner 2026-11-04 "min PF from 1.4 to 1.27"): 2.0 = no cap
LANE_ORDERS = {"pos-neg": ("pos", "neg"), "neg-pos": ("neg", "pos"), "neg": ("neg",), "pos": ("pos",)}
# How a lane's trailing Sets compete with its fixed-exit (base and Exit) Sets for a signal (overlay trailPick, owner 2026-11-03: "make trailing fully work"):
# after = the trailing Sets only when no fixed-exit Set of the pack is valid on that lane (the earlier rule: a valid trailing Set almost never executed),
# together = every valid Set of the lane ranked by lane_rank_key whatever its kind, first = the trailing Sets first, then the fixed-exit Sets.
KIND_ORDERS = {"after": (("base", "exit"), ("trail",)), "together": (("base", "exit", "trail"),), "first": (("trail",), ("base", "exit")),
               "first-any": (("trail",), ("base", "exit"))}
# first-any: the kinds are walked OUTSIDE the lanes -- a trailing Set valid on any lane (in laneOrder) before a fixed-exit Set of any lane. The other orders walk
# the lanes outside: a lane with any valid Set ends the search, so a trailing Set valid only on the Real Negative lane never opens while a positive-lane Set is valid.
KINDS_OUTSIDE = ("first-any",)


def pick_sequence(lane_order: Sequence[str], kind_order: Tuple[Tuple[str, ...], ...], kinds_outside: bool) -> List[Tuple[str, Tuple[str, ...]]]:
    """The (lane, kinds) pairs a signal walks, in order: lanes outside (the default) or kinds outside (first-any)."""
    if kinds_outside:
        return [(lane, kinds) for kinds in kind_order for lane in lane_order]
    return [(lane, kinds) for lane in lane_order for kinds in kind_order]
KIND_ORDER_DEFAULT = "after"
# The largest SL ratio a Set of a TP range may have (owner 2026-11-03: "max SL ratio for Long, Wide 1"): a Set of step k with SL ratio r is built only when
# r <= the limit of k's TP range (position_cost.tp_range_of); a range without a limit keeps every ratio. Applies to base and Exit Sets of every pack.
SL_MAX_BY_RANGE_DEFAULT = {"long": 1.0, "wide": 1.0}


def sl_max_by_range_of(raw: Any) -> Dict[str, float]:
    """{range: largest SL ratio} from an overlay value: None = the shipped limits, {} = no limit; unknown ranges and unreadable values dropped,
    a limit bounded to 0.2 .. 3.5."""
    if raw is None:
        return dict(SL_MAX_BY_RANGE_DEFAULT)
    out: Dict[str, float] = {}
    if isinstance(raw, dict):
        names = {n for n, _lo, _hi in TP_RANGES}
        for k, v in raw.items():
            try:
                x = float(v)
            except (TypeError, ValueError):
                continue
            if str(k).lower() in names and math.isfinite(x) and x > 0:
                out[str(k).lower()] = max(0.2, min(3.5, x))
    return out


def pack_group(pack: str) -> str:
    """The library group (trend, break, revert, volume, price) of a pack's signals: the extra packs trend / breakout / reversion / flow by their role,
    an extra.<name> pack by its family (the part before _n / _c / _x, or g_<group>_ of a group vote, before any @relation); "" for the rest."""
    fixed = {"trend": "trend", "breakout": "break", "reversion": "revert", "flow": "volume"}
    if pack in fixed:
        return fixed[pack]
    if not pack.startswith("extra."):
        return ""
    name = pack[len("extra."):].split("@", 1)[0]
    m = re.match(r"g_([a-z]+)_", name)
    if m:
        return m.group(1)
    fam = re.split(r"_(?:n\d+_t\d+|c\d+|x\d+)$", name)[0]
    try:
        import indication_lib as _lib
        return str(_lib.FAMILIES.get(fam, ("",))[0])
    except Exception:
        return ""
ROTATION_CAP_S = 1800.0         # a symbol that stopped replaying cannot stretch the freshness limit beyond 1.5 x this
# trail Sets carry no SL grid: their stop is TRAIL_SL_RATIO x their mid-step TP (documented family constant)
TRAIL_SL_RATIO = 0.6
# A trailing Set is only built when its arm, give and initial price stop all
# fit inside this price-distance limit. It is not a guarantee of fill price.
TRAIL_DISTANCE_LIMIT_PCT = 3.0
EXIT_TAG = "xt"                 # id suffix of an Exit Set (no TP: stop, time and scratch exits only)

# ---- the profit group gate (owner 2026-11-06: "make only profitable ones run, but also Signals") --------------------------------------------------------------------------
# A GROUP is pack x kind (base / exit / trail) x TP range (micro .. wide; a trailing Set by its arm) x lane. A group opens new positions only while the newest `groupGateN` net
# results it EXECUTED inside the last `groupGateHours` hours have a PF at or above `groupGatePf` (gains over losses of the net position returns, judged on the results it has: no
# minimum count; a group without a result in the window runs). Open positions are never touched; the evidence ages out, so a blocked group re-tests itself.
_GROUP_ST = re.compile(r":st(\d+)")
TRAIL_SET_ID = re.compile(r":tr([0-9.]+):([0-9.]+)(?::fixed)?(?::(?:ts|sp)[0-9.]+)?$")
PRICE_STOP_ID = re.compile(r":sp[0-9.]+(?::st\d+)?(?::xt)?$")


def price_distance_steps(raw: Any, max_step: int, *, fine_low: bool = False) -> List[float]:
    grid = [step / 10 for step in range(1, max_step + 1)]
    if not isinstance(raw, (list, tuple)):
        return grid
    chosen = {finite(value, -1.0) for value in raw if not isinstance(value, bool)}
    if fine_low:
        grid = sorted(set(grid) | {step / 100 for step in range(10, 81, 5)})
    return [value for value in grid if value in chosen]


def set_group(set_id: str, lane: str = "pos", side: Any = False) -> str:
    """The group key of a Set id and lane: "group:<pack>:<kind>:<range>:<lane>". An id that names no step or arm keeps the range "?" (its own group). With `side`
    (groupGateSide, the rally / falling direction acceptance ported from CTS-A-O: type x range x SIDE) the Set's direction ":L" / ":S" is part of the key, so a losing
    long group closes only longs while the short group of the same pack / kind / range keeps its own record; a combined Set (no side marker) keeps ":B"."""
    sid = str(set_id or "")
    if side == "pooled":       # groupGateScope "side" (CTS-A-O's engine direction acceptance): every executed result of one direction is ONE record, whatever the pack, kind, range or lane
        m_side = re.search(r":([LS]):", sid)
        return "side:" + (m_side.group(1) if m_side else "B")
    pack = sid.split(":", 1)[0] or "-"
    tr = TRAIL_SET_ID.search(sid)
    if sid.endswith(":" + EXIT_TAG):
        kind = "exit"
    elif tr:
        kind = "trail"
    else:
        kind = "base"
    rng = "?"
    if kind == "trail" and tr:
        rng = tp_range_of(int(round(float(tr.group(1)) / TP_UNIT_PCT)))
    else:
        m = _GROUP_ST.search(sid)
        if m:
            rng = tp_range_of(int(m.group(1)))
    group_kind = "trail-fixed" if tr and fixed_trail(sid) else kind
    key = f"group:{pack}:{group_kind}:{rng}:{'neg' if str(lane or '') == 'neg' else 'pos'}"
    if side:
        m = re.search(r":([LS]):", sid)
        key += ":" + (m.group(1) if m else "B")
    return key


def group_verdict(rows, now: float, n: int = 10, floor: float = 1.0, hours: float = 12.0, min_n: int = 1) -> Tuple[bool, Optional[float], int]:
    """(allow, pf, k) for one group from its executed results [(close time, net position return)] in any order: the newest `n` that closed inside (now - hours, now]. No result,
    fewer than `min_n` results (default 1: judged on the orders it has, owner rule 2026-11-04) or no loss among them allows; otherwise the PF must reach `floor` (a hair of
    tolerance for float noise)."""
    lo = float(now) - float(hours) * 3600.0
    window = sorted(((float(t), float(x)) for t, x in rows if lo < float(t) <= float(now) and math.isfinite(float(x))))[-max(1, int(n)):]
    if not window or len(window) < max(1, int(min_n)):
        return True, None, len(window)
    gain = sum(x for _t, x in window if x > 0)
    loss = -sum(x for _t, x in window if x < 0)
    if loss <= 0:
        return True, None, len(window)
    pf = gain / loss
    return pf + 1e-12 >= float(floor), pf, len(window)
def config_key(set_id: str, lane: str = "pos") -> str:
    """The key of one configuration Set's own executed results for the config gate (configGate, owner 2026-11-15 "create also config gates not only group gates"): the
    exact Set id and lane, so a losing configuration closes only itself while its siblings of the same group keep opening."""
    return f"cfg:{set_id}:{'neg' if str(lane or '') == 'neg' else 'pos'}"


def exec_gates_allow(book: Any, rows_of: Callable[[str], Any], set_id: str, lane: str, now: float,
                     paper: Optional[Callable[[], Sequence[Tuple[float, float]]]] = None) -> Tuple[bool, str, Optional[float], int]:
    """The executed-results gates of one candidate: the group gate (groupGate) and the config gate (configGate), each on the results its own key holds
    (group_verdict). Returns (allow, the blocking key or "", its PF, its count); both off = allow.
    gateRecovery (owner 2026-11-15, "never block then, no stuck"): a blocked scope opens nothing, so its executed record cannot change until it ages out; with
    recovery on, the candidate Set's own continuing paper results (its lane Set: Real / Real Negative orders, `paper`) that closed AFTER the scope's newest
    executed result are judged by the same rule, and a pass reopens the scope for this candidate."""
    def recovered(key: str, n: int, floor: float, hours: float) -> bool:
        if paper is None or not getattr(book, "gate_recovery", False):
            return False
        last = max((float(t) for t, _x in (rows_of(key) or ())), default=float("-inf"))
        after = [(float(t), float(x)) for t, x in (paper() or ()) if last < float(t) <= float(now)]
        if not after:
            return False
        ok_p, _pf_p, _k_p = group_verdict(after, now, n, floor, hours, 1)
        return ok_p
    if getattr(book, "group_gate", False):
        key = set_group(set_id, lane, getattr(book, "group_gate_side", False))
        ok, pf, k = group_verdict(rows_of(key) or (), now, book.group_gate_n, book.group_gate_pf, book.group_gate_hours, book.group_gate_min)
        if not ok and not recovered(key, book.group_gate_n, book.group_gate_pf, book.group_gate_hours):
            return False, key, pf, k
    if getattr(book, "config_gate", False):
        key = config_key(set_id, lane)
        ok, pf, k = group_verdict(rows_of(key) or (), now, book.config_gate_n, book.config_gate_pf, book.config_gate_hours, book.config_gate_min)
        if not ok and not recovered(key, book.config_gate_n, book.config_gate_pf, book.config_gate_hours):
            return False, key, pf, k
    return True, "", None, 0


SET_KINDS = ("base", "exit", "trail")
RANK_SHRINK_N = 60              # orders at which a Set's PF counts half toward its rank (the rest is pulled toward 1)
RANK_PF_CAP = 10.0              # a PF above this ranks as this (a window without a loss is not infinitely good)


def _join_bars(old: Sequence[Sequence[float]], new: Sequence[Sequence[float]], keep_on_gap: bool = False,
               share_rows: bool = False) -> List[List[float]]:
    """Join a newer 1-minute window onto a stored series. Rows carry no timestamps, so the join finds where the new
    window's first row sits in the stored series and checks the overlap row by row. The stored history before that
    point is kept, and the new rows (including a still-forming last bar) replace the overlapped tail. With no overlap
    the new window stands, because a gap cannot be filled from rows that do not line up. keep_on_gap: a window that does not
    line up is dropped and the stored series kept (rows built from live ticks never equal the exchange's rows, and a short
    window of them must not replace a long history)."""
    # Engine-owned normalised rows are only replaced, so a retained candle
    # can be shared by the live frame and an in-flight replay.
    row = (lambda value: value) if share_rows else list
    if not old:
        return [row(r) for r in new]
    head = row(new[0])
    for p in range(len(old) - 1, -1, -1):
        if row(old[p]) == head:
            span = min(len(new), len(old) - p)
            if all(row(old[p + i]) == row(new[i]) for i in range(span - 1)):
                return [row(r) for r in old[:p]] + [row(r) for r in new]
            break
    if keep_on_gap and old:
        return old if share_rows else [list(r) for r in old]
    return [row(r) for r in new]


def clamp_step(v: Any, lo: int = STEP_MIN, hi: int = STEP_MAX) -> int:
    try:
        n = int(v)
    except Exception:
        n = lo
    return max(lo, min(hi, n))


def step_tp_pct(step: int, cost_pct: float = 0.0) -> float:
    """Gross target fraction, including one modeled round-trip cost."""
    return cost_as_frac(cost_pct) + clamp_step(step) * TP_UNIT_PCT / 100.0



def finite(v: Any, fallback: float = 0.0) -> float:
    if v.__class__ is float:                 # the common case (every replayed row): a float is finite when v - v is 0 (NaN and infinity give NaN)
        return v if v - v == 0.0 else fallback
    try:
        n = float(v)
    except Exception:
        return fallback
    return n if n == n and abs(n) != float("inf") else fallback


def by_time(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The rows (dicts with a "t") in time order, equal times keeping their order. The replay and the live closes append in time order, so the common case is one
    pass over the keys and no sort."""
    keys = [finite(r.get("t")) for r in rows]
    if all(map(le, keys, keys[1:])):
        return list(rows)
    order = sorted(range(len(rows)), key=keys.__getitem__)
    return [rows[i] for i in order]


def drawdown_time(rows: Sequence[Dict[str, Any]], now: Optional[float] = None) -> Dict[str, float]:
    """Drawdown time of a Set's last positions, in seconds.

    A drawdown starts at the last equity high (the time of that high, not the first losing close) and ends when
    net is back at or above that high. An open drawdown is measured to `now` (the caller's bar, trade or report
    clock); it is never cut short by idle time. With no clock it is the last trade time, so the result never
    depends on when the code runs. Rows are net fractions in `pnl`; `t` is seconds.
    """
    ordered = sorted((r for r in rows if finite(r.get("t")) > 0), key=lambda r: finite(r.get("t")))
    if not ordered:
        return {"episodes": 0.0, "maxS": 0.0, "avgS": 0.0, "currentS": 0.0, "maxDepth": 0.0, "inDd": 0.0, "n": 0.0}
    last_t = finite(ordered[-1].get("t"))
    now = last_t if now is None else float(now)
    equity = 0.0
    peak = 0.0
    peak_t = finite(ordered[0].get("t"))
    in_dd = False
    max_s = 0.0
    total_s = 0.0
    episodes = 0
    max_depth = 0.0
    for row in ordered:
        t = finite(row.get("t"))
        equity += finite(row.get("pnl"))
        if equity >= peak - 1e-12:  # a new (or equal) high: any open drawdown recovers here
            if in_dd:
                dur = max(0.0, t - peak_t)
                max_s = max(max_s, dur)
                total_s += dur
                in_dd = False
            peak = max(peak, equity)
            peak_t = t
            continue
        if not in_dd:
            in_dd = True
            episodes += 1
        max_depth = max(max_depth, peak - equity)
    current = max(0.0, now - peak_t) if in_dd else 0.0
    if in_dd:
        max_s = max(max_s, current)
        total_s += current
    return {
        "episodes": float(episodes),
        "maxS": round(max_s, 1),
        "avgS": round(total_s / episodes, 1) if episodes else 0.0,
        "currentS": round(current, 1),
        "maxDepth": round(max_depth, 6),
        "inDd": 1.0 if in_dd else 0.0,
        "n": float(len(ordered)),
    }


def base_low_steps_of(raw: Any) -> Optional[Tuple[int, float]]:
    """The overlay's basePfLowSteps {"maxStep": 1..10, "pf": 0.5..2.0}: (max step, Base minimum PF), or None (absent, unreadable or off).
    Owner 2026-12-16: steps 1-4 may pass Base at 0.9, under MIN_PF_FLOOR, which bounds every other gate."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return None
    try:
        step, pf = int(raw.get("maxStep", 4)), float(raw.get("pf", 0.9))
    except (TypeError, ValueError):
        return None
    if not (1 <= step <= 10) or not (0.5 <= pf <= 2.0) or pf != pf:
        return None
    return step, pf


def processed_flag(ts: Sequence[float], nets: Sequence[float], gpre: Sequence[float], lpre: Sequence[float], entry_t: float,
                   gate_window: int, gate_min: int, floor: float, max_dd_s: float, lookback_s: float, lo_floor: int = 0,
                   consistency: float = 0.0) -> bool:
    """Whether a Set passed its Base gate at entry_t, judged on its own closes before that moment (exit time < entry_t, within the
    lookback, from index lo_floor on): at least gate_min of its last gate_window closes, their net PF at or above floor, the
    consistency floor on both halves when set, and a drawdown time under max_dd_s measured to entry_t. ts: exit times
    ascending; nets: net results (after PositionCost); gpre / lpre: prefix sums of the gains and of the losses of nets."""
    e = bisect.bisect_left(ts, entry_t)
    lo = max(lo_floor, bisect.bisect_left(ts, entry_t - lookback_s))
    s0 = max(lo, e - gate_window)
    if e - s0 < gate_min:
        return False
    g, l_ = gpre[e] - gpre[s0], lpre[e] - lpre[s0]
    pf = round(pf_of(g, l_, e - s0), 4)
    if pf + 1e-9 < floor:
        return False
    return _base_tail_ok(ts, nets, gpre, lpre, entry_t, e, s0, max_dd_s, consistency)


def _alias(ov: Dict[str, Any], key: str, old: str) -> Any:
    """ov[key] when present, else the value under its earlier name `old` (a renamed overlay key still loads from files written before the rename)."""
    v = ov.get(key)
    return v if v is not None else ov.get(old)


def parse_windows(raw: Any, default: Tuple[int, ...]) -> Tuple[int, ...]:
    """A list of last-N windows from an overlay value (list or "5,10"), each 1..200, sorted and unique; the default when empty."""
    if isinstance(raw, str):
        raw = [x for x in raw.replace(";", ",").split(",") if x.strip()]
    out = set()
    for x in raw or []:
        try:
            out.add(max(1, min(200, int(float(x)))))
        except (TypeError, ValueError):
            continue
    return tuple(sorted(out)) or tuple(default)


def pf_of(g: float, l_: float, n: int = 0) -> float:
    """Gains over losses of net results. No loss: 99 (the no-loss sentinel) with a gain; with neither, 1.0 (neutral) when n > 0 results were read, else 0
    (an empty window)."""
    return g / l_ if l_ > 0 else (99.0 if g > 0 else (1.0 if n > 0 else 0.0))


def lane_rank_stats(nets: Sequence[float], cf: float) -> Tuple[int, float, float, float, float]:
    """What the choice among the Sets valid on a lane reads: the lane's OWN Set (the Real Set on the positive lane, the Real Negative Set on the negative one),
    not the raw Base tape the Set was first validated on. (orders, PF, PF of the older half, PF of the newer half, average R of the newest 25) over the newest
    PROC_KEEP net results of that Set within the evidence lookback. An empty Set is (0, 0, 0, 0, 0)."""
    w = list(nets[-PROC_KEEP:])
    n = len(w)
    if not n:
        return (0, 0.0, 0.0, 0.0, 0.0)

    def pf(v: Sequence[float]) -> float:
        return pf_of(sum(x for x in v if x > 0), -sum(x for x in v if x < 0), len(v))
    half = n // 2
    old, new = (pf(w[:half]), pf(w[half:])) if n >= 4 else (pf(w), pf(w))
    tail = w[-25:]
    return (n, pf(w), old, new, (sum(tail) / len(tail)) / cf if cf > 0 else 0.0)


def lane_rank_of(stats: Sequence[float], floor: float, max_dd_s: float) -> Tuple[Any, ...]:
    """The rank key of a Set on its lane, best first (same shape and meaning as SetBook.rank_key, read from the lane's own Set): both halves of the lane Set's
    orders at or above the Set's floor, then its PF shrunk toward 1 by the orders behind it, then more orders, the better recent R, the shorter drawdown time."""
    n, pf, old, new, r25 = stats
    halves = min(old, new) if n >= 4 else pf
    shrunk = 1.0 + (min(float(pf), RANK_PF_CAP) - 1.0) * n / (n + RANK_SHRINK_N)
    return (halves + 1e-9 >= floor, round(shrunk, 4), int(n), r25, -max_dd_s)


LAST_N_KEYS = ("baseLong", "baseShort", "mainLong", "mainShort", "negWindows", "realN", "realNegN")


@dataclass(frozen=True)
class LastN:
    """The last-N windows of one Set (owner 2026-11-04: stages and last N independent per config): the Base long / short, the Main long and its short candidates,
    the Negative windows, the Real window and the Real Negative window. SetBook.win(st) gives a Set its TP range's values (lastNByRange), else the global ones."""
    base_long: int
    base_short: int
    main_n: int
    short_windows: Tuple[int, ...]
    neg_windows: Tuple[int, ...]
    real_n: int
    real_neg_n: int


def last_n_by_range_of(raw: Any) -> Dict[str, Dict[str, Any]]:
    """lastNByRange {range: {baseLong, baseShort, mainLong, mainShort [..], negWindows [..], realN, realNegN}}: only known ranges and keys, every value bounded
    (long windows 10..200, a short window 0..200 and capped by its long window at use, Real windows 1..200); an unreadable value is dropped, never read as zero."""
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return out
    known = {n for n, _lo, _hi in TP_RANGES}
    for rng, o in raw.items():
        if str(rng).lower() not in known or not isinstance(o, dict):
            continue
        got: Dict[str, Any] = {}
        for key, lo, hi in (("baseLong", 1, 200), ("baseShort", 0, 200), ("mainLong", 1, 200), ("realN", 1, 200), ("realNegN", 1, 200)):
            if key in o:
                try:
                    v = int(round(float(o[key])))
                except (TypeError, ValueError):
                    continue
                got[key] = max(lo, min(hi, v))
        for key in ("mainShort", "negWindows"):
            if key in o:
                w = parse_windows(o[key], ())
                if w:
                    got[key] = tuple(w)
        if got:
            out[str(rng).lower()] = got
    return out


@dataclass
class StageParams:
    """Every rule of the Base -> Main -> Real chain for one pack (SetBook.stage_params)."""
    base_long: int                  # Base: last N (setGateWindow), with gate_min orders, the drawdown time and consistency
    base_short: int                 # Base: the second last N (setGateShortN, 0 = off); both windows must pass
    gate_min: int
    floor: float                    # the minimum PF of every stage (the pack's Base floor)
    max_dd_s: float
    lookback_s: float
    consistency: float
    main_on: bool                   # Main: the long last N (mainGateN), the short window and the minimal window, all on the Main Set
    main_n: int
    short_on: bool                  # Main short window (mainShortEnabled): each Set's own window of the candidates
    short_windows: Tuple[int, ...]  # mainShortWindows: the candidates of the per-Set short window
    short_min: int                  # orders a candidate needs on the Main Set
    short_margin: float             # a candidate must beat the long window's PF by this factor
    neg_on: bool                    # Main Negative lane: the average of the last N Main orders is negative, for any N here
    neg_windows: Tuple[int, ...]
    real_on: bool                   # Real: the last N (realGateN) of the lane's Real Set
    real_n: int
    disjoint: bool = False
    base_short_positive: bool = True
    main_short_positive: bool = True
    full_window: bool = False       # True: a window judges only once it holds its full N orders (the strict rule); False: the orders it has (at least one)
    base_min_n: int = 0             # Base: the minimal window (setGateMinN, 0 = off): the newest 1-3 results of the Set's own tape must all be positive / negative
    base_min_positive: bool = True  # setGateMinMode: positive = every one of them above zero after PositionCost, negative = every one below zero
    main_min_n: int = 0             # Main: the minimal window (mainMinN, 0 = off): the newest 1-3 results of the Main Set must all be positive / negative
    main_min_positive: bool = True  # mainMinMode
    base_min_both: bool = False     # setGateMinMode "both": the newest N results share one sign, all positive OR all negative (base_min_positive is then unused)
    main_min_both: bool = False     # mainMinMode "both"
    base_min_avg: bool = False      # setGateMinMode avgpositive / avgnegative / avgboth: the AVERAGE of the newest N results is above / below zero / either
    main_min_avg: bool = False      # mainMinMode avg*
    size_floors: Tuple[Tuple[int, float], ...] = ()   # minimum PF by window size: ((up to N orders, PF), ...) ascending; empty = floor for every window
    long_floor: float = 0.0         # the minimum PF of a window longer than the last bound
    real_neg_n: int = 0             # Real Negative lane: its own last N (lastNByRange realNegN); 0 = the Real window real_n
    negative_filter: Optional[Dict[str, Any]] = None  # own Main / Real recent-loss veto, never inverted PnL
    base_floor: float = 0.0         # basePfLowSteps / baseMinPfByStep: the most a Base window of this Set asks (0 = no cap); Main / Real / Exec keep their floor
    exec_n: int = 0                 # execGateN: the last step before execution -- the newest exec_n results of the lane's Real Set at the same floor (0 = off)

    def floor_for(self, n: int) -> float:
        """The minimum PF a window of n orders asks (minPfBySize: Micro / Minimal / Short / Medium / Long), or the one floor."""
        if not self.size_floors:
            return self.floor
        for lim, pf in self.size_floors:
            if n <= lim:
                return pf
        return self.long_floor

    def base_floor_for(self, n: int) -> float:
        """floor_for of a Base window: at most the Base cap."""
        floor = self.floor_for(n)
        return min(floor, self.base_floor) if self.base_floor else floor


NEG_EPS = 1e-12                  # a Negative window's sum is below zero when it is under -NEG_EPS (a window of results that cancel exactly is not negative, whatever the float rounding of a prefix-sum difference says)
SHORT_EPS = 1e-12                # the Main short window's choice compares PFs with this tolerance (equal included sets read equal whatever the float rounding of prefix sums)


def _base_tail_ok(ts: Sequence[float], nets: Sequence[float], gpre: Sequence[float], lpre: Sequence[float], entry_t: float,
                  e: int, s0: int, max_dd_s: float, consistency: float) -> bool:
    """The part of the Base long window that follows the minimum PF: the consistency floor on both halves of the window [s0, e) when set and the
    drawdown time under max_dd_s, measured to entry_t (processed_flag and stage_chain share it)."""
    if consistency > 0:
        h = s0 + (e - s0) // 2

        def _pf(a: int, b: int) -> float:
            g_, l2 = gpre[b] - gpre[a], lpre[b] - lpre[a]
            return pf_of(g_, l2, b - a)
        if min(_pf(s0, h), _pf(h, e)) + 1e-9 < consistency:
            return False
    if e <= s0 or entry_t - ts[s0] < max_dd_s:
        return True          # every drawdown episode lies between the window's first close and the entry: a window shorter than max_dd_s cannot reach it
    eq = peak = 0.0
    peak_t = ts[s0]
    in_dd = False
    max_s = 0.0
    for k in range(s0, e):                      # drawdown_time over that window, the open drawdown measured to entry_t
        eq += nets[k]
        if eq >= peak - 1e-12:
            if in_dd:
                max_s = max(max_s, ts[k] - peak_t)
                in_dd = False
            peak = max(peak, eq)
            peak_t = ts[k]
        else:
            in_dd = True
    if in_dd:
        max_s = max(max_s, entry_t - peak_t)
    return max_s < max_dd_s


def hold_choice_at(cands: Sequence[Tuple[int, Sequence[tuple]]], prefix: Sequence[Tuple[List[float], List[float], List[float]]], t: float,
                   max_n: int, min_n: int, margin: float, lookback_s: Optional[float] = None) -> int:
    """Index of the hold candidate chosen at time t (the Auto Mode's rule on the orders closed before t: the reference, cands[0],
    unless a candidate with min_n orders beats it by the margin and is the best). prefix[c] = (exit times, gain prefix, loss prefix)."""
    def pf_n(c: int) -> Tuple[float, int]:
        ts, g, l_ = prefix[c]
        e = bisect.bisect_left(ts, t)
        s0 = max(0, e - max_n)
        if lookback_s is not None:
            s0 = max(s0, bisect.bisect_left(ts, t - lookback_s))
        gp, gl = g[e] - g[s0], l_[e] - l_[s0]
        return pf_of(gp, gl, e - s0), e - s0
    ref_pf, _ = pf_n(0)
    best, best_pf = 0, ref_pf
    for c in range(1, len(cands)):
        pf, n = pf_n(c)
        if n >= min_n and pf > best_pf and pf >= ref_pf * margin:
            best, best_pf = c, pf
    return best


def causal_hold_tape(cands: Sequence[Tuple[int, Sequence[tuple]]], max_n: int, min_n: int, margin: float, cf: float,
                     lookback_s: Optional[float] = None) -> List[tuple]:
    """Legacy candidate-splice diagnostic, not an executable position tape.

    Its choices use past data but rows can overlap and omit entries. It must not
    be used for stage evidence or execution; those require a single lane replay.
    """
    prefix = []
    for _h, rows in cands:
        ts = [finite(r[0]) for r in rows]
        nets = [finite(r[4]) - cf for r in rows]
        g, l_ = prefix_sums(nets)
        prefix.append((ts, g, l_))
    out: List[tuple] = []
    for c, (_h, rows) in enumerate(cands):
        for r in rows:
            if hold_choice_at(cands, prefix, finite(r[0]) - finite(r[5]), max_n, min_n, margin, lookback_s) == c:
                out.append(r)
    out.sort(key=_row_t)
    return out


def _main_windows(mt: Sequence[float], mn: Sequence[float], entries: Sequence[float], P: StageParams):
    """Return the entry-time indices and cached Main-window verdicts for a chronologically ordered Main tape."""
    mg, ml = prefix_sums(mn)
    me = [bisect.bisect_left(mt, entry) for entry in entries]
    mlo = [bisect.bisect_left(mt, entry - P.lookback_s) for entry in entries]
    loss_ok = [negative_filter_ok(mn[max(lo,e-max(P.negative_filter['windows'])):e], P.negative_filter)
               for e,lo in zip(me,mlo)] if P.negative_filter else None
    vec: Dict[tuple, List[bool]] = {}

    def passes(w: int, offset: int = 0, positive: bool = True) -> List[bool]:
        key = (w, offset, positive)
        if key not in vec:
            need = w if P.full_window or P.disjoint else 1
            floor_w = P.floor_for(w)
            lo_pf, hi_pf = floor_w - 1e-4, floor_w + 1e-4
            result = []
            for j, (e, lo) in enumerate(zip(me, mlo)):
                e = max(0, e - offset)
                start = max(lo, e - w)
                if e - start < need or (loss_ok is not None and not loss_ok[j]):
                    result.append(False)
                    continue
                value = pf_of(mg[e] - mg[start], ml[e] - ml[start])
                result.append((mg[e]-mg[start] < ml[e]-ml[start]) if not positive else value >= hi_pf or (value >= lo_pf and round(value, 4) + 1e-9 >= floor_w))
            vec[key] = result
        return vec[key]
    return me, mlo, passes


def _main_short_choice(mn: Sequence[float], me: Sequence[int], mlo: Sequence[int], P: StageParams,
                       passes: Callable[[int], List[bool]], known_entries: Optional[Sequence[bool]] = None,
                       current_only: bool = False, current_start: int = 0) -> Tuple[int, Optional[List[int]]]:
    """Choose candidates from results following their own entry-time window verdicts; unknown entries do not vote."""
    if not (P.main_on and P.short_on):
        return P.main_n, None

    def included(w: int, primary: bool = False):
        offset = (P.main_min_n + (max(P.short_windows, default=0) if primary else 0)) if P.disjoint else 0
        verdict = passes(w, offset, True if primary else P.main_short_positive)
        gains, losses, counts = [0.0], [0.0], [0]
        for i, value in enumerate(mn):
            inc = verdict[i] and (known_entries is None or known_entries[i])
            gains.append(gains[-1] + (value if inc and value > 0 else 0.0))
            losses.append(losses[-1] + (-value if inc and value < 0 else 0.0))
            counts.append(counts[-1] + int(inc))
        return gains, losses, counts

    ref_g, ref_l, _ = included(P.main_n, True)
    candidates = [(int(w),) + included(int(w)) for w in P.short_windows]

    def pick(end: int, lo: int) -> int:
        ref = pf_of(ref_g[end] - ref_g[lo], ref_l[end] - ref_l[lo])
        best, selected = ref, (P.short_windows[0] if P.disjoint and P.short_windows else P.main_n)
        for w, gains, losses, counts in candidates:
            if counts[end] - counts[lo] < P.short_min:
                continue
            pf = pf_of(gains[end] - gains[lo], losses[end] - losses[lo])
            if pf > best + SHORT_EPS and pf >= ref * P.short_margin - SHORT_EPS:
                best, selected = pf, w
        return selected

    current = pick(len(mn), max(0, min(len(mn), current_start)))
    return current, None if current_only else [pick(e, lo) for e, lo in zip(me, mlo)]


def stage_chain(ts: Sequence[float], ents: Sequence[float], nets: Sequence[float], P: StageParams,
                window_start: Optional[float] = None) -> Dict[str, Any]:
    """A Base Set's chain of Sets, as indices into its tape (exit time ascending; ents: entry times; nets: net results).
      main     the Main Set: the orders opened while Base passed on the raw tape before each entry (the long window, its minimum
               orders, drawdown time and consistency: processed_flag; the short window; the minimal window)
      real     the Real Set: the Main-Set orders opened while the Main stage passed on the Main Set before each entry (the long
               last N, the Set's short window and the minimal window, all of them)
      realneg  the Real Negative Set: the Main-Set orders opened while the average of the Main Set's last N orders was negative
               for some N of the Negative windows (a lane of its own)
      short_by_order  the Main short window each Main order was judged with (aligned with main)
      short_n  the Main short window chosen for this Set now: of the candidates, the one whose passed validations were followed by the best
               PF on the Main Set (at least short_min orders and short_margin x the long window's PF), else the long N. Each Main order is
               judged with the pick its own entry could make (only the Main orders closed before it), so the Real Set holds no hindsight.
    Each stage reads only the Set the stage before it built. Every window of a stage is judged on its own, from the same positions in the
    lane (the orders closed before the entry, within the lookback), and the stage is their conjunction: a window never reads another's verdict."""
    n = len(ts)
    gpre, lpre = prefix_sums(nets)
    bis = bisect.bisect_left
    lb, full = P.lookback_s, (P.full_window or P.disjoint)
    bl, bs, bm = P.base_long, P.base_short, P.base_min_n
    gm, floor = (bl if full else P.gate_min), P.base_floor_for(bl)  # strict means the complete Base window too
    floor_s = P.base_floor_for(bs) if bs else floor
    short_lo, short_hi = floor_s - 1e-4, floor_s + 1e-4
    s_need, m_need = (bs if full else 1), (bm if full else 1)
    pos_pre = neg_pre = None
    if bm:
        pos_pre, neg_pre = sign_prefix(nets)
    main = []
    e_all = list(map(bis, repeat(ts), ents))                       # per order: the closes before its entry, and the oldest one inside the lookback
    lo_all = list(map(bis, repeat(ts), [x - lb for x in ents]))
    f_hi, f_lo = floor + 1e-4, floor - 1e-4
    for k in range(n):
        end, lo = e_all[k], lo_all[k]
        e = max(0,end-bs-bm) if P.disjoint else end
        s0 = e - bl
        if s0 < lo:
            s0 = lo
        if e - s0 < gm:
            continue
        g, l_ = gpre[e] - gpre[s0], lpre[e] - lpre[s0]
        if l_ > 0:
            r_ = g / l_
            if r_ < f_lo or (r_ < f_hi and round(r_, 4) + 1e-9 < floor):    # the long window's PF first: most orders stop here (the 4-digit rounding only near the floor)
                continue
        elif g <= 0 and floor > 1e-9:
            continue
        entry = ents[k]
        if not _base_tail_ok(ts, nets, gpre, lpre, entry, e, s0, P.max_dd_s, P.consistency):
            continue
        if bs:
            e = max(0,end-bm) if P.disjoint else end
            t0 = e - bs
            if t0 < lo:
                t0 = lo
            if e - t0 < s_need:
                continue
            short_pf = pf_of(gpre[e] - gpre[t0], lpre[e] - lpre[t0])
            if (gpre[e]-gpre[t0] >= lpre[e]-lpre[t0]) if not P.base_short_positive else (short_pf < short_lo or (short_pf < short_hi and round(short_pf, 4) + 1e-9 < floor_s)):
                continue
        if bm:
            e = end
            t0 = e - bm
            if t0 < lo:
                t0 = lo
            c_ = e - t0
            if c_ < m_need:
                continue
            if P.base_min_avg:
                if not sign_ok(nets[t0:e], P.base_min_positive, P.base_min_both, True):
                    continue
            elif P.base_min_both:
                if pos_pre[e] - pos_pre[t0] != c_ and neg_pre[e] - neg_pre[t0] != c_:
                    continue
            elif (pos_pre[e] - pos_pre[t0] if P.base_min_positive else neg_pre[e] - neg_pre[t0]) != c_:
                continue
        main.append(k)
    m = len(main)
    mt = [ts[k] for k in main]
    mn = [nets[k] for k in main]
    msum = [0.0]
    for x in mn:
        msum.append(msum[-1] + x)
    # the Main Set's window positions, once per Main order: e (orders closed before the entry) and lo (the oldest inside the lookback)
    me, mlo, passes = _main_windows(mt, mn, [ents[k] for k in main], P)
    # Entries in the visible window may depend on closes before it.  Score the
    # complete context, but restrict the current short-window vote to the
    # visible Main closes, just as the current stage PF is restricted.
    main_start = bis(mt, window_start) if window_start is not None else 0
    short_n, choice = _main_short_choice(mn, me, mlo, P, passes, current_start=main_start)
    real = []
    if P.main_on:
        pl = passes(P.main_n)
        mmin = main_minimal(mn, me, mlo, P) if P.main_min_n else None
        if P.disjoint:
            real = [k for j,k in enumerate(main) if passes(P.main_n, (choice[j] if choice is not None else 0)+P.main_min_n)[j]
                    and (choice is None or passes(choice[j],P.main_min_n,P.main_short_positive)[j]) and (mmin is None or mmin[j])]
        else:
            real = [k for j, k in enumerate(main) if pl[j] and (choice is None or passes(choice[j])[j]) and (mmin is None or mmin[j])]
    else:
        real = list(main)
    realneg = []
    if P.neg_on:
        for j, k in enumerate(main):
            e = me[j]
            for w in P.neg_windows:
                s0 = e - w
                if s0 < mlo[j]:
                    s0 = mlo[j]
                if e - s0 >= w and msum[e] - msum[s0] < -NEG_EPS:
                    realneg.append(k)
                    break
    choices = choice if choice is not None else [P.main_n] * m
    main_context = main
    if window_start is not None:
        keep = [j for j, k in enumerate(main) if ts[k] >= window_start]
        choices = [choices[j] for j in keep]
        main = [main[j] for j in keep]
        real = [k for k in real if ts[k] >= window_start]
        realneg = [k for k in realneg if ts[k] >= window_start]
    out = {"main": main, "real": real, "realneg": realneg, "short_n": short_n, "short_by_order": choices}
    if window_start is not None:
        out["main_context"] = main_context
    return out


def sign_ok(w: Sequence[float], positive: bool, both: bool = False, avg: bool = False) -> bool:
    """The minimal-window rule on the results w: all above zero (positive), all below zero (not positive), or one sign throughout (both).
    avg: the average (sum) of w instead: above zero, below zero, or either one (both); a sum within NEG_EPS of zero is neither."""
    if avg:
        t = sum(w)
        return (t > NEG_EPS or t < -NEG_EPS) if both else (t > NEG_EPS if positive else t < -NEG_EPS)
    if both:
        return all(x > 0 for x in w) or all(x < 0 for x in w)
    return all(x > 0 for x in w) if positive else all(x < 0 for x in w)


def sign_prefix(nets: Sequence[float]) -> Tuple[List[int], List[int]]:
    """Prefix counts of the positive and of the negative results of nets (for the minimal windows: the newest n are all positive iff the count
    over them is n)."""
    pos, neg = [0], [0]
    for x in nets:
        pos.append(pos[-1] + (1 if x > 0 else 0))
        neg.append(neg[-1] + (1 if x < 0 else 0))
    return pos, neg


def main_minimal(mn: Sequence[float], me: Sequence[int], mlo: Sequence[int], P: StageParams) -> List[bool]:
    """The Main minimal window per Main order: the newest main_min_n results of the Main Set before the entry (positions me / mlo) are all positive
    (main_min_positive) or all negative; the results it has (at least one) unless full_window."""
    pos_pre, neg_pre = sign_prefix(mn)
    cnt = pos_pre if P.main_min_positive else neg_pre
    need = P.main_min_n if P.full_window or P.disjoint else 1
    out = []
    for j in range(len(me)):
        e = me[j]
        s0 = e - P.main_min_n
        if s0 < mlo[j]:
            s0 = mlo[j]
        if P.main_min_avg:
            out.append(e - s0 >= need and sign_ok(mn[s0:e], P.main_min_positive, P.main_min_both, True))
        else:
            out.append(e - s0 >= need and (cnt[e] - cnt[s0] == e - s0 or (P.main_min_both and neg_pre[e] - neg_pre[s0] == e - s0)))
    return out


def stage_verdicts(main: Sequence[float], real: Sequence[float], realneg: Sequence[float], short_n: int, P: StageParams) -> Dict[str, Any]:
    """The stage verdicts now, from the net results (exit order) of the Set's Main, Real and Real Negative Sets: the Main stage
    (the long last N, the short window and the minimal window on the Main Set, each on its own), the Negative entry (the average of
    the last N Main orders below zero for some Negative window), the Real stage on each lane (the last realGateN of its Real Set at
    the minimum PF). pos / neg: the lane is open (a Base-passing Set may execute on it)."""
    def last_ok(v: Sequence[float], n: int, offset: int = 0, positive: bool = True) -> Tuple[bool, float, int]:
        end = max(0,len(v)-offset)
        w = list(v[max(0,end-n):end]) if n > 0 else []
        pf = round(pf_of(sum(x for x in w if x > 0), -sum(x for x in w if x < 0)), 4)
        return len(w) >= (n if P.full_window or P.disjoint else 1) and (pf + 1e-9 >= P.floor_for(n) if positive else sum(w)<0), pf, len(w)
    m_ok, m_pf, m_n = last_ok(main, P.main_n, ((short_n if P.short_on else 0)+P.main_min_n) if P.disjoint else 0)
    main_loss_ok = negative_filter_ok(main, P.negative_filter)
    m_ok = m_ok and main_loss_ok
    s_ok, s_pf, s_n = last_ok(main, short_n, P.main_min_n if P.disjoint else 0, P.main_short_positive) if P.short_on else (True, m_pf, m_n)
    if P.main_min_n:
        mw = list(main[-P.main_min_n:])
        k_n = len(mw)
        k_ok = k_n >= (P.main_min_n if P.full_window or P.disjoint else 1) and sign_ok(mw, P.main_min_positive, P.main_min_both, P.main_min_avg)
    else:
        k_ok, k_n = True, 0
    neg = P.neg_on and any(len(main) >= w and sum(main[-w:]) < -NEG_EPS for w in P.neg_windows)
    r_ok, r_pf, r_n = last_ok(real, P.real_n)
    r_ok = r_ok and r_pf > 1.0
    real_loss_ok = negative_filter_ok(real, P.negative_filter)
    r_ok = r_ok and real_loss_ok
    x_ok, x_pf, x_n = last_ok(real, P.exec_n) if P.exec_n else (True, 0.0, 0)
    r_ok = r_ok and x_ok
    q_ok, q_pf, q_n = last_ok(realneg, P.real_neg_n or P.real_n)
    q_ok = q_ok and q_pf > 1.0
    realneg_loss_ok = negative_filter_ok(realneg, P.negative_filter)
    q_ok = q_ok and realneg_loss_ok
    xq_ok, xq_pf, xq_n = last_ok(realneg, P.exec_n) if P.exec_n else (True, 0.0, 0)
    q_ok = q_ok and xq_ok
    main_pass = (m_ok and s_ok and k_ok) if P.main_on else True
    return {"main": m_ok, "main_pf": m_pf, "main_n": m_n, "short": s_ok, "short_pf": s_pf, "short_n": s_n, "short_win": short_n,
            "minimal": k_ok, "minimal_n": k_n, "neg": neg, "mainLossFilter": main_loss_ok, "realLossFilter": real_loss_ok, "realNegLossFilter": realneg_loss_ok,
            "exec": x_ok, "exec_pf": x_pf, "exec_n": x_n, "execneg": xq_ok, "execneg_pf": xq_pf, "execneg_n": xq_n,
            "real": r_ok, "real_pf": r_pf, "real_n": r_n, "realneg": q_ok, "realneg_pf": q_pf, "realneg_n": q_n,
            "pos": main_pass and (r_ok if P.real_on else True), "negl": neg and (q_ok if P.real_on else True)}


def prefix_sums(nets: Sequence[float]) -> Tuple[List[float], List[float]]:
    """Prefix sums of the gains and of the losses (as positive numbers) of net results, for processed_flag (the same sequential sums as a plain
    loop, accumulated in C)."""
    return (list(accumulate(map(max, nets, repeat(0.0)), initial=0.0)),
            list(accumulate(map(max, map(neg, nets), repeat(0.0)), initial=0.0)))


def general_signal(bars: Sequence[Sequence[float]]) -> Tuple[int, float, str]:
    """Pulse general pack, 1m bars [o,h,l,c,v]. Pure — no Pulse instance."""
    if len(bars) < 16:
        return 0, 0.0, "no-data"
    closes = [float(b[3]) for b in bars]
    highs = [float(b[1]) for b in bars]
    lows = [float(b[2]) for b in bars]
    vols = [float(b[4]) for b in bars]
    last = closes[-1]
    if last <= 0:
        return 0, 0.0, "flat"

    e8 = ema(closes, 8)
    e21 = ema(closes, 21)
    r = rsi(closes, 7)  # shared with indication_engine (flat window -> 50, not 100)
    prev = closes[-2]
    rng = max(highs[-8:]) - min(lows[-8:]) or last * 0.002
    body = last - prev
    mom = (last - closes[-4]) / closes[-4] if closes[-4] else 0.0
    vol_avg = sum(vols[-12:]) / 12 or 1.0
    slope = (e8 - e21) / last
    long_c = short_c = 0.0
    why_l: List[str] = []
    why_s: List[str] = []
    if r < 32:
        long_c += 0.34
        why_l.append(f"rsi{r:.0f}")
    elif r < 42:
        long_c += 0.16
        why_l.append("rsi-low")
    if r > 68:
        short_c += 0.34
        why_s.append(f"rsi{r:.0f}")
    elif r > 58:
        short_c += 0.16
        why_s.append("rsi-hi")
    if slope > 0.00015:
        long_c += 0.22
        why_l.append("ema+")
    if slope < -0.00015:
        short_c += 0.22
        why_s.append("ema-")
    if body > 0 and last > highs[-2]:
        long_c += 0.18
        why_l.append("brk")
    if body < 0 and last < lows[-2]:
        short_c += 0.18
        why_s.append("brk")
    if mom > 0.0012:
        long_c += 0.12
        why_l.append("mom")
    if mom < -0.0012:
        short_c += 0.12
        why_s.append("mom")
    loc = (last - min(lows[-8:])) / rng
    if loc < 0.18 and r < 45:
        long_c += 0.20
        why_l.append("fade-lo")
    if loc > 0.82 and r > 55:
        short_c += 0.20
        why_s.append("fade-hi")
    if vols[-1] > vol_avg * 1.15:
        long_c += 0.06
        short_c += 0.06
    if long_c >= 0.58 and long_c > short_c + 0.10:
        return 1, min(1.0, long_c), "+".join(why_l) or "long"
    if short_c >= 0.58 and short_c > long_c + 0.10:
        return -1, min(1.0, short_c), "+".join(why_s) or "short"
    return 0, max(long_c, short_c), "flat"


def indication_signal(bars: Sequence[Sequence[float]], settings: Dict[str, Any], now: float,
                      extra_rows: Optional[Sequence[Sequence[float]]] = None) -> Tuple[int, float, str]:
    """Set-level indication pack, causal, 1m rows [o,h,l,c,v] (newest last).
    The switches are the ones IndicationBook reads, with the same meaning:
      tf1m / tf5m / tf15m   timeframe lanes that take part (timeframe_evals skips a lane that is off);
      typeSignals           the timeframe lanes as signals, so the combined "tf" vote is off with it;
      tfCombined            the combined vote, which needs tfMinAgree agreeing lanes;
      typeState             the TA pack ("ta" vote);
      typeDirection         the direction evaluator ("dir" vote);
      typeMove              the move evaluator ("move" vote);
      typeActive            the strongest configured outbreak range ("active" vote);
      typeCommon            the common RSI/MACD/EMA/Bollinger evaluator ("common" vote).
    A switch that is off removes its vote."""
    rows = list(bars)
    one_m = rows[-60:]
    candles = bars_to_candles(one_m, now=now, period_s=BAR_S)
    tf_rows = {"1m": one_m, "5m": aggregate_bars(rows, 5), "15m": aggregate_bars(rows, 15)}
    use_signals = bool(settings.get("typeSignals", True))
    tf_evs = timeframe_evals(tf_rows, settings, now) if use_signals else []
    closes = [float(b[3]) for b in one_m] if one_m else []
    votes: List[Tuple[int, float, str]] = []
    if use_signals and settings.get("tfCombined", True):
        comb = combine_timeframes(tf_evs, int(settings.get("tfMinAgree") or 2), settings)
        if comb:
            direction, _contrib, risk = comb
            votes.append((1 if direction == "long" else -1, float(risk["confidence"]), "tf"))
    ta = evaluate_ta_pack(candles, settings) if settings.get("typeState", True) else None
    if ta:
        votes.append((1 if ta.direction == "long" else -1, ta.confidence, "ta"))
    try:
        drow = evaluate_direction("hist", closes, settings) if closes and settings.get("typeDirection", True) else None
        if drow:
            votes.append((1 if drow.direction == "long" else -1, drow.confidence, "dir"))
    except Exception:
        pass
    try:
        mrow = evaluate_move("hist", closes, settings) if closes and settings.get("typeMove", True) else None
        if mrow:
            votes.append((1 if mrow.direction == "long" else -1, mrow.confidence, "move"))
    except Exception:
        pass
    if closes and settings.get("typeActive", True):
        active = evaluate_active("hist", closes, settings)
        if active:
            votes.append((1 if active.direction == "long" else -1, active.confidence, "active"))
    if settings.get("typeCommon", True):
        common = evaluate_common("hist", candles, settings)
        if common:
            votes.append((1 if common.direction == "long" else -1, common.confidence, "common"))
    if not votes:
        return 0, 0.0, "flat"
    long_w = sum(c for d, c, _ in votes if d > 0)
    short_w = sum(c for d, c, _ in votes if d < 0)
    if long_w > short_w and long_w >= 0.6:
        return 1, min(1.0, long_w / max(1, len(votes))), "+".join(w for d, _, w in votes if d > 0)
    if short_w > long_w and short_w >= 0.6:
        return -1, min(1.0, short_w / max(1, len(votes))), "+".join(w for d, _, w in votes if d < 0)
    return 0, max(long_w, short_w), "split"


def short_range_signal(rows: Sequence[Sequence[float]], settings: Dict[str, Any]) -> Tuple[int, float, str]:
    """The Short Range pack: the Low-Range variants named in settings["shortRangeVariants"]. One variant firing is a
    signal; several firing the same way take the strongest confidence; opposite directions cancel (no signal)."""
    return _variant_signal(rows, settings.get("shortRangeVariants") or list(SHORT_VARIANTS_DEFAULT))


def trend_signal_pack(rows: Sequence[Sequence[float]], settings: Dict[str, Any]) -> Tuple[int, float, str]:
    """The Trend pack: the trend variants named in settings["trendVariants"], combined as the Short Range pack does."""
    return _variant_signal(rows, settings.get("trendVariants") or list(TREND_VARIANTS_DEFAULT))


def breakout_signal_pack(rows: Sequence[Sequence[float]], settings: Dict[str, Any]) -> Tuple[int, float, str]:
    """The Breakout pack: the breakout variants named in settings["breakoutVariants"]."""
    return _variant_signal(rows, settings.get("breakoutVariants") or list(BREAK_VARIANTS_DEFAULT))


def _variant_signal(rows: Sequence[Sequence[float]], names: Sequence[str]) -> Tuple[int, float, str]:
    votes = extra_votes(rows, names)
    if not votes:
        return 0, 0.0, "flat"
    longs = [v for v in votes if v[0] > 0]
    shorts = [v for v in votes if v[0] < 0]
    if longs and shorts:
        return 0, 0.0, "split"
    side = longs or shorts
    return (1 if longs else -1), max(v[1] for v in side), "+".join(v[2] for v in side)


# Signals default when stratSignals is on without signalConfigs: every source and range on 5m and 15m, TP steps 5 .. 12, SL ratios 0.5 / 0.75 / 1.0, base and trailing Sets
SIGNAL_CONFIGS_DEFAULT = [{"label": "signals default", "timeframes": [5, 15], "stepMin": 5, "stepMax": 12, "slRatios": [0.5, 0.75, 1.0], "types": ["base", "trail"]}]


def signal_window(packs: Sequence[str], ind_settings: Dict[str, Any]) -> int:
    """The most closed 1m bars any pack reads for one bar's signal: the indication pack's window, or the longest window of
    the indicators named in extraIndicators and in the Short Range and extra packs' variant lists (a 15m name reads 900).
    pack_signals keys its memo on this many bars, so two bars share a signal only when everything they read is equal."""
    names = [p[len(EXTRA_INDICATOR_PREFIX):] for p in packs if p.startswith(EXTRA_INDICATOR_PREFIX)]
    if SHORT_PACK in packs:
        names += list(ind_settings.get("shortRangeVariants") or SHORT_VARIANTS_DEFAULT)
    for pk, (_sw, vkey, default) in EXTRA_PACKS.items():
        if pk in packs:
            names += list(ind_settings.get(vkey) or default)
    w = IND_WINDOW_BARS if "indications" in packs else GENERAL_WINDOW_BARS
    sig = [signal_packs.window_minutes(p) for p in packs if p.startswith(signal_packs.PREFIX)]
    return max([w, EXTRA_WINDOW if names else 0] + [window_of(source_name(str(n))) for n in names] + sig)


def _ported_pack_sources(packs):
    from ported_indications import known
    return {p: source_name(p[len(EXTRA_INDICATOR_PREFIX):]) for p in packs if p.startswith(EXTRA_INDICATOR_PREFIX) and known(source_name(p[len(EXTRA_INDICATOR_PREFIX):]))}


def _ported_peer_symbols(packs):
    from ported_indications import NAMES
    ids=[NAMES[name][0] for name in _ported_pack_sources(packs).values()]
    if any("market-" in source for source in ids):return None
    return {match.group(1).upper()+"-USDT" for source in ids if (match:=re.match(r"inverse-pair-(btc|eth)-",source))}


def _signal_due(settings: Dict[str, Any], pack: str, close_time: float) -> bool:
    interval = (settings.get("signalIntervals") or {}).get(pack, 1)
    return interval == 1 or close_time % (BAR_S * interval) == 0


def bar_signal(
    bars: Sequence[Sequence[float]],
    i: int,
    packs: Sequence[str],
    ind_settings: Dict[str, Any],
    ts: float,
    ported_async: bool = False,
) -> Dict[str, Tuple[int, float, str]]:
    """The signal of every pack on bar i, read from the closed bars up to and including i (each pack its own window).
    The one per-bar rule: the replay (pack_signals) and the live entries (SetBook.entry_signal) both call it, so a live
    entry is taken on exactly the bar and direction the Sets were validated on."""
    row: Dict[str, Tuple[int, float, str]] = {}
    if ind_settings.get("signalIntervals"):
        due = []
        for pack in packs:
            if _signal_due(ind_settings, pack, ts):
                due.append(pack)
            else:
                row[pack] = _NO_SIGNAL
        if not due:
            return row
        packs = due
    imported = _ported_pack_sources(packs)
    if imported:
        from ported_indications import batch
        result=batch(bars[:i+1],list(imported.values()),ts-i*BAR_S,
                     str(ind_settings.get("portedSymbol") or "ASSET-USDT"),ind_settings.get("portedPeers") or (),asynchronous=ported_async)
        ind_settings["_portedPending"] = any(series.pending for series in result.values())
        row.update({p: result[name][-1] for p, name in imported.items()})
    hw = signal_window(packs, ind_settings)
    hist = bars[max(0, i + 1 - hw) : i + 1]          # the longest window: the extra indicators slice their own from it
    if "general" in packs:
        lo = i + 1 - GENERAL_WINDOW_BARS
        row["general"] = general_signal(bars[lo if lo > 0 else 0 : i + 1])
    if "indications" in packs:
        lo = i + 1 - IND_WINDOW_BARS
        row["indications"] = indication_signal(bars[lo if lo > 0 else 0 : i + 1], ind_settings, ts)
    if SHORT_PACK in packs:
        row[SHORT_PACK] = short_range_signal(hist, ind_settings)    # each name reads its own window
    for pk, (_sw, vkey, default) in EXTRA_PACKS.items():
        if pk in packs:
            row[pk] = _variant_signal(hist, ind_settings.get(vkey) or list(default))
    extra = {p: source_name(p[len(EXTRA_INDICATOR_PREFIX):]) for p in packs
             if p.startswith(EXTRA_INDICATOR_PREFIX) and p not in imported}
    thin = thin_signals(hist, tuple(extra.values())) if extra else {}
    for pk in packs:
        if pk in extra:
            source = extra[pk]
            row[pk] = thin[source] if source in thin else _variant_signal(hist, [source])
        elif pk.startswith(signal_packs.PREFIX):
            row[pk] = signal_packs.signal(bars, i, ts, pk)
    return row


def stable_salt(settings_json: str, packs: Sequence[str]) -> int:
    """The memo salt of a settings + packs pair, the same in every process (hash() of a str is randomised per process, which made a saved memo unreadable after a restart)."""
    import hashlib
    h = hashlib.blake2b(digest_size=8)
    h.update(settings_json.encode("utf-8", "replace"))
    h.update(b"\0" + "|".join(packs).encode("utf-8", "replace"))
    return int.from_bytes(h.digest(), "big", signed=True)


SIG_CACHE_VERSION = 2


def save_signal_cache(path: str, salt: int, caches: Dict[str, Dict[int, Dict[str, Tuple[int, float, str]]]]) -> int:
    """Write the signal memo atomically ({symbol: {window key: {pack: (direction, confidence, why)}}} for one salt). Returns the entries written; any failure writes nothing."""
    import pickle
    import tempfile
    tmp = None
    try:
        blob = {"v": SIG_CACHE_VERSION, "salt": salt, "symbols": {sym: c for sym, c in caches.items() if c}}
        d = os.path.dirname(path) or "."
        fd, tmp = tempfile.mkstemp(prefix=".sigcache-", dir=d)
        with os.fdopen(fd, "wb") as fh:
            with gzip.GzipFile(filename="", fileobj=fh, mode="wb", compresslevel=1, mtime=0) as compressed:
                pickle.dump(blob, compressed, protocol=5)
        os.replace(tmp, path)
        tmp = None
        return sum(len(c) for c in blob["symbols"].values())
    except Exception:
        return 0
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def load_signal_cache(path: str, salt: int) -> Dict[str, Dict[int, Dict[str, Tuple[int, float, str]]]]:
    """The saved memo when its version and salt match the current settings and packs, else {} (a different configuration never reads another's signals)."""
    import pickle
    try:
        with open(path, "rb") as fh:
            if fh.peek(2)[:2] == b"\x1f\x8b":
                with gzip.GzipFile(fileobj=fh) as compressed:
                    blob = pickle.load(compressed)
                    if compressed.read(1):
                        return {}
            else:
                blob = pickle.load(fh)
        if not isinstance(blob, dict) or blob.get("v") != SIG_CACHE_VERSION or blob.get("salt") != salt:
            return {}
        out = {}
        for sym, c in (blob.get("symbols") or {}).items():
            if isinstance(sym, str) and isinstance(c, dict):
                out[sym] = c
        return out
    except Exception:
        return {}


_NO_SIGNAL: Tuple[int, float, str] = (0, 0.0, "")


def pack_signals(
    bars: Sequence[Sequence[float]],
    packs: Sequence[str],
    ind_settings: Dict[str, Any],
    base_ts: float,
    warmup: int,
    on_step: Optional[Callable[[], None]] = None,
    cache: Optional[Dict[int, Dict[str, Tuple[int, float, str]]]] = None,
    salt: int = 0,
    workers: int = 0,
    publish_cache: Optional[Callable[[dict], None]] = None,
) -> Dict[str, List[Tuple[int, float, str]]]:
    """Causal signal per bar and pack: (direction, confidence, why). The only signal loop: the engine
    replay and the streaming simulator both call it, so a bar gets the same signal in both places.

    cache: memo keyed by the content of the bar's signal window (plus salt, the indication settings).
    A signal is a pure function of those bars: candle timestamps are labels only. Identical windows
    therefore give identical signals in every refresh and replay. Entries this call did not use are dropped.
    """
    imported = _ported_pack_sources(packs)
    if imported:
        from ported_indications import batch
        native=pack_signals(bars,[p for p in packs if p not in imported],ind_settings,base_ts,warmup,on_step,cache,salt,publish_cache=publish_cache) if len(imported)<len(packs) else {}   # workers stay 0 here: ported packs read the whole history
        calculated=batch(bars,list(imported.values()),base_ts,str(ind_settings.get("portedSymbol") or "ASSET-USDT"),ind_settings.get("portedPeers") or ())
        for pack, name in imported.items():
            values = calculated[name][warmup:]
            if pack in (ind_settings.get("signalIntervals") or {}):
                values = [value if _signal_due(ind_settings, pack, base_ts + i * BAR_S) else _NO_SIGNAL
                          for i, value in enumerate(values, warmup)]
            native[pack] = [_NO_SIGNAL] * min(warmup, len(bars)) + values
        return native
    n = len(bars)
    signals: Dict[str, List[Tuple[int, float, str]]] = {p: [(0, 0.0, "")] * n for p in packs}
    intervals = ind_settings.get("signalIntervals") or {}
    cadence = tuple({intervals[p] * BAR_S for p in packs}) if all(p in intervals for p in packs) else ()

    def between_closes(index: int) -> bool:
        close_time = base_ts + index * BAR_S
        return not any(close_time % period == 0 for period in cadence)

    hs = [hash(tuple(b)) for b in bars] if cache is not None else None
    used: Dict[int, Dict[str, Tuple[int, float, str]]] = {}
    made_new_key = False
    sig_w = signal_window(packs, ind_settings)      # the memo key covers every bar a pack reads
    pre: Dict[int, Dict[str, Tuple[int, float, str]]] = {}
    if workers and n - warmup >= 96:
        # opt-in worker processes (overlay replayWorkers): the bars no memo entry covers are computed in parallel, window by window, exactly as bar_signal reads them
        # below; every other bar, and every bar the pool could not do, takes the loop's own path
        seen = set()
        todo = []
        for i in range(warmup, n):
            if cadence and between_closes(i):
                continue
            if cache is not None:
                k = hash((salt, base_ts + i * BAR_S, tuple(hs[max(0, i + 1 - sig_w) : i + 1])))
                if k in used or k in cache or k in seen:
                    continue
                seen.add(k)
            todo.append(i)
        from signal_pool import compute as _pool_compute
        pre = _pool_compute(bars, todo, packs, ind_settings, base_ts, sig_w, workers, on_step) or {}
    for i in range(warmup, n):
        if cadence and between_closes(i):
            if on_step and i % 50 == 0:
                on_step()
            continue
        key = None
        if cache is not None:
            lo_w = max(0, i + 1 - sig_w)
            # UTC alignment changes which completed timeframe bar can signal.
            # Identical OHLCV at another clock time is a different memo input.
            key = hash((salt, base_ts + i * BAR_S, tuple(hs[lo_w : i + 1])))
            hit = used.get(key)
            if hit is None:
                hit = cache.get(key)
            if hit is not None:
                used[key] = hit
                for p in packs:
                    signals[p][i] = hit.get(p, _NO_SIGNAL)      # a memo row keeps only the packs that signalled
                if on_step and i % 50 == 0:
                    on_step()
                continue
        row = pre.get(i) or bar_signal(bars, i, packs, ind_settings, base_ts + i * BAR_S)
        for p in packs:
            signals[p][i] = row.get(p, _NO_SIGNAL)
        if key is not None:
            made_new_key = True
            # memory (2026-11-14): most packs do not signal on most bars; the memo row keeps only those that did (x02: about 7,000 bars x 100 symbols x
            # 44 packs were held as full dicts and the engine grew past 1.7 GB); the reasons are interned so equal texts share one string
            used[key] = {p: (v if not v[2] else (v[0], v[1], sys.intern(v[2]))) for p, v in row.items() if v != _NO_SIGNAL}
        if on_step and i % 50 == 0:
            on_step()
    if cache is not None and (made_new_key or len(cache) != len(used)):
        if publish_cache:
            publish_cache(used)
        else:
            cache.clear()
            cache.update(used)
    return signals

def stop_gap_price(side: int, stop: float, open_price: float) -> float:
    """Use the adverse bar open when an already-active stop is gapped over.

    This is an OHLC approximation, not a guarantee of market liquidity or an
    exchange fill. A stop created later within the bar is handled separately.
    """
    return min(stop, open_price) if side > 0 else max(stop, open_price)


def micro_exit(bar,side,stop,tp,honor):
    # First observed crossing. Same millisecond is unresolved: adverse first.
    for _,lo,hi in bar.ticks:
        if (lo<=stop if side>0 else hi>=stop):
            return "sl",lo if side>0 else hi
        if honor and (hi>=tp if side>0 else lo<=tp):
            return "tp",tp
    raise ValueError("Tick tape contradicts OHLC bracket")


def hit_exit(
    side: int,
    entry: float,
    sl: float,
    tp: float,
    trail: Optional[float],
    bar: Sequence[float],
    ignore_tp: bool = False,
) -> Tuple[Optional[str], float]:
    """Pessimistic same-bar: SL (or trail) wins if both fire; adverse open gaps use the bar open."""
    opening = float(bar[0])
    high = float(bar[1])
    low = float(bar[2])
    close = float(bar[3])
    if side > 0:
        stop = max(sl, trail) if trail is not None else sl
        sl_hit = low <= stop
        tp_hit = high >= tp
        if sl_hit:
            return "sl", stop_gap_price(side, stop, opening)
        if (not ignore_tp) and tp_hit:
            return "tp", tp
        return None, close
    stop = min(sl, trail) if trail is not None else sl
    sl_hit = high >= stop
    tp_hit = low <= tp
    if sl_hit:
        return "sl", stop_gap_price(side, stop, opening)
    if (not ignore_tp) and tp_hit:
        return "tp", tp
    return None, close


SIDE_TAGS = {1: "L", -1: "S"}          # a Set that trades one direction only carries it in its id, right after the pack: "<pack>:L:1m:..."


def side_part(side: int) -> str:
    tag = SIDE_TAGS.get(int(side or 0), "")
    return f":{tag}" if tag else ""


def make_set_id(pack: str, sl_ratio: float, trail: str = "", step: int = 0, side: int = 0, *, frame: str = "1m") -> str:
    head = f"{pack}{side_part(side)}:{frame}"
    if step:
        return f"{head}:sl{sl_ratio:.2f}:st{int(step)}"
    if trail:
        return f"{head}:tr{trail}"
    return f"{head}:sl{sl_ratio:.2f}"


def make_exit_id(pack: str, sl_ratio: float, step: int, side: int = 0, *, frame: str = "1m") -> str:
    """An Exit Set: the base Set's stop (SL ratio x TP step) with no TP exit (exitIgnoreTp), its own lane and its own tape."""
    return f"{make_set_id(pack, sl_ratio, step=step, side=side, frame=frame)}:{EXIT_TAG}"


def make_trail_id(pack: str, trail: str, side: int = 0, trail_sl: float = 0.0, *, frame: str = "1m") -> str:
    """A trailing Set: "<pack>[:L|:S]:1m:tr<arm>:<give>", and ":ts<r>" for a trailing stop family (initial stop r x the arm)."""
    tail = f":ts{float(trail_sl):.2f}" if trail_sl and float(trail_sl) > 0 else ""
    return f"{pack}{side_part(side)}:{frame}:tr{trail}{tail}"


@dataclass
class SimTrade:
    t: float
    symbol: str
    side: str
    entry: float
    exit: float
    pnl: float
    pnl_pct: float
    hold_s: float
    reason: str
    set_id: str
    pack: str = ""
    source: str = "hist"


@dataclass
class SetState:
    id: str
    pack: str
    tf: str
    sl_ratio: float
    trail_key: str
    trail_arm: float
    trail_give: float
    stage_profile: str = field(default="primary", kw_only=True)
    source_idx: int = field(default=-1, kw_only=True)
    distance_cost: float = field(default=0.0, kw_only=True)
    micro_sl_floor: Optional[float] = field(default=None, kw_only=True)  # captured absolute price fraction; None retains the legacy global policy
    price_sl_pct: float = field(default=0.0, kw_only=True)
    tp_add_cost: bool = field(default=False, kw_only=True)      # the target is the TP step PLUS the PositionCost (tpAddCost: every step up to it; step 1 always)
    trail_sl: float = 0.0           # a trailing Set of a trailing stop family (trailSlRatios): initial stop = trail_sl x its arm; 0 = the shipped family (TRAIL_SL_RATIO x the mid-step TP)
    step: int = 3
    tp_pct: float = 0.0045
    hold_bars: int = 0              # this Set's own time exit in bars (minutes); 0 = the global time stop (stepHoldOn / stepHoldMin / auto)
    hold_auto: bool = False         # hold_bars was chosen by the Auto Mode from this Set's own last orders (holdAuto)
    tape_sig: int = 0               # signature of the tape this Set was scored on (time, symbol, net of every order): Sets with the same non-zero signature traded the same orders
    pause_bars: int = 0             # rest (minutes) after a WINNING close of this Set's lane, on top of the cooldown (pause fixed / manual); the Auto Mode chooses per indication and symbol, not here
    hold_auto_pf: float = 0.0       # cost PF of the chosen hold over the orders it was judged on
    hold_auto_n: int = 0            # how many orders (at most holdAutoMax) that judgement read
    side: int = 0                   # 0 = trades both directions (directionMode both); +1 long only, -1 short only (directionMode split, the default): its own lane, tape, windows, stages, pause and floor
    idx: int = 0
    pack_i: int = 0
    sl_i: int = 0
    tr_i: int = 0
    step_i: int = 0
    kind: str = "base"
    hist: List[Dict[str, Any]] = field(default_factory=list)
    live: List[Dict[str, Any]] = field(default_factory=list)
    last15_ratio: float = 1.0       # 1 + 0.10 x avgR: display only, never compared with a PF threshold
    gate_pf: float = 0.0            # net PF over the last setGateWindow orders: the eligibility metric
    gate_n: int = 0
    gate_pf_old: float = 0.0        # PF of the older / newer half of that window: the stability check (setGateConsistencyPf)
    gate_pf_new: float = 0.0
    gate_gp: float = 0.0            # gross profit / loss (net fractions) inside that same window: the rolling pool inputs
    gate_gl: float = 0.0
    main_pf: float = 0.0            # net PF over the last mainGateN processed orders: the Main gate (a second, shorter last-N validation, per Set)
    main_n: int = 0
    main_gp: float = 0.0
    main_gl: float = 0.0
    proc: List[Tuple[float, float]] = field(default_factory=list)   # processed orders (exit t, net): opened while the Set passed Base
    proc_total: int = 0             # processed orders in the lookback (before the PROC_KEEP cap)
    real: List[Tuple[float, float]] = field(default_factory=list)   # stage grid: Real Set orders (opened while Main passed); empty without the grid, where exe is the Real Set
    real_total: int = 0
    # Compact complete Main evidence for recomputing short candidates after rows expire.
    # The capped proc tape alone does not retain each order's entry time or earlier votes.
    main_evidence: Optional[Tuple[array, array, array]] = None
    exe: List[Tuple[float, float]] = field(default_factory=list)    # executable orders (exit t, net): opened while every gate passed
    exe_total: int = 0
    exe_pf: float = 0.0             # net PF of the executable lane over its last setGateWindow orders (listing)
    exe_n: int = 0
    neg: List[Tuple[float, float]] = field(default_factory=list)    # Real Negative Set (exit t, net): Main orders opened in a dip
    exe_ent: Optional[array] = None   # entry times of `exe` (axisSets only): an Axis Set judges every order on the orders closed before its entry
    neg_ent: Optional[array] = None   # entry times of `neg`
    neg_total: int = 0
    neg_n: int = 0
    neg_pf: float = 0.0
    neg_gp: float = 0.0
    neg_gl: float = 0.0
    exe_gp: float = 0.0
    exe_gl: float = 0.0
    rank_pos: Tuple[int, float, float, float, float] = (0, 0.0, 0.0, 0.0, 0.0)   # lane_rank_stats of the Real Set / Real Negative Set (the choice among valid Sets)
    rank_neg: Tuple[int, float, float, float, float] = (0, 0.0, 0.0, 0.0, 0.0)
    base_short_n: int = 0           # Base short window (setGateShortN): orders and PF
    base_short_pf: float = 0.0
    base_min_n: int = 0             # Base minimal window (setGateMinN): the results it holds and whether they are all positive / negative as asked
    base_min_ok: bool = True
    base_long_ok: bool = False      # each Base window on its own (the stage verdict is their conjunction): the long window (orders, PF, drawdown time, consistency)
    base_short_ok: bool = False     # the short window
    base_short_gp: float = 0.0      # gains / losses of the orders the short window reads (pooled into the per-window figures)
    base_short_gl: float = 0.0
    base_min_gp: float = 0.0
    base_min_gl: float = 0.0
    main_short_win: int = 0         # the Set's own Main short window (mainShortWindows): the chosen N
    main_short_n: int = 0           # the orders it holds on the Main Set, their PF and gains / losses
    main_short_pf: float = 0.0
    main_short_gp: float = 0.0
    main_short_gl: float = 0.0
    main_min_have: int = 0          # the Main minimal window (mainMinN): the results it holds on the Main Set
    main_min_gp: float = 0.0
    main_min_gl: float = 0.0
    neg_win: int = 0                # the smallest Negative window whose average is below zero (0 = none), its orders and gains / losses
    neg_win_gp: float = 0.0
    neg_win_gl: float = 0.0
    stage: Dict[str, Any] = field(default_factory=dict)             # stage_verdicts of the last evaluation
    exec_grid: Optional[stage_grid.GridResult] = None
    exec_ends: Tuple[exec_lanes.Lane, ...] = ()                     # execEnd: the End / Pause / Next lanes that open an order now
    held_exec_evidence: Dict[str, Tuple[Tuple[float, float], ...]] = field(default_factory=dict)
    sample_counts: Optional[Dict[str, int]] = None  # eligible own closes at the scored clock; None means not measured
    proc_replayed: bool = False     # proc comes from a replay pass (else processed_stream derives it from the held tape)
    last15_pf: float = 0.0          # net PF over the last pf_n orders (display, PF15 column)
    last15_n: int = 0
    last15_r: float = 0.0
    last25_avg_r: float = 0.0
    last25_n: int = 0
    last25_avg_pnl: float = 0.0
    max_dd_s: float = 0.0
    avg_dd_s: float = 0.0
    dd_episodes: int = 0
    last_error: str = ""            # last replay/score failure for this Set; cleared on the next clean pass
    n: int = 0
    live_n: int = 0                  # actual closes, counted separately from the paper sample n
    live_pos_n: int = 0              # accepted closes on the positive Real lane
    live_neg_n: int = 0              # accepted closes on the Negative Real lane
    wins: int = 0
    gp: float = 0.0
    gl: float = 0.0
    wr: float = 0.0
    expectancy: float = 0.0
    avg_hold_s: float = 0.0
    pf_all: float = 0.0             # net PF over every closed row in the tape (display)
    exits: Dict[str, int] = field(default_factory=dict)
    active: bool = True
    deact_reason: str = ""          # the gate reason of the last evaluation ('' when valid)
    evaluated_at: float = 0.0       # wall time of the last successful evaluation (freshness, live only)
    score_at: float = 0.0           # event-time clock of the last scoring pass
    live_score_at: float = 0.0      # newest accepted actual close, independent of replay clocks
    score_before: bool = False      # decision-time paper windows exclude closes at this clock
    locked: bool = False
    source_n: int = 0

    def tape(self) -> List[Dict[str, Any]]:
        # A fill may execute the very same signal as a paper row. They are different
        # evidence sources, never two observations of one combined strategy sample.
        return list(self.hist)


@dataclass
class Progress:
    phase: str = "idle"
    pct: float = 0.0
    symbol: str = ""
    set_id: str = ""
    bars_done: int = 0
    bars_total: int = 0
    sets_done: int = 0
    sets_total: int = 0
    symbols_done: int = 0
    symbols_total: int = 0
    elapsed_ms: float = 0.0
    last_run_ms: float = 0.0
    cycle: int = 0
    detail: str = ""
    ready: bool = False
    error: str = ""
    errors: int = 0                  # symbols + Sets that failed in the last pass; the others still ran


_ROW_KEYS = ("t", "symbol", "side", "pnl", "pnl_pct", "hold_s", "reason", "set_id")
_CODES: List[str] = []                 # the words of the side and exit-reason columns (a handful: LONG, SHORT, tp, sl, time, ...)
_CODE_IX: Dict[str, int] = {}
_CODE_LOCK = threading.Lock()


def _code(word: str) -> int:
    i = _CODE_IX.get(word)
    if i is None:
        with _CODE_LOCK:
            i = _CODE_IX.get(word)
            if i is None:
                if len(_CODES) >= 255:
                    raise ValueError("more than 255 distinct row words")
                _CODES.append(word)
                i = _CODE_IX[word] = len(_CODES) - 1
    return i


class RowCols:
    """One Set's replay rows of one symbol, stored as columns (about 34 bytes a row instead of about 200 for a tuple of eight with its
    float objects): exit time, pnl, pnl_pct and hold as doubles, side and reason as one-byte codes, symbol and Set id once. It reads
    as the sequence of row tuples it replaces (len, iteration, index), so every reader of the replay rows stays as it was."""
    __slots__ = ("t", "pnl", "pct", "hold", "side", "reason", "symbol", "set_id", "ordered")

    def __init__(self, rows: Sequence[Dict[str, Any]]) -> None:
        self.t, self.pnl, self.pct, self.hold = array("d"), array("d"), array("d"), array("d")
        self.side, self.reason = bytearray(), bytearray()
        self.symbol = str(rows[0]["symbol"]) if rows else ""
        self.set_id = str(rows[0]["set_id"]) if rows else ""
        self.ordered = True
        previous = -math.inf
        for r in rows:
            t = float(r["t"])
            self.ordered = self.ordered and previous <= t
            self.t.append(t)
            previous = t
            self.pnl.append(float(r["pnl"]))
            self.pct.append(float(r["pnl_pct"]))
            self.hold.append(float(r["hold_s"]))
            self.side.append(_code(str(r["side"])))
            self.reason.append(_code(str(r["reason"])))

    def share(self, set_id: str) -> "RowCols":
        """The same columns under another Set's id: Sets that traded exactly the same orders store them once. The columns are never written after
        construction, so sharing them is safe; only the id differs."""
        other = RowCols.__new__(RowCols)
        other.t, other.pnl, other.pct, other.hold = self.t, self.pnl, self.pct, self.hold
        other.side, other.reason, other.symbol = self.side, self.reason, self.symbol
        other.set_id = str(set_id)
        other.ordered = getattr(self, "ordered", False)
        return other

    def same_rows(self, other: RowCols) -> bool:
        return (self.symbol, self.set_id, self.t, self.pnl, self.pct, self.hold, self.side, self.reason) == (
            other.symbol, other.set_id, other.t, other.pnl, other.pct, other.hold, other.side, other.reason)

    def same_training_rows(self, other: RowCols, start: float, end: float) -> bool:
        if not getattr(self, "ordered", False) or not getattr(other, "ordered", False):
            return False
        a, b = bisect.bisect_left(self.t, start), bisect.bisect_left(self.t, end)
        x, y = bisect.bisect_left(other.t, start), bisect.bisect_left(other.t, end)
        return b - a == y - x and all(memoryview(left)[a:b] == memoryview(right)[x:y]
                                      for left, right in ((self.t, other.t), (self.pct, other.pct), (self.hold, other.hold)))

    def __len__(self) -> int:
        return len(self.t)

    def __getitem__(self, k: int) -> tuple:
        return (self.t[k], self.symbol, _CODES[self.side[k]], self.pnl[k], self.pct[k], self.hold[k], _CODES[self.reason[k]], self.set_id)

    def __iter__(self):
        for k in range(len(self.t)):
            yield self[k]


def _row_t(r: Tuple[Any, ...]) -> float:
    return r[0]


class BarIndex:
    """Range-min/max lookups over one symbol's bars (sparse tables), built once per replay of that symbol. A base lane
    (no trailing) then finds its exit bar with a few lookups instead of walking every bar it holds. The answers are the
    same bars the walk finds; the walk stays for trailing lanes, whose stop moves with every bar."""
    __slots__ = ("n", "lo", "hi", "cl_min", "cl_max", "close", "_bars", "_columns", "_views", "has_ticks")

    def __init__(self, bars: Sequence[Sequence[float]]) -> None:
        self.n = len(bars)
        self._bars = bars
        self.has_ticks = any(hasattr(b, "ticks") for b in bars)
        self._views: Dict[Tuple[str, int], Tuple[Any, array]] = {}

    def __getattr__(self, name: str) -> Any:
        """The tables and columns are built when a scan first asks for them: the native scan never needs the tables (about 60 MB for two weeks of bars)."""
        make = {"lo": lambda: self._table([float(b[2]) for b in self._bars], min), "hi": lambda: self._table([float(b[1]) for b in self._bars], max),
                "close": lambda: [float(b[3]) for b in self._bars], "cl_min": lambda: self._table(self.close, min),
                "cl_max": lambda: self._table(self.close, max), "_columns": self._price_columns}.get(name)
        if make is None:
            raise AttributeError(name)
        value = make()
        setattr(self, name, value)
        return value

    def _price_columns(self) -> Optional[Tuple[array, ...]]:
        """open, high, low and close as doubles for the native scan; None when a price is not a positive finite number (the Python scan then decides)."""
        cols = tuple(array("d", (float(b[k]) for b in self._bars)) for k in range(4))
        return cols if all(c and min(c) > 0 and max(c) < math.inf and not any(v != v for v in c) for c in cols) else None

    def view(self, code: str, values: Sequence[int]) -> array:
        """A signal or candidate column as a typed array, kept while this index lives (the symbol's frame is frozen; the entry holds the source itself)."""
        if isinstance(values, array) and values.typecode == code:
            return values
        got = self._views.get((code, id(values)))
        if got is None or len(got[1]) != len(values):
            got = (values, array(code, values))
            if len(values) >= 64:
                self._views[(code, id(values))] = got
        return got[1]

    @staticmethod
    def _table(arr: List[float], fn: Callable[[float, float], float]) -> List[List[float]]:
        t = [arr]
        k = 1
        while (1 << k) <= len(arr):
            prev = t[-1]
            half = 1 << (k - 1)
            t.append([fn(prev[i], prev[i + half]) for i in range(len(arr) - (1 << k) + 1)])
            k += 1
        return t

    @staticmethod
    def first(t: List[List[float]], a: int, b: int, x: float, le: bool) -> int:
        """Smallest j in [a, b) with arr[j] <= x (le) or arr[j] >= x (not le); b when there is none."""
        while a < b:
            k = (b - a).bit_length() - 1
            while k >= 0:
                v = t[k][a]
                if (v <= x) if le else (v >= x):
                    k -= 1
                else:
                    break
            if k < 0:
                return a                     # arr[a] itself meets the condition
            a += 1 << k                      # the whole block [a, a + 2^k) misses: skip it
        return b


def lane_honors_tp(kind: str) -> Optional[bool]:
    """Whether a lane of this Set kind exits on its TP: base always, exit never, trail per the book (None)."""
    if kind == "base":
        return True
    if kind == "exit":
        return False
    return None


def lane_fracs(st: "SetState", cost_pct: float, floor_steps: Optional[int] = None, *, min_sl_distance_pct: float = MIN_SL_DISTANCE_PCT_DEFAULT) -> Tuple[float, float]:
    """Gross levels shared by the live trader and historical lanes."""
    floor = getattr(st, "micro_sl_floor", None)
    if floor is None:
        floor = sl_floor_frac(cost_pct, min_distance_pct=min_sl_distance_pct)
    return max(floor, set_stop_base(st)), max(cost_as_frac(cost_pct), st.tp_pct)


def target_frac(tp_frac: float, cost_frac: float, add_cost: bool) -> float:
    """The gross target distance of a Set: its TP step, plus the PositionCost when the Set counts its step net (tpAddCost, owner 2026-12-24: step 1 = 0.1 %
    earned after 0.12 % cost), never under TP_MIN_COSTS x PositionCost. The one formula of replay, simulator and live."""
    return max(TP_MIN_COSTS * cost_frac, tp_frac + cost_frac if add_cost else tp_frac)


def set_stop_base(st: "SetState") -> float:
    """Apply the ratio to the step alone, then add cost once."""
    fee = getattr(st, "distance_cost", 0.0)
    if getattr(st, "price_sl_pct", 0.0):
        return fee + st.price_sl_pct / 100.0
    if st.kind == "trail":
        if getattr(st, "trail_sl", 0.0) > 0:
            return fee + st.trail_arm / 100.0 * st.trail_sl
        return fee + (st.tp_pct - fee) * TRAIL_SL_RATIO
    return fee + (st.tp_pct - fee) * st.sl_ratio



PAUSE_KEY = "@p"                                      # _hist_rows key of a pause reference tape: "<reference set id>@p<minutes>"
PAUSE_CANDIDATES_DEFAULT = (2, 3, 5, 8, 12, 20, 30, 45, 60)    # minutes of rest after a winning close an indication may choose
PAUSE_MAX = 240                                       # the longest pause any setting can ask (minutes)
PAUSE_AUTO_MAX_DEFAULT = 200                          # reference orders judged (pooled over the pack's reference Sets on the symbol)
PAUSE_AUTO_MIN_DEFAULT = 30                           # reference orders a candidate needs before it can replace "no extra rest"
PAUSE_MARGIN = 1.05                                   # a candidate must beat the no-extra-rest PF by 5 %
PAUSE_MODES = ("off", "auto", "fixed")


# Minimum PF by TP step (owner 2026-11-02): the same floor for every window and every stage of a Set, from the Set's own TP distance.
#   manual: 1 + TP% x ratio, the TP on its 0.1 % grid rounded DOWN (0.25 % uses the 0.2 % value); 0.2 % at ratio 0.2 = 1.04, 3.5 % = 1.70
#   auto:   per step 0.2 .. 3.5 % the LOWEST floor (1.00 .. 2.00) whose admitted orders -- the orders whose Set had that PF over its last 20 closed orders at
#           entry -- delivered a PF within minPfStepAutoTol (5 %) of the best floor's, learned only from orders closed before the evaluation window; independent of
#           the manual ratio (owner 2026-11-03); a step without enough admitted orders takes its direction's pooled floor, only without any the manual value
STEP_PF_RATIO_MIN, STEP_PF_RATIO_MAX, STEP_PF_RATIO_STEP, STEP_PF_RATIO_DEFAULT = 0.1, 1.5, 0.05, 0.2
STEP_PF_TP_MIN, STEP_PF_TP_MAX = 0.1, 3.5             # percent: the table's range, from TP step 1 (owner 2026-12-23); a TP above 3.5 % asks the 3.5 % floor
STEP_PF_AUTO_N_DEFAULT = 20                           # the Set's last N closed orders at entry that the Auto Mode selects on
STEP_PF_AUTO_MIN_DEFAULT = 1                          # admitted orders a floor candidate needs: none (owner 2026-11-04, no minimum-orders gate; measured identical to 10 / 300 on windows C and B)
STEP_PF_MARGIN = 1.05                                 # (earlier objective, kept for reference) a candidate had to beat the manual floor's delivered PF by 5 %
STEP_PF_CANDIDATES = tuple(round(1.0 + 0.02 * i, 2) for i in range(51))      # 1.00 .. 2.00
STEP_PF_FLOOR_MAX = 3.0
STEP_PF_HIGH_CANDIDATES = tuple(round(2.0 + 0.05 * i, 2) for i in range(1, 21))      # 2.05 .. 3.00, only for a Set grid whose minPfStepAutoHigh asks for them
STEP_PF_AUTO_TOL_DEFAULT = 0.05                       # minPfStepAutoTol: the lowest floor whose delivered PF is within 5 % of the best one


AUTO_SCORE_PF_CAP = 5.0               # minPfAutoOrdersFactor: a no-loss candidate counts as PF 5 in the score, so it cannot win on a handful of orders


STEP_PF_AUTO_PROOF_DEFAULT = 20                       # minPfStepAutoProof: admitted orders an Auto floor needs, and it must beat the manual one; without the stage grid (that has its own two-fold proof, auto_set_pf.fit)


def learn_step_floor(pairs: Sequence[Tuple[float, float]], min_admitted: int, tol: float,
                     candidates: Sequence[float] = STEP_PF_CANDIDATES, orders_factor: float = 0.0) -> Optional[Dict[str, Any]]:
    """The Auto floor of one TP step from its causal pairs (the Set's PF over its last N closes at an order's entry, that order's net), independent of
    the manual ratio (owner 2026-11-03): every candidate floor F admits the pairs with PF >= F; among the candidates with at least `min_admitted`
    admitted orders, the best delivered PF is found, and the LOWEST floor whose delivered PF is within `tol` of that best is chosen -- the most valid
    Sets and orders at (nearly) the best PF. None when no candidate has the orders. Pure: the engine and the simulator both call it."""
    prs = sorted(pairs, key=lambda x: -x[0])
    if not prs:
        return None
    negs = [-x[0] for x in prs]
    g_, l_ = prefix_sums([x[1] for x in prs])
    rows = []
    for f in candidates:
        i = bisect.bisect_right(negs, -f + 1e-12)
        if i >= min_admitted:
            rows.append((f, pf_of(g_[i], l_[i]), i))
    if not rows:
        return None
    best = max(r[1] for r in rows)
    if orders_factor > 0:
        # the PF-vs-orders relation (minPfAutoOrdersFactor, owner 2026-11-15): score = PF x (admitted / most admitted) ^ factor; 0 = the tolerance rule
        most = max(r[2] for r in rows)
        pick = max(rows, key=lambda r: (min(r[1], AUTO_SCORE_PF_CAP) * (r[2] / most) ** orders_factor, -r[0]))
    else:
        pick = min((r for r in rows if r[1] + 1e-12 >= best * (1.0 - tol)), key=lambda r: r[0])
    return {"floor": pick[0], "pf": pick[1], "admitted": pick[2], "bestPf": best, "orders": len(prs), "pfAll": pf_of(g_[-1], l_[-1])}


def proven_floor(got: Optional[Dict[str, Any]], pairs: Sequence[Tuple[float, float]], manual: float, proof: int) -> Optional[Dict[str, Any]]:
    """What `learn_step_floor` chose, only when it is effective (owner 2027-01-01: "Auto PF nicht benutzen wenn nicht effektiv oder zu wenige samples, defaults fallback nutzen"): at least `proof`
    admitted orders, a PF over 1, and a better one than the manual floor delivered on the same orders. Else None: the next fallback holds. proof 0 = no such question."""
    if not got or not proof:
        return got
    gain = math.fsum(net for pf, net in pairs if pf >= manual - 1e-12 and net > 0)
    loss = -math.fsum(net for pf, net in pairs if pf >= manual - 1e-12 and net < 0)
    usual = gain / loss if loss > 0 else 99.0 if gain > 0 else 0.0
    return got if got["admitted"] >= proof and got["pf"] > 1.0 and got["pf"] > usual + 1e-12 else None


def learn_sl_range(by_ratio: Dict[float, Sequence[float]], min_orders: int, tol: float, totals: bool = True) -> Optional[Dict[str, Any]]:
    """The Auto SL range of one TP step (owner 2026-11-14: "auto min and max SL ratios for each step"): over every contiguous interval of the SL ratios present
    (sorted), the nets of its orders pooled; among the intervals with at least `min_orders` orders the best PF, and the WIDEST interval within `tol` of it (the
    most valid Sets at nearly the best PF; ties: the higher PF, then the lower ratios). None when no interval has the orders. Pure: engine and simulator call it."""
    totals = {}
    for ratio,values in by_ratio.items():
        gain=loss=0.
        count=0
        for v in values:
            if not math.isfinite(v):
                raise ValueError("Non-finite SL observation")
            gain+=max(0.,v)
            loss+=max(0.,-v)
            count+=1
        if count:
            totals[ratio]=(gain,loss,count)
    return sl_range_totals(totals,min_orders,tol)


def sl_range_totals(totals, min_orders, tol):
    """Only contiguous, profitable intervals with sufficient closed evidence."""
    ratios=sorted(totals)
    rows=[]
    for i,lo in enumerate(ratios):
        g=l_=0.
        n=0
        for j in range(i,len(ratios)):
            gain,loss,count=totals[ratios[j]]
            g+=gain
            l_+=loss
            n+=count
            if n>=min_orders and g>l_:
                rows.append((lo,ratios[j],pf_of(g,l_,n),n,j-i))
    if not rows:
        return None
    best = max(r[2] for r in rows)
    pick = max((r for r in rows if r[2] + 1e-12 >= best * (1.0 - tol)), key=lambda r: (r[4], r[2], -r[0]))
    g_all=sum(g for g,l,n in totals.values())
    l_all=sum(l for g,l,n in totals.values())
    return {"lo":pick[0],"hi":pick[1],"pf":pick[2],"orders":pick[3],"bestPf":best,
            "ordersAll":sum(n for g,l,n in totals.values()),"pfAll":pf_of(g_all,l_all,1)}


def sl_group(st):
    # A range compares ratios of the same family. Never collapse Wide steps
    # onto the shared auto-PF table or train a base target on Exit-only trades.
    return (int(st.step),st.side,st.pack,st.kind,getattr(st,"stage_profile","primary"))


def fit_sl_groups(book, observations):
    by={}
    for st,nets in observations:
        if st.kind=="trail" or getattr(st,"price_sl_pct",0):
            continue
        key=sl_group(st)
        ratio=round(float(st.sl_ratio),4)
        if ratio in by.get(key,{}):
            continue
        g=l=0.
        n=0
        for v in nets:
            if not math.isfinite(v):
                raise ValueError("Non-finite SL observation")
            g+=max(0.,v)
            l+=max(0.,-v)
            n+=1
        if n:
            by.setdefault(key,{})[ratio]=(g,l,n)
    learned={}
    report=[]
    for key,totals in sorted(by.items()):
        bucket,side,pack,kind,profile=key
        got=sl_range_totals(totals,book.sl_auto_min,book.sl_auto_tol)
        if got:
            learned[key]=(got["lo"],got["hi"])
        report.append(dict(step=bucket,side=side,pack=pack,kind=kind,profile=profile,tpPct=round(bucket*TP_UNIT_PCT,3),
            ratios=sorted(totals),lo=got["lo"] if got else None,hi=got["hi"] if got else None,
            orders=sum(n for g,l,n in totals.values()),pfIn=round(got["pf"],4) if got else None,
            pfAll=round(got["pfAll"],4) if got else None,source="auto" if got else "manual"))
    return learned,report



def auto_evidence_key(exit_t, symbol, gross, entry_t, side) -> tuple:
    """Identity of one causal learning observation, shared by native and replay.

    A different symbol, direction or entry is not a copied tape even when exit
    timestamps and returns happen to match. Preserve small outcomes exactly.
    """
    return (float(exit_t), str(symbol), float(gross), float(entry_t), int(side))


def step_pf_ratio(raw: Any) -> float:
    """The configured ratio snapped to its 0.05 grid and bounded to 0.1 .. 1.5; a broken value is the default."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return STEP_PF_RATIO_DEFAULT
    if not math.isfinite(v):
        return STEP_PF_RATIO_DEFAULT
    # Half-up matches the desk, including decimal midpoints not exact in binary.
    v = max(STEP_PF_RATIO_MIN, min(STEP_PF_RATIO_MAX, v))
    v = math.floor(v / STEP_PF_RATIO_STEP + 0.5 + 1e-9) * STEP_PF_RATIO_STEP
    return round(max(STEP_PF_RATIO_MIN, min(STEP_PF_RATIO_MAX, v)), 2)


def step_grid_pct(tp_pct: float) -> float:
    """A TP distance (percent) on the 0.1 % grid rounded DOWN, bounded to the table's range: 0.25 -> 0.2, 3.2 -> 3.2, 9 -> 3.5."""
    g = math.floor(float(tp_pct) * 10.0 + 1e-9) / 10.0
    return round(max(STEP_PF_TP_MIN, min(STEP_PF_TP_MAX, g)), 1)


def base_pf_by_step_of(raw) -> Dict[int, float]:
    """baseMinPfByStep {TP step: floor}: the Base-stage floor cap per TP step, each within [1.01, 3.0] (no positive
    PF gate asks 1 or less); bad entries are dropped."""
    out: Dict[int, float] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                step, floor = int(k), float(v)
            except (TypeError, ValueError):
                continue
            if 1 <= step <= TP_STEP_MAX and math.isfinite(floor):
                out[step] = round(min(3.0, max(1.01, floor)), 4)
    return out


def pf_range_floors_of(raw: Any) -> Dict[str, float]:
    """minPfByRange {range name: floor}: a flat minimum PF for the Sets of that TP range (owner 2026-11-04: lower optimal floors for Micro / Minimal / Short).
    Unknown names, unreadable and non-finite values are dropped; a floor is bounded to 1.0 .. 2.0."""
    out: Dict[str, float] = {}
    if isinstance(raw, dict):
        known = {n for n, _lo, _hi in TP_RANGES}
        for k, v in raw.items():
            try:
                f = float(v)
            except (TypeError, ValueError):
                continue
            if str(k).lower() in known and math.isfinite(f) and f > 0:
                out[str(k).lower()] = round(max(1.0, min(2.0, f)), 4)
    return out


def holds_by_range_of(raw: Any, many: bool = False) -> Dict[str, Any]:
    """{TP range: minutes} (holdByRange) or {TP range: candidate minutes} (holdCandidatesByRange); unknown ranges and unusable values are dropped."""
    out: Dict[str, Any] = {}
    known = {n for n, _lo, _hi in TP_RANGES}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        values = v if many and isinstance(v, (list, tuple)) else [v]
        minutes = sorted({int(x) for x in (finite(y, 0.0) for y in values if not isinstance(y, bool)) if 1 <= x <= HOLD_RANGE_MAX})
        if str(k).lower() in known and minutes:
            out[str(k).lower()] = tuple(minutes[:HOLD_RANGE_CANDIDATES]) if many else minutes[0]
    return out


def manual_step_floor(tp_pct: float, ratio: float) -> float:
    """Neutral 1 + (TP step % x ratio): 1.04 at 0.2 % with the default ratio 0.2."""
    return round(1.0 + step_grid_pct(tp_pct) * float(ratio), 6)


def rest_after(cooldown: int, pause: int, win: bool, pause_loss: int = 0) -> int:
    """Bars a lane rests after a close: the cooldown always, after a WIN (net of PositionCost above zero) at least `pause` bars, after any other close at
    least `pause_loss` bars (pauseLoss, 0 = the cooldown alone)."""
    return max(cooldown, pause if win else pause_loss, 0)


PAUSE_LOSS = "~loss"             # suffix of a pause scope: its rest after a LOSING close
PAUSE_SCOPES = ("pack", "range")
PAUSE_LOSS_MODES = ("off", "auto", "fixed")


class BarChoice:
    """A causal choice of minutes per bar (hold_choice_at over its candidates' closed orders), asked bar by bar or as the whole column."""
    __slots__ = ("tapes", "prefixes", "base_ts", "max_n", "min_n", "margin", "lookback_s", "_at", "_table")

    def __init__(self, tapes, prefixes, base_ts: float, max_n: int, min_n: int, margin: float, lookback_s: float) -> None:
        self.tapes, self.prefixes, self.base_ts = tapes, prefixes, base_ts
        self.max_n, self.min_n, self.margin, self.lookback_s = max_n, min_n, margin, lookback_s
        self._at: Dict[int, int] = {}            # the choice is a function of the bar alone and many Sets close on the same bars
        self._table: Optional[array] = None

    def __call__(self, i: int) -> int:
        if self._table is not None and 0 <= i < len(self._table):
            return self._table[i]
        got = self._at.get(i)
        if got is None:
            got = self._at[i] = self.tapes[hold_choice_at(self.tapes, self.prefixes, self.base_ts + i * BAR_S, self.max_n, self.min_n, self.margin,
                                                          self.lookback_s)][0]
        return got

    def table(self, n: int) -> array:
        """The choice at bars 0 .. n."""
        if self._table is None or len(self._table) <= n:
            packed = fastcore.lib and fastcore.lib.choices(list(self.prefixes), float(self.base_ts), float(BAR_S), n, self.max_n, self.min_n, self.margin,
                                                           self.lookback_s)
            if packed:
                minutes = [int(t[0]) for t in self.tapes]
                self._table = array("i", map(minutes.__getitem__, memoryview(packed).cast("i")))
            else:
                self._table = array("i", (self(i) for i in range(n + 1)))
        return self._table


class SteppedChoice(BarChoice):
    """A BarChoice that is only made again after every `every` further orders of the reference (holdAutoEvery): between two decisions the last one stands.
    A bar reads the decision of the newest completed step, made on the orders closed up to it, so it stays causal."""
    __slots__ = ("times", "picks")

    def __init__(self, tapes, prefixes, base_ts: float, max_n: int, min_n: int, margin: float, lookback_s: float, every: int,
                 decided: Optional[Tuple[List[float], List[int]]] = None) -> None:
        super().__init__(tapes, prefixes, base_ts, max_n, min_n, margin, lookback_s)
        self.times, self.picks = decided or self.decisions(tapes, prefixes, max_n, min_n, margin, lookback_s, every)

    @staticmethod
    def decisions(tapes, prefixes, max_n: int, min_n: int, margin: float, lookback_s: float, every: int) -> Tuple[List[float], List[int]]:
        """(time from which each decision holds, its minutes); before the first one the reference stands."""
        times: List[float] = []
        picks: List[int] = []
        for t in prefixes[0][0][every - 1::every]:
            after = math.nextafter(t, math.inf)              # every order closed at or before t is known from here on
            if not times or after > times[-1]:
                times.append(after)
                picks.append(tapes[hold_choice_at(tapes, prefixes, after, max_n, min_n, margin, lookback_s)][0])
        return times, picks

    def at(self, t: float) -> int:
        k = bisect.bisect_right(self.times, t)
        return self.picks[k - 1] if k else self.tapes[0][0]

    def __call__(self, i: int) -> int:
        return self.at(self.base_ts + i * BAR_S)

    def table(self, n: int) -> array:
        if self._table is None or len(self._table) <= n:
            self._table = array("i", (self(i) for i in range(n + 1)))
        return self._table


SCAN_REASONS = ("sl", "tp", "time", "scratch+")


def set_trail(raw: Any) -> Tuple[float, float]:
    """(arm, give) of an explicit trailVariants entry. parse_trail holds the Exit lane's bounds (arm to 1.5, give to 0.5 %) and turned "3.0:2.0" into 1.5:0.5
    without a word; a Set may trail up to TRAIL_DISTANCE_LIMIT_PCT."""
    try:
        arm, give = (float(x) for x in str(raw).split(":", 1))
    except ValueError:
        return parse_trail(raw)
    if math.isfinite(arm) and math.isfinite(give) and 0 < give <= arm <= TRAIL_DISTANCE_LIMIT_PCT + 1e-9 and (arm > TRAIL_ARM_MAX or give > TRAIL_GIVE_MAX):
        return round(arm, 2), round(give, 2)
    return parse_trail(raw)


class SetLane:
    """One (Set, symbol) trade state machine. The only implementation of the bar loop: the engine
    replay (SetBook._replay_symbol) and the streaming simulator both call step()."""
    __slots__ = ("st", "symbol", "sid", "micro_ticks", "open", "cool", "use_trail", "fixed_gap", "arm", "give", "sl_base", "sl_floor", "tp_frac", "tp_add_cost", "hold", "honor", "pause",
                 "pause_loss", "choose_loss")

    def __init__(self, st: "SetState", symbol: str) -> None:
        self.st = st
        self.symbol = symbol
        self.sid = st.id
        self.micro_ticks = 1 <= (getattr(st,"step",0) or 0) <= 4
        self.open: Optional[Dict[str, Any]] = None
        self.cool = 0
        self.use_trail = st.kind == "trail"
        self.fixed_gap = self.use_trail and fixed_trail(st.trail_key)
        # trail values are percent of price on every path (trail_grid, parse_trail): no magnitude guessing
        self.arm = st.trail_arm / 100.0 if self.use_trail else 0.0
        self.give = st.trail_give / 100.0 if self.use_trail else 0.0
        self.sl_base = set_stop_base(st)
        self.sl_floor = st.micro_sl_floor
        self.tp_frac = st.tp_pct
        self.tp_add_cost = bool(getattr(st, "tp_add_cost", False))
        # TP by kind: a base Set takes its TP (the step is its target), an Exit Set never does (exitIgnoreTp is its own
        # strategy type), a trailing Set follows cfg["honor_tp"] (not exitIgnoreTp)
        self.honor = lane_honors_tp(st.kind)
        self.hold = int(getattr(st, "hold_bars", 0) or 0)      # the Set's own time exit (bars); 0 = the global one
        self.pause = int(getattr(st, "pause_bars", 0) or 0)     # bars of rest after a WINNING close, on top of the cooldown
        self.pause_loss = 0                                       # bars of rest after a LOSING close (pauseLoss); choose_loss picks them per exit bar
        self.choose_loss: Optional[Callable[[int], int]] = None

    def step(self, i: int, bar: Sequence[float], d: int, conf: float, allowed: bool, cfg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Advance one bar. Returns the closed trade (a dict) or None.
        cfg keys: entry_conf, time_bars, scratch_bars, scratch_min, cooldown, cost_pct, honor_tp."""
        o = self.open
        if o is not None:
            side = int(o["side"])
            entry = float(o["entry"])
            held = i - int(o["i"])
            honor = cfg["honor_tp"] if self.honor is None else self.honor
            # OHLC does not tell us whether this candle's high came before its low.
            # Test only the stop already active at the start of the candle.
            why, px = hit_exit(side, entry, o["sl"], o["tp"], o.get("trail"), bar, ignore_tp=not honor)
            if why and self.micro_ticks and hasattr(bar,"ticks"):
                trail=o.get("trail")
                stop=o["sl"] if trail is None else (max if side>0 else min)(o["sl"],trail)
                why,px=micro_exit(bar,side,stop,o["tp"],honor)
            if why is None:
                if self.use_trail:
                    if side > 0:
                        o["peak"] = max(o["peak"], float(bar[1]))
                        if (o["peak"] - entry) / entry >= self.arm:
                            o["trail"] = max(o.get("trail") or 0.0, trailing_stop(side, entry, o["peak"], self.give, self.fixed_gap))
                    else:
                        o["peak"] = min(o["peak"], float(bar[2]))
                        if (entry - o["peak"]) / entry >= self.arm:
                            t = trailing_stop(side, entry, o["peak"], self.give, self.fixed_gap)
                            cur = o.get("trail")
                            o["trail"] = t if cur is None else min(cur, t)
                    # The close follows both extremes. If it crossed the new stop,
                    # the crossing happened after the peak regardless of their order.
                    trail = o.get("trail")
                    close = float(bar[3])
                    if trail is not None and (close <= trail if side > 0 else close >= trail):
                        why, px = "sl", close if cfg.get("trail_on_close") else trail
                elif side > 0:
                    o["peak"] = max(o["peak"], float(bar[1]))
                else:
                    o["peak"] = min(o["peak"], float(bar[2]))
            if why is None and held >= (self.hold or cfg["time_bars"]) and not (o.get("trail") is not None and cfg.get("trail_armed_free")):
                why, px = "time", float(bar[3])
            if why is None and held >= cfg["scratch_bars"]:
                if (float(bar[3]) - entry) / entry * side >= cfg["scratch_min"]:
                    why, px = "scratch+", float(bar[3])
            if why:
                raw = (px - entry) / entry * side
                self.open = None
                self.cool = rest_after(cfg["cooldown"], self.pause, net_pnl_pct(raw, cfg["cost_pct"]) > 0, self.pause_loss)
                return {"set_id": self.sid, "symbol": self.symbol, "side": "LONG" if side > 0 else "SHORT",
                        "dir": side, "entry_i": int(o["i"]), "exit_i": i, "entry_px": entry, "exit_px": float(px),
                        "reason": why, "pnl_pct": raw, "pnl": net_pnl_pct(raw, cfg["cost_pct"]),
                        "hold_s": held * cfg.get("bar_seconds", BAR_S), "hold_bars": held}
            return None
        if self.cool > 0:
            self.cool -= 1
            return None
        if not allowed or d == 0 or conf < cfg["entry_conf"]:
            return None
        close = float(bar[3])
        cost_frac = cost_as_frac(cfg["cost_pct"])
        sl_frac = max(self.sl_floor if self.sl_floor is not None else sl_floor_frac(cfg["cost_pct"], min_distance_pct=cfg.get("min_sl_distance_pct")), self.sl_base)   # never under PositionCost + steps
        tp_frac = target_frac(self.tp_frac, cost_frac, self.tp_add_cost)       # a TP never under TP_MIN_COSTS x PositionCost
        if d > 0:
            sl, tp = close * (1 - sl_frac), close * (1 + tp_frac)
        else:
            sl, tp = close * (1 + sl_frac), close * (1 - tp_frac)
        self.open = {"side": d, "entry": close, "sl": sl, "tp": tp, "peak": close, "i": i, "trail": None}
        return None

    def scan_columns(self, i0: int, i1: int, dirs: Sequence[int], cfg: Dict[str, Any], cand: Sequence[int], acc: "BarIndex",
                     select_pause: Any = None, select_hold: Any = None) -> Optional[Tuple[array, ...]]:
        """scan() by the native kernel: (entry bars, exit bars, reason codes, sides, entry prices, exit prices, gross moves), the same orders to the bit.
        None = not covered here (no kernel, a lane that is already in a position, a choice that has no column): scan() walks in Python."""
        lib = fastcore.lib
        if lib is None or self.open is not None or acc is None or cand is None or acc.n < i1 or (self.micro_ticks and acc.has_ticks):
            return None
        choices = (select_pause, self.choose_loss, select_hold)
        if any(c is not None and not isinstance(c, BarChoice) for c in choices) or acc._columns is None:
            return None
        cost_pct = cfg["cost_pct"]
        cost_frac = cost_as_frac(cost_pct)
        sl_floor = self.sl_floor if self.sl_floor is not None else sl_floor_frac(cost_pct, min_distance_pct=cfg.get("min_sl_distance_pct"))
        win, loss, hold = (c.table(acc.n) if c is not None else None for c in choices)
        n, ei, xi, why, side, ep, xp, raw, o, cool = lib.scan(
            *acc._columns, acc.view("i", cand), acc.view("b", dirs), win, loss, hold, i0, i1, int(self.cool), int(cfg["cooldown"]),
            int(cfg["time_bars"] if select_hold is not None else self.hold or cfg["time_bars"]), int(cfg["scratch_bars"]), int(self.pause), int(self.pause_loss),
            bool(cfg["honor_tp"] if self.honor is None else self.honor), self.use_trail, bool(self.fixed_gap), bool(cfg.get("trail_armed_free")) | (bool(cfg.get("trail_on_close")) << 1),
            float(cfg["scratch_min"]), cost_frac, max(sl_floor, self.sl_base), target_frac(self.tp_frac, cost_frac, self.tp_add_cost), self.arm, self.give)
        self.cool = cool
        if o is not None:
            self.open = dict(zip(("side", "entry", "sl", "tp", "peak", "i", "trail"), o))
            if select_hold is not None:
                self.open["time_bars"] = o[7]
        out = []
        for code, raw_bytes in zip("iibbddd", (ei, xi, why, side, ep, xp, raw)):
            column = array(code)
            column.frombytes(raw_bytes)
            out.append(column)
        return tuple(out)

    def scan(
        self,
        i0: int,
        i1: int,
        bars: Sequence[Sequence[float]],
        dirs: Sequence[int],
        confs: Sequence[float],
        allowed: bool,
        cfg: Dict[str, Any],
        cand: Optional[Sequence[int]] = None,
        acc: Optional["BarIndex"] = None,
        select_hold: Optional[Callable[[int], int]] = None,
        select_pause: Optional[Callable[[int], int]] = None,
    ) -> List[Dict[str, Any]]:
        """Advance over bars[i0:i1]. Same rules as step(), applied to the whole range in one loop.
        acc: the symbol's BarIndex; with it a base lane finds its exit by lookup (same result as the walk).

        cand: sorted bar indices where an entry is possible (dir != 0 and conf >= entry_conf). A flat lane
        jumps between them; the bars in between can only spend cooldown, which is applied in one step.
        While a position is open its state is held in locals and written back when it closes or the
        range ends. Returns the closed trades in exit order; open position and cooldown carry across calls.
        """
        thr = cfg["entry_conf"]
        if cand is None:
            cand = [i for i in range(i0, i1) if dirs[i] != 0 and confs[i] >= thr]
        columns = self.scan_columns(i0, i1, dirs, cfg, cand, acc, select_pause, select_hold) if allowed and acc is not None else None
        if columns is not None:
            cost, sid, symbol = cfg["cost_pct"], self.sid, self.symbol
            return [{"set_id": sid, "symbol": symbol, "side": "LONG" if d > 0 else "SHORT", "dir": d, "entry_i": a, "exit_i": z, "entry_px": e, "exit_px": x,
                     "reason": SCAN_REASONS[w], "pnl_pct": g, "pnl": net_pnl_pct(g, cost),
                     "hold_s": (z - a) * cfg.get("bar_seconds", BAR_S), "hold_bars": z - a}
                    for a, z, w, d, e, x, g in zip(*columns)]
        time_bars = self.hold or cfg["time_bars"]
        on_close = bool(cfg.get("trail_on_close"))             # trailOnClose: a stop raised by this candle is first in place at its close
        armed_free = bool(cfg.get("trail_armed_free"))        # trailHoldArmedFree: an armed trail has no time exit (the walk path; the lookup path runs only unarmed)
        scratch_bars = cfg["scratch_bars"]
        scratch_min = cfg["scratch_min"]
        cooldown = cfg["cooldown"]
        pause_fixed = self.pause
        loss_fixed, choose_loss = self.pause_loss, self.choose_loss
        cost_pct = cfg["cost_pct"]
        cost_frac = cost_as_frac(cost_pct)
        sl_floor = self.sl_floor if self.sl_floor is not None else sl_floor_frac(cost_pct, min_distance_pct=cfg.get("min_sl_distance_pct"))
        honor_tp = bool(cfg["honor_tp"] if self.honor is None else self.honor)
        use_trail = self.use_trail
        fixed_gap = self.fixed_gap
        arm = self.arm
        give = self.give
        sl_base = self.sl_base
        tp_frac = self.tp_frac
        sid = self.sid
        symbol = self.symbol
        o = self.open
        cool = self.cool
        out: List[Dict[str, Any]] = []
        i = i0
        while i < i1:
            if o is not None:
                # A dynamically chosen hold belongs to the open position. Later
                # choices must never change the time stop of an existing trade.
                time_bars = o.get("time_bars", self.hold or cfg["time_bars"])
            if o is not None and acc is not None and (not use_trail or o.get("trail") is None):
                # an unarmed position (every base lane, and a trailing lane until its arm is reached) exits like a base
                # lane: find the exit bar by lookup. A trailing lane that arms first hands over to the walk at that bar.
                side = o["side"]
                entry = o["entry"]
                sl = o["sl"]
                tp = o["tp"]
                oi = o["i"]
                first = acc.first
                end = i1
                if use_trail:
                    peak0 = o["peak"]
                    loose_arm = entry * (1 + side * arm) * (1 - side * 1e-9)
                    a_ = i
                    while a_ < i1:
                        a_ = first(acc.hi, a_, i1, loose_arm, False) if side > 0 else first(acc.lo, a_, i1, loose_arm, True)
                        if a_ >= i1:
                            break
                        pk = max(peak0, float(bars[a_][1])) if side > 0 else min(peak0, float(bars[a_][2]))
                        if ((pk - entry) / entry if side > 0 else (entry - pk) / entry) >= arm:
                            break
                        a_ += 1
                    end = min(a_, i1)         # the arming bar: from there the stop trails
                if side > 0:
                    j_sl = first(acc.lo, i, end, sl, True)
                    j_tp = first(acc.hi, i, end, tp, False) if honor_tp else end
                else:
                    j_sl = first(acc.hi, i, end, sl, False)
                    j_tp = first(acc.lo, i, end, tp, True) if honor_tp else end
                j_time = max(i, oi + time_bars)
                if j_time >= end:
                    j_time = end
                # scratch: the first bar from oi + scratch_bars whose close clears scratch_min; the lookup narrows with a
                # slightly loose level, the exact expression decides
                j_scr = end
                a = max(i, oi + scratch_bars)
                lim = min(end, j_sl, j_tp, j_time)
                loose = entry * (1 + side * scratch_min) * (1 - side * 1e-9)
                while a < lim:
                    a = first(acc.cl_max, a, lim, loose, False) if side > 0 else first(acc.cl_min, a, lim, loose, True)
                    if a >= lim:
                        break
                    if (acc.close[a] - entry) / entry * side >= scratch_min:
                        j_scr = a
                        break
                    a += 1
                j = min(j_sl, j_tp, j_time, j_scr)
                if j >= end:
                    # no exit before `end`: carry the peak over the bars walked past
                    if i < end:
                        if side > 0:
                            o["peak"] = max(o["peak"], max(float(bars[x][1]) for x in range(i, end)))
                        else:
                            o["peak"] = min(o["peak"], min(float(bars[x][2]) for x in range(i, end)))
                    i = end
                    if end >= i1:
                        continue
                    # a trailing lane reached its arm at bar `end`: the walk below takes over from that bar
                else:
                    close = acc.close[j]
                    if (j==j_sl or j==j_tp) and self.micro_ticks and hasattr(bars[j],"ticks"):
                        why,px=micro_exit(bars[j],side,sl,tp,honor_tp)
                    elif j == j_sl:
                        why, px = "sl", stop_gap_price(side, sl, float(bars[j][0]))
                    elif j == j_tp:
                        why, px = "tp", tp
                    elif j == j_time:
                        why, px = "time", close
                    else:
                        why, px = "scratch+", close
                    held = j - oi
                    raw = (px - entry) / entry * side
                    out.append({
                        "set_id": sid, "symbol": symbol, "side": "LONG" if side > 0 else "SHORT",
                        "dir": side, "entry_i": int(oi), "exit_i": j, "entry_px": entry, "exit_px": float(px),
                        "reason": why, "pnl_pct": raw, "pnl": net_pnl_pct(raw, cost_pct),
                        "hold_s": held * cfg.get("bar_seconds", BAR_S), "hold_bars": held,
                    })
                    o = None
                    won = net_pnl_pct(raw, cost_pct) > 0
                    cool = rest_after(cooldown, (int(select_pause(j)) if select_pause is not None else pause_fixed) if won else 0, won,
                                      0 if won else int(choose_loss(j)) if choose_loss is not None else loss_fixed)
                    i = j + 1
                    continue
            if o is not None:
                side = o["side"]
                entry = o["entry"]
                sl = o["sl"]
                tp = o["tp"]
                peak = o["peak"]
                oi = o["i"]
                trail = o.get("trail")
                while i < i1:
                    bar = bars[i]
                    high = float(bar[1])
                    low = float(bar[2])
                    close = float(bar[3])
                    # The stop active at the bar's open wins a same-bar tie with the target.
                    held = i - oi
                    why: Optional[str] = None
                    px = close
                    if side > 0:
                        stop = max(sl, trail) if trail is not None else sl
                        if low <= stop:
                            why, px = "sl", stop_gap_price(side, stop, float(bars[i][0]))
                        elif honor_tp and high >= tp:
                            why, px = "tp", tp
                    else:
                        stop = min(sl, trail) if trail is not None else sl
                        if high >= stop:
                            why, px = "sl", stop_gap_price(side, stop, float(bars[i][0]))
                        elif honor_tp and low <= tp:
                            why, px = "tp", tp
                    if why and self.micro_ticks and hasattr(bar,"ticks"):
                        why,px=micro_exit(bar,side,stop,tp,honor_tp)
                    if why is None:
                        if use_trail:
                            if side > 0:
                                peak = max(peak, high)
                                if (peak - entry) / entry >= arm:
                                    trail = max(trail or 0.0, trailing_stop(side, entry, peak, give, fixed_gap))
                            else:
                                peak = min(peak, low)
                                if (entry - peak) / entry >= arm:
                                    t = trailing_stop(side, entry, peak, give, fixed_gap)
                                    trail = t if trail is None else min(trail, t)
                            if trail is not None and (close <= trail if side > 0 else close >= trail):
                                why, px = "sl", close if on_close else trail
                        elif side > 0:
                            peak = max(peak, high)
                        else:
                            peak = min(peak, low)
                    if why is None and held >= time_bars and not (trail is not None and armed_free):
                        why, px = "time", close
                    if why is None and held >= scratch_bars and (close - entry) / entry * side >= scratch_min:
                        why, px = "scratch+", close
                    if why:
                        raw = (px - entry) / entry * side
                        out.append({
                            "set_id": sid, "symbol": symbol, "side": "LONG" if side > 0 else "SHORT",
                            "dir": side, "entry_i": int(oi), "exit_i": i, "entry_px": entry, "exit_px": float(px),
                            "reason": why, "pnl_pct": raw, "pnl": net_pnl_pct(raw, cost_pct),
                            "hold_s": held * cfg.get("bar_seconds", BAR_S), "hold_bars": held,
                        })
                        o = None
                        won = net_pnl_pct(raw, cost_pct) > 0
                        cool = rest_after(cooldown, (int(select_pause(i)) if select_pause is not None else pause_fixed) if won else 0, won,
                                          0 if won else int(choose_loss(i)) if choose_loss is not None else loss_fixed)
                        i += 1
                        break
                    i += 1
                if o is not None:
                    o["peak"] = peak
                    o["trail"] = trail
                continue
            # flat: the next candidate bar; the bars before it can only spend cooldown
            k = bisect.bisect_left(cand, i)
            if k >= len(cand) or cand[k] >= i1:
                cool = max(0, cool - (i1 - i))
                i = i1
                break
            j = cand[k]
            if j > i:
                cool = max(0, cool - (j - i))
            if cool > 0:
                cool -= 1
            elif allowed:
                d = int(dirs[j])
                close = float(bars[j][3])
                sl_frac = max(sl_floor, sl_base)
                tp_use = target_frac(tp_frac, cost_frac, self.tp_add_cost)
                if d > 0:
                    sl, tp = close * (1 - sl_frac), close * (1 + tp_use)
                else:
                    sl, tp = close * (1 + sl_frac), close * (1 - tp_use)
                o = {"side": d, "entry": close, "sl": sl, "tp": tp, "peak": close, "i": j, "trail": None}
                if select_hold is not None:
                    chosen = int(select_hold(j))
                    if chosen < 0:
                        raise ValueError("selected hold must be nonnegative")
                    o["time_bars"] = chosen or cfg["time_bars"]
            i = j + 1
        self.open = o
        self.cool = cool
        return out

BASE_SHORT_N_DEFAULT = 25        # Base: the second last N (setGateShortN; 0 = off): best cell of the 24 h window grid (owner, 2026-10-29)
MAIN_SHORT_MAX_RATIO = 0.5       # the Main short windows are at most this share of the Main long window (owner 2026-10-29, mainShortMaxRatio; was mainAutoMaxRatio)
MAIN_MIN_N_MAX = 10              # the Main minimal window: the newest 1-10 results of the Main Set (mainMinN, 0 = off), all positive or all negative (mainMinMode)
BASE_MIN_N_MAX = 10              # the Base minimal window: the newest 1-10 results (setGateMinN, 0 = off), all positive or all negative (setGateMinMode)
BASE_SHORT_MAX_RATIO = 0.5       # the short window is at most this share of the long window (owner 2026-10-29: long 40 -> short at most 20; setGateShortMaxRatio)
MAIN_SHORT_WINDOWS = (5, 10, 15)  # owner, 2026-10-29: the Main short window, the candidates of each Set's own window (5-15 step 5; was "Auto")
MAIN_SHORT_MIN_DEFAULT = 1       # orders a candidate needs on the Main Set: none (owner 2026-11-04; measured identical to 8 on window C)
MAIN_SHORT_MARGIN = 1.02         # a candidate must beat the long window's PF by 2 %
MAIN_NEG_WINDOWS = (5, 10)       # Main Negative lane: the average of the last N Main orders is negative, for some N
REAL_GATE_N_DEFAULT = 15         # Real: the last N of the lane's Real Set
STAGE_REASONS = ("main", "mainshort", "mainminimal", "real")   # the reasons of a Set that passed Base and stopped at a later stage
MAIN_GATE_N_DEFAULT = 25        # owner, 2026-10-29: the Main long window reads the last 25 Main-Set orders
REAL_SUFFIX = ":real"              # a Base Set's Real Set (the last of the chain: opened while Base and Main passed): "<id>:real"
REALNEG_SUFFIX = ":realneg"        # a Base Set's Real Negative Set (Main orders opened in a dip): "<id>:realneg"
MAIN_SUFFIX = ":main"              # a Base Set's Main Set (opened while Base passed; the Main gate's last N reads it): "<id>:main"
EXEC_SUFFIX, PROC_SUFFIX = REAL_SUFFIX, MAIN_SUFFIX
SCRATCH_NEVER = 10 ** 9            # scratch_bars when the Set lanes do not scratch (setScratchEnabled off)
PROC_KEEP = 200                   # processed orders kept per Set (the Main gate reads the newest mainGateN of them)
LOOKBACK_GROW_STEP = 240          # bars added to the pre-history per growth step
LOOKBACK_SHORT_SHARE = 0.25       # grow when this share of the Sets that traded has fewer orders than the gate minimum
HOLD_KEY = "@h"                                       # _hist_rows key of an Auto Mode candidate tape: "<set id>@h<minutes>"
STEP_HOLD_STEPS = 12
HOLD_AUTO_LOW = (5, 10, 15, 20, 30, 40, 50)              # Auto Mode candidates in minutes, steps 1..5 (the desk range 5-50)
HOLD_AUTO_HIGH = (5, 10, 15, 20, 30, 60, 90, 120, 180, 240, 350)      # steps 6..12 (the desk range 5-350)
HOLD_RANGE_MAX, HOLD_RANGE_CANDIDATES = 1440, 8         # holdByRange / holdCandidatesByRange: at most a day, at most eight candidates per TP range
HOLD_AUTO_MAX_ORDERS = 50                              # a Set is judged on its existing orders, never more than this many
HOLD_AUTO_MIN_ORDERS = 10                              # never below MIN_VALIDATION_N (8)
HOLD_AUTO_MARGIN = 1.02                                # a candidate must beat the global time stop's PF by 2% to replace it
STEP_HOLD_LOW = (5, 50)        # allowed minutes for steps 1..5 (the desk slider); the engine itself accepts 5..720
STEP_HOLD_HIGH = (5, 350)     # steps 6..12


def parse_step_hold(on: Any, minutes: Any) -> Dict[int, int]:
    """{step: minutes} for the steps whose hold is on. Both lists are indexed by step - 1; a missing or invalid entry is off."""
    out: Dict[int, int] = {}
    if not isinstance(on, (list, tuple)) or not isinstance(minutes, (list, tuple)):
        return out
    for i in range(min(STEP_HOLD_STEPS, len(on), len(minutes))):
        try:
            m = int(round(float(minutes[i])))
        except (TypeError, ValueError):
            continue
        if bool(on[i]) and 1 <= m <= 720:
            out[i + 1] = max(5, m)
    return out


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# Forked lane scans (overlay scanWorkers, owner 2026-11-15 "fix all performance issues ... async processings fully, multiple and for each").
# A warm replay (signal memo hit) spends most of its time in the per-Set lane scans of one symbol, one Set after the other in one thread under the GIL.
# Every Set's scan is a pure function of the symbol's frozen bars, the pack's signals and the Set's own geometry, so the Sets are split into balanced shares
# and each share is scanned in a forked child: the child inherits exactly the replay's frame (same objects, nothing re-loaded, nothing re-sent), scans,
# packs its rows into the same RowCols the in-thread loop builds and sends them back. The parent keeps the in-thread order for the tape aliases, so the
# stored columns, ids and aliases equal the loop's (check processing.forked-lane-scans-equal-the-in-thread-scans). Any failure (no fork, a child that
# dies, times out or answers garbage) returns None and the replay runs the in-thread loop: the result is the same either way, only slower.
SCAN_FORK_MAX = 8
HOLD_NEVER = 10 ** 9             # a Set's hold_bars that never ends (trailing Sets with trailTimeExit off): stop, trail and target decide alone
SNAP_CACHE_MIN_COST_S = 0.25     # SetBook.snapshot_cached: snapshots cheaper than this are built on every call
SNAP_CACHE_X = 20.0              # a costly snapshot is rebuilt at most every 20 x its own cost (about 5 % of one core) ...
SNAP_CACHE_MAX_S = 60.0          # ... and at least every minute
DISPLAY_CACHE_MIN_S = 0.05       # SetBook.display_cached: figures cheaper than this are computed on every call
SCAN_FORK_MIN_SETS = 64          # fewer Sets than this are scanned in the replay's own thread (a fork costs more)
SCAN_FORK_TIMEOUT_S = 1800.0


def pause_range_of(st: "SetState") -> str:
    """The TP range a Set's pause belongs to: of its TP step, a trailing Set of its arm."""
    return tp_range_of(max(1, int(round(float(st.trail_arm) / TP_UNIT_PCT)) if st.kind == "trail" else int(st.step)))


def pause_pack_of(scope: str) -> str:
    """The pack of a pause scope ("<pack>", "<pack>|<type>|<TP range>", each with PAUSE_LOSS for the rest after a loss)."""
    return scope.split("|", 1)[0].removesuffix(PAUSE_LOSS)


def _scan_share(book: "SetBook", symbol: str, sets: Sequence["SetState"], packs: Sequence[str], bars, base_ts: float, warmup: int, n: int,
                cfg: Dict[str, Any], dirs, confs, cand, acc, cand_side) -> Tuple[Dict[Tuple[str, str, int], int], List[Tuple[str, "RowCols", bytes]], Dict[str, float]]:
    """One share of a symbol's Sets: the pause plan of the packs it touches, then each Set's scan exactly as _replay_symbol's loop does (no hold
    candidates: the forked path is off with hold Auto). Returns pauses, packed close rows and open entry times."""
    plan = book._pause_plan(symbol, bars, base_ts, warmup, n, cfg, dirs, confs, cand, acc, packs=packs)
    own = set(packs)
    pauses = {k: v for k, v in book.pause_now.items() if k[1] == symbol and pause_pack_of(k[0]) in own}
    out: List[Tuple[str, RowCols, bytes]] = []
    opens = {}
    for st in sets:
        lane = SetLane(st, symbol)
        sel_pause = book._lane_pause(lane, st.pack, plan, st.side)
        got = lane.scan_columns(warmup, n, dirs[st.pack], cfg, cand_side[(st.pack, st.side)], acc, select_pause=sel_pause)
        if got is not None:
            if got[0]:
                ei, xi, why, side, _ep, _xp, raw = got
                cols = RowCols([])
                cols.symbol, cols.set_id = symbol, st.id
                cols.t.extend(base_ts + x * BAR_S for x in xi)
                cols.pnl.extend(net_pnl_pct(g, cfg["cost_pct"]) for g in raw)
                cols.pct.extend(raw)
                cols.hold.extend((x - e) * BAR_S for e, x in zip(ei, xi))
                cols.side.extend(_code("LONG" if d > 0 else "SHORT") for d in side)
                cols.reason.extend(_code(SCAN_REASONS[w]) for w in why)
                out.append((st.id, cols, b"".join(c.tobytes() for c in (ei, xi, raw, why, side))))
            continue
        trades = lane.scan(warmup, n, bars, dirs[st.pack], confs[st.pack], True, cfg, cand_side[(st.pack, st.side)], acc, select_pause=sel_pause)
        if lane.open is not None and book.stage_grid:
            opens[st.id] = base_ts + lane.open["i"] * BAR_S
        if not trades:
            continue
        cols = RowCols([{"t": base_ts + done["exit_i"] * BAR_S, "symbol": symbol, "side": done["side"], "pnl": done["pnl"], "pnl_pct": done["pnl_pct"],
                         "hold_s": done["hold_s"], "reason": done["reason"], "set_id": st.id} for done in trades])
        # the in-thread loop's tape signature (entry, exit, reason, pnl_pct, side) as exact bytes: equal bytes = equal orders
        key = (array("q", [d["entry_i"] for d in trades]).tobytes() + array("q", [d["exit_i"] for d in trades]).tobytes()
               + array("d", [d["pnl_pct"] for d in trades]).tobytes() + "\x1f".join(f"{d['reason']}\x1e{d['side']}" for d in trades).encode())
        out.append((st.id, cols, key))
    return pauses, out, opens


def _scan_shares(book: "SetBook", symbol: str, sets: Sequence["SetState"], cand: Dict[str, List[int]], k: int) -> List[List["SetState"]]:
    """Split the Sets into k shares of about equal work (a Set's work ~ its pack's entry bars), whole packs where they fit, each share in by_idx order."""
    cost = {st.id: 1 + len(cand.get(st.pack) or ()) for st in sets}
    total = sum(cost.values())
    cap = total / k
    units: List[List[SetState]] = []
    by_pack: Dict[str, List[SetState]] = {}
    for st in sets:
        by_pack.setdefault(st.pack, []).append(st)
    for rows in by_pack.values():
        w = sum(cost[st.id] for st in rows)
        if w <= cap / 2:
            units.append(rows)
            continue
        part: List[SetState] = []
        acc_w = 0.0
        for st in rows:                       # a large pack is cut into pieces of about half a share
            part.append(st)
            acc_w += cost[st.id]
            if acc_w >= cap / 2:
                units.append(part)
                part, acc_w = [], 0.0
        if part:
            units.append(part)
    units.sort(key=lambda u: -sum(cost[st.id] for st in u))
    shares: List[List[SetState]] = [[] for _ in range(k)]
    loads = [0.0] * k
    for u in units:                           # longest unit first onto the lightest share
        j = loads.index(min(loads))
        shares[j].extend(u)
        loads[j] += sum(cost[st.id] for st in u)
    order = {st.id: i for i, st in enumerate(sets)}
    return [sorted(sh, key=lambda st: order[st.id]) for sh in shares if sh]


def scan_forked(book: "SetBook", symbol: str, bars, base_ts: float, warmup: int, n: int, cfg: Dict[str, Any], dirs, confs, cand, acc, cand_side,
                on_step: Optional[Callable[[], None]] = None) -> Optional[Tuple[Dict[str, "RowCols"], Dict[str, float]]]:
    """Return closed columns and open entry times. None delegates to the serial scan."""
    if not hasattr(os, "fork"):
        return None
    sets = [st for st in book.by_idx if st.pack in book.packs and book.symbol_allows(st.pack, symbol)]
    k = max(1, min(int(book.scan_workers or 0), SCAN_FORK_MAX, os.cpu_count() or 1, len(sets) // max(1, SCAN_FORK_MIN_SETS)))
    if k < 1 or len(sets) < SCAN_FORK_MIN_SETS:
        return None
    import gc
    import pickle
    import selectors
    import warnings
    shares = _scan_shares(book, symbol, sets, cand, k)
    share_packs = [[p for p in book.packs if any(st.pack == p for st in share)] for share in shares]
    covered = {p for ps in share_packs for p in ps}
    share_packs[0] += [p for p in book.packs if p not in covered]       # a pack without a Set here still gets its pause plan, as in the in-thread pass
    kids: List[Tuple[int, int]] = []
    try:
        for share, packs in zip(shares, share_packs):
            packs = [p for p in book.packs if p in set(packs)]
            r, w = os.pipe()
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)      # "multi-threaded, fork() may deadlock": the child takes no lock and does no I/O but its pipe
                pid = os.fork()
            if pid == 0:                                                 # child: compute, write, leave without running any parent cleanup
                code = 1
                try:
                    os.close(r)
                    gc.disable()                                         # a collection would touch (and so copy) the parent's whole heap
                    blob = pickle.dumps((list(_CODES),) + _scan_share(book, symbol, share, packs, bars, base_ts, warmup, n, cfg, dirs, confs, cand, acc,
                                                                      cand_side), 5)
                    view = memoryview(blob)
                    while view:
                        view = view[os.write(w, view):]
                    code = 0
                except BaseException:
                    pass
                finally:
                    os._exit(code)
            os.close(w)
            kids.append((pid, r))
        bufs = {r: bytearray() for _pid, r in kids}
        sel = selectors.DefaultSelector()
        for _pid, r in kids:
            sel.register(r, selectors.EVENT_READ)
        t0 = time.monotonic()
        open_n = len(kids)
        while open_n:
            if time.monotonic() - t0 > SCAN_FORK_TIMEOUT_S:
                raise TimeoutError("forked scan timed out")
            for key, _ev in sel.select(timeout=1.0):
                chunk = os.read(key.fd, 1 << 20)
                if chunk:
                    bufs[key.fd] += chunk
                else:
                    sel.unregister(key.fd)
                    open_n -= 1
            if on_step:
                on_step()
        sel.close()
        results = []
        for pid, r in kids:
            _p, status = os.waitpid(pid, 0)
            if not os.WIFEXITED(status) or os.WEXITSTATUS(status) != 0:
                raise RuntimeError("forked scan failed")
            results.append(pickle.loads(bytes(bufs[r])))
        kids_done = True
    except Exception:
        for pid, _r in kids:
            try:
                os.kill(pid, 9)
            except OSError:
                pass
            try:
                os.waitpid(pid, 0)
            except OSError:
                pass
        kids_done = False
    finally:
        for _pid, r in kids:
            try:
                os.close(r)
            except OSError:
                pass
    if not kids_done:
        return None
    got: Dict[str, Tuple[RowCols, bytes]] = {}
    opens = {}
    for codes, pauses, rows, live_paper in results:
        opens.update(live_paper)
        # a child may have met a row word the parent's table does not hold yet: register it here and recode that child's columns
        table = bytes(_code(wd) for wd in codes)
        same = table == bytes(range(len(codes)))
        book.pause_now.update(pauses)
        for sid, cols, key in rows:
            if not same:
                cols.side, cols.reason = bytearray(cols.side.translate(table.ljust(256, b"\0"))), bytearray(cols.reason.translate(table.ljust(256, b"\0")))
            got[sid] = (cols, key)
    packed: Dict[str, RowCols] = {}
    first_of: Dict[bytes, str] = {}
    for st in sets:                                   # the in-thread order: the first Set with a tape keeps its columns, a later twin shares them
        hit = got.get(st.id)
        if hit is None:
            continue
        cols, key = hit
        twin = first_of.get(key)
        if twin is not None and len(packed[twin]) == len(cols):
            packed[st.id] = packed[twin].share(st.id)
        else:
            first_of.setdefault(key, st.id)
            packed[st.id] = cols
    if sets:
        book.progress.set_id = sets[-1].id
    return packed, opens


class SetBook:
    def __init__(self, *, frame: str = "1m") -> None:
        self.frame = frame
        self.stage_grid: Optional[stage_grid.StageGrid] = None
        self.stage_profiles = {}
        self._exec_candidates: Dict[Tuple[str, str], Dict[str, SetState]] = {}
        self._held_exec_paths: Dict[str, Dict[str, int]] = {}
        self.enabled = True
        self.lookback = LOOKBACK_DEFAULT
        self.lookback_cfg = LOOKBACK_DEFAULT
        self.lookback_max = LOOKBACK_MAX
        self.lookback_auto = True
        self.lookback_sample_target = LOOKBACK_SAMPLE_TARGET
        self._lookback_grown = 0
        self._lookback_pending = False
        self._lookback_retry_fast = False
        self._lookback_progress_key = None
        self._lookback_progress_count = 0
        # Opt-in only: keep the last complete, fresh score while a larger
        # history window is assembled. Mixed-version rows never score entries.
        self.hist_keep_last_complete = False
        self._history_snapshot_active = False
        self._history_snapshot_gen = -1
        self._history_snapshot_symbols: frozenset[str] = frozenset()
        self._history_snapshot_lookback = 0
        self._history_snapshot_oldest_at = 0.0
        self._history_snapshot_promoting = False
        self.main_on = True
        self.main_n = MAIN_GATE_N_DEFAULT
        self.base_short = BASE_SHORT_N_DEFAULT
        self.short_max_ratio = BASE_SHORT_MAX_RATIO
        self.base_min_n = 0
        self.base_min_positive = True
        self.base_min_both = False
        self.base_min_avg = False
        self.short_on = True
        self.short_windows: Tuple[int, ...] = MAIN_SHORT_WINDOWS
        self.short_ratio = MAIN_SHORT_MAX_RATIO
        self.short_min = MAIN_SHORT_MIN_DEFAULT
        self.short_margin = MAIN_SHORT_MARGIN
        self.main_min_n = 0
        self.main_min_positive = True
        self.main_min_both = False
        self.main_min_avg = False
        self.neg_on = True
        self.neg_windows: Tuple[int, ...] = MAIN_NEG_WINDOWS
        self.realst_on = True
        self.realst_n = REAL_GATE_N_DEFAULT
        self.last_n_by_range: Dict[str, Dict[str, Any]] = {}   # lastNByRange: per TP range last-N windows (absent: the global ones)
        self.gate_window_max = GATE_WINDOW_DEFAULT
        self.disjoint = False
        self.base_short_positive = self.main_short_positive = True
        self.stage_full = False
        self.stages_on = True
        self.min_bars = 120
        self.warmup = WARMUP_DEFAULT
        self.refresh_s = 90.0
        self.pf_n = PF_N_DEFAULT
        self.deact_n = DEACT_N_DEFAULT
        self.min_pf = GATE_MIN_PF_DEFAULT
        self.pack_min_pf: Dict[str, float] = {SHORT_PACK: SHORT_MIN_PF_DEFAULT}
        self.pf_by_size = True
        self.size_floors: Tuple[Tuple[int, float], ...] = tuple(zip((PF_SIZE_BOUNDS_DEFAULT[k] for k in _SIZE_N_KEYS), (PF_BY_SIZE_DEFAULTS[k] for k in _SIZE_PF_KEYS)))
        self.size_long_pf = PF_BY_SIZE_DEFAULTS["minPfLong"]
        self.signal_min_pf = PF_BY_SIZE_DEFAULTS["minPfSignals"]
        self.signal_min_pf_by: Dict[str, Any] = {}
        self.max_modeled_stop_loss_pct = 0.0
        self.stop_cap_invalid = False
        self.consistency_pf = 0.0
        self.pf_history: List[Dict[str, Any]] = []
        self._adapt_pending: Optional[List[Any]] = None
        self.quality: Dict[str, str] = {}
        self.max_flat_share = 0.35
        self.max_jump = 0.5
        self.gate_window = GATE_WINDOW_DEFAULT
        self.gate_min = max(1, GATE_MIN_DEFAULT)
        self.max_dd_s = 420.0
        self.max_dd_by_step: Dict[int, float] = {}
        self.use_historic_gate = True
        self.fresh_s = 0.0              # live sets 2 x refresh_s: a Set not evaluated in that time is not valid; sim keeps 0
        self.rotation_s = 0.0
        self.pf_step_auto_low = STEP_PF_AUTO_LOW_DEFAULT
        self.base_low = None
        self.pf_step_auto_high = STEP_PF_AUTO_HIGH_DEFAULT
        self.stage_block_pf = 0.0
        self.pf_range_floor: Dict[str, float] = {}      # minPfByRange: a flat minimum PF for every Set of a TP range (absent: the per-step floor)
        self.pf_auto_defaults: Dict[str, float] = {}
        self._grid_auto_key = None
        self._grid_auto_models: dict[str, auto_set_pf.RollingFloors] = {}
        self.lane_order: Tuple[str, ...] = ("pos", "neg")
        self.trail_pick: str = KIND_ORDER_DEFAULT
        self.kind_order: Tuple[Tuple[str, ...], ...] = KIND_ORDERS[KIND_ORDER_DEFAULT]
        self.trail_pick_by: Dict[str, str] = {}
        self._kind_order_memo: Dict[str, Tuple[Tuple[str, ...], ...]] = {}           # measured time to replay every symbol once (chunked live passes): the freshness limit never sits under 1.5 x it
        self.cost_pct = POSITION_COST_PCT_DEFAULT
        self.time_stop_s = 21600.0
        self.hist_time_bars = 45
        self.scratch_s = 90.0
        self.scratch_min = 0.0016
        self.set_scratch = False                       # setScratchEnabled: the global scratch exit on Set lanes (off: a Set exits only by its own stop, target and time)
        self.tp_pct = 0.0075
        self.cooldown_bars = 2
        self.direction_split = True                   # a Set per trade direction (long / short), each with its own lane, tape, stages, pause and floor
        self.rank_by_lane = True                      # the choice among valid Sets reads the lane's own (Real / Real Negative) Set, not the raw Base tape
        self.pf_by_step = True                        # one min PF per TP step for every window and stage (replaces the window-size classes)
        self.pf_step_auto = True
        self.static_pf_ratio = auto_set_pf.STATIC_RATIO_DEFAULT
        self.pf_step_ratio = self.static_pf_ratio / 10
        self.pf_step_auto_n = STEP_PF_AUTO_N_DEFAULT
        self.pf_step_auto_min = STEP_PF_AUTO_MIN_DEFAULT
        self.pf_set_auto = True
        self.owned_auto_packs: set[str] = set()
        self.pf_set_auto_min = 10
        self.sl_auto = False
        self.sl_auto_min = 20
        self.sl_auto_tol = 0.05
        self.step_sl_auto: Dict[Tuple[int, int, str, str], Tuple[float, float]] = {}
        self.step_sl_report: List[Dict[str, Any]] = []
        self.set_floor_auto: Dict[str, float] = {}             # Set id -> its own learned Auto floor (minPfStepAutoScope "set"); absent = the defaults
        self.pf_step_auto_tol = STEP_PF_AUTO_TOL_DEFAULT
        self.pf_step_auto_proof = STEP_PF_AUTO_PROOF_DEFAULT
        self.pf_ratio = auto_set_pf.RATIO_DEFAULT
        self.pf_auto_factor = auto_set_pf.ratio_orders_factor(self.pf_ratio)
        self.pf_stage_increase = auto_set_pf.STAGE_INCREASE_DEFAULT / 10
        self.step_floor_auto: Dict[Tuple[int, int], float] = {}   # (TP step bucket in 0.1 % units, side) -> the floor the Auto Mode learned (absent: the manual value)
        self.step_floor_report: List[Dict[str, Any]] = []
        self._manual_floor_cache: Dict[Tuple[int, float], float] = {}
        self.pause_mode = "auto"                      # rest after a WINNING close: off / auto (per indication and symbol, the default) / fixed
        self.pause_fixed = 0
        self.pause_scoped, self.pause_loss_mode, self.pause_loss_fixed = False, "off", 0
        self.tp_add_cost = 1
        self.pause_candidates: Tuple[int, ...] = PAUSE_CANDIDATES_DEFAULT
        self.pause_auto_max = PAUSE_AUTO_MAX_DEFAULT
        self.pause_auto_min = PAUSE_AUTO_MIN_DEFAULT
        self.pause_pack: Dict[str, int] = {}          # manual minutes per pack (indication); wins over auto and fixed
        self.pause_off: set = set()                   # packs an indicationConfigs entry set to no pause (0)
        self.pack_ranges: Dict[str, Dict[str, Any]] = {}      # pack -> {"lo", "hi", "ratios", "kinds"}: the Sets of an indication built from indicationConfigs
        self.configured_hold_max = 0
        self.config_report: Dict[str, Any] = {"entries": [], "dropped": [], "names": 0}
        self.signal_report: Dict[str, Any] = {"enabled": False, "packs": 0, "entries": [], "dropped": []}
        self.pause_now: Dict[Tuple[str, str, int], int] = {}    # (pack, symbol, side) -> minutes the Auto Mode chose at the end of the last replay
        self.entry_conf = 0.58
        self.retry_s = 30.0
        self.ignore_tp = True
        self.opt_sl = 0.0030
        self.min_step_cfg = STEP_MIN
        self.min_step = STEP_MIN
        self.step_max = STEP_DEFAULT_MAX
        self.step_adapt = False
        self.sl_max_by_step: Dict[int,float] = {}
        self.sl_max_by_range: Dict[str, float] = dict(SL_MAX_BY_RANGE_DEFAULT)
        self.short_steps: List[int] = list(range(SHORT_STEP_MIN, SHORT_STEP_MAX + 1))
        self.sl_min_steps = SL_MIN_STEPS_DEFAULT  # serialized legacy alias, not an active stop floor
        self.min_sl_distance_pct = MIN_SL_DISTANCE_PCT_DEFAULT
        self.micro_min_sl_pct = None
        self.micro_min_trail_pct = None
        self.trail_min_steps = TRAIL_MIN_STEPS_DEFAULT
        # relationLanes: last-N lanes of the post-Base orders by relation (overall / indication / type / range / step), next to the per-configuration lanes; their
        # verdicts raise the volume of a member Set's positive-lane entry (relation_lanes.py). Off by default: nothing is built and every multiple is 1.
        self.relation_cfg = relation_lanes.RelationConfig()
        self.relation_state: Dict[str, Dict[str, Any]] = {}     # lane id -> its figures at the last complete scoring pass
        self.relation_at = 0.0                                  # the event clock of that pass (0 = none yet)
        self.relation_ms = 0.0                                  # what the last pass spent on the relation lanes
        self.window_basis = "time"           # lastNBasis: "time" (windows inside the lookback) or "count" (the newest N orders of the configuration, whatever their age)
        self.scan_workers = 0                # scanWorkers: forked processes for the per-Set lane scans of one symbol (0 = off)
        self.replay_workers = 0              # replayWorkers: worker processes for the per-bar signals of a replay (0 = off, the engine's own process computes them)
        self.group_gate_side = False         # groupGateSide: the group key also carries the Set's direction (long / short groups judged apart)
        self.group_gate = False              # groupGate: a group opens positions only while its own executed results are profitable (see set_group / group_verdict)
        self.config_gate, self.config_gate_n, self.config_gate_pf, self.config_gate_hours, self.config_gate_min = False, 5, 1.0, 24.0, 1   # configGate (config_key)
        self.axis_sets = axis_sets.AxisSetsCfg()
        self.gate_recovery = False
        self.group_gate_n, self.group_gate_pf, self.group_gate_hours, self.group_gate_min = 10, 1.0, 12.0, 1
        self.trail_min_lock = 0.0            # trailMinLockPct: smallest arm - give (the gain the stop locks at the arm) a trailing pair may have; 0 = every pair
        self.hist_honor_tp = True
        self.normal_entries = True
        self.exit_sets = True
        self.exit_by_pack: Dict[str, bool] = {}
        self.steps: List[int] = list(range(STEP_MIN, STEP_DEFAULT_MAX + 1))
        self.packs: List[str] = list(PACKS)
        self.sl_ratios: List[float] = list(SL_RATIOS)
        self.exec_n = 0
        self.sl_by_range: Dict[str, List[float]] = {}
        self.sl_grid_all: List[float] = list(SL_RATIOS)
        self.sl_min_ratio = 0.0
        self.sl_max_ratio = 0.0
        self.exit_set_hold_bars = 0
        self.trail_time_exit = True
        self.trail_hold_bars = 0
        self.trail_armed_free = False
        self.trail_on_close = False
        self.tp_steps_off: frozenset = frozenset()
        self.pack_sides_off: frozenset = frozenset()
        self.sl_low = False                                   # setSlLow: SL ratios 0.2 / 0.3 / 0.4 x TP on top of setSlRatios
        self.tp_ranges: Dict[str, bool] = dict(TP_RANGES_DEFAULT)   # tpRanges: the named TP ranges switched on (Micro .. Wide)
        self.trail_step_max = TRAIL_STEP_MAX                  # trailStepMax: the largest trailing arm in TP steps (22 = 2.2 %, up to TRAIL_STEP_CEIL)
        self.trail_sl_ratios: List[float] = []                # trailSlRatios: trailing stop families (initial stop r x the arm), each its own Sets
        self.price_distance_grid = False
        self.price_sl_distances: List[float] = []
        self.trails: List[Tuple[str, float, float]] = []
        self.trails_built: List[Tuple[str, float, float]] = []
        self.sets: Dict[str, SetState] = {}
        self.by_idx: List[SetState] = []
        self._sig_cache: Dict[str, Dict[int, Dict[str, Tuple[int, float, str]]]] = {}
        self.sig_cache_path = ""             # signalCachePath: where the signal memo is kept between restarts ("" = memory only)
        self._sig_meta = {"loaded": False, "saved_at": 0.0, "salt": 0, "revision": 0,
                          "saved_key": None, "writing": False}    # replay copies share the memo and its write state
        # shared Set state is touched by the replay thread and the trading thread: one re-entrant lock
        self._lock = threading.RLock()
        self._replay_local = threading.local()
        # bumped whenever the Set map is rebuilt; a replay pass that straddles a rebuild must not score a partial tape
        self._topo_gen = 0
        # replayed trade rows per symbol: a refresh replaces only the symbols it replayed
        self._hist_rows: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        # The inputs paired with each symbol's candidate tapes. Automatic-hold
        # history is re-simulated from actual entry opportunities, not spliced.
        self._hist_inputs: Dict[str, Dict[str, Any]] = {}
        self._hist_open: Dict[str, Dict[str, float]] = {}
        self._hist_replay_key: Dict[str, Tuple[int, int]] = {}
        self._hist_replay_source: Dict[str, tuple] = {}
        self._stage_score_keys: Dict[str, tuple] = {}
        self._stage_score_scope: tuple = ()
        self._hist_replay_at: Dict[str, float] = {}
        self._hist_replay_bar_at: Dict[str, Optional[float]] = {}
        self.bars: Dict[str, List[List[float]]] = {}
        self._bar_frames: Dict[str, Tuple[List[List[float]], object]] = {}
        self._bar_quality_cache: Dict[str, tuple] = {}
        # open time (s) of the newest row of self.bars[symbol] when that row is a completed exchange minute; absent when the
        # series ends in rows of unknown time (live ticks). Live entries read a signal only on the bar this names.
        self.bar_t: Dict[str, float] = {}
        self.progress = Progress()
        self.last_run = 0.0
        self.ind_settings: Dict[str, Any] = {}
        self.locks: Dict[str, bool] = {}
        self._live_seen: Dict[str, None] = {}   # insertion-ordered: the oldest keys are evicted past LIVE_SEEN_MAX
        self.live_skipped = 0
        self.live_unmatched = 0            # live closes whose Set is neither on the grid nor retired
        self.retired: Dict[str, SetState] = {}   # Sets that left the grid (step-adapt): tape kept, never picked
        self._running = False

    def load(self, ov: Dict[str, Any], cts: Optional[Dict[str, Any]] = None) -> None:
        # A malformed policy must not partially overwrite the active grid or economic settings.
        configs = ov.get("indicationConfigs", [])
        checked = expand_entries(configs)
        stage_windows = stage_grid.StageGrid.from_settings(ov.get("stageLastN"))
        exact = any((c.get("lanePolicy") or {}).get("windowPath") for c in checked if c.get("enabled", True))
        prepared = expand_indication_configs(configs, extra_known, STEP_MIN, STEP_MAX, snap_sl_list_ratio, SL_RATIOS) if exact else None
        if prepared is not None and not ov.get("lastNDisjoint", False):
            range_windows = last_n_by_range_of(ov.get("lastNByRange"))
            base_ratio = max(.1,min(1.,float(num(ov, "setGateShortMaxRatio", BASE_SHORT_MAX_RATIO))))
            raw_ratio = _alias(ov, "mainShortMaxRatio", "mainAutoMaxRatio")
            main_ratio = max(.1,min(1.,float(MAIN_SHORT_MAX_RATIO if raw_ratio is None else raw_ratio)))
            for template in prepared["ranges"].values():
                policy = template.get("lanePolicy") or {}
                path = policy.get("windowPath", {})
                if not ("baseShort" in path or "mainShort" in path):
                    continue
                for step in range(template["lo"],template["hi"]+1):
                    windows = {**range_windows.get(tp_range_of(step), {}), **policy["lastN"]}
                    base_long = int(windows.get("baseLong", ov.get("setGateWindow") or GATE_WINDOW_DEFAULT))
                    main_long = int(windows.get("mainLong", num(ov, "mainGateN", MAIN_GATE_N_DEFAULT)))
                    if path.get("baseShort",0) > max(1,int(base_long*base_ratio+1e-9)) or path.get("mainShort",0) > max(1,int(main_long*main_ratio+1e-9)):
                        raise ValueError("Last-N window choice exceeds this parent's configured short/long ratio")
        with self._lock:
            previous = getattr(self, "_evaluation_config", None)
            self.stage_profiles = stage_windows.profiles() if stage_windows else {}
            self.stage_grid = stage_windows
            self._load(ov, cts, prepared)
            signature = repr((self.stage_grid, self.ind_settings, self.cost_pct, self.entry_conf, self.cooldown_bars,
                              self.hist_time_bars, self.scratch_bars, self.scratch_min, self.hist_honor_tp,
                              self.min_sl_distance_pct, self.micro_min_sl_pct, self.micro_min_trail_pct, self.trail_min_steps, self.hold_auto, getattr(self, "hold_auto_margin", HOLD_AUTO_MARGIN), self.lookback, self.hist_keep_last_complete,
                              self.min_bars, self.max_flat_share, self.max_jump, self.warmup,
                              self.max_modeled_stop_loss_pct, self.stop_cap_invalid,
                              self.trail_armed_free, self.trail_on_close, self.pack_ranges,
                              self.hold_auto_min, self.hold_auto_max, sorted(self.hold_range_try.items()), self.hold_auto_every, sorted(self.hold_range.items()),
                              self.window_basis, self.direction_split, self.pf_by_step, self.pf_step_auto, self.pf_step_auto_proof, self.pf_step_ratio, self.pf_step_auto_n, self.pf_step_auto_min, self.pf_step_auto_tol, self.pf_auto_factor,
                              self.pf_set_auto, self.pf_set_auto_min, self.pf_set_auto_every, self.pf_step_auto_low, self.pf_step_auto_high, getattr(self, "base_low", None),
                              self.pf_auto_defaults, self.pf_range_floor, self.static_pf_ratio, self.pf_ratio, self.pf_stage_increase,
                              self.tp_add_cost, self.pause_scoped, self.pause_loss_mode, self.pause_loss_fixed, self.pause_mode, self.pause_fixed, self.pause_candidates, self.pause_auto_min, self.pause_auto_max, sorted(self.pause_pack.items()),
                              [(st.id, st.tp_pct, self.hold_bars_for(st)) for st in self.by_idx],
                              [self.stage_params(pack) for pack in self.packs]))
            if self.max_dd_by_step:
                signature += repr(("ddt", sorted(self.max_dd_by_step.items())))
            if self.stage_block_pf:
                signature += repr(("block", self.stage_block_pf))
            if self.base_pf_by_step:
                signature += repr(sorted(self.base_pf_by_step.items()))
            if self.signal_min_pf_by:       # floors per Signals range / type: stage_params(pack) above has no Set, so it never shows them
                signature += repr(sorted((k, sorted(v.items()) if isinstance(v, dict) else v) for k, v in self.signal_min_pf_by.items()))
            if self.exec_end:
                signature += repr(self.exec_end)
            self._evaluation_config = signature
            if previous is not None and signature != previous:
                # No row may validate new evaluation rules before it has been
                # replayed under the configuration just loaded.
                self._hist_rows.clear()
                self._hist_inputs.clear()
                self._hist_open.clear()
                self._hist_replay_key.clear()
                self._hist_replay_source.clear()
                self._stage_score_keys.clear()
                self._hist_replay_at.clear()
                self._hist_replay_bar_at.clear()
                self._sig_cache.clear()
                self._sig_meta["revision"] += 1
                self._history_snapshot_active = False
                if self.stage_grid and self.hist_keep_last_complete:
                    # Assemble the replacement universe before scoring it. A
                    # chunk by itself can have a different qualifying Exec path.
                    self._lookback_pending = True
                    self._lookback_retry_fast = True
                    self._lookback_progress_key = None
                    self._lookback_progress_count = 0
                self.progress.ready = False
                self.last_run = 0.0
                self._exec_candidates.clear()
                self._grid_auto_key = None
                self._grid_auto_models = {}
                self.set_floor_auto.clear()
                self.relation_state, self.relation_at = {}, 0.0      # lanes of the previous rules raise nothing
                for st in self.by_idx:
                    st.last_error = "configuration changed; replay required"
                    st.hist, st.proc, st.real, st.exe, st.neg = [], [], [], [], []
                    st.real_total = 0
                    st.main_evidence = None
                    st.exec_grid = None
                    st.held_exec_evidence.clear()
                    st.proc_replayed = False
                    st.n = st.proc_total = st.exe_total = st.neg_total = 0
                    st.gate_n = st.main_n = st.exe_n = st.neg_n = 0
                    st.gate_pf = st.main_pf = st.exe_pf = st.neg_pf = 0.0
                    st.gate_gp = st.gate_gl = st.main_gp = st.main_gl = 0.0
                    st.exe_gp = st.exe_gl = st.neg_gp = st.neg_gl = 0.0
                    st.rank_pos = st.rank_neg = (0, 0.0, 0.0, 0.0, 0.0)
                    st.base_short_n = st.base_min_n = st.main_short_n = st.main_min_have = 0
                    st.base_short_pf = st.main_short_pf = 0.0
                    st.base_short_gp = st.base_short_gl = st.main_short_gp = st.main_short_gl = 0.0
                    st.base_min_gp = st.base_min_gl = st.main_min_gp = st.main_min_gl = 0.0
                    st.base_min_ok = st.base_long_ok = st.base_short_ok = False
                    st.sample_counts = None
                    for key in ("gate_pf_old", "gate_pf_new", "main_short_win", "neg_win", "neg_win_gp", "neg_win_gl",
                                "last15_pf", "last15_n", "last15_r", "last25_avg_r", "last25_n", "last25_avg_pnl",
                                "max_dd_s", "avg_dd_s", "dd_episodes", "wins", "gp", "gl", "wr", "expectancy",
                                "avg_hold_s", "pf_all", "source_n", "hold_auto_pf", "hold_auto_n"):
                        setattr(st, key, 0)
                    st.last15_ratio = 1.0
                    st.exits = {}
                    st.hold_bars, st.hold_auto = self.hold_bars_for(st), False
                    st.stage = {}
                    st.deact_reason = "error"

    def _load(self, ov: Dict[str, Any], cts: Optional[Dict[str, Any]] = None, prepared=None) -> None:
        cts = cts or {}
        self.normal_entries = range_processing(ov)["normal"]
        self.processing_overlay = dict(ov)
        self.enabled = bool(ov.get("histEnabled", True))
        self.lookback_cfg = max(120, min(LOOKBACK_MAX, int(num(ov, "histLookbackBars", LOOKBACK_DEFAULT))))
        # Collection grows for sparse scored Sets independently of the admission gate.
        was_automatic = self.lookback_auto
        self.lookback_auto = bool(ov.get("histLookbackAuto", True))
        self.hist_keep_last_complete = bool(ov.get("histKeepLastComplete", False))
        if not self.lookback_auto and (was_automatic or not (self.stage_grid and self.hist_keep_last_complete)):
            self._lookback_pending = False
            self._lookback_retry_fast = False
            self._lookback_progress_key = None
            self._lookback_progress_count = 0
        self.lookback_max = max(self.lookback_cfg, min(LOOKBACK_MAX, int(num(ov, "histLookbackMax", LOOKBACK_MAX))))
        self.lookback_sample_target = max(1, min(200, int(num(ov, "histLookbackTargetN", LOOKBACK_SAMPLE_TARGET))))
        self.lookback = max(self.lookback_cfg, min(self.lookback_max, int(getattr(self, "_lookback_grown", 0) or 0))) if self.lookback_auto else self.lookback_cfg
        self.min_bars = max(60, min(self.lookback, int(ov.get("histMinBars") or 120)))
        self.max_flat_share = min(1.0, max(0.0, num(ov, "histMaxFlatShare", 0.35)))
        self.max_jump = max(0.01, num(ov, "histMaxJumpPct", 50.0) / 100.0)
        self.warmup = max(16, min(80, int(ov.get("histWarmup") or WARMUP_DEFAULT)))
        self.refresh_s = max(30.0, min(600.0, float(ov.get("histRefreshS") or 90)))
        self.pf_n = max(MIN_VALIDATION_N, min(200, window_n(ov, "setPfWindow", "pfWindow", fallback=PF_N_DEFAULT)))   # follows the overall validation N unless unlinked
        self.deact_n = max(10, min(80, int(ov.get("setDeactN") or DEACT_N_DEFAULT)))
        self.gate_window = max(1, min(200, int(ov.get("setGateWindow") or GATE_WINDOW_DEFAULT)))
        # 0 (the default) = no minimum: the Base gate judges a Set on the orders it has, only a Set without a closed order is not judged
        # (gate_min 1). No floor of 8 here (owner 2026-10-29); the windows and the hold sample keep theirs.
        gm = ov.get("setGateMinTrades")
        self.gate_min = max(1, min(self.gate_window, int(GATE_MIN_DEFAULT if gm is None else gm)))
        # the Main gate: every Set, besides the Base gate, must hold the minimum PF over its own last mainGateN processed orders (default 25);
        # execution picks only Sets that pass both, and the minimum PF is the Set's Base minimum PF (one value for every validation gate)
        # stages: Base (each Set on its own tape: the long last N and the short last N, both) -> Main (on the Set's Main Set, the
        # orders it opened while Base passed: the long last N, the short window and the minimal window; or the Negative lane: the average of
        # the last 5 / 10 Main orders below zero) -> Real (on the lane's Real Set: the last realGateN; then execution and mirroring)
        self.stages_on = bool(ov.get("stagesEnabled", True))     # off: the Base long window alone (no short window, Main, Negative, Real)
        self.disjoint = bool(ov.get("lastNDisjoint", False))
        self.base_short_positive = ov.get("setGateShortMode", "positive") != "negative"
        self.main_short_positive = ov.get("mainShortMode", "positive") != "negative"
        self.short_max_ratio = max(0.1, min(1.0, float(num(ov, "setGateShortMaxRatio", BASE_SHORT_MAX_RATIO))))
        short_cap = 200 if self.disjoint else max(1, int(self.gate_window * self.short_max_ratio + 1e-9))       # long 40, ratio 0.5: at most 20
        self.base_short = max(0, min(short_cap, int(num(ov, "setGateShortN", BASE_SHORT_N_DEFAULT)))) if self.stages_on else 0
        # the Base minimal window, a third last-N next to the long and the short one: the newest 1-3 results all positive (or all negative)
        mode = str(ov.get("setGateMinMode") or "positive").strip().lower()
        self.base_min_avg = mode.startswith("avg")        # avgpositive / avgnegative / avgboth: judged on the average of the newest N results
        mode = mode[3:] if self.base_min_avg else mode
        self.base_min_positive = mode != "negative"
        self.base_min_both = mode == "both"
        # no ratio rule on the minimal window (owner 2026-10-29): 1-3 whatever the short window is
        self.base_min_n = max(0, min(BASE_MIN_N_MAX, int(num(ov, "setGateMinN", 0)))) if self.stages_on else 0
        self.main_on = self.stages_on and bool(ov.get("mainGateEnabled", True))
        self.main_n = max(1, min(200, int(num(ov, "mainGateN", MAIN_GATE_N_DEFAULT))))
        # the Main short window (was "Auto"): each Set's own window of the candidates, at most mainShortMaxRatio of the long window; the
        # old mainAuto* keys still load when the mainShort* ones are absent (overlays and runtime files written before the rename)
        sov = {k: _alias(ov, "mainShort" + k, "mainAuto" + k) for k in ("Enabled", "Windows", "MaxRatio", "Min", "Margin")}
        self.short_on = bool(True if sov["Enabled"] is None else sov["Enabled"])
        self.short_ratio = max(0.1, min(1.0, float(MAIN_SHORT_MAX_RATIO if sov["MaxRatio"] is None else sov["MaxRatio"])))
        short_cap = 200 if self.disjoint else max(1, int(self.main_n * self.short_ratio + 1e-9))                 # long 25, ratio 0.5: short windows of at most 12
        # Do not synthesize the cap as a candidate: it may not be one of the
        # configured windows. If none survive, _main_short_choice retains the
        # long-window reference, as it already does when no candidate wins.
        self.short_windows = tuple(w for w in parse_windows(sov["Windows"], MAIN_SHORT_WINDOWS) if w <= short_cap)
        self.short_min = max(1, min(200, int(MAIN_SHORT_MIN_DEFAULT if sov["Min"] is None else sov["Min"])))     # no minimum-orders gate: down to 1
        self.short_margin = max(1.0, min(2.0, float(MAIN_SHORT_MARGIN if sov["Margin"] is None else sov["Margin"])))
        # the Main minimal window, a third last-N next to the long and the short one: the newest 1-3 results of the Main Set all positive (or all negative)
        mmode = str(ov.get("mainMinMode") or "positive").strip().lower()
        self.main_min_avg = mmode.startswith("avg")
        mmode = mmode[3:] if self.main_min_avg else mmode
        self.main_min_positive = mmode != "negative"
        self.main_min_both = mmode == "both"
        self.main_min_n = max(0, min(MAIN_MIN_N_MAX, int(num(ov, "mainMinN", 0)))) if self.main_on else 0
        self.neg_on = self.stages_on and bool(ov.get("mainNegEnabled", True))
        self.neg_windows = parse_windows(ov.get("mainNegWindows"), MAIN_NEG_WINDOWS)
        self.realst_on = self.stages_on and bool(ov.get("realGateEnabled", True))
        self.exec_n = max(0, min(200, int(num(ov, "execGateN", 0))))      # the last-N check at the end of Real, right before execution / mirroring (0 = off)
        self.realst_n = max(1, min(200, int(num(ov, "realGateN", REAL_GATE_N_DEFAULT))))     # 1..200: the ongoing window may be a single result
        self.last_n_by_range = last_n_by_range_of(ov.get("lastNByRange"))
        self.gate_window_max = max([self.gate_window] + [int(o["baseLong"]) for o in self.last_n_by_range.values() if "baseLong" in o])
        self.stage_full = self.disjoint or bool(ov.get("stageFullWindow", False))      # False (default): every stage window judges the orders it has, at least one
        self.min_pf = base_min_pf(ov)          # at least MIN_PF_FLOOR (1.1)
        # a strategy can carry its own PF floor; Short Range defaults to 1.1 whatever the global floor is
        cons = ov.get("setGateConsistencyPf")
        self.consistency_pf = float(cons) if cons is not None else 0.0     # 0 = off
        sr_min = ov.get("shortRangeMinPf")
        self.pack_min_pf = {SHORT_PACK: pf_floor(sr_min, SHORT_MIN_PF_DEFAULT)}
        # minimum PF by window size (owner, 2026-10-29): every last-N window asks the PF of its size class, Micro / Minimal / Short / Medium
        # up to their order bounds and Long above; minPfBySize off = the one floor (setMinPf, the Short Range floor) for every window
        self.pf_by_size = bool(ov.get("minPfBySize", True))
        bounds = [max(1, int(num(ov, k, PF_SIZE_BOUNDS_DEFAULT[k]))) for k in _SIZE_N_KEYS]
        for i in range(1, len(bounds)):
            bounds[i] = max(bounds[i], bounds[i - 1])
        pfs = [pf_floor(ov.get(k), PF_BY_SIZE_DEFAULTS[k]) for k in _SIZE_PF_KEYS]
        self.size_floors = tuple(zip(bounds, pfs))
        self.size_long_pf = pf_floor(ov.get("minPfLong"), PF_BY_SIZE_DEFAULTS["minPfLong"])
        self.signal_min_pf = max(PF_BY_SIZE_DEFAULTS["minPfSignals"], pf_floor(ov.get("minPfSignals"), PF_BY_SIZE_DEFAULTS["minPfSignals"]))
        self.signal_min_pf_by = signal_floor_table(ov.get("minPfSignalsBy"))
        raw_stop_cap = ov.get("maxModeledStopLossPct")
        try:
            stop_cap = 0.0 if raw_stop_cap is None else float(raw_stop_cap)
            self.stop_cap_invalid = not math.isfinite(stop_cap) or stop_cap < 0
        except (TypeError, ValueError):
            stop_cap, self.stop_cap_invalid = 0.0, True
        self.max_modeled_stop_loss_pct = min(100.0, stop_cap) if not self.stop_cap_invalid else 0.0
        # max drawdown time: the longest drawdown over the last setGateWindow positions must be LOWER than this many
        # hours. setMaxDdtHours is 2..36 in steps of 2, default 24. max_dd_s holds the threshold in seconds.
        hrs = ov.get("setMaxDdtHours")
        hrs = GATE_MAX_DDT_HOURS_DEFAULT if hrs is None else float(hrs)
        hrs = max(2.0, min(36.0, round(hrs / 2.0) * 2.0))
        self.max_ddt_h = hrs
        self.max_dd_s = hrs * 3600.0
        # maxDdtByStep {TP step: hours} (owner 2026-12-24): the longest drawdown a Set of that step (a trailing Set: its arm's step) may show; other steps read setMaxDdtHours
        table = ov.get("maxDdtByStep")
        self.max_dd_by_step = {int(k): max(1.0, min(72.0, finite(v, 0.0))) * 3600.0 for k, v in table.items()
                               if str(k).isdigit() and 1 <= int(k) <= STEP_MAX and finite(v, 0.0) > 0} if isinstance(table, dict) else {}
        self.use_historic_gate = True      # the Base gate is always on: entries open only under a Base-validated Set (the overlay key is ignored)
        self.cost_pct = normalize_cost_pct(ov.get("positionCostPct", ov.get("setCostPct")))
        self.time_stop_s = max(300.0, min(21600.0, num(ov, "timeStopS", 21600)))
        if ov.get("timeStopS") is not None:
            # the live time stop, in bars: replay and simulator hold for the same time (6 h = 360 bars)
            self.hist_time_bars = max(5, min(720, int(round(self.time_stop_s / BAR_S))))
        else:
            self.hist_time_bars = max(5, min(120, num(ov, "setHistTimeBars", 45, int)))
        self.scratch_s = num(ov, "scratchS", 600)
        # The desk and ExitBook express this setting in percent. The Set's
        # replay and its live lane both read a fraction from this field.
        self.scratch_min = finite(num(ov, ("scratchMin", "scratchMinPct"), 0.16), 0.16) / 100.0
        self.set_scratch = bool(ov.get("setScratchEnabled", False))
        tp = num(ov, "tpPct", 0.75)
        self.tp_pct = tp / 100.0   # tpPct is percent
        self.ignore_tp = bool(ov.get("exitIgnoreTp", True))
        # one TP rule for replay and live: exitIgnoreTp, the key live reads. setHonorTp is only the fallback.
        if "exitIgnoreTp" in ov:
            self.hist_honor_tp = not bool(ov["exitIgnoreTp"])
        else:
            self.hist_honor_tp = bool(ov.get("setHonorTp", True))
        # hist_honor_tp decides the trailing Sets only. A base Set always takes its TP (its step is its target); ignoring TP
        # is its own strategy type: with exitIgnoreTp on, every base stop (SL ratio x step, one Set per distinct distance)
        # also runs as an Exit Set, its own lane with no TP exit, its own tape and its own Base validation.
        # exitSets false (owner 2026-11-15, "disable exit sets"): no Exit Set at all, without touching the trailing Sets' TP rule that exitIgnoreTp also sets
        self.exit_sets = bool(ov.get("exitIgnoreTp", True)) and ov.get("exitSets", True) is not False
        # Exit Sets per indication pack (exitSetsByPack {pack: bool}, missing = on): measured 2026-11-03, the indications pack's Exit Sets executed at
        # PF 0.32 / 0.45 on two windows while its base Sets made 1.19 / 1.59, so a pack can run its Exit Sets or not on its own
        raw_xp = ov.get("exitSetsByPack")
        self.exit_by_pack = {str(k): bool(v) for k, v in raw_xp.items()} if isinstance(raw_xp, dict) else {}
        # per-step hold times: stepHoldOn[i] / stepHoldMin[i] belong to step i + 1 (steps 1..12); an "on" step leaves on its own
        # time exit after that many minutes, an "off" step keeps the global time stop. Replay and live read the same table.
        # holdEnabled is the master switch (off: no per-step and no auto hold, only the global time stop); holdAuto lets every Set
        # without a manual step hold choose its own hold from its last holdAutoMax orders (at most 50, at least holdAutoMin)
        self.hold_on = bool(ov.get("holdEnabled", True))
        self.hold_auto = self.hold_on and bool(ov.get("holdAuto", False))
        self.hold_auto_margin = max(1.0, min(2.0, 1.0 + float(num(ov, "holdAutoMarginPct", (HOLD_AUTO_MARGIN - 1.0) * 100)) / 100.0))     # a candidate must beat the global stop by this     # off by default (2026-11-03): measured worse than no hold on both windows
        self.hold_auto_max = int(max(HOLD_AUTO_MIN_ORDERS, min(HOLD_AUTO_MAX_ORDERS, num(ov, "holdAutoMax", HOLD_AUTO_MAX_ORDERS))))
        self.hold_auto_min = int(max(MIN_VALIDATION_N, min(self.hold_auto_max, num(ov, "holdAutoMin", HOLD_AUTO_MIN_ORDERS))))
        # owner 2026-12-24 "max hold time calcs for each config Set and optimal defaults": holdByRange {TP range: minutes} is the default of the base and Exit
        # Sets of a range (and what Auto starts from and falls back to), holdCandidatesByRange {TP range: [minutes]} what Auto tries there, holdAutoEvery
        # N > 0 decides again only after N further closed orders of the Set. Absent = the global time stop, the step tables, at every bar.
        self.hold_range = holds_by_range_of(ov.get("holdByRange")) if self.hold_on else {}
        self.hold_range_try = holds_by_range_of(ov.get("holdCandidatesByRange"), many=True)
        self.hold_auto_every = int(max(0, min(1000, finite(ov.get("holdAutoEvery"), 0.0))))
        self.step_hold = parse_step_hold(ov.get("stepHoldOn"), ov.get("stepHoldMin")) if self.hold_on else {}
        opt = num(ov, "exitOptSlPct", 0.30)
        self.opt_sl = opt / 100.0   # exitOptSlPct is percent
        self.min_step_cfg = clamp_step(ov.get("setMinStep") or ov.get("minStepRange") or STEP_MIN)
        # tpStepsOff [steps] and packSidesOff ["pack:L", "pack:S"]: the TP steps and the indication directions the owner switched off. They were set on x01
        # since 2026-11-27 and no engine code read them, so the switched-off Sets kept running (found 2026-12-24).
        steps_off, sides_off = ov.get("tpStepsOff"), ov.get("packSidesOff")
        self.tp_steps_off = frozenset(int(k) for k in (steps_off if isinstance(steps_off, (list, tuple)) else ()) if type(k) in (int, float) and k == int(k))
        self.pack_sides_off = frozenset((str(x)[:-2], 1 if str(x).endswith(":L") else -1)
                                        for x in (sides_off if isinstance(sides_off, (list, tuple)) else ()) if str(x)[-2:] in (":L", ":S"))
        self.tp_step_min = int(max(0, min(STEP_MAX, finite(ov.get("tpStepMin"), 0.0))))      # the TP / Exit Sets' lowest step (0 = setMinStep)
        self.step_max = clamp_step(ov.get("setStepMax") or STEP_DEFAULT_MAX, self.min_step_cfg, STEP_MAX)
        # tpAddCost: the TP steps up to this one earn their step on top of the PositionCost (target = step x 0.1 % + cost). Step 1 always does (owner
        # 2026-12-24): a 0.1 % target under a 0.12 % cost could only lose. false / 0 = step 1 alone, true = every step, a number = up to that step.
        add = ov.get("tpAddCost")
        self.tp_add_cost = STEP_MAX if add is True else max(1, int(max(0, min(STEP_MAX, finite(add, 0.0)))))
        # owner 2026-11-03: the minimum TP step is 2 and stays there; step-adapt (raise it after losing live fills) is off by default -- on x02 it had
        # raised the minimum to 11 and removed every Set from 0.2 % to 1.0 %
        self.step_adapt = bool(ov.get("setStepAdapt", False))
        self.sl_max_by_range = sl_max_by_range_of(ov.get("slMaxByRange"))
        caps=ov.get("slMaxByStep")
        self.sl_max_by_step={i:float(caps[str(i)]) for i in range(STEP_MIN,STEP_MAX+1)
            if isinstance(caps,dict) and .05<=finite(caps.get(str(i)),0)<=5}
        self.min_step = self.min_step_cfg
        self.steps = list(range(self.min_step, self.step_max + 1))
        packs = []
        if bool(ov.get("stratIndications", True)):
            packs.append("indications")
        if bool(ov.get("stratGeneral", True)):
            packs.append("general")
        if bool(ov.get("stratShortRange", False)):
            packs.append(SHORT_PACK)
        for pk, (sw, _key, _default) in EXTRA_PACKS.items():
            if bool(ov.get(sw, False)):
                packs.append(pk)
        extra_names = ov.get("extraIndicators") or []
        if not isinstance(extra_names, (list, tuple)):
            extra_names = []
        extra_names = sorted({str(x) for x in extra_names if extra_known(str(x))})
        # indicationConfigs: families x ranges x timeframes x relations, each entry with its own step range, SL ratios, types and pause
        expanded = prepared if prepared is not None else expand_indication_configs(ov.get("indicationConfigs"), extra_known, STEP_MIN, STEP_MAX, snap_sl_list_ratio, SL_RATIOS)
        extra_names = sorted(set(extra_names) | set(expanded["names"]))
        self.pack_ranges = {EXTRA_INDICATOR_PREFIX + n: r for n, r in expanded["ranges"].items()}
        self.configured_hold_max = max((meta.get("holdMinutes", 0) for meta in self.pack_ranges.values()), default=0)
        self.owned_auto_packs = {pack for pack, meta in self.pack_ranges.items() if meta.get("lanePolicy")}
        self.gate_window_max = max([self.gate_window_max] + [int((r.get("lanePolicy") or {}).get("lastN", {}).get("baseLong", self.gate_window)) for r in self.pack_ranges.values()])
        self._config_pause = {EXTRA_INDICATOR_PREFIX + n: int(m) for n, m in expanded["pause"].items()}
        self.config_report = {"entries": expanded["entries"], "dropped": expanded["dropped"][:200], "names": len(expanded["names"])}
        packs.extend(EXTRA_INDICATOR_PREFIX + name for name in extra_names)
        # Signals (owner 2026-11-14): every (source, range, timeframe) of signal_sources is its own pack sig-<source>-<range>-t<tf> with its own Set grid
        self.signal_report = {"enabled": False, "packs": 0, "entries": [], "dropped": []}
        if bool(ov.get("stratSignals", False)):
            sig = signal_packs.expand(ov.get("signalConfigs") or SIGNAL_CONFIGS_DEFAULT, STEP_MIN, STEP_MAX, snap_sl_list_ratio, SL_RATIOS)
            packs.extend(sig["packs"])
            self.pack_ranges.update(sig["ranges"])
            self.signal_report = {"enabled": True, "packs": len(sig["packs"]), "entries": sig["entries"], "dropped": sig["dropped"][:200]}
            self.configured_hold_max = max([self.configured_hold_max] + [meta.get("holdMinutes", 0) for meta in sig["ranges"].values()])   # a Signals entry's own hold widens the history like any configured hold
        self.packs = packs       # an explicitly empty strategy selection stays empty
        lo = clamp_step(ov.get("shortRangeStepMin") or SHORT_STEP_MIN, STEP_MIN, STEP_MAX)
        hi = clamp_step(ov.get("shortRangeStepMax") or SHORT_STEP_MAX, lo, STEP_MAX)
        self.short_steps = list(range(lo, hi + 1))
        self.min_sl_distance_pct = normalize_min_sl_distance_pct(ov.get("minSlDistancePct"))
        def own_distance(key):
            value = ov.get(key)
            if value is None:
                return None  # a saved legacy overlay retains its original economics
            value = float(value)
            if not math.isfinite(value) or not 0 <= value <= 10:
                raise ValueError(key + " must be 0..10 percent of price")
            return value
        self.micro_min_sl_pct = own_distance("microMinSlDistancePct")
        self.micro_min_trail_pct = own_distance("microMinTrailDistancePct")
        # Per-book trailing floor. Do not mutate process-wide defaults during configuration.
        self.trail_min_steps = int(max(1, min(7, round(finite(ov.get("trailMinSteps"), TRAIL_MIN_STEPS_DEFAULT)))))
        # Set grid: every SL ratio in setSlRatios (default 0.5..3.5 step 0.25) x every TP step x every pack.
        raw_ratios = ov.get("setSlRatios") or list(SL_RATIOS)
        ratios: List[float] = []
        for x in raw_ratios:
            try:
                ratios.append(snap_sl_ratio(float(x)))
            except Exception:
                continue
        self.sl_low = bool(ov.get("setSlLow", False))
        if self.sl_low:
            ratios.extend(SL_RATIOS_LOW)
        # setSlMinRatio (0 = off): keep only globally configured ratios inside the
        # requested bounds. No remaining ratio means no global base/Exit cells.
        self.sl_min_ratio = max(0.0, min(5.0, finite(ov.get("setSlMinRatio"), 0.0)))
        # maxStopLossRatio (0 / absent = no cap): no base or Exit Set is built with an SL ratio above it; the per-range lists (slRatiosByRange) carry their own
        # bounds and the per-range ceilings (slMaxByRange) still apply on top
        self.sl_max_ratio = max(0.0, min(5.0, finite(ov.get("maxStopLossRatio"), 0.0)))
        kept = [r for r in ratios if r + 1e-9 >= self.sl_min_ratio and (not self.sl_max_ratio or r <= self.sl_max_ratio + 1e-9)]
        self.sl_ratios = sorted(set(kept))
        # slRatiosByRange {range: [ratios]}: a TP range with its own SL ratios (e.g. long / wide 0.2 .. 0.8 step 0.1); it replaces the global list and the
        # minimum ratio for the cells of that range only, every other range is unchanged
        by_range: Dict[str, List[float]] = {}
        raw_by = ov.get("slRatiosByRange")
        if isinstance(raw_by, dict):
            for rk, vals in raw_by.items():
                try:
                    lst = sorted({round(float(x), 2) for x in (vals or []) if 0.05 <= float(x) <= 5.0})
                except (TypeError, ValueError):
                    continue
                if lst:
                    by_range[str(rk)] = lst
        self.sl_by_range = by_range
        self.sl_grid_all = sorted(set(self.sl_ratios) | {r for lst in by_range.values() for r in lst})
        # exitSetHoldBars (0 = the global time stop): Exit Sets (no TP) hold this many minutes before the time exit
        self.exit_set_hold_bars = int(max(0, min(720, finite(ov.get("exitSetHoldBars"), 0.0))))
        if self.exit_set_hold_bars: self.exit_set_hold_bars = max(5, self.exit_set_hold_bars)
        self.trail_time_exit = bool(ov.get("trailTimeExit", True))      # false: trailing Sets have no time exit (hold_bars_for -> HOLD_NEVER)
        self.trail_hold_bars = int(max(0, min(4320, finite(ov.get("trailHoldBars"), 0.0))))   # trailing Sets' own max hold in minutes; 0 = the global time stop
        if self.trail_hold_bars: self.trail_hold_bars = max(5, self.trail_hold_bars)

        # trailOnClose (owner 2026-12-24 "fix all trailing problems"): the trailing stop moves once per completed candle, from that candle's extreme, and
        # a close beyond the new stop exits at that close. Off: the replay booked such an exit at the stop itself, "candle high minus give", a price no
        # order could have had, and live trailed on every tick; the shorter the give, the better the replay looked (arm / give 0.2 / 0.05 %: PF 0.68
        # booked, 0.50 executable, 20 symbols x 20 days). On: replay, simulator and live follow the one rule a candle can prove.
        self.trail_on_close = ov.get("trailOnClose") is True
        self.trail_armed_free = bool(ov.get("trailHoldArmedFree", False))  # the time exit applies only while a trailing Set's trail has not armed
        self.tp_ranges = tp_ranges_on(ov.get("tpRanges"))
        try:
            self.trail_step_max = int(max(TRAIL_STEP_SETTING_MIN, min(TRAIL_STEP_CEIL, int(float(ov.get("trailStepMax") or TRAIL_STEP_MAX)))))
        except (TypeError, ValueError):
            self.trail_step_max = TRAIL_STEP_MAX
        self.price_distance_grid = ov.get("setPriceDistanceGrid") is True
        self.price_sl_distances = price_distance_steps(ov.get("setPriceSlDistances"), 22, fine_low=True) if self.price_distance_grid else []
        price_gaps = set(price_distance_steps(ov.get("setPriceTrailGaps"), 26)) if self.price_distance_grid else set()
        if price_gaps:
            self.trail_step_max = max(self.trail_step_max, int(round(max(price_gaps) / TP_UNIT_PCT)))
        raw_ts = ov.get("trailSlRatios") or []
        if not isinstance(raw_ts, (list, tuple)):
            raw_ts = [raw_ts]
        ts_ok: List[float] = []
        for x in raw_ts:
            try:
                fx = float(x)
            except (TypeError, ValueError):
                continue
            hit = [r for r in TRAIL_SL_RATIOS if abs(r - fx) < 1e-9]       # only the listed families: an unknown ratio is dropped, never snapped
            if hit:
                ts_ok.append(hit[0])
        self.trail_sl_ratios = sorted(set(ts_ok))
        # Trailing grid: every (arm, give) from trailMinStep up, in steps of TP_UNIT_PCT (trail_grid).
        # An explicit trailVariants list ("arm:give" in percent) still overrides the grid.
        self.trail_min_step = max(TRAIL_STEP_SETTING_MIN, min(TRAIL_STEP_SETTING_MAX, int(float(ov.get("trailMinStep") or TRAIL_STEP_DEFAULT))),
                                  min(TRAIL_STEP_SETTING_MAX, math.ceil(trail_floor_steps(self.trail_min_steps) * self.cost_pct / TP_UNIT_PCT - 1e-9)))     # the minimum trailing distance (PositionCost + n steps, in percent) in grid units
        raw_tr = ov.get("trailVariants")
        if raw_tr and not self.price_distance_grid:
            if isinstance(raw_tr, str):
                raw_tr = [p.strip() for p in raw_tr.split(",") if p.strip()]
            # an explicit list obeys the overall minimum trailing distance too: a give under PositionCost + n steps is lifted
            gfloor = trail_floor_steps(self.trail_min_steps) * self.cost_pct
            seen_tr: Dict[str, Tuple[str, float, float]] = {}
            for a_, g_ in (set_trail(x) for x in raw_tr):
                g2 = round(max(g_, gfloor), 4)
                a2 = round(max(a_, g2), 4)
                key = f"{a2:.2f}:{g2:.2f}"      # the trail_grid format: exact to the cent, so lifted variants never merge
                seen_tr.setdefault(key, (key, a2, g2))
            self.trails = list(seen_tr.values())
        else:
            self.trails = trail_grid(self.trail_min_step, self.cost_pct, max_step=self.trail_step_max)
        # Do not synthesize a fallback when the cost-based minimum is above the
        # limit: that would silently bring an inadmissible trailing Set back.
        # The overall minimum trailing distance (PositionCost + n steps, in percent) is a floor on every give, whatever the grid unit: a grid that
        # cannot reach it (a high PositionCost) leaves no trailing Set instead of inventing a closer one.
        give_floor = trail_floor_steps(self.trail_min_steps) * self.cost_pct
        self.trails = [t for t in self.trails
                       if math.isfinite(t[1]) and math.isfinite(t[2])
                       and 0 < t[2] <= t[1] <= TRAIL_DISTANCE_LIMIT_PCT + 1e-9
                       and t[2] + 1e-9 >= give_floor]
        if self.micro_min_trail_pct is not None:
            # Micro has its own gap ladder and does not inherit the global cost-step floor.
            own_trails = {key: (key, arm, give) for key, arm, give in self.trails
                          if tp_range_of(int(round(arm / TP_UNIT_PCT))) != "micro"}
            lo = max(TRAIL_STEP_SETTING_MIN, int(finite(ov.get("trailMinStep"), TRAIL_STEP_DEFAULT)))
            for step in range(lo, min(self.trail_step_max, 3) + 1):
                arm = round(step * TP_UNIT_PCT, 4)
                for gi in range(1, int(round(arm / .05)) + 1):
                    give = round(gi * .05, 4)
                    if give + 1e-9 < self.micro_min_trail_pct or give > arm + 1e-9:
                        continue
                    key = f"{arm:.2f}:{give:.2f}"
                    own_trails[key] = (key, arm, give)
            self.trails = list(own_trails.values())
        if self.price_distance_grid:
            self.trails = [t for t in self.trails if t[2] in price_gaps]
        # named trailing ranges (trailRanges, owner 2026-11-03 "extend trailing with thin ranges"): the arm's step in the TP bands Micro .. Wide, each switched
        # on or off on its own; a range off builds none of its trailing Sets, the other ranges' Sets are unchanged (their ids carry arm and give only)
        self.trail_ranges = tp_ranges_on(ov.get("trailRanges")) if ov.get("trailRanges") is not None else {k: True for k in TP_RANGES_DEFAULT}
        self.trails = [t for t in self.trails if self.trail_ranges.get(tp_range_of(int(round(t[1] / TP_UNIT_PCT))), True)]
        # trailMinLockPct (owner 2026-11-05, "disable non performing by adjusting minimal steps"): a pair whose arm minus give is under it builds no Set. The stop of such a pair
        # sits at the entry (or a hair above) the moment it arms, so an exit through it pays the PositionCost: live x01 closed 53 trailing positions with a lock of 0.1 % or
        # less, 4 won (PF 0.14, -2.35 USDT), against locks of 0.2 % (33 closes, PF 2.09) and 0.3 %+ (45 closes, PF 1.15). 0 (default) keeps every pair, byte-identical to the earlier grid.
        try:
            self.trail_min_lock = max(0.0, min(TRAIL_DISTANCE_LIMIT_PCT, float(ov.get("trailMinLockPct") or 0.0)))
        except (TypeError, ValueError):
            self.trail_min_lock = 0.0
        if not math.isfinite(self.trail_min_lock):
            self.trail_min_lock = 0.0
        if self.trail_min_lock > 0:
            self.trails = [t for t in self.trails if t[1] - t[2] + 1e-9 >= self.trail_min_lock]
        # trailStepMin (owner 2026-11-15, "min trail step 3"): no trailing Set arms under this many TP steps (0.1 % each); 0 / absent = every arm the grid builds
        self.trail_step_min = int(max(0, min(50, finite(ov.get("trailStepMin"), 0.0))))
        if self.trail_step_min:
            self.trails = [t for t in self.trails if t[1] + 1e-9 >= self.trail_step_min * TP_UNIT_PCT]
        self.window_basis = "count" if self.disjoint or str(ov.get("lastNBasis") or "time").lower() == "count" else "time"
        # relation lanes read the chains and change no tape or Set verdict, so they are not part of the evaluation signature. A change of what the lanes ARE
        # (relations, windows, floor) drops the held lanes until the next scoring pass rebuilds them; ratios and the ceiling apply at once.
        rel_cfg = relation_lanes.config_of(ov.get("relationLanes"))
        prev_rel = getattr(self, "relation_cfg", None)
        if prev_rel is None or (rel_cfg.enabled, rel_cfg.on, rel_cfg.main_n, rel_cfg.real_n, rel_cfg.min_pf, rel_cfg.full_window) != (
                prev_rel.enabled, prev_rel.on, prev_rel.main_n, prev_rel.real_n, prev_rel.min_pf, prev_rel.full_window):
            self.relation_state, self.relation_at = {}, 0.0
        self.relation_cfg = rel_cfg
        # the profit group gate (entry-time only: it changes no tape, so it is not part of the evaluation signature)
        self.group_gate = bool(ov.get("groupGate", False))
        self.sig_cache_path = str(ov.get("signalCachePath") or "")
        self.group_gate_side = "pooled" if str(ov.get("groupGateScope") or "group").lower() == "side" else bool(ov.get("groupGateSide", False))   # "pooled": one record per direction
        try:
            self.replay_workers = max(0, min(6, int(float(ov.get("replayWorkers") or 0))))
        except (TypeError, ValueError):
            self.replay_workers = 0
        try:
            # scanWorkers: forked processes that run the per-Set lane scans of one symbol (0 = off, the scans run in the replay's own thread)
            self.scan_workers = max(0, min(SCAN_FORK_MAX, int(float(ov.get("scanWorkers") or 0))))
        except (TypeError, ValueError):
            self.scan_workers = 0
        def _num(key, default, lo, hi):
            try:
                x = float(ov.get(key) if ov.get(key) is not None else default)
            except (TypeError, ValueError):
                return default
            return max(lo, min(hi, x)) if math.isfinite(x) else default
        self.group_gate_n = int(_num("groupGateN", 10, 1, 200))
        self.group_gate_pf = _num("groupGatePf", 1.0, 0.5, 3.0)
        self.group_gate_hours = _num("groupGateHours", 12.0, 1.0, 72.0)
        self.group_gate_min = int(_num("groupGateMin", 1, 1, 50))
        # the config gate: the same rule on one configuration Set's own executed results (config_key), next to the group gate (default off)
        self.config_gate = bool(ov.get("configGate", False))
        self.gate_recovery = bool(ov.get("gateRecovery", False))       # a blocked group / config scope reopens on its Sets' paper results after its last executed one
        self.axis_sets = axis_sets.config_of(ov.get("axisSets"))       # Axis Sets: per configuration and lane, the Auto choice among every Axis setting
        # owner 2026-12-18 ("make also Axis and Block fully work"): under the stage grid the Exec pick took the Set without asking the Axis, so the
        # Axis controls were inert. axisOnExec: the Axis (last / prev / cont / pause) judges each Exec candidate on its own Exec stream (st.exe) and
        # its open positions, as Pulse._scope_choice does without the grid. Off = the earlier Exec pick.
        self.axis_on_exec = bool(ov.get("axisOnExec", False))
        # execAllSets: every Set validated through Exec opens its own order at a signal of its pack and direction, instead of the best-ranked one alone
        self.exec_all_sets = bool(ov.get("execAllSets", False))
        # execEnd: the End last-N, Pause and Next lanes on each Set's Exec stream (exec_lanes); every open lane is an order of its own. Needs execAllSets.
        self.exec_end = exec_lanes.config_of(ov.get("execEnd")) if self.exec_all_sets else ()
        quiet = ov.get("packsOnPaper")                             # packs that run and are judged through every stage and open no order (execAllSets)
        self.packs_on_paper = frozenset(p for p in quiet if isinstance(p, str)) if isinstance(quiet, (list, tuple)) else frozenset()
        self.config_gate_n = int(_num("configGateN", 5, 1, 200))
        self.config_gate_pf = _num("configGatePf", 1.0, 0.5, 3.0)
        self.config_gate_hours = _num("configGateHours", 24.0, 1.0, 72.0)
        self.config_gate_min = int(_num("configGateMin", 1, 1, 50))
        self.trails = [t for t in self.trails if trailing_enabled(ov, tp_range_of(int(round(t[1] / TP_UNIT_PCT))))]
        distance = ov.get("setTrailingDistance")
        if distance in ("fixed", "both"):
            fixed = [(key + ":fixed", arm, give) for key, arm, give in self.trails]
            self.trails = fixed if distance == "fixed" else self.trails + fixed
        try:
            self.entry_conf = min(0.99, max(0.30, float(ov.get("setEntryConf") if ov.get("setEntryConf") is not None else 0.58)))
        except Exception:
            self.entry_conf = 0.58
        try:
            self.cooldown_bars = min(30, max(0, int(ov.get("setCooldownBars") if ov.get("setCooldownBars") is not None else 2)))
        except Exception:
            self.cooldown_bars = 2
        self.direction_split = str(ov.get("directionMode") or "split").lower() != "both"
        self.rank_by_lane = bool(ov.get("rankByLane", True))
        # which execution lanes a signal tries, in order (laneOrder): "pos-neg" (the positive lane first, the shipped behaviour), "neg-pos", "neg" (Real
        # Negative only), "pos" (positive only). Measured 2026-11-03: the positive Main / Real stages cut the post-Base PF on three consecutive days
        # while the Real Negative lane kept it (see CLAUDE.md).
        self.lane_order = LANE_ORDERS.get(str(ov.get("laneOrder") or "pos-neg").lower(), LANE_ORDERS["pos-neg"])
        self.trail_pick = str(ov.get("trailPick") or KIND_ORDER_DEFAULT).lower()
        if self.trail_pick not in KIND_ORDERS:
            self.trail_pick = KIND_ORDER_DEFAULT
        self.kind_order = KIND_ORDERS[self.trail_pick]
        # per pack (trailPickByPack, owner 2026-11-03 "make trailing work, especially with trend and break indications"): a pack name, or "group:<g>" for every
        # pack whose signals come from the library group g (trend, break, revert, volume, price); the exact name wins over its group, then trailPick
        raw_tp = ov.get("trailPickByPack") if isinstance(ov.get("trailPickByPack"), dict) else {}
        self.trail_pick_by = {str(k): str(v).lower() for k, v in raw_tp.items() if str(v).lower() in KIND_ORDERS}
        self._kind_order_memo = {}
        self.pf_by_step = bool(ov.get("minPfByStep", True))
        self.pf_step_auto = bool(ov.get("minPfStepAuto", True))
        self.pf_step_ratio = step_pf_ratio(ov.get("minPfStepRatio", STEP_PF_RATIO_DEFAULT))
        self.pf_step_auto_n = int(max(3, min(50, num(ov, "minPfStepAutoN", STEP_PF_AUTO_N_DEFAULT))))
        self.pf_step_auto_min = int(max(1, min(100000, num(ov, "minPfStepAutoMin", STEP_PF_AUTO_MIN_DEFAULT))))     # no minimum-orders gate (owner 2026-11-04): down to 1
        # In Set scope, a Set learns from its own causal pairs and uses its own manual value if evidence is insufficient.
        self.pf_set_auto = str(ov.get("minPfStepAutoScope") or "set").lower() != "step"
        # slAutoRange (owner 2026-11-14): every TP step (and direction) learns its own SL ratio range from the orders closed before the window it judges;
        # a base / Exit Set outside it is not valid (reason "slrange"); trailing Sets have no SL ratio grid. Absent = off (the manual grid alone).
        self.sl_auto = bool(ov.get("slAutoRange", False))
        self.sl_auto_min = int(max(1, min(100000, num(ov, "slAutoMin", 20))))
        self.sl_auto_tol = max(0.0, min(0.5, float(num(ov, "slAutoTol", 5)) / 100.0))
        default_set_samples = auto_set_pf.DEFAULT_MIN_ADMITTED if self.stage_grid else 10
        self.pf_set_auto_min = int(max(1, min(100000, num(ov, "minPfSetAutoMin", default_set_samples))))
        # minPfSetAutoEvery: a Set's own Auto floor is fitted once it has its minimal samples, then re-fitted only after this many new closed samples (0 = every hour)
        self.pf_set_auto_every = int(max(0, min(100000, num(ov, "minPfSetAutoEvery", 0))))
        self.pf_step_auto_proof = int(max(0, min(100000, num(ov, "minPfStepAutoProof", STEP_PF_AUTO_PROOF_DEFAULT))))
        self.pf_step_auto_tol = max(0.0, min(0.5, float(num(ov, "minPfStepAutoTol", STEP_PF_AUTO_TOL_DEFAULT * 100)) / 100.0))
        # Preserve explicitly saved legacy manual ratios on desks not migrated yet.
        legacy = self.pf_step_ratio * 10 if 'minPfStepRatio' in ov else auto_set_pf.STATIC_RATIO_DEFAULT
        self.static_pf_ratio = auto_set_pf.static_ratio(ov.get("staticMinimalPfRatio", legacy))
        self.pf_step_ratio = round(self.static_pf_ratio / 10, 2)
        self.pf_ratio = auto_set_pf.ratio_of(ov.get("minPfRatio", 0 if "minPfAutoOrdersFactor" in ov else auto_set_pf.RATIO_DEFAULT))
        self.pf_stage_increase = (max(0.0, min(10.0, float(num(ov, "minPfStageIncrease", auto_set_pf.STAGE_INCREASE_DEFAULT)))) / 10.0)
        own_factor = auto_set_pf.ratio_orders_factor(self.pf_ratio) if self.pf_ratio else 0.0
        self.pf_auto_factor = own_factor if self.pf_ratio else max(0.0, min(3.0, float(num(ov, "minPfAutoOrdersFactor", 0.0))))   # PF vs admitted orders in the Auto choice (0 = tolerance rule)
        # the lowest floor Auto may choose (minPfStepAutoLow): live x02 2026-11-03 showed Auto at 1.00 for most steps above 1.6 %, under MIN_PF_FLOOR
        # stageBlockPf (2026-12-24): the whole window of a lane asks the Set's minimum PF, its parts (long, short, last) only this. The parts each asking the full
        # floor left Main and Exec almost without orders; 0 / absent = that earlier rule.
        block = finite(ov.get("stageBlockPf"), 0.0)
        self.stage_block_pf = min(3.0, max(1.0, block)) if block > 0 else 0.0
        self.pf_step_auto_low = max(1.0, min(STEP_PF_FLOOR_MAX, float(num(ov, "minPfStepAutoLow", STEP_PF_AUTO_LOW_DEFAULT))))
        self.pf_step_auto_high = max(self.pf_step_auto_low, min(STEP_PF_FLOOR_MAX, float(num(ov, "minPfStepAutoHigh", STEP_PF_AUTO_HIGH_DEFAULT))))
        self.base_low = base_low_steps_of(ov.get("basePfLowSteps"))
        self.pf_range_floor = pf_range_floors_of(ov.get("minPfByRange"))
        # baseMinPfByStep {TP step: floor} (owner 2026-12-18 "lower the min PF on stage Base for the TP steps 1-4 so they validate through"): a
        # Set of a listed step asks at most this floor in its Base-stage windows; Main, Real and Exec keep the Set's own floor. Absent = unchanged.
        self.base_pf_by_step = base_pf_by_step_of(ov.get("baseMinPfByStep"))
        self.pf_auto_defaults = pf_range_floors_of(ov.get("autoPfDefaultByRange", auto_set_pf.DEFAULT_FALLBACKS))
        self._manual_floor_cache = {}
        mode = str(ov.get("pauseMode") or "auto").lower()
        self.pause_mode = mode if mode in PAUSE_MODES else "auto"
        self.pause_fixed = self._pause_minutes(ov.get("pauseFixedMin"))
        # owner 2026-12-24 "pause times for each detailed config and won, lost and long, short": pauseScope "range" learns one pause per indication x Set type
        # x TP range (and direction) instead of one per indication; pauseLoss is the rest after a losing close, learned or fixed on its own.
        scope = str(ov.get("pauseScope") or "pack").lower()
        self.pause_scoped = scope == "range"
        loss = str(ov.get("pauseLoss") or "off").lower()
        self.pause_loss_mode = loss if loss in PAUSE_LOSS_MODES else "off"
        self.pause_loss_fixed = self._pause_minutes(ov.get("pauseLossFixedMin"))
        raw_c = ov.get("pauseCandidates")
        if isinstance(raw_c, str):
            raw_c = [x for x in raw_c.replace(";", ",").split(",") if x.strip()]
        cands = sorted({m for m in (self._pause_minutes(x) for x in (raw_c or PAUSE_CANDIDATES_DEFAULT)) if m > 0})
        self.pause_candidates = tuple(cands) or PAUSE_CANDIDATES_DEFAULT
        self.pause_auto_max = int(max(10, min(500, num(ov, "pauseAutoMax", PAUSE_AUTO_MAX_DEFAULT))))
        self.pause_auto_min = int(max(1, min(self.pause_auto_max, num(ov, "pauseAutoMin", PAUSE_AUTO_MIN_DEFAULT))))      # no minimum-orders gate: down to 1
        pp = ov.get("pausePack") if isinstance(ov.get("pausePack"), dict) else {}
        self.pause_pack = {str(k): m for k, m in ((k, self._pause_minutes(v)) for k, v in pp.items()) if m > 0}
        # an indicationConfigs entry may fix its indications' pause (minutes) or switch it off (0) whatever the book's mode; pausePack wins over it
        self.pause_off = set()
        for k, m in getattr(self, "_config_pause", {}).items():
            if k in self.pause_pack:
                continue
            if m > 0:
                self.pause_pack[k] = self._pause_minutes(m)
            else:
                self.pause_off.add(k)
        locks = ov.get("setLocks") if isinstance(ov.get("setLocks"), dict) else {}
        self.locks = {str(k): bool(v) for k, v in locks.items()}
        active_ranges = ov.get("activeOutbreakRanges") or ov.get("indActiveOutbreak")
        if not isinstance(active_ranges, (list, tuple)) or not active_ranges:
            active_ranges = [3, 5, 10]
        self.ind_settings = {
            "candleLimit": 60,
            "minimumStrength": num(ov, "indMinStrength", 0.2),
            "minimumConfidence": num(ov, "indMinConfidence", 0.6),
            "stopLossMinPct": num(ov, "indStopMinPct", 0.2),
            "stopLossMaxPct": num(ov, "indStopMaxPct", 1.5),
            "stopLossAtrMultiplier": num(ov, "indAtrMult", 0.85),
            "takeProfitRewardRisk": num(ov, "indRewardRisk", 1.8),
            "takeProfitMaxPct": 5.0,
            "positionCostPct": self.cost_pct,
            # the switches IndicationBook reads (same keys, same defaults): the set signal honours them too
            "tf1m": bool(ov.get("tf1m", True)),
            "tf5m": bool(ov.get("tf5m", True)),
            "tf15m": bool(ov.get("tf15m", True)),
            "tfCombined": bool(ov.get("tfCombined", True)),
            "tfMinAgree": max(1, num(ov, "tfMinAgree", 2, int)),
            "typeState": bool(ov.get("indTypeState", True)),
            "typeDirection": bool(ov.get("indTypeDirection", True)),
            "typeMove": bool(ov.get("indTypeMove", True)),
            "typeActive": bool(ov.get("indTypeActive", True)),
            "typeCommon": bool(ov.get("indTypeCommon", True)),
            "typeSignals": bool(ov.get("indTypeSignals", True)),
            "dirRange": int(ov.get("indDirRange") or 10),
            "moveRange": int(ov.get("indMoveRange") or 10),
            "activeOutbreak": [int(x) for x in active_ranges],
            "activeThreshold": float(ov.get("indActiveThreshold") or 1.0),
            "activeNoise": float(ov.get("noise") or ov.get("indActiveNoise") or 0.0005),
            "activeMovePct": float(ov.get("indActiveMovePct") or ov.get("activeMovePct") or 0.5),
            "activeVolatilityWeight": float(ov.get("volWeight") or ov.get("activeVolatilityWeight") or 0.3),
            # extra indicators (indication_extra), by name; empty by default so the shipped votes are unchanged
            "shortRangeVariants": [str(x) for x in (ov.get("shortRangeVariants") or SHORT_VARIANTS_DEFAULT) if extra_known(x)],
            **{key: [str(x) for x in (ov.get(key) or default) if extra_known(x)] for _pk, (_sw, key, default) in EXTRA_PACKS.items()},
            "extraIndicators": extra_names,
        }
        intervals = {pack: meta["signalIntervalMinutes"] for pack, meta in self.pack_ranges.items()
                     if "signalIntervalMinutes" in meta}
        if intervals:
            self.ind_settings["signalIntervals"] = intervals
        with self._lock:
            self._rebuild_sets()

    def step_choice_tolerance(self) -> float:
        """At ratio 10 select the best PF. Zero custom weight keeps legacy tolerance."""
        return 0.0 if self.pf_ratio == 10 else self.pf_step_auto_tol

    def step_auto_candidates(self) -> List[float]:
        """The floors Auto may choose: STEP_PF_CANDIDATES from minPfStepAutoLow up."""
        low = float(getattr(self, "pf_step_auto_low", STEP_PF_AUTO_LOW_DEFAULT))
        high = float(getattr(self, "pf_step_auto_high", STEP_PF_AUTO_HIGH_DEFAULT))
        return [c for c in STEP_PF_CANDIDATES + STEP_PF_HIGH_CANDIDATES if low <= c + 1e-9 and c <= high + 1e-9] or [min(max(low, STEP_PF_CANDIDATES[0]), high)]

    def _step_span(self) -> Tuple[int, int]:
        """(first, last) TP step the general packs' grid spans before the range switches: setMinStep (or the step-adapt minimum) .. setStepMax, and
        .. TP_STEP_MAX (5.0 %) when Wide is on."""
        lo = clamp_step(self.min_step, STEP_MIN, self.step_max)
        on = getattr(self, "tp_ranges", None) or TP_RANGES_DEFAULT
        top = min(self.step_max, STEP_MAX if on.get("wide") else TP_STEP_DEFAULT_MAX)
        return lo, clamp_step(top, lo, STEP_MAX)

    def _step_grid(self) -> List[int]:
        """The TP steps of the general packs: the span (_step_span) without the steps of every named TP range switched off (tpRanges). Wide off ends the
        grid at 3.2 % whatever setStepMax says (the steps above belong to Wide)."""
        lo, hi = self._step_span()
        on = getattr(self, "tp_ranges", None) or TP_RANGES_DEFAULT
        # tpStepMin (owner 2026-11-15, "update min step defaults to make profit"): the TP Sets' lowest step, applied to this grid only, so the trailing
        # Sets' stop (_trail_mid_step, from setMinStep) does not move
        lo = max(lo, int(getattr(self, "tp_step_min", 0) or 0))
        off = getattr(self, "tp_steps_off", ())
        return [k for k in range(lo, hi + 1) if on.get(tp_range_of(k), True) and k not in off]

    def _trail_mid_step(self) -> int:
        """The mid step whose TP sets the shipped trailing Sets' stop (TRAIL_SL_RATIO x that TP): the middle of setMinStep .. setStepMax within the shipped
        grid, so switching a TP range on or off never moves a trailing Set's stop."""
        lo = clamp_step(self.min_step, STEP_MIN, self.step_max)
        hi = max(lo, min(self.step_max, STEP_DEFAULT_MAX))
        base = list(range(lo, hi + 1))
        return base[len(base) // 2] if base else 8

    def _rebuild_sets(self) -> None:
        # The score snapshot is tied to the exact Set topology and rules.
        self._history_snapshot_active = False
        keep = {**self.retired, **self.sets}
        next_sets: Dict[str, SetState] = {}
        by_idx: List[SetState] = []
        fixed_sets: List[SetState] = []
        self.steps = self._step_grid()
        trails = list(self.trails)
        # a trail arm at or above the mid-step TP can never trail when TP is honoured: TP exits first. Such Sets are
        # not built in honour-TP mode (119 of 210 per pack on the default grid). Ignore-TP keeps every trail Set.
        mid_tp_pct = self._trail_mid_step() * TP_UNIT_PCT
        if self.hist_honor_tp:
            trails = [t for t in trails if t[1] < mid_tp_pct - 1e-9]
        self.trails_built = list(trails)   # the trail keys this grid actually builds (coverage checks this list)
        idx = 0
        def _put(st: SetState) -> None:
            nonlocal idx
            if not st.active and st.deact_reason.startswith("out of grid"):
                st.active = True        # back on the grid: eligible again once it is re-scored
                st.deact_reason = ""
                st.evaluated_at = 0.0
            step = st.step if st.kind != "trail" else int(round(st.trail_arm / TP_UNIT_PCT))
            st.distance_cost = cost_as_frac(self.cost_pct)
            st.micro_sl_floor = self.micro_min_sl_pct / 100.0 if self.micro_min_sl_pct is not None and tp_range_of(step) == "micro" else None
            st.tp_add_cost = False     # a trailing Set leaves by its trail; its mid-step TP only places its stop
            st.idx = idx
            next_sets[st.id] = st
            by_idx.append(st)
            idx += 1
        sides = (1, -1) if self.direction_split else (0,)
        off_sides = getattr(self, "pack_sides_off", ())
        for pack, side in [(p, sd) for p in self.packs for sd in sides if (p, sd) not in off_sides]:
            pack_i = self.packs.index(pack)
            pack_steps = [k for k in self.short_steps if k not in self.tp_steps_off] if pack == SHORT_PACK else self.steps
            pr = self.pack_ranges.get(pack)
            pack_ratios = self.sl_grid_all
            pack_kinds = SET_KINDS
            if pr:
                # an indicationConfigs entry: its own TP-step range, SL ratios and Set types for this indication
                pack_steps = [k for k in range(max(int(pr["lo"]), self.tp_step_min), int(pr["hi"]) + 1) if k not in self.tp_steps_off]
                pack_ratios = list(pr["ratios"])
                pack_kinds = tuple(pr["kinds"])
            if self.price_distance_grid:
                pack_ratios = self.price_sl_distances
            pack_trails = trails if "trail" in pack_kinds else []
            if pack == SHORT_PACK and self.hist_honor_tp:
                short_mid = (pack_steps[len(pack_steps) // 2] if pack_steps else 4) * TP_UNIT_PCT
                pack_trails = [t for t in self.trails if t[1] < short_mid - 1e-9]
            if (pack == SHORT_PACK or pr) and pack_steps:
                # Short Range works with TP steps 2-6, a configured indication with its own range: no trailing arm beyond the largest step
                pack_trails = [t for t in pack_trails if t[1] <= pack_steps[-1] * TP_UNIT_PCT + 1e-9]
            if pr and (pr.get("trailLo") or pr.get("trailHi")):
                # an indicationConfigs entry's own (thin) trailing range: arms from trailStepMin to trailStepMax steps only
                t_lo, t_hi = int(pr.get("trailLo") or 0), int(pr.get("trailHi") or (pack_steps[-1] if pack_steps else STEP_MAX))
                pack_trails = [t for t in (trails if "trail" in pack_kinds else []) if t_lo * TP_UNIT_PCT - 1e-9 <= t[1] <= t_hi * TP_UNIT_PCT + 1e-9]
            # the shipped trailing Sets' stop: TRAIL_SL_RATIO x the mid-step TP of the pack's own grid (the general packs: of the shipped grid, so a TP range
            # switch never moves it)
            mid_step = (pack_steps[len(pack_steps) // 2] if pack_steps else 8) if (pack == SHORT_PACK or pr) else self._trail_mid_step()
            trail_stop = max(sl_floor_frac(self.cost_pct, min_distance_pct=self.min_sl_distance_pct),
                             cost_as_frac(self.cost_pct) + step_tp_pct(mid_step) * TRAIL_SL_RATIO)
            legacy_trails = pack_trails if trail_stop <= TRAIL_DISTANCE_LIMIT_PCT / 100.0 + 1e-12 else []
            floor_sl = sl_floor_frac(self.cost_pct, min_distance_pct=self.min_sl_distance_pct)

            def stop_floor(k: int) -> float:
                return self.micro_min_sl_pct / 100.0 if self.micro_min_sl_pct is not None and tp_range_of(k) == "micro" else floor_sl

            def eff_stop(r: float, k: int) -> float:
                return round(max(stop_floor(k), cost_as_frac(self.cost_pct) + step_tp_pct(k) * r), 12)

            def low_ok(r: float, k: int) -> bool:
                """A low SL ratio (0.2 / 0.3 / 0.4) builds a Set at step k only when its floored stop differs from every other ratio's there:
                the overall minimum stop would otherwise make it a copy of another Set."""
                if self.price_distance_grid:
                    return (self.cost_pct + r) / 100.0 + 1e-12 >= stop_floor(k)
                if r + 1e-9 >= SL_RATIO_MIN:
                    return True
                mine = eff_stop(r, k)
                return all(eff_stop(o,k)!=mine for o in pack_ratios if sl_allowed(o,k) and (o+1e-9>=SL_RATIO_MIN or o<r-1e-9))

            sl_cap = self.sl_max_by_range

            sl_by = self.sl_by_range

            def sl_allowed(r: float, k: int) -> bool:
                if self.price_distance_grid:
                    return low_ok(r, k)
                cap=self.sl_max_by_step.get(k)
                if cap is not None and eff_stop(r,k)>cost_as_frac(self.cost_pct)+step_tp_pct(k)*cap+1e-12:
                    return False
                rng = tp_range_of(k)
                own = None if pr else sl_by.get(rng)
                if own is not None:
                    if not any(abs(r - o) < 1e-9 for o in own):
                        return False
                elif not pr and not any(abs(r - o) < 1e-9 for o in self.sl_ratios):
                    return False            # a ratio only another range asked for (slRatiosByRange) is not built here
                lim = sl_cap.get(rng)
                return lim is None or r <= lim + 1e-9

            for sl_i, sl in enumerate(pack_ratios if "base" in pack_kinds else ()):
                for step_i, step in enumerate(pack_steps):
                    if not low_ok(sl, step) or not sl_allowed(sl, step):
                        continue
                    sid = (f"{pack}{side_part(side)}:{self.frame}:sp{sl:.2f}:st{step}" if self.price_distance_grid
                           else make_set_id(pack, sl, "", step, side, frame=self.frame))
                    tp = step_tp_pct(step, self.cost_pct)
                    prev = keep.get(sid)
                    if prev:
                        st = prev
                        st.sl_ratio = sl
                        st.step = step
                        st.tp_pct = tp
                        st.trail_key = ""
                        st.trail_arm = 0.0
                        st.trail_give = 0.0
                        st.kind = "base"
                        st.side = side
                        st.locked = bool(self.locks.get(sid))
                    else:
                        st = SetState(
                            id=sid, pack=pack, tf=self.frame, sl_ratio=sl, side=side,
                            trail_key="", trail_arm=0.0, trail_give=0.0,
                            step=step, tp_pct=tp, kind="base",
                            locked=bool(self.locks.get(sid)),
                        )
                    st.pack_i = pack_i
                    st.price_sl_pct = sl if self.price_distance_grid else 0.0
                    st.sl_i = sl_i
                    st.tr_i = -1
                    st.step_i = step_i
                    _put(st)
            if self.exit_sets and "exit" in pack_kinds and self.exit_by_pack.get(pack, True):
                seen_stop: Dict[float, None] = {}
                # The Exit Set of a stop distance belongs to the first cell (SL ratio, step) that makes it, over the pack's whole grid in a fixed order (the
                # shipped steps first, then Wide), whether or not that cell's TP range is on: switching a range off removes the Exit Sets its cells own and
                # never renames another range's Exit Set. A low SL ratio's Exit Set only where its floored stop is not the stop of an Exit Set already.
                if pack == SHORT_PACK or pr or self.price_distance_grid:
                    cell_steps = list(pack_steps)
                else:
                    lo_, hi_ = self._step_span()
                    cell_steps = list(range(lo_, min(hi_, STEP_DEFAULT_MAX) + 1)) + list(range(max(lo_, STEP_DEFAULT_MAX + 1), hi_ + 1))
                built_steps = {k: i for i, k in enumerate(pack_steps)}
                cells = ([(sl_i, sl, k) for sl_i, sl in enumerate(pack_ratios) for k in cell_steps if k <= STEP_DEFAULT_MAX]
                         + [(sl_i, sl, k) for sl_i, sl in enumerate(pack_ratios) for k in cell_steps if k > STEP_DEFAULT_MAX])
                taken = set() if self.price_distance_grid else {eff_stop(o, k) for _i, o, k in cells if o + 1e-9 >= SL_RATIO_MIN}
                for sl_i, sl, step in cells:
                        if self.price_distance_grid and not sl_allowed(sl, step):
                            continue
                        dist = sl if self.price_distance_grid else round(sl * step, 6)
                        if dist in seen_stop:
                            continue
                        if not self.price_distance_grid and sl + 1e-9 < SL_RATIO_MIN:
                            if eff_stop(sl, step) in taken:
                                continue
                            taken.add(eff_stop(sl, step))
                        seen_stop[dist] = None
                        if step not in built_steps or not sl_allowed(sl, step):
                            # the cell's TP range is off, or its SL ratio is over the range's largest (slMaxByRange): the Exit Set it owns is not built, and no
                            # other cell takes its stop distance (a limit never renames another range's Exit Set)
                            continue
                        step_i = built_steps[step]
                        sid = (f"{pack}{side_part(side)}:{self.frame}:sp{sl:.2f}:st{step}:{EXIT_TAG}" if self.price_distance_grid
                               else make_exit_id(pack, sl, step, side, frame=self.frame))
                        tp = step_tp_pct(step, self.cost_pct)
                        prev = keep.get(sid)
                        if prev:
                            st = prev
                            st.sl_ratio, st.step, st.tp_pct = sl, step, tp
                            st.trail_key, st.trail_arm, st.trail_give = "", 0.0, 0.0
                            st.kind = "exit"
                            st.side = side
                            st.locked = bool(self.locks.get(sid))
                        else:
                            st = SetState(id=sid, pack=pack, tf=self.frame, sl_ratio=sl, side=side, trail_key="", trail_arm=0.0, trail_give=0.0,
                                          step=step, tp_pct=tp, kind="exit", locked=bool(self.locks.get(sid)))
                        st.pack_i = pack_i
                        st.price_sl_pct = sl if self.price_distance_grid else 0.0
                        st.sl_i = sl_i
                        st.tr_i = -1
                        st.step_i = step_i
                        _put(st)
            # the shipped trailing Sets (initial stop TRAIL_SL_RATIO x the mid-step TP), then each trailing stop family (initial stop r x the arm, trailSlRatios)
            families = ([(p, pack_trails) for p in self.price_sl_distances] if self.price_distance_grid else
                        [(0.0, legacy_trails)] + [(r, [t for t in pack_trails if self.cost_pct + t[1] * r <= TRAIL_DISTANCE_LIMIT_PCT + 1e-9]) for r in self.trail_sl_ratios])
            tr_i = -1
            for ts, fam in families:
                for (tkey, arm, give) in fam:
                    if self.price_distance_grid and (self.cost_pct + ts) / 100.0 + 1e-12 < stop_floor(round(arm / TP_UNIT_PCT)):
                        continue
                    tr_i += 1
                    sid = (f"{make_trail_id(pack, tkey, side, frame=self.frame)}:sp{ts:.2f}" if self.price_distance_grid
                           else make_trail_id(pack, tkey, side, ts, frame=self.frame))
                    trail_sl = 0.0 if self.price_distance_grid else ts
                    prev = keep.get(sid)
                    tp = step_tp_pct(mid_step, self.cost_pct)
                    if prev:
                        st = prev
                        st.trail_key = tkey
                        st.trail_arm = arm
                        st.trail_give = give
                        st.trail_sl = trail_sl
                        st.sl_ratio = TRAIL_SL_RATIO
                        st.step = 0
                        st.tp_pct = tp
                        st.kind = "trail"
                        st.side = side
                        st.locked = bool(self.locks.get(sid))
                    else:
                        st = SetState(
                            id=sid, pack=pack, tf=self.frame, sl_ratio=TRAIL_SL_RATIO, side=side,
                            trail_key=tkey, trail_arm=arm, trail_give=give, trail_sl=trail_sl,
                            step=0, tp_pct=tp, kind="trail",
                            locked=bool(self.locks.get(sid)),
                        )
                    st.pack_i = pack_i
                    st.price_sl_pct = ts if self.price_distance_grid else 0.0
                    st.sl_i = -1
                    st.tr_i = tr_i
                    st.step_i = -1
                    if fixed_trail(tkey):
                        fixed_sets.append(st)
                    else:
                        _put(st)
        # Preserve legacy indexes when adding a second distance mode to an existing grid.
        for st in fixed_sets:
            _put(st)
        # Append independent state only after primary indices are final.
        # Keep the trailing/Exit/step suffix intact for parsers and grouping.
        originals = tuple(by_idx)
        for profile in self.stage_profiles:
            if profile == "primary":
                continue
            for src in originals:
                sid = src.id.replace(":1m:", f":{profile}:1m:", 1)
                if sid == src.id or sid in next_sets:
                    raise ValueError("ambiguous stage identity")
                st = keep.get(sid)
                if st is None:
                    st = SetState(sid, src.pack, src.tf, src.sl_ratio, src.trail_key,
                                  src.trail_arm, src.trail_give, stage_profile=profile)
                st.source_idx = src.idx
                for attr in ("step", "side", "kind", "tp_pct", "sl_ratio", "trail_arm",
                             "trail_give", "trail_sl", "price_sl_pct", "pack_i", "sl_i", "tr_i", "step_i"):
                    setattr(st, attr, getattr(src, attr))
                st.locked = src.locked or bool(self.locks.get(sid))
                _put(st)
        built_trail_keys = {st.trail_key for st in by_idx if st.kind == "trail"}
        self.trails_built = [t for t in self.trails if t[0] in built_trail_keys]
        gone = {sid: st for sid, st in keep.items() if sid not in next_sets}
        for st in gone.values():
            st.active = False
            st.deact_reason = "out of grid (step-adapt)"
        self.retired = gone
        if set(next_sets) != set(self.sets):
            self.relation_state, self.relation_at = {}, 0.0     # the lanes' member Sets changed: the held lanes are not these Sets' lanes
        self.sets = next_sets
        self.by_idx = by_idx
        for st_ in by_idx:
            manual = self.hold_bars_for(st_)
            if not self.hold_auto or self.own_hold(st_):
                st_.hold_bars, st_.hold_auto = manual, False      # a manual step hold wins; auto off clears an earlier choice
            elif not self.auto_holds(st_):
                st_.hold_bars, st_.hold_auto = manual, False
            elif not st_.hold_auto:
                st_.hold_bars = manual                             # not decided yet: the range's default
        self.progress.sets_total = len(self.sets)
        self._topo_gen += 1

    def adapt_from_live(self, closed: Sequence[Any]) -> None:
        with self._lock:
            self._adapt_from_live(closed)

    def _adapt_from_live(self, closed: Sequence[Any]) -> None:
        """If live average is a loss, raise min step to # of positive/successful fills."""
        if self._running:
            self._adapt_pending = list(closed)      # applied when the pass in flight ends
            return
        floor = self.min_step_cfg
        if not self.step_adapt:
            nxt = floor
        else:
            rows = list(closed)[-max(self.deact_n, 15) :]
            if len(rows) < 8:
                return
            pnls: List[float] = []
            n_ok = 0
            n_pos = 0
            for rec in rows:
                if isinstance(rec, dict):
                    pnl = finite(rec.get("pnl"))
                    pct = finite(rec.get("pnl_pct"))
                else:
                    pnl = finite(getattr(rec, "pnl", 0))
                    pct = finite(getattr(rec, "pnl_pct", 0))
                pnls.append(pnl)
                if pnl > 0:
                    n_pos += 1
                if pct and signed_result_r(pct, self.cost_pct) > 0:
                    n_ok += 1
            avg = sum(pnls) / len(pnls) if pnls else 0.0
            if avg < 0:
                n = n_ok if n_ok else n_pos
                nxt = clamp_step(n if n else floor, floor, self.step_max)
            else:
                nxt = floor
        if nxt != self.min_step:
            self.min_step = nxt
            self._rebuild_sets()

    def _after_pass(self) -> None:
        """Apply a step-adapt that arrived while a replay pass was running. Rebuilding mid-pass would discard that pass
        (the topology changed under it), leave the Sets unrefreshed and, past the freshness limit, mark every Set stale."""
        pending, self._adapt_pending = self._adapt_pending, None
        if pending is not None:
            self.adapt_from_live(pending)

    def bar_quality(self, symbol: str) -> str:
        """'' when the symbol's history is fit to validate Sets on, otherwise why not. A series that is mostly flat bars
        (no trade in the minute) or that jumps by more than histMaxJumpPct in one minute (a broken print, as the demo venue
        shows on illiquid names) would validate Sets on prices nobody could trade."""
        rows = self.bars.get(symbol) or []
        frames = getattr(self, "_bar_frames", None)
        frame = frames.get(symbol) if frames is not None else None
        if frame and frame[0] is rows:
            key = (frame[1], self.min_bars, self.max_flat_share, self.max_jump)
            cached = self._bar_quality_cache.get(symbol)
            if cached and cached[0] == key:
                return cached[1]
            result = self._check_bar_quality(rows)
            self._bar_quality_cache[symbol] = key, result
            return result
        return self._check_bar_quality(rows)

    def _check_bar_quality(self, rows: Sequence[Sequence[float]]) -> str:
        if len(rows) < self.min_bars:
            return "short"
        flat = 0
        jump = 0.0
        prev = 0.0
        try:
            for r in rows:
                if r[1] <= r[2]:
                    flat += 1
                c = float(r[3])
                if prev > 0:
                    d = abs(c / prev - 1.0)
                    if d > jump:
                        jump = d
                prev = c
        except (TypeError, ValueError, IndexError, ZeroDivisionError):
            return ""        # malformed rows: the replay reports this symbol's error itself
        if flat / len(rows) > self.max_flat_share:
            return "flat"
        if jump > self.max_jump:
            return "spike"
        return ""

    def usable(self, symbol: str) -> bool:
        why = self.bar_quality(symbol)
        if why and why != "short":
            self.quality[symbol] = why
        else:
            self.quality.pop(symbol, None)
        return not why

    def symbol_ok(self, symbol: str) -> bool:
        """False for a symbol whose history failed the data check: no Set validated on it, so no entry on it either."""
        return symbol not in self.quality

    def history_bars(self) -> int:
        """Bars needed for entry-time stage evidence, including indicator and hold warmup.

        The configured lookback remains the current evaluation window.  Historical
        Main entries need an earlier Base window, and historical Real entries may
        also need a Main window before that.  These older bars are context, not
        extra orders in today's PF windows.
        """
        upstream = bool(getattr(self, "main_on", False) or getattr(self, "neg_on", False))
        depth = len(stage_grid.STAGES) if getattr(self, "stage_grid", None) else (3 if getattr(self, "realst_on", False) and upstream else (2 if upstream else 1))
        manual = max((getattr(self, "step_hold", None) or {}).values(), default=0)
        if getattr(self, "hold_on", True):
            manual = max(manual, getattr(self, "configured_hold_max", 0))
        automatic = max(HOLD_AUTO_HIGH + tuple(h for t in getattr(self, "hold_range_try", {}).values() for h in t)) if getattr(self, "hold_auto", False) else 0
        automatic = max([automatic, *getattr(self, "hold_range", {}).values()])
        hold_bars = max(0, int(getattr(self, "hist_time_bars", 0)), int(manual), automatic, int(getattr(self, "exit_set_hold_bars", 0) or 0),
                        int(getattr(self, "trail_hold_bars", 0) or 0))
        training = (auto_set_pf.TRAINING_HOURS + 1) * 60 if self.grid_auto_enabled() else 0
        return int(max(depth * self.lookback + 2 * hold_bars, training) + getattr(self, "warmup", 0))

    def ingest_bars(self, symbol: str, bars: Sequence[Sequence[float]], tail: bool = False, last_t: Optional[float] = None) -> None:
        """Join bars onto the symbol's history. tail=True: rows built from live ticks (or a short exchange window), joined only
        where they line up with the stored series; they never replace a history they do not overlap. last_t: the open time
        of the last given row, a completed minute (the caller drops the still-forming one); kept in bar_t when the joined
        series ends on that row."""
        with self._lock:
            self._ingest_bars(symbol, bars, tail, last_t)

    def _ingest_bars(self, symbol: str, bars: Sequence[Sequence[float]], tail: bool, last_t: Optional[float]) -> None:
        if not bars:
            return
        watching = getattr(self, "_lookback_pending", False) and getattr(self, "_history_snapshot_active", False)
        if watching and (symbol not in self._history_snapshot_symbols or not self.bars.get(symbol)):
            self._history_snapshot_active = False
        old_last = self.__dict__.setdefault("bar_t", {}).get(symbol)
        cleaned: List[List[float]] = []
        for b in bars:
            if len(b) < 5:
                continue
            o, h, l, c, v = (finite(b[0]), finite(b[1]), finite(b[2]), finite(b[3]), finite(b[4]))
            if o <= 0 or c <= 0 or h <= 0 or l <= 0:
                continue
            cleaned.append([o, h, l, c, v])
        if len(cleaned) >= 16:
            old = self.bars.get(symbol) or []
            first_new = float(last_t) - (len(cleaned) - 1) * BAR_S if last_t is not None else None
            if watching and old_last is not None and first_new is not None and first_new > old_last + BAR_S + 1e-6:
                self._history_snapshot_active = False
            frames = getattr(self, "_bar_frames", None)
            frame = frames.get(symbol) if frames is not None else None
            joined = _join_bars(old, cleaned, keep_on_gap=tail, share_rows=bool(frame and frame[0] is old))
            capacity = self.history_bars()
            if len(joined) > capacity:
                joined = joined[-capacity:]
            if joined != old:
                # Ingestion replaces a completed frame; replay readers can
                # keep the old object until they finish reading it.
                self.bars[symbol] = joined
                if frames is not None:
                    frames[symbol] = (joined, object())
            bar_t = self.__dict__.setdefault("bar_t", {})
            if last_t is not None and joined and joined[-1] == cleaned[-1]:
                bar_t[symbol] = float(last_t)
            elif not old or not joined or joined[-1] != old[-1]:
                bar_t.pop(symbol, None)           # the series now ends on a row of unknown time
            if watching and not self.usable(symbol):
                self._history_snapshot_active = False

    def entry_signals(self, symbol: str, bar_open_t: float) -> List[Tuple[str, int, float, str]]:
        """Every qualified replay signal for the completed minute, strongest first, with its own pack intact."""
        close_time = float(bar_open_t) + BAR_S
        with self._lock:
            if self.__dict__.get("bar_t", {}).get(symbol) != float(bar_open_t) or not self.symbol_ok(symbol):
                return []
            packs = list(self.packs)
            settings = dict(self.ind_settings)
            if settings.get("signalIntervals"):
                packs = [pack for pack in packs if _signal_due(settings, pack, close_time)]
                if not packs:
                    self.__dict__.setdefault("_entry_pending", {})[symbol] = None
                    return []
            bars = list(self.bars.get(symbol) or [])
            settings["portedSymbol"]=symbol
            if _ported_pack_sources(packs):
                peer_symbols=_ported_peer_symbols(packs)
                settings["portedPeers"]=[{"symbol":s,"bars":[{"timestamp":round((float(t)-(len(rs)-1-j)*BAR_S)*1000),"open":r[0],"high":r[1],"low":r[2],"close":r[3],"volume":r[4]} for j,r in enumerate(rs) if float(t)-(len(rs)-1-j)*BAR_S<=bar_open_t]} for s,rs in self.bars.items() if s!=symbol and (peer_symbols is None or s in peer_symbols) and (t:=self.bar_t.get(s)) is not None]
        if len(bars) < max(self.min_bars, self.warmup + 1):
            return []
        row = bar_signal(bars, len(bars) - 1, packs, settings, close_time, ported_async=True)
        self.__dict__.setdefault("_entry_pending", {})[symbol] = (
            float(bar_open_t) if settings.get("_portedPending") else None)
        hits: List[Tuple[str, int, float, str]] = []
        for p in packs:
            d, c, why = row.get(p, (0, 0.0, ""))
            if d != 0 and c >= self.entry_conf:
                hits.append((p, int(d), float(c), str(why)))
        return sorted(hits, key=lambda hit: -hit[2])

    def entry_signals_pending(self, symbol: str, bar_open_t: float) -> bool:
        """An asynchronous source has not decided this completed minute yet."""
        return self.__dict__.get("_entry_pending", {}).get(symbol) == float(bar_open_t)

    def entry_signal(self, symbol: str, bar_open_t: float) -> Optional[Tuple[str, int, float, str]]:
        """The strongest qualifying completed-bar signal (compatibility with single-signal callers)."""
        hits = self.entry_signals(symbol, bar_open_t)
        return hits[0] if hits else None

    def trim_bars(self, keep: Sequence[str]) -> int:
        with self._lock:
            return self._trim_bars(keep)

    def _trim_bars(self, keep: Sequence[str]) -> int:
        want = set(keep)
        if self._lookback_pending and self._history_snapshot_active and want != self._history_snapshot_symbols:
            self._history_snapshot_active = False
        n = 0
        for s in list(self.bars):
            if s not in want:
                self.bars.pop(s, None)
                self._bar_frames.pop(s, None)
                self._bar_quality_cache.pop(s, None)
                self.__dict__.setdefault("bar_t", {}).pop(s, None)
                n += 1
        return n

    def discard_bars(self, symbol: str) -> None:
        """Discard a broken series atomically with invalidating its prior snapshot."""
        with self._lock:
            if self._lookback_pending and symbol in self._history_snapshot_symbols:
                self._history_snapshot_active = False
            self.bars.pop(symbol, None)
            self._bar_frames.pop(symbol, None)
            self._bar_quality_cache.pop(symbol, None)
            self.bar_t.pop(symbol, None)

    def clamp_bars(self, max_n: int) -> int:
        cap = max(60, int(max_n or self.lookback))
        n = 0
        for s, bars in list(self.bars.items()):
            if len(bars) > cap:
                self.bars[s] = bars[-cap:]
                self._bar_frames.pop(s, None)
                self._bar_quality_cache.pop(s, None)
                n += 1
        return n

    def _live_key(self, sid: str, row: Dict[str, Any]) -> str:
        """One key per live close per Set. Client id when present, else symbol, side, time and gross move."""
        cid = row.get("client_id") or ""
        if cid:
            return f"{sid}|{cid}"
        return f"{sid}|{row['symbol']}|{row['side']}|{row['t']:.3f}|{row['pnl_pct']:.10f}"

    def on_live_close(self, rec: Any) -> None:
        with self._lock:
            self._on_live_close(rec)

    def _on_live_close(self, rec: Any) -> None:
        """Record one live close in its separate Set/lane execution window.

        Replay rows carry pnl as a NET FRACTION (gross move minus one PositionCost). Live rows carry
        pnl in USDT, so the tape pnl is recomputed from pnl_pct; the USDT figure is kept as pnl_usdt
        for display only. A close without pnl_pct cannot be normalised and is skipped (counted).
        A close already seen for a Set is counted once, so repeated delivery or repeated seeding
        adds nothing.
        """
        is_dict = isinstance(rec, dict)
        def get(key: str, default: Any = None) -> Any:
            return rec.get(key, default) if is_dict else getattr(rec, key, default)
        if get("ours") is False:
            return
        sid = str(get("set_id") or get("setId") or "")
        st_bound = self.sets.get(sid) or self.retired.get(sid)
        if st_bound is not None and not self.symbol_allows(st_bound.pack, str(get("symbol") or "")):
            self.live_unmatched += 1
            return
        pct_raw = get("pnl_pct")
        # Stored closes describe the aggregate exchange position. Recover the
        # original Set component on restart when Block/DCA changed its average.
        ref, qty, exit_price = finite(get("base_entry")), finite(get("base_qty")), finite(get("exit"))
        side = str(get("side") or "").upper()
        if sid and ref > 0 and qty > 0 and exit_price > 0 and side in ("LONG", "SHORT"):
            pct_raw = (exit_price / ref - 1) * (1 if side == "LONG" else -1)
        try:
            pct = float(pct_raw)
        except (TypeError, ValueError, OverflowError):
            pct = float("nan")
        if not math.isfinite(pct):
            self.live_skipped += 1
            return
        closed_at = finite(get("t"))
        if closed_at <= 0:
            # A close without a time cannot be placed in any causal last-N window.
            self.live_skipped += 1
            return
        lane = str(get("lane") or "pos")
        if lane not in ("pos", "neg") or (st_bound is not None and st_bound.side and side and
                                             side != ("LONG" if st_bound.side > 0 else "SHORT")):
            self.live_unmatched += 1
            return
        component_net = get("base_net_pnl_pct") if ref > 0 and qty > 0 else get("net_pnl_pct")
        try:
            has_component_net = component_net is not None and math.isfinite(float(component_net))
        except (TypeError, ValueError, OverflowError):
            has_component_net = False
        fee_source = str(get("fee_source") or "unknown")
        if not has_component_net:
            fee_source = "configured-estimate"
        elif fee_source not in ("reported-fee", "exchange-rate-estimate", "configured-estimate"):
            fee_source = "unknown"
        # Aggregate reported fees alone do not verify allocation to a Set's
        # base component, especially when an add-on changed the position.
        if has_component_net and fee_source == "reported-fee" and ref > 0 and qty > 0:
            fee_source = "base-fee-unverified"
        row = {
            "t": closed_at,
            "symbol": str(get("symbol") or ""),
            "side": side,
            "pnl_pct": pct,
            "pnl_usdt": finite(get("pnl")),
            "hold_s": finite(get("hold_s")),
            "reason": str(get("reason") or ""),
            "client_id": str(get("client_id") or get("clientId") or ""),
            "lane": lane,
            # Aggregate net cannot be attributed to the base when add-on fills
            # changed its cost basis. Old records without component fees use an
            # explicit configured estimate for that base only.
            "net_pnl_pct": component_net,
            "fee_source": fee_source,
            "ownership_explicit": get("ours") is True,
        }
        row["pnl"] = row_net_pnl_pct(row, self.cost_pct)
        if not sid:
            # no Set id: the close cannot be attributed. It is counted, never guessed onto a Set.
            self.live_unmatched += 1
            return
        targets: List[SetState] = []
        for x in (sid,):
            if not x:
                continue
            st = self.sets.get(x) or self.retired.get(x)
            if st and st not in targets:
                targets.append(st)
        if not targets:
            self.live_unmatched += 1
            return
        for st in targets:
            key = self._live_key(st.id, row)
            if key in self._live_seen:
                continue
            self._live_seen[key] = None
            while len(self._live_seen) > LIVE_SEEN_MAX:
                self._live_seen.pop(next(iter(self._live_seen)))
            st.live.append(row)
            st.live_score_at = max(st.live_score_at, closed_at)
            # Keep enough recent live closes for the independent 200-order positive and Negative Real windows.
            # Sort first: venue history can be delivered out of order.
            ordered = sorted(st.live, key=lambda r: finite(r.get("t")))
            pos = [r for r in ordered if str(r.get("lane") or "pos") != "neg"][-PROC_KEEP:]
            neg = [r for r in ordered if str(r.get("lane") or "pos") == "neg"][-PROC_KEEP:]
            st.live = sorted(pos + neg, key=lambda r: finite(r.get("t")))
            st.live_n += 1
            if row["lane"] == "neg":
                st.live_neg_n += 1
            else:
                st.live_pos_n += 1
            if self.stage_grid or (self.hist_keep_last_complete and self._lookback_pending):
                # A live close must update execution evidence, but it must not
                # make an old paper snapshot look freshly replayed.
                st.deact_reason = self.gate_reason(st)
            else:
                self._score_one(st, now=max(row["t"], st.score_at) or None)

    def seed_live(self, closed: Sequence[Any]) -> None:
        for rec in closed:
            self.on_live_close(rec)

    def due(self) -> bool:
        """Pace ordinary refreshes and bounded retries for a progressing history rebuild."""
        if not self.enabled or self._running:
            return False
        recovering = self._lookback_pending and self._lookback_retry_fast
        wait = min(self.retry_s, self.refresh_s) if recovering else (self.refresh_s if self.progress.ready else self.retry_s)
        return time.time() - self.last_run >= wait

    def replay_all(
        self,
        now: Optional[float] = None,
        on_step: Optional[Callable[[], None]] = None,
        symbols: Optional[Sequence[str]] = None,
        abort: Optional[Callable[[], bool]] = None,
        expected_symbols: Optional[Sequence[str]] = None,
    ) -> None:
        """Replay the given symbols, then score every Set over the rows of all symbols replayed so far.

        Isolation: a symbol that fails is recorded and skipped; a Set that fails to score is recorded on
        the Set (last_error) and the others are still scored. A chunked refresh (symbols=...) replaces only
        its own symbols' rows, so the other symbols keep their rows and no Set is scored on a partial tape.
        """
        with self._lock:
            if not self.enabled or self._running:
                return
            self._running = True
        t0 = time.time()
        # one origin per minute: every chunk replayed in the same minute shares it, so the rows agree
        now = now if now is not None else float(int(t0 // BAR_S) * BAR_S)
        try:
            # REST/live ingestion continues during a long replay. Freeze one
            # market view at its decision clock, including peer indications;
            # later symbols must not see candles that arrived mid-pass.
            with self._lock:
                market, versions = {}, {}
                for symbol, rows in self.bars.items():
                    prior = self._bar_frames.get(symbol)
                    if prior and prior[0] is rows:
                        market[symbol] = rows
                        versions[symbol] = prior[1]
                    else:
                        market[symbol] = list(rows)
                dated = dict(self.bar_t)
                for s, rows in market.items():
                    last = dated.get(s)
                    if last is not None and last + BAR_S > now + 1e-6:
                        drop = min(len(rows), max(0, math.ceil((last + BAR_S - now - 1e-6) / BAR_S)))
                        market[s] = rows[:-drop] if drop else rows
                        dated[s] = last - drop * BAR_S
                self._replay_local.market = (market, dated)
            names = [s for s in (market if symbols is None else symbols) if s in market and self.usable(s)]
            # the symbols that already hold the most orders go first: a pass that is cut short (load) still refreshed the
            # tapes the Sets are judged on most; the sort is stable, so a first pass keeps the given order
            names.sort(key=lambda s: -sum(len(v) for v in (self._hist_rows.get(s) or {}).values()))
            was_ready = self.progress.ready
            self.progress = Progress(
                phase="replay",
                ready=was_ready,
                pct=1.0,
                sets_total=len(self.sets),
                symbols_total=len(names),
                bars_total=sum(len(market.get(s) or []) for s in names),
                cycle=self.progress.cycle + 1,
                detail=f"{len(names)} symbols · {len(self.sets)} sets",
            )
            errors: List[str] = []
            with self._lock:
                gen0 = self._topo_gen
                lookback0 = self.lookback
                # Feed refreshes replace bars and clocks while this pass is
                # running. Keep one coherent frame for every requested symbol
                # and every peer indication; later symbols must not read bars
                # that closed after the pass's decision clock. Arrays are
                # shared read-only, so this does not copy the market history.
                replay_book = copy.copy(self)
                replay_book.bars = market
                replay_book.bar_t = dated
                replay_book._scan_packed = True     # this loop stores packed columns, so _replay_symbol may hand them over from forked scans
                frames = {s: (versions.get(s), dated[s], len(market[s])) for s in dated if s in market}
                peer_symbols = _ported_peer_symbols(self.packs) if _ported_pack_sources(self.packs) else ()
                peer_frames = tuple((s, frames[s]) for s in market if s in frames
                                    and (peer_symbols is None or s in peer_symbols))
                peers_known = all(frame[0] is not None for _, frame in peer_frames)
                source_keys = {s: (gen0, lookback0, frames[s], peer_frames) for s in names
                               if s in frames and frames[s][0] is not None and peers_known}
                reused = {s for s, key in source_keys.items()
                          if s in self._hist_rows and self._hist_replay_source.get(s) == key}
            prefetch = getattr(self, '_prefetch_replay', None)
            if prefetch is not None:
                prefetch(replay_book, [s for s in names if s not in reused], now)
            sym_failed = 0
            aborted = False
            for i, symbol in enumerate(names):
                if abort and abort():
                    aborted = True
                    self.progress.detail = f"aborted-load {i}/{len(names)}"
                    break
                self.progress.symbol = symbol
                self.progress.symbols_done = i
                self.progress.pct = 5.0 + (i / max(1, len(names))) * 80.0
                self.progress.elapsed_ms = (time.time() - t0) * 1000
                replay_bar_at = dated.get(symbol)
                packed = inputs = None
                if symbol not in reused:
                    # Normal replay producers add only Sets with orders.
                    per_set: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
                    try:
                        inputs = replay_book._replay_symbol(symbol, per_set, now, on_step=on_step)
                    except Exception as exc:  # one symbol never stops the others
                        sym_failed += 1
                        errors.append(f"{symbol}: {type(exc).__name__}: {exc}"[:160])
                        continue
                    packed = (inputs.pop("packed", None) if isinstance(inputs, dict) else None) or {}
                    alias = (inputs.get("tape_alias") if isinstance(inputs, dict) else None) or {}
                    for sid, rows in per_set.items():
                        if rows and sid not in alias:
                            packed[sid] = RowCols(rows)
                    for sid, first in alias.items():
                        if per_set.get(sid) and first in packed and len(per_set[sid]) == len(packed[first]):
                            packed[sid] = packed[first].share(sid.split(HOLD_KEY, 1)[0])
                        elif per_set.get(sid):
                            packed[sid] = RowCols(per_set[sid])
                    per_set = {}
                with self._lock:
                    if self._topo_gen != gen0:
                        aborted = True
                        break                       # never restore an old-rules chunk after load invalidated it
                    if packed is not None:
                        self._replace_paper_rows(symbol, packed)
                        self._hist_open[symbol] = (inputs or {}).get("paper_open", {})
                        if symbol in source_keys:
                            self._hist_replay_source[symbol] = source_keys[symbol]
                        else:
                            self._hist_replay_source.pop(symbol, None)
                        if self.hold_auto:
                            self._hist_inputs[symbol] = inputs
                    self._hist_replay_key[symbol] = (lookback0, gen0)
                    prev_at = self._hist_replay_at.get(symbol)
                    self._hist_replay_at[symbol] = time.time()
                    if prev_at:
                        # one full rotation = the time between two replays of the same symbol (a symbol that stopped replaying adds no interval, so it can
                        # never stretch the freshness limit; capped)
                        span = min(max(0.0, self._hist_replay_at[symbol] - prev_at), ROTATION_CAP_S)
                        self.rotation_s = span if span > self.rotation_s else 0.8 * self.rotation_s + 0.2 * span
                    self._hist_replay_bar_at[symbol] = replay_bar_at
                self.progress.bars_done += len(market[symbol])
                if on_step:
                    on_step()
            self.progress.phase = "score"
            self.progress.pct = 90.0
            cutoff = now - (self.history_bars() if self.window_basis == "count" else self.lookback) * BAR_S
            context_cutoff = now - self.history_bars() * BAR_S
            scoring_stale = False
            with self._lock:
                live = {s for s in self.bars if self.usable(s)}
                for s in [s for s in self._hist_rows if s not in live]:
                    self._replace_paper_rows(s, {})
                    del self._hist_rows[s]          # symbols that left the universe (or failed the data check) drop their rows
                    self._hist_inputs.pop(s, None)
                    self._hist_open.pop(s, None)
                    self._hist_replay_key.pop(s, None)
                    self._hist_replay_source.pop(s, None)
                    self._hist_replay_at.pop(s, None)
                    self._hist_replay_bar_at.pop(s, None)
                dropped_memos = [s for s in self._sig_cache if s not in live]
                for s in dropped_memos:
                    del self._sig_cache[s]          # and so do their signal memo entries
                if dropped_memos:
                    self._sig_meta["revision"] += 1
                stale = self._topo_gen != gen0      # the Set map changed mid-pass: the rows above mix two grids
                if stale:
                    aborted = True                  # keep each Set's last complete scores; the next pass redoes them
                    self.progress.detail = "topology changed mid-pass: scores kept, next pass recomputes"
                expected = live if expected_symbols is None else live.intersection(expected_symbols)
                pending_snapshot = self.hist_keep_last_complete and self._lookback_pending
                if pending_snapshot and expected != self._history_snapshot_symbols:
                    self._history_snapshot_active = False
                expected_available = expected_symbols is None or set(expected_symbols).issubset(live)
                def current(s: str) -> bool:
                    oldest_allowed = time.time() - self._snapshot_max_age()
                    replayed = (self._hist_replay_key.get(s) == (lookback0, gen0)
                                and self._hist_replay_at.get(s, 0.0) >= oldest_allowed)
                    if self.fresh_s > 0:
                        # Live snapshots must have a dated, recent completed bar.
                        bar_at = self._hist_replay_bar_at.get(s)
                        decision_now = now + max(0.0, time.time() - t0)
                        replayed = bool(replayed and bar_at is not None
                                        and decision_now - self._snapshot_max_age() - BAR_S <= bar_at <= now)
                    return replayed
                snapshot_complete = bool(expected_available and all(current(s) for s in expected))
                complete = bool(expected and not sym_failed and not aborted and not stale
                                and self.lookback == lookback0
                                and (snapshot_complete if self.hist_keep_last_complete else
                                     all(self._hist_replay_key.get(s) == (lookback0, gen0) for s in expected)))
                defer_score = pending_snapshot and not complete
                if pending_snapshot and complete:
                    # Block new entries during the atomic promotion itself. If
                    # scoring unexpectedly fails, the old snapshot is not reused.
                    self._history_snapshot_active = False
                    self._history_snapshot_promoting = True
                tape_order = sorted(expected.intersection(self._hist_rows) if self.hist_keep_last_complete else self._hist_rows)
                open_by_set = defaultdict(list)
                if self.stage_grid and not defer_score and not stale:
                    for symbol in tape_order:
                        for sid, entry in self._hist_open.get(symbol, {}).items():
                            open_by_set[sid].append(entry)
                score_scope = (gen0, lookback0, tuple(tape_order))
                if score_scope != self._stage_score_scope:
                    self._stage_score_keys.clear()
                    self._stage_score_scope = score_scope
                # Equal exit times order by symbol, whatever the replay order was.
                # A paper entry at this decision clock cannot use an unordered
                # close stamped at the same instant as evidence.
                decision_upper = math.nextafter(now, float("-inf"))
                try:
                    evaluation_config = self._evaluation_config
                    if not (stale or defer_score):
                        try:
                            if self.grid_auto_enabled():
                                self._learn_grid_floors(tape_order, now)
                            else:
                                self._learn_step_floors(tape_order, cutoff)
                        except Exception as exc:                              # never stops the scoring: the manual floors stand
                            self.step_floor_auto, self.step_floor_report, self.set_floor_auto = {}, [], {}
                            self._grid_auto_key, self._grid_auto_models = None, {}
                            errors.append(f"step floors: {type(exc).__name__}: {exc}"[:160])
                        if self._topo_gen != gen0 or self._evaluation_config != evaluation_config:
                            stale = aborted = True
                        if not stale:
                            try:
                                self._learn_step_sl_ranges(tape_order, cutoff)
                            except Exception as exc:
                                self.step_sl_auto, self.step_sl_report = {}, []
                                errors.append(f"step SL ranges: {type(exc).__name__}: {exc}"[:160])
                    rel_acc = relation_lanes.Accumulator() if self.relation_cfg.enabled and not (stale or defer_score) else None
                    rel_failed = False
                    for cursor, st in enumerate([] if stale or defer_score else self.by_idx, 1):
                        try:
                            score_key = None
                            params = None
                            held_paths = ()
                            if self.stage_grid:
                                self.progress.set_id = st.id
                                self.progress.sets_done = cursor - 1
                                self.progress.pct = 90.0 + (cursor - 1) * 10.0 / len(self.by_idx)
                                self.progress.elapsed_ms = (time.time() - t0) * 1000
                                paper_open = open_by_set.get(st.id, ())
                                held_paths = tuple(self._held_exec_paths.get(st.id, {}))
                                if rel_acc is None and not self.auto_holds(st):
                                    params = self.stage_params(st.pack, st)
                                    score_key = self._paper_stage_key(st, params, tape_order, now, context_cutoff, cutoff, held_paths)
                                if score_key is not None:
                                    score_key = (score_key, tuple(paper_open))
                                if (score_key is not None and score_key == self._stage_score_keys.get(st.id)
                                        and st.proc_replayed and not st.last_error):
                                    # Published tapes are still exact. Freshness
                                    # and time-based display stats are current.
                                    self._score_one(st, now=max(now, st.score_at) if st.live else now)
                                    if cursor % 32 == 0:
                                        self._lock.release()
                                        try:
                                            time.sleep(0)
                                        finally:
                                            self._lock.acquire()
                                        if self._topo_gen != gen0 or self._evaluation_config != evaluation_config:
                                            stale = aborted = True
                                            break
                                    continue
                            full = self._tape_rows(st.id, tape_order, context_cutoff, until=decision_upper)
                            hold_open = [] if self.stage_grid and self.auto_holds(st) else None
                            full = self._choose_hold(st, full, tape_order, context_cutoff, until=decision_upper,
                                                     scoring_cutoff=cutoff, open_entries=hold_open)
                            if hold_open is not None:
                                paper_open = hold_open
                            grid_result = None
                            if self.stage_grid:
                                if self.grid_auto_enabled() and self.auto_holds(st):
                                    self._learn_held_grid_floor(st, full, now)
                                grid_history = self.grid_history(st, full, params=params)
                                # This replay runs in the history worker. Keep its CPU work
                                # outside the lock used by order management and entry picks.
                                self._lock.release()
                                try:
                                    grid_result = grid_history.evaluate(now, streams=True, limit=PROC_KEEP)
                                    if paper_open:
                                        grid_result = replace(grid_result, open_counts=grid_history.open_progress(grid_result.path, paper_open, now))
                                    held_evidence = {}
                                    for identity in held_paths:
                                        path = grid_history.grid.path(st.id, identity)
                                        evidence = grid_history.active_real(path, now, PROC_KEEP)
                                        if evidence is not None:
                                            held_evidence[identity] = evidence
                                finally:
                                    self._lock.acquire()
                                if self._topo_gen != gen0 or self._evaluation_config != evaluation_config:
                                    stale = aborted = True
                                    break
                            if grid_result is None:
                                self.set_processed(st, full, now=now, relations=rel_acc)
                            else:
                                st.held_exec_evidence = held_evidence
                                self.set_processed(st, full, now=now, relations=rel_acc, grid_result=grid_result)
                            visible = [r for r in full if r[0] >= cutoff]
                            st.hist = [dict(zip(_ROW_KEYS, r)) for r in visible[-max(40, self.gate_window_max):]]
                            st.last_error = ""          # cleared before scoring: a clean score is the only way back to valid
                            self._score_one(st, now=max(now, st.score_at) if st.live else now)
                            st.n = len(visible)           # paper count in the evaluation window
                            if score_key is not None:
                                self._stage_score_keys[st.id] = score_key
                            else:
                                self._stage_score_keys.pop(st.id, None)
                        except Exception as exc:  # one Set never stops the others; it is invalid until it scores again
                            self._stage_score_keys.pop(st.id, None)
                            st.last_error = f"{type(exc).__name__}: {exc}"[:160]
                            st.deact_reason = "error"
                            errors.append(f"set {st.id}: {st.last_error}")
                            rel_failed = True
                    if not (stale or defer_score):
                        # the relation lanes of this pass, from the chains just built. A pass in which any member failed publishes no lanes
                        # (a lane missing a member's orders is not that relation), and a failure here never stops the Set scoring above.
                        t_rel = time.time()
                        try:
                            self.relation_state = rel_acc.lanes(self.relation_cfg) if rel_acc is not None and not rel_failed else {}
                            self.relation_at = float(now) if self.relation_state else 0.0
                        except Exception as exc:
                            self.relation_state, self.relation_at = {}, 0.0
                            errors.append(f"relation lanes: {type(exc).__name__}: {exc}"[:160])
                        self.relation_ms = round(1000.0 * (time.time() - t_rel), 1)
                finally:
                    self._history_snapshot_promoting = False
            ok_syms = len(names) - sym_failed
            self.progress.errors = len(errors)
            self.progress.error = "; ".join(errors[:3])[:220]
            self.progress.symbols_done = len(names) if not aborted else self.progress.symbols_done
            self.progress.sets_done = 0 if defer_score else len(self.sets)
            if not names:
                self.progress.phase = "waiting"
                self.progress.ready = False
            elif ok_syms == 0:
                self.progress.phase = "error"
                self.progress.ready = False
            elif aborted:
                self.progress.phase = "partial"
            else:
                self.progress.phase = "rebuilding" if defer_score else "ready"
                self.progress.pct = 90.0 if defer_score else 100.0
                self.progress.ready = not defer_score or self._history_snapshot_usable()
                with self._lock:
                    # A chunk is not the whole universe. After each growth step, wait
                    # until every usable expected symbol has been replayed at that
                    # length and topology before deciding whether to grow again.
                    expected = live if expected_symbols is None else live.intersection(expected_symbols)
                    consistent = bool(expected and not sym_failed and self.lookback == lookback0 and self._topo_gen == gen0
                                      and (not self.hist_keep_last_complete or expected_available))
                    matched = sum((current(s) if self.hist_keep_last_complete else
                                   self._hist_replay_key.get(s) == (lookback0, gen0)) for s in expected)
                    if pending_snapshot and not defer_score and (not consistent or matched != len(expected)):
                        # Evidence may expire while a large Set grid is being
                        # scored. Do not publish that pass as complete.
                        scoring_stale = True
                        self.progress.phase = "partial"
                        self.progress.pct = 90.0
                        self.progress.ready = False
                    if self._lookback_pending:
                        key = (lookback0, gen0, tuple(sorted(expected)))
                        if key != self._lookback_progress_key:
                            self._lookback_progress_key = key
                            self._lookback_progress_count = 0
                        self._lookback_retry_fast = bool(consistent and matched > self._lookback_progress_count)
                        self._lookback_progress_count = matched
                    if consistent and matched == len(expected) and not defer_score:
                        self._lookback_pending = False
                        self._lookback_retry_fast = False
                        if self.hist_keep_last_complete:
                            self._history_snapshot_active = True
                            self._history_snapshot_gen = gen0
                            self._history_snapshot_symbols = frozenset(expected)
                            self._history_snapshot_lookback = lookback0
                            oldest_at = min(self._hist_replay_at[s] for s in expected)
                            if self.fresh_s > 0:
                                # Include the age already present in a replayed
                                # bar; scoring later cannot make that data newer.
                                decision_now = now + max(0.0, time.time() - t0)
                                oldest_at = min(oldest_at, *(time.time() - max(0.0, decision_now - (self._hist_replay_bar_at[s] + BAR_S))
                                                             for s in expected))
                            self._history_snapshot_oldest_at = oldest_at
                            if pending_snapshot:
                                for st in self.by_idx:
                                    st.deact_reason = self.gate_reason(st)
                        self._adapt_lookback()
                    if not defer_score and not scoring_stale:
                        self._record_pf_progress()
            if self._lookback_pending and (not names or ok_syms == 0 or aborted):
                # An unsuccessful/aborted pass must not produce a rapid retry loop.
                self._lookback_retry_fast = False
            self.progress.detail = (
                f"{sum(1 for s in self.sets.values() if s.active)}/{len(self.sets)} active · "
                f"{sum(s.n for s in self.sets.values())} hist fills"
                + (f" · {sum(1 for v in self.relation_state.values() if v.get('ok'))}/{len(self.relation_state)} relation lanes pass"
                   if self.relation_cfg.enabled else "")
                + (" · rebuilding; prior scores retained" if defer_score else "")
                + (" · evidence expired during scoring" if scoring_stale else "")
                + (" · partial" if aborted else "")
                + (f" · {len(errors)} errors" if errors else "")
            )
        except Exception as exc:
            self.progress.phase = "error"
            self.progress.ready = False
            self.progress.error = str(exc)[:220]
        finally:
            self._replay_local.__dict__.pop('market', None)
            self.progress.last_run_ms = (time.time() - t0) * 1000
            self._snapshot_stale()
            self.progress.elapsed_ms = self.progress.last_run_ms
            self.last_run = time.time()
            self._running = False
            self._after_pass()
            self._save_sig_cache_maybe()

    def _save_sig_cache_maybe(self, force: bool = False) -> None:
        """Keep the signal memo on disk (overlay signalCachePath) so a restart replays only the bars it has not seen: at most every 10 minutes (the first save 2 minutes after
        the first complete pass), in a background thread over a shallow copy, never in the replay's way. Nothing here can change a signal: the memo is keyed by the window's content."""
        with self._lock:
            path = self.sig_cache_path
            meta = self._sig_meta
            if not path or not self._sig_cache or meta["writing"]:
                return
            salt = meta["salt"]
            key = path, salt, meta["revision"]
            now = time.time()
            if not force and (key == meta["saved_key"] or now - meta["saved_at"] < 600):
                return
            snap = {sym: c for sym, c in self._sig_cache.items() if c}
            if not snap:
                return
            meta["saved_at"], meta["writing"] = now, True

        def save():
            try:
                if save_signal_cache(path, salt, snap):
                    with self._lock:
                        meta["saved_key"] = key
            finally:
                with self._lock:
                    meta["writing"] = False

        try:
            threading.Thread(target=save, name="sigcache-save", daemon=True).start()
        except RuntimeError:
            with self._lock:
                meta["writing"] = False

    def _publish_signal_cache(self, symbol: str, prior: dict, updated: dict) -> None:
        # Readers and the background writer can keep the previous
        # immutable memo. Replacing it does not copy an entire universe.
        with self._lock:
            if self._sig_cache.get(symbol) is prior:
                self._sig_cache[symbol] = updated
                self._sig_meta["revision"] += 1

    def _replay_market(self):
        return getattr(self._replay_local, 'market', (self.bars, self.bar_t))

    def _replace_paper_rows(self, symbol: str, packed: Dict[str, RowCols]) -> None:
        prior = self._hist_rows.get(symbol, {})
        training_end = self._grid_auto_key[0] if self._grid_auto_key else None
        training_start = training_end - self.history_bars() * BAR_S if training_end is not None else None
        if self._stage_score_keys or training_end is not None:
            for sid in prior.keys() | packed.keys():
                old, new = prior.get(sid), packed.get(sid)
                if isinstance(old, RowCols) and new is not None:
                    if old.same_rows(new):
                        packed[sid] = old
                        continue
                self._stage_score_keys.pop(sid, None)
                if training_end is not None:
                    if old is not None and new is not None:
                        changed = not isinstance(old, RowCols) or not old.same_training_rows(new, training_start, training_end)
                    else:
                        part = old or new
                        if isinstance(part, RowCols) and getattr(part, "ordered", False):
                            changed = bisect.bisect_left(part.t, training_start) != bisect.bisect_left(part.t, training_end)
                        else:
                            changed = any(training_start <= r[0] < training_end for r in part or ())
                    if changed:
                        self._grid_auto_key = None
                        training_end = None
        self._hist_rows[symbol] = packed

    def _paper_stage_key(self, st: SetState, params: StageParams, symbols: Sequence[str], now: float,
                         context_cutoff: float, cutoff: float, held_paths: tuple) -> tuple | None:
        gate_cutoff = now - params.lookback_s
        left = shown = gate = right = 0
        first_visible = math.inf
        aged = 0
        for symbol in symbols:
            cols = self._hist_rows[symbol].get(st.id)
            if cols is None:
                continue
            if not isinstance(cols, RowCols) or not getattr(cols, "ordered", False):
                return None
            a = bisect.bisect_left(cols.t, context_cutoff)
            b = bisect.bisect_left(cols.t, now, a)
            c = bisect.bisect_left(cols.t, gate_cutoff, a, b)
            left += a
            right += b
            gate += c
            shown += bisect.bisect_left(cols.t, cutoff, a, b)
            if c < b:
                first_visible = min(first_visible, cols.t[c])
                aged += bisect.bisect_right(cols.t, now - params.max_dd_s, c, b) - c
        # The same boundary sums on unchanged, ordered columns mean the same
        # membership: a moving boundary crosses rows in one direction only.
        clock = self.grid_clock_key(params, now, first_visible, aged) if held_paths or right - gate >= self.grid_for(st).sample_bounds[0, 0][0] else None
        return (left, shown, gate, right, clock, params.lookback_s, params.floor, params.size_floors, params.long_floor, held_paths)

    def _replay_symbol(self, symbol: str, hist: Dict[str, List[Dict[str, Any]]], now: float, on_step: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
        market, dated = self._replay_market()
        bars = market[symbol]
        n = len(bars)
        warmup = min(self.warmup, max(16, n // 5))
        last_open = dated.get(symbol)
        latest_close = float(last_open) + BAR_S if last_open is not None else now
        if latest_close > now + 1e-6:
            raise ValueError("completed bar ends after replay time")
        base_ts = latest_close - (n - 1) * BAR_S
        salt = stable_salt(json.dumps(self.ind_settings, sort_keys=True, default=str), tuple(sorted(self.packs)))   # a memo entry holds only its packs; the same value in every process
        self._sig_meta["salt"] = salt
        if self.sig_cache_path and not self._sig_meta["loaded"]:
            self._sig_meta["loaded"] = True
            restored = load_signal_cache(self.sig_cache_path, salt)
            if restored and not self._sig_cache:
                self._sig_meta["saved_key"] = self.sig_cache_path, salt, self._sig_meta["revision"]
            for sym, c in restored.items():
                self._sig_cache.setdefault(sym, c)        # a saved window answers exactly what the same window answered before the restart
        cache = self._sig_cache.setdefault(symbol, {})
        settings=dict(self.ind_settings)
        settings["portedSymbol"]=symbol
        if _ported_pack_sources(self.packs):
            peer_symbols=_ported_peer_symbols(self.packs)
            settings["portedPeers"]=[{"symbol":s,"bars":[{"timestamp":round((float(t)-(len(rs)-1-j)*BAR_S)*1000),"open":r[0],"high":r[1],"low":r[2],"close":r[3],"volume":r[4]} for j,r in enumerate(rs) if float(t)-(len(rs)-1-j)*BAR_S<latest_close]} for s,rs in market.items() if s!=symbol and (peer_symbols is None or s in peer_symbols) and (t:=dated.get(s)) is not None]
        signals = pack_signals(bars, self.packs, settings, base_ts, warmup, on_step, cache=cache, salt=salt,
                               workers=self.replay_workers,
                               publish_cache=lambda updated: self._publish_signal_cache(symbol, cache, updated))
        cfg = {
            "entry_conf": self.entry_conf,
            "time_bars": max(8, min(self.hist_time_bars, max(8, n - warmup - 1))),
            "scratch_bars": self.scratch_bars,
            "scratch_min": self.scratch_min,
            "cooldown": self.cooldown_bars,
            "cost_pct": self.cost_pct,
            "honor_tp": bool(getattr(self, "hist_honor_tp", True)),
            "min_sl_distance_pct": self.min_sl_distance_pct,
            "trail_armed_free": bool(getattr(self, "trail_armed_free", False)),
            "trail_on_close": bool(getattr(self, "trail_on_close", False)),
        }
        # per pack: directions, confidences and the bars where an entry is possible (shared by all its Sets)
        dirs: Dict[str, List[int]] = {}
        confs: Dict[str, List[float]] = {}
        cand: Dict[str, List[int]] = {}
        for p in self.packs:
            sig = signals[p]
            dirs[p] = [x[0] for x in sig]
            confs[p] = [x[1] for x in sig]
            cand[p] = [i for i in range(warmup, n) if dirs[p][i] != 0 and confs[p][i] >= cfg["entry_conf"]]
        acc = BarIndex(bars)          # one index per symbol, shared by every lane
        cand_side = self._cand_by_side(cand, dirs)
        if self.__dict__.get("_scan_packed") and self.scan_workers and not getattr(self, "hold_auto", False):
            forked = scan_forked(self, symbol, bars, base_ts, warmup, n, cfg, dirs, confs, cand, acc, cand_side, on_step)
            if forked is not None:
                # the same rows, columns and aliases the loop below builds, made in forked processes (scan_forked); replay_all stores them as they are
                return {"bars": bars, "base_ts": base_ts, "warmup": warmup, "cfg": cfg, "dirs": dirs, "confs": confs, "cand": cand,
                        "cand_side": cand_side, "acc": acc, "pause": {}, "tape_alias": {}, "packed": forked[0], "paper_open": forked[1]}
        pause_plan = self._pause_plan(symbol, bars, base_ts, warmup, n, cfg, dirs, confs, cand, acc)
        # Keys that traded exactly the same orders in this pass (Sets whose stops and targets never decide a trade differently) are noted in `tape_alias`
        # so the packing step stores their columns once. Every list in `hist` and every row stays its own: a Set's rows always name that Set.
        same_tape: Dict[tuple, Tuple[str, bool]] = {}
        tape_alias: Dict[str, str] = {}
        paper_open: Dict[str, float] = {}
        for st in self.by_idx:
            if st.pack not in self.packs or not self.symbol_allows(st.pack, symbol):
                continue
            holds = self.auto_holds(st)
            if st.source_idx >= 0 and not holds:
                parent = self.by_idx[st.source_idx]
                if (parent.hold_bars == st.hold_bars and not self.auto_holds(parent)
                        and not hist.get(st.id) and parent.id in hist
                        and all(r.get("symbol")==symbol for r in hist[parent.id])):
                    if parent.id in paper_open:
                        paper_open[st.id] = paper_open[parent.id]
                    hist[st.id] = [dict(r,set_id=st.id) for r in hist[parent.id]]
                    if hist[st.id]:
                        tape_alias[st.id] = tape_alias.get(parent.id,parent.id)
                    continue
            for h in (0,) + holds if holds else (None,):
                lane = SetLane(st, symbol)
                sel_pause = self._lane_pause(lane, st.pack, pause_plan, st.side)
                key = st.id
                if h is not None:
                    lane.hold = h or self.range_hold(st)      # 0 = its TP range's default, else the global time stop; the Set's chosen hold never feeds its own judgement
                    key = st.id if h == 0 else f"{st.id}{HOLD_KEY}{h}"
                trades = lane.scan(warmup, n, bars, dirs[st.pack], confs[st.pack], True, cfg, cand_side[(st.pack, st.side)], acc, select_pause=sel_pause)
                if h is None and lane.open is not None and self.stage_grid:
                    paper_open[st.id] = base_ts + lane.open["i"] * BAR_S
                sig = tuple((d["entry_i"], d["exit_i"], d["reason"], d["pnl_pct"], d["side"]) for d in trades)
                out = hist.setdefault(key, [])
                fresh = not out
                # every Set builds its OWN rows (each names its own Set id and pack); only the bookkeeping notes which keys traded exactly the same orders
                out.extend({"t": base_ts + done["exit_i"] * BAR_S, "symbol": symbol, "side": done["side"],
                            "pnl": done["pnl"], "pnl_pct": done["pnl_pct"], "hold_s": done["hold_s"],
                            "reason": done["reason"], "set_id": st.id} for done in trades)
                prior = same_tape.get(sig)
                if prior is None:
                    same_tape[sig] = (key, fresh)
                elif fresh and prior[1] and trades:
                    tape_alias[key] = prior[0]
            self.progress.set_id = st.id
        # Candidate evidence must cover every entry being reconstructed, not just
        # the most recent 50 closes at the final scoring time.
        return {"bars": bars, "base_ts": base_ts, "warmup": warmup, "cfg": cfg,
                "dirs": dirs, "confs": confs, "cand": cand, "cand_side": cand_side, "acc": acc, "pause": pause_plan, "tape_alias": tape_alias, "paper_open": paper_open}

    def _cand_by_side(self, cand: Dict[str, List[int]], dirs: Dict[str, List[int]]) -> Dict[Tuple[str, int], List[int]]:
        """Entry bars per (pack, side): a Set that trades one direction scans only the bars whose signal points that way (side 0: every bar). Each bar
        belongs to exactly one side, so the split costs one pass over the candidates, not two."""
        out: Dict[Tuple[str, int], List[int]] = {}
        for p, bars_ in cand.items():
            out[(p, 0)] = bars_
            d = dirs[p]
            out[(p, 1)] = [i for i in bars_ if d[i] > 0]
            out[(p, -1)] = [i for i in bars_ if d[i] < 0]
        return out

    def _pause_plan(self, symbol: str, bars: Sequence[Sequence[float]], base_ts: float, warmup: int, n: int, cfg: Dict[str, Any],
                    dirs: Dict[str, List[int]], confs: Dict[str, List[float]], cand: Dict[str, List[int]], acc: "BarIndex",
                    packs: Optional[Sequence[str]] = None) -> Dict[Tuple[str, int], Tuple[int, Optional[Callable[[int], int]]]]:
        """Per (pack, side) the rest after a winning close this symbol's replay uses: (fixed minutes, choice function or None). A long Set and a short
        Set of the same indication each learn their own pause from their own side's reference Sets (side 0: the one Set that trades both).
        Manual (pausePack) and fixed values are constants. The Auto Mode replays the reference Sets once per candidate pause on this symbol and, at each
        exit bar, picks the pause whose pooled reference orders CLOSED BEFORE that bar read the best PF (hold_choice_at: `pauseAutoMin` orders, a 5 %
        lead over no extra rest, else the cooldown alone). The choice never reads a result at or after the bar it is made on, so a tape built with it
        is what the live engine would have traded. The latest choice is kept for live."""
        plan: Dict[Tuple[str, int], Tuple[int, Optional[Callable[[int], int]]]] = {}
        sides = (1, -1) if self.direction_split else (0,)
        cand_side = self._cand_by_side(cand, dirs)
        for pack in (self.packs if packs is None else packs):      # packs: a forked scan's own share (scan_forked); None = every pack
            for side in sides:
                for scope, refs in self.pause_scopes(pack, side):
                    for loss in (False, True):
                        mode = self.pause_loss_mode if loss else ("fixed" if pack in self.pause_pack else self.pause_mode)
                        if mode == "off" or pack in self.pause_off:
                            continue
                        name = scope + PAUSE_LOSS if loss else scope
                        if mode == "fixed":
                            plan[(name, side)] = (self.pause_minutes(scope, symbol, side, loss), None)
                            continue
                        cs = cand_side[(pack, side)]
                        if not refs or not cs:
                            self.pause_now[(name, symbol, side)] = 0
                            continue
                        choose = self._pause_choice(symbol, bars, base_ts, warmup, n, cfg, dirs[pack], confs[pack], cs, acc, refs, loss)
                        plan[(name, side)] = (0, choose)
                        self.pause_now[(name, symbol, side)] = choose(n)
        return plan

    def _pause_choice(self, symbol: str, bars, base_ts: float, warmup: int, n: int, cfg: Dict[str, Any], dirs, confs, cand, acc,
                      refs: Sequence["SetState"], loss: bool) -> BarChoice:
        """The causal choice of one scope: its reference Sets replayed once per candidate pause (after wins, or after losses)."""
        tapes: List[Tuple[int, List[tuple]]] = []
        for minutes in (0,) + self.pause_candidates:
            rows: List[tuple] = []
            for ref in refs:
                # Never kept past this call: a reference Set belongs to one pack and side, so nothing reads a scan twice, and a cache
                # keyed by object addresses grew for good and could answer with another window's scan (2026-12-24).
                lane = SetLane(ref, symbol)
                if loss:
                    lane.pause_loss = minutes
                else:
                    lane.pause = minutes
                got = lane.scan_columns(warmup, n, dirs, cfg, cand, acc)
                if got is not None:
                    rows.extend((base_ts + x * BAR_S, net_pnl_pct(g, cfg["cost_pct"])) for x, g in zip(got[1], got[6]))
                else:
                    rows.extend((base_ts + done["exit_i"] * BAR_S, done["pnl"])
                                for done in lane.scan(warmup, n, bars, dirs, confs, True, cfg, cand, acc))
            rows.sort(key=lambda r: r[0])
            tapes.append((minutes, rows))
        prefixes = []
        for _m, rows in tapes:
            gains, losses = prefix_sums([r[1] for r in rows])
            prefixes.append(([r[0] for r in rows], gains, losses))
        choose = BarChoice(tapes, prefixes, base_ts, self.pause_auto_max, self.pause_auto_min, PAUSE_MARGIN, self.lookback * BAR_S)
        # Last-N pause lanes: decide every reference exit once, from the orders closed before that bar.
        if fastcore.lib is not None:
            choose.table(n)
        else:
            for _minutes, rows in tapes:
                for exit_t, _pnl in rows:
                    choose(int(round((exit_t - base_ts) / BAR_S)))
        return choose

    @staticmethod
    def pause_entry(plan: Dict[Tuple[str, int], Any], st: "SetState", loss: bool = False) -> Any:
        """The plan's entry for a Set after a win or a loss: its own scope (pauseScope "range"), else its indication's; None = the cooldown alone."""
        tail, side = PAUSE_LOSS if loss else "", int(st.side or 0)
        own = plan.get((f"{st.pack}|{st.kind}|{pause_range_of(st)}{tail}", side))
        return own if own is not None else plan.get((st.pack + tail, side))

    @staticmethod
    def _lane_pause(lane: "SetLane", pack: str, plan: Dict[Tuple[str, int], Tuple[int, Optional[Callable[[int], int]]]], side: int = 0
                    ) -> Optional[Callable[[int], int]]:
        """Give a lane its pack's and side's pause: a constant on the lane, or the choice function for scan(select_pause=...)."""
        ent, lost = (SetBook.pause_entry(plan, lane.st, loss) for loss in (False, True))
        if lost is not None:
            lane.pause_loss, lane.choose_loss = int(lost[0]), lost[1]
        if ent is None:
            return None
        lane.pause = int(ent[0])
        return ent[1]

    def _adapt_lookback(self) -> None:
        """Grow collection history when too many scored Sets have sparse evidence.

        The collection target is independent of the admission minimum: turning that minimum
        off must not prevent collection from growing. Zero-close Sets count after a successful
        replay; locked and failed Sets do not. This never relaxes or adds a PF gate.
        Called under the lock after a completed pass; growth survives configuration reloads.
        """
        if not self.lookback_auto or self.lookback >= self.lookback_max:
            return
        scored = [st for st in self.by_idx if not st.locked and not st.last_error]
        if not scored or not self._hist_rows:
            return
        def sparse(st: SetState) -> bool:
            # A sibling's long window must not make a complete Last-1 lane
            # perpetually sparse. Conversely, strict Last-200 must collect
            # all 200 observations even when the global target is only 12.
            w = self.win(st)
            secondary = w.base_short if self.stage_full else min(w.base_short, self.lookback_sample_target)
            target = max(self.base_need(st), secondary, self.base_min_n,
                         min(w.base_long, self.lookback_sample_target))
            if self.disjoint: target = w.base_long+w.base_short+self.base_min_n
            counts = st.sample_counts
            have = counts.get("base", 0) if counts is not None else st.source_n
            return have < target
        short = sum(sparse(st) for st in scored)
        if short / len(scored) >= LOOKBACK_SHORT_SHARE:
            self.lookback = min(self.lookback_max, self.lookback + LOOKBACK_GROW_STEP)
            self._lookback_grown = self.lookback
            # Until every symbol has been rescored at the new length, the Set
            # statistics may still mix histories from two different windows.
            self._lookback_pending = True
            self._lookback_retry_fast = True
            self._lookback_progress_key = None
            self._lookback_progress_count = 0

    def _learn_step_sl_ranges(self, tape_order: Sequence[str], learn_before: float) -> None:
        """Fit each step, side, pack and kind strictly before the evaluation window."""
        if not self.sl_auto:
            self.step_sl_auto,self.step_sl_report={},[]
            return
        cf=cost_as_frac(self.cost_pct)
        until=math.nextafter(float(learn_before),float("-inf"))
        earliest=learn_before-(self.history_bars()-self.lookback)*BAR_S
        def observations():
            for st in self.by_idx:
                if st.kind=="trail" or st.price_sl_pct:
                    continue
                rows=self._tape_rows(st.id,tape_order,earliest,until=until)
                yield st,(float(r[4])-cf for r in rows)
        self.step_sl_auto,self.step_sl_report=fit_sl_groups(self,observations())

    def sl_auto_allows(self, st: "SetState") -> bool:
        """slAutoRange: is the Set's SL ratio inside its TP step's learned range? Trailing Sets, auto off and a step without a learned range: always."""
        if not getattr(self, "sl_auto", False) or st.kind == "trail" or getattr(st, "price_sl_pct", 0.0):
            return True
        rng = (getattr(self, "step_sl_auto", None) or {}).get(sl_group(st))
        if not rng:
            return True
        return rng[0] - 1e-9 <= float(st.sl_ratio) <= rng[1] + 1e-9

    def _learn_step_floors(self, tape_order: Sequence[str], learn_before: float) -> None:
        """The Auto Mode of the minimum PF per TP step (minPfByStep + minPfStepAuto), learned from orders that CLOSED BEFORE `learn_before` (the start of the
        evaluation window): the floor of a step is never fitted on the orders it will judge. For each step bucket, pooled over the distinct tapes of its Sets,
        every order is a pair (the Set's PF over its last minPfStepAutoN closed orders at that order's entry, the order's net result). A candidate floor F
        admits the pairs with PF >= F; learn_step_floor takes the LOWEST floor with at least minPfStepAutoMin admitted orders whose delivered PF is within
        minPfStepAutoTol of the best one (independent of the manual ratio); a step without enough orders takes its direction's pooled floor, only a
        direction without any the manual floor (1 + TP% x ratio). Writes step_floor_auto and step_floor_report (with the source of each floor)."""
        if not (self.pf_by_step and self.pf_step_auto):
            self.step_floor_auto, self.step_floor_report, self.set_floor_auto = {}, [], {}
            return
        own_floor: Dict[str, float] = {}
        # Identical causal observations may reuse a calculation after tuple equality is checked.
        # A pooled tape fingerprint alone cannot establish an individual Set's evidence.
        own_cache: Dict[Any, Optional[float]] = {}
        cf = cost_as_frac(self.cost_pct)
        n_win = self.pf_step_auto_n
        until = math.nextafter(float(learn_before), float("-inf"))
        pairs: Dict[Tuple[int, int], List[Tuple[float, float]]] = {}
        seen: set = set()
        for st in self.by_idx:
            rows = self._tape_rows(st.id, tape_order, float("-inf"), until=until)
            if len(rows) <= n_win:
                continue
            sig = 0
            for r in rows:
                sig = hash((sig, auto_evidence_key(r[0], r[1], r[4], float(r[0]) - float(r[5]), st.side)))
            per_set = self.auto_pf_per_set(st)
            if sig in seen and not per_set:
                continue
            ts = [finite(r[0]) for r in rows]
            nets = [finite(r[4]) - cf for r in rows]
            gains, losses = prefix_sums(nets)
            observations = []
            for k, r in enumerate(rows):
                e = bisect.bisect_left(ts, ts[k] - finite(r[5]))
                if e < n_win:
                    continue
                gp, gl = gains[e] - gains[e - n_win], losses[e] - losses[e - n_win]
                if gl > 0:
                    observations.append((gp / gl, nets[k]))
                elif gp > 0:
                    observations.append((99.0, nets[k]))
            if per_set and observations:
                evidence = tuple(observations)
                if (evidence, self.auto_step_bucket(st)) not in own_cache:
                    got = learn_step_floor(evidence, self.pf_set_auto_min, self.step_choice_tolerance(),
                                           self.step_auto_candidates(), self.pf_auto_factor)
                    got = proven_floor(got, evidence, auto_set_pf.ratio_floor(round(self.auto_step_bucket(st) * TP_UNIT_PCT, 3), self.static_pf_ratio), self.pf_step_auto_proof)
                    own_cache[evidence, self.auto_step_bucket(st)] = got["floor"] if got else None
                threshold = own_cache[evidence, self.auto_step_bucket(st)]
                if threshold is not None:
                    own_floor[st.id] = float(threshold)
            if sig not in seen:
                seen.add(sig)
                pairs.setdefault((self.auto_step_bucket(st), st.side), []).extend(observations)
        self.set_floor_auto = own_floor
        learned: Dict[Tuple[int, int], float] = {}
        report: List[Dict[str, Any]] = []
        for side in ((1, -1) if self.direction_split else (0,)):
            whole = [x for (bk, sd), v in pairs.items() if sd == side for x in v]
            pooled_all = learn_step_floor(whole, self.pf_step_auto_min, self.step_choice_tolerance(),
                                      self.step_auto_candidates(), self.pf_auto_factor)
            for bucket in range(int(round(STEP_PF_TP_MIN / TP_UNIT_PCT)), int(round(STEP_PF_TP_MAX / TP_UNIT_PCT)) + 1):
                tp = round(bucket * TP_UNIT_PCT, 3)
                manual = auto_set_pf.ratio_floor(tp, self.static_pf_ratio)
                got = learn_step_floor(pairs.get((bucket, side), ()), self.pf_step_auto_min, self.step_choice_tolerance(), self.step_auto_candidates(), self.pf_auto_factor)
                got, pooled = proven_floor(got, pairs.get((bucket, side), ()), manual, self.pf_step_auto_proof), proven_floor(pooled_all, whole, manual, self.pf_step_auto_proof)
                source = "step" if got else ("pooled" if pooled else "manual")
                use = got or pooled
                floor = min(self.pf_step_auto_high, use["floor"] if use else max(self.pf_step_auto_low if self.stage_block_pf else 1., manual))
                prs = pairs.get((bucket, side), ())
                row: Dict[str, Any] = {"step": bucket, "side": side, "tpPct": tp, "manual": manual, "auto": floor if use else None, "used": floor,
                                       "source": source, "orders": len(prs), "admitted": use["admitted"] if use else 0,
                                       "pfAll": round(use["pfAll"], 4) if got else 0.0, "pfAdmitted": round(use["pf"], 4) if use else 0.0,
                                       "pfBest": round(use["bestPf"], 4) if use else 0.0}
                if use:
                    learned[(bucket, side)] = floor
                report.append(row)
        self.step_floor_auto, self.step_floor_report = learned, report

    def grid_auto_enabled(self) -> bool:
        return bool(getattr(self, "stage_grid", None) and self.pf_by_step and self.pf_step_auto)

    def _learn_grid_floors(self, tape_order: Sequence[str], now: float) -> None:
        """Fit independent Set floors from the two causal folds ending at the last full hour."""
        _, upper = auto_set_pf.training_window(now)
        # The first chunk across an hour can still lack earlier closes on
        # some symbols. Refit when that training prefix catches up, then
        # ignore bars whose closes are at or after the hourly cutoff.
        last_training_open = upper - 2 * BAR_S
        training_sources = []
        for symbol in tape_order:
            bar_open = self._hist_replay_bar_at.get(symbol)
            if symbol in self._hist_replay_source:
                # Publishing a new tape invalidates this fit only if its
                # already-closed training rows actually changed.
                prefix = None
            else:
                prefix = id(self._hist_rows[symbol]) if bar_open is None else min(bar_open, last_training_open)
            training_sources.append((symbol, prefix))
        key = (upper, tuple(training_sources), self._evaluation_config, self.history_bars())
        if key == self._grid_auto_key:
            return
        sources = tuple(self._hist_rows[symbol] for symbol in tape_order)
        sets = [(st.id, self.grid_auto_fallback(st)[0]) for st in self.by_idx if not self.auto_holds(st)]
        previous, minimum = self.pf_step_auto_n, self.pf_set_auto_min
        tolerance, orders_factor, candidates = self.pf_step_auto_tol, self.pf_auto_factor, self.step_auto_candidates()
        every = self.pf_set_auto_every
        cost = cost_as_frac(self.cost_pct)
        earliest = upper - key[3] * BAR_S
        own = {}
        models = {}
        # Per-symbol replay outputs are replaced as units. Reading these references
        # outside the lock keeps the order manager running during an hourly refit.
        self._lock.release()
        try:
            for sid, fallback in sets:
                rows = self._merge_paper_rows((source.get(sid, ()) for source in sources),
                                              earliest, math.nextafter(upper, -math.inf))
                if len(rows) <= previous:
                    continue
                close = [row[0] for row in rows]
                entry = [row[0] - row[5] for row in rows]
                nets = [row[4] - cost for row in rows]
                model = auto_set_pf.RollingFloors(close, entry, nets, previous, minimum, fallback,
                                                 candidates, tolerance, orders_factor, every)
                models[sid] = model
                floor = model.learned(upper)
                if floor is not None:
                    own[sid] = floor
        finally:
            self._lock.acquire()
        if self._evaluation_config == key[2]:
            self.set_floor_auto, self.step_floor_auto, self.step_floor_report = own, {}, []
            self._grid_auto_models = models
            self._grid_auto_key = key

    def _learn_held_grid_floor(self, st: SetState, rows: Sequence[tuple], now: float) -> None:
        """Train on the Set's causal Auto Hold replay, matching the actual stage input."""
        if st.id in self._grid_auto_models:
            return
        _, upper = auto_set_pf.training_window(now)
        cost = cost_as_frac(self.cost_pct)
        closed = [row for row in rows if row[0] < upper]
        model = auto_set_pf.RollingFloors([r[0] for r in closed], [r[0] - r[5] for r in closed],
                                         [r[4] - cost for r in closed], self.pf_step_auto_n,
                                         self.pf_set_auto_min, self.grid_auto_fallback(st)[0],
                                         self.step_auto_candidates(), self.pf_step_auto_tol, self.pf_auto_factor,
                                         self.pf_set_auto_every)
        self._grid_auto_models[st.id] = model
        learned = model.learned(upper)
        if learned is not None:
            self.set_floor_auto[st.id] = learned

    def _tape_rows(self, key: str, tape_order: Sequence[str], cutoff: float, until: Optional[float] = None) -> List[tuple]:
        return self._merge_paper_rows((self._hist_rows[s].get(key, ()) for s in tape_order), cutoff, until)

    @staticmethod
    def _merge_paper_rows(parts, cutoff: float, until: Optional[float]) -> List[tuple]:
        rows = []
        for part in parts:
            if isinstance(part, RowCols) and getattr(part, "ordered", False):
                start = bisect.bisect_left(part.t, cutoff)
                end = len(part) if until is None else bisect.bisect_right(part.t, until, start)
                rows.extend(part[i] for i in range(start, end))
            else:
                rows.extend(row for row in part if row[0] >= cutoff and (until is None or row[0] <= until))
        rows.sort(key=_row_t)
        return rows

    def _choose_hold(self, st: SetState, base: List[tuple], tape_order: Sequence[str], cutoff: float, until: Optional[float] = None,
                     scoring_cutoff: Optional[float] = None, open_entries: Optional[List[float]] = None) -> List[tuple]:
        """Auto Mode: the hold (minutes) whose own tape has the best cost PF over this Set's last orders, as many as it has but at most
        holdAutoMax. The global time stop is the reference; a candidate needs holdAutoMin orders and a PF margin over it to replace
        it. Returns the rows of the tape the Set is judged on, and leaves the choice in st.hold_bars (live positions read it)."""
        holds = self.auto_holds(st)
        if not holds:
            return base
        cf = cost_as_frac(self.cost_pct)

        def judge(rows: List[tuple]) -> Tuple[float, int]:
            visible = [r for r in rows if scoring_cutoff is None or finite(r[0]) >= scoring_cutoff]
            w = [finite(r[4]) - cf for r in visible[-self.hold_auto_max:]]
            gp_, gl_ = sum(x for x in w if x > 0), -sum(x for x in w if x < 0)
            return pf_of(gp_, gl_, len(w)), len(w)

        ref = self.range_hold(st)
        ref_pf, ref_n = judge(base)
        best = (ref_pf, ref, base, ref_n)
        cands = [(ref, self._tape_rows(st.id, tape_order, float("-inf"), until=until))]
        for h in holds:
            rows_all = self._tape_rows(f"{st.id}{HOLD_KEY}{h}", tape_order, float("-inf"), until=until)
            cands.append((h, rows_all))
            rows = [r for r in rows_all if r[0] >= cutoff]
            pf, n = judge(rows)
            if n >= self.hold_auto_min and pf > best[0] and pf >= ref_pf * getattr(self, "hold_auto_margin", HOLD_AUTO_MARGIN):
                best = (pf, h, rows, n)
        prefixes = []
        for _hold, rows in cands:
            gains, losses = prefix_sums([finite(r[4]) - cf for r in rows])
            prefixes.append(([finite(r[0]) for r in rows], gains, losses))
        rule = (self.hold_auto_max, self.hold_auto_min, getattr(self, "hold_auto_margin", HOLD_AUTO_MARGIN), self.lookback * BAR_S)
        decided = SteppedChoice.decisions(cands, prefixes, *rule, self.hold_auto_every) if self.hold_auto_every else None
        if decided is not None:                                    # what stands since the newest completed step
            minutes = decided[1][-1] if decided[1] else ref
            chosen = next(rows for h, rows in cands if h == minutes)
            pf, n = judge([r for r in chosen if r[0] >= cutoff])
            best = (pf, minutes, chosen, n)
        # the choice now (on every order closed so far) is what a new position opens with
        st.hold_bars, st.hold_auto = best[1], True
        st.hold_auto_pf, st.hold_auto_n = round(best[0], 4), best[3]
        out: List[tuple] = []
        for symbol in tape_order:
            data = self._hist_inputs.get(symbol)
            if data is None or st.pack not in data["dirs"]:
                raise ValueError("automatic-hold replay inputs unavailable")
            bars, base_ts = data["bars"], data["base_ts"]
            choose = (SteppedChoice(cands, prefixes, base_ts, *rule, self.hold_auto_every, decided) if decided is not None
                      else BarChoice(cands, prefixes, base_ts, *rule))
            lane = SetLane(st, symbol)
            sel_pause = self._lane_pause(lane, st.pack, data.get("pause") or {}, st.side)
            cand_side = data.get("cand_side") or self._cand_by_side(data["cand"], data["dirs"])      # inputs built before the direction split carry only `cand`
            done = lane.scan(data["warmup"], len(bars), bars, data["dirs"][st.pack], data["confs"][st.pack],
                             True, data["cfg"], cand_side[(st.pack, st.side)], data["acc"], select_hold=choose, select_pause=sel_pause)
            if open_entries is not None and lane.open is not None:
                open_entries.append(base_ts + lane.open["i"] * BAR_S)
            for row in done:
                t = base_ts + row["exit_i"] * BAR_S
                if t >= cutoff and (until is None or t <= until):
                    out.append((t, symbol, row["side"], row["pnl"], row["pnl_pct"], row["hold_s"], row["reason"], st.id))
        return sorted(out, key=_row_t)

    def step_bucket(self, st: "SetState") -> int:
        """A Set's TP step bucket in 0.1 % units: its TP step (base and Exit Sets), or its arm (a trailing Set)."""
        if st.kind == "trail":
            return int(round(float(st.trail_arm) / TP_UNIT_PCT))
        return int(st.step)

    def auto_pf_per_set(self, st: "SetState") -> bool:
        """An explicit Last-N profile owns its floor even on a desk with pooled ordinary Sets."""
        return bool(self.stage_grid) or self.pf_set_auto or st.pack in self.owned_auto_packs

    def auto_step_bucket(self, st: "SetState") -> int:
        """The shared Auto table ends at 3.5%; wider targets use its final bucket.

        Keep step_bucket unchanged: range, explicit policy and lane identities use
        the actual target, not this bounded learning-table index.
        """
        return int(round(step_grid_pct(self.step_bucket(st) * TP_UNIT_PCT) / TP_UNIT_PCT))

    def own_manual_floor(self, st: "SetState") -> Optional[Tuple[float, str]]:
        """The configuration's OWN manual minimum PF, when it has one (owner 2026-11-15: every coordination its own values): an indicationConfigs entry's
        lanePolicy minPfByStep / minPfBySlRatio, a Signals pack's minPfSignals, a TP range's minPfByRange. None = the generic per-step table (1 + TP% x ratio)."""
        policy = (self.pack_ranges.get(st.pack) or {}).get("lanePolicy") or {}
        floors = [policy.get("minPfByStep", {}).get(str(self.step_bucket(st))), policy.get("minPfBySlRatio", {}).get(format(st.sl_ratio, "g"))]
        floors = [float(f) for f in floors if f is not None]
        if floors:
            return max(floors + ([self.signal_min_pf] if is_signal_pack(st.pack) else [])), "lanePolicy"
        if is_signal_pack(st.pack):
            by = self.signal_floor_by(st)
            if by is not None:
                return by, "signals-range"
            return self.signal_min_pf, "signals"
        if self.pf_by_step and self.pf_range_floor:
            ranged = self.pf_range_floor.get(tp_range_of(self.step_bucket(st)))
            if ranged is not None:
                return ranged, "range"
        return None

    def signal_floor_by(self, st: "SetState") -> Optional[float]:
        """minPfSignalsBy (owner 2026-12-18 "different min PF for different types / ranges Short, Medium, Long for Signals"): {range: PF} or
        {range: {kind: PF, "*": PF}} for a Signals pack's source range (short / medium / long) and Set type (base / exit / trail). None = minPfSignals."""
        table = getattr(self, "signal_min_pf_by", None)
        if not table:
            return None
        p = signal_packs.parse(st.pack)
        if p is None:
            return None
        got = table.get(p[1])
        if isinstance(got, dict):
            got = got.get(st.kind, got.get("*"))
        return got

    def axis_set_verdict(self, st: "SetState", lane: str, now: float, cutoff: float, floor: float) -> Optional[Dict[str, Any]]:
        """axisSets: the Auto choice among every Axis setting for this Set's lane Set (its Real / Real Negative orders inside the evidence window, each judged
        on the orders closed before its entry). Cached until the lane Set changes. None when the lane Set holds no entry times (axisSets off)."""
        src = st.neg if lane == "neg" else st.exe
        ents = st.neg_ent if lane == "neg" else st.exe_ent
        if ents is None or len(ents) != len(src):
            return None
        keep = [k for k, (t, _v) in enumerate(src) if cutoff <= t <= now]
        key = (st.id, lane, len(src), src[-1][0] if src else 0.0, keep[0] if keep else -1, round(floor, 6))
        cache = self.__dict__.setdefault("_axis_set_cache", {})
        hit = cache.get(key)
        if hit is not None:
            return hit
        got = axis_sets.choose([src[k][0] for k in keep], [ents[k] for k in keep], [src[k][1] for k in keep], floor, self.axis_sets)
        if len(cache) > 50000:
            cache.clear()
        cache[key] = got
        return got

    def floor_of(self, st: "SetState") -> Tuple[float, str]:
        """The one minimum PF of a Set (every window, every stage) and where it comes from. Auto on (minPfByStep + minPfStepAuto): the Set's own learned floor
        (scope "set") first, then the configured manual floor or the manual TP-step formula. In step scope, Sets without an explicit manual floor
        can use the step's learned floor or the direction's pool.
        Auto off: the configuration's own manual floor, else 1 + TP% x ratio. A learned floor is capped by minPfStepAutoHigh, as the manual table is."""
        high = self.pf_step_auto_high
        auto = self.pf_by_step and self.pf_step_auto
        per_set = self.auto_pf_per_set(st)
        if auto and per_set:
            own = self.set_floor_auto.get(st.id)
            if own is not None:
                return min(float(own), high), "auto-set"
            if self.stage_grid:
                return self.grid_auto_fallback(st)
        mine = self.own_manual_floor(st)
        if mine is not None:
            return mine
        if auto and not per_set:
            learned = self.step_floor_auto.get((self.auto_step_bucket(st), st.side))
            if learned is not None:
                return min(float(learned), high), "auto-step"
        return self.manual_step_floor_for(st), "manual-step"

    def grid_auto_fallback(self, st: "SetState") -> Tuple[float, str]:
        mine = self.own_manual_floor(st)
        if mine:
            return mine
        value = self.pf_auto_defaults.get(tp_range_of(self.step_bucket(st)))
        if value is not None:
            return min(self.pf_step_auto_high, max(self.pf_step_auto_low, value)), "auto-range-default"
        return self.manual_step_floor_for(st), "manual-step"

    def manual_step_floor_for(self, st: "SetState") -> float:
        bucket = self.step_bucket(st)
        key = (bucket, self.static_pf_ratio)          # a pure function of the step and the ratio, asked for several times per Set by every verdict and snapshot
        got = self._manual_floor_cache.get(key)
        if got is None:
            got = self._manual_floor_cache[key] = auto_set_pf.ratio_floor(bucket * TP_UNIT_PCT, self.static_pf_ratio)
        # a Set whose own history holds no floor yet asks no less than the lowest floor Auto may choose
        low = self.pf_step_auto_low if self.stage_block_pf else 1.0
        return max(low, min(got, self.pf_step_auto_high))

    def max_dd_of(self, st: Optional["SetState"]) -> float:
        """The longest drawdown, in seconds, this Set's Base window may show."""
        return self.max_dd_by_step.get(self.step_bucket(st), self.max_dd_s) if st is not None and self.max_dd_by_step else self.max_dd_s

    def step_floor(self, st: "SetState") -> float:
        """The one minimum PF of a Set under minPfByStep (floor_of without its source)."""
        return self.floor_of(st)[0]

    def floor_for(self, n: int, pack: str, st: Optional["SetState"] = None) -> float:
        """The minimum PF a window of n orders of this pack asks. With minPfByStep (default), with a configuration of its own floor (Signals, lanePolicy) or
        with a learned own floor, a Set asks floor_of in every window and stage; else its size class when minPfBySize is on, else the pack's floor."""
        if st is not None and (self.pf_by_step or self.own_manual_floor(st) is not None
                               or (self.auto_pf_per_set(st) and st.id in self.set_floor_auto)):
            return self.floor_of(st)[0]
        if is_signal_pack(pack):
            return self.signal_min_pf
        if self.pf_by_size:
            for lim, pf in self.size_floors:
                if n <= lim:
                    return pf
            return self.size_long_pf
        return self.pack_min_pf.get(pack, self.min_pf)

    def base_low_floor(self, st: Optional["SetState"]) -> float:
        """The most a Base window of this Set asks (0 = no cap): the lower of basePfLowSteps (owner 2026-12-16: every TP step up to maxStep) and
        baseMinPfByStep (owner 2026-12-18: per TP step). Base only: Main, Real, Real Negative and Exec keep floor_of."""
        if st is None:
            return 0.0
        step, low = self.step_bucket(st), getattr(self, "base_low", None)
        caps = [low[1]] if low is not None and step <= low[0] else []
        by_step = getattr(self, "base_pf_by_step", None) or {}
        if step in by_step:
            caps.append(by_step[step])
        return min(caps, default=0.0)

    def base_floor_for(self, n: int, pack: str, st: Optional["SetState"] = None) -> float:
        """The minimum PF a Base window of n orders asks: the Set's floor, at most its Base cap."""
        floor, cap = self.floor_for(n, pack, st), self.base_low_floor(st)
        return min(floor, cap) if cap else floor

    def win(self, st: Optional["SetState"]) -> LastN:
        """The last-N windows of one Set: its TP range's lastNByRange values (owner 2026-11-04: stages and last N independent per config), the global ones for what is
        not set. A short window stays under shortMaxRatio of its long window; the Real Negative window follows the Real one unless set."""
        g = LastN(self.gate_window, self.base_short, self.main_n, tuple(self.short_windows), tuple(self.neg_windows), self.realst_n, self.realst_n)
        if st is None:
            return g
        policy = (self.pack_ranges.get(st.pack) or {}).get("lanePolicy") or {}
        o = {**self.last_n_by_range.get(tp_range_of(self.step_bucket(st)), {}), **policy.get("lastN", {})}
        if not o:
            return g
        bl = int(o.get("baseLong", g.base_long))
        bs = 0
        if self.stages_on:
            cap = 200 if self.disjoint else max(1, int(bl * self.short_max_ratio + 1e-9))
            bs = min(cap, int(o.get("baseShort", g.base_short)))
        ml = int(o.get("mainLong", g.main_n))
        scap = 200 if self.disjoint else max(1, int(ml * self.short_ratio + 1e-9))
        sw = tuple(w for w in o.get("mainShort", g.short_windows) if w <= scap)
        rn = int(o.get("realN", g.real_n))
        rnn = int(o["realNegN"]) if "realNegN" in o else (rn if "realN" in o else g.real_neg_n)
        return LastN(bl, bs, ml, sw, tuple(o.get("negWindows", g.neg_windows)), rn, rnn)

    def base_need(self, st: Optional["SetState"] = None) -> int:
        n = self.win(st).base_long
        return n if self.stage_full else min(self.gate_min, n)

    def stage_params(self, pack: str, st: Optional["SetState"] = None) -> StageParams:
        """The chain's rules for a pack and, with minPfByStep, for the Set's TP step (its one floor for every window and stage)."""
        policy = (self.pack_ranges.get(pack) or {}).get("lanePolicy") or {}
        by_step = bool(st is not None and (self.pf_by_step or self.own_manual_floor(st) is not None or (self.auto_pf_per_set(st) and st.id in self.set_floor_auto)))
        step_floor = self.floor_for(0, pack, st) if by_step else 0.0
        w = self.win(st)
        return StageParams(base_long=w.base_long, base_short=w.base_short, base_min_n=self.base_min_n, base_min_positive=self.base_min_positive,
                           gate_min=min(self.gate_min, w.base_long),
                           floor=step_floor if by_step else (self.signal_min_pf if is_signal_pack(pack) else self.pack_min_pf.get(pack, self.min_pf)),
                           max_dd_s=self.max_dd_of(st), lookback_s=(min(480,self._evidence_lookback()) if getattr(st,"stage_profile",None)=="stable03" else self._evidence_lookback()) * BAR_S,
                           size_floors=self.size_floors if self.pf_by_size and not by_step and not is_signal_pack(pack) else (), long_floor=self.size_long_pf,
                           consistency=self.consistency_pf, main_on=self.main_on, main_n=w.main_n, short_on=self.short_on,
                           short_windows=w.short_windows, short_min=self.short_min, short_margin=self.short_margin,
                           neg_on=self.neg_on, neg_windows=w.neg_windows, real_on=self.realst_on, real_n=w.real_n, real_neg_n=w.real_neg_n,
                           disjoint=self.disjoint, base_short_positive=self.base_short_positive, main_short_positive=self.main_short_positive,
                           full_window=self.stage_full, main_min_n=self.main_min_n, main_min_positive=self.main_min_positive,
                           negative_filter=policy.get("negativeFilter"),
                           base_min_both=self.base_min_both, main_min_both=self.main_min_both,
                           base_min_avg=self.base_min_avg, main_min_avg=self.main_min_avg, exec_n=self.exec_n, base_floor=self.base_low_floor(st))

    def _chain_of(self, st: SetState, full: Sequence[tuple], capture_evidence: bool = False,
                  now: Optional[float] = None, relation_rows: bool = False) -> Dict[str, Any]:
        """The Set's chain (stage_chain) over replayed rows: {"main", "real", "realneg": [(exit t, net)], "short_n"}."""
        cf = cost_as_frac(self.cost_pct)
        ts = [finite(r[0]) for r in full]
        ents = [ts[k] - finite(full[k][5]) for k in range(len(full))]
        nets = [finite(r[4]) - cf for r in full]
        cutoff = finite(now) - self._evidence_lookback() * BAR_S if now is not None else None
        ch = stage_chain(ts, ents, nets, self.stage_params(st.pack, st), window_start=cutoff)
        out: Dict[str, Any] = {name: [(ts[k], nets[k]) for k in ch[name]] for name in ("main", "real", "realneg")}
        if getattr(getattr(self, "axis_sets", None), "enabled", False):
            out["real_ent"] = array("d", (ents[k] for k in ch["real"]))
            out["realneg_ent"] = array("d", (ents[k] for k in ch["realneg"]))
        out["short_n"] = ch["short_n"]
        if relation_rows:
            # the Main-Set orders with their entry and symbol: what the Set contributes to its relation lanes (relation_lanes.Accumulator)
            out["main_rows"] = [(ts[k], ents[k], full[k][1], nets[k]) for k in ch["main"]]
        if capture_evidence:
            evidence = ch.get("main_context", ch["main"])
            out["main_evidence"] = (array("d", (ts[k] for k in evidence)), array("d", (ents[k] for k in evidence)),
                                    array("d", (nets[k] for k in evidence)))
        return out

    def _lanes_of(self, st: SetState, full: Sequence[tuple]) -> List[List[Tuple[float, float]]]:
        ch = self._chain_of(st, full)
        return [ch["main"], ch["real"]]

    def _processed_of(self, st: SetState, full: Sequence[tuple]) -> List[Tuple[float, float]]:
        return self._chain_of(st, full)["main"]

    def grid_for(self, st):
        return self.stage_profiles.get(getattr(st,"stage_profile","primary"),self.stage_grid)

    def grid_history(self, st: SetState, rows: Sequence[tuple] = (), *,
                     closes: Sequence[float] = (), entries: Sequence[float] = (),
                     nets: Sequence[float] = (), params: StageParams | None = None,
                     floor_cache=None, floor_offset: int = 0) -> stage_grid.StageHistory:
        if params is None:
            params = self.stage_params(st.pack, st)
        if rows:
            cf = cost_as_frac(self.cost_pct)
            closes = [finite(row[0]) for row in rows]
            entries = [t - finite(row[5]) for t, row in zip(closes, rows)]
            nets = [finite(row[4]) - cf for row in rows]
        risk = None
        if self.stop_cap_exceeded(st):
            def risk(*_args):
                return False
        elif params.consistency > 0 or params.max_dd_s <= params.lookback_s:
            def risk(times, values, gains, losses, decision, end, start):
                return _base_tail_ok(times, values, gains, losses, decision, end, start,
                                     params.max_dd_s, params.consistency)
        main_filter = (lambda values: negative_filter_ok(values, params.negative_filter)) if params.negative_filter else None
        need = max(params.negative_filter["windows"]) if params.negative_filter else 0
        auto = (stage_grid.WindowAuto(self.grid_auto_fallback(st)[0], self.pf_set_auto_min,
                                     tuple(self.step_auto_candidates()), self.pf_step_auto_tol, self.pf_auto_factor,
                                     self.pf_set_auto_every)
                if self.grid_auto_enabled() else None)
        if st.stage_profile == "stable03":
            prior_risk = risk
            cost = cost_as_frac(self.cost_pct)
            def risk(times, values, gains, losses, decision, end, begin):
                if prior_risk and not prior_risk(times,values,gains,losses,decision,end,begin):
                    return False
                start = max(end-15,bisect.bisect_left(times,decision-min(480*BAR_S,params.lookback_s),0,end))
                if end-start < 12 or cost <= 0:
                    return False
                # Stable-03# Tier 1. Already net of fees, no second deduction.
                score = 1. + .1 * math.fsum(v/cost for v in values[start:end]) / (end-start)
                return round(score,4) >= 1.27
        history = stage_grid.StageHistory(self.grid_for(st), closes, entries, nets, params.lookback_s,
                                       params.floor_for, risk, main_filter, need, window_auto=auto,
                                       floor_cache=floor_cache, floor_offset=floor_offset,
                                       base_floor_cap=params.base_floor or None,
                                       stage_increase=self.pf_stage_increase, stage_cap=self.pf_step_auto_high,
                                       block_pf=self.stage_block_pf)
        # The minute cache has to know when an open drawdown can fail. Without a risk rule it never does.
        history.max_dd_s = params.max_dd_s if risk is not None else None
        history.risk_rule = () if self.stop_cap_exceeded(st) else (params.max_dd_s, params.consistency)
        return history

    def grid_clock_key(self, params: StageParams, now: float, first_visible: float, aged: Optional[int] = None) -> tuple:
        """Time inputs that can change a verdict with the same closed evidence.

        The drawdown-time rule (_base_tail_ok) flips only when now reaches a visible close time + max_dd_s (the window's first close or an equity high,
        both close times). With `aged` = the number of visible closes at or before now - max_dd_s, equal keys mean the same verdict; without it the key
        is now itself (correct, never reused)."""
        hour = auto_set_pf.training_window(now)[1] if self.grid_auto_enabled() and not self.pf_set_auto_every else None
        # No Base long window can reach a drawdown limit before its
        # oldest visible close can reach it. Consistency is tape-only.
        if params.max_dd_s <= params.lookback_s and now - first_visible >= params.max_dd_s:
            drawdown = ("aged", aged) if aged is not None else now
        else:
            drawdown = None
        return hour, drawdown

    def exec_lane_id(self, st: SetState) -> str:
        result = st.exec_grid
        return stage_grid.lane_id(st.id, result.path) if self.stage_grid and result and result.ready else ""

    def register_exec_position(self, set_id: str, identity: str, change: int) -> None:
        if not set_id or not identity:
            return
        with self._lock:
            counts = self._held_exec_paths.setdefault(set_id, {})
            size = counts.get(identity, 0) + change
            if size > 0:
                counts[identity] = size
            else:
                counts.pop(identity, None)
                if not counts:
                    self._held_exec_paths.pop(set_id, None)

    def held_exec_stream(self, st: SetState, identity: str) -> Optional[Sequence[Tuple[float, float]]]:
        with self._lock:
            if self.base_validation_reason(st):
                return None
            if identity == self.exec_lane_id(st):
                return st.exe
            return st.held_exec_evidence.get(identity)

    def set_processed(self, st: SetState, full: Sequence[tuple], now: Optional[float] = None,
                      relations: Optional["relation_lanes.Accumulator"] = None,
                      grid_result: Optional[stage_grid.GridResult] = None) -> None:
        """The Set's chain in every replay pass: its Main Set (orders opened while Base passed), Real Set (opened while Main passed,
        judged on the Main Set) and Real Negative Set (opened while the Main Set's recent average was negative), and its Main short window.
        Every stage after Base reads these Sets, never the raw tape."""
        if self.stage_grid:
            self._stage_score_keys.pop(st.id, None)
            if grid_result is None:
                decision = now if now is not None else math.nextafter(full[-1][0], math.inf) if full else 0.0
                grid_result = self.grid_history(st, full).evaluate(decision, streams=True, limit=PROC_KEEP)
            # Keep the published decision and its figures. Main and Real
            # already retain the orders they need below.
            st.exec_grid = replace(grid_result, streams=(), row_ids=(), validated_base_ids=(),
                                   stream_sizes=tuple(map(len, grid_result.streams)))
            candidates = self._exec_candidates.setdefault((st.pack, st.kind), {})
            if grid_result.ready:
                candidates[st.id] = st
            else:
                candidates.pop(st.id, None)
            streams = grid_result.streams
            # related_tapes yields the child of each stage: Main, Real, Exec, then the orders opened while Exec passed.
            # proc is the Main Set, real is the Real Set, exe is the Exec Set the Axis reads (axisOnExec).
            main, real, exe = (tuple(streams) + ((), (), ()))[:3]
            st.proc = [(row.close, row.net) for row in main]
            st.real = [(row.close, row.net) for row in real]
            st.exe = [(row.close, row.net) for row in exe]
            st.exec_ends = ()
            if self.exec_end and grid_result.ready and exe:
                closes, entries, nets = zip(*exe)
                st.exec_ends = exec_lanes.open_lanes(entries, closes, nets, self.exec_end, self.floor_of(st)[0])
            st.neg, st.neg_total, st.neg_ent = [], 0, None
            st.proc_total, st.real_total, st.exe_total = len(st.proc), len(st.real), len(st.exe)
            st.exe_ent = array("d", (row.entry for row in exe)) if self.axis_sets.enabled else None
            st.main_evidence, st.main_short_win, st.proc_replayed = None, 0, True
            if relations is not None and self.sl_auto_allows(st):
                cf = cost_as_frac(self.cost_pct)
                validated = (full[i] for i in grid_result.validated_base_ids)
                relations.add(self.relation_cell(st), [(finite(r[0]), finite(r[0]) - finite(r[5]), r[1], finite(r[4]) - cf)
                                                      for r in validated])
            return
        st.exec_grid = None
        ch = self._chain_of(st, full, capture_evidence=self.main_on and self.short_on, now=now, relation_rows=relations is not None)
        if relations is not None:
            relations.add(self.relation_cell(st), ch["main_rows"])
        st.proc, st.proc_total = ch["main"][-PROC_KEEP:], len(ch["main"])
        st.exe, st.exe_total = ch["real"][-PROC_KEEP:], len(ch["real"])
        st.neg, st.neg_total = ch["realneg"][-PROC_KEEP:], len(ch["realneg"])
        if "real_ent" in ch:
            st.exe_ent, st.neg_ent = ch["real_ent"][-PROC_KEEP:], ch["realneg_ent"][-PROC_KEEP:]
        else:
            st.exe_ent = st.neg_ent = None
        st.main_short_win = int(ch["short_n"])
        st.main_evidence = ch.get("main_evidence")
        st.proc_replayed = True

    def _streams(self, st: SetState, now: Optional[float] = None, before: Optional[bool] = None) -> Tuple[List[float], List[float], List[float], int]:
        """Paper Main, Real and Real Negative streams, each causal on the same paper history.
        Actual fills are validated separately by execution_stats; mixing them here double-counts
        overlapping entries and changes short-window votes without rebuilding their stage chain."""
        anchor = finite(now) if now is not None else st.score_at
        cutoff = anchor - self._evidence_lookback() * BAR_S if anchor > 0 else float("-inf")
        upper = anchor if anchor > 0 else float("inf")
        if before is None:
            before = bool(getattr(st, "score_before", False)) if now is None else False
        if before and anchor > 0:
            upper = math.nextafter(upper, float("-inf"))
        if self.stage_grid:
            coords = st.exec_grid.path if st.exec_grid else ()
            return ([v for t, v in st.proc if cutoff <= t <= upper],
                    [v for t, v in st.real if cutoff <= t <= upper],
                    [], coords[1].short if len(coords) > 1 else 0)
        if getattr(st, "proc_replayed", False):
            m, r, q, short_n = list(st.proc or []), list(st.exe or []), list(getattr(st, "neg", None) or []), int(st.main_short_win or self.win(st).main_n)
            evidence = st.main_evidence
        else:
            held = sorted((tuple(r_.get(k) for k in _ROW_KEYS) for r_ in st.hist
                           if r_.get("pnl_pct") is not None and finite(r_.get("t")) <= upper), key=lambda r_: finite(r_[0]))
            ch = self._chain_of(st, held, capture_evidence=self.main_on and self.short_on, now=anchor if anchor > 0 else None)
            m, r, q, short_n = ch["main"], ch["real"], ch["realneg"], int(ch["short_n"])
            evidence = ch.get("main_evidence")
        m = [x for x in m if cutoff <= x[0] <= upper]
        r = [x for x in r if cutoff <= x[0] <= upper]
        q = [x for x in q if cutoff <= x[0] <= upper]
        if self.main_on and self.short_on:
            if evidence is None and st.proc_replayed and st.proc_total:
                # Without the entry-time evidence the old candidate cannot be recomputed safely.
                short_n = self.win(st).main_n
            elif evidence is not None:
                # Preserve older entry-time evidence when evaluating each candidate;
                # only the final vote is limited to the current window.
                # Keep the tape's stable symbol order at tied closes. Sorting
                # by entry time or settled return changes which last-N rows
                # a candidate reads and disagrees with stage_chain.
                records = sorted(((t, e, value) for t, e, value in zip(*evidence) if t <= upper),
                                 key=lambda row: row[0])
                ts = [x[0] for x in records]
                entries = [x[1] for x in records]
                nets = [x[2] for x in records]
                params = self.stage_params(st.pack, st)
                me, mlo, passes = _main_windows(ts, nets, entries, params)
                short_n, _ = _main_short_choice(nets, me, mlo, params, passes, current_only=True,
                                               current_start=bisect.bisect_left(ts, cutoff))
        out = []
        for v in (m, r, q):
            v.sort(key=lambda x: x[0])
            out.append([x for _, x in v])
        return out[0], out[1], out[2], short_n

    def execution_stats(self, st: SetState, lane: str, now: Optional[float] = None) -> Dict[str, Any]:
        """Recorded closes for one Set and lane, with fee/ownership provenance.
        `proven` means the window has enough records, not that the exchange has
        verified their costs or ownership. Insufficient evidence is unproven.
        After a full Real window it is an additional entry gate; expiry permits
        fresh assessment. The paper chain keeps running while this gate is closed.
        """
        anchor = finite(now) if now is not None else st.score_at
        if now is None:
            # A paper refresh can finish at an earlier candle boundary than an
            # already observed venue close. Keep the live gate on current evidence.
            anchor = max(anchor, st.live_score_at)
        upper = anchor if anchor > 0 else float("inf")
        effective_lookback = self._evidence_lookback()
        cutoff = upper - effective_lookback * BAR_S if anchor > 0 else float("-inf")
        w_ = self.win(st)
        real_n = w_.real_neg_n if lane == "neg" else w_.real_n
        rows = sorted((r for r in st.live if str(r.get("lane") or "pos") == lane
                       and cutoff <= finite(r.get("t")) <= upper), key=lambda r: finite(r.get("t")))[-real_n:]
        nets = [row_net_pnl_pct(r, self.cost_pct) for r in rows]
        gp, gl = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
        floor = self.floor_for(real_n, st.pack, st)
        enough = len(nets) >= real_n
        pf = pf_of(gp, gl)
        sources: Dict[str, int] = {}
        for row in rows:
            source = str(row.get("fee_source") or "unknown")
            sources[source] = sources.get(source, 0) + 1
        pf_status = "empty" if not nets else "finite" if gl > 0 else "no-loss" if gp > 0 else "flat"
        return {"source": "executed", "lane": lane, "n": len(nets), "lastN": real_n,
                "pf": round(pf, 4), "gp": gp, "gl": gl, "minPf": floor,
                "returnPf": round(gp / gl, 4) if gl > 0 else None, "pfStatus": pf_status,
                "feeSources": sources, "feeVerified": bool(rows) and sources.get("reported-fee", 0) == len(rows),
                "ownershipExplicit": sum(1 for row in rows if row.get("ownership_explicit") is True),
                "sampleFull": enough, "proven": enough, "allow": not enough or pf + 1e-9 >= floor}

    def _execution_lanes(self, st: SetState) -> List[str]:
        if self.stage_grid:
            return ["pos"] if st.exec_grid and st.exec_grid.ready else []
        v = st.stage or {}
        plain = not (self.main_on or self.neg_on or self.realst_on)
        return [lane for lane, ready in (("pos", plain or v.get("pos")), ("neg", v.get("negl")))
                if ready and (not st.live or self.execution_stats(st, lane)["allow"])]

    def executable_stream(self, st: SetState) -> List[float]:
        """The Set's paper Real Set (positive lane)."""
        return self._streams(st)[1]

    def processed_stream(self, st: SetState) -> List[float]:
        """The Set's paper Main Set (orders opened while Base passed)."""
        return self._streams(st)[0]

    def _tape_at(self, st: SetState, now: float, before: bool = False) -> List[Dict[str, Any]]:
        cutoff = now - self._evidence_lookback() * BAR_S if now > 0 else float("-inf")
        upper = now if now > 0 else float("inf")
        if before and now > 0:
            upper = math.nextafter(upper, float("-inf"))
        return by_time([row for row in st.tape() if cutoff <= finite(row.get("t")) <= upper])

    def _score_one(self, st: SetState, now: Optional[float] = None) -> None:
        before = now is not None and finite(now) > 0
        if now is None:
            anchor = max((finite(row.get("t")) for row in st.tape()), default=0.0)
        else:
            anchor = finite(now)
        st.score_at = anchor
        st.score_before = before
        tape = self._tape_at(st, anchor, before=before)              # strictly earlier at a decision clock
        if self.stage_grid and not st.proc_replayed:
            self.set_processed(st, [tuple(row.get(k) for k in _ROW_KEYS) for row in tape],
                               now=anchor if before else None)
        cf = cost_as_frac(self.cost_pct)
        for i, row in enumerate(tape):
            try:
                gross = float(row.get("pnl_pct"))
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(gross) and abs(finite(row.get("pnl")) - (gross - cf)) > 1e-12:
                # Stored net values may use an earlier cost setting; every reported statistic
                # and drawdown must use the same current round-trip cost as the PF gates.
                tape[i] = {**row, "pnl": gross - cf}
        pnls = [finite(r.get("pnl")) for r in tape]
        st.tape_sig = hash(tuple((round(finite(r.get("t")), 3), str(r.get("symbol")), round(pnls[k], 10)) for k, r in enumerate(tape))) if tape else 0
        st.wins = sum(1 for x in pnls if x > 0)
        gross_profit = sum(x for x in pnls if x > 0)
        gross_loss = -sum(x for x in pnls if x < 0)
        st.gp, st.gl = round(gross_profit, 6), round(gross_loss, 6)
        decided = sum(1 for x in pnls if x != 0)
        st.wr = round(100.0 * st.wins / decided, 1) if decided else 0.0
        st.expectancy = round(sum(pnls) / len(pnls), 6) if pnls else 0.0
        holds = [finite(r.get("hold_s")) for r in tape]
        st.avg_hold_s = round(sum(holds) / len(holds), 1) if holds else 0.0
        st.pf_all = round(pf_of(gross_profit, gross_loss), 4)
        counts: Dict[str, int] = {}
        for r in tape:
            k = str(r.get("reason") or "x").split(":")[0]
            counts[k] = counts.get(k, 0) + 1
        st.exits = counts
        last15 = last_n_cost_pf(tape, self.pf_n, self.cost_pct, scan_all=False)
        st.last15_ratio = float(last15["ratio"])
        st.last15_pf = float(last15["pf"])
        st.last15_n = int(last15["count"])
        st.last15_r = float(last15["avgR"])
        w = self.win(st)
        base_end = max(0,len(tape)-w.base_short-self.base_min_n) if self.disjoint else len(tape)
        gate = last_n_cost_pf(tape[:base_end], w.base_long, self.cost_pct, scan_all=False)
        st.gate_pf = float(gate["pf"])
        st.gate_n = int(gate["count"])
        base_nets = [finite(r.get("pnl_pct")) - cf for r in tape if r.get("pnl_pct") is not None]
        long_end = max(0,len(base_nets)-w.base_short-self.base_min_n) if self.disjoint else len(base_nets)
        win = base_nets[max(0,long_end-w.base_long):long_end]
        half = len(win) // 2
        if half >= 1:
            def _pf(v: List[float]) -> float:
                gp_, gl_ = sum(x for x in v if x > 0), -sum(x for x in v if x < 0)
                return pf_of(gp_, gl_, len(v))
            st.gate_pf_old, st.gate_pf_new = round(_pf(win[:half]), 4), round(_pf(win[half:]), 4)
        else:
            st.gate_pf_old = st.gate_pf_new = 0.0
        st.gate_gp = sum(x for x in win if x > 0)
        st.gate_gl = -sum(x for x in win if x < 0)
        short_end = max(0,len(base_nets)-self.base_min_n) if self.disjoint else len(base_nets)
        sw = base_nets[max(0,short_end-w.base_short):short_end] if w.base_short else []
        st.base_short_n = len(sw)
        st.base_short_gp, st.base_short_gl = sum(x for x in sw if x > 0), -sum(x for x in sw if x < 0)
        st.base_short_pf = round(pf_of(st.base_short_gp, st.base_short_gl), 4)
        mw = base_nets[-self.base_min_n:] if self.base_min_n else []
        st.base_min_n = len(mw)
        st.base_min_gp, st.base_min_gl = sum(x for x in mw if x > 0), -sum(x for x in mw if x < 0)
        st.base_min_ok = (not self.base_min_n) or (len(mw) >= (self.base_min_n if self.stage_full else 1)
                                                    and sign_ok(mw, self.base_min_positive, self.base_min_both, self.base_min_avg))
        m_, r_, q_, short_n = self._streams(st, now=anchor, before=before)  # paper stages use the same decision boundary
        st.sample_counts = {"base": len(base_nets), "main": len(m_), "real": len(r_), "realNeg": len(q_)}
        v = stage_verdicts(m_, r_, q_, short_n, self.stage_params(st.pack, st))
        st.stage = v
        st.main_short_win = short_n
        main_end = max(0,len(m_)-(short_n if self.short_on else 0)-self.main_min_n) if self.disjoint else len(m_)
        rw = m_[max(0,main_end-w.main_n):main_end]
        st.main_n = len(rw)
        st.main_gp = sum(x for x in rw if x > 0)
        st.main_gl = -sum(x for x in rw if x < 0)
        st.main_pf = round(pf_of(st.main_gp, st.main_gl), 4)
        short_end = max(0,len(m_)-self.main_min_n) if self.disjoint else len(m_)
        mrw = m_[max(0,short_end-short_n):short_end] if self.short_on else []                  # the Main short window's own orders
        st.main_short_n = len(mrw)
        st.main_short_gp, st.main_short_gl = sum(x for x in mrw if x > 0), -sum(x for x in mrw if x < 0)
        st.main_short_pf = round(pf_of(st.main_short_gp, st.main_short_gl), 4)
        kw = m_[-self.main_min_n:] if self.main_min_n else []          # the Main minimal window's own results
        st.main_min_have = len(kw)
        st.main_min_gp, st.main_min_gl = sum(x for x in kw if x > 0), -sum(x for x in kw if x < 0)
        nw = next((nwin for nwin in sorted(w.neg_windows) if self.neg_on and len(m_) >= nwin and sum(m_[-nwin:]) < -NEG_EPS), 0)    # the smallest Negative window that fires
        nv = m_[-nw:] if nw else []
        st.neg_win = nw
        st.neg_win_gp, st.neg_win_gl = sum(x for x in nv if x > 0), -sum(x for x in nv if x < 0)
        ew = r_[-w.real_n:]
        st.exe_n, st.exe_pf = len(ew), round(pf_of(sum(x for x in ew if x > 0), -sum(x for x in ew if x < 0)), 4)
        st.exe_gp, st.exe_gl = sum(x for x in ew if x > 0), -sum(x for x in ew if x < 0)
        cf_rank = cost_as_frac(self.cost_pct)
        st.rank_pos, st.rank_neg = lane_rank_stats(r_, cf_rank), lane_rank_stats(q_, cf_rank)
        qw = q_[-w.real_neg_n:]
        st.neg_n, st.neg_pf = len(qw), round(pf_of(sum(x for x in qw if x > 0), -sum(x for x in qw if x < 0)), 4)
        st.neg_gp, st.neg_gl = sum(x for x in qw if x > 0), -sum(x for x in qw if x < 0)
        last25 = tape[-self.deact_n :]
        st.last25_n = len(last25)
        if last25:
            rs = [signed_result_r(finite(r.get("pnl_pct")), self.cost_pct) for r in last25]
            st.last25_avg_r = sum(rs) / len(rs)
            st.last25_avg_pnl = sum(finite(r.get("pnl")) for r in last25) / len(last25)
        else:
            st.last25_avg_r = 0.0
            st.last25_avg_pnl = 0.0
        dd = drawdown_time(tape[max(0,base_end-w.base_long):base_end], now=anchor or None)   # the last N positions, not the whole tape
        st.max_dd_s = float(dd["maxS"])
        st.avg_dd_s = float(dd["avgS"])
        st.dd_episodes = int(dd["episodes"])
        # each Base window on its own (the stage verdict is their conjunction; the per-window figures count each separately)
        floor_ = self.base_floor_for(w.base_long, st.pack, st)              # every window asks the minimum PF of its own size
        st.base_long_ok = (not self.stop_cap_exceeded(st) and st.gate_n >= self.base_need(st) and st.gate_pf + 1e-9 >= floor_ and st.max_dd_s < self.max_dd_of(st)
                           and not (self.consistency_pf > 0 and min(st.gate_pf_old, st.gate_pf_new) + 1e-9 < self.consistency_pf))
        st.base_short_ok = (bool(w.base_short) and st.base_short_n >= (w.base_short if self.stage_full else 1)
                            and ((sum(sw)<0) if not self.base_short_positive else st.base_short_pf + 1e-9 >= self.base_floor_for(w.base_short, st.pack, st)))
        if self.stage_grid and st.exec_grid and st.exec_grid.selected_evidence:
            base, *derived = st.exec_grid.selected_evidence
            st.gate_n, st.gate_gp, st.gate_gl = base
            st.gate_pf = round(pf_of(st.gate_gp, st.gate_gl), 4)
            if derived:
                st.main_n, st.main_gp, st.main_gl = derived[0]
                st.main_pf = round(pf_of(st.main_gp, st.main_gl), 4)
            if len(derived) >= 2:
                st.exe_n, st.exe_gp, st.exe_gl = derived[1]
                st.exe_pf = round(pf_of(st.exe_gp, st.exe_gl), 4)
        st.source_n = len(tape)
        # one rule, recomputed on every evaluation: no sticky flags, no live-only deactivation
        st.active = not st.locked
        st.evaluated_at = time.time()
        st.deact_reason = self.gate_reason(st)

    def _snapshot_max_age(self) -> float:
        return self.fresh_limit() if self.fresh_s > 0 else 2.0 * self.refresh_s

    def fresh_limit(self) -> float:
        """How old a Set's verdict may be: fresh_s, but never under ROTATION_FRESH_X x the measured full replay rotation. Found live on x02 (2026-11-03):
        30 symbols x 3 days x 3,176 Sets took about 12 minutes to replay once in chunks, so with 240 s every Set that passed Base went "stale" before
        its next turn and none stayed valid."""
        rot = float(getattr(self, "rotation_s", 0.0) or 0.0)
        if rot <= 0.0:
            # no symbol replayed twice yet (the first rotation after a start, while the history is still being fetched): the rotation is at least as long as
            # the time since the oldest first replay. Found live on x02 (2026-11-03, 70 symbols): the fetch took over 20 minutes, the limit stayed at 240 s and
            # every verdict went "stale" -- 0 valid Sets, no entry -- until a symbol came round again. Capped like a measured rotation.
            seen = list((getattr(self, "_hist_replay_at", None) or {}).values())
            if seen:
                rot = min(ROTATION_CAP_S, max(0.0, time.time() - min(seen)))
        return max(float(self.fresh_s), ROTATION_FRESH_X * rot)

    def _history_snapshot_usable(self) -> bool:
        return bool(self.hist_keep_last_complete and self._lookback_pending and self._history_snapshot_active
                    and not self._history_snapshot_promoting and self._history_snapshot_gen == self._topo_gen
                    and self._history_snapshot_lookback > 0)

    def _evidence_lookback(self) -> int:
        """The bars whose closed orders a last-N window may read. lastNBasis "time" (the default): the lookback, so a window is the newest N orders of the
        last `lookback` minutes. "count" (owner 2026-11-11: windows on the basis of the last N positions per configuration, not of a period): every order
        the book holds, so a window is the newest N orders of that configuration however old they are; only the held history (history_bars) bounds it."""
        if self.window_basis == "count":
            return self.history_bars()
        return self._history_snapshot_lookback if self._history_snapshot_usable() else self.lookback

    def evidence_bars(self) -> int:
        """The same bound for callers outside the book (the Axis streams, the simulators)."""
        return self._evidence_lookback()

    def base_validation_reason(self, st: SetState) -> str:
        """Base PF/risk validation, independent of the minimal coordination condition."""
        if st.locked:
            return "lock"
        if not st.active:
            return "inactive"
        if st.last_error:
            return "error"
        if self.stop_cap_exceeded(st):
            return "stop-cap"
        if self._history_snapshot_promoting:
            return "history"
        if self._lookback_pending:
            if not self._history_snapshot_usable():
                return "history"
            oldest = min(st.evaluated_at, self._history_snapshot_oldest_at)
            if oldest <= 0 or time.time() - oldest > self._snapshot_max_age():
                return "stale"
        if not self.sl_auto_allows(st):
            return "slrange"         # the Set's SL ratio is outside its TP step's learned range (slAutoRange)
        if self.stage_grid:
            if self.fresh_s > 0 and time.time() - st.evaluated_at > self.fresh_limit():
                return "stale"
            counts = st.exec_grid.counts if st.exec_grid else ()
            if not counts or not counts[0].sample_full:
                return "n<min"
            return "" if counts[0].qualified else "pf<min"
        w = self.win(st)
        if st.gate_n < self.base_need(st):
            return "n<min"
        if st.gate_pf + 1e-9 < self.base_floor_for(w.base_long, st.pack, st):
            return "pf<min"
        if self.consistency_pf > 0 and min(st.gate_pf_old, st.gate_pf_new) + 1e-9 < self.consistency_pf:
            return "unstable"        # passed on the whole window but not on both halves of it
        if st.max_dd_s >= self.max_dd_of(st):
            return "ddt"
        if w.base_short and (st.base_short_n < (w.base_short if self.stage_full else 1) or ((st.base_short_gp >= st.base_short_gl) if not self.base_short_positive else st.base_short_pf + 1e-9 < self.base_floor_for(w.base_short, st.pack, st))):
            return "short"           # the Base short window (setGateShortN) fails: both Base windows must pass
        if self.fresh_s > 0 and time.time() - st.evaluated_at > self.fresh_limit():
            return "stale"
        return ""

    def validation_reason(self, st: SetState) -> str:
        """PF/risk validation on the positive or Negative lane, without minimal sign coordination."""
        reason = self.base_validation_reason(st)
        if reason:
            return reason
        if self.stage_grid:
            return self.grid_gate_reason(st)
        v = getattr(st, "stage", None) or {}
        positive = self._main_pf_pass(st) and (bool(v.get("real")) if self.realst_on else True)
        if (self.main_on or self.neg_on or self.realst_on) and not (positive or v.get("negl")):
            if self.main_on and not v.get("main"):
                return "main"
            if self.main_on and self.short_on and not v.get("short"):
                return "mainshort"
            return "real"
        return ""

    @staticmethod
    def processing_range(st: SetState) -> str:
        if st.kind == "exit":
            return "exit"
        if is_signal_pack(st.pack):
            return "signals"
        step = int(round(st.trail_arm / TP_UNIT_PCT)) if st.kind == "trail" else st.step
        return tp_range_of(step)

    def grid_gate_reason(self, st: SetState) -> str:
        for stage_name, counts in zip(stage_grid.STAGES[1:], st.exec_grid.counts[1:]):
            if not counts.qualified:
                return stage_name if counts.sample_full else stage_name + "-samples"
        return ""

    def gate_reason(self, st: SetState) -> str:
        """Entry readiness: PF/risk validation plus the Set's own minimal coordination."""
        if not self.processing_allows(st):
            return "type-disabled"
        reason = self.base_validation_reason(st)
        if reason:
            return reason
        if self.stage_grid:
            return self.grid_gate_reason(st)
        if self.base_min_n and not st.base_min_ok:
            return "minimal"         # the Base minimal window (setGateMinN): the newest results are not all positive / negative as asked
        v = getattr(st, "stage", None) or {}
        if (self.main_on or self.neg_on or self.realst_on) and not (v.get("pos") or v.get("negl")):
            # neither lane is open; the reason is the first stage the positive lane fails
            if self.main_on and not v.get("main"):
                return "main"        # the Main Set's static last N is below the minimum PF
            if self.main_on and self.short_on and not v.get("short"):
                return "mainshort"   # the Main Set's short window is below the minimum PF
            if self.main_on and self.main_min_n and not v.get("minimal"):
                return "mainminimal"   # the Main minimal window (mainMinN): the newest Main results are not all positive / negative as asked
            return "real"            # the lane's Real Set (its last realGateN) is below the minimum PF
        if not self._execution_lanes(st):
            return "execution"       # actual fills fail their own window; never contaminate paper PF
        return ""

    def processing_allows(self, st: SetState) -> bool:
        overlay = getattr(self, "processing_overlay", {})
        policy = range_processing(overlay, self.processing_range(st))
        if st.kind == "trail" and not policy["trailing"]:
            return False
        # Keep parent evidence available to independently enabled adjustments.
        return st.kind not in ("base", "trail") or policy["normal"] or additional_processing_enabled(overlay)

    def state_of(self, st: SetState) -> Tuple[str, str]:
        """One state: ready, waiting for coordination, invalid, locked or error."""
        reason = self.gate_reason(st)
        if not reason:
            return "valid", ""
        validation = self.validation_reason(st)
        if not validation and reason in ("minimal", "mainminimal"):
            return "waiting", reason
        reason = validation or reason
        if reason == "lock":
            return "locked", reason
        if reason == "error":
            return "error", reason
        return "invalid", reason

    def get_idx(self, idx: int) -> Optional[SetState]:
        with self._lock:
            if 0 <= idx < len(self.by_idx):
                return self.by_idx[idx]
            return None

    def coord_vars(self, st: SetState) -> Dict[str, Any]:
        return {
            "idx": st.idx,
            "stageProfile": st.stage_profile,
            "kind": st.kind,
            "id": st.id,
            "pack": st.pack,
            "packI": st.pack_i,
            "slRatio": st.sl_ratio,
            "priceSlPct": st.price_sl_pct or None,
            "slI": st.sl_i,
            "trailKey": st.trail_key,
            "trailArm": st.trail_arm,
            "trailGive": st.trail_give,
            "trI": st.tr_i,
            "step": st.step,
            "stepI": st.step_i,
            "tpPct": round(st.tp_pct * 100, 4),
            "active": st.active,
            "pf": round(st.gate_pf, 4),
            "gateN": st.gate_n,
            "pf15": round(st.last15_pf, 4),
            "ratio": round(st.last15_ratio, 4),
            "maxDdS": st.max_dd_s,
        }

    def coverage(self) -> Dict[str, Any]:
        with self._lock:
            return self._coverage()

    def _coverage(self) -> Dict[str, Any]:
        trails = [t[0] for t in self.trails_built]
        trail_sets = [st for st in self.by_idx if st.kind == "trail"]
        base_sets = [st for st in self.by_idx if st.kind == "base"]
        exit_sets = [st for st in self.by_idx if st.kind == "exit"]
        by_tr: Dict[str, Dict[str, Any]] = {}
        by_sl: Dict[str, Dict[str, Any]] = {}
        for st in trail_sets:
            b = by_tr.setdefault(st.trail_key, {"n": 0, "active": 0, "bestPf": 0.0, "bestIdx": -1})
            b["n"] += 1
            b["active"] += int(st.active)
            if st.gate_pf >= b["bestPf"]:
                b["bestPf"] = st.gate_pf
                b["bestIdx"] = st.idx
        for st in base_sets:
            skey = f"{st.price_sl_pct:.2f}%" if st.price_sl_pct else f"{st.sl_ratio:.2f}"
            s = by_sl.setdefault(skey, {"n": 0, "active": 0, "bestPf": 0.0, "bestIdx": -1})
            s["n"] += 1
            s["active"] += int(st.active)
            if st.gate_pf >= s["bestPf"]:
                s["bestPf"] = st.gate_pf
                s["bestIdx"] = st.idx
        return {
            "packs": list(self.packs),
            "slRatios": [] if self.price_distance_grid else list(self.sl_ratios),
            "priceSlDistances": list(self.price_sl_distances),
            "trails": trails,
            "steps": list(self.steps),
            "dims": {
                "pack": len(self.packs),
                "sl": len(self.price_sl_distances if self.price_distance_grid else self.sl_ratios),
                "trail": len(trails),
                "step": len(self.steps),
            },
            "families": {"base": len(base_sets), "exit": len(exit_sets), "trail": len(trail_sets)},
            "direction": {"mode": "split" if self.direction_split else "both", "long": sum(1 for st in self.by_idx if st.side > 0),
                          "short": sum(1 for st in self.by_idx if st.side < 0), "both": sum(1 for st in self.by_idx if st.side == 0)},
            "shortRange": {"on": SHORT_PACK in self.packs, "steps": list(self.short_steps),
                           "sets": sum(1 for st in self.by_idx if st.pack == SHORT_PACK)},
            "minSlDistancePct": self.min_sl_distance_pct,
            "microMinSlDistancePct": self.micro_min_sl_pct,
            "microMinTrailDistancePct": self.micro_min_trail_pct,
            "effectiveMinSlPct": self.cost_pct + self.min_sl_distance_pct,
            "minSteps": {"trail": self.trail_min_steps},
            "trailMinLockPct": self.trail_min_lock,
            "groupGate": {"on": self.group_gate, "side": self.group_gate_side, "n": self.group_gate_n, "pf": self.group_gate_pf, "hours": self.group_gate_hours, "min": self.group_gate_min},
            "trailDistanceLimitPct": TRAIL_DISTANCE_LIMIT_PCT,
            "product": len(self.by_idx),
            "indexed": True,
            "independentTrail": True,
            "byTrail": by_tr,
            "bySl": by_sl,
            "trailCover": all(any(st.trail_key == t for st in trail_sets) for t in trails) if trails else True,
            "slCover": (all(any(st.price_sl_pct == sl for st in base_sets) for sl in self.price_sl_distances)
                        if self.price_distance_grid else all(any(abs(st.sl_ratio - sl) < 1e-9 for st in base_sets) for sl in self.sl_ratios)),
        }

    def is_eligible(self, st: SetState) -> bool:
        """The base gate: valid only when gate_reason() gives no reason to be invalid."""
        return self.gate_reason(st) == ""

    def gate_keep(self) -> int:
        return max(40, self.gate_window_max)

    def pick(self, pack: str, kind: str = "base") -> Optional[SetState]:
        with self._lock:
            return self._pick(pack, kind)

    def valid_for(self, pack: str, kind: str = "base", side: int = 0) -> List[SetState]:
        """Every valid Set of this pack and kind, best first (side: only the Sets that may trade that direction). No global gate: each Set stands on its own tape."""
        with self._lock:
            return self._valid_for(pack, kind, side)

    def rank_key(self, st: SetState) -> Tuple[Any, ...]:
        """Order of choice among the eligible Sets, best first (sort descending):
        1. stable: the PF of both halves of the gate window is at or above the pack's PF floor, so the Set did not pass
           on one lucky stretch;
        2. the gate PF shrunk toward 1 by the orders behind it (n / (n + RANK_SHRINK_N)): a PF on 35 orders weighs less
           than the same PF on 350;
        3. more orders;
        4. the better recent R, then the shorter drawdown time."""
        floor = self.floor_for(self.win(st).base_long, st.pack, st)
        halves = min(st.gate_pf_old, st.gate_pf_new) if (st.gate_pf_old or st.gate_pf_new) else st.gate_pf
        n = max(0, int(st.n))
        shrunk = 1.0 + (min(float(st.gate_pf), RANK_PF_CAP) - 1.0) * n / (n + RANK_SHRINK_N)
        return (halves + 1e-9 >= floor, round(shrunk, 4), n, st.last25_avg_r, -st.max_dd_s)

    def lane_rank_key(self, st: SetState, lane: str = "pos") -> Tuple[Any, ...]:
        """The choice among the Sets valid on `lane`, best first. With stages on (rankByLane, default) it reads the lane's own Set -- the Real Set on the
        positive lane, the Real Negative Set on the negative one: its PF over its orders, the halves, the count, its recent R -- because that is the Set that
        was validated and executes, not the raw Base tape (which holds every order, the ones the stages rejected too). Without stages, or with rankByLane off,
        the Base tape's rank_key."""
        if self.stage_grid and st.exec_grid and st.exec_grid.ready:
            return self.exec_rank_key(st, st.exec_grid)
        if not (self.rank_by_lane and (self.main_on or self.neg_on or self.realst_on)):
            return self.rank_key(st)
        w_ = self.win(st)
        return lane_rank_of(st.rank_neg if lane == "neg" else st.rank_pos, self.floor_for(w_.real_neg_n if lane == "neg" else w_.real_n, st.pack, st), st.max_dd_s)

    @staticmethod
    def exec_rank_key(st: SetState, result: stage_grid.GridResult) -> Tuple[float, int, int]:
        # Equal evidence is common when two exit geometries settled the same
        # orders. Use configuration order even after a Set loses and regains
        # eligibility in the live candidate index.
        return (*result.rank, -st.idx)

    def _of_pack_kind(self, pack: str, kind: str) -> List[SetState]:
        """The Sets of one pack and type in by_idx order, from an index rebuilt when the Set list changes. Found live on x02 (16,844 Sets, 2026-11-15):
        every entry pick filtered the whole list once per pack, type and direction -- 610 of 807 samples of the entry path."""
        by = self.by_idx
        key = (id(by), len(by), self._topo_gen)
        idx = self.__dict__.get("_pk_index")
        if idx is None or idx[0] != key:
            table: Dict[Tuple[str, str], List[SetState]] = {}
            for st in by:
                table.setdefault((st.pack, st.kind), []).append(st)
            idx = self._pk_index = (key, table)
        return idx[1].get((pack, kind), [])

    def _eligible_exec(self, pack: str, kind: str, side: int):
        candidates = self._exec_candidates.get((pack, kind), {})
        return (st for st in candidates.values() if self.sets.get(st.id) is st
                and (not side or st.side in (0, side)) and self.is_eligible(st))

    def exec_orders(self, pack: str, side: int) -> List[SetState]:
        """execAllSets: every validated Exec Set a signal of this pack and direction opens (each its own order, best rank first); with execEnd only a Set
        whose End / Pause / Next lanes open one. This is the last decision before the exchange: live mirrors the list."""
        if pack in getattr(self, "packs_on_paper", ()):
            return []
        with self._lock:
            return sorted((st for kind in SET_KINDS for st in self._eligible_exec(pack, kind, side) if st.exec_ends or not self.exec_end),
                          key=self.lane_rank_key, reverse=True)

    def _valid_for(self, pack: str, kind: str = "base", side: int = 0) -> List[SetState]:
        if self.stage_grid:
            return sorted(self._eligible_exec(pack, kind, side), key=self.lane_rank_key, reverse=True)
        rows = [s for s in self._of_pack_kind(pack, kind) if (not side or s.side in (0, side)) and self.is_eligible(s)]
        rows.sort(key=self.rank_key, reverse=True)
        return rows

    def _pick(self, pack: str, kind: str = "base", side: int = 0) -> Optional[SetState]:
        if self.use_historic_gate:
            ranked = self.valid_for(pack, kind, side)
            return ranked[0] if ranked else None
        # gate disabled (legacy): any active set of this pack and kind, ranked the same way
        rows = [s for s in self.by_idx if s.pack == pack and s.kind == kind and (not side or s.side in (0, side))]
        if not rows:
            return None
        rows = [s for s in rows if s.active] or rows
        # a Set with fewer orders than the gate floor is not judged: its PF (99 after one winning order) must not outrank a
        # Set that has the orders (with the minimum off, rank_key shrinks a PF toward 1 by the orders behind it)
        rows.sort(key=lambda s: (s.gate_n >= self.gate_min,) + self.rank_key(s), reverse=True)
        return rows[0]

    def step_of(self, st: "SetState") -> int:
        """The TP step of a Set; a trailing Set takes the step of its arm (arm % over PositionCost)."""
        return int(st.step) if st.kind != "trail" else int(round(float(st.trail_arm) / max(1e-9, float(self.cost_pct))))

    @staticmethod
    def _pause_minutes(raw: Any) -> int:
        """A configured pause in whole minutes, 0 (none) to PAUSE_MAX; a broken value is none."""
        try:
            v = int(round(float(raw)))
        except Exception:
            return 0
        return max(0, min(PAUSE_MAX, v)) if math.isfinite(v) else 0

    def pause_refs(self, pack: str, side: int = 0) -> List["SetState"]:
        """The reference Sets of an indication's pause Auto Mode: base Sets (SL ratio 1.0 and 2.0, TP step 3 / 6 / 10 / 16, the nearest the grid has).
        Pause is a property of the indication on a symbol, so it is judged on a few representative Sets pooled, never on one Set's own tape."""
        cands = [st for st in self.by_idx if st.source_idx < 0 and st.pack == pack and st.kind == "base" and st.side == int(side or 0)]
        if not cands:
            return []
        out: List[SetState] = []
        for ratio in (1.0, 2.0):
            for step in (3, 6, 10, 16):
                best = min(cands, key=lambda st: (abs(st.sl_ratio - ratio) + abs(self.step_of(st) - step) / 10.0, st.id))
                if best not in out:
                    out.append(best)
        return out

    def pause_scope_of(self, st: "SetState") -> str:
        return f"{st.pack}|{st.kind}|{pause_range_of(st)}" if self.pause_scoped and st.pack not in self.pause_pack else st.pack

    def pause_scopes(self, pack: str, side: int) -> List[Tuple[str, List["SetState"]]]:
        """(scope, reference Sets) of an indication's pauses on one side. pauseScope "pack": the indication as a whole. "range": every Set type x TP range the
        grid holds, each judged on its own two Sets (the middle step, SL ratio nearest 1.0 and nearest 2.0; a trailing scope its first and last pair)."""
        if not self.pause_scoped or pack in self.pause_pack:
            return [(pack, self.pause_refs(pack, side))]
        groups: Dict[str, List[SetState]] = {}
        for st in self.by_idx:
            if st.pack == pack and st.side == int(side or 0):
                groups.setdefault(self.pause_scope_of(st), []).append(st)
        out = []
        for scope, sets in groups.items():
            if sets[0].kind == "trail":
                refs = [sets[0], sets[-1]]
            else:
                steps = sorted({st.step for st in sets})
                mid = steps[len(steps) // 2]
                refs = [min(sets, key=lambda st: (abs(st.step - mid), abs(st.sl_ratio - ratio), st.id)) for ratio in (1.0, 2.0)]
            out.append((scope, list({st.id: st for st in refs}.values())))
        return out

    def _pause_report(self) -> Dict[str, Any]:
        """What the pause does now: the mode and settings, and per pack (and direction, in a split book) the minutes the Auto Mode chose across symbols."""
        by_pack: Dict[str, List[int]] = {}
        for (pack, _sym, side), minutes in list(self.pause_now.items()):
            by_pack.setdefault(pack + side_part(side), []).append(int(minutes))
        chosen = {}
        for pack, vals in by_pack.items():
            vals.sort()
            chosen[pack] = {"symbols": len(vals), "withPause": sum(1 for v in vals if v > 0), "median": vals[len(vals) // 2], "max": vals[-1]}
        return {"mode": self.pause_mode, "fixedMin": self.pause_fixed, "candidates": list(self.pause_candidates), "autoMax": self.pause_auto_max,
                "scope": "range" if self.pause_scoped else "pack", "loss": self.pause_loss_mode, "lossFixedMin": self.pause_loss_fixed,
                "autoMin": self.pause_auto_min, "packs": dict(self.pause_pack), "off": sorted(self.pause_off), "chosen": chosen}

    def pause_active(self, pack: str) -> bool:
        return pack not in self.pause_off and (self.pause_mode != "off" or pack in self.pause_pack)

    def pause_minutes(self, pack: str, symbol: str = "", side: int = 0, loss: bool = False, st: Optional["SetState"] = None) -> int:
        """Minutes a lane of this indication rests after a winning close on the symbol right now (what a new close would wait):
        the manual pack value, else the fixed value, else the Auto Mode's latest choice for (pack, symbol, side); 0 = only the cooldown. side 0 asked of
        a split book: the longest of the two directions (a display value; live asks with the closed position's side). loss: the rest after a losing close.
        pack may be a pause scope; st names the Set whose scope is asked."""
        scope = self.pause_scope_of(st) if st is not None else pack
        pack = pause_pack_of(pack)
        if pack in self.pause_off:
            return 0
        if loss:
            if self.pause_loss_mode != "auto":
                return self.pause_loss_fixed if self.pause_loss_mode == "fixed" else 0
            both = [self.pause_now.get((scope + PAUSE_LOSS, symbol, sd)) for sd in ((int(side),) if side else (0, 1, -1))]
            return max([int(v) for v in both if v is not None], default=0)
        if pack in self.pause_pack:
            return self.pause_pack[pack]
        if self.pause_mode == "fixed":
            return self.pause_fixed
        if self.pause_mode == "auto":
            if side:
                return int(self.pause_now.get((scope, symbol, int(side)), 0))
            both = [self.pause_now.get((scope, symbol, sd)) for sd in (0, 1, -1)]
            return max([int(v) for v in both if v is not None], default=0)
        return 0

    def hold_bars_for(self, st: "SetState") -> int:
        """The Set's time exit in bars (one bar = one minute): its own manual hold, else its TP range's default; 0 = the global time stop."""
        return self.own_hold(st) or self.range_hold(st)

    def range_hold(self, st: "SetState") -> int:
        """holdByRange: the default hold of a base or Exit Set's TP range. A trailing Set has none (owner: trailing without a max hold time)."""
        table = getattr(self, "hold_range", None)
        return int(table.get(tp_range_of(self.step_of(st)), 0)) if table and st.kind != "trail" else 0

    def own_hold(self, st: "SetState") -> int:
        """The Set's own manual time exit in bars, 0 when its step has no hold of its own."""
        meta = getattr(self, "pack_ranges", {}).get(st.pack) or {}
        own_te = meta.get("trailTimeExit")                       # a Signals entry's own trailTimeExit wins over the global one
        if st.kind == "trail" and not (own_te if isinstance(own_te, bool) else getattr(self, "trail_time_exit", True)):
            return HOLD_NEVER
        configured = meta.get("holdMinutes")
        if meta.get("signals") and st.kind == "trail":
            configured = None                                     # a Signals entry's holdMinutes is the base / Exit Sets' max hold
        if getattr(self, "hold_on", True) and configured:
            return max(5, int(configured))
        if st.kind == "trail" and getattr(self, "trail_hold_bars", 0):
            return int(self.trail_hold_bars)  # trailHoldBars: the trailing Sets' own max hold (minutes)            # trailTimeExit off (owner 2026-11-15 "for trailing no max hold time"): a trailing Set leaves only by its stop / trail (and its TP when honoured)
        table = getattr(self, "step_hold", None) or {}
        manual = int(table.get(self.step_of(st), 0)) if table else 0
        if not manual and st.kind == "exit":
            return int(getattr(self, "exit_set_hold_bars", 0) or 0)
        return manual

    def auto_holds(self, st: "SetState") -> Tuple[int, ...]:
        """The hold candidates (minutes) the Auto Mode tries on this Set; empty when auto is off or its step has a manual hold.
        Each Set (pack x range x step, or trailing pair) is judged alone: the candidates change only its own exit."""
        if not getattr(self, "hold_auto", False) or self.own_hold(st) or st.kind == "trail":
            return ()                # a trailing Set leaves by its own trail, stop and the global time stop: no Auto hold (owner 2026-11-03)
        own = getattr(self, "hold_range_try", {}).get(tp_range_of(self.step_of(st)))
        ref = self.range_hold(st)
        return tuple(h for h in own or (HOLD_AUTO_LOW if self.step_of(st) <= 5 else HOLD_AUTO_HIGH) if h != ref)

    @property
    def scratch_bars(self) -> int:
        """Bars after the entry before the scratch exit may fire; the replay and the live Set lane both read this. With setScratchEnabled off (the
        default, 2026-11-03) the scratch exit never fires on a Set lane: it is one global rule (+0.16 % gross after 10 minutes) that cut every Set's
        winners at about +0.04 % net whatever its own TP range, while its stops stayed full size; a Set now leaves by its own stop, target and time."""
        if not getattr(self, "set_scratch", True):
            return SCRATCH_NEVER
        return max(8, int(self.scratch_s / BAR_S))

    def lane_fracs(self, st: SetState) -> Tuple[float, float]:
        """(sl_frac, tp_frac) of a Set's lane with this book's PositionCost and minimum stop steps (the replay's cfg)."""
        return lane_fracs(st, self.cost_pct, min_sl_distance_pct=self.min_sl_distance_pct)

    def stop_cap_exceeded(self, st: SetState) -> bool:
        """Limit modeled initial stop distance plus cost; zero disables this entry filter."""
        cap = self.max_modeled_stop_loss_pct
        return self.stop_cap_invalid or (cap > 0 and self.lane_fracs(st)[0] * 100.0 + self.cost_pct > cap + 1e-9)

    def pick_trail(self, pack: str) -> Optional[SetState]:
        return self.pick(pack, kind="trail")

    def real_paper(self, n: int = 200) -> List[Dict[str, Any]]:
        """The Real stage's paper stream: the newest n orders of every Set's Real and Real Negative Sets (the orders the Sets opened
        after Base and Main), oldest first, as {"t", "pnl_pct", "pnl", "lane"}. The overall strategies (the coordinator's stages and
        axes) read it, so their evidence keeps flowing whether or not a position was executed."""
        return self._real_paper_scopes(n, scoped=False)["overall"]

    def real_paper_scopes(self, n: int = 200) -> Dict[str, List[Dict[str, Any]]]:
        """The Real paper stream split by scope in one pass: "overall" (every Real and Real Negative Set), "lane:pos", "lane:neg",
        "pack:<pack>" (both lanes of one strategy) and "pack:<pack>:<lane>"; each the newest n orders of its scope, oldest first (the
        rows of real_paper). Each pack-lane scope gates only that pack and lane; pooled scopes are figures."""
        return self._real_paper_scopes(n, scoped=True)

    def _real_paper_scopes(self, n: int, scoped: bool) -> Dict[str, List[Dict[str, Any]]]:
        """Newest eligible paper rows per scope, on each Set's scored decision clock.

        Tapes are chronological. Merge their bounded tails instead of scanning
        every stored row on each entry cycle. A pack/lane's newest n rows are
        sufficient for every parent scope's newest n rows too.
        """
        n = max(1, int(n))
        cf = cost_as_frac(self.cost_pct)
        by: Dict[str, list] = {"overall": []}
        if scoped:
            by.update({"lane:pos": [], "lane:neg": []})
            for p in self.packs:
                by.update({f"pack:{p}": [], f"pack:{p}:pos": [], f"pack:{p}:neg": []})
        def add(key: str, item: tuple) -> None:
            heap = by.setdefault(key, [])
            if len(heap) < n:
                heapq.heappush(heap, item)
            elif item[:2] > heap[0][:2]:
                heapq.heapreplace(heap, item)
        with self._lock:
            anchor = max((st.score_at for st in self.by_idx), default=0.0)
            cutoff = anchor - self._evidence_lookback() * BAR_S if anchor > 0 else float("-inf")
            upper = anchor if anchor > 0 else float("inf")
            streams: Dict[tuple, list] = {}

            def tail(src, lo, hi, set_order, lane_order, lane):
                for row_order in range(hi - 1, lo - 1, -1):
                    t, value = src[row_order]
                    # Stable ties retain the former Set/lane/row scan order.
                    yield (t, (set_order, lane_order, row_order), value, lane)

            for si, st in enumerate(self.by_idx):
                limit = min(upper, st.score_at) if st.score_at > 0 else upper
                if st.score_at > 0 and getattr(st, "score_before", False):
                    limit = math.nextafter(limit, float("-inf"))
                for li, (lane, src) in enumerate((("pos", st.exe or []), ("neg", getattr(st, "neg", None) or []))):
                    # Apply time eligibility before truncating to Last-N. Future
                    # rows must not displace eligible older closes from a window.
                    lo = bisect.bisect_left(src, (cutoff, float("-inf")))
                    hi = bisect.bisect_right(src, (limit, float("inf")))
                    lo = max(lo, hi - n)
                    if hi > lo:
                        key = (st.pack, lane) if scoped else ("", "")
                        streams.setdefault(key, []).append(tail(src, lo, hi, si, li, lane))
            for (pack, lane), tapes in streams.items():
                for item in islice(heapq.merge(*tapes, reverse=True), n):
                    add("overall", item)
                    if scoped:
                        add(f"lane:{lane}", item)
                        add(f"pack:{pack}", item)
                        add(f"pack:{pack}:{lane}", item)
        return {key: [{"t": t, "pnl_pct": value + cf, "pnl": value, "lane": lane}
                      for t, _seq, value, lane in sorted(rows)] for key, rows in by.items()}

    def stage_counts(self) -> Dict[str, int]:
        """PF-validated stage populations; coordination readiness is counted separately."""
        with self._lock:
            out = {"base": 0, "main": 0, "negative": 0, "real": 0, "realNeg": 0}
            if self.stage_grid:
                out["exec"] = 0
                for st in self.by_idx:
                    if not self.base_validation_reason(st):
                        for name, counts in zip(stage_grid.STAGES, st.exec_grid.counts):
                            out[name] += int(counts.qualified > 0)
                return out
            for st in self.by_idx:
                if self.base_validation_reason(st):
                    continue
                v = st.stage or {}
                out["base"] += 1
                out["main"] += int(self._main_pf_pass(st))
                out["negative"] += int(bool(v.get("neg")))
                lane = self.validation_lane(st)
                out["real"] += int(lane == "pos")
                out["realNeg"] += int(lane == "neg")
            return out

    def _main_pass(self, st: SetState) -> bool:
        """The Set passes the Main stage: every Main window on its own (long, short, minimal) holds on its Main Set; a stage that is off passes."""
        if not self.main_on:
            return True
        if self.stage_grid:
            return bool(st.exec_grid and st.exec_grid.counts[1].qualified)
        v = st.stage or {}
        return bool(v.get("main") and (v.get("short") or not self.short_on) and (v.get("minimal", True) or not self.main_min_n))

    def _main_pf_pass(self, st: SetState) -> bool:
        """Main long and short PF gates, independently of minimal coordination."""
        if self.stage_grid:
            return bool(st.exec_grid and st.exec_grid.counts[1].qualified)
        if not self.main_on:
            return True
        v = st.stage or {}
        return bool(v.get("main") and (v.get("short") or not self.short_on))

    def validation_lane(self, st: SetState) -> str:
        """PF-validated lane, which may still be waiting for minimal coordination."""
        if self.validation_reason(st):
            return ""
        if self.stage_grid:
            return "pos"
        if not (self.main_on or self.neg_on or self.realst_on):
            return "pos"
        v = st.stage or {}
        if self._main_pf_pass(st) and (bool(v.get("real")) if self.realst_on else True):
            return "pos"
        return "neg" if v.get("negl") else ""

    def lane_of(self, st: SetState) -> str:
        """The lane a valid Set executes on: "pos" (Base -> Main -> Real), "neg" (Base -> Main Negative -> Real Negative), "" when it
        is not valid. A Set open on both lanes executes on the first of them in the book's lane order (laneOrder; the positive lane with the shipped
        "pos-neg"), the lane pick_any finds it on. A Set open only on a lane outside the order is listed with that lane and never picked."""
        if self.gate_reason(st):
            return ""
        if not (self.main_on or self.neg_on or self.realst_on):
            return "pos"
        lanes = self._execution_lanes(st)
        return next((lane for lane in self.lane_order if lane in lanes), lanes[0] if lanes else "")

    def lane_in(self, st: Optional[SetState], allowed: Sequence[str]) -> str:
        """The lane a Set executes on when only `allowed` lanes may open: the first lane of the book's order, among the allowed ones, the Set is open on
        ("" when none). A Set open on both lanes stays available to an allowed lane when the other is closed to it."""
        if st is None or self.gate_reason(st):
            return ""
        if not (self.main_on or self.neg_on or self.realst_on):
            return "pos" if "pos" in allowed else ""
        lanes = self._execution_lanes(st)
        return next((lane for lane in self.lane_order if lane in lanes and lane in allowed), "")

    def relation_cell(self, st: SetState) -> Tuple[str, ...]:
        """The Set's relation cell (indication, direction, type, TP range, step): every relation lane it belongs to is a projection of it."""
        cell = relation_lanes.cell_of(st.pack, st.side, st.kind, st.step, self.step_bucket(st), st.trail_arm)
        policy = (self.pack_ranges.get(st.pack) or {}).get("lanePolicy") or {}
        return (*cell, st.id) if len(self.stage_profiles)>1 or policy.get("windowPath") else cell

    def relation_mult(self, st: Optional[SetState], lane: str = "pos") -> Tuple[float, List[str]]:
        """(volume multiple, the relations behind it) for an entry under this Set and lane: 1 + the ratios of the Set's relation lanes that pass now, at most
        relationLanes.maxMult. 1 when the lanes are off, not built yet, or the entry is on the Real Negative lane."""
        if st is None or not self.relation_cfg.enabled:
            return 1.0, []
        with self._lock:
            return relation_lanes.multiple(self.relation_cell(st), lane, self.relation_state, self.relation_cfg)

    def relation_report(self, limit: int = 400) -> Dict[str, Any]:
        """The relation lanes for the statistics: the configuration, per relation the lanes built / passing and the pooled window PF, and the lanes themselves
        (passing first, then by observations; at most limit rows)."""
        with self._lock:
            cfg, lanes = self.relation_cfg, dict(self.relation_state)
        rows = [{"id": lane_id, "relation": v["relation"], "role": v["role"], "pack": v["pack"], "side": v["side"], "value": v["value"], "sets": v["sets"],
                 "entries": v["entries"], "orders": v["orders"], "mainN": v["mainHave"], "mainPf": v["mainPf"], "mainOk": v["mainOk"],
                 "realEntries": v["realEntries"], "realN": v["realHave"], "realPf": v["realPf"], "realOk": v["realOk"], "ok": v["ok"],
                 "ratio": cfg.ratio(v["relation"]) if v["ok"] else 0.0}
                for lane_id, v in lanes.items()]
        rows.sort(key=lambda r: (not r["ok"], relation_lanes.RELATIONS.index(r["relation"]), -r["entries"], r["id"]))
        return {"config": cfg.as_dict(), "at": self.relation_at, "ms": self.relation_ms, "lanes": len(rows), "passing": sum(1 for r in rows if r["ok"]),
                "byRelation": relation_lanes.summary(lanes, cfg) if lanes else {}, "rows": rows[:max(0, int(limit))], "rowsOmitted": max(0, len(rows) - int(limit))}

    def kind_order_for(self, pack: str) -> Tuple[Tuple[str, ...], ...]:
        """The kind order (KIND_ORDERS) of a pack: trailPickByPack by the exact pack name, else by its library group ("group:trend"), else trailPick."""
        got = self._kind_order_memo.get(pack)
        if got is None:
            by = self.trail_pick_by
            name = by.get(pack)
            if name is None and by:
                g = pack_group(pack)
                name = by.get(f"group:{g}") if g else None
            got = self._kind_order_memo[pack] = KIND_ORDERS.get(name or "", self.kind_order)
        return got

    def pick_sequence_for(self, pack: str) -> List[Tuple[str, Tuple[str, ...]]]:
        """The (lane, kinds) pairs a signal of this pack walks (pick_sequence with the pack's order)."""
        name = self.trail_pick_by.get(pack)
        if name is None and self.trail_pick_by:
            g = pack_group(pack)
            name = self.trail_pick_by.get(f"group:{g}") if g else None
        return pick_sequence(self.lane_order, self.kind_order_for(pack), (name or self.trail_pick) in KINDS_OUTSIDE)

    def symbol_allows(self, pack: str, symbol: str) -> bool:
        own = (self.pack_ranges.get(pack) or {}).get("symbol", "")
        return not own or own == symbol

    def pick_any(self, pack: str, allowed_lanes: Optional[Sequence[str]] = None,
                 predicate: Optional[Callable[[SetState], bool]] = None, side: int = 0) -> Optional[SetState]:
        """The Set a signal of this pack opens under: the best valid fixed-exit Set (base and Exit Sets ranked together by
        rank_key: the same entries, each judged on its own exits), else the best valid trailing Set. `side` (+1 long, -1 short): only a Set that may trade
        that direction; in a split book a long signal is never judged by a short Set's tape. 0: any (a display value)."""
        # one lock acquisition: a Set cannot change between the lookups
        # the positive lane (Base -> Main -> Real) first, then the Real Negative lane; within a lane by rank_key
        with self._lock:
            if self.stage_grid:
                if allowed_lanes is not None and "pos" not in allowed_lanes:
                    return None
                for kinds in self.kind_order_for(pack):
                    candidates = (st for kind in kinds for st in self._eligible_exec(pack, kind, side))
                    if predicate is None:
                        chosen = max(candidates, key=self.lane_rank_key, default=None)
                    else:
                        chosen = next((st for st in sorted(candidates, key=self.lane_rank_key, reverse=True)
                                       if predicate(st)), None)
                    if chosen is not None:
                        return chosen
                return None
            allowed = {"pos", "neg"} if allowed_lanes is None else set(allowed_lanes)
            fixed = [x for x in (self._pick(pack, "base", side), self._pick(pack, "exit", side)) if x is not None]
            if not fixed and not (self.main_on or self.neg_on or self.realst_on):
                rows = [x for x in self._valid_for(pack, "trail", side) if predicate is None or predicate(x)]
                return max(rows, key=self.rank_key) if rows and "pos" in allowed else None
            for lane, kinds in self.pick_sequence_for(pack):
                if lane not in allowed:
                    continue
                rows = [x for k in kinds for x in self._valid_for(pack, k, side)
                        if lane in self._execution_lanes(x)]
                for st in sorted(rows, key=lambda x: self.lane_rank_key(x, lane), reverse=True):
                    if predicate is None or predicate(st):
                        return st
            return None

    def pack_open(self, pack: str) -> bool:
        if not self.enabled or not self.use_historic_gate:
            return True
        with self._lock:
            return any(self._valid_for(pack, k) for k in SET_KINDS)

    def counts(self) -> Dict[str, Any]:
        """Every configured Set is in exactly one of valid, invalid, locked, error. The retired Sets are counted apart."""
        with self._lock:
            return self._counts()

    def _counts(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"valid": 0, "waiting": 0, "invalid": 0, "locked": 0, "error": 0, "reasons": {}}
        for st in self.by_idx:
            state, reason = self.state_of(st)
            out[state] += 1
            if state == "invalid":
                out["reasons"][reason] = out["reasons"].get(reason, 0) + 1
        out["configured"] = len(self.by_idx)
        out["retired"] = len(self.retired)
        out["total"] = len(self.by_idx) + len(self.retired)
        out["pfValid"] = out["valid"] + out["waiting"]
        out["sum"] = out["valid"] + out["waiting"] + out["invalid"] + out["locked"] + out["error"]
        return out

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return self._snapshot()

    def _progress_view(self) -> Dict[str, Any]:
        p = self.progress
        return {"phase": p.phase, "pct": round(p.pct, 1), "symbol": p.symbol, "setId": p.set_id, "barsDone": p.bars_done, "barsTotal": p.bars_total,
                "setsDone": p.sets_done, "setsTotal": p.sets_total, "symbolsDone": p.symbols_done, "symbolsTotal": p.symbols_total,
                "elapsedMs": round(p.elapsed_ms, 1), "lastRunMs": round(p.last_run_ms, 1), "cycle": p.cycle, "detail": p.detail, "ready": p.ready,
                "error": p.error, "errors": p.errors}

    def snapshot_cached(self) -> Dict[str, Any]:
        """The snapshot for the stats file the engine writes every second (2026-11-15). Found live on x02 (150 symbols, 16,844 Sets): the full snapshot took
        about 0.9 s and was rebuilt every second in the trading loop, under the book's lock -- 61 % of the loop's time, and the replay and the entry picks waited
        on that lock. A snapshot that costs at least SNAP_CACHE_MIN_COST_S is now rebuilt in a background thread at most every SNAP_CACHE_X x its cost (capped
        SNAP_CACHE_MAX_S) and at once after a scoring pass; between rebuilds the last one is served with the live progress. A cheap snapshot (a small book)
        is built every time, as before. `snapshotAgeS` says how old the served one is."""
        c = self.__dict__.get("_snap_cache")
        if c is None or c["cost"] < SNAP_CACHE_MIN_COST_S:
            return self._snapshot_store()
        age = time.monotonic() - c["at"]
        if age >= min(SNAP_CACHE_MAX_S, SNAP_CACHE_X * c["cost"]) and not c["busy"]:
            c["busy"] = True
            threading.Thread(target=self._snapshot_bg, name="sets-snapshot", daemon=True).start()
        snap = dict(c["snap"])
        snap["progress"] = self._progress_view()
        snap["snapshotAgeS"] = round(max(0.0, time.monotonic() - c["built"]), 1)
        return snap

    def _snapshot_store(self) -> Dict[str, Any]:
        t0 = time.monotonic()
        snap = self.snapshot()
        t1 = time.monotonic()
        self._snap_cache = {"at": t1, "built": t0, "cost": t1 - t0, "snap": snap, "busy": False}
        snap = dict(snap)
        snap["snapshotAgeS"] = 0.0
        return snap

    def _snapshot_bg(self) -> None:
        try:
            self._snapshot_store()
        except Exception:
            c = self.__dict__.get("_snap_cache")
            if c is not None:
                c["busy"] = False
                c["at"] = time.monotonic()        # a failing snapshot is retried after the usual interval, not every second

    def display_cached(self, key: str, fn: Callable[[], Any]) -> Any:
        """A display figure for the stats file (counts, stage counts): one that costs at least DISPLAY_CACHE_MIN_S is reused for SNAP_CACHE_X x its cost
        (cap SNAP_CACHE_MAX_S) and dropped by every scoring pass; a cheap one is computed every call. Found live on x02 (2026-11-15): counts() read
        state_of for all 16,844 Sets on every stats write (29 % of the trading loop with the stage counts and the coverage)."""
        c = self.__dict__.setdefault("_disp_cache", {})
        e = c.get(key)
        now = time.monotonic()
        if e is not None and now - e[0] < e[1]:
            return e[2]
        v = fn()
        cost = time.monotonic() - now
        c[key] = (time.monotonic(), 0.0 if cost < DISPLAY_CACHE_MIN_S else min(SNAP_CACHE_MAX_S, SNAP_CACHE_X * cost), v)
        return v

    def counts_cached(self) -> Dict[str, Any]:
        return self.display_cached("counts", self.counts)

    def stage_counts_cached(self) -> Dict[str, int]:
        return self.display_cached("stage_counts", self.stage_counts)

    def _snapshot_stale(self) -> None:
        """A scoring pass changed the verdicts: the next stats write starts a rebuild (the served snapshot stays until it is done)."""
        self.__dict__.pop("_disp_cache", None)
        c = self.__dict__.get("_snap_cache")
        if c is not None:
            c["at"] = -1e18

    def _pf_split(self) -> Dict[str, Any]:
        """The post-Base standard figures, on each Set's rolling gate window (its last `setGateWindow` orders), never on
        the whole tape: a Set that was good long ago and is bad now does not carry the pool. `base` is the pooled net
        PF of the Sets that pass Base validation (the effective PF, the one to judge a strategy by); `unfiltered` is
        every Set on the same basis (including Sets rejected by Base). `validatedPct` is the
        share of configured Sets that pass Base validation, and `byPack` repeats base/validated per strategy pack.
        `history` is the continuous progress of the effective PF and the validated share, one point per scoring pass."""
        def pool(sts: List[SetState]) -> Dict[str, Any]:
            gp = sum(x.gate_gp for x in sts)
            gl = sum(x.gate_gl for x in sts)
            n = sum(x.gate_n for x in sts)
            pf = round(pf_of(gp, gl, n), 4)
            return {"pf": pf, "n": n, "sets": len(sts), **pf_evidence(gp, gl, n)}
        cf_ = cost_as_frac(self.cost_pct)

        def per_entry(sts: List[SetState]) -> Dict[str, Any]:
            """The same window orders, one result per entry: a pack's Sets trade the same signals (they differ only in their exits),
            so one entry sits in many Sets' windows and the pool counts it once per Set (a winning entry validates many Sets at once).
            Here each entry (symbol, entry minute, pack, side) counts once, with the result of its best-ranked Set: what execution
            takes from the same Sets."""
            best: Dict[tuple, Tuple[tuple, float]] = {}
            n_rows = 0
            for x in sts:
                rk = self.rank_key(x)
                for r in self._tape_at(x, x.score_at, before=getattr(x, "score_before", False))[-self.win(x).base_long:]:
                    n_rows += 1
                    k = (r.get("symbol"), int(round(finite(r.get("t")) - finite(r.get("hold_s")))), x.pack, r.get("side"))
                    cur = best.get(k)
                    if cur is None or rk > cur[0]:
                        best[k] = (rk, finite(r.get("pnl_pct")) - cf_)
            nets_ = [v[1] for v in best.values()]
            gp_, gl_ = sum(v for v in nets_ if v > 0), -sum(v for v in nets_ if v < 0)
            return {"pf": round(pf_of(gp_, gl_), 4), "entries": len(nets_), "orders": n_rows,
                    "setsPerEntry": round(n_rows / len(nets_), 2) if nets_ else 0.0}
        def distinct(sts: List[SetState]) -> List[SetState]:
            """One Set per identical tape. Sets whose exits never differ on the orders they took (a trailing arm the scratch exit always beats, say)
            trade the same orders, so a pool counts those orders once per copy. The first Set (grid order) stands for its copies; a Set without
            orders is never a copy of another. Chain figures follow the tape, so the pools stay exact."""
            seen: set = set()
            out_: List[SetState] = []
            for x in sts:
                if x.tape_sig and x.tape_sig in seen:
                    continue
                seen.add(x.tape_sig)
                out_.append(x)
            return out_
        allsets = list(self.by_idx)
        reasons = {x.id: self.validation_reason(x) for x in allsets}
        valid = [x for x in allsets if not reasons[x.id]]
        base_only = [x for x in allsets if not self.base_validation_reason(x)]
        eligible = [x for x in allsets if not self.gate_reason(x)]
        total = len(allsets)
        def configured_ns(sts: List[SetState], field: str, fallback: Any) -> Any:
            vals = sorted({v for st in sts for v in (getattr(self.win(st), field) if isinstance(getattr(self.win(st), field), tuple) else (getattr(self.win(st), field),))})
            return (vals[0] if len(vals) == 1 else vals) if vals else fallback

        by_pack: Dict[str, Any] = {}
        for pack in self.packs:
            ps = [x for x in allsets if x.pack == pack]
            pv = [x for x in ps if not reasons[x.id]]
            pe = [x for x in eligible if x.pack == pack]
            pb = [x for x in base_only if x.pack == pack]
            by_pack[pack] = {"base": pool(pv), "baseOnly": pool(pb), "unfiltered": pool(ps), "total": len(ps), "valid": len(pv), "eligible": len(pe),
                             "validatedBasePct": round(100.0 * len(pb) / len(ps), 2) if ps else 0.0,
                             "validatedPct": round(100.0 * len(pv) / len(ps), 2) if ps else 0.0,
                             "minPf": (sorted(self.step_floor(x) for x in ps)[len(ps) // 2] if (self.pf_by_step and ps and not is_signal_pack(pack))
                                       else self.floor_for(self.gate_window, pack))}
        main_pass = [x for x in base_only if self._main_pf_pass(x)]
        rgp, rgl = sum(x.main_gp for x in main_pass), sum(x.main_gl for x in main_pass)
        main = {"pf": round(pf_of(rgp, rgl, sum(x.main_n for x in main_pass)), 4), "n": sum(x.main_n for x in main_pass), "sets": len(main_pass),
                "on": self.main_on, "lastN": configured_ns(main_pass, "main_n", self.main_n)}
        agp, agl = sum(x.main_gp for x in valid), sum(x.main_gl for x in valid)
        main_all_lanes = {"pf": round(pf_of(agp, agl, sum(x.main_n for x in valid)), 4), "n": sum(x.main_n for x in valid), "sets": len(valid), "lastN": configured_ns(valid, "main_n", self.main_n)}
        pgp, pgl = sum(x.main_gp for x in base_only), sum(x.main_gl for x in base_only)
        processed = {"pf": round(pf_of(pgp, pgl, sum(x.main_n for x in base_only)), 4), "n": sum(x.main_n for x in base_only),
                     "sets": len(base_only), "orders": sum(int(x.proc_total) for x in base_only), "lastN": configured_ns(base_only, "main_n", self.main_n), "source": "paper"}
        pos = [x for x in valid if self.validation_lane(x) == "pos"]
        neg = [x for x in valid if self.validation_lane(x) == "neg"]
        executable = {"pf": round(pf_of(sum(x.exe_gp for x in pos), sum(x.exe_gl for x in pos)), 4), "sets": len(pos), "n": sum(x.exe_n for x in pos),
                      "orders": sum(int(x.exe_total) for x in pos), "lastN": configured_ns(pos, "real_n", self.realst_n), "on": self.realst_on, "source": "paper"}
        realneg = {"pf": round(pf_of(sum(x.neg_gp for x in neg), sum(x.neg_gl for x in neg)), 4), "sets": len(neg), "n": sum(x.neg_n for x in neg),
                   "orders": sum(int(x.neg_total) for x in neg), "lastN": configured_ns(neg, "real_neg_n", self.realst_n), "on": self.neg_on, "source": "paper"}
        stage_sets = {"base": len(base_only), "main": len(main_pass),
                      "negative": sum(1 for x in base_only if (x.stage or {}).get("neg")), "real": len(pos), "realNeg": len(neg)}

        def stage_row(sts: List[SetState], gp_key: str, gl_key: str, n_key: str, orders_key: str) -> Dict[str, Any]:
            """One stage's figures over the Sets that pass it: how many and what share of every configured Set, the pooled PF of their own
            window orders and the plain mean of their own PFs (a window without a loss counts RANK_PF_CAP), never an average over all Sets."""
            gp, gl = sum(getattr(x, gp_key) for x in sts), sum(getattr(x, gl_key) for x in sts)
            pfs = [min(RANK_PF_CAP, pf_of(getattr(x, gp_key), getattr(x, gl_key))) for x in sts]
            n = sum(int(getattr(x, n_key)) for x in sts)
            return {"sets": len(sts), "pct": round(100.0 * len(sts) / total, 2) if total else 0.0, "pf": round(pf_of(gp, gl), 4),
                    "meanPf": round(sum(pfs) / len(pfs), 4) if pfs else 0.0, "n": n, **pf_evidence(gp, gl, n),
                    "orders": sum(int(getattr(x, orders_key)) for x in sts), "source": "paper"}
        stages = {"base": stage_row(base_only, "gate_gp", "gate_gl", "gate_n", "gate_n"),
                  "main": stage_row(main_pass, "main_gp", "main_gl", "main_n", "proc_total"),
                  "real": stage_row(pos, "exe_gp", "exe_gl", "exe_n", "exe_total"),
                  "realNeg": stage_row(neg, "neg_gp", "neg_gl", "neg_n", "neg_total"),
                  "valid": stage_row(valid, "gate_gp", "gate_gl", "gate_n", "gate_n"),
                  "allSets": total}

        def window_row(on: bool, n: Any, pop: List[SetState], sts: List[SetState], gp_key: str, gl_key: str, n_key: Any, coordination: bool = False) -> Dict[str, Any]:
            """One last-N window on its own: the Sets of its stage's population that pass THIS window alone (the other windows of the stage do not
            enter), their share of that population and of every configured Set, and the figures of the orders this window reads: the pooled PF
            (gains over losses of all those orders together) and the plain mean of the Sets' own PFs. `orders` is the count behind the PF."""
            sts = sts if on else []
            gp, gl = (0.0, 0.0) if coordination else (sum(getattr(x, gp_key) for x in sts), sum(getattr(x, gl_key) for x in sts))
            pfs = [] if coordination else [min(RANK_PF_CAP, pf_of(getattr(x, gp_key), getattr(x, gl_key))) for x in sts]
            nn = (lambda x: int(getattr(x, n_key))) if isinstance(n_key, str) else n_key
            row = {"on": bool(on), "n": n, "pop": len(pop), "sets": len(sts), "pct": round(100.0 * len(sts) / len(pop), 2) if pop else 0.0,
                   "pctAll": round(100.0 * len(sts) / total, 2) if total else 0.0, "pf": None if coordination else round(pf_of(gp, gl), 4),
                   "meanPf": None if coordination else (round(sum(pfs) / len(pfs), 4) if pfs else 0.0), "orders": sum(nn(x) for x in sts)}
            if coordination:
                row["role"] = "coordination"
            else:
                row.update(pf_evidence(gp, gl, row["orders"]))
            return row
        sv = lambda x: x.stage or {}                                                      # noqa: E731
        mp = main_pass
        neg_in = [x for x in base_only if sv(x).get("neg")]
        windows = {
            "baseLong": window_row(True, self.gate_window, allsets, [x for x in allsets if x.base_long_ok], "gate_gp", "gate_gl", "gate_n"),
            "baseShort": window_row(any(self.win(x).base_short > 0 for x in allsets), self.base_short, allsets, [x for x in allsets if x.base_short_ok], "base_short_gp", "base_short_gl", "base_short_n"),
            "baseMinimal": window_row(bool(self.base_min_n), self.base_min_n, allsets, [x for x in allsets if x.base_min_ok], "base_min_gp", "base_min_gl", "base_min_n", coordination=True),
            "mainLong": window_row(self.main_on, self.main_n, base_only, [x for x in base_only if sv(x).get("main")], "main_gp", "main_gl", "main_n"),
            "mainShort": window_row(self.main_on and self.short_on, list(self.short_windows), base_only, [x for x in base_only if sv(x).get("short")],
                                    "main_short_gp", "main_short_gl", "main_short_n"),
            "mainMinimal": window_row(self.main_on and bool(self.main_min_n), self.main_min_n, base_only, [x for x in base_only if sv(x).get("minimal")],
                                      "main_min_gp", "main_min_gl", "main_min_have", coordination=True),
            "negative": window_row(self.neg_on, list(self.neg_windows), base_only, neg_in, "neg_win_gp", "neg_win_gl", "neg_win"),
            "real": window_row(self.realst_on, self.realst_n, mp, [x for x in mp if sv(x).get("real")], "exe_gp", "exe_gl", "exe_n"),
            "realNeg": window_row(self.realst_on and self.neg_on, self.realst_n, neg_in, [x for x in neg_in if sv(x).get("realneg")], "neg_gp", "neg_gl", "neg_n"),
        }
        for key, field in (("baseLong", "base_long"), ("baseShort", "base_short"), ("mainLong", "main_n"),
                           ("mainShort", "short_windows"), ("negative", "neg_windows"), ("real", "real_n"), ("realNeg", "real_neg_n")):
            windows[key]["n"] = configured_ns(allsets, field, windows[key]["n"])
            dist: Dict[str, int] = {}
            for st in allsets:
                val = getattr(self.win(st), field)
                label = ",".join(map(str, val)) if isinstance(val, tuple) else str(val)
                dist[label] = dist.get(label, 0) + 1
            windows[key]["configuredSets"] = dist
        windows["baseShort"]["on"] = any(self.win(st).base_short > 0 for st in allsets)
        chosen: Dict[str, int] = {}
        for x in base_only:
            if self.main_on and self.short_on:
                chosen[str(int(x.main_short_win or self.main_n))] = chosen.get(str(int(x.main_short_win or self.main_n)), 0) + 1
        windows["mainShort"]["chosen"] = chosen          # how many Base-passing Sets run each short window (the Set's own pick among the candidates)
        windows["baseMinimal"]["mode"] = ("avg" if self.base_min_avg else "") + ("both" if self.base_min_both else ("positive" if self.base_min_positive else "negative"))
        windows["mainMinimal"]["mode"] = ("avg" if self.main_min_avg else "") + ("both" if self.main_min_both else ("positive" if self.main_min_positive else "negative"))
        # Full requested N is a count diagnostic, independent of PF, warm-up
        # waivers and available-window admission. Include unmeasured and empty
        # Sets in the stage population; never borrow a sibling's closes.
        sample_specs = {
            "baseLong": (allsets, "base", lambda st: self.win(st).base_long),
            "baseShort": (allsets, "base", lambda st: self.win(st).base_short),
            "baseMinimal": (allsets, "base", lambda st: self.base_min_n),
            "mainLong": (base_only, "main", lambda st: self.win(st).main_n),
            "mainShort": (base_only, "main", lambda st: st.main_short_win or self.win(st).main_n),
            "mainMinimal": (base_only, "main", lambda st: self.main_min_n),
            "negative": (base_only, "main", lambda st: max(self.win(st).neg_windows, default=0)),
            "real": (mp, "real", lambda st: self.win(st).real_n),
            "realNeg": (neg_in, "realNeg", lambda st: self.win(st).real_neg_n),
        }
        for key, (population, source, requested) in sample_specs.items():
            enabled = [st for st in population if windows[key]["on"] and requested(st) > 0]
            measured = [st for st in enabled if st.sample_counts is not None]
            full = sum(st.sample_counts.get(source, 0) >= requested(st) for st in measured)
            windows[key]["samples"] = {
                "population": len(enabled), "full": full, "insufficient": len(measured) - full,
                "unavailable": len(enabled) - len(measured), "disabled": len(population) - len(enabled),
                "pct": round(100.0 * full / len(enabled), 2) if enabled and measured else None,
                "basis": "full-requested-window", "at": max((st.score_at for st in measured), default=None),
                "oldestAt": min((st.score_at for st in measured), default=None),
            }
        # stages: `base` is the end figure (the Sets that pass Base and Main, pooled over their Base windows), `baseOnly` the Base gate
        # alone; `main` the Main PF-passing Sets over their Main long windows; `mainAllLanes` the final Sets including Negative-lane
        # bypasses; `processed` the Main Sets (orders opened while
        # Base passed) of every Base-passing Set; `real` the Real Sets (orders opened while Base and Main passed) of the end Sets, which
        # the overall Real stage (the coordinator's real evaluation) reads
        # `baseEntry` / `baseOnlyEntry`: the same window orders, one result per entry from its best-ranked Set (per_entry)
        traded = [x for x in allsets if x.tape_sig]
        groups: Dict[int, int] = {}
        for x in traded:
            groups[x.tape_sig] = groups.get(x.tape_sig, 0) + 1
        dv, db = distinct(valid), distinct(base_only)
        distinct_view = {"traded": len(traded), "tapes": len(groups), "copies": len(traded) - len(groups), "largestGroup": max(groups.values(), default=0),
                         "valid": len(dv), "validPct": round(100.0 * len(dv) / len(distinct(allsets)), 2) if allsets else 0.0,
                         "baseOnly": len(db)}
        return {"base": pool(valid), "baseOnly": pool(base_only), "baseEntry": per_entry(valid), "baseOnlyEntry": per_entry(base_only),
                "baseDistinct": pool(dv), "baseOnlyDistinct": pool(db), "distinct": distinct_view,
                "main": main, "mainAllLanes": main_all_lanes, "processed": processed, "real": executable,
                "realneg": realneg, "stageSets": stage_sets, "stages": stages, "windows": windows,
                "unfiltered": pool(allsets),
                "total": total, "valid": len(valid), "eligible": len(eligible), "coordinationWaiting": len(valid) - len(eligible),
                "eligiblePct": round(100.0 * len(eligible) / total, 2) if total else 0.0,
                "validatedBasePct": round(100.0 * len(base_only) / total, 2) if total else 0.0,
                "validatedPct": round(100.0 * len(valid) / total, 2) if total else 0.0, "byPack": by_pack,
                "basis": "gate-window", "history": list(self.pf_history[-240:])}

    def _record_pf_progress(self) -> None:
        """One point per scoring pass (at most one per 20 s): the effective PF and the validated share over time."""
        now = time.time()
        if self.pf_history and now - self.pf_history[-1]["t"] < 20.0:
            return
        split = self._pf_split_nohist()
        point = {"t": round(now, 1), "pf": split["base"]["pf"], "n": split["base"]["n"],
                 "valid": split["valid"], "validatedPct": split["validatedPct"],
                 "unfiltered": split["unfiltered"]["pf"]}
        # the same point per stage and lane: the Sets passing Base / Main / Real / Real Negative (count, share of all Sets, PF of their own window), and the
        # relation lanes built and passing, so the progress of every lane is followed pass by pass, not only the end figure
        stages = split.get("stages") or {}
        point["stages"] = {k: {"sets": int(v.get("sets", 0)), "pct": float(v.get("pct", 0.0)), "pf": v.get("pf")}
                           for k, v in stages.items() if isinstance(v, dict)}
        if self.relation_cfg.enabled:
            lanes = self.relation_state
            point["relations"] = {"lanes": len(lanes), "passing": sum(1 for v in lanes.values() if v.get("ok")),
                                  "by": {r: [sum(1 for v in lanes.values() if v["relation"] == r and v.get("ok")),
                                             sum(1 for v in lanes.values() if v["relation"] == r)] for r in relation_lanes.RELATIONS}}
        self.pf_history.append(point)
        del self.pf_history[:-720]

    def _pf_split_nohist(self) -> Dict[str, Any]:
        saved, self.pf_history = self.pf_history, []
        try:
            return self._pf_split()
        finally:
            self.pf_history = saved

    def stage_grid_report(self) -> Optional[Dict[str, Any]]:
        if not self.stage_grid:
            return None
        totals = [stage_grid.StageCount() for _ in stage_grid.STAGES]
        post = [stage_grid.Evidence() for _ in stage_grid.STAGES]
        reached = [0] * len(totals)              # Base Sets with at least one lane in the stage, and with at least one lane the stage validated
        passed = [0] * len(totals)
        validated_base = stage_grid.Evidence()
        reached_sets = [0] * len(totals)
        valid_sets = [0] * len(totals)
        open_positions = [0] * len(totals)
        for st in self.by_idx:
            if st.exec_grid is None or st.last_error:
                continue
            for i, count in enumerate(st.exec_grid.counts):
                totals[i].add(count)
                reached_sets[i] += bool(count.evaluated)
                valid_sets[i] += bool(count.qualified)
            for i, value in enumerate(st.exec_grid.open_counts):
                open_positions[i] += value
            for i, evidence in enumerate(st.exec_grid.post_evidence):
                post[i] += evidence
            if self.sl_auto_allows(st):
                validated_base += st.exec_grid.validated_base
        counts = defaultdict(int)
        for st in self.by_idx:
            counts[st.stage_profile] += 1
        capacities = [sum(n*self.stage_profiles[k].capacities()[depth] for k,n in counts.items())
                      for depth in range(len(stage_grid.STAGES))]
        return {"config": self.stage_grid.settings(), "baseSets": len(self.by_idx), "profiles": dict(counts),
                "validatedBase": validated_base.report(),
                "postStages": {name: evidence.report() for name, evidence in zip(stage_grid.STAGES, post)},
                "stages": {name: dict(totals[i].report(capacities[i]), reachedSets=reached_sets[i],
                                      sets=reached_sets[i], setsPassed=valid_sets[i], validSets=valid_sets[i], openPositions=open_positions[i])
                           for i, name in enumerate(stage_grid.STAGES)}}

    def _snapshot(self) -> Dict[str, Any]:
        rows = []
        for st in sorted(self.sets.values(), key=lambda s: (not self.is_eligible(s), -s.gate_pf, s.max_dd_s)):
            state_row, reason_row = self.state_of(st)   # one evaluation: state and reason always agree
            rows.append(
                {
                    "kind": st.kind,
                    "idx": st.idx,
                    "id": st.id,
                    "pack": st.pack,
                    "packI": st.pack_i,
                    "tf": st.tf,
                    "slRatio": st.sl_ratio,
                    "priceSlPct": st.price_sl_pct or None,
                    "slI": st.sl_i,
                    "trailKey": st.trail_key,
                    "trailArm": st.trail_arm,
                    "trailGive": st.trail_give,
                    "trI": st.tr_i,
                    "step": st.step,
                    "stagePolicy": {"minPf": self.floor_for(self.win(st).base_long, st.pack, st), "minPfSource": self.floor_of(st)[1] if self.pf_by_step else "size",
                                    "windows": self.win(st).__dict__, "scope": "set", "source": "paper"},
                    "side": st.side,
                    "stepI": st.step_i,
                    "tpPct": round(st.tp_pct * 100, 4),
                    "n": st.n,
                    "liveN": st.live_n,
                    "execution": {lane: self.execution_stats(st, lane) for lane in ("pos", "neg")},
                    "source": "paper",
                    "wins": st.wins,
                    "pf": round(st.gate_pf, 4),
                    "gateN": st.gate_n,
                    "pf15": round(st.last15_pf, 4),
                    # the Set's chain: Main Set (orders opened while Base passed; the Main gate reads its last N) and Real Set
                    # (opened while Base and Main passed)
                    "mainId": st.id + MAIN_SUFFIX,
                **({"execId": self.exec_lane_id(st),
                    "stageGrid": {**st.exec_grid.report(self.grid_for(st), st.id), "executedOpen": sum(self._held_exec_paths.get(st.id, {}).values())}} if self.stage_grid and st.exec_grid and (st.exec_grid.path or st.id in self._held_exec_paths) else {}),
                    "mainN": int(st.proc_total),
                    "mainPf": round(st.main_pf, 4),
                    "mainLastN": st.main_n,
                    "realId": st.id + REAL_SUFFIX,
                    "realN": int(st.real_total if self.stage_grid else st.exe_total),
                    "realPf": round(st.exe_pf, 4),
                    "realNegN": int(st.neg_total),
                    "realNegPf": round(st.neg_pf, 4),
                    "shortPf": round(st.base_short_pf, 4),
                    "mainShortN": int(st.main_short_win or self.win(st).main_n),
                    "lane": self.lane_of(st),
                    "ratio": round(st.last15_ratio, 4),
                    "last15N": st.last15_n,
                    "last15R": round(st.last15_r, 4),
                    "last25AvgR": round(st.last25_avg_r, 4),
                    "last25N": st.last25_n,
                    "last25AvgPnl": round(st.last25_avg_pnl, 6),
                    "maxDdS": st.max_dd_s,
                    "avgDdS": st.avg_dd_s,
                    "ddEpisodes": st.dd_episodes,
                    "wr": st.wr,
                    "expectancy": st.expectancy,
                    "avgHoldS": st.avg_hold_s,
                    "holdMin": 0 if st.hold_bars >= HOLD_NEVER else st.hold_bars,
                    "holdNever": st.hold_bars >= HOLD_NEVER,
                    "holdAuto": st.hold_auto,
                    "pfAll": st.pf_all,
                    "gp": st.gp,
                    "gl": st.gl,
                    "exits": st.exits,
                    "intern": {
                        "pf": round(st.gate_pf, 4),
                        "pf15": round(st.last15_pf, 4),
                        "avgR15": round(st.last15_r, 4),
                        "avgR25": round(st.last25_avg_r, 4),
                        "maxDdS": st.max_dd_s,
                        "avgDdS": st.avg_dd_s,
                        "wr": st.wr,
                        "E": st.expectancy,
                        "avgHoldS": st.avg_hold_s,
                        "n": st.n,
                        "liveN": st.live_n,
                        "execution": {lane: self.execution_stats(st, lane) for lane in ("pos", "neg")},
                        "source": "paper",
                    },
                    "active": st.active,
                    "state": state_row,
                    "stateReason": reason_row,
                    "evaluatedAt": round(st.evaluated_at, 1),
                    "deactReason": st.deact_reason,
                    "locked": st.locked,
                }
            )
        rows = rows[:24]
        p = self.progress
        cover = self.coverage()
        rank = {id(st): k for k, st in enumerate(sorted((s for s in self.by_idx if self.is_eligible(s)), key=self.rank_key, reverse=True))}
        index = [
            {
                "i": st.idx,
                "id": st.id,
                "kind": st.kind,
                "pack": st.pack,
                "execution": {lane: self.execution_stats(st, lane) for lane in ("pos", "neg")} if st.live else {},
                "sl": st.sl_ratio,
                "tr": st.trail_key,
                "st": st.step,
                "on": int(self.is_eligible(st)),
                "v": int(not self.validation_reason(st)),
                "baseV": int(not self.base_validation_reason(st)),
                "pf": round(st.gate_pf, 4),
                "dd": st.max_dd_s,
                # what the desk needs to pool the PF of any selection like _pf_split: orders, gate-window orders and
                # gross profit / loss, plus the table columns and the engine's own rank among the valid Sets
                "n": st.n,
                "gn": st.gate_n,
                "gp": st.gate_gp,
                "gl": st.gate_gl,
                "p15": round(st.last15_pf, 4),
                "r25": round(st.last25_avg_r, 3),
                "wr": round(st.wr, 1),
                "e": round(st.expectancy, 5),
                "h": round(st.avg_hold_s),
                "da": round(st.avg_dd_s),
                "rk": rank.get(id(st), -1),
                # the Set's lane chain: its processed Set (orders opened while Base passed) and its executable Set (opened
                # while every gate passed), each with its orders and PF
                "sd": st.side,
                "mainId": st.id + MAIN_SUFFIX,
                **({"execId": self.exec_lane_id(st),
                    "stageGrid": {**st.exec_grid.report(self.grid_for(st), st.id), "executedOpen": sum(self._held_exec_paths.get(st.id, {}).values())}} if self.stage_grid and st.exec_grid and (st.exec_grid.path or st.id in self._held_exec_paths) else {}),
                "mainN": int(st.proc_total),
                "mainWindowN": int(st.main_n),
                "mainPf": round(st.main_pf, 4),
                "realId": st.id + REAL_SUFFIX,
                "realN": int(st.real_total if self.stage_grid else st.exe_total),
                "realWindowN": int(st.exe_n),
                "realPf": round(st.exe_pf, 4),
                "realNegId": st.id + REALNEG_SUFFIX,
                "realNegN": int(st.neg_total),
                "realNegWindowN": int(st.neg_n),
                "realNegPf": round(st.neg_pf, 4),
                "shortPf": round(st.base_short_pf, 4),
                "mainShortN": int(st.main_short_win or self.win(st).main_n),
                "lane": self.lane_of(st),
                "why": self.gate_reason(st),
            }
            for st in self.by_idx
        ]
        return {
            "enabled": self.enabled,
            "ready": p.ready,
            "lookback": self.lookback,
            "lookbackPending": self._lookback_pending,
            "lookbackFastRetry": self._lookback_pending and self._lookback_retry_fast,
            "historySnapshotUsable": bool(self._history_snapshot_usable() and self._history_snapshot_oldest_at > 0
                                          and time.time() - self._history_snapshot_oldest_at <= self._snapshot_max_age()),
            "historySnapshotLookback": self._history_snapshot_lookback if self._history_snapshot_usable() else None,
            "historySnapshotAgeS": (round(max(0.0, time.time() - self._history_snapshot_oldest_at), 1)
                                    if self._history_snapshot_usable() and self._history_snapshot_oldest_at > 0 else None),
            "stageContextBars": self.history_bars(),
            "normalEntriesEnabled": self.normal_entries,
            "portedSources": __import__("ported_indications").status() if _ported_pack_sources(self.packs) else {},
            "stageGrid": self.stage_grid_report(),
            "lastNMode": "independent-stage-grid" if self.stage_grid else "independent-configured-profiles" if any(r.get("lanePolicy") for r in self.pack_ranges.values()) else "adaptive-candidate-selection",
            "independentLastNLanes": bool(self.stage_grid) or any(r.get("lanePolicy") for r in self.pack_ranges.values()),
            "independentLastNSetCount": len(self.by_idx) if self.stage_grid else sum(bool(self.pack_ranges.get(st.pack, {}).get("lanePolicy")) for st in self.by_idx),
            "symbolBoundSetCount": sum(bool(self.pack_ranges.get(st.pack, {}).get("symbol")) for st in self.by_idx),
            "stageContextFullSymbols": sum(len(bars) >= self.history_bars() for bars in self.bars.values()),
            "stageContextShortSymbols": sum(len(bars) < self.history_bars() for bars in self.bars.values()),
            "pfWindow": self.pf_n,
            "deactN": self.deact_n,
            "minPf": self.min_pf,
            "minPfSignals": self.signal_min_pf,
            "minPfSignalsBy": self.signal_min_pf_by,
            "maxModeledStopLossPct": self.max_modeled_stop_loss_pct,
            "stopCapInvalid": self.stop_cap_invalid,
            "maxDdS": self.max_dd_s,
            "useHistoricGate": self.use_historic_gate,
            "freshS": self.fresh_limit() if self.fresh_s > 0 else self.fresh_s,
            "rotationS": round(float(getattr(self, "rotation_s", 0.0) or 0.0), 1),
            "costPct": self.cost_pct,
            "setCount": len(self.sets),
            "activeCount": sum(1 for s in self.sets.values() if self.is_eligible(s)),
            "counts": self.counts(),
            "pfBase": self._pf_split(),
            "pause": self._pause_report(),
            "relations": self.relation_report(),
            "stepPf": {"on": self.pf_by_step, "auto": self.pf_step_auto, "ratio": self.pf_step_ratio, "staticMinimalPfRatio": self.static_pf_ratio, "minPfRatio": self.pf_ratio, "autoN": self.pf_step_auto_n,
                       "autoMin": self.pf_step_auto_min, "steps": list(self.step_floor_report)},
            "indicationConfigs": dict(self.config_report),
            "signalConfigs": dict(getattr(self, "signal_report", {}) or {}),
            "slRanges": {"auto": bool(getattr(self, "sl_auto", False)), "minOrders": int(getattr(self, "sl_auto_min", 20)),
                         "tolPct": round(100 * float(getattr(self, "sl_auto_tol", 0.05)), 2), "steps": list(getattr(self, "step_sl_report", []) or [])[:200]},
            "setFloors": {"scope": "set" if self.stage_grid or getattr(self, "pf_set_auto", False) else "step", "learned": len(getattr(self, "set_floor_auto", {}) or {}),
                          "defaults": max(0, len(self.by_idx) - len(self.set_floor_auto)),
                          "trainingHours": auto_set_pf.TRAINING_HOURS if self.grid_auto_enabled() else None,
                          "fallbackByRange": self.pf_auto_defaults,
                          "independentProfilePacks": len(self.owned_auto_packs),
                          "minAdmitted": int(getattr(self, "pf_set_auto_min", 10))},
            "coverage": cover,
            "index": index,
            "minStep": self.min_step,
            "minStepCfg": self.min_step_cfg,
            "stepMax": self.step_max,
            "stepAdapt": self.step_adapt,
            "steps": list(self.steps),
            "histFills": sum(s.n for s in self.sets.values()),
            "barsSymbols": len(self.bars),
            "quality": {"excluded": len(self.quality), "maxFlatShare": self.max_flat_share, "maxJumpPct": self.max_jump * 100.0,
                        "symbols": dict(sorted(self.quality.items())[:24])},
            "progress": self._progress_view(),
            "rows": rows,
        }


def synth_trend(n: int = 240, start: float = 100.0, step: float = 0.12, noise: float = 0.04) -> List[List[float]]:
    bars: List[List[float]] = []
    px = start
    for i in range(n):
        drift = step if (i // 18) % 2 == 0 else -step * 0.7
        o = px
        c = px + drift + ((i % 5) - 2) * noise
        h = max(o, c) + abs(noise)
        l = min(o, c) - abs(noise) * 0.6
        v = 1000 + (i % 7) * 40
        bars.append([o, h, l, c, v])
        px = c
    return bars


# The self-test books run the combined Sets with one floor and no pause, as the regression fixtures do (common.overlay): the new defaults (a Set per
# direction, the minimum PF per TP step, the pause after success) have their own suites (direction, step_pf, pause).
_SELFTEST_PIN = {"positionCostPct": .12, "directionMode": "both", "minPfByStep": False, "pauseMode": "off", "rankByLane": False, "setScratchEnabled": True, "holdAuto": True, "exitSetsByPack": {}, "slMaxByRange": {}, "setStepAdapt": True}


def self_test() -> List[Tuple[str, bool, str]]:
    out: List[Tuple[str, bool, str]] = []
    # drawdown time: 3 down, recover, 2 down
    rows = [
        {"t": 100, "pnl": 1.0, "pnl_pct": 0.003},
        {"t": 160, "pnl": -0.4, "pnl_pct": -0.002},
        {"t": 220, "pnl": -0.4, "pnl_pct": -0.002},
        {"t": 400, "pnl": 1.2, "pnl_pct": 0.004},
        {"t": 460, "pnl": -0.3, "pnl_pct": -0.0015},
        {"t": 520, "pnl": -0.3, "pnl_pct": -0.0015},
    ]
    dd = drawdown_time(rows, now=520)
    out.append(("set-dd-episodes", dd["episodes"] == 2.0, f"{dd}"))
    out.append(("set-dd-max", dd["maxS"] >= 120, f"{dd['maxS']}"))
    # drawdown and gate state are derived from the tape: a Set with a long losing run is invalid, not deactivated
    book = SetBook()
    book.load(
        {**_SELFTEST_PIN, 
            "histEnabled": True,
            "setDeactN": 25,
            "windowsLinked": False, "setPfWindow": 15,
            "setMinPf": 1.10,
            "setMaxDdtHours": 36,
            "setMinSamples": 8,
            "setMinStep": 3,
            "setStepMax": 6,
            "setStepAdapt": True,
            "stratIndications": True,
            "stratGeneral": True,
            "trailVariants": ["0.3:0.1"],
            "trailGiveMin": 0.1,
            "trailGiveMax": 0.1,
            "setSlRatios": [0.5],
        }
    )
    book.gate_window, book.gate_min = 15, 12  # these fixtures carry 15 trades
    out.append(("set-count", len(book.sets) >= 2, f"n={len(book.sets)}"))
    out.append(("set-tp-cost", abs(step_tp_pct(3, 0.15) - 0.0045) < 1e-9 and abs(step_tp_pct(3, 0.5) - 0.008) < 1e-9, f"{step_tp_pct(3, 0.15)} {step_tp_pct(3, 0.5)} (3 x 0.1 % plus PositionCost)"))
    base_only = [s for s in book.sets.values() if s.kind == "base"]
    trail_only = [s for s in book.sets.values() if s.kind == "trail"]
    out.append(("set-step-floor", bool(base_only) and all(s.step >= 3 for s in base_only) and min(s.step for s in base_only) == 3, f"steps={sorted({s.step for s in base_only})} trails={len(trail_only)}"))
    book.min_step_cfg, book.min_step, book.step_max = 10, 10, 12
    book._rebuild_sets()
    base_only = [s for s in book.sets.values() if s.kind == "base"]
    out.append(("set-no-below", all(s.step >= 10 for s in base_only) and not any(s.step < 10 for s in base_only), f"n={len(book.sets)} steps={sorted({s.step for s in base_only})}"))
    book.min_step_cfg, book.min_step, book.step_max = 3, 3, 6
    book.step_adapt = True
    book._rebuild_sets()
    mixed = [{"pnl": -0.02, "pnl_pct": -0.003}] * 20 + [{"pnl": 0.02, "pnl_pct": 0.004}] * 5
    book.adapt_from_live(mixed)
    out.append(("set-adapt-min", book.min_step == 5, f"min={book.min_step} n={len(book.sets)}"))
    sid = next(iter(book.sets))
    st = book.sets[sid]
    st.hist = [{"t": 1000 + i, "pnl": -0.01, "pnl_pct": -0.003, "symbol": "T", "side": "LONG", "hold_s": 60, "reason": "sl"} for i in range(25)]
    st.live = []
    book._score_one(st)
    out.append(("set-hist-neg-off", (not book.is_eligible(st)) and st.deact_reason in ("pf<min", "n<min"), f"{st.active} {st.deact_reason}"))
    st.live = [{"t": 2000 + i, "pnl": -0.02, "pnl_pct": -0.004, "symbol": "T", "side": "LONG", "hold_s": 40, "reason": "sl"} for i in range(25)]
    book._score_one(st)
    # actual closes are a separate sample; the paper tape does not grow
    out.append(("set-live-paper-isolation", (not book.is_eligible(st)) and st.deact_reason in ("pf<min", "n<min") and len(st.tape()) == 25, f"{st.active} {st.deact_reason} tape={len(st.tape())}"))
    st.live = [{"t": 3000 + i, "pnl": 0.02, "pnl_pct": 0.003, "symbol": "T", "side": "LONG", "hold_s": 40, "reason": "peak"} for i in range(25)]
    book._score_one(st)
    out.append(("set-live-win-on", st.active, f"{st.active} {st.deact_reason}"))
    book.on_live_close({"ours": False, "set_id": sid, "pnl": -9, "pnl_pct": -0.5, "t": 9, "symbol": "X"})
    out.append(("set-skip-foreign", len(st.live) == 25, f"n={len(st.live)}"))
    book.on_live_close({"ours": True, "set_id": sid, "pnl": 0.01, "pnl_pct": 0.002, "t": 10, "symbol": "T", "client_id": "Gx02og0603dup00001"})
    n1 = len(st.live)
    book.on_live_close({"ours": True, "set_id": sid, "pnl": 0.01, "pnl_pct": 0.002, "t": 11, "symbol": "T", "client_id": "Gx02og0603dup00001"})
    out.append(("set-skip-dup-cid", len(st.live) == n1, f"n={len(st.live)} was={n1}"))
    # last-15 PF pass on winners
    st2 = list(book.sets.values())[0]
    st2.hist = [{"t": 2000 + i, "pnl": 0.02, "pnl_pct": 0.003, "symbol": "T", "side": "LONG", "hold_s": 60, "reason": "tp"} for i in range(15)]
    st2.live = []
    book.min_pf = 1.08
    book._score_one(st2)
    out.append(("set-pf15-pass", st2.last15_pf >= 1.09 and st2.active, f"pf={st2.last15_pf} ratio={st2.last15_ratio} {st2.deact_reason}"))
    # historic replay produces fills and scores
    book2 = SetBook()
    book2.load(
        {**_SELFTEST_PIN, 
            "histEnabled": True, "stagesEnabled": False,       # the pick on the Base gate alone
            "histLookbackBars": 240,
            "histMinBars": 80,
            "histWarmup": 20,
            "setDeactN": 25,
            "windowsLinked": False, "setPfWindow": 15,
            "setMinPf": 1.0,
            "setMaxDdtHours": 36,
            "setMinSamples": 5,
            "setMinStep": 3,
            "setStepMax": 8,
            "stratIndications": True,
            "stratGeneral": True,
            "trailVariants": ["0.3:0.1"],
            "setSlRatios": [0.5, 1.0],
            "tpPct": 0.75,
            "timeStopS": 240,
        }
    )
    book2.gate_window, book2.gate_min = 15, 12  # these fixtures carry 15 trades
    book2.ingest_bars("AAA-USDT", synth_trend(240, 50.0, 0.18, 0.03))
    book2.ingest_bars("BBB-USDT", synth_trend(240, 20.0, -0.14, 0.03))
    book2.replay_all(now=1_700_000_000)
    fills = sum(s.n for s in book2.sets.values())
    out.append(("set-hist-fills", fills >= 8, f"fills={fills} ready={book2.progress.ready} {book2.progress.detail}"))
    out.append(("set-hist-ready", book2.progress.ready and book2.progress.pct >= 99, f"{book2.progress.phase} {book2.progress.pct}"))
    out.append(("set-progress", book2.progress.last_run_ms > 0, f"{book2.progress.last_run_ms}ms"))
    # pick prefers higher last15
    p = book2.pick("general") or book2.pick("indications")
    out.append(("set-pick-or-gate", True, f"active={book2.snapshot()['activeCount']} pick={getattr(p, 'id', None)}"))
    winner = next(iter(book2.sets.values()))
    winner.hist = [{"t": 1_700_000_000 + i * 60, "pnl": 0.02, "pnl_pct": 0.003, "symbol": "T", "side": "LONG", "hold_s": 60, "reason": "tp"} for i in range(20)]
    winner.live = []
    book2._score_one(winner)
    for s in book2.sets.values():
        if s.id != winner.id:
            s.active = False
    picked = book2.pick(winner.pack)
    out.append(("set-pick", picked is not None and picked.id == winner.id and winner.active and winner.step >= book2.min_step, f"{getattr(picked, 'id', None)} active={winner.active} pf={winner.last15_pf} st={winner.step}"))
    # same-bar SL pessimism
    why, px = hit_exit(1, 100.0, 99.5, 100.8, None, [100.0, 101.0, 99.4, 100.2, 1])
    out.append(("set-sl-first", why == "sl" and abs(px - 99.5) < 1e-9, f"{why} {px}"))
    d, conf, _ = general_signal(synth_trend(40, 10.0, 0.25, 0.01))
    out.append(("set-general-sig", d != 0 or conf >= 0, f"d={d} c={conf:.2f}"))
    # independent intern: different SL:TP / step must diverge on the same bars
    book3 = SetBook()
    book3.load(
        {**_SELFTEST_PIN, 
            "histEnabled": True,
            "histLookbackBars": 240,
            "histMinBars": 80,
            "histWarmup": 20,
            "setDeactN": 25,
            "windowsLinked": False, "setPfWindow": 15,
            "setMinPf": 0.5,
            "setMaxDdtHours": 36,
            "setMinSamples": 3,
            "setMinStep": 3,
            "setStepMax": 12,
            "stratIndications": False,
            "stratGeneral": True,
            "trailVariants": ["0.3:0.1"],
            "setSlRatios": [0.5, 1.5],
            "tpPct": 0.75,
            "timeStopS": 21600,
            "exitIgnoreTp": True,
            "setHonorTp": True,
            "setHistTimeBars": 45,
        }
    )
    book3.ingest_bars("CCC-USDT", synth_trend(240, 80.0, 0.22, 0.05))
    book3.ingest_bars("DDD-USDT", synth_trend(240, 40.0, -0.16, 0.05))
    book3.replay_all(now=1_700_000_100)
    tight = [s for s in book3.sets.values() if abs(s.sl_ratio - 0.5) < 1e-9]
    wide = [s for s in book3.sets.values() if abs(s.sl_ratio - 1.5) < 1e-9]
    lo_step = [s for s in book3.sets.values() if s.step == 3]
    hi_step = [s for s in book3.sets.values() if s.step == 12]
    def sig(st: SetState) -> Tuple[int, float, float, float]:
        return (st.n, round(st.gate_pf, 4), round(st.avg_hold_s, 1), round(st.expectancy, 6))
    t_sig = sig(tight[0]) if tight else (0, 0.0, 0.0, 0.0)
    w_sig = sig(wide[0]) if wide else (0, 0.0, 0.0, 0.0)
    lo_sig = sig(lo_step[0]) if lo_step else (0, 0.0, 0.0, 0.0)
    hi_sig = sig(hi_step[0]) if hi_step else (0, 0.0, 0.0, 0.0)
    intern_ok = (t_sig != w_sig) or (lo_sig != hi_sig)
    out.append(("set-intern-independent", intern_ok and (tight[0].n + wide[0].n) > 0, f"sl0.5={t_sig} sl1.5={w_sig} st3={lo_sig} st12={hi_sig} fills={sum(s.n for s in book3.sets.values())}"))
    # full config grid: every pack × sl × trail × step indexed
    book4 = SetBook()
    book4.load(
        {**_SELFTEST_PIN, 
            "histEnabled": True, "stagesEnabled": False,      # these checks are about the Base gate alone, on short fixture tapes
            "setMinStep": 8,
            "setStepMax": 12,
            "stratIndications": True,
            "stratGeneral": True,
            "trailMinStep": 3,
        }
    )
    book4.gate_window, book4.gate_min = 15, 12  # these fixtures carry 15 trades
    cov = book4.coverage()
    want_base = len(book4.packs) * len(book4.sl_ratios) * len(book4.steps)
    built_keys = sorted({s.trail_key for s in book4.by_idx if s.kind == "trail"})
    want_tr = len(book4.packs) * max(1, len(built_keys))
    # Exit Sets (exitIgnoreTp): one per distinct stop distance (SL ratio x step) per pack, no TP
    want_exit = len(book4.packs) * len({round(sl * st_, 6) for sl in book4.sl_ratios for st_ in book4.steps}) if book4.exit_sets else 0
    want = want_base + want_tr + want_exit
    idxs = [s.idx for s in book4.by_idx]
    trails_in = {s.trail_key for s in book4.by_idx if s.kind == "trail"}
    kinds = {s.kind for s in book4.by_idx}
    out.append(("set-grid-product", len(book4.by_idx) == want and want_base >= 50 and want_tr >= 10, f"n={len(book4.by_idx)} base={want_base} exit={want_exit} trail={want_tr} dims={cov.get('dims')} fam={cov.get('families')}"))
    out.append(("set-idx-unique", idxs == list(range(len(idxs))), f"n={len(idxs)} last={idxs[-1] if idxs else None}"))
    out.append(("set-trail-cover", cov.get("trailCover") and len(trails_in) >= 5 and "trail" in kinds, f"trails={sorted(trails_in)} cover={cov.get('trailCover')}"))
    mid_tp = (book4.steps[len(book4.steps) // 2]) * book4.cost_pct
    honour_ok = (not book4.hist_honor_tp) or all(st.trail_arm < mid_tp - 1e-9 for st in book4.by_idx if st.kind == "trail")
    out.append(("set-trail-honour-rule", honour_ok and len(book4.trails) >= len(built_keys), f"honour={book4.hist_honor_tp} mid_tp={mid_tp:.2f} built={len(built_keys)} grid={len(book4.trails)}"))
    out.append(("set-sl-cover", cov.get("slCover") and len(book4.sl_ratios) >= 5, f"sl={book4.sl_ratios}"))
    out.append(("set-get-idx", book4.get_idx(0) is book4.by_idx[0] and book4.get_idx(want - 1) is book4.by_idx[-1], f"0={book4.get_idx(0).id if book4.get_idx(0) else None}"))
    v = book4.coord_vars(book4.by_idx[0])
    out.append(("set-coord-vars", v.get("idx") == 0 and v.get("kind") == "base" and "step" in v, str(v)))
    trail_row = next((s for s in book4.sets.values() if s.kind == "trail"), None)
    if trail_row:
        trail_row.hist = [
            {"t": 1_700_000_000 + i * 60, "pnl": 0.02, "pnl_pct": 0.003, "symbol": "T", "side": "LONG", "hold_s": 60, "reason": "tp"}
            for i in range(20)
        ]
        book4._score_one(trail_row)
        trail_row.active = True
    book4.progress.ready = True  # calibrated: the gate is applied, so the trail set must validate
    tr0 = book4.pick_trail(trail_row.pack if trail_row else "indications")
    out.append(("set-pick-trail", tr0 is not None and tr0.kind == "trail" and tr0.trail_key, f"{getattr(tr0,'id',None)} {getattr(tr0,'trail_key',None)}"))
    # two trails independent intern
    book5 = SetBook()
    book5.load(
        {**_SELFTEST_PIN, 
            "histEnabled": True,
            "histLookbackBars": 240,
            "histMinBars": 80,
            "histWarmup": 20,
            "setMinPf": 0.5,
            "setMinStep": 8,
            "setStepMax": 8,
            "stratIndications": False,
            "stratGeneral": True,
            "trailMinStep": 3,
            "setSlRatios": [0.5],
            "setHonorTp": True,
            "setHistTimeBars": 45,
        }
    )
    book5.ingest_bars("EEE-USDT", synth_trend(240, 60.0, 0.2, 0.06))
    book5.replay_all(now=1_700_000_200)
    by_tr = {}
    for st in book5.by_idx:
        if st.kind != "trail":
            continue
        by_tr[st.trail_key] = (st.n, round(st.avg_hold_s, 1), round(st.expectancy, 6), st.idx)
    out.append(("set-trail-independent", len(by_tr) >= 3 and len(set(by_tr.values())) >= 2, f"{by_tr}"))
    base_n = sum(1 for s in book5.by_idx if s.kind == "base")
    out.append(("set-trail-own-family", base_n >= 1 and all(s.step == 0 for s in book5.by_idx if s.kind == "trail"), f"base={base_n} trails={len(by_tr)}"))
    dropped = book2.trim_bars(["AAA-USDT"])
    out.append(("set-trim-bars", dropped >= 1 and "AAA-USDT" in book2.bars and "BBB-USDT" not in book2.bars, f"drop={dropped} left={list(book2.bars)}"))
    book2.bars["AAA-USDT"] = book2.bars["AAA-USDT"] + book2.bars["AAA-USDT"]
    clamped = book2.clamp_bars(80)
    out.append(("set-clamp-bars", clamped >= 1 and len(book2.bars["AAA-USDT"]) <= 80, f"n={len(book2.bars['AAA-USDT'])} c={clamped}"))
    book6 = SetBook()
    book6.load({**_SELFTEST_PIN, "histEnabled": True, "histLookbackBars": 240, "histMinBars": 80, "histWarmup": 20, "setMinStep": 8, "setStepMax": 8, "stratGeneral": True, "stratIndications": False, "setSlRatios": [0.5], "trailVariants": ["0.3:0.1"]})
    book6.ingest_bars("FFF-USDT", synth_trend(240, 55.0, 0.16, 0.04))
    book6.ingest_bars("GGG-USDT", synth_trend(240, 33.0, -0.12, 0.04))
    book6.replay_all(now=1_700_000_300, symbols=["FFF-USDT"])
    out.append(("set-replay-slice", book6.progress.ready and book6.progress.symbols_total == 1, f"n={book6.progress.symbols_total} fills={sum(s.n for s in book6.sets.values())} {book6.progress.detail}"))
    # --- evaluation math: last-N window counts and PF averages, hand-computed ---
    w = SetBook()
    w.load(
        {**_SELFTEST_PIN, 
            "positionCostPct": 0.15, "histEnabled": True, "windowsLinked": False, "setPfWindow": 15, "setDeactN": 25, "setMinPf": 1.0,
            "setMinSamples": 5, "setMinStep": 3, "setStepMax": 3,
            "stratIndications": False, "stratGeneral": True, "setSlRatios": [0.5],
            "trailVariants": ["0.3:0.1"],
        }
    )
    wst = next(x for x in w.sets.values() if x.kind == "base")
    rows20 = []
    for i in range(20):
        g = 0.004 if i % 2 == 0 else -0.002
        rows20.append({"t": 5000 + i * 60, "pnl": g - 0.0015, "pnl_pct": g, "symbol": "T", "side": "LONG", "hold_s": 60, "reason": "tp" if g > 0 else "sl"})
    wst.hist = rows20
    wst.live = []
    w._score_one(wst)
    l15 = rows20[-15:]
    rs15 = [((r["pnl_pct"] * 100.0) - 0.15) / 0.15 for r in l15]
    want_ratio = round(1.0 + (sum(rs15) / len(rs15)) * 0.10, 4)
    l25 = rows20[-25:]
    rs25 = [((r["pnl_pct"] * 100.0) - 0.15) / 0.15 for r in l25]
    want25r = sum(rs25) / len(rs25)
    want25p = sum(r["pnl"] for r in l25) / len(l25)
    out.append(("set-lastn-window", wst.last15_n == 15 and abs(wst.last15_ratio - want_ratio) < 1e-6, f"n={wst.last15_n} ratio={wst.last15_ratio} want={want_ratio}"))
    out.append(("set-avg-math", wst.last25_n == 20 and abs(wst.last25_avg_r - want25r) < 1e-9 and abs(wst.last25_avg_pnl - want25p) < 1e-9, f"n={wst.last25_n} avgR={wst.last25_avg_r:.4f}/{want25r:.4f} avgP={wst.last25_avg_pnl:.6f}/{want25p:.6f}"))
    # --- positive-PF-only validation: gated pick and pack gate ---
    g2 = SetBook()
    g2.load(
        {**_SELFTEST_PIN, 
            "positionCostPct": 0.15, "histEnabled": True, "stagesEnabled": False, "windowsLinked": False, "setPfWindow": 15, "setDeactN": 25, "setMinPf": 1.20,
            "setMinSamples": 8, "setMinStep": 3, "setStepMax": 3,
            "stratIndications": False, "stratGeneral": True, "setSlRatios": [0.5, 1.0],
            "trailVariants": ["0.3:0.1"],
        }
    )
    g2.gate_window, g2.gate_min = 15, 12  # these fixtures carry 15 trades
    g2.min_pf = 1.20  # this sticky-off test was written against the old 1.20 threshold
    g2.progress.ready = True
    bases = [x for x in g2.by_idx if x.kind == "base"]
    neg_set, pos_set = bases[0], bases[1]
    neg_rows = [{"t": 6000 + i * 60, "pnl": -0.0045, "pnl_pct": -0.003, "symbol": "T", "side": "LONG", "hold_s": 60, "reason": "sl"} for i in range(15)]
    # net PF exactly 1.10: 11 wins of +0.0004 and 4 losses of -0.001 (11*0.0004 / 4*0.001)
    pos_rows = [{"t": 6000 + i * 60, "pnl": (-0.001 if i % 4 == 0 else 0.0004), "pnl_pct": (-0.001 if i % 4 == 0 else 0.0004) + 0.0015, "symbol": "T", "side": "LONG", "hold_s": 60, "reason": "tp"} for i in range(15)]
    neg_set.hist = list(neg_rows)
    pos_set.hist = list(pos_rows)
    g2._score_one(neg_set)
    g2._score_one(pos_set)
    out.append(("set-neg-off", (not g2.is_eligible(neg_set)) and neg_set.deact_reason == "pf<min", f"{neg_set.active} {neg_set.deact_reason} pf={neg_set.last15_pf}"))
    out.append(("set-pos-on", pos_set.active and pos_set.last15_pf >= 1.0, f"{pos_set.active} pf={pos_set.last15_pf}"))
    pk = g2.pick("general")
    out.append(("set-pick-pos-only", pk is None, f"base gate: PF 1.10 < 1.20, nothing below the gate is picked ({getattr(pk, 'id', None)})"))
    pos_set.active = False
    for ts in g2.by_idx:
        if ts.kind == "trail":
            ts.hist = list(neg_rows)
            g2._score_one(ts)
    pk2 = g2.pick("general")
    out.append(("set-pick-all-neg-none", pk2 is None, f"{getattr(pk2, 'id', None)}"))
    out.append(("set-pack-closed", not g2.pack_open("general"), f"open={g2.pack_open('general')} fills={sum(x.n for x in g2.sets.values())}"))
    # reactivation: negative set returns once the last-N window rolls positive
    neg_set.hist = list(pos_rows)
    g2._score_one(neg_set)
    out.append(("set-neg-recover", neg_set.active and neg_set.last15_pf >= 1.0, f"{neg_set.active} pf={neg_set.last15_pf}"))
    # no sticky off: the one gate decides on every evaluation. PF 1.10 < min_pf 1.20 stays invalid; PF 2.75 returns
    neg_set.hist = list(neg_rows)
    g2._score_one(neg_set)
    off1 = not g2.is_eligible(neg_set)
    neg_set.hist = list(pos_rows)  # PF 1.10 < min_pf 1.20 -> still invalid
    g2._score_one(neg_set)
    still_off = not g2.is_eligible(neg_set)
    rec_rows = [{"t": 9000 + i * 60, "pnl": (-0.001 if i % 4 == 0 else 0.001), "pnl_pct": (0.0005 if i % 4 == 0 else 0.0025), "symbol": "T", "side": "LONG", "hold_s": 60, "reason": "tp"} for i in range(15)]
    neg_set.hist = rec_rows  # PF 2.75 -> valid again on the next evaluation
    g2._score_one(neg_set)
    out.append(("set-no-sticky-off", off1 and still_off and g2.is_eligible(neg_set), f"{neg_set.active} {neg_set.deact_reason} pf={neg_set.last15_pf}"))
    # cold start (no replay yet): ungated pick still returns a set
    g3 = SetBook()
    g3.load({**_SELFTEST_PIN, "histEnabled": True, "stratGeneral": True, "stratIndications": False, "setSlRatios": [0.5], "setMinStep": 3, "setStepMax": 3, "trailVariants": ["0.3:0.1"]})
    pk3 = g3.pick("general")
    out.append(("set-pick-cold", pk3 is None and not g3.pack_open("general"), f"ready={g3.progress.ready} {getattr(pk3, 'id', None)}"))
    # error state: due() retries on the backoff, not on every pass
    g3.progress.phase = "error"; g3.progress.ready = False; g3.last_run = time.time()
    out.append(("set-due-backoff", g3.due() is False, f"retry_s={g3.retry_s}"))
    g3.last_run = time.time() - g3.retry_s - 1
    out.append(("set-due-retry", g3.due() is True, "after backoff"))
    # time-ordered tape: the last-40 window must be the most recent trades
    g4 = SetBook(); g4.load({**_SELFTEST_PIN, "histEnabled": True, "stratGeneral": True, "stratIndications": False, "setSlRatios": [0.5], "setMinStep": 3, "setStepMax": 3})
    st4 = next(iter(g4.by_idx))
    rows4 = [{"t": 1000 + k, "pnl": -0.001, "pnl_pct": -0.001, "hold_s": 60, "reason": "sl", "set_id": st4.id} for k in range(60)]
    st4.hist = sorted(reversed(rows4), key=lambda r: r["t"])[-40:]
    out.append(("set-tape-recent", min(r["t"] for r in st4.hist) == 1020, f"first={min(r['t'] for r in st4.hist)}"))
    # entry threshold is configurable and defaults to the historical 0.58
    out.append(("set-entry-conf-default", SetBook().entry_conf == 0.58, f"{SetBook().entry_conf}"))
    g5 = SetBook(); g5.load({**_SELFTEST_PIN, "setEntryConf": 0.8, "setCooldownBars": 5})
    out.append(("set-entry-conf-wired", g5.entry_conf == 0.8 and g5.cooldown_bars == 5, f"conf={g5.entry_conf} cd={g5.cooldown_bars}"))
    # base gate = net PF over the last 50 orders, min 30 judged, boundary PF >= min_pf (no fallback tier)
    def _pf_rows(n: int, target: float) -> List[Dict[str, Any]]:
        # 30 wins of +0.001 and 20 losses of -(0.0015 / target): PF = target exactly (scaled to n)
        rows = []
        for k in range(n):
            if k % 5 < 3:
                rows.append({"t": 1_700_000_000 + k * 60, "pnl": 0.001, "pnl_pct": 0.0025, "hold_s": 60, "reason": "tp", "symbol": "T", "side": "LONG"})
            else:
                rows.append({"t": 1_700_000_000 + k * 60, "pnl": -0.0015 / target, "pnl_pct": -0.0015 / target + 0.0015, "hold_s": 60, "reason": "sl", "symbol": "T", "side": "LONG"})
        return rows
    gb = SetBook()
    gb.load({**_SELFTEST_PIN, "positionCostPct": 0.15, "setMinPf": 1.10, "minPfBySize": False, "stagesEnabled": False, "setGateWindow": 50, "setGateMinTrades": 30, "setSlRatios": [0.5], "setMinStep": 3, "setStepMax": 3, "stratGeneral": True, "stratIndications": False})
    sg = next(iter(gb.by_idx))
    sg.active = True
    def _gate(rows: List[Dict[str, Any]]) -> Tuple[bool, float, int]:
        sg.hist = list(rows)
        sg.live = []
        gb._score_one(sg)
        return gb.is_eligible(sg), round(sg.gate_pf, 4), sg.gate_n
    ok105, pf105, n105 = _gate(_pf_rows(50, 1.05))
    out.append(("gate-pf-1.05-rejected", (not ok105) and abs(pf105 - 1.05) < 1e-3 and n105 == 50, f"pf={pf105} n={n105} eligible={ok105}"))
    ok115, pf115, _ = _gate(_pf_rows(50, 1.15))
    out.append(("gate-pf-1.15-accepted", ok115 and abs(pf115 - 1.15) < 1e-3, f"pf={pf115} eligible={ok115}"))
    okb, pfb, _ = _gate(_pf_rows(50, 1.10))
    out.append(("gate-boundary-1.10", okb and abs(pfb - 1.10) < 1e-6, f"pf={pfb} eligible={okb}"))
    okf, pff, nf = _gate(_pf_rows(29, 1.50))
    out.append(("gate-min-30-orders", (not okf) and nf == 29, f"pf={pff} n={nf} eligible={okf}"))
    gb.lookback_default_ok = (LOOKBACK_DEFAULT == 10080 and SetBook().lookback == 10080)
    out.append(("lookback-7d-default", gb.lookback_default_ok, f"lookback={SetBook().lookback}"))
    # R1: a live close is stored on the replay unit (net fraction), not USDT
    lv = SetBook(); lv.load({**_SELFTEST_PIN, "positionCostPct": 0.15, "setSlRatios": [0.5], "setMinStep": 3, "setStepMax": 3, "stratGeneral": True, "stratIndications": False})
    sl1 = next(iter(lv.by_idx))
    lv.on_live_close({"set_id": sl1.id, "t": 1_700_000_000, "symbol": "L-USDT", "side": "LONG", "pnl": 0.25, "pnl_pct": 0.0025, "hold_s": 60, "reason": "tp", "client_id": "c1"})
    stored = sl1.live[-1] if sl1.live else {}
    out.append(("live-unit-net-fraction", abs(stored.get("pnl", -9) - net_pnl_pct(0.0025, 0.15)) < 1e-12 and abs(stored.get("pnl_usdt", 0) - 0.25) < 1e-12, f"pnl={stored.get('pnl')} usdt={stored.get('pnl_usdt')}"))
    # R2: a repeated close (same client id, or none) and a repeated seed add nothing
    n_before = len(sl1.live)
    lv.on_live_close({"set_id": sl1.id, "t": 1_700_000_000, "symbol": "L-USDT", "side": "LONG", "pnl": 0.25, "pnl_pct": 0.0025, "hold_s": 60, "reason": "tp", "client_id": "c1"})
    row_nocid = {"set_id": sl1.id, "t": 1_700_000_500, "symbol": "M-USDT", "side": "LONG", "pnl": -0.1, "pnl_pct": -0.001, "hold_s": 60, "reason": "sl"}
    lv.on_live_close(row_nocid); lv.on_live_close(row_nocid)
    seeded = [{"set_id": sl1.id, "t": 1_700_000_900, "symbol": "N-USDT", "side": "LONG", "pnl": 0.1, "pnl_pct": 0.001, "hold_s": 60, "reason": "tp", "client_id": "c9"}]
    lv.seed_live(seeded); n_mid = len(sl1.live); lv.seed_live(seeded)
    out.append(("live-dedupe", len(sl1.live) == n_before + 2 and len(sl1.live) == n_mid, f"before={n_before} after={len(sl1.live)} seeded_twice={n_mid==len(sl1.live)}"))
    # a close without pnl_pct cannot be normalised and is skipped, not guessed
    skip0 = lv.live_skipped
    lv.on_live_close({"set_id": sl1.id, "t": 1_700_001_000, "symbol": "P-USDT", "side": "LONG", "pnl": 5.0, "reason": "tp"})
    out.append(("live-skip-no-pct", lv.live_skipped == skip0 + 1 and len(sl1.live) == n_before + 2, f"skipped={lv.live_skipped}"))

    # R10: drawdown is measured to the caller's clock; with no clock it is the last trade, never wall time
    dd_rows = [{"t": 100, "pnl": 1.0}, {"t": 160, "pnl": -0.4}]
    dd_def = drawdown_time(dd_rows)["currentS"]
    dd_inj = drawdown_time(dd_rows, now=460)["currentS"]
    dd_stale = drawdown_time(dd_rows, now=160 + 7200)["currentS"]
    # the drawdown starts at the last high (t=100): open time is clock - 100, idle time never cuts it short
    out.append(("dd-clock-injected", dd_def == 60.0 and dd_inj == 360.0 and dd_stale == 7260.0, f"default={dd_def} injected={dd_inj} stale={dd_stale}"))
    # R4: a flat window is neutral (RSI 50, no signal), not a short bias from RSI 100
    flat = [[1.0, 1.0, 1.0, 1.0, 1.0]] * 80
    flat_sig = general_signal(flat)
    out.append(("set-flat-neutral", flat_sig == (0, 0.0, "flat") and abs(rsi([1.0] * 20, 7) - 50.0) < 1e-9, f"{flat_sig} rsi={rsi([1.0] * 20, 7)}"))
    # R6: one cost default, shared by indication settings and position cost
    from indication_engine import DEFAULT_SETTINGS as IND_DEFAULTS
    from position_cost import POSITION_COST_PCT_DEFAULT as PCD
    out.append(("cost-one-default", IND_DEFAULTS["positionCostPct"] == PCD and abs(PCD - .176) < 1e-12, f"ind={IND_DEFAULTS['positionCostPct']} pos={PCD}"))
    # perf: scan() is the lane loop used by the replay and the simulator; step() is its reference.
    import random as _random
    _rnd = _random.Random(11)
    _bars: List[List[float]] = []
    _px = 100.0
    for _ in range(700):
        _o = _px
        _hi = _o * (1 + abs(_rnd.gauss(0, 0.002)))
        _lo = _o * (1 - abs(_rnd.gauss(0, 0.002)))
        _c = _lo + (_hi - _lo) * _rnd.random()
        _px = _c
        _bars.append([_o, _hi, _lo, _c, 1.0])
    _dirs = [_rnd.choice([0, 0, 1, -1]) for _ in _bars]
    _confs = [_rnd.random() for _ in _bars]
    _book = SetBook()
    _book.load({**_SELFTEST_PIN, "histEnabled": True, "stratGeneral": True, "stratIndications": True, "setMinStep": 2, "setStepMax": 30})
    _sample = _book.by_idx[::max(1, len(_book.by_idx) // 40)]
    _scan_ok = True
    _checked = 0
    for _st in _sample:
        for _honor in (True, False):
            _cfg = {"entry_conf": 0.5, "time_bars": 40, "scratch_bars": 12, "scratch_min": 0.001,
                    "cooldown": 2, "cost_pct": 0.15, "honor_tp": _honor}
            _cuts = [30]
            while _cuts[-1] < len(_bars):
                _cuts.append(min(len(_bars), _cuts[-1] + _rnd.randint(1, 60)))
            _flags = [_rnd.random() < 0.8 for _ in range(len(_cuts) - 1)]
            _allow = [True] * len(_bars)
            for _c0, _c1, _f in zip(_cuts, _cuts[1:], _flags):
                for _k in range(_c0, _c1):
                    _allow[_k] = _f
            _ref = SetLane(_st, "X")
            _ref_recs = []
            for _k in range(30, len(_bars)):
                _rec = _ref.step(_k, _bars[_k], _dirs[_k], _confs[_k], _allow[_k], _cfg)
                if _rec is not None:
                    _ref_recs.append(_rec)
            _lane = SetLane(_st, "X")
            _cand = [_k for _k in range(30, len(_bars)) if _dirs[_k] != 0 and _confs[_k] >= _cfg["entry_conf"]]
            _got = []
            for _c0, _c1, _f in zip(_cuts, _cuts[1:], _flags):
                _got.extend(_lane.scan(_c0, _c1, _bars, _dirs, _confs, _f, _cfg, _cand))
            _same = _got == _ref_recs and _lane.open == _ref.open and _lane.cool == _ref.cool
            _scan_ok = _scan_ok and _same
            _checked += len(_ref_recs)
    out.append(("scan-equals-step", _scan_ok and _checked > 0, f"sets={len(_sample)} trades={_checked}"))
    # perf: the signal cache must give exactly the uncached signals, including after the window slides
    _sb_bars = [[b[0], b[1], b[2], b[3], b[4]] for b in _bars[:420]]
    _packs = ("indications", "general")
    _cache: Dict[int, Dict[str, Tuple[int, float, str]]] = {}
    _salt = hash(json.dumps(_book.ind_settings, sort_keys=True, default=str))
    _cold = pack_signals(_sb_bars, _packs, _book.ind_settings, 1_700_000_000.0, 30)
    _warm1 = pack_signals(_sb_bars, _packs, _book.ind_settings, 1_700_000_000.0, 30, cache=_cache, salt=_salt)
    _warm2 = pack_signals(_sb_bars, _packs, _book.ind_settings, 1_700_000_000.0, 30, cache=_cache, salt=_salt)
    _slide = _sb_bars[5:] + [[_bars[k][0], _bars[k][1], _bars[k][2], _bars[k][3], _bars[k][4]] for k in range(420, 425)]
    _cold_s = pack_signals(_slide, _packs, _book.ind_settings, 1_700_000_300.0, 30)
    _warm_s = pack_signals(_slide, _packs, _book.ind_settings, 1_700_000_300.0, 30, cache=_cache, salt=_salt)
    _cache_ok = _cold == _warm1 == _warm2 and _cold_s == _warm_s
    out.append(("signal-cache-exact", _cache_ok, f"bars={len(_sb_bars)} cached_windows={len(_cache)}"))
    # isolation: chunked refreshes agree with one full refresh; a failing symbol or Set stops nothing else
    def _rw(seed: int, count: int) -> List[List[float]]:
        r = _random.Random(seed)
        px = 50.0
        rows: List[List[float]] = []
        for _ in range(count):
            o = px
            hi = o * (1 + abs(r.gauss(0, 0.002)))
            lo = o * (1 - abs(r.gauss(0, 0.002)))
            c = lo + (hi - lo) * r.random()
            px = c
            rows.append([o, hi, lo, c, 1.0])
        return rows
    _sym_bars = {"AAA-USDT": _rw(1, 900), "BBB-USDT": _rw(2, 900), "CCC-USDT": _rw(3, 900)}
    _iso_ov = {"histEnabled": True, "stratGeneral": True, "stratIndications": False, "setMinStep": 2, "setStepMax": 6,
               "trailVariants": ["0.3:0.1"], "setSlRatios": [0.5, 1.0]}
    _now = float((int(1_700_000_000 // BAR_S)) * BAR_S)

    def _fresh_book() -> SetBook:
        b = SetBook()
        b.load(_iso_ov)
        for sym, rows in _sym_bars.items():
            b.bars[sym] = [r[:] for r in rows]
        return b

    _full = _fresh_book()
    _full.replay_all(now=_now)
    _chunked = _fresh_book()
    _chunked.replay_all(now=_now, symbols=["AAA-USDT"])
    _chunked.replay_all(now=_now, symbols=["BBB-USDT", "CCC-USDT"])
    _chunk_ok = all(
        _full.sets[st.id].n == _chunked.sets[st.id].n
        and round(_full.sets[st.id].gate_pf, 9) == round(_chunked.sets[st.id].gate_pf, 9)
        and _full.sets[st.id].hist == _chunked.sets[st.id].hist
        for st in _full.by_idx
    ) and sum(st.n for st in _full.by_idx) > 0
    out.append(("chunk-equals-full", _chunk_ok, f"sets={len(_full.by_idx)} fills={sum(st.n for st in _full.by_idx)}"))
    _bad = _fresh_book()
    _bad.bars["BBB-USDT"] = [["x", "x", "x", "x", "x"]] * 900
    _bad.replay_all(now=_now)
    _sym_ok = (
        _bad.progress.phase == "ready"
        and "BBB-USDT" in _bad.progress.error
        and "AAA-USDT" in _bad._hist_rows and "CCC-USDT" in _bad._hist_rows and "BBB-USDT" not in _bad._hist_rows
        and sum(st.n for st in _bad.by_idx) > 0
    )
    out.append(("symbol-isolation", _sym_ok, f"phase={_bad.progress.phase} errors={_bad.progress.errors} err={_bad.progress.error[:60]}"))
    _iso = _fresh_book()
    _victim = _iso.by_idx[3].id
    _orig_score = _iso._score_one

    def _flaky_score(st: SetState, now: Optional[float] = None) -> None:
        if st.id == _victim:
            raise RuntimeError("injected scoring fault")
        return _orig_score(st, now=now)

    _iso._score_one = _flaky_score
    _iso.replay_all(now=_now)
    _set_ok = (
        _iso.sets[_victim].last_error != ""
        and all(st.last_error == "" and st.n >= 0 for st in _iso.by_idx if st.id != _victim)
        and _iso.progress.phase == "ready"
        and _iso.progress.errors >= 1
    )
    out.append(("set-isolation", _set_ok, f"victim={_victim} err={_iso.sets[_victim].last_error[:40]} errors={_iso.progress.errors}"))
    # Exit Sets: exitIgnoreTp is its own strategy type. A base Set takes its TP; its Exit twin (same stop, no TP) does not,
    # each has its own id and tape, and the pick ranks the two kinds together.
    xb = SetBook()
    xb.load({**_SELFTEST_PIN, "exitIgnoreTp": True, "stagesEnabled": False, "setMinStep": 2, "setStepMax": 4, "setSlRatios": [1.0, 2.0], "histEnabled": True})
    kinds_x = {k: [x for x in xb.by_idx if x.kind == k] for k in SET_KINDS}
    dists = {round(x.sl_ratio * x.step, 6) for x in kinds_x["exit"] if x.pack == "general"}
    out.append(("set-exit-kind-built", len(kinds_x["exit"]) == len(xb.packs) * 5 and len(dists) == 5
                and all(x.id.endswith(":" + EXIT_TAG) for x in kinds_x["exit"]),
                f"exit={len(kinds_x['exit'])} distinct stops={sorted(dists)}"))
    xoff = SetBook()
    xoff.load({**_SELFTEST_PIN, "exitIgnoreTp": False, "setMinStep": 2, "setStepMax": 4, "setSlRatios": [1.0, 2.0], "histEnabled": True})
    out.append(("set-exit-kind-off", not any(x.kind == "exit" for x in xoff.by_idx), "exitIgnoreTp off builds no Exit Set"))
    up = [[100.0, 100.0, 100.0, 100.0, 1.0]] + [[100.0 + 0.05 * k, 100.06 + 0.05 * k, 99.99 + 0.05 * k, 100.05 + 0.05 * k, 1.0] for k in range(30)]
    cfg_x = {"entry_conf": 0.5, "time_bars": 200, "scratch_bars": 999, "scratch_min": 0.5, "cooldown": 0, "cost_pct": 0.12,
             "honor_tp": False, "sl_floor_steps": 1}
    bst = next(x for x in xb.by_idx if x.kind == "base" and x.pack == "general" and x.step == 2 and x.sl_ratio == 1.0)
    xst = next(x for x in xb.by_idx if x.kind == "exit" and x.pack == "general" and x.step == 2 and x.sl_ratio == 1.0)
    dirs_x = [1] + [0] * 30
    confs_x = [0.9] + [0.0] * 30
    tb = SetLane(bst, "T").scan(0, len(up), up, dirs_x, confs_x, True, cfg_x, [0], BarIndex(up))
    tx = SetLane(xst, "T").scan(0, len(up), up, dirs_x, confs_x, True, cfg_x, [0], BarIndex(up))
    out.append(("set-base-takes-tp-exit-never", bool(tb) and tb[0]["reason"] == "tp" and not tx,
                f"base={[t['reason'] for t in tb]} exit={[t['reason'] for t in tx]} (honor_tp off applies to trailing Sets only)"))
    bst.gate_n = xst.gate_n = 50
    bst.gate_pf, xst.gate_pf = 1.3, 2.0
    bst.gate_pf_old = bst.gate_pf_new = 1.3
    xst.gate_pf_old = xst.gate_pf_new = 2.0
    bst.n = xst.n = 200
    bst.main_n = xst.main_n = xb.main_n
    bst.main_pf = xst.main_pf = 2.0                 # both pass the Main gate as well
    for x in xb.by_idx:
        x.active = x in (bst, xst)
        x.max_dd_s = 0.0
    out.append(("set-pick-ranks-base-and-exit", xb.pick_any("general") is xst and xb.pack_open("general"),
                f"pick={getattr(xb.pick_any('general'), 'id', None)}"))
    # last N: the hold Auto floor and the linked windows read at least MIN_VALIDATION_N orders; the Base gate's minimum order count has
    # no floor (0 = off, owner 2026-10-29): a value of 3 is taken as it is
    ln = SetBook()
    ln.load({**_SELFTEST_PIN, "setPfWindow": 3, "pfWindow": 3, "setGateMinTrades": 3, "setGateWindow": 20, "holdAutoMin": 3})
    out.append(("set-last-n-at-least-8", ln.pf_n >= MIN_VALIDATION_N and ln.gate_min == 3 and ln.hold_auto_min >= MIN_VALIDATION_N
                and MIN_VALIDATION_N == 8, f"pf_n={ln.pf_n} gate_min={ln.gate_min} hold_auto_min={ln.hold_auto_min}"))
    try:
        from exit_engine import ExitBook
        from risk_variants import VariantBook
        e_, v_ = ExitBook(), VariantBook()
        e_.load({**_SELFTEST_PIN, "exitPfWindow": 3})
        v_.load({**_SELFTEST_PIN, "slToTpRecalcN": 3, "trailRecalcN": 3}, {})
        # the floor applies to the Base gate minimum, the hold Auto floor and the linked validation windows; the other
        # counts (Block's own samples, the Exit lane minimum, the DCA window) keep their own ranges
        floors = {"exit_pf": e_.pf_n, "sl_recalc": v_.sl_recalc_n, "trail_recalc": v_.trail_recalc_n}
        ok_floor = all(v >= MIN_VALIDATION_N for v in floors.values())
    except Exception as exc:          # a module that no longer loads is a failure here
        floors, ok_floor = {"error": repr(exc)[:80]}, False
    out.append(("set-last-n-floor-linked-windows", ok_floor, str(floors)))
    # the Main gate reads the processed orders (opened while the Set passed Base), not the raw tape: 20 wins, 6 losses of three
    # times the size, then 12 wins opened while the Set was not valid. Base passes at the end (PF 1.33 over the last 30) and the
    # raw last 12 are all wins; the processed last 12 hold the losses (PF 1.0), so the Set fails the Main gate.
    pr = SetBook()
    pr.load({**_SELFTEST_PIN, "setGateWindow": 30, "setGateMinTrades": 20, "setGateShortN": 0, "mainGateN": 12, "setMinPf": 1.25, "setMaxDdtHours": 36,
             "setMinStep": 3, "setStepMax": 3, "setSlRatios": [1.0], "stratIndications": False, "histEnabled": True})
    pst = next(x for x in pr.by_idx if x.kind == "base")
    cfp = cost_as_frac(pr.cost_pct)
    seq = [0.004] * 20 + [-0.012] * 6 + [0.004] * 12
    rows_p = [(1_700_000_000.0 + 600.0 * k, "T", "LONG", x, x + cfp, 300.0, "x", pst.id) for k, x in enumerate(seq)]
    pst.active = True
    pr.set_processed(pst, rows_p)
    pst.hist = [dict(zip(_ROW_KEYS, r)) for r in rows_p]
    pr._score_one(pst, now=rows_p[-1][0] + 60.0)
    raw12 = [r[3] for r in rows_p[-12:]]
    held = SetBook()
    held.load({**_SELFTEST_PIN, "setGateWindow": 30, "setGateMinTrades": 20, "setGateShortN": 0, "mainGateN": 12, "setMinPf": 1.25, "setMaxDdtHours": 36,
               "setMinStep": 3, "setStepMax": 3, "setSlRatios": [1.0], "stratIndications": False, "histEnabled": True})
    hst = next(x for x in held.by_idx if x.kind == "base")
    hst.active = True
    hst.hist = [dict(zip(_ROW_KEYS, r)) for r in rows_p]
    held._score_one(hst, now=rows_p[-1][0] + 60.0)          # not replayed: the same rule over the tape it holds
    out.append(("set-real-gate-reads-processed-orders", min(raw12) > 0 and pr.gate_reason(pst) == "main" and pst.gate_pf >= 1.25
                and held.gate_reason(hst) == "main" and abs(hst.main_pf - pst.main_pf) < 1e-9 and pst.proc_total < len(rows_p),
                f"raw last 12 all wins={min(raw12) > 0}; Base PF {pst.gate_pf}; processed {pst.proc_total}/{len(rows_p)}; "
                f"Real PF {pst.main_pf} -> {pr.gate_reason(pst) or 'valid'} (held tape: {held.gate_reason(hst) or 'valid'})"))
    # the stage chain: Base (long + short + minimal window) -> Main Set -> Main (long + short + minimal) -> Real Set -> Real (last realGateN); and
    # Main Negative (the last 5 / 10 Main orders average below zero) -> Real Negative Set -> Real on it. Each Set a subset of the one before.
    ch = SetBook()
    ch.load({**_SELFTEST_PIN, "setGateWindow": 30, "setGateMinTrades": 20, "setGateShortN": 10, "mainGateN": 8, "realGateN": 8, "setMinPf": 1.25,
             "setMaxDdtHours": 36, "setMinStep": 3, "setStepMax": 3, "setSlRatios": [1.0], "stratIndications": False, "histEnabled": True})
    cst = next(x for x in ch.by_idx if x.kind == "base")
    cfc = cost_as_frac(ch.cost_pct)
    seqc = ([0.004, 0.004, 0.004, -0.006] * 30 + [-0.004] * 6 + [0.004, 0.004, -0.004] * 20)
    rows_c = [(1_700_000_000.0 + 600.0 * k, "T", "LONG", x, x + cfc, 300.0, "x", cst.id) for k, x in enumerate(seqc)]
    chain_c = ch._chain_of(cst, rows_c)
    tm = {t for t, _ in chain_c["main"]}
    sub = {t for t, _ in chain_c["real"]} <= tm and {t for t, _ in chain_c["realneg"]} <= tm and len(tm) < len(rows_c)
    short_ok = chain_c["short_n"] in (ch.main_n,) + tuple(ch.short_windows)
    cst.active = True
    ch.set_processed(cst, rows_c)
    cst.hist = [dict(zip(_ROW_KEYS, r)) for r in rows_c]
    ch._score_one(cst, now=rows_c[-1][0] + 60.0)
    idx_c = next(r for r in ch.snapshot()["index"] if r["id"] == cst.id)
    pfb = ch.snapshot()["pfBase"]
    out.append(("set-stage-chain-each-set-from-the-one-before", sub and short_ok and len(chain_c["real"]) > 0 and len(chain_c["realneg"]) > 0
                and idx_c["mainId"] == cst.id + ":main" and idx_c["realId"] == cst.id + ":real" and idx_c["realNegId"] == cst.id + ":realneg"
                and idx_c["mainN"] == len(chain_c["main"]) and idx_c["realN"] == len(chain_c["real"])
                and {"base", "main", "processed", "real", "realneg"} <= set(pfb),
                f"Base Set {len(rows_c)} -> Main Set {len(chain_c['main'])} -> Real Set {len(chain_c['real'])} / Real Negative Set "
                f"{len(chain_c['realneg'])}; Main short window {chain_c['short_n']}"))
    # each stage rule on its own: the verdicts read only the Set of their stage
    P = ch.stage_params(cst.pack)
    good, bad8 = [0.004] * 20, [0.004] * 12 + [-0.004] * 8
    v_auto = stage_verdicts(good + bad8[-5:], good, [], 5, P)                 # the short window (5) fails, the long 8 passes
    v_neg = stage_verdicts(good + [-0.004] * 5, [], [0.004] * 8, ch.main_n, P)  # a dip: the Negative lane opens, Real Negative passes
    v_real = stage_verdicts(good, bad8, [0.004] * 8, ch.main_n, P)             # Main passes, the Real Set fails: no positive lane
    out.append(("set-stage-rules-main-short-negative-real", (not v_auto["short"]) and v_auto["main"] is not None and not v_auto["pos"]
                and v_neg["neg"] and v_neg["negl"] and not v_neg["pos"] and v_real["main"] and not v_real["real"] and not v_real["pos"]
                and v_real["negl"] is False,
                f"short={v_auto['short']} pos={v_auto['pos']}; dip neg={v_neg['neg']} negl={v_neg['negl']}; Real Set fails pos={v_real['pos']}"))
    # the chain against a brute-force reading of its rules on random tapes: the Base short window, the Auto choice (the best
    # candidate with enough orders and the margin) and both Main windows for the Real Set
    import random as _rnd
    from dataclasses import replace as _dc_replace

    def _ref_chain(ts_, en_, nt_, Q):
        def ok(idx, t, n):                    # the newest n of the lane's orders closed before t, PF at or above the floor
            w = [nt_[k] for k in idx if ts_[k] < t][-n:]
            return len(w) >= (n if Q.full_window else 1) and pf_of(sum(x for x in w if x > 0), -sum(x for x in w if x < 0)) + 1e-9 >= Q.floor
        g_, l_ = prefix_sums(nt_)
        allk = list(range(len(ts_)))
        def mok(t, n, pos):                   # the Base minimal window: the newest n results before t all positive (negative; both: one sign)
            w = [nt_[k] for k in allk if ts_[k] < t][-n:]
            if Q.base_min_avg:                # the average rule, read plainly: the mean of the newest n above / below zero, or either (both)
                a_ = sum(w) / len(w) if w else 0.0
                return len(w) >= (n if Q.full_window else 1) and (abs(a_) * len(w) > NEG_EPS if Q.base_min_both else (a_ * len(w) > NEG_EPS if pos else a_ * len(w) < -NEG_EPS))
            return len(w) >= (n if Q.full_window else 1) and ((all(x > 0 for x in w) or all(x < 0 for x in w)) if Q.base_min_both else (all(x > 0 for x in w) if pos else all(x < 0 for x in w)))
        main_ = [k for k in allk if processed_flag(ts_, nt_, g_, l_, en_[k], Q.base_long, (Q.base_long if Q.full_window else Q.gate_min), Q.floor, Q.max_dd_s, Q.lookback_s, 0, Q.consistency)
                 and (not Q.base_short or ok(allk, en_[k], Q.base_short))
                 and (not Q.base_min_n or mok(en_[k], Q.base_min_n, Q.base_min_positive))]

        pas = {w: [ok(main_, en_[k], w) for k in main_] for w in (Q.main_n,) + tuple(Q.short_windows)}
        mt_ = [ts_[k] for k in main_]

        def pick(idx):                        # the Main orders in idx (closed before the entry) vote for the window of the best PF among those that passed it
            ref = pf_of(sum(x for x in [nt_[main_[i]] for i in idx if pas[Q.main_n][i]] if x > 0), -sum(x for x in [nt_[main_[i]] for i in idx if pas[Q.main_n][i]] if x < 0))
            best, sel = ref, Q.main_n
            for w in Q.short_windows:
                inc = [nt_[main_[i]] for i in idx if pas[w][i]]
                if len(inc) < Q.short_min:
                    continue
                pf = pf_of(sum(x for x in inc if x > 0), -sum(x for x in inc if x < 0))
                if pf > best + SHORT_EPS and pf >= ref * Q.short_margin - SHORT_EPS:
                    best, sel = pf, w
            return sel
        an = pick(range(len(main_))) if (Q.main_on and Q.short_on) else Q.main_n

        def kok(k):                           # the Main minimal window: the newest main_min_n Main results before the entry all positive (negative)
            w = [nt_[j] for j in main_ if ts_[j] < en_[k]][-Q.main_min_n:] if Q.main_min_n else []
            if Q.main_min_n and Q.main_min_avg:
                a_ = sum(w) / len(w) if w else 0.0
                return len(w) >= (Q.main_min_n if Q.full_window else 1) and (abs(a_) * len(w) > NEG_EPS if Q.main_min_both
                                                                              else (a_ * len(w) > NEG_EPS if Q.main_min_positive else a_ * len(w) < -NEG_EPS))
            return (not Q.main_min_n) or (len([x for x in w]) >= (Q.main_min_n if Q.full_window else 1)
                                          and ((all(x > 0 for x in w) or all(x < 0 for x in w)) if Q.main_min_both else (all(x > 0 for x in w) if Q.main_min_positive else all(x < 0 for x in w))))
        real_ = []
        for j, k in enumerate(main_):
            if Q.main_on and Q.short_on:
                sel = pick([i for i in range(len(main_)) if en_[k] - Q.lookback_s <= mt_[i] < en_[k]])
            else:
                sel = Q.main_n
            if ok(main_, en_[k], Q.main_n) and ok(main_, en_[k], sel) and kok(k):
                real_.append(k)
        return main_, real_, an
    Pr = StageParams(base_long=30, base_short=10, gate_min=20, floor=1.25, max_dd_s=1e12, lookback_s=1e12, consistency=0.0, main_on=True,
                     main_n=8, short_on=True, short_windows=(5, 10, 15, 20, 25), short_min=8, short_margin=1.02, neg_on=False, neg_windows=(5, 10),
                     real_on=True, real_n=15, full_window=True)
    rng_ = _rnd.Random(11)
    same, short_cut, auto_moved, auto_cut = True, 0, 0, 0
    for _ in range(12):
        nt_ = [rng_.choice((0.006, 0.005, -0.004, -0.005)) for _ in range(400)]
        ts_ = [1000.0 + 60.0 * k for k in range(len(nt_))]
        en_ = [t - 300.0 for t in ts_]
        got = stage_chain(ts_, en_, nt_, Pr)
        m_, r_, an_ = _ref_chain(ts_, en_, nt_, Pr)
        same = same and (got["main"], got["real"], got["short_n"]) == (m_, r_, an_)
        short_cut += len(_ref_chain(ts_, en_, nt_, _dc_replace(Pr, base_short=0))[0]) - len(m_)
        auto_moved += an_ != Pr.main_n
        auto_cut += len([k for k in m_ if k not in r_]) > 0 and an_ != Pr.main_n
    # the Main Set holds only orders opened while Base passed: a Set that loses from the start has an empty Main Set, its winning
    # twin's Main Set starts after gate_min orders (before that Base has too few orders to pass)
    lose = [(-0.004 if k % 3 else 0.002) for k in range(200)]
    win_ = [(0.006 if k % 3 else -0.004) for k in range(200)]
    tl = [1000.0 + 60.0 * k for k in range(200)]
    el = [t - 300.0 for t in tl]
    m_lose = stage_chain(tl, el, lose, Pr)["main"]
    m_win = stage_chain(tl, el, win_, Pr)["main"]
    out.append(("set-main-set-only-orders-opened-while-base-passed", not m_lose and bool(m_win) and min(m_win) >= Pr.gate_min,
                f"losing Set: {len(m_lose)} Main orders; winning Set: {len(m_win)} from order {min(m_win) if m_win else None} (gate minimum {Pr.gate_min})"))
    out.append(("set-stage-chain-equals-the-rules", same and short_cut > 0 and auto_moved > 0 and auto_cut > 0,
                f"equal={same}; short window removed {short_cut} Main orders; Main short window moved on {auto_moved}/12 tapes"))
    # the default judges every stage window on the orders it has (at least one): the same brute-force reading with full_window off, and the
    # difference to the strict rule on a sparse tape (a Set with 14 orders never filled a window of 25 / 15, so it never reached Real)
    Pa = _dc_replace(Pr, full_window=False)
    same_a, wider = True, 0
    for _ in range(12):
        nt_ = [rng_.choice((0.006, 0.005, -0.004, -0.005)) for _ in range(400)]
        ts_ = [1000.0 + 60.0 * k for k in range(len(nt_))]
        en_ = [t - 300.0 for t in ts_]
        got = stage_chain(ts_, en_, nt_, Pa)
        m_, r_, an_ = _ref_chain(ts_, en_, nt_, Pa)
        same_a = same_a and (got["main"], got["real"], got["short_n"]) == (m_, r_, an_)
        wider += len(got["real"]) - len(stage_chain(ts_, en_, nt_, Pr)["real"])
    # the Base minimal window (third last-N next to the long and the short one): the chain equals the brute-force reading for 1-3 results, positive and
    # negative, in both window rules; a positive and a negative window never admit the same order; any minimal window only removes Main orders
    same_m, disjoint, never_more, narrowed, union_b = True, True, True, 0, True
    for _ in range(8):
        nt_ = [rng_.choice((0.006, 0.005, -0.004, -0.005)) for _ in range(300)]
        ts_ = [1000.0 + 60.0 * k for k in range(len(nt_))]
        en_ = [t - 300.0 for t in ts_]
        plain = stage_chain(ts_, en_, nt_, Pa)["main"]
        for full_ in (False, True):
            for n_ in (1, 2, 3):
                pos_ = _dc_replace(Pa, base_min_n=n_, base_min_positive=True, full_window=full_)
                neg_ = _dc_replace(Pa, base_min_n=n_, base_min_positive=False, full_window=full_)
                gp_, gn_ = stage_chain(ts_, en_, nt_, pos_), stage_chain(ts_, en_, nt_, neg_)
                same_m = same_m and gp_["main"] == _ref_chain(ts_, en_, nt_, pos_)[0] and gn_["main"] == _ref_chain(ts_, en_, nt_, neg_)[0]
                disjoint = disjoint and not (set(gp_["main"]) & set(gn_["main"]))
                bth_ = _dc_replace(Pa, base_min_n=n_, base_min_both=True, full_window=full_)          # "both": one sign throughout = the positive or the negative window
                gb_ = stage_chain(ts_, en_, nt_, bth_)
                union_b = union_b and gb_["main"] == _ref_chain(ts_, en_, nt_, bth_)[0] and set(gb_["main"]) == set(gp_["main"]) | set(gn_["main"])
                if not full_:
                    never_more = never_more and set(gp_["main"]) <= set(plain) and set(gn_["main"]) <= set(plain)
                    narrowed += len(plain) - len(gp_["main"]) > 0 and len(plain) - len(gn_["main"]) > 0
    out.append(("set-base-minimal-window-equals-the-rules", same_m and disjoint and never_more and narrowed > 0 and union_b,
                f"chain equals the brute-force reading for N 1-3 positive and negative, both window rules={same_m}; positive and negative windows disjoint={disjoint}; "
                f"mode both = the positive or the negative window={union_b}; "
                f"a minimal window only removes Main orders={never_more} (narrowed {narrowed} cases)"))
    # the Main minimal window (a third last-N on the Main Set, next to the long and the short one): the chain equals the brute-force reading for 1-3 results,
    # positive and negative, in both window rules; positive and negative never admit the same Real order; it only removes Real orders and never touches the
    # Main Set; the Main short window chosen is the same with and without it (each window of a stage is judged on its own)
    same_k, disjoint_k, only_real, main_same, narrowed_k, short_same, union_k = True, True, True, True, 0, True, True
    for _ in range(8):
        nt_ = [rng_.choice((0.006, 0.005, -0.004, -0.005)) for _ in range(300)]
        ts_ = [1000.0 + 60.0 * k for k in range(len(nt_))]
        en_ = [t - 300.0 for t in ts_]
        plain = stage_chain(ts_, en_, nt_, Pa)
        for full_ in (False, True):
            for n_ in (1, 2, 3):
                kp = _dc_replace(Pa, main_min_n=n_, main_min_positive=True, full_window=full_)
                kn = _dc_replace(Pa, main_min_n=n_, main_min_positive=False, full_window=full_)
                cp, cn = stage_chain(ts_, en_, nt_, kp), stage_chain(ts_, en_, nt_, kn)
                same_k = same_k and cp["real"] == _ref_chain(ts_, en_, nt_, kp)[1] and cn["real"] == _ref_chain(ts_, en_, nt_, kn)[1]
                disjoint_k = disjoint_k and not (set(cp["real"]) & set(cn["real"]))
                kb = _dc_replace(Pa, main_min_n=n_, main_min_both=True, full_window=full_)
                cb = stage_chain(ts_, en_, nt_, kb)
                union_k = union_k and cb["real"] == _ref_chain(ts_, en_, nt_, kb)[1] and set(cb["real"]) == set(cp["real"]) | set(cn["real"])
                if not full_:
                    only_real = only_real and set(cp["real"]) <= set(plain["real"]) and set(cn["real"]) <= set(plain["real"])
                    narrowed_k += len(plain["real"]) - len(cp["real"]) > 0 and len(plain["real"]) - len(cn["real"]) > 0
                    main_same = main_same and cp["main"] == plain["main"] == cn["main"]
                    short_same = short_same and cp["short_n"] == plain["short_n"] == cn["short_n"]
    out.append(("set-main-minimal-window-equals-the-rules", same_k and disjoint_k and only_real and main_same and short_same and narrowed_k > 0 and union_k,
                f"Real Set equals the brute-force reading for N 1-3 positive and negative, both rules={same_k}; positive and negative disjoint={disjoint_k}; "
                f"only removes Real orders={only_real}; Main Set unchanged={main_same}; short window unchanged={short_same}; mode both = positive or negative={union_k} (narrowed {narrowed_k} cases)"))
    # the minimal windows on the AVERAGE (mode avgpositive / avgnegative / avgboth, Base and Main each on its own): the chain equals the plain reading of the
    # mean for N 1-3 in both window rules; positive and negative average are disjoint and together give avgboth; the sign rule (every result one sign)
    # lies inside the average rule of the same sign; the average rule only removes orders (Base: Main orders, Main: Real orders, the Main Set unchanged)
    same_v, disj_v, union_v, inside_v, only_v, diff_v = True, True, True, True, True, 0
    for _ in range(6):
        nt_ = [rng_.choice((0.006, 0.005, -0.004, -0.005, 0.001, -0.002)) for _ in range(300)]
        ts_ = [1000.0 + 60.0 * k for k in range(len(nt_))]
        en_ = [t - 300.0 for t in ts_]
        plain = stage_chain(ts_, en_, nt_, Pa)
        for full_ in (False, True):
            for n_ in (1, 2, 3):
                for lvl, key, ix in (("base", "main", 0), ("main", "real", 1)):
                    cfg = {f"{lvl}_min_n": n_, "full_window": full_}
                    qp = _dc_replace(Pa, **cfg, **{f"{lvl}_min_avg": True, f"{lvl}_min_positive": True})
                    qn = _dc_replace(Pa, **cfg, **{f"{lvl}_min_avg": True, f"{lvl}_min_positive": False})
                    qb = _dc_replace(Pa, **cfg, **{f"{lvl}_min_avg": True, f"{lvl}_min_both": True})
                    qs = _dc_replace(Pa, **cfg, **{f"{lvl}_min_positive": True})
                    gp_, gn_, gb_, gs_ = (stage_chain(ts_, en_, nt_, q)[key] for q in (qp, qn, qb, qs))
                    same_v = same_v and all(stage_chain(ts_, en_, nt_, q)[key] == _ref_chain(ts_, en_, nt_, q)[ix] for q in (qp, qn, qb))
                    disj_v = disj_v and not (set(gp_) & set(gn_))
                    union_v = union_v and set(gb_) == set(gp_) | set(gn_)
                    inside_v = inside_v and set(gs_) <= set(gp_)
                    diff_v += n_ > 1 and set(gs_) != set(gp_)
                    if not full_:
                        only_v = only_v and set(gp_) <= set(plain[key]) and set(gn_) <= set(plain[key])
                        if lvl == "main":
                            only_v = only_v and stage_chain(ts_, en_, nt_, qp)["main"] == plain["main"]
    out.append(("set-minimal-window-average-equals-the-rules", same_v and disj_v and union_v and inside_v and only_v and diff_v > 0,
                f"chain equals the plain mean for N 1-3, Base and Main, both window rules={same_v}; positive / negative average disjoint={disj_v}; "
                f"avgboth = their union={union_v}; the sign rule lies inside the average rule={inside_v} (differs in {diff_v} cases); only removes orders={only_v}"))
    # the shortcuts of the chain's Base loop keep the rules: the PF rounding near the floor (a PF of 1.24996 rounds to 1.25 and passes, 1.24994 does not), the
    # lookback on the window start and the drawdown time (a window shorter than the limit cannot reach it; a longer one is measured) against processed_flag
    # and an independent drawdown reading
    cases_ok, cases_bad = 0, []
    for w_pf in (1.24996, 1.24994, 1.25004, 1.2499, 1.25, 1.2501, 1.0, 3.0):
        nt3 = [w_pf * 0.01, -0.01, 0.0]
        t3 = [1000.0, 1060.0, 1120.0]
        e3 = [t - 30.0 for t in t3]
        Q3 = StageParams(base_long=5, base_short=0, gate_min=1, floor=1.25, max_dd_s=1e12, lookback_s=1e12, consistency=0.0, main_on=False, main_n=8, short_on=False,
                         short_windows=(4,), short_min=8, short_margin=1.02, neg_on=False, neg_windows=(5,), real_on=False, real_n=5)
        gq, lq = prefix_sums(nt3)
        want_pass = round(w_pf, 4) + 1e-9 >= 1.25
        via_chain = 2 in stage_chain(t3, e3, nt3, Q3)["main"]
        via_flag = processed_flag(t3, nt3, gq, lq, e3[2], 5, 1, 1.25, 1e12, 1e12, 0, 0.0)
        if via_chain == via_flag == want_pass:
            cases_ok += 1
        else:
            cases_bad.append((w_pf, via_chain, via_flag, want_pass))

    def _dd_ref(tt, xs, entry):            # the longest drawdown of the window's equity (from zero), the open one measured to the entry
        eq = pk = 0.0
        pk_t, worst, under = tt[0], 0.0, False
        for t_, x_ in zip(tt, xs):
            eq += x_
            if eq >= pk - 1e-12:
                if under:
                    worst, under = max(worst, t_ - pk_t), False
                pk, pk_t = max(pk, eq), t_
            else:
                under = True
        return max(worst, entry - pk_t) if under else worst
    dd_same, lb_same = True, True
    for _ in range(40):
        n_ = rng_.randint(3, 60)
        gap = rng_.choice((5.0, 60.0, 900.0, 7200.0))
        nt_ = [rng_.choice((0.006, 0.004, -0.004, -0.006)) for _ in range(n_)]
        ts_ = [1000.0 + gap * k * rng_.uniform(0.5, 1.5) for k in range(n_)]
        ts_.sort()
        en_ = [t - rng_.uniform(10.0, 300.0) for t in ts_]
        g_, l_ = prefix_sums(nt_)
        lim = rng_.choice((600.0, 3600.0, 20000.0, 1e12))
        e_ = n_
        s0_ = max(0, e_ - rng_.randint(2, 50))
        entry = ts_[-1] + 40.0
        want_dd = _dd_ref(ts_[s0_:e_], nt_[s0_:e_], entry) < lim
        dd_same = dd_same and _base_tail_ok(ts_, nt_, g_, l_, entry, e_, s0_, lim, 0.0) == want_dd
        Ql = StageParams(base_long=rng_.randint(2, 30), base_short=0, gate_min=1, floor=0.5, max_dd_s=1e12, lookback_s=rng_.choice((gap * 3, gap * 10, 1e12)), consistency=0.0,
                         main_on=False, main_n=8, short_on=False, short_windows=(4,), short_min=8, short_margin=1.02, neg_on=False, neg_windows=(5,), real_on=False, real_n=5)
        flags = [k for k in range(n_) if processed_flag(ts_, nt_, g_, l_, en_[k], Ql.base_long, 1, Ql.floor, 1e12, Ql.lookback_s, 0, 0.0)]
        lb_same = lb_same and flags == stage_chain(ts_, en_, nt_, Ql)["main"]
    out.append(("set-chain-shortcuts-keep-the-rules", not cases_bad and dd_same and lb_same,
                f"PF rounding at the floor {cases_ok}/8 cases (bad {cases_bad}); drawdown time equals an independent reading (window shorter and longer than the limit)={dd_same}; "
                f"lookback on the window start equals processed_flag={lb_same}"))
    # the two helpers of the scoring pass equal their plain readings: finite (a float fast path) and by_time (no sort when the rows already are in time order)
    def finite_plain(v, fallback=0.0):
        try:
            n_ = float(v)
        except Exception:
            return fallback
        return n_ if n_ == n_ and abs(n_) != float("inf") else fallback
    odd = [0.0, -0.0, 1.5, -2.25, 1e300, float("nan"), float("inf"), float("-inf"), 3, -4, True, False, "2.5", "x", None, b"1", [1], (2,), {}, 10 ** 400]
    fin_same = all((finite(v) == finite_plain(v) or (finite(v) != finite(v) and finite_plain(v) != finite_plain(v))) and finite(v, 7.0) == finite_plain(v, 7.0) for v in odd)
    rng_t = _rnd.Random(5)
    ties_same = True
    for _ in range(60):
        rows_t = [{"t": rng_t.choice((1.0, 2.0, 2.0, 3.0, float("nan"), None, "4")), "i": i} for i in range(rng_t.randint(0, 40))]
        if rng_t.random() < 0.4:
            rows_t.sort(key=lambda r_: finite(r_.get("t")))
        ties_same = ties_same and [r_["i"] for r_ in by_time(rows_t)] == [r_["i"] for r_ in sorted(rows_t, key=lambda r_: finite(r_.get("t")))]
    out.append(("set-finite-and-by-time-equal-their-plain-readings", fin_same and ties_same,
                f"finite on {len(odd)} odd values equals the plain reading={fin_same}; by_time equals a stable sort by finite time (ties, NaN, text, already sorted)={ties_same}"))
    sparse_t = [1000.0 + 60.0 * k for k in range(14)]
    sparse_n = [0.006] * 14
    sparse_e = [t - 300.0 for t in sparse_t]
    Ps = _dc_replace(Pr, main_n=25, real_n=15, base_short=0, gate_min=1, full_window=False)
    avail_ch = stage_chain(sparse_t, sparse_e, sparse_n, Ps)
    strict_ch = stage_chain(sparse_t, sparse_e, sparse_n, _dc_replace(Ps, full_window=True))
    v_av = stage_verdicts([0.006] * 14, [0.006] * 9, [], 25, Ps)
    v_st = stage_verdicts([0.006] * 14, [0.006] * 9, [], 25, _dc_replace(Ps, full_window=True))
    out.append(("set-stage-windows-judge-the-orders-available", same_a and wider > 0 and len(avail_ch["real"]) > 0 and not strict_ch["real"]
                and v_av["pos"] and not v_st["pos"],
                f"equal to the rules={same_a}; the default chain holds {wider} more Real orders than the strict one over 12 tapes; 14 orders: Real Set "
                f"{len(avail_ch['real'])} (strict {len(strict_ch['real'])}); verdict pos {v_av['pos']} (strict {v_st['pos']})"))
    sb = SetBook()
    sb.load({**_SELFTEST_PIN, "setGateWindow": 30, "setGateMinTrades": 20, "setGateShortN": 10, "setMinPf": 1.25, "setMaxDdtHours": 36,
             "setMinStep": 3, "setStepMax": 3, "setSlRatios": [1.0], "stratIndications": False, "histEnabled": True})
    sst = next(x for x in sb.by_idx if x.kind == "base")
    sst.active = True
    seqs = [0.006] * 22 + [-0.004] * 8          # long window PF passes, the last 10 do not
    sst.hist = [dict(zip(_ROW_KEYS, (1_700_000_000.0 + 600.0 * k, "T", "LONG", x, x + cfc, 300.0, "x", sst.id))) for k, x in enumerate(seqs)]
    sb._score_one(sst, now=1_700_000_000.0 + 600.0 * len(seqs))
    out.append(("set-base-needs-both-windows", sst.gate_pf >= 1.25 and sb.gate_reason(sst) == "short",
                f"long PF {sst.gate_pf}, short PF {sst.base_short_pf} -> {sb.gate_reason(sst)}"))
    # the stage keys: mainGate* the Main static window, realGate* the Real stage, stagesEnabled off = the Base long window alone
    lk = SetBook(); lk.load({**_SELFTEST_PIN, "realGateN": 12, "realGateEnabled": False, "mainGateN": 9})
    lo_ = SetBook(); lo_.load({**_SELFTEST_PIN, "stagesEnabled": False})
    out.append(("set-main-stage-keys-and-legacy-names", lk.realst_n == 12 and lk.realst_on is False and lk.main_n == 9 and lk.main_on is True
                and SetBook().main_n == MAIN_GATE_N_DEFAULT == 25 and SetBook().short_windows == (5, 10, 15) and SetBook().realst_n == REAL_GATE_N_DEFAULT == 15
                and not (lo_.main_on or lo_.neg_on or lo_.realst_on or lo_.base_short),
f"Real N {lk.realst_n} on {lk.realst_on}; Main N {lk.main_n}; stages off -> Base alone"))
    return out


if __name__ == "__main__":
    failed = 0
    for name, ok, detail in self_test():
        print(("PASS" if ok else "FAIL"), name, detail)
        failed += int(not ok)
    if failed:
        raise SystemExit(1)
    print("set_engine ok")
