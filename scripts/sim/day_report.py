"""Stages, coordinations and the HTML report of a day_full.py run.

  python3 day_report.py <out> <picks.json> <tape.npz> <report.html> <summary.json> <enabled.json>

Stages of an order: every exit of every relation (grid) -> the exit picked per relation and TP step before the
day -> a last-N gate on the Set's own closed results -> Block / Relate / Axis volume. A gate and every
coordination read only results that had closed when the order was opened. "enabled" = picked before the day AND
positive on it: the set to trade next; its figures for the day itself are not evidence, they were used to choose.
"""
import collections
import heapq
import html
import json
import sys
import time
from types import SimpleNamespace

import numpy as np

import day_full as df
import exit_opt as ex
from catalog_sim import sc  # noqa: F401  (puts server/pulse on the path)
import core_engine as ce
import coord_auto
import lane_book

HOUR = 3_600_000
GATES = {"ohne Gate": None, "last 10 ≥ 1.0": ((10, 1.0),), "last 10 ≥ 1.5": ((10, 1.5),),
         "last 25 ≥ 1.0": ((25, 1.0),), "last 25 ≥ 1.27": ((25, 1.27),), "last 50 ≥ 1.0": ((50, 1.0),),
         "last 50 ≥ 1.5": ((50, 1.5),), "10/25/50 ≥ 1.27 (eines reicht)": ((10, 1.27), (25, 1.27), (50, 1.27)),
         "last 10 ≥ 1.0 und 50 ≥ 1.0": "both"}
BLOCKS = {"Block L1 r0.25": (1, 0.25, 0.0), "Block L2 r0.5": (2, 0.5, 0.0), "Block L3 r0.25": (3, 0.25, 0.0),
          "Block L1 r1.0": (1, 1.0, 0.0), "Block L1 r0.5 perf≥1.27": (1, 0.5, 1.27)}
ENABLE_PF, ENABLE_N = 1.1, 10


def stats(net: np.ndarray, mult=None) -> dict:
    m = np.ones(len(net)) if mult is None else np.asarray(mult)
    w = float((np.where(net > 0, net, 0) * m).sum())
    l = float((np.where(net > 0, 0, -net) * m).sum())
    return {"n": int(len(net)), "pf": w / l if l > 0 else (99.0 if w > 0 else 0.0), "net": (w - l) * 100,
            "stress": float(((net - (df.STRESS - df.COST)) * m).sum() * 100),
            "win": float((net > 0).mean() * 100) if len(net) else 0.0, "size": float(m.mean()) if len(m) else 0.0}


