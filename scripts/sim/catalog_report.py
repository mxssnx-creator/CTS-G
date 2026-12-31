"""Walk-forward read of catalog_sim results: pick on the first period, judge on the second, check the third.
usage: catalog_report.py out.html pick.npz judge.npz [recent.npz]"""
import html
import json
import sys

import numpy as np

import catalog_sim as cs

H = cs.HOURS
PASS_PF, PASS_N = 1.1, 30
CFG = cs.CFG
STEP = np.array([c[5] for c in CFG])
NAMES = ("Oktober", "November", "letzte 24 h")


def pf(w, l):
    return w / l if l > 0 else (99.0 if w > 0 else 0.0)


def vpf(w, l):
    return np.divide(w, l, out=np.where(w > 0, 99.0, 0.0), where=l > 0)


class Period:
    def __init__(self, path):
        z = np.load(path)
        self.coins = int(z["coins"])
        self.a = {k: z[k].reshape(cs.N, H) for m in cs.MODES for k in (f"{m}_enW", f"{m}_enL", f"{m}_enN", f"{m}_exW", f"{m}_exL")}
        self.t = {k: z[k] for m in cs.MODES for k in (f"{m}_lossW", f"{m}_lossL", f"{m}_axisW", f"{m}_axisL")}

    def total(self, m):
        return (self.a[f"{m}_enW"].sum(1, dtype=np.float64), self.a[f"{m}_enL"].sum(1, dtype=np.float64),
                self.a[f"{m}_enN"].sum(1, dtype=np.float64))

    def gate(self, m, hours):
        """bool (config, hour): what the config closed in the `hours` before this hour was positive."""
        net = (self.a[f"{m}_exW"] - self.a[f"{m}_exL"]).astype(np.float64)
        cum = np.concatenate([np.zeros((cs.N, 1)), np.cumsum(net, 1)], 1)
        h = np.arange(H)
        return (cum[:, h] - cum[:, np.maximum(0, h - hours)]) > 1e-12

    def hourly(self, m, mask, gate=None):
        w, l = self.a[f"{m}_enW"][mask], self.a[f"{m}_enL"][mask]
        if gate is not None:
            w, l = w * gate[mask], l * gate[mask]
        return w.sum(0, dtype=np.float64), l.sum(0, dtype=np.float64)


def row(cells):
    return "<tr>" + "".join(cells) + "</tr>"


def td(x, good=None):
    cls = "" if good is None else (' class="g"' if good else ' class="b"')
    return f"<td{cls}>{html.escape(str(x))}</td>"


def p_td(v):
    return td(f"{v:.2f}", v > 1)


def table(title, head, rows):
    return f"<h2>{title}</h2><table><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>" + "".join(rows) + "</table>"


def name(i):
    src, nm, lane, mode, side, step, ratio, trail = CFG[i]
    return (f"{src}:{nm} {lane}m {'follow' if mode > 0 else 'fade'} {'Long' if side > 0 else 'Short'} TP{step} "
            f"SL {0.1 * (1 + step) * ratio:.2f}% {'fix' if trail == 'off' else 'Trail'}")


