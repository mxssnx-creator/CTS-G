"""Generate the shared trend and breakout tape from verified monthly candles."""

import argparse
import json
import subprocess
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from minute_lanes import read_month
from postbase_study import SYMBOLS


def shared(job):
    folder, sym, month = job
    start, data, _ = read_month(folder, month, [sym])
    raw = json.dumps([start, data[sym][: 28 * 1440]], separators=(",", ":"))
    result = subprocess.run(
        ["node", Path(__file__).with_name("cts_shared_signals.mjs")],
        input=raw,
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    return sym, json.loads(result.stdout)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--month", choices=["2026-10", "2026-11"], default="2026-10")
    args = parser.parse_args()
    with ProcessPoolExecutor(4) as pool:
        result = dict(pool.map(shared, [(args.data, s + "USDT", args.month) for s in SYMBOLS]))
    args.out.write_text(json.dumps(result, separators=(",", ":")))
