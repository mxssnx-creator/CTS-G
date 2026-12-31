"""Lane book: trailing entries gated by each Set's own last closes.

A Set is (indication, follow/fade, side, TP step) on one lane. Every signal is
simulated; in the live 1m, 5m and 15m books a signal is *taken* when the Set's
last 8 closes on that coin, known before the entry bar, read PF >= 1.27.
`entries()` is the only implementation: the replay, the paper run and the live
runner call it, so they cannot differ.

Replayed as run live (4 days of history) on the 40 coins of x01, three periods
of 21, 21 and 13 days, after 0.1% cost: PF 1m 1.09 / 1.22 / 1.09, 5m 1.06 /
1.20 / 1.11, 15m 1.15 / 1.37 / 1.30. The margins are small, the results lean on
the market's direction, and the settings were chosen on this data; there is no forward record yet.
"""
from __future__ import annotations

import bisect
import heapq
from typing import Any, Dict, List, Optional

import numpy as np

import strategy_core as sc
import indication_engine as ie
import ind_ported

# Micro (owner's choice) and every indication whose lane Sets (one-stage gate,
# TP steps 15/21, trail only) read PF above 1 in all three tested periods; axis,
# rsimom-14-25 and ema-50-100 did not. Chosen on that data, no forward record.
INDICATIONS = tuple(ind_ported.MICRO) + (
    "break-20", "break-55", "confluence-break", "supertrend-pb", "htf-pullback", "compression", "move", "move-15",
    "direction-fast", "direction-slow", "active-strong", "laguerre", "klinger", "rvi", "frama")
LANES = (1, 5, 15)
LANE = 5
STEPS = (15, 21)  # stops 2.4 and 3.3 %, inside the 4 % cap
RATIO = 1.5
TRAIL = "only"
CONFIRM = (5, 15, 60)
# Each Set is validated on each coin by itself (not pooled): its last 8 closes on
# that coin must read PF >= 1.27. Pooled over coins the newest period read 1.05 /
# 1.04 / 1.07 (1m/5m/15m); per coin 1.09 / 1.11 / 1.30, with less drawdown.
WINDOWS = ((8, 1.27),)
PER_COIN_MIN = 8
MIN_CLOSES = 10
TRAIL_MIN_STEP = 4  # owner: no trailing below this TP step, a fixed target and stop instead
COST = 0.001
BOOKS = tuple({"lane": lane, "steps": STEPS, "ratio": RATIO, "trail": TRAIL, "confirm": CONFIRM, "windows": WINDOWS,
               "after_loss": False, "per_coin": True, "min": PER_COIN_MIN} for lane in LANES)
BOOK = BOOKS[LANES.index(LANE)]
# Micro on the lowest TP steps, fixed target and stop, validated per coin.
# Replayed as live it lost in every lane and period (PF 0.57 to 0.69), so it
# places orders only when the overlay switches it on (laneBook.micro)
MICRO_LOW = tuple({"lane": lane, "steps": (1, 2, 3), "ratio": RATIO, "trail": "off", "confirm": CONFIRM,
                   "windows": ((8, 2.0),), "after_loss": False, "per_coin": True, "min": PER_COIN_MIN,
                   "inds": tuple(ind_ported.MICRO)} for lane in (1, 5))

# Signals, gated much harder: the direction and move indications the original
# pipeline uses, short only, TP 2.4 % / stop 1.2 %, and only on a coin whose
# last 25 such signals read PF >= 2. Ungated they read 0.6 to 0.9; long never
# held. Picked from 2,551 tested gates, so the replayed margin (1.07 to 1.23)
# is thin evidence.
SIGNAL_BOOKS = tuple({"lane": 1, "signal": kind, "side": -1, "steps": (23,), "ratio": 0.5, "trail": "off", "hold": 360,
                      "confirm": (), "windows": ((25, 2.0),), "after_loss": False, "per_coin": True, "min": 25}
                     for kind in ("direction", "move"))
_SIGNALS: Dict[tuple, Dict[int, int]] = {}  # (coin, kind) -> {bar time: direction}


