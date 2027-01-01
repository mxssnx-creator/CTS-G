"""The stage chain (Base -> Main -> Real) as a whole: every last-N window on its own, causal, neutral, costed once, debuggable.

These checks stand next to the engine's own self-tests (set_engine.self_test) and read the chain from outside:
  - each last-N window is judged on its own and the stage is their conjunction (changing another window's setting never moves it);
  - the per-window figures the stats report are the pooled figures of exactly the orders that window reads;
  - the chain is causal: an order's place in the Main / Real Set depends only on results that closed before its entry;
  - the chain is neutral: on results without persistence it adds no PF and removes none (the "drop" after a stage is the selection gap), and on results
    with persistence it lifts the PF of what follows (so a defect that destroyed persistence would show);
  - a Set's verdict ignores every other Set's tape;
  - costs: a net result is the gross move minus one PositionCost, stops and targets sit at the lane's distances, a live close and a replay row of the same
    gross move land on the same net;
  - a plain reading of the rules (scripts/main_stage_audit.naive_chain) and the process debug (scripts/stage_debug) agree with the engine's chain.
"""
from __future__ import annotations

import bisect
import math
import os
import random
import sys
from dataclasses import replace

from common import COST, ROOT, SMALL, T0, overlay, synth_bars  # noqa: F401
import set_engine as se
from set_engine import SetBook, StageParams, stage_chain, stage_verdicts

sys.path.insert(0, os.path.join(ROOT, "scripts"))

CFG_FULL = StageParams(base_long=20, base_short=8, gate_min=1, floor=1.25, max_dd_s=1e12, lookback_s=1e12, consistency=0.0, main_on=True, main_n=8, short_on=True,
                       short_windows=(4,), short_min=3, short_margin=1.0, neg_on=True, neg_windows=(2, 4), real_on=True, real_n=4, full_window=False)


def _tape(rng, n, kind="mixed", gap=60.0, hold=300.0, irregular=False):
    """Net results with exit times and entry times. kind: iid (no persistence), regime (results come in streaks), mixed. irregular: random gaps (mean `gap`)."""
    if kind == "iid":
        nets = [rng.choice((0.006, 0.004, -0.004, -0.005, -0.006)) for _ in range(n)]
    elif kind == "regime":
        nets, good = [], True
        for _ in range(n):
            if rng.random() < 0.04:
                good = not good
            p = 0.7 if good else 0.25
            nets.append(0.005 if rng.random() < p else -0.005)
    else:
        nets = [rng.choice((0.006, 0.005, -0.004, -0.005)) for _ in range(n)]
    if irregular:
        ts, t = [], 1000.0
        for _ in range(n):
            t += rng.expovariate(1.0 / gap)
            ts.append(t)
    else:
        ts = [1000.0 + gap * k for k in range(n)]
    ents = [t - hold for t in ts]
    return ts, ents, nets


def _configs():
    """A spread of window configurations, each a StageParams: the three Base windows and the three Main windows on and off, both modes, both window rules."""
    out = {"shipped-like": CFG_FULL}
    for full in (False, True):
        out[f"full={full}"] = replace(CFG_FULL, full_window=full)
    for n in (1, 2, 3):
        for pos in (True, False):
            out[f"base minimal {'+' if pos else '-'}{n}"] = replace(CFG_FULL, base_min_n=n, base_min_positive=pos)
            out[f"main minimal {'+' if pos else '-'}{n}"] = replace(CFG_FULL, main_min_n=n, main_min_positive=pos)
    for n in (1, 2, 3):
        out[f"base minimal both {n}"] = replace(CFG_FULL, base_min_n=n, base_min_both=True)
        out[f"main minimal both {n}"] = replace(CFG_FULL, main_min_n=n, main_min_both=True)
    out["both minimal"] = replace(CFG_FULL, base_min_n=2, base_min_positive=False, main_min_n=2, main_min_positive=True)
    out["no short windows"] = replace(CFG_FULL, base_short=0, short_on=False)
    out["main off"] = replace(CFG_FULL, main_on=False)
    out["negative off"] = replace(CFG_FULL, neg_on=False)
    out["consistency"] = replace(CFG_FULL, consistency=1.0)
    out["size-dependent PF floors"] = replace(CFG_FULL, size_floors=((4, 1.05), (8, 1.1), (20, 1.4)), long_floor=1.7)
    out["lookback 4000 s"] = replace(CFG_FULL, lookback_s=4000.0)
    out["drawdown limit 900 s"] = replace(CFG_FULL, max_dd_s=900.0, lookback_s=1e12)
    return out


def the_plain_reading_equals_the_chain():
    """scripts/main_stage_audit.naive_chain (sums in loops, no prefix sums, no shortcuts) and set_engine.stage_chain give the same Main, Real, Real Negative
    Sets and the same Main short window under every window configuration, on streaky, i.i.d. and mixed tapes with regular and irregular spacing (the lookback and drawdown-limit configurations bind on the irregular ones)."""
    import main_stage_audit as audit
    rng = random.Random(21)
    bad, n_cfg, n_tapes, orders = [], 0, 0, 0
    for label, P in _configs().items():
        n_cfg += 1
        for kind, gap, irr in (("regime", 60.0, False), ("iid", 600.0, False), ("mixed", 30.0, False), ("mixed", 200.0, True)):
            ts, en, nets = _tape(rng, 160, kind, gap, hold=rng.choice((120.0, 600.0)), irregular=irr)
            n_tapes += 1
            orders += len(ts)
            if stage_chain(ts, en, nets, P) != audit.naive_chain(ts, en, nets, P):
                bad.append((label, kind))
    return not bad, f"{n_cfg} configurations x 4 tapes ({orders} orders): chains differing from the plain reading: {bad[:4] or 0}"


def the_debug_trace_equals_the_engine():
    """scripts/stage_debug.trace_set follows the chain order by order: its flags rebuild the engine's lists exactly, the stop reasons are the stage rules'
    (orders / long / short / minimal at Base, main / mainshort / mainminimal at Main), and the verdict it prints is stage_verdicts of the same lists."""
    import stage_debug as dbg
    rng = random.Random(33)
    bad, reasons_seen, n = [], set(), 0
    for label, P in _configs().items():
        ts, en, nets = _tape(rng, 140, rng.choice(("regime", "mixed")), 60.0)
        tr = dbg.trace_set(ts, en, nets, P)
        ch = stage_chain(ts, en, nets, P)
        v = stage_verdicts([nets[k] for k in ch["main"]], [nets[k] for k in ch["real"]], [nets[k] for k in ch["realneg"]], ch["short_n"], P)
        n += 1
        ok = dbg.consistent(tr) and tr["main"] == ch["main"] and tr["real"] == ch["real"] and tr["realneg"] == ch["realneg"] and tr["verdict"] == v
        for o in tr["orders"]:
            reasons_seen.add(o["base_stop"] or o.get("main_stop") or "in Real Set")
        if not ok:
            bad.append(label)
        text = dbg.render(tr, 5)
        if "Main Set" not in text or "verdict now" not in text:
            bad.append(label + " (render)")
    want = {"orders", "long", "short", "minimal", "main", "mainshort", "mainminimal", "in Real Set"}
    return not bad and want <= reasons_seen, f"{n} configurations traced; mismatches {bad[:4] or 0}; stop reasons seen {sorted(reasons_seen)}"


def the_chain_is_causal():
    """An order's place in the Main, Real and Real Negative Sets depends only on results that closed before its entry: with every result that closes at or after
    a cut time replaced by noise, every order that was entered before the cut keeps its place, under every window configuration."""
    rng = random.Random(55)
    bad, n = [], 0
    for label, P in _configs().items():
        ts, en, nets = _tape(rng, 200, "mixed", 60.0, hold=400.0)
        base = stage_chain(ts, en, nets, P)
        cut = ts[rng.randint(40, 150)]
        alt = [rng.choice((0.02, -0.02, 0.0)) if t >= cut else x for t, x in zip(ts, nets)]
        other = stage_chain(ts, en, alt, P)
        n += 1
        for name in ("main", "real", "realneg"):
            a = [k for k in base[name] if en[k] < cut]
            b = [k for k in other[name] if en[k] < cut]
            if a != b:
                bad.append((label, name))
    return not bad, f"{n} configurations: orders entered before the cut moved when later results changed: {bad[:4] or 0}"


def the_chain_is_neutral_without_persistence_and_lifts_it_with():
    """The selection gap, measured on tapes. Results without persistence (i.i.d. per Set): the pooled PF of the Main Set (orders opened while Base passed) equals
    the PF of the whole tapes within noise while the PF at selection is far above it - a stage cannot add or remove PF from nothing. Results in streaks (a regime
    persists): the Main Set's PF rises above the tape's. A defect that made later orders worse (or better) than their selection implies would break the first
    or the second."""
    rng = random.Random(77)
    out = {}
    for kind in ("iid", "regime"):
        g_all = l_all = g_main = l_main = sel_g = sel_l = 0.0
        for _ in range(240):
            ts, en, nets = _tape(rng, 600, kind, 60.0, hold=200.0)
            P = replace(CFG_FULL, base_long=30, base_short=0, floor=1.25, main_on=False, neg_on=False, real_on=False)
            ch = stage_chain(ts, en, nets, P)
            g_all += sum(x for x in nets if x > 0)
            l_all += -sum(x for x in nets if x < 0)
            gpre, lpre = se.prefix_sums(nets)
            for k in ch["main"]:
                x = nets[k]
                g_main += max(x, 0.0)
                l_main += max(-x, 0.0)
                e = bisect.bisect_left(ts, en[k])
                s0 = max(0, e - 30)
                sel_g += gpre[e] - gpre[s0]
                sel_l += lpre[e] - lpre[s0]
        out[kind] = (g_all / l_all, g_main / l_main, sel_g / sel_l)
    iid_all, iid_main, iid_sel = out["iid"]
    reg_all, reg_main, reg_sel = out["regime"]
    ok = abs(iid_main - iid_all) < 0.06 and iid_sel > iid_all + 0.3 and reg_main > reg_all + 0.15
    return ok, (f"i.i.d. tapes: whole tape PF {iid_all:.3f}, Main Set {iid_main:.3f} (selection PF {iid_sel:.3f}); streaky tapes: whole {reg_all:.3f}, "
                f"Main Set {reg_main:.3f} (selection {reg_sel:.3f})")


