"""Public Gate USDT perpetual ten-second candles, timestamped at open."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
import re
import numpy as np

API = "https://api.gateio.ws/api/v4/futures/usdt/candlesticks"


def decode(rows, start, end):
    if start % 10 or end % 10 or start >= end:
        raise ValueError("unaligned interval")
    a = np.array(
        [
            [float(r["t"]), *(float(r[k]) for k in ("o", "h", "l", "c", "v"))]
            for r in rows
        ],
        dtype=float,
    )
    if a.shape != ((end - start) // 10, 6):
        raise ValueError(f"incomplete page {len(a)} of {(end - start) // 10}")
    a = a[np.argsort(a[:, 0])]
    if not np.array_equal(a[:, 0], np.arange(start, end, 10)):
        raise ValueError("missing, duplicate or unaligned candle")
    t, o, h, l, c, v = a.T
    if not np.isfinite(a).all() or np.any(
        (l <= 0) | (v < 0) | (h < np.maximum(o, c)) | (l > np.minimum(o, c))
    ):
        raise ValueError("invalid OHLCV")
    t *= 1000
    return a.T


def fetch(client, symbol, end, count):
    import httpx

    if (
        not re.fullmatch(r"[A-Z0-9]+_USDT", symbol)
        or not 1 <= count <= 10000
        or end > int(time.time())
    ):
        raise ValueError("invalid contract, duration or open candle")
    pages = []
    for start in range(end - count * 10, end, 18000):
        stop = min(end, start + 18000)
        for attempt in range(4):
            try:
                reply = client.get(
                    API,
                    params={
                        "contract": symbol,
                        "interval": "10s",
                        "from": start,
                        "to": stop - 10,
                    },
                )
                reply.raise_for_status()
                pages.append(decode(reply.json(), start, stop))
                break
            except (httpx.HTTPError, ValueError):
                if attempt == 3:
                    raise
                time.sleep(2**attempt)
    return np.hstack(pages)


def aligned(folder, minutes, limit=None):
    """Intersect complete minute boundaries. Never manufacture missing prices."""
    import strategy_core as sc

    if minutes < 1 or (limit is not None and limit < 1):
        raise ValueError("positive duration and symbol limit required")
    files = sorted(folder.glob("*.npy"))[:limit]
    if not files or (limit is not None and len(files) != limit):
        raise ValueError("missing contract files")
    arrays = {
        re.sub(r"[-_]?USDT$", "-USDT", p.stem): np.load(
            p, mmap_mode="r", allow_pickle=False
        )
        for p in files
    }
    if len(arrays) != len(files):
        raise ValueError("duplicate market")
    if any(a.ndim != 2 or a.shape[0] != 6 or not a.shape[1] for a in arrays.values()):
        raise ValueError("expected six nonempty OHLCV rows including time")
    start = max(int(a[0, 0]) for a in arrays.values())
    end = min(int(a[0, -1]) + 10000 for a in arrays.values()) // 60000 * 60000
    start = max((start + 59999) // 60000 * 60000, end - minutes * 60000)
    if start >= end:
        raise ValueError("no aligned frames")
    regular, fast = {}, {}
    for name, a in arrays.items():
        i, j = np.searchsorted(a[0], (start, end))
        data = a[:, i:j]
        if data.shape[0] != 6 or not np.array_equal(
            data[0], np.arange(start, end, 10000)
        ):
            raise ValueError(f"gap in {name}")
        t, o, h, l, c, v = data
        if not np.isfinite(data).all() or np.any(
            (l <= 0) | (v < 0) | (h < np.maximum(o, c)) | (l > np.minimum(o, c))
        ):
            raise ValueError("invalid ten-second candle")
        fast[name] = sc.Bars(*data)
        regular[name] = sc.Bars(
            t[::6],
            o[::6],
            h.reshape(-1, 6).max(1),
            l.reshape(-1, 6).min(1),
            c[5::6],
            v.reshape(-1, 6).sum(1),
        )
    return regular, fast


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("contracts", nargs="+")
    p.add_argument("--count", type=int, default=8640)
    args = p.parse_args()
    args.folder.mkdir(parents=True, exist_ok=True)
    end = int(time.time() // 60) * 60 - 60
    print("exclusive end", end, flush=True)
    import httpx

    with httpx.Client(timeout=18) as client:

        def save(symbol):
            a = fetch(client, symbol, end, args.count)
            path = args.folder / (symbol + ".npy")
            with path.open("xb") as f:
                np.save(f, a)
            print(symbol, a.shape, flush=True)

        with ThreadPoolExecutor(5) as pool:
            list(pool.map(save, dict.fromkeys(args.contracts)))
