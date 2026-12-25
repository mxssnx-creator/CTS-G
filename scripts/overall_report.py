#!/usr/bin/env python3
"""One page over every book of an overall trade sim: results every four hours, per book, stage, group, signal, TP step, direction, stop and symbol, and the executed orders.

--hour FILE   the closed orders of one candle book (hour_book.replay): JSON {"tf", "sets": [[id, pack, group, side, stop, step, volume, ...]], "rows": [[set, symbol, entry
              minute, exit minute, net, stages, reason, add, volumes]]}; a row with volumes > 0 was traded, that many times
--trades FILE trade_sim.py JSON (the 1-minute Set grid), with its stage table when it was sampled
--hours N     the detailed window (newest N hours); the candle books also get every day they hold

usage: overall_report.py --hour h60.json --hour h5.json [--trades t.json] --hours 72 --out report.html"""
from __future__ import annotations

import argparse
import collections
import json
import time

from trade_sim_report import CSS, E, JS, bar_chart, fnum, fpf, line_chart, pf, pf_cls, table

GROUPS = ("Volume shock", "Indikationen", "Signals", "Docht-Abweisung / Umkehr", "TP-Steps")
B4 = 240


def book_orders(raw):
    """(book, exit minute, entry minute, net %, volumes, group, signal, step, side, stop, symbol, reason) per traded order, its Block add as an order of its own."""
    tf, sets, out, papers = raw["tf"], raw["sets"], [], []
    configs = collections.defaultdict(lambda: [0, 0.0, 0.0, 0, 0.0, 0.0])      # (indication or step, direction) -> paper orders, gains, losses, then the traded ones
    name = "Stunde" if tf == 60 else f"{tf} Minuten"
    for i, symbol, entry, close, net, stage, reason, add, volume in raw["rows"]:
        sid, pack, group, side, stop, step = sets[i][:6]
        row = (name, close + tf, entry + tf, net * 100, max(1, volume), GROUPS[group], pack.split("-", 1)[1], step, "Long" if side > 0 else "Short", f"{stop:g} %", symbol, reason)
        papers.append((close + tf, net * 100, stage, volume))
        c = configs[(f"TP-Step {step:02d}" if step else pack.split("-", 1)[1], row[8])]
        c[0] += 1
        c[1 if net > 0 else 2] += abs(net) * 100
        c[3] += volume
        c[4 if net > 0 else 5] += abs(net) * 100 * volume
        if volume:
            out.append(row)
            if add is not None:
                out.append((*row[:3], add * 100, volume, "Block-Nachkauf", *row[6:]))
    return name, out, papers, configs