def a_negative_window_of_cancelling_results_is_not_negative():
    """A Negative window whose results add up to exactly zero is not below zero, in the verdict (a direct sum) and in the chain (a difference of prefix sums, whose
    rounding can leave -1e-17): two results that cancel never open the Negative lane, a window under the tolerance does, and the chain and the verdict agree."""
    P = replace(CFG_FULL, neg_windows=(2,), main_on=True, short_on=False, base_short=0, base_long=3, gate_min=1, floor=0.5, real_on=False)
    cancel = stage_verdicts([0.3, 0.1, 0.2, -0.2], [], [], 8, P)["neg"]                # window [0.2, -0.2] = 0.0 exactly
    cancel2 = stage_verdicts([0.5, 0.005, -0.005], [], [], 8, P)["neg"]
    below = stage_verdicts([0.5, 0.005, -0.006], [], [], 8, P)["neg"]
    # through the chain: orders whose Main-Set results make a prefix-sum difference of about -1e-17 for a cancelling window; every Negative order of the chain must
    # satisfy the direct rule (its window sums below zero by more than the tolerance)
    rng = random.Random(4)
    bad = 0
    for _ in range(300):
        n = 80
        vals = [round(rng.choice((0.1, 0.2, 0.3, 0.7, -0.1, -0.2, -0.3, -0.7)) * 0.01, 4) for _ in range(n)]
        ts = [1000.0 + 60.0 * k for k in range(n)]
        en = [t - 100.0 for t in ts]
        ch = stage_chain(ts, en, vals, replace(P, base_long=2, neg_windows=(2,)))
        mn = [vals[k] for k in ch["main"]]
        mt = [ts[k] for k in ch["main"]]
        for k in ch["realneg"]:
            e = sum(1 for t in mt if t < en[k])
            if e < 2 or sum(mn[e - 2:e]) >= -1e-12:
                bad += 1
    return (not cancel) and (not cancel2) and below and bad == 0, f"[0.2, -0.2] negative={cancel}; [0.005, -0.005] negative={cancel2}; [0.005, -0.006] negative={below}; chain orders whose window does not sum below zero: {bad}"


def replay_and_current_verdict_use_the_same_pf_rounding():
    """Values either side of a four-decimal PF boundary have the same verdict in live scoring and the historical chain."""
    from common import ROOT
    import os
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import main_stage_audit as audit
    import stage_eval as sg
    p = replace(CFG_FULL, base_long=10, base_short=0, main_n=2, short_on=False, neg_on=False, real_on=False,
                floor=0.1, size_floors=((2, 1.25), (10, 0.1)), long_floor=0.1)
    ts = [1000.0 + i * 60 for i in range(4)]
    entries = [t - 1 for t in ts]
    cases = []
    for target, passes in ((1.24996, True), (1.24994, False)):
        vals = [0.01, 0.005, -0.005 / target, 0.001]
        chain = stage_chain(ts, entries, vals, p)
        current = stage_verdicts(vals[1:3], [], [], 2, p)["main"]
        base_params = replace(p, base_short=2, main_on=False)
        base_chain = stage_chain(ts[1:], entries[1:], vals[1:], base_params)
        b = SetBook()
        b.load(overlay(setGateWindow=10, setGateShortN=2, setMinPf=1.25))
        e = {"w": vals[1:3], "cf": 0.0, "floor_short": 1.25}
        cases.append((current, 3 in chain["real"], 2 in base_chain["main"], sg._short_ok(b, e), chain == audit.naive_chain(ts, entries, vals, p), passes))
    return all(row[:4] == (row[5],) * 4 and row[4] for row in cases), f"(current Main, replay Main, replay Base short, evaluator Base short, independent match, expected): {cases}"


def _scored_book(min_pf=None, **extra):
    """A book of the small Set grid with a streaky tape of 140 orders on every Set (seeded per Set: the same tapes in every book of a check), scored once, so that
    Sets pass the Base windows, the Main windows and Real in numbers worth comparing. min_pf: the floor every stage asks (None: the overlay's)."""
    b = SetBook()
    b.load(overlay(**{"stagesEnabled": True, "setGateWindow": 20, "setGateShortN": 8, "setGateMinTrades": 0, "mainGateN": 8, "mainShortWindows": [4], "mainShortMin": 3,
                      "realGateN": 4, "setMaxDdtHours": 36, **SMALL, **extra}))
    if min_pf is not None:
        b.min_pf = min_pf
    cf = b.cost_pct / 100.0
    last = 0.0
    for i, st in enumerate(b.by_idx):
        ts, en, nets = _tape(random.Random(1000 + i), 140, "regime", 60.0, hold=300.0)
        st.hist = [{"t": t, "pnl": x, "pnl_pct": x + cf, "hold_s": 300.0, "reason": "tp", "symbol": "X", "side": "LONG", "set_id": st.id} for t, x in zip(ts, nets)]
        st.live = []
        st.active = True
        last = max(last, ts[-1])
    b._now_for_checks = last + 60.0
    for st in b.by_idx:
        b._score_one(st, now=last + 60.0)
    return b


def every_window_is_judged_on_its_own():
    """Changing the setting of one window never moves another window's verdict: the Base long and short windows, the Main long and short windows and the
    Main minimal window are compared between books that differ only in the other windows' settings (same bars, same Sets)."""
    base = _scored_book(min_pf=1.1)
    alt_base_min = _scored_book(min_pf=1.1, setGateMinN=2, setGateMinMode="negative")                 # Base minimal on
    alt_main_min = _scored_book(min_pf=1.1, mainMinN=2, mainMinMode="negative")                       # Main minimal on
    alt_short_off = _scored_book(min_pf=1.1, mainShortEnabled=False)                                  # Main short off
    alt_base_short = _scored_book(min_pf=1.1, setGateShortN=5)                                        # Base short moved
    alt_main_long = _scored_book(min_pf=1.1, mainGateN=12)                                            # Main long moved
    n_sets = len(base.by_idx)
    diffs = {"base long vs base minimal": 0, "base short vs base minimal": 0, "base long vs main windows": 0, "main long vs main minimal": 0,
             "main long vs main short off": 0, "main short vs main minimal": 0, "base long vs base short": 0}
    for i in range(n_sets):
        s0, a, b, c, d = base.by_idx[i], alt_base_min.by_idx[i], alt_main_min.by_idx[i], alt_short_off.by_idx[i], alt_base_short.by_idx[i]
        diffs["base long vs base minimal"] += s0.base_long_ok != a.base_long_ok
        diffs["base short vs base minimal"] += s0.base_short_ok != a.base_short_ok
        diffs["base long vs main windows"] += s0.base_long_ok != b.base_long_ok or s0.base_long_ok != c.base_long_ok
        diffs["main long vs main minimal"] += (s0.stage or {}).get("main") != (b.stage or {}).get("main") or s0.main_pf != b.main_pf
        diffs["main long vs main short off"] += (s0.stage or {}).get("main") != (c.stage or {}).get("main") or s0.main_pf != c.main_pf
        diffs["main short vs main minimal"] += (s0.stage or {}).get("short") != (b.stage or {}).get("short") or s0.main_short_win != b.main_short_win
        diffs["base long vs base short"] += s0.base_long_ok != d.base_long_ok
    pf_rows = [base.snapshot()["pfBase"]["windows"], alt_main_min.snapshot()["pfBase"]["windows"]]
    # the long windows' pass counts do not depend on the other windows either
    same_counts = (pf_rows[0]["baseLong"]["sets"] == alt_base_min.snapshot()["pfBase"]["windows"]["baseLong"]["sets"]
                   == alt_main_min.snapshot()["pfBase"]["windows"]["baseLong"]["sets"]
                   and pf_rows[0]["baseShort"]["sets"] == alt_base_min.snapshot()["pfBase"]["windows"]["baseShort"]["sets"]
                   and pf_rows[0]["mainLong"]["pf"] == pf_rows[1]["mainLong"]["pf"])
    # a window's setting does change that window: Base short 5 vs 8 and Main long 12 vs 8 move their own figures somewhere
    own = (any(x.base_short_ok != y.base_short_ok or x.base_short_pf != y.base_short_pf for x, y in zip(base.by_idx, alt_base_short.by_idx))
           and any(x.main_pf != y.main_pf or x.main_n != y.main_n for x, y in zip(base.by_idx, alt_main_long.by_idx)))
    ok = all(v == 0 for v in diffs.values()) and same_counts and own
    return ok, f"{n_sets} Sets; verdicts moved by another window's setting: { {k: v for k, v in diffs.items() if v} or 0}; pass counts equal={same_counts}; own setting moves own window={own}"


