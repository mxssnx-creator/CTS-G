"""Volume-shock Sets on hourly candles (owner 2026-12-24: "new sources ... high PF", "each stage its own Sets", "all lanes independent").

The signal: an hourly candle whose turnover is a multiple of its own 7-day mean closes out of a channel, out of a Bollinger band, or after a move of several standard
deviations. The trade follows it. Each Set is one signal x turnover multiple x stop distance x direction. Its stop trails from the entry on, once per completed
hourly candle; an outer target (+100 % long, 50 % short) and a time exit close what is left.

Stages. A Set's orders over all symbols form its Base tape. An order opened while the Base lane passes also enters the Main Set, one opened while the Main lane passes too
enters the Real Set, and so on: every stage judges the closed orders of its own Set only. A lane is a last-N window; on these signals the delivered PF rises when the window
was WEAK (`below`: PF under the bound) and falls when it was strong (measured on 80 symbols and two years, docs/verification/volume-shock-20261224.md), so the shipped lanes
ask for a weak window. `atLeast` lanes are the usual rule. A window that is not full gives no verdict, like the stage grid.

Block add (owner 2026-12-25: on by default). The first candle that closes `block.at` (1.5) stop distances in favour of an open Exec order adds `block.volume` (1) order's volume at
that close; the add has the order's stop, target and time exit. No stage reads it: the lanes judge the orders themselves.

One streaming path for the history, the simulator and the engine: `HourBook.step(hour, candles)` first closes and trails the open paper orders on that candle, then decides the
new ones at its close from orders that had closed on EARLIER candles. Pure Python, no clock, no I/O."""
from __future__ import annotations

import math
from collections import deque
from typing import Any, Deque, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

PREFIX = "hour-"
WARMUP = 721                     # candles a symbol needs before its first signal
KEEP = 900                       # candles kept per symbol
MEAN_N = 168                     # the turnover mean: the 7 days before the candle
SIGNALS: Tuple[Tuple[str, int, float], ...] = (
    *(("channel", k, 0.0) for k in (24, 48, 96, 168, 336, 720)),
    *(("boll", k, q) for k in (20, 50, 100, 200) for q in (2.5, 3.0)),
    *(("move", k, q) for k in (1, 3, 6, 24) for q in (2.0, 3.0, 5.0)),
)
STOPS: Dict[float, int] = {3.0: 240, 5.0: 480, 8.0: 720, 12.0: 720}      # trailing stop distance in percent: hours it may be held
TARGET = {1: 1.0, -1: 0.5}       # the outer exit, far beyond the trail: live needs a target order on the venue, so the rule has the same one
VOLUMES = (5.0, 8.0)
LANES: Tuple[Tuple[Tuple[int, float, bool], ...], ...] = (((30, 1.0, True),), ((15, 1.0, True),), ((15, 1.0, True),))
BLOCK = (1.5, 1)                 # the Block add of an Exec order: at so many stop distances in its favour, in volumes of the order
STAGE_NAMES = ("base", "main", "real", "exec")


class HourSet(NamedTuple):
    signal: int
    volume: float
    stop: float                  # percent
    hold: int                    # hours
    side: int

    @property
    def pack(self) -> str:
        kind, k, q = SIGNALS[self.signal]
        return f"{PREFIX}{kind}{k}" + (f"x{q:g}" if q else "")

    @property
    def id(self) -> str:
        return f"{self.pack}:{'L' if self.side > 0 else 'S'}:1h:v{self.volume:g}:tr{self.stop:g}"


class Order:
    __slots__ = ("set_i", "symbol", "entry_hour", "entry", "best", "level", "end", "stage", "add", "add_hour")

    def __init__(self, set_i: int, symbol: str, hour: int, price: float, stop: float, hold: int, stage: int) -> None:
        self.set_i, self.symbol, self.entry_hour, self.entry, self.best, self.level, self.end, self.stage = set_i, symbol, hour, price, 0.0, -stop, hour + hold, stage
        self.add_hour = -1
        self.add = 0.0                                                # the price of its Block add, 0 = none yet


