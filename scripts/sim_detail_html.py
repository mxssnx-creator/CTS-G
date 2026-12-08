#!/usr/bin/env python3
"""Detailed HTML report of one trade_sim.py output (--trades --stage-details).

python3 scripts/sim_detail_html.py SIM.out.json REPORT.html [--title TEXT]

Everything is recomputed from the executed positions in the JSON (`trades`,
net after cost, once) with plain sums; the gate / stage figures are copied from
the simulator's own rows (`all`, `tpranges_all`, `types`, `indications`).
PF is gains over losses of the executed nets. The pool and Base figures are
labelled as such: the pool PF is normally under 1, the executed PF decides.
"""
from __future__ import annotations

import argparse
import html
import json
import re
from datetime import datetime, timezone


def pf_of(gain, loss):
    if loss > 0:
        return gain / loss
    return float("inf") if gain > 0 else None


def agg(rows):
    gain = sum(r["net_pct"] for r in rows if r["net_pct"] > 0)
    loss = -sum(r["net_pct"] for r in rows if r["net_pct"] < 0)
    wg = sum(r.get("weighted_net_pct", r["net_pct"]) for r in rows if r.get("weighted_net_pct", r["net_pct"]) > 0)
    wl = -sum(r.get("weighted_net_pct", r["net_pct"]) for r in rows if r.get("weighted_net_pct", r["net_pct"]) < 0)
    n = len(rows)
    wins = sum(1 for r in rows if r["net_pct"] > 0)
    return {"n": n, "wins": wins, "win": 100.0 * wins / n if n else None, "net": gain - loss,
            "pf": pf_of(gain, loss), "wpf": pf_of(wg, wl), "wnet": wg - wl,
            "avg": (gain - loss) / n if n else None}


def group(rows, key):
    out = {}
    for r in rows:
        out.setdefault(key(r), []).append(r)
    return {k: agg(v) for k, v in out.items()}


def num(v, nd=2):
    if v is None:
        return "-"
    if v == float("inf"):
        return "inf"
    return f"{v:.{nd}f}"


def cls(v, one=False):
    if v is None:
        return ""
    if one:
        return "pos" if v >= 1.0 else "neg"
    return "pos" if v > 0 else "neg" if v < 0 else ""


def table(headers, rows, note=""):
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = []
    for r in rows:
        tds = []
        for c in r:
            if isinstance(c, tuple):
                text, k = c
                tds.append(f'<td class="{k}">{html.escape(str(text))}</td>')
            else:
                tds.append(f"<td>{html.escape(str(c))}</td>")
        body.append("<tr>" + "".join(tds) + "</tr>")
    n = f'<p class="note">{html.escape(note)}</p>' if note else ""
    return f'{n}<div class="wrap"><table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def agg_cells(a):
    return [a["n"], num(a["win"], 1) + " %", (num(a["pf"]), cls(a["pf"], True)),
            (num(a["net"]), cls(a["net"])), num(a["avg"], 3), (num(a["wpf"]), cls(a["wpf"], True)),
            (num(a["wnet"]), cls(a["wnet"]))]


AGG_HEAD = ["orders", "win %", "PF", "net %", "avg net %", "wPF", "wNet %"]


def grouped_table(title, label, groups, order=None, limit=None, note=""):
    items = sorted(groups.items(), key=order or (lambda kv: -kv[1]["n"]))
    if limit:
        items = items[:limit]
    rows = [[str(k)] + agg_cells(a) for k, a in items]
    return f"<h3>{html.escape(title)}</h3>" + table([label] + AGG_HEAD, rows, note)


def set_parts(r):
    sid = r["set"]
    m = re.search(r":sl([0-9.]+):st(\d+)", sid)
    step = int(m.group(2)) if m else None
    slr = m.group(1) if m else None
    if r.get("kind") == "trail":
        step = None
        slr = None
    return step, slr


def stage_rows(src):
    rows = []
    for g in src:
        rows.append([g.get("group"), g.get("sets"), num(g.get("valid_pct")) + " %", num(g.get("executable_pct")) + " %",
                     num(g.get("eff_pf")), g.get("eff_orders"), num(g.get("next8_pf")), num(g.get("next50_pf")),
                     (num(g.get("exec_pf")), cls(g.get("exec_pf"), True)), g.get("orders"),
                     (num(g.get("net_pct")), cls(g.get("net_pct"))), num(g.get("win_pct"), 1)])
    return rows


STAGE_HEAD = ["group", "Sets", "valid (Base)", "executable", "Base PF (in-sample)", "Base orders",
              "next 8 PF", "next 50 PF", "executed PF", "executed orders", "net %", "win %"]


