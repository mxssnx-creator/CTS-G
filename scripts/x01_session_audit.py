"""Read-only comparison of a flat x01 restart and a rolling candle replay.

The snapshot is a copy of the pre-start candle cache. The runtime contains
the later cache, local ownership state, heartbeat log and settlement journal.
No exchange calls, order submissions or account credentials are used.
"""

import argparse
import contextlib
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import numpy as np
from x01_audit import audit
from x01_fill_replay import compare, index_exits
from x01_live_window import rolling
from x01_replay import PULSE, component_stats

MINUTE = 60000
WARM = 4320


def stamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt.second or dt.microsecond:
        raise ValueError("use a timezone-aware minute boundary")
    return int(dt.timestamp()) * 1000


def utc(t):
    return datetime.fromtimestamp(t / 1000, timezone.utc).isoformat()


def combine(first, last, start, minutes, warm=WARM):
    """Use only the needed prefix from the old copy, never fill a missing bar."""
    begin = start - warm * MINUTE
    end = start + minutes * MINUTE
    for b in (first, last):
        if (
            b.ndim != 2
            or b.shape[0] != 6
            or not b.shape[1]
            or not np.all(np.diff(b[0]) == MINUTE)
            or b[0, 0] % MINUTE
        ):
            raise ValueError("invalid or discontinuous minute history")
    if last[0, -1] < first[0, -1]:
        raise ValueError("checkpoint is older than warm-up")
    left = first[:, (first[0] >= begin) & (first[0] < min(end, last[0, 0]))]
    right = last[:, (last[0] >= begin) & (last[0] < end)]
    data = np.hstack((left, right))
    if (
        not np.array_equal(data[0], np.arange(begin, end, MINUTE))
        or not np.isfinite(data).all()
        or np.any(data[1:5] <= 0)
        or np.any(data[5] < 0)
    ):
        raise ValueError("incomplete or invalid replay window")
    return data


def observations(runtime, start, end):
    """Identify a trade by original signal time, symbol and full directional Set."""
    state = json.loads((runtime / "core-lots-bingx-x01.json").read_text())
    path = runtime / "settlements.jsonl"
    trades = {}
    if path.exists():
        for line in path.read_text().splitlines():
            row = json.loads(line)
            t = row["signal_ms"]
            if not start <= t < end:
                continue
            key = t, row["symbol"], row["set_id"]
            if key in trades:
                raise ValueError("duplicate settlement")
            closed = round(row["t"] * 1000)
            opened = closed - round(row["hold_s"] * 1000)
            if not t <= opened <= closed:
                raise ValueError("invalid settlement timestamps")
            trades[key] = dict(
                row, opened_ms=opened, closed_ms=closed if closed <= end else None
            )
    for lot in state.get("lots", []):
        sym, sid = lot["symbol"], lot["set_id"]
        t = state.get("taken", {}).get(sym + "|" + sid)
        if not t:
            raise ValueError("open position lacks a signal boundary")
        if start <= t < end:
            key = t, sym, sid
            if key in trades:
                raise ValueError("overlapping open and settled snapshots, retry")
            trades[key] = dict(lot, signal_ms=t, closed_ms=None)
    return trades


def diff(folder, orders, actual):
    simulated = {(r["t"], r["symbol"], r["set"]): r for r in orders}
    if len(simulated) != len(orders):
        raise ValueError("duplicate simulated position")
    exits = index_exits()
    pairs = []
    live_pnl = []
    paired_live = []
    paired_sim = []
    for key in sorted(set(simulated) | set(actual)):
        t, symbol, sid = key
        obs = actual.get(key)
        sim = simulated.get(key)
        pair = dict(
            signal=utc(t),
            symbol=symbol,
            set=sid,
            presence="both"
            if obs and sim
            else "local-only"
            if obs
            else "simulation-only",
        )
        if sim:
            pair.update(
                simClose=utc(sim["exit"]) if sim["exit"] else None,
                simNetReturn=sim["net"],
            )
        if sid in exits:
            pair["tpStep"] = exits[sid].step
        if obs:
            result = compare(folder, obs, exits)
            pair.update(
                entry=obs["entry"],
                entryDelayMs=obs["opened_ms"] - t,
                driftBps=result.get("adverse_entry_bps"),
                reference=result.get("sim_entry"),
                localClose=utc(obs["closed_ms"]) if obs["closed_ms"] else None,
            )
            if obs["closed_ms"]:
                net = obs["estimated_net_usdt"]
                pair.update(localEstimatedUsdt=net, reason=obs["reason"])
                live_pnl.append((obs["closed_ms"], net))
                if sim and sim["exit"] and result["status"] == "paired":
                    same_qty = sim["net"] * result["sim_entry"] * obs["qty"]
                    pair.update(
                        simSameQtyUsdt=same_qty,
                        deltaUsdt=net - same_qty,
                        exitDelayMs=obs["closed_ms"] - sim["exit"],
                    )
                    paired_live.append((obs["closed_ms"], net))
                    paired_sim.append((sim["exit"], same_qty))
        pairs.append(pair)
    return dict(
        localEntries=len(actual),
        simEntries=len(orders),
        matchedEntries=len(set(simulated) & set(actual)),
        localEstimatedUsdt=component_stats(live_pnl),
        matchedLocalEstimatedUsdt=component_stats(paired_live),
        matchedSimSameQtyUsdt=component_stats(paired_sim),
        positions=pairs,
    )


