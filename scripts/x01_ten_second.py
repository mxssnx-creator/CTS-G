"""Replay TP1-4 in parallel on Binance USD-M daily aggTrades, without credentials."""

import argparse
from dataclasses import replace
import hashlib
import json
import sys
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server/pulse"))
import strategy_core as sc
from micro_patterns import patterns
from technical_patterns import technical
from flow_patterns import flow
from functools import partial

COST = 0.001
TRAILS = ("off", "a", "b", "only", "tight", "late", "runner")
GRID = [
    sc.ExitSpec(step, ratio, trail, hold)
    for hold in (15, 60, 240)
    for step in (1, 2, 3, 4)
    for ratio in (1.5, 3, 5)
    for trail in TRAILS
]


def load(path):
    digest = Path(str(path) + ".CHECKSUM").read_text().split()[0]
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Checksum mismatch: {path.name}")
    d = pd.read_csv(
        path, usecols=["transact_time", "price", "quantity", "agg_trade_id"]
    )
    if not d.transact_time.is_monotonic_increasing or not np.all(
        np.diff(d.agg_trade_id) == 1
    ):
        raise ValueError(f"Unordered or missing trades in {path.name}")
    return d


def frames(d, seconds):
    bucket = d.transact_time // (seconds * 1000)
    by = d.groupby(bucket)
    x = by.price.ohlc()
    x["volume"] = by.quantity.sum()
    x = x.reindex(range(x.index[0], x.index[-1] + 1))
    # No prints: carry the previous close for indicators. Never enter on a blank frame.
    for k in ("open", "high", "low", "close"):
        x[k] = x[k].fillna(x.close.ffill())
    return sc.Bars(
        x.index.to_numpy() * seconds * 1000,
        x.open,
        x.high,
        x.low,
        x.close,
        x.volume.fillna(0),
    )


def signals(b):
    cols = [getattr(b, k) for k in b.__slots__]
    for n in (6, 12, 24):
        for name, state in flow(*cols, n).items():
            yield name, n, state
        states = patterns(*cols, n)
        for name in (
            "turn-flow",
            "s-failure",
            "lr-break",
            "lr-active-break",
            "squeeze",
            "refill",
            "failed-drive",
            "trend-absorb",
        ):
            yield name, n, states[name]
    for n in (7, 14):
        states = technical(*cols, n)
        for name in ("rsi-reset", "rsi-adx", "sar-adx", "band-break", "trend-stack"):
            yield name, n, states[name]