def svg_bars(values, width=760, height=140):
    if not values:
        return ""
    lo, hi = min(0, min(values)), max(0, max(values))
    span = (hi - lo) or 1.0
    bw = width / len(values)
    zero = height - (0 - lo) / span * height
    bars = []
    for i, v in enumerate(values):
        y = height - (max(v, 0) - lo) / span * height
        h = abs(v) / span * height
        color = "var(--pos)" if v >= 0 else "var(--neg)"
        bars.append(f'<rect x="{i * bw + 1:.1f}" y="{y if v >= 0 else zero:.1f}" width="{max(bw - 2, 1):.1f}" height="{max(h, 0.5):.1f}" fill="{color}"/>')
    return (f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="net per hour" class="chart">'
            f'<line x1="0" x2="{width}" y1="{zero:.1f}" y2="{zero:.1f}" stroke="var(--muted)" stroke-width="1"/>{"".join(bars)}</svg>')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sim")
    ap.add_argument("out")
    ap.add_argument("--title", default="CTS-G trade simulation")
    a = ap.parse_args()
    o = json.load(open(a.sim))
    tr = o.get("trades") or []
    total = agg(tr)
    t0, t1 = o.get("start_utc"), o.get("end_utc")
    mid = (t0 + t1) / 2 if t0 and t1 else None
    halves = ([("first half", [r for r in tr if r["t_out"] < mid]), ("second half", [r for r in tr if r["t_out"] >= mid])]
              if mid else [])
    sections = []

    def when(t):
        return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M") if t else "-"

    cards = [("executed PF", num(total["pf"]), cls(total["pf"], True)), ("orders", str(total["n"]), ""),
             ("net %", num(total["net"]), cls(total["net"])), ("win %", num(total["win"], 1), ""),
             ("volume-weighted PF", num(total["wpf"]), cls(total["wpf"], True)),
             ("symbols", str(len(o.get("symbols", []))), ""), ("Sets", str(o.get("sets", "")), "")]
    card_html = "".join(f'<div class="card"><div class="k">{k}</div><div class="v {c}">{v}</div></div>' for k, v, c in cards)
    sections.append(f'<div class="cards">{card_html}</div>')
    sections.append(f'<p class="note">Window {html.escape(str(o.get("window")))}: {when(t0)} to {when(t1)} UTC, '
                    f'{o.get("hours")} simulated hours. Exits: {html.escape(json.dumps(o.get("exits", {})))}. '
                    f'Gate: {html.escape(json.dumps(o.get("gate", {})))}.</p>')
    if halves:
        sections.append("<h2>Halves of the window</h2>" + table(["part"] + AGG_HEAD, [[n] + agg_cells(agg(r)) for n, r in halves]))

    sections.append("<h2>Stages (Base, Main, Real, executed)</h2>")
    sections.append('<p class="note">The Base PF is in-sample and normally far above the executed PF; the pool PF before Base is normally under 1. '
                    'The executed PF (positions the simulator opened) decides. "valid" is the share passing Base, "executable" the share passing every gate.</p>')
    if o.get("all"):
        sections.append("<h3>All Sets</h3>" + table(STAGE_HEAD, stage_rows([o["all"]])))
    if o.get("tpranges_all"):
        sections.append("<h3>By type and TP range</h3>" + table(STAGE_HEAD, stage_rows(o["tpranges_all"])))
    ev = o.get("stage_evaluations") or []
    if ev:
        sections.append(f'<p class="note">Stage evaluations exported: {len(ev)} rows (hourly last-N stage figures in the JSON).</p>')
    sections.append("<h2>Strategies and coordinations</h2>")
    sections.append(grouped_table("By strategy (pack)", "pack", group(tr, lambda r: r["pack"]), order=lambda kv: -kv[1]["net"]))
    sections.append(grouped_table("By Set type", "type", group(tr, lambda r: r["kind"]), order=lambda kv: -kv[1]["net"]))
    sections.append(grouped_table("By strategy x type", "pack / type", group(tr, lambda r: f'{r["pack"]} / {r["kind"]}'),
                                  order=lambda kv: -kv[1]["net"]))
    sections.append(grouped_table("By lane and direction", "lane / side",
                                  group(tr, lambda r: f'{r.get("lane")} / {"long" if r.get("side") == 1 else "short"}'),
                                  order=lambda kv: -kv[1]["net"]))
    sections.append(grouped_table("By TP range", "range", group(tr, lambda r: r.get("tp_range")), order=lambda kv: -kv[1]["net"]))
    if o.get("indications"):
        sections.append("<h3>Indication families: gate figures from the simulator</h3>" +
                        table(STAGE_HEAD, stage_rows(sorted(o["indications"], key=lambda g: -(g.get("orders") or 0)))))

    sections.append("<h2>TP and SL steps</h2>")
    by_step = group([r for r in tr if set_parts(r)[0] is not None], lambda r: set_parts(r)[0])
    sections.append(grouped_table("By TP step (step x 0.1 %)", "TP step", by_step, order=lambda kv: kv[0]))
    by_sl = group([r for r in tr if set_parts(r)[1] is not None], lambda r: set_parts(r)[1])
    sections.append(grouped_table("By SL ratio (x TP)", "SL ratio", by_sl, order=lambda kv: float(kv[0])))
    by_pair = group([r for r in tr if set_parts(r)[0] is not None], lambda r: f"st{set_parts(r)[0]:02d} / sl {set_parts(r)[1]}")
    sections.append(grouped_table("By TP step x SL ratio", "step / SL", by_pair, order=lambda kv: kv[0]))
    trails = group([r for r in tr if r.get("kind") == "trail"], lambda r: r.get("trail"))
    if trails:
        sections.append(grouped_table("Trailing pairs (arm : give)", "arm:give", trails, order=lambda kv: -kv[1]["net"]))
    sections.append(grouped_table("By exit reason", "exit", group(tr, lambda r: r.get("reason")), order=lambda kv: -kv[1]["n"]))

    sections.append("<h2>Symbols</h2>")
    sy = group(tr, lambda r: r["symbol"])
    traded = set(sy)
    win = {k: v for k, v in sy.items() if v["net"] > 0}
    lose = {k: v for k, v in sy.items() if v["net"] <= 0}
    sections.append(grouped_table("Winning symbols (net above 0)", "symbol", win, order=lambda kv: -kv[1]["net"]))
    sections.append(grouped_table("Losing symbols (net 0 or below)", "symbol", lose, order=lambda kv: kv[1]["net"]))
    idle = [s for s in o.get("symbols", []) if s not in traded]
    if idle:
        sections.append(f'<p class="note">No executed order: {html.escape(", ".join(idle))}</p>')

    sections.append("<h2>By hour</h2>")
    sh = o.get("settled_hourly") or []
    if sh:
        sections.append(svg_bars([h.get("net_pct", 0.0) for h in sh]))
        rows = [[when(h["t"]), h.get("orders"), h.get("opened"), (num(h.get("net_pct")), cls(h.get("net_pct"))),
                 (num(h.get("exec_pf")), cls(h.get("exec_pf"), True))] for h in sh]
        sections.append(table(["hour (UTC)", "closed", "opened", "net %", "PF"], rows,
                              "Settled by exit bar; opened includes positions still held."))
    cov = o.get("signal_coverage") or []
    if cov:
        sections.append("<h2>Signal coverage</h2>" + table(["pack", "signals", "symbols signalling", "shadow closes"],
                        [[c["pack"], c["signals"], c["symbols_signaling"], c["shadow_closes"]] for c in cov]))
    rt = o.get("runtime") or {}
    sections.append(f'<p class="note">Runtime {html.escape(json.dumps(rt))}. One window of a few hundred orders is inside the noise (about +-0.1 PF); '
                    'a result is judged on the development and the sealed window and on the order count next to every PF.</p>')

    css = """
:root{--bg:#fff;--fg:#1a1d21;--muted:#6b7480;--line:#d9dde3;--card:#f4f6f8;--pos:#127a3b;--neg:#b3261e}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#14171a;--fg:#e6e9ec;--muted:#98a2ae;--line:#2b3138;--card:#1d2227;--pos:#4cc380;--neg:#ff7b72}}
:root[data-theme=dark]{--bg:#14171a;--fg:#e6e9ec;--muted:#98a2ae;--line:#2b3138;--card:#1d2227;--pos:#4cc380;--neg:#ff7b72}
body{margin:0;padding:0 16px 48px;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
main{max-width:1200px;margin:0 auto}h1{font-size:22px;margin:24px 0 4px}h2{font-size:18px;margin:32px 0 8px;border-bottom:1px solid var(--line);padding-bottom:4px}
h3{font-size:15px;margin:20px 0 6px}.note{color:var(--muted);margin:4px 0 8px}
.cards{display:flex;flex-wrap:wrap;gap:10px;margin:12px 0}.card{background:var(--card);border-radius:8px;padding:10px 14px;min-width:110px}
.k{color:var(--muted);font-size:12px}.v{font-size:22px;font-weight:600}
.wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:4px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}th:first-child,td:first-child{text-align:left}
th{color:var(--muted);font-weight:600;position:sticky;top:0;background:var(--bg)}.pos{color:var(--pos)}.neg{color:var(--neg)}
.chart{width:100%;max-width:760px;height:auto;margin:8px 0}
"""
    doc = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<title>{html.escape(a.title)}</title><style>{css}</style></head><body><main><h1>{html.escape(a.title)}</h1>'
           f'{"".join(sections)}</main></body></html>')
    open(a.out, "w").write(doc)
    print(f"wrote {a.out}: {total['n']} orders, PF {num(total['pf'])}, net {num(total['net'])} %")


if __name__ == "__main__":
    main()
