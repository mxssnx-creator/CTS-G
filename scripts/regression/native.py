"""The native kernels (server/pulse/native/ctsfast.c) give the same bits as the Python they stand in for, and the engine runs without them; owner 2026-12-24."""
import os
import random
import subprocess
import sys
import tempfile

from common import PULSE, ROOT
import fastcore
import indication_extra
import indication_lib as lib
import set_engine as se
import signal_sources
import stage_grid as g
from pause_scope import book, walk


def both(fn):
    """fn() with the kernels and without them."""
    fast = fn()
    with fastcore.python_only():
        slow = fn()
    return fast, slow


def scans():
    b = book(stratSignals=False, exitIgnoreTp=True, trailTimeExit=False)
    diff = orders = lanes = 0
    for seed in (1, 2):
        bars = [[o, h * 1.05, lo * .95, *rest] if k % 37 == 0 else [o, h, lo, *rest] for k, (o, h, lo, *rest) in enumerate(walk(1500, seed))]      # some bars touch stop and target
        n, rng = len(bars), random.Random(seed)
        dirs = [rng.choice((1, -1)) if rng.random() < .2 else 0 for _ in bars]
        confs = [1.0] * n
        cands = {s: [i for i in range(60, n) if dirs[i] and s in (0, dirs[i])] for s in (0, 1, -1)}
        t0 = 1_700_000_040.0
        for scratch in (se.SCRATCH_NEVER, 10):
            cfg = {"entry_conf": .5, "time_bars": 240, "scratch_bars": scratch, "scratch_min": .0016, "cooldown": 3, "cost_pct": b.cost_pct, "honor_tp": True,
                   "trail_armed_free": scratch == 10, "trail_on_close": seed == 2}
            for st in b.by_idx[::29]:
                rows = [(t0 + 60.0 * k, rng.gauss(0, .003)) for k in range(100, n, 9)]
                other = [(t + 60.0 * rng.randint(0, 5), rng.gauss(0, .003)) for t, _ in rows]
                other.sort()
                pre = [([t for t, _ in r], *se.prefix_sums([v for _, v in r])) for r in (rows, other)]
                choice = lambda: se.BarChoice([(0, rows), (17, other)], pre, t0, 20, 1, 1.02, 3600.0)
                own_hold = rng.choice((0, 9, 45))

                def one():
                    out = []
                    for sel, hold in ((None, None), (choice(), None), (choice(), choice())):
                        lane = se.SetLane(st, "X-USDT")
                        lane.pause, lane.pause_loss, lane.hold = 4, 6, own_hold
                        if sel is not None:
                            lane.choose_loss = choice()
                        got = lane.scan(60, n, bars, dirs, confs, True, cfg, cands[st.side], se.BarIndex(bars), select_pause=sel, select_hold=hold)
                        out.append((got, lane.open, lane.cool))
                    return out
                x, y = both(one)
                lanes += 1
                orders += sum(len(o[0]) for o in x)
                diff += x != y
    return diff, orders, lanes


def indicators():
    rng, bad, calls = random.Random(5), [], 0
    for n in (1, 2, 5, 9, 40, 96, 310):
        rows = [list(r) for r in walk(n, n)]
        for r in rows:
            r[4] = rng.choice((0.0, rng.random() * 1e6))
        closes = [r[3] for r in rows]
        tests = {**{f"{f.__name__}{p}": (lambda f=f, p=p: list(f(list(closes), p))) for f in (lib._ema, lib._wma, lib._rsi) for p in (2, 5, 14, 50)},
                 **{f"src{p}": (lambda p=p: [repr(v) for v in signal_sources.ema([float("nan")] * 2 + closes, p)]) for p in (1, 9, 26)},
                 **{f"{fn.__name__}{p}": (lambda fn=fn, p=p: fn(lib._AggregatedBars(rows), p)) for fn in (lib.f_adx, lib.f_kama, lib.f_supertrend) for p in (5, 14)},
                 "tr": lambda: list(lib._tr(lib._AggregatedBars(rows))),
                 **{f"agg{m}": (lambda m=m: indication_extra._aggregate_rows(rows, m) if fastcore.lib is None else fastcore.lib.aggregate(rows, 0, m)) for m in (3, 5, 15)}}
        for name, fn in tests.items():
            def fresh(fn=fn):
                lib._tls.memo = {}
                lib.clear_vector_memo()
                try:
                    return fn()
                except (IndexError, ZeroDivisionError) as exc:
                    return type(exc).__name__
            x, y = both(fresh)
            calls += 1
            if x != y:
                bad.append((n, name))
    return bad, calls


