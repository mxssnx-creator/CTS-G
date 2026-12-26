#!/usr/bin/env python3
"""Every config, lane, stage and last-N setting over one window, as HTML.

  full_report.py DATA_1M --days 5 --jobs 3 --out report.html

DATA_1M holds prehistory plus the scored window (fetch_klines.py). Every signal
of every indication is simulated (one open position per config and coin, costs
included). A trade is scored when its entry falls in the last --days; a gate
judges it only on results of the same Set (all coins) closed before its entry.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import html
import multiprocessing as mp
import os
import time

import numpy as np

import data
import strategy_core as sc

COST = 0.001
LANES = (1, 5, 15, 60)
MODES = ("follow", "fade")
CONFIRM = (5, 15, 60)
STEPS = sc.STEPS_DEFAULT
RATIOS = (0.6, 1.0, 1.5, 2.5)
TRAILS = ("off", "a", "b", "only")
INDS = tuple(sc.INDICATIONS)
MICRO = tuple(i for i in INDS if i.startswith("micro-"))
LONG_MIN = 72 * 60  # the engine's long window, minutes
STAGE_F = (1.0, 1.15, 1.27, 1.5)
LAST_N = (3, 5, 8, 10, 15, 25, 50, 75, 100)
LAST_F = (1.0, 1.1, 1.27, 1.5, 2.0)

VARIANTS = ["every signal (no gate)"]
VARIANTS += [f"{s} {f:g}" for s in ("Base", "Main", "Real", "Exec") for f in STAGE_F]
VARIANTS += ["x01 chain (Base/Main/Real 1.27 + Exec)"]
VARIANTS += [f"last {n} PF>={f:g}" for n in LAST_N for f in LAST_F]
VARIANTS += ["lane rule now: last100>=1.27 after loss", "lane rule before: last8>=3 + last15>=1.5", "last100>=1.27 (no loss wait)"]
# each stage keeps the one before and adds a longer window with a higher floor
LADDER = (((25, 1.0),), ((25, 1.0), (50, 1.27)), ((25, 1.0), (50, 1.27), (100, 1.5)), ((25, 1.0), (50, 1.27), (100, 2.0)))
# independent lanes side by side: one that passes is enough
PARALLEL = ((25, 2.0), (50, 2.0), (100, 1.5))
VARIANTS += [f"ladder {i + 1}: " + " + ".join(f"last{n}>={f:g}" for n, f in rule) for i, rule in enumerate(LADDER)]
VARIANTS += ["parallel lanes: last25>=2 or last50>=2 or last100>=1.5"]
V = {name: i for i, name in enumerate(VARIANTS)}

DIMS = ("confirm", "lane", "ind", "mode", "step", "ratio", "trail", "side")
SHAPE = (2, len(LANES), len(INDS), len(MODES), len(STEPS), len(RATIOS), len(TRAILS), 2)
LABELS = {"confirm": ("no timeframe check", "5/15/60m agree"), "lane": tuple(f"{m}m" for m in LANES), "ind": INDS,
          "mode": MODES, "step": tuple(f"{s:g}" for s in STEPS), "ratio": tuple(f"{r:g}" for r in RATIOS),
          "trail": TRAILS, "side": ("short", "long")}

BARS: dict = {}
SETS: dict = {}
T0 = 0
EVAL_FROM = 0  # minute offset of the first scored entry
NH = 0


def specs_for(lane: int):
    return [sc.ExitSpec(s, r, t, sc.hold_minutes(lane, s)) for s in STEPS for r in RATIOS for t in TRAILS]


def one_indication(ii: int):
    """All streams of one indication: per-cell sums for every variant."""
    ind = INDS[ii]
    ncfg = len(STEPS) * len(RATIOS) * len(TRAILS)
    nv = len(VARIANTS)
    # variant, confirm, lane, mode, cfg, side, (gp, gl, n, wins)
    cube = np.zeros((nv, 2, len(LANES), len(MODES), ncfg, 2, 4))
    by_sym = np.zeros((nv, len(BARS), 3))  # gp, gl, n
    by_hour = np.zeros((nv, len(LANES), NH, 3))
    for li, lane in enumerate(LANES):
        specs = specs_for(lane)
        for mi, mode in enumerate(MODES):
            for ci, confirm in enumerate(((), CONFIRM)):
                parts = []
                for si, (sym, b) in enumerate(BARS.items()):
                    ls = SETS.get(sym)
                    if ls is None:
                        ls = SETS[sym] = sc.LaneSet(b, LANES)
                    idx, d = ls.signals(sc.Stream(ind, lane, mode), confirm)
                    tr = sc.simulate(b, idx, d, specs, cost=COST)
                    if len(tr):
                        off = int((b.t[0] - T0) // 60_000)
                        parts.append((tr["cfg"].astype(np.int32) * 2 + (tr["dir"] > 0),
                                      tr["entry_i"].astype(np.int32) + off, tr["exit_i"].astype(np.int32) + off + 1,
                                      (tr["ret"] - COST).astype(np.float32), np.full(len(tr), si, np.int16)))
                if not parts:
                    continue
                key, ent, ex, net, sym_i = (np.concatenate([p[k] for p in parts]) for k in range(5))
                del parts
                gates(cube[:, ci, li, mi], by_sym, by_hour[:, li], key, ent, ex, net, sym_i, ind in MICRO, ncfg)
    return ii, cube.astype(np.float64), by_sym, by_hour


def gates(cube, by_sym, by_hour, key, ent, ex, net, sym_i, micro, ncfg):
    wide = 1 << 20
    xk = key.astype(np.int64) * wide + ex
    order = np.argsort(xk, kind="stable")
    xs = xk[order]
    v = net[order].astype(np.float64)
    cg = np.concatenate([[0.0], np.cumsum(np.where(v > 0, v, 0.0))])
    cl = np.concatenate([[0.0], np.cumsum(np.where(v <= 0, -v, 0.0))])
    # only scored entries are judged; history keeps everything
    sel = np.nonzero(ent >= EVAL_FROM)[0]
    if not len(sel):
        return
    k64 = key[sel].astype(np.int64)
    t = ent[sel].astype(np.int64)
    r = net[sel].astype(np.float64)
    hi = np.searchsorted(xs, k64 * wide + t, side="right")  # closes before the entry
    lo0 = np.searchsorted(xs, k64 * wide, side="left")
    n = hi - lo0

    def window(lo):
        return cg[hi] - cg[lo], cl[hi] - cl[lo]

    def pf_ok(g, l, f):
        return (g > 0) & (g >= f * l)

    last = {N: np.maximum(lo0, hi - N) for N in set(LAST_N) | {4, 12}}
    win = {N: window(last[N]) for N in last}
    # mean result of the newest N, as the engine's PF coordinate
    ratio = {N: 1.0 + (win[N][0] - win[N][1]) / np.maximum(1, hi - last[N]) / COST * 0.10 for N in (4, 10, 12, 25, 50)}
    lost = (n > 0) & (np.where(n > 0, v[np.maximum(hi - 1, 0)], 1.0) <= 0)

    lg, ll = window(np.maximum(lo0, np.searchsorted(xs, k64 * wide + np.maximum(0, t - LONG_MIN), side="right")))
    quarters = np.zeros(len(t), np.int8)
    edge = [np.searchsorted(xs, k64 * wide + np.maximum(0, t - LONG_MIN + q * LONG_MIN // 4), side="right") for q in range(4)] + [hi]
    for q in range(4):
        a, b = edge[q], np.maximum(edge[q], edge[q + 1])
        quarters += ((cg[b] - cg[a]) > (cl[b] - cl[a])).astype(np.int8)

    def base(f):
        return (n >= 25) & (lg > f * ll) & (lg > 0)

    def main(f):
        return base(1.0) & (ratio[10] >= f) & (ratio[25] >= f) & (ratio[50] >= f)

    def real(f):
        return main(1.0) & pf_ok(lg, ll, f) & (quarters >= 2)

    axis = (ratio[4] >= 1.0) & (ratio[12] >= 1.0)

    masks = [np.ones(len(t), bool)]
    masks += [base(f) for f in STAGE_F]
    masks += [main(f) for f in STAGE_F]
    masks += [real(f) for f in STAGE_F]
    masks += [real(f) & main(f) & axis for f in STAGE_F]
    masks.append(base(1.27 if micro else 1.0) & main(1.27) & pf_ok(lg, ll, 1.27) & (quarters >= 2) & axis)
    for N in LAST_N:
        masks += [(n >= min(N, 10)) & pf_ok(*win[N], f) for f in LAST_F]
    masks.append((n >= 10) & pf_ok(*win[100], 1.27) & lost)
    masks.append((n >= 10) & pf_ok(*win[8], 3.0) & pf_ok(*win[15], 1.5))
    masks.append((n >= 10) & pf_ok(*win[100], 1.27))

    def one(N, f):
        return (n >= min(N, 10)) & pf_ok(*win[N], f)

    for rule in LADDER:
        m = np.ones(len(t), bool)
        for N, f in rule:
            m &= one(N, f)
        masks.append(m)
    m = np.zeros(len(t), bool)
    for N, f in PARALLEL:
        m |= one(N, f)
    masks.append(m)

    gain = np.where(r > 0, r, 0.0)
    loss = np.where(r <= 0, -r, 0.0)
    cell = key[sel].astype(np.int64)
    size = ncfg * 2
    sym = sym_i[sel].astype(np.int64)
    hour = np.clip((ex[sel].astype(np.int64) - EVAL_FROM) // 60, 0, NH - 1)
    for vi, m in enumerate(masks):
        c = cell[m]
        if not len(c):
            continue
        g, l = gain[m], loss[m]
        for j, w in enumerate((g, l, None, (g > 0).astype(np.float64))):
            cube[vi, :, :, j] += np.bincount(c, weights=w, minlength=size).reshape(ncfg, 2)
        for j, w in enumerate((g, l, None)):
            by_sym[vi, :, j] += np.bincount(sym[m], weights=w, minlength=by_sym.shape[1])
            by_hour[vi, :, j] += np.bincount(hour[m], weights=w, minlength=by_hour.shape[1])


# ------------------------------------------------------------------ report

CSS = """
:root{--bg:#fff;--card:#f6f6f5;--line:#e3e3e1;--ink:#191919;--ink2:#666;--good:#007a14;--bad:#c22b2c}
@media (prefers-color-scheme:dark){:root{--bg:#191919;--card:#232323;--line:#353535;--ink:#efefef;--ink2:#9c9c9c;--good:#35c24e;--bad:#ef6b6c}}
body{background:var(--bg);color:var(--ink);font:13px/1.5 system-ui,sans-serif;max-width:1180px;margin:auto;padding:20px}
h1{font-size:21px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 6px}p{color:var(--ink2);margin:4px 0 8px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:3px 7px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}th{color:var(--ink2);font-weight:500;cursor:pointer}
td:first-child,th:first-child{text-align:left}.g{color:var(--good)}.b{color:var(--bad)}
summary{cursor:pointer;margin:6px 0;font-weight:600}nav a{margin-right:12px;color:var(--ink)}
"""
# click a column head to sort by it
JS = """
document.querySelectorAll('th').forEach(th=>th.onclick=()=>{const t=th.closest('table'),i=th.cellIndex,b=t.tBodies[0];
const d=th.dataset.d=th.dataset.d=='1'?'-1':'1';const v=r=>{const s=r.cells[i].textContent,n=parseFloat(s);return isNaN(n)?s:n};
[...b.rows].sort((x,y)=>{const a=v(x),c=v(y);return (a>c?1:a<c?-1:0)*-d}).forEach(r=>b.appendChild(r))})
"""


def pf_of(g, l):
    return g / l if l > 0 else (99.0 if g > 0 else 0.0)


def cells(row):
    """(gp, gl, n, wins) -> PF, trades, win %, net %, per trade %."""
    g, l, n, w = row
    if n <= 0:
        return [("0", ""), ("—", ""), ("—", ""), ("—", ""), ("—", "")]
    pf = pf_of(g, l)
    net = 100 * (g - l)
    tone = "g" if pf > 1 else "b"
    return [(f"{int(n)}", ""), (f"{pf:.2f}", tone), (f"{100 * w / n:.0f}", ""), (f"{net:+.0f}", tone), (f"{net / n:+.3f}", tone)]


HEAD = ["Trades", "PF", "Win %", "Net %", "Per trade %"]


def table(head, rows):
    out = ['<div class="scroll"><table><thead><tr>', "".join(f"<th>{html.escape(h)}</th>" for h in head), "</tr></thead><tbody>"]
    for r in rows:
        out.append("<tr>" + "".join(f'<td class="{c[1]}">{html.escape(str(c[0]))}</td>' if isinstance(c, tuple) else f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def marginal(cube_v, dims):
    """Sum a variant's cube (DIMS + stat) down to the named dimensions."""
    drop = tuple(i for i, d in enumerate(DIMS) if d not in dims)
    arr = cube_v.sum(axis=drop) if drop else cube_v
    kept = [d for d in DIMS if d in dims]
    return np.moveaxis(arr, [kept.index(d) for d in dims], range(len(dims)))


def rows_of(cube_v, dims, min_n=1):
    arr = marginal(cube_v, dims)
    out = []
    for at in np.ndindex(arr.shape[:-1]):
        if arr[at][2] >= min_n:
            out.append([LABELS[d][i] for d, i in zip(dims, at)] + cells(arr[at]))
    return out


def max_dd(hours):
    """Largest fall of the running net, hourly steps, in position sizes (%)."""
    eq = np.cumsum(hours[:, 0] - hours[:, 1])
    return 100 * float((np.maximum.accumulate(np.maximum(eq, 0)) - eq).max()) if len(eq) else 0.0


def write_report(out, cube, by_sym, by_hour, names, meta):
    total = cube.sum(axis=tuple(range(1, cube.ndim - 1)))
    focus = ("every signal (no gate)", "x01 chain (Base/Main/Real 1.27 + Exec)", "lane rule now: last100>=1.27 after loss")
    doc = [f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CTS-G trade simulation</title><style>{CSS}</style>',
           "<h1>Trade simulation: every config, lane and stage</h1>", f"<p>{html.escape(meta)}</p>",
           "<p>PF is gross profit ÷ gross loss after cost. Net % adds per-trade results at equal size, with no limit on open positions: "
           "it compares settings, it is not an account return. Max DD % is the largest fall of that sum (hourly), in position sizes. "
           "Only closed trades count. Click a column head to sort.</p>",
           '<nav><a href="#stages">Stages</a><a href="#lastn">Last N</a><a href="#lanes">Lanes</a><a href="#exits">TP · SL · trailing</a>'
           '<a href="#ind">Indications</a><a href="#sets">Sets</a><a href="#coins">Coins</a><a href="#days">Days</a></nav>']

    def summary_row(i):
        hours = by_hour[i].sum(axis=0)
        net = total[i][0] - total[i][1]
        dd = max_dd(hours)
        pos = (by_sym[i][:, 0] - by_sym[i][:, 1])[by_sym[i][:, 2] > 0]
        return [VARIANTS[i]] + cells(total[i]) + [f"{dd:.0f}", f"{100 * net / dd:.2f}" if dd > 0 else "—",
                                                  f"{int((pos > 0).sum())}/{len(pos)}"]

    head = ["Gate"] + HEAD + ["Max DD %", "Net / DD", "Coins up"]
    doc.append('<h2 id="stages">Stages and minimum PF</h2><p>Base: 25 closes and the 72 h PF above the floor. Main: Base 1.0 and the last 10/25/50 '
               "coordinate above the floor (1 + mean result in cost units × 0.1). Real: Main 1.0, 72 h PF above the floor, 2 of 4 quarters positive. "
               "Exec: Real and Main at the floor, and the last 4 and 12 positive (Axis). The engine’s further picking of the best Sets per step is not applied.</p>")
    stage_ids = [0] + list(range(1, 1 + 4 * len(STAGE_F))) + [V["x01 chain (Base/Main/Real 1.27 + Exec)"]]
    doc.append(table(head, [summary_row(i) for i in stage_ids]))

    doc.append('<h2 id="lastn">Last N and minimum PF</h2><p>PF of the Set’s newest N closes. Rows: N; columns: floor. Each cell: PF of the trades taken (their number).</p>')
    for title, lane_i in [("All lanes", None)] + [(f"{m}m lane", i) for i, m in enumerate(LANES)]:
        rows = []
        for N in LAST_N:
            row = [f"last {N}"]
            for f in LAST_F:
                vi = V[f"last {N} PF>={f:g}"]
                c = total[vi] if lane_i is None else cube[vi][:, lane_i].sum(axis=tuple(range(cube.ndim - 3)))
                row.append((f"{pf_of(c[0], c[1]):.2f} ({int(c[2])})", "g" if c[0] > c[1] else "b"))
            rows.append(row)
        doc.append(f"<details{' open' if lane_i is None else ''}><summary>{title}</summary>" + table(["N"] + [f"PF ≥ {f:g}" for f in LAST_F], rows) + "</details>")
    extra = [V["lane rule now: last100>=1.27 after loss"], V["lane rule before: last8>=3 + last15>=1.5"], V["last100>=1.27 (no loss wait)"]]
    doc.append("<p>Lane rules</p>" + table(head, [summary_row(i) for i in extra]))
    ladder = [i for i, v in enumerate(VARIANTS) if v.startswith(("ladder", "parallel"))]
    doc.append("<h3>Ladder of stages and parallel lanes</h3><p>Each ladder stage keeps the one before and adds a longer window. "
               "The parallel row takes an entry when any one of its lanes passes.</p>" + table(head, [summary_row(i) for i in ladder]))
    for li, m in enumerate(LANES):
        doc.append(f"<details><summary>Ladder on the {m}m lane</summary>" + table(["Gate"] + HEAD, [[VARIANTS[i]] + cells(cube[i][:, li].sum(axis=tuple(range(cube.ndim - 3)))) for i in ladder]) + "</details>")

    doc.append('<h2 id="lanes">Every lane at every stage</h2>')
    for li, m in enumerate(LANES):
        rows = [[VARIANTS[i]] + cells(cube[i][:, li].sum(axis=tuple(range(cube.ndim - 3)))) + [f"{max_dd(by_hour[i][li]):.0f}"] for i in range(len(VARIANTS))]
        doc.append(f"<details><summary>{m}m lane · all {len(VARIANTS)} gates</summary>" + table(["Gate"] + HEAD + ["Max DD %"], rows) + "</details>")

    for name in focus:
        c = cube[V[name]]
        key = name.split(":")[0].split(" (")[0]
        anchor = ' id="exits"' if name == focus[0] else ""
        doc.append(f"<h2{anchor}>TP step, SL ratio, trailing · {html.escape(name)}</h2><p>TP = 0.1 % × (1 + step). SL = TP × ratio, at least 0.2 %. "
                   "Trailing: off (fixed TP and SL), a, b (arm and give-back as shares of TP, TP kept), only (no TP).</p>")
        for title, dims in (("TP step", ("step",)), ("SL ratio", ("ratio",)), ("Trailing", ("trail",)), ("TP step × SL ratio", ("step", "ratio")),
                            ("TP step × trailing", ("step", "trail")), ("Lane × TP step", ("lane", "step")), ("Lane × TP step × SL × trailing", ("lane", "step", "ratio", "trail")),
                            ("Side", ("side",)), ("Follow or fade", ("mode",)), ("Timeframe check", ("confirm",)), ("Lane × side", ("lane", "side"))):
            rows = rows_of(c, dims)
            opened = " open" if len(rows) <= 20 and name == focus[1] else ""
            doc.append(f"<details{opened}><summary>{title} ({len(rows)}) · {key}</summary>" + table([d for d in dims] + HEAD, rows) + "</details>")

    doc.append('<h2 id="ind">Indications</h2>')
    for name in focus:
        c = cube[V[name]]
        for title, dims in (("Indication", ("ind",)), ("Indication × lane", ("ind", "lane")), ("Indication × lane × follow/fade × check", ("ind", "lane", "mode", "confirm"))):
            rows = rows_of(c, dims)
            doc.append(f"<details><summary>{title} ({len(rows)}) · {html.escape(name)}</summary>" + table(list(dims) + HEAD, rows) + "</details>")

    doc.append('<h2 id="sets">Single Sets</h2><p>One Set is indication · lane · follow/fade · check · TP step · SL ratio · trailing · side, over all coins. '
               "At least 30 trades. The list is ranked on the same window, so the top is flattered by choice.</p>")
    for name in focus:
        arr = cube[V[name]].reshape(-1, 4)
        have = np.nonzero(arr[:, 2] >= 30)[0]
        pf = np.where(arr[have, 1] > 0, arr[have, 0] / np.maximum(arr[have, 1], 1e-12), 99.0)
        net = arr[have, 0] - arr[have, 1]
        for title, order in (("Best 300 by net", np.argsort(-net)[:300]), ("Worst 200 by net", np.argsort(net)[:200])):
            rows = []
            for j in order:
                at = np.unravel_index(have[j], SHAPE)
                rows.append([LABELS[d][i] for d, i in zip(DIMS, at)] + cells(arr[have[j]]))
            doc.append(f"<details><summary>{title} · {html.escape(name)} ({len(have)} Sets with 30+ trades, {int((pf > 1).sum())} above PF 1)</summary>"
                       + table(list(DIMS) + HEAD, rows) + "</details>")

    doc.append('<h2 id="coins">Coins</h2>')
    for name in focus:
        rows = []
        for si, s in enumerate(names):
            g, l, n = by_sym[V[name]][si]
            if n:
                rows.append([s.replace("-USDT", ""), int(n), (f"{pf_of(g, l):.2f}", "g" if g > l else "b"), (f"{100 * (g - l):+.0f}", "g" if g > l else "b")])
        rows.sort(key=lambda r: -float(r[3][0]))
        doc.append(f"<details><summary>{html.escape(name)} ({len(rows)} coins)</summary>" + table(["Coin", "Trades", "PF", "Net %"], rows) + "</details>")

    doc.append('<h2 id="days">Days (by close)</h2>')
    start = meta.split("scored ")[1][:10]
    day0 = dt.date.fromisoformat(start)
    rows = []
    for i in stage_ids + extra:
        h = by_hour[i].sum(axis=0)
        row = [VARIANTS[i]]
        for d in range(NH // 24):
            g, l, n = h[d * 24:(d + 1) * 24].sum(axis=0)
            row.append((f"{pf_of(g, l):.2f} ({int(n)})", "g" if g > l else "b") if n else "—")
        rows.append(row)
    doc.append(table(["Gate"] + [f"day {d + 1} ({day0 + dt.timedelta(d):%d.%m.})" for d in range(NH // 24)], rows))
    doc.append(f"<script>{JS}</script>")
    with open(out, "w") as f:
        f.write("".join(doc))
    return total


def write_sets_csv(path, cube, names_of=("every signal (no gate)", "x01 chain (Base/Main/Real 1.27 + Exec)", "lane rule now: last100>=1.27 after loss")):
    with gzip.open(path, "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(["gate", *DIMS, "trades", "pf", "win_pct", "net_pct"])
        for name in names_of:
            arr = cube[V[name]].reshape(-1, 4)
            for j in np.nonzero(arr[:, 2] > 0)[0]:
                g, l, n, win = arr[j]
                at = np.unravel_index(j, SHAPE)
                w.writerow([name, *(LABELS[d][i] for d, i in zip(DIMS, at)), int(n), round(pf_of(g, l), 3), round(100 * win / n, 1), round(100 * (g - l), 2)])


def main() -> None:
    global T0, EVAL_FROM, NH
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("--days", type=int, default=5)
    ap.add_argument("--symbols", type=int, default=100)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--only", help="comma separated indications (quick check)")
    ap.add_argument("--out", default="full_report.html")
    a = ap.parse_args()
    BARS.update(data.load(a.data, a.symbols))
    T0 = min(int(b.t[0]) for b in BARS.values())
    end = max(int(b.t[-1]) for b in BARS.values()) + 60_000
    EVAL_FROM = int((end - T0) // 60_000) - a.days * 1440
    NH = a.days * 24
    todo = [INDS.index(x) for x in a.only.split(",")] if a.only else list(range(len(INDS)))
    cube = np.zeros((len(VARIANTS), 2, len(LANES), len(INDS), len(MODES), len(STEPS) * len(RATIOS) * len(TRAILS), 2, 4))
    by_sym = np.zeros((len(VARIANTS), len(BARS), 3))
    by_hour = np.zeros((len(VARIANTS), len(LANES), NH, 3))
    began = time.time()
    with mp.get_context("fork").Pool(a.jobs) as pool:
        for done, (ii, c, s, h) in enumerate(pool.imap_unordered(one_indication, todo), 1):
            cube[:, :, :, ii] = c
            by_sym += s
            by_hour += h
            print(f"{done}/{len(todo)} {INDS[ii]} {time.time() - began:.0f}s", flush=True)
    cube = cube.reshape((len(VARIANTS),) + SHAPE + (4,))
    np.savez_compressed(a.out + ".npz", cube=cube.astype(np.float32), by_sym=by_sym, by_hour=by_hour, symbols=list(BARS))
    stamp = lambda ms: dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")
    meta = (f"{len(BARS)} BingX perpetuals, 1-minute candles. History from {stamp(T0)}, scored {stamp(T0 + EVAL_FROM * 60_000)} to {stamp(end)} UTC ({a.days} days). "
            f"{len(todo)} indications, lanes {'/'.join(map(str, LANES))} min, TP steps {STEPS[0]:g}–{STEPS[-1]:g} ({len(STEPS)}), SL ratios {'/'.join(f'{r:g}' for r in RATIOS)}, "
            f"trailing {'/'.join(TRAILS)}. Cost {COST * 100:.2f}% per trade, no funding, no slippage.")
    total = write_report(a.out, cube, by_sym, by_hour, list(BARS), meta)
    write_sets_csv(a.out.replace(".html", "") + "_sets.csv.gz", cube)
    for i, name in enumerate(VARIANTS):
        g, l, n, _ = total[i]
        print(f"{name:<46} n {int(n):>11} PF {pf_of(g, l):5.2f} DD {max_dd(by_hour[i].sum(axis=0)):10.0f}")
    print(f"done in {time.time() - began:.0f}s", flush=True)


if __name__ == "__main__":
    main()
