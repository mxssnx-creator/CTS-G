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
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

import strategy_core as sc

RELATIONS = ("config", "overall", "symbol", "direction", "indication", "type")
HOUR_MS = 3_600_000


@dataclass
class CoreConfig:
    enabled: bool = True
    cost: float = sc.COST_DEFAULT
    lanes: Tuple[int, ...] = sc.LANES
    indications: Tuple[str, ...] = tuple(sc.INDICATIONS)
    modes: Tuple[str, ...] = sc.MODES
    min_step: int = 1
    steps: Tuple[int, ...] = sc.STEPS_DEFAULT
    sl_ratios: Tuple[float, ...] = sc.SL_RATIOS_DEFAULT
    trails: Tuple[str, ...] = tuple(sc.TRAILS)
    history_min: int = 7200  # 5 days of 1m candles
    refresh_s: int = 600
    windows: Tuple[Tuple[int, float], ...] = ((10, 1.05), (25, 1.05), (50, 1.02))
    long_hours: int = 72
    # (name, first step, last step, long-window PF floor)
    ranges: Tuple[Tuple[str, int, int, float], ...] = (("short", 1, 6, 1.10), ("medium", 8, 15, 1.12), ("long", 21, 70, 1.18))
    sub_share: float = 0.5
    min_green: float = 0.5
    base_closes: int = 25
    top_per_range: int = 8  # best streams per (lane, range)
    max_sl: float = 0.04  # widest stop a lot may carry
    max_lots: int = 0  # 0 = as many as the account can protect
    block_enabled: bool = True
    block_window: int = 10
    block_ratio: float = 0.25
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
        cost = num("positionCostPct", 0.15, 0.0, 2.0)
        c.cost = max(0.0002, cost / 100.0 if cost > 0.01 else cost)
        c.lanes = pick("coreLanes", c.lanes, sc.LANES)
        c.indications = pick("coreIndications", c.indications, sc.INDICATIONS)
        c.modes = pick("coreModes", c.modes, sc.MODES)
        c.min_step = num("coreMinStep", c.min_step, 1, 60, int)
        raw_steps = ov.get("coreSteps")
        if isinstance(raw_steps, list) and raw_steps:
            c.steps = tuple(sorted({max(1, min(70, int(x))) for x in raw_steps}))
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
            c.ranges = tuple((str(n), int(a), int(z), max(0.5, min(5.0, float(p)))) for n, a, z, p in raw_g)
        c.min_green = num("coreMinGreen", c.min_green, 0.0, 1.0)
        c.base_closes = num("coreBaseCloses", c.base_closes, 5, 500, int)
        c.sub_share = num("coreSubShare", c.sub_share, 0.0, 1.0)
        c.top_per_range = num("coreTopPerRange", c.top_per_range, 1, 200, int)
        c.max_sl = num("coreMaxSlPct", c.max_sl * 100, 0.3, 30.0) / 100.0
        c.max_lots = num("coreMaxLots", c.max_lots, 0, 10000, int)
        c.block_enabled = bool(ov.get("coreBlockEnabled", True))
        c.block_window = num("coreBlockWindow", c.block_window, 3, 100, int)
        c.block_ratio = num("coreBlockRatio", c.block_ratio, 0.0, 2.0)
        c.block_min_level = num("coreBlockMinLevel", c.block_min_level, 1, len(RELATIONS), int)
        c.block_max_mult = num("coreBlockMaxMult", c.block_max_mult, 1.0, 5.0)
        return c

    def range_of(self, step: int) -> Optional[Tuple[str, float]]:
        for name, first, last, pf in self.ranges:
            if first <= step <= last:
                return name, pf
        return None

    def grid(self, lane: int) -> List[sc.ExitSpec]:
        specs = sc.exit_grid(lane, self.steps, self.sl_ratios, self.trails, self.min_step)
        return [s for s in specs if s.fracs(self.cost)[1] <= self.max_sl + 1e-9 and self.range_of(s.step)]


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


