"""Fit PF floors and End sample counts per TP on the development period only."""

import argparse
from collections import defaultdict, Counter
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from x01_regime_study import (
    sc,
    sb,
    PULSE,
    STEPS,
    study_grid,
    D,
)
import core_engine, signed_lanes as sl
from block_matrix import supported

CFG = json.loads((PULSE / "overlay-bingx-x01.json").read_text())
CORE = core_engine.CoreConfig.from_overlay(CFG)
PARAMS = [(5, 1.0), (10, 1.0), (20, 1.0), (25, 1.0), (5, 1.10), (10, 1.20)]
COST = CORE.cost


def shortlist(totals, width, trend=False):
    signals, grid = study_grid(trend)
    if totals.shape != (len(signals), len(grid), 3, 5):
        raise ValueError("wrong raw study shape")
    n, w, l, _, _ = np.moveaxis(totals, -1, 0)
    pf = w / np.maximum(l, 1e-12)
    strength = 0.6 * pf.min(-1) + 0.4 * w.sum(-1) / np.maximum(l.sum(-1), 1e-12)
    result = []
    for step in STEPS:
        indices = np.argwhere(
            (n.min(-1) >= 30) & np.array([g.step == step for g in grid])
        )
        seen = set()
        for i, j in sorted(indices, key=lambda x: -strength[tuple(x)]):
            name, tf, way, side = signals[i]
            if (name, tf, way, side) in seen:
                continue
            seen.add((name, tf, way, side))
            spec = grid[j]
            row = [
                "trend" if trend else "regime",
                name,
                tf,
                way,
                step,
                spec.sl_ratio,
                side,
                spec.trail,
            ]
            if trend:
                row.extend([spec.hold_min, spec.pause_lost, spec.pause_won])
            result.append(row)
            if len(seen) >= width:
                break
    return result


def setup(folder, symbols):
    global BARS, CACHE
    BARS = {
        s: sc.Bars(*np.load(folder / (s + ".npy"), allow_pickle=False)[:, : 26 * D])
        for s in symbols
    }
    CACHE = {"reference": BARS.get("BTC-USDT")}
    if any(
        len(b) != 26 * D or not np.all(np.diff(b.t) == 60000) for b in BARS.values()
    ):
        raise ValueError("incomplete study candles")
    if len({(b.t[0], b.t[-1]) for b in BARS.values()}) != 1:
        raise ValueError("unaligned data")


def tape_for(config):
    src, name, tf, way, step, ratio, side, trail = config[:8]
    spec = sc.ExitSpec(step, min(ratio, 25 / (1 + step)), trail, *(config[8:] or [240]))
    out = []
    for s, b in BARS.items():
        key = (s, src, name, tf)
        if key not in CACHE:
            CACHE[key] = sb.edges(s, b, src, name, tf, CACHE)
        idx, d = CACHE[key]
        use = idx[d * way == side]
        if not len(use):
            continue
        tr = sc.simulate(b, use, np.full(len(use), side), [spec], cost=COST)
        out.extend(
            zip(
                b.t[tr["entry_i"]].tolist(),
                [s] * len(tr),
                (b.t[tr["exit_i"]] + 60000).tolist(),
                (tr["ret"].astype(float) - COST).tolist(),
            )
        )
    return sorted(out)