def window_figures_pool_exactly_the_orders_each_window_reads():
    """pfBase.windows against the Sets' own streams: for every window the Sets that pass it alone, the share of the stage's population, the orders behind the PF
    and the pooled PF are recomputed from the Main / Real streams and the Base tape, not from the stored fields."""
    from position_cost import cost_as_frac
    b = _scored_book(min_pf=1.1, mainMinN=1, mainMinMode="positive", setGateMinN=1, setGateMinMode="positive")
    w = b.snapshot()["pfBase"]["windows"]
    cf = cost_as_frac(b.cost_pct)

    def pool(vals):
        gp, gl = sum(x for x in vals if x > 0), -sum(x for x in vals if x < 0)
        return round(se.pf_of(gp, gl), 4)
    base_only = [x for x in b.by_idx if not b.base_validation_reason(x)]
    tapes = {x.id: [se.finite(r.get("pnl_pct")) - cf for r in sorted(x.tape(), key=lambda r: se.finite(r.get("t"))) if r.get("pnl_pct") is not None] for x in b.by_idx}
    floor = b.min_pf
    want = {}
    # Base long / short / minimal
    pass_long = [x for x in b.by_idx if len(tapes[x.id][-b.gate_window:]) >= b.gate_min and pool(tapes[x.id][-b.gate_window:]) + 1e-9 >= floor and x.max_dd_s < b.max_dd_s]
    pass_short = [x for x in b.by_idx if len(tapes[x.id][-b.base_short:]) >= 1 and pool(tapes[x.id][-b.base_short:]) + 1e-9 >= floor]
    pass_min = [x for x in b.by_idx if tapes[x.id][-b.base_min_n:] and all(v > 0 for v in tapes[x.id][-b.base_min_n:])]
    want["baseLong"] = (len(pass_long), sum(len(tapes[x.id][-b.gate_window:]) for x in pass_long), pool([v for x in pass_long for v in tapes[x.id][-b.gate_window:]]))
    want["baseShort"] = (len(pass_short), sum(len(tapes[x.id][-b.base_short:]) for x in pass_short), pool([v for x in pass_short for v in tapes[x.id][-b.base_short:]]))
    want["baseMinimal"] = (len(pass_min), sum(len(tapes[x.id][-b.base_min_n:]) for x in pass_min), None)
    # Main long / short / minimal on the Main Sets of the Base-passing Sets
    m = {x.id: b._streams(x)[0] for x in base_only}
    pm = [x for x in base_only if m[x.id][-b.main_n:] and pool(m[x.id][-b.main_n:]) + 1e-9 >= floor]
    ps = [x for x in base_only if m[x.id][-(x.main_short_win or b.main_n):] and pool(m[x.id][-(x.main_short_win or b.main_n):]) + 1e-9 >= floor]
    pk = [x for x in base_only if m[x.id][-b.main_min_n:] and all(v > 0 for v in m[x.id][-b.main_min_n:])]
    want["mainLong"] = (len(pm), sum(len(m[x.id][-b.main_n:]) for x in pm), pool([v for x in pm for v in m[x.id][-b.main_n:]]))
    want["mainShort"] = (len(ps), sum(len(m[x.id][-(x.main_short_win or b.main_n):]) for x in ps), pool([v for x in ps for v in m[x.id][-(x.main_short_win or b.main_n):]]))
    want["mainMinimal"] = (len(pk), sum(len(m[x.id][-b.main_min_n:]) for x in pk), None)
    got = {k: (w[k]["sets"], w[k]["orders"], w[k]["pf"]) for k in want}
    bad = {k: (got[k], want[k]) for k in want if got[k][0] != want[k][0] or got[k][1] != want[k][1] or (got[k][2] != want[k][2] if want[k][2] is None else got[k][2] is None or abs(got[k][2] - want[k][2]) > 1e-3)}
    pops = (w["baseLong"]["pop"] == len(b.by_idx) and w["mainLong"]["pop"] == len(base_only) and w["baseShort"]["pop"] == len(b.by_idx))
    shares = all(abs(w[k]["pct"] - (100.0 * w[k]["sets"] / w[k]["pop"] if w[k]["pop"] else 0.0)) < 0.011 for k in want)
    chosen = sum(w["mainShort"]["chosen"].values()) == len(base_only)
    ok = not bad and pops and shares and chosen and w["baseMinimal"]["mode"] == "positive" and w["mainMinimal"]["on"]
    return ok, f"{len(b.by_idx)} Sets, {len(base_only)} past Base; windows (Sets / orders / PF): { {k: got[k] for k in want} }; mismatches {bad or 0}; populations {pops}; shares {shares}; chosen short windows add up {chosen}"


