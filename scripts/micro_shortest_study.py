#!/usr/bin/env python3
"""Sealed CTS-G Micro breakout study with a 10d warmup, 10d selection and 10d holdout.

Screens the production indication library's 1m short-break families and trend,
break, activity and confirmation combinations. This is an offline research
screen, not an execution adapter: no candidate is copied into a live overlay
unless its exact production lane policy is separately reproduced and validated.
"""
from __future__ import annotations

import argparse
import ctypes as ct
import csv
import html
import json
import math
import multiprocessing as mp
import os
import subprocess
import sys
import time
from array import array
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "server/pulse"))

from minute_lanes import read_month
import tp_frequency as tf
import indication_extra as ie
from render_postbase import risk as mark_risk
from cts_lanes import DEFAULTS, advance

PREHISTORY_DAYS = 10
TRAIN_DAYS = 10
TEST_DAYS = 10
TOTAL_DAYS = 30
FEE = 0.0005
HOLDOUT_MAX_DD_PCT = 20.0
BASE_MIN_PF = {1: 0.80, 2: 0.83, 3: 0.86, 4: 0.90}
FACTOR_GRID = tuple(round(1 + .2 * i, 1) for i in range(46))
RATIOS = (0.10, 0.15, 0.20, 0.25, 0.50, 0.75, 1.0, 1.25, 1.5)
HOLDS = (5, 15, 30, 60)
SOURCES = (
    "mbrk_n5_t1", "mbrkv_n5_t1", "brkfollow_n5_t1", "thrust_n5_t1", "ignite_n5_t1",
    "mbrk_n5_t1@T5", "mbrk_n5_t1@B5", "mbrk_n5_t1@T5@B5",
    "ignite_n5_t1@T5", "trend_n6_t1@B5",
    # Independent candidates from the existing CTS indication library and the
    # prior held-out indicator audit. They remain research candidates until a
    # factor-specific training selection also clears the untouched holdout.
    "donchian_break", "squeeze_release", "volume_momentum",
    "failed_breakout", "trend_breakout_combo", "mean_stretch_revert",
)

# The event pass is CPU-bound. On Linux, workers inherit the immutable candle
# arrays through fork and receive only a symbol index, keeping the run both
# deterministic and cheap to fan out across cores.
_EVENT_DATA = ()
_EVENT_FUNCS = ()
_EVENT_START_INDEX = 0
_EVENT_WIDEST = 0


def metric(nets):
    gain = math.fsum(x for x in nets if x > 0)
    loss = -math.fsum(x for x in nets if x < 0)
    pf = gain / loss if loss else None
    return {"orders": len(nets), "wins": sum(x > 0 for x in nets), "losses": sum(x < 0 for x in nets),
            "pf": pf, "netPct": 100 * (gain - loss), "gain": gain, "loss": loss}


def _stage_floors(step, factor, stage_increase=1.0):
    out = [round(1 + (factor / 10) * (step * 0.1), 4)]
    for _ in range(3):
        out.append(round(1 + (out[-1] - 1) * (1 + stage_increase / 10), 4))
    return out


def _passes(stages, step, validation, floors):
    return all(row["passes"] for row in _stage_checks(stages, step, validation, floors))


def _stage_checks(stages, step, validation, floors):
    minimums = DEFAULTS["validationMinimum" if validation else "selectionMinimum"]
    base_minimum = max(minimums[0], 40 if validation else 60)
    out = []
    for index, row in enumerate(stages):
        needed_n = base_minimum if index == 0 else minimums[index - 1]
        needed_pf = min(floors[0], BASE_MIN_PF[step]) if index == 0 else floors[index]
        pf = row[1]
        passes_pf = (pf is None and row[3] > 0) or (pf is not None and pf + 1e-12 >= needed_pf)
        # Base is admitted by its own min-PF gate. TP1–4 deliberately use
        # sub-1.0 Base floors so a losing Base history can still be filtered by
        # Main/Real/Exec; requiring positive Base net here silently nullified
        # those configured caps. Later stages still require positive net.
        net_required = index > 0
        net_pass = not net_required or row[2] > 0
        out.append({"stage": ("Base", "Main", "Real", "Exec")[index], "orders": row[0], "minOrders": needed_n,
                    "pf": pf, "minPF": needed_pf, "net": row[2], "ordersPass": row[0] >= needed_n,
                    "pfPass": passes_pf, "netRequired": net_required, "netPass": net_pass,
                    "actualNetPositive": row[2] > 0,
                    "passes": row[0] >= needed_n and passes_pf and net_pass})
    return out


