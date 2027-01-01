#!/usr/bin/env python3
"""Progressive Set evaluation and selection on top of strategy_core.

evaluate() is a pure function of candles + config: the engine runs it in a
worker process, the portfolio simulator (scripts/sim/portfolio.py) calls the
same function at each decision time. So what was simulated is what trades.

Exit ranges Short / Medium / Long (by TP step) are coordinated separately:
each has its own PF floor and its own best Sets per lane.

Stages (each Set, each window judged independently):
  - Base: at least `baseCloses` closes, net positive over the long window
  - Main: every last-N window (default 10 / 25 / 50 closes) ratio >= floor
  - Real: long window PF >= the range's floor, at least `subShare` of its four
    quarters positive and at least `minGreen` of its active hours positive
  - Exec: the best Sets of every (lane, range) by lcb x (0.5 + green hours)
Nothing is ever blocked for good: every Set is re-simulated from candles at
every evaluation, so a Set that recovers is validated again by itself.

Block "Overall": each relation (Config, Overall, Symbol, Direction,
Indication, Type) is judged independently on its own last-N closes; every
passing relation stacks one volume increment.
"""
from __future__ import annotations

import time
from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

import strategy_core as sc
import ind_ported  # after strategy_core, which loads it at its end

RELATIONS = ("config", "overall", "symbol", "direction", "indication", "type")
HOUR_MS = 3_600_000


# Below PF 1 both in the 10-day pretest (15 coins) and in the following month
# (30 coins), 0.1% cost. Off by default; list them in coreIndications to re-run.
DISABLED_INDICATIONS = frozenset((
    "active", "apz", "bb", "direction", "direction-fast", "direction-slow", "ema-50-100", "ema-9-21", "frama",
    "laguerre", "macd", "move-2", "pulse", "rsimom-14-20", "rsimom-14-25", "rsimom-21-25", "sar", "ultimate",
))