def grids():
    diff, queries, ready, kinds = [], 0, 0, set()
    settings = {"enabled": True, "base": {"long": [10, 20], "short": [4, 6]}, "main": {"short": [4, 8]}, "real": {"short": [4, 8]}, "exec": {"short": [4]}}
    for seed in range(16):
        rng = random.Random(seed)
        # half of the grids switch blocks off (size 0) and add lanes with a long window only: a block that is off asks nothing
        off = {**settings, "base": {"long": [0, 10, 20], "short": [0, 6], "last": [0, 2], "longOnly": False}, "main": {"short": [4], "last": [2], "longOnly": True},
               "real": {"short": [0, 8], "last": [0, 3]}, "exec": {"short": [4], "last": [0]}}
        grid, n, t, rows = g.StageGrid.from_settings(off if seed // 4 % 2 else settings), rng.choice((70, 160)), 0.0, []
        target, wins = rng.choice((.002, .01)), rng.choice((.62, .75, .9))
        for _ in range(n):
            t += 300.0 * rng.randint(1, 6)
            v = (target - .0012 if rng.random() < wins else -.006) if seed % 3 else abs(rng.gauss(0, .004)) + 1e-6 if seed % 2 else rng.gauss(.001, .003)
            rows.append((t, t - 60.0 * rng.randint(1, 200), v))
        limit, consistency, mode = rng.choice((3600.0, 14400.0)), rng.choice((0.0, 1.02)), seed % 4
        risk = None if mode == 0 else (lambda *a: False) if mode == 3 and seed % 8 == 3 else (
            lambda ts, v, gp, lp, at, e, s: se._base_tail_ok(ts, v, gp, lp, at, e, s, limit, consistency))
        never = mode == 3 and seed % 8 == 3
        auto = g.WindowAuto(rng.choice((1.08, 1.2)), 6, tuple(round(1 + .02 * k, 2) for k in range(1, 14)), .05, rng.choice((0.0, .6)), rng.choice((0, 12, 25)))
        extra = {"window_auto": auto, "stage_increase": rng.choice((0.0, .1)), "stage_cap": 1.27, "base_floor_cap": rng.choice((None, 1.05)), "block_pf": (0.0, 1.0, 1.1)[seed % 3]}
        kinds.add((mode, auto.refit_every > 0, extra["stage_increase"] > 0, extra["base_floor_cap"] is not None))
        times = sorted(float(int(rng.uniform(rows[n // 2][0], rows[-1][0] + 7200))) for _ in range(2)) + [rows[-n // 5][0], rows[-1][0]]           # also at the very second of a close

        def one():
            out = []
            h = g.StageHistory(grid, *zip(*rows), 36 * 3600.0, lambda _: 1.12, risk, **extra)
            h.max_dd_s, h.risk_rule = (limit if risk else None), (() if never else (limit, consistency))
            for k, now in enumerate(times):
                r = h.evaluate(now, streams=k % 2 == 0, limit=(None, 12)[k // 2])
                out.append((r, None if never else h._slot[1:3]))
            return out
        x, y = both(one)
        queries += len(x)
        ready += sum(r.ready for r, _ in x)
        if x != y:
            diff.append(seed)
    return diff, queries, ready, len(kinds)


def loader():
    """Off by its switch, without a compiler and with a source that does not compile: Python runs, nothing fails."""
    code = "import fastcore, indication_lib as l; print(fastcore.lib is None, fastcore.why[:40], round(l._ema([1.0, 2.0, 4.0], 3)[-1], 6))"
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name, env in (("off", {"CTSG_NATIVE": "0"}), ("no-compiler", {"PATH": "/nonexistent", "CTSG_NATIVE_DIR": tmp}),
                          ("unwritable", {"CTSG_NATIVE_DIR": "/proc/none"})):
            r = subprocess.run([sys.executable, "-B", "-c", code], cwd=PULSE, env={**os.environ, **env}, capture_output=True, text=True, timeout=60)
            out[name] = (r.stdout.split() or [r.stderr[-200:]])
    return out


def missing():
    """Without a compiler the kernels cannot be compared; with one they have to load."""
    cc = any(os.access(os.path.join(p, "cc"), os.X_OK) for p in os.environ.get("PATH", "").split(":"))
    return None if fastcore.lib is not None else (not cc or os.environ.get("CTSG_NATIVE") == "0", f"not loaded: {fastcore.why}")


def runs_without():
    out = loader()
    return all(v[0] == "True" and v[-1] == "2.75" for v in out.values()), str(out)


def learners_equal():
    """The Auto floors' training pairs and the SL range sums: the same bits from C and Python, exact ties and tiny leftovers included."""
    if missing():
        return missing()
    import auto_set_pf
    rng, bad, pairs = random.Random(11), [], 0
    for case in range(200):
        t, rows = 0.0, []
        for _ in range(rng.choice((0, 3, 30, 200))):
            t += rng.choice((0.0, 60.0, 300.0))
            rows.append((t, t - 60.0 * rng.randint(0, 90), rng.choice((0.0, .01, -.01, 1e-14, -1e-14, rng.gauss(0, .01)))))
        cols = [list(c) for c in zip(*rows)] or [[], [], []]
        by = {r / 4: [rng.gauss(0, .01) for _ in range(rng.randint(0, 40))] for r in range(1, rng.randint(2, 8))}

        def one():
            m = auto_set_pf.RollingFloors(*cols, rng_prev, 6, 1.1, (1.02, 1.2, 1.4), .05, .6)
            return m.closes.tolist(), m._entry_pfs.tolist(), m._net_returns.tolist(), se.learn_sl_range(by, 5, .05)
        rng_prev = rng.choice((1, 5, 10))
        x, y = both(one)
        pairs += len(x[0])
        if x != y:
            bad.append(case)
    return not bad and pairs > 1000, f"200 tapes, {pairs} training pairs, 200 SL ranges; differing {bad[:3]}"


def workers_fit():
    """Simulator workers: as many as the memory holds at the measured size, the old 8 GB a worker without the kernels, never none."""
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import sim_workers as sw
    gb, keep = 1024 ** 3, (sw.memory_limit_bytes, sw.resident_bytes, os.cpu_count)
    try:
        os.cpu_count = lambda: 8
        got = []
        for limit, used in ((16, 1), (16, 4), (4, 1)):
            sw.memory_limit_bytes, sw.resident_bytes = (lambda v=limit: v * gb), (lambda v=used: v * gb)
            python = fastcore.python_only()
            got.append(sw.safe_worker_count(8))
            with python:
                got.append(sw.safe_worker_count(8))
    finally:
        sw.memory_limit_bytes, sw.resident_bytes, os.cpu_count = keep
    return got == ([1] * 6 if fastcore.lib is None else [6, 1, 1, 1, 1, 1]), f"workers native / Python at 16 GB (1 and 4 GB parent) and 4 GB: {got}"


def scans_equal():
    if missing():
        return missing()
    diff, orders, lanes = scans()
    return diff == 0 and orders > 5000, f"{lanes} lanes x 3 pause/hold forms, {orders} orders, lanes differing {diff}"


def indicators_equal():
    if missing():
        return missing()
    bad, calls = indicators()
    return not bad and calls > 100, f"{calls} comparisons, differing {bad[:6]}"


def grids_equal():
    if missing():
        return missing()
    diff, queries, ready, kinds = grids()
    return (not diff and ready > 5 and kinds > 8,
            f"{queries} queries ({ready} ready, {kinds} rule combinations): counts, path, evidence, streams, floors, validity; seeds differing {diff}")


MANY_PATHS = """
import random, stage_grid as g
rng, t, m, rows = random.Random(3), 0.0, 0.0, []
for _ in range(1200):
    t += 60.0 * rng.randint(1, 9)
    m = .985 * m + rng.gauss(0, .2)
    rows.append((t, t - 60.0 * rng.randint(1, 120), .0038 if rng.random() < .74 + .05 * m else -.0062))
h = g.StageHistory(g.StageGrid.from_settings({"enabled": True}), *zip(*rows), 32 * 3600.0, lambda _: 1.24, None,
                   window_auto=g.WindowAuto(1.24, 20, tuple(round(1.02 + .02 * k, 2) for k in range(13)), .05, 0.0, 0))
r = h.evaluate(rows[-1][0] + 1, streams=True, limit=200)
print(r.ready, r.counts[-1].evaluated)
"""


def many_paths():
    """One history whose stages split into ten thousands of orders lists: every list was compared with all before it, so a single Set of a real 20-symbol week
    held a simulator worker for over 27 minutes (0.99 s with the lists found by hash; this one: over 70 s against about 1 s)."""
    if missing():
        return missing()
    try:
        r = subprocess.run([sys.executable, "-B", "-c", MANY_PATHS], cwd=PULSE, capture_output=True, text=True, timeout=45)
    except subprocess.TimeoutExpired:
        return False, "one evaluation took over 45 s"
    return r.stdout.split() == ["True", "3474217"], (r.stdout or r.stderr[-300:]).strip()


CHECKS = [("native.the-engine-runs-without-the-kernels", runs_without),
          ("native.lane-scan-trades-the-same-orders-as-python", scans_equal),
          ("native.indicator-helpers-equal-python", indicators_equal),
          ("native.stage-walk-equals-python", grids_equal),
          ("native.a-set-with-very-many-stage-paths-is-judged-in-seconds", many_paths),
          ("native.floor-and-sl-learning-equal-python", learners_equal),
          ("native.simulator-workers-follow-the-measured-size", workers_fit)]
