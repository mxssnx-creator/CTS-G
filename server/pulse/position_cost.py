"""CTS Main-trade PF coordinate vs PositionCost.

1.00 = Neutral (net 0 after one PositionCost)
1.10 = +1× PositionCost net  (gross move = 2× cost)
Each 0.10 of ratio = one more PositionCost of net result.

required net % = cost% × ((ratio − 1) / 0.10)
"""
from __future__ import annotations

import math
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from fee_policy import DEFAULT_COST_PCT

POSITION_COST_PCT_DEFAULT = DEFAULT_COST_PCT
RATIO_BASE = 1.0
RATIO_SCALE = 0.10
RATIO_MIN = 1.02
RATIO_MAX = 2.30
RATIO_STEP = 0.02
LAST_N_DEFAULT = 15
MIN_VALIDATION_N = 8         # no last-N validation reads fewer orders than this
OVERALL_N_DEFAULT = 50       # the overall validation's last N (setGateWindow, the Base gate window)
# One shipped policy is consumed by both the Python engine and settings UI.
_PROTECTION_POLICY = json.loads(Path(__file__).with_name("protection-policy.json").read_text())
SL_TP_RATIOS = tuple(_PROTECTION_POLICY["slTpRatios"])
SL_TP_MIN, SL_TP_MAX = SL_TP_RATIOS[0], SL_TP_RATIOS[-1]
SL_TP_STEP = SL_TP_RATIOS[1] - SL_TP_RATIOS[0]
SL_RATIO_MIN, SL_RATIO_MAX, SL_RATIO_STEP = SL_TP_MIN, SL_TP_MAX, SL_TP_STEP
SL_RATIOS = SL_TP_RATIOS
SL_RATIOS_LOW = ()  # legacy setSlLow adds no duplicate grid
SL_RATIO_FLOOR = SL_RATIO_MIN
SL_RATIOS_ALL = SL_RATIOS
MIN_SL_DISTANCE_PCT_DEFAULT = _PROTECTION_POLICY["minSlDistancePct"]["default"]


def normalize_min_sl_distance_pct(value: Any = None) -> float:
    bounds = _PROTECTION_POLICY["minSlDistancePct"]
    return max(bounds["min"], min(bounds["max"], finite(value, bounds["default"])))

# TP grid (base Sets), owner 2026-11-02: the step is an ABSOLUTE distance, TP = k x TP_UNIT_PCT of price with k = 2..32, i.e. 0.2 % .. 3.2 % in 0.1 %
# steps. It was k x PositionCost (a distance that moves with the venue's fees); PositionCost still pays for every order and floors the TP (TP_MIN_COSTS).
TP_UNIT_PCT = 0.1
TP_STEP_MIN = 2
TP_STEP_MAX = 50                # the ceiling a setting can reach: 5.0 % (owner 2026-11-03: limits raised; was 32)
TP_STEP_DEFAULT_MAX = 32        # the shipped grid's last step (3.2 %), unchanged
TP_MIN_COSTS = 1.0              # a TP never sits under this many PositionCosts (was 2): the net at the TP stays positive
# Named TP ranges (owner: Micro, Minimal, Short, Medium, Long, Wide; stored internally as normal for compatibility), each a band of TP steps switched on or off on its own
# (overlay tpRanges {name: bool}). Micro .. Long cover the shipped grid 0.2 .. 3.2 %; Wide adds 3.3 .. 5.0 %. A switched-off range builds none of its Sets;
# the other ranges' Sets are unchanged (every Set is its own step, lane and tape).
TP_RANGES = (("micro", 2, 3), ("minimal", 4, 6), ("short", 7, 12), ("normal", 13, 20), ("long", 21, 32), ("wide", 33, 50))
TP_RANGES_DEFAULT = {"micro": True, "minimal": True, "short": True, "normal": True, "long": True, "wide": False}


def tp_range_of(step: int) -> str:
    """The named TP range a TP step belongs to (TP_RANGES); a step outside every band (never on the grid) is "wide" above and "micro" below."""
    k = int(step)
    for name, lo, hi in TP_RANGES:
        if lo <= k <= hi:
            return name
    return "micro" if k < TP_RANGES[0][1] else "wide"


