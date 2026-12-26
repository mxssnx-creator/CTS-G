#!/usr/bin/env python3
"""Every stage of every candle book over the newest days: lanes, Sets, orders, valid ones, PF and types, with each stage decision recomputed by a second, plain reading of the rules.

--data DIR      1-minute candles per symbol: SYMBOL.json ([[ms, o, h, l, c, v], ...]) or SYMBOL.<block>.npy (fields t in minutes, o h l c v; block 0 is the newest)
--config FILE   an overlay with `hourSets`; --symbols FILE (JSON list) or a number; --days N the window that is reported (the candles before it are pre-history)

Columns. "Orders": those that entered the stage's Sets (Base: every order of the signals, on paper). "Valid": those opened while a lane of the stage passed; they form the next stage's Sets.
The second reading keeps one plain list of results per window (its own Set or scope, path and stage) and one per indication for the pre-test, and must give the same stages and volume for every
order. usage: stage_report.py --data DIR --config server/pulse/overlay-bingx-x02.json --symbols 20 --days 14 --out report.html"""
from __future__ import annotations

import argparse
import bisect
import collections
import glob
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "pulse"))
import hour_book as hb  # noqa: E402
from trade_sim_report import CSS, E, JS, fnum, fpf, pf, pf_cls, table  # noqa: E402

NAMES = {"shock": "Volume shock", "indications": "Indikationen", "signals": "Signals", "reversal": "Umkehr", "steps": "TP-Steps"}
HISTORY = {60: 330, 30: 90, 5: 60, 1: 30, 3: 45, 15: 90}            # days of candles before the window


def minutes(folder, symbol, since):
    path = os.path.join(folder, symbol + ".json")
    if os.path.exists(path):
        rows = np.array(json.load(open(path)), dtype=float)
        rows[:, 0] //= 60000
    else:
        blocks = sorted(glob.glob(os.path.join(folder, symbol + ".*.npy")), key=lambda p: -int(p.split(".")[-2]))
        got = [np.load(p) for p in blocks]
        a = np.concatenate([x for x in got if len(x) and x["t"][-1] >= since])
        rows = np.stack([a[k].astype(float) for k in ("t", "o", "h", "l", "c", "v")], axis=1)
    return rows[rows[:, 0] >= since]


