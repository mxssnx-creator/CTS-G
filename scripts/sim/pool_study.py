"""A portfolio of staged Sets that fills each other's losing days: exits, stop caps and volume weights.

  rows    <out.json> <rows.json> [more rows.json ...]   every config with every exit variant
  judge   <rows.json> <tape.npz> <current.json> <out.json> <set.json>

The tape comes from branch_eval.py trades over three periods (warm-up week included); each config passes the lanes'
two stages. Per signal, side and TP step the variant with the better weaker month of the two selection periods is
kept; the portfolio is then built greedily from them, each at weight 0.5, 1 or 2, on those two periods only. The
third period judges it next to the set running now.
"""
import json
import sys

import numpy as np

import catalog_sim as cs
import lane_book

STAGES = ((10, 1.1), (5, 1.0))
WINDOWS = (("Okt", 20261010, 0), ("Nov", 20261110, 1), ("Dez", 20261210, 2))
DAYS = 21
TRAILS = ("off", "only", "of100-25", "bd80-30", "od80-50", "bf65-40")
STOPS = (0.010, 0.015)      # caps on the stop distance, besides the config's own
MIN_N, MIN_PF = 20, 1.1
COST = 0.001
WEIGHTS = (0.5, 1.0, 2.0)
MAX_SETS = 30


def rows(out, *paths):
    base, seen = [], set()
    for path in paths:
        for r in json.load(open(path)):
            if isinstance(r, list):  # a screen row [source, name, lane, mode, step, ratio, side, trail, ...]
                r = {"src": r[0], "name": r[1], "lane": r[2], "mode": r[3], "step": float(r[4]), "ratio": r[5],
                     "side": r[6], "trail": r[7], "hold": 240, "from": "x01"}
            r = {**r, "name": r.get("name") or r["rel"][1]} if "name" in r else r
            key = (r["src"], r["name"], r["lane"], r["mode"], r["side"], r["step"])
            if key not in seen:
                seen.add(key)
                base.append({**r, "exec": "taker", "base": len(base)})
    got, done = [], set()
    for r in base:
        cost_step = COST * (1 + r["step"])
        for trail in (r["trail"],) + TRAILS:
            for cap in (None,) + STOPS:
                ratio = min(r["ratio"], 0.025 / cost_step)
                if cap:
                    ratio = min(ratio, cap / cost_step)
                key = (r["base"], trail, round(ratio, 4))
                if key not in done:
                    done.add(key)
                    got.append({**r, "trail": trail, "ratio": round(ratio, 4)})
    json.dump(got, open(out, "w"), separators=(",", ":"))
    rels = sorted({(r["src"], r["name"], r["lane"], r["mode"], r["side"]) for r in got})
    json.dump(rels, open(out + ".rels.json", "w"))
    print("configs", len(got), "of", len(base), "Sets; relations", len(rels), flush=True)


