"""Replay aligned 1m or 10s OHLCV files with closed-minute signal decisions."""

import argparse
from collections import Counter, defaultdict
from bisect import bisect_right
import json
from pathlib import Path
import sys
import numpy as np

PULSE = Path(__file__).resolve().parents[1] / "server/pulse"
sys.path.insert(0, str(PULSE))
import core_engine
from block_matrix import keys as block_keys
import core_lane
import lane_book
import signed_lanes
import real_core
import strategy_core


def score_entries(entries, tape, end, i, runner, book=None):
    floor = core_lane.entry_floor(book or {}, runner.entry_pf)
    ordered = sorted(tape)
    times = [x[0] for x in ordered]
    # In a long replay live Axis, Relate and Block still see only the live
    # history horizon. Keep the same close boundary as the per-book PF check.
    local = defaultdict(list)
    for x, sid, symbol, _, net, _ in ordered:
        local[sid, symbol].append((x, net))
    for row in entries:
        t = row["t"]
        if t >= end:
            continue
        k = bisect_right(times, t)
        if k < 25 or times[k - 25] <= t - runner.days * 86400000:
            continue
        score = core_lane.trailing_pf(ordered, k)
        if score >= floor:
            history = local[row["set"], row["symbol"]]
            last = bisect_right(history, (t, float("inf")))
            nets = [
                v
                for x, v in history[max(0, last - 60) : last]
                if x > t - runner.days * 86400000
            ]
            yield t, -score, i, row["symbol"], dict(row, nets=nets)