def every_config_set_is_independent_with_its_own_floor_and_execution_window():
    """Owner 2026-11-14 ("for EACH config Set independent"): with the last check before execution on (execGateN), lane rank on and the Auto floor learned per Set
    (minPfStepAutoScope "set"), replacing every other Set's tape by noise leaves a probe Set's stage verdicts, windows, lane, execution window and its OWN learned
    floor identical. Relational on purpose (not covered here): the group gate, Block relations, relation lanes and the step / pooled Auto fallback of a Set with too
    few own orders (the defaults)."""
    b = _scored_book(min_pf=1.1, execGateN=6, rankByLane=True)
    probe = [b.by_idx[0], b.by_idx[len(b.by_idx) // 2], b.by_idx[-1]]
    keys = ("gate_pf", "gate_n", "base_long_ok", "base_short_ok", "main_pf", "main_n", "main_short_win", "exe_pf", "neg_pf", "proc_total", "exe_total")
    snap = lambda: [({k: getattr(st, k) for k in keys}, b.gate_reason(st), dict(st.stage), b.lane_of(st)) for st in probe]
    before = snap()
    used_exec = any("exec" in dict(st.stage) for st in probe)
    rng = random.Random(5)
    cf = b.cost_pct / 100.0
    for st in b.by_idx:
        if st in probe:
            continue
        st.hist = [{"t": 1000.0 + 60.0 * i, "pnl": x, "pnl_pct": x + cf, "hold_s": 60.0, "reason": "tp", "symbol": "X", "side": "LONG"}
                   for i, x in enumerate(rng.choice((0.02, -0.02)) for _ in range(80))]
        st.proc_replayed = False
        b._score_one(st)
    after = snap()
    # the own Auto floor: learned from injected replay rows; the probe's floor must not move when every other tape changes
    import set_engine as se
    a = SetBook()
    a.load(overlay(**{**SMALL, "minPfByStep": True, "minPfStepAuto": True, "minPfStepAutoScope": "set", "minPfSetAutoMin": 5, "minPfStepAutoN": 5}))
    sets = [st for st in a.by_idx if st.kind == "base"][:6]

    from step_pf import _rows, BOUNDARY

    def learn(tapes):
        real = a._tape_rows
        a._tape_rows = lambda key, order, cutoff, until=None: [r for r in tapes.get(key, ()) if cutoff <= r[0] <= (float("inf") if until is None else until)]
        try:
            a._learn_step_floors(["S0-USDT"], BOUNDARY)
        finally:
            a._tape_rows = real
        return dict(a.set_floor_auto)

    probe_tape = _rows(100, 1500)                                       # a tape with a real relation: its own floor is learned above 1
    first = learn({st.id: (probe_tape if i == 0 else _rows(200 + i, 1500)) for i, st in enumerate(sets)})
    second = learn({st.id: (probe_tape if i == 0 else _rows(700 + i, 1500, signal=False)) for i, st in enumerate(sets)})
    own_same = sets[0].id in first and first.get(sets[0].id) == second.get(sets[0].id) and first[sets[0].id] > 1.0
    ok = before == after and used_exec and own_same
    return ok, (f"{len(probe)} probe Sets equal after {len(b.by_idx) - len(probe)} others became noise: {before == after}; execution window in the verdict: {used_exec}; "
                f"own floor of {sets[0].id} {first.get(sets[0].id)} -> {second.get(sets[0].id)} with every other tape replaced")


def a_set_verdict_ignores_every_other_set():
    """A Set's verdict, windows and chain depend on its own tape only: with every other Set's tape replaced by noise, the Set's fields are identical."""
    b = _scored_book(min_pf=1.1, mainMinN=1)
    probe = [b.by_idx[0], b.by_idx[len(b.by_idx) // 2], b.by_idx[-1]]
    keys = ("gate_pf", "gate_n", "base_long_ok", "base_short_ok", "base_short_pf", "main_pf", "main_n", "main_short_win", "main_short_pf", "exe_pf", "neg_pf", "proc_total", "exe_total")
    before = [({k: getattr(st, k) for k in keys}, b.gate_reason(st), dict(st.stage)) for st in probe]
    rng = random.Random(3)
    for st in b.by_idx:
        if st in probe:
            continue
        cf = b.cost_pct / 100.0
        st.hist = [{"t": 1000.0 + 60.0 * i, "pnl": x, "pnl_pct": x + cf, "hold_s": 60.0, "reason": "tp", "symbol": "X", "side": "LONG"}
                   for i, x in enumerate(rng.choice((0.02, -0.02)) for _ in range(80))]
        st.proc_replayed = False
        b._score_one(st)
    after = [({k: getattr(st, k) for k in keys}, b.gate_reason(st), dict(st.stage)) for st in probe]
    return before == after, f"{len(probe)} probe Sets; fields equal after {len(b.by_idx) - len(probe)} other Sets were replaced by noise: {before == after}"


def every_tp_range_builds_replays_and_exits_at_its_own_target():
    """Owner 2026-11-03: every TP step range works. With Micro .. Wide on (Long / Wide at SL ratio 1.0 at most, as shipped), both packs build base Sets in every
    range; the replay gives every range orders, the base Sets of every range leave by their own target, and every target exit sits exactly at +TP =
    step x 0.1 % + PositionCost (every stop at -SL), Wide included (3.3 .. 5.0 % after the cost); the shipped overlays switch every range on (x01 without Normal, owner 2026-11-04; the Micro range was switched off on 2026-11-05 and is back on since the 2026-11-06 replay)."""
    import json as _j, os as _o
    from position_cost import cost_as_frac, tp_range_of
    from common import PULSE
    b = SetBook()
    b.load(overlay(**{**SMALL, "stagesEnabled": True, "setGateWindow": 20, "setMaxDdtHours": 36, "setStepMax": 50, "setMinStep": 2,
                      "tpRanges": {"micro": True, "minimal": True, "short": True, "normal": True, "long": True, "wide": True},
                      "slMaxByRange": {"long": 1.0, "wide": 1.0}, "stratIndications": True, "stratGeneral": True, "setSlRatios": [0.5, 1.0, 2.0]}))
    for i in range(4):
        b.bars[f"S{i}-USDT"] = synth_bars(31 + i, 1500, drift=0.0012 if i % 2 == 0 else -0.0012, vol=0.006)
    b.replay_all(now=T0)
    built, orders, tps, worst_tp, worst_sl = {}, {}, {}, 0.0, 0.0
    for st in b.by_idx:
        if st.kind != "base":
            continue
        rng = tp_range_of(st.step)
        built.setdefault((st.pack, rng), 0)
        built[(st.pack, rng)] += 1
        sl_f, tp_f = se.lane_fracs(st, b.cost_pct, b.sl_min_steps)
        assert abs(tp_f - b.cost_pct / 100.0 - st.step * 0.001) < 1e-12, st.id
        for r in st.hist:
            orders[rng] = orders.get(rng, 0) + 1
            why = str(r.get("reason") or "").split(":")[0]
            if why == "tp":
                tps[rng] = tps.get(rng, 0) + 1
                worst_tp = max(worst_tp, abs(float(r["pnl_pct"]) - tp_f))
            elif why == "sl":
                worst_sl = max(worst_sl, abs(float(r["pnl_pct"]) + sl_f))
    ranges = ("micro", "minimal", "short", "normal", "long", "wide")
    every_built = all(built.get((p, r), 0) > 0 for p in ("general", "indications") for r in ranges)
    every_order = all(orders.get(r, 0) > 0 for r in ranges)
    every_tp = all(tps.get(r, 0) > 0 for r in ranges)
    files = [_o.path.join(PULSE, f"overlay-{v}-{c}.json") for v in ("bingx", "bybit") for c in ("x01", "x02")]
    # every range is on in the shipped overlays; owner 2026-11-04: the Normal range is off on x01 only (live PF 0.36 - 0.52 on both engines, x02 keeps it as the control)
    shipped = all(all((_j.load(open(f)).get("tpRanges") or {}).get(r, True) or (r == "normal" and f.endswith("overlay-bingx-x01.json")) or (r == "wide" and f.endswith("overlay-bingx-x02.json")) for r in ranges) for f in files)
    ok = every_built and every_order and every_tp and worst_tp < 1e-9 and worst_sl < 1e-9 and shipped
    return ok, (f"base Sets per (pack, range) {dict(sorted(built.items()))}; orders {orders}; target exits {tps}; target at +TP (max deviation {worst_tp:.1e}), "
                f"stop at -SL ({worst_sl:.1e}); shipped overlays switch every range on: {shipped}")


def costs_are_applied_once_and_lanes_sit_at_their_distances():
    """The replay's rows: net = gross move minus one PositionCost; a stop exit sits at -SL and a target exit at +TP of the Set's lane distances
    (set_engine.lane_fracs); the chain reads the net; a live close and a replay row of the same gross move land on the same net result."""
    from position_cost import cost_as_frac
    b = SetBook()
    b.load(overlay(**{"stagesEnabled": True, "setGateWindow": 20, "setMaxDdtHours": 36, **SMALL}))
    for i in range(4):
        b.bars[f"S{i}-USDT"] = synth_bars(11 + i, 1500, drift=0.0006 if i % 2 == 0 else -0.0006, vol=0.003)
    b.replay_all(now=T0)
    cf = cost_as_frac(b.cost_pct)
    n_rows = n_stop = n_tp = 0
    worst_net = worst_sl = worst_tp = 0.0
    for st in b.by_idx:
        sl_f, tp_f = se.lane_fracs(st, b.cost_pct, b.sl_min_steps)
        for r in st.hist:
            n_rows += 1
            worst_net = max(worst_net, abs(float(r["pnl"]) - (float(r["pnl_pct"]) - cf)))
            why = str(r.get("reason") or "").split(":")[0]
            if st.kind in ("base", "exit") and why == "sl":
                n_stop += 1
                worst_sl = max(worst_sl, abs(float(r["pnl_pct"]) + sl_f))
            elif st.kind == "base" and why == "tp":
                n_tp += 1
                worst_tp = max(worst_tp, abs(float(r["pnl_pct"]) - tp_f))
    # the chain's nets are the rows' nets
    st = max(b.by_idx, key=lambda x: len(x.hist))
    full = sorted((tuple(r.get(k) for k in se._ROW_KEYS) for r in st.hist if r.get("pnl_pct") is not None), key=lambda r: se.finite(r[0]))
    ch = b._chain_of(st, full)
    nets_chain = [x for _t, x in ch["main"]]
    # Several symbols can close at the same instant with different results. Check the
    # multiset of (time, net), rather than letting a timestamp-keyed dict overwrite them.
    from collections import Counter
    available = Counter((round(se.finite(r[0]), 3), round(se.finite(r[4]) - cf, 12)) for r in full)
    used = Counter((round(t, 3), round(x, 12)) for t, x in ch["main"])
    chain_ok = all(count <= available[key] for key, count in used.items())
    # a live close and a replay row with the same gross move
    st2 = b.by_idx[0]
    gross = 0.0031
    live = {"t": T0 + 99999.0, "symbol": "X", "side": "LONG", "pnl_pct": gross, "pnl": 1.0, "hold_s": 60.0, "reason": "tp", "set_id": st2.id, "client_id": "c1", "ours": True}
    b.on_live_close(live)
    row = st2.live[-1]
    live_net = se.finite(row["pnl"])
    ok = (n_rows > 200 and worst_net < 1e-12 and n_stop > 20 and worst_sl < 1e-9 and n_tp > 20 and worst_tp < 1e-9 and chain_ok and abs(live_net - (gross - cf)) < 1e-12)
    return ok, (f"{n_rows} rows: net = gross - {cf:.4f} (max deviation {worst_net:.1e}); {n_stop} stops at -SL (max deviation {worst_sl:.1e}); {n_tp} targets at +TP "
                f"(max deviation {worst_tp:.1e}); chain nets = row nets {chain_ok}; live close net {live_net:.5f} = gross {gross} - cost")


def the_statistics_relations_hold():
    """The stats' own relations, on a scored book with every window on: the Sets that passed Main are inside the Sets that passed Base, inside all; the valid Sets are
    the ones valid on the positive lane plus the ones valid on the Negative lane (which skips Main), inside the Sets that passed Base;
    the stage rows and the window rows count the same Sets (a stage's Sets are the ones that pass all of its windows, so never more than any one window);
    each stage's population is the stage before it; the pooled end figure is the pool of the valid Sets' long-window orders."""
    b = _scored_book(min_pf=1.1, mainMinN=1, mainMinMode="positive", setGateMinN=1, setGateMinMode="positive")
    pb = b.snapshot()["pfBase"]
    st, w = pb["stages"], pb["windows"]
    total = len(b.by_idx)
    reasons = {x.id: b.validation_reason(x) for x in b.by_idx}
    valid = [x for x in b.by_idx if not reasons[x.id]]
    gp = sum(x.gate_gp for x in valid)
    gl = sum(x.gate_gl for x in valid)
    rel = {
        "all Sets": pb["total"] == total == st["allSets"] == w["baseLong"]["pop"] == pb["unfiltered"]["sets"],
        "main <= base <= all, valid <= base": st["main"]["sets"] <= st["base"]["sets"] <= total and st["valid"]["sets"] <= st["base"]["sets"],
        "base stage = baseOnly": st["base"]["sets"] == pb["baseOnly"]["sets"] == pb["stageSets"]["base"],
        "Main figure uses Main PF-passing Sets": pb["main"]["sets"] == st["main"]["sets"] and pb["main"]["pf"] == st["main"]["pf"] and pb["main"]["n"] == st["main"]["n"],
        "all-lane Main pool is explicit": pb["mainAllLanes"]["sets"] == len(valid) and pb["mainAllLanes"]["n"] == sum(x.main_n for x in valid),
        "base stage <= each Base PF window": st["base"]["sets"] <= min(w["baseLong"]["sets"], w["baseShort"]["sets"]),
        "main stage <= each Main PF window": st["main"]["sets"] <= min(w["mainLong"]["sets"], w["mainShort"]["sets"]),
        "Main windows judge the Base-passing Sets": w["mainLong"]["pop"] == w["mainShort"]["pop"] == w["mainMinimal"]["pop"] == w["negative"]["pop"] == st["base"]["sets"],
        "Real judges the Main-passing Sets": w["real"]["pop"] == st["main"]["sets"],
        "Real Negative judges the Sets in a dip": w["realNeg"]["pop"] == w["negative"]["sets"],
        "valid = valid on the positive lane + valid on the Negative lane": st["valid"]["sets"] == pb["valid"] == len(valid) == st["real"]["sets"] + st["realNeg"]["sets"],
        "end figure = pool of the valid Sets' long windows": abs(pb["base"]["pf"] - round(gp / gl if gl > 0 else (99.0 if gp > 0 else 0.0), 4)) < 1e-9 and pb["base"]["n"] == sum(x.gate_n for x in valid),
        "shares": all(abs(w[k]["pct"] - (100.0 * w[k]["sets"] / w[k]["pop"] if w[k]["pop"] else 0.0)) < 0.011 for k in w),
        "validated share": abs(pb["validatedPct"] - round(100.0 * len(valid) / total, 2)) < 1e-9,
    }
    bad = [k for k, v in rel.items() if not v]
    return not bad, f"{total} Sets: valid {len(valid)}, Main {st['main']['sets']}, Base {st['base']['sets']}; relations broken: {bad or 0}"


def negative_lane_does_not_pollute_main_passing_pf():
    """The Negative fallback has its own population; it can pass while the positive Main PF fails."""
    b = SetBook()
    b.load(overlay(**{**SMALL, "setGateShortN": 0, "mainShortEnabled": False, "realGateEnabled": False, "mainNegEnabled": True}))
    a, c = [x for x in b.by_idx if x.kind == "base"][:2]
    b.by_idx = [a, c]
    b.sets = {x.id: x for x in b.by_idx}
    for x in (a, c):
        x.active, x.locked, x.last_error, x.gate_n, x.gate_pf, x.max_dd_s = True, False, "", 10, 2.0, 0.0
        x.gate_gp, x.gate_gl = 0.02, 0.01
        x.main_n = 10
    a.main_gp, a.main_gl = 0.02, 0.01
    a.stage = {"main": True, "short": True, "minimal": True, "pos": True, "neg": False, "negl": False}
    c.main_gp, c.main_gl = 0.01, 0.03
    c.stage = {"main": False, "short": True, "minimal": True, "pos": False, "neg": True, "negl": True}
    p = b.snapshot()["pfBase"]
    ok = (b.validation_lane(a) == "pos" and b.validation_lane(c) == "neg" and p["valid"] == 2
          and p["main"]["sets"] == 1 and p["main"]["pf"] == 2.0
          and p["mainAllLanes"]["sets"] == 2 and p["mainAllLanes"]["pf"] == 0.75)
    return ok, f"Main-pass PF {p['main']['pf']} on {p['main']['sets']}; all-lane PF {p['mainAllLanes']['pf']} on {p['mainAllLanes']['sets']}"


def stage_entry_history_survives_window_boundary():
    """Past qualifying evidence must neither vanish nor turn a past losing window into a one-win pass."""
    p = replace(CFG_FULL, base_long=5, base_short=0, gate_min=1, floor=1.25,
                size_floors=(), long_floor=0.0, lookback_s=100.0, max_dd_s=1e9,
                main_n=2, short_on=False, neg_on=False, real_n=2)
    ts = [35, 45, 55, 101, 106, 115]
    ent = [34, 44, 54, 100, 105, 114]
    losses = [-0.02, -0.02, -0.02, 0.01, 0.01, 0.01]
    wins = [0.01] * len(ts)
    l = stage_chain(ts, ent, losses, p, window_start=100)
    w = stage_chain(ts, ent, wins, p, window_start=100)
    lost_context = stage_chain(ts[3:], ent[3:], losses[3:], p)
    missing_context = stage_chain(ts[3:], ent[3:], wins[3:], p)
    # With the true prior losses no later order qualifies. With prior wins,
    # all three later orders are members of both stages. The old clipped
    # reconstruction gets both cases wrong.
    book = SetBook()
    book.load(overlay(**SMALL))
    book.lookback, book.cost_pct, book.short_on = 100.0 / 60.0, 0.0, False
    book.stage_params = lambda _pack, _st=None: p
    st = book.by_idx[0]
    tuples = [(t, 'S-USDT', 'LONG', x, x, t - e, 'test', st.id)
              for t, e, x in zip(ts, ent, wins)]
    book.set_processed(st, tuples, now=200)
    main_stream, real_stream, _negative, _short = book._streams(st, now=200)
    ok = (l['main'] == [] and l['real'] == [] and w['main'] == [3, 4, 5]
          and w['real'] == [3, 4, 5] and lost_context['main'] == [1, 2]
          and missing_context['main'] == [1, 2] and missing_context['real'] == [2]
          and main_stream == [0.01] * 3 and real_stream == [0.01] * 3)
    return ok, f"loss context main={l['main']} vs clipped={lost_context['main']}; win context real={w['real']} vs clipped={missing_context['real']}"


def replay_scores_visible_orders_using_entry_history():
    """A complete replay preserves stage admission from prior context while counting only the current window."""
    p = replace(CFG_FULL, base_long=5, base_short=0, gate_min=1, floor=1.25,
                size_floors=(), long_floor=0.0, lookback_s=6000.0, max_dd_s=1e9,
                main_n=2, short_on=False, neg_on=False, real_n=2)
    book = SetBook()
    book.load(overlay(**{**SMALL, 'holdEnabled': False, 'histLookbackAuto': False}))
    book.lookback, book.cost_pct, book.short_on, book.main_n, book.realst_n = 100, 0.0, False, 2, 2
    book.stage_params = lambda _pack, _st=None: p
    st = book.by_idx[0]
    book.by_idx, book.sets = [st], {st.id: st}
    symbol = 'S-USDT'
    book.bars[symbol] = synth_bars(31, 200)
    times = [35, 45, 55, 101, 106, 115]
    entries = [34, 44, 54, 100, 105, 114]
    rows = [dict(t=T0 + t * 60, symbol=symbol, side='LONG', pnl=0.01, pnl_pct=0.01,
                 hold_s=(t - e) * 60, reason='test', set_id=st.id) for t, e in zip(times, entries)]
    def replay(_symbol, hist, _now, on_step=None):
        hist[st.id].extend(rows)
    book._replay_symbol = replay
    book.replay_all(now=T0 + 200 * 60)
    first = (st.proc_total, st.exe_total, st.n, len(st.hist), book.progress.errors)
    book.replay_all(now=T0 + 202 * 60)
    second = (st.proc_total, st.exe_total, st.n, len(st.hist), book.progress.errors)
    return first == (3, 3, 3, 3, 0) and second == (2, 2, 2, 2, 0), f"first={first}; after one visible close expires={second}"


def debug_uses_each_window_pf_floor():
    """The trace must explain the same size-dependent gates that admit the Set."""
    import stage_debug as dbg
    p = replace(CFG_FULL, base_long=5, base_short=0, gate_min=1, floor=1.1,
                size_floors=((5, 2.0),), long_floor=2.0, lookback_s=1e9,
                max_dd_s=1e9, main_on=False, short_on=False, neg_on=False,
                base_min_n=0, main_min_n=0)
    tr = dbg.trace_set([10.0, 20.0, 30.0], [9.0, 19.0, 29.0], [0.03, -0.02, 0.01], p)
    last = tr['orders'][-1]
    ok = last['base_long_pf'] == 1.5 and last['base_stop'] == 'long' and not last['in_main'] and dbg.consistent(tr)
    return ok, f"PF={last['base_long_pf']} floor=2.0, stop={last['base_stop']}, consistent={dbg.consistent(tr)}"


def bounded_stage_window_matches_independent_vote():
    """Older evidence may establish an entry, but only in-window results may vote for today's short window."""
    rng = random.Random(284)
    p = replace(CFG_FULL, base_long=10, base_short=0, floor=1.0, main_n=8,
                short_windows=(4, 6), short_min=3, short_margin=1.0,
                lookback_s=4000.0, max_dd_s=1e9, size_floors=(), long_floor=0.0)
    failures = []
    for k in range(24):
        ts, ent, nets = _tape(rng, 160, 'regime', 60.0, hold=300.0)
        cut = ts[-1] - p.lookback_s
        full = stage_chain(ts, ent, nets, p)
        got = stage_chain(ts, ent, nets, p, window_start=cut)
        def included(window):
            out = []
            for i in full['main']:
                prior = [nets[j] for j in full['main'] if ent[i] - p.lookback_s <= ts[j] < ent[i]][-window:]
                gp = sum(x for x in prior if x > 0)
                gl = -sum(x for x in prior if x < 0)
                pf = round(se.pf_of(gp, gl), 4)
                if ts[i] >= cut and len(prior) >= (window if p.full_window else 1) and pf + 1e-9 >= p.floor_for(window):
                    out.append(nets[i])
            return out
        def pf(v):
            return se.pf_of(sum(x for x in v if x > 0), -sum(x for x in v if x < 0))
        ref = pf(included(p.main_n))
        best, chosen = ref, p.main_n
        for window in p.short_windows:
            v = included(window)
            candidate = pf(v)
            if len(v) >= p.short_min and candidate > best + se.SHORT_EPS and candidate >= ref * p.short_margin - se.SHORT_EPS:
                best, chosen = candidate, window
        expected = {lane: [i for i in full[lane] if ts[i] >= cut] for lane in ('main', 'real', 'realneg')}
        if any(got[lane] != expected[lane] for lane in expected) or got['short_n'] != chosen:
            failures.append(k)
    return not failures, f"24 independent entry-time reconstructions; mismatches={failures}"


def hold_selection_ignores_expired_candidate_evidence():
    """Past candidate results outside the configured window cannot choose the current hold."""
    reference = [(-1.0, 10.0), (1.0, 90.0)]
    alternative = [(10.0, 10.0), (-1.0, 90.0)]
    prefix = []
    for rows in (reference, alternative):
        values = [value for value, _ in rows]
        gains, losses = se.prefix_sums(values)
        prefix.append(([t for _, t in rows], gains, losses))
    cands = [(0, []), (10, [])]
    all_history = se.hold_choice_at(cands, prefix, 100.0, 50, 1, 1.0)
    window = se.hold_choice_at(cands, prefix, 100.0, 50, 1, 1.0, 20.0)
    return all_history == 1 and window == 0, f"unbounded candidate={all_history}; 20-second window candidate={window}"


def context_budget_includes_configured_hold():
    """A manual or automatic hold longer than the reference time stop contributes to historical warmup."""
    b = SetBook()
    b.load(overlay(**SMALL))
    b.lookback, b.warmup, b.hist_time_bars = 100, 16, 45
    b.main_on, b.neg_on, b.realst_on = True, False, True
    b.hold_auto, b.step_hold = False, {1: 720}
    manual = b.history_bars()
    b.step_hold, b.hold_auto = {}, True
    automatic = b.history_bars()
    return (manual == 300 + 16 + 2 * 720 and automatic == 300 + 16 + 2 * max(se.HOLD_AUTO_HIGH)), f"manual={manual}, automatic={automatic}"


def decision_clock_excludes_simultaneous_paper_close():
    """A decision sees strictly earlier paper closes; actual close accounting is retained."""
    b = SetBook()
    b.load(overlay(**{**SMALL, "holdEnabled": False, "histLookbackAuto": False}))
    st = b.by_idx[0]
    cf = b.cost_pct / 100.0
    st.hist = [{"t": T0 - 60, "pnl_pct": cf - .01, "pnl": -.01, "hold_s": 60, "reason": "sl"},
               {"t": T0, "pnl_pct": cf + .02, "pnl": .02, "hold_s": 60, "reason": "tp"}]
    st.live = [{"t": T0, "lane": "pos", "pnl_pct": .01, "net_pnl_pct": .009, "fee_source": "reported-fee"}]
    st.proc, st.exe = [(T0 - 60, -.01), (T0, .02)], [(T0 - 60, -.01), (T0, .02)]
    st.proc_total, st.proc_replayed = 2, True
    b._score_one(st, now=T0)
    at_decision = (st.gate_n, st.gate_pf)
    paper_streams = b._streams(st)[:2]
    displayed = len(b._tape_at(st, st.score_at, before=st.score_before))
    live_count = b.execution_stats(st, "pos", now=T0)["n"]
    b._score_one(st, now=T0 + 1)
    after = (st.gate_n, st.gate_pf)
    b._score_one(st)
    no_explicit_clock = st.gate_n
    ok = (at_decision == (1, 0.0) and paper_streams == ([-.01], [-.01]) and displayed == 1
          and after == (2, 2.0) and no_explicit_clock == 2 and live_count == 1)
    return ok, f"decision={at_decision}; paper streams={paper_streams}; displayed={displayed}; after={after}; implicit={no_explicit_clock}; actual close count={live_count}"


def owned_execution_windows_survive_earlier_paper_refresh():
    b = SetBook()
    b.load(overlay(**{**SMALL, "directionMode": "split", "histKeepLastComplete": False, "realGateN": 1}))
    long = next(st for st in b.by_idx if st.side > 0)
    short = next(st for st in b.by_idx if st.side < 0)
    row = {"t": T0 + 10, "set_id": long.id, "ours": True, "symbol": "S-USDT",
           "side": "LONG", "lane": "pos", "client_id": "owned", "pnl_pct": -.01}
    b.on_live_close({**row, "side": "SHORT"})
    b.on_live_close({**row, "lane": "unrecognized"})
    b.on_live_close(row)
    b.on_live_close({**row, "set_id": short.id, "side": "SHORT", "lane": "neg", "pnl_pct": .02})
    b._score_one(long, now=T0)
    current = b.execution_stats(long, "pos")
    prior = b.execution_stats(long, "pos", now=T0)
    other = b.execution_stats(short, "neg")
    ok = (b.live_unmatched == 2 and current["n"] == 1 and not current["allow"] and prior["n"] == 0
          and b.execution_stats(long, "neg")["n"] == 0 and b.execution_stats(short, "pos")["n"] == 0
          and other["n"] == 1 and other["allow"] and long.score_at == T0)
    return ok, f"unmatched={b.live_unmatched}, current={current['n'],current['allow']}, prior={prior['n']}, short negative={other['n']}"


def replay_decision_clock_excludes_simultaneous_close():
    """A full replay must not retain equal-time or future rows in a decision."""
    b = SetBook()
    b.load(overlay(**{**SMALL, "holdEnabled": False, "histLookbackAuto": False}))
    st = b.by_idx[0]
    b.by_idx, b.sets = [st], {st.id: st}
    symbol = "S-USDT"
    b.bars[symbol] = synth_bars(31, 200)
    rows = [dict(t=t, symbol=symbol, side="LONG", pnl=.01, pnl_pct=.01,
                 hold_s=60, reason="test", set_id=st.id) for t in (T0 - 60, T0, T0 + 60)]
    def replay(_symbol, hist, _now, on_step=None):
        hist[st.id].extend(rows)
    b._replay_symbol = replay
    b.replay_all(now=T0)
    at_decision = (st.n, st.gate_n, [row["t"] for row in st.hist])
    b.replay_all(now=T0 + 60)
    later = (st.n, st.gate_n, [row["t"] for row in st.hist])
    ok = at_decision == (1, 1, [T0 - 60]) and later == (2, 2, [T0 - 60, T0])
    return ok, f"decision={at_decision}; later={later}"


def decision_clock_matches_independent_base_windows():
    """Base windows agree with the independent simulator at and after equal-time closes."""
    import stage_eval as sg
    import stage_context_audit as context_audit
    b = SetBook()
    b.load(overlay(**{**SMALL, "holdEnabled": False, "histLookbackAuto": False}))
    st = b.by_idx[0]
    cf = b.cost_pct / 100.0
    ts = [T0 - 60, T0, T0]
    entries = [T0 - 120, T0 - 60, T0 - 60]
    gross = [cf - .01, cf + .02, cf - .005]
    st.hist = [{"t": t, "pnl_pct": p, "pnl": p - cf, "hold_s": t - e, "reason": "test"}
               for t, e, p in zip(ts, entries, gross)]
    tapes = sg.Tapes.__new__(sg.Tapes)
    tapes.cf, tapes.by_set = cf, {st.idx: (ts, entries, gross)}
    comparisons = []
    for pack in ("general", "signal.example"):
        st.pack = pack
        for now in (T0, T0 + 1):
            b._score_one(st, now=now)
            independent = sg.base_eval(b, tapes, st, now)
            comparisons.append((st.gate_n, st.gate_pf) == (independent["n"], independent["pf"]))
    b.by_idx, b.fresh_s, b.base_min_n = [st], 0, 0
    context_audit.sg = sg
    boundary = context_audit.compare_runtime_boundary(b, tapes, [T0])
    parity = (boundary["set_observations"] == 1 and boundary["different_n_or_pf"] == 0
              and not boundary["strict_pass_runtime_fail"] and not boundary["strict_fail_runtime_pass"])
    return all(comparisons) and parity, f"general/Signal-labeled, at/after close={comparisons}; boundary parity={parity}"


def set_and_lane_ids_never_collide():
    """Every Set has one id, and the Sets its orders form (<id>:main, :real, :realneg) are distinct from it and from every other Set's: an Exit Set (<pack>:1m:sl<r>:st<n>:xt)
    never reads as its base twin, a trailing Set never as either, in the book, in the snapshot's index and in the client id the live order carries."""
    b = SetBook()
    b.load(overlay(**{"stagesEnabled": True, "exitIgnoreTp": True}))
    ids = [x.id for x in b.by_idx]
    derived = [x + suf for x in ids for suf in (se.MAIN_SUFFIX, se.REAL_SUFFIX, se.REALNEG_SUFFIX)]
    allids = ids + derived
    exits = [x for x in b.by_idx if x.kind == "exit"]
    twins = {x.id[:-3] for x in exits}
    base_ids = {x.id for x in b.by_idx if x.kind == "base"}
    idx = b.snapshot()["index"]
    snap_ids = [r["id"] for r in idx]
    ok = (len(set(ids)) == len(ids) and len(set(allids)) == len(allids) and all(x.id.endswith(":xt") for x in exits) and twins <= base_ids and not (set(ids) & set(derived))
          and snap_ids == ids and all(r["mainId"] == r["id"] + ":main" and r["realId"] == r["id"] + ":real" for r in idx) and len(exits) > 100)
    return ok, f"{len(ids)} Sets, {len(derived)} derived Set ids, all distinct: {len(set(allids)) == len(allids)}; {len(exits)} Exit Sets, each with a base twin: {twins <= base_ids}"


def paper_scope_cutoffs_isolation_and_bounded_work():
    """An independent full-scan oracle checks the coordinator's bounded merge."""
    import subprocess
    result = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "test_paper_scopes.py")],
                            capture_output=True, text=True, timeout=30)
    return result.returncode == 0, (result.stdout.strip() or result.stderr.strip())[-450:]


def independent_strategy_switches():
    import subprocess
    result = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "test_strategy_switches.py")],
                            capture_output=True, text=True, timeout=30)
    return result.returncode == 0, (result.stdout.strip() or result.stderr.strip())[-450:]