def health(runtime, start, end):
    events = []
    accounts = []
    for line in (runtime / "log").read_text().splitlines():
        if not line[21:].startswith(('{"lane":', "ACCOUNT balance=")):
            continue
        t = (
            int(datetime.fromisoformat(line[:20].replace("Z", "+00:00")).timestamp())
            * 1000
        )
        if not start <= t < end:
            continue
        if line[21:].startswith("ACCOUNT "):
            parts = dict(pair.split("=", 1) for pair in line[29:].split())
            accounts.append(
                dict(
                    utc=utc(t),
                    balance=float(parts["balance"]),
                    equity=float(parts["equity"]),
                )
            )
        else:
            events.append((t, json.loads(line[21:])))
    equity = np.asarray([a["equity"] for a in accounts])
    marks = [start] + [t for t, _ in events] + [end]
    return dict(
        records=len(events),
        accountSamples=len(accounts),
        firstAccount=accounts[0] if accounts else None,
        lastAccount=accounts[-1] if accounts else None,
        sampledEquityDrawdownUsdt=round(
            float(np.max(np.maximum.accumulate(equity) - equity)), 8
        )
        if accounts
        else None,
        maxGapSeconds=max(b - a for a, b in zip(marks, marks[1:])) / 1000,
        entriesAllowedRecords=sum(r["allowed"] for _, r in events),
        fullCoverageRecords=sum(r["lane"]["coins"] == 200 for _, r in events),
        unprotectedRecords=sum(r["lots"] > r["protected"] for _, r in events),
        blockedReasons=sorted(
            {reason for _, r in events for reason in r.get("blocked", [])}
        ),
    )


def replay_summary(folder, minutes, actual, **options):
    """Use a fresh flat portfolio for each source on exactly the same history."""
    with contextlib.redirect_stdout(sys.stderr):
        orders = rolling(folder, minutes, **options)["configured"]
    sim = audit(orders)
    return dict(
        simWeighted=sim["groups"].get("all", {}),
        simByStep={k[3:]: v for k, v in sim["groups"].items() if k.startswith("tp/")},
        simByGroup={
            k[6:]: v for k, v in sim["groups"].items() if k.startswith("group/")
        },
        simBySignal={
            k[7:]: v for k, v in sim["groups"].items() if k.startswith("signal/")
        },
        **diff(folder, orders, actual),
    )


def run(runtime, snapshot, start, minutes, partial, real_n=None, rising=False):
    if (rising and real_n is None) or (real_n is not None and not 4 <= real_n <= 60):
        raise ValueError("the optional Real comparison needs 4 to 60 outcomes")
    syms = json.loads((PULSE / "overlay-bingx-x01.json").read_text())["laneBook"][
        "symbols"
    ]
    if len(set(syms)) != 200 or len(syms) != 200 or minutes <= 0:
        raise ValueError("need the complete 200-symbol profile and a positive duration")
    last = runtime / "candles"
    available = (
        min(int(np.load(last / (s + ".npy"), mmap_mode="r")[0, -1]) for s in syms)
        + MINUTE
    )
    size = min(minutes, (available - start) // MINUTE)
    if size < 1 or (size != minutes and not partial):
        raise ValueError(
            f"only {max(size, 0)} of {minutes} minutes have checkpoints on all markets"
        )
    end = start + size * MINUTE
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        for s in syms:
            f = s + ".npy"
            bars = combine(np.load(snapshot / f), np.load(last / f), start, size)
            np.save(folder / f, bars)
        actual = observations(runtime, start, end)
        result = dict(
            startUtc=utc(start),
            endExclusiveUtc=utc(end),
            markets=len(syms),
            requestedMinutes=minutes,
            replayedMinutes=size,
            heartbeat=health(runtime, start, end),
            **replay_summary(folder, size, actual),
        )
        if real_n is not None:
            result["realShadow"] = dict(
                coreN=real_n,
                nondecreasingPF=rising,
                **replay_summary(folder, size, actual, real_n=real_n, rising=rising),
            )
        return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("runtime", type=Path)
    p.add_argument("snapshot", type=Path)
    p.add_argument("--start", type=stamp, required=True)
    p.add_argument("--minutes", type=int, default=60)
    p.add_argument("--allow-partial", action="store_true")
    p.add_argument(
        "--real-core", type=int, help="also replay an independent Real portfolio"
    )
    p.add_argument("--nondecreasing-pf", action="store_true")
    a = p.parse_args()
    print(
        json.dumps(
            run(
                a.runtime,
                a.snapshot,
                a.start,
                a.minutes,
                a.allow_partial,
                a.real_core,
                a.nondecreasing_pf,
            ),
            indent=2,
            allow_nan=False,
        )
    )