def replay(
    folder,
    minutes,
    profile=None,
    entry_pf=None,
    guard_pf=None,
    compare=False,
    limit=None,
    legacy_block=False,
    previous_block=False,
    block_audit=False,
    symbols=None,
    stages=None,
    report=None,
    overall=None,
    real_n=None,
    real_dca=False,
    retain_legacy=False,
    confirm_end=0,
    rising=False,
    stage_report=None,
    ten_second=False,
    hour_risk=False,
    hour_floors=None,
    prefer_pf=False,
    block_step_periods=False,
    block_stress_bps=0.,
    paper_slots=None,
    paper_per_step=None,
    paper_cohort_n=0,
    paper_step_caps=None,
    paper_pool=None,
    strategies=None,
    strategy_edge_stress_bps=0.,
    paper_daily_budget=0.,
    paper_daily_retain=0.,
    paper_daily_trigger=0.,
    dca_triggers=None,
):
    cfg = json.loads((PULSE / "overlay-bingx-x01.json").read_text())
    runner = core_lane.LaneRunner(None, print)
    runner.cfg = core_engine.CoreConfig.from_overlay(cfg)
    runner.load(cfg, runner.cfg.cost)
    if strategies is not None:
        if compare:
            raise ValueError("use independent strategy selection or compare, not both")
        if len(set(strategies)) != len(strategies) or set(strategies) - set(runner.flags):
            raise ValueError("invalid strategy selection")
        runner.flags = {k: k in strategies for k in runner.flags}
        runner.books = [{**b, **runner.flags} for b in runner.books]
    if not 0 <= strategy_edge_stress_bps <= 20:
        raise ValueError("invalid strategy stress")
    runner.cfg.strategy_edge_stress_bps = strategy_edge_stress_bps
    if not 0 <= paper_daily_budget <= 1 or not 0 <= paper_daily_retain <= 1 or not 0 <= paper_daily_trigger <= 1:
        raise ValueError("invalid daily paper risk")
    runner.paper_daily_budget = paper_daily_budget
    runner.paper_daily_retain = paper_daily_retain
    runner.paper_daily_trigger = paper_daily_trigger
    runner.paper_weight_scale = 1.0
    if paper_slots is not None:
        runner.paper_weight_scale = paper_slot_scale(runner.cfg.max_lots, paper_slots)
        runner.cfg.max_lots = paper_slots
    if paper_per_step is not None and (type(paper_per_step) is not int or not 1 <= paper_per_step <= runner.cfg.max_lots):
        raise ValueError("invalid maximum paper lots per TP step")
    runner.paper_per_step = paper_per_step
    if type(paper_cohort_n) is not int or not 0 <= paper_cohort_n <= 30:
        raise ValueError("invalid paper cohort risk window")
    runner.paper_cohort_n = paper_cohort_n
    caps = {}
    for step, count in paper_step_caps or ():
        if step in caps or step <= 0 or type(count) is not int or not 1 <= count <= runner.cfg.max_lots:
            raise ValueError("invalid or duplicate paper TP cap")
        caps[step] = count
    runner.paper_step_caps = caps
    runner.paper_pool = None
    if paper_pool is not None:
        count, *steps = paper_pool
        if not steps or len(set(steps)) != len(steps) or min(steps) <= 0 or not 1 <= count <= runner.cfg.max_lots:
            raise ValueError("invalid paper TP pool")
        runner.paper_pool = (count, frozenset(steps))
    if not 0 <= block_stress_bps <= 20:
        raise ValueError("invalid Block cost stress")
    if block_step_periods:
        runner.cfg.block_step_periods = True
    if block_stress_bps:
        runner.cfg.block_stress_bps = block_stress_bps
    if overall is not None:
        runner.cfg.relate_overall = overall
        runner.cfg.block_complete_groups = overall
        runner.cfg.block_unconfirmed = 0.9 if overall else 1.0
        runner.cfg.axis_windows = (4, 8, 12) if overall else ()
    if symbols is not None:
        runner.symbols = symbols
    if stages is not None:
        runner.stages = stages
    if prefer_pf:
        runner.stages = dict(runner.stages, preferPf=True)
    if hour_floors is not None:
        if len(hour_floors) != 3 or any(not 1 <= v < float("inf") for v in hour_floors):
            raise ValueError("invalid hourly entry floors")
        runner.hour_floors = dict(zip(("weak", "neutral", "strong"), hour_floors))
    if real_n is not None:
        runner.stages = dict(
            runner.stages,
            coreSource="real",
            coreN=real_n,
            paperDca=real_dca,
            paperDcaTriggers=tuple(dca_triggers or (.4,)),
            confirmEndN=confirm_end,
            nondecreasingPF=rising,
        )
    if dca_triggers is not None and (not real_dca or len(set(dca_triggers))!=len(dca_triggers) or any(not 0 < v < 1 for v in dca_triggers)):
        raise ValueError("DCA triggers require paper DCA and distinct ratios in (0,1)")
    real = runner.stages.get("coreSource") == "real"
    if not real and (retain_legacy or real_dca or rising or confirm_end):
        raise ValueError("These research options require Real Core PF")
    if real and (compare or not runner.stages.get("enabled")):
        raise ValueError(
            "Real qualification needs signed lanes and independent strategy runs"
        )
    if legacy_block:
        runner.cfg.block_auto = False
    if previous_block:
        runner.cfg.block_local_n = 0
        runner.cfg.block_risk_adjust = False
    if entry_pf is not None:
        runner.entry_pf = max(1.0, entry_pf)
    if guard_pf is not None:
        runner.guard_pf = max(1.0, guard_pf)
    if profile is not None:
        import screen_book

        runner.books = screen_book.selected(runner.cost, runner.flags, profile)
    execution = None
    if ten_second:
        from x01_gate import aligned
        if symbols is not None:
            raise ValueError("10s execution needs a standalone basket")
        bars, execution = aligned(folder, minutes + int(runner.days * 1440), limit)
    else:
        bars = {
            s: strategy_core.Bars(*np.load(folder / (s + ".npy"), allow_pickle=False))
            for s in runner.symbols[:limit]
        }
        bars = {s: b.tail(minutes + int(runner.days * 1440)) for s, b in bars.items()}
    end = min(b.t[-1] for b in bars.values()) + 60000
    if any(b.t[-1] + 60000 != end for b in bars.values()):
        raise ValueError("Candles must have the same end time")
    start = end - minutes * 60000
    if any(
        len(b) < minutes + 600 or not np.all(np.diff(b.t) == 60000)
        for b in bars.values()
    ):
        raise ValueError("incomplete history")
    tapes, cache, due = [], {}, []
    legacy = [] if retain_legacy else None
    signals = 0
    admissions = np.zeros(4, dtype=int)
    paths = Counter()
    ledger = defaultdict(list)
    by_set = {}
    for i, book in enumerate(runner.books):
        tape = []
        tapes.append(tape)
        if compare:
            book["axis"] = True  # collect per-symbol history for all comparisons
        entries = lane_book.entries(
            bars, runner.cost, book, tape, cache, since=0 if real else start, execution=execution
        )
        entries = [r for r in entries if r["t"] < end]
        if retain_legacy:
            # One portfolio and two independent qualification routes. Copy
            # before either route assigns paths or adjusts paper outcomes.
            legacy.append(tape)
            original = [dict(r) for r in entries if r["t"] >= start]
            old = signed_lanes.apply(
                original,
                tape,
                book,
                runner.stages,
                runner.cfg.max_ddt_h,
                runner.days,
                bars,
            )
            due.extend(score_entries(old, tape, end, i, runner, book))
        if real:
            local = defaultdict(list)
            passing, tapes[i] = real_core.route(
                entries,
                tape,
                book,
                runner.stages,
                runner.cfg,
                bars,
                start,
                core_lane.entry_floor(book, runner.entry_pf),
                local,
                execution=execution,
            )
            entries = [r for r in entries if r["t"] >= start]
            if tape:
                by_set[tape[0][1]] = {
                    name: component_stats(local[name]) for name in real_core.STAGES
                }
            for name in real_core.STAGES:
                ledger[name].extend(local[name])
        else:
            passing = signed_lanes.apply(
                entries,
                tape,
                book,
                runner.stages,
                runner.cfg.max_ddt_h,
                runner.days,
                bars,
            )
        signals += len(entries)
        if runner.stages.get("enabled"):
            for r in entries:
                admissions += r["stageCounts"]
            for row in passing:
                for path, mask in row["paths"]:
                    paths[signed_lanes.RULES[path][3]] += mask.bit_count()
        if real:
            for r in passing:
                if r.get("dcaPlanned"):
                    r["net"] = r.get("dcaNet")
                due.append((r["t"], -r["pf"], i, r["symbol"], r))
        else:
            due.extend(score_entries(passing, tape, end, i, runner, book))
    if real:
        stages_summary = {
            name: component_stats(ledger[name]) for name in real_core.STAGES
        }
        print("forward stage results", json.dumps(stages_summary), flush=True)
        if stage_report is not None:
            stage_report.update(stages=stages_summary, bySet=by_set)

    if real and stage_report is not None:
        stage_report.update(
            coreN=real_n,
            confirmEndN=confirm_end,
            nondecreasingPF=rising,
            retainLegacy=retain_legacy,
            paperDca=real_dca,
        )
    print(
        "raw",
        signals,
        "Main/Real/Exec/End",
        admissions.tolist(),
        "overlapping paths",
        dict(paths),
    )
    # Preserve the old ranking at each instant. The common side/slot
    # allocator coalesces overlaps after the independent PF and hour gates.
    due.sort(
        key=lambda item: (
            item[0],
            retain_legacy and "realSamples" in item[-1],
            core_lane.entry_order(runner.stages, *item),
        )
    )
    due = core_lane.rank_exits(due, runner.books)
    modes = [("configured", runner.flags)]
    if compare:
        modes = [
            (name, {key: key == name for key in runner.flags})
            for name in ("ordinary", "axis", "block", "relate")
        ] + modes
    for name, flags in modes:
        print(name)
        runner.books = [{**book, **flags} for book in runner.books]
        history, counts = execute(
            runner,
            due,
            tapes,
            minutes,
            end,
            flags,
            block_audit=block_audit,
            report=report,
            mode=name,
            legacy=legacy,
            hour_risk=hour_risk,
        )
    if real and stage_report is not None:
        stage_report["executedWeighted"] = component_stats(
            [(x, n * w) for x, _, _, n, w, _ in history]
        )
    runner.close()
    return history, counts


