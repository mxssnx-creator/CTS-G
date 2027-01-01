"""Live side of the lane book: fetch the coins' candles once a minute, run
lane_book.entries (the same code as the replay) off the main thread and hand
back the entries that are due now."""
from __future__ import annotations

import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
import multiprocessing as mp
import os
from dataclasses import replace
from itertools import zip_longest
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

import core_engine as ce
from block_matrix import BlockMatrix, supported
import lane_book
import screen_book
import signed_lanes
import real_core
from relate_matrix import RelateMatrix
import strategy_core as sc

KLINES = "/openApi/swap/v3/quote/klines"
MINUTE = 60_000
X01_FRESH_MS = 30_000
FRESH_MS = 2 * MINUTE  # an entry older than this is not chased
PREFIX = "lane|"


def trailing_pf(ordered, end, n=25):
    """Use at least n closes, including the entire oldest settlement event."""
    if n <= 0 or end < n:
        return 0.
    first = end - n
    while first and ordered[first - 1][0] == ordered[first][0]:
        first -= 1
    nets = [row[4] for row in ordered[first:end]]
    return math.fsum(v for v in nets if v > 0) / max(1e-10, -math.fsum(v for v in nets if v < 0))


def closed_pf(tape, at, n=25, *, since=None):
    """One screened configuration across symbols, up to the entry time."""
    ordered = sorted((row for row in tape if row[0] <= at and (since is None or row[0] > since)),
                     key=lambda row: row[0])
    return trailing_pf(ordered, len(ordered), n)


def entry_floor(book, default):
    """A Set may tighten, never relax, the shared entry requirement."""
    return max(default, book.get("entryMinPf", default))


def entry_order(settings, t, negative_pf, book, symbol, row):
    """One ordering for live and replay. Short targets and earlier expiries
    have priority at the same instant, then closed PF and Top book order.
    """
    quick = (row["step"] + row["hold"]/60 if settings.get("enabled")
             and settings.get("preferShort") and not settings.get("preferPf") else 0)
    return t, quick, negative_pf, book, symbol


def rank_exits(ordered, books):
    """Sort competing exits within their existing slots, preserving all other signals."""
    if not any(b.get("rankExits") for b in books):
        return ordered
    groups = {}
    for j, (t, _, i, sym, row) in enumerate(ordered):
        book = books[i]
        if book.get("rankExits"):
            key = t, sym, book["screen"], book["lane"], "realSamples" in row
            groups.setdefault(key, []).append(j)
    for indices in groups.values():
        if len(indices) > 1:
            ranked = sorted((ordered[j] for j in indices), key=lambda item: item[1])
            for j, item in zip(indices, ranked):
                ordered[j] = item
    return ordered


def prior_hour(closes, at):
    """Sum unweighted net price returns in the last complete UTC hour."""
    boundary = at // 3600000 * 3600000
    net = sum(c[4] for c in closes if boundary - 3600000 < c[0] <= boundary and c[1].startswith(PREFIX))
    return "weak" if net < -.001 else "strong" if net > .001 else "neutral"


def _screen_batch(args):
    """Compute independent per-coin configurations without any exchange client."""
    bars, cost, jobs, since, offset, reference = args
    result = {}
    groups = {}
    for i, book in jobs:
        groups.setdefault(book["lane"], []).append((i, book))
    lanes = list(groups.values())
    # Stagger the timeframes across workers while retaining local indicator reuse.
    offset %= len(lanes)
    for group in lanes[offset:] + lanes[:offset]:
        cache = {"reference": reference}
        for i, book in group:
            tape = []
            rows = lane_book.entries(bars, cost, book, tape, cache, since=since)
            result[i] = rows, tape
    return result