def tp_ranges_on(raw: Any) -> Dict[str, bool]:
    """The range switches from an overlay value: a dict {name: bool} (unknown names ignored, missing names at their default) or a list of the names on."""
    out = dict(TP_RANGES_DEFAULT)
    if isinstance(raw, dict):
        for k, v in raw.items():
            if str(k).lower() in out:
                out[str(k).lower()] = bool(v)
    elif isinstance(raw, (list, tuple)):
        names = {str(x).lower() for x in raw}
        out = {k: k in names for k in out}
    return out
# Trailing grid (trail Sets): arm = k x TP_UNIT_PCT and give = j x TP_UNIT_PCT, trailMinStep <= j <= k <= TRAIL_STEP_MAX (arms up to 2.2 %).
TRAIL_STEP_SETTING_MIN = 2
TRAIL_STEP_SETTING_MAX = 8
TRAIL_STEP_DEFAULT = 3
TRAIL_STEP_MAX = 22
TRAIL_STEP_CEIL = 30            # trailStepMax may raise the largest arm to 3.0 % (the trailing distance limit); more trailing arms (owner 2026-11-03)
# Trailing stop families (owner 2026-11-03: "more Trailing additionally"): besides the shipped trailing Sets (initial stop TRAIL_SL_RATIO x the mid-step
# TP), each ratio r in trailSlRatios builds the same arm / give pairs again with the initial stop at r x the arm, as their own Sets (id suffix ":ts<r>").
TRAIL_SL_RATIOS = SL_TP_RATIOS
# Overall minimum distances, in PositionCost units, counted as "PositionCost + n steps" (one step = one PositionCost):
# a stop is never tighter than PositionCost + SL_MIN_STEPS steps, and a trailing stop never trails closer than
# PositionCost + TRAIL_MIN_STEPS steps. Defaults: 1 and 2, i.e. 2 x and 3 x PositionCost.
SL_MIN_STEPS_DEFAULT = 1
TRAIL_MIN_STEPS_DEFAULT = 2
_MIN_STEPS = {"sl": SL_MIN_STEPS_DEFAULT, "trail": TRAIL_MIN_STEPS_DEFAULT}


def configure_min_steps(sl: Any = None, trail: Any = None) -> Dict[str, int]:
    """Set the overall minimums (the overlay keys slMinSteps and trailMinSteps). None keeps the current value."""
    if sl is not None:
        _MIN_STEPS["sl"] = int(max(0, min(5, round(finite(sl, SL_MIN_STEPS_DEFAULT)))))
    if trail is not None:
        _MIN_STEPS["trail"] = int(max(1, min(7, round(finite(trail, TRAIL_MIN_STEPS_DEFAULT)))))
    return dict(_MIN_STEPS)


def sl_floor_frac(cost_pct: float, steps: Optional[int] = None, *, min_distance_pct: Any = None) -> float:
    """Initial SL floor: modeled cost + configured net price percent. Legacy steps are ignored.

    Explicit per-book input avoids one instance's settings changing another instance's stops.
    """
    return (max(0.0, float(cost_pct)) + normalize_min_sl_distance_pct(min_distance_pct)) / 100.0


def trail_floor_steps(steps: Optional[int] = None) -> int:
    """The smallest trailing distance in PositionCost units: 1 + steps."""
    return 1 + (_MIN_STEPS["trail"] if steps is None else int(steps))


def finite(v: Any, fallback: float = 0.0) -> float:
    try:
        n = float(v)
    except Exception:
        return fallback
    return n if n == n and abs(n) != float("inf") else fallback


def snap_ratio(value: Any, lo: float = SL_TP_MIN, hi: float = SL_TP_MAX, step: float = SL_TP_STEP) -> float:
    x = finite(value, 0.5)
    if x <= 0:
        x = 0.5
    x = max(lo, min(hi, x))
    n = int((x - lo) / step + 0.5 + 1e-12)
    nmax = int((hi - lo) / step + 0.5)
    n = max(0, min(nmax, n))
    return round(lo + n * step, 2)


