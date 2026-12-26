#!/usr/bin/env python3
"""Detailed HTML report of one or more trade_sim.py result files (self-contained page, inline SVG, no external assets).

Sections: comparison of the arms, then per arm: headline figures, cumulative net and hourly table, validation timeline,
stages and last-N lanes (Base -> Main -> Real -> Exec by type, indication, TP range, TP step and direction), executed
lanes (positive / negative and the exact stage path a position executed on), types, indications, TP steps, TP ranges,
SL ratios, directions, configurations, exit reasons, symbols, signal coverage (every pack must signal and close shadow
orders) and every executed trade.

PF is gains over losses of the pooled net results (after PositionCost); every PF is shown with its order count.

usage: trade_sim_report.py --in A.json[:label] [--in B.json[:label] ...] --out report.html
"""
from __future__ import annotations

import argparse
import collections
import html
import json
import math
import re
import time

E = html.escape


def pf(gp, gl):
    if gl > 0:
        return gp / gl
    return 99.0 if gp > 0 else None


def fpf(v):
    if v is None:
        return "—"
    return "no loss" if v >= 99 else f"{v:.2f}"


def pf_cls(v):
    if v is None:
        return ""
    return "good" if v >= 1.0 else "bad"


def fnum(v, d=2):
    return "—" if v is None else f"{v:,.{d}f}"


def ts(t):
    return time.strftime("%m-%d %H:%M", time.gmtime(t)) if t else "—"


def acc(vals):
    gp = sum(v for v in vals if v > 0)
    gl = -sum(v for v in vals if v < 0)
    return pf(gp, gl), len(vals), sum(vals), (100.0 * sum(1 for v in vals if v > 0) / len(vals)) if vals else None


# ---------------------------------------------------------------- charts
def line_chart(series, w=900, h=240, yfmt="{:.1f}", zero=True, title=""):
    """series: [(label, color, [(x, y), ...])]"""
    pts = [p for _, _, s in series for p in s]
    if not pts:
        return "<p class=muted>no data</p>"
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts] + ([0.0] if zero else [])
    x0, x1 = min(xs), max(xs) or 1
    y0, y1 = min(ys), max(ys)
    if y1 == y0:
        y1 = y0 + 1
    pl, pr, pt, pb = 58, 16, 18, 28
    X = lambda x: pl + (x - x0) / ((x1 - x0) or 1) * (w - pl - pr)
    Y = lambda y: pt + (y1 - y) / (y1 - y0) * (h - pt - pb)
    out = [f'<svg viewBox="0 0 {w} {h}" class=chart role=img aria-label="{E(title)}">']
    for i in range(5):
        y = y0 + (y1 - y0) * i / 4
        out.append(f'<line x1={pl} x2={w - pr} y1={Y(y):.1f} y2={Y(y):.1f} class=grid />'
                   f'<text x={pl - 6} y={Y(y) + 4:.1f} class=ax text-anchor=end>{E(yfmt.format(y))}</text>')
    for i in range(7):
        x = x0 + (x1 - x0) * i / 6
        out.append(f'<text x={X(x):.1f} y={h - 8} class=ax text-anchor=middle>{ts(x)}</text>')
    if zero and y0 < 0 < y1:
        out.append(f'<line x1={pl} x2={w - pr} y1={Y(0):.1f} y2={Y(0):.1f} class=zero />')
    for label, color, s in series:
        if not s:
            continue
        d = " ".join(f"{'M' if i == 0 else 'L'}{X(x):.1f},{Y(y):.1f}" for i, (x, y) in enumerate(s))
        out.append(f'<path d="{d}" fill=none stroke="{color}" stroke-width=1.8><title>{E(label)}</title></path>')
    out.append("</svg>")
    legend = "".join(f'<span class=lg><i style="background:{c}"></i>{E(l)}</span>' for l, c, _ in series)
    return "".join(out) + f"<div class=legend>{legend}</div>"