class LaneRunner:
    def __init__(self, market: Any, log: Any) -> None:
        self.market, self.log = market, log
        self.enabled = False
        self.selected = False
        self.books: List[Dict[str, Any]] = list(lane_book.BOOKS)
        self.flags = {"axis": True, "block": False, "relate": False}
        self.symbols: List[str] = []
        self.extra: set = set()  # coins with open lane lots, listed or not
        self.days = 4.0
        self.guard_n, self.guard_pf = 30, 1.0
        self.side_guard_n = 0
        self.side_guard_ms = 3600000
        self.guard_by_side = False
        self.guard_since = 0
        self.axis_volume = 1.0  # order size of a Set whose latest closes are strong
        self.max_stack = 0  # lots per coin and side, over all Sets; 0 = unlimited
        self.cost = lane_book.COST
        self.cfg = ce.CoreConfig()
        self.nets: Dict[Tuple[str, str], List[float]] = {}  # Axis: closes of a due entry's Set
        self.mult: Dict[Tuple[str, str], Tuple[float, int]] = {}  # Block/Relate: volume and Block level
        self.related: Dict[Tuple[str, str], List[float]] = {}  # Relate: closes of a due entry's Set
        self.bars: Dict[str, sc.Bars] = {}
        self._thread: Optional[threading.Thread] = None
        self._due: List[ce.Candidate] = []
        self._ready = False
        self.entry_opens = {}
        self.hour_floors = {}
        self.scores = {}
        self.stages = {}
        self.components = {}
        self.paths = {}
        self.warmed = set()
        self._minute = 0
        self._seen: Dict[Tuple[str, str], int] = {}
        self.last_progress = time.monotonic()
        self.stats: Dict[str, Any] = {"coins": 0, "due": 0, "tookS": 0.0, "error": "", "paused": False}
        self._pool = None
        self.workers = 1
        self._io = ThreadPoolExecutor(max_workers=10, thread_name_prefix="lane-io")

    def load(self, overlay: Dict[str, Any], cost: float) -> None:
        self.warmed.clear()
        self.entry_opens.clear()
        cfg = overlay.get("laneBook") or {}
        self.enabled = bool(cfg.get("enabled"))
        # three independent rules on every book, alone or together
        self.flags = {k: bool(cfg.get(k, k == "axis")) for k in ("axis", "block", "relate")}
        on = cfg.get("relate")  # true, or the lanes it works on
        self.books = [{**b, **self.flags, **({"relate": b["lane"] in on} if isinstance(on, list) else {})}
                      for b in
                      (list(lane_book.BOOKS) if cfg.get("base", True) else [])
                      + (list(lane_book.MICRO_LOW) if cfg.get("micro") else [])
                      + (list(lane_book.SIGNAL_BOOKS) if cfg.get("signals") else [])
                      + ([lane_book.LIVE_LOW] if cfg.get("low") else [])]
        self.selected = cfg.get("profile") == "x01_screen"
        self.stages = cfg.get("signedLanes", {}) if self.selected else {}
        self.paths.clear()
        self._seen.clear()
        self._due = []
        self._ready = False
        available = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
        workers = max(1, min(int(cfg.get("computeWorkers", 1)), 8, max(1, available - 1)))
        if self._pool and workers != self.workers:
            self._pool.shutdown(wait=True, cancel_futures=True)
            self._pool = None
        self.workers = workers
        if self.selected:
            self.books += screen_book.selected(cost, self.flags)
            if self.stages.get('enabled'):
                signed_lanes.validate(self.stages, self.books, self.cfg.max_ddt_h)
        elif cfg.get("screen"):  # screened configs: tested without Axis, Block and Relate
            self.books += screen_book.books(cost)
        if cfg.get("kept"):  # the Sets of the former lanes that held on executed trades
            self.books += screen_book.kept_books()
        self.symbols = list(dict.fromkeys(str(s) for s in cfg.get("symbols") or []))
        self.days = max(1.0, min(10.0, float(cfg.get("days") or 4)))
        if self.stages.get("coreSource", "raw") not in ("raw", "real"):
            raise ValueError("Invalid Core PF source")
        if self.stages.get("coreSource") == "real":
            if self.days != 3 or not self.stages.get("enabled"):
                raise ValueError("Real Core PF needs three days and signed lanes")
            real_core.validate(self.stages, self.books)
        self.side_guard_n = int(cfg.get("sideGuardN", 0))
        self.side_guard_ms = int(cfg.get("sideGuardMinutes", 60)) * MINUTE
        if not 0 <= self.side_guard_n <= 200 or not MINUTE <= self.side_guard_ms <= 86400000:
            raise ValueError("Invalid directional guard history")
        self.guard_by_side = bool(cfg.get("guardBySide", False))
        self.guard_n = int(cfg.get("guardN", 30))
        self.entry_pf = max(1.0, float(cfg.get("entryPf", 1.1)))
        self.hour_floors = {k: max(self.entry_pf, float(v)) for k, v in (cfg.get("hourFloors") or {}).items()}
        self.guard_pf = float(cfg.get("guardPf", 1.0))
        # the guard counts only live closes after this time (ms), 0 = all of the last 24 h
        self.guard_since = int(cfg.get("guardSince") or 0)
        self.max_stack = max(0, int(cfg.get("maxStack", 0)))  # 0 = unlimited
        # screened entries only against the market: skipped when more than this share of coins already moved their way
        self.breadth_max = max(0.0, float(cfg.get("breadthMax", 0) or 0))
        self.axis_volume = max(1.0, min(3.0, float(cfg.get("axisVolume") or 1.0)))
        self.cost = cost

    def _fetch(self, symbol: str) -> None:
        now = int(time.time() * 1000)
        want = int(self.days * 1440)
        have = self.bars.get(symbol)
        start = int(have.t[-1]) if have is not None and len(have) else now - want * MINUTE
        rows: Dict[int, Tuple[float, ...]] = {}
        end = now
        try:
            while end > start:
                got = self.market(KLINES, {"symbol": symbol, "interval": "1m", "endTime": end,
                                           "limit": max(3, min(1440, int((end - start) // MINUTE) + 2))}).get("data") or []
                if not got:
                    break
                for d in got:
                    t = int(d["time"])
                    if self.selected and t == now // MINUTE * MINUTE:
                        # Execution reference only. Never feed an unfinished bar to signals.
                        self.entry_opens[symbol] = (t, float(d["open"]))
                    if t + MINUTE <= now:  # never the forming minute
                        rows[t] = (t, *(float(d[k]) for k in ("open", "high", "low", "close", "volume")))
                oldest = min(int(d["time"]) for d in got)
                if oldest >= end:
                    break
                end = oldest - 1
        except Exception as exc:  # one coin failing only skips that coin
            self.stats["error"] = f"{symbol}: {str(exc)[:80]}"
        if not rows:
            return
        a = [rows[k] for k in sorted(rows)]
        updated = (sc.Bars(*(np.array(c) for c in zip(*a[-want:])))
                   if have is None or not len(have) else have.append(a, want))
        if self.selected and (len(updated) < want or not np.all(np.diff(updated.t) == MINUTE)):
            # Discard partial snapshots so the next cycle requests a full backfill.
            self.bars.pop(symbol, None)
            self.stats["error"] = f"{symbol}: incomplete minute history"
            return
        self.bars[symbol] = updated

    def close(self):
        if self._thread and self._thread.is_alive():
            self._thread.join()
        if self._pool:
            self._pool.shutdown(wait=True, cancel_futures=True)
            self._pool = None
        self._io.shutdown(wait=True, cancel_futures=True)

    def _jobs(self, now, fresh, auto):
        evaluated = []
        for i in sorted(range(len(self.books)), key=lambda i: self.books[i]["lane"]):
            book = self.books[i]
            # Screened signals occur only at UTC timeframe closes. Warm
            # every cache once, then evaluate every book with a fresh close.
            if (self.selected and i in self.warmed and book.get("screen")
                    and book["screen"][0] != "own" and now % (book["lane"] * MINUTE) > fresh):
                continue
            evaluated.append(i)
        if evaluated and auto and self.cfg.block_overall:
            # A non-due timeframe can still have newly closed trades.
            evaluated = sorted(set(evaluated).union(i for i,b in enumerate(self.books) if b.get("block")),
                               key=lambda i: self.books[i]["lane"])
        if evaluated and self.cfg.relate_overall:
            evaluated = sorted(set(evaluated).union(i for i,b in enumerate(self.books) if b.get("relate")),
                               key=lambda i: self.books[i]["lane"])
        jobs = [(i, self.books[i]) for i in evaluated]
        return jobs

    def _can_split(self, jobs):
        return (self.selected and self.workers > 1 and len(self.symbols) >= self.workers
                and bool(jobs) and all(b.get("per_coin") and b.get("screen")
                                       and b["screen"][0] != "own" for _, b in jobs))

    def _submit_batch(self, names, jobs, since, index, bars):
        if self._pool is None:
            self._pool = ProcessPoolExecutor(max_workers=self.workers, mp_context=mp.get_context("spawn"))
        reference = bars.get("BTC-USDT") if any(b["screen"][0] == "trend" for _, b in jobs) else None
        args = ({s: bars[s] for s in names}, self.cost, jobs, since, index, reference)
        return self._pool.submit(_screen_batch, args)

    def _fetch_batches(self, jobs, stamp, real):
        """Overlap per-coin screening with reads. Nothing can qualify
        before the final coverage check and the complete tape merge.
        """
        names = list(self.symbols)
        if "BTC-USDT" in names:
            names.remove("BTC-USDT")
            names.insert(0, "BTC-USDT")
        fetch = {s: self._io.submit(self._fetch, s) for s in names + sorted(self.extra.difference(names))}
        futures = []
        size = min(32, (len(names) + self.workers - 1) // self.workers)
        try:
            for index, j in enumerate(range(0, len(names), size)):
                chunk = names[j:j+size]
                for sym in chunk:
                    fetch[sym].result()
                if any(s not in self.bars or int(self.bars[s].t[-1]) != stamp - MINUTE for s in chunk):
                    # Retry any stale coins in the ordinary full-coverage path.
                    for future in futures:
                        future.cancel()
                    return []
                futures.append(self._submit_batch(chunk, jobs, 0 if real else stamp, index, self.bars))
            return futures
        finally:
            # Even a failed batch must not leave a writer in the next cycle.
            wait(fetch.values())
            for f in fetch.values():
                f.result()

    def _parallel(self, live, jobs, since, batches=None):
        # Merge contiguous partitions in input order. Block, Relate and PF must
        # see the entire cross-symbol tape, never a partial worker result.
        names = list(live)
        size = min(32, (len(names) + self.workers - 1) // self.workers)
        combined = {i: ([], []) for i, _ in jobs}
        try:
            if not batches:
                batches = [self._submit_batch(names[j:j+size], jobs, since, j//size, live)
                           for j in range(0, len(names), size)]
            for future in batches:
                batch = future.result()
                for i, (rows, tape) in batch.items():
                    combined[i][0].extend(rows)
                    combined[i][1].extend(tape)
        except BrokenProcessPool:
            self._discard_pool()
            raise
        for rows, _ in combined.values():
            rows.sort(key=lambda r: (r["t"], r["symbol"], r["set"]))
        return combined

    def _discard_pool(self):
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None

    def _work(self) -> None:
        t0 = time.time()
        try:
            self.stats["error"] = ""
            self.stats.update(realApproved=0, coreRejected=0, coreQualified=0)
            self.components.clear()
            self.stats.update(relateEvaluations=0, relatePasses=0, relateRecovery=0, relateRefits=0)
            self.paths = {}
            self.scores, self.nets, self.mult, self.related = {}, {}, {}, {}
            self.stats.update(evaluated=0, computeWorkers=0, due=0, stageByStep={}, slotChecksRejected={}, slotCandidates=0)
            self.stats.update(stageAdmissions=[0]*4, rawSignals=0, validSignals=0, endPaths=0,
                              pathTypes={}, stageSets=0)
            if self.cfg.block_auto:
                self.stats.update(blockHeld=0, blockEvaluations=0, blockPasses=0, blockRecovery=0, blockCounts=[])
            listed = set(self.symbols)
            auto = self.cfg.block_auto and self.cfg.block_enabled and any(b.get("block") for b in self.books)
            real = self.stages.get("coreSource") == "real"
            fresh = X01_FRESH_MS if self.stages.get('enabled') else FRESH_MS
            start = int(t0 * 1000)
            stamp = start // MINUTE * MINUTE
            planned = self._jobs(start, fresh, auto)
            batches = []
            self.stats.update(overlappedBatches=0, signalDelayMs=None)
            if (self.stages.get("enabled") and len(listed) >= 32 and self._can_split(planned)
                    and start - stamp <= fresh):
                batches = self._fetch_batches(planned, stamp, real)
            else:
                list(self._io.map(self._fetch, list(listed | self.extra)))
            now = int(time.time() * 1000)
            if self.selected:
                # A cached symbol from the prior cycle cannot contribute to
                # a current pooled evaluation. Retry only lagging histories.
                expected = now // MINUTE * MINUTE - MINUTE
                stale = [s for s in listed if s not in self.bars or
                         int(self.bars[s].t[-1]) != expected]
                if stale and now % MINUTE < 25000 and len(stale) <= self.workers * 4:
                    list(self._io.map(self._fetch, stale))
                    now = int(time.time() * 1000)
                expected = now // MINUTE * MINUTE - MINUTE
            fetch_s = round(time.time()-t0, 3)
            live = {s: b for s, b in self.bars.items()
                    if s in listed and len(b) > 600 and
                    (int(b.t[-1]) == expected if self.selected else now - int(b.t[-1]) <= 3 * MINUTE)}
            if self.selected and len(live) != len(listed):
                self.last_progress = time.monotonic()
                self.stats.update(coins=len(live), due=0, evaluated=0, computeWorkers=0, tookS=round(time.time()-t0, 1))
                self._due = []
                self._ready = True
                return
            due = []
            per_book: List[list] = [[] for _ in self.books]
            blocks: List[Any] = [None] * len(self.books)
            tapes = [[] for _ in self.books]
            cache: dict = {}
            last_lane = None
            # Signed x01 quote checks expire at 30s. Do not warm a second
            # copy of the same signal one minute later or publish it late.
            jobs = self._jobs(now, fresh, auto)
            evaluated = [i for i, _ in jobs]
            parallel = self._can_split(jobs)
            if batches and (stamp != now // MINUTE * MINUTE or planned != jobs or now - stamp > fresh):
                for f in batches:
                    f.cancel()
                batches = []
            self.stats["overlappedBatches"] = len(batches)
            since = now - fresh
            self.stats["coreSource"] = "real" if real else "raw"
            collect_since = 0 if real else since
            results = self._parallel(live, jobs, collect_since, batches) if parallel else {}
            stage_jobs = {}
            for i, book in jobs:
                if parallel:
                    per_book[i], tape = results.pop(i)
                else:
                    if book["lane"] != last_lane:
                        cache.clear()
                        last_lane = book["lane"]
                    tape = [] if self.selected or book.get("block") or book.get("relate") else None
                    per_book[i] = lane_book.entries(live, self.cost, book, tape, cache, since=collect_since)
                if real:
                    full = per_book[i]
                    per_book[i] = [r for r in full if r["exit"] is None and r["t"] >= since]
                    stage_jobs[i] = self._io.submit(real_core.route, full, tape, book, self.stages,
                                                    self.cfg, live, since, entry_floor(book, self.entry_pf))
                elif self.selected:
                    scores = {t: closed_pf(tape or [], t, since=t-self.days*86400000) for t in {row["t"] for row in per_book[i]}}
                    for row in per_book[i]:
                        row.update(pf=scores[row["t"]], book=i)
                    if self.stages.get('enabled'):
                        # Native calls release the GIL. Dispatch only complete,
                        # merged tapes and reduce in configuration order.
                        rows = [r for r in per_book[i] if r['exit'] is None]
                        per_book[i] = rows
                        if rows:
                            stage_jobs[i] = self._io.submit(
                                signed_lanes.apply, rows, tape, book, self.stages,
                                self.cfg.max_ddt_h, self.days, live)
                tapes[i] = tape or []
            if self.stages.get('enabled'):
                self.stats["stageSets"] = len(jobs)
                for i, book in jobs:
                    step = f'{book["steps"][0]:g}'
                    bucket = self.stats["stageByStep"].setdefault(step, dict(sets=0, raw=0, valid=0))
                    bucket["sets"] += 1
                    if i not in stage_jobs:
                        continue
                    rows = per_book[i]
                    if real:
                        per_book[i], tapes[i] = stage_jobs[i].result()
                        for row in per_book[i]:
                            row["book"] = i
                    else:
                        per_book[i] = stage_jobs[i].result()
                    if real:
                        evaluated_real = sum(bool(r.get("realApproved")) for r in rows)
                        entered_exec = sum(r["stageCounts"][2] > 0 for r in rows)
                        self.stats["realApproved"] += evaluated_real
                        self.stats["coreQualified"] += entered_exec
                        self.stats["coreRejected"] += evaluated_real - entered_exec
                    else:
                        qualified = sum(r["pf"] >= entry_floor(book, self.entry_pf) for r in per_book[i])
                        self.stats["coreQualified"] += qualified
                        self.stats["coreRejected"] += len(per_book[i]) - qualified
                    self.stats["rawSignals"] += len(rows)
                    self.stats["validSignals"] += len(per_book[i])
                    bucket["raw"] += len(rows)
                    bucket["valid"] += len(per_book[i])
                    for r in rows:
                        for j, count in enumerate(r["stageCounts"]):
                            self.stats["stageAdmissions"][j] += count
                    for r in per_book[i]:
                        self.paths[r['symbol'], PREFIX+r['set'], r['t']] = r['paths']
                        for path, mask in r['paths']:
                            kind = signed_lanes.RULES[path][3]
                            counter = self.stats["pathTypes"]
                            counter[kind] = counter.get(kind, 0) + mask.bit_count()
                            self.stats["endPaths"] += mask.bit_count()
            matrix, relations = self.matrices(tapes) if any(per_book) else (None, None)
            for i, book in jobs:
                # A late entry cannot learn from interim closes. Reuse a single
                # judgment per signal time across all symbols in the book.
                blocks[i] = {t: self._judge(book, tapes[i], t, matrix, relations)
                             for t in {r["t"] for r in per_book[i] if r["net"] is None}}
            cache.clear()
            up = lane_book.breadth_up(live)
            crowded = 0
            # the lanes take turns, so a short margin never leaves one of them out
            ordered = [x for turn in zip_longest(*per_book) for x in turn if x is not None]
            if self.selected:
                candidates = [(row["t"], -row["pf"], i, row["symbol"], row)
                              for i, rows in enumerate(per_book) for row in rows
                              if row["pf"] >= entry_floor(self.books[i], self.entry_pf)]
                candidates.sort(key=lambda item: entry_order(self.stages, *item))
                ordered = [item[-1] for item in rank_exits(candidates, self.books)]
            for r in ordered:
                key = (r["symbol"], r["set"])
                if r["net"] is not None or not 0 <= now - r["t"] <= fresh or self._seen.get(key, -1) >= r["t"]:
                    continue
                self._seen[key] = r["t"]
                if r["set"].startswith("x:") and lane_book.crowded(up, r["side"], self.breadth_max):
                    crowded += 1
                    continue
                if (self.selected and self.books[r["book"]].get("block")
                        and not supported(self.cfg, r["step"], r.get("nets", ()), r["pf"])):
                    self.stats["blockHeld"] = self.stats.get("blockHeld", 0) + 1
                    continue
                due.append(candidate(r, self.cost))
                if self.selected:
                    self.scores[(r["symbol"], due[-1].set.id, r["t"])] = (
                        r["pf"], self.books[r["book"]].get("hours"))
                if "nets" in r:
                    self.related[(r["symbol"], due[-1].set.id)] = r["nets"]
                if self.flags["axis"] and "nets" in r:
                    self.nets[(r["symbol"], due[-1].set.id)] = r["nets"]
            self._block(due, per_book, blocks, now)
            if relations is not None:
                self.stats.update(relateEvaluations=relations.stats["evaluations"],
                                  relatePasses=sum(relations.passed.values()), relateRefits=relations.stats["refits"],
                                  relateRecovery=sum(n for (_,_,m),n in relations.passed.items() if m=="recovery"))
            if matrix is not None:
                self.stats.update(blockEvaluations=matrix.stats["evaluations"],
                                  blockPasses=sum(matrix.passed.values()),
                                  blockRecovery=sum(n for (_,_,m),n in matrix.passed.items() if m=="recovery"),
                                  blockCounts=sorted({k[1] for k in matrix.passed}))
            if self.selected:
                weights = {(r["symbol"], PREFIX + r["set"]): book.get("weight", 1.0)
                           for book, rows in zip(self.books, per_book) for r in rows}
                for c in due:
                    key = c.symbol, c.set.id
                    mult, level = self.mult.get(key, (1.0, 0))
                    self.mult[key] = (min(self.cfg.block_max_mult, mult * weights[key]), level)
            for c in ([] if self.selected else due):  # Top: a larger order on the performing screened Sets
                if screen_book.is_top(c.set.id[len(PREFIX):]):
                    key = (c.symbol, c.set.id)
                    mult, level = self.mult.get(key, (1.0, 0))
                    self.mult[key] = (min(self.cfg.block_max_mult, mult * screen_book.TOP_MULT), level)
            if due:
                self.stats["signalDelayMs"] = int(time.time() * 1000) - min(c.bar_ms for c in due)
            self._due = due
            self.last_progress = time.monotonic()
            self.warmed.update(evaluated)
            self.stats.update(computeWorkers=self.workers if parallel else int(bool(jobs)), evaluated=len(evaluated), warmed=len(self.warmed), fetchS=fetch_s,
                              books=len(self.books), coins=len(live), due=len(due), up=round(up, 2), crowded=crowded, tookS=round(time.time() - t0, 1))
            self._ready = True
        except Exception as exc:
            if isinstance(exc, BrokenProcessPool):
                self._discard_pool()
            self._due = []
            self._ready = False
            self.stats.update(coins=0, due=0)
            self.paths.clear()
            self.stats["error"] = str(exc)[:160]
            self.log(f"LANE error: {self.stats['error']}")

    def matrices(self, tapes):
        """One shared history only when both strategies use the same pool."""
        cfg = self.cfg
        block = [i for i,b in enumerate(self.books) if b.get("block")]
        relate = [i for i,b in enumerate(self.books) if b.get("relate")]
        matrix = (BlockMatrix(cfg, [tapes[i] for i in block], self.days)
                  if cfg.block_auto and cfg.block_enabled and block else None)
        relations = None
        if cfg.relate_overall and relate:
            history = matrix if matrix is not None and cfg.block_overall and block == relate else (
                BlockMatrix(replace(cfg, block_overall=True), [tapes[i] for i in relate], self.days))
            relations = RelateMatrix(history)
        return matrix, relations

    def _judge(self, book: Dict[str, Any], tape: Optional[list], now: int, matrix=None, relations=None) -> Optional[tuple]:
        """(Block, Relate record) of a book's closed results."""
        if not tape and matrix is None and relations is None:
            return None
        needs_past = ((book.get("block") and self.cfg.block_enabled and matrix is None)
                      or (book.get("relate") and relations is None))
        past = [t for t in (tape or ()) if now - self.days*86400000 < t[0] <= now] if needs_past else []
        block = None
        if book.get("block") and self.cfg.block_enabled:
            block = matrix if matrix is not None else ce.BlockOverall(self.cfg, [], past)
        return block, (relations if relations is not None else lane_book.relate_record(past)) if book.get("relate") else []

    def _block(self, due: List[ce.Candidate], per_book: List[list], blocks: List[Any], now: int) -> None:
        """Block and Relate volume of the due entries, from their own book's
        closed results. Each works alone; together they multiply, up to the
        Block ceiling."""
        for book, rows, judged in zip(self.books, per_book, blocks):
            if not judged:
                continue
            names = {r["set"] for r in rows}
            mine = [c for c in due if c.set.id[len(PREFIX):] in names]
            if not mine:
                continue
            for c in mine:
                decision = judged.get(c.bar_ms) if isinstance(judged, dict) else judged
                if not decision:
                    continue
                block, record = decision
                key = (c.symbol, c.set.id)
                mult, level = 1., 0
                if block:
                    item = replace(c.set, id=c.set.id[len(PREFIX):])
                    if isinstance(block, BlockMatrix):
                        mult, level = block.multiplier(item, c.symbol, c.dir, c.bar_ms)
                    else:
                        mult, level = block.multiplier(item, c.symbol, c.dir)
                relation, tags = 1., ()
                if book.get("relate"):
                    if isinstance(record, RelateMatrix):
                        relation, tags = record.multiplier(c.set.id[len(PREFIX):], c.symbol, c.dir, c.bar_ms)
                    else:
                        relation = lane_book.relate_mult(record, self.related.get(key, []))
                self.components[key] = dict(block=mult, relate=relation, axis=1., relations=tags)
                self.mult[key] = (min(mult*relation, self.cfg.block_max_mult), level)
        # Axis volume on top, under the same ceiling
        if self.axis_volume > 1.0:
            for key, nets in self.nets.items():
                stress = getattr(self.cfg, "strategy_edge_stress_bps", 0.)/10000
                axis = lane_book.axis_multiplier([v-stress for v in nets] if stress else nets, self.axis_volume, self.cfg.axis_windows)
                if axis > 1:
                    mult, level = self.mult.get(key, (1.0, 0))
                    self.components.setdefault(key, dict(block=1., relate=1., relations=()))["axis"] = axis
                    self.mult[key] = (min(mult * axis, self.cfg.block_max_mult), level)

    def eligible_hour(self, candidate, closes):
        score, hours = self.scores.get((candidate.symbol, candidate.set.id, candidate.bar_ms), (0., None))
        state = prior_hour(closes, candidate.bar_ms)
        return (hours is None or state in hours) and score >= self.hour_floors.get(state, self.entry_pf)

    def tick(self, now_ms: int) -> Optional[List[ce.Candidate]]:
        """None until a minute's work is finished; then its due entries, once."""
        if not self.enabled or not self.symbols:
            return None
        if self._thread is not None and self._thread.is_alive():
            return None
        if self._ready:
            self._ready = False
            age = X01_FRESH_MS if self.stages.get('enabled') else FRESH_MS
            return [c for c in self._due if 0 <= now_ms - c.bar_ms <= age]
        self.start_minute(now_ms)
        return None

    def start_minute(self, now_ms: int) -> None:
        """Overlap candle reads with account checks, without consuming signals."""
        if not self.enabled or not self.symbols or self._ready or (self._thread and self._thread.is_alive()):
            return
        minute = now_ms // MINUTE
        if minute != self._minute and now_ms % MINUTE >= 1500:
            self._minute = minute
            self._thread = threading.Thread(target=self._work, daemon=True)
            self._thread.start()
        return None

    def guard_key(self, sid, direction):
        group = sid if self.selected else group_of(sid)
        if not self.guard_by_side:
            return group
        return group + ("|LONG" if direction > 0 else "|SHORT")

    def guarded(self, sid, direction, paused):
        side = "LONG" if direction > 0 else "SHORT"
        return side in paused or self.guard_key(sid, direction) in paused

    def paused(self, closes, now_ms):
        """Keep the original Set or family key and separate the execution side."""
        if self.guard_n <= 0 and not self.side_guard_n:
            return set()
        groups = {}
        cutoff = max(now_ms - 86_400_000, self.guard_since)
        for t, sid, symbol, direction, net in closes:
            if sid.startswith(PREFIX) and cutoff < t <= now_ms:
                key = self.guard_key(sid, direction)
                if self.guard_n > 0:
                    groups.setdefault(key, []).append((t, net))
                if self.side_guard_n and t > now_ms - self.side_guard_ms:
                    side = "LONG" if direction > 0 else "SHORT"
                    groups.setdefault(side, []).append((t, net))
        paused = set()
        for key, rows in groups.items():
            n = self.side_guard_n if key in ("LONG", "SHORT") else self.guard_n
            if len(rows) < n:
                continue
            rows.sort(key=lambda row: row[0])
            first = rows[-n][0]
            nets = [v for t, v in rows if t >= first]
            if sum(max(v, 0) for v in nets) < self.guard_pf * sum(max(-v, 0) for v in nets):
                paused.add(key)
        return paused


def group_of(set_id: str) -> str:
    """Micro (TP steps 1 to 3) is judged on its own, apart from the other lanes."""
    if set_id.startswith(PREFIX + "x:"):
        return "top" if screen_book.is_top(set_id[len(PREFIX):]) else "screen"
    return "micro" if any(f"|s{n}|" in set_id for n in (1, 2, 3)) else "lane"


def candidate(r: Dict[str, Any], cost: float) -> ce.Candidate:
    stream = r["set"].split("|")[0]
    ind, mode = stream.split("@")[0], stream.rsplit(":", 1)[-1]
    lane = r.get("lane", lane_book.LANE)
    spec = sc.ExitSpec(r["step"], r.get("ratio", lane_book.RATIO), r.get("trail", lane_book.TRAIL),
                       r.get("hold") or sc.hold_minutes(lane, r["step"]),
                       r.get("pauseLost", 0), r.get("pauseWon", 0), r.get("stopBps", 0))
    tp, sl, arm, give = spec.fracs(cost)
    vs = ce.ValidSet(id=PREFIX + r["set"], ind=ind, lane=lane, mode=mode, spec=spec.id, step=r["step"], tp=tp,
                     sl=sl, arm=arm, give=give, hold_min=spec.hold_min, score=float(r["step"]), n=0, pf_long=0.0,
                     avg_long=0.0, side=r["side"], pause_lost=spec.pause_lost, pause_won=spec.pause_won)
    return ce.Candidate(r["symbol"], r["side"], vs, r["t"])