def hourly(x: np.ndarray, net: np.ndarray, start: int, mult=None) -> np.ndarray:
    m = np.ones(len(net)) if mult is None else np.asarray(mult)
    h = np.clip((x - start) // HOUR, 0, 23).astype(int)
    return np.bincount(h, net * m, 24) * 100


def hours_ok(x, net, start, mult=None) -> tuple:
    h = np.clip((x - start) // HOUR, 0, 23).astype(int)
    traded = np.bincount(h, minlength=24) > 0
    good = (hourly(x, net, start, mult) > 0) & traded
    return int(good.sum()), int(traded.sum())


def closed_before(rows) -> list:
    """For every trade (rows in close order) how many trades of its Set had closed when it was opened."""
    out = np.zeros(len(rows), np.int64)
    by = collections.defaultdict(list)
    for i, p in enumerate(rows["pick"].tolist()):
        by[p].append(i)
    for idx in by.values():
        idx = np.asarray(idx)
        # strictly before: an exit in the entry bar is not yet known when the order is sent (and can be itself)
        out[idx] = np.searchsorted(rows["x"][idx], rows["t"][idx], side="left")
    return out, by


def gate(rows, rule, before_n, by) -> np.ndarray:
    """Which orders pass a last-N gate on the Set's (all coins) closed results."""
    keep = np.zeros(len(rows), bool)
    for idx in by.values():
        net = rows["net"][idx].astype(float)
        win = np.r_[0.0, np.cumsum(np.where(net > 0, net, 0))]
        loss = np.r_[0.0, np.cumsum(np.where(net > 0, 0, -net))]
        k = before_n[idx]

        def passes(n, floor):
            lo = np.maximum(0, k - n)
            w, l = win[k] - win[lo], loss[k] - loss[lo]
            return (k >= n) & (w > 0) & (w >= floor * l)

        if rule == "both":
            keep[idx] = passes(10, 1.0) & passes(50, 1.0)
        else:
            ok = np.zeros(len(k), bool)
            for n, floor in rule:
                ok |= passes(n, floor)
            keep[idx] = ok
    return keep


def coordinate(rows, picks) -> dict:
    """Volume of every order of this stream under Axis, Relate and each Block variant, walked in time."""
    n = len(rows)
    mults = {name: np.ones(n) for name in ("Axis", "Relate", *BLOCKS)}
    order = np.argsort(rows["t"], kind="stable")
    closing = []  # (exit, row) still open
    set_nets = collections.defaultdict(list)    # pick -> closed nets (Axis, Relate run)
    last_of = {}                                # (pick, coin) -> (exit, net) of its latest close
    relate_record = []                          # nets of results that followed a loss
    followed = {}
    books = {}
    for name, (level, ratio, perf) in BLOCKS.items():
        cfg = ce.CoreConfig()
        cfg.block_min_level, cfg.block_ratio, cfg.block_performing = level, ratio, perf
        books[name] = ce.BlockOverall(cfg, [], [])
    levels = {name: np.zeros(n, int) for name in BLOCKS}
    info = []
    for p in picks:
        src, name, lane, mode, side = p["rel"]
        way = "follow" if mode > 0 else "fade"
        info.append(SimpleNamespace(id=f"{src}:{name}@{lane}m:{way}|s{p['step']}|{'L' if side > 0 else 'S'}|{p['spec']}",
                                    ind=f"{src}:{name}", mode=way, dir=side))

    def settle(until):
        while closing and closing[0][0] <= until:
            _, i = heapq.heappop(closing)
            r = rows[i]
            p, coin, net = int(r["pick"]), int(r["coin"]), float(r["net"])
            set_nets[p].append(net)
            if followed.get(i):
                relate_record.append(net)
            last_of[(p, coin)] = net
            s = info[p]
            for name, book in books.items():
                book.by_level.setdefault(levels[name][i], []).append(net)
                book._add(int(r["x"]), s.id, s.ind, s.mode, str(coin), s.dir, net)

    for i in order.tolist():
        r = rows[i]
        settle(int(r["t"]))
        p, coin = int(r["pick"]), int(r["coin"])
        nets = set_nets[p]
        followed[i] = last_of.get((p, coin), 1.0) <= 0
        if lane_book.axis_strong(nets[-4:]):
            mults["Axis"][i] = 1.5
        mults["Relate"][i] = lane_book.relate_mult(relate_record, nets[-60:])
        s = info[p]
        for name, book in books.items():
            mults[name][i], levels[name][i] = book.multiplier(s, str(coin), s.dir)
        heapq.heappush(closing, (int(r["x"]), i))
    return mults


AUTO = {"Auto Block": ("block",), "Auto Block -Overall": ("overall",), "Auto Relate": ("relate",), "Auto Axis": ("axis",),
        "Auto Axis+Block+Relate": ("axis", "block", "overall", "relate")}


def auto_mults(rows, picks, floor=1.5) -> dict:
    """Volume of every order under the engine's own coordination (coord_auto), walked in time: the same code as live."""
    ids = []
    for p in picks:
        src, name, lane, mode, side = p["rel"]
        ids.append(f"x:{src}:{name}#{p['ratio']:g}{p['trail']}@{lane}m:{'follow' if mode > 0 else 'fade'}|s{p['step']}"
                   f"|{'L' if side > 0 else 'S'}")
    out = {name: np.ones(len(rows)) for name in AUTO}
    coord = coord_auto.CoordAuto(floor=floor, block_ratio=0.25, max_mult=ce.CoreConfig().block_max_mult)

    def sized(row, tags, _added):
        for name, use in AUTO.items():
            out[name][row[6]] = coord.volume(row[1], tags, use)

    coord.replay(((int(r["x"]), ids[int(r["pick"])], str(int(r["coin"])), int(picks[int(r["pick"])]["rel"][4]),
                   float(r["net"]), int(r["t"]), i) for i, r in enumerate(rows)), on_entry=sized)
    return out


def combine(mults: dict, names) -> np.ndarray:
    out = np.ones(len(next(iter(mults.values()))))
    for name in names:
        out = out * mults[name]
    return np.minimum(out, ce.CoreConfig().block_max_mult)


def peak_open(rows) -> int:
    ev = np.r_[np.c_[rows["t"], np.ones(len(rows))], np.c_[rows["x"], -np.ones(len(rows))]]
    if not len(ev):
        return 0
    ev = ev[np.lexsort((ev[:, 1], ev[:, 0]))]
    return int(np.cumsum(ev[:, 1]).max())


def family(rel) -> str:
    src, name = rel[0], rel[1]
    if src == "tuned":
        return name.split(":")[0]
    if src == "own":
        return f"own:{name}"
    if src == "src":
        return f"signal:{name.split(':')[0]}"
    return src


# ------------------------------------------------------------------ charts (inline SVG)
def esc(x) -> str:
    return html.escape(str(x))


def bars(items, fmt="{:.2f}", ref=None, height=22, label_w=230) -> str:
    """Horizontal bars [(label, value)] from zero, with a reference line."""
    if not items:
        return "<p class=muted>keine Daten</p>"
    lo, hi = min(0.0, min(v for _, v in items)), max(max(v for _, v in items), ref or 0, 1e-9)
    w, pw = 900, 900 - label_w - 90
    x = lambda v: label_w + (v - lo) / (hi - lo) * pw
    out = [f'<svg viewBox="0 0 {w} {height * len(items) + 8}" role="img">']
    for i, (label, v) in enumerate(items):
        y = i * height + 4
        a, b = sorted((x(0), x(v)))
        out.append(f'<g><title>{esc(label)}: {fmt.format(v)}</title><text x="{label_w - 8}" y="{y + 13}" class="lab" '
                   f'text-anchor="end">{esc(label)}</text><rect x="{a:.1f}" y="{y + 2}" width="{max(1.0, b - a):.1f}" '
                   f'height="{height - 7}" rx="3" class="{"s1" if v >= (ref or 0) else "s2"}"/>'
                   f'<text x="{(b if v >= 0 else x(0)) + 6:.1f}" y="{y + 13}" class="val">{fmt.format(v)}</text></g>')
    if ref is not None:
        out.append(f'<line x1="{x(ref):.1f}" x2="{x(ref):.1f}" y1="0" y2="{height * len(items) + 8}" class="ref"/>')
    return "".join(out) + "</svg>"


def columns(values, labels, fmt="{:+.0f}", title="") -> str:
    """24 hourly columns around zero."""
    w, h, pad = 900, 200, 24
    hi = max(1e-9, max(abs(v) for v in values))
    zero, step = h / 2, (w - 2 * pad) / len(values)
    out = [f'<svg viewBox="0 0 {w} {h + 22}" role="img" aria-label="{esc(title)}">',
           f'<line x1="{pad}" x2="{w - pad}" y1="{zero}" y2="{zero}" class="axis"/>']
    for i, v in enumerate(values):
        bh = abs(v) / hi * (h / 2 - 16)
        y = zero - bh if v >= 0 else zero
        cx = pad + i * step
        out.append(f'<g><title>{esc(labels[i])}: {fmt.format(v)}</title><rect x="{cx + 2:.1f}" y="{y:.1f}" '
                   f'width="{step - 4:.1f}" height="{max(1.0, bh):.1f}" rx="3" class="{"s1" if v >= 0 else "s2"}"/>'
                   f'<text x="{cx + step / 2:.1f}" y="{h + 14}" class="tick" text-anchor="middle">{esc(labels[i])}</text></g>')
    out.append(f'<text x="{pad}" y="12" class="tick">max ±{hi:.0f}</text></svg>')
    return "".join(out)


def lines(series, labels, fmt="{:+.0f}") -> str:
    """Cumulative curves [(name, values)], at most three."""
    w, h, pad = 900, 240, 48
    all_v = [v for _, vs in series for v in vs] + [0]
    lo, hi = min(all_v), max(all_v)
    hi = hi if hi > lo else lo + 1
    x = lambda i: pad + i / max(1, len(labels) - 1) * (w - pad - 16)
    y = lambda v: 8 + (hi - v) / (hi - lo) * (h - 30)
    out = [f'<div class="legend">' + "".join(f'<span><i class="k{i + 1}"></i>{esc(n)}</span>' for i, (n, _) in enumerate(series))
           + f'</div><svg viewBox="0 0 {w} {h}" role="img"><line x1="{pad}" x2="{w - 16}" y1="{y(0):.1f}" y2="{y(0):.1f}" class="axis"/>']
    for v in (lo, hi):
        out.append(f'<text x="{pad - 6}" y="{y(v) + 4:.1f}" class="tick" text-anchor="end">{fmt.format(v)}</text>')
    for i, (name, vs) in enumerate(series):
        pts = " ".join(f"{x(j):.1f},{y(v):.1f}" for j, v in enumerate(vs))
        out.append(f'<polyline points="{pts}" class="l{i + 1}"/>')
        for j, v in enumerate(vs):
            out.append(f'<circle cx="{x(j):.1f}" cy="{y(v):.1f}" r="6" class="hit"><title>{esc(name)} {esc(labels[j])}: '
                       f'{fmt.format(v)}</title></circle>')
    for j in range(0, len(labels), 3):
        out.append(f'<text x="{x(j):.1f}" y="{h - 4}" class="tick" text-anchor="middle">{esc(labels[j])}</text>')
    return "".join(out) + "</svg>"


def heat(rows_l, cols_l, value, text) -> str:
    """PF heatmap: diverging around 1.0 (below = red, above = blue)."""
    out = ['<div class="scroll"><table class="heat"><tr><th></th>' + "".join(f"<th>{esc(c)}</th>" for c in cols_l) + "</tr>"]
    for r in rows_l:
        out.append(f"<tr><th>{esc(r)}</th>")
        for c in cols_l:
            v = value(r, c)
            if v is None:
                out.append("<td class=muted>–</td>")
                continue
            a = min(1.0, abs(v - 1.0) / 0.5)
            out.append(f'<td style="background:color-mix(in srgb, var({"--up" if v >= 1 else "--down"}) {a * 55:.0f}%, transparent)">'
                       f'{text(r, c)}</td>')
        out.append("</tr>")
    return "".join(out) + "</table></div>"


def table(head, rows) -> str:
    return ('<div class="scroll"><table><tr>' + "".join(f"<th>{esc(h)}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table></div>")


def row_of(s: dict, extra=()) -> list:
    return [*extra, f"{s['n']:,}", f"{s['pf']:.2f}", f"{s['net']:+.0f}", f"{s['stress']:+.0f}", f"{s['win']:.0f}"]


CSS = """:root{--bg:#fff;--ink:#191919;--ink2:#666;--grid:#e3e3e3;--s1:#257de0;--s2:#f47230;--s3:#00b894;--up:#257de0;--down:#ec4647}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme=light])){--bg:#191919;--ink:#efefef;--ink2:#9c9c9c;--grid:#383838;--s1:#338ced;--s2:#e76624;--s3:#00a888;--up:#338ced;--down:#eb6263}}
:root[data-theme=dark]{--bg:#191919;--ink:#efefef;--ink2:#9c9c9c;--grid:#383838;--s1:#338ced;--s2:#e76624;--s3:#00a888;--up:#338ced;--down:#eb6263}
body{font:14px/1.45 system-ui,sans-serif;background:var(--bg);color:var(--ink);max-width:980px;margin:0 auto;padding:16px}
h1{font-size:22px}h2{font-size:17px;margin-top:32px}h3{font-size:14px}.muted{color:var(--ink2)}
.tiles{display:flex;flex-wrap:wrap;gap:12px}.tile{border:1px solid var(--grid);border-radius:8px;padding:10px 14px;min-width:150px}
.tile b{display:block;font-size:22px}svg{width:100%;height:auto}text{fill:var(--ink);font-size:11px}.tick,.val{fill:var(--ink2)}
.s1{fill:var(--s1)}.s2{fill:var(--s2)}.ref,.axis{stroke:var(--ink2);stroke-width:1}.ref{stroke-dasharray:4 3}
.l1,.l2,.l3{fill:none;stroke-width:2}.l1{stroke:var(--s1)}.l2{stroke:var(--s2)}.l3{stroke:var(--s3)}.hit{fill:transparent}
.legend{display:flex;gap:16px;color:var(--ink2)}.legend i{display:inline-block;width:12px;height:3px;margin-right:6px;vertical-align:middle}
.k1{background:var(--s1)}.k2{background:var(--s2)}.k3{background:var(--s3)}.scroll{overflow-x:auto}
table{border-collapse:collapse;font-variant-numeric:tabular-nums;width:100%}td,th{border-bottom:1px solid var(--grid);padding:4px 8px;text-align:right}
td:first-child,th:first-child{text-align:left}.note{border-left:3px solid var(--s2);padding:6px 12px}"""


def whole(acc, all_picks) -> dict:
    """Every config picked before the day, on the day, from the grid totals."""
    index = {tuple(r): i for i, r in enumerate(json.load(open(all_picks[0]))["rels"])}
    picks = json.load(open(all_picks[1]))
    groups = collections.defaultdict(lambda: np.zeros(4))
    good = collections.Counter()
    for p in picks:
        t = acc[index[tuple(p["rel"])], p["spec"], 1]
        for key in (("alle", ""), ("TP", p["step"]), ("SL", p["ratio"]), ("Trail", p["trail"])):
            groups[key] += t
        if t[2] >= ENABLE_N and t[0] >= ENABLE_PF * t[1] and t[3] > 0:
            good[p["step"]] += 1
    return {"groups": {f"{a} {b}".strip(): {"pf": v[0] / max(v[1], 1e-12), "n": int(v[2]), "net": (v[0] - v[1]) * 100,
                                             "stress": v[3] * 100} for (a, b), v in groups.items()},
            "picks": len(picks), "held": {str(k): v for k, v in sorted(good.items())},
            "picked": dict(collections.Counter(p["step"] for p in picks))}


def main(out, picks_path, tape_path, report, summary_path, enabled_path, all_path=""):
    meta = json.load(open(out + ".json"))
    rels, start, coins = meta["rels"], meta["start"], meta["coins"]
    acc = np.load(out + ".acc.npy").astype(float)
    hrs = np.load(out + ".hours.npy")
    picks = json.load(open(picks_path))
    z = np.load(tape_path)
    rows, names = z["rows"], z["coins"]
    day = rows["day"] == 1
    labels = [time.strftime("%H", time.gmtime((start + i * HOUR) / 1000)) for i in range(24)]
    summary = {"start": start, "coins": coins, "relations": len(rels), "exits": len(df.SPECS), "picks": len(picks)}
    if all_path:
        summary["whole"] = whole(acc, (out + ".json", all_path))

    # -- the whole grid: every relation and exit, the day ------------------
    def pooled(cols, p=1):
        t = acc[:, cols, p].sum((0, 1))
        return (t[0] / max(t[1], 1e-12), int(t[2]), (t[0] - t[1]) * 100, t[3] * 100)

    grid_step_ratio = {(s, r): pooled([j for j, sp in enumerate(df.SPECS) if sp[0] == s and sp[1] == r])
                       for s in df.STEPS for r in df.RATIOS}
    grid_trail_step = {(t, s): pooled([j for j, sp in enumerate(df.SPECS) if sp[0] == s and sp[2] == t])
                       for t in df.TRAILS for s in df.STEPS}
    total_configs = int((acc[:, :, 1, 2] > 0).sum())
    good_configs = int(((acc[:, :, 1, 2] >= ENABLE_N) & (acc[:, :, 1, 0] >= 1.1 * np.maximum(acc[:, :, 1, 1], 1e-12))).sum())

    # -- picked before the day, judged on it -------------------------------
    step_of = np.array([p["step"] for p in picks])[rows["pick"]]
    ratio_of = np.array([p["ratio"] for p in picks])[rows["pick"]]
    trail_of = np.array([p["trail"] for p in picks])[rows["pick"]]
    fam_of = np.array([family(p["rel"]) for p in picks])[rows["pick"]]
    side_of = np.array([p["rel"][4] for p in picks])[rows["pick"]]
    lane_of = np.array([p["rel"][2] for p in picks])[rows["pick"]]

    def cut(mask):
        sel = rows[mask & day]
        s = stats(sel["net"].astype(float))
        good, traded = hours_ok(sel["x"], sel["net"].astype(float), start)
        s.update(hours=good, traded=traded)
        return s

    everything = np.ones(len(rows), bool)
    by_step = {s: cut(step_of == s) for s in df.STEPS}
    by_step_ratio = {(s, r): cut((step_of == s) & (ratio_of == r)) for s in df.STEPS for r in df.RATIOS}
    by_trail = {t: cut(trail_of == t) for t in df.TRAILS}
    by_lane = {m: cut(lane_of == m) for m in (1, 5, 15)}
    by_side = {d: cut(side_of == d) for d in (1, -1)}
    by_family = {f: cut(fam_of == f) for f in sorted(set(fam_of.tolist()))}

    # -- gates -------------------------------------------------------------
    before_n, by = closed_before(rows)
    gates = {}
    for name, rule in GATES.items():
        keep = everything if rule is None else gate(rows, rule, before_n, by)
        d = rows[keep & day]
        prior = rows[keep & ~day]
        s, p = stats(d["net"].astype(float)), stats(prior["net"].astype(float))
        good, traded = hours_ok(d["x"], d["net"].astype(float), start)
        s.update(hours=good, traded=traded, prior_pf=p["pf"], prior_n=p["n"], keep=keep)
        gates[name] = s
    # the gate is chosen on the days before, never on the judged one
    usable = [k for k, v in gates.items() if v["prior_n"] >= max(500, 0.02 * gates["ohne Gate"]["prior_n"])]
    chosen = max(usable or list(gates), key=lambda k: gates[k]["prior_pf"])

    # -- enabled -----------------------------------------------------------
    nets_by_pick = collections.defaultdict(list)
    for p, net in zip(rows["pick"][day].tolist(), rows["net"][day].tolist()):
        nets_by_pick[p].append(net)
    enabled = []
    for i, p in enumerate(picks):
        net = np.asarray(nets_by_pick.get(i, []))
        if len(net) < ENABLE_N:
            continue
        s = stats(net)
        if s["pf"] >= ENABLE_PF and s["stress"] > 0:
            enabled.append({**p, "day_pf": round(s["pf"], 3), "day_n": s["n"], "day_net": round(s["net"], 2)})
    on = np.zeros(len(picks), bool)
    keys = {(tuple(p["rel"]), p["step"]) for p in enabled}
    for i, p in enumerate(picks):
        on[i] = (tuple(p["rel"]), p["step"]) in keys
    enabled_mask = on[rows["pick"]]

    # -- coordinations -----------------------------------------------------
    combos = {"Basis": (), "Axis": ("Axis",), "Relate": ("Relate",), **{b: (b,) for b in BLOCKS},
              "Block L1 r0.5 perf + Relate": ("Block L1 r0.5 perf≥1.27", "Relate"),
              "Block L2 r0.5 + Axis": ("Block L2 r0.5", "Axis"),
              "Block L2 r0.5 + Relate + Axis": ("Block L2 r0.5", "Relate", "Axis")}
    streams = {"alle vorher gewählten": everything, f"mit Gate „{chosen}“": gates[chosen]["keep"],
               "aktivierte (in-sample)": enabled_mask}
    coords, curves = {}, {}
    for sname, keep in streams.items():
        sub = rows[keep]  # history included, so the coordinations know the days before
        mults = coordinate(sub, picks)
        mults.update(auto_mults(sub, picks))
        of_day = sub["day"] == 1
        d = sub[of_day]
        net = d["net"].astype(float)
        coords[sname] = {}
        for cname, parts in {**combos, **{name: (name,) for name in AUTO}}.items():
            m = combine(mults, parts)[of_day] if parts else np.ones(len(d))
            s = stats(net, m)
            good, traded = hours_ok(d["x"], net, start, m)
            raised = m > 1
            s.update(hours=good, traded=traded, raised=int(raised.sum()),
                     pf_raised=stats(net[raised])["pf"] if raised.any() else 0.0,
                     per_unit=s["net"] / max(1e-9, float(m.sum())), curve=np.cumsum(hourly(d["x"], net, start, m)).tolist())
            coords[sname][cname] = s
        curves[sname] = hourly(d["x"], net, start).tolist()

    d = rows[day]
    orders_per_hour = np.bincount(np.clip((d["t"] - start) // HOUR, 0, 23).astype(int), minlength=24)
    coin_net = np.bincount(d["coin"].astype(int), d["net"].astype(float), len(names)) * 100
    summary.update(total_configs=total_configs, good_configs=good_configs, gate=chosen,
                   gates={k: {kk: vv for kk, vv in v.items() if kk != "keep"} for k, v in gates.items()},
                   by_step={str(k): v for k, v in by_step.items()},
                   by_step_ratio={f"{k[0]}|{k[1]}": v for k, v in by_step_ratio.items()},
                   grid_step_ratio={f"{k[0]}|{k[1]}": v for k, v in grid_step_ratio.items()},
                   by_trail=by_trail, by_lane=by_lane, by_side=by_side, by_family=by_family,
                   coords={k: {kk: {a: b for a, b in vv.items() if a != "curve"} for kk, vv in v.items()}
                           for k, v in coords.items()},
                   enabled=len(enabled), peak_open=peak_open(d), orders=int(len(d)),
                   picked=cut(everything), coins_positive=int((coin_net > 0).sum()))
    json.dump(summary, open(summary_path, "w"), indent=1, default=float)
    json.dump(enabled, open(enabled_path, "w"), separators=(",", ":"))

    # -- report ------------------------------------------------------------
    picked = summary["picked"]
    gated = gates[chosen]
    day_text = f"{time.strftime('%d.%m. %H:%M', time.gmtime(start / 1000))} – {time.strftime('%d.%m. %H:%M UTC', time.gmtime((start + 24 * HOUR) / 1000))}"

    def tile(label, value, sub=""):
        return f'<div class="tile">{esc(label)}<b>{value}</b><span class="muted">{esc(sub)}</span></div>'

    head = ["Orders", "PF", "Netto %", "Netto % (0.15)", "Win %"]
    H = [f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
         f"<title>24h Trade-Sim</title><style>{CSS}</style><h1>24-Stunden-Simulation auf 10-Sekunden-Kerzen</h1>",
         f"<p class=muted>{day_text} · Gate.io USDT-Futures · {coins} Symbole · {len(rels):,} Relationen "
         f"(Signal × Folgen/Gegen × Long/Short) × {len(df.SPECS)} Exits · Kosten 0.10 % je Rundlauf, Stress 0.15 %. "
         f"Netto % = Summe der Trade-Ergebnisse je 100 % Positionsgröße (ohne Hebel).</p>",
         "<div class=note><b>Lesart:</b> „vorher gewählt“ = Exit je Relation und TP-Step nur aus den Tagen davor "
         "bestimmt, dann auf diesen 24 h gemessen. Das ist die belastbare Zahl. „aktiviert“ = zusätzlich auf den "
         "24 h positiv; deren 24-h-Zahlen sind zur Auswahl benutzt worden und sagen nichts über morgen.</div>",
         "<div class=tiles>" + tile("Vorher gewählt: PF", f"{picked['pf']:.2f}", f"{picked['n']:,} Orders, Stress {picked['stress']:+.0f} %")
         + tile("Stunden im Plus", f"{picked['hours']}/{picked['traded']}", "nach Schlusszeit")
         + tile(f"Mit Gate: PF", f"{gated['pf']:.2f}", f"{chosen}; {gated['n']:,} Orders")
         + tile("Aktiviert", f"{len(enabled):,}", "Configs (in-sample)")
         + tile("Alle Configs PF≥1.1", f"{good_configs:,}", f"von {total_configs:,} gehandelten") + "</div>"]
    if all_path:
        w = summary["whole"]
        order = ["alle"] + [f"TP {s}" for s in df.STEPS] + [f"SL {r}" for r in df.RATIOS] + [f"Trail {t}" for t in df.TRAILS]
        H.append(f"<h2>0. Alle vorher gewählten Configs ({w['picks']:,})</h2><p class=muted>Ein Exit je Relation und TP-Step, "
                 "nur aus den Tagen davor bestimmt, ohne Gate. Die Abschnitte 1 ff. zeigen die je TP-Step besten "
                 f"{len(picks):,} davon mit Stufen und Koordination.</p>"
                 + table(["Gruppe", "Orders", "PF", "Netto %", "Netto % (0.15)"],
                         [[esc(k), f"{v['n']:,}", f"{v['pf']:.2f}", f"{v['net']:+.0f}", f"{v['stress']:+.0f}"]
                          for k in order if (v := w["groups"].get(k))])
                 + "<h3>PF je TP-Step (alle gewählten)</h3>"
                 + bars([(f"TP{s}", w["groups"][f"TP {s}"]["pf"]) for s in df.STEPS if f"TP {s}" in w["groups"]], ref=1.0))
    H.append("<h2>1. Stunden: Netto je Stunde (vorher gewählt)</h2>" + columns(curves["alle vorher gewählten"], labels, title="Netto je Stunde"))
    H.append(f"<h3>mit Gate „{esc(chosen)}“</h3>" + columns(curves[f"mit Gate „{chosen}“"], labels, title="Netto je Stunde mit Gate"))
    H.append("<h3>Kumuliert</h3>" + lines([(k, np.cumsum(v).tolist()) for k, v in curves.items()], labels))
    H.append("<h3>Neue Orders je Stunde (vorher gewählt)</h3>" + columns(orders_per_hour.tolist(), labels, fmt="{:.0f}", title="Orders je Stunde"))

    H.append("<h2>2. TP-Step × SL-Ratio — alle Relationen (rohes Raster)</h2><p class=muted>PF des Tages, gepoolt über alle Signale und Trailing-Typen.</p>"
             + heat([f"TP{s}" for s in df.STEPS], [f"SL {r}" for r in df.RATIOS],
                    lambda r, c: grid_step_ratio[(int(r[2:]), float(c[3:]))][0],
                    lambda r, c: f"{grid_step_ratio[(int(r[2:]), float(c[3:]))][0]:.2f}"))
    H.append("<h2>3. TP-Step × SL-Ratio — vorher gewählte Configs</h2><p class=muted>PF · Orders · Stunden im Plus.</p>"
             + heat([f"TP{s}" for s in df.STEPS], [f"SL {r}" for r in df.RATIOS],
                    lambda r, c: by_step_ratio[(int(r[2:]), float(c[3:]))]["pf"] if by_step_ratio[(int(r[2:]), float(c[3:]))]["n"] else None,
                    lambda r, c: (lambda s: f"{s['pf']:.2f}<br><span class=muted>{s['n']:,} · {s['hours']}/{s['traded']}h</span>")(by_step_ratio[(int(r[2:]), float(c[3:]))])))
    H.append("<h3>Je TP-Step</h3>" + bars([(f"TP{s}", by_step[s]["pf"]) for s in df.STEPS if by_step[s]["n"]], ref=1.0)
             + table(["TP", *head, "Stunden +"], [row_of(by_step[s], [f"TP{s}"]) + [f"{by_step[s]['hours']}/{by_step[s]['traded']}"]
                                                 for s in df.STEPS if by_step[s]["n"]]))

    H.append("<h2>4. Trailing-Typen</h2><p class=muted>off = festes TP/SL · only = nur Trailing · bf/bd = TP+SL+Trailing fest/dynamisch · of/od = nur Trailing fest/dynamisch.</p>"
             + bars([(t, by_trail[t]["pf"]) for t in df.TRAILS if by_trail[t]["n"]], ref=1.0)
             + table(["Trailing", *head, "Stunden +"], [row_of(by_trail[t], [t]) + [f"{by_trail[t]['hours']}/{by_trail[t]['traded']}"]
                                                        for t in df.TRAILS if by_trail[t]["n"]]))
    H.append("<h3>Rohes Raster: Trailing × TP-Step (alle Relationen)</h3>"
             + heat(list(df.TRAILS), [f"TP{s}" for s in df.STEPS], lambda r, c: grid_trail_step[(r, int(c[2:]))][0],
                    lambda r, c: f"{grid_trail_step[(r, int(c[2:]))][0]:.2f}"))

    H.append("<h2>5. Stufen</h2>" + table(["Stufe", "Orders", "PF", "Stunden +"],
             [["Raster: alle Configs", f"{int(acc[:, :, 1, 2].sum()):,}", f"{pooled(list(range(len(df.SPECS))))[0]:.2f}", "–"],
              ["vorher gewählt (bester Exit je Relation und TP-Step)", f"{picked['n']:,}", f"{picked['pf']:.2f}", f"{picked['hours']}/{picked['traded']}"],
              [f"+ Gate „{esc(chosen)}“", f"{gated['n']:,}", f"{gated['pf']:.2f}", f"{gated['hours']}/{gated['traded']}"]]))
    H.append("<h3>Alle Gates (gewählt wird nach den Tagen davor)</h3>"
             + table(["Gate", "PF davor", *head, "Stunden +"],
                     [row_of(v, [esc(k), f"{v['prior_pf']:.2f}"]) + [f"{v['hours']}/{v['traded']}"] for k, v in gates.items()]))

    H.append("<h2>6. Koordinationen: Axis, Block, Relate</h2><p class=muted>Volumen-gewichtet, Deckel "
             f"{ce.CoreConfig().block_max_mult}×. „je Einheit“ = Netto je eingesetzter Positionsgröße: nur wenn dieser Wert über Basis liegt, "
             "ist die Koordination besser und nicht bloß größer.</p>")
    for sname, got in coords.items():
        H.append(f"<h3>{esc(sname)}</h3>" + bars([(k, v["per_unit"] * 100) for k, v in got.items()], fmt="{:+.2f}", ref=got["Basis"]["per_unit"] * 100)
                 + "<p class=muted>Netto je Einheit in Basispunkten</p>"
                 + table(["Koordination", "PF", "Netto %", "Netto % (0.15)", "Ø Größe", "erhöhte Orders", "PF der erhöhten", "Stunden +"],
                         [[esc(k), f"{v['pf']:.2f}", f"{v['net']:+.0f}", f"{v['stress']:+.0f}", f"{v['size']:.2f}", f"{v['raised']:,}",
                           f"{v['pf_raised']:.2f}" if v["raised"] else "–", f"{v['hours']}/{v['traded']}"] for k, v in got.items()]))
    best_c = coords[f"mit Gate „{chosen}“"]
    H.append("<h3>Verlauf mit Gate: Basis, bestes Block, Relate</h3>"
             + lines([(k, best_c[k]["curve"]) for k in ("Basis", max(BLOCKS, key=lambda b: best_c[b]["per_unit"]),
                                                         "Auto Axis+Block+Relate")], labels))

    fam_rows = sorted(((f, v) for f, v in by_family.items() if v["n"]), key=lambda kv: -kv[1]["pf"])
    H.append("<h2>7. Indikationen und Signale (vorher gewählt, auf den 24 h)</h2>"
             + bars([(f, v["pf"]) for f, v in fam_rows[:40]], ref=1.0, height=18)
             + table(["Familie", *head, "Stunden +", "aktivierte Configs"],
                     [row_of(v, [esc(f)]) + [f"{v['hours']}/{v['traded']}", sum(family(p["rel"]) == f for p in enabled)] for f, v in fam_rows]))
    H.append("<h2>8. Lanes und Seiten</h2>" + table(["", *head, "Stunden +"],
             [row_of(v, [f"{m}m"]) + [f"{v['hours']}/{v['traded']}"] for m, v in by_lane.items()]
             + [row_of(v, ["Long" if d > 0 else "Short"]) + [f"{v['hours']}/{v['traded']}"] for d, v in by_side.items()]))

    order = np.argsort(coin_net)
    H.append("<h2>9. Symbole</h2><p class=muted>" + f"{summary['coins_positive']} von {int((np.bincount(d['coin'].astype(int), minlength=len(names)) > 0).sum())} Symbolen im Plus. Die 15 besten und 15 schlechtesten.</p>"
             + bars([(str(names[i]), float(coin_net[i])) for i in list(order[::-1][:15]) + list(order[:15])[::-1]], fmt="{:+.0f}", ref=0.0, height=18))
    H.append("<h2>10. Beste aktivierte Configs (in-sample)</h2>"
             + table(["Signal", "Richtung", "Lane", "Seite", "TP", "SL", "Trailing", "PF davor", "PF 24h", "Orders 24h"],
                     [[esc(f"{p['rel'][0]}:{p['rel'][1]}"), "folgen" if p["rel"][3] > 0 else "gegen", f"{p['rel'][2]}m",
                       "L" if p["rel"][4] > 0 else "S", p["step"], p["ratio"], p["trail"], f"{p['pf']:.2f}", f"{p['day_pf']:.2f}", p["day_n"]]
                      for p in sorted(enabled, key=lambda p: -p["day_net"])[:100]]))
    H.append(f"<h2>11. Margin-Realität</h2><p>Gleichzeitig offen wären bis zu {summary['peak_open']:,} Positionen "
             f"({summary['orders']:,} Orders in 24 h, vorher gewählt). Ein kleines Konto kann davon nur einen Bruchteil ausführen; "
             "die Reihenfolge entscheidet dann, welche.</p>")
    open(report, "w").write("".join(H))
    print("report", report, "picked pf", round(picked["pf"], 3), "gate", chosen, round(gated["pf"], 3), "enabled", len(enabled))


if __name__ == "__main__":
    main(*sys.argv[1:])