SL_THIN_MIN, SL_THIN_STEP = 0.1, 0.05  # thin SL ratios below the 0.25 grid (owner 2026-11-24); available, not enabled by any overlay


def snap_sl_ratio(value: Any) -> float:
    """Snap to the 0.25..2.5 by 0.25 grid. A value under the grid's first step (0.25) snaps to the thin 0.1 .. 0.2 by 0.05 ratios instead of rounding up."""
    x = finite(value, 0.5)
    if 0 < x < SL_TP_MIN:
        return snap_ratio(x, SL_THIN_MIN, SL_TP_MIN, SL_THIN_STEP)
    return snap_ratio(value)


# owner 2026-12-18 ("for the micro steps the SL ratio can go up to 3.5"): an explicit per-entry SL list (indicationConfigs / signalConfigs
# `slRatios`) may ask up to 3.5 by 0.25, the same ceiling as slMaxByRange; the shipped global grid (protection-policy slTpRatios) is unchanged.
SL_LIST_MAX = 3.5


def snap_sl_list_ratio(value: Any) -> float:
    """snap_sl_ratio for an explicit SL list: the same grid and thin ratios, extended by 0.25 steps up to SL_LIST_MAX."""
    x = finite(value, 0.5)
    if x <= SL_TP_MAX + 1e-9:
        return snap_sl_ratio(value)
    return snap_ratio(x, SL_TP_MIN, SL_LIST_MAX, SL_TP_STEP)


GATE_MIN_PF_DEFAULT = 1.25   # base gate: net PF must stay above this (every module reads this one constant)
MIN_PF_FLOOR = 1.02          # no validation gate asks less than this net PF, whatever is configured (owner 2026-11-03: 1.02, was 1.05; Micro windows the same)
# The one definition of the minimum PF by window size and of the Signals floor. SetBook (the engine's defaults and the overlay parse), the
# regression pin and the docs read these; the desk (src/lib/config-model.ts PF_TYPE_DEFAULTS) and the shipped overlays/presets carry copies that
# the check gates.pf-defaults-match-every-shipped-overlay holds equal to this table. Where an older note and this table disagree, the higher
# value stands (Minimal 1.10, Short 1.15; the 2026-10-29 note said 1.08 / 1.12).
PF_BY_SIZE_DEFAULTS = {"minPfMicro": 1.02, "minPfMinimal": 1.10, "minPfShort": 1.15, "minPfMedium": 1.25, "minPfLong": 1.5, "minPfSignals": 2.2}
PF_SIZE_BOUNDS_DEFAULT = {"minPfMicroN": 5, "minPfMinimalN": 10, "minPfShortN": 20, "minPfMediumN": 35}


def normalize_cost_pct(value: Any, default: float = POSITION_COST_PCT_DEFAULT) -> float:
    """PositionCost in PERCENT (0.15 = 0.15%). A negative or non-finite value falls back to the default.
    There is no magnitude guessing: 3 means 3%, never 0.03%."""
    x = finite(value, default)
    return x if x >= 0 else default


def cost_as_frac(cost_pct: float = POSITION_COST_PCT_DEFAULT) -> float:
    """PositionCost as a fraction. Input is always PERCENT: 0.15 → 0.0015, 0.04 → 0.0004.
    (The old rule read any value <= 0.05 as a fraction, so 0.04% was charged as 4%.)"""
    c = max(0.0, finite(cost_pct, POSITION_COST_PCT_DEFAULT))
    return c / 100.0


def net_pnl_pct(pnl_pct: float, cost_pct: float = POSITION_COST_PCT_DEFAULT) -> float:
    """Gross price-move fraction minus one PositionCost."""
    return finite(pnl_pct) - cost_as_frac(cost_pct)