class Closed(NamedTuple):
    set_i: int
    symbol: str
    entry_hour: int
    exit_hour: int
    net: float
    stage: int                   # how many stages had passed at the entry: 0 = a Base order only, 3 = also in the Exec tape
    reason: str
    add: Optional[float] = None  # the net result of its Block add per unit, None = none was made
    add_hour: int = -1


class _Lane:
    """One last-N window of one stage's Set: running sums over its newest n closed orders."""
    __slots__ = ("n", "bound", "below", "rows", "gain", "loss")

    def __init__(self, n: int, bound: float, below: bool) -> None:
        self.n, self.bound, self.below, self.rows, self.gain, self.loss = n, bound, below, deque(), 0.0, 0.0

    def push(self, net: float) -> None:
        self.rows.append(net)
        if len(self.rows) > self.n:
            self.rows.popleft()
        self.gain = math.fsum(x for x in self.rows if x > 0)
        self.loss = -math.fsum(x for x in self.rows if x < 0)

    def passes(self) -> bool:
        if len(self.rows) < self.n:
            return False
        weak = self.gain < self.bound * self.loss
        return weak if self.below else not weak and self.gain > 0


def lanes_of(raw: Any) -> Tuple[Tuple[Tuple[int, float, bool], ...], ...]:
    """[[{"n": 30, "below": 1.0}], [{"n": 15, "below": 1.0}, {"n": 20, "atLeast": 1.2}], ...]: the lanes of Base, Main, Real (a stage passes when any of its lanes does)."""
    if not isinstance(raw, (list, tuple)):
        return LANES
    out = []
    for stage in raw[:3]:
        lanes = []
        for lane in stage if isinstance(stage, (list, tuple)) else (stage,):
            if not isinstance(lane, dict):
                continue
            below = "below" in lane
            n, bound = lane.get("n"), lane.get("below") if below else lane.get("atLeast", 1.0)
            if type(n) is int and 1 <= n <= 500 and isinstance(bound, (int, float)) and not isinstance(bound, bool) and 0 < bound <= 10:
                lanes.append((n, float(bound), below))
        if not lanes:
            return LANES
        out.append(tuple(dict.fromkeys(lanes)))
    return tuple(out) or LANES


def hold_of(stop: float) -> int:
    return STOPS.get(stop) or min(720, int(round(96 * stop)))


def block_of(raw: Any) -> Tuple[float, int]:
    """(stop distances, volumes) of the Block add; absent = the default, false = (0, 0)."""
    if raw is False or isinstance(raw, dict) and raw.get("enabled") is False:
        return 0.0, 0
    cfg = raw if isinstance(raw, dict) else {}
    at, volume = cfg.get("at"), cfg.get("volume")
    return (float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and 0.25 <= at <= 10 else BLOCK[0]), (volume if type(volume) is int and 1 <= volume <= 3 else BLOCK[1])


def _numbers(raw: Any, default: Sequence[float], lo: float, hi: float) -> Tuple[float, ...]:
    if not isinstance(raw, (list, tuple)):
        return tuple(default)
    kept = sorted({float(v) for v in raw if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi})
    return tuple(kept) or tuple(default)