def independent_all_range_stage_oracle():
    import subprocess
    result = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "test_independent_ranges.py")],
                            capture_output=True, text=True, timeout=30)
    return result.returncode == 0, (result.stdout.strip() or result.stderr.strip())[-450:]


def last_n_windows_are_independent_per_tp_range():
    """Owner 2026-11-04 ("stages and last N work for each config possibility / lane independent"): lastNByRange gives every TP range its own Base long / short, Main long /
    short candidates, Negative, Real and Real Negative windows. A Set of an overridden range is scored on ITS windows (the engine's _score_one numbers equal a plain
    reading of its last N results), a Set of any other range and the global values are untouched, a short window never exceeds its long window's ratio, the lanes
    (Real and Real Negative) take their own N, bad entries are dropped, and with no override the windows are the global ones."""
    import time as _t
    ov_range = {"minimal": {"baseLong": 12, "baseShort": 99, "mainLong": 10, "mainShort": [3, 5, 40], "negWindows": "1,2", "realN": 2, "realNegN": 3},
                "bogus": {"baseLong": 5}, "micro": {"baseLong": "x", "realN": 400}}
    parsed = se.last_n_by_range_of(ov_range)
    plain = SetBook()
    plain.load(overlay(**{**SMALL, "setStepMax": 6}, stratShortRange=False, stratGeneral=False, minPfByStep=False, setMinPf=0.5, setGateMinTrades=0, setMaxDdtHours=36))
    book = SetBook()
    book.load(overlay(**{**SMALL, "setStepMax": 6}, stratShortRange=False, stratGeneral=False, minPfByStep=False, setMinPf=0.5, setGateMinTrades=0, setMaxDdtHours=36, lastNByRange=ov_range))
    mins = [x for x in book.by_idx if x.kind == "base" and se.tp_range_of(book.step_bucket(x)) == "minimal"]
    micro = [x for x in book.by_idx if x.kind == "base" and se.tp_range_of(book.step_bucket(x)) == "micro"]
    wm, wmicro, wg = book.win(mins[0]), book.win(micro[0]), plain.win(plain.by_idx[0])
    cf = book.cost_pct / 100.0
    rows = []
    t0 = _t.time() - 5000
    for i in range(40):
        rows.append({"t": t0 + i * 60, "pnl": 0.0, "pnl_pct": (0.004 if i % 3 else -0.006) + cf, "hold_s": 30.0, "reason": "x"})
    scored = {}
    for tag, bk in (("override", book), ("plain", plain)):
        st = [x for x in bk.by_idx if x.kind == "base" and se.tp_range_of(bk.step_bucket(x)) == "minimal"][0]
        st.hist, st.live = [dict(r) for r in rows], []
        bk._score_one(st, now=t0 + 41 * 60)
        scored[tag] = (st.gate_n, st.base_short_n, round(st.gate_gp, 9), round(st.gate_gl, 9), st.stage_params if False else bk.stage_params(st.pack, st))
    nets = [r["pnl_pct"] - cf for r in rows][-12:]
    gp, gl = round(sum(x for x in nets if x > 0), 9), round(-sum(x for x in nets if x < 0), 9)
    P = scored["override"][4]
    ok = (set(parsed) == {"minimal", "micro"} and parsed["minimal"]["baseLong"] == 12 and parsed["minimal"]["mainShort"] == (3, 5, 40) and parsed["micro"] == {"realN": 200}
          and (wm.base_long, wm.main_n, wm.real_n, wm.real_neg_n, wm.neg_windows) == (12, 10, 2, 3, (1, 2))
          and wm.base_short == min(6, 99) and wm.short_windows == (3, 5)                      # long 12 x 0.5 = 6; long 10 x 0.5 = 5: 40 is over the cap
          and wmicro.base_long == wg.base_long and wmicro.real_n == 200 and wmicro.real_neg_n == 200 and wmicro.main_n == wg.main_n
          and scored["override"][:4] == (12, 6, gp, gl) and scored["plain"][0] == 40 and scored["plain"][1] == wg.base_short and scored["plain"][0] != scored["override"][0]
          and (P.base_long, P.base_short, P.main_n, P.real_n, P.real_neg_n) == (12, 6, 10, 2, 3)
          and book.gate_window_max == max(book.gate_window, 12) and plain.last_n_by_range == {} and plain.win(plain.by_idx[0]) == plain.win(None))
    return ok, f"override Set scored on {scored['override'][:2]} (plain reading gains {gp} losses {gl}), plain book {scored['plain'][:2]}; minimal windows {wm}; micro {wmicro}; parsed {parsed}"


