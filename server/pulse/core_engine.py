#!/usr/bin/env python3
"""Progressive Set evaluation and selection on top of strategy_core.

evaluate() is a pure function of candles + config: the engine runs it in a
worker process, the portfolio simulator (scripts/sim/portfolio.py) calls the
same function at each decision time. So what was simulated is what trades.

Gates (all must pass, each window judged independently):
  - last-N windows (default 10 / 25 / 50 closes): CTS PF ratio >= floor
  - long window (default 72h): PF >= floor, net > 0, and at least `subShare`
    of its four quarters positive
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
    long_pf: float = 1.15
    sub_share: float = 0.75
    top_per_lane: int = 6
    max_sl: float = 0.04  # widest stop a lot may carry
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
        c.long_pf = num("coreLongPf", c.long_pf, 0.5, 5.0)
        c.sub_share = num("coreSubShare", c.sub_share, 0.0, 1.0)
        c.top_per_lane = num("coreTopPerLane", c.top_per_lane, 1, 50, int)
        c.max_sl = num("coreMaxSlPct", c.max_sl * 100, 0.3, 30.0) / 100.0
        c.block_enabled = bool(ov.get("coreBlockEnabled", True))
        c.block_window = num("coreBlockWindow", c.block_window, 3, 100, int)
        c.block_ratio = num("coreBlockRatio", c.block_ratio, 0.0, 2.0)
        c.block_min_level = num("coreBlockMinLevel", c.block_min_level, 1, len(RELATIONS), int)
        c.block_max_mult = num("coreBlockMaxMult", c.block_max_mult, 1.0, 5.0)
        return c

    def grid(self, lane: int) -> List[sc.ExitSpec]:
        specs = sc.exit_grid(lane, self.steps, self.sl_ratios, self.trails, self.min_step)
        return [s for s in specs if s.fracs(self.cost)[1] <= self.max_sl + 1e-9]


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
    fails.update(few=0, long=0, sub=0)
    long_ms = cfg.long_hours * HOUR_MS
    keep_tape = max(cfg.block_window * 4, 40)
    lane_acc: Dict[int, List[float]] = {m: [0, 0, 0.0, 0.0] for m in cfg.lanes}  # sets, passed, gp, gl
    found: List[ValidSet] = []
    need_n = max(n for n, _ in cfg.windows)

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
                    x = net[a:z].astype(np.float64)
                    lo = a + int(np.searchsorted(ex[a:z], now_ms - long_ms, side="right"))
                    w = net[lo:z]
                    gp = float(w[w > 0].sum())
                    gl = float(-w[w < 0].sum())
                    acc = lane_acc[lane]
                    acc[0] += 1
                    acc[2] += gp
                    acc[3] += gl
                    if len(x) < need_n:
                        fails["few"] += 1
                        continue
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
                    pf_long = _pf(gp, gl)
                    if pf_long < cfg.long_pf or gp <= gl:
                        fails["long"] += 1
                        continue
                    edges_t = now_ms - long_ms + np.arange(5) * long_ms // 4
                    cuts = a + np.searchsorted(ex[a:z], edges_t, side="right")
                    pos_q = sum(1 for q in range(4) if float(net[cuts[q]:cuts[q + 1]].sum()) > 0)
                    if pos_q < cfg.sub_share * 4 - 1e-9:
                        fails["sub"] += 1
                        continue
                    acc[1] += 1
                    tp, sl, arm, give = spec.fracs(cfg.cost)
                    last_n = x[-need_n:]
                    pf_n = _pf(float(last_n[last_n > 0].sum()), float(-last_n[last_n < 0].sum()))
                    tail = slice(max(a, z - keep_tape), z)
                    found.append(ValidSet(
                        id=f"{stream.id}|{spec.id}", ind=ind, lane=lane, mode=mode, spec=spec.id, step=spec.step,
                        tp=tp, sl=sl, arm=arm, give=give, hold_min=spec.hold_min,
                        score=round(min(pf_long, pf_n, 9.0), 4), n=len(x), pf_long=round(min(pf_long, 99), 3),
                        avg_long=float(w.mean()) if len(w) else 0.0, windows=win,
                        tape=[(int(ex[k]), syms[int(sym_i[k])], int(dirs[k]), float(net[k])) for k in range(tail.start, tail.stop)],
                    ))
    res.passed = len(found)
    # best exit per stream, then the best streams of every lane
    found.sort(key=lambda s: (s.score, s.n), reverse=True)
    taken: Dict[int, int] = {}
    seen: set = set()
    for s in found:
        key = (s.ind, s.lane, s.mode)
        if key in seen or taken.get(s.lane, 0) >= cfg.top_per_lane:
            continue
        seen.add(key)
        taken[s.lane] = taken.get(s.lane, 0) + 1
        res.valid.append(s)
    res.fails = fails
    for m, (n_sets, n_pass, gp, gl) in lane_acc.items():
        res.lanes[f"{m}m"] = {"sets": int(n_sets), "passed": int(n_pass), "used": taken.get(m, 0),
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


def summary(res: Result, limit: int = 40) -> Dict[str, Any]:
    rows = []
    for s in res.valid[:limit]:
        d = asdict(s)
        d.pop("tape", None)
        rows.append(d)
    return {
        "at": res.at_ms, "tookMs": round(res.took_ms, 1), "symbols": res.symbols, "setsTotal": res.sets_total,
        "setsTraded": res.sets_traded, "passed": res.passed, "valid": len(res.valid), "lanes": res.lanes,
        "fails": res.fails, "rows": rows,
    }