def net_pnl_usdt(pnl_pct: float, qty: float, entry: float, cost_pct: float = POSITION_COST_PCT_DEFAULT) -> float:
    """USDT result after deducting PositionCost from the gross move."""
    notion = max(0.0, finite(qty) * finite(entry))
    return notion * net_pnl_pct(pnl_pct, cost_pct)


def row_net_pnl_pct(row: Any, cost_pct: float = POSITION_COST_PCT_DEFAULT) -> float:
    """Recorded execution net is immutable; paper/legacy rows use one allowance.
    Never infer net from the ambiguous USDT pnl field or deduct fees twice.
    """
    get = row.get if isinstance(row, dict) else lambda k: getattr(row, k, None)
    raw = get("net_pnl_pct")
    try:
        net = float(raw)
        if math.isfinite(net):
            return net
    except (TypeError, ValueError, OverflowError):
        pass
    return net_pnl_pct(get("pnl_pct"), cost_pct)


def signed_result_r(pnl_pct: float, cost_pct: float = POSITION_COST_PCT_DEFAULT) -> float:
    """pnl_pct is a fraction (0.001 = 0.10%). Cost is a percent (0.15)."""
    cost = max(1e-9, finite(cost_pct, POSITION_COST_PCT_DEFAULT))
    gross_move_pct = finite(pnl_pct) * 100.0
    return (gross_move_pct - cost) / cost


def ratio_from_r(signed_r: float) -> float:
    return RATIO_BASE + finite(signed_r) * RATIO_SCALE


def r_from_ratio(ratio: float) -> float:
    return (finite(ratio, RATIO_BASE) - RATIO_BASE) / RATIO_SCALE


def net_move_pct(ratio: float, cost_pct: float) -> float:
    return finite(cost_pct) * r_from_ratio(ratio)


def gross_move_pct(ratio: float, cost_pct: float) -> float:
    cost = max(0.0, finite(cost_pct))
    return cost + net_move_pct(ratio, cost)


def _pnl_pct_of(row: Any) -> Optional[float]:
    """The row's pnl_pct as a finite float, or None when it is missing or not a number."""
    raw = row.get("pnl_pct") if isinstance(row, dict) else getattr(row, "pnl_pct", None)
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def pf_evidence(gain: float, loss: float, count: int) -> Dict[str, Any]:
    """Display evidence, separate from the legacy no-loss gate sentinel (99)."""
    return {"netGain": gain, "netLoss": loss, "pfFinite": gain / loss if loss > 0 else None,
            "pfState": "empty" if count == 0 else "finite" if loss > 0 else "no-loss" if gain > 0 else "flat"}


def last_n_cost_pf(
    rows: Sequence[Any],
    n: int = LAST_N_DEFAULT,
    cost_pct: float = POSITION_COST_PCT_DEFAULT,
    scan_all: bool = True,
) -> Dict[str, Any]:
    """The net PF and the figures of the newest n measurable closes of rows. scan_all (default): every row is read, so `skipped` counts all the rows without a finite
    pnl_pct. scan_all False (the scoring pass, which never reads `skipped`): the rows are read from the end until n measurable ones are found, the same window
    without touching the rest of a long tape; `skipped` then counts only the rows met on the way."""
    # a row without a finite pnl_pct is not a close we can measure: it is skipped and counted, never read as a loss
    need = max(1, int(n))
    if scan_all:
        valid = [(r, v) for r, v in ((r, _pnl_pct_of(r)) for r in rows) if v is not None]
        skipped = len(list(rows)) - len(valid)
        window = valid[-need:]
    else:
        window, skipped = [], 0
        for r in reversed(rows):
            v = _pnl_pct_of(r)
            if v is None:
                skipped += 1
                continue
            window.append((r, v))
            if len(window) >= need:
                break
        window.reverse()
    rs: List[float] = []
    gp = gl = 0.0
    for _row, pnl_pct in window:
        net = row_net_pnl_pct(_row, cost_pct)
        rs.append(net / max(1e-9, cost_as_frac(cost_pct)))
        # net PF from the gross fraction less one PositionCost: unit-safe, never the USDT pnl field
        if net > 0:
            gp += net
        elif net < 0:
            gl += abs(net)
    net_sum_pct = 100.0 * (gp - gl)       # the window's net result, the sum over its positions (percent of one position): the same net the PF divides
    count = len(rs)
    avg_r = sum(rs) / count if count else 0.0
    ratio = ratio_from_r(avg_r) if count else RATIO_BASE
    # PF neutral = 1 (owner 2026-11-03): a window of closes that all net exactly zero is neither a gain nor a loss and reads 1.0; an empty window 0
    pf = (gp / gl) if gl > 0 else (99.0 if gp > 0 else (1.0 if count else 0.0))
    # pf = net profit factor (the one decision and display PF); ratio = 1 + 0.10 x avgR (display only, never a PF)
    return {
        "n": float(n),
        "count": float(count),
        "avgR": round(avg_r, 4),
        "ratio": round(ratio, 4),
        "pf": round(pf, 4),
        **pf_evidence(gp, gl, count),
        "costPct": float(cost_pct),
        "netPct": round(net_sum_pct / count, 4) if count else 0.0,  # measured net, also correct when the allowance is zero
        "grossPct": round(100 * sum(v for _, v in window) / count, 4) if count else 0.0,
        "averageCostPct": round(100 * sum(v - row_net_pnl_pct(r, cost_pct) for r, v in window) / count, 6) if count else 0.0,
        "netSumPct": round(net_sum_pct, 4),
        "skipped": float(skipped),
    }