def audit_components(matrix, candidate):
    """Eligible components at entry. Return each overlapping cohort once."""
    sid = candidate.set.id[len(core_lane.PREFIX) :]
    labels = set()
    for key in block_keys(sid, candidate.symbol, candidate.dir):
        for count, mode, _, _, _, ratio in matrix.evaluate(key, candidate.bar_ms):
            if ratio > 0:
                labels.update(
                    (f"relation/{key[0]}", f"count/{count}", f"{key[0]}/{count}/{mode}")
                )
    return labels


def component_stats(closes):
    equity = Counter()
    gain, loss = 0.0, 0.0
    for t, n in closes:
        equity[t] += n
        gain += max(n, 0)
        loss += max(-n, 0)
    curve = np.cumsum([0.0] + [equity[t] for t in sorted(equity)])
    return dict(
        n=len(closes),
        net=round(gain - loss, 6),
        pf=round(gain / loss, 3) if loss else None,
        drawdown=round(float(max(np.maximum.accumulate(curve) - curve)), 6),
    )


def daily_weight(weight, stop, cost, realized, peak, reserved, budget, retain, trigger=0.):
    """Bound new planned stop exposure using only the current UTC day's settlements."""
    if not budget:
        return weight
    floor = -budget
    if retain and peak >= (trigger or budget):
        floor = max(floor, peak * retain)
    return min(weight, max(0., realized-floor-reserved)/(stop+cost))


