#!/usr/bin/env python3
"""Step 3 of the multi-week sim (see sim_weeks_fetch.py): self-contained HTML report; argv DATA_DIR PKL_DIR OUT.html. Figures as JSON on stdout."""
import bisect, collections, html, json, pickle, sys, time
from array import array
D, PK, out = sys.argv[1], sys.argv[2], sys.argv[3]
E = html.escape
meta = json.load(open(f"{D}/meta.json"))
TFS = [t for t in (1, 5, 30, 60)]
BOOK = {1: "1 min", 5: "5 min", 30: "30 min", 60: "1 hour"}
GROUP = {0: "Volume shock", 1: "Indications", 2: "Signal sources", 3: "Reversal sources", 4: "TP steps", 5: "Micro", 6: "Climax"}
R = {t: pickle.load(open(f"{PK}/r{t}.pkl", "rb")) for t in TFS}
end_min = meta["end"] // 60
start_min = end_min - meta["simDays"] * 1440
H = meta["simDays"] * 24
weeks = meta["simDays"] // 7

# prices (1m closes): entry prices and hourly marks
mins, px = {}, {}
for s in meta["symbols"]:
    a = array("d")
    try:
        with open(f"{D}/{s}.1", "rb") as f: a.frombytes(f.read())
    except OSError: continue
    mins[s] = array("q", [int(a[i]) for i in range(0, len(a), 6)]); px[s] = array("d", a[4::6])
def price(s, minute):                       # last close before `minute`
    i = bisect.bisect_left(mins[s], minute) - 1
    return px[s][i] if i >= 0 else None
marks = {s: [price(s, start_min + h * 60) for h in range(H + 1)] for s in mins}