def _series(data, start, period):
    """Per day and per hour net (fractions of one position) of the orders that passed both stages."""
    days, hours, won, lost, n = np.zeros(DAYS), np.zeros(DAYS * 24), 0.0, 0.0, 0
    m = data[data["period"] == period]
    if len(m):
        depth = np.array(lane_book.cascade([(int(t), 0, int(x), float(v), 0.0) for t, x, v in
                                            zip(m["t"], m["x"], m["net"])], STAGES))
        sel = m[(depth >= len(STAGES)) & (m["t"] >= start) & (m["t"] < start + DAYS * 86_400_000)]
        v = sel["net"].astype(float)
        if len(v):
            hour = np.clip((sel["x"] - start) // 3_600_000, 0, DAYS * 24 - 1).astype(int)
            hours = np.bincount(hour, v, DAYS * 24)
            days = hours.reshape(DAYS, 24).sum(1)
            won, lost, n = v[v > 0].sum(), -v[v <= 0].sum(), len(v)
    return {"days": days, "hours": hours, "won": float(won), "lost": float(lost), "n": n}


def _pf(won, lost):
    return won / lost if lost > 0 else (9.9 if won > 0 else 0.0)


def measure(series, weights):
    """Figures of a weighted portfolio in one window."""
    days = sum(w * s["days"] for s, w in zip(series, weights))
    hours = sum(w * s["hours"] for s, w in zip(series, weights))
    won = sum(w * s["won"] for s, w in zip(series, weights))
    lost = sum(w * s["lost"] for s, w in zip(series, weights))
    traded = hours != 0
    run = np.cumsum(hours)
    return {"pf": round(float(_pf(won, lost)), 3), "net": round(float(won - lost) * 100, 1),
            "orders": int(sum(s["n"] for s in series)), "days": int((days > 0).sum()),
            "hours": round(float((hours > 0).sum() / max(1, traded.sum()) * 100), 1),
            "traded": int(traded.sum()), "drawdown": round(float(np.max(np.maximum.accumulate(run) - run)) * 100, 1),
            "volume": round(float(sum(weights)), 1)}


def score(figs):
    """Positive days first, then positive hours, then PF, over the selection windows."""
    return sum(f["days"] / DAYS + 0.5 * f["hours"] / 100 + 0.25 * min(f["pf"], 3) / 3 - 0.2 * (f["net"] <= 0)
               for f in figs) / len(figs)


def judge(rows_path, tape_path, current_path, out, set_path):
    items = json.load(open(rows_path))
    tape = np.load(tape_path)["rows"]
    cut = np.searchsorted(tape["row"], np.arange(len(items) + 1))
    series = []
    for i in range(len(items)):
        data = tape[cut[i]:cut[i + 1]]
        series.append({label: _series(data, cs.day_ms(day), p) for label, day, p in WINDOWS})
    sel = ("Okt", "Nov")

    def weaker(i):
        got = [series[i][k] for k in sel]
        return min(_pf(s["won"], s["lost"]) for s in got) if all(s["n"] >= MIN_N for s in got) else 0.0

    best = {}
    for i, r in enumerate(items):
        if weaker(i) >= MIN_PF and (r["base"] not in best or weaker(i) > weaker(best[r["base"]])):
            best[r["base"]] = i
    pool = list(best.values())
    print("Sets with a variant at PF", MIN_PF, "in both selection months:", len(pool), flush=True)

    def figures(chosen, weights, labels):
        return {k: measure([series[i][k] for i in chosen], weights) for k in labels}

    chosen, weights, now = [], [], -9.0
    while len(chosen) < MAX_SETS:
        tries = []
        for i in pool:
            if i in chosen:
                continue
            for w in WEIGHTS:
                figs = figures(chosen + [i], weights + [w], sel)
                tries.append((score(figs.values()), -items[i]["step"], i, w))  # a tie goes to the lower TP step
        if not tries:
            break
        top = max(tries)
        if top[0] <= now + 1e-4 and len(chosen) >= 8:
            break
        now = top[0]
        chosen.append(top[2])
        weights.append(top[3])

    current = []
    for r in json.load(open(current_path)):
        want = (r[0], r[1], r[2], r[3], r[6], float(r[4]))
        cand = [i for i, x in enumerate(items) if (x["src"], x["name"], x["lane"], x["mode"], x["side"], x["step"]) == want
                and x["trail"] == r[7] and abs(x["ratio"] - min(r[5], 0.025 / (COST * (1 + r[4])))) < 1e-3]
        current += cand[:1]
    result = {"sets": len(items), "pool": len(pool), "portfolios": {}}
    labels = [w[0] for w in WINDOWS]
    for name, ids, w in (("jetzt (staged, Volumen 1)", current, [1.0] * len(current)),
                         ("alle geeigneten, Volumen 1", pool, [1.0] * len(pool)),
                         ("Portfolio mit Volumenfaktoren", chosen, weights),
                         ("Portfolio, Volumen 1", chosen, [1.0] * len(chosen))):
        result["portfolios"][name] = {"sets": len(ids), **figures(ids, w, labels)}
        print(f"{name:32s} {len(ids):3d} Sets | " + " | ".join(
            f"{k}: PF {f['pf']:.2f} Tage+ {f['days']}/{DAYS} Std+ {f['hours']:.0f}% netto {f['net']:+.0f} DD {f['drawdown']:.0f}"
            for k, f in ((k, result['portfolios'][name][k]) for k in labels)), flush=True)
    picked = []
    for i, w in zip(chosen, weights):
        r = items[i]
        stop = min(r["ratio"], 0.025 / (COST * (1 + r["step"]))) * COST * (1 + r["step"]) * 100
        picked.append({**r, "weight": w, "stop_pct": round(stop, 2),
                       **{k: {"pf": round(_pf(series[i][k]["won"], series[i][k]["lost"]), 2), "n": series[i][k]["n"]}
                          for k in labels}})
        print(f"  w{w:<3} TP{r['step']:g} stop {stop:.2f}% {r['trail']:9s} {r['src']} {r['name'][:34]:34s} {r['lane']}m "
              f"{'follow' if r['mode'] > 0 else 'fade'} {'L' if r['side'] > 0 else 'S'} | "
              + " ".join(f"{k} {picked[-1][k]['pf']}({picked[-1][k]['n']})" for k in labels), flush=True)
    result["picked"] = picked
    steps = {}
    for i in pool:
        s = items[i]["step"]
        steps.setdefault(f"{s:g}", []).append(i)
    result["by_step"] = {k: figures(v, [1.0] * len(v), labels) for k, v in sorted(steps.items(), key=lambda kv: float(kv[0]))}
    json.dump(result, open(out, "w"), indent=1)
    json.dump(picked, open(set_path, "w"), separators=(",", ":"))


if __name__ == "__main__":
    {"rows": rows, "judge": judge}[sys.argv[1]](*sys.argv[2:])