def signal_edges(sym: str, b: sc.Bars, kind: str):
    """(bar index, side) where the live indication function changes its mind.
    Each bar is judged once and remembered."""
    fn = {"direction": ie.evaluate_direction, "move": ie.evaluate_move}[kind]
    seen = _SIGNALS.setdefault((sym, kind), {})
    closes, t = b.c.tolist(), b.t.tolist()
    idx, out, prev = [], [], 0
    for i in range(59, len(t)):
        d = seen.get(t[i])
        if d is None:
            got = fn(sym, closes[i - 59:i + 1], ie.DEFAULT_SETTINGS)
            d = seen[t[i]] = 0 if not got else 1 if got.direction == "long" else -1
        if d and d != prev and i > 59:
            idx.append(i)
            out.append(d)
        prev = d
    if len(seen) > 2 * len(t):
        for old in [k for k in seen if k < t[0]]:
            del seen[old]
    return np.array(idx, dtype=np.int64), np.array(out, dtype=np.int8)


# Axis volume: a Set whose last 4 closes read PF >= 3 orders more
AXIS_STRONG_N, AXIS_STRONG_PF = 4, 3.0


def axis_strong(nets) -> bool:
    tail = list(nets)[-AXIS_STRONG_N:]
    won = sum(x for x in tail if x > 0)
    return len(tail) == AXIS_STRONG_N and won > 0 and won >= AXIS_STRONG_PF * -sum(x for x in tail if x <= 0)


# paper only: the one TP-3 setting that held in all three periods (1.58 / 1.20 /
# 1.73, about 300-700 trades each); its neighbouring steps did not
MICRO_BOOK = {"lane": 1, "steps": (3,), "ratio": 1.5, "trail": "only", "confirm": (1, 5, 15),
              "windows": ((3, 3.0), (50, 1.27)), "after_loss": True}
