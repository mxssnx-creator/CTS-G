#!/usr/bin/env python3
"""Walk-forward trade simulation of every strategy, reported per 4 hours, as HTML.

  report.py DATA_1M DATA_1H --symbols 80 --days 4 --out report.html

Candle Sets: core_engine.evaluate() every --step-min on the candles known then;
only the Sets it validated take signals until the next one. Two selections are
traded side by side: per-step automatic PF floors, and the fixed range floors.
Hourly volume-shock Sets: the book replayed over a year of hourly candles of the
same coins, reported for the same window.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import time
from dataclasses import replace

import numpy as np

import data
import portfolio as pf_sim
import core_engine as ce
import core_hour as ch
import hour_book as hb

H = 3_600_000
BLOCK = 4 * H


def stamp(ms: int, with_day: bool = True) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%d %b %H:%M" if with_day else "%H:%M")


def measure(rows, weighted: bool = False) -> dict:
    """rows: dicts with exit, net (fraction after cost), mult."""
    if not rows:
        return {"n": 0, "wr": 0.0, "pf": None, "net": 0.0, "avg": 0.0, "green": 0, "hours": 0}
    w = np.array([r["net"] * (r["mult"] if weighted else 1.0) for r in rows])
    hours: dict = {}
    for r, v in zip(rows, w):
        hours[r["exit"] // H] = hours.get(r["exit"] // H, 0.0) + v
    loss = float(-w[w < 0].sum())
    return {"n": len(rows), "wr": float((w > 0).mean() * 100), "pf": float(w[w > 0].sum()) / loss if loss > 0 else None,
            "net": float(w.sum() * 100), "avg": float(w.mean() * 100),
            "green": sum(1 for v in hours.values() if v > 0), "hours": len(hours)}


def hourly_sets(data_dir: str, names, cost: float, t_from: int, t_to: int, raw: dict | None = None):
    """(closed rows inside the window, rows still open at its end, stage report)."""
    bars = data.load(data_dir, 0)
    # the rule's own universe: the most traded coins of the first 30 days
    names = set(sorted(bars, key=lambda s: -float((bars[s].c[:720] * bars[s].v[:720]).sum()))[:100])
    names |= set((raw or {}).get("symbols") or ())
    hist = {s: [[int(b.t[i]) // H, float(b.o[i]), float(b.h[i]), float(b.l[i]), float(b.c[i]), float(b.v[i])]
                for i in range(len(b))] for s, b in bars.items() if s in names}
    cfg = ch.settings(raw or {"enabled": True})
    book = hb.HourBook(cfg, cost=cost)
    _, closed = hb.replay(book, hist, until=(t_to - 1) // H)
    rows = [{"entry": (r["entry_hour"] + 1) * H, "exit": (r["exit_hour"] + 1) * H, "sym": r["symbol"], "net": r["net"],
             "mult": r["volume"], "set": r["set"], "add": r["add"], "reason": r["reason"]} for r in ch.positions(book, closed, cfg, cost)
            if t_from <= (r["exit_hour"] + 1) * H < t_to]
    held: dict = {}
    for sym, orders in book._open.items():
        for i, o in orders.items():
            if o.volume:
                s = book.sets[i]
                held.setdefault((sym, s.side, s.stop, s.step, o.entry_hour), [o.entry, 0])[1] += o.volume
    open_rows = [{"sym": k[0], "net": k[1] * (book.bars[k[0]][3][-1] / v[0] - 1) - cost,
                  "mult": min(v[1], int(cfg.get("volumeMax", 1))), "entry": (k[4] + 1) * H}
                 for k, v in held.items() if v[1] >= int(cfg.get("minVolume", 1))]
    return rows, open_rows, book.report(), len(hist)


# ------------------------------------------------------------------------ html

CSS = """
.viz{--bg:#fff;--card:#f7f7f6;--line:#e4e4e2;--ink:#191919;--ink2:#666;--s1:#257de0;--s2:#f47230;--s3:#00b894;--good:#008a17;--bad:#c62f30;color-scheme:light}
@media (prefers-color-scheme:dark){.viz{--bg:#191919;--card:#222;--line:#353535;--ink:#efefef;--ink2:#9c9c9c;--s1:#338ced;--s2:#e76624;--s3:#00a888;--good:#2bbf45;--bad:#eb6263;color-scheme:dark}}
body{margin:0}.viz{background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,sans-serif;padding:24px;max-width:1100px;margin:auto}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:32px 0 8px}p{color:var(--ink2);margin:4px 0 10px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px;margin-top:16px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 14px}.tile b{font-size:26px;display:block}
.key{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:13px}
th,td{padding:4px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}th{color:var(--ink2);font-weight:500}
th:first-child,td:first-child{text-align:left}.g{color:var(--good)}.b{color:var(--bad)}
svg text{fill:var(--ink2);font-size:11px}details summary{cursor:pointer;margin:8px 0}
"""


def num(v, digits=2, signed=False):
    if v is None:
        return "—"
    return f"{v:+.{digits}f}" if signed else f"{v:.{digits}f}"


def tone(v, pivot=0.0):
    return "" if v is None or v == pivot else ("g" if v > pivot else "b")


def table(head, rows):
    out = ['<div class="scroll"><table><thead><tr>' + "".join(f"<th>{html.escape(str(h))}</th>" for h in head) + "</tr></thead><tbody>"]
    for row in rows:
        out.append("<tr>" + "".join(f'<td class="{c}">{v}</td>' if isinstance(cell, tuple) else f"<td>{cell}</td>"
                                    for cell in row for v, c in [cell if isinstance(cell, tuple) else (cell, "")]) + "</tr>")
    return "".join(out) + "</tbody></table></div>"


def cells(m: dict):
    return [m["n"], num(m["wr"], 1) if m["n"] else "—", (num(m["pf"]), tone(m["pf"], 1.0)),
            (num(m["net"], 2, True), tone(m["net"])), (num(m["avg"], 3, True), tone(m["avg"])), f'{m["green"]}/{m["hours"]}']


HEAD = ["Trades", "Win %", "PF", "Net %", "Per trade %", "Positive hours"]


def line_chart(series, starts, t_to):
    """Cumulative net % of each strategy, one point per hour, one axis."""
    W, Ht, L, R, T, B = 1060, 280, 64, 12, 10, 26
    t0 = starts[0]
    hours = int((t_to - t0) // H) + 1
    curves = []
    for name, color, rows in series:
        acc = np.zeros(hours)
        for r in rows:
            i = int((r["exit"] - t0) // H)
            if 0 <= i < hours:
                acc[i] += r["net"] * 100
        curves.append((name, color, np.cumsum(acc)))
    lo = min(0.0, min(c.min() for _, _, c in curves))
    hi = max(0.0, max(c.max() for _, _, c in curves))
    span = (hi - lo) or 1.0
    x = lambda i: L + (W - L - R) * i / max(1, hours - 1)
    y = lambda v: T + (Ht - T - B) * (hi - v) / span
    out = [f'<svg viewBox="0 0 {W} {Ht}" width="100%" role="img" aria-label="Cumulative net percent by hour">']
    for v in np.linspace(lo, hi, 5):
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="var(--line)"/><text x="{L - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:,.0f}%</text>')
    out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="var(--ink2)"/>')
    for i in range(0, hours, 24 * max(1, hours // 24 // 8)):
        out.append(f'<text x="{x(i):.1f}" y="{Ht - 8}">{stamp(t0 + i * H)}</text>')
    for name, color, c in curves:
        pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(c))
        out.append(f'<polyline points="{pts}" fill="none" stroke="var({color})" stroke-width="2"><title>{html.escape(name)}: {c[-1]:+.1f}%</title></polyline>')
        for i, v in enumerate(c):
            out.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="5" fill="transparent"><title>{html.escape(name)} · {stamp(t0 + i * H)} · {v:+.1f}%</title></circle>')
    return "".join(out) + "</svg>"


def build(a, cfg, evals, auto_rows, fixed_rows, variants, hour, start, end):
    hour_rows, hour_open, hour_rep, hour_coins = hour
    starts = list(range(start, end, BLOCK))
    strategies = [("Candle Sets · auto floors per step", "--s1", auto_rows),
                  ("Candle Sets · fixed range floors", "--s2", fixed_rows),
                  ("Hourly volume-shock Sets", "--s3", hour_rows)]
    inside = [(n, c, [r for r in rows if start <= r["exit"] < end]) for n, c, rows in strategies]
    doc = [f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Trade simulation</title><style>{CSS}</style><div class="viz">',
           "<h1>Walk-forward trade simulation</h1>",
           f"<p>{stamp(start)} – {stamp(end)} UTC · {a.symbols} coins (candle Sets), {hour_coins} coins (hourly Sets) · cost {cfg.cost * 100:.2f}% per trade, no funding · "
           f"re-selected every {a.step_min} min from the previous {cfg.history_min / 1440:.0f} days only · TP steps from {cfg.min_step}, trailing from step {cfg.trail_min_step}.</p>",
           "<p>Net % is the sum of per-trade results at equal size, not an account return. A replay is not a fill record: live slippage and funding are not in it.</p>",
           '<div class="tiles">']
    for name, color, rows in inside:
        m = measure(rows)
        doc.append(f'<div class="tile"><span class="key" style="background:var({color})"></span>{name}<b class="{tone(m["pf"], 1.0)}">PF {num(m["pf"])}</b>'
                   f'{m["n"]} closes · net {num(m["net"], 1, True)}% · {m["green"]}/{m["hours"]} hours positive</div>')
    doc.append("</div><h2>Cumulative net %</h2>")
    doc.append("<p>" + " &nbsp; ".join(f'<span class="key" style="background:var({c})"></span>{n}' for n, c, _ in inside) + "</p>")
    doc.append(line_chart(inside, starts, end))

    doc.append("<h2>Every day</h2>")
    days = list(range(start // (24 * H) * 24 * H, end, 24 * H))
    for name, color, rows in inside:
        body = [[stamp(t)[:6]] + cells(measure([r for r in rows if t <= r["exit"] < t + 24 * H])) for t in days]
        doc.append(f'<p><span class="key" style="background:var({color})"></span>{name}</p>' + table(["Day"] + HEAD, body))

    doc.append("<h2>Every indication and config · disable candidates</h2><p>Candle Sets on auto floors. “off” marks a group whose PF is below 1 with at least 100 trades.</p>")
    for title, key in (("Indication", lambda r: r["ind"]), ("Indication and lane", lambda r: f'{r["ind"]} · {r["lane"]}m'),
                       ("Exit: TP step · SL ratio · trailing", lambda r: " · ".join(r["set"].split("|")[1].split(":")[:3]))):
        groups: dict = {}
        for r in inside[0][2]:
            groups.setdefault(key(r), []).append(r)
        ranked = sorted(groups.items(), key=lambda kv: -measure(kv[1])["net"])
        body = []
        for k, v in ranked:
            m = measure(v)
            body.append([k] + cells(m) + [("off", "b") if m["n"] >= 100 and (m["pf"] or 99) < 1 else ("keep" if m["n"] >= 100 else "too few", "")])
        doc.append(f"<details><summary>{title} ({len(body)})</summary>" + table([title] + HEAD + ["Verdict"], body) + "</details>")
    groups = {}
    for r in inside[2][2]:
        groups.setdefault(":".join(r["set"].split(":")[:1]), []).append(r)
    doc.append("<details><summary>Hourly Sets by rule</summary>" + table(["Rule"] + HEAD, [[k] + cells(measure(v)) for k, v in sorted(groups.items(), key=lambda kv: -measure(kv[1])["net"])]) + "</details>")

    doc.append("<h2>Every 4 hours</h2><details><summary>Show every 4-hour block</summary>")
    for name, color, rows in inside:
        body = [[stamp(t) + "–" + stamp(min(t + BLOCK, end), False)] + cells(measure([r for r in rows if t <= r["exit"] < t + BLOCK])) for t in starts]
        body.append(["<b>All</b>"] + cells(measure(rows)))
        doc.append(f'<p><span class="key" style="background:var({color})"></span>{name}</p>' + table(["4 hours"] + HEAD, body))

    doc.append("</details>")

    doc.append("<h2>Every hour · candle Sets with auto floors</h2><details><summary>Show each hour</summary>")
    doc.append(table(["Hour"] + HEAD[:5], [[stamp(t)] + cells(measure([r for r in inside[0][2] if t <= r["exit"] < t + H]))[:5] for t in range(start, end, H)]))
    doc.append("</details>")

    doc.append("<h2>Automatic PF floor per TP step</h2><p>Each cell is the floor the step chose for that 4-hour block's first selection, from the 24 h before it. "
               "Each step also picks N, the number of newest closes a Set's PF is read from. “off” means no pair made that step profitable forward, so it did not trade.</p>")
    steps = [s for s in cfg.steps if s >= cfg.min_step]
    times = sorted(evals)
    body = []
    for s in steps:
        row = [f"step {s} · TP {cfg.cost * (1 + s) * 100:.2f}%"]
        for t in starts:
            at = next((x for x in times if x >= t), None)
            got = evals[at].auto.get(s) if at is not None else None
            row.append("—" if not got else (f'{got["floor"]:g} · N{got["samples"]}', "g") if got["on"] else ("off", ""))
        on = sum(1 for t in times if evals[t].auto.get(s, {}).get("on"))
        row.append(f"{on}/{len(times)}")
        body.append(row)
    doc.append(table(["TP step"] + [stamp(t) for t in starts] + ["On"], body))

    def breakdown(title, key, rows, labels=None):
        groups: dict = {}
        for r in rows:
            groups.setdefault(r[key], []).append(r)
        order = sorted(groups, key=lambda k: -measure(groups[k])["net"])
        doc.append(f"<h2>{title}</h2>" + table([title.split()[-1]] + HEAD, [[labels(k) if labels else str(k)] + cells(measure(groups[k])) for k in order]))

    doc.append("<h2>What each mechanism changes</h2><p>The same window and decisions, one thing different per row.</p>")
    doc.append(table(["Variant"] + HEAD, [[n] + cells(measure([r for r in rows if start <= r["exit"] < end])) for n, rows in variants]))

    for label, idx in (("auto floors", 0), ("fixed floors", 1)):
        rows = inside[idx][2]
        doc.append(f"<h2>Breakdown · candle Sets, {label}</h2><details{' open' if idx == 1 else ''}><summary>By TP step, lane, range, indication</summary>")
        breakdown("By TP step", "step", rows)
        breakdown("By lane", "lane", rows, lambda k: f"{k}m")
        breakdown("By range", "range", rows)
        breakdown("By indication", "ind", rows)
        breakdown("By direction rule", "mode", rows)
        breakdown("By side", "side", rows, lambda k: "long" if k > 0 else "short")
        breakdown("By pause", "pause", rows)
        breakdown("By max hold", "hold", rows, lambda k: f"{k} min")
        doc.append("</details>")

    doc.append("<h2>Stages at selection (average per evaluation)</h2><p>PF of the Sets on the history they were judged on. It is not a forward result.</p>")
    body = []
    for name, *_ in cfg.ranges:
        row = [name]
        for k in ("base", "main", "real", "exec"):
            n = np.mean([r.stages[name][k]["sets"] for r in evals.values()])
            p = [r.stages[name][k]["pf"] for r in evals.values() if r.stages[name][k]["sets"]]
            row.append(f"{n:.0f} / {np.mean(p):.2f}" if p else "0 / —")
        body.append(row)
    doc.append(table(["Range", "Base · Sets/PF", "Main", "Real", "Exec"], body))

    doc.append("<h2>What each stage earned afterwards</h2><p>Sets staged on the history up to 24 hours before each selection, "
               "then measured on the 24 hours that followed. This is the forward test of the stage gates themselves.</p>")
    body = []
    for stage in ("all", "base", "main", "real", "exec"):
        got = np.sum([r.forward.get(stage, [0, 0, 0, 0]) for r in evals.values()], axis=0)
        body.append([{"all": "Every Set"}.get(stage, stage.title()), f"{got[0] / max(1, len(evals)):.0f}", f"{got[1] / max(1, len(evals)):.0f}",
                     (num(got[2] / got[3] if got[3] else None), tone(got[2] / got[3] if got[3] else None, 1.0))])
    doc.append(table(["Stage", "Sets per selection", "Closes in the next 24 h", "PF"], body))

    doc.append("<h2>Block volume</h2><p>Same trades with Block Overall volume applied.</p>")
    doc.append(table(["Strategy"] + HEAD, [[n] + cells(measure(rows, weighted=True)) for n, _, rows in inside[:2]]))

    doc.append("<h2>Hourly Sets</h2><p>Positions held for days. Closed results above; below, what was still open at the end, marked at the last close.</p>")
    om = measure([{**r, "exit": end - 1} for r in hour_open], weighted=True)
    doc.append(table(["", "Positions", "Win %", "PF", "Net %", "Per trade %"], [["Open at the end"] + cells(om)[:5]]))
    doc.append(table(["Stage (past year)", "Sets", "Orders", "PF"], [[s["stage"], s["sets"], s["orders"], num(s["pf"])] for s in hour_rep["stages"]]))

    def split(title, rows, key, label):
        groups: dict = {}
        for r in rows:
            groups.setdefault(key(r), []).append(r)
        ranked = sorted(groups.items(), key=lambda kv: -measure(kv[1])["net"])
        doc.append(f"<details open><summary>{title} ({len(ranked)})</summary>" + table([label] + HEAD, [[k] + cells(measure(v)) for k, v in ranked]) + "</details>")

    split("Hourly · positions and Block adds", hour_rows, lambda r: "Block add" if r["add"] else "position", "Kind")
    split("Hourly · by signal", hour_rows, lambda r: r["set"].split(":")[0], "Signal")
    split("Hourly · by exit", hour_rows, lambda r: r["reason"], "Exit")
    split("Hourly · per coin, closed", hour_rows, lambda r: r["sym"], "Coin")
    split("Hourly · per coin, still open", [{**r, "exit": end - 1} for r in hour_open], lambda r: r["sym"], "Coin")
    split("Candle Sets (auto floors) · per coin", inside[0][2], lambda r: r["sym"], "Coin")
    split("Candle Sets (auto floors) · coin and side", inside[0][2], lambda r: f'{r["sym"]} {"long" if r["side"] > 0 else "short"}', "Coin, side")
    doc.append("</div>")
    return "".join(doc)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data_1m")
    ap.add_argument("data_1h")
    ap.add_argument("--symbols", type=int, default=80)
    ap.add_argument("--days", type=float, default=4)
    ap.add_argument("--step-min", type=int, default=60)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--set", action="append", help="overlay key=json")
    ap.add_argument("--overlay", help="a desk's overlay file: its Sets, floors, Block, Axis and hourly rule")
    ap.add_argument("--end-days-ago", type=float, default=0, help="end the window this long before the data ends")
    ap.add_argument("--cache")
    ap.add_argument("--out", default="report.html")
    a = ap.parse_args()
    pf_sim._BARS.update(data.load(a.data_1m, a.symbols))
    ov = json.load(open(a.overlay)) if a.overlay else {}
    ov.update(pf_sim.parse_overrides(a.set))
    cfg = replace(ce.CoreConfig.from_overlay(ov), stage_forward=True)
    end = max(int(b.t[-1]) for b in pf_sim._BARS.values()) + 60_000 - int(a.end_days_ago * 24) * H
    end = end // BLOCK * BLOCK if a.end_days_ago else end
    start = end // BLOCK * BLOCK - int(a.days * 24) * H
    step = a.step_min * 60_000
    t0 = time.time()
    evals = pf_sim.evaluations(cfg, list(range(start, end, step)), a.jobs, a.cache)
    print(f"{len(evals)} evaluations in {time.time() - t0:.0f}s", flush=True)
    auto_rows = pf_sim.run(cfg, evals, step)
    fixed_rows = pf_sim.run(cfg, {t: replace(r, valid=r.fixed) for t, r in evals.items()}, step)
    plain = {t: replace(r, valid=[replace(s, pause_lost=0, pause_won=0) for s in r.valid]) for t, r in evals.items()}
    slow = {t: r for t, r in evals.items() if t % (4 * step) == 0}
    no_axis = pf_sim.run(replace(cfg, axis_enabled=False), evals, step)
    variants = [("Auto floors + pauses, re-selected every step", auto_rows),
                ("Same without Axis", no_axis),
                ("Same without pauses", pf_sim.run(cfg, plain, step)),
                ("Auto floors + pauses, re-selected 4x less often", pf_sim.run(cfg, slow, 4 * step)),
                ("Fixed range floors + pauses", fixed_rows),
                ("Auto floors with 16 Exec End / Pause / Next lanes", pf_sim.run(replace(cfg, exec_end=tuple((w, p, n) for w in (3, 5, 10, 20) for p in (0, 2) for n in (1, 3))), evals, step))]
    hour = hourly_sets(a.data_1h, set(pf_sim._BARS), cfg.cost, start, end, ov.get("hourSets"))
    with open(a.out, "w") as f:
        f.write(build(a, cfg, evals, auto_rows, fixed_rows, variants, hour, start, end))
    for name, rows in variants:
        m = measure([r for r in rows if start <= r["exit"] < end])
        print(f"{name:<52} n={m['n']} pf={m['pf']} net={m['net']:.1f} green={m['green']}/{m['hours']}")
    with open(os.path.splitext(a.out)[0] + ".json", "w") as f:
        json.dump({"auto": auto_rows, "fixed": fixed_rows, "hourly": hour[0]}, f)
    for name, rows in (("auto", auto_rows), ("fixed", fixed_rows), ("hourly", hour[0])):
        print(name, {k: (round(v, 3) if isinstance(v, float) else v) for k, v in measure(rows).items()})
    print(f"report: {a.out}  total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
