#!/usr/bin/env python3
"""Detailed trade simulation, walked forward hour by hour on stored 1m history (stage_eval's tapes and execution, the
engine's own gate and ranking, checked against SetBook on samples).

Everything is counted in orders, never in hours: a Set is validated on its last N orders (the Base gate window), and what a
validation is worth is read on the orders that follow it. Executed positions are validated per order: at each entry every
Set's verdict is its last N orders at that minute (--refresh 0, the default; stage_eval.gate_until re-reads a Set only when
its window can change). The listing samples the validations every --eval-every seconds.

For every strategy type (pack x kind: base = TP step, exit = no TP, trail = trailing pair) and every range (TP step, SL
ratio, trailing pair) it reports, on the development window (the first two thirds; --sealed reads the last third once):

  sets          Sets of that group
  valid %       mean share of its Sets that pass Base at each evaluation
  eff PF        PF after Base: the last-N gate windows of the validated Sets, pooled (in-sample: what they were chosen on)
  next8 PF      the PF of each validated Set's next 8 entries after validation (MIN_VALIDATION_N), pooled
  next50 PF     the same over its next 50 entries (the gate window): does a passed last-N carry into the next N?
  exec PF       the positions the walk-forward opened under that group's Sets (one per symbol, best valid Set)
  orders, net   executed orders and their net (percent of one position's notional, after PositionCost)
  blk50 >= 1    consecutive blocks of 50 executed orders whose PF is at least 1 (stability, in orders)
  min n         the fewest gate-window orders behind any validation of the group (the last-N count; must be >= 8)

Next-entry observations can overlap between validation samples, and cohorts
near the end may contain fewer than N completed trades. They are shadow-tape
statistics, not the PF of executed portfolio positions.

usage: trade_sim.py --data DIR --cache shadow.pkl [--symbols 20] [--out FILE] [--sealed | --last-hours 12] [--patch JSON]
                    [--refresh 0] [--eval-every 60] [--trades]
"""
from __future__ import annotations

import faulthandler
import signal
import argparse
from pathlib import Path
import bisect
import collections
import heapq
from array import array
import json
import hashlib
import math
import os
import sys
import time
import resource
import pickle
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "server", "pulse"))


def pf(gp, gl):
    if gl > 0:
        return round(gp / gl, 3)
    return 99.0 if gp > 0 else None


def acc_pf(vals):
    if vals and not any(vals):
        return 1.0                      # every result nets exactly zero: neutral
    return pf(sum(v for v in vals if v > 0), -sum(v for v in vals if v < 0))


def halves_report(rows, min_closes=60, min_half=20):
    """Executed PF of each chronological half (split at the median entry time) and the weaker of the two.
    A result counts as supported only with at least `min_closes` closes and `min_half` in each half."""
    rows = sorted(rows, key=lambda r: r["t_in"])
    k = len(rows) // 2
    a, b = [r["net"] for r in rows[:k]], [r["net"] for r in rows[k:]]
    pa, pb = acc_pf(a) if a else None, acc_pf(b) if b else None
    return {"first": {"orders": len(a), "exec_pf": pa}, "second": {"orders": len(b), "exec_pf": pb},
            "weaker_half_pf": min(pa, pb) if a and b else None,
            "supported": len(rows) >= min_closes and len(a) >= min_half and len(b) >= min_half}


def apply_portfolio_weights(book, overlay, rows, axis_coord=None):
    """Add the live trader's pack/type/range factors to simulated entry sizes.

    These nominal factors do not model venue rounding, balance or lot caps and
    never alter a unit return, Set's evidence or admission.
    """
    from pulse_trader import set_volume_mult, volume_mults_of
    from relational_volume import set_factor, strategy_weight
    by_id = {st.id: st for st in book.by_idx}
    maps = [volume_mults_of(overlay.get(k)) for k in
            ('volumeByPack', 'volumeByKind', 'volumeByRange', 'volumeByPackKind')]
    for row in rows:
        if not row.get('set') or row.get('_portfolio_weighted'):
            continue
        st = by_id[row['set']]
        if 'vol' not in row:
            axis = strategy_weight(overlay.get('relationalVolumeRatios'), 'axis') if axis_coord is not None and any(a.enabled for a in axis_coord.axes.values()) else 1.0
            row['vol'] = set_factor(overlay.get('relationalVolumeRatios'), st, row['symbol']) * axis
        row['vol'] *= set_volume_mult(st, *maps)
        row['_portfolio_weighted'] = True
    return rows


def settlement_hours(trades, open_at_end, hours):
    """Realized hourly returns use exit bar END times; held marks never become closes.

    Keep the historical entry-cohort report separate: a later win cannot be
    displayed as realized cash in its earlier admission hour.
    """
    out = []
    for h in hours:
        closed = [r["net"] for r in trades if h < r["t"] <= h + 3600]
        opened = sum(h <= r["t_in"] < h + 3600 for r in [*trades, *open_at_end])
        out.append({"t": h, "orders": len(closed), "opened": opened,
                    "net_pct": round(100 * sum(closed), 3), "exec_pf": acc_pf(closed),
                    "wins": sum(x > 0 for x in closed)})
    return out