def _candidate_rank(stages):
    pfs = [x[1] if x[1] is not None else (99.0 if x[3] else 0.0) for x in stages]
    return (min(pfs[1:]), stages[-1][0], stages[0][0])


def _events_for_symbol(sym):
    candles = _EVENT_DATA[sym]
    events = defaultdict(list)
    for t in range(_EVENT_START_INDEX - 1, len(candles) - 1):
        rows = candles[max(0, t + 1 - _EVENT_WIDEST):t + 1]
        for index, (_, fn, _) in enumerate(_EVENT_FUNCS):
            signal = fn(rows)
            if signal:
                side = int(signal[0])
                if side not in (-1, 1):
                    raise ValueError(f"invalid side from {_EVENT_FUNCS[index][0]}: {signal}")
                events[index, side].append((t + 1, sym))
    return events


def _make_events(data, names):
    global _EVENT_DATA, _EVENT_FUNCS, _EVENT_START_INDEX, _EVENT_WIDEST
    funcs = [(name, ie.resolve(name), ie.window_of(name)) for name in names]
    unknown = [name for name, fn, _ in funcs if fn is None]
    if unknown:
        raise ValueError(f"unknown production indications: {unknown}")
    events = defaultdict(list)
    _EVENT_DATA = data
    _EVENT_FUNCS = funcs
    _EVENT_START_INDEX = PREHISTORY_DAYS * 1440
    _EVENT_WIDEST = max(window for _, _, window in funcs)
    workers = min(4, len(data))
    with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("fork")) as pool:
        futures = {pool.submit(_events_for_symbol, sym): sym for sym in range(len(data))}
        done = 0
        for future in as_completed(futures):
            per_symbol = future.result()
            for key, rows in per_symbol.items():
                events[key].extend(rows)
            done += 1
            print(f"indications symbols {done}/{len(data)}", flush=True)
    for rows in events.values():
        rows.sort()
    return events


def _stage_summary(stages, floors, step, validation):
    labels = ("Base", "Main", "Real", "Exec")
    minimums = DEFAULTS["validationMinimum" if validation else "selectionMinimum"]
    base_minimum = max(minimums[0], 40 if validation else 60)
    out = []
    for i, row in enumerate(stages):
        n, pf, net, wins = row
        out.append({"stage": labels[i], "n": n, "pf": pf, "netPct": net * 100, "wins": wins,
                    "losses": n - wins, "minPF": min(floors[0], BASE_MIN_PF[step]) if i == 0 else floors[i],
                    "minOrders": base_minimum if i == 0 else minimums[i - 1]})
    return out