def paper_cohort_scale(settled, step, direction, n):
    """Scale down only the same TP/side on previously settled paper outcomes."""
    if not n:
        return 1.0
    marker = f"s{step:g}"
    sample = [(t, net) for t, sid, _, side, net in settled
              if side == direction and sid.rsplit("|", 2)[-2] == marker]
    if len(sample) < n:
        return 1.0
    start = sorted(sample)[-n][0]
    net = sum(net - .0005 for t, net in sample if t >= start)
    return .35 if net < 0 else 1.0


def paper_pool_available(active, step, pool):
    if pool is None or step not in pool[1]:
        return True
    return sum(c.set.step in pool[1] for _, c, _, _ in active) < pool[0]


def paper_step_available(active, step, limit):
    """Prevent one fast TP cohort from occupying every independent paper slot."""
    return limit is None or sum(c.set.step == step for _, c, _, _ in active) < limit


def paper_slot_scale(default, slots):
    """Preserve the configured maximum concurrent notional, paper only."""
    if type(slots) is not int or not 1 <= default <= slots <= 6:
        raise ValueError("paper slots must be between the configured limit and six")
    return default / slots


def risk_weight(weight, stop, cost, realized, reserved, outcomes, *, cap=.008, probe=.25, reduction=.5):
    """Paper only. Closed evidence and stop budget known before this entry."""
    risk = stop + cost
    # Limit estimated loss per fill before gaps.
    size = min(weight, cap / risk)
    if len(outcomes) >= 3:
        first = outcomes[-3][0]
        if sum(net for x, net in outcomes if x >= first) < 0:
            size *= reduction
    if realized > 0:
        # Keep a small probe when there is too little surplus.
        budget = max(0., .75 * realized - reserved)
        size = min(size, max(probe * size, budget / risk))
    return size


