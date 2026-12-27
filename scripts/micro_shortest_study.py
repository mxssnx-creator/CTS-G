#!/usr/bin/env python3
"""Sealed CTS-G Micro breakout study with a 10d warmup, 10d selection and 10d holdout.

Screens the production indication library's 1m short-break families and trend,
break, activity and confirmation combinations. This is an offline research
screen, not an execution adapter: no candidate is copied into a live overlay
unless its exact production lane policy is separately reproduced and validated.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import math
import multiprocessing as mp
import sys
import time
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
    minimums = DEFAULTS["validationMinimum" if validation else "selectionMinimum"]
    base_minimum = max(minimums[0], 40 if validation else 60)
    checks = []
    for index, row in enumerate(stages):
        needed_n = base_minimum if index == 0 else minimums[index - 1]
        needed_pf = min(floors[0], BASE_MIN_PF[step]) if index == 0 else floors[index]
        pf = row[1]
        passes_pf = (pf is None and row[3] > 0) or (pf is not None and pf + 1e-12 >= needed_pf)
        checks.append(row[0] >= needed_n and passes_pf and row[2] > 0)
    return all(checks)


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


def run_study(data_dir: Path, month: str, symbols, out_dir: Path, factor_values=FACTOR_GRID):
    started = time.time()
    start, raw, hashes = read_month(data_dir, month, symbols, flow=True)
    names = sorted(raw)
    data = [raw[s][:TOTAL_DAYS * 1440] for s in names]
    if any(len(rows) != TOTAL_DAYS * 1440 for rows in data):
        raise ValueError(f"{month}: all archives must cover 30 complete days")
    for source in SOURCES:
        if not ie.known(source):
            raise ValueError(f"unknown indication {source}")
    events = _make_events(data, SOURCES)
    train_start = PREHISTORY_DAYS
    test_start = PREHISTORY_DAYS + TRAIN_DAYS
    train = [rows[train_start * 1440:test_start * 1440] for rows in data]
    test = [rows[test_start * 1440:TOTAL_DAYS * 1440] for rows in data]
    selected_by_factor = {}
    factor_rows = []
    reference_factor = 3.0
    best_lists = {}
    # Compute each step's candidate tapes once, then re-score all 46 factor values
    # without allowing the held-out results to choose a candidate configuration.
    candidate_keys = []
    for source in SOURCES:
        for step in range(1, 5):
            for ratio in (0.10, 0.20, 0.50, 1.0):
                for hold in (5, 15, 30):
                    candidate_keys.append((source, step, ratio, hold))
    tape_cache = {}
    for candidate_i, (source, step, ratio, hold) in enumerate(candidate_keys, 1):
        i = SOURCES.index(source)
        for side in (-1, 1):
            train_events = tf.split(events[i, side], train_start * 1440, TRAIN_DAYS)
            test_events = tf.split(events[i, side], test_start * 1440, TEST_DAYS)
            for phase, bars, ev in (("train", train, train_events), ("test", test, test_events)):
                # Set-specific open capacity and exact exchange fee model; no slippage.
                tp, sl = tf.bounds(step, ratio, side=side, cost=FEE, tp_exit_fee=FEE, stop_exit_fee=FEE)
                busy = {}
                tape = []
                for entry, sym in ev:
                    if entry <= busy.get(sym, -1):
                        continue
                    end, net, reason = tf.settle(bars[sym], entry, side, tp, sl, hold, cost=FEE,
                        tp_exit_fee=FEE, stop_exit_fee=FEE, time_exit_fee=FEE)
                    busy[sym] = end
                    tape.append([entry, end, sym, net, reason])
                tape.sort(key=lambda r: (r[1], r[2]))
                tape_cache[source, side, step, ratio, hold, phase] = tape
        if candidate_i % 100 == 0:
            print(f"cached candidates {candidate_i}/{len(candidate_keys)}", flush=True)

    factor_values = tuple(factor_values)
    for factor_index, factor in enumerate(factor_values):
        floors_for_step = {step: _stage_floors(step, factor) for step in range(1, 5)}
        train_pool = defaultdict(list)
        for source in SOURCES:
            for step in range(1, 5):
                floors = floors_for_step[step]
                for ratio in (0.10, 0.20, 0.50, 1.0):
                    for hold in (5, 15, 30):
                        for path, path_specs in tf.PATHS.items():
                            for side in (-1, 1):
                                key = (source, side, step, ratio, hold, path)
                                cur = list(tape_cache[source, side, step, ratio, hold, "train"])
                                train_stages = [tf.stats([r[3] for r in cur])]
                                for k, spec in enumerate(path_specs):
                                    cur = advance(cur, spec, floors[k + 1], True)
                                    train_stages.append(tf.stats([r[3] for r in cur]))
                                if _passes(train_stages, step, False, floors):
                                    train_pool[source, step].append((key, train_stages, _candidate_rank(train_stages)))
        selected = []
        for group, rows in train_pool.items():
            if rows:
                selected.append(max(rows, key=lambda x: x[2]))
        validated = []
        for key, train_stages, rank in selected:
            source, side, step, ratio, hold, path = key
            floors = floors_for_step[step]
            path_specs = tf.PATHS[path]
            test_tape = list(tape_cache[source, side, step, ratio, hold, "test"])
            final_tape = list(test_tape)
            test_stages = [tf.stats([r[3] for r in final_tape])]
            for k, spec in enumerate(path_specs):
                final_tape = advance(final_tape, spec, floors[k + 1], True)
                test_stages.append(tf.stats([r[3] for r in final_tape]))
            test_tape = final_tape
            passed = _passes(test_stages, step, True, floors)
            m = metric([r[3] for r in test_tape])
            trade_rows = [[r[0], r[1], names[r[2]], 0, r[3], r[4]] for r in test_tape]
            configs = [[source, side, step, ratio, f"{path}-{hold}"]]
            marks = mark_risk({"days": TEST_DAYS, "configs": configs, "trades": trade_rows},
                              {name: rows for name, rows in zip(names, test, strict=True)},
                              cost=FEE, tp_exit_fee=FEE, stop_exit_fee=FEE, time_exit_fee=FEE)
            dd_pct = marks["draw"] * 100
            if (passed and m["netPct"] > 0 and (m["pf"] is None or m["pf"] >= 1.0)
                    and dd_pct <= HOLDOUT_MAX_DD_PCT):
                validated.append((key, train_stages, test_stages, test_tape, m, marks))
        gp = math.fsum(x[4]["gain"] for x in validated)
        gl = math.fsum(x[4]["loss"] for x in validated)
        pooled_pf = gp / gl if gl else None
        row = {"factor": factor, "basis": "measured", "trainingSelected": len(selected), "holdoutStagePassed": len(validated),
               "holdoutOrders": sum(x[4]["orders"] for x in validated), "holdoutPF": pooled_pf,
               "holdoutNetPct": 100 * (gp - gl), "steps": {}}
        for step in range(1, 5):
            sr = [x for x in validated if x[0][2] == step]
            sgp = math.fsum(x[4]["gain"] for x in sr); sgl = math.fsum(x[4]["loss"] for x in sr)
            row["steps"][str(step)] = {"configs": len(sr), "orders": sum(x[4]["orders"] for x in sr),
                "pf": sgp / sgl if sgl else None, "netPct": 100 * (sgp - sgl)}
        factor_rows.append(row)
        selected_by_factor[factor] = validated
        if factor == reference_factor:
            best_lists[month] = validated
        print(f"{month} factor {factor:.1f}: train selected {len(selected)}, holdout validated {len(validated)}, "
              f"orders {row['holdoutOrders']}, PF {row['holdoutPF']}, net {row['holdoutNetPct']:.3f}%", flush=True)
        if factor_index == 0 and not selected:
            # The grid is ascending. The least restrictive factor already has
            # no passing training candidate; every later factor raises the
            # Main/Real/Exec floors and leaves Base caps unchanged or higher.
            # Therefore no later factor can select a candidate. Record the
            # exact logical result instead of replaying identical empty pools.
            for later in factor_values[factor_index + 1:]:
                empty_steps = {str(step): {"configs": 0, "orders": 0, "pf": None, "netPct": 0.0}
                               for step in range(1, 5)}
                inferred = {"factor": later, "basis": "monotone-inferred-from-empty-lowest-factor",
                    "trainingSelected": 0, "holdoutStagePassed": 0, "holdoutOrders": 0,
                    "holdoutPF": None, "holdoutNetPct": 0.0, "steps": empty_steps}
                factor_rows.append(inferred)
                selected_by_factor[later] = []
                if later == reference_factor:
                    best_lists[month] = []
            break

    # Factor-3 candidates carry the exact final-stage tape for DD and line-by-line four-hour output.
    exact = selected_by_factor.get(3.0, [])
    details, four_hour = [], []
    for key, train_stages, test_stages, tape, m, marks in exact:
        source, side, step, ratio, hold, path = key
        floors = _stage_floors(step, 3.0)
        details.append({"source": source, "side": "LONG" if side > 0 else "SHORT", "tpStep": step,
            "slRatio": ratio, "holdMinutes": hold, "path": path,
            "training": _stage_summary(train_stages, floors, step, False),
            "holdout": _stage_summary(test_stages, floors, step, True), "holdoutExec": m,
            "holdoutMaxDrawdownPct": marks["draw"] * 100})
        four_hour.extend(_hour_rows(source, tape, step, ratio, hold, path))
    protocol = {"month": month, "symbols": names, "symbolCount": len(names), "warmupDays": PREHISTORY_DAYS,
        "trainingDays": TRAIN_DAYS, "holdoutDays": TEST_DAYS, "fees": {"entryTakerBps": 5,
        "tpExitTakerBps": 5, "stopExitTakerBps": 5, "timeExitTakerBps": 5, "slippageBpsPerLeg": 0},
        "sourceNames": list(SOURCES), "tpSteps": [1, 2, 3, 4], "baseMinPfByStep": BASE_MIN_PF,
        "factorSweep": list(factor_values), "factorDefault": 3.0, "factorInference": "If the lowest factor has no training candidate, all higher factors are marked empty by monotonicity because they only increase stage thresholds; only the lowest factor is replayed.",
        "holdoutMaxDrawdownPct": HOLDOUT_MAX_DD_PCT,
        "slRatiosSwept": [0.1, 0.2, 0.5, 1.0],
        "holdsSweptMinutes": [5, 15, 30], "selection": "factor-specific training selection; holdout read only after selection",
        "researchBoundary": "This screen uses the shared Fast/Pulse/Steady/Rolling research windows, not the live SetBook lane configurations. It cannot alone authorize a production default.",
        "archiveSha256": hashes, "elapsedSeconds": round(time.time() - started, 2)}
    factor3_min_pf = {}
    for step in range(1, 16):
        floors = _stage_floors(step, 3.0)
        floors[0] = min(floors[0], BASE_MIN_PF.get(step, floors[0]))
        factor3_min_pf[str(step)] = dict(zip(("Base", "Main", "Real", "Exec"), floors, strict=True))
    protocol["factor3MinPfByTpStep"] = factor3_min_pf
    payload = {"protocol": protocol, "factorRows": factor_rows, "factor3ValidatedConfigs": details}
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"micro-shortest-{len(names)}symbol-{month}"
    (out_dir / f"{stem}.json").write_text(json.dumps(payload, indent=2, allow_nan=False))
    with (out_dir / f"{stem}-factors.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["factor", "training_selected", "holdout_stage_passed", "holdout_orders", "holdout_pf", "holdout_net_pct"])
        for row in factor_rows: w.writerow([row["factor"], row["trainingSelected"], row["holdoutStagePassed"], row["holdoutOrders"], row["holdoutPF"], row["holdoutNetPct"]])
    with (out_dir / f"{stem}-configs.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["source", "side", "tp_step", "sl_ratio", "hold_min", "path", "base_n", "base_pf", "main_n", "main_pf", "real_n", "real_pf", "exec_n", "exec_pf", "exec_net_pct", "exec_orders", "exec_drawdown_pct"])
        for row in details:
            tr, ho = row["training"], row["holdout"]
            w.writerow([row["source"], row["side"], row["tpStep"], row["slRatio"], row["holdMinutes"], row["path"],
                tr[0]["n"], tr[0]["pf"], tr[1]["n"], tr[1]["pf"], tr[2]["n"], tr[2]["pf"], tr[3]["n"], tr[3]["pf"],
                row["holdoutExec"]["netPct"], row["holdoutExec"]["orders"], row["holdoutMaxDrawdownPct"]])
    with (out_dir / f"{stem}-four-hour.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["source", "tp_step", "sl_ratio", "hold_min", "path", "bucket", "day", "utc_range", "orders", "wins", "losses", "pf", "net_pct"])
        for row in four_hour:
            w.writerow([row["source"], row["step"], row["slRatio"], row["holdMinutes"], row["path"], row["bucket"], row["day"], row["utcRange"], row["orders"], row["wins"], row["losses"], row["pf"], row["netPct"]])
    table = "".join(f"<tr><td>{r['factor']:.1f}</td><td>{r['trainingSelected']}</td><td>{r['holdoutStagePassed']}</td><td>{r['holdoutOrders']}</td><td>{r['holdoutPF']}</td><td>{r['holdoutNetPct']:.3f}%</td></tr>" for r in factor_rows)
    thresholds = "".join(f"<tr><td>{step}</td><td>{factor3_min_pf[str(step)]['Base']:.4f}</td><td>{factor3_min_pf[str(step)]['Main']:.4f}</td><td>{factor3_min_pf[str(step)]['Real']:.4f}</td><td>{factor3_min_pf[str(step)]['Exec']:.4f}</td></tr>" for step in range(1, 16))
    config_table = "".join(f"<tr><td>{html.escape(r['source'])}</td><td>{r['side']}</td><td>{r['tpStep']}</td><td>{r['slRatio']:g}</td><td>{r['holdMinutes']}</td><td>{r['path']}</td><td>{r['holdout'][0]['pf']}</td><td>{r['holdout'][1]['pf']}</td><td>{r['holdout'][2]['pf']}</td><td>{r['holdout'][3]['pf']}</td><td>{r['holdoutExec']['orders']}</td><td>{r['holdoutExec']['netPct']:.4f}%</td></tr>" for r in details)
    html_doc = f"""<!doctype html><meta charset=utf-8><title>{stem}</title><style>body{{font:14px system-ui;margin:2rem;color:#17212b}}table{{border-collapse:collapse;font-variant-numeric:tabular-nums}}th,td{{border:1px solid #ccd3d9;padding:.35rem .55rem;text-align:right}}th:first-child,td:first-child{{text-align:left}}h1,h2{{margin:1.2rem 0 .4rem}}.note{{max-width:90ch;padding:.8rem;background:#eef3f8}}</style><h1>{stem}</h1><p>{len(names)} symbols; {PREHISTORY_DAYS} prehistory + {TRAIN_DAYS} selection + {TEST_DAYS} held-out days; 1m bars; 5bp taker fee on entry and every exit; zero slippage.</p><p class=note>{html.escape(protocol['researchBoundary'])} Factor grid is 1.0–10.0 in 0.2 steps; x01 Base floors: TP1 .80, TP2 .83, TP3 .86, TP4 .90; subsequent stage thresholds use the configured stage increase.</p><h2>Factor 3 per-TP minimum PF thresholds</h2><table><thead><tr><th>TP step</th><th>Base min PF</th><th>Main min PF</th><th>Real min PF</th><th>Exec min PF</th></tr></thead><tbody>{thresholds}</tbody></table><h2>Factor sweep</h2><table><thead><tr><th>factor</th><th>training picks</th><th>holdout gates passed</th><th>holdout orders</th><th>pooled PF</th><th>net</th></tr></thead><tbody>{table}</tbody></table><h2>Factor 3 candidates passing the sealed gates</h2><table><thead><tr><th>source</th><th>side</th><th>TP</th><th>SL ratio</th><th>hold min</th><th>path</th><th>Base PF</th><th>Main PF</th><th>Real PF</th><th>Exec PF</th><th>orders</th><th>net</th></tr></thead><tbody>{config_table}</tbody></table><p>Only training chooses candidates. Holdout results validate the frozen choices. This research path does not map to the live SetBook Last-N lane policy by itself.</p>"""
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