def _hour_rows(name, test_tape, step, ratio, hold, path):
    out = []
    for bucket in range((TEST_DAYS * 24) // 4):
        rows = [r for r in test_tape if bucket * 240 <= r[0] < (bucket + 1) * 240]
        m = metric([r[3] for r in rows])
        out.append({"source": name, "step": step, "slRatio": ratio, "holdMinutes": hold, "path": path,
                    "bucket": bucket, "day": bucket // 6 + 1,
                    "utcRange": f"D{bucket // 6 + 1} {bucket % 6 * 4:02d}:00–{(bucket % 6 + 1) * 4:02d}:00",
                    "orders": m["orders"], "wins": m["wins"], "losses": m["losses"], "pf": m["pf"], "netPct": m["netPct"]})
    return out


def _settle_tape(bars, events, side, step, ratio, hold):
    """Settle a candidate with one open position per symbol."""
    tp, sl = tf.bounds(step, ratio, side=side, cost=FEE, tp_exit_fee=FEE, stop_exit_fee=FEE)
    busy, tape = {}, []
    for entry, sym in events:
        if entry <= busy.get(sym, -1):
            continue
        end, net, reason = tf.settle(bars[sym], entry, side, tp, sl, hold, cost=FEE,
            tp_exit_fee=FEE, stop_exit_fee=FEE, time_exit_fee=FEE)
        busy[sym] = end
        tape.append([entry, end, sym, net, reason])
    tape.sort(key=lambda row: (row[1], row[2]))
    return tape


def _compile_stage_screen():
    """Compile the repository's exact native lane kernel for factor-grid scans."""
    build_dir = ROOT / "reports" / "micro-shortest" / ".build"
    build_dir.mkdir(parents=True, exist_ok=True)
    path = build_dir / f"cts-g-micro-screen-{os.getpid()}.so"
    try:
        subprocess.run(["g++", "-std=c++17", "-O3", "-shared", "-fPIC", "-ffp-contract=off",
                        str(ROOT / "scripts" / "cts_screen.cpp"), "-o", str(path)],
                       check=True)
        library = ct.CDLL(str(path))
    finally:
        path.unlink(missing_ok=True)
        try:
            build_dir.rmdir()
        except OSError:
            pass
    screen = library.screen_stage_grid
    ptr_i = ct.POINTER(ct.c_int)
    ptr_d = ct.POINTER(ct.c_double)
    screen.argtypes = [ptr_i, ptr_i, ptr_i, ptr_d, ct.c_int, ptr_i, ct.c_int, ptr_d, ct.c_int, ptr_d]
    screen.restype = None
    return screen


def _native_stage_grid(screen, tape, step, factors, stage_increase=1.0):
    """Return exact stage statistics for every factor and coordination path."""
    if not tape:
        empty = [[0, None, 0.0, 0] for _ in range(4)]
        return {factor: {path: [list(row) for row in empty] for path in tf.PATHS} for factor in factors}
    entries = array("i", (int(row[0]) for row in tape))
    closes = array("i", (int(row[1]) for row in tape))
    symbols = array("i", (int(row[2]) for row in tape))
    nets = array("d", (float(row[3]) for row in tape))
    paths = array("i", (value for path in tf.PATHS.values() for spec in path for value in spec))
    floors = array("d", (value for factor in factors
                         for value in _stage_floors(step, factor, stage_increase)))
    out = array("d", [0.0]) * (len(factors) * len(tf.PATHS) * 16)
    ptr_i = ct.c_int
    ptr_d = ct.c_double
    screen((ptr_i * len(entries)).from_buffer(entries), (ptr_i * len(closes)).from_buffer(closes),
           (ptr_i * len(symbols)).from_buffer(symbols), (ptr_d * len(nets)).from_buffer(nets),
           len(tape), (ptr_i * len(paths)).from_buffer(paths), len(tf.PATHS),
           (ptr_d * len(floors)).from_buffer(floors), len(factors),
           (ptr_d * len(out)).from_buffer(out))
    result = {}
    for fi, factor in enumerate(factors):
        result[factor] = {}
        for pi, path in enumerate(tf.PATHS):
            stages = []
            for stage in range(4):
                off = (fi * len(tf.PATHS) + pi) * 16 + stage * 4
                n, pf, net, wins = out[off:off + 4]
                stages.append([int(round(n)), None if pf < 0 else round(pf, 6), round(net, 8), int(round(wins))])
            result[factor][path] = stages
    return result


_GROUP_CONTEXT = None


def _evaluate_group(group):
    """Select and validate one source/TP pair in an isolated bounded worker."""
    source, step = group
    train, test, names, train_events_by, test_events_by, factors, stage_increase, screen, sources = _GROUP_CONTEXT
    source_index = sources.index(source)
    candidate_keys = [(ratio, hold) for ratio in RATIOS for hold in HOLDS]
    tape_cache = {}
    for ratio, hold in candidate_keys:
        for side in (-1, 1):
            tape_cache[side, ratio, hold, "train"] = _settle_tape(
                train, train_events_by[source_index, side], side, step, ratio, hold)
            tape_cache[side, ratio, hold, "test"] = _settle_tape(
                test, test_events_by[source_index, side], side, step, ratio, hold)
    stage_cache = {(side, ratio, hold): _native_stage_grid(
        screen, tape_cache[side, ratio, hold, "train"], step, factors, stage_increase)
        for ratio, hold in candidate_keys for side in (-1, 1)}

    selected, validated, diagnostics, evaluations = {}, [], {}, []
    for factor in factors:
        floors = _stage_floors(step, factor, stage_increase)
        best, near_miss, near_rank = None, None, None
        cumulative_passes = [0, 0, 0, 0]
        candidate_count = 0
        for ratio, hold in candidate_keys:
            for path in tf.PATHS:
                for side in (-1, 1):
                    key = (source, side, step, ratio, hold, path)
                    train_stages = stage_cache[side, ratio, hold][factor][path]
                    checks = _stage_checks(train_stages, step, False, floors)
                    candidate_count += 1
                    for index, check in enumerate(checks):
                        if all(row["passes"] for row in checks[:index + 1]):
                            cumulative_passes[index] += 1
                    close_rank = (sum(row["passes"] for row in checks),
                                  sum(row["orders"] for row in checks),
                                  min((row["pf"] if row["pf"] is not None else (99 if row["orders"] else 0))
                                      for row in checks[1:]))
                    if near_rank is None or close_rank > near_rank:
                        near_rank = close_rank
                        near_miss = {"key": key, "stages": train_stages, "checks": checks, "rank": close_rank}
                    if all(row["passes"] for row in checks):
                        candidate = (key, train_stages, _candidate_rank(train_stages))
                        if best is None or candidate[2] > best[2]:
                            best = candidate
        if best is None:
            diagnostics[factor] = {"candidateCount": candidate_count, "cumulativePasses": cumulative_passes,
                                   "nearMiss": near_miss}
            continue
        selected[factor] = best
        diagnostics[factor] = {"candidateCount": candidate_count, "cumulativePasses": cumulative_passes,
                               "nearMiss": near_miss}
        key, train_stages, _rank = best
        _source, side, _step, ratio, hold, path = key
        test_tape = list(tape_cache[side, ratio, hold, "test"])
        test_stages = [tf.stats([row[3] for row in test_tape])]
        for k, spec in enumerate(tf.PATHS[path]):
            test_tape = advance(test_tape, spec, floors[k + 1], True)
            test_stages.append(tf.stats([row[3] for row in test_tape]))
        m = metric([row[3] for row in test_tape])
        trade_rows = [[row[0], row[1], names[row[2]], 0, row[3], row[4]] for row in test_tape]
        configs = [[source, side, step, ratio, f"{path}-{hold}"]]
        marks = mark_risk({"days": TEST_DAYS, "configs": configs, "trades": trade_rows},
                          {name: rows for name, rows in zip(names, test, strict=True)},
                          cost=FEE, tp_exit_fee=FEE, stop_exit_fee=FEE, time_exit_fee=FEE)
        train_checks = _stage_checks(train_stages, step, False, floors)
        holdout_checks = _stage_checks(test_stages, step, True, floors)
        holdout_pass = (_passes(test_stages, step, True, floors) and m["netPct"] > 0
                        and (m["pf"] is None or m["pf"] >= 1.0)
                        and marks["draw"] * 100 <= HOLDOUT_MAX_DD_PCT)
        evaluations.append((factor, key, train_stages, train_checks, test_stages,
                            holdout_checks, m, marks, test_tape if factor == 3.0 else None,
                            holdout_pass))
        if holdout_pass:
            detail_tape = test_tape if factor == 3.0 else None
            validated.append((factor, (key, train_stages, test_stages, detail_tape, m, marks)))
    del tape_cache
    return source, step, selected, validated, diagnostics, evaluations


def run_study(data_dir: Path, month: str, symbols, out_dir: Path, factor_values=FACTOR_GRID,
              stage_increase=1.0, source_names=None):
    started = time.time()
    start, raw, hashes = read_month(data_dir, month, symbols, flow=True)
    names = sorted(raw)
    data = [raw[s][:TOTAL_DAYS * 1440] for s in names]
    if any(len(rows) != TOTAL_DAYS * 1440 for rows in data):
        raise ValueError(f"{month}: all archives must cover 30 complete days")
    source_names = tuple(SOURCES if source_names is None else source_names)
    if not source_names or len(set(source_names)) != len(source_names):
        raise ValueError("source_names must be a non-empty unique indication list")
    for source in source_names:
        if not ie.known(source):
            raise ValueError(f"unknown indication {source}")
    events = _make_events(data, source_names)
    train_start = PREHISTORY_DAYS
    test_start = PREHISTORY_DAYS + TRAIN_DAYS
    train = [rows[train_start * 1440:test_start * 1440] for rows in data]
    test = [rows[test_start * 1440:TOTAL_DAYS * 1440] for rows in data]
    # Keep only one source/TP group's tapes in memory at a time. This supports
    # the complete advertised SL/hold grid without growing the cache with every
    # candidate or allowing held-out results to influence selection.
    factor_values = tuple(sorted(set(factor_values)))
    if not factor_values:
        raise ValueError("factor_values cannot be empty")
    stage_increase = float(stage_increase)
    if not math.isfinite(stage_increase) or not 0 <= stage_increase <= 10:
        raise ValueError("stage_increase must be finite and between 0 and 10")
    train_selected_by_factor = {factor: {} for factor in factor_values}
    validated_by_factor = {factor: [] for factor in factor_values}
    diagnostics_by_factor = {factor: {} for factor in factor_values}
    evaluations_by_factor = {factor: [] for factor in factor_values}
    train_events_by = {(i, side): tf.split(events[i, side], train_start * 1440, TRAIN_DAYS)
                       for i in range(len(source_names)) for side in (-1, 1)}
    test_events_by = {(i, side): tf.split(events[i, side], test_start * 1440, TEST_DAYS)
                      for i in range(len(source_names)) for side in (-1, 1)}
    groups = [(source, step) for source in source_names for step in range(1, 5)]
    global _GROUP_CONTEXT
    screen = _compile_stage_screen()
    _GROUP_CONTEXT = (train, test, names, train_events_by, test_events_by,
                      factor_values, stage_increase, screen, source_names)
    with ProcessPoolExecutor(max_workers=min(4, len(groups)), mp_context=mp.get_context("fork")) as pool:
        for group_i, (source, step, selected, validated, diagnostics, evaluations) in enumerate(pool.map(_evaluate_group, groups), 1):
            for factor, choice in selected.items():
                train_selected_by_factor[factor][source, step] = choice
            for factor, row in validated:
                validated_by_factor[factor].append(row)
            for factor, row in diagnostics.items():
                diagnostics_by_factor[factor][source, step] = row
            for evaluation in evaluations:
                evaluations_by_factor[evaluation[0]].append(evaluation)
            if group_i % 4 == 0 or group_i == len(groups):
                print(f"{month}: completed source/TP groups {group_i}/{len(groups)}", flush=True)
    _GROUP_CONTEXT = None

    factor_rows = []
    selected_by_factor = validated_by_factor
    for factor_index, factor in enumerate(factor_values):
        validated = validated_by_factor[factor]
        gp = math.fsum(item[4]["gain"] for item in validated)
        gl = math.fsum(item[4]["loss"] for item in validated)
        pooled_pf = gp / gl if gl else None
        row = {"factor": factor, "basis": "measured",
               "trainingSelected": len(train_selected_by_factor[factor]), "holdoutStagePassed": len(validated),
               "holdoutOrders": sum(item[4]["orders"] for item in validated),
               "holdoutPF": pooled_pf, "holdoutNetPct": 100 * (gp - gl), "steps": {}}
        row["trainingSelections"] = []
        for (_factor, key, train_stages, train_checks, test_stages, test_checks,
             test_metric, marks, tape, holdout_pass) in evaluations_by_factor[factor]:
            source, side, step, ratio, hold, path = key
            floors = _stage_floors(step, factor, stage_increase)
            row["trainingSelections"].append({
                "source": source, "side": "LONG" if side > 0 else "SHORT", "tpStep": step,
                "slRatio": ratio, "holdMinutes": hold, "path": path,
                "training": _stage_summary(train_stages, floors, step, False),
                "trainingChecks": train_checks,
                "holdout": _stage_summary(test_stages, floors, step, True),
                "holdoutChecks": test_checks,
                "holdoutExec": test_metric,
                "holdoutMaxDrawdownPct": marks["draw"] * 100,
                "holdoutPassed": holdout_pass,
                "fourHour": (_hour_rows(source, tape, step, ratio, hold, path) if tape is not None else []),
            })
        for step in range(1, 5):
            sr = [item for item in validated if item[0][2] == step]
            sgp = math.fsum(item[4]["gain"] for item in sr)
            sgl = math.fsum(item[4]["loss"] for item in sr)
            candidates = [diagnostics_by_factor[factor][source, step]
                          for source in source_names if (source, step) in diagnostics_by_factor[factor]]
            cumulative = [sum(item["cumulativePasses"][index] for item in candidates) for index in range(4)]
            near = [item["nearMiss"] for item in candidates if item["nearMiss"] is not None]
            best_near = max(near, key=lambda item: tuple(item["rank"])) if near else None
            row["steps"][str(step)] = {"configs": len(sr), "orders": sum(item[4]["orders"] for item in sr),
                "pf": sgp / sgl if sgl else None, "netPct": 100 * (sgp - sgl),
                "candidateCount": sum(item["candidateCount"] for item in candidates),
                "cumulativeTrainingPasses": dict(zip(("Base", "Main", "Real", "Exec"), cumulative, strict=True)),
                "bestTrainingNearMiss": best_near}
        factor_rows.append(row)
        print(f"{month} factor {factor:.1f}: train selected {row['trainingSelected']}, "
              f"holdout validated {len(validated)}, orders {row['holdoutOrders']}, "
              f"PF {row['holdoutPF']}, net {row['holdoutNetPct']:.3f}%", flush=True)

    # Factor-3 candidates carry the exact final-stage tape for DD and line-by-line four-hour output.
    exact = selected_by_factor.get(3.0, [])
    details, four_hour = [], []
    for key, train_stages, test_stages, tape, m, marks in exact:
        source, side, step, ratio, hold, path = key
        floors = _stage_floors(step, 3.0, stage_increase)
        details.append({"source": source, "side": "LONG" if side > 0 else "SHORT", "tpStep": step,
            "slRatio": ratio, "holdMinutes": hold, "path": path,
            "training": _stage_summary(train_stages, floors, step, False),
            "holdout": _stage_summary(test_stages, floors, step, True), "holdoutExec": m,
            "holdoutMaxDrawdownPct": marks["draw"] * 100})
        four_hour.extend(_hour_rows(source, tape, step, ratio, hold, path))
    protocol = {"month": month, "symbols": names, "symbolCount": len(names), "warmupDays": PREHISTORY_DAYS,
        "trainingDays": TRAIN_DAYS, "holdoutDays": TEST_DAYS, "fees": {"entryTakerBps": 5,
        "tpExitTakerBps": 5, "stopExitTakerBps": 5, "timeExitTakerBps": 5, "slippageBpsPerLeg": 0},
        "sourceNames": list(source_names), "tpSteps": [1, 2, 3, 4], "baseMinPfByStep": BASE_MIN_PF,
        "factorSweep": list(factor_values), "factorDefault": 3.0,
        "stageIncrease": stage_increase,
        "factorInference": "Every factor and its factor-specific training selection are measured; no monotonic shortcut is used because a stricter lane can skip losing positions and change later stage PF.",
        "candidateGrid": {"sources": len(source_names), "tpSteps": [1, 2, 3, 4], "slRatios": list(RATIOS),
            "holdsMinutes": list(HOLDS), "directions": ["SHORT", "LONG"],
            "coordinationPaths": list(tf.PATHS),
            "baseSets": len(source_names) * 4 * len(RATIOS) * len(HOLDS) * 2},
        "holdoutMaxDrawdownPct": HOLDOUT_MAX_DD_PCT,
        "slRatiosSwept": list(RATIOS),
        "holdsSweptMinutes": list(HOLDS), "selection": "factor-specific training selection; holdout read only after selection",
        "researchBoundary": "This screen uses the shared Fast/Pulse/Steady/Rolling research windows, not the live SetBook lane configurations. It cannot alone authorize a production default.",
        "archiveSha256": hashes, "elapsedSeconds": round(time.time() - started, 2)}
    factor3_min_pf = {}
    for step in range(1, 16):
        floors = _stage_floors(step, 3.0, stage_increase)
        floors[0] = min(floors[0], BASE_MIN_PF.get(step, floors[0]))
        factor3_min_pf[str(step)] = dict(zip(("Base", "Main", "Real", "Exec"), floors, strict=True))
    protocol["factor3MinPfByTpStep"] = factor3_min_pf
    factor3_selected = next((row["trainingSelections"] for row in factor_rows
                             if abs(row["factor"] - 3.0) < 1e-9), [])
    payload = {"protocol": protocol, "factorRows": factor_rows,
               "factor3TrainingSelections": factor3_selected,
               "factor3ValidatedConfigs": details}
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"micro-shortest-{len(names)}symbol-{month}"
    (out_dir / f"{stem}.json").write_text(json.dumps(payload, indent=2, allow_nan=False))
    with (out_dir / f"{stem}-factors.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["factor", "training_selected", "holdout_stage_passed", "holdout_orders", "holdout_pf", "holdout_net_pct"])
        for row in factor_rows: w.writerow([row["factor"], row["trainingSelected"], row["holdoutStagePassed"], row["holdoutOrders"], row["holdoutPF"], row["holdoutNetPct"]])
    with (out_dir / f"{stem}-factor-diagnostics.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["factor", "tp_step", "candidate_count", "base_pass", "main_pass", "real_pass", "exec_pass",
                    "near_source", "near_side", "near_sl_ratio", "near_hold_min", "near_path",
                    "base_n", "base_pf", "base_net", "base_wins", "main_n", "main_pf", "main_net", "main_wins",
                    "real_n", "real_pf", "real_net", "real_wins", "exec_n", "exec_pf", "exec_net", "exec_wins"])
        for factor_row in factor_rows:
            for step in range(1, 5):
                diag = factor_row["steps"][str(step)]
                near = diag["bestTrainingNearMiss"]
                if near:
                    source, side, _, ratio, hold, path = near["key"]
                    stage_values = [value for stage in near["stages"] for value in stage]
                else:
                    source = side = ratio = hold = path = ""
                    stage_values = [""] * 16
                counts = diag["cumulativeTrainingPasses"]
                w.writerow([factor_row["factor"], step, diag["candidateCount"], counts["Base"], counts["Main"],
                            counts["Real"], counts["Exec"], source, "SHORT" if side == -1 else "LONG" if side == 1 else side,
                            ratio, hold, path, *stage_values])
    with (out_dir / f"{stem}-configs.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["source", "side", "tp_step", "sl_ratio", "hold_min", "path", "base_n", "base_pf", "main_n", "main_pf", "real_n", "real_pf", "exec_n", "exec_pf", "exec_net_pct", "exec_orders", "exec_drawdown_pct"])
        for row in details:
            tr, ho = row["training"], row["holdout"]
            w.writerow([row["source"], row["side"], row["tpStep"], row["slRatio"], row["holdMinutes"], row["path"],
                tr[0]["n"], tr[0]["pf"], tr[1]["n"], tr[1]["pf"], tr[2]["n"], tr[2]["pf"], tr[3]["n"], tr[3]["pf"],
                row["holdoutExec"]["netPct"], row["holdoutExec"]["orders"], row["holdoutMaxDrawdownPct"]])
    with (out_dir / f"{stem}-four-hour.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["source", "tp_step", "sl_ratio", "hold_min", "path", "holdout_pass", "bucket", "day", "utc_range", "orders", "wins", "losses", "pf", "net_pct"])
        evaluated_four_hour = []
        for selected in factor3_selected:
            for item in selected["fourHour"]:
                evaluated_four_hour.append((item, selected["holdoutPassed"]))
        for row, passed in evaluated_four_hour:
            w.writerow([row["source"], row["step"], row["slRatio"], row["holdMinutes"], row["path"], passed, row["bucket"], row["day"], row["utcRange"], row["orders"], row["wins"], row["losses"], row["pf"], row["netPct"]])
    table = "".join(f"<tr><td>{r['factor']:.1f}</td><td>{r['trainingSelected']}</td><td>{r['holdoutStagePassed']}</td><td>{r['holdoutOrders']}</td><td>{r['holdoutPF']}</td><td>{r['holdoutNetPct']:.3f}%</td></tr>" for r in factor_rows)
    diagnostic_table = "".join(
        f"<tr><td>{r['factor']:.1f}</td><td>{step}</td><td>{d['candidateCount']}</td>"
        f"<td>{d['cumulativeTrainingPasses']['Base']}</td><td>{d['cumulativeTrainingPasses']['Main']}</td>"
        f"<td>{d['cumulativeTrainingPasses']['Real']}</td><td>{d['cumulativeTrainingPasses']['Exec']}</td></tr>"
        for r in factor_rows for step, d in r['steps'].items())
    thresholds = "".join(f"<tr><td>{step}</td><td>{factor3_min_pf[str(step)]['Base']:.4f}</td><td>{factor3_min_pf[str(step)]['Main']:.4f}</td><td>{factor3_min_pf[str(step)]['Real']:.4f}</td><td>{factor3_min_pf[str(step)]['Exec']:.4f}</td></tr>" for step in range(1, 16))
    config_table = "".join(f"<tr><td>{html.escape(r['source'])}</td><td>{r['side']}</td><td>{r['tpStep']}</td><td>{r['slRatio']:g}</td><td>{r['holdMinutes']}</td><td>{r['path']}</td><td>{r['holdout'][0]['pf']}</td><td>{r['holdout'][1]['pf']}</td><td>{r['holdout'][2]['pf']}</td><td>{r['holdout'][3]['pf']}</td><td>{r['holdoutExec']['orders']}</td><td>{r['holdoutExec']['netPct']:.4f}%</td></tr>" for r in details)
    selected_table = "".join(
        f"<tr><td>{html.escape(r['source'])}</td><td>{r['side']}</td><td>{r['tpStep']}</td>"
        f"<td>{r['slRatio']:g}</td><td>{r['holdMinutes']}</td><td>{r['path']}</td>"
        f"<td>{' / '.join(str(x['pf']) for x in r['training'])}</td>"
        f"<td>{' / '.join(str(x['pf']) for x in r['holdout'])}</td>"
        f"<td>{r['holdoutExec']['orders']}</td><td>{r['holdoutExec']['pf']}</td>"
        f"<td>{r['holdoutExec']['netPct']:.4f}%</td><td>{r['holdoutMaxDrawdownPct']:.4f}%</td>"
        f"<td>{'PASS' if r['holdoutPassed'] else 'REJECT'}</td></tr>"
        for r in factor3_selected)
    four_hour_table = "".join(
        f"<tr><td>{html.escape(r['source'])}</td><td>TP{r['step']}</td><td>{candidate['side']}</td>"
        f"<td>{r['slRatio']:g}</td><td>{r['holdMinutes']}</td><td>{html.escape(r['path'])}</td>"
        f"<td>{'PASS' if candidate['holdoutPassed'] else 'REJECT'}</td><td>{html.escape(r['utcRange'])}</td>"
        f"<td>{r['orders']}</td><td>{r['wins']}</td><td>{r['losses']}</td>"
        f"<td>{r['pf']}</td><td>{r['netPct']:.5f}%</td></tr>"
        for candidate in factor3_selected for r in candidate["fourHour"])
    html_doc = f"""<!doctype html><meta charset=utf-8><title>{stem}</title><style>body{{font:14px system-ui;margin:2rem;color:#17212b}}table{{border-collapse:collapse;font-variant-numeric:tabular-nums}}td,th{{border:1px solid #ccd3d9;padding:.35rem .55rem;text-align:right}}th:first-child,td:first-child{{text-align:left}}h1,h2{{margin:1.2rem 0 .4rem}}.note{{max-width:90ch;padding:.8rem;background:#eef3f8}}</style><h1>{stem}</h1><p>{len(names)} symbols; {PREHISTORY_DAYS} prehistory + {TRAIN_DAYS} selection + {TEST_DAYS} held-out days; 1m bars; 5bp taker fee on entry and every exit; zero slippage.</p><p class=note>{html.escape(protocol['researchBoundary'])} Factor grid is 1.0–10.0 in 0.2 steps; x01 Base floors: TP1 .80, TP2 .83, TP3 .86, TP4 .90; subsequent stage thresholds use the configured stage increase.</p><h2>Factor 3 per-TP minimum PF thresholds</h2><table><thead><tr><th>TP step</th><th>Base min PF</th><th>Main min PF</th><th>Real min PF</th><th>Exec min PF</th></tr></thead><tbody>{thresholds}</tbody></table><h2>Factor sweep</h2><table><thead><tr><th>factor</th><th>training picks</th><th>holdout gates passed</th><th>holdout orders</th><th>pooled PF</th><th>net</th></tr></thead><tbody>{table}</tbody></table><h2>Training gate counts by TP step</h2><p>Each row counts the full source, direction, SL, hold, and path candidate grid. Later columns require all earlier stages to have passed.</p><table><thead><tr><th>factor</th><th>TP step</th><th>candidates</th><th>Base pass</th><th>Main pass</th><th>Real pass</th><th>Exec pass</th></tr></thead><tbody>{diagnostic_table}</tbody></table><h2>Factor 3 frozen training picks and holdout checks</h2><p>The training columns describe the one configuration selected on the training segment. Holdout rows are retained even when a selected configuration fails, so a failed pick cannot disappear from the report.</p><table><thead><tr><th>source</th><th>side</th><th>TP</th><th>SL ratio</th><th>hold min</th><th>path</th><th>training PF B/M/R/E</th><th>holdout PF B/M/R/E</th><th>orders</th><th>PF</th><th>net</th><th>max DD</th><th>result</th></tr></thead><tbody>{selected_table}</tbody></table><h2>Four hour held-out results for every factor 3 training pick</h2><table><thead><tr><th>source</th><th>TP</th><th>side</th><th>SL ratio</th><th>hold</th><th>path</th><th>result</th><th>UTC interval</th><th>orders</th><th>wins</th><th>losses</th><th>PF</th><th>net</th></tr></thead><tbody>{four_hour_table}</tbody></table><h2>Factor 3 candidates passing the sealed gates</h2><table><thead><tr><th>source</th><th>side</th><th>TP</th><th>SL ratio</th><th>hold min</th><th>path</th><th>Base PF</th><th>Main PF</th><th>Real PF</th><th>Exec PF</th><th>orders</th><th>net</th></tr></thead><tbody>{config_table}</tbody></table><p>Only training chooses candidates. Holdout results validate the frozen choices. This research path does not map to the live SetBook Last-N lane policy by itself.</p>"""
    (out_dir / f"{stem}.html").write_text(html_doc)
    print(f"{month}: factor 3 holdout configs {len(details)}; results {out_dir / (stem + '.html')}", flush=True)
    return payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("/tmp/study"))
    ap.add_argument("--out", type=Path, default=ROOT / "reports" / "micro-shortest")
    args = ap.parse_args()
    # Reuse the same 15-symbol basket in October and November; the second run
    # expands that basket to all 30 November symbols as a broader stress check.
    oct_files = sorted(args.data.glob("*-1m-2026-10.zip"))
    oct_symbols = [p.name.split("-1m-")[0] for p in oct_files]
    common = [s for s in oct_symbols if (args.data / f"{s}-1m-2026-11.zip").exists()]
    if len(common) < 15:
        raise SystemExit(f"need 15 matched October/November archives; found {len(common)}")
    out = args.out
    run_study(args.data, "2026-10", sorted(common), out, factor_values=(3.0,))
    nov_symbols = sorted(p.name.split("-1m-")[0] for p in args.data.glob("*-1m-2026-11.zip"))
    if len(nov_symbols) < 30:
        raise SystemExit(f"need 30 November archives; found {len(nov_symbols)}")
    run_study(args.data, "2026-11", nov_symbols, out, factor_values=FACTOR_GRID)


if __name__ == "__main__":
    main()
