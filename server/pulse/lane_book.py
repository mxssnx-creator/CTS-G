"""Lane book: small-TP trailing entries gated by each Set's own last closes.
(The live BOOK below no longer asks for a lost newest close.)

A Set is (indication, follow/fade, side, TP step) on one lane, pooled over all
coins. Every signal is simulated; a signal is *taken* when, from the closes
known before its entry bar, the Set's last 8 read PF >= 3, its last 15 PF >= 1.5
and the newest close lost. `entries()` is the only implementation: the replay
and the forward paper run both call it, so they cannot differ.

Replayed this way on 29 coins, 2026-10-31 .. 2026-12-25 (three periods of 21,
21 and 13 days), after 0.1% cost: TP steps 10 and 12 read PF 1.03-1.41, TP step 8
0.91-1.29 and is left out. Longs and shorts swing with the market (long 0.40 in
the oldest period). The rule was chosen on this data, so it needs a forward
record (scripts/sim/lane_shadow.py) before it may place orders.
"""
from __future__ import annotations

from typing import Any, Dict, List

import numpy as np

import strategy_core as sc
import ind_ported

INDICATIONS = tuple(ind_ported.MICRO) + ("ema-50-100", "rsimom-14-25", "break-20", "confluence-break", "axis",
                                         "htf-pullback", "supertrend-pb")
LANE = 5
STEPS = (10, 12)
RATIO = 1.0  # owner asked for tight stops: less drawdown, lower PF than at 1.5
TRAIL = "only"
CONFIRM = (5, 15, 60)
# one long window, only after a loss: of 3850 last-N settings it was among the
# few better than the former l8>=3 + l15>=1.5 in all three tested periods
WINDOWS = ((100, 1.27),)
MIN_CLOSES = 10
COST = 0.001
# after_loss False since the owner loosened the gate (2026-12-26): requiring a
# lost newest close left 11 hours without an entry. Without it PF read 0.94 /
# 1.14 / 1.18 over the three periods (with it 1.27 / 1.28 / 1.13).
BOOK = {"lane": LANE, "steps": STEPS, "ratio": RATIO, "trail": TRAIL, "confirm": CONFIRM, "windows": WINDOWS,
        "after_loss": True}
# paper only: the one TP-3 setting that held in all three periods (1.58 / 1.20 /
# 1.73, about 300-700 trades each); its neighbouring steps did not
MICRO_BOOK = {"lane": 1, "steps": (3,), "ratio": 1.5, "trail": "only", "confirm": (1, 5, 15),
              "windows": ((3, 3.0), (50, 1.27)), "after_loss": True}
# TP steps 2 to 3.5: the best settings of the search over 258 000 (few held, so
# chance cannot be ruled out); the owner asked for them to trade
_STAGES = ((50, 1.0), (25, 1.27), (10, 1.27))
LOW_BOOKS = (
    MICRO_BOOK,
    {"lane": 15, "steps": (3.5,), "ratio": 8.0, "trail": "only", "confirm": (),
     "windows": ((3, 3.0), (50, 3.0)), "after_loss": True},
    {"lane": 15, "steps": (2,), "ratio": 3.0, "trail": "only", "confirm": (1, 5, 15), "windows": _STAGES,
     "after_loss": False, "inds": ("micro-psar-fast+rsi",)},
    {"lane": 15, "steps": (3.5,), "ratio": 5.0, "trail": "only", "confirm": (1, 5, 15), "windows": (),
     "after_loss": False, "inds": ("micro-psar-mid",)},
)


# the one of them that also holds in the live code (with 4 days of history, as
# live: PF 3.8 / 2.1 / 4.0); its neighbouring TP steps do not, and its stop is
# wide (3.6 %)
LIVE_LOW = LOW_BOOKS[1]


def _combo(x: "sc.Lane", name: str) -> np.ndarray:
    """"a+b": a's signals that the state of b agrees with (psar trend, RSI(7)
    side of 50)."""
    event, *need = name.split("+")
    raw = sc.INDICATIONS[event](x).copy()
    for n in need:
        if n == "psar":
            state = np.zeros(len(x), dtype=np.int8)
            sc.lib().psar(len(x), np.ascontiguousarray(x.h), np.ascontiguousarray(x.l), 0.03, 0.3, state)
        elif n == "rsi":
            state = np.sign(x.rsi(7) - 50)
        else:
            raise ValueError(f"unknown confirmation {n}")
        raw[np.sign(state).astype(np.int8) != raw] = 0
    return raw


def entries(bars: Dict[str, sc.Bars], cost: float = COST, book: Dict[str, Any] = BOOK) -> List[Dict[str, Any]]:
    """Every gated entry in the candles. `net` is None while it is still open."""
    rows: Dict[tuple, List[tuple]] = {}
    lane = book["lane"]
    for sym, b in bars.items():
        ls = sc.LaneSet(b, (lane,))
        inds = book.get("inds") or INDICATIONS
        for ind in inds:
            if "+" in ind:  # signals() reads the lane's cache first
                ls.lanes[lane]._cache[f"sig:{ind}"] = _combo(ls.lanes[lane], ind)
            for mode in ("follow", "fade"):
                idx, d = ls.signals(sc.Stream(ind, lane, mode), book["confirm"])
                for step in book["steps"]:
                    spec = sc.exit_grid(lane, (step,), (book["ratio"],), (book["trail"],), 1)
                    if not spec or not len(idx):
                        continue
                    tr = sc.simulate(b, idx, d, spec, cost=cost)
                    done = {int(r["entry_i"]) - 1: r for r in tr}  # by signal bar
                    free = 0
                    for i, side in zip(idx.tolist(), d.tolist()):
                        if i < free:
                            continue
                        r = done.get(i)
                        rows.setdefault((ind, mode, int(side), step), []).append((
                            int(b.t[i]) + 60_000, sym,  # entry: the open of the next minute
                            None if r is None else int(b.t[int(r["exit_i"])]) + 60_000,
                            None if r is None else float(r["ret"]) - cost, float(b.c[i])))
                        if r is None:
                            break  # that position is still open
                        free = int(r["exit_i"]) + 3  # the simulator's cooldown
    out: List[Dict[str, Any]] = []
    for (ind, mode, side, step), got in rows.items():
        closed = sorted((x, n) for _, _, x, n, _ in got if x is not None)
        ex = np.array([x for x, _ in closed], dtype=np.int64)
        net = np.array([n for _, n in closed], dtype=np.float64)
        for t, sym, x, n, price in got:
            k = int(np.searchsorted(ex, t, side="right"))
            if k < MIN_CLOSES or (book.get("after_loss", True) and net[k - 1] > 0):
                continue
            ok = True
            for last, floor in book["windows"]:
                v = net[max(0, k - last):k]
                win, loss = float(v[v > 0].sum()), float(-v[v <= 0].sum())
                if not (win >= floor * loss and win > 0):
                    ok = False
                    break
            if ok:
                out.append({"t": t, "symbol": sym, "set": f"{ind}@{lane}m:{mode}|s{step}|{'L' if side > 0 else 'S'}",
                            "side": side, "step": step, "exit": x, "net": n, "price": price,
                            "lane": lane, "ratio": book["ratio"], "trail": book["trail"]})
    out.sort(key=lambda r: (r["t"], r["symbol"], r["set"]))
    return out


def pf(rows: List[Dict[str, Any]]) -> float:
    win = sum(r["net"] for r in rows if r["net"] and r["net"] > 0)
    loss = -sum(r["net"] for r in rows if r["net"] and r["net"] <= 0)
    return win / loss if loss > 0 else 0.0
