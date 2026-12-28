"""Block v2 rules, one pure module for the engine (set_block.SetBlockBook) and the simulator (scripts/stack_eval.py), so the two cannot drift apart.

Owner 2026-11-03 ("make Block fully work ... dont use windows ... each block count independent ... Shared, Additive"):

- Evidence for count n can be cumulative or an optional rolling last-N evaluated after costs. PF = gains / losses
  (99 with gains and no loss, 1.0 neutral when every result is exactly zero, 0 empty).
- Each block COUNT n (1..N) is independent: its own trigger step (in PositionCosts in the parent's favour, measured from the previous count's level: steps
  2 + 2 + 2 = three counts at 2, 4 and 6 PositionCosts), its own volume ratio (0.1 .. 1.0 of the parent's ORIGINAL volume V0), its own evidence record and its
  own on / off. One count's record never moves another's.
- Stack type: "additive" - count n adds ratio_n x V0 when it fires (the stack is V0 x (1 + sum of the fired ratios)); "shared" - the parent's whole add budget
  is one number R x V0 split equally over the ENABLED counts (each adds R x V0 / k), so a longer table never raises the total.
- A count adds only when every enabled RELATION agrees: every relation is scoped to the Set, lane and direction and is independent of the others -
  "symbol" (the symbol and side), "indication" (the pack, lane and side), "set" (the strategy configuration: Set, lane, side; the ordinary Block on Main /
  Real Set parents) and "step" (the pack, the TP step, lane and side; the overall Block at stage Real). Each relation holds its own ledgers and lifecycle.
- Carry (opt-in) keeps separate recovery and pause state for each count. A losing parent with an actual count add may start carry for that count.
  Recovery uses the base result plus only that count's cash contribution. `skip_first` counts still collect evidence and never add.

Owner 2026-11-11 ("make Block ... working with high PF as without"; measured on seven windows, docs/verification/block-coordinations-20261111.md): an add's
result follows its parent's, so no evidence rule made the adds pay out of sample. Three rules keep Block from costing what it cannot earn; each only ever
removes adds, none creates one:
- Deficit guard (`guard`): each Set, relation and count's executed adds must not be in deficit. While their cumulative net (in units of base notional) is below zero no add
  is sent; the adds that would have been sent are followed on paper, and adding resumes when those paper adds have earned the deficit back (both restart
  at zero). Historical executed results remain in the statistics while the qualification epoch restarts after a paper recovery.
- Target share (`target_share`): on a fixed-target parent a count adds only while its level is at most this share of the way from the parent's base entry to
  its target. Adds past the middle of the way lost on seven of seven windows (little room left, the whole way back to the stop below).
- Parent types (`kinds`): the Set types (base / exit / trail) that may receive adds. Adds on Exit-Set parents (no target) lost on seven of seven windows.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import cached_property
from hashlib import sha256
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import re

from block_engine import calculate_block_minimum_profit_factor

_TRAIL_PART = re.compile(r"(?:^|:)tr\d")       # a trailing pair segment "tr<arm>:<give>" (a pack named "trend" is not one)
_STEP_PART = re.compile(r":st\d")

RATIO_MIN, RATIO_MAX = 0.1, 1.0
STEP_MIN, STEP_MAX = 0.5, 20.0
COUNTS_MAX = 12
RELATIONS = ("symbol", "indication", "set", "step")
KINDS = ("base", "exit", "trail")
GUARD_EPS = 1e-12
STACK_TYPES = ("additive", "shared")
PF_RATIO_MIN, PF_RATIO_MAX = 0.2, 5.0


@dataclass
class BlockCfg:
    counts: List[Dict[str, Any]] = field(default_factory=lambda: [{"step": 3.0, "ratio": 1.0, "on": True} for _ in range(3)])
    stack_type: str = "additive"
    shared_total: float = 1.0           # R of the shared type: the whole add budget in V0
    min_obs: int = 1                    # observations a count's record needs before it can add (a count, never a window; owner 2026-11-04: no minimum-orders gate)
    pf_ratio: float = 0.8
    relations: Tuple[str, ...] = ("symbol",)
    carry: bool = False
    pause_steps: int = 1
    skip_first: int = 1
    guard: bool = False                 # deficit guard on the book's own executed adds (blockGuard)
    target_share: float = 0.0           # largest share of the way to a fixed target a count may add at (blockTargetShare; 0 = no rule)
    kinds: Tuple[str, ...] = ()         # parent Set types that may receive adds (blockKinds; empty = every type)
    last_n: int = 0                    # zero preserves cumulative qualification
    auto_min: int = 15

    def settings(self) -> Dict[str, Any]:
        return {
            "blockCounts": [dict(c) for c in self.counts],
            "blockStackType": self.stack_type, "blockSharedTotal": self.shared_total,
            "blockMinObservations": self.min_obs, "blockProfitFactorRatio": self.pf_ratio,
            "blockRelations": list(self.relations), "blockCarry": self.carry,
            "blockPauseSteps": self.pause_steps, "blockSkipFirst": self.skip_first,
            "blockGuard": self.guard, "blockTargetShare": self.target_share, "blockKinds": list(self.kinds),
            "blockAddLastN": self.last_n, "blockAddAutoMin": self.auto_min,
        }

    @cached_property
    def policy(self) -> str:
        """Identity for the loaded settings. A settings reload constructs a new BlockCfg."""
        settings = self.settings()
        settings["blockRelations"] = sorted(self.relations)
        if not self.last_n:
            settings.pop("blockAddAutoMin")
        return sha256(json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:24]

    def levels(self) -> List[float]:
        """The cumulative trigger of every count in PositionCosts (the sum of the steps up to it)."""
        out, acc = [], 0.0
        for c in self.counts:
            acc += float(c["step"])
            out.append(acc)
        return out

    def target_ratio(self, n: int) -> float:
        """The volume count n adds, in V0 (n is 1-based): its own ratio (additive) or an equal share of the shared budget."""
        if not 1 <= n <= len(self.counts):
            return 0.0
        c = self.counts[n - 1]
        if not c.get("on", True):
            return 0.0
        if self.stack_type == "shared":
            k = sum(1 for x in self.counts if x.get("on", True))
            return self.shared_total / k if k else 0.0
        return float(c["ratio"])

    def active(self, n: int) -> bool:
        """Count n may add: it is on and not among the first `skip_first` counts."""
        return 1 <= n <= len(self.counts) and bool(self.counts[n - 1].get("on", True)) and n > self.skip_first


def clean_cfg(raw: Any = None, **legacy: Any) -> BlockCfg:
    """A BlockCfg from the overlay's blockCounts (list of {step, ratio, on}) and keys, every value bounded; legacy blockMaxStack / blockVolumeRatio build
    the table when blockCounts is absent. An unreadable entry is dropped, never read as zero."""
    ov = raw if isinstance(raw, dict) else {}
    counts: List[Dict[str, Any]] = []
    for item in (ov.get("blockCounts") or []):
        try:
            step = float(item.get("step", 2.0))
            ratio = float(item.get("ratio", 0.5))
        except (AttributeError, TypeError, ValueError):
            continue
        if not (math.isfinite(step) and math.isfinite(ratio)):
            continue
        counts.append({"step": max(STEP_MIN, min(STEP_MAX, step)), "ratio": round(max(RATIO_MIN, min(RATIO_MAX, ratio)), 4), "on": bool(item.get("on", True))})
    counts = counts[:COUNTS_MAX]
    if not counts:
        n = int(legacy.get("max_stack") or 3)
        r = float(legacy.get("volume_ratio") or 0.5)
        counts = [{"step": 1.0, "ratio": round(max(RATIO_MIN, min(RATIO_MAX, r)), 4), "on": True} for _ in range(max(1, min(COUNTS_MAX, n)))]
    rel = tuple(x for x in dict.fromkeys(str(r).lower() for r in (ov.get("blockRelations") or ("symbol",))) if x in RELATIONS) or ("symbol",)
    st = str(ov.get("blockStackType") or "additive").lower()

    def num(key: str, default: float, lo: float, hi: float) -> float:
        try:
            v = float(ov.get(key, default))
        except (TypeError, ValueError):
            v = default
        return max(lo, min(hi, v)) if math.isfinite(v) else default
    raw_kinds = ov.get("blockKinds")
    kinds = tuple(k for k in KINDS if k in {str(x).lower() for x in raw_kinds}) if isinstance(raw_kinds, (list, tuple)) else ()
    if len(kinds) == len(KINDS):
        kinds = ()                      # every type = no rule
    last_n = int(num("blockAddLastN", 0, 0, 100))
    last_n = max(3, last_n) if last_n else 0
    return BlockCfg(counts=counts, stack_type=st if st in STACK_TYPES else "additive", shared_total=round(num("blockSharedTotal", 1.0, 0.1, 3.0), 4),
                    min_obs=int(num("blockMinObservations", 1, 1, 200)), pf_ratio=num("blockProfitFactorRatio", 0.8, PF_RATIO_MIN, PF_RATIO_MAX),
                    relations=rel, carry=bool(ov.get("blockCarry", False)), pause_steps=int(num("blockPauseSteps", 1, 0, 20)),
                    skip_first=int(num("blockSkipFirst", 1, 0, COUNTS_MAX)),
                    guard=ov.get("blockGuard") is True, target_share=round(num("blockTargetShare", 0.0, 0.0, 1.0), 4), kinds=kinds,
                    last_n=last_n, auto_min=int(num("blockAddAutoMin", min(15, last_n or 100), 3, last_n or 100)))


# ---- evidence ---------------------------------------------------------------------------------------------------------------------------------------

def new_record() -> List[float]:
    """[observations, gains, losses] - the cumulative evidence of one (relation, count)."""
    return [0, 0.0, 0.0]


def add_obs(rec: List[float], net: float) -> None:
    if not math.isfinite(net):
        return
    rec[0] += 1
    if net > 0:
        rec[1] += net
    elif net < 0:
        rec[2] += -net


def record_pf(rec: Sequence[float]) -> float:
    """gains / losses of the whole record: 99 without a loss but a gain, 1.0 (neutral) when every result was exactly zero, 0 when empty."""
    n, g, l_ = int(rec[0]), float(rec[1]), float(rec[2])
    if l_ > 0:
        return g / l_
    return 99.0 if g > 0 else (1.0 if n > 0 else 0.0)


def threshold(cfg: BlockCfg, floor: float, fired_ratio: float) -> float:
    """The PF the stack this count would create must clear: the parent Set's floor, raised by the volume the stack carries (block_engine's formula)."""
    # The Set's explicit range/step floor is authoritative. The legacy BlockBook
    # still uses its global minimum; it must not silently override this link.
    return max(float(floor), calculate_block_minimum_profit_factor(float(floor), max(PF_RATIO_MIN, min(PF_RATIO_MAX, cfg.pf_ratio)), fired_ratio, minimum_pf=1.0))


def base_return_contribution(net_return: float, entry_price: float, quantity_ratio: float, base_entry: float) -> float:
    """An add's cash result per unit of ORIGINAL base entry notional.

    Ratios size quantities, not notionals. An add at a different entry price
    therefore contributes net_return * qty_ratio * add_entry / base_entry.
    """
    return net_return * quantity_ratio * entry_price / base_entry


def target_covers_cost(entry: float, target: float, side: int, cost_fraction: float) -> bool:
    """A fixed-target add needs positive modeled net room even at its target.

    This is a feasibility bound, not a forecast that the target will be reached.
    Exit/trailing lanes that ignore a fixed TP must not use this bound.
    """
    return (all(math.isfinite(v) for v in (entry, target, cost_fraction)) and entry > 0 and target > 0
            and (target / entry - 1) * side - cost_fraction > 1e-12)


def count_passes(cfg: BlockCfg, n: int, records: Iterable[Optional[Sequence[float]]], executed: Iterable[Optional[Sequence[float]]], floor: float,
                 fired_ratio: float) -> bool:
    """Count n may add when EVERY relation's paper record has at least min_obs observations at a PF >= the threshold, and no relation's executed record
    (when it has min_obs adds) is under it."""
    thr = threshold(cfg, floor, fired_ratio + cfg.target_ratio(n))
    minimum = cfg.auto_min if cfg.last_n else cfg.min_obs
    seen = False
    for rec in records:
        seen = True
        if rec is None or int(rec[0]) < minimum or not all(math.isfinite(v) for v in rec) or record_pf(rec) + 1e-9 < thr:
            return False
    for rec in executed:
        if rec is not None and (not all(math.isfinite(v) for v in rec) or (int(rec[0]) >= minimum and record_pf(rec) + 1e-9 < thr)):
            return False
    return seen


def add_observation(cfg: BlockCfg, book: Dict, count: str, net: Optional[float], source: str) -> None:
    """Keep actual lifetime results apart from rolling add decisions and price probes."""
    known = net is not None and math.isfinite(net)
    if known and source in ("paper", "executed"):
        add_obs(book[source].setdefault(count, new_record()), net)
    if known and source == "executed":
        add_obs(book.setdefault("qualification", {}).setdefault(count, new_record()), net)
    if cfg.last_n:
        recent = "paperRecent" if source == "paper" else "decisionRecent"
        tape = book.setdefault(recent, {}).setdefault(count, [])
        tape.append(net if known else None)
        del tape[:-cfg.last_n]


def evidence_record(cfg: BlockCfg, book: Dict, count: str, paper: bool) -> Optional[List[float]]:
    if not cfg.last_n:
        return book["paper"].get(count) if paper else book.get("qualification", book["executed"]).get(count)
    tape = book.get("paperRecent" if paper else "decisionRecent", {}).get(count, ())
    if any(net is None for net in tape):
        return [len(tape), float("nan"), float("nan")]
    record = new_record()
    for net in tape:
        add_obs(record, net)
    return record


# ---- rules that only remove adds: parent type, share of the way to the target, deficit guard ------------------------------------------------------------

def kind_of_set(set_id: str) -> str:
    """The Set type from its id: "...:xt" an Exit Set, "...:tr<arm>:<give>" a trailing Set, else a base Set (set_engine.make_exit_id / make_trail_id)."""
    sid = str(set_id or "")
    if sid.endswith(":xt"):
        return "exit"
    return "trail" if _TRAIL_PART.search(sid) and not _STEP_PART.search(sid) else "base"


def kind_allowed(cfg: BlockCfg, kind: str) -> bool:
    """The parent's Set type may receive adds (no list = every type)."""
    return not cfg.kinds or str(kind) in cfg.kinds