def run(paths, frame=10):
    d = pd.concat([load(p) for p in paths], ignore_index=True)
    if not np.all(np.diff(d.agg_trade_id) == 1):
        raise ValueError("Missing daily archive")
    b = frames(d, frame)
    specs = [replace(sp, hold_min=sp.hold_min * (60 // frame)) for sp in GRID]
    day = 86400000
    start = b.t[0] // day * day
    if b.t[-1] < start + len(paths) * day - 600000:
        raise ValueError("Incomplete last day")
    out = {}
    for secs in (60, 300, 900, 1800):
        higher = frames(d, secs)
        for name, n, state in signals(higher):
            base = b.t[0] // (secs * 1000) * (secs * 1000)
            edge = np.flatnonzero((state != 0) & (state != np.r_[0, state[:-1]]))
            for side in (-1, 1):
                for mode in (-1, 1):
                    stamps = base + (edge[state[edge] * mode == side] + 1) * secs * 1000
                    idx = np.searchsorted(b.t, stamps) - 1
                    idx = idx[(idx >= 0) & (idx + 1 < len(b))]
                    idx = idx[b.v[idx + 1] > 0]
                    trades = sc.simulate(
                        b,
                        idx,
                        np.full(len(idx), side),
                        specs,
                        cost=COST,
                        cooldown=120 // frame,
                    )
                    result = np.zeros((len(GRID), 3, 5))
                    for j, (lo, hi) in enumerate(((0, 4), (4, 6), (6, 8))):
                        a = trades[
                            (b.t[trades["entry_i"]] >= start + lo * day)
                            & (b.t[trades["exit_i"]] < start + hi * day)
                        ]
                        net = a["ret"].astype(float) - COST
                        for z, w in enumerate(
                            (
                                np.ones(len(a)),
                                net.clip(0),
                                (-net).clip(0),
                                (net - 0.0005).clip(0),
                                (0.0005 - net).clip(0),
                            )
                        ):
                            result[:, j, z] = np.bincount(
                                a["cfg"], weights=w, minlength=len(GRID)
                            )
                    out[(name, n, secs, mode, side)] = result
    return out


def okx_frames(path, seconds):
    """Confirmed ascending OKX history-candles 1s rows, without a CSV header."""
    d = pd.read_csv(path, header=None)
    if (
        len(d) % seconds
        or d.iloc[0, 0] % (seconds * 1000)
        or not (d[8] == 1).all()
        or not (np.diff(d[0]) == 1000).all()
    ):
        raise ValueError(f"Incomplete or unconfirmed second data: {path.name}")
    x = d.to_numpy().reshape(-1, seconds, 9)
    return sc.Bars(
        x[:, 0, 0],
        x[:, 0, 1],
        x[:, :, 2].max(1),
        x[:, :, 3].min(1),
        x[:, -1, 4],
        x[:, :, 5].sum(1),
    )


def okx_smoke(folder):
    specs = [replace(sp, hold_min=90) for sp in GRID if sp.hold_min == 15]
    total = np.zeros((len(specs), 3))
    paths = sorted(folder.glob("*.csv"))
    if not paths:
        raise ValueError("No OKX CSV data")
    for path in paths:
        b = okx_frames(path, 10)
        for name, n, state in signals(okx_frames(path, 60)):
            edge = np.flatnonzero((state != 0) & (state != np.r_[0, state[:-1]]))
            edge = edge[edge < len(state) - 1]
            edge = edge[b.v[(edge + 1) * 6] > 0]
            trades = sc.simulate(
                b, (edge + 1) * 6 - 1, state[edge], specs, cost=COST, cooldown=12
            )
            net = trades["ret"].astype(float) - COST
            for i, w in enumerate((np.ones(len(net)), net.clip(0), (-net).clip(0))):
                total[:, i] += np.bincount(
                    trades["cfg"], weights=w, minlength=len(specs)
                )
    for step in range(1, 5):
        for trail in TRAILS:
            count, gain, loss = total[
                [sp.step == step and sp.trail == trail for sp in specs]
            ].sum(0)
            print(step, trail, int(count), round(gain / loss, 3) if loss else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument(
        "--shortlist",
        action="store_true",
        help="Include every train and validation winner",
    )
    parser.add_argument(
        "--okx",
        action="store_true",
        help="Smoke test confirmed 1s CSVs with 1m signals and 15m holds",
    )
    parser.add_argument(
        "--frame",
        type=int,
        choices=[5, 10],
        default=10,
        help="Binance exit frame in seconds",
    )
    args = parser.parse_args()
    if args.okx:
        okx_smoke(args.folder)
        sys.exit()
    groups = {}
    for path in sorted(args.folder.glob("*-aggTrades-*.zip")):
        groups.setdefault(path.name.split("-")[0], []).append(path)
    if not groups or any(len(v) != 8 for v in groups.values()):
        raise SystemExit("Supply eight aligned consecutive archives per symbol")
    dates = {tuple(p.stem[-10:] for p in paths) for paths in groups.values()}
    if len(dates) != 1:
        raise ValueError("Mismatched date ranges")
    sc.lib()
    with ProcessPoolExecutor(args.workers) as pool:
        rows = list(pool.map(partial(run, frame=args.frame), groups.values()))
    scores = sum(np.stack(list(row.values())) for row in rows)

    def pf(i):
        return scores[..., i] / np.maximum(scores[..., i + 1], 1e-10)

    normal, stress = pf(1), pf(3)
    for step in range(1, 5):
        choices = []
        for i, key in enumerate(rows[0]):
            for j, sp in enumerate(GRID):
                if sp.step != step or sp.trail == "off":
                    continue
                count = scores[i, j, :, 0]
                if count[0] < 30 or count[1] < 15:
                    continue
                score = min(normal[i, j, :2])
                choices.append((score, i, j))
        for hold in (15, 60, 240):
            ranked = sorted(
                (x for x in choices if GRID[x[2]].hold_min == hold), reverse=True
            )
            print(
                "step",
                step,
                "hold",
                hold,
                "train+validation PF >1",
                sum(score > 1 for score, _, _ in ranked),
            )
            for score, i, j in (
                [r for r in ranked if r[0] > 1] if args.shortlist else ranked[:1]
            ):
                print(
                    json.dumps(
                        dict(
                            signal=list(rows[0])[i],
                            exit=GRID[j].id,
                            closed=scores[i, j, :, 0].tolist(),
                            pf=normal[i, j].round(3).tolist(),
                            stress=stress[i, j].round(3).tolist(),
                            fixed=normal[i, j - j % len(TRAILS)].round(3).tolist(),
                        )
                    )
                )