@dataclass
class CoreConfig:
    enabled: bool = True
    cost: float = sc.COST_DEFAULT
    lanes: Tuple[int, ...] = sc.LANES
    indications: Tuple[str, ...] = tuple(i for i in sc.INDICATIONS if i not in DISABLED_INDICATIONS)
    modes: Tuple[str, ...] = sc.MODES
    min_step: int = 1
    steps: Tuple[int, ...] = sc.STEPS_DEFAULT
    sl_ratios: Tuple[float, ...] = (0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0)  # each step takes the two widest its cap allows
    # (highest TP step, widest SL:TP ratio): falls as the step rises; much tighter caps lost in the week replay
    sl_caps: Tuple[Tuple[int, float], ...] = ((6, 3.0), (12, 2.5), (21, 2.0), (40, 1.5), (999, 1.0))
    trails: Tuple[str, ...] = ("a", "b")  # fixed TP/SL ("off") and trail-only lost in simulation
    history_min: int = 7200  # 5 days of 1m candles
    refresh_s: int = 600
    windows: Tuple[Tuple[int, float], ...] = ((10, 1.15), (25, 1.15), (50, 1.1))
    long_hours: int = 72
    # (name, first step, last step, long-window PF floor)
    ranges: Tuple[Tuple[str, int, int, float], ...] = (("micro", 1, 3.5, 1.27), ("short", 4, 6, 1.20), ("medium", 8, 15, 1.25), ("long", 21, 70, 1.30))
    sub_share: float = 0.5
    min_green: float = 0.5
    base_closes: int = 25
    top_per_range: int = 8  # best streams per (lane, range)
    max_sl: float = 0.04  # widest stop a lot may carry
    max_lots: int = 0  # 0 = as many as the account can protect
    trail_min_step: int = 4  # trailing exits only from this TP step up
    top_per_step: int = 2  # best streams per (lane, TP step)
    auto_pf: bool = True  # each TP step picks its own PF floor from forward results
    auto_hours: int = 24  # the newest hours used as that forward sample
    auto_min_pf: float = 1.05  # a step with no floor reaching this forward PF is off
    max_ddt_h: float = 0.0  # longest time a Set's tape may stay under its peak (0 = any)
    block_performing: float = 0.0  # Block levels add volume only while their results reach this PF (0 = all)
    auto_min_trades: int = 40
    split_sides: bool = True  # long and short of a config are separate Sets
    pauses: bool = True  # each selected Set picks a pause after lost / won trades
    refresh_closes: int = 25  # re-evaluate only after this many own closes (at most 4x refresh_s)
    # Axis: a Set takes a new position only while its newest outcomes allow it
    axis_enabled: bool = True
    axis_last: int = 4  # 0 = that axis off
    axis_prev: int = 12
    axis_cont: int = 8  # open positions of one Set across coins (half while its last axis is weak)
    axis_pause: int = 8  # this many losses in a row stop it until fresh results
    axis_min_pf: float = 1.0
    # short TP steps lose after costs except for these (scripts/sim/research_steps.py)
    # Micro: thin RSI / PSAR / ADX settings, traded only on TP steps up to this
    micro_step_max: float = 3.5  # 0 = off
    # Micro's own Base floor; with the trend check 1.27 read best on the worst
    # of three periods (below 1 only helped without the check)
    micro_base_pf: float = 1.27
    # small TP steps on short lanes only trade with the trend of these timeframes
    confirm_tfs: Tuple[int, ...] = (5, 15, 60)  # () = off
    confirm_step_max: int = 8
    confirm_lane_max: int = 15
    micro_lanes: Tuple[int, ...] = (1, 5)
    micro_indications: Tuple[str, ...] = tuple(ind_ported.MICRO)
    short_step_max: int = 6  # 0 = no restriction
    short_lanes: Tuple[int, ...] = (60,)
    short_indications: Tuple[str, ...] = ("ema-50-100", "rsimom-10-25", "rsimom-14-25", "rsimom-21-25", "break-20")
    # Exec End: lanes (window, pause, next) on each Set's own results, every one
    # parallel (branch Stable-02-01-03#). Empty = the Exec stage alone decides.
    exec_end: Tuple[Tuple[int, int, int], ...] = ()
    exec_min_pf: float = 1.0
    exec_volume_max: int = 1  # volume per open lane, up to this many
    stage_forward: bool = False  # reports only: what each stage earned afterwards
    block_min_gate: int = 0  # entries need at least this many Block levels (0 = volume only)
    block_enabled: bool = True
    block_auto: bool = False
    block_overall: bool = True
    relate_overall: bool = False
    relate_min_pf: float = 1.27
    relate_samples: int = 30
    relate_stride: int = 8
    relate_budget: float = .15
    axis_windows: Tuple[int,...] = ()
    block_risk_adjust: bool = False
    block_local_n: int = 0
    block_cold_pf: float = 2.
    block_samples: int = 30
    block_counts: Tuple[int,...] = (1,2,3,4,5,6)
    block_window: int = 10
    block_ratio: float = 0.25
    block_unconfirmed: float = 1.
    block_period_risk: bool = False
    block_step_periods: bool = False
    block_stress_bps: float = 0.
    strategy_edge_stress_bps: float = 0.
    block_complete_groups: bool = False
    block_min_level: int = 3
    block_max_mult: float = 2.5

    @staticmethod
    def from_overlay(ov: Dict[str, Any]) -> "CoreConfig":
        c = CoreConfig()

        def num(key, default, lo, hi, cast=float):
            try:
                return cast(max(lo, min(hi, cast(ov.get(key, default)))))
            except Exception:
                return default

        def pick(key, default, allowed):
            raw = ov.get(key)
            if not isinstance(raw, (list, tuple)):
                return default
            got = tuple(x for x in raw if x in allowed)
            return got or default

        c.enabled = bool(ov.get("coreEnabled", True))
        cost = num("positionCostPct", 0.1, 0.0, 2.0)
        c.cost = max(0.0002, cost / 100.0 if cost > 0.01 else cost)
        c.lanes = pick("coreLanes", c.lanes, sc.LANES)
        c.indications = pick("coreIndications", c.indications, sc.INDICATIONS)
        c.modes = pick("coreModes", c.modes, sc.MODES)
        c.min_step = num("coreMinStep", c.min_step, 1, 60, int)
        raw_steps = ov.get("coreSteps")
        if isinstance(raw_steps, list) and raw_steps:
            # whole steps stay ints, so their Set ids do not change
            got = {max(1.0, min(70.0, round(float(x) * 2) / 2)) for x in raw_steps}
            c.steps = tuple(sorted(int(x) if x == int(x) else x for x in got))
        c.micro_step_max = num("coreMicroStepMax", c.micro_step_max, 0, 8)
        c.micro_base_pf = num("coreMicroBasePf", c.micro_base_pf, 0.3, 1.5)
        tfs = ov.get("coreConfirmTfs")
        if isinstance(tfs, list):  # [] = no confirmation
            c.confirm_tfs = tuple(sorted(int(x) for x in tfs if int(x) in (1, 2, 5, 15, 30, 60, 240)))
        c.confirm_step_max = num("coreConfirmStepMax", c.confirm_step_max, 0, 70, int)
        caps = ov.get("coreSlCaps")
        if isinstance(caps, list):  # [] = no cap
            c.sl_caps = tuple(sorted((int(a), float(b)) for a, b in caps))
        raw_r = ov.get("coreSlRatios")
        if isinstance(raw_r, list) and raw_r:
            c.sl_ratios = tuple(sorted({round(max(0.3, min(3.0, float(x))), 1) for x in raw_r}))
        c.trails = pick("coreTrails", c.trails, sc.TRAILS)
        c.history_min = num("coreHistoryMin", c.history_min, 720, 20160, int)
        c.refresh_s = num("coreRefreshS", c.refresh_s, 60, 3600, int)
        raw_w = ov.get("coreWindows")
        if isinstance(raw_w, list) and raw_w:
            c.windows = tuple((max(3, min(200, int(n))), max(0.5, min(3.0, float(p)))) for n, p in raw_w)
        c.long_hours = num("coreLongHours", c.long_hours, 6, 336, int)
        raw_g = ov.get("coreRanges")
        if isinstance(raw_g, list) and raw_g:
            c.ranges = tuple((str(n), float(a), float(z), max(0.5, min(5.0, float(p)))) for n, a, z, p in raw_g)
        c.min_green = num("coreMinGreen", c.min_green, 0.0, 1.0)
        c.base_closes = num("coreBaseCloses", c.base_closes, 5, 500, int)
        c.sub_share = num("coreSubShare", c.sub_share, 0.0, 1.0)
        c.top_per_range = num("coreTopPerRange", c.top_per_range, 1, 200, int)
        c.max_sl = num("coreMaxSlPct", c.max_sl * 100, 0.3, 30.0) / 100.0
        c.max_lots = num("coreMaxLots", c.max_lots, 0, 10000, int)
        c.trail_min_step = num("coreTrailMinStep", c.trail_min_step, 1, 60, int)
        c.top_per_step = num("coreTopPerStep", c.top_per_step, 1, 50, int)
        c.auto_pf = bool(ov.get("coreAutoPf", True))
        c.auto_hours = num("coreAutoHours", c.auto_hours, 4, 96, int)
        c.auto_min_pf = num("coreAutoMinPf", c.auto_min_pf, 0.8, 3.0)
        c.max_ddt_h = num("coreMaxDdtHours", c.max_ddt_h, 0.0, 720.0)
        c.block_performing = num("coreBlockPerforming", c.block_performing, 0.0, 3.0)
        c.auto_min_trades = num("coreAutoMinTrades", c.auto_min_trades, 10, 5000, int)
        c.split_sides = bool(ov.get("coreSplitSides", True))
        c.pauses = bool(ov.get("corePauses", True))
        c.refresh_closes = num("coreRefreshCloses", c.refresh_closes, 0, 1000, int)
        c.axis_enabled = bool(ov.get("coreAxisEnabled", True))
        for attr, name, hi in (("axis_last", "Last", 12), ("axis_prev", "Prev", 40), ("axis_cont", "Cont", 500), ("axis_pause", "Pause", 40)):
            if not ov.get(f"axis{name}Enabled", True):
                setattr(c, attr, 0)
            else:
                setattr(c, attr, num(f"axis{name}MaxWindow", getattr(c, attr), 1, hi, int))
        c.axis_min_pf = num("coreAxisMinPf", c.axis_min_pf, 0.8, 2.0)
        c.short_step_max = num("coreShortStepMax", c.short_step_max, 0, 20, int)
        c.short_lanes = pick("coreShortLanes", c.short_lanes, sc.LANES)
        c.short_indications = pick("coreShortIndications", c.short_indications, sc.INDICATIONS)
        raw_end = ov.get("coreExecEnd")
        if isinstance(raw_end, dict) and raw_end.get("enabled") is True:
            def ints(key: str, lo: int, hi: int, default: int) -> List[int]:
                raw = raw_end.get(key)
                got = sorted({int(x) for x in raw if lo <= int(x) <= hi}) if isinstance(raw, (list, tuple)) else []
                return got or [default]
            c.exec_end = tuple((w, p, n) for w in ints("windows", 1, 50, 20) for p in ints("pause", 0, 8, 0) for n in ints("next", 1, 8, 1))
        c.exec_min_pf = num("coreExecMinPf", c.exec_min_pf, 0.8, 3.0)
        c.exec_volume_max = num("coreExecVolumeMax", c.exec_volume_max, 1, 20, int)
        c.block_min_gate = num("coreBlockMinGate", c.block_min_gate, 0, 6, int)
        c.block_enabled = bool(ov.get("coreBlockEnabled", True))
        c.block_period_risk = bool(ov.get("coreBlockPeriodRisk", False))
        c.block_step_periods = bool(ov.get("coreBlockStepPeriods", False))
        c.block_stress_bps = num("coreBlockStressBps", c.block_stress_bps, 0., 20.)
        c.strategy_edge_stress_bps = num("coreStrategyEdgeStressBps", c.strategy_edge_stress_bps, 0., 20.)
        c.block_auto = bool(ov.get("coreBlockAuto", False))
        c.block_overall = bool(ov.get("coreBlockOverall", True))
        c.relate_overall = bool(ov.get("coreRelateOverall", False))
        c.relate_min_pf = num("coreRelateMinPf", c.relate_min_pf, 1., 5.)
        c.relate_samples = num("coreRelateSamples", c.relate_samples, 10, 100, int)
        c.relate_stride = num("coreRelateRecalc", c.relate_stride, 1, 25, int)
        c.relate_budget = num("coreRelateBudget", c.relate_budget, 0., 1.)
        if ov.get("coreAxisWindows"):
            c.axis_windows = tuple(dict.fromkeys(int(n) for n in pick("coreAxisWindows", (4,), range(2, 61))))
        c.block_risk_adjust = bool(ov.get("coreBlockRiskAdjust", False))
        c.block_local_n = num("coreBlockLocalN", c.block_local_n, 0, 60, int)
        c.block_cold_pf = num("coreBlockColdPf", c.block_cold_pf, 1., 10.)
        c.block_samples = num("coreBlockSamples", c.block_samples, 10, 200, int)
        c.block_counts = tuple(dict.fromkeys(int(n) for n in pick("coreBlockCounts", c.block_counts, range(1, 13))))
        c.block_window = num("coreBlockWindow", c.block_window, 3, 100, int)
        c.block_complete_groups = bool(ov.get("coreBlockCompleteGroups", False))
        c.block_unconfirmed = num("coreBlockUnconfirmed", c.block_unconfirmed, .1, 1.)
        c.block_ratio = num("coreBlockRatio", c.block_ratio, 0.0, 2.0)
        c.block_min_level = num("coreBlockMinLevel", c.block_min_level, 1, len(RELATIONS), int)
        c.block_max_mult = num("coreBlockMaxMult", c.block_max_mult, 1.0, 5.0)
        return c

    def trades(self, ind: str, lane: int, step: int) -> bool:
        """Which indication may trade which TP step on which lane."""
        if ind in self.micro_indications:
            return step <= self.micro_step_max and lane in self.micro_lanes
        return step > self.short_step_max or lane in self.short_lanes and ind in self.short_indications

    def confirm(self, lane: int, step: int) -> Tuple[int, ...]:
        """The timeframes that have to agree with a signal of this lane and TP step."""
        return self.confirm_tfs if step <= self.confirm_step_max and lane <= self.confirm_lane_max else ()

    def ratios_for(self, step: int) -> Tuple[float, ...]:
        """The SL:TP ratios this TP step trades."""
        if not self.sl_caps:
            return self.sl_ratios
        cap = next((c for top, c in self.sl_caps if step <= top), self.sl_caps[-1][1])
        fit = tuple(r for r in self.sl_ratios if r <= cap + 1e-9)
        return fit[-2:] if fit else (cap,)

    def range_of(self, step: int) -> Optional[Tuple[str, float]]:
        for name, first, last, pf in self.ranges:
            if first <= step <= last:
                return name, pf
        return None

    def grid(self, lane: int) -> List[sc.ExitSpec]:
        trails = tuple(self.trails)
        micro = self.micro_step_max and lane in self.micro_lanes
        if (micro or self.short_step_max and lane in self.short_lanes) and "off" not in trails:
            trails += ("off",)  # the proven short-TP configs also use fixed TP/SL
        specs = sc.exit_grid(lane, self.steps, self.sl_ratios, trails, self.min_step)
        allowed = {step: self.ratios_for(step) for step in self.steps}
        specs = [s for s in specs if s.sl_ratio in allowed[s.step]]
        return [s for s in specs if s.fracs(self.cost)[1] <= self.max_sl + 1e-9 and self.range_of(s.step)
                and (s.trail == "off" or s.step >= self.trail_min_step)
                and (s.trail in self.trails or s.step <= self.short_step_max)]


