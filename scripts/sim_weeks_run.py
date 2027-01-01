#!/usr/bin/env python3
"""Step 2 of the multi-week sim (see sim_weeks_fetch.py): one candle book of hourSets over its live history depth; argv DATA_DIR TF OUT.pkl [SYMBOLS].
Orders opened in the last simDays are kept, including those still open at the end. SIM_OVERLAY names another overlay."""
import collections, json, os, pickle, sys, time
from array import array
ROOT = os.environ.get("CTSG_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server", "pulse"))
import hour_book as hb
import hour_live as hl
data, tf, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
meta = json.load(open(f"{data}/meta.json"))
symbols = meta["symbols"][: int(sys.argv[4])] if len(sys.argv) > 4 else meta["symbols"]
ov = json.load(open(os.environ.get("SIM_OVERLAY") or os.path.join(ROOT, "backups", "overlays", "latest", "overlay-bingx-x02.json")))
raw = ov["hourSets"]
cost = float(ov.get("positionCostPct", 0.12)) / 100
# exactly as HourLive.configure builds the books
if tf == 60:
    cfg = {k: v for k, v in raw.items() if k != "frames"}
    history_h = hl.HISTORY_H
else:
    row = next(r for r in raw["frames"] if r["tf"] == tf)
    cfg = {**row, "enabled": True, "tf": tf}
    days = row.get("days")
    history_h = (min(days, hl.FRAME_HISTORY[tf]) if type(days) is int and days >= 7 else hl.FRAME_HISTORY[tf]) * 1440 // tf
book = hb.HourBook(cfg, cost)
assert book.enabled
per_day = 1440 // tf
last = meta["end"] // (tf * 60) - 1
window = last + 1 - meta["simDays"] * per_day
start = window - history_h
series = {}
for s in symbols:
    a = array("d")
    path = f"{data}/{s}.{1 if tf == 5 else tf}"
    if not os.path.exists(path): continue
    with open(path, "rb") as f: a.frombytes(f.read())
    if tf == 5:                                              # 5-minute candles from the minutes (the venue keeps 5m too short)
        agg = []
        for i in range(0, len(a), 6):
            h = int(a[i]) // 5
            if agg and agg[-1][0] == h:
                r = agg[-1]; r[2] = max(r[2], a[i+2]); r[3] = min(r[3], a[i+3]); r[4] = a[i+4]; r[5] += a[i+5]
            else:
                agg.append([h, a[i+1], a[i+2], a[i+3], a[i+4], a[i+5]])
        a = array("d", [x for r in agg for x in r])
    if len(a): series[s] = a
at = {s: 0 for s in series}
close = {}
for s, a in series.items():                                   # skip what is before the history
    i = 0
    while i < len(a) and a[i] < start: i += 6
    at[s] = i
traded, paper = [], collections.defaultdict(lambda: [0, 0.0, 0.0])   # paper: (set, stage, week) -> orders, gains, losses
first_hour = max(start, int(min(a[0] for a in series.values())))
t0 = time.time()
for hour in range(first_hour, last + 1):
    candles = {}
    for s, a in series.items():
        i = at[s]
        if i < len(a) and a[i] == hour:
            candles[s] = a[i+1:i+6]
            at[s] = i + 6
            close[s] = a[i+4]
        elif s in close and i < len(a):                       # an hour without a trade is flat, as HourLive._join
            c = close[s]
            candles[s] = (c, c, c, c, 0.0)
    _, closed = book.step(hour, candles)
    for r in closed:
        if r.entry_hour < window: continue
        g = paper[r.set_i, r.stage, (r.entry_hour - window) // (7 * per_day)]
        g[0] += 1
        g[1 if r.net > 0 else 2] += abs(r.net)
        if r.volume:
            traded.append(tuple(r))
    if (hour - first_hour) % max(1, (last - first_hour) // 40) == 0:
        print(f"tf {tf}: {hour - first_hour}/{last - first_hour} candles, {len(traded)} traded, {time.time() - t0:.0f}s", flush=True)
still = [(o.set_i, o.symbol, o.entry_hour, o.volume, o.raised) for b in book._open.values() for o in b.values() if o.entry_hour >= window and o.volume]
sets = [(s.id, s.pack, s.group, s.side, s.stop, s.step, s.volume, s.ratio, s.fade, s.range) for s in book.sets]
pickle.dump(dict(tf=tf, still=still, sets=sets, traded=traded, paper=dict(paper), window=window, last=last, symbols=sorted(series), cost=cost,
                 papered=[bool(x) for x in book.paper], block=book.block, seconds=time.time() - t0), open(out, "wb"), 5)
print(f"tf {tf} done: {len(sets)} sets, {len(traded)} traded orders, {time.time() - t0:.0f}s")