def study(config):
    step = config[4]
    tape = tape_for(config)
    result = np.zeros((len(PARAMS), 3, 5))
    if not tape:
        return config, result.tolist()
    start = int(next(iter(BARS.values())).t[0])
    cuts = [start + i * sl.DAY for i in [3, 11, 19, 26]]
    closes = sorted((x, t, s, n) for t, s, x, n in tape)
    when = np.array([r[0] for r in closes])
    values = np.array([r[-1] for r in closes])
    targets = defaultdict(list)
    local = defaultdict(list)
    for i, (t, s, x, n) in enumerate(tape):
        history = local[s]
        history.append((t, x, n))
        if t < cuts[0]:
            continue
        segment = int(np.searchsorted(cuts, t, side="right")) - 1
        if x > cuts[segment + 1]:
            continue
        k = np.searchsorted(when, t, side="right")
        if k < 25 or when[k - 25] <= t - 3 * sl.DAY:
            continue
        tail = values[k - 25 : k]
        score = tail.clip(0).sum() / max(1e-10, (-tail).clip(0).sum())
        if score < 1:
            continue
        nets = [val for _, at, val in history[-61:-1] if t - 3 * sl.DAY < at <= t]
        if not supported(CORE, step, nets, score) or core_engine.axis_block(
            CORE, nets, 0
        ):
            continue
        if not sl.stable_market(
            BARS[s], t, CFG["laneBook"]["signedLanes"]["maxBarRange"]
        ):
            continue
        targets[t // sl.DAY].append((i, segment, n))
    opens = np.asarray([r[0] for r in tape])
    for day, group in targets.items():
        first = np.searchsorted(opens, (day - 2) * sl.DAY)
        rows = tape[first : group[-1][0] + 1]
        ids, periods, nets = map(np.asarray, zip(*group))
        for p, (end, pf) in enumerate(PARAMS):
            flags = sl.evaluate(rows, end, pf, CORE.max_ddt_h)
            good = (flags[ids - first] >= 128).any(axis=1)
            for z in range(3):
                vals = nets[good & (periods == z)]
                result[p, z] += (
                    len(vals),
                    vals.clip(0).sum(),
                    (-vals).clip(0).sum(),
                    (vals - 0.0005).clip(0).sum(),
                    (0.0005 - vals).clip(0).sum(),
                )
    return config, result.tolist()


def fit(samples, shared=False):
    """Select offline per exact exit. Optionally require one shared pair per TP."""
    if shared:
        return select(samples)
    return [row for sample in samples for row in select([sample])]


def select(samples):
    winners = defaultdict(list)
    for config, stats in samples:
        for i, periods in enumerate(stats):
            n, w, l, sw, sloss = np.asarray(periods).T
            pf = w / np.maximum(l, 1e-12)
            total = w.sum() / max(l.sum(), 1e-12)
            if (
                n.min() < 10
                or n[0] < 20
                or l.min() <= 0
                or pf.min() <= 1
                or total <= 1.10
            ):
                continue
            score = (min(2.0, pf.min()) - 1) * np.sqrt(n.min()) + min(
                total - 1, 1
            ) * 0.25
            end, floor = PARAMS[i]
            row = dict(
                config=config[:8],
                weight=1,
                trail_from=1,
                results=[
                    int(n[0]),
                    pf[0],
                    int(n[1]),
                    pf[1],
                    total,
                    sw.sum() / sloss.sum(),
                ],
                prior=[int(n[0]), pf[0], sw[0] / sloss[0]],
                validation=[int(n[2]), pf[2], sw[2] / sloss[2]],
                stageFit=dict(endN=end, minPf=floor),
            )
            if len(config) > 8:
                row["hold"] = config[8]
            if len(config) == 11:
                row["pauseLost"], row["pauseWon"] = config[9:]
            winners[config[4]].append((score, i, row))
    rows = []
    for step, values in winners.items():
        # One pair of defaults per TP. Keep every independently passing signal with that pair.
        scores = Counter()
        for score, i, _ in values:
            scores[i] += score
        best = max(scores, key=scores.get)
        selected = [x[2] for x in sorted(values, key=lambda x: -x[0]) if x[1] == best]
        if (
            min(
                selected[0]["results"][1],
                selected[0]["results"][3],
                selected[0]["validation"][1],
            )
            >= 1.10
        ):
            selected[0]["subtype"] = "Top"
        rows.extend(selected)
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("totals", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--width", type=int, default=10)
    p.add_argument("--workers", type=int, default=6)
    p.add_argument(
        "--shared",
        action="store_true",
        help="One End/PF pair per TP instead of per exact Set",
    )
    p.add_argument("--symbols", type=int, default=100)
    p.add_argument(
        "--profile",
        action="store_true",
        help="Read totals argument as an x01 JSON profile and re-fit enabled rows",
    )
    signals = p.add_mutually_exclusive_group()
    signals.add_argument("--micro", dest="trend", action="store_const", const="micro")
    signals.add_argument(
        "--trend", action="store_true", help="Shortlist the market-relative study"
    )
    args = p.parse_args()
    if args.symbols < 1 or args.width < 1:
        p.error("positive sample sizes required")
    if (
        args.output.resolve()
        in (args.totals.resolve(), (PULSE / "x01_screen.json").resolve())
        or args.output.suffix != ".json"
    ):
        p.error("Use a separate .json file for unconfirmed research candidates")
    symbols = [
        s
        for s in CFG["laneBook"]["symbols"]
        if (args.folder / (s + ".npy")).exists()
        and np.load(args.folder / (s + ".npy"), mmap_mode="r").shape == (6, 33 * D)
    ][: args.symbols]
    if len(symbols) != args.symbols:
        raise ValueError("insufficient complete histories")
    if args.profile:
        configs = [
            r["config"]
            + [r.get("hold", 240), r.get("pauseLost", 0), r.get("pauseWon", 0)]
            for r in json.loads(args.totals.read_text())
            if r.get("enabled", True)
        ]
    else:
        configs = shortlist(np.load(args.totals), args.width, args.trend)
    samples = []
    with ProcessPoolExecutor(
        args.workers, initializer=setup, initargs=(args.folder, symbols)
    ) as pool:
        with args.output.with_suffix(".jsonl").open("w") as stream:
            for i, res in enumerate(pool.map(study, configs)):
                samples.append(res)
                print(json.dumps(res), file=stream, flush=True)
                if i % 20 == 0:
                    print(i, len(fit(samples, args.shared)), flush=True)
    args.output.write_text(json.dumps(fit(samples, args.shared), indent=2) + "\n")