@dataclass
class ValidSet:
    id: str
    ind: str
    lane: int
    mode: str
    spec: str
    step: int
    tp: float
    sl: float
    arm: float
    give: float
    hold_min: int
    score: float
    n: int
    pf_long: float
    avg_long: float
    windows: Dict[str, float] = field(default_factory=dict)
    range: str = ""
    green: float = 0.0  # share of its active hours that were positive
    side: int = 0  # +1 long only, -1 short only, 0 both
    pfn: Dict[int, float] = field(default_factory=dict)  # PF of the newest N closes
    pause_lost: int = 0
    pause_won: int = 0
    # recent closes for the Block relations: (exit_ms, symbol, dir, net)
    tape: List[Tuple[int, str, int, float]] = field(default_factory=list)


@dataclass
class Result:
    at_ms: int = 0
    took_ms: float = 0.0
    symbols: int = 0
    sets_total: int = 0
    sets_traded: int = 0  # sets with at least one close
    passed: int = 0
    valid: List[ValidSet] = field(default_factory=list)
    lanes: Dict[str, Dict[str, float]] = field(default_factory=dict)
    fails: Dict[str, int] = field(default_factory=dict)
    # range -> stage -> {sets, pf (average long-window PF of those Sets)}
    stages: Dict[str, Dict[str, Dict[str, float]]] = field(default_factory=dict)
    # TP step -> {floor, pf, n, on}: the step's own floor and its forward result
    auto: Dict[int, Dict[str, float]] = field(default_factory=dict)
    # what would trade on the fixed range floors alone (for comparison)
    fixed: List[ValidSet] = field(default_factory=list)
    # stage -> (sets, closes, gp, gl) over the last auto_hours, staged before them
    forward: Dict[str, List[float]] = field(default_factory=dict)