class HourBook:
    def __init__(self, raw: Any = None, cost: float = 0.0012) -> None:
        cfg = raw if isinstance(raw, dict) else {}
        self.enabled = cfg.get("enabled") is True
        self.cost = float(cost)
        self.target = {1: math.inf, -1: math.inf} if cfg.get("target") is False else dict(TARGET)
        self.volumes = _numbers(cfg.get("volumes"), VOLUMES, 1.0, 100.0)
        stops = _numbers(cfg.get("stops"), tuple(STOPS), 0.5, 30.0)
        off = {str(p) for p in cfg.get("signalsOff") or () if isinstance(p, str)} if isinstance(cfg.get("signalsOff"), (list, tuple)) else set()
        self.lanes = lanes_of(cfg.get("lanes"))
        self.block = block_of(cfg.get("block"))
        self.sets: List[HourSet] = [s for i in range(len(SIGNALS)) for v in self.volumes for x in stops for side in (1, -1)
                                    for s in (HourSet(i, v, x, hold_of(x), side),) if s.pack not in off and f"{s.pack}:{s.id.split(':')[1]}" not in off]
        self.by_id = {s.id: i for i, s in enumerate(self.sets)}
        self._of: Dict[Tuple[int, int], List[int]] = {}
        for i, s in enumerate(self.sets):
            self._of.setdefault((s.signal, s.side), []).append(i)
        self._signals = sorted({s.signal for s in self.sets})
        self.hour = -1
        self.bars: Dict[str, Tuple[List[float], ...]] = {}            # symbol -> open, high, low, close, turnover (newest KEEP candles)
        self.count: Dict[str, int] = {}
        self.last: Dict[str, int] = {}                                 # the newest candle's hour per symbol
        self._open: Dict[str, Dict[int, Order]] = {}
        self._stage: List[List[List[_Lane]]] = [[[_Lane(*lane) for lane in stage] for stage in self.lanes] for _ in self.sets]
        self.totals: List[List[List[float]]] = [[[0, 0.0, 0.0] for _ in range(len(self.lanes) + 1)] for _ in self.sets]      # per Set and stage tape: orders, gains, losses
        self.adds: List[Order] = []                                   # the orders whose Block add opens at the newest candle's close
        self.added = [0, 0.0, 0.0]                                    # closed adds, their gains and losses (in volumes of an order)
        self.hours = [0, 0]                                           # hours in which Exec orders closed, and those with a positive sum

    # ---- signals ----------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _direction(signal: int, bars: Tuple[List[float], ...], at: int, sd: Dict[int, float]) -> int:
        """The state of one signal at candle `at` (an index into the kept candles)."""
        kind, k, q = SIGNALS[signal]
        _, high, low, close, _ = bars
        c = close[at]
        if kind == "channel":
            return 1 if c > max(high[at - k:at]) else -1 if c < min(low[at - k:at]) else 0
        if kind == "boll":
            w = close[at - k + 1:at + 1]
            mean = math.fsum(w) / k
            z = (c - mean) / math.sqrt(max(math.fsum((x - mean) ** 2 for x in w) / k, 1e-18))
        else:
            if at not in sd:
                w = close[at - 720:at + 1]
                r = [math.log(b / a) for a, b in zip(w, w[1:])]
                mean = math.fsum(r) / 720
                sd[at] = math.sqrt(max(math.fsum((x - mean) ** 2 for x in r) / 720, 1e-18))
            z = math.log(c / close[at - k]) / (sd[at] * math.sqrt(k))
        return 1 if z > q else -1 if z < -q else 0

    def _entries(self, symbol: str) -> List[int]:
        """The Sets whose signal starts on the symbol's newest candle."""
        bars, n = self.bars[symbol], self.count[symbol]
        if n <= WARMUP:
            return []
        turn = bars[4]
        mean = math.fsum(turn[-MEAN_N - 1:-1]) / MEAN_N
        ratio = turn[-1] / mean if mean > 1e-9 else 0.0
        if ratio <= self.volumes[0]:
            return []
        at, sd, out = len(turn) - 1, {}, []
        for signal in self._signals:
            d = self._direction(signal, bars, at, sd)
            if d and d != self._direction(signal, bars, at - 1, sd):
                out += [i for i in self._of.get((signal, d), ()) if ratio > self.sets[i].volume]
        return out

    # ---- stages -----------------------------------------------------------------------------------------------------------------
    def passed(self, set_i: int) -> int:
        """How many stages the Set passes now, in order (each judged on its own Set's closed orders)."""
        done = 0
        for lanes in self._stage[set_i]:
            if not any(lane.passes() for lane in lanes):
                break
            done += 1
        return done

    def _book(self, row: Closed) -> None:
        stages, totals = self._stage[row.set_i], self.totals[row.set_i]
        for level in range(row.stage + 1):
            if level < len(stages):
                for lane in stages[level]:
                    lane.push(row.net)
            t = totals[level]
            t[0] += 1
            t[1 if row.net > 0 else 2] += abs(row.net)

    # ---- one hour ---------------------------------------------------------------------------------------------------------------
    def step(self, hour: int, candles: Dict[str, Sequence[float]], enter: Optional[Set[str]] = None) -> Tuple[List[Order], List[Closed]]:
        """One completed hourly candle of every symbol, [open, high, low, close, volume]. Returns the orders that open at its close and those that closed inside it.
        `enter` limits the entries (a symbol that left the universe only finishes the orders it has)."""
        if hour <= self.hour:
            return [], []
        closed: List[Closed] = []
        adds: List[Order] = []
        names = sorted(candles)
        for symbol in names:
            o, h, l, c, v = (float(x) for x in candles[symbol][:5])
            held = self.bars.setdefault(symbol, ([], [], [], [], []))
            for column, x in zip(held, (o, h, l, c, c * v)):
                column.append(x)
                if len(column) > KEEP + 200:
                    del column[:-KEEP]
            self.count[symbol] = self.count.get(symbol, 0) + 1
            book = self._open.get(symbol)
            if not book:
                continue
            up, down, first = h, l, o
            for i in list(book):
                row = book[i]
                s = self.sets[i]
                e = row.entry
                worst, best = (down / e - 1, up / e - 1) if s.side > 0 else (1 - up / e, 1 - down / e)
                if worst <= row.level:
                    gross, reason = min(row.level, s.side * (first / e - 1)), "sl"
                elif best >= self.target[s.side]:
                    gross, reason = self.target[s.side], "tp"
                elif hour >= row.end:
                    gross, reason = s.side * (c / e - 1), "time"
                else:
                    if best > row.best:
                        row.best = best
                        row.level = max(row.level, best - s.stop / 100)
                    ahead = s.side * (c / e - 1)
                    if (not row.add and self.block[1] and row.stage >= len(self.lanes) and ahead >= self.block[0] * s.stop / 100 and ahead > row.level
                            and (enter is None or symbol in enter)):
                        row.add, row.add_hour = c, hour
                        adds.append(row)
                    continue
                del book[i]
                add = s.side * (e * (1 + s.side * gross) / row.add - 1) - self.cost if row.add else None
                closed.append(Closed(i, symbol, row.entry_hour, hour, gross - self.cost, row.stage, reason, add, row.add_hour))
        busy = {(row.symbol, row.set_i) for row in closed}
        opened: List[Order] = []
        for symbol in names:
            self.last[symbol] = hour
            for i in self._entries(symbol) if enter is None or symbol in enter else ():
                book = self._open.setdefault(symbol, {})
                if i in book or (symbol, i) in busy:                  # one position per Set and symbol; the candle that closed one opens none
                    continue
                s = self.sets[i]
                row = book[i] = Order(i, symbol, hour, self.bars[symbol][3][-1], s.stop / 100, s.hold, self.passed(i))
                opened.append(row)
        for row in closed:                                            # booked after the entries: a verdict reads only what closed on an earlier candle
            self._book(row)
        self.adds = adds
        more = [self.block[1] * row.add for row in closed if row.add is not None]
        self.added[0] += len(more)
        self.added[1] += math.fsum(x for x in more if x > 0)
        self.added[2] -= math.fsum(x for x in more if x < 0)
        done = [row.net for row in closed if row.stage >= len(self.lanes)] + more
        if done:
            self.hours[0] += 1
            self.hours[1] += math.fsum(done) > 0
        self.hour = hour
        return opened, closed

    def executable(self, opened: Iterable[Order]) -> List[Order]:
        """The orders live mirrors: opened while every stage passed."""
        return [row for row in opened if row.stage >= len(self.lanes)]

    def seed(self, symbol: str, rows: Sequence[Sequence[float]]) -> None:
        """The candles before the next step, [hour, open, high, low, close, volume], of a symbol that joins late or missed hours. Its open orders stay."""
        rows = rows[-KEEP:]
        self.bars[symbol] = tuple([float(r[k]) for r in rows] for k in (1, 2, 3, 4)) + ([float(r[4]) * float(r[5]) for r in rows],)
        self.count[symbol] = len(rows)
        self.last[symbol] = int(rows[-1][0]) if rows else -1

    def holds(self, symbol: str) -> bool:
        return bool(self._open.get(symbol))

    def forget(self, symbol: str) -> None:
        """A symbol left the universe: its open paper orders end without a result and its candles go."""
        for table in (self.bars, self.count, self.last, self._open):
            table.pop(symbol, None)

    # ---- figures ----------------------------------------------------------------------------------------------------------------
    def report(self) -> Dict[str, Any]:
        """Per stage: the Sets that hold orders, those passing now, the orders and the PF they delivered (all orders of the stage's Sets, gains over losses)."""
        def figures(rows: Iterable[Sequence[float]]) -> Dict[str, Any]:
            rows = [r for r in rows if r[0]]
            gain, loss = math.fsum(r[1] for r in rows), math.fsum(r[2] for r in rows)
            return {"sets": len(rows), "orders": int(sum(r[0] for r in rows)), "pf": round(gain / loss, 3) if loss > 0 else (99.0 if gain > 0 else 0.0)}
        now = [self.passed(i) for i in range(len(self.sets))]
        out = {"sets": len(self.sets), "symbols": len(self.bars), "hour": self.hour, "stages": []}
        for level in range(len(self.lanes) + 1):
            name = STAGE_NAMES[level] if level < len(self.lanes) else STAGE_NAMES[3]
            row = {"stage": name, **figures(t[level] for t in self.totals)}
            if level < len(self.lanes):
                row["passing"] = sum(1 for p in now if p > level)
                row["lanes"] = [f"last {n} PF {'<' if below else '>='} {bound:g}" for n, bound, below in self.lanes[level]]
            out["stages"].append(row)
        packs: Dict[str, List[List[float]]] = {}
        for s, t in zip(self.sets, self.totals):
            packs.setdefault(f"{s.pack}:{'L' if s.side > 0 else 'S'}", []).append(t[-1])
        out["packs"] = {k: figures(v) for k, v in packs.items()}
        out["hours"], out["hoursPositive"] = self.hours
        if self.block[1]:
            n, gain, loss = self.added
            out["block"] = {"at": self.block[0], "volume": self.block[1], **figures([self.added]), "with": figures([t[-1] for t in self.totals] + [[0.5, gain, loss]])["pf"]}
            out["block"]["adds"] = out["block"].pop("orders")
            out["block"].pop("sets")
        out["open"] = sum(len(b) for b in self._open.values())
        return out