# TP steps 2 to 3.5: the best settings of the search over 258 000 (few held, so
# chance cannot be ruled out); the owner asked for them to trade
_STAGES = ((50, 1.0), (25, 1.27), (10, 1.27))
LOW_BOOKS = (
    MICRO_BOOK,
    {"lane": 15, "steps": (4,), "ratio": 8.0, "trail": "only", "confirm": (),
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


BREADTH_MINUTES = 60


def breadth_up(bars: Dict[str, sc.Bars]) -> float:
    """Share of the coins whose newest closed candle is above the close 60 minutes before."""
    got = [b.c[-1] > b.c[-1 - BREADTH_MINUTES] for b in bars.values() if len(b) > BREADTH_MINUTES]
    return sum(map(bool, got)) / len(got) if got else 0.5


def crowded(up: float, side: int, most: float) -> bool:
    """True when more than `most` of the coins already moved the entry's way (0 = no limit)."""
    return most > 0 and (up if side > 0 else 1.0 - up) > most


def capped_ratio(book: Dict[str, Any], step: float, cost: float) -> float:
    """The book's stop in targets, narrowed to its `stop_cap` (price fraction)."""
    cap = book.get("stop_cap")
    return min(book["ratio"], cap / (cost * (1 + step))) if cap else book["ratio"]


def cascade(got: list, stages) -> List[int]:
    """For every row (entry ms, coin, exit ms or None, net, price) of one Set, how many stages its entry passed.

    Stage k judges the Set's last n closed results of the orders that had passed stage k-1 when they were opened
    (stage 1: all of them): net positive with PF at or over its floor. Each entry is judged the moment it is made,
    from what had closed by then; a stage without n results of its own passes nothing."""
    order = sorted(range(len(got)), key=lambda i: got[i][0])
    records: List[List[float]] = [[] for _ in stages]
    pending: list = []  # (exit, row) not yet closed
    depth = [0] * len(got)
    for i in order:
        t = got[i][0]
        while pending and pending[0][0] <= t:
            _, j = heapq.heappop(pending)
            for k in range(min(depth[j] + 1, len(stages))):
                records[k].append(got[j][3])
        for k, (n, floor) in enumerate(stages):
            tail = records[k][-int(n):]
            win, loss = sum(x for x in tail if x > 0), -sum(x for x in tail if x <= 0)
            if len(tail) < int(n) or not (win > 0 and win >= float(floor) * loss):
                break
            depth[i] = k + 1
        if got[i][2] is not None:
            heapq.heappush(pending, (got[i][2], i))
    return depth


def entries(bars: Dict[str, sc.Bars], cost: float = COST, book: Dict[str, Any] = BOOK,
            tape: Optional[list] = None, cache: Optional[dict] = None, since: int = 0) -> List[Dict[str, Any]]:
    """Every gated entry in the candles. `net` is None while it is still open.

    A book with "axis" or "relate" gets each entry's `nets`, the closes its Set had on that
    coin before it. `tape` collects every closed result of the book as
    (exit, set, coin, side, net, entry); Block is judged on the first five."""
    rows: Dict[tuple, List[tuple]] = {}
    lane = book["lane"]
    for sym, b in bars.items():
        # indicators are built once per coin and lane, then shared by every book
        ls = None if cache is None else cache.get((sym, lane))
        if ls is None:
            ls = sc.LaneSet(b, (lane,))
            if cache is not None:
                cache[(sym, lane)] = ls
        kind = book.get("signal")
        screen = book.get("screen")  # (source, name, mode, side): one screened config
        inds = (f"sig-{kind}",) if kind else (f"x:{screen[0]}:{screen[1]}#{book['ratio']:g}{book['trail']}",) if screen else book.get("inds") or INDICATIONS
        only_sets = book.get("only")
        if only_sets and not kind:
            inds = tuple(i for i in inds if any(n.startswith(f"{i}@") for n in only_sets))
        for ind in inds:
            if screen:
                if screen[0] == "own" and "+" in screen[1]:
                    ls.lanes[lane]._cache[f"sig:{screen[1]}"] = _combo(ls.lanes[lane], screen[1])
            elif "+" in ind:  # signals() reads the lane's cache first
                ls.lanes[lane]._cache[f"sig:{ind}"] = _combo(ls.lanes[lane], ind)
            modes = ("follow",) if kind else ("follow", "fade")
            if screen:
                modes = ("follow" if screen[2] > 0 else "fade",)
            for mode in modes:
                if screen:
                    source, name, way, only = screen
                    if source == "own":  # screened as: confirm the signal, then take its side or the other one
                        idx, d = ls.signals(sc.Stream(name, lane, "follow"), book["confirm"])
                        d = d * way
                    else:
                        import screen_book
                        key = (sym, "screen", source, name, lane)  # several exits share one signal
                        got = None if cache is None else cache.get(key)
                        if got is None:
                            got = screen_book.edges(sym, b, source, name, lane)
                            if cache is not None:
                                cache[key] = got
                        idx, d = got
                        d = d * way
                    idx, d = idx[d == only], d[d == only].astype(np.int8)
                elif kind:
                    idx, d = signal_edges(sym, b, kind)
                    idx, d = idx[d == book["side"]], d[d == book["side"]]
                else:
                    idx, d = ls.signals(sc.Stream(ind, lane, mode), book["confirm"])
                for step in book["steps"]:
                    trail = book["trail"] if step >= book.get("trail_from", TRAIL_MIN_STEP) else "off"
                    ratio = capped_ratio(book, step, cost)
                    spec = sc.exit_grid(lane, (step,), (ratio,), (trail,), 1)
                    if book.get("hold"):
                        spec = [sc.ExitSpec(step, ratio, trail, book["hold"])]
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
    per_coin = bool(book.get("per_coin"))  # each Set validated on each coin alone
    need = int(book.get("min", MIN_CLOSES))
    groups: Dict[tuple, List[tuple]] = {}
    for k, got in rows.items():
        for row in got:
            groups.setdefault(k + (row[1],) if per_coin else k, []).append(row)
    for (ind, mode, side, step, *_), got in groups.items():
        closed = sorted((x, n) for _, _, x, n, _ in got if x is not None)
        ex = np.array([x for x, _ in closed], dtype=np.int64)
        net = np.array([n for _, n in closed], dtype=np.float64)
        if only_sets and f"{ind}@{lane}m:{mode}|s{step}|{'L' if side > 0 else 'S'}" not in only_sets:
            continue
        # net gate: the relation (signal, mode, side, TP step over all coins) trades only while what it closed in
        # each window is positive. It is judged on every signal, ordered or not, so it comes back on its own.
        hours = book.get("net_hours") or ()
        cum = np.r_[0.0, np.cumsum(net)] if hours else None
        stages = book.get("stages") or ()
        passed = cascade(got, stages) if stages else None
        # Block, Relate and Axis are judged at the end of the stages: from the orders that passed them
        kept = [row for i, row in enumerate(got) if not stages or passed[i] >= len(stages)]
        if tape is not None:
            name = f"{ind}@{lane}m:{mode}|s{step}|{'L' if side > 0 else 'S'}"
            tape.extend((x, name, sym, side, n, t) for t, sym, x, n, _ in kept if x is not None)
        if stages:
            done = sorted((x, n) for _, _, x, n, _ in kept if x is not None)
            kept_ex = np.array([x for x, _ in done], dtype=np.int64)
            kept_net = np.array([n for _, n in done], dtype=np.float64)
        for row_i, (t, sym, x, n, price) in enumerate(got):
            if t < since:
                continue  # gated and collected only from here on
            if stages and passed[row_i] < len(stages):
                continue
            k = int(np.searchsorted(ex, t, side="right"))
            if k < need or (book.get("after_loss", True) and net[k - 1] > 0):
                continue
            # last-N lanes: parallel routes in, one passing window is enough. Each needs its full N closes of the
            # relation and a PF at or over its floor.
            gates = () if stages else book.get("last_lanes") or ()  # the stages replace the single gate
            ok = not gates
            for last, floor in gates:
                if k >= last:
                    v = net[k - last:k]
                    win, loss = float(v[v > 0].sum()), float(-v[v <= 0].sum())
                    if win >= floor * loss and win > 0:
                        ok = True
                        break
            for last, floor in book["windows"]:
                v = net[max(0, k - last):k]
                win, loss = float(v[v > 0].sum()), float(-v[v <= 0].sum())
                if not (win >= floor * loss and win > 0):
                    ok = False
                    break
            for h in hours:
                lo = int(np.searchsorted(ex, t - int(h * 3_600_000), side="right"))
                if not (k > lo and cum[k] - cum[lo] > 0):
                    ok = False
                    break
            if ok:
                out.append({"t": t, "symbol": sym, "set": f"{ind}@{lane}m:{mode}|s{step}|{'L' if side > 0 else 'S'}",
                            "side": side, "step": step, "exit": x, "net": n, "price": price,
                            "lane": lane, "ratio": capped_ratio(book, step, cost),
                            "trail": book["trail"] if step >= book.get("trail_from", TRAIL_MIN_STEP) else "off"})
                if book.get("hold"):
                    out[-1]["hold"] = book["hold"]
                if book.get("axis") or book.get("relate"):
                    j = int(np.searchsorted(kept_ex, t, side="right")) if stages else k
                    out[-1]["nets"] = (kept_net if stages else net)[max(0, j - 60):j].tolist()
    out.sort(key=lambda r: (r["t"], r["symbol"], r["set"]))
    return out


# Relate: after a loss a Set's next order on that coin is larger, 1.5x after
# one loss and 2x from two on. Its auto rule: only while the book's results
# that followed a loss read PF >= 1.5 over the newest 30, 100 and 200 (at
# least 30 of them). Replayed on 5m the raised orders then read PF 1.63 / 1.00
# / 1.35; at a floor of 1.27 they read 0.99 / 1.02 / 1.10.
RELATE_STEP, RELATE_MAX, RELATE_PF, RELATE_WINDOWS, RELATE_MIN = 0.5, 2.0, 1.5, (30, 100, 200), 30


def relate_record(tape: list) -> List[float]:
    """The book's results whose entry followed a loss of the same Set on the
    same coin, in close order. Only what was closed at the entry counts, the
    same view the live raise has. `tape` is the one `entries` collects."""
    closes: Dict[tuple, List[tuple]] = {}
    for row in tape:
        closes.setdefault((row[1], row[2]), []).append((row[0], row[5], row[4]))
    out: List[tuple] = []
    for got in closes.values():
        got.sort()
        exits = [x for x, _, _ in got]
        for x, entry, n in got:
            k = bisect.bisect_right(exits, entry)
            if k and got[k - 1][2] <= 0:
                out.append((x, n))
    return [n for _, n in sorted(out)]


def relate_mult(record: List[float], nets: List[float]) -> float:
    run = 0
    for n in reversed(nets):
        if n > 0:
            break
        run += 1
    if not run or len(record) < RELATE_MIN:
        return 1.0
    for last in RELATE_WINDOWS:
        tail = record[-last:]
        win, loss = sum(n for n in tail if n > 0), -sum(n for n in tail if n <= 0)
        if not (win > 0 and win >= RELATE_PF * loss):
            return 1.0
    return min(RELATE_MAX, 1.0 + RELATE_STEP * run)


def pf(rows: List[Dict[str, Any]]) -> float:
    win = sum(r["net"] for r in rows if r["net"] and r["net"] > 0)
    loss = -sum(r["net"] for r in rows if r["net"] and r["net"] <= 0)
    return win / loss if loss > 0 else 0.0
