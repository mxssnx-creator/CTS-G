#!/usr/bin/env python3
"""Stage evaluation on stored 1m history, walked forward like the live engine: PF after Base, after the coordinator
axes, and with Block legs.

1. Shadow tapes. Every Set runs its own lane over every symbol (SetLane.scan, the replay's code), always on. These tapes
   are what Base validation reads.
2. Base, hour by hour. At the start of each hour every Set is scored from its shadow trades that closed in the lookback
   before that hour (gate window, minimum orders, PF over the window, drawdown time: the engine's rule, checked against
   SetBook._score_one / gate_reason on samples). No look-ahead.
3. Execution, like live. One position per symbol. On a signal bar the pack with the higher confidence decides; the
   position opens under the best valid Set of that pack (SetBook.valid_for order, base before trail) and closes by that
   Set's own lane from that bar (a fresh SetLane). The symbol is busy until the exit.
4. Axis (optional). Before an entry, the coordinator's gate on the executed closes so far: PF of the last N closes at or
   above a minimum, and a pause after K consecutive losses. A Set-level variant asks the chosen Set's own last N shadow
   closes for a minimum PF instead.
5. Block (optional). On an executed position, leg k (k = 1..max stack) is added at entry + k x spacing steps in its
   favour, the first bar that reaches it before the exit bar, one base size each; every leg leaves at the position's exit.

Numbers: PF is net of PositionCost (the sum of net fractions of equal-size positions; Block legs add their size). Max
drawdown is in percent of one position's notional. The development window is the first two thirds of the hours after
the burn-in, the sealed window the last third: choose on dev, read sealed once.

usage: stage_eval.py --data DIR [--symbols 20] [--out stage.json] [--cache cache.pkl]
"""
from __future__ import annotations

import argparse
import bisect
from collections import OrderedDict
from heapq import heappop, heappush
import json
import math
import os
import pickle
import sys
import time
import traceback
from array import array
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
import hashlib
import io
import zipfile
try:
    import numpy as np
except ImportError:
    np = None                   # only the compact NPZ archives need it; JSON histories are checked in plain Python
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
PULSE = os.path.join(HERE, "..", "server", "pulse")
sys.path.insert(0, PULSE)
import set_engine as se  # noqa: E402
import auto_set_pf  # noqa: E402
import exec_lanes  # noqa: E402
from position_cost import cost_as_frac, signed_result_r
from stage_grid import GridResult, lane_id, STAGES  # noqa: E402

OVERLAY = os.path.join(PULSE, "overlay-bingx-x01.json")


BAR_SECONDS_ENV = "CTS_REPLAY_BAR_SECONDS"
TEN_SECOND_INDICATIONS = frozenset({
    "ao_axisrev_n5_t1", "donchian_break", "failed_breakout", "mean_stretch_revert", "lr_nr7",
    "micro_compression_break", "micro_impulse_retest", "rsi2_reversion",
})


def replay_bar_seconds() -> int:
    seconds = int(os.environ.get(BAR_SECONDS_ENV, "60"))
    if seconds not in (10, 60):
        raise ValueError("Replay bar length must be 10 or 60 seconds")
    return seconds


