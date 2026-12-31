"""Read-only comparison of local x01 settlements with same-signal 1m simulated exits."""

import argparse
import json
from pathlib import Path
import sys
import time
import numpy as np

PULSE = Path(__file__).resolve().parents[1] / "server/pulse"
sys.path.insert(0, str(PULSE))
import strategy_core as sc
import screen_book
import lane_book


def label_for(book):
    src, name, mode, side = book["screen"]
    (step,) = book["steps"]
    hold = lane_book.exit_suffix(book)
    return (f"lane|x:{src}:{name}#{book['ratio']:g}{book['trail']}{hold}@{book['lane']}m:"
            f"{'follow' if mode>0 else 'fade'}|s{step}|{'L' if side>0 else 'S'}")


def index_exits():
    exits = {}
    for book in screen_book.selected(0.001, {}, include_disabled=True):
        (step,) = book["steps"]
        label = label_for(book)
        if label in exits:
            raise ValueError("ambiguous fill history")
        mode = book["trail"] if step >= book.get("trail_from",lane_book.TRAIL_MIN_STEP) else "off"
        exits[label] = sc.ExitSpec(step, lane_book.capped_ratio(book,step,.001),mode,book["hold"], book["pauseLost"], book["pauseWon"], book.get("stopBps", 0))
    return exits


def compare(folder, row, exits):
    spec = exits.get(row["set_id"])
    path = folder / (row["symbol"] + ".npy")
    if not spec or not path.exists():
        return dict(status="missing config or candles")
    b = sc.Bars(*np.load(path, allow_pickle=False))
    t = row["signal_ms"]
    j = int(np.searchsorted(b.t, t))
    if (
        j < 1
        or j >= len(b)
        or b.t[j] != t
        or not np.all(np.diff(b.t[j - 1 :]) == 60000)
    ):
        return dict(status="incomplete candles")
    side = 1 if row["side"] == "LONG" else -1
    tr = sc.simulate(b, np.array([j - 1]), np.array([side]), [spec], cost=0.001)
    result = dict(
        sim_entry=float(b.o[j]),
        adverse_entry_bps=round(side * (row["entry"] / float(b.o[j]) - 1) * 10000, 3),
    )
    if not len(tr):
        return dict(result, status="sim still open at last candle")
    net = float(tr[0]["ret"]) - 0.001
    return dict(
        result,
        status="paired",
        sim_net_pct=100 * net,
        sim_exit_ms=int(b.t[tr[0]["exit_i"]]) + 60000,
        sim_net_usdt=net * float(b.o[j]) * row["qty"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--minutes", default=60, type=int)
    args = parser.parse_args()
    start = time.time() - 60 * args.minutes
    exits = index_exits()
    path = args.runtime / "settlements.jsonl"
    if not path.exists():
        raise SystemExit("No settlement journal yet")
    for line in path.read_text().splitlines():
        row = json.loads(line)
        if row["t"] >= start:
            print(json.dumps({**row, **compare(args.runtime / "candles", row, exits)}))


if __name__ == "__main__":
    main()
