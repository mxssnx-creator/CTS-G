"""Runs the volume-shock Sets (hour_book) live: hourly candles from the venue, one step per completed hour, and the Exec orders of that hour for the mirror.

Nothing here decides anything the replay would not: the history, the hours missed while the engine was down and the live hour all go through HourBook.step. Orders of Sets that
share symbol, direction, entry hour and stop distance have the same entry, stop, target and time exit, so live opens them as ONE position with the volume of all of them
(`Bundle`); 18,533 orders of the reference are that way about a third as many positions.

Candles are kept on disk per symbol (six doubles a row), so a restart asks the venue only for the hours it lacks. Own thread; the trading loop only reads `due` and `bars`."""
from __future__ import annotations

import functools
import hashlib
import http.client
import json
import math
import os
import pickle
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
FRAME_HISTORY = {-10: 1, 1: 14, 3: 30, 5: 35, 15: 88, 30: 365}      # days: what the venue still gives of each length
ADDS_FIRST = 400                 # turns the entries of a ten-second candle stand behind its Block adds
FLASH_FRESH_S = 20.0             # an entry of the 10-second frame: ten seconds late it still held on every period, later it was not measured
FRESH_S = 600.0                  # an entry may still open this long after its hour closed: a position with its stop and target takes the venue 3 s, the fullest hour of two years had 152
SETTLE_S = 2.0                   # the venue finishes the candle
STATE_S = 900.0                  # the finished book is kept on disk this often: a start goes on from it instead of replaying days of candles for minutes
GIVE_UP_S = 90.0                 # a symbol whose candle has not come by then misses the hour and is seeded again on the next one
ID = re.compile(r"^hour:([LS]):(1h|\d+[ms]):d([0-9.]+)(?:t([0-9.]+)(?:r([0-9.]+)|k([0-9.]+)_([0-9.]+))?)?(?:h(\d+))?(?:p([0-9.]+))?(b-?[0-9.]*)?:@(\d+)$")      # h: hours it may be held when the frame sets them, d: stop, t: a fixed target (none = the stop trails), r: it does not close there, its stop follows from there on at this distance, k: once so far ahead its stop stands at the second number, b: the Block add of the orders that opened at that hour (b1.5: of the Auto size 1.5)


class Bundle(NamedTuple):
    set_id: str
    symbol: str
    side: int
    stop: float
    hold: int
    hour: int
    sets: Tuple[str, ...]
    at: int = -1                 # an add: the hour at whose close it opens
    tf: int = 60
    volume: float = 0.0          # in volumes of one order; more than the number of `sets` when Relate raised some of them


class Id(NamedTuple):
    side: int
    stop: float                  # percent
    hold: int                    # candles
    hour: int                    # the entry candle
    tf: int                      # minutes a candle, under 0 seconds
    target: float                # percent, 0 = the stop trails
    add: bool
    move: Tuple[float, ...] = ()      # HourBook.move: (give,) or (from, at), percent
    out: float = 0.0             # percent from its own price: the part of a trailing order, or of its add, that leaves there (`half`)

    @property
    def closes(self) -> bool:
        """It leaves at its target; else only its stop, or the time, closes it."""
        return self.out > 0 or self.target > 0 and len(self.move) != 1


def bundle_id(side: int, stop: float, hour: int, add: Any = False, tf: int = 60, target: float = 0.0, hours: int = 0, move: Tuple[float, ...] = (), out: float = 0.0) -> str:
    return f"hour:{'L' if side > 0 else 'S'}:{hb.label(tf)}:d{stop:g}{f't{target:g}' if target else ''}{f'r{move[0]:g}' if target and len(move) == 1 else f'k{move[0]:g}_{move[1]:g}' if target and move else ''}{f'h{hours}' if hours else ''}{f'p{out:g}' if out else ''}{'b' if add is True else f'b{add:g}' if add else ''}:@{hour}"


def portions(volumes: Sequence[float], lots: int, least: int) -> List[int]:
    """An order of so many lots as its parts, the early ones first and what trails on last: together exactly the order. Each is rounded with what the ones before it left over, never on its own, and a part under the
    smallest order of the venue (`least` lots) leaves with the next one; when nothing later can take it, with the largest. An order that is smaller than that altogether stays one part."""
    whole, done, out, left = math.fsum(volumes), 0.0, [], lots
    for k, v in enumerate(volumes):
        done += v
        upto = lots if k == len(volumes) - 1 else int(math.floor(lots * done / whole + 0.5)) if whole > 0 else 0
        take = upto - (lots - left)
        out.append(take if take >= least else 0)
        left -= out[-1]
    if left:                                                           # the last part is too small by itself
        out[max(range(len(out)), key=lambda k: (out[k], volumes[k]))] += left
    return out


