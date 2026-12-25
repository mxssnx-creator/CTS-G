"""Runs the volume-shock Sets (hour_book) live: hourly candles from the venue, one step per completed hour, and the Exec orders of that hour for the mirror.

Nothing here decides anything the replay would not: the history, the hours missed while the engine was down and the live hour all go through HourBook.step. Orders of Sets that
share symbol, direction, entry hour and stop distance have the same entry, stop, target and time exit, so live opens them as ONE position with the volume of all of them
(`Bundle`); 18,533 orders of the reference are that way about a third as many positions.

Candles are kept on disk per symbol (six doubles a row), so a restart asks the venue only for the hours it lacks. Own thread; the trading loop only reads `due` and `bars`."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from array import array
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

import hour_book as hb

PATH = "/openApi/swap/v2/quote/klines"
PAGE = 1000
HISTORY_H = 730 * 24
FRESH_S = 600.0                  # an entry may still open this long after its hour closed: a position with its stop and target takes the venue 3 s, the fullest hour of two years had 152
SETTLE_S = 4.0                   # the venue finishes the candle
GIVE_UP_S = 90.0                 # a symbol whose candle has not come by then misses the hour and is seeded again on the next one
ID = re.compile(r"^hour:([LS]):1h:d([0-9.]+)(b?):@(\d+)$")      # b: the Block add of the orders that opened at that hour


class Bundle(NamedTuple):
    set_id: str
    symbol: str
    side: int
    stop: float
    hold: int
    hour: int
    sets: Tuple[str, ...]
    at: int = -1                 # an add: the hour at whose close it opens


def bundle_id(side: int, stop: float, hour: int, add: bool = False) -> str:
    return f"hour:{'L' if side > 0 else 'S'}:1h:d{stop:g}{'b' if add else ''}:@{hour}"


def is_add(set_id: Any) -> bool:
    m = ID.match(str(set_id or ""))
    return bool(m and m.group(3))


def is_hour(set_id: Any) -> bool:
    return str(set_id or "").startswith("hour:")


def parse(set_id: str) -> Optional[Tuple[int, float, int, int]]:
    """side, stop in percent, hold in hours, entry hour."""
    m = ID.match(str(set_id or ""))
    if not m:
        return None
    stop = float(m.group(2))
    return (1 if m.group(1) == "L" else -1), stop, hb.hold_of(stop), int(m.group(4))


def state_of(set_id: str, make: Callable[..., Any], sets: Tuple[str, ...] = ()) -> Any:
    """The Set object the order path reads (stop, target, hold, volume): a base-kind Set, its trailing is `HourLive.stop`."""
    got = parse(set_id)
    if got is None:
        return None
    side, stop, hold, hour = got
    st = make(id=set_id, pack="hour", tf="1h", sl_ratio=1.0, trail_key="", trail_arm=0.0, trail_give=0.0, price_sl_pct=stop)
    st.side, st.kind, st.step, st.tp_pct, st.hold_bars, st.idx = side, "base", 0, hb.TARGET[side], hold * 60, hour % 36 ** 4
    st.exec_ends = tuple(sets)
    return st


MARKET = "https://open-api.bingx.com"


def market_fetch(batch: List[Tuple[str, Dict[str, Any]]]) -> List[Tuple[str, Dict[str, Any], Dict[str, Any]]]:
    """The real market's public candles, no key sent. The demo venue has its own candles (0 of 199 hours equal on four symbols, turnover 0.2x to 3.5x), and these Sets read the turnover."""
    def one(item):
        path, extra = item
        try:
            with urllib.request.urlopen(f"{MARKET}{path}?{urllib.parse.urlencode(extra)}", timeout=15) as answer:
                return path, extra, json.loads(answer.read().decode())
        except Exception as exc:
            return path, extra, {"error": True, "msg": str(exc)[:120]}
    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(one, batch))


