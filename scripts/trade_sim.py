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
                    [--refresh 0] [--eval-every 600] [--trades]
"""
from __future__ import annotations

import argparse
from pathlib import Path
import bisect
import collections
import heapq
from array import array
import json
import hashlib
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


def complete_report_hours(start, last_open):
    """Only whole hours whose closing minute exists in every input symbol."""
    first=((int(start)+3599)//3600)*3600
    last_end=((int(last_open)+60)//3600)*3600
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

    def __init__(self, names, times, shadow, cost):
        self.names, self.times, self.shadow, self.cost = sorted(names), times, shadow, cost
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
        if count <= 0:
            return []
        pending=[];views=self._views(idx)
        for order, name in enumerate(self.names):
            entries, _exits, _returns=self.shadow[name][3][idx]
            view=views[name];ordered_entries=view[1]if view else entries
            first_bar=bisect.bisect_left(self.times[name],now-60)
            k=bisect.bisect_left(ordered_entries,first_bar)
            if k<len(entries):
                original=view[0][k]if view else k
                heapq.heappush(pending,(self.times[name][entries[original]]+60,order,original,k))
        values=[]
        while pending and len(values)<count:
            _entry,order,original,k=heapq.heappop(pending);name=self.names[order]
            entries,_exits,returns=self.shadow[name][3][idx]
            values.append(returns[original]-self.cost)
            k+=1
            if k<len(entries):
                view=views[name];original=view[0][k]if view else k
                heapq.heappush(pending,(self.times[name][entries[original]]+60,order,original,k))
        return values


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


SLOT_GROUPS = {"family": lambda pack: pack.split("~")[0], "pack": lambda pack: pack}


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
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--symbols", type=int, default=20)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--eval-workers", type=int, default=0, help="forked workers for the hourly gate pass (0 = every CPU, 1 = in process)")
    ap.add_argument("--out", default="")
    ap.add_argument("--sealed", action="store_true", help="read the sealed window (finalists only, once)")
    ap.add_argument("--patch", default="", help="overlay patch: JSON object or a path to a JSON file")
    ap.add_argument("--refresh", type=int, default=0, help="seconds between gate evaluations of the execution; 0 = per order")
    ap.add_argument("--eval-every", type=int, default=600, help="seconds between the listing's validation samples")
    ap.add_argument("--last-hours", type=int, default=0, help="simulate only the last N hours of the data (a report window)")
    ap.add_argument("--trades", action="store_true", help="print every executed position")
    ap.add_argument("--stage-details", action="store_true", help="export each hourly last-N stage by type and TP range")
    ap.add_argument("--execution-cache", default="", help="trusted local detailed executed parents, for independent strategy comparisons")
    ap.add_argument("--axis-current", action="store_true", help="apply the overlay's Axis rules to every entry, as live")
    ap.add_argument('--native-memory',action='store_true',help='use the original unpacked consumers as a reference')
    query_mode = ap.add_mutually_exclusive_group()
    query_mode.add_argument("--indexed-stage", dest="indexed_stage", action="store_true", default=True,
                           help="use exact causal prefix indexing (default); native fallback on context expiry")
    query_mode.add_argument("--native-stage", dest="indexed_stage", action="store_false",
                           help="use uncached native stage queries for independent comparison")
    ap.add_argument("--cache-shared", default="", help="overlay keys that act only after the replay (e.g. execGateN, configGate*): left out of the cache "
                    "fingerprint, so arms that differ only in them share one replay; the tapes do not read them")
    ap.add_argument("--confirm-cache", default="",
                    help="signal confirmation (opt-in study): a trusted replay cache whose signals confirm each entry (see --confirm-packs)")
    ap.add_argument("--confirm-packs", default="indications,general", help="comma list of packs in --confirm-cache that may confirm")
    ap.add_argument("--confirm-window", type=int, default=5, help="minutes, the entry bar included, in which a confirming signal must have fired")
    ap.add_argument("--only-packs", default="", help="comma list of pack name prefixes; only their Sets may open (verdicts are unchanged)")
    ap.add_argument("--independent", choices=["family", "pack"], default="",
                    help="opt-in: each family (or pack) holds its own position per symbol and direction; default: one over all, as the engine does")
    ap.add_argument("--no-listing", action="store_true",
                    help="skip the hourly validation listing (valid %%, effective PF, next-N); the executed positions are the same")
    ap.add_argument("--next", default="", help="extra next-N order windows after a validation, e.g. 15,25 (next_pf in the JSON)")
    a = ap.parse_args()
    args_refresh = max(60, min(3600, int(a.eval_every)))
    if a.patch:
        try:
            patch = json.loads(a.patch if a.patch.lstrip().startswith('{') else Path(a.patch).read_text())
            if not isinstance(patch, dict):
                raise ValueError('patch must be a JSON object')
        except (OSError, ValueError) as exc:
            ap.error(f'invalid overlay patch: {exc}')
        os.environ["STAGE_OVERLAY_PATCH"] = json.dumps(patch)
    import stage_eval as sg  # noqa: E402  (reads STAGE_OVERLAY_PATCH)
    import replay_cache  # noqa: E402
    from position_cost import MIN_VALIDATION_N, cost_as_frac  # noqa: E402
    t0 = time.time()
    print('Loading replay configuration', flush=True)
    book = sg.make_book()
    # hold Auto is modelled: stage_eval.build_hold_auto takes each Set's tape from the engine's own lane with the hold chosen from earlier orders
    names = sorted(f[:-5] for f in os.listdir(a.data) if f.endswith("-USDT.json"))[:a.symbols]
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
    future_tapes = FutureEntryTapes(names, times, shadow, cf)
    start = max(times[s][0] for s in names) + book.lookback * 60
    end = min(times[s][-1] for s in names)
    hours = complete_report_hours(start,end)
    if not hours:
        raise ValueError("No complete report hour remains after prehistory")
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
    slots = [h + k * args_refresh for h in run_hours for k in range(max(1, 3600 // args_refresh))]
    def evaluate_slots(slot_list, groups, numbers=None):
        evals, stage_evals = [], []
        auto = sg.AutoFloors(book, tapes)            # Auto floors per TP step, re-learned every hour from the orders closed before it (as the engine)
        for now in slot_list:
            auto.apply(book, now)
            hv = collections.defaultdict(float)
            stage_rows = collections.defaultdict(lambda: collections.defaultdict(float))
            for st in book.by_idx:
                # Effective Base PF must describe Base-passing Sets, independently
                # of whether their later Main/Real windows already pass.
                if a.stage_details and book.stage_grid:
                    sg.grid_at(book, tapes, st, now)       # the detail rows need the streams: query them first, the gate below reuses this result
                ok, key, n, gpf = sg.gate_base(book, tapes, st, now, coordinate=False)
                keys = by_set_group[st.idx]
                for k in keys:
                    groups[k]["set_evals"] += 1
                if a.stage_details and book.stage_grid:
                    result = sg.grid_at(book, tapes, st, now)
                    counts = result.counts
                    for key in keys:
                        groups[key]["full_base_evals"] += bool(counts[0].sample_full)
                    for depth, (stage, lane) in enumerate(zip(sg.STAGES, counts)):
                        if not lane.evaluated:
                            continue
                        for dimension, group in keys:
                            if dimension not in ("all", "indication", "type", "tprange", "side", "step"):
                                continue
                            sr = stage_rows[(dimension, group, stage)]
                            sr["evaluated"] += lane.evaluated
                            sr["passed"] += lane.qualified
                            sr["samples_full"] += lane.sample_full
                            sr["samples_insufficient"] += lane.evaluated - lane.sample_full
                            sr["gp"] += lane.gain
                            sr["gl"] += lane.loss
                            sr["orders"] += lane.orders
                            if depth < len(result.post_evidence):
                                post = result.post_evidence[depth]
                                sr["post_gp"] += post.gain
                                sr["post_gl"] += post.loss
                                sr["post_orders"] += post.count
                            if depth == 0 and ok:
                                base = result.validated_base
                                sr["validated_base_gp"] += base.gain
                                sr["validated_base_gl"] += base.loss
                                sr["validated_base_orders"] += base.count
                elif a.stage_details:
                    readiness = {}
                    figures = sg.window_figures(book, tapes, st, now, samples=readiness)
                    for key in keys:
                        groups[key]['full_base_evals'] += bool(readiness.get('baseLong', {}).get('full'))
                    for stage, value in figures.items():
                        if value is None:
                            continue
                        passed, gain, loss, count = value
                        for dimension, group in keys:
                            if dimension not in ("all", "indication", "type", "tprange", "side", "step"):
                                continue
                            sr = stage_rows[(dimension, group, stage)]
                            sr["evaluated"] += 1
                            sr["passed"] += bool(passed)
                            sample = readiness.get(stage)
                            if sample:
                                sr["samples_full"] += sample["full"]
                                sr["samples_insufficient"] += not sample["full"]
                                sr["requested_orders"] += sample["requested"]
                                sr["available_orders"] += min(sample["available"], sample["requested"])
                            if passed:
                                sr["gp"] += gain
                                sr["gl"] += loss
                                sr["orders"] += count
                if not ok:
                    continue
                executable = bool(sg.gate_metrics(book, tapes, st, now)[0])
                hv["executable"] += executable
                if book.stage_grid:
                    base = sg.grid_at(book, tapes, st, now, streams=False).counts[0]
                    gp, gl, evidence_n = base.gain, base.loss, base.orders
                else:
                    _tx, _te, pp = tapes.window(st.idx, now, sg.evidence_s(book), book.win(st).base_long)
                    gp = sum(x - cf for x in pp if x - cf > 0)
                    gl = -sum(x - cf for x in pp if x - cf < 0)
                    evidence_n = len(pp)
                # A trade already open at validation was not admitted by that
                # decision. Select the earliest later entries rather than the
                # first closes, with stable symbol order when entries share a minute.
                future = future_tapes.window(st.idx, now, max(nxt_ns))
                nxt = {m: future[:m] for m in nxt_ns}
                for k in keys:
                    g = groups[k]
                    g["valid_evals"] += 1
                    g["executable_evals"] += executable
                    g["in_gp"] += gp
                    g["in_gl"] += gl
                    g["in_n"] += evidence_n
                    for m, v in nxt.items():
                        g[f"n{m}_gp"] += sum(x for x in v if x > 0)
                        g[f"n{m}_gl"] += -sum(x for x in v if x < 0)
                        g[f"n{m}_n"] += len(v)
                    g["min_n"] = min(g["min_n"], n)
                hv["valid"] += 1
                for m, v in nxt.items():
                    hv[f"n{m}_gp"] += sum(x for x in v if x > 0)
                    hv[f"n{m}_gl"] += -sum(x for x in v if x < 0)
                hv["in_gp"] += gp
                hv["in_gl"] += gl
                hv["min_n"] = n if not hv.get("min_n") else min(hv["min_n"], n)
            evals.append({"t": now, "valid": int(hv["valid"]), "valid_pct": round(100.0 * hv["valid"] / len(book.by_idx), 2),
                          "learned_set_floors": len(book.set_floor_auto),
                          "executable": int(hv["executable"]), "executable_pct": round(100.0 * hv["executable"] / len(book.by_idx), 2),
                          "eff_pf": pf(hv["in_gp"], hv["in_gl"]), "min_n": int(hv.get("min_n") or 0),
                          "next": {str(m): pf(hv[f"n{m}_gp"], hv[f"n{m}_gl"]) for m in nxt_ns}})
            for (dimension, group, stage), sr in sorted(stage_rows.items()):
                stage_evals.append({"t": now, "dimension": dimension, "group": group, "stage": stage,
                                    "evaluated": int(sr["evaluated"]), "passed": int(sr["passed"]),
                                    "passed_pct": round(100 * sr["passed"] / sr["evaluated"], 3),
                                    "selection_pf": pf(sr["gp"], sr["gl"]), "orders": int(sr["orders"]),
                                    "samples_full": int(sr["samples_full"]),
                                    "samples_insufficient": int(sr["samples_insufficient"]),
                                    "enough_samples_pct": round(100 * sr["samples_full"] / sr["evaluated"], 3),
                                    "requested_orders": int(sr["requested_orders"]),
                                    "available_orders": int(sr["available_orders"]),
                                    **({"post_paper": sg.se.stage_grid.Evidence(
                                        int(sr["post_orders"]), sr["post_gp"], sr["post_gl"]).report()}
                                       if book.stage_grid else {}),
                                    **({"validated_base_paper": sg.se.stage_grid.Evidence(
                                        int(sr["validated_base_orders"]), sr["validated_base_gp"], sr["validated_base_gl"]).report()}
                                       if book.stage_grid and stage == "base" else {}),
                                    "gain": sr["gp"], "loss": sr["gl"]})
            number = numbers[len(evals) - 1] if numbers else len(evals)
            print(f"evaluation {number}/{len(slots)} Base={int(hv['valid'])} {'Exec' if book.stage_grid else 'Real'}={int(hv['executable'])}", flush=True)
        return evals, stage_evals

    evals, stage_evals = [], []
    listed = [] if a.no_listing else slots
    workers = max(1, min(int(a.eval_workers) if a.eval_workers else (os.cpu_count() or 1), len(listed)))
    if listed and workers > 1 and hasattr(os, "fork"):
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
        merged = []
        for pid, r in pipes:
            with os.fdopen(r, "rb") as stream:
                data = stream.read()
            _, status = os.waitpid(pid, 0)
            if status or not data:
                try:
                    _result, _groups, error = pickle.loads(data)
                except Exception:
                    error = None
                exit_code = os.waitstatus_to_exitcode(status) if status else "unknown"
                detail = f": {error}" if error else ""
                raise RuntimeError(f"evaluation worker for slot {offset} failed (exit {exit_code}){detail}")
            result, child_groups, error = pickle.loads(data)
            if error:
                raise RuntimeError(f"evaluation worker for slot {offset} failed: {error}")
            merged.append((result, child_groups))
        for (ev, sev), child_groups in merged:
            evals += ev
            stage_evals += sev
        evals.sort(key=lambda e: e["t"])                     # stable: rows of one slot keep their order
        stage_evals.sort(key=lambda e: e["t"])
        for (ev, sev), child_groups in merged:
            for k, v in child_groups.items():
                g = groups[k]
                for field, value in v.items():
                    if field == "min_n":
                        g[field] = min(g[field], value)
                    elif field != "sets":
                        g[field] += value
        sg.AutoFloors(book, tapes).apply(book, slots[-1])      # leave the book in the state the last hour's pass leaves it in
    elif listed:
        evals, stage_evals = evaluate_slots(listed, groups)
    else:
        sg.AutoFloors(book, tapes).apply(book, slots[-1])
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
    slot_group = SLOT_GROUPS.get(a.independent)
    rows = sg.execute(book, names, bars, times, shadow, tapes, run_hours, slot_group=slot_group, refresh_s=max(0, int(a.refresh)), include_open=True, axis_coord=coordinator,
                      candidate_filter=keep, axis_pick=axis_pick, verdict_workers=max(1, int(a.eval_workers) if a.eval_workers else (os.cpu_count() or 1)),
                      verdict_checkpoint=(f"{a.out}.verdicts-" + hashlib.md5(json.dumps([manifest, overlay], sort_keys=True, default=str).encode()).hexdigest()[:16]
                                          if a.out else ""))
    apply_portfolio_weights(book, overlay, rows, coordinator)
    if a.execution_cache:
        with open(a.execution_cache, 'wb') as stream:
            pickle.dump(dict(fingerprint=manifest, overlay=overlay, hours=run_hours, rows=rows,
                             axis='overlay' if a.axis_current else 'off'), stream)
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

    out = {"window": f"last {a.last_hours} h" if a.last_hours else "sealed" if a.sealed else "development", "symbols": names, "sets": len(book.by_idx),
           "validation_scope": "Base only; executable_pct is the full Base/Main/Real/Exec grid" if book.stage_grid else "Base only; executable_pct is the separate full Base/Main/Real gate",
           "stage_last_n": book.stage_grid.settings() if book.stage_grid else None,
           "forward_cohort_scope": "earliest entries at or after each validation, ties by symbol; completed shadow trades only; overlapping and potentially incomplete cohorts",
           "execution_axis": "overlay settings" if a.axis_current else "off (parent control)",
           "stage_query": stage_index.provenance() if stage_index else {"implementation": "native"},
           "start_utc": lo, "end_utc": hi, "replay_fingerprint": manifest,
           'memory_storage':memory_accelerator.provenance() if memory_accelerator else {'implementation':'native unpacked reference'},
           "data_coverage": {"prehistory_hours": (lo - max(times[s][0] for s in names)) / 3600,
                             "common_last_open": end, "common_last_close": end+60,
                             "complete_hour_end": hours[-1]+3600,
                             "partial_tail_seconds": end+60-(hours[-1]+3600)},
           "hours": len(run_hours), "gate": {"window": book.gate_window, "short": book.base_short, "main_n": book.main_n, "min": book.gate_min, "min_pf": book.min_pf,
                                              "real_n": book.realst_n, "max_ddt_h": book.max_ddt_h, "lookback_bars": book.lookback},
           "config": {"honor_tp_trail": book.hist_honor_tp, "exit_sets": book.exit_sets, "time_bars": book.hist_time_bars,
                      "scratch_bars": book.scratch_bars, "scratch_min_pct": round(book.scratch_min * 100, 3),
                      "cost_pct": book.cost_pct, "extra_indicators": list(book.ind_settings.get("extraIndicators") or [])},
           "auto_pf": {"enabled": book.grid_auto_enabled(), "fallback_by_range": book.pf_auto_defaults,
                       "sets_using_learned_last_hour": len(book.set_floor_auto), "sets_using_learned_by_hour": [e["learned_set_floors"] for e in evals]},
           "all": summary(("all", "all")),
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
           "sample_scope": ("Full disjoint blocks of earlier closes per lane and parent. Stages report only lanes reached through a qualifying parent." if book.stage_grid else
                            "Full configured N on each Set's own earlier closes; independent of PF. Main population passes current Base PF; Real population passes Main PF. Partial-window admission can pass without a full N."),
           "stage_evaluations": stage_evals,
           "hourly_scope": "entry cohorts: eventual returns grouped by entry hour; not realized hourly results",
           "hourly": hourly(),
           "settled_hourly_scope": "exit bar end: h < exit <= h+1h; held marks excluded; opened includes held entries",
           "settled_hourly": settlement_hours(trades, open_at_end, run_hours),
           "weighted_settled_hourly": settlement_hours(
               [{**r, "net": r["net"] * r.get("vol", 1.0)} for r in trades], open_at_end, run_hours),
           "volume_weighted": {"pf": acc_pf([r["net"] * r.get("vol", 1.0) for r in trades]),
                               "net_pct": 100 * sum(r["net"] * r.get("vol", 1.0) for r in trades),
                               "scope": "same executed parents weighted by entry volume; percent of one base notional, not account return"},
           "open_at_end": [{**{k: r[k] for k in ("t_in", "t_mark", "symbol", "set", "pack", "kind", "lane", "side", "entry", "mark")},
                            "exec_lane_id": r.get("execLaneId") or None,
                            "mark_net_pct": round(100 * r["mark_net"], 4)} for r in open_at_end],
           "closed_and_marked_pf": acc_pf([r["net"] for r in trades] + [r["mark_net"] for r in open_at_end]),
           "exits": dict(collections.Counter(r["reason"] for r in trades)),
           "trades": [{"t_in": r["t_in"], "t_out": r["t"], "symbol": r["symbol"], "set": r["set"], "pack": r["pack"],
                       "kind": r["kind"], "reason": r["reason"], "net_pct": round(100 * r["net"], 4), "lane": r.get("lane", ""),
                       "exec_lane_id": r.get("execLaneId") or None,
                       "step": by_id[r["set"]].step, "sl_ratio": by_id[r["set"]].sl_ratio, "trail": by_id[r["set"]].trail_key,
                       "volume_multiple": r.get("vol", 1.0),
                       "weighted_net_pct": round(100 * r["net"] * r.get("vol", 1.0), 6),
                       "tp_range": tp_range_name(by_id[r["set"]]), "side": int(r["tr"]["dir"])} for r in trades]}
    out["signal_coverage"] = [{"pack": pack,
        "signals": sum(sum(int(d != 0 and shadow[s][2][pack][i] >= book.entry_conf) for i, d in enumerate(shadow[s][1][pack]) if lo <= times[s][i] + 60 < hi) for s in names),
        "symbols_signaling": sum(any(d and shadow[s][2][pack][i] >= book.entry_conf for i, d in enumerate(shadow[s][1][pack]) if lo <= times[s][i] + 60 < hi) for s in names),
        "shadow_closes": sum(sum(lo < times[s][xi]+60 <= hi for xi in shadow[s][3][st.idx][1]) for st in book.by_idx if st.pack == pack for s in names)}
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
