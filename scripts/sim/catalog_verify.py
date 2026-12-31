"""Stage 2: the screen's best configs per TP step on every coin, trade by trade.

  pick    <screen.npz> <candidates.json> [per_step]
  trades  <candidates.json> <datadir> <out.npz> [workers] [first YYYYMMDD] [days]
  report  <candidates.json> <out.html> <out.json> <oct.npz> <nov.npz> [recent.npz]

A config is [source, name, lane, mode, step, ratio, side, trail], the row screen_book.books() takes. Gates are chosen
on the first period only; the later periods judge them.
"""
import html
import json
import multiprocessing as mp
import os
import sys

import numpy as np

import catalog_sim as cs
import catalog_screen as scr
from catalog_sim import sc, screen_book

MIN_N = 40        # trades a screened config needs
PASS_PF, PASS_N = 1.1, 30
NET_HOURS = (6, 24, 72)
LAST_N = ((10,), (25,), (50,), (100,), (10, 25, 50), (25, 50, 100))
FLOORS = (1.0, 1.1, 1.2, 1.3, 1.5)


def pick(screen, out, per_step=60):
    acc = np.load(screen)["acc"]
    rels = json.load(open(screen + ".rels.json"))
    win, loss, n = acc[..., 0], acc[..., 1], acc[..., 2]
    score = np.where(n >= MIN_N, win / np.maximum(loss, 1e-12), 0.0)
    chosen = []
    for step in scr.STEPS:
        cols = [j for j, s in enumerate(scr.SPECS) if s[0] == step]
        best = score[:, cols].max(1)
        seen, got = set(), 0
        for k in np.argsort(-best):
            ri, rest = divmod(int(k), 4)
            src, name, lane = rels[ri]
            mode, side = (1, -1)[rest // 2], (1, -1)[rest % 2]
            j = cols[int(np.argmax(score[k, cols]))]
            # one row per signal, mode and side of a step: the same signal on many stops is one idea
            if best[k] <= 0 or (src, name, lane, mode, side) in seen:
                continue
            seen.add((src, name, lane, mode, side))
            _, ratio, trail = scr.SPECS[j]
            chosen.append([src, name, lane, mode, step, ratio, side, trail,
                           round(float(score[k, j]), 3), int(n[k, j])])
            got += 1
            if got >= per_step:
                break
    json.dump(chosen, open(out, "w"), separators=(",", ":"))
    for step in scr.STEPS:
        rows = [c for c in chosen if c[4] == step]
        if rows:
            print(f"TP{step}: {len(rows)} configs, screen PF {rows[0][8]:.2f} .. {rows[-1][8]:.2f}")


def work(arg):
    files, cands, first, last, reference, out = arg
    sc.MIN_SL = 0.001
    screen_book.HISTORY_MS = 0
    ref = cs.load(reference)[1]
    rels = {}
    for i, c in enumerate(cands):
        rels.setdefault((c[0], c[1], c[2]), []).append(i)
    names = [n for src, n, lane in rels if src == "lib" and lane == scr.LIB_LANE]
    rows = []
    for ci, path in files:
        sym = os.path.basename(path)[:-4]
        screen_book._STATES.clear()
        screen_book._GROUPS.clear()
        fine, one = cs.load(path)
        screen_book.REFERENCE = ref
        if last:  # nothing after the period, apart from the exits of its last entries
            cut = int(np.searchsorted(fine.t, last))
            fine = sc.Bars(*(getattr(fine, k)[:cut + cs.hold(fine)] for k in "tohlcv"))
            one = sc.Bars(*(getattr(one, k)[:int(np.searchsorted(one.t, last))] for k in "tohlcv"))
        own = sc.LaneSet(one, (1, 5, 15))
        lib, lib_at = scr.library_states(one, names, max(first, int(one.t[0]))) if names else (None, None)
        row = {n: k for k, n in enumerate(names)}
        for (src, name, lane), members in rels.items():
            try:
                if src == "lib" and lane == scr.LIB_LANE:
                    s = lib[row[name]]
                    new = np.flatnonzero((s != 0) & (s != np.r_[0, s[:-1]]))
                    idx, d = lib_at[new], s[new]
                else:
                    idx, d = cs.signals(sym, one, own, src, name, lane)
                    idx, d = np.asarray(idx), np.asarray(d, np.int8)
            except Exception as e:
                print(sym, src, name, lane, type(e).__name__, str(e)[:80], flush=True)
                continue
            if not len(idx):
                continue
            at = np.searchsorted(fine.t, one.t[idx] + 60000) - 1
            ok = (at >= 0) & (at < len(fine) - 1) & (one.t[idx] >= first)
            at, d = at[ok], d[ok]
            for i in members:
                _, _, _, mode, step, ratio, side, trail = cands[i][:8]
                ii = at[d * mode == side].astype(np.int32)
                if not len(ii):
                    continue
                spec = [sc.ExitSpec(step, min(ratio, 0.025 / (0.001 * (1 + step))), trail, cs.hold(fine))]
                dirs = np.full(len(ii), side, np.int8)
                for maker, wait in ((0, 0), (1, max(1, cs.hold(fine) // 480))):
                    tr = sc.simulate(fine, ii, dirs, spec, cost=0.001, wait=wait)
                    if not len(tr):
                        continue
                    cost = 0.001 if not maker else np.where(tr["why"] == 1, 0.0004, 0.0007)
                    r = np.zeros(len(tr), dtype=DT)
                    r["cfg"], r["coin"], r["maker"] = i, ci, maker
                    r["t"], r["x"] = fine.t[tr["entry_i"]], fine.t[tr["exit_i"]]
                    r["net"] = tr["ret"] - cost
                    rows.append(r)
        print("done", sym, flush=True)
    np.save(out, np.concatenate(rows) if rows else np.zeros(0, DT))
    return out


DT = [("cfg", "i4"), ("coin", "i2"), ("maker", "i1"), ("t", "i8"), ("x", "i8"), ("net", "f4")]


def trades(cand_path, data, out, workers=4, day=None, days=None):
    cands = json.load(open(cand_path))
    files = sorted(os.path.join(data, f) for f in os.listdir(data) if f.endswith(".npz"))
    ref = next(f for f in files if os.path.basename(f).startswith(("BTC-", "BTC_")))
    ym = os.path.basename(data.rstrip("/"))[-6:]
    last = 0
    if day:
        first = cs.day_ms(day)
        last = first + days * 86_400_000
    elif ym.isdigit():
        first = cs.month_start(ym) * 1000
    else:  # recent data: entries of the last 24 hours
        first = json.load(open(os.path.join(data, "meta.json")))["now"] - 86_400_000
    numbered = list(enumerate(files))
    parts = [(numbered[i::workers], cands, first, last, ref, f"{out}.part{i}.npy") for i in range(workers)]
    with mp.get_context("fork").Pool(workers) as pool:
        done = pool.map(work, parts)
    a = np.concatenate([np.load(p) for p in done])
    for p in done:
        os.remove(p)
    np.savez_compressed(out, a=a, coins=len(files))
    print("written", out, "trades", len(a), flush=True)


# ------------------------------------------------------------------ gates and report
def pf(x):
    w, l = x[x > 0].sum(), -x[x <= 0].sum()
    return float(w / l) if l > 0 else (99.0 if w > 0 else 0.0)


class Tape:
    """One period's trades of one order type, grouped by config."""

    def __init__(self, path, maker, ncfg):
        z = np.load(path)
        a = z["a"][z["a"]["maker"] == maker]
        a = a[np.lexsort((a["x"], a["cfg"]))]
        self.a, self.coins = a, int(z["coins"])
        self.cut = np.searchsorted(a["cfg"], np.arange(ncfg + 1))
        self.hours = max(1.0, (a["x"].max() - a["t"].min()) / 3_600_000) if len(a) else 1.0

    def of(self, i):
        return self.a[self.cut[i]:self.cut[i + 1]]

    def masks(self, i):
        """Every gate's verdict for each trade of a config, from what it had closed at that entry."""
        g = self.of(i)
        t, x, net = g["t"], g["x"], g["net"].astype(float)  # already in close order
        cum = np.r_[0.0, np.cumsum(net)]
        win = np.r_[0.0, np.cumsum(np.where(net > 0, net, 0))]
        loss = np.r_[0.0, np.cumsum(np.where(net > 0, 0, -net))]
        # closed strictly before the entry: an exit in the entry bar (same time stamp) is not yet known, and is often
        # the trade itself
        k = np.searchsorted(x, t, side="left")
        out = {"ohne": np.ones(len(g), bool)}
        for h in NET_HOURS:
            lo = np.searchsorted(x, t - h * 3_600_000, side="right")
            out[f"net{h}"] = (k > lo) & (cum[k] - cum[lo] > 1e-12)
        for sizes in LAST_N:
            for floor in FLOORS:
                m = np.zeros(len(g), bool)
                for n in sizes:
                    lo = np.maximum(0, k - n)
                    w, l = win[k] - win[lo], loss[k] - loss[lo]
                    m |= (k >= n) & (w >= floor * l) & (w > 0)
                out[f"lastN {'/'.join(map(str, sizes))} PF{floor}"] = m
        return g, out


def stats(rows):
    """rows: list of trade arrays."""
    if not rows:
        return {"n": 0, "pf": 0.0, "sum": 0.0, "hours": 0, "hplus": 0.0, "dd": 0.0}
    a = np.concatenate(rows)
    if not len(a):
        return {"n": 0, "pf": 0.0, "sum": 0.0, "hours": 0, "hplus": 0.0, "dd": 0.0}
    a = a[np.argsort(a["x"], kind="stable")]
    net = a["net"].astype(float)
    hour = a["x"] // 3_600_000
    u, inv = np.unique(hour, return_inverse=True)
    h = np.bincount(inv, net)
    eq = np.cumsum(net)
    return {"n": len(a), "pf": pf(net), "sum": float(100 * net.sum()), "hours": len(u),
            "hplus": float(100 * (h > 0).mean()), "dd": float(100 * (np.maximum.accumulate(np.r_[0, eq]) - np.r_[0, eq]).max())}


def report(cand_path, out_html, out_json, paths):
    cands = json.load(open(cand_path))
    names = ["Oktober (Auswahl)", "November (Urteil)", "letzte 24 h"][:len(paths)]
    steps = sorted({c[4] for c in cands})
    result = {}
    for maker, mode in ((0, "taker"), (1, "maker")):
        tapes = [Tape(p, maker, len(cands)) for p in paths]
        masks = [[t.masks(i) for i in range(len(cands))] for t in tapes]
        rules = list(masks[0][0][1])
        per_step = {}
        for step in steps:
            ids = [i for i, c in enumerate(cands) if c[4] == step]
            table = {}
            for rule in rules:
                # configs that pass October under this rule, judged as one portfolio in every period
                keep = [i for i in ids if (lambda g, m: m[rule].sum() >= PASS_N and pf(g["net"][m[rule]]) >= PASS_PF)(*masks[0][i])]
                table[rule] = (keep, [stats([masks[p][i][0][masks[p][i][1][rule]] for i in keep]) for p in range(len(paths))])
            # the rule is chosen on October alone: the best PF that still trades at least 10 orders a day
            usable = [r for r in rules if table[r][1][0]["n"] >= 300]
            best = max(usable, key=lambda r: table[r][1][0]["pf"]) if usable else "ohne"
            keep, st = table[best]
            both = [i for i in keep if (lambda g, m: m[best].sum() >= PASS_N and pf(g["net"][m[best]]) >= PASS_PF)(*masks[1][i])]
            per_step[step] = {"rule": best, "picked": len(keep), "passed": len(both), "stats": st,
                              "both": [stats([masks[p][i][0][masks[p][i][1][best]] for i in both]) for p in range(len(paths))],
                              "configs": [{"cfg": cands[i][:8], "pf": [pf(masks[p][i][0]["net"][masks[p][i][1][best]]) for p in range(len(paths))],
                                           "n": [int(masks[p][i][1][best].sum()) for p in range(len(paths))]} for i in keep],
                              "rules": {r: [table[r][1][p]["pf"] for p in range(len(paths))] for r in rules}}
        # Axis / Block / Relate read on each config and coin of the chosen rule's trades
        extra = {}
        for label in ("alle", "nach Verlust (Block/Relate)", "nach 4 positiven (Axis)"):
            row = []
            for p in range(len(paths)):
                parts = []
                for step in steps:
                    for c in per_step[step]["configs"]:
                        i = next(k for k, x in enumerate(cands) if x[:8] == c["cfg"])
                        g, m = masks[p][i]
                        g = g[np.lexsort((g["x"], g["coin"]))]
                        net, coin = g["net"].astype(float), g["coin"]
                        if label == "alle":
                            sel = np.ones(len(g), bool)
                        elif label.startswith("nach Verlust"):
                            sel = np.r_[False, (coin[1:] == coin[:-1]) & (net[:-1] <= 0)][:len(g)]
                        else:
                            run = np.r_[0.0, np.cumsum(net)]
                            sel = np.zeros(len(g), bool)
                            if len(g) > 4:
                                sel[4:] = (coin[4:] == coin[:-4]) & (run[4:-1] - run[:-5] > 0)
                        parts.append(g[sel])
                row.append(stats(parts))
            extra[label] = row
        result[mode] = {"steps": per_step, "coordination": extra, "coins": [t.coins for t in tapes]}
    json.dump(result, open(out_json, "w"))
    write_html(out_html, result, names, len(cands))


def cell(v, good=None):
    cls = "" if good is None else (" class=g" if good else " class=b")
    return f"<td{cls}>{html.escape(str(v))}</td>"


def pfc(v):
    return cell(f"{v:.2f}", v > 1)


def label(c):
    src, name, lane, mode, step, ratio, side, trail = c
    return (f"{src}:{name} {lane}m {'follow' if mode > 0 else 'fade'} {'Long' if side > 0 else 'Short'} "
            f"SL-Ratio {ratio} {'fix' if trail == 'off' else 'Trail'}")


def write_html(out, result, names, ncfg):
    body = [f"<h1>Preset „Low SL Ratio 0.8“ · Trade-Simulation</h1><p>{ncfg} Kandidaten aus dem Screen aller Signale. "
            "Ausstiege auf Gate.io-10-Sekunden-Kerzen, Stop-Ratio ≤ 0.8 (Stop höchstens 80 % des Target-Abstands). "
            "Config und Gate je TP-Step nur auf Oktober gewählt; November und die letzten 24 h sind das Urteil. "
            "Die Screen-Auswahl nutzte 10 Oktobertage auf 40 Coins. Taker: 0.10 % Kosten. Maker: 0.04 % bei Target, "
            "0.07 % sonst, Einstieg nur wenn der Preis durch das Limit handelt. PF = Gewinne / Verluste, Summe in % "
            "je Einheit Ordergröße.</p>"]
    head = "".join(f"<th>PF {n}</th><th>Trades</th><th>Summe %</th><th>Stunden +</th>" for n in names)
    stat = lambda s: pfc(s["pf"]) + cell(f"{s['n']:,}") + cell(f"{s['sum']:+.1f}") + cell(f"{s['hplus']:.0f}% von {s['hours']}")
    for mode, r in result.items():
        for key, title in (("stats", "alle in Oktober bestandenen Configs"), ("both", "Configs, die Oktober und November bestehen")):
            rows = "".join(f"<tr><td>TP{s}</td><td>{html.escape(v['rule'])}</td><td>{v['picked'] if key == 'stats' else v['passed']}</td>"
                           + "".join(stat(x) for x in v[key]) + "</tr>" for s, v in r["steps"].items())
            body.append(f"<h2>{mode.title()} je TP-Step: {title}</h2><table><tr><th>TP</th><th>gewähltes Gate</th><th>Configs</th>{head}</tr>{rows}</table>")
        rows = "".join(f"<tr><td>{k}</td>" + "".join(stat(x) for x in v) + "</tr>" for k, v in r["coordination"].items())
        body.append(f"<h2>{mode.title()}: Axis / Block / Relate auf den gewählten Configs</h2><table><tr><th>Auswahl</th>{head}</tr>{rows}</table>")
        rules = list(next(iter(r["steps"].values()))["rules"])
        rows = "".join(f"<tr><td>{html.escape(rule)}</td>" + "".join(
            "".join(pfc(v["rules"][rule][p]) for p in range(len(names))) for v in r["steps"].values()) + "</tr>" for rule in rules)
        top = "".join(f"<th colspan={len(names)}>TP{s}</th>" for s in r["steps"])
        sub = "".join("".join(f"<th>{n.split()[0][:3]}</th>" for n in names) for _ in r["steps"])
        body.append(f"<h2>{mode.title()}: jedes Gate je TP-Step (PF)</h2><div class=w><table><tr><th>Gate</th>{top}</tr><tr><th></th>{sub}</tr>{rows}</table></div>")
        for s, v in r["steps"].items():
            order = sorted(v["configs"], key=lambda c: -min(c["pf"][0], c["pf"][1]))[:25]
            rows = "".join(f"<tr><td>{html.escape(label(c['cfg']))}</td>" + "".join(pfc(p) + cell(n) for p, n in zip(c["pf"], c["n"])) + "</tr>" for c in order)
            chead = "".join(f"<th>PF {n}</th><th>Trades</th>" for n in names)
            body.append(f"<details><summary>{mode.title()} TP{s}: Configs ({len(v['configs'])}, beste 25)</summary><table><tr><th>Config</th>{chead}</tr>{rows}</table></details>")
    css = ("body{font:13px system-ui;margin:16px;background:#fff;color:#111}table{border-collapse:collapse;margin:0 0 18px}"
           "td,th{border:1px solid #ddd;padding:3px 7px;text-align:right}td:first-child{text-align:left}.w{overflow-x:auto}"
           ".g{color:#006300;font-weight:600}.b{color:#b00020}h2{font-size:15px}summary{cursor:pointer;margin:6px 0}p{max-width:900px}")
    open(out, "w").write(f"<!DOCTYPE html><meta charset=utf-8><title>Low SL 0.8</title><style>{css}</style>" + "".join(body))
    for mode, r in result.items():
        for s, v in r["steps"].items():
            print(mode, f"TP{s}", v["rule"], "picked", v["picked"], "passed", v["passed"], "PF",
                  [round(x["pf"], 2) for x in v["stats"]], "n", [x["n"] for x in v["stats"]], "| both", [round(x["pf"], 2) for x in v["both"]])


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "pick":
        pick(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 60)
    elif cmd == "trades":
        trades(sys.argv[2], sys.argv[3], sys.argv[4], *(int(a) for a in sys.argv[5:8]))
    else:
        report(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:])
