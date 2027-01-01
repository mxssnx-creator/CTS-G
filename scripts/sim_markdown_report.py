#!/usr/bin/env python3
"""Markdown report of one ``trade_sim.py`` run (JSON from ``--out``, optional log with ``--trades``).

Sections: summary, hourly, stages, strategy types and directions, TP, SL, trailing, additional strategies (indication / Signals packs).
Every PF is printed with the order count behind it; groups are re-aggregated from gains and losses (never averaged PFs).
Usage: sim_markdown_report.py RESULT.json [--log RUN.log] [--out REPORT.md] [--top 25]
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import re
from typing import Any, Dict, Iterable, List, Optional

TRADE = re.compile(r"^\d\d-\d\d \d\d:\d\d\s+\S+-USDT\s+(\S+)\s+(\S+)\s+(\S+)\s+([+-]?\d+(?:\.\d+)?)\s*$")


def pf(gain: float, loss: float) -> str:
    return "-" if loss <= 0 and gain <= 0 else ("inf" if loss <= 0 else f"{gain / loss:.2f}")


def agg(rows: Iterable[Dict[str, Any]]) -> Dict[str, float]:
    o = g = l = n = w = s = 0.0
    for r in rows:
        k = float(r.get("orders") or 0)
        o += k
        g += float(r.get("exec_gain") or 0)
        l += float(r.get("exec_loss") or 0)
        n += float(r.get("net_pct") or 0)
        w += k * float(r.get("win_pct") or 0) / 100.0
        s += float(r.get("sets") or 0)
    return {"orders": o, "gain": g, "loss": l, "net": n, "wins": w, "sets": s}


def line(name: str, a: Dict[str, float]) -> str:
    o = int(a["orders"])
    return f"| {name} | {int(a['sets'])} | {o} | {pf(a['gain'], a['loss'])} | {a['net']:+.2f} | {100 * a['wins'] / o if o else 0:.0f} % |"


HEAD = "| Gruppe | Sets | Orders | Exec-PF | Netto % | Gewinnquote |\n|---|---:|---:|---:|---:|---:|"


def table(groups: Dict[str, List[Dict[str, Any]]], top: int, key: str = "orders") -> List[str]:
    rows = [(k, agg(v)) for k, v in groups.items()]
    rows = [r for r in rows if r[1]["orders"] > 0]
    rows.sort(key=lambda r: -r[1][key])
    out = [HEAD] + [line(k, a) for k, a in rows[:top]]
    silent = sum(1 for v in groups.values() if agg(v)["orders"] == 0)
    if silent:
        out.append(f"\n_{silent} weitere Gruppen ohne Order._")
    return out


def tstr(t: float) -> str:
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%m-%d %H:%M")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("result")
    ap.add_argument("--log", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--top", type=int, default=25)
    a = ap.parse_args()
    d = json.load(open(a.result))
    top = a.top
    L: List[str] = []
    A = d["all"]
    L += ["# Trade-Sim Bericht", "",
          f"Fenster {d.get('window')} ({tstr(d['start_utc'])} bis {tstr(d['end_utc'])} UTC), {len(d['symbols'])} Symbole, {d['sets']} Sets, "
          f"Vorlauf {d.get('data_coverage', {}).get('prehistory_hours', '?')} h.", "",
          "## Zusammenfassung", "",
          f"- Ausgefuehrt: **Exec-PF {A['exec_pf']} auf {A['orders']} Orders**, Netto {A['net_pct']:+.1f} %, Gewinnquote {A['win_pct']} %, "
          f"volumengewichtet PF {d.get('volume_weighted', {}).get('pf')} (Netto {d.get('volume_weighted', {}).get('net_pct', 0):+.1f} %).",
          f"- Gueltig nach Base {A['valid_pct']} % der Sets, ausfuehrbar (Base/Main/Real/Exec) {A['executable_pct']} %; Effektiv-PF (in-sample) {A['eff_pf']}; "
          f"naechste 8 / 50 Orders nach Validierung {A['next8_pf']} / {A['next50_pf']}.",
          f"- Offen am Ende: {len(d.get('open_at_end', []))} Positionen; Blocks zu 50 Orders mit PF>=1: {A.get('blocks50_pf1')}.",
          f"- Gate: Base {d['gate']['window']}/{d['gate']['short']}, Main {d['gate']['main_n']}, Real {d['gate']['real_n']}, Min-PF {d['gate']['min_pf']}, "
          f"Kosten {d['config']['cost_pct']:.2f} %, Zeit-Exit {d['config']['time_bars']} min.",
          "- Hinweis: Pool-/Effektiv-PF sind in-sample; massgeblich sind Exec-PF und die Zahl der Orders dahinter.", ""]

    # hourly
    L += ["## Stuendlich", "", "Eintritts-Kohorte = Orders nach Einstiegsstunde; abgerechnet = nach Ausstiegsstunde.", "",
          "| Stunde UTC | gueltig % | ausfuehrbar % | Eff-PF | Orders (Einstieg) | Exec-PF | Netto % | abgerechnet Orders | abgerechnet PF |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    settled = {r["t"]: r for r in d.get("settled_hourly", [])}
    for r in d["hourly"]:
        s = settled.get(r["t"], {})
        L.append(f"| {tstr(r['t'])} | {r['valid_pct']} | {r['executable_pct']} | {r['eff_pf']} | {r['orders']} | {r['exec_pf']} | {r['net_pct']:+.1f} | {s.get('orders', '-')} | {s.get('exec_pf', '-')} |")
    L += ["", "### Pro Tag", "", "| Tag | Orders | Exec-PF | Netto % | gueltig % | ausfuehrbar % |", "|---|---:|---:|---:|---:|---:|"]
    for r in d.get("daily", []):
        L.append(f"| {r['day']} | {r['orders']} | {r['exec_pf']} | {r['net_pct']:+.1f} | {r['valid_pct']} | {r['executable_pct']} |")
    L.append("")

    # stages
    se = d.get("stage_evaluations", [])
    by: Dict[Any, List[Dict[str, Any]]] = collections.defaultdict(list)
    for r in se:
        by[(r["dimension"], r["group"], r["stage"])].append(r)

    def stage_row(name: str, dim: str, grp: str) -> str:
        cells = []
        for st in ("base", "main", "real", "exec"):
            rs = by.get((dim, grp, st), [])
            if not rs:
                cells.append("- | -")
                continue
            ev = sum(r["evaluated"] for r in rs)
            ps = sum(r["passed"] for r in rs)
            have = [r for r in rs if r.get("selection_pf") is not None]
            den = sum(r["orders"] for r in have)
            sp = sum(r["selection_pf"] * r["orders"] for r in have) / den if den else None
            cells.append((f"{100 * ps / ev:.2f} % | " + (f"{sp:.2f}" if sp is not None else "-")) if ev else "- | -")
        return f"| {name} | " + " | ".join(cells) + " |"

    L += ["## Stufen (Base -> Main -> Real -> Exec)", "",
          "Anteil der Sets, die die Stufe bestehen (ueber alle 48 Auswertungen summiert) und Auswahl-PF der Stufe (orderngewichtet, in-sample).", "",
          "| Gruppe | Base bestanden | Base PF | Main bestanden | Main PF | Real bestanden | Real PF | Exec bestanden | Exec PF |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
          stage_row("alle", "all", "all")]
    for dim, title in (("type", "Typ"), ("tprange", "TP-Bereich"), ("side", "Richtung"), ("indication", "Pack")):
        groups = sorted({g for (dm, g, _s) in by if dm == dim})
        if dim in ("indication", "tprange", "type"):
            groups = groups[:top + 10]
        for g in groups:
            L.append(stage_row(f"{title}: {g}", dim, g))
    L.append("")
    ev = d.get("evaluations", [])
    if ev:
        L += ["Verlauf der ausfuehrbaren Sets je Auswertung (erste / mittlere / letzte): "
              + ", ".join(f"{tstr(e['t'])}: {e['valid']} gueltig, {e['executable']} ausfuehrbar, Eff-PF {e['eff_pf']}" for e in (ev[0], ev[len(ev) // 2], ev[-1])), ""]

    # types / directions
    L += ["## Strategietypen", ""]
    L += table({r["group"]: [r] for r in d["types"]}, top * 2)
    L += ["", "### Richtung", ""]
    L += table({r["group"]: [r] for r in d["sides"]}, top * 2)
    L.append("")

    # TP
    L += ["## TP", "", "### TP-Bereiche (alle Packs)", ""]
    L += table({r["group"]: [r] for r in d["tpranges_all"]}, 20)
    tp_by_range: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    for r in d["tpranges"]:
        tp_by_range[r["group"].split("/", 1)[1]].append(r)
    L += ["", "### TP-Bereich x Typ", ""] + table({r["group"]: [r] for r in d["tpranges"]}, top)
    L += ["", "### TP-Schritt (1 Schritt = 0.1 %)", ""] + table({r["group"]: [r] for r in d["steps"]}, 40)
    L.append("")

    # SL
    sl_groups: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    for r in d["sl"]:
        sl_groups[r["group"].split("/", 2)[2]].append(r)
    L += ["## SL", "", "### SL-Verhaeltnis (ueber alle Packs und Typen)", ""] + table(dict(sorted(sl_groups.items())), 40)
    L += ["", "### SL-Verhaeltnis je Typ und Pack", ""] + table({r["group"]: [r] for r in d["sl"]}, top)
    trades: List[tuple] = []
    if a.log:
        for ln in open(a.log, errors="replace"):
            m = TRADE.match(ln)
            if m:
                trades.append((m.group(1), m.group(2), m.group(3), float(m.group(4))))
    if trades:
        reasons: Dict[str, List[float]] = collections.defaultdict(list)
        for _sid, _k, rs, net in trades:
            reasons[rs].append(net)
        L += ["", "### Ausstiegsgrund (aus der Orderliste)", "", "| Grund | Orders | Anteil | PF | Netto-Summe % |", "|---|---:|---:|---:|---:|"]
        for rs, v in sorted(reasons.items(), key=lambda kv: -len(kv[1])):
            gsum = sum(x for x in v if x > 0)
            lsum = -sum(x for x in v if x < 0)
            L.append(f"| {rs} | {len(v)} | {100 * len(v) / len(trades):.1f} % | {pf(gsum, lsum)} | {sum(v):+.2f} |")
    L.append("")

    # Trail
    trail_cfg = [r for r in d["configurations"] if r.get("kind") == "trail"]
    L += ["## Trailing", ""]
    tr_types = {r["group"]: [r] for r in d["types"] if r["group"].endswith("/trail")}
    L += table(tr_types, 30)
    pairs: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    for r in trail_cfg:
        m = re.search(r":tr([\d.]+):([\d.]+)$", r["group"])
        if m:
            pairs[f"Arm {m.group(1)} / Give {m.group(2)}"].append(r)
    L += ["", f"### Arm / Give ({len(trail_cfg)} Trailing-Sets)", ""] + table(pairs, top)
    L += ["", "### Trailing-Sets mit den meisten Orders", ""] + table({r["group"]: [r] for r in sorted(trail_cfg, key=lambda r: -r["orders"])[:top]}, top)
    L.append("")

    # additional strategies
    L += ["## Zusaetzliche Strategien (Indikations- und Signals-Packs)", ""]
    ind = d["indications"]
    core = [r for r in ind if not r["group"].startswith("sig-")]
    sig = [r for r in ind if r["group"].startswith("sig-")]
    L += ["### Indikations-Packs", ""] + table({r["group"]: [r] for r in core}, 30)
    L += ["", f"### Signals-Packs ({len(sig)}), nach Quelle", ""]
    src: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    for r in sig:
        src[r["group"][4:].rsplit("-", 2)[0]].append(r)
    L += table(src, 30)
    L += ["", "### Signals-Packs mit Orders", ""] + table({r["group"]: [r] for r in sig}, top)
    sa = agg(sig)
    L += ["", f"Signals gesamt: {int(sa['orders'])} Orders, PF {pf(sa['gain'], sa['loss'])}, {int(sa['sets'])} Sets.", ""]
    L += ["## Offene Positionen am Ende", "", f"{len(d.get('open_at_end', []))} offen; Marktwert-Netto {sum(r.get('mark_net_pct', 0) for r in d.get('open_at_end', [])):+.2f} %. "
          f"Exec-PF inklusive Markierung: {d.get('closed_and_marked_pf')}.", ""]
    text = "\n".join(L)
    if a.out:
        open(a.out, "w").write(text)
        print(f"wrote {a.out} ({len(text)} bytes)")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