def complete_report_hours(start, last_open, bar_seconds=60):
    """Only whole hours whose closing minute exists in every input symbol."""
    first=((int(start)+3599)//3600)*3600
    last_end=((int(last_open)+bar_seconds)//3600)*3600
    return [float(h)for h in range(first,last_end,3600)]


def future_entries(txa, tea, ppa, now, count, cost, symbols=None):
    """Reference next-entry cohort from an exit-ordered tape.

    Inherited positions are excluded. When supplied, stable symbol IDs break
    ties at the same entry time, without using a future close or its result.
    The production walk uses FutureEntryTapes for repeated queries.
    """
    if count <= 0:
        return []
    start = bisect.bisect_left(txa, now)
    indices = (i for i in range(start, len(ppa)) if tea[i] >= now)
    selected = sorted(indices, key=lambda i: (tea[i], symbols[i] if symbols is not None else i))[:count]
    return [ppa[i] - cost for i in selected]


class FutureEntryTapes:
    """Merge only the next N entries from sorted symbol tapes; bounded memory."""

    def __init__(self, names, times, shadow, cost, bar_seconds=60):
        self.names, self.times, self.shadow, self.cost = sorted(names), times, shadow, cost
        self.bar_seconds = bar_seconds
        # Values contain only optional per-symbol integer permutations, never
        # materialized future clocks/returns. Keep the existing cache surface
        # for callers, with explicit entry and byte caps.
        self.cache = collections.OrderedDict()
        self.cache_bytes = 0
        self.cache_max_bytes = 8*1024*1024

    def _views(self, idx):
        if idx in self.cache:
            self.cache.move_to_end(idx)
            return self.cache[idx][0]
        views={};size=0
        for name in self.names:
            entries=self.shadow[name][3][idx][0]
            if any(b<a for a,b in zip(entries,entries[1:])):
                order=array('I',sorted(range(len(entries)),key=lambda k:(entries[k],k)))
                clocks=array('i',(entries[k]for k in order))
                views[name]=(order,clocks);size+=order.itemsize*len(order)+clocks.itemsize*len(clocks)
            else:views[name]=None
        if size<=self.cache_max_bytes:
            self.cache[idx]=(views,size);self.cache_bytes+=size
            while len(self.cache)>256 or self.cache_bytes>self.cache_max_bytes:
                _,(_,old_size)=self.cache.popitem(last=False);self.cache_bytes-=old_size
        return views

    def window(self, idx, now, count):
        return self.window_until(idx, now, count)[0]

    def window_until(self, idx, now, count):
        """Next `count` entry nets after `now`, and the entry clock through which that cohort stays the same.

        The cohort is every entry at or after this minute, oldest first. Nothing enters or leaves it until `now`
        passes the first of those entry clocks, so a 1-minute step reuses it instead of merging the symbol tapes again.
        """
        if count <= 0:
            return [], float("inf")
        pending=[];views=self._views(idx)
        for order, name in enumerate(self.names):
            entries, _exits, _returns=self.shadow[name][3][idx]
            view=views[name];ordered_entries=view[1]if view else entries
            first_bar=bisect.bisect_left(self.times[name],now-self.bar_seconds)
            k=bisect.bisect_left(ordered_entries,first_bar)
            if k<len(entries):
                original=view[0][k]if view else k
                heapq.heappush(pending,(self.times[name][entries[original]]+self.bar_seconds,order,original,k))
        values=[]
        first=None
        while pending and len(values)<count:
            entry_t,order,original,k=heapq.heappop(pending)
            if first is None:
                first=entry_t
            name=self.names[order]
            entries,_exits,returns=self.shadow[name][3][idx]
            values.append(returns[original]-self.cost)
            k+=1
            if k<len(entries):
                view=views[name];original=view[0][k]if view else k
                heapq.heappush(pending,(self.times[name][entries[original]]+self.bar_seconds,order,original,k))
        return values, first if first is not None else float("inf")


def range_of(st):
    if st.kind == "trail":
        if st.price_sl_pct:
            return f"trail {st.trail_key} SL {st.price_sl_pct:.2f}%"
        return f"trail {st.trail_key}" + (f" ts{st.trail_sl:.2f}" if getattr(st, "trail_sl", 0) else "")
    return f"step {st.step:02d}"


def tp_range_name(st):
    """The named TP range of a base / Exit Set (Micro .. Wide), or the trailing family of a trailing Set (shipped, or ts<r> of trailSlRatios)."""
    from position_cost import tp_range_of
    if st.kind == "trail":
        if st.price_sl_pct:
            return f"trail SL {st.price_sl_pct:.2f}%"
        return f"trail ts{st.trail_sl:.2f}" if getattr(st, "trail_sl", 0) else "trail shipped"
    return tp_range_of(st.step)


def confirm_bars(shadow, names, packs, entry_conf, window):
    """{(symbol, direction): bytearray per bar}: 1 where one of `packs` signalled that direction on this bar or the window-1 bars before it."""
    out = {}
    for s in names:
        _, dirs, confs, _ = shadow[s]
        missing = [p for p in packs if p not in dirs]
        if missing:
            raise SystemExit(f"confirm packs not in the confirm cache: {missing}")
        for d in (1, -1):
            n = len(dirs[packs[0]])
            flags, left = bytearray(n), 0
            for i in range(n):
                if any(dirs[p][i] == d and confs[p][i] >= entry_conf for p in packs):
                    left = max(1, int(window))
                if left:
                    flags[i] = 1
                    left -= 1
            out[s, d] = flags
    return out


def entry_filter(times, confirm, only):
    """A `candidate_filter` for stage_eval.execute: the entry bar is the one that closed at entry_t."""
    index = {s: {t: i for i, t in enumerate(ts)} for s, ts in times.items()} if confirm is not None else {}

    def keep(st, symbol, direction, entry_t, ranked_t):
        if only and not st.pack.startswith(only):
            return False
        return confirm is None or bool(confirm[symbol, direction][index[symbol][int(entry_t) - 60]])
    return keep


def main() -> int:
    # A session teardown sends SIGTERM. Dump stacks, but do not die: the run
    # resumes from checkpoints and a killed worker throws away the whole pass.
    faulthandler.enable(all_threads=True)
    def _keep_running(signum, _frame):
        sys.stderr.write(f"signal {signum} ignored; trade sim keeps running\n")
        sys.stderr.flush()
    signal.signal(signal.SIGTERM, _keep_running)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--bar-seconds", type=int, choices=(10, 60), default=60, help="length of the source candles")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--symbols", type=int, default=20)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--eval-workers", type=int, default=0, help="forked workers for the hourly gate pass (0 = every CPU, 1 = in process)")
    ap.add_argument("--out", default="")
    ap.add_argument("--sealed", action="store_true", help="read the sealed window (finalists only, once)")
    ap.add_argument("--patch", default="", help="overlay patch: JSON object or a path to a JSON file")
    ap.add_argument("--refresh", type=int, default=0, help="seconds between gate evaluations of the execution; 0 = per order")
    ap.add_argument("--eval-every", type=int, default=60, help="seconds between the listing's validation samples")
    ap.add_argument("--last-hours", type=int, default=0, help="simulate only the last N hours of the data (a report window)")
    ap.add_argument("--trades", action="store_true", help="print every executed position")
    ap.add_argument("--step-settlements", action="store_true",
                    help="report entry-qualified StageGrid cohorts by TP step and actual execution separately")
    ap.add_argument("--stage-details", action="store_true", help="export each hourly last-N stage by type and TP range")
    ap.add_argument("--execution-cache", default="", help="trusted local detailed executed parents, for independent strategy comparisons")
    ap.add_argument("--full-gate", action="store_true", help="judge every Set at every cycle instead of only when its verdict can move (slow reference)")
    ap.add_argument("--axis-current", action="store_true", help="apply the overlay's Axis rules to every entry, as live")
    ap.add_argument('--native-memory',action='store_true',help='use the original unpacked consumers as a reference')
    query_mode = ap.add_mutually_exclusive_group()
    query_mode.add_argument("--indexed-stage", dest="indexed_stage", action="store_true", default=True,
                           help="use exact causal prefix indexing (default); native fallback on context expiry")
    query_mode.add_argument("--native-stage", dest="indexed_stage", action="store_false",
                           help="use uncached native stage queries for independent comparison")
    ap.add_argument("--cache-shared", default="", help="overlay keys that act only after the replay (e.g. execGateN, configGate*): left out of the cache "
                    "fingerprint, so arms that differ only in them share one replay; the tapes do not read them")
    ap.add_argument("--checkpoint", default="", help="resumable walk: the execution state is written here after every simulated hour, and a run started again "
                    "with the same data, settings and arguments continues after the last completed hour (identical positions)")
    ap.add_argument("--no-listing", action="store_true", help="skip the hourly validation listing (effective PF / valid share; about 90 s per hour over 6,668 Sets); "
                    "the execution walk gates every order either way and does not read it")
    ap.add_argument("--confirm-cache", default="",
                    help="signal confirmation (opt-in study): a trusted replay cache whose signals confirm each entry (see --confirm-packs)")
    ap.add_argument("--confirm-packs", default="indications,general", help="comma list of packs in --confirm-cache that may confirm")
    ap.add_argument("--confirm-window", type=int, default=5, help="minutes, the entry bar included, in which a confirming signal must have fired")
    ap.add_argument("--only-packs", default="", help="comma list of pack name prefixes; only their Sets may open (verdicts are unchanged)")
    ap.add_argument("--next", default="", help="extra next-N order windows after a validation, e.g. 15,25 (next_pf in the JSON)")
    a = ap.parse_args()
    bar_seconds = a.bar_seconds
    os.environ["CTS_REPLAY_BAR_SECONDS"] = str(bar_seconds)
    if a.eval_every > 0 and a.eval_every % bar_seconds and bar_seconds != 60:
        ap.error("Evaluation interval must be a multiple of the candle length")
    args_refresh = 0 if a.eval_every <= 0 else max(bar_seconds, min(3600, a.eval_every))
    if a.patch:
        try:
            patch = json.loads(a.patch if a.patch.lstrip().startswith('{') else Path(a.patch).read_text())
            if not isinstance(patch, dict):
                raise ValueError('patch must be a JSON object')
        except (OSError, ValueError) as exc:
            ap.error(f'invalid overlay patch: {exc}')
        os.environ["STAGE_OVERLAY_PATCH"] = json.dumps(patch)
    import stage_eval as sg  # noqa: E402  (reads STAGE_OVERLAY_PATCH)
    import stage_grid as _stage_grid  # noqa: E402
    _risk_until = _stage_grid._risk_stable_until

    def _risk_stable_until(ts, nets, s0, e, now, max_dd):
        until = _risk_until(ts, nets, s0, e, now, max_dd)
        # A drawdown that has already failed stays failed. A horizon at or
        # before this minute would make every later minute recompute the Set.
        return math.inf if until <= now else until

    _stage_grid._risk_stable_until = _risk_stable_until

    # A rebuilt tape refits every Auto floor. The fit uses only orders closed
    # before this hour, so later minutes of the same hour reuse it.
    import auto_set_pf as _auto_pf
    _orig_floor = _stage_grid._Tape._floor
    _fit_memo = {}
    _fit_hour = [None]

    def _floor(self, size, offset, kind, when):
        policy = self.owner.window_auto
        fallback = self.fallback(size, when)
        if policy is None or self.sign or size == 1 or len(self.ids) < size + offset + policy.minimum:
            return fallback
        if policy.refit_every:
            return _orig_floor(self, size, offset, kind, when)
        lower, upper = _auto_pf.training_window(when)
        if _fit_hour[0] != upper:
            _fit_memo.clear()
            _fit_hour[0] = upper
        first = bisect.bisect_left(self.times, lower)
        stop = bisect.bisect_left(self.times, upper)
        first = max(first, size + offset, stop - max(_stage_grid.MAX_WINDOW_OBSERVATIONS, 2 * policy.minimum))
        if stop - first < policy.minimum:
            return fallback
        # The answer is kept on the tape itself (it is immutable while these bounds hold; an object address could belong to a later tape), and one digest of the
        # training rows serves every window block that reads the same slice.
        known = self.learned_floors
        if known is None:
            known = self.learned_floors = {}
        local = ("fit", size, offset, kind, first, stop, fallback)
        value = known.get(local)
        if value is not None:
            return value
        rows = ("rows", first, stop)
        digest = known.get(rows)
        if digest is None:
            blob = array("d", self.times[first:stop])
            blob.extend(self.values[first:stop])
            blob.extend(array("d", map(self.owner.entries.__getitem__, self.ids[first:stop])))
            digest = known[rows] = hashlib.blake2b(blob.tobytes(), digest_size=16).digest()
        sig = (size, offset, kind, fallback, digest)
        value = _fit_memo.get(sig)
        if value is None:
            value = _fit_memo[sig] = _orig_floor(self, size, offset, kind, when)
        known[local] = value
        return value

    _stage_grid._Tape._floor = _floor

    def _reuse_bounds(held, now):
        """Last instant this minute's verdict is still the one the execution would read."""
        if not held:
            return now, now
        history = held[3]
        slot = history._slot
        if slot is None or history.entry_floor is not None:
            return now, now
        t1 = float(slot[2])
        # The history slice stops at this minute, so the next close is on the full tape.
        full = held[0][0]
        end = bisect.bisect_left(full, now)
        enter = float(full[end]) if end < len(full) else math.inf
        look = float(history.lookback)
        lo = bisect.bisect_left(full, now - look)
        age = float(full[lo]) + look if lo < len(full) else math.inf
        return min(enter, age), t1

    def _fast_verdicts(book, tapes, names, times, shadow, hours, cfg, eligible_sets, sets_by_pack, idx_of, workers, checkpoint=""):
        """Same verdicts as stage_eval.precompute_verdicts, but a Set is not re-walked while its closed window cannot change, and a Set that trades one direction
        is only judged at that direction's signals (execution drops it at the others before it reads the verdict) and at every hour."""
        pack_by_hour = {}
        pre_times = {}
        hour_times = {float(h) + bar_seconds for h in hours}
        for h in hours:
            per_pack = {}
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
                            for side in (0, dirs[p][i]):         # 0 = either direction, for a Set that trades both
                                lst = per_pack.setdefault((p, side), [])
                                if not lst or lst[-1] != entry_t:
                                    lst.append(entry_t)
            pack_by_hour[float(h)] = per_pack
            for (p, _), ts in per_pack.items():
                pre_times.setdefault(p, set()).update(ts)
        load = {st.idx: 24 + sum(len(pack_by_hour[float(h)].get((st.pack, st.side), ())) for h in hours) for st in eligible_sets}
        order = sorted(eligible_sets, key=lambda st: (-load[st.idx], st.idx))
        size = max(1, min(16, len(order) // (max(1, workers) * 8) or 1))
        chunks = [order[k:k + size] for k in range(0, len(order), size)]
        import multiprocessing as _mp
        counter = _mp.Value("i", 0)
        ck_sig = ""
        if checkpoint:
            ck_sig = hashlib.md5(repr((list(map(float, hours)), cfg.get("entry_conf"), [[st.idx for st in c] for c in chunks], "jump-side",
                                        int(_auto_pf.TRAINING_HOURS), int(_auto_pf.REFIT_SECONDS))).encode()).hexdigest()[:16]
        if getattr(book, "sl_auto", False):              # learned once here: the forked workers inherit every hour
            learner = sg.AutoFloors(book, tapes)
            for h in hours:
                learner._apply_sl(book, float(h))
        pipes = []
        nchunks = len(chunks)
        for _ in range(max(1, min(workers, nchunks))):
            r, w_ = os.pipe()
            pid = os.fork()
            if pid == 0:
                code = 1
                try:
                    os.close(r)
                    out = {}
                    auto = sg.AutoFloors(book, tapes)
                    while True:
                        with counter.get_lock():
                            k = counter.value
                            counter.value = k + 1
                        if k >= nchunks:
                            break
                        share = chunks[k]
                        ck_path = f"{checkpoint}-{ck_sig}-{k}.pkl" if checkpoint else ""
                        start_hour = 0
                        if ck_path and os.path.exists(ck_path):
                            try:
                                with open(ck_path, "rb") as stream:
                                    blob = pickle.load(stream)
                                if isinstance(blob, dict) and "rows" in blob:
                                    out.update(blob["rows"])
                                    start_hour = int(blob.get("hour", len(hours)))
                                else:
                                    out.update(blob)
                                    start_hour = len(hours)
                            except Exception:
                                start_hour = 0
                        if start_hour >= len(hours):
                            continue
                        for st in share:
                            out.setdefault(st.idx, ([], []))
                        walked = skipped = 0
                        floor_models = {}

                        def apply_hour(now, share=share, floor_models=floor_models):
                            # A grid floor depends only on that Set. Fitting all 7,078 Sets
                            # every hour made every chunk pay for the whole book.
                            if getattr(book, "sl_auto", False):
                                auto._apply_sl(book, now)
                            if not auto.on:
                                return
                            if not auto.grid:
                                auto.apply(book, now)
                                return
                            _, upper = _auto_pf.training_window(float(now))
                            key = (upper, book.lookback)
                            if key == auto.last:
                                return
                            auto.last = key
                            own = {}
                            models = {}
                            earliest = upper - book.history_bars() * 60.0
                            cf = tapes.cf
                            for st in share:
                                tx, te, pp = tapes.by_set[st.idx]
                                start = bisect.bisect_left(tx, earliest)
                                end = bisect.bisect_left(tx, upper)
                                if end - start <= book.pf_step_auto_n:
                                    continue
                                cached = floor_models.get(st.idx)
                                if cached is None or cached[0] != start or cached[1] != end:
                                    nets = [p - cf for p in pp[start:end]]
                                    model = _auto_pf.RollingFloors(
                                        tx[start:end], te[start:end], nets, book.pf_step_auto_n,
                                        book.pf_set_auto_min, book.grid_auto_fallback(st)[0],
                                        book.step_auto_candidates(), book.pf_step_auto_tol,
                                        book.pf_auto_factor, book.pf_set_auto_every)
                                    floor_models[st.idx] = (start, end, model)
                                else:
                                    model = cached[2]
                                models[st.id] = model
                                floor = model.learned(upper)
                                if floor is not None:
                                    own[st.id] = float(floor)
                            book.set_floor_auto = own
                            book.step_floor_auto = {}
                            book._grid_auto_models = models

                        for hi, h in enumerate(hours):
                            if hi < start_hour:
                                continue
                            apply_hour(float(h))
                            per_pack = pack_by_hour[float(h)]
                            first = float(h) + bar_seconds
                            seq_by_pack = {p: [first] + [x for x in xs if x != first] for p, xs in per_pack.items()}
                            hist_map = tapes.__dict__.get("_exec_grid_history") or {}
                            for st in share:
                                ts_, vs_ = out[st.idx]
                                seq = seq_by_pack.get((st.pack, st.side)) or (first,)
                                i, n = 0, len(seq)
                                while i < n:
                                    now = seq[i]
                                    ok_, key_, _, _ = sg.gate_metrics(book, tapes, st, now)
                                    walked += 1
                                    if not vs_ or vs_[-1] != (ok_, key_):
                                        ts_.append(now)
                                        vs_.append((ok_, key_))
                                    cap, t1 = _reuse_bounds(hist_map.get(st.idx), now)
                                    j = i + 1
                                    while j < n and seq[j] <= cap and seq[j] < t1:
                                        j += 1
                                    skipped += j - i - 1
                                    i = j
                            print(f"verdicts {k + 1}/{nchunks} hour {hi + 1}/{len(hours)} walked={walked} skipped={skipped}", flush=True)
                            if ck_path:
                                tmp = f"{ck_path}.{os.getpid()}.tmp"
                                with open(tmp, "wb") as stream:
                                    pickle.dump({"hour": hi + 1, "rows": {st.idx: out[st.idx] for st in share}}, stream, protocol=pickle.HIGHEST_PROTOCOL)
                                os.replace(tmp, ck_path)
                    with os.fdopen(w_, "wb") as stream:
                        pickle.dump(out, stream, protocol=pickle.HIGHEST_PROTOCOL)
                    code = 0
                finally:
                    os._exit(code)
            os.close(w_)
            pipes.append((pid, r))
        pre = {}
        for pid, r in pipes:
            with os.fdopen(r, "rb") as stream:
                data = stream.read()
            _, status = os.waitpid(pid, 0)
            if status or not data:
                raise RuntimeError(f"verdict worker {pid} failed (status {status})")
            pre.update(pickle.loads(data))
        return pre, pre_times, hour_times

    sg.precompute_verdicts = _fast_verdicts
    import replay_cache  # noqa: E402
    from position_cost import MIN_VALIDATION_N, cost_as_frac  # noqa: E402
    t0 = time.time()
    print('Loading replay configuration', flush=True)
    book = sg.make_book()
    # hold Auto is modelled: stage_eval.build_hold_auto takes each Set's tape from the engine's own lane with the hold chosen from earlier orders
    names = sg.market_names(a.data, a.symbols)
    if not names:
        print("No market data found")
        return 2
    overlay = sg.replay_overlay()
    shared = {k.strip() for k in a.cache_shared.split(",") if k.strip()}
    if shared:
        overlay = {k: v for k, v in overlay.items() if k not in shared}
    manifest = replay_cache.fingerprint(a.data, names, overlay, sg.PULSE, sg.__file__)
    loaded_names, bars, times = sg.load_bars(a.data, a.symbols)
    print(f'Loaded {len(names)} market histories; {len(book.by_idx)} independent Sets', flush=True)
    if loaded_names != names or replay_cache.fingerprint(a.data, names, overlay, sg.PULSE, sg.__file__) != manifest:
        raise ValueError("replay inputs changed while reading market data")
    if os.path.exists(a.cache):
        print('Checking saved replay provenance', flush=True)
        shadow = replay_cache.load(a.cache, manifest)
    else:
        if not os.environ.get("STAGE_SYMBOL_CHECKPOINT_DIR"):
            os.environ["STAGE_SYMBOL_CHECKPOINT_DIR"]=os.path.join(os.path.dirname(os.path.abspath(a.cache)), ".cts-shadow")
            os.environ["STAGE_AUTO_PARTS"]="1"
        shadow = sg.build(names, bars, times, a.jobs)
        if replay_cache.fingerprint(a.data, names, overlay, sg.PULSE, sg.__file__) != manifest:
            raise ValueError("replay inputs changed during cache generation")
        replay_cache.save(a.cache, shadow, manifest)
    shadow = sg.build_hold_auto(names, bars, times, shadow)      # hold Auto on: each Set's tape is the engine's own lane with the causally chosen hold
    memory_accelerator=None
    if not a.native_memory:
        from compact_replay_memory import CompactMemory
        memory_accelerator=CompactMemory(sg).install()
    from replay_storage import compact_shadow
    compact_shadow(shadow)
    held = sum(1 for k in shadow[names[0]][3] if isinstance(k, int) and k >= 0)       # Set entries only: key -1 holds the per-bar pause arrays, not a Set
    if held != len(book.by_idx):
        print(f"cache holds {held} Sets, the book {len(book.by_idx)}: rebuild the cache for this grid")
        return 2
    tapes = sg.Tapes(book, names, times, shadow)
    print('Replay tapes ready', flush=True)
    stage_index = None
    if a.indexed_stage and not book.stage_grid:
        from indexed_stage_query import IndexedStages
        stage_index = IndexedStages(sg).install()
    cf = cost_as_frac(book.cost_pct)
    future_tapes = FutureEntryTapes(names, times, shadow, cf, bar_seconds)
    hours = sg.report_grid(book,names,times)
    end = min(times[s][-1] for s in names)
    split = hours[len(hours) * 2 // 3]
    lo, hi = (split, hours[-1] + 3600) if a.sealed else (hours[0], split)
    if a.last_hours and not 0 < a.last_hours <= len(hours):
        raise ValueError(f"requested {a.last_hours} hours but only {len(hours)} complete report hours are available")
    if a.last_hours:
        lo, hi = hours[-a.last_hours], hours[-1] + 3600
    run_hours = [h for h in hours if lo <= h < hi]
    n_chk, bad = sg.self_check(book, tapes, run_hours, samples=60)
    print(f"symbols={len(names)} sets={len(book.by_idx)} hours={len(run_hours)} ({'last %d h' % a.last_hours if a.last_hours else 'sealed' if a.sealed else 'development'}) "
          f"{time.strftime('%m-%d %H:%M', time.gmtime(lo))}..{time.strftime('%m-%d %H:%M', time.gmtime(hi))} UTC "
          f"self-check {n_chk - bad}/{n_chk} gate+rank match the engine  [{time.time() - t0:.0f}s]", flush=True)
    if bad:
        print("the simulated gate or ranking differs from the engine: numbers below would not be the engine's")
        return 1

    groups = {}            # key -> stats
    by_set_group = {}
    for st in book.by_idx:
        keys = [("type", f"{st.pack}/{st.kind}"), ("indication", st.pack), ("configuration", st.id), ("range", f"{st.pack}/{st.kind}/{range_of(st)}"), ("all", "all"),
                ("tprange", f"{st.pack}/{st.kind}/{tp_range_name(st)}"), ("tprange_all", f"{st.kind}/{tp_range_name(st)}"),
                ("side", f"{st.pack}/{'long' if st.side > 0 else 'short' if st.side < 0 else 'both'}"),
                ("step", f"trail/{st.trail_key}" if st.kind == "trail" else f"{st.kind}/step {st.step:02d}")]
        keys.append(("profile",st.stage_profile))
        keys.append(("profileStep",f"{st.stage_profile}/{st.kind}/{book.step_bucket(st)}"))
        if st.kind != "trail":
            sl = f"{st.price_sl_pct:.2f}%" if st.price_sl_pct else f"{st.sl_ratio:.2f}"
            keys.append(("sl", f"{st.pack}/{st.kind}/sl {sl}"))
        by_set_group[st.idx] = keys
        for k in keys:
            g = groups.setdefault(k, collections.defaultdict(float))
            g["sets"] += 1
            g["min_n"] = 1e9
    extra_n = tuple(int(x) for x in a.next.split(",") if x.strip()) if a.next else ()
    nxt_ns = (MIN_VALIDATION_N, book.gate_window) + tuple(m for m in extra_n if m not in (MIN_VALIDATION_N, book.gate_window))
    slots = [] if a.no_listing or not args_refresh else [h + k * args_refresh for h in run_hours for k in range(max(1, 3600 // args_refresh))]
    def evaluate_slots(slot_list, groups, numbers=None):
        evals, stage_acc = [], {}
        auto = sg.AutoFloors(book, tapes)            # Auto floors per TP step, re-learned every hour from the orders closed before it (as the engine)
        sticky = {}
        stretch = {}
        nxt_cache = {}
        live = collections.defaultdict(float)
        valid_n = {}
        by_id = {st.idx: st for st in book.by_idx}
        stage_heap = []
        cohort_heap = []
        stage_gen = {}
        cohort_gen = {}
        use_fast = bool(a.stage_details and book.stage_grid and not a.full_gate)

        def apply_live(sign, idx, payload, nxt):
            ok, executable, n, gp, gl, evidence_n, _delta, _full = payload
            if sign < 0:
                valid_n.pop(idx, None)
            if not ok:
                return
            if sign > 0:
                valid_n[idx] = n
            live["valid"] += sign
            live["executable"] += sign * int(bool(executable))
            live["in_gp"] += sign * gp
            live["in_gl"] += sign * gl
            for m, v in nxt.items():
                live[f"n{m}_gp"] += sign * v[0]
                live[f"n{m}_gl"] += sign * v[1]

        def flush_to(idx, end_i):
            rec = stretch.get(idx)
            if not rec:
                return
            payload, nxt, start = rec
            minutes = end_i - start
            if minutes <= 0:
                return
            ok, executable, n, gp, gl, evidence_n, stage_delta, full_base = payload
            for key in by_set_group[idx]:
                g = groups[key]
                g["set_evals"] += minutes
                if full_base:
                    g["full_base_evals"] += minutes
                if ok:
                    g["valid_evals"] += minutes
                    g["executable_evals"] += int(bool(executable)) * minutes
                    g["in_gp"] += gp * minutes
                    g["in_gl"] += gl * minutes
                    g["in_n"] += evidence_n * minutes
                    for m, v in nxt.items():
                        g[f"n{m}_gp"] += v[0] * minutes
                        g[f"n{m}_gl"] += v[1] * minutes
                        g[f"n{m}_n"] += v[2] * minutes
                    g["min_n"] = min(g["min_n"], n)
            if stage_delta:
                for skey, fields in stage_delta:
                    acc = stage_acc.setdefault(skey, collections.defaultdict(float))
                    for field, value in fields:
                        acc[field] += value * minutes
            rec[2] = end_i

        def measure(st, now, result):
            ok, _key, n, _gpf = sg.gate_base(book, tapes, st, now, coordinate=False)
            stage_delta = []
            full_base = False
            if a.stage_details and book.stage_grid:
                counts = result.counts
                full_base = bool(counts[0].sample_full)
                for depth, (stage, lane) in enumerate(zip(sg.STAGES, counts)):
                    if not lane.evaluated:
                        continue
                    post = result.post_evidence[depth] if depth < len(result.post_evidence) else None
                    base = result.validated_base if depth == 0 and ok else None
                    fields = [("evaluated", lane.evaluated), ("passed", lane.qualified),
                              ("samples_full", lane.sample_full),
                              ("samples_insufficient", lane.evaluated - lane.sample_full),
                              ("gp", lane.gain), ("gl", lane.loss), ("orders", lane.orders),
                              ("sets", 1), ("sets_passed", int(lane.qualified > 0)),
                              ("all_gp", lane.all_gain), ("all_gl", lane.all_loss), ("all_orders", lane.all_orders)]
                    if post is not None:
                        fields += [("post_gp", post.gain), ("post_gl", post.loss), ("post_orders", post.count)]
                    if base is not None:
                        fields += [("validated_base_gp", base.gain), ("validated_base_gl", base.loss),
                                   ("validated_base_orders", base.count)]
                    for dimension, group in by_set_group[st.idx]:
                        if dimension not in ("all", "indication", "type", "tprange", "side", "step"):
                            continue
                        stage_delta.append(((dimension, group, stage), fields))
            elif a.stage_details:
                readiness = {}
                figures = sg.window_figures(book, tapes, st, now, samples=readiness)
                full_base = bool(readiness.get("baseLong", {}).get("full"))
                for stage, value in figures.items():
                    if value is None:
                        continue
                    passed, gain, loss, count = value
                    sample = readiness.get(stage)
                    fields = [("evaluated", 1), ("passed", bool(passed))]
                    if sample:
                        fields += [("samples_full", bool(sample["full"])),
                                   ("samples_insufficient", not sample["full"]),
                                   ("requested_orders", sample["requested"]),
                                   ("available_orders", min(sample["available"], sample["requested"]))]
                    if passed:
                        fields += [("gp", gain), ("gl", loss), ("orders", count)]
                    for dimension, group in by_set_group[st.idx]:
                        if dimension not in ("all", "indication", "type", "tprange", "side", "step"):
                            continue
                        stage_delta.append(((dimension, group, stage), fields))
            gp = gl = evidence_n = 0.0
            executable = 0
            nxt = {}
            until = float("inf")
            if ok:
                executable = bool(sg.gate_metrics(book, tapes, st, now)[0])
                if book.stage_grid:
                    base = (result if result is not None else sg.grid_at(book, tapes, st, now, streams=False)).counts[0]
                    gp, gl, evidence_n = base.gain, base.loss, base.orders
                else:
                    _tx, _te, pp = tapes.window(st.idx, now, sg.evidence_s(book), book.win(st).base_long)
                    gp = sum(x - cf for x in pp if x - cf > 0)
                    gl = -sum(x - cf for x in pp if x - cf < 0)
                    evidence_n = len(pp)
                cached_nxt = nxt_cache.get(st.idx)
                if cached_nxt is not None and cached_nxt[1] and now <= cached_nxt[0]:      # {} = the Set was not valid then: nothing was read
                    nxt, until = cached_nxt[1], cached_nxt[0]
                else:
                    future, until = future_tapes.window_until(st.idx, now, max(nxt_ns))
                    nxt = {m: (sum(x for x in future[:m] if x > 0), -sum(x for x in future[:m] if x < 0), len(future[:m])) for m in nxt_ns}
            nxt_cache[st.idx] = (until, nxt)
            return (ok, executable, n, gp, gl, evidence_n, stage_delta or None, full_base), nxt, until

        # The visible span is read on the Set's full tape: history.closes stops at the last evaluated minute and never shows the next
        # close, and a Set with too few orders has no kept history at all.
        spans, looks = {}, {}

        def visible_span(st, now):
            look = looks.get(st.idx)
            if look is None:
                look = looks[st.idx] = float(book.stage_params(st.pack, st).lookback_s)
            closes = tapes.by_set[st.idx][0]
            return bisect.bisect_left(closes, now - look), bisect.bisect_left(closes, now)

        def stage_deadline(held, now, hour):
            nxt_hour = (hour + 1) * 3600.0
            history = held[3] if held else None
            if history is None or history._slot is None or history.entry_floor is not None:
                return min(now + bar_seconds, nxt_hour)
            t1 = float(history._slot[2])
            if t1 <= now:
                t1 = math.inf
            closes = held[0][0]
            end = bisect.bisect_left(closes, now)
            nxt_close = math.nextafter(float(closes[end]), math.inf) if end < len(closes) else math.inf
            look = history.lookback
            lo = bisect.bisect_left(closes, now - look)
            age = math.nextafter(float(closes[lo]) + look, math.inf) if lo < len(closes) else math.inf
            deadline = min(t1, nxt_close, age, nxt_hour)
            if deadline <= now:
                deadline = min(now + bar_seconds, nxt_hour)
            return deadline

        def watch(st, now, hour):
            gen = stage_gen.get(st.idx, 0) + 1
            stage_gen[st.idx] = gen
            hist = (tapes.__dict__.get("_exec_grid_history") or {}).get(st.idx)
            heapq.heappush(stage_heap, (stage_deadline(hist, now, hour), st.idx, gen))

        def recompute(st, now, hour, minute_i):
            idx = st.idx
            if use_fast:
                spans[idx] = visible_span(st, now)
            held = sticky.get(idx)
            result = sg.grid_at(book, tapes, st, now) if a.stage_details and book.stage_grid else None
            cached = nxt_cache.get(idx)
            if held is not None and held[0] is result and held[2] == hour and cached is not None and now <= cached[0]:
                if use_fast:
                    watch(st, now, hour)
                return
            flush_to(idx, minute_i)
            old = stretch.get(idx)
            if old:
                apply_live(-1, idx, old[0], old[1])
            payload, nxt, until = measure(st, now, result)
            apply_live(1, idx, payload, nxt)
            stretch[idx] = [payload, nxt, minute_i]
            if result is not None or not book.stage_grid:
                sticky[idx] = (result, payload, hour)
            gen = cohort_gen.get(idx, 0) + 1
            cohort_gen[idx] = gen
            if payload[0]:
                heapq.heappush(cohort_heap, (until, gen, idx))
            if use_fast:
                watch(st, now, hour)

        refreshed = 0
        cur_hour = None
        for minute_i, now in enumerate(slot_list):
            auto.apply(book, now)
            hour = int(now // 3600)
            refreshed = 0
            if cur_hour != hour or not use_fast:
                cur_hour = hour
                stage_heap.clear()
                cohort_heap.clear()
                for st in book.by_idx:
                    recompute(st, now, hour, minute_i)
                    refreshed += 1
            else:
                for st in book.by_idx:
                    if spans.get(st.idx) != visible_span(st, now):
                        recompute(st, now, hour, minute_i)
                        refreshed += 1
                while cohort_heap and cohort_heap[0][0] < now:
                    until, gen, idx = heapq.heappop(cohort_heap)
                    if cohort_gen.get(idx) != gen:
                        continue
                    cached = nxt_cache.get(idx)
                    if cached is None or cached[0] != until:
                        continue
                    rec = stretch.get(idx)
                    if rec is None or not rec[0][0]:
                        continue
                    flush_to(idx, minute_i)
                    payload = rec[0]
                    apply_live(-1, idx, payload, rec[1])
                    future, new_until = future_tapes.window_until(idx, now, max(nxt_ns))
                    nxt = {m: (sum(x for x in future[:m] if x > 0), -sum(x for x in future[:m] if x < 0), len(future[:m])) for m in nxt_ns}
                    nxt_cache[idx] = (new_until, nxt)
                    apply_live(1, idx, payload, nxt)
                    stretch[idx] = [payload, nxt, minute_i]
                    gen = gen + 1
                    cohort_gen[idx] = gen
                    heapq.heappush(cohort_heap, (new_until, gen, idx))
                    refreshed += 1
            evals.append({"t": now, "valid": int(live["valid"]), "valid_pct": round(100.0 * live["valid"] / len(book.by_idx), 2),
                          "learned_set_floors": len(book.set_floor_auto),
                          "executable": int(live["executable"]), "executable_pct": round(100.0 * live["executable"] / len(book.by_idx), 2),
                          "eff_pf": pf(live["in_gp"], live["in_gl"]), "min_n": int(min(valid_n.values()) if valid_n else 0),
                          "next": {str(m): pf(live[f"n{m}_gp"], live[f"n{m}_gl"]) for m in nxt_ns}})
            number = numbers[minute_i] if numbers else minute_i + 1
            if number == 1 or number == len(slots) or number % 10 == 0:
                print(f"evaluation {number}/{len(slots)} Base={int(live['valid'])} {'Exec' if book.stage_grid else 'Real'}={int(live['executable'])} refresh={refreshed}", flush=True)
        for st in book.by_idx:
            flush_to(st.idx, len(slot_list))
        return evals, {k: dict(v) for k, v in stage_acc.items()}

    def stage_rows(stage_acc):
        """One row per dimension, group and stage over every sample, whichever worker judged it."""
        stage_evals = []
        for (dimension, group, stage), sr in sorted((k, collections.defaultdict(float, v)) for k, v in stage_acc.items()):
            stage_evals.append({"t": slots[0] if slots else None, "dimension": dimension, "group": group, "stage": stage,
                                "evaluated": sr["evaluated"], "passed": sr["passed"],
                                "passed_pct": round(100 * sr["passed"] / sr["evaluated"], 3) if sr["evaluated"] else 0.0,
                                "selection_pf": pf(sr["gp"], sr["gl"]), "orders": sr["orders"],
                                "samples_full": sr["samples_full"],
                                "samples_insufficient": sr["samples_insufficient"],
                                "enough_samples_pct": round(100 * sr["samples_full"] / sr["evaluated"], 3) if sr["evaluated"] else 0.0,
                                "requested_orders": sr["requested_orders"],
                                "available_orders": sr["available_orders"],
                                **({"sets": sr["sets"], "sets_passed": sr["sets_passed"],
                                    "all_paper": sg.se.stage_grid.Evidence(int(sr["all_orders"]), sr["all_gp"], sr["all_gl"]).report()}
                                   if book.stage_grid else {}),
                                **({"post_paper": sg.se.stage_grid.Evidence(
                                    int(sr["post_orders"]), sr["post_gp"], sr["post_gl"]).report()}
                                   if book.stage_grid else {}),
                                **({"validated_base_paper": sg.se.stage_grid.Evidence(
                                    int(sr["validated_base_orders"]), sr["validated_base_gp"], sr["validated_base_gl"]).report()}
                                   if book.stage_grid and stage == "base" else {}),
                                "gain": sr["gp"], "loss": sr["gl"],
                                "pooled_samples": len(slots)})
        return stage_evals

    evals, stage_evals = [], []
    import sim_workers
    if not slots:
        print(f"validation listing skipped; trade sim cycle is {bar_seconds} seconds", flush=True)
        workers = 0
    else:
        requested = int(a.eval_workers) if a.eval_workers else (os.cpu_count() or 1)
        workers = max(1, min(sim_workers.safe_worker_count(requested), len(slots)))
        if workers != requested:
            print(f"gate workers {workers} (requested {requested}; memory limit {sim_workers.memory_limit_bytes() // (1024 ** 2)} MiB)", flush=True)
        cache_mb = sim_workers.worker_cache_mb(workers)
        os.environ["CTSG_SIM_HISTORY_CACHE_MB"] = str(cache_mb)
        sg.HISTORY_CACHE_MB = float(cache_mb)
    if workers > 1 and hasattr(os, "fork"):
        # hours are independent (Auto floors are learned from the orders closed before each hour), so they run in forked children that inherit the
        # frozen replay. Later hours cost far more (the Main / Real / Exec lanes have filled), so whole hours are dealt round-robin (performance
        # 2026-12-17: contiguous blocks left the last worker with ten times the work); each child walks its hours in time order, the rows are put
        # back in time order and the group sums are merged below
        per_hour = max(1, 3600 // args_refresh)
        hour_count = -(-len(slots) // per_hour)
        blocks = []
        for wi in range(workers):
            idx = [k for h in range(wi, hour_count, workers) for k in range(h * per_hour, min(len(slots), (h + 1) * per_hour))]
            if idx:
                blocks.append((idx, [slots[k] for k in idx]))
        workers = len(blocks)
        pipes = []
        for numbers, block in blocks:
            offset = numbers[0]
            r, w = os.pipe()
            pid = os.fork()
            if pid == 0:
                code = 1
                try:
                    os.close(r)
                    child_groups = {k: collections.defaultdict(float, v) for k, v in groups.items()}
                    result = evaluate_slots(block, child_groups, [k + 1 for k in numbers])
                    with os.fdopen(w, "wb") as out:
                        pickle.dump((result, {k: dict(v) for k, v in child_groups.items()}, None), out, protocol=pickle.HIGHEST_PROTOCOL)
                    code = 0
                except BaseException as exc:
                    # Preserve the traceback across the fork boundary.  Without
                    # this payload the parent only knows that a worker exited.
                    try:
                        with os.fdopen(w, "wb") as out:
                            pickle.dump((None, None, f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"), out)
                    except BaseException:
                        pass
                finally:
                    os._exit(code)
            os.close(w)
            pipes.append((pid, r))
        merged, stage_acc = [], {}
        try:
            finished = sim_workers.wait_forks(pipes, "evaluation")
        except RuntimeError:
            raise
        for pid, status, data in finished:
            if status or not data:
                try:
                    _result, _groups, error = pickle.loads(data)
                except Exception:
                    error = None
                exit_code = os.waitstatus_to_exitcode(status) if status else "unknown"
                detail = f": {error}" if error else ""
                raise RuntimeError(f"evaluation worker {pid} failed (exit {exit_code}){detail}")
            result, child_groups, error = pickle.loads(data)
            if error:
                raise RuntimeError(f"evaluation worker {pid} failed: {error}")
            merged.append((result, child_groups))
        for (ev, sev), child_groups in merged:
            evals += ev
            for key, fields in sev.items():
                acc = stage_acc.setdefault(key, collections.defaultdict(float))
                for field, value in fields.items():
                    acc[field] += value
        evals.sort(key=lambda e: e["t"])                     # stable: rows of one slot keep their order
        stage_evals = stage_rows(stage_acc)
        for (ev, sev), child_groups in merged:
            for k, v in child_groups.items():
                g = groups[k]
                for field, value in v.items():
                    if field == "min_n":
                        g[field] = min(g[field], value)
                    elif field != "sets":
                        g[field] += value
        sg.AutoFloors(book, tapes).apply(book, slots[-1])      # leave the book in the state the last hour's pass leaves it in
    elif slots:
        evals, stage_acc = evaluate_slots(slots, groups)
        stage_evals = stage_rows(stage_acc)
    print(f"gate pass done [{time.time() - t0:.0f}s]", flush=True)

    coordinator = None
    if a.axis_current:
        from coord_engine import Coordinator
        coordinator = Coordinator()
        coordinator.load({}, overlay)
    axis_pick = None
    if getattr(getattr(book, "axis_sets", None), "enabled", False):
        # Axis Sets (axisSets): the engine's own module, on the lane Set's orders with their entry times, at the Set's floor, cached per Set / lane / hour
        import axis_sets as _axs
        _cache = {}
        def axis_pick(st, lane, now):
            key = (st.idx, lane, int(now // 60))
            if key not in _cache:
                rows_ = sg.lane_stream_entries(book, tapes, st, now, lane)
                wn = book.win(st)
                floor = float(book.floor_for(wn.real_neg_n if lane == "neg" else wn.real_n, st.pack, st))
                v = _axs.choose([r[0] for r in rows_], [r[1] for r in rows_], [r[2] for r in rows_], floor, book.axis_sets)
                _cache[key] = (v["allow"], v["vol"], v["setting"])
            return _cache[key][0], _cache[key][1]
        coordinator = None
    keep = None
    if a.confirm_cache or a.only_packs:
        if coordinator is not None and sg.exec_axis_coord(book, coordinator) is not None:
            raise SystemExit("--confirm-cache / --only-packs do not reach the Axis-on-Exec pick")
        confirm = None
        if a.confirm_cache:
            with open(a.confirm_cache, "rb") as stream:        # trusted: a cache this simulator wrote
                other = pickle.load(stream)
            confirm = confirm_bars(other, names, [p for p in a.confirm_packs.split(",") if p], sg.lane_cfg(book)["entry_conf"], a.confirm_window)
            del other
        keep = entry_filter(times, confirm, tuple(p for p in a.only_packs.split(",") if p))
    entry_audit = {}
    rows = sg.execute(book, names, bars, times, shadow, tapes, run_hours, refresh_s=max(0, int(a.refresh)), include_open=True, axis_coord=coordinator,
                      candidate_filter=keep, axis_pick=axis_pick, entry_audit=entry_audit, hourly_valid=not a.no_listing,
                      checkpoint=a.checkpoint or None,
                      checkpoint_sig=json.dumps({"replay": manifest, "args": {k: v for k, v in sorted(vars(a).items()) if k not in ("out", "checkpoint", "jobs", "eval_workers")},
                                                 "patch": os.environ.get("STAGE_OVERLAY_PATCH", "")}, sort_keys=True, default=str),
                      verdict_workers=sim_workers.safe_worker_count(int(a.eval_workers) if a.eval_workers else (os.cpu_count() or 1)),
                      verdict_checkpoint=(f"{a.out}.verdicts-" + hashlib.md5(json.dumps([manifest, {k: v for k, v in overlay.items() if k not in ("execAllSets", "execEnd")}], sort_keys=True, default=str).encode()).hexdigest()[:16]
                                          if a.out else ""))
    apply_portfolio_weights(book, overlay, rows, coordinator)
    if a.execution_cache:
        with open(a.execution_cache, 'wb') as stream:
            pickle.dump(dict(fingerprint=manifest, overlay=overlay, hours=run_hours, rows=rows,
                             axis='overlay' if a.axis_current else 'off'), stream)
    from exec_core import annotate_executions
    axis_high = float(overlay.get("axisRecoveryRatio", 1.2)) if a.axis_current and any(
        overlay.get("axis" + mode + "Enabled", mode == "Prev") for mode in ("Prev","Last","Cont","Pause")) else 1.
    annotate_executions((r for r in rows if "net" in r), axis_high=axis_high)
    trades = [r for r in rows if "net" in r and lo <= r["t_in"] < hi]
    open_at_end = [r for r in rows if r.get("open_at_end") and lo <= r["t_in"] < hi]
    by_id = {st.id: st for st in book.by_idx}
    trades.sort(key=lambda r: r["t_in"])
    for r in trades:
        st = by_id[r["set"]]
        for k in by_set_group[st.idx]:
            g = groups[k]
            g["ex_n"] += 1
            g["ex_net"] += r["net"]
            g["ex_gp"] += max(0.0, r["net"])
            g["ex_gl"] += max(0.0, -r["net"])
            g["ex_win"] += 1 if r["net"] > 0 else 0
            g.setdefault("ex_list", []).append(r["net"])

    def blocks(vals, size=50):
        """PF of consecutive blocks of `size` executed orders (the last, shorter block is left out)."""
        return [acc_pf(vals[i:i + size]) for i in range(0, len(vals) - size + 1, size)]
    def summary(k):
        g = groups[k]
        bl = blocks(g.get("ex_list") or [])
        return {"group": k[1], "sets": int(g["sets"]),
                "enough_base_samples_pct": round(100*g['full_base_evals']/g['set_evals'], 3) if a.stage_details and g['set_evals'] else None,
                "valid_pct": round(100.0 * g["valid_evals"] / g["set_evals"], 2) if g["set_evals"] else 0.0,
                "executable_pct": round(100.0 * g["executable_evals"] / g["set_evals"], 2) if g["set_evals"] else 0.0,
                "eff_pf": pf(g["in_gp"], g["in_gl"]), "eff_orders": int(g["in_n"]),
                "eff_gain": g["in_gp"], "eff_loss": g["in_gl"],
                "next8_pf": pf(g[f"n{nxt_ns[0]}_gp"], g[f"n{nxt_ns[0]}_gl"]), "next8_orders": int(g[f"n{nxt_ns[0]}_n"]),
                "next50_pf": pf(g[f"n{nxt_ns[1]}_gp"], g[f"n{nxt_ns[1]}_gl"]), "next50_orders": int(g[f"n{nxt_ns[1]}_n"]),
                "exec_pf": pf(g["ex_gp"], g["ex_gl"]), "orders": int(g["ex_n"]), "net_pct": round(100 * g["ex_net"], 2),
                "exec_gain": g["ex_gp"], "exec_loss": g["ex_gl"],
                "win_pct": round(100.0 * g["ex_win"] / g["ex_n"], 1) if g["ex_n"] else None,
                "blocks50_pf1": f"{sum(1 for x in bl if (x or 0) >= 1.0)}/{len(bl)}",
                "blocks50_min_pf": min((x for x in bl if x is not None), default=None),
                "min_n": int(g["min_n"]) if g["min_n"] < 1e9 else None,
                "next": {str(m): {"pf": pf(g[f"n{m}_gp"], g[f"n{m}_gl"]), "orders": int(g[f"n{m}_n"])} for m in nxt_ns}}

    def hourly():
        """Per simulated hour: the validation samples of that hour (valid share, effective PF, next-N PF) and the orders the
        execution opened in it (count, net, PF, wins)."""
        out_h = []
        for h in run_hours:
            ev = [e for e in evals if h <= e["t"] < h + 3600]
            tr = [r["net"] for r in trades if h <= r["t_in"] < h + 3600]
            out_h.append({"t": h, "valid_pct": round(sum(e["valid_pct"] for e in ev) / len(ev), 2) if ev else 0.0,
                          "executable_pct": round(sum(e["executable_pct"] for e in ev) / len(ev), 2) if ev else 0.0,
                          "eff_pf": ev[0]["eff_pf"] if ev else None, "next": ev[0]["next"] if ev else {},
                          "orders": len(tr), "net_pct": round(100 * sum(tr), 3), "exec_pf": acc_pf(tr),
                          "wins": sum(1 for x in tr if x > 0)})
        return out_h

    def daily():
        """One UTC day of executed entries: PF, orders, net, and the same figures by type, direction, TP step and symbol."""
        days = []
        if not trades and not run_hours:
            return days
        start = int(run_hours[0]) if run_hours else int(trades[0]["t_in"])
        end = int(run_hours[-1]) + 3600 if run_hours else int(trades[-1]["t_in"]) + 1
        day = start - (start % 86400)
        while day < end:
            nxt = day + 86400
            rows = [r for r in trades if day <= r["t_in"] < nxt]
            ev = [e for e in evals if day <= e["t"] < nxt]
            def bucket(key):
                groups_ = collections.defaultdict(list)
                for r in rows:
                    groups_[key(r)].append(r["net"])
                return [{"group": name, "orders": len(vals), "wins": sum(1 for x in vals if x > 0),
                         "exec_pf": acc_pf(vals), "net_pct": round(100 * sum(vals), 3)}
                        for name, vals in sorted(groups_.items(), key=lambda item: str(item[0]))]
            nets = [r["net"] for r in rows]
            days.append({
                "day": time.strftime("%Y-%m-%d", time.gmtime(day)),
                "t": float(day),
                "orders": len(nets),
                "wins": sum(1 for x in nets if x > 0),
                "exec_pf": acc_pf(nets),
                "net_pct": round(100 * sum(nets), 3),
                "valid_pct": round(sum(e["valid_pct"] for e in ev) / len(ev), 2) if ev else 0.0,
                "executable_pct": round(sum(e["executable_pct"] for e in ev) / len(ev), 2) if ev else 0.0,
                "by_type": bucket(lambda r: f"{r['pack']}/{r['kind']}"),
                "by_side": bucket(lambda r: "long" if by_id[r["set"]].side > 0 else "short" if by_id[r["set"]].side < 0 else "both"),
                "by_step": bucket(lambda r: by_id[r["set"]].step if r["set"] in by_id else r.get("step")),
                "by_symbol": bucket(lambda r: r["symbol"]),
            })
            day = nxt
        return days

    from hour_guard import native as hourly_guard_report
    core_trades = [r for r in trades if r["coreResults"]["qualified"]]
    available=int((run_hours[0]-max(times[s][0] for s in names))//60)
    out = {"entry_attempts":entry_audit, "prehistory":{"availableMinutes":available,"requestedMinutes":book.history_bars(),
                         "perStageMinutes":book.lookback,"complete":available>=book.history_bars()},
           "clock":{"signalSeconds":60,"validationSeconds":args_refresh,
                    "tp1to4":"tick bracket crossings when OHLCV matches; otherwise adverse-first 1m",
                    "tickMinutes":{s:sum(hasattr(b,"ticks") for b in bars[s]) for s in names}},
           "coreResults": {"scope": "prior simulated executed parents per Exec lane, symbol and side",
                          "orders": len(core_trades), "minTrades": 20, "minPF": 1.05,
                          "pf": acc_pf([r["net"] * r.get("vol", 1.0) for r in core_trades])},
           "window": f"last {a.last_hours} h" if a.last_hours else "sealed" if a.sealed else "development", "symbols": names, "sets": len(book.by_idx),
           "validation_scope": "Base only; executable_pct is the full Base/Main/Real/Exec grid" if book.stage_grid else "Base only; executable_pct is the separate full Base/Main/Real gate",
           "stage_last_n": book.stage_grid.settings() if book.stage_grid else None,
           "forward_cohort_scope": "earliest entries at or after each validation, ties by symbol; completed shadow trades only; overlapping and potentially incomplete cohorts",
           "execution_axis": "overlay settings" if a.axis_current else "off (parent control)",
           "stage_query": stage_index.provenance() if stage_index else {"implementation": "native"},
           "start_utc": lo, "end_utc": hi, "replay_fingerprint": manifest,
           'memory_storage':memory_accelerator.provenance() if memory_accelerator else {'implementation':'native unpacked reference'},
           "data_coverage": {"prehistory_hours": (lo - max(times[s][0] for s in names)) / 3600,
                             "common_last_open": end, "common_last_close": end+bar_seconds,
                             "complete_hour_end": hours[-1]+3600,
                             "partial_tail_seconds": end+bar_seconds-(hours[-1]+3600)},
           "hours": len(run_hours), "bar_seconds": bar_seconds, "gate": {"window": book.gate_window, "short": book.base_short, "main_n": book.main_n, "min": book.gate_min, "min_pf": book.min_pf,
                                              "real_n": book.realst_n, "max_ddt_h": book.max_ddt_h, "lookback_bars": book.lookback},
           "config": {"honor_tp_trail": book.hist_honor_tp, "exit_sets": book.exit_sets, "time_bars": book.hist_time_bars,
                      "scratch_bars": book.scratch_bars, "scratch_min_pct": round(book.scratch_min * 100, 3),
                      "cost_pct": book.cost_pct, "taker_fee_rate": book.replay_taker_fee_rate, "extra_indicators": list(book.ind_settings.get("extraIndicators") or [])},
           "auto_pf": {"enabled": book.grid_auto_enabled(), "fallback_by_range": book.pf_auto_defaults,
                       "sets_using_learned_last_hour": len(book.set_floor_auto), "sets_using_learned_by_hour": [e["learned_set_floors"] for e in evals]},
           "all": summary(("all", "all")),
           "halves": halves_report(trades),
           "types": [summary(k) for k in sorted(groups) if k[0] == "type"],
           "indications": [summary(k) for k in sorted(groups) if k[0] == "indication"],
           "configurations": [{**summary(('configuration', st.id)), 'pack': st.pack, 'kind': st.kind,
                               'side': st.side, 'step': st.step, 'sl_ratio': st.sl_ratio,
                               'price_sl_pct': st.price_sl_pct or None,
                               'trail': st.trail_key, 'trail_sl': st.trail_sl} for st in book.by_idx],
           "ranges": [summary(k) for k in sorted(groups) if k[0] == "range"],
           "sl": [summary(k) for k in sorted(groups) if k[0] == "sl"],
           "tpranges": [summary(k) for k in sorted(groups) if k[0] == "tprange"],
           "tpranges_all": [summary(k) for k in sorted(groups) if k[0] == "tprange_all"],
           "sides": [summary(k) for k in sorted(groups) if k[0] == "side"],
           "steps": [summary(k) for k in sorted(groups) if k[0] == "step"],
           "evaluations": evals,
           "sample_scope": ("Requested and available orders are summed lane slots, never independent fills. Full disjoint blocks of earlier closes per lane and parent. Stages report only lanes reached through a qualifying parent." if book.stage_grid else
                            "Full configured N on each Set's own earlier closes; independent of PF. Main population passes current Base PF; Real population passes Main PF. Partial-window admission can pass without a full N."),
           "stage_evaluations": stage_evals,
           "hour_guard_replay": hourly_guard_report(trades,run_hours),
           "hourly_scope": "entry cohorts: eventual returns grouped by entry hour; not realized hourly results",
           "hourly": hourly(),
           "daily_scope": "entry cohorts grouped by UTC day of the entry; executed PF is gains over losses of those orders",
           "daily": daily(),
           "settled_hourly_scope": "exit bar end: h < exit <= h+1h; held marks excluded; opened includes held entries",
           "settled_hourly": settlement_hours(trades, open_at_end, run_hours),
           "weighted_settled_hourly": settlement_hours(
               [{**r, "net": r["net"] * r.get("vol", 1.0)} for r in trades], open_at_end, run_hours),
           "volume_weighted": {"pf": acc_pf([r["net"] * r.get("vol", 1.0) for r in trades]),
                               "net_pct": 100 * sum(r["net"] * r.get("vol", 1.0) for r in trades),
                               "scope": "same executed parents weighted by entry volume; percent of one base notional, not account return"},
           "open_at_end": [{**{k: r[k] for k in ("t_in", "t_mark", "symbol", "set", "pack", "kind", "lane", "side", "entry", "mark")},
                            "exec_lane_id": r.get("execLaneId") or None,
                            "ends": list(r.get("ends") or ()),
                            "mark_net_pct": round(100 * r["mark_net"], 4)} for r in open_at_end],
           "closed_and_marked_pf": acc_pf([r["net"] for r in trades] + [r["mark_net"] for r in open_at_end]),
           "exits": dict(collections.Counter(r["reason"] for r in trades)),
           "trades": [{"t_in": r["t_in"], "t_out": r["t"], "symbol": r["symbol"], "set": r["set"], "pack": r["pack"],
                       "kind": r["kind"], "reason": r["reason"], "net_pct": round(100 * r["net"], 4), "lane": r.get("lane", ""),
                       "exec_lane_id": r.get("execLaneId") or None, "ends": list(r.get("ends") or ()),
                       "step": by_id[r["set"]].step, "sl_ratio": by_id[r["set"]].sl_ratio, "trail": by_id[r["set"]].trail_key,
                       "coreResults": r["coreResults"],
                       "volume_multiple": r.get("vol", 1.0),
                       "weighted_net_pct": round(100 * r["net"] * r.get("vol", 1.0), 6),
                       "tp_range": tp_range_name(by_id[r["set"]]), "side": int(r["tr"]["dir"])} for r in trades]}
    if a.step_settlements:
        from step_settlements import step_settlements, core_by_lane
        real_sets = {}
        out["step_settlements"] = step_settlements(sg, book, tapes, run_hours, trades, real_sets=real_sets)
        out["core_by_lane"] = core_by_lane(trades, real_sets)
        out["post_real_by_set"] = real_sets
    out["signal_coverage"] = [{"pack": pack,
        "signals": sum(sum(int(d != 0 and shadow[s][2][pack][i] >= book.entry_conf) for i, d in enumerate(shadow[s][1][pack]) if lo <= times[s][i] + bar_seconds < hi) for s in names),
        "symbols_signaling": sum(any(d and shadow[s][2][pack][i] >= book.entry_conf for i, d in enumerate(shadow[s][1][pack]) if lo <= times[s][i] + bar_seconds < hi) for s in names),
        "shadow_closes": sum(sum(lo < times[s][xi]+bar_seconds <= hi for xi in shadow[s][3][st.idx][1]) for st in book.by_idx if st.pack == pack for s in names)}
        for pack in book.packs]
    out["runtime"] = {"elapsed_s": round(time.time() - t0, 3), "jobs": a.jobs,
                      "parent_peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
                      "max_child_peak_rss_mib": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024}
    hdr = (f"{'group':40s} {'sets':>5s} {'valid%':>7s} {'effPF':>6s} {'next8PF':>7s} {'next50PF':>8s} {'execPF':>6s} {'orders':>6s} "
           f"{'net%':>8s} {'win%':>5s} {'blk50>=1':>8s} {'minN':>4s}")

    def line(r):
        return (f"{r['group'][:40]:40s} {r['sets']:>5d} {r['valid_pct']:>7.2f} {r['eff_pf']!s:>6s} {r['next8_pf']!s:>7s} {r['next50_pf']!s:>8s} "
                f"{r['exec_pf']!s:>6s} {r['orders']:>6d} {r['net_pct']:>8.2f} {r['win_pct']!s:>5s} {r['blocks50_pf1']:>8s} {r['min_n']!s:>4s}")
    print(hdr)
    print(line(out["all"]))
    for r in out["types"]:
        print(line(r))
    print("-- ranges")
    for r in out["ranges"]:
        if r["orders"] or r["valid_pct"]:
            print(line(r))
    print("-- TP ranges (all packs)")
    for r in out["tpranges_all"]:
        print(line(r))
    print("-- exits", out["exits"])
    if a.trades:
        print("-- trades (entry UTC, symbol, Set, kind, exit reason, net %)")
        for r in out["trades"]:
            print(f"{time.strftime('%m-%d %H:%M', time.gmtime(r['t_in']))}  {r['symbol']:14s} {r['set']:38s} {r['kind']:5s} "
                  f"{r['reason']:8s} {r['net_pct']:+.4f}")
    vmin = [x["min_n"] for x in evals if x["valid"]]
    print(f"-- last-N: fewest gate-window orders behind a validation {min(vmin) if vmin else None} (gate minimum {book.gate_min})")
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        output_path = a.out if a.out.endswith('.json') else a.out + '.json'
        with open(output_path, 'w') as stream:
            json.dump(out, stream, indent=1)
    print(f"done [{time.time() - t0:.0f}s]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