def bar_chart(rows, w=900, h=200, title=""):
    """rows: [(label, value)] -> signed bars"""
    if not rows:
        return "<p class=muted>no data</p>"
    vals = [v for _, v in rows]
    hi, lo = max(vals + [0.0]), min(vals + [0.0])
    if hi == lo:
        hi = lo + 1
    pl, pr, pt, pb = 50, 10, 10, 40
    bw = (w - pl - pr) / len(rows)
    Y = lambda y: pt + (hi - y) / (hi - lo) * (h - pt - pb)
    out = [f'<svg viewBox="0 0 {w} {h}" class=chart role=img aria-label="{E(title)}">',
           f'<line x1={pl} x2={w - pr} y1={Y(0):.1f} y2={Y(0):.1f} class=zero />',
           f'<text x={pl - 6} y={Y(hi) + 4:.1f} class=ax text-anchor=end>{hi:.2f}</text>',
           f'<text x={pl - 6} y={Y(lo) + 4:.1f} class=ax text-anchor=end>{lo:.2f}</text>']
    step = max(1, len(rows) // 24)
    for i, (label, v) in enumerate(rows):
        x = pl + i * bw
        y_top, y_bot = (Y(v), Y(0)) if v >= 0 else (Y(0), Y(v))
        out.append(f'<rect x={x + 1:.1f} y={y_top:.1f} width={max(1.0, bw - 2):.1f} height={max(0.5, y_bot - y_top):.1f} '
                   f'class={"pos" if v >= 0 else "neg"}><title>{E(label)}: {v:.3f}</title></rect>')
        if i % step == 0:
            out.append(f'<text x={x + bw / 2:.1f} y={h - 24} class=ax text-anchor=end transform="rotate(-45 {x + bw / 2:.1f} {h - 24})">{E(label)}</text>')
    out.append("</svg>")
    return "".join(out)


# ---------------------------------------------------------------- tables
def table(head, rows, cls="", sort=True):
    th = "".join(f"<th>{E(h)}</th>" for h in head)
    body = []
    for r in rows:
        cells = []
        for c in r:
            if isinstance(c, tuple):            # (text, css class)
                cells.append(f'<td class="{c[1]}">{E(str(c[0]))}</td>')
            else:
                cells.append(f"<td>{E(str(c))}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<div class=tw><table class="{cls}{" sortable" if sort else ""}"><thead><tr>{th}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


GROUP_HEAD = ["group", "Sets", "valid %", "exec-ready %", "eff PF", "eff orders", "next8 PF", "next50 PF",
              "exec PF", "orders", "net %", "win %", "blocks50 ≥1", "min N"]


def group_rows(rows, only_active=False):
    out = []
    for r in rows:
        if only_active and not r.get("orders") and not r.get("valid_pct"):
            continue
        out.append([r["group"], r["sets"], fnum(r["valid_pct"]), fnum(r.get("executable_pct")),
                    (fpf(r["eff_pf"]), pf_cls(r["eff_pf"])), r.get("eff_orders", 0),
                    (fpf(r["next8_pf"]), pf_cls(r["next8_pf"])), (fpf(r["next50_pf"]), pf_cls(r["next50_pf"])),
                    (fpf(r["exec_pf"]), pf_cls(r["exec_pf"])), r["orders"], fnum(r["net_pct"]),
                    fnum(r["win_pct"], 1), r["blocks50_pf1"], r["min_n"] if r["min_n"] is not None else "—"])
    return out


def trade_group(trades, keyf):
    g = collections.defaultdict(list)
    for t in trades:
        g[keyf(t)].append(t["net_pct"])
    rows = []
    for k, v in sorted(g.items(), key=lambda kv: (-len(kv[1]), str(kv[0]))):
        p, n, net, win = acc(v)
        rows.append([k, n, (fpf(p), pf_cls(p)), fnum(net, 3), fnum(win, 1), fnum(net / n if n else None, 4)])
    return rows


TRADE_GROUP_HEAD = ["group", "orders", "exec PF", "net %", "win %", "net % / order"]


def stage_tables(out):
    """Stages / last-N per dimension: pooled over every validation sample (one row per stage)."""
    se = out.get("stage_evaluations") or []
    if not se:
        return "<p class=muted>Run trade_sim.py with --stage-details for the stage tables.</p>"
    agg = collections.defaultdict(lambda: collections.defaultdict(float))
    for r in se:
        a = agg[(r["dimension"], r["group"], r["stage"])]
        for f in ("evaluated", "passed", "orders", "gain", "loss", "samples_full", "samples_insufficient", "sets", "sets_passed"):
            a[f] += r.get(f) or 0
        whole = r.get("all_paper") or {}
        a["all_orders"] += whole.get("orders", 0) or 0
        a["all_gain"] += whole.get("gain", 0) or 0
        a["all_loss"] += whole.get("loss", 0) or 0
        pp = r.get("post_paper") or {}
        a["post_orders"] += pp.get("count", pp.get("orders", 0)) or 0
        a["post_gain"] += pp.get("gain", 0) or 0
        a["post_loss"] += pp.get("loss", 0) or 0
        vb = r.get("validated_base_paper") or {}
        a["vb_orders"] += vb.get("count", vb.get("orders", 0)) or 0
        a["vb_gain"] += vb.get("gain", 0) or 0
        a["vb_loss"] += vb.get("loss", 0) or 0
    stage_order = {"base": 0, "main": 1, "real": 2, "exec": 3, "baseLong": 0, "baseShort": 1, "baseMinimal": 2,
                   "mainLong": 3, "mainShort": 4, "mainMinimal": 5, "negative": 6, "real_": 7, "realNegative": 8}
    html_parts = []
    titles = {"all": "All Sets", "type": "By type (pack / kind)", "indication": "By indication (pack)",
              "tprange": "By TP range (pack / kind / range)", "step": "By TP step (kind / step, all packs)",
              "side": "By direction (pack / side)"}
    head = ["group", "stage", "Sets", "Sets passed", "lanes evaluated", "lanes passed", "passed %", "full sample %", "Stage PF (every order)", "stage orders",
            "Post-Stage PF (validated)", "post-stage orders", "window PF of the passed lanes", "window orders"]
    for dim in ("all", "type", "indication", "tprange", "step", "side"):
        rows = []
        keys = sorted((k for k in agg if k[0] == dim), key=lambda k: (k[1], stage_order.get(k[2], 9)))
        for k in keys:
            a = agg[k]
            sel = pf(a["gain"], a["loss"])
            post = pf(a["post_gain"], a["post_loss"]) if a["post_orders"] else None
            whole = pf(a["all_gain"], a["all_loss"]) if a["all_orders"] else None
            rows.append([k[1], k[2], int(a["sets"]), int(a["sets_passed"]), int(a["evaluated"]), int(a["passed"]),
                         fnum(100 * a["passed"] / a["evaluated"] if a["evaluated"] else None),
                         fnum(100 * a["samples_full"] / a["evaluated"] if a["evaluated"] else None),
                         (fpf(whole), pf_cls(whole)), int(a["all_orders"]), (fpf(post), pf_cls(post)), int(a["post_orders"]), (fpf(sel), pf_cls(sel)), int(a["orders"])])
        if rows:
            html_parts.append(f"<h4>{E(titles[dim])}</h4>" + table(head, rows))
    return "".join(html_parts)


LANE_RE = re.compile(r"/(base|main|real|exec):(\d+)-(\d+)([pnba]?)-(\d+)([pnba]?)")


def lane_path(t):
    lid = t.get("exec_lane_id") or ""
    parts = LANE_RE.findall(lid)
    if not parts:
        return "(no stage path)"
    return " → ".join(f"{s}:{l}/{sh}{sm}/{la}{lm}" for s, l, sh, sm, la, lm in parts)


def lane_stage(t, stage):
    for s, l, sh, sm, la, lm in LANE_RE.findall(t.get("exec_lane_id") or ""):
        if s == stage:
            return f"{stage} long {l} · short {sh}{sm or ''} · last {la}{lm or ''}"
    return f"{stage}: —"


def per_entry(trades):
    """Every entry counted once: Sets that bought the same signal (symbol, direction, minute) are one entry at their mean result."""
    seen = collections.defaultdict(list)
    for t in trades:
        seen[(t["symbol"], t["side"], t["t_in"])].append(t["net_pct"])
    return [sum(v) / len(v) for v in seen.values()]


def drawdown(trades):
    """Largest fall of the summed settled results, every Set's order at its volume (the whole stack), in percent of one base notional."""
    total = peak = worst = 0.0
    for t in sorted(trades, key=lambda r: r["t_out"]):
        total += t["weighted_net_pct"]
        peak = max(peak, total)
        worst = max(worst, peak - total)
    return worst


def arm_section(label, out, idx):
    trades = out.get("trades") or []
    a = out["all"]
    parts = [f'<section id="arm{idx}"><h2>{E(label)}</h2>']
    parts.append(f"<p class=muted>Window {E(out['window'])}: {ts(out['start_utc'])} – {ts(out['end_utc'])} UTC, "
                 f"{out['hours']} h simulated after {fnum(out['data_coverage']['prehistory_hours'], 1)} h pre-history; "
                 f"{len(out['symbols'])} symbols ({E(', '.join(out['symbols']))}); {out['sets']} independent Sets; "
                 f"validation sampled every {out['stage_report_sample_every_seconds']} s; execution validated per order; "
                 f"run time {fnum(out['runtime']['elapsed_s'] / 60, 1)} min.</p>")
    vw = out.get("volume_weighted") or {}
    once = acc(per_entry(trades))
    oe = out.get("open_at_end") or []
    kp = [("Executed PF", fpf(a["exec_pf"]), pf_cls(a["exec_pf"])), ("Executed orders", str(a["orders"]), ""),
          ("Net % (sum per order)", fnum(a["net_pct"]), "good" if a["net_pct"] > 0 else "bad"),
          ("Exec PF per entry", fpf(once[0]), pf_cls(once[0])), ("Entries", str(once[1]), ""), ("Max drawdown % (whole stack)", fnum(drawdown(trades)), ""),
          ("Win %", fnum(a["win_pct"], 1), ""), ("Volume-weighted PF", fpf(vw.get("pf")), pf_cls(vw.get("pf"))),
          ("Eff PF (post-Base, in-sample)", fpf(a["eff_pf"]), pf_cls(a["eff_pf"])),
          ("Valid after Base %", fnum(a["valid_pct"]), ""), ("Valid through all stages %", fnum(a["executable_pct"]), ""),
          ("Next 8 PF", fpf(a["next8_pf"]), pf_cls(a["next8_pf"])), ("Next 50 PF", fpf(a["next50_pf"]), pf_cls(a["next50_pf"])),
          ("Open at end", str(len(oe)), ""), ("Closed + marked PF", fpf(out.get("closed_and_marked_pf")), pf_cls(out.get("closed_and_marked_pf")))]
    parts.append("<div class=kpis>" + "".join(f'<div class=kpi><div class="v {c}">{E(v)}</div><div class=l>{E(l)}</div></div>'
                                                for l, v, c in kp) + "</div>")
    # cumulative net
    cum, s = [], 0.0
    wcum, ws = [], 0.0
    for t in sorted(trades, key=lambda r: r["t_out"]):
        s += t["net_pct"]
        ws += t["weighted_net_pct"]
        cum.append((t["t_out"], s))
        wcum.append((t["t_out"], ws))
    parts.append("<h3>Cumulative net (by exit time)</h3>" + line_chart(
        [("net % per order, summed", "var(--c1)", cum), ("volume-weighted", "var(--c2)", wcum)], title="cumulative net"))
    ev = out.get("evaluations") or []
    parts.append("<h3>Validation timeline (every cycle)</h3>" + line_chart(
        [("valid after Base %", "var(--c1)", [(e["t"], e["valid_pct"]) for e in ev]),
         ("valid through every stage %", "var(--c2)", [(e["t"], e["executable_pct"]) for e in ev])],
        yfmt="{:.1f}%", title="validation"))
    hr = out.get("hourly") or []
    parts.append("<h3>Hourly executed net %</h3>" + bar_chart([(ts(h["t"])[6:], h["net_pct"]) for h in hr], title="hourly net"))
    parts.append("<details><summary>Hourly table</summary>" + table(
        ["hour UTC", "orders", "wins", "exec PF", "net %", "valid %", "exec-ready %", "eff PF", "next8 PF", "next50 PF"],
        [[ts(h["t"]), h["orders"], h["wins"], (fpf(h["exec_pf"]), pf_cls(h["exec_pf"])), fnum(h["net_pct"], 3),
          fnum(h["valid_pct"]), fnum(h["executable_pct"]), fpf(h["eff_pf"]),
          fpf((h.get("next") or {}).get("8")), fpf((h.get("next") or {}).get("50"))] for h in hr]) + "</details>")
    pos_h = sum(1 for h in hr if h["net_pct"] > 0)
    parts.append(f"<p>Hours with a positive executed net: <b>{pos_h} of {len(hr)}</b> "
                 f"({sum(1 for h in hr if h['orders'])} hours with orders).</p>")
    days = out.get("daily") or []
    if days:
        parts.append("<h3>Daily executed results</h3>")
        parts.append(table(
            ["day UTC", "orders", "wins", "exec PF", "net %", "valid after Base %", "exec-ready %"],
            [[d["day"], d["orders"], d["wins"], (fpf(d["exec_pf"]), pf_cls(d["exec_pf"])), fnum(d["net_pct"], 3),
              fnum(d["valid_pct"]), fnum(d["executable_pct"])] for d in days]))
        for d in days:
            blocks = []
            for title, key in (("type", "by_type"), ("direction", "by_side"), ("TP step", "by_step"), ("symbol", "by_symbol")):
                rows = d.get(key) or []
                if not rows:
                    continue
                blocks.append(f"<h4>{E(d['day'])} by {E(title)}</h4>" + table(
                    ["group", "orders", "wins", "exec PF", "net %"],
                    [[r["group"], r["orders"], r["wins"], (fpf(r["exec_pf"]), pf_cls(r["exec_pf"])), fnum(r["net_pct"], 3)] for r in rows]))
            if blocks:
                parts.append(f"<details><summary>{E(d['day'])}: {d['orders']} orders, exec PF {E(fpf(d['exec_pf']))}</summary>"
                             + "".join(blocks) + "</details>")

    # stages
    sl = out.get("stage_last_n")
    parts.append("<h3>Stages and last-N lanes (Base → Main → Real → Exec)</h3>")
    if sl:
        rows = []
        for stg, o in sl.items():
            if stg == "enabled":
                continue
            rows.append([stg, ", ".join(map(str, o.get("long") or o.get("longModes") or [])), ", ".join(map(str, o.get("short") or [])),
                         ", ".join(map(str, o.get("shortModes") or [])), ", ".join(map(str, o.get("last") or [])),
                         ", ".join(map(str, o.get("lastModes") or []))])
        parts.append("<p>Configured last-N grid (every combination is its own lane):</p>" +
                     table(["stage", "long windows", "short windows", "short modes", "last windows", "last modes"], rows, sort=False))
    g = out.get("gate") or {}
    parts.append(f"<p class=muted>Gate: Base long {g.get('window')}, short {g.get('short')}, Main {g.get('main_n')}, Real {g.get('real_n')}, "
                 f"min PF {g.get('min_pf')}, max drawdown time {g.get('max_ddt_h')} h, lookback {g.get('lookback_bars')} bars. "
                 "Selection PF = PF of the window orders of the lanes that passed (in-sample); post-stage paper PF = the orders "
                 "the stage's Set then holds.</p>")
    parts.append(stage_tables(out))

    # executed lanes
    parts.append("<h3>Executed lanes</h3>")
    if any(t.get("ends") for t in trades):
        parts.append("<h4>End / Pause / Next lanes (eWpPnN; an order several lanes opened counts in each)</h4>" +
                     table(TRADE_GROUP_HEAD, trade_group([{**t, "end": e} for t in trades for e in t["ends"]], lambda t: t["end"])))
    parts.append("<h4>Positive / negative lane</h4>" + table(TRADE_GROUP_HEAD, trade_group(trades, lambda t: t.get("lane") or "—")))
    for stg in ("base", "main", "real", "exec"):
        parts.append(f"<h4>Executed by {stg} last-N lane</h4>" + table(TRADE_GROUP_HEAD, trade_group(trades, lambda t, s=stg: lane_stage(t, s))))
    parts.append("<details><summary>Executed by full stage path</summary>" +
                 table(TRADE_GROUP_HEAD, trade_group(trades, lane_path)) + "</details>")

    # groups
    parts.append("<h3>Strategy types (pack / kind)</h3>" + table(GROUP_HEAD, group_rows(out["types"])))
    parts.append("<h3>Indications / strategies (pack)</h3>" + table(GROUP_HEAD, group_rows(out["indications"])))
    if out.get("steps"):
        parts.append("<h3>TP steps (all packs; trailing by arm:give)</h3>" + table(GROUP_HEAD, group_rows(out["steps"])))
    parts.append("<h4>TP steps of executed orders (one TP step = 0.1 %)</h4>" + table(
        TRADE_GROUP_HEAD, trade_group(trades, lambda t: f"{t['kind']} step {t['step']:02d}" if t["kind"] != "trail" else f"trail {t['trail']}")))
    parts.append("<h3>TP ranges (all packs)</h3>" + table(GROUP_HEAD, group_rows(out["tpranges_all"])))
    parts.append("<details><summary>TP ranges by pack</summary>" + table(GROUP_HEAD, group_rows(out["tpranges"])) + "</details>")
    parts.append("<details><summary>Ranges by pack (step / trailing pair)</summary>" + table(GROUP_HEAD, group_rows(out["ranges"], True)) + "</details>")
    parts.append("<h3>SL ratios</h3>" + table(GROUP_HEAD, group_rows(out["sl"], True)))
    parts.append("<h3>Directions</h3>" + table(GROUP_HEAD, group_rows(out["sides"])))
    parts.append("<h4>Executed by direction</h4>" + table(TRADE_GROUP_HEAD, trade_group(trades, lambda t: "long" if t["side"] > 0 else "short")))
    parts.append("<h3>Exit reasons</h3>" + table(TRADE_GROUP_HEAD, trade_group(trades, lambda t: t["reason"])))
    parts.append("<h3>Symbols</h3>" + table(TRADE_GROUP_HEAD, trade_group(trades, lambda t: t["symbol"])))
    parts.append("<h3>Pack × kind × TP range (executed)</h3>" + table(TRADE_GROUP_HEAD, trade_group(
        trades, lambda t: f"{t['pack']} / {t['kind']} / {t['tp_range']}")))
    confs = [r for r in out.get("configurations") or [] if r["orders"] or r["valid_pct"]]
    confs.sort(key=lambda r: (-r["orders"], -r["valid_pct"]))
    parts.append(f"<details><summary>Configurations that validated or executed ({len(confs)} of {len(out.get('configurations') or [])})</summary>"
                 + table(GROUP_HEAD, group_rows(confs)) + "</details>")

    # coverage
    cov = out.get("signal_coverage") or []
    kinds_by_pack = collections.defaultdict(set)
    for r in out["types"]:
        p, k = r["group"].split("/", 1)
        kinds_by_pack[p].add(k)
    exec_by_pack = collections.Counter(t["pack"] for t in trades)
    valid_by_pack = {r["group"]: r["valid_pct"] for r in out["indications"]}
    sets_by_pack = {r["group"]: r["sets"] for r in out["indications"]}
    rows = []
    for c in cov:
        n_sets = sets_by_pack.get(c["pack"], 0)
        if not n_sets:
            status = ("off by configuration (0 Sets)", "muted")
        elif c["signals"] > 0 and c["shadow_closes"] > 0:
            status = ("processing", "good")
        elif not c["signals"]:
            status = ("no signal in this window", "bad")
        else:
            status = ("signals but no paper order", "bad")
        rows.append([c["pack"], n_sets, ", ".join(sorted(kinds_by_pack.get(c["pack"], ()))) or "—", c["signals"],
                     c["symbols_signaling"], c["shadow_closes"], fnum(valid_by_pack.get(c["pack"])),
                     exec_by_pack.get(c["pack"], 0), status])
    processing = sum(1 for r in rows if r[-1][0] == "processing")
    configured = sum(1 for r in rows if r[1])
    parts.append("<h3>Processing coverage (every configured indication / strategy must signal and trade its Sets on paper)</h3>"
                 f"<p><b>{processing} of {configured}</b> configured packs processed in the window "
                 f"({len(rows) - configured} packs have no Sets under this overlay).</p>" +
                 table(["pack", "Sets", "types", "signals in window", "symbols signalling", "paper closes", "valid %",
                        "executed", "status"], rows))

    oe_rows = [[ts(r["t_in"]), r["symbol"], r["set"], r["lane"], fnum(r["mark_net_pct"], 4)] for r in oe]
    if oe_rows:
        parts.append(f"<details><summary>Open at the end ({len(oe_rows)})</summary>" +
                     table(["entry", "symbol", "Set", "lane", "mark net %"], oe_rows) + "</details>")
    tr_rows = [[ts(t["t_in"]), ts(t["t_out"]), t["symbol"], "L" if t["side"] > 0 else "S", t["pack"], t["kind"],
                t["step"] if t["kind"] != "trail" else t["trail"], t["sl_ratio"], t["tp_range"], t["lane"], t["reason"],
                (fnum(t["net_pct"], 4), "good" if t["net_pct"] > 0 else "bad"), fnum(t["volume_multiple"], 2),
                lane_path(t)] for t in sorted(trades, key=lambda r: r["t_in"])]
    parts.append(f"<details><summary>All executed trades ({len(tr_rows)})</summary>" + table(
        ["entry", "exit", "symbol", "dir", "pack", "kind", "TP step / trail", "SL ratio", "TP range", "lane", "exit", "net %",
         "vol x", "stage path"], tr_rows) + "</details>")
    parts.append("</section>")
    return "".join(parts)


def coverage_section(label, cov, idx):
    """Paper processing of every Set (coverage_replay.py): pool PF before Base, normally under 1."""
    rows = cov["rows"]
    lo, hi = cov["window"]
    a = next(r for r in rows if r["dimension"] == "all")
    packs = [r for r in rows if r["dimension"] == "pack"]
    dead = [r["group"] for r in packs if not r["orders"]]
    parts = [f'<section id="cov{idx}"><h2>{E(label)}: processing coverage of every Set</h2>',
             f"<p class=muted>{ts(lo)} – {ts(hi)} UTC, {len(cov['symbols'])} symbols, {cov['sets']} Sets. Paper orders are "
             "every Set's own tape before any validation: the pool PF is normally under 1 and is not the executed PF.</p>",
             f"<p><b>{len(packs) - len(dead)} of {len(packs)}</b> packs closed paper orders; "
             f"<b>{a['sets'] - a['idle_sets']} of {a['sets']}</b> Sets closed at least one order "
             f"({a['orders']:,} paper orders, pool PF {fpf(a['pool_pf'])}).</p>"]
    head = ["group", "Sets", "Sets without an order", "paper orders", "pool PF", "net % (sum)"]
    titles = [("pack", "Indications / strategies (pack)"), ("family", "Signal families (all timeframes)"),
              ("type", "Pack × type"), ("kind", "Types"), ("tprange", "TP ranges"), ("step", "TP steps"),
              ("sl", "SL ratios"), ("side", "Directions")]
    for dim, title in titles:
        body = []
        for r in rows:
            if r["dimension"] != dim:
                continue
            row = [r["group"], r["sets"], (r["idle_sets"], "bad" if r["idle_sets"] else ""), r["orders"],
                   (fpf(r["pool_pf"]), pf_cls(r["pool_pf"])), fnum(r["net_pct"])]
            if dim == "pack":
                row.insert(2, cov["signals"].get(r["group"], 0))
            body.append(row)
        h = head[:2] + ["signals"] + head[2:] if dim == "pack" else head
        block = table(h, body)
        parts.append(f"<h3>{E(title)}</h3>" + (block if dim in ("pack", "kind", "tprange", "family")
                                                 else f"<details><summary>show</summary>{block}</details>"))
    parts.append("</section>")
    return "".join(parts)


CSS = """
:root{--bg:#fff;--fg:#1d2330;--mut:#6b7385;--line:#e3e6ec;--card:#f6f7f9;--good:#0b7a3e;--bad:#b42318;--c1:#2f6fdb;--c2:#d9822b;--pos:#3b9b63;--neg:#d0473a}
@media (prefers-color-scheme:dark){:root{--bg:#14171d;--fg:#e6e9ef;--mut:#9aa3b5;--line:#2a2f3a;--card:#1c2029;--good:#4cc38a;--bad:#ff7b6e;--c1:#6ea2ff;--c2:#f0a35b;--pos:#4cc38a;--neg:#ff7b6e}}
body{font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--fg);margin:0;padding:24px;max-width:1400px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:19px;border-top:2px solid var(--line);padding-top:18px;margin-top:32px}h3{font-size:16px;margin:26px 0 8px}h4{font-size:14px;margin:16px 0 6px;color:var(--mut)}
.muted{color:var(--mut)}.good{color:var(--good);font-weight:600}.bad{color:var(--bad);font-weight:600}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px;margin:14px 0}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px}.kpi .v{font-size:20px;font-variant-numeric:tabular-nums}.kpi .l{color:var(--mut);font-size:12px}
.tw{overflow-x:auto;max-height:640px;overflow-y:auto;border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:12.5px}
th,td{padding:4px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}th:first-child,td:first-child{text-align:left}
th{position:sticky;top:0;background:var(--card);cursor:pointer;user-select:none}tr:hover td{background:var(--card)}
.chart{width:100%;height:auto;max-width:900px}.chart .grid{stroke:var(--line)}.chart .zero{stroke:var(--mut);stroke-dasharray:3 3}
.chart .ax{fill:var(--mut);font-size:10px}.chart .pos{fill:var(--pos)}.chart .neg{fill:var(--neg)}
.legend{font-size:12px;color:var(--mut)}.lg{margin-right:14px}.lg i{display:inline-block;width:12px;height:3px;margin-right:5px;vertical-align:middle}
details{margin:10px 0}summary{cursor:pointer;font-weight:600}nav a{margin-right:12px}
"""

JS = """
document.querySelectorAll('table.sortable').forEach(t=>{t.querySelectorAll('th').forEach((th,i)=>{th.onclick=()=>{
const b=t.tBodies[0],r=[...b.rows],d=th.dataset.d=th.dataset.d==='a'?'d':'a';
const v=x=>{const s=x.cells[i].innerText.replace(/,/g,'');const n=parseFloat(s);return isNaN(n)?(s==='no loss'?1e9:s):n};
r.sort((x,y)=>{const a=v(x),c=v(y);return (a>c?1:a<c?-1:0)*(d==='a'?1:-1)});r.forEach(x=>b.appendChild(x))}})});
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inputs", action="append", required=True, help="trade_sim JSON[:label]")
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default="Trade simulation")
    ap.add_argument("--note", default="", help="free text (HTML-escaped) shown under the title")
    ap.add_argument("--coverage", action="append", default=[], help="coverage_replay.py JSON[:label]: every Set's paper processing")
    a = ap.parse_args()
    arms = []
    for spec in a.inputs:
        path, _, label = spec.partition(":")
        arms.append((label or path, json.load(open(path))))
    parts = [f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
             f"<title>{E(a.title)}</title><style>{CSS}</style><body><h1>{E(a.title)}</h1>"
             f"<p class=muted>Generated {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}. PF = gains / losses of the "
             "pooled net results after PositionCost, each with its order count. The pool PF before Base is normally under 1; "
             "what counts is the executed PF.</p>"]
    if a.note:
        parts.append(f"<p>{E(a.note)}</p>")
    parts.append("<nav>" + "".join(f'<a href="#arm{i}">{E(l)}</a>' for i, (l, _) in enumerate(arms))
                 + "".join(f'<a href="#cov{j}">{E(c.partition(":")[2] or c)}: coverage</a>' for j, c in enumerate(a.coverage)) + "</nav>")
    rows = []
    for l, o in arms:
        al = o["all"]
        hr = o.get("hourly") or []
        vw = (o.get("volume_weighted") or {}).get("pf")
        rows.append([l, o["sets"], len(o["symbols"]), o["hours"], (fpf(al["exec_pf"]), pf_cls(al["exec_pf"])), al["orders"],
                     fnum(al["net_pct"]), fnum(al["win_pct"], 1), (fpf(vw), pf_cls(vw)), fpf(al["eff_pf"]),
                     fnum(al["valid_pct"]), fnum(al["executable_pct"]), f"{sum(1 for h in hr if h['net_pct'] > 0)}/{len(hr)}",
                     sum(1 for c in o.get("signal_coverage") or [] if c["signals"] and c["shadow_closes"]),
                     len({r["group"] for r in o["indications"]}), fnum(o["runtime"]["elapsed_s"] / 60, 1)])
    parts.append("<h2>Comparison</h2>" + table(
        ["arm", "Sets", "symbols", "hours", "exec PF", "orders", "net %", "win %", "weighted PF", "eff PF", "valid %",
         "all-stage valid %", "hours > 0", "packs processing", "packs with Sets", "run min"], rows))
    for i, (l, o) in enumerate(arms):
        parts.append(arm_section(l, o, i))
    for j, spec in enumerate(a.coverage):
        path, _, label = spec.partition(":")
        parts.append(coverage_section(label or path, json.load(open(path)), j))
    parts.append(f"<script>{JS}</script></body></html>")
    with open(a.out, "w") as f:
        f.write("".join(parts))
    print(a.out)


if __name__ == "__main__":
    main()