def effective_window_statistics_follow_range_settings():
    b = SetBook()
    b.load(overlay(**{**SMALL, "setStepMax": 6}, lastNByRange={"minimal": {"baseLong": 12, "baseShort": 3,
        "mainLong": 10, "mainShort": [2, 3], "realN": 2, "realNegN": 3}}))
    got = b._pf_split()["windows"]
    expected = {}
    for key, field in (("baseLong", "base_long"), ("baseShort", "base_short"), ("mainLong", "main_n"),
                       ("real", "real_n"), ("realNeg", "real_neg_n")):
        counts = {}
        for st in b.by_idx:
            val = str(getattr(b.win(st), field))
            counts[val] = counts.get(val, 0) + 1
        expected[key] = counts
    ok = all(got[key]["configuredSets"] == counts for key, counts in expected.items())
    ok = ok and got["real"]["configuredSets"] != got["realNeg"]["configuredSets"]
    return ok, str(expected)


def the_execution_window_is_the_last_step_of_real():
    """execGateN (10 .. 35 step 5): after Base, Main and the Real window, the newest N results of the lane's Real Set must pass the same floor again; 0 is off.
    Real window 30 passes on a long good run, the newest 10 are all losses: the exec window stops it and the Real window alone does not."""
    from set_engine import StageParams, stage_verdicts
    base = dict(base_long=5, base_short=0, gate_min=1, floor=1.25, max_dd_s=1e12, lookback_s=1e12, consistency=0.0, main_on=False, main_n=8, short_on=False,
                short_windows=(4,), short_min=8, short_margin=1.02, neg_on=False, neg_windows=(5,), real_on=True, real_n=30)
    real = [1.0] * 20 + [-0.5] * 10               # window 30: gains 20, losses 5 -> PF 4; newest 10: PF 0; newest 15: 1.0; newest 20: 2.0
    off = stage_verdicts([], real, [], 0, StageParams(**base))
    out = {n: stage_verdicts([], real, [], 0, StageParams(**base, exec_n=n)) for n in (10, 15, 20, 25, 30, 35)}
    good = [1.0] * 30 + [1.0] * 5
    ok_all = stage_verdicts([], good, [], 0, StageParams(**base, exec_n=35))
    ok = off["pos"] and not out[10]["pos"] and not out[10]["exec"] and out[10]["exec_pf"] == 0.0 and out[10]["real"] is False and not out[15]["pos"]
    ok = ok and out[20]["pos"] and ok_all["pos"] and ok_all["exec"] and out[35]["exec_n"] == 30
    return ok, f"off pos={off['pos']}; exec 10 pos={out[10]['pos']} pf={out[10]['exec_pf']}; exec 15 pos={out[15]['pos']}; exec 20/25/30/35 pos={[out[n]['pos'] for n in (20, 25, 30, 35)]}"