def share_allows(cfg: BlockCfg, base_entry: float, add_price: float, target: float, side: int) -> bool:
    """A count on a fixed-target parent adds only while its price is at most target_share of the way from the base entry to the target. 0 = no rule;
    a target that is not beyond the entry (unreadable) allows nothing when the rule is on. Never use this for a parent that ignores its target."""
    if cfg.target_share <= 0:
        return True
    if not all(math.isfinite(v) for v in (base_entry, add_price, target)) or base_entry <= 0:
        return False
    way = (target / base_entry - 1) * side
    done = (add_price / base_entry - 1) * side
    return way > 0 and done <= cfg.target_share * way + 1e-12


def new_guard() -> Dict[str, float]:
    """{net, shadow}: the cumulative net of the book's executed adds (per unit of base notional) and, while that is in deficit, of the adds followed on paper."""
    return {"net": 0.0, "shadow": 0.0}


def guard_holds(cfg: BlockCfg, guard: Optional[Dict[str, Any]]) -> bool:
    """Adds are held: the guard is on and the executed adds are in deficit."""
    return bool(cfg.guard) and guard is not None and float(guard.get("net", 0.0)) < -GUARD_EPS


def guard_after_close(cfg: BlockCfg, guard: Optional[Dict[str, Any]], executed_part: float, shadow_part: float) -> Dict[str, float]:
    """The guard after a parent's close: its executed adds' net joins `net`, its paper adds' net (the adds held back while in deficit) joins `shadow`; once
    the paper adds have earned the deficit back both restart at zero and adding resumes. Unreadable parts change nothing."""
    out = {"net": float((guard or {}).get("net", 0.0)), "shadow": float((guard or {}).get("shadow", 0.0))}
    if math.isfinite(executed_part):
        out["net"] += executed_part
    if out["net"] < -GUARD_EPS:
        if math.isfinite(shadow_part):
            out["shadow"] += shadow_part
        if out["net"] + out["shadow"] >= 0:
            out = new_guard()
    else:
        out["shadow"] = 0.0             # not in deficit: nothing is being earned back
    return out