# one row per executed order: (tf, set, sym, t_in, t_out, net%, vol, stage, reason, add%, addvol, week, open)
rows = []
for tf, r in R.items():
    for set_i, sym, eh, xh, net, stage, reason, add, add_h, volume, raised in r["traded"]:
        t_in, t_out = (eh + 1) * tf, (xh + 1) * tf
        rows.append((tf, set_i, sym, t_in, t_out, net * 100, volume + raised, stage, reason, None if add is None else add * 100,
                     0 if add is None else r["block"][1] * volume, min(weeks - 1, max(0, (t_in - start_min) // (7 * 1440))), False, add_h))
    for set_i, sym, eh, volume, raised in r["still"]:
        side = r["sets"][set_i][3]
        t_in = (eh + 1) * tf
        e = price(sym, t_in)
        if e is None: continue
        net = (side * (price(sym, end_min) / e - 1) - r["cost"]) * 100
        rows.append((tf, set_i, sym, t_in, end_min, net, volume + raised, 0, "open at end", None, 0, min(weeks - 1, max(0, (t_in - start_min) // (7 * 1440))), True, -1))
rows.sort(key=lambda x: x[4])
S = {t: R[t]["sets"] for t in TFS}
def st(x): return S[x[0]][x[1]]
def pack(x):
    p = st(x)[1]
    return p.split("-", 1)[1] if "-" in p else p

def agg(rs):
    g = l = gw = lw = 0.0; n = w = 0; vol = 0.0
    for x in rs:
        v = x[5]; n += 1; w += v > 0
        if v > 0: g += v; gw += v * x[6]
        else: l -= v; lw -= v * x[6]
        vol += x[6]
        if x[9] is not None:
            a = x[9] * x[10]; vol += x[10]
            if a > 0: gw += a
            else: lw -= a
    return dict(n=n, pf=g / l if l else None, pfw=gw / lw if lw else None, net=g - l, netw=gw - lw, win=100 * w / n if n else None, vol=vol)

def f(v, d=2): return "—" if v is None else f"{v:,.{d}f}"
def cls(v, ref=1.0): return "" if v is None else ("good" if v >= ref else "bad")
def td(v, c=""): return f'<td class="{c}">{v}</td>'
def table(head, body, note=""):
    h = "".join(f"<th>{E(x)}</th>" for x in head)
    return f'<div class=tw><table class=sortable><thead><tr>{h}</tr></thead><tbody>{"".join("<tr>" + "".join(r) + "</tr>" for r in body)}</tbody></table></div>' + (f"<p class=muted>{note}</p>" if note else "")
MHEAD = ["Orders", "PF per order", "Net % (per order)", "PF as sized", "Net % (as sized)", "Win %"]
def mc(a): return [td(f"{a['n']:,}"), td(f(a["pf"]), cls(a["pf"])), td(f(a["net"], 0), cls(a["net"], 0)), td(f(a["pfw"]), cls(a["pfw"])), td(f(a["netw"], 0), cls(a["netw"], 0)), td(f(a["win"], 1))]
def group_by(rs, key):
    g = collections.defaultdict(list)
    for x in rs: g[key(x)].append(x)
    return g
def stamp(m): return time.strftime("%d.%m.", time.gmtime(m * 60))

# ---- time series (hourly), mark to market
def series(rs, sized=True):
    closed = [0.0] * (H + 2); floating = [0.0] * (H + 2); opened = [0] * (H + 2)
    for x in rs:
        tf, set_i, sym, t_in, t_out, net, vol = x[:7]
        w = vol if sized else 1
        hi = max(0, (t_in - start_min + 59) // 60); ho = max(0, -(-(t_out - start_min) // 60))
        ho = min(ho, H)
        if not x[12]:
            closed[ho] += net * w
            if sized and x[9] is not None: closed[ho] += x[9] * x[10]
        e = price(sym, t_in)
        if e is None: continue
        side = S[tf][set_i][3]; cost = R[tf]["cost"] * 100
        last = H + 1 if x[12] else ho
        for h in range(hi, last):
            floating[h] += (side * (marks[sym][h] / e - 1) * 100 - cost) * w
            opened[h] += 1
    c = 0.0; realised = []; total = []
    for h in range(H + 1):
        c += closed[h]; realised.append(c); total.append(c + floating[h])
    return realised, total, opened[:H + 1]
def drawdown(v):
    top = 0.0; out = []
    for x in v:
        top = max(top, x); out.append(x - top)
    return out

# ---- charts
COL = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)", "var(--s7)", "var(--s8)"]
charts = []
def lines(title, xs, sers, unit="", ref=None, h=260):
    """sers: [(label, color, values)]; hover crosshair from the data block"""
    vals = [v for _, _, s in sers for v in s if v is not None] + ([ref] if ref is not None else [0])
    lo, hi = min(vals), max(vals)
    if hi == lo: hi = lo + 1
    pad = (hi - lo) * .05; lo -= pad; hi += pad
    W, L, Rr, T, B = 1000, 70, 14, 10, 24
    X = lambda i: L + i / max(1, len(xs) - 1) * (W - L - Rr)
    Y = lambda v: T + (hi - v) / (hi - lo) * (h - T - B)
    o = [f'<svg viewBox="0 0 {W} {h}" role=img aria-label="{E(title)}">']
    for i in range(5):
        v = lo + (hi - lo) * i / 4
        o.append(f'<line class=grid x1={L} x2={W-Rr} y1={Y(v):.1f} y2={Y(v):.1f} /><text class=ax x={L-6} y={Y(v)+4:.1f} text-anchor=end>{v:,.{2 if hi-lo < 10 else 0}f}</text>')
    for i in range(8):
        k = round((len(xs) - 1) * i / 7)
        o.append(f'<text class=ax x={X(k):.1f} y={h-7} text-anchor=middle>{xs[k]}</text>')
    base = ref if ref is not None else 0
    o.append(f'<line class=zero x1={L} x2={W-Rr} y1={Y(base):.1f} y2={Y(base):.1f} />')
    for label, color, s in sers:
        pts = [(X(i), Y(v)) for i, v in enumerate(s) if v is not None]
        o.append(f'<path fill=none stroke="{color}" stroke-width=2 stroke-linejoin=round d="M' + " L".join(f"{a:.1f},{b:.1f}" for a, b in pts) + '"/>')
    o.append(f'<line class=cross y1={T} y2={h-B} x1=-9 x2=-9 /></svg>')
    cid = len(charts)
    charts.append(dict(xs=xs, L=L, R=Rr, W=W, s=[[l, c, [None if v is None else round(v, 2) for v in s]] for l, c, s in sers], unit=unit))
    legend = "".join(f'<span class=lg><i style="background:{c}"></i>{E(l)}</span>' for l, c, _ in sers) if len(sers) > 1 else ""
    return f'<figure><figcaption>{E(title)}</figcaption><div class=legend>{legend}</div><div class=chart data-c={cid}>{"".join(o)}<div class=tip></div></div></figure>'
def bars(title, items, unit="", h=240):
    vals = [v for _, v in items] + [0]
    lo, hi = min(vals), max(vals)
    if hi == lo: hi = lo + 1
    W, L, Rr, T, B = 1000, 70, 10, 10, 46
    Y = lambda v: T + (hi - v) / (hi - lo) * (h - T - B)
    bw = (W - L - Rr) / len(items)
    o = [f'<figure><figcaption>{E(title)}</figcaption><svg viewBox="0 0 {W} {h}" role=img aria-label="{E(title)}">']
    for v in (hi, 0, lo):
        o.append(f'<line class={"zero" if v == 0 else "grid"} x1={L} x2={W-Rr} y1={Y(v):.1f} y2={Y(v):.1f} /><text class=ax x={L-6} y={Y(v)+4:.1f} text-anchor=end>{v:,.0f}</text>')
    step = max(1, len(items) // 30)
    for i, (l, v) in enumerate(items):
        x = L + i * bw
        o.append(f'<rect class={"pos" if v >= 0 else "neg"} x={x+1:.1f} y={min(Y(v), Y(0)):.1f} width={max(1, bw-2):.1f} height={max(.6, abs(Y(v)-Y(0))):.1f} rx={min(3, bw/4):.1f}><title>{E(l)}: {v:,.1f}{unit}</title></rect>')
        if i % step == 0: o.append(f'<text class=ax x={x+bw/2:.1f} y={h-B+14} text-anchor=end transform="rotate(-45 {x+bw/2:.1f} {h-B+14})">{E(l[:22])}</text>')
    return "".join(o) + "</svg></figure>"
def heat(title, rowlabels, cells, note=""):
    head = [""] + [f"W{w+1} {stamp(start_min + w*7*1440)}" for w in range(weeks)]
    body = []
    for label, cs in zip(rowlabels, cells):
        r = [td(E(label))]
        for a in cs:
            if not a["n"]: r.append(td("—")); continue
            v = a["pf"] if a["pf"] is not None else 9.0
            k = min(1.0, abs(v - 1) / .6)
            r.append(f'<td style="background:color-mix(in srgb, var({"--pos" if v >= 1 else "--neg"}) {int(8 + 42*k)}%, transparent)" title="{a["n"]:,} orders, net {a["net"]:,.0f}%">{v:.2f}<small>{a["n"]:,}</small></td>')
        body.append(r)
    return f"<h3>{E(title)}</h3>" + table(head, body, note or "PF per order, with the order count under it. Blue is above 1, red below.")

# ---- content
allr = rows
tot = agg(allr)
xs = [stamp(start_min + h * 60) for h in range(H + 1)]
books = {t: [x for x in allr if x[0] == t] for t in TFS}
ser = {t: series(books[t]) for t in TFS}
unit_ser = {t: series(books[t], False) for t in TFS}
total_r = [sum(ser[t][0][h] for t in TFS) for h in range(H + 1)]
total_m = [sum(ser[t][1][h] for t in TFS) for h in range(H + 1)]
dd = drawdown(total_m)
open_n = [sum(ser[t][2][h] for t in TFS) for h in range(H + 1)]
days = [total_m[min(H, (d + 1) * 24)] - total_m[d * 24] for d in range(meta["simDays"])]
sym = group_by(allr, lambda x: x[2])
symagg = sorted(((s, agg(v)) for s, v in sym.items()), key=lambda kv: -kv[1]["netw"])
wo = agg([x for x in allr if x[2] != symagg[0][0]])
wo5 = agg([x for x in allr if x[2] not in {s for s, _ in symagg[:5]}])
positions = len({(x[0], x[2], st(x)[3], st(x)[4], st(x)[5], x[3]) for x in allr})
still_n = sum(x[12] for x in allr)
P = []
P.append(f"<h1>Trade sim: {weeks} weeks, {len(meta['symbols'])} symbols</h1><p class=muted>{time.strftime('%Y-%m-%d', time.gmtime(start_min*60))} to {time.strftime('%Y-%m-%d %H:%M', time.gmtime(end_min*60))} UTC · BingX USDT perpetual candles · the x02 demo candle-book settings (backup overlay) · cost {R[1]['cost']*100:.2f} % per order. Paper replay; nothing was traded.</p>")
kpi = [("PF per order", f(tot["pf"]), cls(tot["pf"])), ("PF as sized", f(tot["pfw"]), cls(tot["pfw"])), ("Executed orders", f"{tot['n']:,}", ""), ("Distinct positions", f"{positions:,}", ""),
       ("Net, % of one order (as sized)", f(tot["netw"], 0), cls(tot["netw"], 0)), ("Max drawdown with open orders, % of one order", f(min(dd), 0), "bad"), ("Max drawdown, closed orders only", f(min(drawdown(total_r)), 0), "bad"), ("Days up", f"{sum(d > 0 for d in days)} of {len(days)}", ""), ("Most orders open at once", f"{max(open_n):,}", "")]
P.append("<div class=kpis>" + "".join(f'<div class=kpi><div class="v {c}">{v}</div><div class=l>{l}</div></div>' for l, v, c in kpi) + "</div>")
P.append(f"""<div class=box><b>Read this first.</b><ul>
<li><b>Per order</b> counts each executed order once. <b>As sized</b> weights it by the volume the settings give it (parallel paths, Block add, Relate). Net is in percent of one order's size, summed; it is not an account return.</li>
<li>Without the best symbol ({E(symagg[0][0])}): PF per order {f(wo['pf'])}, as sized {f(wo['pfw'])}. Without the best five: {f(wo5['pf'])} and {f(wo5['pfw'])}.</li>
<li>The {len(meta['symbols'])} symbols are today's largest by 24 h volume, so coins that grew into the list are favoured. This makes long trades look better than they would have been.</li>
<li>Fills are candle closes and exact stop or target prices: no slippage, spread, funding, order limits or account size. Live results have been worse than replays.</li>
<li>{still_n:,} orders still open at the end are valued at the last price and included.</li>
<li>The settings were developed on data that partly overlaps this window, so this is not an out-of-sample test.</li>
<li>Not included: the older 1-minute Set grid (general and indication packs), which the current settings keep on paper.</li></ul></div>""")
P.append("<h2>Books</h2>" + table(["Book", "Configs", "Symbols"] + MHEAD + ["Max drawdown %"], [[td(BOOK[t]), td(f"{len(S[t]):,}"), td(len(R[t]["symbols"]))] + mc(agg(books[t])) + [td(f(min(drawdown(ser[t][1])), 0), "bad")] for t in TFS] + [[td("<b>All</b>"), td(f"{sum(len(S[t]) for t in TFS):,}"), td(len(sym))] + mc(tot) + [td(f(min(dd), 0), "bad")]]))
P.append(lines("Cumulative net, all books (% of one order, as sized)", xs, [("Including open orders", COL[0], total_m), ("Closed orders only", COL[1], total_r)], "%"))
P.append(lines("Cumulative net per book, including open orders (as sized)", xs, [(BOOK[t], COL[i], ser[t][1]) for i, t in enumerate(TFS)], "%"))
P.append(lines("Cumulative net per book, every order one size", xs, [(BOOK[t], COL[i], unit_ser[t][1]) for i, t in enumerate(TFS)], "%"))
P.append(lines("Drawdown, all books (from the running high)", xs, [("Drawdown", COL[7], dd)], "%", h=200))
P.append(lines("Orders open at once", xs, [(BOOK[t], COL[i], ser[t][2]) for i, t in enumerate(TFS)], "", h=200))
P.append(bars("Net per day, all books (as sized, open orders marked)", [(stamp(start_min + d * 1440), v) for d, v in enumerate(days)], "%"))
wk = {t: [agg([x for x in books[t] if x[11] == w]) for w in range(weeks)] for t in TFS}
wkall = [agg([x for x in allr if x[11] == w]) for w in range(weeks)]
P.append("<h2>Week by week (by entry week)</h2>")
P.append(lines("Profit factor per week and book (per order)", [f"W{w+1}" for w in range(weeks)], [(BOOK[t], COL[i], [wk[t][w]["pf"] for w in range(weeks)]) for i, t in enumerate(TFS)] + [("All", COL[4], [a["pf"] for a in wkall])], "", ref=1.0))
P.append(heat("Book by week", [BOOK[t] for t in TFS] + ["All"], [wk[t] for t in TFS] + [wkall]))
bg = group_by(allr, lambda x: (x[0], st(x)[2]))
gk = sorted(bg)
P.append(heat("Strategy group by week", [f"{BOOK[t]} · {GROUP[g]}" for t, g in gk], [[agg([x for x in bg[k] if x[11] == w]) for w in range(weeks)] for k in gk]))
P.append("<h2>Strategy groups</h2>" + table(["Book · group"] + MHEAD, [[td(f"{BOOK[t]} · {GROUP[g]}")] + mc(agg(bg[t, g])) for t, g in gk]))
gs = group_by(allr, lambda x: GROUP[st(x)[2]])
gnames = sorted(gs, key=lambda k: -len(gs[k]))[:7]
P.append("<div class=grid2>" + "".join(lines(f"{n}: cumulative net (as sized)", xs, [(n, COL[0], series(gs[n])[1])], "%", h=300) for n in gnames) + "</div>")

# funnel
P.append("<h2>Stages: what the gates do</h2>")
body = []
for t in TFS:
    paper = R[t]["paper"]
    for label, least in (("All paper orders (Base)", 0), ("Passed 1 stage or more (first path)", 1), ("Passed 2 or more", 2), ("Passed 3 or more", 3)):
        n = sum(v[0] for k, v in paper.items() if k[1] >= least); g = sum(v[1] for k, v in paper.items() if k[1] >= least); l = sum(v[2] for k, v in paper.items() if k[1] >= least)
        body.append([td(BOOK[t]), td(label), td(f"{n:,}"), td(f(g / l if l else None), cls(g / l if l else None))])
    a = agg([x for x in books[t] if not x[12]])
    body.append([td(BOOK[t]), td("<b>Executed (any path)</b>"), td(f"{a['n']:,}"), td(f(a["pf"]), cls(a["pf"]))])
P.append(table(["Book", "Stage", "Closed orders", "PF per order"], body, "An order can be executed by a later path without passing the first one, so the rows are not a strict funnel."))

# indications and configs
P.append("<h2>Indications and signal configs</h2>")
ind = group_by(allr, lambda x: (x[0], GROUP[st(x)[2]], pack(x), "long" if st(x)[3] > 0 else "short"))
def weeks_up(v):
    w = [agg([x for x in v if x[11] == i]) for i in range(weeks)]
    return sum(a["net"] > 0 for a in w), sum(a["n"] > 0 for a in w)
ik = sorted(((k, agg(v), weeks_up(v)) for k, v in ind.items()), key=lambda z: -z[1]["net"])
good = [z for z in ik if z[1]["pf"] and z[1]["pf"] > 1 and z[2][0] >= 5]
P.append(f"<p><b>{len(good)} of {len(ik)}</b> indication configs (book, group, indication, direction) that traded had PF above 1 and at least 5 winning weeks of {weeks}.</p>")
P.append(bars("Net per indication config: 20 best and 20 worst (per order)", [(f"{BOOK[k[0]]} {k[2]} {k[3][0].upper()}", a["net"]) for k, a, _ in ik[:20] + ik[-20:]] if len(ik) > 40 else [(f"{BOOK[k[0]]} {k[2]} {k[3][0].upper()}", a["net"]) for k, a, _ in ik], "%", h=280))
P.append(table(["Book", "Group", "Indication", "Side"] + MHEAD + ["Weeks up"], [[td(BOOK[k[0]]), td(k[1]), td(E(k[2])), td(k[3])] + mc(a) + [td(f"{u[0]}/{u[1]}")] for k, a, u in ik]))

# forward check
P.append("<h2>Does picking the performing configs work?</h2><p>Each config is picked on weeks 1–3 (or 1–4) and then read on the weeks after. This is the test of whether a past winner stays a winner.</p>")
body = []
for label, key in (("Indication config", lambda x: (x[0], st(x)[2], pack(x), st(x)[3])), ("Single config (one Set)", lambda x: (x[0], x[1])), ("Symbol", lambda x: x[2])):
    g = group_by(allr, key)
    for cut in (3, 4):
        past = {k: agg([x for x in v if x[11] < cut]) for k, v in g.items()}
        for name, keep in (("PF above 1 before", lambda a: a["pf"] is None or a["pf"] > 1), ("PF 1 or below before", lambda a: a["pf"] is not None and a["pf"] <= 1)):
            ks = [k for k, a in past.items() if a["n"] >= 10 and keep(a)]
            before = agg([x for k in ks for x in g[k] if x[11] < cut]); after = agg([x for k in ks for x in g[k] if x[11] >= cut])
            body.append([td(label), td(f"weeks 1–{cut}"), td(name), td(f"{len(ks):,}"), td(f(before["pf"]), cls(before["pf"])), td(f"{after['n']:,}"), td(f(after["pf"]), cls(after["pf"]))])
P.append(table(["What is picked", "Picked on", "Rule", "Picked", "PF then", "Orders after", "PF after"], body, "Only items with 10 or more orders in the picking weeks."))

P.append("<h2>TP steps, stops, direction, exits</h2>")
for title, key in (("TP step (step × 0.1 % plus cost)", lambda x: (BOOK[x[0]], f"step {st(x)[5]:03d}" if st(x)[5] else "trailing stop")), ("Stop distance", lambda x: (BOOK[x[0]], f"{st(x)[4]:05.2f} %")),
                   ("Direction", lambda x: (BOOK[x[0]], "long" if st(x)[3] > 0 else "short")), ("Exit reason", lambda x: (BOOK[x[0]], x[8]))):
    g = group_by(allr, key)
    P.append(f"<h3>{title}</h3>" + table(["Book", title.split(" (")[0]] + MHEAD, [[td(a_), td(b_)] + mc(agg(g[a_, b_])) for a_, b_ in sorted(g)]))
steps = group_by([x for x in allr if st(x)[5]], lambda x: st(x)[5])
if steps: P.append(bars("Net per TP step, all books (per order)", [(f"step {k}", agg(steps[k])["net"]) for k in sorted(steps)], "%"))
singles = group_by(allr, lambda x: (x[0], x[1]))
sk = sorted(((k, agg(v), weeks_up(v)) for k, v in singles.items() if len(v) >= 30), key=lambda z: -z[1]["net"])
P.append(f"<h2>Single configs</h2><p>{len(sk):,} single configs had 30 or more orders; {sum(1 for _, a, u in sk if a['pf'] and a['pf'] > 1 and u[0] >= 5):,} of them had PF above 1 with 5 or more winning weeks. The 50 best and 20 worst by net (chosen after the fact):</p>")
P.append(table(["Book", "Config"] + MHEAD + ["Weeks up"], [[td(BOOK[k[0]]), td(E(S[k[0]][k[1]][0]))] + mc(a) + [td(f"{u[0]}/{u[1]}")] for k, a, u in sk[:50] + sk[-20:]]))

P.append("<h2>Symbols</h2>")
P.append(f"<p>{sum(1 for _, a in symagg if a['pf'] and a['pf'] > 1)} of {len(symagg)} symbols with trades had PF above 1 (per order).</p>")
P.append(bars("Net per symbol, best to worst (as sized)", [(s.replace("-USDT", ""), a["netw"]) for s, a in symagg], "%", h=280))
P.append(table(["Symbol"] + MHEAD, [[td(E(s))] + mc(a) for s, a in symagg]))

css = """:root{color-scheme:light;--bg:#fff;--ink:#191919;--mut:#666;--line:#e4e4e4;--card:#f7f7f7;--s1:#257de0;--s2:#f47230;--s3:#00b894;--s4:#f2a600;--s5:#ee7fac;--s6:#008a17;--s7:#6a4ce2;--s8:#ec4647;--pos:#257de0;--neg:#ec4647;--good:#1a62b8;--bad:#c22d2e}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){color-scheme:dark;--bg:#191919;--ink:#efefef;--mut:#9c9c9c;--line:#333;--card:#222;--s1:#338ced;--s2:#e76624;--s3:#00a888;--s4:#d28e05;--s5:#e24d8b;--s6:#0aac23;--s7:#9887ef;--s8:#eb6263;--pos:#338ced;--neg:#eb6263;--good:#6fb0f5;--bad:#f28b8c}}
:root[data-theme=dark]{color-scheme:dark;--bg:#191919;--ink:#efefef;--mut:#9c9c9c;--line:#333;--card:#222;--s1:#338ced;--s2:#e76624;--s3:#00a888;--s4:#d28e05;--s5:#e24d8b;--s6:#0aac23;--s7:#9887ef;--s8:#eb6263;--pos:#338ced;--neg:#eb6263;--good:#6fb0f5;--bad:#f28b8c}
body{margin:0 auto;max-width:1180px;padding:16px;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,sans-serif}h2{margin-top:32px;border-bottom:1px solid var(--line);padding-bottom:4px}
.muted{color:var(--mut)}.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px}.kpi{background:var(--card);border-radius:8px;padding:10px 12px}.kpi .v{font-size:26px;font-weight:600}.kpi .l{color:var(--mut)}
.box{background:var(--card);border-radius:8px;padding:4px 14px;margin-top:12px}.good{color:var(--good)}.bad{color:var(--bad)}
.tw{overflow:auto;max-height:520px;border:1px solid var(--line);border-radius:6px}table{border-collapse:collapse;width:100%}th,td{padding:4px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}td:first-child,th:first-child{text-align:left}th{position:sticky;top:0;background:var(--card);cursor:pointer}td small{display:block;color:var(--mut);font-size:10px}
figure{margin:18px 0}figcaption{font-weight:600}svg{width:100%;height:auto;display:block}.grid{stroke:var(--line)}.zero{stroke:var(--mut);stroke-width:1}.ax{fill:var(--mut);font-size:11px}.pos{fill:var(--pos)}.neg{fill:var(--neg)}.cross{stroke:var(--mut);stroke-dasharray:3 3}
.lg{margin-right:12px;color:var(--mut)}.lg i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px}.chart{position:relative}.tip{position:absolute;display:none;pointer-events:none;background:var(--card);border:1px solid var(--line);border-radius:6px;padding:4px 8px;font-size:12px;top:6px;white-space:nowrap}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(440px,1fr));gap:8px}@media(max-width:520px){.grid2{grid-template-columns:1fr}}"""
js = """const C=JSON.parse(document.getElementById('d').textContent);
document.querySelectorAll('.chart').forEach(el=>{const c=C[el.dataset.c],svg=el.querySelector('svg'),tip=el.querySelector('.tip'),x=svg.querySelector('.cross');
el.addEventListener('pointermove',e=>{const b=svg.getBoundingClientRect(),px=(e.clientX-b.left)/b.width*c.W,n=c.xs.length;let i=Math.round((px-c.L)/(c.W-c.L-c.R)*(n-1));i=Math.max(0,Math.min(n-1,i));const X=c.L+i/Math.max(1,n-1)*(c.W-c.L-c.R);x.setAttribute('x1',X);x.setAttribute('x2',X);
tip.style.display='block';tip.innerHTML='<b>'+c.xs[i]+'</b><br>'+c.s.map(s=>'<span class=lg><i style="background:'+s[1]+'"></i>'+s[0]+': '+(s[2][i]==null?'—':s[2][i].toLocaleString())+c.unit+'</span>').join('<br>');
const l=X/c.W*b.width;tip.style.left=(l>b.width/2?l-tip.offsetWidth-10:l+10)+'px';});
el.addEventListener('pointerleave',()=>{tip.style.display='none';x.setAttribute('x1',-9);x.setAttribute('x2',-9);});});
document.querySelectorAll('table.sortable th').forEach((th)=>th.addEventListener('click',()=>{const t=th.closest('table'),i=[...th.parentNode.children].indexOf(th),b=t.tBodies[0],d=th.dataset.d==='1'?-1:1;th.dataset.d=d===1?'1':'0';
const v=r=>{const s=r.children[i].innerText.replace(/,/g,'');const n=parseFloat(s);return isNaN(n)?s:n};[...b.rows].sort((p,q)=>{const a=v(p),c=v(q);return (a>c?1:a<c?-1:0)*d}).forEach(r=>b.appendChild(r));}));"""
page = f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{weeks}-week trade sim, {len(meta['symbols'])} symbols</title><style>{css}</style><body>{''.join(P)}<script type=application/json id=d>{json.dumps(charts)}</script><script>{js}</script></body></html>"
open(out, "w").write(page)
json.dump(dict(total=tot, books={BOOK[t]: agg(books[t]) for t in TFS}, weeks=[a["pf"] for a in wkall], dd=min(dd), days_up=sum(d > 0 for d in days), wo=wo, wo5=wo5, good=[len(good), len(ik)], positions=positions, open=still_n,
          top=[(s, a["netw"]) for s, a in symagg[:5]]), sys.stdout, indent=1, default=str)