def candles(rows, tf):
    """(first index, [[open, high, low, close, volume], ...]) without holes: a missing candle stands still."""
    key = (rows[:, 0] // tf).astype(int)
    first = np.flatnonzero(np.r_[True, np.diff(key) > 0])
    last = np.r_[first[1:], len(key)] - 1
    x = np.stack([rows[first, 1], np.maximum.reduceat(rows[:, 2], first), np.minimum.reduceat(rows[:, 3], first), rows[last, 4], np.add.reduceat(rows[:, 5], first)], axis=1)
    at = key[first] - key[0]
    where = np.searchsorted(at, np.arange(at[-1] + 1), side="right") - 1
    full = x[where]
    hole = at[where] != np.arange(at[-1] + 1)
    full[hole, :3] = full[hole, 3:4]
    full[hole, 4] = 0
    return int(key[0]), full


class Plain:
    """The second reading: prefix sums over plain lists, one per window; no code of HourBook's lanes is used."""

    def __init__(self, book):
        self.book, self.lists, self.state, self.paper = book, {}, {}, collections.defaultdict(lambda: ([], [0.0], [0.0]))

    def scope(self, by, i, symbol):
        s = self.book.sets[i]
        part = self.book.part[i]
        return {"set": i, "symbol": (part, symbol), "symbol+side": (part, symbol, s.side), "symbol+stop+side": (part, symbol, s.stop, s.side), "stop+side": (part, s.stop, s.side),
                "signal+side": (part, s.signal, s.side), "side": (part, s.side), "all": part, "step+side": (part, s.step, s.fade, s.side), "exit+side": (part, s.step, s.stop, s.fade, s.side)}[by]

    def windows(self, path, level, i, symbol):
        for k, lane in enumerate(self.book.paths[path][level]):
            yield (path, level, k, self.scope(lane[5] if len(lane) > 5 else "set", i, symbol)), lane

    def levels(self, i, symbol):
        out = []
        for path, stages in enumerate(self.book.paths):
            if path not in self.book._uses[self.book.part[i]]:
                out.append(-1)
                continue
            done = 0
            while done < len(stages) and any(lane[0] == 0 or self.state.get(key, (False, 0))[0] for key, lane in self.windows(path, done, i, symbol)):
                done += 1
            out.append(done)
        return out

    def refused(self, i, hour):
        s, tf = self.book.sets[i], self.book.tf
        days, bound = self.book._pretests[self.book.part[i]]
        if self.book.paper[i]:
            return True
        if not days:
            return False
        at, up, down = self.paper[s.signal, s.side, s.step > 0]
        today = hour * tf // 1440 * 1440 // tf
        while today * tf // 1440 < hour * tf // 1440:
            today += 1
        a, b = bisect.bisect_left(at, today - days * 1440 // tf), bisect.bisect_left(at, today)
        return up[b] - up[a] < bound * (down[b] - down[a]) - 1e-12

    def close(self, i, symbol, hour, net, levels):
        s = self.book.sets[i]
        at, up, down = self.paper[s.signal, s.side, s.step > 0]
        at.append(hour), up.append(up[-1] + max(net, 0)), down.append(down[-1] + max(-net, 0))
        for path, done in enumerate(levels):
            for level in range(min(done + 1, len(self.book.paths[path]))):
                for key, (n, bound, below, *more) in self.windows(path, level, i, symbol):
                    if not n:
                        continue
                    g, l = self.lists.setdefault(key, ([0.0], [0.0]))
                    g.append(g[-1] + max(net, 0)), l.append(l[-1] + max(-net, 0))
                    is_open, wait = self.state.get(key, (False, 0))
                    if wait:
                        self.state[key] = is_open, wait - 1
                    elif len(g) > n:
                        gain, loss = g[-1] - g[-1 - n], l[-1] - l[-1 - n]
                        weak = gain < bound * loss - 1e-12
                        good = weak if below else not weak and gain > 1e-12
                        self.state[key] = good, (more[1] - 1 if len(more) > 1 else 0) if good else (more[0] if more else 0)


def run(cfg, tf, data, start):
    book, t0 = hb.HourBook({**cfg, "enabled": True}), time.time()
    plain, orders, live = Plain(book), [], {}
    first, end = min(a for a, _ in data.values()), max(a + len(x) for a, x in data.values())
    wrong = []
    for base in range(first, end, 1000):
        part = {s: (max(a, base), x[max(0, base - a):max(0, base + 1000 - a)].tolist()) for s, (a, x) in data.items()}
        for hour in range(base, min(end, base + 1000)):
            opened, closed = book.step(hour, {s: rows[hour - a] for s, (a, rows) in part.items() if a <= hour < a + len(rows)})
            for o in opened:
                mine = plain.levels(o.set_i, o.symbol)
                full = sum(1 for n, path in zip(mine, book.paths) if n >= len(path))
                off = plain.refused(o.set_i, hour)
                if off:
                    mine = [min(n, len(p) - 1) for n, p in zip(mine, book.paths)]
                if tuple(mine) != tuple(o.levels) or o.volume != (0 if off else full):
                    wrong.append((o.symbol, book.sets[o.set_i].id, hour, tuple(o.levels), tuple(mine)))
                live[o.symbol, o.set_i] = [o.set_i, o.symbol, o.entry_hour, None, None, tuple(o.levels), o.volume, off, full, "", None]
            for r in closed:
                row = live.pop((r.symbol, r.set_i))
                row[3], row[4], row[9], row[10] = r.exit_hour, r.net, r.reason, r.add
                plain.close(r.set_i, r.symbol, r.exit_hour, r.net, row[5])
                if (r.exit_hour + 1) * tf > start:
                    orders.append(row)
    print(f"{tf} min: {len(book.sets)} Sets, {len(book.paths)} paths, {len(orders)} orders in the window, {len(wrong)} decisions differ, {time.time() - t0:.0f} s", flush=True)
    return book, plain, orders, wrong


def of(rows, volume=False):
    w = [(r[4] * 100, r[6] if volume else 1) for r in rows]
    gain, loss = sum(x * n for x, n in w if x > 0), -sum(x * n for x, n in w if x < 0)
    return pf(gain, loss), gain - loss


def lane_text(stage):
    return " oder ".join("0/0/0 alle weiter" if not n else f"{more[2] if len(more) > 2 else 'set'} letzte {n} {'<' if below else '≥'} {bound:g}" + (f", Pause {more[0]}/Next {more[1]}" if more and tuple(more[:2]) != (0, 1) else "")
                         for n, bound, below, *more in stage)


def own_part(book, key):
    """Whose window it is: a Set's own window is keyed by the Set, a wider one starts with its group's number."""
    lane = book.paths[key[0]][key[1]][key[2]]
    if len(lane) <= 5 or lane[5] == "set":
        return book.part[key[3]]
    return key[3] if isinstance(key[3], int) else key[3][0]


STAGES = ("Base", "Main", "Real", "Exec", "End")


def section(book, plain, orders, wrong, end):
    tf, parts, notes = book.tf, [], []
    name = "Stunde" if tf == 60 else f"{tf} Minuten"
    used = sorted({p for p in book.part})
    label = lambda p: " ".join(filter(None, (NAMES[book._parts[p][0]], book._parts[p][1])))
    cell = lambda x: (fpf(x), pf_cls(x))
    total = []                                                          # per group: all its paths together
    detail = []
    for p in used:
        mine = [r for r in orders if book.part[r[0]] == p]
        depth = max(len(book.paths[k]) for k in book._uses[p])
        for level in range(depth):
            entry, passing = {}, {}                                     # a stage's Sets: a configuration with the lanes it came through; paths that share them share the Sets
            for k in book._uses[p]:
                if level < len(book.paths[k]):
                    entry.setdefault(book.paths[k][:level], k)
                    passing.setdefault(book.paths[k][:level + 1], k)
            passes = lambda r, k: r[5][k] > level or (r[7] and r[8] and level == len(book.paths[k]) - 1 and r[5][k] == level)
            inside = [(k, r) for k in entry.values() for r in mine if r[5][k] >= level]
            valid = [(k, r) for k in passing.values() for r in mine if passes(r, k)]
            lanes = [key for k in passing.values() for key in plain.lists if key[:2] == (k, level) and own_part(book, key) == p]
            full, good = of([r for _, r in inside])[0], of([r for _, r in valid])[0]
            total.append([label(p), STAGES[level], len(passing), len(lanes), sum(plain.state.get(key, (False,))[0] for key in lanes), len({(k, r[0]) for k, r in inside}), len({(k, r[0]) for k, r in valid}),
                          len(inside), len(valid), fnum(100 * len({(r[0], r[1], r[2]) for _, r in valid}) / max(1, len({(r[0], r[1], r[2]) for _, r in inside})), 1), cell(full), cell(good)])
            if len(valid) >= 100 and good < full:
                notes.append(f"{label(p)}, Stufe {STAGES[level]}: der PF steigt nicht, die gültigen Orders sind schlechter als alle der Stufe ({fpf(good)} gegen {fpf(full)}, {len(valid)} Orders).")
            if inside and not valid:
                notes.append(f"{label(p)}, Stufe {STAGES[level]}: keine Lane hat in diesem Fenster etwas durchgelassen ({len(inside)} Orders).")
        done = [r for r in mine if r[6]]
        off = [r for r in mine if r[7] and r[8]]
        volume = sum(r[6] for r in done)
        total.append([label(p), "ausgeführt", len(book._uses[p]), "", "", "", len({r[0] for r in done}), len(done), volume, "", cell(of(done)[0]), cell(of(done, True)[0])])
        if off:
            total.append([label(p), "nur auf Papier (Vortest, Stop, Quelle)", "", "", "", "", len({r[0] for r in off}), len(off), "", "", cell(of(off)[0]), "—"])
            if len(off) >= 50 and of(off)[0] >= 1:
                notes.append(f"{label(p)}: nur auf Papier gehaltene Orders hätten zusammen gewonnen (PF {fpf(of(off)[0])}, {len(off)} Orders).")
        for k in book._uses[p]:
            row = [label(p), k + 1, " → ".join(lane_text(stage) for stage in book.paths[k])]
            for level in range(5):
                a = [r for r in mine if r[5][k] >= level] if level < len(book.paths[k]) else []
                row += [len(a) or "", cell(of(a)[0]) if a else ""]
            a = [r for r in mine if r[6] and r[5][k] >= len(book.paths[k])]
            row += [len(a), cell(of(a)[0]) if a else "—", (fnum(of(a)[1], 1), "good" if of(a)[1] > 0 else "bad" if a else "")]
            detail.append(row)
            if not a and mine:
                notes.append(f"{label(p)}, Pfad {k + 1}: keine Order in diesem Fenster.")
        same = collections.defaultdict(list)
        for k in book._uses[p]:
            ids = frozenset((r[0], r[1], r[2]) for r in mine if r[6] and r[5][k] >= len(book.paths[k]))
            if ids:
                same[ids].append(k + 1)
        for ks in same.values():
            if len(ks) > 1:
                notes.append(f"{label(p)}: die Pfade {', '.join(map(str, ks))} öffneten genau dieselben Orders (mehr Volumen, keine eigene Auswahl).")
    def types(title, key):
        g = collections.defaultdict(list)
        for r in orders:
            g[key(book.sets[r[0]], r)].append(r)
        body = []
        for k, rows in sorted(g.items(), key=lambda kv: str(kv[0])):
            done, any_main = [r for r in rows if r[6]], [r for r in rows if max(r[5]) >= 1]
            body.append([str(k), len({r[0] for r in rows}), len(rows), cell(of(rows)[0]), len(any_main), cell(of(any_main)[0]) if any_main else "—", len({r[0] for r in done}), len(done), sum(r[6] for r in done),
                         cell(of(done, True)[0]) if done else "—", (fnum(of(done, True)[1], 1), "good" if of(done, True)[1] > 0 else "bad" if done else "")])
        return f"<h3>{E(title)}</h3>" + table(["", "Sets", "Orders (Papier)", "PF", "nach Base", "PF", "Sets ausgeführt", "Orders ausgeführt", "Volumen", "PF", "Netto %"], body)
    silent = [s.id for i, s in enumerate(book.sets) if i not in {r[0] for r in orders}]
    head = f"<h2>{name}</h2><p>{len(book.sets)} Sets, {len(book.paths)} Pfade, {len(orders)} geschlossene Orders. Nachgerechnet: <b class={'good' if not wrong else 'bad'}>{len(wrong)} abweichende Entscheidungen</b>. "
    head += f"{len(silent)} Sets ohne Order in diesem Fenster.</p>"
    parts.append(head)
    if wrong:
        parts.append(table(["Symbol", "Set", "Kerze", "Buch", "nachgerechnet"], [[a, b, c, str(d), str(e)] for a, b, c, d, e in wrong[:50]]))
    parts.append("<h3>Stufen je Gruppe, alle Pfade zusammen</h3><p class=muted>Lanes: verschiedene Prüfregeln der Stufe mal ihre Fenster. Sets: jede Config mit der Lane-Kette, über die sie in die Stufe kam; die gültigen Orders einer Stufe sind die Orders der nächsten. „gültig %“: Anteil der verschiedenen Orders. Bei „ausgeführt“: links jede Order einmal, rechts mit Volumen.</p>" + table(
        ["Gruppe", "Stufe", "Prüfregeln", "Lanes", "davon jetzt offen", "Sets", "Sets gültig", "Orders", "gültig", "gültig %", "PF alle", "PF gültig"], total, sort=False))
    parts.append(f"<details><summary>Jeder Pfad einzeln ({len(detail)})</summary>" + table(
        ["Gruppe", "Pfad", "Lanes der Stufen", *(x for s in STAGES for x in (f"{s}: Orders", "PF")), "ausgeführt", "PF", "Netto %"], detail) + "</details>")
    parts.append(types("Typ: Gruppe und Range", lambda s, r: f"{NAMES[hb.GROUPS[s.group]]} {s.range}".strip()))
    parts.append(types("Typ: Richtung", lambda s, r: ("Long" if s.side > 0 else "Short") + (" gegen das Signal" if s.fade else "")))
    parts.append(types("Typ: Ausstieg", lambda s, r: f"TP-Step {s.step:02d}, Stop x{s.ratio:g}" if s.step else f"Trailing {s.stop:g} %"))
    parts.append(types("Schließgrund", lambda s, r: {"sl": "Stop / Trailing", "tp": "Ziel", "time": "Haltezeit"}.get(r[9], r[9])))
    parts.append(f"<details><summary>Jede Config und Richtung</summary>{types('Config', lambda s, r: s.pack.split('-', 1)[1] + (' Long' if s.side > 0 else ' Short'))}</details>")
    parts.append(f"<details><summary>Symbole</summary>{types('Symbol', lambda s, r: r[1])}</details>")
    if silent:
        parts.append(f"<details><summary>{len(silent)} Sets ohne Order</summary><p class=muted>{E(', '.join(silent[:3000]))}</p></details>")
    done = [r for r in orders if r[6]]
    summary = [name, len(book.sets), len(book.paths), len(plain.lists), len(orders), cell(of(orders)[0]), len(done), sum(r[6] for r in done), cell(of(done)[0]), cell(of(done, True)[0]), fnum(of(done, True)[1], 1), len(wrong)]
    return summary, notes, "".join(parts), total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--symbols", default="20")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--books", default="60,30,5,1", help="which candle books, in minutes")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = json.load(open(a.config))
    cfg = cfg.get("hourSets", cfg)
    names = json.load(open(a.symbols)) if os.path.exists(a.symbols) else sorted({os.path.basename(p).split(".")[0] for p in glob.glob(os.path.join(a.data, "*"))})[:int(a.symbols)]
    newest = min(int(minutes(a.data, s, 0)[-1, 0]) for s in names[:3]) + 1
    end, start = newest, newest - a.days * 1440
    books = {60: {k: v for k, v in cfg.items() if k != "frames"}, **{f["tf"]: f for f in cfg.get("frames") or () if f.get("enabled") is not False}}
    summary, notes, body, text = [], [], [], []
    for tf in (int(x) for x in a.books.split(",")):
        if tf not in books:
            continue
        rows = {s: candles(minutes(a.data, s, start - HISTORY[tf] * 1440), tf) for s in names}
        one, two, three, total = section(*run(books[tf], tf, rows, start), end)
        summary.append(one)
        notes += [f"{one[0]} · {x}" for x in two]
        body.append(three)
        text += [[one[0], *row] for row in total]
    when = lambda m: time.strftime("%d.%m.%Y %H:%M", time.gmtime(m * 60))
    html = (f"<!doctype html><html lang=de><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Stufen-Prüfung</title><style>{CSS}</style><body><h1>Stufen-Prüfung: {len(names)} Coins, "
            f"{a.days} Tage</h1><p class=muted>{when(start)} bis {when(end)} UTC · PF nach Kosten · {E(', '.join(names))}</p>"
            + table(["Buch", "Sets", "Pfade", "Lanes", "Orders (Papier)", "PF Papier", "ausgeführt", "Volumen", "PF je Order", "PF mit Volumen", "Netto %", "Rechenfehler"], summary, sort=False)
            + "<h2>Auffälligkeiten</h2>" + ("<ul>" + "".join(f"<li>{E(x)}</li>" for x in notes) + "</ul>" if notes else "<p>keine</p>") + "".join(body) + f"<script>{JS}</script></body></html>")
    with open(a.out, "w") as fh:
        fh.write(html)
    plain = lambda x: str(x[0] if isinstance(x, tuple) else x)
    for row in summary + text:
        print(" | ".join(map(plain, row)))
    print("\n".join(notes))


if __name__ == "__main__":
    main()
