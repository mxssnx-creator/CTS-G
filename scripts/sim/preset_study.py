"""Preset "Low SL max ratio 0.6, TP 4-28": stops at most 0.6 x the target distance, TP steps 4 to 28 only.

  data    <bn dir> <extra dir> <symbols.json> <count> <out dir>   the <count> coins, as links
  select  <datadir> <sigdir> <out.json>             configs chosen on October and November (December not computed)
  choose  <chosen.json> <set.json> <rels.json> <select.json> ...  one exit per signal, side and TP step
  trades  <datadir> <sigdir> <set.json> <tape.npz>  December on every coin
  report  <datadir> <set.json> <tape.npz> <report.html> <summary.json>

Stages as in the lanes: a config's closes over all coins, the last 10 at PF 1.1, then the last 5 of those that passed
at PF 1.0, judged at each entry. Taker costs 0.10 % round trip (0.15 % as stress), one open position per config and
coin, fixed exits on 1m candles. The first week of each period only builds the stages' history.
"""
import collections
import html
import json
import os
import sys
import time

import numpy as np

import catalog_sim as cs
import exit_opt as ex
from catalog_sim import sc
import lane_book
import coord_auto
import core_engine as ce
import day_report as rp

STEPS = (4, 6, 8, 10, 12, 15, 18, 21, 24, 28)
RATIOS = (0.3, 0.45, 0.6)
TRAILS = ("off", "only")
EXITS = [(s, r, t) for s in STEPS for r in RATIOS for t in TRAILS]
STAGES = ((10, 1.1), (5, 1.0))
SELECT = (("20261003", 28), ("20261103", 28))       # judged from the eighth day on
TEST = ("20261124", 37)                             # judged: 1 to 30 December
SELECT_PF, SELECT_N = 1.2, 40
COST, STRESS = 0.001, 0.0015
PER_STEP = 12                                       # most configs of one TP step in the set
DT = [("cfg", "i4"), ("coin", "i2"), ("t", "i8"), ("x", "i8"), ("net", "f4")]


def data(bn, extra, symbols, count, out):
    os.makedirs(out, exist_ok=True)
    order = json.load(open(symbols))
    got = []
    for s in order + sorted(f[:-4] for f in os.listdir(bn) if f.endswith(".npz")):
        src = next((p for d in (bn, extra) if os.path.exists(p := os.path.join(d, s + ".npz"))), None)
        if src and s not in got:
            os.symlink(os.path.abspath(src), os.path.join(out, s + ".npz"))
            got.append(s)
            if len(got) >= int(count):
                break
    print("coins", len(got), flush=True)


def _select(arg):
    share, rels, keys, files, sigdir, out = arg
    sc.MIN_SL = 0.001
    coins = [(cs.load(p)[0], np.load(os.path.join(sigdir, os.path.basename(p)))) for p in files]
    got = np.zeros((len(share), len(EXITS), len(SELECT), 3))
    for row, ri in enumerate(share):
        src, name, lane, mode, side = rels[ri]
        for p, (day, days) in enumerate(SELECT):
            first, last = cs.day_ms(day), cs.day_ms(day) + days * 86_400_000
            parts = []
            for bars, z in coins:
                ii = ex.entries(bars, z, keys[(src, name, lane)], mode, side)
                ii = ii[(bars.t[ii] >= first) & (bars.t[ii] < last)]
                if not len(ii):
                    continue
                cut = sc.Bars(*(getattr(bars, k)[:int(np.searchsorted(bars.t, last))] for k in "tohlcv"))
                specs = [sc.ExitSpec(s, min(r, 0.025 / (COST * (1 + s))), t, 240) for s, r, t in EXITS]
                tr = sc.simulate(cut, ii, np.full(len(ii), side, np.int8), specs, cost=COST)
                if len(tr):
                    rows = np.zeros(len(tr), DT)
                    rows["cfg"], rows["t"], rows["x"] = tr["cfg"], cut.t[tr["entry_i"]], cut.t[tr["exit_i"]] + 60_000
                    rows["net"] = tr["ret"] - COST
                    parts.append(rows)
            if not parts:
                continue
            data_ = np.concatenate(parts)
            data_ = data_[np.lexsort((data_["x"], data_["cfg"]))]
            cut_at = np.searchsorted(data_["cfg"], np.arange(len(EXITS) + 1))
            judged = first + 7 * 86_400_000
            for e in range(len(EXITS)):
                m = data_[cut_at[e]:cut_at[e + 1]]
                if len(m) < SELECT_N:
                    continue
                depth = np.array(lane_book.cascade([(int(t), 0, int(x), float(n), 0.0)
                                                    for t, x, n in zip(m["t"], m["x"], m["net"])], STAGES))
                v = m["net"][(depth >= 2) & (m["t"] >= judged)].astype(float)
                got[row, e, p] = v[v > 0].sum(), -v[v <= 0].sum(), len(v)
        if row % 100 == 99:
            print("done", row + 1, flush=True)
    np.save(out, got)
    return out