def _pf(gp: float, gl: float) -> float:
    return gp / gl if gl > 0 else (99.0 if gp > 0 else 0.0)


AUTO_FLOORS = (1.0, 1.15, 1.3, 1.5, 2.0, 3.0)
AUTO_SAMPLES = (20, 40, 80)  # how many of a Set's newest closes its PF is read from
HOLD_FACTORS = (0.5, 1.0, 2.0)  # max hold time choices around the lane/step default


def sample_pf(net: np.ndarray, n: int) -> Optional[float]:
    """PF of the newest n closes, None while there are fewer."""
    if len(net) < n:
        return None
    w = net[-n:]
    up = float(w[w > 0].sum())
    return _pf(up, up - float(w.sum()))


def _auto_add(acc: Dict[int, np.ndarray], cfg: "CoreConfig", step: int, ex: np.ndarray, net: np.ndarray, now_ms: int) -> None:
    """Judge a Set as it stood `auto_hours` ago and record what it did since,
    under every (sample count, floor) it passed then."""
    cut = now_ms - cfg.auto_hours * HOUR_MS
    z = int(np.searchsorted(ex, cut, side="right"))
    if z < cfg.base_closes or z >= len(ex):
        return
    lo = int(np.searchsorted(ex, cut - cfg.long_hours * HOUR_MS, side="right"))
    if z - lo < 5 or float(net[lo:z].sum()) <= 0:
        return
    for n, floor in cfg.windows:
        if sc.cts_ratio(float(net[max(0, z - n):z].mean()), cfg.cost) < floor:
            return
    fwd = net[z:]
    up, down = float(fwd[fwd > 0].sum()), float(-fwd[fwd < 0].sum())
    row = acc.get(step)
    if row is None:
        row = acc[step] = np.zeros((len(AUTO_SAMPLES), len(AUTO_FLOORS), 3))
    for k, samples in enumerate(AUTO_SAMPLES):
        pf = sample_pf(net[:z], samples)
        if pf is None:
            continue
        for i, f in enumerate(AUTO_FLOORS):
            if pf >= f:
                row[k, i] += (up, down, len(fwd))


def auto_floors(acc: Dict[int, np.ndarray], cfg: "CoreConfig") -> Dict[int, Dict[str, float]]:
    """Each TP step's own (sample count, floor): the pair whose Sets did best
    forward. Longer samples and lower floors win ties (more evidence)."""
    out: Dict[int, Dict[str, float]] = {}
    for step, row in acc.items():
        best = None
        for k, samples in enumerate(AUTO_SAMPLES):
            for i, f in enumerate(AUTO_FLOORS):
                gp, gl, n = row[k, i]
                if n >= cfg.auto_min_trades:
                    pf = _pf(float(gp), float(gl))
                    if best is None or pf > best[1] + 1e-9 or (abs(pf - best[1]) <= 1e-9 and samples > best[3]):
                        best = (f, pf, int(n), samples)
        if best:
            out[step] = {"floor": best[0], "samples": best[3], "pf": round(min(best[1], 99.0), 3), "n": best[2],
                         "on": bool(best[1] >= cfg.auto_min_pf)}
    return out


STAGE_ORDER = {"base": 1, "main": 2, "real": 3}


def passes_auto(pfn: Dict[int, float], rule: Dict[str, float]) -> bool:
    got = pfn.get(int(rule["samples"]))
    return got is not None and got >= rule["floor"]


