#!/usr/bin/env python3
"""CTS-accurate Main-stage axes, rearrangements, and threshold gates for pulse."""
from __future__ import annotations

from dataclasses import dataclass, asdict
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple
from position_cost import GATE_MIN_PF_DEFAULT, LAST_N_DEFAULT, MIN_VALIDATION_N, POSITION_COST_PCT_DEFAULT, base_min_pf, last_n_cost_pf, net_pnl_pct, pf_floor, window_n
from position_cost import row_net_pnl_pct

AXIS_SPECS = {
    "prev": {"min": 4, "max": 12, "step": 2, "default": 12},
    "last": {"min": 1, "max": 10, "step": 1, "default": 4},
    "cont": {"min": 1, "max": 8, "step": 1, "default": 8},
    "pause": {"min": 1, "max": 8, "step": 1, "default": 8},
}


def clamp_window(axis: str, value: Any) -> int:
    spec = AXIS_SPECS[axis]
    try:
        parsed = int(value)
    except Exception:
        parsed = spec["default"]
    clamped = max(spec["min"], min(spec["max"], parsed))
    return spec["min"] + ((clamped - spec["min"]) // spec["step"]) * spec["step"]


def profit_factor(pnls: Sequence[float]) -> float:
    gp = sum(x for x in pnls if x > 0)
    gl = abs(sum(x for x in pnls if x < 0))
    if gl <= 0:
        return 99.0 if gp > 0 else 1.0
    return gp / gl


def consec_loss(pnls: Sequence[float]) -> int:
    n = 0
    for x in reversed(pnls):
        if x < 0:
            n += 1
        else:
            break
    return n


@dataclass
class Axis:
    enabled: bool
    max_window: int


class Coordinator:
    def __init__(self) -> None:
        self.axes: Dict[str, Axis] = {
            "prev": Axis(True, 12),
            "last": Axis(True, 4),
            "cont": Axis(True, 8),
            "pause": Axis(True, 8),
        }
        self.min_pf = 1.2
        self.pf_window = LAST_N_DEFAULT
        self.position_cost_pct = POSITION_COST_PCT_DEFAULT
        self.noise = 0.05
        self.vol_weight = 0.3
        self.outbreak = [3, 5, 10]
        self.prev_min_count = 8
        self.prev_window = 25
        self.main_eval = 20
        self.min_samples = 12
        self.real_eval = 15
        self.min_step = 6
        self.max_sl_ratio = 2.5
        self.trailing_min_step = 6
        self.pos_count_vol_ratio = 0.05
        self.rearrange = True
        self.rearrange_gap = 0.22
        self.last: Dict[str, Any] = {}
        self.scopes: Dict[str, Any] = {}

    def load(self, cts: Dict[str, Any], ov: Dict[str, Any]) -> None:
        coord = cts.get("coordination_settings") or cts.get("coordinationSettings") or {}
        nested = coord.get("axes") if isinstance(coord, dict) else {}
        nested = nested or {}

        def ax(name: str, cap: str, default_on: bool = True) -> Axis:
            n = nested.get(name) or {}
            en = ov.get(f"axis{cap}Enabled")
            if en is None:
                en = cts.get(f"axis{cap}Enabled", n.get("enabled", default_on))
            win = ov.get(f"axis{cap}MaxWindow", n.get("maxWindow") or cts.get(f"axis{cap}MaxWindow") or AXIS_SPECS[name]["default"])
            return Axis(bool(en), clamp_window(name, win))

        self.axes = {
            "prev": ax("prev", "Prev"),
            "last": ax("last", "Last"),
            "cont": ax("cont", "Cont"),
            "pause": ax("pause", "Pause"),
        }
        try:
            st = ((cts.get("strategies") or {}).get("main") or {}).get("real") or {}
            self.min_pf = float(ov.get("minPf") or st.get("min_profit_factor") or cts.get("realProfitFactor") or GATE_MIN_PF_DEFAULT)
        except Exception:
            self.min_pf = float(ov.get("minPf") or GATE_MIN_PF_DEFAULT)
        self.min_pf = pf_floor(self.min_pf)
        self.min_pf_linked = bool(ov.get("minPfLinked", True))
        if self.min_pf_linked:
            self.min_pf = base_min_pf(ov)        # every validation gate asks the Base gate's PF
        self.pf_window = window_n(ov, "pfWindow", fallback=LAST_N_DEFAULT)
        self.min_samples = int(ov.get("setMinSamples") or 12)
        self.position_cost_pct = float(ov.get("positionCostPct") or cts.get("exchangePositionCost") or cts.get("positionCost") or POSITION_COST_PCT_DEFAULT)
        # percent everywhere (0.12 = 0.12%), the same unit as position_cost.cost_as_frac; no magnitude guessing
        if not self.position_cost_pct > 0:  # zero, negative or NaN is a config error: default, nothing else is guessed
            self.position_cost_pct = POSITION_COST_PCT_DEFAULT
        self.noise = float(ov.get("noise") or cts.get("activeNoiseFilter") or 0.05)
        self.vol_weight = float(ov.get("volWeight") or cts.get("activeVolatilityWeight") or 0.3)
        raw_ob = ov.get("outbreak") or cts.get("activeOutbreakRanges") or [3, 5, 10]
        if isinstance(raw_ob, str):
            raw_ob = [int(x) for x in raw_ob.replace("[", "").replace("]", "").split(",") if x.strip().isdigit()]
        self.outbreak = [int(x) for x in raw_ob][:4] or [3, 5, 10]
        # Disjoint Axis windows (axisDisjoint, off by default; the rule CTS-C runs): the previous window is the closes BEFORE the last window, so one close is
        # never read by both; the previous PF must reach the floor itself, and the last window is judged by the sign of its net (axisLastOutcome: "any" = not
        # at all, "positive" = the newest closes must be net positive, "negative" = net negative) instead of by a PF of a handful of closes.
        self.disjoint = ov.get("axisDisjoint") is True
        self.last_outcome = ov.get("axisLastOutcome") if ov.get("axisLastOutcome") in ("positive", "negative") else "any"
        self.prev_min_count = int(ov.get("prevPosMinCount") or coord.get("prevPosMinCount") or 8)
        self.prev_window = int(ov.get("prevPosWindow") or coord.get("prevPosWindow") or 25)
        self.main_eval = int(ov.get("mainEvalPosCount") or coord.get("mainEvalPosCount") or 20)
        self.real_eval = int(ov.get("realEvalPosCount") or coord.get("realEvalPosCount") or 15)
        self.min_step = int(ov.get("minStep") or coord.get("minStep") or 6)
        self.max_sl_ratio = float(ov.get("maxStopLossRatio") or coord.get("maxStopLossRatio") or 2.5)
        self.trailing_min_step = int(ov.get("trailingMinStep") or coord.get("trailingMinStep") or 6)
        self.pos_count_vol_ratio = float(ov.get("posCountsVolumeRatio") or coord.get("posCountsVolumeRatio") or cts.get("posCountsVolumeRatio") or 0.05)
        self.rearrange = bool(ov.get("rearrange", True))
        self.rearrange_gap = float(ov.get("rearrangeGap") or 0.22)

    def size_mult(self, open_n: int) -> float:
        return max(0.55, 1.0 - max(0, open_n) * self.pos_count_vol_ratio)

    def outbreak_ok(self, bars: Sequence[Sequence[float]]) -> bool:
        if len(bars) < max(self.outbreak + [self.min_step]):
            return False
        last = bars[-1][3] or 0
        if last <= 0:
            return False
        hits = 0
        for n in self.outbreak:
            w = bars[-n:]
            hi = max(b[1] for b in w)
            lo = min(b[2] for b in w)
            if (hi - lo) / last >= self.noise:
                hits += 1
        return hits >= 1

    def vol_boost(self, bars: Sequence[Sequence[float]]) -> float:
        if len(bars) < 12:
            return 0.0
        vols = [b[4] for b in bars]
        avg = sum(vols[-12:]) / 12 or 1.0
        last = vols[-1]
        if last > avg * (1 + self.vol_weight):
            return min(0.18, (last / avg - 1) * 0.08)
        return 0.0

    def gate(
        self,
        closed_rows: Sequence[Any],
        consec: int,
        intern: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, List[str], Dict[str, float]]:
        """The overall verdict on one stream (the book's): judge() stored as self.last."""
        r = self.judge(closed_rows, consec, intern)
        self.last = r
        return r["allow"], r["reasons"], r["metrics"]

    def net_streak(self, rows: Sequence[Any]) -> int:
        """Consecutive measurable net losses, using the same cost and rows as the Axis PF."""
        count = 0
        for row in reversed(rows):
            raw = row.get("pnl_pct") if isinstance(row, dict) else getattr(row, "pnl_pct", None)
            try:
                gross = float(raw)
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(gross):
                continue
            if row_net_pnl_pct(row, self.position_cost_pct) < 0:
                count += 1
            else:
                break
        return count

    def judge_scopes(self, streams: Dict[str, Sequence[Any]], interns: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
        """The Real stage's overall strategies per scope, each on its own stream and independent of the others: "overall" (every
        Real Set), "lane:pos" / "lane:neg" (the positive and the Real Negative lane), "pack:<pack>" (one strategy's Real Sets, both
        lanes) and "pack:<pack>:<lane>".
        Each scope gets its own consecutive losses, verdict and figures (self.scopes); scope_allows reads the pack's own lane per entry."""
        out: Dict[str, Any] = {}
        for scope, rows in streams.items():
            consec = self.net_streak(rows)
            r = self.judge(rows, consec, (interns or {}).get(scope))
            m = r["metrics"]
            out[scope] = {"allow": bool(r["allow"]), "reasons": list(r["reasons"]), "orders": len(rows), "consecLoss": consec,
                          "lastPf": m["lastPf"], "prevPf": m["prevPf"], "pf": m["last15Pf"], "n": m["last15N"],
                          "mainPf": m["mainPf"], "mainN": m["mainN"], "realPf": m["realPf"], "realN": m["realN"],
                          "internPf": m["internPf"], "internN": m["internN"]}
        self.scopes = out
        return out

    def scope_allows(self, pack: str, lane: str) -> Tuple[bool, str]:
        """A pack/lane is judged on its own evidence; pooled scopes are figures, not cross-pack gates."""
        scopes = getattr(self, "scopes", {}) or {}
        lane = lane or "pos"
        for key in (f"pack:{pack}:{lane}",):
            s = scopes.get(key)
            if s is not None and not s.get("allow", True):
                return False, key
        return True, ""

    def judge(
        self,
        closed_rows: Sequence[Any],
        consec: int,
        intern: Optional[Dict[str, Any]] = None,
        min_pf: Optional[float] = None,
    ) -> Dict[str, Any]:
        """One stream's verdict, pure (no state): the axes (last, prev, pause) against the minimum PF, and the stage figures.
        min_pf: the floor for THIS stream. A stream that is one Set's own Real Set is judged at that Set's floor (the one its Base, Main and Real windows ask), not
        at the pooled floor; omitted, the coordinator's own."""
        mp = self.min_pf if min_pf is None else float(min_pf)
        reasons: List[str] = []
        consec = max(int(consec), self.net_streak(closed_rows))
        last_w = self.axes["last"].max_window
        prev_w = min(self.prev_window, self.axes["prev"].max_window * 2)
        # Gates consume only the newest measurable closes, never the all-history skipped count.
        cost = last_n_cost_pf(closed_rows, self.pf_window, self.position_cost_pct, scan_all=False)
        last_cost = last_n_cost_pf(closed_rows, last_w, self.position_cost_pct, scan_all=False)
        prev_cost = last_n_cost_pf(closed_rows, prev_w, self.position_cost_pct, scan_all=False)
        main_cost = last_n_cost_pf(closed_rows, max(3, self.main_eval), self.position_cost_pct, scan_all=False)
        real_cost = last_n_cost_pf(closed_rows, max(3, self.real_eval), self.position_cost_pct, scan_all=False)
        intern = intern or {}
        # first key PRESENT wins: a real PF of 0.0 must not fall through to the next key
        intern_pf = next((float(intern[k]) for k in ("pf", "indications", "general") if intern.get(k) is not None), 0.0)
        intern_n = float(intern.get("n") or 0)
        metrics: Dict[str, float] = {
            "lastPf": round(float(last_cost["pf"]), 3),
            "prevPf": round(float(prev_cost["pf"]), 3),
            "consecLoss": float(consec),
            "ratio": cost["ratio"],
            "last15Pf": cost["pf"],
            "last15R": cost["avgR"],
            "last15N": cost["count"],
            "costPct": cost["costPct"],
            "minPf": mp,
            "pfNeutral": 1.0,
            "pfPlus1x": 1.1,
            "internPf": round(intern_pf, 4) if intern_pf else 0.0,
            "internN": intern_n,
            "mainPf": round(float(main_cost["pf"]), 4),
            "mainN": float(main_cost["count"]),
            "realPf": round(float(real_cost["pf"]), 4),
            "realN": float(real_cost["count"]),
        }
        allow = True
        sample_ok = cost["count"] >= min(MIN_VALIDATION_N, self.pf_window)
        intern_ok = intern_n >= max(5, self.min_samples) and intern_pf + 1e-9 >= 1.0
        if intern_ok:
            metrics["internOpen"] = 1.0
        last_n_ok = int(last_cost["count"]) >= min(3, last_w)
        if getattr(self, "disjoint", False):
            before = list(closed_rows)[:-last_w] if last_w > 0 else list(closed_rows)
            prev_n = self.axes["prev"].max_window
            prev_cost = last_n_cost_pf(before, prev_n, self.position_cost_pct, scan_all=False)
            metrics["prevPf"] = round(float(prev_cost["pf"]), 3)
            if self.axes["prev"].enabled and int(prev_cost["count"]) >= min(prev_n, max(1, self.prev_min_count)) and prev_cost["pf"] + 1e-9 < mp:
                allow = False
                reasons.append(f"prev {int(prev_cost['count'])} PF {prev_cost['pf']:.2f}<{mp:.2f}")
            outcome = getattr(self, "last_outcome", "any")
            if self.axes["last"].enabled and outcome != "any" and int(last_cost["count"]) >= 1:
                net = float(last_cost["avgR"])
                if (outcome == "positive" and not net > 0) or (outcome == "negative" and not net < 0):
                    allow = False
                    reasons.append(f"last {int(last_cost['count'])} net not {outcome}")
        elif self.axes["last"].enabled and last_n_ok:
            if last_cost["pf"] + 1e-9 < mp:
                allow = False
                reasons.append(
                    f"last {int(last_cost['count'])} PF {last_cost['pf']:.2f}<{mp:.2f}"
                )
        if not getattr(self, "disjoint", False) and self.axes["prev"].enabled and sample_ok and int(prev_cost["count"]) >= self.prev_min_count:
            floor = mp * 0.85
            if prev_cost["pf"] + 1e-9 < floor and cost["pf"] + 1e-9 < floor:
                allow = False
                reasons.append(f"prev PF {prev_cost['pf']:.2f}<{floor:.2f}")
        if self.axes["pause"].enabled:
            pause_n = self.axes["pause"].max_window
            if consec >= pause_n:
                allow = False
                reasons.append(f"pause {consec}/{pause_n}")
        # Main / real stages are advisory intern: they do not freeze the book.
        if sample_ok and float(main_cost["count"]) >= max(3, self.main_eval) and float(main_cost["pf"]) + 1e-9 < 1.0:
            reasons.append(f"main {int(main_cost['count'])} PF {main_cost['pf']:.2f}<1.00")
        if sample_ok and float(real_cost["count"]) >= max(3, self.real_eval) and float(real_cost["pf"]) + 1e-9 < 1.0:
            reasons.append(f"real {int(real_cost['count'])} PF {real_cost['pf']:.2f}<1.00")
        stages = {
            "intern": {"pf": intern_pf, "n": intern_n, "open": bool(intern_ok)},
            "main": {"pf": float(main_cost["pf"]), "n": float(main_cost["count"])},
            "real": {"pf": float(real_cost["pf"]), "n": float(real_cost["count"])},
            "last": {"pf": float(last_cost["pf"]), "n": float(last_cost["count"])},
            "prev": {"pf": float(prev_cost["pf"]), "n": float(prev_cost["count"])},
        }
        return {"allow": allow, "reasons": reasons, "metrics": metrics, "stages": stages}

    def slot_cap(self, max_open: int, last_pf: float, min_pf: Optional[float] = None) -> int:
        cap = max_open if 0 < max_open < 10**8 else 10**9
        if self.axes["cont"].enabled:
            extra = self.axes["cont"].max_window
            if last_pf >= (self.min_pf if min_pf is None else float(min_pf)):
                cap = min(cap, extra)
            else:
                cap = min(cap, max(1, extra // 2))
        return max(1, cap)

    def pick_rearrange(
        self,
        opens: List[Dict[str, Any]],
        ranked: List[Tuple[float, str, int, str]],
        max_open: int,
    ) -> Optional[Dict[str, Any]]:
        if not self.rearrange or not opens or not ranked:
            return None
        if len(opens) < max_open:
            return None
        weak = min(
            opens,
            key=lambda p: (p.get("uPnlPct", 0.0), -p.get("ageS", 0.0), p.get("conf", 0.0)),
        )
        best = ranked[0]
        best_conf, best_sym, best_d, best_why = best
        if best_sym == weak.get("symbol"):
            return None
        if best_conf < (weak.get("conf") or 0) + self.rearrange_gap:
            return None
        if weak.get("uPnlPct", 0) > 0.12:
            return None
        if weak.get("ageS", 0) < max(8.0, self.min_step * 2.0):
            return None
        return {
            "from": weak.get("symbol"),
            "to": best_sym,
            "dir": best_d,
            "why": best_why,
            "conf": best_conf,
            "weakPnl": weak.get("uPnlPct"),
        }

    def snapshot(self) -> Dict[str, Any]:
        return {
            "axes": {k: asdict(v) for k, v in self.axes.items()},
            "minPf": self.min_pf,
            "pfWindow": self.pf_window,
            "positionCostPct": self.position_cost_pct,
            "pfNeutral": 1.0,
            "pfPlus1xCost": 1.1,
            "noise": self.noise,
            "volWeight": self.vol_weight,
            "outbreak": self.outbreak,
            "minStep": self.min_step,
            "maxSlRatio": self.max_sl_ratio,
            "trailingMinStep": self.trailing_min_step,
            "posCountVolRatio": self.pos_count_vol_ratio,
            "rearrange": self.rearrange,
            "rearrangeGap": self.rearrange_gap,
            "mainEval": self.main_eval,
            "realEval": self.real_eval,
            "stages": (self.last or {}).get("stages") or {},
            "gate": self.last,
        }


def self_test() -> List[Tuple[str, bool, str]]:
    out: List[Tuple[str, bool, str]] = []
    c = Coordinator()
    c.load({}, {"setMinSamples": 7})
    out.append(("coord-min-samples", c.min_samples == 7, f"min_samples={c.min_samples}"))
    lo = Coordinator()
    lo.load({}, {"pfWindow": 4, "windowsLinked": False})
    out.append(("coord-pf-window-floor-8", lo.pf_window == 8, f"pf_window={lo.pf_window}"))
    d = Coordinator()
    d.load({}, {})
    out.append(("coord-min-default", d.min_samples == 12, f"min_samples={d.min_samples}"))
    e = Coordinator()
    e.load({}, {"positionCostPct": 0.15})
    out.append(("coord-cost-percent", abs(e.position_cost_pct - 0.15) < 1e-9, f"pct={e.position_cost_pct}"))
    f = Coordinator()
    f.load({}, {"positionCostPct": 3.0})
    out.append(("coord-cost-no-guess", abs(f.position_cost_pct - 3.0) < 1e-9, f"pct={f.position_cost_pct}"))
    return out


if __name__ == "__main__":
    failed = 0
    for name, ok, detail in self_test():
        print(("PASS" if ok else "FAIL"), name, detail)
        failed += int(not ok)
    if failed:
        raise SystemExit(1)
    print("coord_engine ok")
