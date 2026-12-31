"""Gate.io USDT futures: the latest ~27 h as 10s candles, 5 days as 1m candles (warm-up).

  python3 gate_day.py <out dir> <symbols.json> <count>

symbols.json lists exchange symbols (AAA-USDT) in order of interest; the first <count> that Gate trades are kept.
One <AAA_USDT>.npz (t1, a1, t10, a10) per symbol and meta.json with "now" (ms).
"""
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

API = "https://api.gateio.ws/api/v4/futures/usdt/"


def get(q: str):
    for k in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(API + q, headers={"User-Agent": "client"}), timeout=30) as r:
                return json.load(r)
        except Exception:
            if k == 4:
                raise
            time.sleep(1.5 * (k + 1))


def series(contract: str, step: int, span: int, interval: str, now: int):
    rows, a = {}, now - span
    while a < now:
        b = min(a + 1990 * step, now)
        for d in get(f"candlesticks?contract={contract}&interval={interval}&from={a}&to={b - step}"):
            rows[int(d["t"])] = tuple(float(d[k]) for k in ("o", "h", "l", "c", "v"))
        a = b
    if not rows:
        return None
    t0 = min(rows)
    n = (now - t0) // step
    out, last = np.zeros((n, 5)), None
    for i in range(n):
        row = rows.get(t0 + i * step)
        out[i] = row if row else (last, last, last, last, 0)
        last = out[i, 3]
    return (t0 + step * np.arange(n)) * 1000, out


def main() -> None:
    out, names, count = sys.argv[1], json.load(open(sys.argv[2])), int(sys.argv[3])
    os.makedirs(out, exist_ok=True)
    listed = {x["contract"] for x in get("tickers")}
    picked = []
    for s in names:
        base = s.split("-")[0]
        for c in (base, base[4:] if base.startswith("1000") and not base.startswith("10000") else base):
            if f"{c}_USDT" in listed and f"{c}_USDT" not in picked:
                picked.append(f"{c}_USDT")
                break
    now = int(time.time()) // 60 * 60

    def job(contract: str) -> bool:
        try:
            one = series(contract, 60, 5 * 86400, "1m", now)
            fine = series(contract, 10, 9900 * 10, "10s", now)
        except Exception as e:
            print(contract, str(e)[:80], flush=True)
            return False
        if one is None or fine is None or len(one[1]) < 5000 or len(fine[1]) < 8640:
            return False
        np.savez_compressed(f"{out}/{contract}.npz", t1=one[0], a1=one[1], t10=fine[0], a10=fine[1])
        return True

    got = 0
    with ThreadPoolExecutor(8) as ex:
        at = 0
        while got < count and at < len(picked):
            batch = picked[at:at + count - got]
            got += sum(ex.map(job, batch))
            at += len(batch)
    json.dump({"now": now * 1000}, open(os.path.join(out, "meta.json"), "w"))
    print("fetched", got, "symbols up to", time.strftime("%F %H:%M UTC", time.gmtime(now)), flush=True)


if __name__ == "__main__":
    main()