# ---- relations --------------------------------------------------------------------------------------------------------------------------------------

def relation_keys(cfg: BlockCfg, set_id: str, lane: str, side: str, symbol: str, pack: str, step: int) -> List[str]:
    """Each relation is contained within the parent Set, lane, symbol and direction."""
    symbol = symbol.strip().upper()
    if not symbol:
        raise ValueError("Block requires a symbol")
    out = []
    for r in cfg.relations:
        if r == "symbol":
            part = [r]
        elif r == "indication":
            part = [r, pack]
        elif r == "set":
            part = [r]
        elif r == "step":
            part = [r, pack, int(step)]
        else:
            continue
        out.append(json.dumps([5, set_id, lane, side, cfg.policy, *part, symbol], separators=(",", ":")))
    return out


def guard_key(relation_key: str, count: int) -> str:
    """A deficit belongs to one exact relation and one add count."""
    return json.dumps([relation_key, int(count)], separators=(",", ":"))


def count_life(book: Dict, count: str) -> Dict:
    return book.get("carryByCount", {}).get(count) or new_life()


def update_count_lives(cfg: BlockCfg, book: Dict, base_net: float, add_parts: Dict[str, float]) -> None:
    """Each carry is earned back against base plus that count's own fills."""
    if not cfg.carry:
        return
    lives = book.setdefault("carryByCount", {})
    for n in range(1, len(cfg.counts) + 1):
        if not cfg.active(n):
            continue
        count = str(n)
        own = base_net + add_parts.get(count, 0.0)
        life = lives.get(count)
        if life is None:
            if count in add_parts and own < 0:
                lives[count] = {"level": 1, "net": own, "pause": 0}
            continue
        if life["pause"] > 0:
            life["pause"] -= 1
        elif life["level"] > 0:
            life["net"] += own
            if life["net"] > 1e-12:
                life.update(level=0, net=0.0, pause=cfg.pause_steps)
        if life["level"] == 0 and life["pause"] == 0:
            lives.pop(count)


