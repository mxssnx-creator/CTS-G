#!/usr/bin/env python3
"""Step 1 of the multi-week candle-book sim: public BingX candles, <dir>/<SYMBOL>.<tf> = six doubles a row (candle index, o, h, l, c, v).

  python3 -B scripts/sim_weeks_fetch.py DATA_DIR SYMBOLS [DAYS=49]
  python3 -B scripts/sim_weeks_run.py DATA_DIR TF OUT_DIR/rTF.pkl        # TF = 1, 5, 30, 60 (four runs, can be parallel)
  python3 -B scripts/sim_weeks_report.py DATA_DIR OUT_DIR report.html

CTSG_ROOT points at the checkout that holds server/pulse/hour_book.py and the overlay (default: this one).
The symbols are the largest by 24 h volume on the day of the fetch (survivorship bias); DATA_DIR keeps the list, so a rerun reuses it."""
import json, os, sys, time, threading, urllib.request, urllib.parse
from array import array
from concurrent.futures import ThreadPoolExecutor
ROOT = os.environ.get("CTSG_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from fetch_audit_market import get, select_universe
out, n = sys.argv[1], int(sys.argv[2])
DAY, SIM = 86400, int(sys.argv[3]) if len(sys.argv) > 3 else 49
if os.path.exists(f"{out}/meta.json"):
    SIM = json.load(open(f"{out}/meta.json"))["simDays"]
NEED = {1: SIM + 36, 30: SIM + 121, 60: SIM + 731}     # days: the sim plus each book's own history (5m is built from 1m)
os.makedirs(out, exist_ok=True)
meta_path = f"{out}/meta.json"
if os.path.exists(meta_path):
    meta = json.load(open(meta_path))
else:
    contracts = {c["symbol"]: c for c in get("/openApi/swap/v2/quote/contracts")}
    rows = select_universe(get("/openApi/swap/v2/quote/ticker"), contracts, None)
    meta = {"end": int(time.time() // 3600 * 3600), "symbols": [r["symbol"] for r in rows[:n]], "simDays": SIM,
            "volume": {r["symbol"]: float(r.get("quoteVolume") or 0) for r in rows[:n]}}
    json.dump(meta, open(meta_path, "w"))
end = meta["end"]
lock, nxt = threading.Lock(), [0.0]
def pace():
    with lock:
        t = max(time.time(), nxt[0]); nxt[0] = t + 0.11
    time.sleep(max(0, t - time.time()))
def one(job):
    symbol, tf = job
    path = f"{out}/{symbol}.{tf}"
    if os.path.exists(path): return
    sec, page = tf * 60, 1400
    a, last = (end - NEED[tf] * DAY) // sec, end // sec - 1
    rows = {}
    name = "1h" if tf == 60 else f"{tf}m"
    for first in range(a, last + 1, page):
        b = min(last, first + page - 1)
        for attempt in range(6):
            pace()
            try:
                data = get("/openApi/swap/v2/quote/klines", symbol=symbol, interval=name, limit=b - first + 1, startTime=first * sec * 1000, endTime=(b + 1) * sec * 1000 - 1)
                break
            except Exception as exc:
                if attempt == 5: raise
                time.sleep(5 * (attempt + 1))
        for r in data or ():
            h = int(r["time"]) // (sec * 1000)
            if first <= h <= b:
                rows[h] = (h, float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]), float(r["volume"]))
    with open(path + ".tmp", "wb") as f:
        f.write(array("d", [x for h in sorted(rows) for x in rows[h]]).tobytes())
    os.replace(path + ".tmp", path)
    print(symbol, tf, len(rows), flush=True)
jobs = [(s, tf) for tf in (60, 30, 1) for s in meta["symbols"]]
with ThreadPoolExecutor(6) as ex:
    fails = []
    for j, f in [(j, ex.submit(one, j)) for j in jobs]:
        try: f.result()
        except Exception as exc: fails.append((j, str(exc)[:100]))
print("done; failed:", fails)