def select(datadir, sigdir, out, steps="", ratios=""):
    """steps / ratios: comma lists replacing the preset's grid (a stop is never wider than 2.5 %)."""
    global EXITS
    if steps:
        EXITS = [(int(s), float(r), t) for s in steps.split(",") for r in ratios.split(",") for t in TRAILS]
    rels, keys = ex.load_rels(sigdir)
    files = [f for f in ex.coin_files(datadir) if os.path.exists(os.path.join(sigdir, os.path.basename(f)))]
    order = np.random.default_rng(0).permutation(len(rels))
    shares = [order[i::ex.WORKERS].tolist() for i in range(ex.WORKERS)]
    done = ex.pool(_select, [(shares[i], rels, keys, files, sigdir, f"{out}.part{i}.npy") for i in range(ex.WORKERS)])
    found = []
    for share, path in zip(shares, done):
        acc = np.load(path)
        os.remove(path)
        pf = acc[..., 0] / np.maximum(acc[..., 1], 1e-12)
        ok = (acc[..., 2] >= SELECT_N).all(2) & (pf >= SELECT_PF).all(2)
        for row, e in zip(*np.nonzero(ok)):
            src, name, lane, mode, side = rels[share[row]]
            step, ratio, trail = EXITS[e]
            found.append({"src": src, "name": name, "lane": lane, "mode": mode, "side": side, "step": step, "ratio": ratio,
                          "trail": trail, "okt": round(float(pf[row, e, 0]), 3), "nov": round(float(pf[row, e, 1]), 3),
                          "n": [int(acc[row, e, 0, 2]), int(acc[row, e, 1, 2])], "coins": len(files)})
    json.dump(found, open(out, "w"), separators=(",", ":"))
    print("configs passing October and November:", len(found), flush=True)


def choose(chosen_path, set_path, rels_path, *selections):
    """One exit per signal, side and TP step (the better weaker month), at most PER_STEP per TP step."""
    best = {}
    for path in selections:
        for r in json.load(open(path)):
            key = (r["src"], r["name"], r["lane"], r["mode"], r["side"], r["step"])
            if key not in best or min(r["okt"], r["nov"]) > min(best[key]["okt"], best[key]["nov"]):
                best[key] = r
    rows = []
    for step in STEPS:
        of = sorted((r for r in best.values() if r["step"] == step), key=lambda r: -min(r["okt"], r["nov"]))
        rows += of[:PER_STEP]
    json.dump(rows, open(chosen_path, "w"), indent=1)
    json.dump([[r["src"], r["name"], r["lane"], r["mode"], r["step"], r["ratio"], r["side"], r["trail"]] for r in rows],
              open(set_path, "w"), separators=(",", ":"))
    json.dump(sorted({(r["src"], r["name"], r["lane"], r["mode"], r["side"]) for r in rows}), open(rels_path, "w"))
    print("set", len(rows), "configs; per TP", dict(sorted(collections.Counter(r["step"] for r in rows).items())),
          "| sources", dict(collections.Counter(r["src"] for r in rows)), "| long", sum(r["side"] > 0 for r in rows), flush=True)