def relation_scale(cfg: BlockCfg, book: Dict) -> float:
    return 1.0 + sum(cfg.target_ratio(n) for n in range(1, len(cfg.counts) + 1)
                     if cfg.active(n) and count_life(book, str(n))["level"] > 0)


# ---- lifecycle --------------------------------------------------------------------------------------------------------------------------------------

def new_life() -> Dict[str, Any]:
    return {"level": 0, "net": 0.0, "pause": 0}


def carried_scale(cfg: BlockCfg, life: Dict[str, Any]) -> float:
    """The multiple of V0 the next parent of a relation opens at: 1 + the ratios of the counts up to its carried level (1.0 without carry or level)."""
    if not cfg.carry:
        return 1.0
    return 1.0 + sum(cfg.target_ratio(n) for n in range(1, int(life.get("level", 0)) + 1))


def life_after_close(cfg: BlockCfg, life: Dict[str, Any], parent_net: float, highest_fired: int) -> Dict[str, Any]:
    """Update a relation's lifecycle at a parent's close. parent_net is the base plus Block cash result divided by that parent's original base entry notional.
    This accumulates normalized returns, not wallet cash across differently sized parents. A net loss raises the carried level to the highest count the parent fired; at or above zero the level resets
    and `pause_steps` parents are paused. A paused relation counts a parent down."""
    out = dict(life)
    if not cfg.carry:
        # without carry nothing is inherited between parents and nothing pauses; the net is only kept for the statistics
        out.update(level=0, pause=0, net=float(out.get("net", 0.0)) + parent_net)
        return out
    if int(out.get("pause", 0)) > 0:
        out["pause"] = int(out["pause"]) - 1
    out["net"] = float(out.get("net", 0.0)) + parent_net
    if parent_net < 0 and highest_fired > int(out.get("level", 0)):
        out["level"] = int(highest_fired)
    if out["net"] > 1e-12 and int(out.get("level", 0)) > 0:
        out["level"] = 0
        out["net"] = 0.0
        out["pause"] = int(cfg.pause_steps)
    return out