def report_grid(book,names,times):
    """Align the three native simulators. Label partial-history fixture runs."""
    origin=max(times[s][0] for s in names)
    end=min(times[s][-1] for s in names)+replay_bar_seconds()
    full=book.history_bars()
    def grid(n):
        return list(map(float,range(((int(origin)+n*60+3599)//3600)*3600,
                                    (int(end)//3600)*3600,3600)))
    hours=grid(full)
    if not hours:
        hours=grid(book.lookback)
        if not hours:
            raise ValueError(f"No complete report hour after {book.lookback} history minutes")
        print(f"WARNING: partial prehistory only. Full stage context requires {full} minutes.",file=sys.stderr)
    return hours


def market_names(data_dir: str, n_symbols: int) -> List[str]:
    """List the sorted symbols in a JSON directory or compact NPZ ZIP archive."""
    if zipfile.is_zipfile(data_dir):
        with zipfile.ZipFile(data_dir) as source:
            names = sorted(item[:-4] for item in source.namelist()
                           if item.endswith("-USDT.npz") and not item.startswith("__"))
    else:
        names = sorted(f[:-5] for f in os.listdir(data_dir) if f.endswith("-USDT.json"))
    return names[:n_symbols]


def _validate_arrays(symbol, timestamps_ms, candles, bar_seconds=60):
    step = bar_seconds * 1000
    label = "1m" if bar_seconds == 60 else f"{bar_seconds}s"
    if (timestamps_ms.ndim != 1 or candles.shape != (len(timestamps_ms), 5) or not len(timestamps_ms)
            or timestamps_ms[0] % step or np.any(np.diff(timestamps_ms) != step)):
        raise ValueError(f"{symbol}: invalid or discontinuous {label} history")
    o, h, low, c, volume = candles.T
    if (not np.all(np.isfinite(candles)) or np.any(low <= 0) or np.any(volume < 0)
            or np.any(h < np.maximum(o, c)) or np.any(low > np.minimum(o, c))):
        raise ValueError(f"{symbol}: invalid or discontinuous {label} history")


def _plain_rows(symbol, rows, bar_seconds=60):
    """_validate_arrays for JSON rows without numpy: (minutes in ms, candles), or the same refusal."""
    step = bar_seconds * 1000
    label = "1m" if bar_seconds == 60 else f"{bar_seconds}s"
    try:
        stamps = [int(r[0]) for r in rows]
        candles = [[float(r[k]) for k in range(1, 6)] for r in rows]
    except (IndexError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{symbol}: invalid or discontinuous {label} history") from exc
    if (not stamps or stamps[0] % step or any(b - a != step for a, b in zip(stamps, stamps[1:]))
            or any(not all(map(math.isfinite, x)) or x[2] <= 0 or x[4] < 0 or x[1] < max(x[0], x[3]) or x[2] > min(x[0], x[3]) for x in candles)):
        raise ValueError(f"{symbol}: invalid or discontinuous {label} history")
    return stamps, candles


def load_bars(data_dir: str, n_symbols: int) -> Tuple[List[str], Dict[str, List[List[float]]], Dict[str, List[int]]]:
    bar_seconds = replay_bar_seconds()
    capture = os.path.join(data_dir, "capture.json")
    if os.path.isfile(capture):
        with open(capture) as stream:
            declared = json.load(stream).get("barSeconds")
        if declared is not None and declared != bar_seconds:
            raise ValueError(f"Capture uses {declared}-second candles; run with --bar-seconds {declared}")
    names = market_names(data_dir, n_symbols)
    bars, times = {}, {}
    if zipfile.is_zipfile(data_dir):
        if np is None:
            raise ValueError("a compact NPZ market archive needs numpy")
        with zipfile.ZipFile(data_dir) as source:
            members = {item[:-4]: item for item in source.namelist()
                       if item.endswith("-USDT.npz") and not item.startswith("__")}
            for symbol in names:
                try:
                    with np.load(io.BytesIO(source.read(members[symbol])), allow_pickle=False) as saved:
                        timestamps_ms = np.asarray(saved["t"], dtype=np.int64)
                        candles = np.asarray(saved["a"], dtype=np.float64)
                except (KeyError, ValueError, OSError) as exc:
                    raise ValueError(f"{symbol}: invalid compact market member") from exc
                _validate_arrays(symbol, timestamps_ms, candles, bar_seconds)
                times[symbol] = (timestamps_ms // 1000).tolist()
                bars[symbol] = candles.tolist()
        return names, bars, times
    for s in names:
        rows = json.load(open(os.path.join(data_dir, s + ".json")))
        rows.sort(key=lambda r: r[0])
        if np is None:
            stamps, bars[s] = _plain_rows(s, rows, bar_seconds)
            times[s] = [t // 1000 for t in stamps]
            if bar_seconds == 60:
                from market_store import attach_ticks
                attach_ticks(os.path.join(data_dir,s+".ticks.ndjson"),s,bars[s],times[s])
            continue
        try:
            timestamps_ms = np.asarray([r[0] for r in rows], dtype=np.int64)
            candles = np.asarray([[r[1], r[2], r[3], r[4], r[5]] for r in rows], dtype=np.float64)
        except (IndexError, TypeError, ValueError) as exc:
            raise ValueError(f"{s}: invalid or discontinuous candle history") from exc
        _validate_arrays(s, timestamps_ms, candles, bar_seconds)
        times[s] = (timestamps_ms // 1000).tolist()
        bars[s] = candles.tolist()
        if bar_seconds == 60:
            from market_store import attach_ticks
            attach_ticks(os.path.join(data_dir,s+".ticks.ndjson"),s,bars[s],times[s])
    return names, bars, times


def replay_overlay():
    """Resolve immutable replay fee evidence through Pulse's own fee model."""
    from fee_policy import cost_policy
    from execution_cost import FeeSchedule, fee_rate
    with open(OVERLAY) as f:
        ov = json.load(f)
    patch = json.loads(os.environ.get("STAGE_OVERLAY_PATCH") or "{}")
    ov.update(patch)
    schedule = FeeSchedule()
    contracts, now = {}, 0
    snapshot_path = os.environ.get("STAGE_FEE_SNAPSHOT")
    if snapshot_path:
        with open(snapshot_path) as f:
            snapshot = json.load(f)
        now = float(snapshot["asOf"])
        contracts = {s: None for s in snapshot["selectedSymbols"]}
        for symbol, row in snapshot.get("symbols", {}).items():
            maker, taker = fee_rate(row.get("makerRate")), fee_rate(row.get("takerRate"))
            if maker is not None and taker is not None:
                schedule.account[symbol] = {"maker": maker, "taker": taker, "t": float(row["at"])}
        ov["replayFeeSnapshot"] = snapshot  # included in cache provenance
    if "positionCostPct" not in patch:
        ov["positionCostPct"] = schedule.paper_budget(cost_policy(ov), contracts, now)
    if replay_bar_seconds() != 60:
        ov["replayBarSeconds"] = replay_bar_seconds()
    return ov


def make_book() -> se.SetBook:
    b = se.SetBook(frame="10s" if replay_bar_seconds() == 10 else "1m")
    overlay = replay_overlay()
    b.load(overlay)
    rate = overlay.get("replayTakerFeeRate")
    b.replay_taker_fee_rate = None
    if rate is not None:
        from execution_cost import fee_rate
        b.replay_taker_fee_rate = fee_rate(rate)
        if b.replay_taker_fee_rate is None or b.replay_taker_fee_rate < 0:
            raise ValueError("Replay taker fee must be a nonnegative decimal rate")
    if replay_bar_seconds() == 10 or b.replay_taker_fee_rate is not None:
        if b.pause_mode != "off" or b.pause_loss_mode != "off" or b.pause_pack or any(b.auto_holds(st) for st in b.by_idx):
            raise ValueError("Ten-second and exact-fee replays use fixed holds and support the Exec End order-count Pause and Next lanes")
    if replay_bar_seconds() == 10:
        scopes = [se.source_name(pack[len(se.EXTRA_INDICATOR_PREFIX):]) for pack in b.packs
                  if pack.startswith(se.EXTRA_INDICATOR_PREFIX)]
        if (len(scopes) != len(b.packs) or not set(scopes) <= TEN_SECOND_INDICATIONS
                or b.ind_settings.get("signalIntervals")):
            raise ValueError("10-second replay needs independent, bar-based indications: " + ", ".join(sorted(TEN_SECOND_INDICATIONS)))
    return b


def evidence_s(book) -> float:
    """Seconds of closed orders a last-N window may read: the engine's own bound (SetBook.evidence_bars: the lookback, or with lastNBasis "count" the
    whole held history, so a window is the newest N orders of the configuration whatever their age)."""
    fn = getattr(book, "evidence_bars", None)
    return float(fn()) * 60.0 if callable(fn) else float(book.lookback) * 60.0


def lane_cfg(b: se.SetBook, bar_seconds: int = 60) -> Dict[str, Any]:
    ticks_per_minute = 60 // bar_seconds
    return {"entry_conf": b.entry_conf, "time_bars": b.hist_time_bars * ticks_per_minute,
            "scratch_bars": b.scratch_bars * ticks_per_minute,
            "scratch_min": b.scratch_min, "cooldown": b.cooldown_bars * ticks_per_minute, "cost_pct": b.cost_pct,
            **({"bar_seconds": bar_seconds} if bar_seconds != 60 else {}),
            "honor_tp": bool(getattr(b, "hist_honor_tp", True)), "min_sl_distance_pct": b.min_sl_distance_pct,
            "trail_armed_free": bool(getattr(b, "trail_armed_free", False)), "trail_on_close": bool(getattr(b, "trail_on_close", False))}


def replay_lane(st, symbol: str, bar_seconds: int) -> se.SetLane:
    lane = se.SetLane(st, symbol)
    if bar_seconds != 60:
        if lane.hold != se.HOLD_NEVER:
            lane.hold *= 60 // bar_seconds
        lane.pause *= 60 // bar_seconds
    return lane


def fill_net(gross: float, entry: float, exit_price: float, budget: float, rate: float | None) -> float:
    fee = budget if rate is None else rate * (1.0 + exit_price / entry)
    return gross - fee


# ---- phase 1: shadow tapes and signals, one worker per symbol ---------------------------------------------------------

_REPLAY_MARKET = ({}, {})


def _init_replay_market(bars, times):
    global _REPLAY_MARKET
    _REPLAY_MARKET = (bars, times)


_SIGNAL_CODE: List[Any] = []


def _signal_code() -> str:
    """Digest of the code that computes a signal: every top-level definition of set_engine.py that pack_signals reaches by name, the whole of every engine
    module those definitions import (and what those import), and the ported indication assets. The books, lanes and floors are not part of it."""
    import ast
    import replay_cache
    from pathlib import Path
    if _SIGNAL_CODE:
        return _SIGNAL_CODE[0]
    engine = Path(PULSE)
    local = {f.stem: f for f in engine.glob("*.py")}
    source = local["set_engine"].read_text()
    defs, imports = {}, {}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for name in node.names:
                imports[name.asname or name.name.split(".")[0]] = node.module if isinstance(node, ast.ImportFrom) else name.name
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            defs.setdefault(node.name, []).append(node)
        else:                                         # a constant, a try block, a loop: every name it binds
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                    defs.setdefault(sub.id, []).append(node)
                elif isinstance(sub, (ast.Import, ast.ImportFrom)):
                    for name in sub.names:
                        imports[name.asname or name.name.split(".")[0]] = sub.module if isinstance(sub, ast.ImportFrom) else name.name
    def modules_of(tree):
        for sub in ast.walk(tree):
            if isinstance(sub, ast.ImportFrom) and sub.module:
                yield sub.module
            elif isinstance(sub, ast.Import):
                yield from (name.name for name in sub.names)
    todo, seen, modules, parts = ["pack_signals"], set(), set(), []
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        if name in imports:
            modules.add(imports[name])
        for node in defs.get(name, ()):
            parts.append(name + ast.get_source_segment(source, node))
            modules.update(modules_of(node))
            own = set()
            if isinstance(node, ast.FunctionDef):         # a local name is not the module's name of the same spelling
                own = {sub.id for sub in ast.walk(node) if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store)}
                own |= {sub.arg for sub in ast.walk(node) if isinstance(sub, ast.arg)}
                own -= {n for sub in ast.walk(node) if isinstance(sub, ast.Global) for n in sub.names}
            todo.extend(sub.id for sub in ast.walk(node) if isinstance(sub, ast.Name) and sub.id not in own)
    todo, files = [m for m in modules if m in local and m != "set_engine"], {}
    while todo:
        name = todo.pop()
        if name not in files:
            files[name] = replay_cache.file_sha(local[name])
            todo.extend(m for m in modules_of(ast.parse(local[name].read_text())) if m in local and m != "set_engine")
    if "fastcore" in files:
        # the kernels before this mark are the signal helpers; the lane scan and the stage walk after it never touch a signal
        files["ctsfast.c"] = hashlib.sha256((engine / "native" / "ctsfast.c").read_text().split("/* ---- set_engine ---- */")[0].encode()).hexdigest()
    assets = engine.resolve().parents[1] / "shared/cts-indications"
    ported = [(str(f.relative_to(assets)), replay_cache.file_sha(f)) for f in sorted(assets.rglob("*")) if f.is_file() and f.suffix in (".ts", ".json")]
    _SIGNAL_CODE.append(hashlib.sha256(repr((sorted(parts), sorted(files.items()), ported)).encode()).hexdigest())
    _SIGNAL_CODE.append((sorted(seen & set(defs)), sorted(files)))
    return _SIGNAL_CODE[0]


def symbol_signals(symbol, bars, packs, settings, base_ts, warm):
    """(directions, confidences) of every pack on one symbol. With STAGE_SIGNAL_CACHE_DIR each pack's signals are kept on disk and reused by every later run
    whose bars, start, warm-up, indication settings, peers and engine code are the same: settings that act after the signals (floors, windows, steps, stops,
    pauses, holds) then replay without computing one signal again. Without it: the plain computation."""
    root = os.environ.get("STAGE_SIGNAL_CACHE_DIR")
    if not root:
        sig = se.pack_signals(bars, packs, settings, base_ts, warm)
        return {p: [x[0] for x in sig[p]] for p in packs}, {p: [float(x[1]) for x in sig[p]] for p in packs}
    shared = hashlib.sha256(json.dumps([symbol, float(base_ts), warm, len(bars)]).encode())
    shared.update(array("d", (float(v) for row in bars for v in row)).tobytes())
    shared.update(json.dumps(settings, sort_keys=True, default=repr).encode())
    shared.update(_signal_code().encode())
    folder = os.path.join(root, shared.hexdigest())
    os.makedirs(folder, exist_ok=True)
    path = {p: os.path.join(folder, hashlib.sha256(p.encode()).hexdigest()) for p in packs}
    dirs, confs, n = {}, {}, len(bars)
    for p in packs:
        try:
            with open(path[p], "rb") as f:
                raw = f.read()
        except FileNotFoundError:
            continue
        d, c = array("b"), array("d")
        if len(raw) != n * 9 + 32 or hashlib.sha256(raw[32:]).digest() != raw[:32]:
            continue                                  # a broken file is computed again
        d.frombytes(raw[32:32 + n])
        c.frombytes(raw[32 + n:])
        dirs[p], confs[p] = d.tolist(), c.tolist()
    missing = [p for p in packs if p not in dirs]
    if missing:
        sig = se.pack_signals(bars, missing, settings, base_ts, warm)
        for p in missing:
            dirs[p], confs[p] = [int(x[0]) for x in sig[p]], [float(x[1]) for x in sig[p]]
            body = array("b", dirs[p]).tobytes() + array("d", confs[p]).tobytes()
            part = f"{path[p]}.{os.getpid()}"
            with open(part, "wb") as f:
                f.write(hashlib.sha256(body).digest() + body)
            os.replace(part, path[p])
    print(f"signals {symbol} reused {len(packs) - len(missing)}/{len(packs)} packs", flush=True)
    return {p: dirs[p] for p in packs}, {p: confs[p] for p in packs}


def _symbol_job(args):
    s, bars, t0 = args
    b = make_book()
    bar_seconds = replay_bar_seconds()
    warm = min(b.warmup, max(16, len(bars) // 5))
    settings = dict(b.ind_settings)
    settings["portedSymbol"] = s
    if bar_seconds != 60:
        settings["replayBarSeconds"] = bar_seconds
    if se._ported_pack_sources(b.packs):
        wanted = se._ported_peer_symbols(b.packs)
        markets, clocks = _REPLAY_MARKET
        settings["portedPeers"] = [
            {"symbol": peer, "bars": [dict(timestamp=clocks[peer][i]*1000,
             open=r[0], high=r[1], low=r[2], close=r[3], volume=r[4])
             for i, r in enumerate(rows)]}
            for peer, rows in markets.items() if peer != s and (wanted is None or peer in wanted)]
    dirs, confs = symbol_signals(s, bars, b.packs, settings, float(t0) + bar_seconds, warm)
    if bar_seconds == 10:
        # A carry-forward candle can advance the clock and the indicators but
        # cannot originate an entry at a traded close. Mask both the tape and
        # execution signals, including directions read from the signal cache.
        empty = [i for i, row in enumerate(bars) if row[4] <= 0]
        for pack in b.packs:
            for i in empty:
                dirs[pack][i] = 0
                confs[pack][i] = 0.0
    cfg = lane_cfg(b, bar_seconds)
    budget = cost_as_frac(b.cost_pct)
    exact_rate = getattr(b, "replay_taker_fee_rate", None)
    acc = se.BarIndex(bars)
    out = {}
    cands = {p: [i for i in range(warm, len(bars)) if dirs[p][i] != 0 and confs[p][i] >= cfg["entry_conf"]] for p in b.packs}
    cand_side = b._cand_by_side(cands, dirs)
    # the rest after a winning close (overlay pauseMode / pausePack): the engine's own plan, chosen only from earlier results
    plan = b._pause_plan(s, bars, float(t0), warm, len(bars), cfg, dirs, confs, cands, acc)
    for st in b.by_idx:
        if st.source_idx >= 0 and st.hold_bars == b.by_idx[st.source_idx].hold_bars:
            out[st.idx] = out[st.source_idx]
            continue
        if not b.symbol_allows(st.pack, s):
            out[st.idx] = (array("i"), array("i"), array("d"))
            continue
        lane = replay_lane(st, s, bar_seconds)
        sel_pause = b._lane_pause(lane, st.pack, plan, st.side)
        got = lane.scan_columns(0, len(bars), dirs[st.pack], cfg, cand_side[(st.pack, st.side)], acc, select_pause=sel_pause)
        if got is not None:
            # The tape's consumers subtract the shared budget. Adjust gross by the
            # difference so every PF and validation uses the two actual fill notionals.
            returns = got[6] if exact_rate is None else array(
                "d", (fill_net(g, e, x, budget, exact_rate) + budget for g, e, x in zip(got[6], got[4], got[5]))
            )
            out[st.idx] = (got[0], got[1], returns)
            continue
        trades = lane.scan(0, len(bars), bars, dirs[st.pack], confs[st.pack], True, cfg, cand_side[(st.pack, st.side)], acc, select_pause=sel_pause)
        ent = array("i", (t["entry_i"] for t in trades))
        ex = array("i", (t["exit_i"] for t in trades))
        pp = array("d", (
            t["pnl_pct"] if exact_rate is None else fill_net(t["pnl_pct"], t["entry_px"], t["exit_px"], budget, exact_rate) + budget
            for t in trades
        ))
        out[st.idx] = (ent, ex, pp)
    pauses = {}
    for key, (fixed, fn) in plan.items():
        pauses[key] = array("H", (min(65535, m) for m in fn.table(len(bars) - 1)[:len(bars)])) if fn is not None else array("H", [min(65535, int(fixed))] * len(bars))
    out[-1] = pauses            # (pack, side) -> the pause (minutes) the plan chooses at each exit bar: what an executed win waits
    return s, warm, dirs, confs, out


def build(names, bars, times, jobs: int):
    from replay_storage import compact_shadow
    if jobs < 1:
        raise ValueError("replay workers must be positive")
    out = {}
    checkpoints = os.environ.get("STAGE_SYMBOL_CHECKPOINT_DIR")
    identity = None
    if checkpoints:
        # Peers can influence imported signals: bind the entire universe, not
        # just this symbol. Code, assets and settings invalidate every part.
        import replay_cache
        from pathlib import Path
        engine = {p.name: replay_cache.file_sha(p) for p in sorted(Path(PULSE).glob('*.py'))}
        assets = Path(PULSE).resolve().parents[1]/'shared/cts-indications'
        # Hash one market at a time. Avoid a full-universe pickle in memory.
        hashes = {s:hashlib.sha256(pickle.dumps((bars[s],times[s]),protocol=5)).hexdigest() for s in names}
        peers = se._ported_pack_sources(make_book().packs)
        identity = dict(input=hashes,
                        settings=replay_overlay(),engine=engine,simulator=replay_cache.file_sha(__file__),
                        assets={str(p.relative_to(assets)):replay_cache.file_sha(p) for p in sorted(assets.rglob('*'))
                                if p.is_file() and p.suffix in ('.ts','.json')})
        if os.environ.get("STAGE_AUTO_PARTS")=="1":
            identities={s:dict(identity,input=hashes if peers else {s:hashes[s]}) for s in names}
            def part_path(s):
                digest=hashlib.sha256(json.dumps(identities[s],sort_keys=True).encode()).hexdigest()
                return os.path.join(checkpoints,digest+".pkl.gz")
        else:
            identities={s:identity for s in names}
            def part_path(s):
                return os.path.join(checkpoints,s+('.pkl.gz' if os.environ.get('STAGE_CHECKPOINT_COMPRESS')=='1' else '.pkl'))
        os.makedirs(checkpoints,exist_ok=True)
        for symbol in names:
            path=part_path(symbol)
            if os.path.isfile(path):
                part = {symbol: replay_cache.load(path,identities[symbol])}
                compact_shadow(part)
                out[symbol] = part[symbol]
                print(f"shadow checkpoint {len(out)}/{len(names)} {symbol}",flush=True)
    with ProcessPoolExecutor(max_workers=jobs, initializer=_init_replay_market, initargs=(bars, times)) as pool:
        pending = {}
        remaining = iter(s for s in names if s not in out)
        def submit_next():
            s = next(remaining, None)
            if s is not None:
                pending[pool.submit(_symbol_job, (s, bars[s], times[s][0]))] = s
        for _ in range(jobs):
            submit_next()
        while pending:
            completed, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in completed:
                symbol = pending.pop(future)
                try:
                    s, w, d, c, o = future.result()
                except Exception:
                    traceback.print_exc()
                    print(f"shadow worker failed {symbol}; retrying in process", flush=True)
                    s, w, d, c, o = _symbol_job((symbol, bars[symbol], times[symbol][0]))
                part = {s: (w, d, c, o)}
                compact_shadow(part)
                out[s] = part[s]
                if checkpoints:
                    replay_cache.save(part_path(s),out[s],identities[s])
                print(f"shadow {len(out)}/{len(names)} {s}", flush=True)
                submit_next()
    return out


def build_hold_auto(names, bars, times, shadow):
    """Hold Auto in the simulator: when the book replays with holdEnabled + holdAuto, every Set's tape is the engine's own single lane whose time exit
    at each entry is the hold chosen from the candidates' orders closed before it (SetBook._choose_hold over all symbols, the live rule), replacing the
    fixed-hold tapes of `shadow` (signals and pause arrays stay). Returns shadow unchanged when hold Auto is off. One process: the choice pools every
    symbol's candidate orders, so the replay cannot be split per symbol."""
    book = make_book()
    if (replay_bar_seconds() == 10 or getattr(book, "replay_taker_fee_rate", None) is not None
            or not (getattr(book, "hold_on", False) and getattr(book, "hold_auto", False))):
        return shadow
    for s in names:
        book.bars[s] = bars[s]
        book.bar_t[s] = times[s][-1]
    now = max(times[s][-1] for s in names) + 60.0
    book.replay_all(now=now)
    out = {s: dict(shadow[s][3]) for s in names}
    for st in book.by_idx:
        base = book._tape_rows(st.id, names, float("-inf"))
        rows = book._choose_hold(st, base, names, float("-inf")) if book.auto_holds(st) else base
        per: Dict[str, Tuple[List[int], List[int], List[float]]] = {s: ([], [], []) for s in names}
        for r in rows:
            s = r[1]
            t0 = times[s][-1] + 60.0 - (len(bars[s]) - 1) * 60.0          # the engine's base_ts: its bar i closes at t0 + i minutes
            xi = int(round((float(r[0]) - t0) / 60.0))
            ei = xi - int(round(float(r[5]) / 60.0))
            per[s][0].append(ei)
            per[s][1].append(xi)
            per[s][2].append(float(r[4]))
        for s in names:
            out[s][st.idx] = (array("i", per[s][0]), array("i", per[s][1]), array("d", per[s][2]))
    return {s: (shadow[s][0], shadow[s][1], shadow[s][2], out[s]) for s in names}


# ---- phase 2: the engine's gate, computed directly ----------------------------------------------------------------------

class Tapes:
    """Per Set: every shadow trade over all symbols, ordered by exit time (seconds)."""

    def __init__(self, book, names, times, shadow):
        self.cf = cost_as_frac(book.cost_pct)
        self.bar_seconds = replay_bar_seconds()
        self.by_set: Dict[int, Tuple[array, array, array]] = {}
        self.symbols_by_set: Dict[int, Tuple[str, ...]] = {}
        for st in book.by_idx:
            src = getattr(st,"source_idx",-1)
            if src >= 0 and all(shadow[s][3][st.idx] is shadow[s][3][src] for s in names):
                # Raw observations are read-only. Policies, scores, decisions and
                # subsequent settlements remain keyed by their own exact Set.
                self.by_set[st.idx] = self.by_set[src]
                self.symbols_by_set[st.idx] = self.symbols_by_set[src]
                continue
            rows = []
            for s in names:
                ent, ex, pp = shadow[s][3][st.idx]
                ts = times[s]
                rows.extend((ts[ex[k]] + self.bar_seconds, ts[ent[k]] + self.bar_seconds, pp[k], s) for k in range(len(ex)))
            rows.sort(key=lambda r: (r[0], r[3]))
            self.symbols_by_set[st.idx] = tuple(r[3] for r in rows)
            self.by_set[st.idx] = (array("d", (r[0] for r in rows)), array("d", (r[1] for r in rows)),
                                   array("d", (r[2] for r in rows)))

    def prefix(self, idx: int):
        """(net results, gain prefix sums, loss prefix sums) of a Set's tape, computed once."""
        cache = self.__dict__.setdefault("_prefix", {})
        if idx not in cache:
            nets = [x - self.cf for x in self.by_set[idx][2]]
            cache[idx] = (nets,) + se.prefix_sums(nets)
        return cache[idx]

    def window(self, idx: int, now: float, lookback_s: float, n: int):
        tx, te, pp = self.by_set[idx]
        end = bisect.bisect_left(tx, now)
        lo = bisect.bisect_left(tx, now - lookback_s)
        start = max(lo, end - n)
        return tx[start:end], te[start:end], pp[start:end]


def tape_source(tapes, idx: int, now: float, lookback_s: float):
    """Resolve a time-dependent tape adapter once per Set and evaluation time."""
    resolve = getattr(tapes, "tape_source", None)
    return resolve(idx, now, lookback_s) if resolve else tapes


class _GridQuery(NamedTuple):
    columns: tuple
    policy: tuple
    now: float
    bounds: tuple
    result: GridResult
    streams: bool


HISTORY_CACHE_MB = float(os.environ.get("CTSG_SIM_HISTORY_CACHE_MB") or 2000)
# A kept history is evaluated at every query minute: keep its child tapes and their masks (engine default 128 evicted them
# on every query of the x01 grid; 4096: 2.3x faster per minute slot, identical answers).
import stage_grid as _stage_grid
_stage_grid.CHILD_CACHE_SIZE = int(os.environ.get("CTSG_SIM_CHILD_CACHE") or 4096)


def _bound_history_cache(tapes, histories) -> None:
    """Keep the reused stage histories and shared Auto fits under a resident-memory budget: every few thousand queries,
    past HISTORY_CACHE_MB of process memory they are dropped (exact: they are rebuilt from the same orders)."""
    count = tapes.__dict__.get("_exec_grid_history_calls", 0) + 1
    tapes.__dict__["_exec_grid_history_calls"] = count
    if count % 4096 or not histories:
        return
    def resident_mb():
        with open("/proc/self/statm", encoding="ascii") as stream:
            return int(stream.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576
    try:
        now_mb = resident_mb()
    except (OSError, ValueError, IndexError):
        return
    # Freed memory is not always returned to the system: clear again only after a further quarter of the budget of
    # growth, else a process that stays above the budget would rebuild every history on every query.
    if now_mb <= max(HISTORY_CACHE_MB, tapes.__dict__.get("_exec_grid_history_rss", 0.0) + HISTORY_CACHE_MB / 4):
        return
    histories.clear()
    tapes.__dict__.get("_window_floor_cache", {}).clear()
    tapes.__dict__.get("_exec_grid_query", {}).clear()
    import gc
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass
    try:
        tapes.__dict__["_exec_grid_history_rss"] = resident_mb()
    except (OSError, ValueError, IndexError):
        tapes.__dict__["_exec_grid_history_rss"] = now_mb


def source_is_static(tapes) -> bool:
    """The replay's own tapes: their floors are learned by AutoFloors, which hands the book new dictionaries (a test's stand-in may edit one in place)."""
    return isinstance(tapes, Tapes)


def grid_at(book, tapes: Tapes, st, now: float, *, streams: bool = True):
    """The same stage query as the live scorer, on the snapshot's closed prefix."""
    # A Set's rules change only with the settings or the learned floors, and a replay replaces those as whole objects.
    rules = tapes.__dict__.setdefault("_exec_grid_rules", {})
    basis = (book.set_floor_auto, book.step_floor_auto, book._evaluation_config, book.stage_grid, book.lookback, tapes.cf)
    kept = rules.get(st.idx) if source_is_static(tapes) else None
    if kept is not None and all(a is b for a, b in zip(kept[0], basis)):
        policy = kept[1]
    else:
        policy = (book.stage_grid, book.stage_params(st.pack, st), tapes.cf, book._evaluation_config)
        rules[st.idx] = (basis, policy)
    params = policy[1]
    source = tape_source(tapes, st.idx, now, params.lookback_s)
    columns = source.by_set[st.idx]
    close, entry, gross = columns
    cache = tapes.__dict__.setdefault("_exec_grid_query", {})
    grid = book.grid_for(st)
    policy = (grid, params, tapes.cf, book._evaluation_config)
    item = cache.get(st.idx)
    comparable = item and item.columns is columns and item.policy == policy and (item.streams or not streams)
    if comparable and item.now == now:
        return item.result
    # A kept history already knows which later minutes cannot change its answer.
    # Skip the clock bisects and the stage walk on the 1-minute cycle.
    if source is tapes:
        held = tapes.__dict__.get("_exec_grid_history", {}).get(st.idx)
        # The history holds only the slice that was closed when it was built, so it cannot see a later close itself:
        # the slice must still be the one this minute reads.
        if (held is not None and held[0] is columns and held[1] == policy
                and held[2] == (bisect.bisect_left(close, now - book.history_bars() * 60.0), bisect.bisect_left(close, now))):
            hit = held[3]._cached(now, streams, se.PROC_KEEP)
            if hit is not None:
                had = bool(held[3]._slot and held[3]._slot[3])
                cache[st.idx] = _GridQuery(columns, policy, now, ("stable", now), hit, had)
                return hit
    cutoff = bisect.bisect_left(close, now - book.history_bars() * 60.0)
    end = bisect.bisect_left(close, now)
    visible = bisect.bisect_left(close, now - params.lookback_s, cutoff, end)
    if end - visible < grid.sample_bounds[0, 0][0]:
        cache.pop(st.idx, None)
        return grid.insufficient([v - tapes.cf for v in gross[visible:end]])
    if source is tapes:
        clock = book.grid_clock_key(params, now, close[visible], bisect.bisect_right(close, now - params.max_dd_s, visible, end) - visible)
    else:
        # Time-dependent tape adapters can change their causal prefix on
        # each query even when their visible close count does not change.
        clock = now
    key = (cutoff, end, visible, clock)
    if comparable and item.bounds == key:
        result = item.result
        streams = item.streams
    else:
        floor_cache = None
        if source is tapes:
            shared = tapes.__dict__.setdefault("_window_floor_cache", {})
            floor_item = shared.get(st.idx)
            if floor_item is None or floor_item[0] is not columns or floor_item[1] != policy:
                floor_item = (columns, policy, OrderedDict())
                shared[st.idx] = floor_item
            floor_cache = floor_item[2]
        # A StageHistory reads only the Set's closed slice and the rules, not the clock: it is kept while no order of
        # the Set closed or aged out of the history and evaluated again at the new time. (The drawdown part of the clock
        # key changes every minute once the oldest visible close is older than the drawdown limit.)
        held = histories = None
        if source is tapes:
            histories = tapes.__dict__.setdefault("_exec_grid_history", {})
            _bound_history_cache(tapes, histories)
            held = histories.get(st.idx)
        if held is not None and held[0] is columns and held[1] == policy and held[2][0] == cutoff and held[2][1] <= end:
            history = held[3]
            if held[2][1] < end:
                grown = history.extend(close[cutoff:end], entry[cutoff:end], [v - tapes.cf for v in gross[cutoff:end]])
                if not grown:
                    history = book.grid_history(st, closes=close[cutoff:end], entries=entry[cutoff:end],
                                                nets=[v - tapes.cf for v in gross[cutoff:end]], params=params,
                                                floor_cache=floor_cache, floor_offset=cutoff)
                if histories is not None:
                    histories[st.idx] = (columns, policy, (cutoff, end), history)
        else:
            history = book.grid_history(st, closes=close[cutoff:end], entries=entry[cutoff:end],
                                        nets=[v - tapes.cf for v in gross[cutoff:end]], params=params,
                                        floor_cache=floor_cache, floor_offset=cutoff)
            if histories is not None:
                histories[st.idx] = (columns, policy, (cutoff, end), history)
        result = history.evaluate(now, streams=streams, limit=se.PROC_KEEP)
    cache[st.idx] = _GridQuery(columns, policy, now, key, result, streams)
    return result

def gate_metrics(book, tapes: Tapes, st, now: float):
    """(valid, rank, gate_n, gate_pf): the gate and the ranking key exactly as SetBook._score_one / gate_reason /
    rank_key compute them (self_check compares both with the engine). The Base windows first (gate_base), then the stages after Base."""
    if getattr(book, "stage_grid", None):
        result = grid_at(book, tapes, st, now, streams=False)
        base = result.counts[0]
        allowed = book.processing_allows(st) and book.sl_auto_allows(st) and not book.stop_cap_exceeded(st)
        return ("pos" if allowed and result.ready else "", book.exec_rank_key(st, result),
                base.orders, se.pf_of(base.gain, base.loss))
    valid, rank, n, pf = gate_base(book, tapes, st, now)
    if valid and (getattr(book, "main_on", False) or getattr(book, "neg_on", False) or getattr(book, "realst_on", False)):
        valid, lane_stats = stage_lane_stats(book, tapes, st, now)          # "pos" / "neg": the lane the Set passes Real on; "" when none
        if valid and getattr(book, "rank_by_lane", False):
            # the choice among the Sets valid on a lane reads the lane's own Set (SetBook.lane_rank_key), not the raw Base tape
            wn = book.win(st)
            rank = se.lane_rank_of(lane_stats, book.floor_for(wn.real_neg_n if valid == "neg" else wn.real_n, st.pack, st), -rank[4])
    return valid, rank, n, pf


def base_eval(book, tapes: Tapes, st, now: float) -> Dict[str, Any]:
    """The Base long window's numbers for (Set, now), as SetBook._score_one reads them: the newest gate_window orders closed in the lookback (gross values
    pp, net values w), their count and PF (rounded as last_n_cost_pf does), the drawdown time over them, both halves, and the rank inputs."""
    lb = evidence_s(book)
    wn = book.win(st)
    tx, te, pp = tapes.window(st.idx, now, lb, max(wn.base_long+wn.base_short+book.base_min_n if book.disjoint else max(wn.base_long,wn.base_short,book.base_min_n),book.deact_n))
    txa = tape_source(tapes, st.idx, now, lb).by_set[st.idx][0]
    n_all = bisect.bisect_left(txa, now) - bisect.bisect_left(txa, now - lb)     # SetState.n: every order in the lookback
    cf = tapes.cf
    end = max(0,len(pp)-wn.base_short-book.base_min_n) if book.disjoint else len(pp)
    w = pp[max(0,end-wn.base_long):end]
    wt = tx[max(0,end-wn.base_long):end]
    gp = sum(x - cf for x in w if x - cf > 0)
    gl = -sum(x - cf for x in w if x - cf < 0)
    n = len(w)
    pf = round(gp / gl, 4) if gl > 0 else (99.0 if gp > 0 else (1.0 if n else 0.0))     # rounded as last_n_cost_pf does (neutral 1.0 on all-zero results)
    # drawdown time over the last gate_window closes, open drawdown measured to now (se.drawdown_time)
    eq = peak = 0.0
    peak_t = wt[0] if n else now
    in_dd = False
    max_s = 0.0
    for t, x in zip(wt, w):
        eq += x - cf
        if eq >= peak - 1e-12:
            if in_dd:
                max_s = max(max_s, t - peak_t)
                in_dd = False
            peak = max(peak, eq)
            peak_t = t
        else:
            in_dd = True
    if in_dd:
        max_s = max(max_s, now - peak_t)
    last25 = pp[-book.deact_n:]
    r25 = sum(signed_result_r(x, book.cost_pct) for x in last25) / len(last25) if len(last25) else 0.0

    def _pf(v):
        g = sum(x - cf for x in v if x - cf > 0)
        l_ = -sum(x - cf for x in v if x - cf < 0)
        return g / l_ if l_ > 0 else (99.0 if g > 0 else (1.0 if len(v) else 0.0))
    h = n // 2
    old, new = (round(_pf(w[:h]), 4), round(_pf(w[h:]), 4)) if h >= 1 else (0.0, 0.0)
    return {"w": w, "coord": pp, "n": n, "pf": pf, "gp": gp, "gl": gl, "max_s": max_s, "old": old, "new": new, "n_all": n_all, "r25": r25,
            "risk_ok": not book.stop_cap_exceeded(st),
            "floor": book.base_floor_for(wn.base_long, st.pack, st), "floor_short": book.base_floor_for(wn.base_short, st.pack, st), "cf": cf,
            "base_long": wn.base_long, "base_short": wn.base_short}


def _long_ok(book, e: Dict[str, Any]) -> bool:
    """The Base long window on its own: orders, PF, drawdown time and (when asked) the consistency of both halves."""
    required = e.get("base_long", book.gate_window) if book.stage_full else min(book.gate_min, e.get("base_long", book.gate_window))
    ok = e["risk_ok"] and e["n"] >= required and e["pf"] + 1e-9 >= e["floor"] and e["max_s"] < book.max_dd_s
    if ok and book.consistency_pf > 0 and e["n"] >= 2:
        ok = min(e["old"], e["new"]) + 1e-9 >= book.consistency_pf
    return ok


def _short_ok(book, e: Dict[str, Any]) -> bool:
    bs = e.get("base_short", book.base_short)
    values=e.get("coord",e["w"]); end=max(0,len(values)-book.base_min_n) if book.disjoint else len(values)
    sw = [x-e["cf"] for x in values[max(0,end-bs):end]]
    if not book.base_short_positive: return len(sw)>=bs and sum(sw)<0
    return len(sw) >= (bs if getattr(book, "stage_full", False) else 1) and round(se.pf_of(sum(x for x in sw if x > 0), -sum(x for x in sw if x < 0)), 4) + 1e-9 >= e["floor_short"]


def _min_ok(book, e: Dict[str, Any]) -> bool:
    mw = [x - e["cf"] for x in e.get("coord", e["w"])[-book.base_min_n:]]
    return len(mw) >= (book.base_min_n if getattr(book, "stage_full", False) else 1) and se.sign_ok(mw, book.base_min_positive, getattr(book, "base_min_both", False), getattr(book, "base_min_avg", False))


def gate_base(book, tapes: Tapes, st, now: float, coordinate: bool = True):
    """The Base part of gate_metrics: the long, short and minimal windows, the drawdown time and the rank (no stage after Base)."""
    if getattr(book, "stage_grid", None):
        result = grid_at(book, tapes, st, now, streams=False)      # the gate and the rank read the counts only, not the order streams
        base = result.counts[0]
        ok = bool(base.qualified) and book.sl_auto_allows(st) and not book.stop_cap_exceeded(st)
        return ok, result.rank, base.orders, se.pf_of(base.gain, base.loss)
    e = base_eval(book, tapes, st, now)
    valid = _long_ok(book, e)
    if valid and e.get("base_short", book.base_short):       # Base: the short window too (both must pass)
        valid = _short_ok(book, e)
    if valid and coordinate and getattr(book, "base_min_n", 0):
        valid = _min_ok(book, e)
    if valid and not book.sl_auto_allows(st):
        valid = False                                         # slAutoRange: outside its TP step's learned SL range (SetBook.base_validation_reason "slrange")
    old, new, pf, n, floor = e["old"], e["new"], e["pf"], e["n"], e["floor"]
    halves = min(old, new) if (old or new) else pf
    shrunk = 1.0 + (min(float(pf), se.RANK_PF_CAP) - 1.0) * e["n_all"] / (e["n_all"] + se.RANK_SHRINK_N)
    rank = (halves + 1e-9 >= floor, round(shrunk, 4), e["n_all"], e["r25"], -e["max_s"])      # SetBook.rank_key
    return valid, rank, n, pf


def validation_lane(book, tapes: Tapes, st, now: float) -> str:
    """PF-validated lane, independent of the minimal entry coordination."""
    if getattr(book, "stage_grid", None):
        return gate_metrics(book, tapes, st, now)[0]
    if not gate_base(book, tapes, st, now, coordinate=False)[0]:
        return ""
    if not (book.main_on or book.neg_on or book.realst_on):
        return "pos"
    ch, nets = chain_at(book, tapes, st, now)
    v = se.stage_verdicts([nets[k] for k in ch["main"]], [nets[k] for k in ch["real"]],
                          [nets[k] for k in ch["realneg"]], ch["short_n"], book.stage_params(st.pack, st))
    main_pf = not book.main_on or (v["main"] and (v["short"] or not book.short_on))
    if main_pf and (v["real"] if book.realst_on else True):
        return "pos"
    return "neg" if v["negl"] else ""


def window_figures(book, tapes: Tapes, st, now: float, samples=None) -> Dict[str, Optional[Tuple[bool, float, float, int]]]:
    """Every last-N window on its own for (Set, now), as pfBase.windows counts them: {window: (passes, gains, losses, orders)} of the orders the window reads
    (net after PositionCost), None for a window the Set is not judged by (the Main windows, the Negative and the Real windows judge only the Sets that passed
    Base; Real judges the ones that passed Main; Real Negative the ones in a dip). The engine's SetState fields are the check (self_check)."""
    e = base_eval(book, tapes, st, now)
    cf = e["cf"]

    def sums(v):
        return sum(x for x in v if x > 0), -sum(x for x in v if x < 0)
    out: Dict[str, Optional[Tuple[bool, float, float, int]]] = {k: None for k in ("baseLong", "baseShort", "baseMinimal", "mainLong", "mainShort", "mainMinimal", "negative", "real", "realNeg")}
    nets_w = [x - cf for x in e["w"]]
    nets_coord = [x - cf for x in e["coord"]]
    wn = book.win(st)
    def sample(key, available, requested):
        if samples is not None and requested > 0:
            samples[key] = {"available": available, "requested": requested, "full": available >= requested}
    sample("baseLong", e["n_all"], wn.base_long)
    sample("baseShort", e["n_all"], wn.base_short)
    sample("baseMinimal", e["n_all"], book.base_min_n)
    out["baseLong"] = (_long_ok(book, e),) + sums(nets_w) + (len(nets_w),)
    if e.get("base_short", book.base_short):
        sw = nets_coord[-e.get("base_short", book.base_short):]
        out["baseShort"] = (_short_ok(book, e),) + sums(sw) + (len(sw),)
    if getattr(book, "base_min_n", 0):
        mw = nets_coord[-book.base_min_n:]
        out["baseMinimal"] = (_min_ok(book, e),) + sums(mw) + (len(mw),)
    base_pass = out["baseLong"][0] and (out["baseShort"] is None or out["baseShort"][0])
    if not base_pass or not (getattr(book, "main_on", False) or getattr(book, "neg_on", False) or getattr(book, "realst_on", False)):
        return out
    ch, nets = chain_at(book, tapes, st, now)
    P = book.stage_params(st.pack, st)
    mn, rn, qn = [nets[k] for k in ch["main"]], [nets[k] for k in ch["real"]], [nets[k] for k in ch["realneg"]]
    v = se.stage_verdicts(mn, rn, qn, ch["short_n"], P)
    if book.main_on:
        sample("mainLong", len(mn), wn.main_n)
        if book.short_on:
            sample("mainShort", len(mn), ch["short_n"])
        sample("mainMinimal", len(mn), book.main_min_n)
        wn = book.win(st)
        w_ = mn[-wn.main_n:]
        out["mainLong"] = (bool(v["main"]),) + sums(w_) + (len(w_),)
        if book.short_on:
            w_ = mn[-ch["short_n"]:]
            out["mainShort"] = (bool(v["short"]),) + sums(w_) + (len(w_),)
        if book.main_min_n:
            w_ = mn[-book.main_min_n:]
            out["mainMinimal"] = (bool(v["minimal"]),) + sums(w_) + (len(w_),)
    if book.neg_on:
        sample("negative", len(mn), max(wn.neg_windows, default=0))
        nw = next((x for x in sorted(book.win(st).neg_windows) if len(mn) >= x and sum(mn[-x:]) < -se.NEG_EPS), 0)
        out["negative"] = (bool(v["neg"]),) + (sums(mn[-nw:]) if nw else (0.0, 0.0)) + (nw,)
    main_pass = (not book.main_on) or bool(v["main"] and (v["short"] or not book.short_on))
    if book.realst_on and main_pass:
        sample("real", len(rn), wn.real_n)
        w_ = rn[-book.win(st).real_n:]
        out["real"] = (bool(v["real"]),) + sums(w_) + (len(w_),)
    if book.realst_on and book.neg_on and v["neg"]:
        sample("realNeg", len(qn), wn.real_neg_n)
        w_ = qn[-book.win(st).real_neg_n:]
        out["realNeg"] = (bool(v["realneg"]),) + sums(w_) + (len(w_),)
    return out


def chain_at(book, tapes: Tapes, st, now: float):
    """Score stage membership using earlier entry-time context, then keep the current lookback window."""
    lb = evidence_s(book)
    tx, te, pp = tape_source(tapes, st.idx, now, lb).by_set[st.idx]
    e = bisect.bisect_left(tx, now)
    lo = bisect.bisect_left(tx, now - book.history_bars() * 60.0)
    ts, ents = list(tx[lo:e]), list(te[lo:e])
    nets = [x - tapes.cf for x in pp[lo:e]]
    return se.stage_chain(ts, ents, nets, book.stage_params(st.pack, st), window_start=now - lb), nets


def stage_lane_stats(book, tapes: Tapes, st, now: float):
    """(lane, lane_rank_stats of that lane's own Set): the Set's stage verdicts (set_engine.stage_verdicts) on its chain -- "pos" when Main and Real pass, "neg"
    when the Negative lane and Real Negative pass, else "" -- and what the choice among valid Sets reads from the Real Set / Real Negative Set."""
    ch, nets = chain_at(book, tapes, st, now)
    v = se.stage_verdicts([nets[k] for k in ch["main"]], [nets[k] for k in ch["real"]], [nets[k] for k in ch["realneg"]], ch["short_n"], book.stage_params(st.pack, st))
    lane = ""
    for l_ in getattr(book, "lane_order", ("pos", "neg")):          # the lane a Set executes on: the first of the book's lane order it passes
        if (l_ == "pos" and v["pos"]) or (l_ == "neg" and v["negl"]):
            lane = l_
            break
    if not lane and (v["pos"] or v["negl"]):
        lane = "pos" if v["pos"] else "neg"      # valid as the engine says; a lane outside the book's order is listed but never executed
    key = "realneg" if lane == "neg" else "real"
    return lane, se.lane_rank_stats([nets[k] for k in ch[key]], tapes.cf)


def other_lanes(book, tapes: Tapes, st, now: float, lane: str) -> List[Tuple[str, Any]]:
    """The lanes of the book's order, other than `lane`, this valid Set also passes its stages on, each with the rank key of that lane's own Set:
    [(lane, rank)]. A Set open on both lanes stays a candidate of the second lane when a per-candidate rule (the Axis) closes the first to it
    (SetBook.pick_any(allowed_lanes=(lane,)) lists it under every lane it is open on)."""
    if getattr(book, "stage_grid", None) or not (book.main_on or book.neg_on or book.realst_on):
        return []
    ch, nets = chain_at(book, tapes, st, now)
    v = se.stage_verdicts([nets[k] for k in ch["main"]], [nets[k] for k in ch["real"]], [nets[k] for k in ch["realneg"]], ch["short_n"], book.stage_params(st.pack, st))
    out = []
    base_rank = None
    for l_ in getattr(book, "lane_order", ("pos", "neg")):
        if l_ == lane or not ((l_ == "pos" and v["pos"]) or (l_ == "neg" and v["negl"])):
            continue
        if base_rank is None:
            base_rank = gate_base(book, tapes, st, now)[1]
        rank = base_rank
        if getattr(book, "rank_by_lane", False):
            wn = book.win(st)
            stats = se.lane_rank_stats([nets[k] for k in ch["realneg" if l_ == "neg" else "real"]], tapes.cf)
            rank = se.lane_rank_of(stats, book.floor_for(wn.real_neg_n if l_ == "neg" else wn.real_n, st.pack, st), -base_rank[4])
        out.append((l_, rank))
    return out


def lane_stream(book, tapes: Tapes, st, now: float, lane: str) -> List[Tuple[float, float]]:
    """(exit t, net) of the Set's Real Set ("pos") or Real Negative Set ("neg") orders closed before now inside the lookback: the stream the engine's
    Axis judges for one Set and lane (Pulse._scope_choice reads st.exe / st.neg in [score_at - lookback, score_at])."""
    if getattr(book, "stage_grid", None):
        return [(t, net) for t, _entry, net in lane_stream_entries(book, tapes, st, now, lane)]
    lb = evidence_s(book)
    tx, te, pp = tape_source(tapes, st.idx, now, lb).by_set[st.idx]
    e = bisect.bisect_left(tx, now)
    lo = bisect.bisect_left(tx, now - book.history_bars() * 60.0)
    ts, ents = list(tx[lo:e]), list(te[lo:e])
    nets = [x - tapes.cf for x in pp[lo:e]]
    ch = se.stage_chain(ts, ents, nets, book.stage_params(st.pack, st), window_start=now - lb)
    key = "realneg" if lane == "neg" else "real"
    return [(ts[k], nets[k]) for k in ch[key] if ts[k] >= now - lb]


def lane_stream_entries(book, tapes: Tapes, st, now: float, lane: str) -> List[Tuple[float, float, float]]:
    """lane_stream with each order's entry time: (exit t, entry t, net), oldest exit first."""
    if getattr(book, "stage_grid", None):
        streams = grid_at(book, tapes, st, now).streams
        return list(streams[2]) if lane == "pos" and len(streams) > 2 else []
    lb = evidence_s(book)
    tx, te, pp = tape_source(tapes, st.idx, now, lb).by_set[st.idx]
    e = bisect.bisect_left(tx, now)
    lo = bisect.bisect_left(tx, now - book.history_bars() * 60.0)
    ts, ents = list(tx[lo:e]), list(te[lo:e])
    nets = [x - tapes.cf for x in pp[lo:e]]
    ch = se.stage_chain(ts, ents, nets, book.stage_params(st.pack, st), window_start=now - lb)
    key = "realneg" if lane == "neg" else "real"
    return [(ts[k], ents[k], nets[k]) for k in ch[key] if ts[k] >= now - lb]


def exec_axis_coord(book, coord):
    """The Axis coordinator the execution applies: without the stage grid the one given; under the grid only with axisOnExec (Pulse._scope_choice
    asks the Axis on the Exec candidates only then), else none."""
    if not getattr(book, "stage_grid", None):
        return coord
    return coord if getattr(book, "axis_on_exec", False) else None


def axis_judge(book, tapes: Tapes, coord, st, now: float, lane: str, cache: Optional[Dict] = None):
    """The engine's Axis verdict on one Set and lane (Pulse._scope_choice.allows without the open-position cap): coord.judge on the lane's own stream at
    that Set's floor (minPfLinked) or the coordinator's. Returns (allow, last15 PF, floor)."""
    key = (st.idx, lane)
    if cache is not None:
        c = cache.get(key)
        if c is not None and c[0] <= now < c[1]:
            return c[2]
    rows = [{"t": t, "pnl_pct": v + tapes.cf} for t, v in lane_stream(book, tapes, st, now, lane)]
    if getattr(book, "stage_grid", None):
        lo_t = now - evidence_s(book)
        rows = [r for r in rows if r["t"] >= lo_t]      # the engine reads st.exe inside the evidence window
    windows = book.win(st)
    n = windows.real_neg_n if lane == "neg" else windows.real_n
    floor = float(book.floor_for(n, st.pack, st)) if getattr(coord, "min_pf_linked", True) else None
    r = coord.judge(rows, coord.net_streak(rows), min_pf=floor)
    out = (bool(r["allow"]), float(r["metrics"]["last15Pf"]), floor)
    if cache is not None:
        cache[key] = (now, gate_until(book, tapes, st, now), out)
    return out


def relation_rows(book, tapes: Tapes, st, now: float) -> List[Tuple[float, float, str, float]]:
    """The same causal post-Base input that SetBook.set_processed provides to relations."""
    lb = evidence_s(book)
    src = tape_source(tapes, st.idx, now, lb)
    tx, te, pp = src.by_set[st.idx]
    symbols = getattr(src, "symbols_by_set", {}).get(st.idx) or tapes.symbols_by_set[st.idx]
    lo = bisect.bisect_left(tx, now - book.history_bars() * 60.0)
    if getattr(book, "stage_grid", None):
        if not book.sl_auto_allows(st):
            return []
        ids = grid_at(book, tapes, st, now).validated_base_ids
        return [(tx[j], te[j], symbols[j], pp[j] - tapes.cf) for j in (lo + i for i in ids)]
    e = bisect.bisect_left(tx, now)
    ts, ents = list(tx[lo:e]), list(te[lo:e])
    nets = [x - tapes.cf for x in pp[lo:e]]
    ch = se.stage_chain(ts, ents, nets, book.stage_params(st.pack, st), window_start=now - lb)
    return [(ts[k], ents[k], symbols[lo + k], nets[k]) for k in ch["main"]]


def relation_lanes_at(book, tapes: Tapes, now: float, cfg=None) -> Dict[str, Dict[str, Any]]:
    """The relation lanes at now, as SetBook builds them in a scoring pass: every Set's Main-Set orders through relation_lanes.Accumulator and the
    one lane_state the engine uses. cfg: another RelationConfig on the same orders (a study arm); default the book's."""
    import relation_lanes as rl
    acc = rl.Accumulator()
    for st in book.by_idx:
        acc.add(book.relation_cell(st), relation_rows(book, tapes, st, now))
    return acc.lanes(cfg or book.relation_cfg)


def stage_lane(book, tapes: Tapes, st, now: float) -> str:
    """The lane the Set passes the stages on: "pos", "neg" or ""."""
    return stage_lane_stats(book, tapes, st, now)[0]


def processed_tail(book, tapes: Tapes, st, now: float, n: int) -> List[float]:
    """The net results of the Set's newest n processed orders closed before now: orders it opened while it passed its Base gate,
    judged on its own closes before each entry within the lookback (set_engine.processed_flag, SetBook.set_processed's rule)."""
    lb = evidence_s(book)
    source = tape_source(tapes, st.idx, now, lb)
    tx, te, pp = source.by_set[st.idx]
    nets, gpre, lpre = source.prefix(st.idx)
    e = bisect.bisect_left(tx, now)
    lo = bisect.bisect_left(tx, now - lb)
    wn = book.win(st)
    floor = book.base_floor_for(wn.base_long, st.pack, st)
    out: List[float] = []
    for k in range(e - 1, lo - 1, -1):
        if se.processed_flag(tx, nets, gpre, lpre, te[k], wn.base_long, book.base_need(st), floor, book.max_dd_s, lb, lo,
                             book.consistency_pf):
            out.append(nets[k])
            if len(out) >= n:
                break
    out.reverse()
    return out


def gate_until(book, tapes: Tapes, st, now: float) -> float:
    """The last moment gate_metrics(st, now) is known to keep its verdict: the Set's next close (it joins the last N), its
    oldest order in the lookback leaving it, and an open drawdown reaching the maximum drawdown time. A walk-forward that
    re-reads a Set only after this validates every order on the Set's last N orders at that order's own minute."""
    lb = evidence_s(book)
    tx = tape_source(tapes, st.idx, now, lb).by_set[st.idx][0]
    end = bisect.bisect_left(tx, now)
    lo = bisect.bisect_left(tx, now - lb)
    until = float(tx[end]) if end < len(tx) else float("inf")
    next_change = getattr(tapes, "next_change_time", None)
    if next_change:
        until = min(until, next_change(st.idx, now, lb))
    if lo < end:
        until = min(until, float(tx[lo]) + lb)
    # Context is bounded as well: if its oldest close expires, a reconstructed
    # historical membership can change even when the Base window does not.
    context_s = book.history_bars() * 60.0
    context_lo = bisect.bisect_left(tx, now - context_s)
    if context_lo < end:
        until = min(until, float(tx[context_lo]) + context_s)
    bl = book.win(st).base_long
    _, _, pp = tapes.window(st.idx, now, lb, bl)
    wt = tx[max(lo, end - bl):end]
    eq = peak = 0.0
    peak_t = wt[0] if len(wt) else now
    in_dd = False
    for t, x in zip(wt, pp):
        eq += x - tapes.cf
        if eq >= peak - 1e-12:
            peak, peak_t, in_dd = max(peak, eq), t, False
        else:
            in_dd = True
    if in_dd and now - peak_t < book.max_dd_s:
        until = min(until, peak_t + book.max_dd_s)
    return until


def window_state_equals(book, tapes: Tapes, st, now: float) -> bool:
    """window_figures (the simulator's per-window figures) against the SetState fields the engine's _score_one left on the same Set: the pass flag, the gains and
    losses and the order count of every window the simulator judges."""
    got = window_figures(book, tapes, st, now)
    v = st.stage or {}
    want = {"baseLong": (st.base_long_ok, st.gate_gp, st.gate_gl, st.gate_n), "baseShort": (st.base_short_ok, st.base_short_gp, st.base_short_gl, st.base_short_n),
            "baseMinimal": (st.base_min_ok, st.base_min_gp, st.base_min_gl, st.base_min_n), "mainLong": (bool(v.get("main")), st.main_gp, st.main_gl, st.main_n),
            "mainShort": (bool(v.get("short")), st.main_short_gp, st.main_short_gl, st.main_short_n), "mainMinimal": (bool(v.get("minimal")), st.main_min_gp, st.main_min_gl, st.main_min_have),
            "negative": (bool(v.get("neg")), st.neg_win_gp, st.neg_win_gl, st.neg_win), "real": (bool(v.get("real")), st.exe_gp, st.exe_gl, st.exe_n),
            "realNeg": (bool(v.get("realneg")), st.neg_gp, st.neg_gl, st.neg_n)}
    for k, g in got.items():
        if g is None:
            continue
        w_ = want[k]
        if bool(g[0]) != bool(w_[0]) or abs(g[1] - w_[1]) > 1e-6 or abs(g[2] - w_[2]) > 1e-6 or int(g[3]) != int(w_[3]):
            return False
    return True


def self_check(book, tapes: Tapes, hours: Sequence[float], samples: int = 40) -> Tuple[int, int]:
    """The direct gate against the engine's own scoring on sampled (Set, hour) pairs; half of them are pairs that pass the Base
    gate, so the Main gate on the processed orders is compared too."""
    import random
    rnd = random.Random(5)
    bad = 0
    picks, tries = [], 0
    hours = list(hours)
    while len(picks) < samples and tries < samples * 400:
        tries += 1
        st, now = rnd.choice(book.by_idx), rnd.choice(hours)
        want_base = len(picks) % 2 == 0
        if want_base and tries < samples * 300:
            tx, te, pp = tapes.window(st.idx, now, evidence_s(book), book.win(st).base_long)
            g_ = sum(x - tapes.cf for x in pp if x - tapes.cf > 0)
            l_ = -sum(x - tapes.cf for x in pp if x - tapes.cf < 0)
            if len(pp) < book.gate_min or (g_ / l_ if l_ > 0 else 99.0) < book.min_pf:
                continue
        picks.append((st, now))
    grid_auto = AutoFloors(book, tapes) if book.grid_auto_enabled() else None
    for st, now in sorted(picks, key=lambda row: row[1]) if grid_auto else picks:
        if grid_auto:
            grid_auto.apply(book, now)
        tx, te, pp = tapes.window(st.idx, now, book.history_bars() * 60.0, 10 ** 9)
        st.hist = [{"t": float(a), "pnl": float(x) - tapes.cf, "pnl_pct": float(x), "hold_s": float(a - b), "reason": "x"}
                   for a, b, x in zip(tx, te, pp)]
        st.live = []
        st.proc_replayed = False
        if getattr(book, "stage_grid", None):
            rows = [tuple(row.get(k) for k in se._ROW_KEYS) for row in st.hist]
            book.set_processed(st, rows, now=now)
        book._score_one(st, now=now)
        st.n = sum(1 for t in tx if t >= now - evidence_s(book))
        eng_valid = book.gate_reason(st) == ""
        eng_lane = book.lane_of(st)
        valid, key, n, pf = gate_metrics(book, tapes, st, now)
        if getattr(book, "stage_grid", None):
            checked = grid_at(book, tapes, st, now)
            bad += int(bool(valid) != eng_valid or checked.path != st.exec_grid.path or not all(a.same(b) for a, b in zip(checked.counts, st.exec_grid.counts))
                       or (eng_valid and key != book.lane_rank_key(st, eng_lane)))
            st.hist = []
            continue
        if (valid or "") not in ("", True) and str(valid) != eng_lane:
            bad += 1
        valid = bool(valid)
        ek = book.lane_rank_key(st, eng_lane) if eng_lane else book.rank_key(st)       # a valid Set is ranked on its lane's own Set, any other on the Base tape
        if valid != eng_valid or n != st.gate_n or abs(pf - st.gate_pf) > 1e-6 or key[:3] != ek[:3] or abs(key[3] - ek[3]) > 1e-9 \
                or abs(key[4] - ek[4]) > 1e-6:
            bad += 1
        elif not window_state_equals(book, tapes, st, now):
            bad += 1
        st.hist = []
    return len(picks), bad


class AutoFloors:
    """The engine's Auto minimum PF per TP step (minPfByStep + minPfStepAuto) in the simulator: the same pairs (a Set's PF over its last minPfStepAutoN
    closes at an order's entry, that order's net; one Set per distinct tape) and the same pure rule (set_engine.learn_step_floor: the lowest floor within
    minPfStepAutoTol of the best delivered PF; step -> pooled direction -> manual), re-learned at every test hour from the orders CLOSED BEFORE that hour,
    so the evaluation window is never judged with a floor fitted on it. Copies retain symbol, direction and entry provenance, as in the engine."""

    only = None         # stage grid: learn only these Sets (a Set's own floor reads its own orders); None = every Set

    def restrict(self, sets) -> None:
        """Learn the per-Set floors of `sets` only and start over at the next apply. Stage grid only: without it a step's floor pools every Set."""
        if self.grid:
            self.only = list(sets)
            self.last = None

    def __init__(self, book, tapes: "Tapes"):
        self.tapes = tapes
        self.on = bool(getattr(book, "pf_by_step", False) and getattr(book, "pf_step_auto", False))
        self.grid = bool(getattr(book, "stage_grid", None))
        # per Set, in the engine's order: (bucket key, exit times, running signature of its first k orders, its pairs (exit t, PF at entry, net))
        self.sets: List[Tuple[Tuple[int, int], List[float], List[int], List[Tuple[float, float, float]]]] = []
        self.last = None
        if not self.on or self.grid:
            return
        n_win, cf = int(book.pf_step_auto_n), tapes.cf
        for st in book.by_idx:
            tx, te, pp = tapes.by_set[st.idx]
            if len(tx) <= n_win:
                continue
            nets = [x - cf for x in pp]
            g, l_ = se.prefix_sums(nets)
            pairs: List[Tuple[float, float, float]] = []
            for k in range(len(tx)):
                e = bisect.bisect_left(tx, te[k])
                if e < n_win:
                    continue
                gp, gl = g[e] - g[e - n_win], l_[e] - l_[e - n_win]
                if gl > 0:
                    pairs.append((tx[k], gp / gl, nets[k]))
                elif gp > 0:
                    pairs.append((tx[k], 99.0, nets[k]))
            # the signature of the first k orders, built once: a copy is judged on the orders closed before each hour, as the engine compares its rows
            # before the boundary (a Wide base Set and an Exit Set with the same stop trade the same orders until the Wide target is first reached)
            sig, run = [], 0
            symbols = getattr(tapes, "symbols_by_set", {}).get(st.idx)
            if symbols is None:
                # An adapter without symbol provenance cannot safely deduplicate
                # this tape against another exact config.
                symbols = (f"unknown:{st.id}",) * len(tx)
            for t_, e_, x_, symbol in zip(tx, te, pp, symbols):
                run = hash((run, se.auto_evidence_key(t_, symbol, x_, e_, st.side)))
                sig.append(run)
            self.sets.append(((book.auto_step_bucket(st), st.side), list(tx), sig, pairs, st.id))

    def _apply_sl(self, book, now: float) -> None:
        """Stream only observations available before the evaluation window."""
        hour=int(now//3600)*3600.
        boundary=hour-book.lookback*se.BAR_S
        earliest=hour-book.history_bars()*se.BAR_S
        key=(hour,book.lookback,earliest,book.sl_auto_min,book.sl_auto_tol)
        if getattr(self,"_sl_last",None)==key:
            return
        def observations():
            for st in book.by_idx:
                if st.kind=="trail" or getattr(st,"price_sl_pct",0):
                    continue
                tx,_,pp=self.tapes.by_set[st.idx]
                a=bisect.bisect_left(tx,earliest)
                b=bisect.bisect_left(tx,boundary,a)
                yield st,(pp[i]-self.tapes.cf for i in range(a,b))
        book.step_sl_auto,book.step_sl_report=se.fit_sl_groups(book,observations())
        self._sl_last=key

    def apply(self, book, now: float) -> bool:
        """Learn before the evaluation window, matching native replay; refresh hourly."""
        if getattr(book, "sl_auto", False):
            self._apply_sl(book, now)
        if not self.on:
            return False
        if self.grid:
            _, upper = auto_set_pf.training_window(now)
            key = (upper, book.lookback)
            if key == self.last:
                return False
            self.last = key
            own = {}
            models = {}
            earliest = upper - book.history_bars() * se.BAR_S
            for st in (book.by_idx if self.only is None else self.only):
                tx, te, pp = self.tapes.by_set[st.idx]
                start = bisect.bisect_left(tx, earliest)
                end = bisect.bisect_left(tx, upper)
                if end - start <= book.pf_step_auto_n:
                    continue
                model = auto_set_pf.RollingFloors(tx[start:end], te[start:end], [p - self.tapes.cf for p in pp[start:end]],
                                               book.pf_step_auto_n, book.pf_set_auto_min, book.grid_auto_fallback(st)[0],
                                               book.step_auto_candidates(), book.pf_step_auto_tol, book.pf_auto_factor,
                                               book.pf_set_auto_every)
                models[st.id] = model
                floor = model.learned(upper)
                if floor is not None:
                    own[st.id] = floor
            book.set_floor_auto, book.step_floor_auto = own, {}
            book._grid_auto_models = models
            return True
        # Step / Set scope: the engine learns on every pass (`_learn_step_floors(tape_order, now - lookback)`), so this stays hourly.
        # The 8 h refit belongs to the stage-grid models above only.
        slot = math.floor(now / 3600) * 3600
        boundary = slot - book.lookback * se.BAR_S
        refresh_key = (slot, book.lookback)
        if refresh_key == self.last:
            return False
        self.last = refresh_key
        n_win = int(book.pf_step_auto_n)
        before: Dict[Tuple[int, int], List[Tuple[float, float]]] = {}
        seen: set = set()
        own: Dict[str, float] = {}
        set_scope = bool(getattr(book, "pf_set_auto", False))
        owned_packs = getattr(book, "owned_auto_packs", ())
        for key, tx, sig, pairs, sid in self.sets:
            cut = bisect.bisect_left(tx, boundary)        # native now - lookback; strict close boundary
            if cut <= n_win:
                continue
            if set_scope or (owned_packs and book.sets[sid].pack in owned_packs):
                got_own = se.learn_step_floor([(p_, n_) for (t_, p_, n_) in pairs if t_ < boundary], book.pf_set_auto_min, book.step_choice_tolerance(),
                                              book.step_auto_candidates(), getattr(book, "pf_auto_factor", 0.0))
                got_own = se.proven_floor(got_own, [(p_, n_) for (t_, p_, n_) in pairs if t_ < boundary], se.auto_set_pf.ratio_floor(round(key[0] * se.TP_UNIT_PCT, 3), book.static_pf_ratio), book.pf_step_auto_proof)
                if got_own:
                    own[sid] = float(got_own["floor"])
            if sig[cut - 1] in seen:
                continue                                  # a copy of a Set already read, on the orders the engine can see at this hour
            seen.add(sig[cut - 1])
            out = before.setdefault(key, [])
            out.extend((p_, n_) for (t_, p_, n_) in pairs if t_ < boundary)
        learned: Dict[Tuple[int, int], float] = {}
        sides = (1, -1) if getattr(book, "direction_split", False) else (0,)
        for side in sides:
            mine = {k: v for k, v in before.items() if k[1] == side}
            whole = [x for v in mine.values() for x in v]
            pooled = se.learn_step_floor(whole, book.pf_step_auto_min, book.step_choice_tolerance(), book.step_auto_candidates(), getattr(book, "pf_auto_factor", 0.0))
            lo, hi = int(round(se.STEP_PF_TP_MIN / se.TP_UNIT_PCT)), int(round(se.STEP_PF_TP_MAX / se.TP_UNIT_PCT))
            for bucket in range(lo, hi + 1):
                got = se.learn_step_floor(mine.get((bucket, side), ()), book.pf_step_auto_min, book.step_choice_tolerance(), book.step_auto_candidates(), getattr(book, "pf_auto_factor", 0.0))
                manual = se.auto_set_pf.ratio_floor(round(bucket * se.TP_UNIT_PCT, 3), book.static_pf_ratio)
                got = se.proven_floor(got, mine.get((bucket, side), ()), manual, book.pf_step_auto_proof) or se.proven_floor(pooled, whole, manual, book.pf_step_auto_proof)
                if got:
                    learned[(bucket, side)] = got["floor"]
        book.step_floor_auto = learned
        book.set_floor_auto = own
        return True


# ---- phase 3: execution --------------------------------------------------------------------------------------------------

def precompute_verdicts(book, tapes, names, times, shadow, hours, cfg, eligible_sets, sets_by_pack, idx_of, workers: int, checkpoint: str = ""):
    """The stage verdict of every Set the execution can ask, computed ahead in forked workers (performance 2026-12-17).

    With the stage grid a verdict is a function of the Set's own tape, the time and the hour's Auto floors only (not of what the execution opened),
    and the execution re-reads it every minute (cycle 1 min). The minutes it can ask are known before it runs: the hour's first minute for every Set,
    and each minute a symbol signals a pack for that pack's Sets (a superset: a busy symbol or an early pick skips some). Each worker walks the hours in
    order (AutoFloors applied per hour, as the execution does) over its share of the Sets and returns, per Set, only the minutes where the verdict
    changes; the execution reads the value at a minute from there. A minute outside the superset falls back to the in-process verdict."""
    bar_seconds = getattr(tapes, "bar_seconds", 60)
    pack_by_hour: Dict[float, Dict[str, List[float]]] = {}
    pre_times: Dict[str, set] = {}
    hour_times = {float(h) + bar_seconds for h in hours}
    for h in hours:
        per_pack: Dict[str, List[float]] = {}
        for offset in range(0, 3600, bar_seconds):
            t = int(h) + offset
            entry_t = float(t + bar_seconds)
            for s in names:
                i = idx_of[s].get(t)
                if i is None:
                    continue
                w, dirs, confs, _ = shadow[s]
                if i < w:
                    continue
                for p in book.packs:
                    if dirs[p][i] != 0 and confs[p][i] >= cfg["entry_conf"] and book.symbol_allows(p, s):
                        lst = per_pack.setdefault(p, [])
                        if not lst or lst[-1] != entry_t:
                            lst.append(entry_t)
        pack_by_hour[float(h)] = per_pack
        for p, ts in per_pack.items():
            pre_times.setdefault(p, set()).update(ts)
    load = {st.idx: 24 + sum(len(pack_by_hour[float(h)].get(st.pack, ())) for h in hours) for st in eligible_sets}
    order = sorted(eligible_sets, key=lambda st: (-load[st.idx], st.idx))
    # Dynamic claiming: the cost of a Set's walk is not known ahead (it follows how many of its paths qualify), so workers claim small chunks,
    # heaviest estimate first, from one shared counter until none is left; a fixed split left one worker with most of the work.
    # At most 4 Sets a chunk: Sets are walked one by one, so a small chunk costs nothing, while neighbours are often heavy together (a chunk of 16
    # ran 2 h 20 min on one worker with the other three idle for the last 47 min) and a stopped run loses less.
    size = max(1, min(4, len(order) // (max(1, workers) * 8) or 1))
    chunks = [order[k:k + size] for k in range(0, len(order), size)]
    import multiprocessing as _mp
    counter = _mp.Value("i", 0)
    # checkpoint (optional path prefix): every finished chunk is written to disk and read back by a later run of the same input, so a run killed
    # mid-way resumes. The caller makes the prefix unique to the replay and the overlay; the chunk's file name adds its Sets and the hours.
    ck_sig = ""
    if checkpoint:
        import hashlib as _hl
        ck_sig = _hl.md5(repr((list(map(float, hours)), cfg.get("entry_conf"), [[st.idx for st in c] for c in chunks])).encode()).hexdigest()[:16]
    pipes = []
    for _ in range(max(1, min(workers, len(chunks)))):
        r, w_ = os.pipe()
        pid = os.fork()
        if pid == 0:
            code = 1
            try:
                os.close(r)
                out: Dict[int, Tuple[List[float], List[Any]]] = {}
                auto = AutoFloors(book, tapes)
                while True:
                    with counter.get_lock():
                        k = counter.value
                        counter.value = k + 1
                    if k >= len(chunks):
                        break
                    share = chunks[k]
                    ck_path = f"{checkpoint}-{ck_sig}-{k}.pkl" if checkpoint else ""
                    if ck_path and os.path.exists(ck_path):
                        try:
                            with open(ck_path, "rb") as stream:
                                out.update(pickle.load(stream))
                            continue
                        except Exception:
                            pass
                    # One Set at a time: its floors are relearned for that Set only (relearning all Sets for every hour of every chunk
                    # was three quarters of the walk) and its histories are dropped when it is done, so memory does not grow with the walk.
                    for st in share:
                        auto.restrict([st])
                        ts_, vs_ = out[st.idx] = ([], [])
                        for h in hours:
                            auto.apply(book, float(h))
                            first = float(h) + bar_seconds
                            for now in [first] + [x for x in pack_by_hour[float(h)].get(st.pack, ()) if x != first]:
                                ok_, key_, _, _ = gate_metrics(book, tapes, st, now)
                                if not vs_ or vs_[-1] != (ok_, key_):
                                    ts_.append(now)
                                    vs_.append((ok_, key_))
                        for name in ("_exec_grid_query", "_exec_grid_history", "_window_floor_cache"):
                            tapes.__dict__.get(name, {}).pop(st.idx, None)
                    if ck_path:
                        tmp = f"{ck_path}.{os.getpid()}.tmp"
                        with open(tmp, "wb") as stream:
                            pickle.dump({st.idx: out[st.idx] for st in share}, stream, protocol=pickle.HIGHEST_PROTOCOL)
                        os.replace(tmp, ck_path)
                with os.fdopen(w_, "wb") as stream:
                    pickle.dump(out, stream, protocol=pickle.HIGHEST_PROTOCOL)
                code = 0
            finally:
                os._exit(code)
        os.close(w_)
        pipes.append((pid, r))
    pre: Dict[int, Tuple[List[float], List[Any]]] = {}
    import sim_workers
    for pid, status, data in sim_workers.wait_forks(pipes, "verdict"):
        if status or not data:
            raise RuntimeError(f"verdict worker {pid} failed (status {status})")
        pre.update(pickle.loads(data))
    return pre, pre_times, hour_times


def entry_match(ranked, pack, direction, sequence):
    """Classify a signal attempt before group, Axis and portfolio checks."""
    found = False
    for lane, kinds in sequence:
        for kind in kinds:
            for _, candidate in ranked.get((pack, kind, lane), ()):
                found = True
                if candidate.side in (0, direction):
                    return "matched"
    return "wrong_side" if found else "no_rank"


def execute(book, names, bars, times, shadow, tapes, hours, axis=None, set_axis=None, block=None, axis_evidence=None, only_steps=None, pick=None, control=None,
            refresh_s: int = 3600, include_open: bool = False, axis_coord=None, axis_pick=None,
            candidate_filter=None, max_open: int = 0, indexed_exits: bool = True, hourly_valid: bool = True,
            checkpoint: Optional[str] = None, checkpoint_sig: str = "", verdict_workers: int = 0,
            verdict_checkpoint: str = "", entry_audit=None) -> List[Dict[str, Any]]:
    """pick(pool, key) chooses the Set among the ranked valid ones (default: the top rank); control='all' ranks every Set whether it passed
    the gate or not (a control: does validation carry information out of sample?). refresh_s: the gate and the ranking are recomputed
    this often inside the hour (the live engine refreshes every histRefreshS, 120 s). max_open mirrors a venue session's position cap.
    A sparse replay can walk each opened position directly and avoid building all symbol exit indices."""
    bar_seconds = getattr(tapes, "bar_seconds", 60)
    cfg = lane_cfg(book, bar_seconds)
    accs = {s: se.BarIndex(bars[s]) for s in names} if indexed_exits else {}
    clock_indices = {}
    idx_of = {}
    for symbol in names:
        clock = times[symbol]
        key = id(clock)
        if key not in clock_indices:
            clock_indices[key] = {t: i for i, t in enumerate(clock)}
        idx_of[symbol] = clock_indices[key]
    end_of = {s: bisect.bisect_left(times[s], float(hours[-1]) + 3600) for s in names}
    grid_enabled = bool(getattr(book, "stage_grid", None))
    axis_sizing = None
    if grid_enabled:
        # Axis Sets size only under the grid; the Axis itself judges the Exec candidates only with axisOnExec (Pulse._scope_choice does the same)
        axis_sizing, axis_pick = axis_pick, None
        axis_coord = exec_axis_coord(book, axis_coord)
    sequences = {}
    for pack in book.packs:
        if grid_enabled:
            sequences[pack] = [("pos", kinds) for kinds in book.kind_order_for(pack)]
        elif hasattr(book, "pick_sequence_for"):
            sequences[pack] = book.pick_sequence_for(pack)
        else:
            sequences[pack] = [(lane, kinds) for lane in getattr(book, "lane_order", ("pos", "neg"))
                               for kinds in (("base", "exit"), ("trail",))]
    # execAllSets: every Set validated through Exec at a signal opens its own order; only its own open position and its own rest hold it back, and nothing after
    # Exec judges it again (owner 2026-12-24: "Live stage dont do any further evals"). Off: one position per symbol and direction, the best-ranked Set's.
    exec_all = grid_enabled and bool(getattr(book, "exec_all_sets", False))
    if exec_all:
        axis_coord = None
    busy = {} if grid_enabled else {s: -1 for s in names}
    executed: List[Dict[str, Any]] = []
    closes: List[Tuple[float, float]] = []          # (exit t, net) of executed positions, for the axes
    cf = cost_as_frac(book.cost_pct)
    exact_rate = getattr(book, "replay_taker_fee_rate", None)
    lb = evidence_s(book)
    every = max(1, int(refresh_s) // bar_seconds) if refresh_s else 1
    cache: Dict[int, Tuple[float, bool, Any]] = {}       # refresh_s 0: per order, each Set re-read only when its verdict can change
    auto = AutoFloors(book, tapes)                       # the Auto floors per TP step, re-learned at every hour from the orders closed before it
    axis_cache: Dict[Tuple[int, str], Any] = {}
    opened: List[Tuple[float, str, str]] = []           # (exit t, Set id, lane) of executed positions: the Axis continuation cap counts the open ones
    active_ends: List[float] = []
    # the profit group gate (SetBook.group_gate, owner 2026-11-06): a group (pack x kind x TP range x lane) opens only while the newest groupGateN net results it executed inside
    # the last groupGateHours hours have a PF at or above groupGatePf; the same set_group / group_verdict as the live engine, on the positions executed so far
    gg = (int(book.group_gate_n), float(book.group_gate_pf), float(book.group_gate_hours), int(book.group_gate_min)) if not grid_enabled and getattr(book, "group_gate", False) else None
    ghist: Dict[str, List[Tuple[float, float]]] = {}
    gside = getattr(book, "group_gate_side", False)

    # Resumable walk (2026-12-17): after every completed hour the state that carries into the next hour is written to `checkpoint`; a run started with
    # the same checkpoint and signature continues after the last completed hour. Everything else is a cache that recomputes to the same answer
    # (verdicts expire by the minute, grid queries are keyed by their exact inputs, AutoFloors re-learns from scratch for each training boundary).
    done_through = None
    if checkpoint and os.path.isfile(checkpoint):
        try:
            with open(checkpoint, "rb") as fh:
                saved = pickle.load(fh)
        except (OSError, EOFError, pickle.UnpicklingError):
            saved = None
        if isinstance(saved, dict) and saved.get("sig") == checkpoint_sig and saved.get("hours") == [float(x) for x in hours]:
            # done_through: the entry clock of the last completed minute (v2; a v1 file counted completed hours by their start)
            done_through = saved["done_through"] + (3600.0 if saved.get("v") is None else 0.0)
            busy, executed, closes, opened = saved["busy"], saved["executed"], saved["closes"], saved["opened"]
            active_ends, ghist = saved["active_ends"], saved["ghist"]
            if entry_audit is not None:
                entry_audit.update(saved.get("entry_audit") or {})

    def save_checkpoint(h: float) -> None:
        if not checkpoint:
            return
        tmp = checkpoint + ".tmp"
        with open(tmp, "wb") as fh:
            pickle.dump({"v": 2, "sig": checkpoint_sig, "hours": [float(x) for x in hours], "done_through": float(h), "busy": busy, "executed": executed,
                         "closes": closes, "opened": opened, "active_ends": active_ends, "ghist": ghist, "entry_audit": entry_audit}, fh, protocol=pickle.HIGHEST_PROTOCOL)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, checkpoint)

    cg = not grid_enabled and bool(getattr(book, "config_gate", False))      # the config gate: one configuration Set's own executed results (se.config_key), the same rule

    def group_ok(st_, lane_: str, now_: float) -> bool:
        if gg is None and not cg:
            return True
        return se.exec_gates_allow(book, lambda k: ghist.get(k, ()), st_.id, lane_, now_,
                                   paper=lambda: lane_stream(book, tapes, st_, now_, lane_))[0]

    # with a per-candidate rule (Axis) a Set open on both lanes is a candidate of each, as the engine lists it; without one the first lane always takes it
    both_lanes = axis_coord is not None or axis_pick is not None

    pre = None              # verdicts computed ahead in forked workers (verdict_workers): {Set idx: (times, values)} of the minutes a verdict changes

    def verdict(st, now: float):
        if pre is not None and now in pre_times.get(st.pack, ()) or pre is not None and now in hour_times:
            ts, vs = pre[st.idx]
            j = bisect.bisect_right(ts, now) - 1
            return vs[j][0], vs[j][1], []
        if not refresh_s:
            c = cache.get(st.idx)
            if c is None or now >= c[0]:
                ok_, key_, _, _ = gate_metrics(book, tapes, st, now)
                extra_ = other_lanes(book, tapes, st, now, ok_) if both_lanes and isinstance(ok_, str) and ok_ else []
                c = cache[st.idx] = (now + bar_seconds if grid_enabled else gate_until(book, tapes, st, now), ok_, key_, extra_)
            return c[1], c[2], c[3]
        ok_, key_, _, _ = gate_metrics(book, tapes, st, now)
        return ok_, key_, (other_lanes(book, tapes, st, now, ok_) if both_lanes and isinstance(ok_, str) and ok_ else [])

    eligible_sets = [st for st in book.by_idx
                     if only_steps is None or (st.kind != "trail" and st.step in only_steps)]
    sets_by_pack = {}
    for st in eligible_sets:
        sets_by_pack.setdefault(st.pack, []).append(st)

    def rank_at(now: float, sets):
        ranked_: Dict[Tuple[str, str], List[Any]] = {}
        valid_ = 0
        for st in sets:
            ok, key, extra = verdict(st, now)
            if ok:
                valid_ += 1
            if ok or control == "all":
                lane_ = ok if isinstance(ok, str) else "pos"
                ranked_.setdefault((st.pack, st.kind, lane_), []).append((key, st))
                for lane2, key2 in extra:
                    ranked_.setdefault((st.pack, st.kind, lane2), []).append((key2, st))
        for k in ranked_:
            ranked_[k].sort(key=lambda r: r[0], reverse=True)
        return ranked_, valid_

    pre_times: Dict[str, set] = {}
    hour_times: set = set()
    # under the grid a Set is a candidate of one lane only (other_lanes is empty), so a per-candidate rule (axisOnExec) reads the same verdicts
    if (verdict_workers > 1 and grid_enabled and not refresh_s and hasattr(os, "fork") and hours):
        import sim_workers
        verdict_workers = sim_workers.safe_worker_count(verdict_workers)
        cache_mb = sim_workers.worker_cache_mb(verdict_workers)
        os.environ["CTSG_SIM_HISTORY_CACHE_MB"] = str(cache_mb)
        pre, pre_times, hour_times = precompute_verdicts(book, tapes, names, times, shadow, hours, cfg, eligible_sets, sets_by_pack,
                                                         idx_of, verdict_workers, checkpoint=verdict_checkpoint)

    def open_order(s, i, t, entry_t, st, pack, lane_pick, vol_pick, slot, ranked_t) -> None:
        """One order of Set st at bar i of symbol s, on the Set's own lane until its own exit; slot rests until that exit and the rest after it."""
        _, dirs, confs, _ = shadow[s]
        ends = book.exec_end if exec_all else ()
        result = grid_at(book, tapes, st, ranked_t, streams=bool(ends)) if grid_enabled else None
        path_id = lane_id(st.id, result.path) if result else ""
        open_ends = ()
        if ends:                                     # the lanes judge the Exec stream; none open = no order
            closes_, entries_, nets_ = zip(*result.streams[-1]) if result.streams and result.streams[-1] else ((), (), ())
            open_ends = exec_lanes.open_lanes(entries_, closes_, nets_, ends, book.floor_of(st)[0])
            if not open_ends:
                return
        lane = replay_lane(st, s, bar_seconds)
        end = end_of[s]
        # The explicit candidate admits only this bar. Later signals on the same tape cannot reopen it.
        tr = lane.scan(i, end, bars[s], dirs[pack], confs[pack], True, cfg, (i,), accs.get(s))
        if not tr:
            if lane.open is not None:
                # An unfinished position still occupies its symbol.  Do not
                # retrospectively try later signals as though it were flat.
                busy[slot] = end - 1
                # The position also occupies its Axis continuation slot.
                # Its exit is unknown beyond this replay window; omitting
                # it here lets other symbols exceed the live per-Set cap.
                opened.append((float("inf"), st.id, lane_pick))
                if max_open > 0:
                    heappush(active_ends, float("inf"))
                if include_open:
                    pos = lane.open
                    mark = float(bars[s][end - 1][3])
                    executed.append({"open_at_end": True, "t_in": float(t + bar_seconds),
                                     "t_mark": float(times[s][end - 1] + bar_seconds),
                                     "symbol": s, "set": st.id, "pack": pack,
                                     "kind": st.kind, "lane": lane_pick, "execLaneId": path_id, "ends": tuple(x.key for x in open_ends),
                                     "side": "LONG" if pos["side"] > 0 else "SHORT",
                                     "entry": pos["entry"], "mark": mark,
                                     "mark_net": fill_net((mark / pos["entry"] - 1) * pos["side"], pos["entry"], mark, cf, exact_rate)})
            return
        tr = tr[0]
        # the symbol rests after the close as the lane and live do: the cooldown, and after a WIN at least the pause the plan chose at that exit bar
        rest = int(cfg["cooldown"])
        pz = book.pause_entry(shadow[s][3].get(-1) or {}, st, loss=tr["pnl_pct"] - cf <= 0)       # a win: net of PositionCost above zero (the lane's own test)
        if pz is not None:
            rest = max(rest, int(pz[tr["exit_i"]]))
        busy[slot] = tr["exit_i"] + rest
        legs = block_legs(bars[s], tr, block, book.cost_pct) if block else []
        from relational_volume import set_factor, strategy_weight
        weights = getattr(book, "processing_overlay", {}).get("relationalVolumeRatios")
        axis_weight = strategy_weight(weights, "axis") if axis_coord is not None and any(a.enabled for a in axis_coord.axes.values()) else 1.0
        rec = {"t": float(times[s][tr["exit_i"]] + bar_seconds), "t_in": float(t + bar_seconds), "symbol": s, "set": st.id,
               "pack": pack, "kind": st.kind, "lane": lane_pick, "execLaneId": path_id, "reason": tr["reason"], "net": fill_net(tr["pnl_pct"], tr["entry_px"], tr["exit_px"], cf, exact_rate), "legs": legs,
               "tr": tr, "fracs": book.lane_fracs(st), "ends": tuple(x.key for x in open_ends), "vol": max(1, len(open_ends)) * vol_pick * set_factor(weights, st, s) * axis_weight}
        executed.append(rec)
        closes.append((rec["t"], rec["net"]))
        opened.append((rec["t"], st.id, lane_pick))
        if max_open > 0:
            heappush(active_ends, rec["t"])
        if gg is not None:
            ghist.setdefault(se.set_group(st.id, lane_pick, gside), []).append((rec["t"], rec["net"]))
        if cg:
            ghist.setdefault(se.config_key(st.id, lane_pick), []).append((rec["t"], rec["net"]))

    for h in hours:
        if done_through is not None and float(h) + 3600.0 <= done_through:
            continue
        resumed_inside = done_through is not None and done_through > float(h)      # the hour's opening record is already in `executed`
        if auto.apply(book, float(h)):
            cache.clear()                                # a verdict cached under the previous hour's floors is not this hour's
            axis_cache.clear()
        if hourly_valid or refresh_s:
            ranked, valid_n = rank_at(float(h) + bar_seconds, eligible_sets)
            ranked_t = float(h) + bar_seconds
        else:
            # hourly_valid off: the hour's diagnostic count of valid Sets is not taken; the entries rank only the packs and directions they need
            ranked, valid_n, ranked_t = {}, None, None
        if not resumed_inside:
            executed.append({"hour": h, "valid": valid_n, "total": len(book.by_idx)})
        ranked_packs: set | None = None
        ranked_side: Dict[int, Dict[Tuple[str, str, str], List[Any]]] = {}
        for tick in range(3600 // bar_seconds):
            t = int(h) + tick * bar_seconds
            entry_t = float(t + bar_seconds)
            if done_through is not None and entry_t <= done_through:
                continue
            if checkpoint and tick and tick * bar_seconds % 600 == 0:
                save_checkpoint(entry_t - bar_seconds)           # every 10 simulated minutes: a dense hour can take longer than a session stays up
            while active_ends and active_ends[0] <= entry_t:
                heappop(active_ends)
            if refresh_s and tick and tick % every == 0:
                ranked, _ = rank_at(entry_t, eligible_sets)
                ranked_t = entry_t
            slots = ((s, d) for s in names for d in (1, -1)) if grid_enabled else ((s, 0) for s in names)
            for s, desired in slots:
                if max_open > 0 and len(active_ends) >= max_open:
                    break
                slot = (s, desired) if desired else s
                i = idx_of[s].get(t)
                if i is None or i <= busy.get(slot, -1):
                    continue
                w, dirs, confs, _ = shadow[s]
                if i < w:
                    continue
                signals = sorted(((p, confs[p][i], dirs[p][i]) for p in book.packs
                                  if book.symbol_allows(p, s) and dirs[p][i] != 0 and (not desired or dirs[p][i] == desired)
                                  and confs[p][i] >= cfg["entry_conf"]), key=lambda x: -x[1])
                if not signals:
                    continue
                if exec_all:
                    for pack, _conf, d in signals:
                        for st in sets_by_pack.get(pack, ()):
                            if st.side not in (0, d) or i <= busy.get((s, desired, st.idx), -1) or not verdict(st, entry_t)[0]:
                                continue
                            if candidate_filter and not candidate_filter(st, s, d, entry_t, entry_t):
                                continue
                            if max_open > 0 and len(active_ends) >= max_open:
                                break
                            open_order(s, i, t, entry_t, st, pack, "pos", 1.0, (s, desired, st.idx), entry_t)
                    continue
                if not refresh_s and ranked_t != entry_t:
                    # The hour's diagnostic needs every Set. Exact entry ranking
                    # only needs packs that can actually enter at this clock.
                    ranked, ranked_t, ranked_packs, ranked_side = {}, entry_t, set(), {}
                # As live, try the next signal if the stronger pack has no
                # executable Set for THIS direction / lane / Axis / group.
                for pack, conf, d in signals:
                    if ranked_packs is not None:
                        # One ranking per direction: every reader below takes Sets of the signal's side or of both, and a stable sort of that subset keeps
                        # the full ranking's order. The entry audit tells "wrong side" from "no Set" and so needs the whole pack.
                        view = 0 if entry_audit is not None else d
                        ranked = ranked_side.setdefault(view, {})
                        if (pack, view) not in ranked_packs:
                            pack_ranks, _ = rank_at(entry_t, [x for x in sets_by_pack.get(pack, ()) if view == 0 or x.side in (0, d)])
                            ranked.update(pack_ranks)
                            ranked_packs.add((pack, view))
                    if entry_audit is not None:
                        stats = entry_audit.setdefault(str(int(h)), {}).setdefault(pack, {})
                        match = entry_match(ranked, pack, d, sequences[pack])
                        stats[match] = stats.get(match, 0) + 1
                    # SetBook.pick_any: the positive lane first, then Real Negative; per lane base and Exit Sets together, else trailing
                    pool, lane_pick = [], ""
                    vol_pick = 1.0
                    if axis_pick is not None:
                        # a per-candidate rule (Axis Sets): the engine's lane and kind order, the first Set the rule allows, with the volume it gives
                        chosen = None
                        for lane_, kinds in sequences[pack]:
                            cands = sorted([r for k_ in kinds for r in ranked.get((pack, k_, lane_), []) if r[1].side in (0, d)], key=lambda r: r[0], reverse=True)
                            for _key, st_c in cands:
                                if not group_ok(st_c, lane_, entry_t):
                                    continue
                                ok_a, vol_a = axis_pick(st_c, lane_, entry_t)
                                if ok_a:
                                    chosen, vol_pick = st_c, vol_a
                                    break
                            if chosen is not None:
                                pool, lane_pick = [chosen], lane_
                                break
                    if axis_coord is not None:
                        # the engine's Axis per Set (Pulse._scope_choice with an Axis enabled): the positive lane first, then Real Negative; per lane base and Exit
                        # Sets by rank, then trailing; the first Set whose own lane stream the Axis allows and whose open positions are under its continuation cap
                        chosen = None
                        for lane_, kinds in sequences[pack]:
                            cands = sorted([r for k_ in kinds for r in ranked.get((pack, k_, lane_), []) if r[1].side in (0, d)], key=lambda r: r[0], reverse=True)
                            for _key, st_c in cands:
                                if not group_ok(st_c, lane_, entry_t):
                                    continue
                                ok_a, pf_a, floor_a = axis_judge(book, tapes, axis_coord, st_c, entry_t, lane_, axis_cache)
                                cap = axis_coord.slot_cap(0, pf_a, min_pf=floor_a)
                                n_open = sum(1 for x_t, sid_, ln_ in opened if x_t > entry_t and sid_ == st_c.id and ln_ == lane_)
                                if ok_a and n_open < cap:
                                    chosen = st_c
                                    break
                            if chosen is not None:
                                pool, lane_pick = [chosen], lane_
                                break
                    for lane_, kinds_ in (() if (axis_coord is not None or axis_pick is not None) else sequences[pack]):
                        # a signal is only ever judged by a Set that may trade its direction (SetBook.pick_any(side=...)); the (lane, kinds) walk is the engine's
                        # SetBook.pick_sequence_for (trailPick / trailPickByPack: lanes outside, or kinds outside for first-any)
                        pool = [st for _, st in sorted([r for k_ in kinds_ for r in ranked.get((pack, k_, lane_), []) if r[1].side in (0, d)],
                                                       key=lambda r: r[0], reverse=True)]
                        if gg is not None or cg:
                            pool = [st_ for st_ in pool if group_ok(st_, lane_, entry_t)]
                        if candidate_filter:
                            pool = [st_ for st_ in pool if candidate_filter(st_, s, d, entry_t, ranked_t)]
                        if pool:
                            lane_pick = lane_
                            break
                    if set_axis:
                        n_, min_pf = set_axis
                        keep = []
                        for st in pool:
                            tx, te, pp = tapes.window(st.idx, entry_t, lb, n_)
                            g = sum(x - cf for x in pp if x - cf > 0)
                            l_ = -sum(x - cf for x in pp if x - cf < 0)
                            if len(pp) >= n_ and (g / l_ if l_ > 0 else 99.0) >= min_pf:
                                keep.append(st)
                        pool = keep
                    if not pool:
                        continue
                    if axis and not axis_allows(closes if axis_evidence is None else axis_evidence, entry_t, axis, cf):
                        continue
                    st = pick(pool, (s, t)) if pick else pool[0]
                    if axis_sizing is not None:
                        allowed, adjustment = axis_sizing(st, lane_pick, ranked_t)
                        if allowed:
                            vol_pick = adjustment
                    break
                else:
                    continue
                if entry_audit is not None:
                    stats["selected"] = stats.get("selected", 0) + 1
                open_order(s, i, t, entry_t, st, pack, lane_pick, vol_pick, slot, ranked_t)
        save_checkpoint(float(h) + 3600.0)
    return executed


def axis_allows(closes, now, axis, cf) -> bool:
    last_n, min_pf, pause_k = axis
    # Candidate paths are simulated in entry order. A later entry can close
    # first, so last-N and the loss streak must follow settlement time.
    done = [x for t, x in sorted(closes, key=lambda row: row[0]) if t <= now]
    if pause_k:
        k = 0
        for x in reversed(done):
            if x < 0:
                k += 1
            else:
                break
        if k >= pause_k:
            return False
    if last_n and len(done) >= last_n:
        w = done[-last_n:]
        g = sum(x for x in w if x > 0)
        l_ = -sum(x for x in w if x < 0)
        if (g / l_ if l_ > 0 else 99.0) + 1e-9 < min_pf:
            return False
    return True


def block_legs(bars, tr, block, cost_pct) -> List[float]:
    """Net results of the Block legs of one position: leg k at entry + k x spacing steps in its favour, filled on the
    first bar that reaches it strictly before the exit bar, leaving at the position's exit price."""
    spacing, max_stack = block
    cf = cost_as_frac(cost_pct)
    side = int(tr["dir"])
    e = float(tr["entry_px"])
    x = float(tr["exit_px"])
    out = []
    i0, i1 = int(tr["entry_i"]) + 1, int(tr["exit_i"])
    for k in range(1, max_stack + 1):
        lvl = e * (1 + side * k * spacing * cf)
        hit = None
        for j in range(i0, i1):
            if (side > 0 and bars[j][1] >= lvl) or (side < 0 and bars[j][2] <= lvl):
                hit = j
                break
        if hit is None:
            break
        out.append((x - lvl) / lvl * side - cf)
        i0 = hit
    return out


def summarize(rows: List[Dict[str, Any]], lo: float, hi: float, with_legs: bool) -> Dict[str, Any]:
    hours = [r for r in rows if "hour" in r and lo <= r["hour"] < hi]
    trades = [r for r in rows if "net" in r and lo <= r["t_in"] < hi]
    vals = []
    for r in trades:
        vals.append((r["t"], r["net"]))
        if with_legs:
            vals.extend((r["t"], v) for v in r["legs"])
    gp = sum(v for _, v in vals if v > 0)
    gl = -sum(v for _, v in vals if v < 0)
    eq = peak = mdd = 0.0
    for _, v in sorted(vals):
        eq += v
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    # hours positive: by the hour the position was opened in, like the window itself (orders opened in [lo, hi)); keyed by exit time it counted an extra hour
    # of positions that left after the window end and could not match the order count, the PF or the net of the same orders
    by_hour: Dict[int, float] = {}
    for r in trades:
        k = int(r["t_in"] // 3600)
        by_hour[k] = by_hour.get(k, 0.0) + r["net"] + (sum(r["legs"]) if with_legs else 0.0)
    pos_h = sum(1 for v in by_hour.values() if v > 0)
    vp = [100.0 * h["valid"] / h["total"] for h in hours]
    return {"pf": round(gp / gl, 3) if gl > 0 else None, "orders": len(trades), "legs": len(vals) - len(trades),
            "gp_pct": round(100 * gp, 6), "gl_pct": round(100 * gl, 6),          # the exact sums the PF divides: pooling several cells or windows adds these, never PFs
            "net_pct": round(100 * (gp - gl), 2), "net_per_order_pct": round(100 * (gp - gl) / len(trades), 4) if trades else 0.0, "max_dd_pct": round(100 * mdd, 2),
            "hours_positive": f"{pos_h}/{len(by_hour)}", "validated_pct": round(sum(vp) / len(vp), 2) if vp else 0.0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--symbols", type=int, default=20)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--cache", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--sealed", action="store_true", help="also print the sealed window (finalists only)")
    a = ap.parse_args()
    t0 = time.time()
    names, bars, times = load_bars(a.data, a.symbols)
    if a.cache and os.path.exists(a.cache):
        shadow = pickle.load(open(a.cache, "rb"))
    else:
        shadow = build(names, bars, times, a.jobs)
        if a.cache:
            pickle.dump(shadow, open(a.cache, "wb"))
    book = make_book()
    tapes = Tapes(book, names, times, shadow)
    hours = report_grid(book,names,times)
    split = hours[len(hours) * 2 // 3]
    n_chk, bad = self_check(book, tapes, hours)
    print(f"symbols={len(names)} hours={len(hours)} dev<{time.strftime('%m-%d %H:%M', time.gmtime(split))}<=sealed "
          f"self-check {n_chk - bad}/{n_chk} match the engine's gate  build {time.time() - t0:.0f}s", flush=True)
    if bad:
        print("the direct gate differs from SetBook._score_one / gate_reason: numbers below are not the engine's")
        return 1
    variants = [("base", {}), ]
    for last_n in (4, 8, 16):
        for mpf in (1.0, 1.2, 1.5):
            variants.append((f"axis last{last_n}>={mpf} pause5", {"axis": (last_n, mpf, 5)}))
    variants.append(("axis current last4>=1.2 pause8", {"axis": (4, 1.2, 8)}))
    for n_, mpf in ((5, 1.2), (10, 1.2), (10, 1.5), (20, 1.5)):
        variants.append((f"set-axis last{n_}>={mpf}", {"set_axis": (n_, mpf)}))
    results = {}
    for name, kw in variants:
        rows = execute(book, names, bars, times, shadow, tapes, hours, **kw)
        dev = summarize(rows, hours[0], split, False)
        results[name] = {"dev": dev, "rows": rows}
        print(f"{name:34s} dev  PF {dev['pf']}  orders {dev['orders']}  net {dev['net_pct']}%  maxDD {dev['max_dd_pct']}%  "
              f"hours+ {dev['hours_positive']}  validated {dev['validated_pct']}%", flush=True)
    for spacing in (1, 2, 3):
        rows = execute(book, names, bars, times, shadow, tapes, hours, block=(spacing, 8))
        dev = summarize(rows, hours[0], split, True)
        name = f"base + block 8 legs every {spacing} step(s)"
        results[name] = {"dev": dev, "rows": rows}
        print(f"{name:34s} dev  PF {dev['pf']}  orders {dev['orders']}+{dev['legs']} legs  net {dev['net_pct']}%  "
              f"maxDD {dev['max_dd_pct']}%  hours+ {dev['hours_positive']}", flush=True)
    if a.sealed:
        for name in a.sealed_names if hasattr(a, "sealed_names") else results:
            r = results[name]
            sealed = summarize(r["rows"], split, hours[-1] + 3600, "block" in name)
            r["sealed"] = sealed
            print(f"{name:34s} SEALED PF {sealed['pf']}  orders {sealed['orders']}  net {sealed['net_pct']}%  "
                  f"maxDD {sealed['max_dd_pct']}%  hours+ {sealed['hours_positive']}  validated {sealed['validated_pct']}%")
    if a.out:
        json.dump({k: {kk: vv for kk, vv in v.items() if kk != "rows"} for k, v in results.items()}, open(a.out, "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