def continuous_stage_progress_accepts_already_open_positions():
    """Once the current Base -> Main -> Real -> Exec path qualifies, continuous mode carries
    all open positions through that path immediately. The same-time close is excluded from
    the qualification sample; entry-time mode keeps its older, sequential admission behavior."""
    from stage_grid import StageGrid, StageHistory
    common = {
        "base": {"long": [10], "short": [0], "last": [0]},
        "main": {"longModes": ["inherit"], "short": [0], "last": [0]},
        "real": {"longModes": ["inherit"], "short": [0], "last": [0]},
        "exec": {"longModes": ["inherit"], "short": [0], "last": [0]},
    }
    closes = [60.0 * i for i in range(1, 81)]
    entries = [t - 50.0 for t in closes]
    nets = [0.01] * len(closes)
    now = closes[-1] + 1.0
    # A large same-clock loss would fail the last-N sample if it were admitted early.
    closes.append(now)
    entries.append(now - 60.0)
    nets.append(-1.0)
    open_entries = [300.0, 600.0, now]
    outcomes = {}
    for continuous in (False, True):
        grid = StageGrid.from_settings({"enabled": True, "continuous": continuous, **common})
        history = StageHistory(grid, closes, entries, nets, 100000.0, lambda _n: 1.02)
        result = history.evaluate(now, streams=True)
        accepted = history.open_progress(result.path, open_entries, now)
        outcomes[continuous] = (len(result.path), tuple(x.qualified for x in result.counts), tuple(x.orders for x in result.counts), accepted)
    legacy, live = outcomes[False], outcomes[True]
    ok = (legacy[:3] == live[:3] == (4, (1, 1, 1, 1), (10, 10, 10, 10))
          and legacy[3] == (1, 1, 1, 1) and live[3] == (3, 3, 3, 3))
    return ok, f"path stages / qualified / samples / accepted opens: entry-time={legacy}; continuous={live}; same-time close excluded"