def hourly(rows: Sequence[Sequence[float]]) -> List[List[float]]:
    """Venue rows [ms, open, high, low, close, volume] as [hour, open, high, low, close, volume], sorted, one per hour; a missing hour is flat at the close before it."""
    by = {int(r[0]) // 3600000: r for r in rows if len(r) >= 6 and float(r[4]) > 0}
    out: List[List[float]] = []
    for hour in range(min(by), max(by) + 1) if by else ():
        r = by.get(hour)
        if r is not None:
            out.append([hour, *(float(x) for x in r[1:6])])
        else:
            c = out[-1][4]
            out.append([hour, c, c, c, c, 0.0])
    return out


def stop_price(entry: float, side: int, stop_pct: float, bars: Tuple[List[float], ...], candles: int) -> float:
    """Where the rule's stop stands after the newest `candles` completed hours since the entry (the live position's own entry price)."""
    best = 0.0
    if candles > 0 and entry > 0:
        best = max(0.0, max(bars[1][-candles:]) / entry - 1 if side > 0 else 1 - min(bars[2][-candles:]) / entry)
    return entry * (1 + side * (best - stop_pct / 100))


def replay(book: HourBook, history: Dict[str, Sequence[Sequence[float]]], until: Optional[int] = None) -> Tuple[List[Order], List[Closed]]:
    """Feeds complete hourly histories hour by hour, all symbols together."""
    at = {s: {int(r[0]): r[1:6] for r in rows} for s, rows in history.items() if rows}
    if not at:
        return [], []
    first, last = min(min(v) for v in at.values()), max(max(v) for v in at.values())
    opened: List[Order] = []
    closed: List[Closed] = []
    for hour in range(max(first, book.hour + 1), min(last, until if until is not None else last) + 1):
        o, c = book.step(hour, {s: v[hour] for s, v in at.items() if hour in v})
        opened += o
        closed += c
    return opened, closed