def execute(
    runner,
    due,
    tapes,
    minutes,
    end,
    flags,
    block_audit=False,
    report=None,
    mode="configured",
    legacy=None,
    hour_risk=False,
):
    matrix, relations = runner.matrices(tapes)
    earlier = runner.matrices(legacy) if legacy is not None else None
    active, settled, returns = [], [], []
    orders = []
    counts = Counter()
    adjusted = Counter()
    closed = Counter()
    groups = {}
    by_group = Counter()
    hourly = Counter()
    daily = Counter()
    daily_peak = Counter()

    history = []
    tags = {}
    cohorts = defaultdict(list)

    def settle(x, c, w, n):
        if block_audit and matrix is not None:
            for label in audit_components(matrix, c):
                cohorts[label].append((x, n * w))
        history.append((x, c.set.id, c.symbol, n, w, tags[c.symbol, c.set.id]))
        returns.append((n, w))
        closed[c.set.id] += 1
        by_group[groups[c.set.id]] += 1
        # A fill at the minute boundary belongs to the minute that just ended.
        hourly[(x - 1) // 3600000] += w * n
        d = (x - 1) // 86400000
        daily[d] += w*n


    held = Counter()
    for t, negative_pf, i, s, row in due:
        last_settlement = None
        for x, c, w, n in sorted(active, key=lambda a: a[0]):
            if x <= t:
                if last_settlement is not None and x != last_settlement:
                    d = (last_settlement-1)//86400000
                    daily_peak[d] = max(daily_peak[d],daily[d])
                last_settlement = x
                settled.append((x, c.set.id, c.symbol, c.dir, n))
                settle(x, c, w, n)
        if last_settlement is not None:
            d = (last_settlement-1)//86400000
            daily_peak[d] = max(daily_peak[d],daily[d])
        active = [a for a in active if a[0] > t]
        if (
            flags["block"]
            and runner.books[i].get("block")
            and not core_lane.supported(
                runner.cfg, row["step"], row["nets"], -negative_pf
            )
        ):
            held[row["step"]] += 1
            continue
        c = core_lane.candidate(row, runner.cost)
        if len(active) >= runner.cfg.max_lots:
            continue
        settled = [a for a in settled if a[0] > t - 86400000]
        if runner.guarded(c.set.id, c.dir, runner.paused(settled, t)):
            continue
        if flags["axis"] and core_engine.axis_block(
            runner.cfg, row["nets"], sum(a[1].set.id == c.set.id for a in active)
        ):
            continue
        if len(active) >= runner.cfg.max_lots or any(
            a[1].symbol == s and a[1].dir == c.dir for a in active
        ):
            continue
        step_limit = getattr(runner, "paper_step_caps", {}).get(c.set.step, getattr(runner, "paper_per_step", None))
        if not paper_step_available(active, c.set.step, step_limit) or not paper_pool_available(active, c.set.step, getattr(runner, "paper_pool", None)):
            continue
        book = runner.books[i]
        # Only the preceding complete UTC hour is available at entry.
        state = core_lane.prior_hour(settled, t)
        if "hours" in book and state not in book["hours"]:
            continue
        if -negative_pf < getattr(runner, "hour_floors", {}).get(
            state, runner.entry_pf
        ):
            continue
        tags[s, c.set.id] = state
        groups[c.set.id] = book["coordination"] + "/" + book["subtype"]
        key = (s, c.set.id)
        runner.related = {key: row.get("nets", [])}
        runner.nets = runner.related if flags["axis"] else {}
        runner.components.clear()
        runner.mult = {}
        old_path = earlier is not None and "realSamples" not in row
        source = legacy if old_path else tapes
        engines = earlier if old_path else (matrix, relations)
        runner._block(
            [c],
            [[]] * i + [[row]],
            [None] * i + [runner._judge(book, source[i], t, *engines)],
            t,
        )
        mult, _ = runner.mult.get(key, (1, 0))
        w = min(runner.cfg.block_max_mult, mult * book["weight"]) * getattr(runner, "paper_weight_scale", 1.0)
        w *= paper_cohort_scale(settled, c.set.step, c.dir, getattr(runner, "paper_cohort_n", 0))
        if hour_risk:
            reserved = sum(open_weight * (other.set.sl + runner.cost)
                           for _, other, open_weight, _ in active)
            outcomes = [(x, net) for x, sid, _, _, net in settled if sid == c.set.id]
            w = risk_weight(w, c.set.sl, runner.cost, hourly[t // 3600000], reserved, outcomes)
        budget = getattr(runner, "paper_daily_budget", 0.)
        if budget:
            reserved = sum(open_weight * (other.set.sl + runner.cost) for _, other, open_weight, _ in active)
            d = t//86400000
            w = daily_weight(w, c.set.sl, runner.cost, daily[d], daily_peak[d], reserved,
                             budget, getattr(runner,"paper_daily_retain",0.), getattr(runner,"paper_daily_trigger",0.))
            if w <= 1e-10:
                continue
        if mult != 1:
            adjusted[c.set.step] += 1
        counts[c.set.step] += 1
        if report is not None:
            orders.append(
                dict(
                    t=int(t),
                    symbol=s,
                    set=c.set.id,
                    step=c.set.step,
                    group=groups[c.set.id],
                    weight=w,
                    exit=row["exit"],
                    net=row["net"],
                    paths=row.get("paths", ()),
                    hour=state,
                    components=runner.components.get(key, {}),
                    **(
                        {
                            "coreSource": "real",
                            "corePF": -negative_pf,
                            "realSamples": row["realSamples"],
                            "paperDca": row.get("dcaPlanned", False),
                            "paperAdd": row.get("dcaAdded", False),
                            "dcaTrigger": row.get("dcaTrigger"),
                        }
                        if "realSamples" in row
                        else {"coreSource": "raw", "corePF": -negative_pf}
                        if old_path
                        else {}
                    ),
                )
            )
        active.append((row["exit"] or end + 1, c, w, row["net"]))
    for x, c, w, n in active:
        if x <= end:
            settle(x, c, w, n)
    for state in ("weak", "neutral", "strong"):
        values = [n * w for _, _, _, n, w, tag in history if tag == state]
        loss = -sum(v for v in values if v < 0)
        print(
            "previous hour",
            state,
            len(values),
            round(sum(values), 6),
            "PF",
            round(sum(v for v in values if v > 0) / loss, 3) if loss else "undefined",
        )
    # These are relative, equal-base weights. No account margin assumptions.
    increments = Counter()
    for x, _, _, n, w, _ in history:
        increments[x] += n * w
    curve = np.cumsum([0.0] + [increments[x] for x in sorted(increments)])
    print(
        "weighted drawdown (base notional units)",
        round(float(max(np.maximum.accumulate(curve) - curve)), 6),
    )
    print(
        "positive UTC hours / hours with closes",
        sum(x > 0 for x in hourly.values()),
        len(hourly),
    )
    print("closed by coordination", dict(by_group))
    print("closed by set", dict(closed))
    print(
        f"{minutes} minutes, {len(due)} eligible, entries by TP {dict(counts)}, {len(returns)} closed"
    )
    print("volume adjustments by TP", dict(adjusted))
    print("Block holds by TP", dict(held))
    for step in sorted(counts):
        v = [n * w for _, sid, _, n, w, _ in history if f"|s{step}|" in sid]
        loss = -sum(x for x in v if x < 0)
        print(
            "TP",
            step,
            "closes",
            len(v),
            "weighted net",
            round(sum(v), 6),
            "PF",
            round(1 + sum(v) / loss, 3) if loss else "undefined",
        )
    for extra in (0, 0.0005):
        values = [(n - extra) * w for n, w in returns]
        loss = -sum(v for v in values if v < 0)
        print(
            "extra",
            extra,
            "weighted PF",
            round(sum(v for v in values if v > 0) / loss, 3) if loss else "undefined",
        )

    if relations is not None:
        print(
            "Relate tests",
            dict(relations.stats),
            "passes",
            dict(sorted(relations.passed.items())),
        )
    if matrix is not None:
        print(
            "Block tests",
            matrix.stats["evaluations"],
            "passes",
            dict(sorted(matrix.passed.items())),
        )
    if cohorts:
        print("Overlapping cohorts of closed trades with qualifying Block components")
        for label in sorted(cohorts):
            print(label, json.dumps(component_stats(cohorts[label])))
    if report is not None:
        report[mode] = orders
    return history, counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--minutes", type=int, default=1140)
    parser.add_argument("--entry-pf", type=float)
    parser.add_argument("--guard-pf", type=float)
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Compare ordinary, Axis, Block, Relate and configured execution",
    )
    parser.add_argument("--hour-risk",action="store_true",
                        help="Size paper entries from stop risk, prior Set losses and realized hour surplus")
    parser.add_argument("--block-step-periods", action="store_true", help="Size Block from independent TP/side period histories")
    parser.add_argument("--block-stress-bps",type=float,default=0.,help="Additional cost for Block period evidence")
    parser.add_argument("--prefer-pf", action="store_true", help="Rank simultaneous candidates by closed PF")
    parser.add_argument("--hour-floors", type=float, nargs=3, metavar=("WEAK", "NEUTRAL", "STRONG"),
                        help="Override completed-hour PF entry floors in paper replay")
    parser.add_argument("--paper-slots", type=int, help="Increase parallel paper allocations while scaling down each position")
    parser.add_argument("--paper-per-step", type=int, help="Limit concurrent paper positions of the same TP step")
    parser.add_argument("--paper-cohort-n", type=int, default=0, help="Shrink paper position sizes on weak recently settled TP/side cohorts")
    parser.add_argument("--paper-step-cap", type=int, nargs=2, action="append", metavar=("STEP","COUNT"), help="Override the paper allocation cap for one TP step")
    parser.add_argument("--strategies", nargs="*", choices=("axis","block","relate"), help="Select strategies before Real qualification; empty means ordinary")
    parser.add_argument("--strategy-edge-stress-bps", type=float, default=0.)
    parser.add_argument("--paper-daily-budget", type=float, default=0.)
    parser.add_argument("--paper-daily-retain", type=float, default=0.)
    parser.add_argument("--paper-daily-trigger", type=float, default=0.)
    parser.add_argument("--dca-triggers", type=float, nargs="+", help="Independent fractional stop triggers, paper only")
    parser.add_argument("--paper-pool", type=int, nargs="+", help="Shared concurrent cap followed by its TP steps")
    parser.add_argument("--symbols", type=int)
    parser.add_argument("--legacy-block", action="store_true")
    parser.add_argument(
        "--previous-block",
        action="store_true",
        help="Use the previous volume-only matrix on the same rolling histories",
    )
    parser.add_argument(
        "--block-audit",
        action="store_true",
        help="Show overlapping entry cohorts per relation, count and recovery mode",
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--full-history-symbols",
        action="store_true",
        help="Choose complete series in overlay order",
    )
    selection.add_argument(
        "--basket",
        type=Path,
        help="Use the exact ordered symbols from a historical overlay",
    )
    parser.add_argument("--ten-second", action="store_true", help="Use aligned 10s files for fills and complete 1m bars for signals")
    parser.add_argument("--report", type=Path)
    parser.add_argument(
        "--nondecreasing-pf",
        action="store_true",
        help="Require PF at least as high as the matching parent at each evaluation",
    )
    parser.add_argument(
        "--confirm-end",
        type=int,
        choices=(5, 10, 12, 20, 25),
        default=0,
        help="Check previous independent End returns under another 5 bp",
    )
    parser.add_argument(
        "--retain-legacy",
        action="store_true",
        help="Keep original candidates first, add eligible Real candidates to remaining slots",
    )
    parser.add_argument(
        "--real-dca",
        action="store_true",
        help="Paper only, reserve one third of the budget for a Real-qualified add",
    )
    parser.add_argument(
        "--real-core",
        type=int,
        metavar="N",
        help="Core PF on the last N post-Real closed positions per Set",
    )
    parser.add_argument(
        "--stage-report", type=Path, help="Real route forward PF by stage and Set"
    )
    parser.add_argument("--unstaged", action="store_true")
    parser.add_argument(
        "--paired",
        action="store_true",
        help="Also run the unchanged screened profile on these exact inputs",
    )
    parser.add_argument(
        "--overall",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Override multi-window Axis and independent Relate-Overall evaluation",
    )
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument(
        "--profile", type=Path, help="Use a separate offline screened profile"
    )
    profiles.add_argument(
        "--additions",
        type=Path,
        help="Test screened candidates alongside the current book without changing the worker",
    )
    profiles.add_argument(
        "--tp-study", dest="additions", action="store_const",
        const=Path(__file__).with_name("x01_tp_study.json"),
        help="Add the TP1–4 research preset to the screened paper portfolio",
    )
    args = parser.parse_args()
    if args.ten_second and (args.basket or args.full_history_symbols):
        parser.error("--ten-second reads its market basket directly from the folder")
    if args.nondecreasing_pf and not args.real_core:
        parser.error("--nondecreasing-pf requires --real-core")
    if args.confirm_end and not args.real_core:
        parser.error("--confirm-end requires --real-core")
    if args.retain_legacy and (not args.real_core or args.block_audit):
        parser.error("--retain-legacy requires --real-core without --block-audit")
    if args.real_dca and not args.real_core:
        parser.error("--real-dca requires --real-core")
    if args.real_core is not None and (
        not 4 <= args.real_core <= 60 or args.unstaged or args.compare
    ):
        parser.error(
            "--real-core needs 4..60 closes, enabled stages and one strategy mix"
        )
    if args.stage_report and (not args.real_core or args.stage_report == args.report):
        parser.error("--stage-report needs --real-core and its own file")
    stage_report = {}
    symbols = None
    if args.basket:
        from x01_match import basket

        symbols = basket(args.basket)
        if args.symbols is not None and args.symbols != len(symbols):
            parser.error("--symbols conflicts with the exact basket")
    if args.full_history_symbols:
        names = json.loads((PULSE / "overlay-bingx-x01.json").read_text())["laneBook"][
            "symbols"
        ]
        symbols = [
            s
            for s in names
            if (args.folder / (s + ".npy")).exists()
            and np.load(args.folder / (s + ".npy"), mmap_mode="r").shape[1]
            >= args.minutes + 4320
        ]
        if len(symbols) < (args.symbols or len(names)):
            raise ValueError("insufficient complete symbols")
    profile = json.loads(args.profile.read_text()) if args.profile else None
    if args.additions:
        profile = json.loads((PULSE / "x01_screen.json").read_text()) + json.loads(
            args.additions.read_text()
        )
    if args.paired and not args.report:
        parser.error("--paired requires --report")
    report = {} if args.report else None
    if args.paired:
        baseline = {}
        replay(
            args.folder,
            args.minutes,
            limit=args.symbols,
            symbols=symbols,
            report=baseline, ten_second=args.ten_second,
        )
        report["baseline"] = baseline["configured"]
    replay(
        args.folder,
        args.minutes,
        profile=profile, ten_second=args.ten_second, hour_risk=args.hour_risk,
        hour_floors=args.hour_floors, prefer_pf=args.prefer_pf,
        block_step_periods=args.block_step_periods, block_stress_bps=args.block_stress_bps,
        paper_slots=args.paper_slots, paper_per_step=args.paper_per_step, paper_cohort_n=args.paper_cohort_n, paper_step_caps=args.paper_step_cap, paper_pool=args.paper_pool, strategies=args.strategies,
        strategy_edge_stress_bps=args.strategy_edge_stress_bps, paper_daily_budget=args.paper_daily_budget, paper_daily_retain=args.paper_daily_retain, paper_daily_trigger=args.paper_daily_trigger, dca_triggers=args.dca_triggers,
        overall=args.overall,
        real_n=args.real_core,
        stage_report=stage_report,
        real_dca=args.real_dca,
        retain_legacy=args.retain_legacy,
        confirm_end=args.confirm_end,
        rising=args.nondecreasing_pf,
        entry_pf=args.entry_pf,
        guard_pf=args.guard_pf,
        compare=args.compare,
        limit=args.symbols,
        legacy_block=args.legacy_block,
        previous_block=args.previous_block,
        block_audit=args.block_audit,
        symbols=symbols,
        stages={} if args.unstaged else None,
        report=report,
    )
    if args.stage_report:
        args.stage_report.write_text(json.dumps(stage_report, indent=2))
    if args.report:
        args.report.write_text(json.dumps(report))