def clamp_pct(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def resolve_sl_tp(
    *,
    base_sl: float,
    base_tp: float,
    sl_min: float,
    sl_max: float,
    tp_min: float,
    tp_max: float,
    ind_sl: float = 0.0,
    ind_tp: float = 0.0,
    cost_pct: float = POSITION_COST_PCT_DEFAULT,
    tp_cost_ratio: float = 5.0,
    sl_to_tp: float = 0.5,
    rr: float = 1.8,
    bind_sl_to_tp: bool = True,
    min_sl_distance_pct: float = MIN_SL_DISTANCE_PCT_DEFAULT,
) -> tuple[float, float, str]:
    """Return SL/TP as fractions. TP is primary; SL = TP × snapped ratio."""
    ratio = snap_ratio(sl_to_tp)
    cost_tp = max(tp_min, (cost_pct * tp_cost_ratio) / 100.0)
    if ind_tp > 0:
        tp = clamp_pct(ind_tp, tp_min, tp_max)
        src = "indication"
    elif base_tp > 0:
        tp = clamp_pct(base_tp, tp_min, tp_max)
        src = "overlay"
    else:
        tp = clamp_pct(cost_tp, tp_min, tp_max)
        src = "cost"
    floor = sl_floor_frac(cost_pct, min_distance_pct=min_sl_distance_pct)
    if bind_sl_to_tp:
        sl = max(floor, clamp_pct(tp * ratio, sl_min, sl_max))   # never under PositionCost + SL_MIN_STEPS steps
        src = f"{src}:r{ratio:.2f}"
        return sl, tp, src
    cost_sl = max(sl_min, cost_tp * ratio)
    sl, chosen_tp = cost_sl, cost_tp
    if ind_sl > 0 and ind_tp > 0:
        sl = clamp_pct(ind_sl, sl_min, sl_max)
        chosen_tp = clamp_pct(ind_tp, tp_min, tp_max)
        src = "indication"
    else:
        sl = clamp_pct(base_sl if base_sl > 0 else cost_sl, sl_min, sl_max)
        chosen_tp = clamp_pct(base_tp if base_tp > 0 else cost_tp, tp_min, tp_max)
        src = "overlay"
    sl = max(floor, sl)
    return sl, chosen_tp, src


if __name__ == "__main__":
    assert abs(signed_result_r(0.003, 0.15) - 1.0) < 1e-9
    assert abs(ratio_from_r(1.0) - 1.10) < 1e-9
    assert abs(ratio_from_r(0.0) - 1.00) < 1e-9
    assert abs(cost_as_frac(0.15) - 0.0015) < 1e-12
    assert abs(cost_as_frac(0.04) - 0.0004) < 1e-12
    assert abs(cost_as_frac(0.0015) - 0.000015) < 1e-12
    assert abs(net_pnl_pct(0.003, 0.15) - 0.0015) < 1e-12
    assert abs(net_pnl_usdt(0.003, 1.0, 100.0, 0.15) - 0.15) < 1e-9
    rows = [{"pnl_pct": 0.003, "pnl": 1.0}] * 15
    got = last_n_cost_pf(rows, 15, 0.15)
    assert abs(got["ratio"] - 1.10) < 1e-6, got
    sl, tp, src = resolve_sl_tp(
        base_sl=0.0048, base_tp=0.0075,
        sl_min=0.002, sl_max=0.012, tp_min=0.0035, tp_max=0.024,
        cost_pct=0.15, tp_cost_ratio=5, sl_to_tp=0.64,
    )
    assert src.endswith("r0.75") and abs(tp - 0.0075) < 1e-9
    assert abs(sl - 0.0075 * 0.75) < 1e-9, (sl, tp, src)
    sl15, tp15, src15 = resolve_sl_tp(
        base_sl=0.0048, base_tp=0.0075,
        sl_min=0.002, sl_max=0.02, tp_min=0.0035, tp_max=0.024,
        sl_to_tp=1.5,
    )
    assert abs(sl15 - 0.0075 * 1.5) < 1e-9 and sl15 > tp15
    assert abs(snap_ratio(0.64) - 0.75) < 1e-9
    print("position_cost ok", got, src, src15)


def overall_validation_n(ov: Any) -> int:
    """The overall validation's last N: the Base gate window every Set is judged on (setGateWindow, 1..200, default 50)."""
    try:
        n = int((ov or {}).get("setGateWindow") or OVERALL_N_DEFAULT)
    except (TypeError, ValueError):
        n = OVERALL_N_DEFAULT
    return max(1, min(200, n))


def window_n(ov: Any, *keys: str, fallback: Optional[int] = None) -> int:
    """The last N a secondary validation reads (pfWindow, setPfWindow, exitPfWindow, dcaPfWindow, slToTpRecalcN, trailRecalcN).
    windowsLinked (default on): it is the overall validation's last N, so every validation judges the same stretch of orders.
    Off: the first of the keys that is set is its own N, never below MIN_VALIDATION_N; none set takes the fallback, then the overall N."""
    ov = ov or {}
    overall = overall_validation_n(ov)
    if ov.get("windowsLinked", True):
        return overall
    for k in keys:
        try:
            v = int(ov.get(k) or 0)
        except (TypeError, ValueError):
            v = 0
        if v > 0:
            return max(MIN_VALIDATION_N, v)
    return max(MIN_VALIDATION_N, int(fallback)) if fallback else overall


def pf_floor(v: Any, default: float = GATE_MIN_PF_DEFAULT) -> float:
    """A configured minimum PF, never under MIN_PF_FLOOR (a missing or broken value is the default)."""
    try:
        x = float(v) if v is not None else float(default)
    except (TypeError, ValueError):
        x = float(default)
    return max(MIN_PF_FLOOR, x)


def base_min_pf(ov: Any) -> float:
    """The Base gate's minimum PF (setMinPf, default GATE_MIN_PF_DEFAULT, at least MIN_PF_FLOOR): the one value every validation gate uses."""
    return pf_floor((ov or {}).get("setMinPf"))


def gate_min_pf(ov: Any, *own_keys: str) -> float:
    """The minimum PF of a validation gate (Real, Exit, DCA, Block, the coordinator). minPfLinked (default on): the Base gate's value, so
    every gate asks the same PF. Off: the first of own_keys that is set, else the Base value."""
    ov = ov or {}
    if ov.get("minPfLinked", True):
        return base_min_pf(ov)
    for k in own_keys:
        try:
            v = float(ov.get(k) or 0)
        except (TypeError, ValueError):
            v = 0.0
        if v > 0:
            return pf_floor(v)
    return base_min_pf(ov)