def _trades(arg):
    files, rows, keys, sigdir, out = arg
    sc.MIN_SL = 0.001
    first = cs.day_ms(TEST[0])
    last = first + TEST[1] * 86_400_000
    by_rel = collections.defaultdict(list)
    for i, r in enumerate(rows):
        by_rel[(r[0], r[1], r[2], r[3], r[6])].append(i)
    got = []
    for ci, path in files:
        sym = os.path.basename(path)[:-4]
        try:
            z = np.load(os.path.join(sigdir, sym + ".npz"))
        except FileNotFoundError:
            continue
        bars = cs.load(path)[0]
        bars = sc.Bars(*(getattr(bars, k)[:int(np.searchsorted(bars.t, last))] for k in "tohlcv"))
        for rel, members in by_rel.items():
            src, name, lane, mode, side = rel
            ii = ex.entries(bars, z, keys[(src, name, lane)], mode, side)
            ii = ii[bars.t[ii] >= first]
            if not len(ii):
                continue
            specs = [sc.ExitSpec(rows[i][4], rows[i][5], rows[i][7], 240) for i in members]
            tr = sc.simulate(bars, ii, np.full(len(ii), side, np.int8), specs, cost=COST)
            if len(tr):
                part = np.zeros(len(tr), DT)
                part["cfg"], part["coin"] = np.asarray(members, np.int32)[tr["cfg"]], ci
                part["t"], part["x"] = bars.t[tr["entry_i"]], bars.t[tr["exit_i"]] + 60_000
                part["net"] = tr["ret"] - COST
                got.append(part)
        z.close()
        print("done", sym, flush=True)
    np.save(out, np.concatenate(got) if got else np.zeros(0, DT))
    return out


def trades(datadir, sigdir, set_path, out):
    rows = json.load(open(set_path))
    _, keys = ex.load_rels(sigdir)
    files = list(enumerate(ex.coin_files(datadir)))
    done = ex.pool(_trades, [(files[i::ex.WORKERS], rows, keys, sigdir, f"{out}.part{i}.npy") for i in range(ex.WORKERS)])
    tape = np.concatenate([np.load(p) for p in done])
    for p in done:
        os.remove(p)
    np.savez_compressed(out, rows=tape[np.argsort(tape["x"], kind="stable")],
                        coins=[os.path.basename(f)[:-4] for _, f in files])
    print("written", out, "trades", len(tape), "coins", len(files), flush=True)


# ------------------------------------------------------------------ report
def _stats(net, mult=None):
    m = np.ones(len(net)) if mult is None else mult
    won, lost = float((np.where(net > 0, net, 0) * m).sum()), float((np.where(net > 0, 0, -net) * m).sum())
    return {"n": int(len(net)), "pf": won / lost if lost > 0 else (99.0 if won > 0 else 0.0), "net": (won - lost) * 100,
            "stress": float(((net - (STRESS - COST)) * m).sum() * 100), "win": float((net > 0).mean() * 100) if len(net) else 0.0}