def the_whole_window_asks_the_floor_and_its_parts_only_the_block_pf():
    """stageBlockPf against a plain reading (loops, no prefix sums) through all four stages: a lane passes when its whole window reads the Set's floor and each part
    (last, short, long) the block PF; every stage judges only its own Set, the orders opened while the lane before passed. With and without the learned floors, one
    engine book carries the key into its history, and a stricter part rule never admits more."""
    import random
    import stage_grid as g
    grid = g.StageGrid.from_settings({"enabled": True, "base": {"long": [10], "short": [6], "last": [2], "lastModes": ["positive"], "shortModes": ["positive"]},
                                      "main": {"longModes": ["inherit"], "short": [8], "last": [1], "lastModes": ["positive"], "shortModes": ["positive"]},
                                      "real": {"longModes": ["none"], "short": [8], "last": [1], "lastModes": ["positive"], "shortModes": ["positive"]},
                                      "exec": {"longModes": ["none"], "short": [4], "last": [1], "lastModes": ["positive"], "shortModes": ["positive"]}})
    rng, back, bad, reached, admitted = random.Random(5), 40 * 3600.0, [], [0] * 4, {}

    def pf(v):
        up, down = sum(x for x in v if x > 0), -sum(x for x in v if x < 0)
        return up / down if down else (math.inf if up > 0 else 0.0)

    def plain(rows, now, floor, part):
        tape, out = rows, []
        for w in ((2, 6, 10), (1, 8, 10), (1, 8), (1, 4)):
            def passes(when):
                seen = [r[2] for r in tape if when - back <= r[0] < when]
                if len(seen) < sum(w) or pf(seen[-sum(w):]) < floor:
                    return False
                end = len(seen)
                for n in w:
                    if pf(seen[end - n:end]) < part:
                        return False
                    end -= n
                return True
            ok = passes(now)
            out.append(int(ok))
            if not ok:
                return out + [0] * (4 - len(out))
            tape = [r for r in tape if passes(r[1])]
        return out
    for seed in range(60):
        t, rows = 0.0, []
        for _ in range(110):
            t += 60.0 * rng.randint(1, 20)
            rows.append((t, t - 60.0 * rng.randint(1, 40), 0.011 if rng.random() < 0.7 else -0.0093 * rng.choice((0.8, 1.0, 1.3))))
        for part in (0.0, 1.0, 1.4):
            for auto in (None, g.WindowAuto(1.7, 10 ** 6, (1.7, 1.8), 5.0, 0.0)):
                h = g.StageHistory(grid, *zip(*rows), back, lambda _: 1.7, window_auto=auto, block_pf=part)
                for now in (rows[80][0] + 1.0, rows[-1][0] + 1.0):
                    got = [int(c.qualified > 0) for c in h.evaluate(now).counts]
                    want = plain(rows, now, 1.7, part or 1.7)
                    admitted[part] = admitted.get(part, 0) + got[0]
                    reached = [a + b for a, b in zip(reached, got)]
                    if got != want:
                        bad.append((seed, part, auto is not None, got, want))
    b = SetBook()
    b.load(overlay(stageLastN={"enabled": True}, stageBlockPf=1.0, minPfStepAutoLow=2.0, minPfStepAutoHigh=3.0))
    keep = SetBook()
    keep.load(overlay(stageLastN={"enabled": True}))
    st = b.by_idx[0]
    wired = (b.grid_history(st).block_pf, keep.grid_history(st).block_pf, b.step_auto_candidates()[0], b.step_auto_candidates()[-1], b.manual_step_floor_for(st) >= 2.0,
             max(keep.step_auto_candidates()), b._evaluation_config != keep._evaluation_config)
    ok = not bad and min(reached) > 5 and admitted[1.0] > admitted[1.4] > admitted[0.0] and wired == (1.0, 0.0, 2.0, 3.0, True, 2.0, True)
    return ok, f"stages passed {reached}, Base lanes by part rule {admitted}, wired {wired}, differing {bad[:3]}"


def the_longest_drawdown_time_is_each_tp_steps_own():
    """maxDdtByStep: the same orders, with one drawdown of 6 hours inside the Base window, pass every step but the one whose limit is shorter; the classic gate, the
    stage grid (kernel and Python) and the evaluation signature read the same limit."""
    out = {}
    for name, table in (("off", None), ("own", {"10": 4, "12": 8, "junk": 3, "99": 1})):
        b = SetBook()
        b.load(overlay(stageLastN={"enabled": True, "base": {"long": [10], "short": [6], "last": [1]}}, setMaxDdtHours=24, minPfStepAuto=False, minPfStepRatio=0.05,
                       **({"maxDdtByStep": table} if table else {})))
        t0, rows = 1e6, []
        for k in range(17):
            t = t0 + 60.0 * k + (6 * 3600.0 if k >= 5 else 0.0)
            rows.append((t, t - 30.0, -0.004 if k in (4, 11) else 0.006))
        now = rows[-1][0] + 1.0
        for step in (10, 11, 12):
            st = next(x for x in b.by_idx if x.kind == "base" and x.step == step)
            out[name, step] = (b.grid_history(st, closes=[r[0] for r in rows], entries=[r[1] for r in rows], nets=[r[2] for r in rows]).evaluate(now).counts[0].qualified > 0,
                               b.max_dd_of(st) / 3600.0, b.stage_params(st.pack, st).max_dd_s / 3600.0)
        out[name] = b._evaluation_config
    want = {("off", 10): 24.0, ("off", 11): 24.0, ("off", 12): 24.0, ("own", 10): 4.0, ("own", 11): 24.0, ("own", 12): 8.0}
    ok = all(out[k] == (h > 6, h, h) for k, h in want.items()) and out["off"] != out["own"]
    return ok, str({f"{k[0]}:{k[1]}": v for k, v in out.items() if isinstance(k, tuple)})


CHECKS = [
    ("stages.continuous-stage-progress-accepts-already-open-positions", continuous_stage_progress_accepts_already_open_positions),
    ("stages.the-longest-drawdown-time-is-each-tp-steps-own", the_longest_drawdown_time_is_each_tp_steps_own),
    ("stages.the-whole-window-asks-the-floor-and-its-parts-only-the-block-pf", the_whole_window_asks_the_floor_and_its_parts_only_the_block_pf),
    ("stages.the-execution-window-is-the-last-step-of-real", the_execution_window_is_the_last_step_of_real),
    ("stages.effective-window-statistics-follow-range-settings", effective_window_statistics_follow_range_settings),
    ("stages.last-n-windows-are-independent-per-tp-range", last_n_windows_are_independent_per_tp_range),
    ("stages.independent-all-range-oracle", independent_all_range_stage_oracle),
    ("stages.independent-strategy-switches", independent_strategy_switches),
    ("stages.paper-scope-clock-isolation-and-bounded-work", paper_scope_cutoffs_isolation_and_bounded_work),
    ("stages.entry-history-survives-window-boundary", stage_entry_history_survives_window_boundary),
    ("stages.replay-scores-visible-orders-using-entry-history", replay_scores_visible_orders_using_entry_history),
    ("stages.debug-uses-each-window-pf-floor", debug_uses_each_window_pf_floor),
    ("stages.bounded-stage-window-matches-independent-vote", bounded_stage_window_matches_independent_vote),
    ("stages.hold-selection-ignores-expired-candidate-evidence", hold_selection_ignores_expired_candidate_evidence),
    ("stages.context-budget-includes-configured-hold", context_budget_includes_configured_hold),
    ("stages.decision-clock-excludes-simultaneous-paper-close", decision_clock_excludes_simultaneous_paper_close),
    ("stages.owned-execution-windows-survive-earlier-paper-refresh", owned_execution_windows_survive_earlier_paper_refresh),
    ("stages.replay-clock-excludes-simultaneous-close", replay_decision_clock_excludes_simultaneous_close),
    ("stages.decision-clock-matches-independent-base", decision_clock_matches_independent_base_windows),
    ("stages.replay-and-current-verdict-use-same-pf-rounding", replay_and_current_verdict_use_the_same_pf_rounding),
    ("stages.negative-lane-does-not-pollute-main-passing-pf", negative_lane_does_not_pollute_main_passing_pf),
    ("stages.every-window-is-judged-on-its-own", every_window_is_judged_on_its_own),
    ("stages.window-figures-pool-exactly-the-orders-each-window-reads", window_figures_pool_exactly_the_orders_each_window_reads),
    ("stages.the-plain-reading-equals-the-chain", the_plain_reading_equals_the_chain),
    ("stages.the-debug-trace-equals-the-engine", the_debug_trace_equals_the_engine),
    ("stages.the-chain-is-causal", the_chain_is_causal),
    ("stages.a-negative-window-of-cancelling-results-is-not-negative", a_negative_window_of_cancelling_results_is_not_negative),
    ("stages.the-chain-is-neutral-without-persistence-and-lifts-it-with", the_chain_is_neutral_without_persistence_and_lifts_it_with),
    ("stages.a-set-verdict-ignores-every-other-set", a_set_verdict_ignores_every_other_set),
    ("stages.every-config-set-is-independent-with-its-own-floor-and-execution-window", every_config_set_is_independent_with_its_own_floor_and_execution_window),
    ("stages.the-statistics-relations-hold", the_statistics_relations_hold),
    ("stages.set-and-lane-ids-never-collide", set_and_lane_ids_never_collide),
    ("stages.costs-are-applied-once-and-lanes-sit-at-their-distances", costs_are_applied_once_and_lanes_sit_at_their_distances),
    ("stages.every-tp-range-builds-replays-and-exits-at-its-own-target", every_tp_range_builds_replays_and_exits_at_its_own_target),
]