def main(out, paths):
    per = [Period(p) for p in paths]
    names = NAMES[:len(per)]
    body = [f"<h1>Katalog-Prüfung: {len(cs.CATALOG)} Signal-Beziehungen, {cs.N} Configs</h1>"
            f"<p>Gate.io 10-Sekunden-Kerzen, {', '.join(f'{n}: {p.coins} Coins' for n, p in zip(names, per))}. "
            f"Bestanden: PF ≥ {PASS_PF} und ≥ {PASS_N} Trades in Oktober (Auswahl) und November (Urteil). "
            "Kosten Taker 0.10 %; Maker 0.04 % bei Target, 0.07 % sonst, Einstieg nur wenn der Preis durch das Limit handelt.</p>"]
    summary = {}
    for m in cs.MODES:
        tot = [p.total(m) for p in per]
        rows = []
        for s in cs.STEPS:
            k = STEP == s
            rows.append(row([td(f"TP{s}")] + [p_td(pf(w[k].sum(), l[k].sum())) + td(f"{int(n[k].sum()):,}") for w, l, n in tot]))
        body.append(table(f"{m.title()}: alle Configs je TP", ["TP"] + [h for n in names for h in (f"PF {n}", "Trades")], rows))
        (w0, l0, n0), (w1, l1, n1) = tot[0], tot[1]
        picked = (vpf(w0, l0) >= PASS_PF) & (n0 >= PASS_N)
        passed = picked & (vpf(w1, l1) >= PASS_PF) & (n1 >= PASS_N)
        chance = ((vpf(w1, l1) >= PASS_PF) & (n1 >= PASS_N)).sum() / max(1, (n1 >= PASS_N).sum())
        line = (f"{int(picked.sum())} Configs in Oktober ausgewählt, davon {int(passed.sum())} auch in November bestanden "
                f"(zufällig ausgewählte Configs bestehen November zu {100 * chance:.1f} %).")
        body.append(f"<h2>{m.title()}: Walk-forward</h2><p>{line}</p>")
        summary[m] = {"picked": int(picked.sum()), "passed": int(passed.sum()), "chance": float(chance)}
        if len(per) > 2 and passed.any():
            w, l, n = tot[2]
            summary[m]["recentPF"] = pf(w[passed].sum(), l[passed].sum())
        if picked.any():
            summary[m]["judgePFofPicked"] = pf(w1[picked].sum(), l1[picked].sum())
        order = sorted(np.flatnonzero(passed), key=lambda i: -min(pf(w0[i], l0[i]), pf(w1[i], l1[i])))
        rows = []
        for i in order[:120]:
            rows.append(row([td(name(i))] + [p_td(pf(w[i], l[i])) + td(int(n[i])) for w, l, n in tot]))
        body.append(table(f"{m.title()}: bestandene Configs (bis 120 von {len(order)})",
                          ["Config"] + [h for n in names for h in (f"PF {n}", "Trades")], rows))
        summary[m]["configs"] = [[*CFG[i]] for i in order]
        # coordination rules
        rows = []
        sets = [("alle", np.ones(cs.N, bool)), ("in Oktober ausgewählt", picked)]
        for label, mask in sets:
            for rule, hours in (("ohne Regel", 0), ("Netto-Gate 6 h", 6), ("Netto-Gate 24 h", 24), ("Netto-Gate 72 h", 72)):
                cells = [td(f"{label}, {rule}")]
                for p in per[:2]:
                    w, l = p.hourly(m, mask, p.gate(m, hours) if hours else None)
                    active = (w + l) > 0
                    cells.append(p_td(pf(w.sum(), l.sum())) + td(f"{100 * ((w - l) > 0)[active].mean() if active.any() else 0:.0f}%"))
                rows.append(row(cells))
            for rule, key in (("nur nach Verlust (Block/Relate)", "loss"), ("nur nach 4 positiven (Axis)", "axis")):
                rows.append(row([td(f"{label}, {rule}")] + [p_td(pf(p.t[f"{m}_{key}W"][mask].sum(), p.t[f"{m}_{key}L"][mask].sum())) + td("-")
                                                             for p in per[:2]]))
        body.append(table(f"{m.title()}: Koordination", ["Configs, Regel"] + [h for n in names[:2] for h in (f"PF {n}", "Stunden +")], rows))
    css = ("body{font:13px system-ui;margin:16px;background:#fff;color:#111}table{border-collapse:collapse;margin:0 0 18px}"
           "td,th{border:1px solid #ddd;padding:3px 8px;text-align:right}td:first-child{text-align:left}"
           ".g{color:#006300;font-weight:600}.b{color:#b00020}h2{font-size:15px}")
    open(out, "w").write(f"<!DOCTYPE html><meta charset='utf-8'><title>Katalog</title><style>{css}</style>" + "".join(body))
    json.dump(summary, open(out.replace(".html", ".json"), "w"))
    for m, s in summary.items():
        print(m, {k: v for k, v in s.items() if k != "configs"})
        for t in [t for t in body if t.startswith(f"<h2>{m.title()}: alle") or t.startswith(f"<h2>{m.title()}: Koordination")]:
            print(t.replace("</tr>", "\n").replace("</td><td", " | <td").translate({}).__class__ and
                  __import__("re").sub(r"<[^>]+>", " ", t.replace("</tr>", "\n")))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