def is_add(set_id: Any) -> bool:
    got = parse(set_id)
    return bool(got and got.add)


def add_size(set_id: Any) -> str:
    """Which add it is, as its name says it ("b0.5", "b-0.25"); empty for an order."""
    m = ID.match(str(set_id or ""))
    return m.group(10) or "" if m else ""


def is_hour(set_id: Any) -> bool:
    return str(set_id or "").startswith("hour:")


def ten_seconds(set_id: Any) -> bool:
    return str(set_id or "").startswith(("hour:L:10s:", "hour:S:10s:"))


def quick(set_id: Any) -> bool:
    """An order whose stop may be reached within its first seconds as its replay has it: those of the 10-second frame, and those that run on from their target (`rebound`)."""
    got = parse(set_id)
    return ten_seconds(set_id) or bool(got and got.tf > 0 and len(got.move) == 1)


def parse(set_id: Any) -> Optional[Id]:
    return _parsed(str(set_id or ""))


@functools.lru_cache(maxsize=8192)
def _parsed(name: str) -> Optional[Id]:                               # asked several times a pass for every open position
    m = ID.match(name)
    if not m:
        return None
    stop, tf = float(m.group(3)), 60 if m.group(2) == "1h" else int(m.group(2)[:-1]) * (-1 if m.group(2)[-1] == "s" else 1)
    move = (float(m.group(5)),) if m.group(5) else (float(m.group(6)), float(m.group(7))) if m.group(6) else ()
    return Id(1 if m.group(1) == "L" else -1, stop, int(m.group(8)) * 60 // tf if m.group(8) else hb.hold_of(stop, tf), int(m.group(11)), tf, float(m.group(4) or 0), bool(m.group(10)), move, float(m.group(9) or 0))


def state_of(set_id: str, make: Callable[..., Any], sets: Tuple[str, ...] = ()) -> Any:
    """The Set object the order path reads (stop, target, hold, volume): a base-kind Set, its trailing is `HourLive.stop`."""
    got = parse(set_id)
    if got is None:
        return None
    side, stop, hold, hour, tf, target = got[:6]
    st = make(id=set_id, pack="hour", tf=hb.label(tf), sl_ratio=1.0, trail_key="", trail_arm=0.0, trail_give=0.0, price_sl_pct=stop)
    st.side, st.kind, st.step, st.tp_pct, st.hold_bars, st.idx = side, "base", 0, got.out / 100 or (target if got.closes else 0) / 100 or hb.TARGET[side], hold * hb.seconds(tf) // 60, hour % 36 ** 4
    st.exec_ends = tuple(sets)
    return st


with open(hb.__file__, "rb") as _rules:                                # the rules this process runs, read once: a file changed under a running engine marked the old book as the new one's
    RULES = _rules.read()
MARKET = "https://open-api.bingx.com"


_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="candles")      # one for every book: at most 16 requests at a time (the venue takes 500 in 10 s)
_LINE = threading.local()


def _get(url: str, timeout: float = 8.0) -> Any:
    """GET over the thread's own open connection (through the proxy of the environment, if any); a connection the venue closed meanwhile is opened again once."""
    at = urllib.parse.urlsplit(url)
    for fresh in (False, True):
        line = getattr(_LINE, "line", None)
        if line is None or fresh or getattr(_LINE, "host", "") != at.netloc:
            if line is not None:
                line.close()
            proxy = "" if urllib.request.proxy_bypass(at.hostname or "") else urllib.request.getproxies().get(at.scheme, "")
            kind = http.client.HTTPSConnection if at.scheme == "https" else http.client.HTTPConnection
            if proxy and at.scheme == "https":
                via = urllib.parse.urlsplit(proxy if "//" in proxy else "//" + proxy)
                line = kind(via.hostname, via.port or 80, timeout=timeout)
                line.set_tunnel(at.hostname, at.port or 443)
            else:
                line = kind(at.netloc, timeout=timeout)
            _LINE.line, _LINE.host, fresh = line, at.netloc, True
        try:
            line.request("GET", f"{at.path}?{at.query}")
            answer = line.getresponse()
            body = answer.read()
            if answer.status != 200:
                raise ValueError(f"HTTP {answer.status}")
            return json.loads(body.decode())
        except Exception:
            line.close()
            _LINE.line = None
            if fresh:
                raise


def market_fetch(batch: List[Tuple[str, Dict[str, Any]]]) -> List[Tuple[str, Dict[str, Any], Dict[str, Any]]]:
    """The real market's public candles, no key sent. The demo venue has its own candles (0 of 199 hours equal on four symbols, turnover 0.2x to 3.5x), and these Sets read the turnover."""
    def one(item):
        path, extra = item
        try:
            return path, extra, _get(f"{MARKET}{path}?{urllib.parse.urlencode(extra)}")
        except Exception as exc:
            return path, extra, {"error": True, "msg": str(exc)[:120]}
    return list(_POOL.map(one, batch))