def sim_orders(raw):
    out = []
    for t in raw.get("trades") or []:
        kind = {"trail": "Trailing", "exit": "Exit"}.get(t["kind"], "TP-Step")
        out.append(("Set-Raster 1m", int(t["t_out"] // 60), int(t["t_in"] // 60), t["net_pct"], 1, kind, t["pack"], t.get("step") or 0, "Long" if t["side"] > 0 else "Short",
                    t.get("trail") or f"SL {t.get('sl_ratio')}", t["symbol"], t["reason"]))
    return out


def fig(rows):
    gp, gl = sum(r[3] * r[4] for r in rows if r[3] > 0), -sum(r[3] * r[4] for r in rows if r[3] < 0)
    n = sum(r[4] for r in rows)
    hours = collections.Counter()
    for r in rows:
        hours[(r[1] - 1) // 60] += r[3] * r[4]
    s = top = dd = 0.0
    for h in sorted(hours):
        s += hours[h]
        top = max(top, s)
        dd = max(dd, top - s)
    return {"pf": pf(gp, gl), "orders": n, "signals": len(rows), "net": gp - gl, "win": 100 * sum(r[4] for r in rows if r[3] > 0) / n if n else None,
            "hours": len(hours), "plus": sum(v > 0 for v in hours.values()), "dd": dd}


def cells(f):
    return [f["orders"], (fpf(f["pf"]), pf_cls(f["pf"])), (fnum(f["net"], 1), "good" if f["net"] > 0 else "bad" if f["net"] < 0 else ""), fnum(f["win"], 0), f"{f['plus']}/{f['hours']}", fnum(f["dd"], 1)]


HEAD = ["Orders", "PF", "Netto %", "Treffer %", "Stunden im Plus", "Max. Drawdown %"]


def stamp(minute):
    return time.strftime("%d.%m. %H:%M", time.gmtime(minute * 60))


def by(rows, key, title, least=1):
    g = collections.defaultdict(list)
    for r in rows:
        g[key(r)].append(r)
    body = [[" · ".join(map(str, k)) if isinstance(k, tuple) else str(k), *cells(fig(v))] for k, v in sorted(g.items(), key=lambda kv: (kv[0] if isinstance(kv[0], (int, tuple)) else 0, str(kv[0]))) if len(v) >= least]
    return f"<h3>{E(title)}</h3>" + table(["", *HEAD], body)


def blocks(rows, start, end, size, papers=()):
    out = []
    for a in range(start, end, size):
        part = [r for r in rows if a < r[1] <= a + size]
        base = [p for p in papers if a < p[0] <= a + size]
        out.append((a, part, base))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hour", action="append", default=[])
    ap.add_argument("--trades")
    ap.add_argument("--hours", type=int, default=72)
    ap.add_argument("--title", default="Gesamt-Sim")
    ap.add_argument("--note", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    books, papers, configs, everything = {}, {}, {}, []
    for path in a.hour:
        name, rows, paper, config = book_orders(json.load(open(path)))
        books[name], papers[name], configs[name] = rows, paper, config
        everything += rows
    grid = json.load(open(a.trades)) if a.trades else None
    end = int(grid["end_utc"] // 60) if grid else max(p[0] for v in papers.values() for p in v)
    if grid:
        books["Set-Raster 1m"] = sim_orders(grid)
        everything += books["Set-Raster 1m"]
    start = end - a.hours * 60
    inside = lambda rows: [r for r in rows if start < r[1] <= end]
    now = inside(everything)
    f = fig(now)
    parts = [f"<!doctype html><html lang=de><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{E(a.title)}</title><style>{CSS}</style><body>"
             f"<h1>{E(a.title)}</h1><p class=muted>{stamp(start)} bis {stamp(end)} UTC. PF = Gewinne / Verluste nach Kosten, jede Order gleich groß; Netto in Prozent einer Ordergröße, aufsummiert.</p>"]
    if a.note:
        parts.append(f"<p>{E(a.note)}</p>")
    parts.append("<div class=kpis>" + "".join(f'<div class=kpi><div class="v {c}">{E(v)}</div><div class=l>{E(l)}</div></div>' for l, v, c in (
        ("PF aller ausgeführten Orders", fpf(f["pf"]), pf_cls(f["pf"])), ("Ausgeführte Orders", f"{f['orders']:,}", ""), ("Netto %", fnum(f["net"], 1), "good" if f["net"] > 0 else "bad"),
        ("Stunden im Plus", f"{f['plus']} von {f['hours']}", ""), ("Max. Drawdown %", fnum(f["dd"], 1), ""))) + "</div>")
    coins = collections.defaultdict(list)
    for r in now:
        coins[r[10]].append(r)
    if coins:
        best = max(coins, key=lambda k: fig(coins[k])["net"])
        g = fig([r for r in now if r[10] != best])
        parts.append(f"<p>Ohne den besten Coin ({E(best)}, Netto {fnum(fig(coins[best])['net'], 1)} %): PF <b>{fpf(g['pf'])}</b>, {g['orders']:,} Orders, Netto {fnum(g['net'], 1)} %.</p>")
    parts.append("<h2>Bücher</h2>" + table(["Buch", *HEAD], [[k, *cells(fig(inside(v)))] for k, v in books.items()]))
    rows4 = blocks(now, start, end, B4)
    s, line = 0.0, []
    for r in sorted(now, key=lambda r: r[1]):
        s += r[3] * r[4]
        line.append((r[1] * 60, s))
    parts.append("<h2>Ergebnisse alle 4 Stunden</h2>" + bar_chart([(stamp(x)[7:], sum(r[3] * r[4] for r in part)) for x, part, _ in rows4], title="Netto % je 4 Stunden")
                 + "<h3>Netto, aufsummiert</h3>" + line_chart([("alle Bücher, Netto %", "var(--c1)", line)], title="Netto aufsummiert"))
    names = list(books)
    body, total = [], 0.0
    for x, part, _ in rows4:
        g = fig(part)
        total += g["net"]
        row = [f"{stamp(x)} – {stamp(x + B4)[7:]}", *cells(g)[:5], (fnum(total, 1), "good" if total > 0 else "bad")]
        for k in names:
            z = fig([r for r in part if r[0] == k])
            row += [z["orders"], (fpf(z["pf"]), pf_cls(z["pf"]))]
        body.append(row)
    parts.append(table(["4 Stunden (UTC)", *HEAD[:5], "Netto aufsummiert", *(x for k in names for x in (f"{k}: Orders", "PF"))], body, sort=False))
    for k in papers:
        body = []
        for x, _, base in blocks([], start, end, B4, papers[k]):
            row = [stamp(x)]
            for level in (0, 1, 2, "exec"):
                part = [(p[1], max(1, p[3]) if level == "exec" else 1) for p in base if (p[3] > 0 if level == "exec" else p[2] >= level)]
                v = pf(sum(n * w for n, w in part if n > 0), -sum(n * w for n, w in part if n < 0))
                row += [sum(w for _, w in part), (fpf(v), pf_cls(v))]
            body.append(row)
        parts.append(f"<details><summary>{E(k)}: Stufen alle 4 Stunden (Base, Main, Real auf Papier, Exec ausgeführt)</summary>"
                     + table(["ab", "Base", "PF", "Main", "PF", "Real", "PF", "Exec", "PF"], body, sort=False) + "</details>")
    if grid and grid.get("stage_evaluations"):
        ev = [e for e in grid["stage_evaluations"] if e["dimension"] == "all"]
        body = []
        for t in sorted({e["t"] for e in ev}):
            row = [stamp(int(t // 60))]
            for stage in ("base", "main", "real", "exec"):
                e = next((e for e in ev if e["t"] == t and e["stage"] == stage), None)
                post = (e or {}).get("post_paper") or {}
                row += [int(e["sets_passed"]) if e else 0, post.get("orders", 0), (fpf(post.get("pf")), pf_cls(post.get("pf")))]
            body.append(row)
        parts.append("<h3>Set-Raster 1m: Stufen alle 4 Stunden</h3><p class=muted>Sets, die eine Lane der Stufe bestehen, und die Orders in ihren bestandenen Fenstern (Auswahl-PF, nicht ausgeführt).</p>"
                     + table(["Zeit", *(x for s in ("Base", "Main", "Real", "Exec") for x in (f"{s}: Sets", "Orders", "PF danach"))], body, sort=False))
    parts.append("<h2>Aufschlüsselung</h2>")
    parts += [by(now, lambda r: (r[0], r[5]), "Buch und Gruppe"), by(now, lambda r: (r[0], r[8]), "Buch und Richtung"), by([r for r in now if r[7]], lambda r: (r[0], r[7]), "TP-Step"),
              by(now, lambda r: (r[0], r[6]), "Signal"), by(now, lambda r: (r[0], r[9]), "Stop"), by(now, lambda r: (r[0], r[11]), "Schließgrund"), by(now, lambda r: r[10], "Symbol")]
    for k, found in configs.items():
        body = [[f"{name} · {side}", n, (fpf(pf(up, down)), pf_cls(pf(up, down))), done, (fpf(pf(gain, loss)), pf_cls(pf(gain, loss))), fnum(gain - loss, 1)]
                for (name, side), (n, up, down, done, gain, loss) in sorted(found.items())]
        parts.append(f"<details><summary>{E(k)}: jede Config und Richtung, Papier gegen ausgeführt ({len(body)})</summary><p class=muted>Alle Orders der Datei. Papier: jede Order des Signals vor jeder Auswahl. "
                     "Configs ohne ausgeführte Order laufen auf Papier weiter.</p>" + table(["Config", "Papier-Orders", "PF", "Ausgeführt", "PF", "Netto %"], body) + "</details>")
    first = min((r[1] for r in everything), default=start) // 1440 * 1440
    if first < start:
        body = []
        for x, part, _ in blocks([r for r in everything if r[0] != "Set-Raster 1m"], first, end, 1440):
            body.append([stamp(x)[:6], *cells(fig(part)), *((lambda z: (fpf(z["pf"]), pf_cls(z["pf"])))(fig([r for r in part if r[0] == k])) for k in papers)])
        rest = [r for r in everything if r[0] != "Set-Raster 1m"]
        parts.append(f"<h2>Kerzen-Bücher je Tag, {len(body)} Tage</h2>" + table(["Buch", *HEAD], [[k, *cells(fig([r for r in rest if r[0] == k]))] for k in papers] + [["zusammen", *cells(fig(rest))]])
                     + table(["Tag", *HEAD, *(f"PF {k}" for k in papers)], body, sort=False))
    parts.append(f"<h2>Ausgeführte Orders</h2><details><summary>{len(now)} Zeilen</summary>" + table(
        ["Einstieg", "Ausstieg", "Buch", "Symbol", "Richtung", "Gruppe", "Signal", "Step", "Stop", "Grund", "Größe", "Netto %"],
        [[stamp(r[2]), stamp(r[1]), r[0], r[10], r[8], r[5], r[6], r[7] or "", r[9], r[11], r[4], (fnum(r[3], 2), "good" if r[3] > 0 else "bad")] for r in sorted(now, key=lambda r: r[1])]) + "</details>")
    with open(a.out, "w") as fh:
        fh.write("".join(parts) + f"<script>{JS}</script></body></html>")
    print(json.dumps({"orders": f["orders"], "pf": f["pf"], "net": f["net"], "hours": [f["plus"], f["hours"]], "books": {k: fig(inside(v)) for k, v in books.items()}}, default=str))


if __name__ == "__main__":
    main()