def _pf(gp: float, gl: float) -> float:
    return gp / gl if gl > 0 else (99.0 if gp > 0 else 0.0)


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
    fails.update(few=0, net=0, long=0, sub=0, green=0)
    long_ms = cfg.long_hours * HOUR_MS
    keep_tape = max(cfg.block_window * 4, 40)
    lane_acc: Dict[int, List[float]] = {m: [0, 0, 0.0, 0.0] for m in cfg.lanes}  # sets, passed, gp, gl
    # range -> stage -> [sets, sum of PF]
    stage_acc = {name: {k: [0, 0.0] for k in ("base", "main", "real", "exec")} for name, *_ in cfg.ranges}
    found: List[ValidSet] = []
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
                res.sets_total += ncfg
                parts: List[Tuple[np.ndarray, ...]] = []
                for si, (sym, b, ls) in enumerate(views):
                    idx, d = ls.signals(stream)
                    tr = sc.simulate(b, idx, d, specs, cost=cfg.cost)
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
                    if a == z:
                        continue
                    res.sets_traded += 1
                    rng, range_pf = cfg.range_of(spec.step)
                    lo = a + int(np.searchsorted(ex[a:z], now_ms - long_ms, side="right"))
                    w = net[lo:z].astype(np.float64)
                    gp = float(w[w > 0].sum())
                    gl = float(-w[w < 0].sum())
                    acc = lane_acc[lane]
                    acc[0] += 1
                    acc[2] += gp
                    acc[3] += gl
                    if z - a < cfg.base_closes or len(w) < 5:
                        fails["few"] += 1
                        continue
                    if gp <= gl:
                        fails["net"] += 1
                        continue
                    pf_long = _pf(gp, gl)
                    count(rng, "base", pf_long)
                    x = net[a:z].astype(np.float64)
                    win: Dict[str, float] = {}
                    bad = None
                    for n, floor in cfg.windows:
                        r = sc.cts_ratio(float(x[-n:].mean()), cfg.cost)
                        win[f"last{n}"] = round(r, 3)
                        if r < floor and bad is None:
                            bad = f"last{n}"
                    if bad:
                        fails[bad] += 1
                        continue
                    count(rng, "main", pf_long)
                    if pf_long < range_pf:
                        fails["long"] += 1
                        continue
                    edges_t = now_ms - long_ms + np.arange(5) * long_ms // 4
                    cuts = a + np.searchsorted(ex[a:z], edges_t, side="right")
                    pos_q = sum(1 for q in range(4) if float(net[cuts[q]:cuts[q + 1]].sum()) > 0)
                    if pos_q < cfg.sub_share * 4 - 1e-9:
                        fails["sub"] += 1
                        continue
                    hour = edges_h - ex[lo:z] // HOUR_MS
                    per_hour = np.bincount(hour, weights=w)
                    active = np.bincount(hour) > 0
                    green = float((per_hour[active] > 0).mean())
                    if green < cfg.min_green:
                        fails["green"] += 1
                        continue
                    count(rng, "real", pf_long)
                    acc[1] += 1
                    tp, sl, arm, give = spec.fracs(cfg.cost)
                    lcb = float(w.mean() - w.std() / np.sqrt(len(w)))
                    tail = range(max(a, z - keep_tape), z)
                    found.append(ValidSet(
                        id=f"{stream.id}|{spec.id}", ind=ind, lane=lane, mode=mode, spec=spec.id, step=spec.step,
                        tp=tp, sl=sl, arm=arm, give=give, hold_min=spec.hold_min,
                        score=round(lcb / cfg.cost * (0.5 + green), 4), n=z - a, pf_long=round(min(pf_long, 99), 3),
                        avg_long=float(w.mean()), windows=win, range=rng, green=round(green, 3),
                        tape=[(int(ex[k]), syms[int(sym_i[k])], int(dirs[k]), float(net[k])) for k in tail],
                    ))
    res.passed = len(found)
    # best exit per (stream, range), then the best streams of every (lane, range)
    found.sort(key=lambda s: (s.score, s.n), reverse=True)
    taken: Dict[Tuple[int, str], int] = {}
    seen: set = set()
    for s in found:
        key = (s.ind, s.lane, s.mode, s.range)
        if s.score <= 0 or key in seen or taken.get((s.lane, s.range), 0) >= cfg.top_per_range:
            continue
        seen.add(key)
        taken[(s.lane, s.range)] = taken.get((s.lane, s.range), 0) + 1
        res.valid.append(s)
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
        by_id = {s.id: s for s in valid}
        for s in valid:
            for t, sym, d, net in s.tape:
                self._add(t, s.id, s.ind, s.mode, sym, d, net)
        # live closes: (exit_ms, set_id, symbol, dir, net)
        for t, sid, sym, d, net in live:
            s = by_id.get(sid)
            head = sid.split("|")[0]
            ind, mode = (s.ind, s.mode) if s else (head.split("@")[0], head.rsplit(":", 1)[-1])
            self._add(t, sid, ind, mode, sym, d, net)
        for rows in self.tapes.values():
            rows.sort()

    def _add(self, t: int, sid: str, ind: str, mode: str, sym: str, d: int, net: float) -> None:
        for rel, key in (("config", sid), ("overall", "*"), ("symbol", sym), ("direction", str(d)),
                         ("indication", ind), ("type", mode)):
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
        if lv < self.cfg.block_min_level:
            return 1.0, lv
        return min(self.cfg.block_max_mult, 1.0 + self.cfg.block_ratio * lv), lv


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
            idx, d = ls.signals(sc.Stream(s.ind, s.lane, s.mode))
            if len(idx) and int(idx[-1]) == len(v) - 1:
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
        "fails": res.fails, "stages": res.stages, "rows": rows,
    }