def _time(rows, mult, start, days):
    """Per-day and per-hour net in percent of one position, and the drawdown of the closed results."""
    net = rows["net"].astype(float) * mult
    day = np.clip((rows["x"] - start) // 86_400_000, 0, days - 1).astype(int)
    hour = np.clip((rows["x"] - start) // 3_600_000, 0, days * 24 - 1).astype(int)
    per_day = np.bincount(day, net, days) * 100
    per_hour = np.bincount(hour, net, days * 24) * 100
    traded = np.bincount(hour, minlength=days * 24) > 0
    run = np.cumsum(net[np.argsort(rows["x"], kind="stable")]) * 100
    return {"days": per_day, "hours": per_hour, "days_pos": int((per_day > 0).sum()),
            "hours_pos": float((per_hour[traded] > 0).mean() * 100) if traded.any() else 0.0,
            "dd": float(np.max(np.maximum.accumulate(run) - run)) if len(run) else 0.0}


def _peak_open(rows):
    ev = np.r_[np.c_[rows["t"], np.ones(len(rows))], np.c_[rows["x"], -np.ones(len(rows))]]
    if not len(ev):
        return 0
    ev = ev[np.lexsort((ev[:, 1], ev[:, 0]))]
    return int(np.cumsum(ev[:, 1]).max())


def report(datadir, set_path, tape_path, out, summary_path):
    cfgs = json.load(open(set_path))
    z = np.load(tape_path)
    tape, names = z["rows"], z["coins"]
    first = cs.day_ms(TEST[0]) + 7 * 86_400_000
    days = TEST[1] - 7
    depth = np.zeros(len(tape), int)
    for c in range(len(cfgs)):
        idx = np.flatnonzero(tape["cfg"] == c)
        depth[idx] = lane_book.cascade([(int(t), 0, int(x), float(n), 0.0)
                                        for t, x, n in zip(tape["t"][idx], tape["x"][idx], tape["net"][idx])], STAGES)
    month = tape["t"] >= first
    stages = [("alle Signale", month), ("Stufe 1 (letzte 10 ≥ 1.1)", month & (depth >= 1)),
              ("Stufe 2 (letzte 5 bestandene ≥ 1.0)", month & (depth >= 2))]
    passed = depth >= 2
    final = tape[month & passed]
    one = np.ones(len(final))
    net = final["net"].astype(float)
    # Axis / Block / Relate, each alone and together, from the orders that passed the stages (as live)
    ids = [f"x:{r[0]}:{r[1]}#{r[5]:g}{r[7]}@{r[2]}m:{'follow' if r[3] > 0 else 'fade'}|s{r[4]}|{'L' if r[6] > 0 else 'S'}"
           for r in cfgs]
    hist = tape[passed]
    rows_ = [(int(r["x"]), ids[r["cfg"]], str(int(r["coin"])), cfgs[r["cfg"]][6], float(r["net"]), int(r["t"]), i)
             for i, r in enumerate(hist)]
    variants = {"ohne": (), "Axis": ("axis",), "Block (je Set)": ("block",), "Block -Overall": ("overall",),
                "Relate": ("relate",), "Axis + Block + Overall + Relate": ("axis", "block", "overall", "relate")}
    mults, coord_stats = {}, {}
    for name, use in variants.items():
        m = np.ones(len(hist))
        if use:
            c = coord_auto.CoordAuto(floor=2.0, block_ratio=0.15)

            def sized(row, tags, added, m=m):
                m[row[6]] = 1.0 + sum(added.values())
            c.replay(rows_, on_entry=sized, use=use)
            coord_stats[name] = c.summary()["counts"]
        mults[name] = m[hist["t"] >= first]
    print("coordination done", flush=True)
    step_of = np.array([r[4] for r in cfgs])[final["cfg"]]
    ratio_of = np.array([r[5] for r in cfgs])[final["cfg"]]
    trail_of = np.array([r[7] for r in cfgs])[final["cfg"]]
    side_of = np.array([r[6] for r in cfgs])[final["cfg"]]
    src_of = np.array([r[0] for r in cfgs])[final["cfg"]]

    def part(mask, mult=None):
        sel = final[mask]
        m = one[mask] if mult is None else mult[mask]
        s = _stats(sel["net"].astype(float), m)
        t = _time(sel, m, first, days)
        s.update(days=t["days_pos"], hours=t["hours_pos"], dd=t["dd"])
        return s

    whole = _time(final, one, first, days)
    coords = {}
    for name, m in mults.items():
        s = _stats(net, m)
        t = _time(final, m, first, days)
        s.update(days=t["days_pos"], hours=t["hours_pos"], dd=t["dd"], size=float(m.mean()), raised=int((m > 1).sum()),
                 per_unit=s["net"] / max(1e-9, float(m.sum())), curve=np.cumsum(t["days"]).tolist())
        coords[name] = s
    labels = [time.strftime("%d.", time.gmtime((first + i * 86_400_000) / 1000)) for i in range(days)]
    everything = np.ones(len(final), bool)
    stage_rows = []
    for label, mask in stages:
        sel = tape[mask]
        s = _stats(sel["net"].astype(float))
        t = _time(sel, np.ones(len(sel)), first, days)
        s.update(days=t["days_pos"], hours=t["hours_pos"], dd=t["dd"], curve=np.cumsum(t["days"]).tolist())
        stage_rows.append((label, s))
    coin_net = np.bincount(final["coin"].astype(int), net, len(names)) * 100
    coin_n = np.bincount(final["coin"].astype(int), minlength=len(names))
    summary = {"coins": len(names), "configs": len(cfgs), "month": part(everything), "peak_open": _peak_open(final),
               "stages": {k: {a: b for a, b in v.items() if a != "curve"} for k, v in stage_rows},
               "coords": {k: {a: b for a, b in v.items() if a != "curve"} for k, v in coords.items()},
               "by_step": {str(s): part(step_of == s) for s in STEPS if (step_of == s).any()},
               "coins_positive": int((coin_net[coin_n > 0] > 0).sum()), "coins_traded": int((coin_n > 0).sum())}
    json.dump(summary, open(summary_path, "w"), indent=1, default=float)

    m = summary["month"]
    head = ["Orders", "PF", "Netto %", "Netto % (0.15)", "Win %", "Tage +", "Stunden +", "Drawdown %"]

    def row(s):
        return [f"{s['n']:,}", f"{s['pf']:.2f}", f"{s['net']:+.0f}", f"{s['stress']:+.0f}", f"{s['win']:.0f}",
                f"{s['days']}/{days}", f"{s['hours']:.0f} %", f"{s['dd']:.0f}"]

    def tile(label, value, sub=""):
        return f'<div class="tile">{html.escape(label)}<b>{value}</b><span class="muted">{html.escape(sub)}</span></div>'

    H = [f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
         f"<title>Preset Low SL 0.6 · Dezember</title><style>{rp.CSS}</style>"
         "<h1>Preset „Low SL max ratio 0.6, TP 4–28“ – Dezember 2026</h1>",
         f"<p class=muted>1.–30. Dezember · Binance USDT-Futures, 1-Minuten-Kerzen · {len(names)} Symbole · {len(cfgs)} Configs, "
         "Stop höchstens 0.6 × Zieldistanz, TP-Steps 4–28 · zwei Stufen je Set · Kosten 0.10 % je Rundlauf (Stress 0.15 %) · "
         "Netto % = Summe der Ergebnisse je Positionsgröße, ohne Hebel.</p>",
         "<div class=note><b>Lesart:</b> Die Configs wurden nur auf Oktober und November ausgewählt; der Dezember war dabei "
         "nicht sichtbar. Er ist die belastbare Messung.</div>",
         "<div class=tiles>" + tile("PF Dezember", f"{m['pf']:.2f}", f"{m['n']:,} Orders")
         + tile("Netto", f"{m['net']:+.0f} %", f"Stress {m['stress']:+.0f} %") + tile("Tage im Plus", f"{m['days']}/{days}")
         + tile("Stunden im Plus", f"{m['hours']:.0f} %") + tile("Drawdown", f"{m['dd']:.0f} %")
         + tile("Max. gleichzeitig offen", f"{summary['peak_open']:,}", "Positionen bei voller Ausführung") + "</div>"]
    H.append("<h2>1. Netto je Tag (nach Stufen)</h2>" + rp.columns(whole["days"].tolist(), labels, title="Netto je Tag"))
    H.append("<h2>2. Kumuliert je Stufe</h2>" + rp.lines([(k, v["curve"]) for k, v in stage_rows], labels)
             + rp.table(["Stufe", *head], [[html.escape(k), *row(v)] for k, v in stage_rows]))
    H.append("<h2>3. Axis, Block, Relate (parallel gerechnet)</h2><p class=muted>Alle lernen nur aus den Trades, die beide "
             "Stufen bestanden haben. „je Einheit“ = Netto je eingesetzter Positionsgröße; nur ein höherer Wert als „ohne“ "
             "ist eine bessere Qualität, sonst ist es nur mehr Volumen.</p>"
             + rp.lines([(k, coords[k]["curve"]) for k in ("ohne", "Block (je Set)", "Axis + Block + Overall + Relate")], labels)
             + rp.table(["Koordination", "PF", "Netto %", "je Einheit (bp)", "Ø Größe", "erhöhte Orders", "Tage +", "Stunden +",
                         "Drawdown %"],
                        [[html.escape(k), f"{v['pf']:.2f}", f"{v['net']:+.0f}", f"{v['per_unit'] * 100:+.2f}", f"{v['size']:.2f}",
                          f"{v['raised']:,}", f"{v['days']}/{days}", f"{v['hours']:.0f} %", f"{v['dd']:.0f}"]
                         for k, v in coords.items()])
             + "<h3>Block je Count (Aktiv heißt: eigene Bilanz besteht)</h3>"
             + rp.table(["Typ", "Count", "erhöhte Orders", "Zusatz-Netto %", "PF des Zusatzes"],
                        [[c["tag"], c["count"], f"{c['raised']:,}", f"{c['addedNet']:+.1f}",
                          "–" if c["addedPf"] is None else f"{c['addedPf']:.2f}"]
                         for c in coord_stats.get("Axis + Block + Overall + Relate", []) if c["raised"]]))
    for title, values, keys_ in (("4. Je TP-Step", step_of, STEPS), ("5. Je SL-Ratio", ratio_of, RATIOS),
                                 ("6. Je Trailing", trail_of, TRAILS), ("7. Long und Short", side_of, (1, -1)),
                                 ("8. Je Signalquelle", src_of, sorted(set(src_of.tolist())))):
        got = [(("Long" if k > 0 else "Short") if keys_ == (1, -1) else k, part(values == k)) for k in keys_
               if (values == k).any()]
        H.append(f"<h2>{title}</h2>" + rp.bars([(str(k), v["pf"]) for k, v in got], ref=1.0)
                 + rp.table(["", *head], [[html.escape(str(k)), *row(v)] for k, v in got]))
    H.append("<h2>9. Stunde × Tag (Netto %)</h2><p class=muted>Blau = Plus, Rot = Minus, Stunde in UTC.</p>")
    grid = whole["hours"].reshape(days, 24)
    top = float(np.percentile(np.abs(grid[grid != 0]), 95)) if (grid != 0).any() else 1.0
    cells = ['<div class="scroll"><table class="heat"><tr><th>Tag</th>' + "".join(f"<th>{h:02d}</th>" for h in range(24)) + "</tr>"]
    for d in range(days):
        cells.append(f"<tr><th>{labels[d]}</th>" + "".join(
            f'<td title="{labels[d]} {h:02d}:00 {grid[d, h]:+.1f}" style="background:color-mix(in srgb, var('
            f'{"--up" if grid[d, h] >= 0 else "--down"}) {min(1.0, abs(grid[d, h]) / top) * 60:.0f}%, transparent)"></td>'
            for h in range(24)) + "</tr>")
    H.append("".join(cells) + "</table></div>")
    order = np.argsort(coin_net)
    H.append(f"<h2>10. Symbole</h2><p class=muted>{summary['coins_positive']} von {summary['coins_traded']} gehandelten "
             "Symbolen im Plus. Die 15 besten und die 15 schlechtesten.</p>"
             + rp.bars([(str(names[i]), float(coin_net[i])) for i in list(order[::-1][:15]) + list(order[:15])[::-1]],
                       fmt="{:+.0f}", ref=0.0, height=18))
    per_cfg = []
    for i, r in enumerate(cfgs):
        mask = final["cfg"] == i
        s = part(mask) if mask.any() else None
        per_cfg.append((s["net"] if s else 0.0, r, s))
    per_cfg.sort(key=lambda x: -x[0])
    H.append(f"<h2>11. Alle {len(cfgs)} Configs</h2>"
             + rp.table(["Signal", "Richtung", "Lane", "Seite", "TP", "SL-Ratio", "Stop %", "Trailing", *head],
                        [[html.escape(f"{r[0]}:{r[1]}"), "folgen" if r[3] > 0 else "gegen", f"{r[2]}m", "L" if r[6] > 0 else "S",
                          r[4], r[5], f"{max(0.001, r[5] * COST * (1 + r[4])) * 100:.2f}", r[7],
                          *(row(s) if s else ["0"] + ["–"] * 7)] for _, r, s in per_cfg]))
    open(out, "w").write("".join(H))
    print("report", out, "PF", round(m["pf"], 3), "net", round(m["net"], 1), "orders", m["n"], flush=True)


if __name__ == "__main__":
    {"data": data, "select": select, "choose": choose, "trades": trades, "report": report}[sys.argv[1]](*sys.argv[2:])
