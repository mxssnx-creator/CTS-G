"""Cut identical offline inputs for older and current x01 replay programs."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile

import numpy as np


def basket(path):
    """Read only the historical market order. Never import account settings."""
    names = json.loads(path.read_text())["laneBook"]["symbols"]
    if (
        not isinstance(names, list)
        or not names
        or any(
            not isinstance(s, str) or not s or Path(s).name != s or s in {".", ".."}
            for s in names
        )
    ):
        raise ValueError("invalid historical basket")
    if len(set(names)) != len(names):
        raise ValueError("duplicate markets")
    return names


def cut(source, target, symbols, end, minutes, warmup):
    if end.utcoffset() != timezone.utc.utcoffset(None) or end.second or end.microsecond:
        raise ValueError("expected an exclusive UTC minute, e.g. 2026-12-29T18:00Z")
    if minutes < 1 or warmup < 600:
        raise ValueError(
            "expected a positive duration and at least 600 warm-up minutes"
        )
    if target.exists():
        raise FileExistsError(target)
    stop = int(end.timestamp()) * 1000
    stamps = np.arange(stop - (minutes + warmup) * 60000, stop, 60000, dtype=np.int64)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        for symbol in symbols:
            filename = symbol + ".npy"
            bars = np.load(source / filename, mmap_mode="r", allow_pickle=False)
            if bars.ndim != 2 or bars.shape[0] != 6:
                raise ValueError(f"{symbol} requires time and OHLCV rows")
            selected = bars[:, (bars[0] >= stamps[0]) & (bars[0] < stop)]
            if (
                not np.array_equal(selected[0], stamps)
                or not np.isfinite(selected).all()
            ):
                raise ValueError(f"{symbol} incomplete history")
            if (
                (selected[1:5] <= 0).any()
                or (selected[2] < selected[3]).any()
                or (selected[5] < 0).any()
            ):
                raise ValueError(f"{symbol} invalid OHLCV")
            np.save(Path(temp) / filename, selected, allow_pickle=False)
        Path(temp).rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument(
        "--basket", type=Path, required=True, help="Historical overlay JSON"
    )
    parser.add_argument(
        "--end", type=datetime.fromisoformat, required=True, help="Exclusive UTC minute"
    )
    parser.add_argument("--minutes", type=int, required=True)
    parser.add_argument("--warmup", type=int, default=4320)
    args = parser.parse_args()
    names = basket(args.basket)
    cut(args.source, args.target, names, args.end, args.minutes, args.warmup)
    print(
        len(names),
        "markets,",
        args.warmup,
        "warm-up minutes,",
        args.minutes,
        "minutes to",
        args.end,
    )
