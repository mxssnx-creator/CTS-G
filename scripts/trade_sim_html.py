#!/usr/bin/env python3
"""Detailed HTML report of one trade_sim result (the JSON written by trade_sim.py --out; run it with --stage-details for the stage tables).

Sections: the headline figures (executed PF, orders, net, post-Base PF, validated and executable share, next-N PF), hourly net, the stage
funnel (Base -> Main -> Real -> Exec) overall and by type / indication / TP range / direction, the last-N windows of every stage and the
executed last-N lanes, strategy types, indications, TP ranges, TP steps, SL ratios, directions, signal coverage per pack (a pack that never
signals or never closes a shadow order is flagged), exits, every hour and every executed order.

usage: trade_sim_html.py RESULT.json OUT.html [--title TEXT]
"""
from __future__ import annotations

import argparse
import collections
import html
import json
import time


def esc(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def pf(g: float, l_: float):
    return round(g / l_, 3) if l_ > 0 else (99.0 if g > 0 else None)


def fmt(v, d: int = 3) -> str:
    if v is None:
        return "–"
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15 and d == 3:
        return f"{int(v):,}"
    if isinstance(v, float):
        return f"{v:,.{d}f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def pf_cell(v) -> str:
    cls = "" if v is None else "good" if v >= 1 else "bad"
    return f'<td class="num {cls}">{esc(fmt(v))}</td>'


def table(headers, rows, cls="stack") -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    return f'<div class="scroll"><table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def group_rows(items, first="group"):
    out = []
    for r in items:
        out.append("<tr>" + f"<td>{esc(r[first])}</td>" + f'<td class="num">{fmt(r["sets"])}</td>'
                   + f'<td class="num">{fmt(r["valid_pct"], 2)}</td><td class="num">{fmt(r["executable_pct"], 2)}</td>'
                   + pf_cell(r["eff_pf"]) + f'<td class="num">{fmt(r["eff_orders"])}</td>'
                   + pf_cell(r["next50_pf"]) + pf_cell(r["exec_pf"]) + f'<td class="num">{fmt(r["orders"])}</td>'
                   + f'<td class="num">{fmt(r["net_pct"], 2)}</td><td class="num">{esc(fmt(r["win_pct"], 1))}</td></tr>')
    return out


GROUP_HEAD = ("group", "Sets", "valid % (Base)", "executable %", "post-Base PF", "post-Base orders", "next 50 PF", "exec PF", "orders",
              "net %", "win %")


def bars_svg(values, labels, height=220) -> str:
    """Hourly net as bars around zero plus the cumulative net as a line; drawn in a fixed viewBox that scales to the width."""
    n = len(values)
    if not n:
        return ""
    w, pad = 960, 36
    cum, s = [], 0.0
    for v in values:
        s += v
        cum.append(s)
    top = max([0.0] + values + cum)
    bot = min([0.0] + values + cum)
    span = (top - bot) or 1.0
    y = lambda v: pad / 2 + (top - v) / span * (height - pad)
    bw = (w - 2 * pad) / n
    out = [f'<svg viewBox="0 0 {w} {height}" role="img" aria-label="hourly and cumulative net">',
           f'<line x1="{pad}" x2="{w - pad}" y1="{y(0):.1f}" y2="{y(0):.1f}" class="axis"/>']
    for i, v in enumerate(values):
        x = pad + i * bw
        y0, y1 = sorted((y(0), y(v)))
        out.append(f'<rect x="{x + 1:.1f}" y="{y0:.1f}" width="{max(1, bw - 2):.1f}" height="{max(0.5, y1 - y0):.1f}" class="{"up" if v >= 0 else "dn"}">'
                   f'<title>{esc(labels[i])}: {v:+.3f} %</title></rect>')
    pts = " ".join(f"{pad + (i + 0.5) * bw:.1f},{y(c):.1f}" for i, c in enumerate(cum))
    out.append(f'<polyline points="{pts}" class="cum"/>')
    for i in range(0, n, max(1, n // 8)):
        out.append(f'<text x="{pad + (i + 0.5) * bw:.1f}" y="{height - 4}" class="tick">{esc(labels[i])}</text>')
    out.append(f'<text x="{pad}" y="12" class="tick">max {top:+.2f} %</text><text x="{pad}" y="{height - pad / 2 + 4:.0f}" class="tick">min {bot:+.2f} %</text>')
    out.append("</svg>")
    return "".join(out)


def funnel(stage_rows, stages) -> str:
    rows = []
    shares = [100.0 * stage_rows[s]["passed"] / stage_rows[s]["evaluated"] for s in stages if stage_rows.get(s) and stage_rows[s]["evaluated"]]
    top = max(shares, default=0.0) or 1.0
    for s in stages:
        r = stage_rows.get(s)
        if not r:
            continue
        share = 100.0 * r["passed"] / r["evaluated"] if r["evaluated"] else 0.0
        rows.append(f'<div class="frow"><span class="fl">{esc(s.capitalize())}</span>'
                    f'<span class="fbar"><i style="width:{max(0.5, 100.0 * share / top):.2f}%"></i></span>'
                    f'<span class="fv">{fmt(r["passed"])} of {fmt(r["evaluated"])} ({share:.1f} %) · selection PF {esc(fmt(pf(r["gp"], r["gl"])))}'
                    f' on {fmt(r["orders"])} orders · after the stage {esc(fmt(r.get("post_pf")))} on {fmt(r.get("post_orders", 0))}</span></div>')
    return "".join(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("result")
    ap.add_argument("out")
    ap.add_argument("--title", default="")
    a = ap.parse_args()
    d = json.load(open(a.result))
    al = d["all"]
    stages = ("base", "main", "real", "exec")

    # stage rows: summed over every evaluation slot, per (dimension, group, stage)
    agg = collections.defaultdict(lambda: collections.defaultdict(float))
    for r in d.get("stage_evaluations") or []:
        g = agg[(r["dimension"], r["group"], r["stage"])]
        g["evaluated"] += r["evaluated"]
        g["passed"] += r["passed"]
        g["gp"] += r["gain"]
        g["gl"] += r["loss"]
        g["orders"] += r["orders"]
        g["full"] += r.get("samples_full", 0)
        post = r.get("post_paper") or {}
        g["pgp"] += post.get("gain") or 0.0
        g["pgl"] += post.get("loss") or 0.0
        g["post_orders"] += post.get("orders") or 0
    for g in agg.values():
        g["post_pf"] = pf(g["pgp"], g["pgl"]) if g["post_orders"] else None
    overall = {s: agg[("all", "all", s)] for s in stages if ("all", "all", s) in agg}

    def stage_table(dim):
        groups = sorted({k[1] for k in agg if k[0] == dim})
        rows = []
        for gname in groups:
            cells = [f"<td>{esc(gname)}</td>"]
            for s in stages:
                g = agg.get((dim, gname, s))
                if not g or not g["evaluated"]:
                    cells.append('<td class="num">–</td><td class="num">–</td><td class="num">–</td>')
                    continue
                cells.append(f'<td class="num">{100 * g["passed"] / g["evaluated"]:.1f}</td>')
                cells.append(pf_cell(pf(g["gp"], g["gl"])))
                cells.append(pf_cell(g["post_pf"]))
            rows.append("<tr>" + "".join(cells) + "</tr>")
        head = ["group"] + [f"{s.capitalize()} {x}" for s in stages for x in ("pass %", "selection PF", "post PF")]
        return table(head, rows)

    # executed orders by TP step, last-N lane and lane
    trades = d.get("trades") or []
    def by(keyf):
        out = collections.defaultdict(list)
        for t in trades:
            out[keyf(t)].append(t["net_pct"])
        return out
    def exec_rows(groups, label=lambda k: k):
        rows = []
        for k, v in sorted(groups.items(), key=lambda kv: (-len(kv[1]), str(kv[0]))):
            g = sum(x for x in v if x > 0)
            l_ = -sum(x for x in v if x < 0)
            rows.append(f"<tr><td>{esc(label(k))}</td><td class=\"num\">{len(v)}</td>" + pf_cell(pf(g, l_))
                        + f'<td class="num">{sum(v):+.3f}</td><td class="num">{100 * sum(1 for x in v if x > 0) / len(v):.1f}</td></tr>')
        return rows

    # TP steps from the per-configuration summaries
    steps = collections.defaultdict(lambda: collections.defaultdict(float))
    for c in d.get("configurations") or []:
        key = (c["kind"], int(c.get("step") or 0) if c["kind"] != "trail" else str(c.get("trail")))
        s = steps[key]
        s["sets"] += 1
        s["valid"] += c["valid_pct"]
        s["exe"] += c["executable_pct"]
        s["eg"] += c["eff_gain"]
        s["el"] += c["eff_loss"]
        s["en"] += c["eff_orders"]
        s["xg"] += c["exec_gain"]
        s["xl"] += c["exec_loss"]
        s["xn"] += c["orders"]
        s["net"] += c["net_pct"]
    step_rows = []
    for (kind, step), s in sorted(steps.items(), key=lambda kv: (kv[0][0], str(kv[0][1]).zfill(8))):
        label = f"{kind} · TP {step / 10:.1f} % (step {step})" if kind != "trail" else f"trail · {step}"
        step_rows.append(f"<tr><td>{esc(label)}</td><td class=\"num\">{int(s['sets'])}</td><td class=\"num\">{s['valid'] / s['sets']:.2f}</td>"
                         f"<td class=\"num\">{s['exe'] / s['sets']:.2f}</td>" + pf_cell(pf(s["eg"], s["el"])) + f'<td class="num">{int(s["en"]):,}</td>'
                         + pf_cell(pf(s["xg"], s["xl"])) + f'<td class="num">{int(s["xn"])}</td><td class="num">{s["net"]:.2f}</td></tr>')

    cov_rows = []
    for c in d.get("signal_coverage") or []:
        flag = "no signal" if not c["signals"] else "no shadow close" if not c["shadow_closes"] else "processing"
        cov_rows.append(f"<tr><td>{esc(c['pack'])}</td><td class=\"num\">{fmt(c['signals'])}</td><td class=\"num\">{fmt(c['symbols_signaling'])}</td>"
                        f"<td class=\"num\">{fmt(c['shadow_closes'])}</td><td class=\"{'bad' if flag != 'processing' else 'good'}\">{flag}</td></tr>")

    hourly = d.get("hourly") or []
    hlabels = [time.strftime("%m-%d %H:00", time.gmtime(h["t"])) for h in hourly]
    hour_rows = [f"<tr><td>{esc(hlabels[i])}</td><td class=\"num\">{h['valid_pct']:.2f}</td><td class=\"num\">{h['executable_pct']:.2f}</td>"
                 + pf_cell(h["eff_pf"]) + f'<td class="num">{h["orders"]}</td><td class="num">{h["net_pct"]:+.3f}</td>' + pf_cell(h["exec_pf"])
                 + f'<td class="num">{h["wins"]}</td></tr>' for i, h in enumerate(hourly)]

    trade_rows = [f"<tr><td>{esc(time.strftime('%m-%d %H:%M', time.gmtime(t['t_in'])))}</td><td>{esc(t['symbol'])}</td><td>{esc(t['pack'])}</td>"
                  f"<td>{esc(t['kind'])}</td><td>{'long' if t['side'] > 0 else 'short'}</td><td>{esc(t['tp_range'])}</td>"
                  f"<td class=\"num\">{esc(t['step'])}</td><td class=\"num\">{esc(t['sl_ratio'] if t['kind'] != 'trail' else t['trail'])}</td>"
                  f"<td>{esc(t['reason'])}</td><td class=\"num {'good' if t['net_pct'] > 0 else 'bad'}\">{t['net_pct']:+.4f}</td></tr>" for t in trades]

    settings = d.get("stage_last_n") or {}
    set_rows = []

    def lst(v):
        return ", ".join(str(x) for x in v) if isinstance(v, (list, tuple)) else ("" if v is None else str(v))

    for s in stages:
        o = settings.get(s) or {}
        if o:
            set_rows.append(f"<tr><td>{esc(s.capitalize())}</td><td>{esc(lst(o.get('long', o.get('longModes', ''))))}</td><td>{esc(lst(o.get('short')))}</td>"
                            f"<td>{esc(lst(o.get('shortModes')))}</td><td>{esc(lst(o.get('last')))}</td><td>{esc(lst(o.get('lastModes')))}</td></tr>")

    exits = d.get("exits") or {}
    vw = d.get("volume_weighted") or {}
    title = a.title or "Trade sim report"
    head_pf = al["exec_pf"]
    finding = (f"Executed PF {fmt(head_pf)} on {al['orders']:,} orders, net {al['net_pct']:+.2f} %"
               f" · {len(d['symbols'])} symbols, {d['hours']} h simulated")
    start = time.strftime("%Y-%m-%d %H:%M", time.gmtime(d["start_utc"]))
    end = time.strftime("%Y-%m-%d %H:%M", time.gmtime(d["end_utc"]))
    kpis = [("Executed PF", fmt(al["exec_pf"]), f"{al['orders']:,} orders"), ("Net", f"{al['net_pct']:+.2f} %", "of one position, after cost"),
            ("Post-Base PF", fmt(al["eff_pf"]), f"{al['eff_orders']:,} window orders (in-sample)"),
            ("Valid after Base", f"{al['valid_pct']:.2f} %", f"of {d['sets']:,} Sets"),
            ("Executable", f"{al['executable_pct']:.2f} %", "through every stage"),
            ("Next 50 PF", fmt(al["next50_pf"]), f"{al['next50_orders']:,} orders after validation"),
            ("Win rate", f"{fmt(al['win_pct'], 1)} %", f"blocks of 50 at PF ≥ 1: {al['blocks50_pf1']}"),
            ("Volume weighted PF", fmt(vw.get("pf")), f"net {fmt(vw.get('net_pct'), 2)} %"),
            ("Next 8 PF", fmt(al["next8_pf"]), f"{al['next8_orders']:,} orders after validation")]
    kpi_html = "".join(f'<div class="kpi"><b>{esc(v)}</b><span>{esc(k)}</span><small>{esc(s)}</small></div>' for k, v, s in kpis)
    nav = [("stages", "Stages"), ("lanes", "Last-N lanes"), ("types", "Types"), ("indications", "Indications"), ("tp", "TP ranges and steps"),
           ("sl", "SL ratios"), ("sides", "Directions"), ("coverage", "Coverage"), ("hours", "Hours"), ("trades", "Orders")]
    parts = [f"""<title>{esc(title)}</title>
<meta name="claude:search" content="A detailed trade simulation report: executed profit factor, orders and net by hour, the Base, Main, Real and Exec stage funnel, last-N lanes, strategy types, indications, TP steps and every executed order. Tables and a bar chart on a pale pink newspaper-style page.">
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@400;600;800&display=swap" rel="stylesheet">
<style>
:root{{color-scheme:light dark;--bg:light-dark(#ffe3dc,#1c1512);--card:light-dark(#fff3ef,#261c18);--ink:light-dark(#1a1817,#f3e9e4);--mute:light-dark(#6b5f5a,#b3a49c);--teal:light-dark(#0d7680,#4fb3bc);--claret:light-dark(#990f3d,#e0668f);--rule:light-dark(#e8c4ba,#3d2e28)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{background:var(--bg);color:var(--ink);font:16px/1.55 "Libre Franklin",system-ui,sans-serif;overflow-x:clip;margin:0}}
.band{{padding-block:clamp(24px,3.5vw,52px);padding-left:max(5vw,16px,env(safe-area-inset-left,0px));padding-right:max(5vw,16px,env(safe-area-inset-right,0px))}}
.wrap{{max-width:1240px;margin:0 auto}}
h1{{font-weight:800;font-size:clamp(30px,4.4vw,50px);line-height:1.05;margin:0 0 10px}}
h2{{font-weight:800;font-size:clamp(22px,2.6vw,30px);line-height:1.1;margin:0 0 6px}}
h3{{font-size:17px;margin:22px 0 6px}}
p{{max-width:70ch;margin:6px 0 14px}} .mute{{color:var(--mute)}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:2px;margin:22px 0;background:var(--rule)}}
.kpi{{background:var(--bg);padding:12px 14px}} .kpi b{{display:block;font-size:30px;font-weight:800;line-height:1.1}}
.kpi span{{display:block;font-weight:600}} .kpi small{{color:var(--mute);font-size:13px}}
.kpi:first-child b{{color:var(--teal)}}
svg{{width:100%;height:auto;display:block}} .axis{{stroke:var(--mute);stroke-width:1}} .up{{fill:var(--teal)}} .dn{{fill:var(--claret)}}
.cum{{fill:none;stroke:var(--ink);stroke-width:2}} .tick{{fill:var(--mute);font-size:13px}}
.scroll{{overflow-x:auto}} nav.scroll{{display:flex;gap:16px;white-space:nowrap;padding-block:10px;border-block:1px solid var(--rule)}}
nav a{{color:var(--teal);font-weight:600;text-decoration:none;flex:none;padding-block:10px}}
table{{border-collapse:collapse;width:100%;font-size:14px;margin:6px 0 18px}}
th{{text-align:left;font-weight:600;border-bottom:2px solid var(--ink);padding:6px 8px;white-space:nowrap}}
td{{border-bottom:1px solid var(--rule);padding:5px 8px;vertical-align:top}}
.num{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
.good{{color:var(--teal);font-weight:600}} .bad{{color:var(--claret)}}
.frow{{display:grid;grid-template-columns:5em minmax(0,1fr);gap:4px 12px;margin:10px 0}}
.fl{{font-weight:800}} .fbar{{background:var(--card);height:18px;display:block}} .fbar i{{display:block;height:100%;background:var(--teal)}}
.fv{{grid-column:2;font-size:14px;color:var(--mute)}}
.alt{{background:var(--card)}}
@media(max-width:600px){{table{{font-size:13px}}.stack thead{{display:none}}.stack tr{{display:grid;padding-block:10px}}.stack td{{display:flow-root;border:0;padding:3px 0;padding-inline-start:9em;text-align:start}}.stack td::before{{content:attr(data-l);float:inline-start;width:8.5em;margin-inline-start:-9em;white-space:normal;color:var(--mute)}}.stack td:empty{{display:none}}}}
</style>
<section class="band"><div class="wrap">
<h1>{esc(finding)}</h1>
<p class="mute">{esc(d['window'])} · {esc(start)} to {esc(end)} UTC · {esc(', '.join(d['symbols']))} · {d['sets']:,} Sets · lookback {d['gate']['lookback_bars']} bars
 · runtime {fmt((d.get('runtime') or {}).get('elapsed_s'), 0)} s. Every PF is gains over losses of the orders it covers, after PositionCost {round(float(d['config']['cost_pct']), 4)} %.
 The post-Base PF is in-sample (what the Sets were chosen on); the executed PF is what the walk-forward opened.</p>
<div class="kpis">{kpi_html}</div>
<h3>Net per hour (bars) and cumulative net (line), percent of one position</h3>
{bars_svg([h['net_pct'] for h in hourly], hlabels)}
<p class="mute">Exits: {esc(', '.join(f'{k} {v}' for k, v in sorted(exits.items(), key=lambda kv: -kv[1])) or 'none')}.
 Open at the end: {len(d.get('open_at_end') or [])} (closed + marked PF {esc(fmt(d.get('closed_and_marked_pf')))}).</p>
<nav class="scroll">{''.join(f'<a href="#{k}">{esc(v)}</a>' for k, v in nav)}</nav>
</div></section>"""]

    def section(anchor, heading, body, alt=False):
        parts.append(f'<section class="band{" alt" if alt else ""}" id="{anchor}"><div class="wrap"><h2>{esc(heading)}</h2>{body}</div></section>')

    if overall:
        section("stages", "Only the Sets that pass a stage reach the next one",
                "<p>Window combinations evaluated and passed per stage, summed over every evaluation slot; each bar is the pass share (the longest = the highest share). Selection PF = the windows that admitted them; "
                "after the stage = the orders of the Sets the stage built.</p>" + funnel(overall, stages)
                + "<h3>By strategy type</h3>" + stage_table("type") + "<h3>By indication</h3>" + stage_table("indication")
                + "<h3>By TP range</h3>" + stage_table("tprange") + "<h3>By direction</h3>" + stage_table("side"))
    else:
        section("stages", "Stages", "<p>No stage rows: run trade_sim with --stage-details.</p>")
    lane_groups = by(lambda t: t.get("exec_lane_id") or "(no lane id)")
    lane_label = lambda k: k.split(":", 1)[1] if ":" in k and len(k) > 60 else k
    section("lanes", "Last-N lanes", "<h3>Configured last-N windows per stage</h3>"
            + table(("stage", "long", "short", "short modes", "last", "last modes"), set_rows)
            + "<h3>Executed orders by lane (positive / negative)</h3>" + table(("lane", "orders", "PF", "net %", "win %"), exec_rows(by(lambda t: t.get("lane") or "pos")))
            + f"<h3>Executed orders by last-N lane path ({len(lane_groups)} lanes)</h3>"
            + table(("lane path", "orders", "PF", "net %", "win %"), exec_rows(lane_groups, lane_label)), alt=True)
    section("types", "Strategy types", table(GROUP_HEAD, group_rows(d.get("types") or [])))
    section("indications", "Indications", table(GROUP_HEAD, group_rows(d.get("indications") or [])), alt=True)
    section("tp", "TP ranges and TP steps", "<h3>TP ranges, every pack</h3>" + table(GROUP_HEAD, group_rows(d.get("tpranges_all") or []))
            + "<h3>TP ranges by pack and type</h3>" + table(GROUP_HEAD, group_rows(d.get("tpranges") or []))
            + "<h3>TP steps (base and Exit Sets) and trailing pairs</h3><p>One TP step = 0.1 % of price. Valid and executable shares are the mean over the step's Sets.</p>"
            + table(("TP step", "Sets", "valid %", "executable %", "post-Base PF", "post-Base orders", "exec PF", "orders", "net %"), step_rows)
            + "<h3>Executed orders by TP step</h3>" + table(("TP step", "orders", "PF", "net %", "win %"), exec_rows(by(lambda t: f"{t['kind']} step {t['step']}"))))
    section("sl", "SL ratios", table(GROUP_HEAD, group_rows(d.get("sl") or [])), alt=True)
    section("sides", "Directions", table(GROUP_HEAD, group_rows(d.get("sides") or [])))
    section("coverage", "Every pack processes", "<p>Signals in the simulated window, symbols that signalled and shadow orders closed by the pack's Sets. "
            "A pack flagged red never signalled or never closed an order here.</p>"
            + table(("pack", "signals", "symbols", "shadow closes", "state"), cov_rows), alt=True)
    section("hours", "Every hour", table(("hour UTC", "valid %", "executable %", "post-Base PF", "orders", "net %", "exec PF", "wins"), hour_rows))
    section("trades", f"Every executed order ({len(trades)})", table(("entry UTC", "symbol", "pack", "type", "side", "TP range", "step", "SL / trail", "exit", "net %"), trade_rows), alt=True)
    parts.append("""<script>{new MutationObserver(()=>{for(const c of document.querySelectorAll('.stack td:not([data-l])')){let i=0,p=c;while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}}).observe(document,{childList:true,subtree:true});
for(const c of document.querySelectorAll('.stack td')){let i=0,p=c;while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}}</script>""")
    with open(a.out, "w") as f:
        f.write("\n".join(parts))
    print(a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