def rows_of(data: Any) -> Dict[int, List[float]]:
    out = {}
    for r in data if isinstance(data, list) else ():
        try:
            row = [r[k] for k in ("time", "open", "high", "low", "close", "volume")] if isinstance(r, dict) else list(r[:6])
            hour, prices = int(float(row[0])) // 3600000, [float(x) for x in row[1:6]]
        except (TypeError, ValueError, KeyError, IndexError):
            continue
        if min(prices[:4]) > 0 and prices[4] >= 0:
            out[hour] = prices
    return out


class HourLive:
    def __init__(self, folder: str, fetch: Callable[[List[Tuple[str, Dict[str, Any]]]], List[Tuple[str, Dict[str, Any], Dict[str, Any]]]], log: Callable[..., None] = lambda *a, **k: None,
                 history_h: int = HISTORY_H, pause: Callable[[float], None] = time.sleep) -> None:
        self.folder, self.fetch, self.log, self.history_h, self.pause = folder, fetch, log, history_h, pause
        self.key: Any = None
        self.book = hb.HourBook()
        self.ready = False
        self.phase = "off"
        self.due: Dict[Tuple[str, str], Bundle] = {}
        self.taken: set = set()
        self._report: Dict[str, Any] = {}
        self._lock = threading.Lock()

    # ---- configuration ------------------------------------------------------------------------------------------------------------
    def configure(self, raw: Any, cost: float) -> None:
        key = repr((raw if isinstance(raw, dict) else None, round(float(cost), 8)))
        if key != self.key:
            with self._lock:
                self.key, self.book, self.ready, self.due = key, hb.HourBook(raw, cost), False, {}
                self.phase, self._report = ("history" if self.book.enabled else "off"), {}

    # ---- candles ------------------------------------------------------------------------------------------------------------------
    def _file(self, symbol: str) -> str:
        return os.path.join(self.folder, re.sub(r"[^A-Za-z0-9_-]", "_", symbol) + ".h1")

    def _load(self, symbol: str) -> List[List[float]]:
        flat = array("d")
        try:
            with open(self._file(symbol), "rb") as f:
                flat.frombytes(f.read())
        except (OSError, ValueError):
            return []
        rows = [[int(flat[i]), *flat[i + 1:i + 6]] for i in range(0, len(flat) - 5, 6)]
        good = len(flat) % 6 == 0 and all(b[0] == a[0] + 1 for a, b in zip(rows, rows[1:]))
        return rows if good else []                                        # a torn file is fetched again

    def _save(self, symbol: str, rows: Sequence[Sequence[float]]) -> None:
        os.makedirs(self.folder, exist_ok=True)
        path = self._file(symbol)
        with open(path + ".tmp", "wb") as f:
            f.write(array("d", [float(x) for r in rows for x in r]).tobytes())
        os.replace(path + ".tmp", path)

    def _append(self, symbol: str, new: Dict[int, List[float]], last: int) -> None:
        """The new hours behind the file's newest row, read alone: rewriting two years of 80 symbols took seconds of every hour."""
        try:
            with open(self._file(symbol), "r+b") as f:
                if f.seek(0, os.SEEK_END) % 48 or f.tell() == 0:
                    return
                f.seek(-48, os.SEEK_END)
                row = array("d", f.read(48))
                rows = self._join([[int(row[0]), *row[1:]]], new, last)[1:]
                f.write(array("d", [float(x) for r in rows for x in r]).tobytes())
        except OSError:
            return

    def _ask(self, wants: Dict[str, Tuple[int, int]]) -> Dict[str, Dict[int, List[float]]]:
        """Completed candles first..last (hours) of each symbol; a symbol with a refused page is absent."""
        requests = []
        for symbol, (first, last) in wants.items():
            for a in range(first, last + 1, PAGE):
                b = min(last, a + PAGE - 1)
                requests.append((PATH, {"symbol": symbol, "interval": "1h", "limit": str(b - a + 1), "startTime": str(a * 3600000), "endTime": str((b + 1) * 3600000 - 1)}))
        got: Dict[str, Dict[int, List[float]]] = {s: {} for s in wants}
        answered: Dict[str, int] = {}
        for i in range(0, len(requests), 6):
            for _, extra, body in self.fetch(requests[i:i + 6]):
                if isinstance(body, dict) and not body.get("error") and body.get("code") in (None, 0, "0") and isinstance(body.get("data"), list):
                    s = str(extra["symbol"])
                    first, last = wants[s]
                    got[s].update({h: r for h, r in rows_of(body["data"]).items() if first <= h <= last})
                    answered[s] = answered.get(s, 0) + 1
            if len(requests) > 6:
                self.pause(0.5)
        return {s: got[s] for s, (a, b) in wants.items() if answered.get(s, 0) == len(range(a, b + 1, PAGE))}

    @staticmethod
    def _join(rows: List[List[float]], new: Dict[int, List[float]], last: int) -> List[List[float]]:
        """Rows extended through `last`; an hour without a trade is flat at the close before it."""
        if not rows:
            if not new:
                return []
            rows = [[min(new), *new[min(new)]]]
        rows = list(rows)
        for hour in range(rows[-1][0] + 1, last + 1):
            c = rows[-1][4]
            rows.append([hour, *(new.get(hour) or (c, c, c, c, 0.0))])
        return rows

    def _history(self, symbols: Sequence[str], last: int) -> Dict[str, List[List[float]]]:
        """Each symbol's complete rows through `last`: the file, and from the venue what it lacks. A symbol whose newest candle is missing is left out."""
        out = {}
        for i in range(0, len(symbols), 4):
            part, wants = {}, {}
            for s in symbols[i:i + 4]:
                rows = [r for r in self._load(s) if r[0] <= last]          # the whole file: a later start would read other stage histories than the run before it
                part[s] = rows
                if not rows or rows[-1][0] < last:
                    wants[s] = (rows[-1][0] + 1 if rows else last - self.history_h + 1, last)
            got = self._ask(wants) if wants else {}
            for s, rows in part.items():
                if s in wants:
                    if last not in got.get(s, {}):
                        continue
                    rows = self._join(rows, got[s], last)
                    self._save(s, rows)
                out[s] = rows
            self.phase = f"history {min(i + 4, len(symbols))}/{len(symbols)}"
        return out

    # ---- one pass -----------------------------------------------------------------------------------------------------------------
    def tick(self, symbols: Sequence[str], now: Optional[float] = None) -> bool:
        """Brings the book to the last completed hour. True when it stepped."""
        now = time.time() if now is None else now
        book, last = self.book, int(now // 3600) - 1
        if not book.enabled or now - (last + 1) * 3600 < SETTLE_S or self.ready and book.hour >= last:
            return False
        universe = list(dict.fromkeys(symbols))
        if not universe:
            return False
        if not self.ready:
            history = self._history(universe, last)
            if len(history) * 2 < len(universe):                           # most requests failed: again on the next pass, never a book of a few symbols
                self.phase = "history: venue answers missing"
                return False
            self.phase = "replay"
            at = {s: {r[0]: r[1:] for r in rows} for s, rows in history.items() if rows}
            del history
            for hour in range(min(min(v) for v in at.values()), last + 1):
                if book is not self.book:
                    return False
                opened, _ = book.step(hour, {s: v.pop(hour) for s, v in at.items() if hour in v})
                if hour % 4 == 0:
                    self.pause(0)
        else:
            follow = universe + [s for s in book.bars if s not in set(universe) and book.holds(s)]
            for s in [s for s in book.bars if s not in set(follow)]:
                book.forget(s)
            known = {s: book.last.get(s, -1) for s in follow}
            behind = [s for s in follow if known[s] != book.hour]
            wants = {s: (book.hour + 1, last) for s in follow if s not in behind}
            got: Dict[str, Dict[int, List[float]]] = {}
            while True:
                got.update({s: r for s, r in self._ask({s: w for s, w in wants.items() if s not in got}).items() if last in r})
                if len(got) == len(wants) or time.time() - (last + 1) * 3600 > GIVE_UP_S:
                    break
                self.pause(2.0)
            opened = []
            for hour in range(book.hour + 1, last + 1):
                if book is not self.book:
                    return False
                candles = {}
                for s, rows in got.items():
                    c = book.bars[s][3][-1]
                    candles[s] = rows.get(hour) or (c, c, c, c, 0.0)
                opened, _ = book.step(hour, candles, enter=set(universe))
            for s, rows in got.items():
                self._append(s, rows, last)
        with self._lock:
            if book is not self.book:
                return False
            self.due = {(b.symbol, b.set_id): b for b in self.bundles(opened) + self.add_bundles()} if now - (last + 1) * 3600 <= FRESH_S else {}
            self.taken.clear()
            self.ready, self.phase, self._report = True, "live", book.report()
        late = [s for s in universe if book.last.get(s) != last]            # joined the universe, or missed an hour: from the next candle on it takes part
        if late:
            for s, rows in self._history(late, last).items():
                book.seed(s, rows)
            self.phase = "live"
        return True

    def bundles(self, opened: Sequence[hb.Order]) -> List[Bundle]:
        groups: Dict[Tuple[str, int, float, int], List[str]] = {}
        for row in self.book.executable(opened):
            s = self.book.sets[row.set_i]
            groups.setdefault((row.symbol, s.side, s.stop, row.entry_hour), []).append(s.id)
        return [Bundle(bundle_id(side, stop, hour), symbol, side, stop, hb.hold_of(stop), hour, tuple(ids)) for (symbol, side, stop, hour), ids in sorted(groups.items())]

    def add_bundles(self) -> List[Bundle]:
        """The Block adds at the newest candle's close, as positions of their own beside the ones they follow."""
        book, groups = self.book, {}
        for row in book.adds:
            s = book.sets[row.set_i]
            groups.setdefault((row.symbol, s.side, s.stop, row.entry_hour), []).extend([s.id] * book.block[1])
        return [Bundle(bundle_id(side, stop, hour, True), symbol, side, stop, hb.hold_of(stop), hour, tuple(ids), book.hour) for (symbol, side, stop, hour), ids in sorted(groups.items())]

    # ---- what the trader reads ------------------------------------------------------------------------------------------------------
    def candidates(self, now: float) -> List[Bundle]:
        with self._lock:
            return [b for key, b in self.due.items() if key not in self.taken and now - (max(b.hour, b.at) + 1) * 3600 <= FRESH_S]

    def take(self, symbol: str, set_id: str) -> None:
        self.taken.add((symbol, set_id))

    def sets_of(self, symbol: str, set_id: str) -> Tuple[str, ...]:
        b = self.due.get((symbol, set_id))
        return b.sets if b else ()

    def stop(self, symbol: str, set_id: str, entry: float) -> Optional[Tuple[int, float]]:
        """(newest completed hour, where the stop stands now) of a live position, from its own entry price; None while the symbol's candles are not up to date."""
        got, book = parse(set_id), self.book
        with self._lock:
            bars = book.bars.get(symbol)
            if got is None or not self.ready or not bars or book.last.get(symbol) != book.hour or entry <= 0:
                return None
            side, stop, _, hour = got
            if is_add(set_id):                                             # an add hangs on the entry of the orders it follows, not on its own
                entry = self._parent(bars, hour)
                if not entry:
                    return None
            return book.hour, hb.stop_price(entry, side, stop, bars, min(book.hour - hour, len(bars[0])))

    def _parent(self, bars: Tuple[List[float], ...], hour: int) -> float:
        ago = self.book.hour - hour
        return bars[3][-1 - ago] if 0 <= ago < len(bars[3]) else 0.0

    def goal(self, symbol: str, set_id: str) -> Optional[float]:
        """Where an add takes its profit: the target of the orders it follows."""
        got = parse(set_id)
        with self._lock:
            bars = self.book.bars.get(symbol)
            if got is None or not is_add(set_id) or not self.ready or not bars:
                return None
            entry, reach = self._parent(bars, got[3]), self.book.target[got[0]]
            return entry * (1 + got[0] * reach) if entry and reach < 1e9 else None

    def report(self) -> Dict[str, Any]:
        with self._lock:
            return {"enabled": self.book.enabled, "phase": self.phase, "due": len(self.due), "taken": len(self.taken), **self._report}