def _stage_forward(acc: Dict[str, List[float]], cfg: CoreConfig, ex: np.ndarray, net: np.ndarray,
                   now_ms: int, floor_pf: float) -> None:
    """Stage a Set as it stood `auto_hours` ago, then add up what it did since."""
    cut = now_ms - cfg.auto_hours * HOUR_MS
    z = int(np.searchsorted(ex, cut, side="right"))
    if z == 0 or z >= len(ex):
        return
    bad, st = judge(ex[:z], net[:z], cfg, cut, floor_pf)
    fwd = net[z:]
    up, down = float(fwd[fwd > 0].sum()), float(-fwd[fwd < 0].sum())
    reached = 4 if bad is None else st["reached"]
    for i, stage in enumerate(("base", "main", "real", "exec")):
        if reached > i:
            row = acc.setdefault(stage, [0.0, 0.0, 0.0, 0.0])
            row[0] += 1
            row[1] += len(fwd)
            row[2] += up
            row[3] += down
    row = acc.setdefault("all", [0.0, 0.0, 0.0, 0.0])
    row[0] += 1
    row[1] += len(fwd)
    row[2] += up
    row[3] += down


def drawdown_hours(ex: np.ndarray, net: np.ndarray, now_ms: int) -> float:
    """Longest time the running result stayed under an earlier peak."""
    total = peak = worst = 0.0
    since = None
    for t, x in zip(ex.tolist(), net.tolist()):
        total += x
        if total >= peak - 1e-12:
            if since is not None:
                worst = max(worst, t - since)
            peak, since = total, None
        elif since is None:
            since = t
    if since is not None:
        worst = max(worst, now_ms - since)
    return worst / HOUR_MS


