"""Candle store for the simulator (output of fetch_klines.py)."""
from __future__ import annotations

import json
import os
import sys

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "server", "pulse"))
import strategy_core as sc  # noqa: E402


def load(data_dir: str, limit: int = 0) -> dict:
    """{symbol: Bars}, in the liquidity order of symbols.json."""
    with open(os.path.join(data_dir, "symbols.json")) as f:
        names = json.load(f)
    out = {}
    for s in names:
        path = os.path.join(data_dir, f"{s}.npz")
        if not os.path.exists(path):
            continue
        d = np.load(path)
        out[s] = sc.Bars(d["t"], d["o"], d["h"], d["l"], d["c"], d["v"])
        if limit and len(out) >= limit:
            break
    return out