GATE = "https://api.gateio.ws/api/v4/futures/usdt"
_LISTED: Dict[str, Any] = {"at": 0.0, "names": set()}


def gate_name(symbol: str) -> Tuple[str, float]:
    """Gate's contract of a coin and how many of its units one of ours is (1000PEPE = 1000 PEPE there); "" when it lists none."""
    if time.time() - _LISTED["at"] > 3600:
        _LISTED["at"] = time.time() - 3540                                 # refused: asked again after a minute, the list before stays
        try:
            _LISTED["names"] = {c["name"] for c in _get(f"{GATE}/contracts", 20.0) if not c.get("in_delisting")}
            _LISTED["at"] = time.time()
        except Exception:
            if not _LISTED["names"]:
                _LISTED["at"] = 0.0
                raise
    coin = symbol.split("-")[0]
    for name, units in ((coin, 1.0), *((coin[len(x):], float(x)) for x in ("1000000", "10000", "1000") if coin.startswith(x))):
        if f"{name}_USDT" in _LISTED["names"]:
            return f"{name}_USDT", units
    return "", 1.0


def gate_fetch(batch: List[Tuple[str, Dict[str, Any]]]) -> List[Tuple[str, Dict[str, Any], Dict[str, Any]]]:
    """Gate's public 10-second candles in BingX's shape, no key sent: no other venue publishes them this short. The volume is the turnover in USDT over the close, so close x volume is the turnover."""
    def one(item):
        path, extra = item
        try:
            name, units = gate_name(str(extra["symbol"]))
            if not name:
                return path, extra, {"error": True, "msg": "not listed at Gate"}
            rows = _get(f"{GATE}/candlesticks?" + urllib.parse.urlencode({"contract": name, "interval": extra["interval"], "from": int(extra["startTime"]) // 1000, "to": int(extra["endTime"]) // 1000}))
            return path, extra, {"code": 0, "data": [[int(c["t"]) * 1000, *(float(c[k]) * units for k in "ohlc"), float(c["sum"]) / (float(c["c"]) * units)] for c in rows]}
        except Exception as exc:
            return path, extra, {"error": True, "msg": str(exc)[:120]}
    return list(_POOL.map(one, batch))


def rows_of(data: Any, tf: int = 60) -> Dict[int, List[float]]:
    out = {}
    for r in data if isinstance(data, list) else ():
        try:
            row = [r[k] for k in ("time", "open", "high", "low", "close", "volume")] if isinstance(r, dict) else list(r[:6])
            hour, prices = int(float(row[0])) // (1000 * hb.seconds(tf)), [float(x) for x in row[1:6]]
        except (TypeError, ValueError, KeyError, IndexError):
            continue
        if min(prices[:4]) > 0 and prices[4] >= 0:
            out[hour] = prices
    return out


def for_account(raw: Any, equity: float, at: Dict[int, int]) -> Any:
    """`byEquity` [{"from": 20, "agree": 20, "agreeLanes": [...]}, ...] of the hour or of a frame: from that account size on these keys replace the ones beside them, so a larger account opens more.
    The largest level reached counts. `at` keeps the level of each book: it goes up at `from` and down again only under 80 % of it, because every change reads the whole history anew."""
    if not isinstance(raw, dict):
        return raw
    out = {k: v for k, v in raw.items() if k != "byEquity"}
    tf = hb.frame_of(raw.get("tf")) or 60
    rows = raw.get("byEquity")
    levels = sorted((r for r in rows if isinstance(r, dict) and type(r.get("from")) in (int, float) and r["from"] > 0), key=lambda r: r["from"]) if isinstance(rows, list) else []
    now = min(at.get(tf, 0), len(levels))
    if equity > 0:                                                          # not read yet: the level stays
        while now < len(levels) and equity >= levels[now]["from"]:
            now += 1
        while now and equity < 0.8 * levels[now - 1]["from"]:
            now -= 1
    at[tf] = now
    if now:
        out.update({k: levels[now - 1][k] for k in ("agree", "agreeLanes") if k in levels[now - 1]})
    if isinstance(raw.get("frames"), list):
        out["frames"] = [for_account(f, equity, at) for f in raw["frames"]]
    return out


class HourLive:
    def __init__(self, folder: str, fetch: Callable[[List[Tuple[str, Dict[str, Any]]]], List[Tuple[str, Dict[str, Any], Dict[str, Any]]]], log: Callable[..., None] = lambda *a, **k: None,
                 history_h: int = HISTORY_H, pause: Callable[[float], None] = time.sleep, tf: int = 60) -> None:
        self.folder, self.fetch, self.log, self.history_h, self.pause = folder, fetch, log, history_h, pause
        self.tf, self.sec = tf, hb.seconds(tf)
        self.fresh = min(FRESH_S, float(self.sec)) if tf > 0 else FLASH_FRESH_S       # an entry never waits past the next candle, of 10 seconds two
        self.frames: Dict[int, "HourLive"] = {}                            # the shorter frames, each its own book, candles, thread and orders
        self.levels: Dict[int, int] = {}                                   # `byEquity`: the level each book is at
        self.key: Any = None
        self.book = hb.HourBook()
        self.ready = False
        self.phase = "off"
        self.due: Dict[Tuple[str, str], Bundle] = {}
        self.taken: set = set()
        self.closing = False                                               # switched off with positions open: candles only
        self._report: Dict[str, Any] = {}
        self._lock = threading.Lock()
        self._tops: Dict[Tuple[str, int, int], Tuple[int, float]] = {}      # (symbol, side, entry candle) -> newest candle read, the best price since the entry
        self.packed = [0, 0]                                               # `bundle`: positions asked for on the candles that were bundled, and those they became
        self._kept_at = self._told_at = 0.0

    # ---- configuration ------------------------------------------------------------------------------------------------------------
    def configure(self, raw: Any, cost: float) -> None:
        if self.tf == 60:
            rows = raw.get("frames") if isinstance(raw, dict) and raw.get("enabled") is True else None
            want = {hb.frame_of(r["tf"]): {**r, "enabled": True} for r in rows if isinstance(r, dict) and hb.frame_of(r.get("tf")) in hb.FRAMES[:-1] and r.get("enabled") is not False} if isinstance(rows, list) else {}
            for tf in want:
                if tf not in self.frames:
                    self.frames = {**self.frames, tf: HourLive(self.folder, self.fetch if tf > 0 else gate_fetch, self.log, FRAME_HISTORY[tf] * 86400 // hb.seconds(tf), self.pause, tf)}
            for tf, frame in self.frames.items():                          # one that is switched off keeps answering for the positions it opened
                days = want[tf].get("days") if tf in want else None        # shorter than what the venue has: a grid of many Sets starts in minutes
                frame.history_h = (min(days, FRAME_HISTORY[tf]) if type(days) is int and days >= 7 else FRAME_HISTORY[tf]) * 86400 // hb.seconds(tf)
                frame.configure(want.get(tf), cost) if tf in want or not frame.book.enabled else frame.retire()
            raw = {k: v for k, v in raw.items() if k != "frames"} if isinstance(raw, dict) else raw
        key = repr((raw if isinstance(raw, dict) else None, round(float(cost), 8)))
        if key != self.key:
            with self._lock:
                self.key, self.book, self.ready, self.due = key, hb.HourBook({**raw, "tf": self.tf} if self.tf != 60 and isinstance(raw, dict) else raw, cost), False, {}
                self.closing = False
                self.phase, self._report = ("history" if self.book.enabled else "off"), {}

    def retire(self) -> None:
        """Switched off in the settings: no new orders; its candles go on for the stops of the positions it has open."""
        with self._lock:
            self.key, self.closing, self.due = None, True, {}

    def frame(self, set_id: Any) -> "HourLive":
        got = parse(set_id)
        return self.frames.get(got.tf, self) if got and got.tf != self.tf else self

    # ---- candles ------------------------------------------------------------------------------------------------------------------
    def _file(self, symbol: str) -> str:
        return os.path.join(self.folder, re.sub(r"[^A-Za-z0-9_-]", "_", symbol) + (".h1" if self.tf == 60 else f".m{self.tf}" if self.tf > 0 else f".s{-self.tf}"))

    def _load(self, symbol: str) -> List[List[float]]:
        flat = array("d")
        if self.tf < 0:
            return []                                                      # a day of 10-second candles is asked anew: files of all coins would grow by 80 MB a day
        try:
            with open(self._file(symbol), "rb") as f:
                flat.frombytes(f.read())
        except (OSError, ValueError):
            return []
        rows = [[int(flat[i]), *flat[i + 1:i + 6]] for i in range(0, len(flat) - 5, 6)]
        good = len(flat) % 6 == 0 and all(b[0] == a[0] + 1 for a, b in zip(rows, rows[1:]))
        return rows if good else []                                        # a torn file is fetched again

    def _save(self, symbol: str, rows: Sequence[Sequence[float]]) -> None:
        if self.tf < 0:
            return
        os.makedirs(self.folder, exist_ok=True)
        path = self._file(symbol)
        with open(path + ".tmp", "wb") as f:
            f.write(array("d", [float(x) for r in rows for x in r]).tobytes())
        os.replace(path + ".tmp", path)

    def _state_file(self) -> str:
        return os.path.join(self.folder, f"book-{self.tf}.state")

    def _state_key(self) -> str:
        return hashlib.sha256(RULES + repr((self.key, self.tf, self.history_h)).encode()).hexdigest()       # another version of the rules never goes on from this one's lanes

    def _keep(self) -> None:
        """The whole book as it stands after a completed candle: a restart continues it exactly as if there had been none."""
        path, key = self._state_file(), self._state_key()
        body = pickle.dumps(self.book, 5)
        os.makedirs(self.folder, exist_ok=True)
        with open(path + ".tmp", "wb") as f:
            f.write(key.encode() + hashlib.sha256(body).hexdigest().encode() + body)
        os.replace(path + ".tmp", path)

    def _restore(self, last: int) -> bool:
        """Goes on from the kept book when the settings and the rules are the same and one page of candles closes the gap; else the candles are replayed."""
        book = self.book
        try:
            with open(self._state_file(), "rb") as f:
                if f.read(64).decode() != self._state_key():
                    return False
                mark, body = f.read(64).decode(), f.read()
            if hashlib.sha256(body).hexdigest() != mark:
                return False
            kept = pickle.loads(body)
        except (OSError, ValueError, EOFError, AttributeError, TypeError, pickle.UnpicklingError):
            return False
        near = 0 <= last - kept.hour < PAGE
        if not near and (self.tf > 0 or kept.hour > last):
            return False
        if not near:                                                       # the falls of the 10-second frame are weeks apart and a day of candles holds none: the results stay, the candles are asked anew
            for symbol in list(kept.bars):
                kept.forget(symbol)
        with self._lock:
            if book is not self.book:                                      # new settings arrived meanwhile
                return False
            self.book = kept
        return near

    def _append(self, symbol: str, new: Dict[int, List[float]], last: int) -> None:
        """The new hours behind the file's newest row, read alone: rewriting two years of 80 symbols took seconds of every hour."""
        if self.tf < 0:
            return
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
                requests.append((PATH, {"symbol": symbol, "interval": hb.label(self.tf), "limit": str(b - a + 1), "startTime": str(a * self.sec * 1000), "endTime": str((b + 1) * self.sec * 1000 - 1)}))
        got: Dict[str, Dict[int, List[float]]] = {s: {} for s in wants}
        answered: Dict[str, int] = {}
        size = 100 if len(requests) == len(wants) and len(requests) <= 200 else 12 if self.tf < 0 else 6      # the newest candles all at once: an entry waits for them; pages of history stay paced (Gate takes 200 in ten seconds)
        for i in range(0, len(requests), size):
            for _, extra, body in self.fetch(requests[i:i + size]):
                if isinstance(body, dict) and not body.get("error") and body.get("code") in (None, 0, "0") and isinstance(body.get("data"), list):
                    s = str(extra["symbol"])
                    first, last = wants[s]
                    got[s].update({h: r for h, r in rows_of(body["data"], self.tf).items() if first <= h <= last})
                    answered[s] = answered.get(s, 0) + 1
            if len(requests) > size:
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
        out, width = {}, 6 if self.tf < 0 else 4
        for i in range(0, len(symbols), width):
            part, wants = {}, {}
            for s in symbols[i:i + width]:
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
            self.phase = f"history {min(i + width, len(symbols))}/{len(symbols)}"
        return out

    # ---- one pass -----------------------------------------------------------------------------------------------------------------
    def tick(self, symbols: Sequence[str], now: Optional[float] = None) -> bool:
        """Brings the book to the last completed hour. True when it stepped."""
        now = time.time() if now is None else now
        book, last = self.book, int(now // self.sec) - 1
        if not book.enabled or now - (last + 1) * self.sec < SETTLE_S or self.ready and book.hour >= last:
            if self.ready and book.enabled and not self.closing and now - self._kept_at >= STATE_S and now - (last + 1) * self.sec >= min(20.0, self.sec / 3):      # never beside the orders of a new candle
                self._kept_at = now
                self._keep()
            return False
        universe = list(dict.fromkeys(symbols))
        if not universe:
            return False
        mine = set(universe)                                               # those that may open; the majors are followed for the market's move whatever the universe holds
        if self.tf < 0:
            universe = [s for s in dict.fromkeys(universe + list(hb.FLASH_MAJORS)) if self.fetch is not gate_fetch or gate_name(s)[0]]
        restored, fresh = not self.ready and self._restore(last), []
        book = self.book
        if restored:
            if book.hour == last:
                with self._lock:
                    if book is self.book:
                        self.ready, self.phase, self._report = True, "live", book.report()
                return True
            self.phase = "replay"
        if not self.ready and not restored:
            history = self._history(universe, last)
            if len(history) * 2 < len(universe):                           # most requests failed: again on the next pass, never a book of a few symbols
                self.phase = "history: venue answers missing"
                return False
            self.phase = "replay"
            at = {s: {r[0]: r[1:] for r in rows} for s, rows in history.items() if rows}
            del history
            for hour in range(max(min(min(v) for v in at.values()), book.hour + 1), last + 1):
                if book is not self.book:
                    return False
                opened, _ = book.step(hour, {s: v.pop(hour) for s, v in at.items() if hour in v}, enter=mine if self.tf < 0 else None)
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
                if len(got) == len(wants) or time.time() - (last + 1) * self.sec > min(GIVE_UP_S, self.sec / 3):
                    break
                self.pause(2.0)
            if restored and len(got) * 2 < len(wants):                     # the venue does not answer yet: the kept book stays as it is for the next pass
                self.phase = "history: venue answers missing"
                return False
            opened = []
            for hour in range(book.hour + 1, last + 1):
                if book is not self.book:
                    return False
                candles = {}
                for s, rows in got.items():
                    c = book.bars[s][3][-1]
                    candles[s] = rows.get(hour) or (c, c, c, c, 0.0)
                opened, _ = book.step(hour, candles, enter=mine)
                if self.tf < 0 and now - (hour + 1) * self.sec <= self.fresh:             # a candle ago may still open: a pass now and then takes longer than ten seconds
                    fresh += self.fewer(self.bundles(opened) + self.add_bundles())
            for s, rows in got.items():
                self._append(s, rows, last)
        with self._lock:
            if book is not self.book:
                return False
            if self.tf < 0:
                kept = {k: b for k, b in self.due.items() if now - (max(b.hour, b.at) + 1) * self.sec <= self.fresh}
                self.taken &= set(kept)
                self.due = {**kept, **{(b.symbol, b.set_id): b for b in fresh}} if not self.closing else {}
            else:
                self.due = {(b.symbol, b.set_id): b for b in self.bundles(opened) + self.add_bundles()} if now - (last + 1) * self.sec <= self.fresh and not self.closing else {}
                self.taken.clear()
            if self.tf > 0 or not self.ready or opened or now - self._told_at >= 60:      # the figures of all Sets every ten seconds would be most of the work
                self._told_at, self._report = now, book.report()
            self.ready, self.phase = True, "live"
        late = [s for s in universe if book.last.get(s) != last]            # joined the universe, or missed an hour: from the next candle on it takes part
        if late:
            for s, rows in self._history(late, last).items():
                book.seed(s, rows)
            self.phase = "live"
        return True

    def fewer(self, due: List[Bundle]) -> List[Bundle]:
        """`bundle` of the frame: what one candle asks for as no more positions than that, a coin's parts gone together (hour_book.packed)."""
        most = self.book.bundle
        if not most or len(due) <= most:
            return due
        cost = self.book.cost
        rows = [((b.symbol, b.side, b.at >= 0), round(b_id.target * 10 - cost * 1000, 6) if (b_id := parse(b.set_id)).target else 0.0, b.stop, b.volume or len(b.sets)) for b in due]
        out = [due[k]._replace(volume=volume, sets=tuple(x for j in ks for x in due[j].sets)) for k, volume, ks in hb.packed(rows, most, cost)]
        self.packed = [self.packed[0] + len(due), self.packed[1] + len(out)]
        return out

    def bundles(self, opened: Sequence[hb.Order]) -> List[Bundle]:
        """One position for the orders with the same entry, stop and target, with the volume of all of them (one per parallel path that passed)."""
        return self._grouped(self.book.executable(opened), 1, False)

    def _grouped(self, rows: Sequence[hb.Order], volume: int, add: bool) -> List[Bundle]:
        book = self.book
        groups: Dict[Tuple[Any, ...], List[str]] = {}
        sized: Dict[Tuple[Any, ...], List[float]] = {}
        whole: Dict[Tuple[Any, ...], float] = {}                     # of it, what gives no part away early (`groups.<name>.direct`)
        for row in rows:
            s = book.sets[row.set_i]
            key = row.symbol, s.side, s.stop, s.target, row.entry_hour, book.move_of(row.set_i)
            groups.setdefault(key, []).extend([s.id] * (volume * row.volume))
            more = row.raised if row.raised and not add else 0.0      # Relate: the Set's own losses ask for more volume; the Block adds stay as they are
            sized.setdefault(key, []).append(volume * row.volume * (1 + more) * book.share_of(row.set_i))
            if book.entire_of(row.set_i):
                whole[key] = whole.get(key, 0.0) + sized[key][-1]
        if book.agree:                                               # one volume of what enough chains agree on; the adds follow the same count, so none opens without its order
            groups = {key: ids[:1] for key, ids in groups.items() if len(ids) >= book.agree * max(1, volume) and (not book.agree_lanes or book.agreed.get(key[:5]))}
            sized = {key: [1.0] for key in groups}
        return [b for (symbol, side, stop, target, hour, move), ids in sorted(groups.items())
                for b in self._halves(Bundle(bundle_id(side, stop, hour, add, self.tf, target, book.own_hours(stop, target, move), move), symbol, side, stop, book.held(stop, target, move), hour, tuple(ids), book.hour if add else -1, self.tf, math.fsum(sized[symbol, side, stop, target, hour, move])), target, move, add, whole.get((symbol, side, stop, target, hour, move), 0.0))]

    def _halves(self, b: Bundle, target: float, move: Tuple[float, ...], size: Any = False, whole: float = 0.0) -> List[Bundle]:
        """`half`: a trailing order, or its Block add, as positions with the same stop: each step's part leaves at its fixed gain, the last trails on, and
        with it `whole`, the volume of orders that leave in one piece."""
        book = self.book
        if not book.half or target or book.agree or b.volume - whole <= 1e-9:
            return [b]
        steps, part = (((book.half[2],) if book.half[2] and size is not True and size > 0 else ()), book.half[3]) if size else book.half[:2]
        early = part * (b.volume - whole)
        return [b._replace(volume=b.volume - early * len(steps))] + [
            b._replace(set_id=bundle_id(b.side, b.stop, b.hour, size, self.tf, target, book.own_hours(b.stop, target, move), move, round(at * b.stop, 4)), volume=early) for at in steps]

    def add_bundles(self) -> List[Bundle]:
        """The Block adds at the newest candle's close, as positions of their own beside the ones they follow."""
        book = self.book
        out = self._grouped(book.adds, book.block[1], True)
        groups: Dict[Tuple[Any, ...], List[Any]] = {}
        for row, size, much in book.sized_adds:                      # every Auto size a position of its own, with the volume its procedures gave it
            s = book.sets[row.set_i]
            got = groups.setdefault((row.symbol, s.side, s.stop, s.target, row.entry_hour, book.move_of(row.set_i), size), [[], []])
            got[0] += [s.id] * row.volume
            got[1].append(much * row.volume * book.share_of(row.set_i))
        return out + [b for (symbol, side, stop, target, hour, move, size), (ids, volume) in sorted(groups.items())
                      for b in self._halves(Bundle(bundle_id(side, stop, hour, size, self.tf, target, book.own_hours(stop, target, move), move), symbol, side, stop, book.held(stop, target, move), hour, tuple(ids), book.hour, self.tf, math.fsum(volume)), target, move, size)]

    # ---- what the trader reads ------------------------------------------------------------------------------------------------------
    def candidates(self, now: float) -> List[Bundle]:
        with self._lock:
            mine = [b for key, b in self.due.items() if key not in self.taken and now - (max(b.hour, b.at) + 1) * self.sec <= self.fresh]
        return mine + [b for f in self.frames.values() for b in f.candidates(now)]

    def turns(self) -> Dict[Tuple[str, str], int]:
        """Ten-second frames: whose turn an order of the newest candle is, 0 first: every coin's largest target, then every coin's next. A fall of the whole market can bring more orders than a venue takes
        within their 20 seconds; opened coin by coin, the last coins got none. Block adds go before entries: ten seconds cost them more (PF 7.9 -> 6.0 -> 4.0 at once, after 10 and after 20 seconds; entries 3.1 -> 3.4 -> 2.6)."""
        out: Dict[Tuple[str, str], int] = {}
        for f in self.frames.values():
            if f.tf < 0:
                with f._lock:
                    due = list(f.due.values())
                seen: Dict[Tuple[str, bool], int] = {}
                for b in sorted(due, key=lambda b: (-parse(b.set_id).target, b.stop, b.set_id)):
                    who = b.symbol, b.at >= 0
                    out[b.symbol, b.set_id] = seen.get(who, 0) + (0 if b.at >= 0 else ADDS_FIRST)
                    seen[who] = seen.get(who, 0) + 1
        return out

    def take(self, symbol: str, set_id: str) -> None:
        self.frame(set_id).taken.add((symbol, set_id))

    def sets_of(self, symbol: str, set_id: str) -> Tuple[str, ...]:
        b = self.frame(set_id).due.get((symbol, set_id))
        return b.sets if b else ()

    def volume_of(self, symbol: str, set_id: str) -> float:
        """The volumes of one order this position opens with: one for each of its orders, and what Relate adds."""
        frame = self.frame(set_id)
        b = frame.due.get((symbol, set_id))
        return max(0.05 if b.at >= 0 or frame.book.tilt or frame.book.half or frame.book.confirm else 1.0, float(b.volume or len(b.sets))) if b else 1.0      # an Auto size may be made with a part of a volume

    def family(self, symbol: str, set_id: str) -> List[Tuple[str, float]]:
        """`half`: the parts an order of the newest candle is made of and their volumes, the early ones first. Only itself when it has none."""
        frame, me = self.frame(set_id), parse(set_id)
        with frame._lock:
            mine = [(parse(b.set_id), b) for (coin, _), b in frame.due.items() if coin == symbol] if me and frame.book.half else []
        size = add_size(set_id)
        rows = [(x.out, b.set_id, b.volume) for x, b in mine if x._replace(out=0.0) == me._replace(out=0.0) and add_size(b.set_id) == size]
        return [(name, volume) for _, name, volume in sorted(rows, key=lambda x: (not x[0], x[0]))]

    def too_late(self, symbol: str, set_id: str, price: float) -> bool:
        """Whether the price already sits more than half the target worse than the close the replay entered at: the order waits, as long as its entry window lasts, instead of running after it."""
        if (frame := self.frame(set_id)) is not self:
            return frame.too_late(symbol, set_id, price)
        got = parse(set_id)
        with self._lock:
            bars = self.book.bars.get(symbol)
            if got is None or got.add or not (got.target or self.book.confirm) or not bars or self.book.last.get(symbol) != got.hour:
                return False
            if not got.target and any(self.book.direct_of(self.book.by_id[x]) for x in self.sets_of(symbol, set_id) if x in self.book.by_id):
                return False
            if not got.target:                                         # `confirm`: the farther the price had run from the close, the less such an entry brought
                return got.side * (price / bars[3][-1] - 1) * 100 > max(self.book.confirm[1], 0.05) * got.stop
            return got.side * (price / bars[3][-1] - 1) * 100 > got.target / 2

    def stop(self, symbol: str, set_id: str, entry: float) -> Optional[Tuple[int, float]]:
        """(newest completed hour, where the stop stands now) of a live position, from its own entry price; None while the symbol's candles are not up to date."""
        if (frame := self.frame(set_id)) is not self:
            return frame.stop(symbol, set_id, entry)
        got, book = parse(set_id), self.book
        with self._lock:
            bars = book.bars.get(symbol)
            if got is None or got.tf != self.tf or not self.ready or not bars or book.last.get(symbol) != book.hour or entry <= 0:
                return None
            side, stop, hour = got.side, got.stop, got.hour
            if got.add:                                             # an add hangs on the entry of the orders it follows, not on its own
                entry = self._parent(bars, hour)
                if not entry:
                    return None
            if got.target:
                level = -stop / 100
                if got.move:
                    level = hb.moved(level, self._best(symbol, side, hour, entry, bars[1] if side > 0 else bars[2]), got.target / 100, got.move)
                return book.hour, entry * (1 + side * level)
            return book.hour, hb.stop_price(entry, side, stop, bars, min(book.hour - hour, len(bars[0])), book.trails(stop))

    def _best(self, symbol: str, side: int, hour: int, entry: float, column: Sequence[float]) -> float:
        """How far ahead the best price since the entry candle was, as a fraction of `entry`. Only the candles since the last look are read: with a hundred open positions this is asked many times a second."""
        now, key = self.book.hour, (symbol, side, hour)
        at, price = self._tops.get(key, (hour, 0.0))
        if at < now:
            new = column[-min(now - at, len(column)):]
            top = max(new) if side > 0 else min(new)
            price = top if not price else max(price, top) if side > 0 else min(price, top)
            self._tops[key] = now, price
            if len(self._tops) > 4000:
                self._tops = {k: v for k, v in self._tops.items() if now - k[2] <= hb.FLASH_HOLD}
        return side * (price / entry - 1) if price else 0.0

    def _parent(self, bars: Tuple[List[float], ...], hour: int) -> float:
        ago = self.book.hour - hour
        return bars[3][-1 - ago] if 0 <= ago < len(bars[3]) else 0.0

    def goal(self, symbol: str, set_id: str) -> Optional[float]:
        """Where an add takes its profit: the target of the orders it follows."""
        if (frame := self.frame(set_id)) is not self:
            return frame.goal(symbol, set_id)
        got = parse(set_id)
        with self._lock:
            bars = self.book.bars.get(symbol)
            if got is None or got.tf != self.tf or not got.add or got.out or not self.ready or not bars:      # a part that leaves early does so from its own price
                return None
            entry, reach = self._parent(bars, got.hour), (got.target if got.closes else 0) / 100 or self.book.target[got.side]
            return entry * (1 + got.side * reach) if entry and reach < 1e9 else None

    def report(self) -> Dict[str, Any]:
        with self._lock:
            out = {"enabled": self.book.enabled, "phase": self.phase, "due": len(self.due), "taken": len(self.taken), **({"bundled": self.packed} if self.packed[0] else {}), "costPct": round(self.book.cost * 100, 6), **self._report}
        frames = [f.report() for _, f in sorted(self.frames.items()) if f.book.enabled]
        return {**out, "frames": frames} if frames else out