def judge(ex: np.ndarray, net: np.ndarray, cfg: CoreConfig, now_ms: int, floor_pf: float, base_pf: float = 1.0) -> Tuple[Optional[str], Dict[str, Any]]:
    """One tape (closes sorted by exit) against every gate: (failed gate, figures)."""
    long_ms = cfg.long_hours * HOUR_MS
    lo = int(np.searchsorted(ex, now_ms - long_ms, side="right"))
    w = net[lo:].astype(np.float64)
    gp, gl = float(w[w > 0].sum()), float(-w[w < 0].sum())
    st: Dict[str, Any] = {"gp": gp, "gl": gl, "reached": 0, "pf": _pf(gp, gl)}
    if len(ex) < cfg.base_closes or len(w) < 5:
        return "few", st
    if gp <= gl * base_pf:
        return "net", st
    st["reached"] = 1
    windows: Dict[str, float] = {}
    for n, floor in cfg.windows:
        r = sc.cts_ratio(float(net[-n:].astype(np.float64).mean()), cfg.cost)
        windows[f"last{n}"] = round(r, 3)
        if r < floor:
            return f"last{n}", st
    st["reached"] = 2
    if st["pf"] < floor_pf:
        return "long", st
    if cfg.max_ddt_h > 0 and drawdown_hours(ex[lo:], w, now_ms) > cfg.max_ddt_h:
        return "ddt", st
    cuts = np.searchsorted(ex, now_ms - long_ms + np.arange(5) * long_ms // 4, side="right")
    if sum(1 for q in range(4) if float(net[cuts[q]:cuts[q + 1]].sum()) > 0) < cfg.sub_share * 4 - 1e-9:
        return "sub", st
    hour = now_ms // HOUR_MS - ex[lo:] // HOUR_MS
    per_hour = np.bincount(hour, weights=w)
    green = float((per_hour[np.bincount(hour) > 0] > 0).mean())
    if green < cfg.min_green:
        return "green", st
    st["reached"] = 3
    lcb = float(w.mean() - w.std() / np.sqrt(len(w)))
    st.update(score=round(lcb / cfg.cost * (0.5 + green), 4), avg=float(w.mean()), windows=windows, green=round(green, 3))
    return None, st


def pause_minutes(lane: int) -> int:
    return max(15, min(240, lane * 8))


def tune_sets(sets: List[ValidSet], views: Sequence[Tuple[str, sc.Bars, sc.LaneSet]], cfg: CoreConfig, now_ms: int,
              rules: Dict[int, Dict[str, float]]) -> None:
    """Each selected Set picks its own max hold time and its pause after a lost
    or won trade, by what reads best on its history. Only those few Sets are
    re-simulated, so the choice costs a few seconds however large the grid is."""
    for s in sets:
        p = pause_minutes(s.lane)
        base = sc.ExitSpec.parse(s.spec)
        holds = sorted({int(min(2880, max(30, base.hold_min * f))) for f in HOLD_FACTORS})
        waits = ((0, 0), (p, 0), (0, p), (p, p)) if cfg.pauses else ((0, 0),)
        variants = [replace(base, hold_min=h, pause_lost=l, pause_won=w) for h in holds for l, w in waits
                    if (h, l, w) != (base.hold_min, 0, 0)]
        parts: List[Tuple[np.ndarray, ...]] = []
        for si, (sym, b, ls) in enumerate(views):
            idx, d = ls.signals(sc.Stream(s.ind, s.lane, s.mode), cfg.confirm(s.lane, s.step))
            if s.side:
                keep = d == s.side
                idx, d = idx[keep], d[keep]
            tr = sc.simulate(b, idx, d, variants, cost=cfg.cost)
            if len(tr):
                parts.append((tr["cfg"], b.t[tr["exit_i"]] + 60_000, (tr["ret"] - cfg.cost).astype(np.float32),
                              np.full(len(tr), si, np.int16), tr["dir"].astype(np.int8)))
        if not parts:
            continue
        which, ex, net, sym_i, dirs = (np.concatenate([x[k] for x in parts]) for k in range(5))
        for v, spec in enumerate(variants):
            sel = np.nonzero(which == v)[0]
            sel = sel[np.argsort(ex[sel], kind="stable")]
            bad, st = judge(ex[sel], net[sel], cfg, now_ms, 1.0)
            if bad or st["score"] <= s.score or st["pf"] < s.pf_long:
                continue
            pfn = {k: round(min(x, 99.0), 3) for k in AUTO_SAMPLES for x in (sample_pf(net[sel], k),) if x is not None}
            if s.step in rules and rules[s.step]["on"] and not passes_auto(pfn, rules[s.step]):
                continue
            s.score, s.pf_long, s.avg_long = st["score"], round(min(st["pf"], 99), 3), st["avg"]
            s.windows, s.green, s.n, s.pfn = st["windows"], st["green"], len(sel), pfn
            s.spec, s.hold_min = spec.id, spec.hold_min  # id stays: it names the Set
            s.pause_lost, s.pause_won = spec.pause_lost, spec.pause_won
            s.tape = [(int(ex[k]), views[int(sym_i[k])][0], int(dirs[k]), float(net[k])) for k in sel[-max(cfg.block_window * 4, 40):]]


def _simulate_confirmed(ls: sc.LaneSet, b: sc.Bars, stream: sc.Stream, specs: Sequence[sc.ExitSpec], cfg: CoreConfig) -> np.ndarray:
    """Simulate a stream, each exit on the signals its TP step is allowed to take."""
    groups: Dict[Tuple[int, ...], List[int]] = {}
    for i, spec in enumerate(specs):
        groups.setdefault(cfg.confirm(stream.lane, spec.step), []).append(i)
    out = []
    for tfs, which in groups.items():
        idx, d = ls.signals(stream, tfs)
        tr = sc.simulate(b, idx, d, [specs[i] for i in which], cost=cfg.cost)
        if len(tr):
            tr = tr.copy()
            tr["cfg"] = np.asarray(which, dtype=np.int32)[tr["cfg"]]
            out.append(tr)
    return np.concatenate(out) if out else np.zeros(0, dtype=sc.TRADE_DTYPE)


def evaluate(bars: Dict[str, sc.Bars], cfg: CoreConfig, now_ms: Optional[int] = None) -> Result:
    """Judge every Set on candles that closed before now_ms."""
    t_start = time.time()
    now_ms = int(now_ms or (max((int(b.t[-1]) for b in bars.values() if len(b)), default=0) + 60_000))
    views: List[Tuple[str, sc.Bars, sc.LaneSet]] = []
    for sym, b in bars.items():
        cut = int(np.searchsorted(b.t, now_ms - 60_000, side="right"))
        lo = max(0, cut - cfg.history_min)
        if cut - lo < 240:
            continue
        v = sc.Bars(b.t[lo:cut], b.o[lo:cut], b.h[lo:cut], b.l[lo:cut], b.c[lo:cut], b.v[lo:cut])
        views.append((sym, v, sc.LaneSet(v, cfg.lanes)))
    res = Result(at_ms=now_ms, symbols=len(views))
    syms = [s for s, _, _ in views]
    fails = {f"last{n}": 0 for n, _ in cfg.windows}
    fails.update(few=0, net=0, long=0, ddt=0, sub=0, green=0)
    long_ms = cfg.long_hours * HOUR_MS
    keep_tape = max(cfg.block_window * 4, 40)
    sides = (1, -1) if cfg.split_sides else (0,)
    lane_acc: Dict[int, List[float]] = {m: [0, 0, 0.0, 0.0] for m in cfg.lanes}  # sets, passed, gp, gl
    # range -> stage -> [sets, sum of PF]
    stage_acc = {name: {k: [0, 0.0] for k in ("base", "main", "real", "exec")} for name, *_ in cfg.ranges}
    found: List[ValidSet] = []
    auto_acc: Dict[int, np.ndarray] = {}
    edges_h = now_ms // HOUR_MS

    def count(rng: str, stage: str, pf: float) -> None:
        cell = stage_acc[rng][stage]
        cell[0] += 1
        cell[1] += min(pf, 10.0)

    for lane in cfg.lanes:
        specs = cfg.grid(lane)
        ncfg = len(specs)
        for ind in cfg.indications:
            for mode in cfg.modes:
                stream = sc.Stream(ind, lane, mode)
                res.sets_total += ncfg * len(sides)
                parts: List[Tuple[np.ndarray, ...]] = []
                for si, (sym, b, ls) in enumerate(views):
                    tr = _simulate_confirmed(ls, b, stream, specs, cfg)
                    if len(tr):
                        parts.append((tr["cfg"], b.t[tr["exit_i"]] + 60_000, (tr["ret"] - cfg.cost).astype(np.float32),
                                      np.full(len(tr), si, np.int16), tr["dir"].astype(np.int8)))
                if not parts:
                    continue
                c_all, ex, net, sym_i, dirs = (np.concatenate([p[k] for p in parts]) for k in range(5))
                order = np.lexsort((ex, c_all))
                c_all, ex, net, sym_i, dirs = (x[order] for x in (c_all, ex, net, sym_i, dirs))
                edges = np.searchsorted(c_all, np.arange(ncfg + 1))
                for ci, spec in enumerate(specs):
                    a, z = int(edges[ci]), int(edges[ci + 1])
                    if a == z or not cfg.trades(ind, lane, spec.step):
                        continue
                    for side in sides:
                        if side:
                            sel = np.nonzero(dirs[a:z] == side)[0] + a
                            if not len(sel):
                                continue
                            exs, nets = ex[sel], net[sel]
                        else:
                            sel = np.arange(a, z)
                            exs, nets = ex[a:z], net[a:z]
                        res.sets_traded += 1
                        rng, range_pf = cfg.range_of(spec.step)
                        if cfg.stage_forward:
                            _stage_forward(res.forward, cfg, exs, nets, now_ms, range_pf)
                        if cfg.auto_pf:
                            _auto_add(auto_acc, cfg, spec.step, exs, nets, now_ms)
                            range_pf = 1.0  # the step's own floor is applied below
                        base_pf = cfg.micro_base_pf if ind in cfg.micro_indications else 1.0
                        bad, st = judge(exs, nets, cfg, now_ms, range_pf, base_pf)
                        acc = lane_acc[lane]
                        acc[0] += 1
                        acc[2] += st["gp"]
                        acc[3] += st["gl"]
                        for stage in ("base", "main", "real"):
                            if st["reached"] >= STAGE_ORDER[stage]:
                                count(rng, stage, st["pf"])
                        if bad:
                            fails[bad] += 1
                            continue
                        acc[1] += 1
                        tp, sl, arm, give = spec.fracs(cfg.cost)
                        tail = sel[-keep_tape:]
                        found.append(ValidSet(
                            id=f"{stream.id}|{spec.id}" + ("|L" if side > 0 else "|S" if side < 0 else ""), ind=ind,
                            lane=lane, mode=mode, spec=spec.id, step=spec.step, tp=tp, sl=sl, arm=arm, give=give,
                            hold_min=spec.hold_min, score=st["score"], n=len(nets), pf_long=round(min(st["pf"], 99), 3),
                            avg_long=st["avg"], windows=st["windows"], range=rng, green=st["green"], side=side,
                            pfn={k: round(min(v, 99.0), 3) for k in AUTO_SAMPLES for v in (sample_pf(nets, k),) if v is not None},
                            tape=[(int(ex[k]), syms[int(sym_i[k])], int(dirs[k]), float(net[k])) for k in tail],
                        ))
    res.passed = len(found)
    found.sort(key=lambda s: (s.score, s.n), reverse=True)

    def pick(rows: Iterable[ValidSet]) -> Tuple[List[ValidSet], Dict[Tuple[int, int], int]]:
        """Best exit per (stream, step), then the best streams of every (lane, step)."""
        out: List[ValidSet] = []
        taken: Dict[Tuple[int, int], int] = {}
        seen: set = set()
        for s in rows:
            key = (s.ind, s.lane, s.mode, s.step, s.side)
            if s.score <= 0 or key in seen or taken.get((s.lane, s.step), 0) >= cfg.top_per_step:
                continue
            seen.add(key)
            taken[(s.lane, s.step)] = taken.get((s.lane, s.step), 0) + 1
            out.append(s)
        return out, taken

    res.auto = auto_floors(auto_acc, cfg)
    res.fixed, _ = pick(s for s in found if s.pf_long >= cfg.range_of(s.step)[1])
    if cfg.auto_pf:
        gated = [s for s in found if res.auto.get(s.step, {}).get("on") and passes_auto(s.pfn, res.auto[s.step])]
    else:
        gated = [s for s in found if s.pf_long >= cfg.range_of(s.step)[1]]
    res.valid, taken = pick(gated)
    tune_sets(res.valid, views, cfg, now_ms, res.auto if cfg.auto_pf else {})
    for s in res.valid:
        count(s.range, "exec", s.pf_long)
    res.fails = fails
    res.stages = {name: {k: {"sets": int(n), "pf": round(total / n, 3) if n else 0.0} for k, (n, total) in row.items()}
                  for name, row in stage_acc.items()}
    for m, (n_sets, n_pass, gp, gl) in lane_acc.items():
        res.lanes[f"{m}m"] = {"sets": int(n_sets), "passed": int(n_pass),
                              "used": sum(v for (lane, _), v in taken.items() if lane == m),
                              "pf": round(_pf(gp, gl), 3)}
    res.took_ms = (time.time() - t_start) * 1000
    return res


class BlockOverall:
    """Stacked volume levels from independent relation tapes."""

    def __init__(self, cfg: CoreConfig, valid: Sequence[ValidSet], live: Iterable[Tuple[int, str, str, int, float]] = ()) -> None:
        self.cfg = cfg
        self.tapes: Dict[Tuple[str, str], List[Tuple[int, float]]] = {}
        self.events = []
        by_id = {s.id: s for s in valid}
        for s in valid:
            for t, sym, d, net in s.tape:
                self._add(t, s.id, s.ind, s.mode, sym, d, net)
        # live closes: (exit_ms, set_id, symbol, dir, net)
        for t, sid, sym, d, net, *entry in live:
            s = by_id.get(sid)
            head = sid.split("|")[0]
            ind, mode = (s.ind, s.mode) if s else (head.split("@")[0], head.rsplit(":", 1)[-1])
            self._add(t, sid, ind, mode, sym, d, net, entry[0] if entry else None)
        for rows in self.tapes.values():
            rows.sort()
        self.by_level = self._levels() if cfg.block_performing > 0 else {}

    def _levels(self) -> Dict[int, List[float]]:
        """Every result under the level its entry would have had from the
        results closed before it."""
        out: Dict[int, List[float]] = {}
        n = self.cfg.block_window
        # Identical close times and returns can belong to distinct positions.
        # Evaluate at entry, retaining close order for the PF window.
        for closed, opened, keys, net in sorted(self.events, key=lambda e: e[0]):
            level = 0
            for key in keys:
                rows = self.tapes[key]
                end = (bisect_right(rows, (opened, float("inf"))) if opened is not None
                       else bisect_left(rows, (closed,)))
                if end >= n and sum(v for _, v in rows[end-n:end]) > 0:
                    level += 1
            out.setdefault(level, []).append(net)
        return out

    def performs(self, level: int) -> bool:
        floor = self.cfg.block_performing
        if floor <= 0:
            return True
        rows = self.by_level.get(level, [])[-200:]
        return len(rows) >= 30 and _holds(rows, floor)

    def _add(self, t: int, sid: str, ind: str, mode: str, sym: str, d: int, net: float, opened: Optional[int] = None) -> None:
        keys = (("config", sid), ("overall", "*"), ("symbol", sym), ("direction", str(d)),
                         ("indication", ind), ("type", mode))
        if self.cfg.block_performing > 0:
            self.events.append((t, opened, keys, net))
        for rel, key in keys:
            self.tapes.setdefault((rel, key), []).append((t, net))

    def level(self, s: ValidSet, symbol: str, d: int) -> Tuple[int, List[str]]:
        passed: List[str] = []
        n = self.cfg.block_window
        for rel, key in (("config", s.id), ("overall", "*"), ("symbol", symbol), ("direction", str(d)),
                         ("indication", s.ind), ("type", s.mode)):
            rows = self.tapes.get((rel, key)) or []
            tail = rows[-n:]
            if len(tail) >= n and sum(x for _, x in tail) > 0:
                passed.append(rel)
        return len(passed), passed

    def multiplier(self, s: ValidSet, symbol: str, d: int) -> Tuple[float, int]:
        if not self.cfg.block_enabled:
            return 1.0, 0
        lv, _ = self.level(s, symbol, d)
        if lv < self.cfg.block_min_level or not self.performs(lv):
            return 1.0, lv
        return min(self.cfg.block_max_mult, 1.0 + self.cfg.block_ratio * lv), lv


def axis_block(cfg: CoreConfig, nets: Sequence[float], open_n: int) -> str:
    """Why this Set may not open another position now ("" = it may). `nets` are
    its closed results in time order, `open_n` its positions open right now.
    Nothing here lasts: each new result (or evaluation) is judged again."""
    if not cfg.axis_enabled:
        return ""

    def ratio(n: int) -> float:
        tail = nets[-n:]
        return sc.cts_ratio(sum(tail) / len(tail), cfg.cost)

    weak = False
    if cfg.axis_last and len(nets) >= min(3, cfg.axis_last):
        weak = ratio(cfg.axis_last) < cfg.axis_min_pf
        if weak:
            return "last"
    if cfg.axis_prev and len(nets) >= min(5, cfg.axis_prev) and ratio(cfg.axis_prev) < 1.0 + (cfg.axis_min_pf - 1.0) * 0.85:
        return "prev"
    if cfg.axis_pause and len(nets) >= cfg.axis_pause and all(x < 0 for x in nets[-cfg.axis_pause:]):
        return "pause"
    if cfg.axis_cont and open_n >= (max(2, cfg.axis_cont // 2) if weak else cfg.axis_cont):
        return "cont"
    return ""


def _holds(nets: Sequence[float], floor: float) -> bool:
    """Classic PF of these results reaches the floor."""
    gain = loss = 0.0
    for x in nets:
        if x > 0:
            gain += x
        else:
            loss -= x
    return gain + 1e-12 >= floor * loss if loss > 0 else gain > 0


def lane_open(nets: Sequence[float], window: int, pause: int, nxt: int, floor: float) -> bool:
    """One Exec End lane after these completed results (time order).

    End: the newest `window` results must reach the floor. Next: a pass keeps
    the lane open for `nxt` completions before it is judged again. Pause: a fail
    keeps it shut and the next `pause` completions are not judged. A shut lane
    keeps reading results, so it recovers by itself. An open lane must also hold
    the floor on its own newest `window` results (those completed while open)."""
    is_open, left, own = False, 0, []
    for done in range(1, len(nets) + 1):
        if is_open:
            own.append(nets[done - 1])
        if left:
            left -= 1
        else:
            is_open = _holds(nets[max(0, done - window):done], floor)
            left = nxt - 1 if is_open else pause
    return is_open and (not own or _holds(own[-window:], floor))


def exec_open(cfg: CoreConfig, nets: Sequence[float]) -> int:
    """How many Exec End lanes are open for this Set (1 when none are set)."""
    if not cfg.exec_end:
        return 1
    tail = nets[-120:]
    return sum(lane_open(tail, w, p, n, cfg.exec_min_pf) for w, p, n in cfg.exec_end)


@dataclass
class Candidate:
    symbol: str
    dir: int
    set: ValidSet
    bar_ms: int  # open time of the 1m bar whose close produced the signal


def candidates(bars: Dict[str, sc.Bars], valid: Sequence[ValidSet], cfg: CoreConfig,
               now_ms: int, max_age_s: int = 75) -> List[Candidate]:
    """Fresh signals of validated Sets on the latest closed bar, best first."""
    out: List[Candidate] = []
    if not valid:
        return out
    lanes = tuple(sorted({s.lane for s in valid}))
    for sym, b in bars.items():
        cut = int(np.searchsorted(b.t, now_ms - 60_000, side="right"))
        if cut < 240:
            continue
        last_ms = int(b.t[cut - 1])
        if now_ms - (last_ms + 60_000) > max_age_s * 1000:
            continue
        lo = max(0, cut - cfg.history_min)
        v = sc.Bars(b.t[lo:cut], b.o[lo:cut], b.h[lo:cut], b.l[lo:cut], b.c[lo:cut], b.v[lo:cut])
        ls = sc.LaneSet(v, lanes)
        for s in valid:
            idx, d = ls.signals(sc.Stream(s.ind, s.lane, s.mode), cfg.confirm(s.lane, s.step))
            if len(idx) and int(idx[-1]) == len(v) - 1 and (not s.side or int(d[-1]) == s.side):
                out.append(Candidate(sym, int(d[-1]), s, last_ms))
    out.sort(key=lambda c: c.set.score, reverse=True)
    return out


def summary(res: Result, limit: int = 120) -> Dict[str, Any]:
    rows = []
    for s in res.valid[:limit]:
        d = asdict(s)
        d.pop("tape", None)
        rows.append(d)
    return {
        "at": res.at_ms, "tookMs": round(res.took_ms, 1), "symbols": res.symbols, "setsTotal": res.sets_total,
        "setsTraded": res.sets_traded, "passed": res.passed, "valid": len(res.valid), "lanes": res.lanes,
        "fails": res.fails, "stages": res.stages, "auto": {str(k): v for k, v in sorted(res.auto.items())}, "rows": rows,
    }
