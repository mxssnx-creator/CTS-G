#!/usr/bin/env python3
"""Live side of the hourly volume-shock Sets (hour_book.py, ported from branch
Stable-02-01-03#).

The book is the single source of the rule: warmed on the exchange's hourly
history, then stepped once per completed hour. Orders it marks executable open
as core lots. Orders of one symbol, side and stop opening on the same hour have
identical exits, so they open as one lot with their volumes added.
"""
from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import core_engine as ce
import hour_book as hb

KLINES = "/openApi/swap/v3/quote/klines"
TICKER = "/openApi/swap/v2/quote/ticker"
HOUR_MS = 3_600_000
# The shipped rule (lanes, parallel paths, indications, groups, trailing, the
# hour-rule of branch Stable-02-01-03#). Overlay keys in hourSets replace it key
# by key, so an overlay that only says {"enabled": true} trades the full rule.
DEFAULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hour_default.json")


def settings(raw: Any) -> Dict[str, Any]:
    with open(DEFAULTS, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.update(raw if isinstance(raw, dict) else {})
    return cfg
# Signals are read from the real market whatever host the orders go to: the demo
# venue's candles are not the market's. Public data, no key is ever sent here.
MARKET = "https://open-api.bingx.com"


try:  # one kept-alive connection pool: the lane's warm-up is over a thousand candle reads
    import httpx
    _POOL = httpx.Client(timeout=20.0, limits=httpx.Limits(max_connections=8, max_keepalive_connections=8))
except Exception:
    _POOL = None


def market_get(path: str, params: Dict[str, Any], tries: int = 4) -> Dict[str, Any]:
    url = f"{MARKET}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    for i in range(tries):
        try:
            if _POOL is not None:
                body = _POOL.get(url).json()
            else:
                with urllib.request.urlopen(url, timeout=20) as r:
                    body = json.load(r)
            if body.get("code") == 0:
                return body
        except Exception:
            pass
        time.sleep(1.0 + i)
    return {}
ENTRY_WINDOW_MS = 10 * 60_000  # an hour's signal is only traded this long after its close


def rows_of(data: Any, now_ms: int) -> List[List[float]]:
    """Klines payload -> closed [hour, open, high, low, close, volume], sorted."""
    out = {}
    for k in data or []:
        try:
            t = int(k["time"])
            if t + HOUR_MS > now_ms:
                continue
            out[t // HOUR_MS] = [t // HOUR_MS, float(k["open"]), float(k["high"]), float(k["low"]),
                                 float(k["close"]), float(k["volume"])]
        except Exception:
            continue
    return [out[h] for h in sorted(out)]


# A Set trades only while its own newest closed orders hold this PF (0 = no gate).
def set_ok(nets: Optional[Sequence[float]], cfg: Dict[str, Any]) -> bool:
    floor = float(cfg.get("minSetPf") or 0)
    if floor <= 0:
        return True
    n = max(1, int(cfg.get("setPfN") or 20))
    if nets is None or len(nets) < n:
        return False
    tail = list(nets)[-n:]
    up = sum(x for x in tail if x > 0)
    down = up - sum(tail)
    return up >= floor * down if down > 0 else up > 0


def remember(book: Any, closed: Sequence[Any]) -> None:
    """Keep each Set's newest closed results on the book."""
    record = getattr(book, "record", None)
    if record is None:
        record = book.record = {}
    for r in closed:
        record.setdefault(r.set_i, deque(maxlen=200)).append(r.net)


def gated(book: Any, orders: Sequence[Any], cfg: Dict[str, Any]) -> List[Any]:
    if getattr(book, "agree", 0):
        return list(orders)  # the count of agreeing orders is the rule; gates judge the positions
    record = getattr(book, "record", {})
    off = set(cfg.get("signalsBlocked") or ())  # no entries; the paper record stays
    return [o for o in orders if set_ok(record.get(o.set_i), cfg) and not (off and book.sets[o.set_i].pack in off)]


def positions(book: Any, closed: Sequence[Any], cfg: Dict[str, Any], cost: float) -> List[Dict[str, Any]]:
    """The replay's closed orders as the positions live would have held: one per
    shared entry and exits, at least minVolume agreeing path volumes, at most
    maxPositions at once (most agreeing first), at most volumeMax volumes; the
    Block add of a held position is one more."""
    if getattr(book, "agree", 0):  # the book itself says which positions opened
        allow = set(cfg.get("symbols") or ())
        out = []
        most_new, new = int(cfg.get("maxPerHour") or 0), Counter()
        for r, ok in walk_positions(book, cfg)[1]:
            side = book.sets[r.set_i].side
            if not ok or allow and r.symbol not in allow or most_new and new[r.entry_hour, side] >= most_new:
                continue
            new[r.entry_hour, side] += 1
            row = {"symbol": r.symbol, "entry_hour": r.entry_hour, "exit_hour": r.exit_hour, "net": r.net, "volume": 1,
                   "agree": book.agree, "set": book.sets[r.set_i].id, "reason": r.reason, "add": False}
            out.append(row)
            if r.add is not None and adds_perform(book, cfg):
                out.append({**row, "entry_hour": r.add_hour, "net": r.add, "add": True})
        return out
    least, most = max(1, int(cfg.get("minVolume", 1))), max(1, int(cfg.get("volumeMax", 1)))
    room = max(1, int(cfg.get("maxPositions", 100)))
    groups: Dict[Tuple[str, int, float, int, int], List[Any]] = {}
    allow = set(cfg.get("symbols") or ())
    # each order is judged on its Set's closes from before its entry
    done = sorted(closed, key=lambda r: r.exit_hour)
    record: Dict[int, deque] = {}
    k = 0
    passed = []
    for r in sorted(closed, key=lambda r: r.entry_hour):
        while k < len(done) and done[k].exit_hour < r.entry_hour:
            record.setdefault(done[k].set_i, deque(maxlen=200)).append(done[k].net)
            k += 1
        if set_ok(record.get(r.set_i), cfg):
            passed.append(r)
    off = set(cfg.get("signalsBlocked") or ())
    for r in passed:
        if off and book.sets[r.set_i].pack in off:
            continue
        if r.volume and (not allow or r.symbol in allow):
            s = book.sets[r.set_i]
            groups.setdefault((r.symbol, s.side, s.stop, s.step, r.entry_hour), []).append(r)
    by_hour: Dict[int, List[Tuple[float, List[Any]]]] = {}
    for rows in groups.values():
        agree = sum(r.volume for r in rows)
        if agree >= least:
            by_hour.setdefault(rows[0].entry_hour, []).append((agree, rows))
    held: List[int] = []  # exit hours of the open positions
    out: List[Dict[str, Any]] = []
    for hour in sorted(by_hour):
        held = [x for x in held if x > hour]
        for agree, rows in sorted(by_hour[hour], key=lambda x: -x[0]):
            if len(held) >= room:
                break
            r = rows[0]
            end = max(x.exit_hour for x in rows)
            held.append(end)
            row = {"symbol": r.symbol, "entry_hour": hour, "exit_hour": end, "net": r.net, "volume": min(agree, most),
                   "agree": agree, "set": book.sets[r.set_i].id, "reason": r.reason, "add": False}
            out.append(row)
            added = next((x for x in rows if x.add is not None), None)
            if added is not None and len(held) < room:
                held.append(end)
                out.append({**row, "entry_hour": added.add_hour, "net": added.add, "add": True})
    return out


def position_ok(past: Sequence[Tuple[int, float]], hour: int, cfg: Dict[str, Any]) -> bool:
    """The gates on top of agreement, read on the positions this side closed
    before (exit hour, net); a coin locked on one side stays open on the other and on other coins: minimum PF and longest drawdown over the
    last setPfN, then Axis. Too few closes give no verdict."""
    n, floor, ddt = int(cfg.get("setPfN") or 8), float(cfg.get("minSetPf") or 0), float(cfg.get("maxDdtHours") or 0)
    tail = list(past)[-n:]
    if len(tail) >= n:
        nets = [x for _, x in tail]
        gain, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
        if floor > 0 and gain < floor * loss:
            return False
        if ddt > 0:
            total = peak = worst = 0.0
            since = None
            for t, x in tail:
                total += x
                if total >= peak - 1e-12:
                    worst, peak, since = max(worst, t - since if since is not None else 0), total, None
                elif since is None:
                    since = t
            if max(worst, hour - since if since is not None else 0) > ddt:
                return False
    if cfg.get("axis", True):
        return not ce.axis_block(ce.CoreConfig(axis_enabled=True), [x for _, x in list(past)[-60:]], 0)
    return True


def _pf_of(nets: Sequence[float]) -> float:
    gain, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
    return gain / loss if loss else 99.0


class PositionGate:
    """The position gates fed by closed positions: the coin-and-side lock, and
    with `autoFloors` a min PF that each config Set picks from its own record.
    Every floor keeps what it would have admitted; the one that paid best sets
    the floor for the Set's next position."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.cfg = cfg
        self.floors = tuple(float(x) for x in cfg.get("autoFloors") or ())
        self.n = int(cfg.get("setPfN") or 8)
        self.past: Dict[Tuple[str, int], List[Tuple[int, float]]] = {}
        self.shadow: Dict[Tuple[str, float], deque] = {}
        # the whole book's lane: its newest closes, whatever coin or Set
        self.last_n = int(cfg.get("lastN") or 0)
        self.recent: deque = deque(maxlen=max(1, self.last_n))

    def value(self, symbol: str, side: int) -> Optional[float]:
        """The coin's PF over its last setPfN closes (None: too few to say)."""
        rows = self.past.get((symbol, side), ())
        return _pf_of([x for _, x in rows[-self.n:]]) if len(rows) >= self.n else None

    def close(self, symbol: str, side: int, set_id: str, hour: int, net: float, value: Optional[float]) -> None:
        """`value` is what value() said when this position opened."""
        self.past.setdefault((symbol, side), []).append((hour, net))
        self.recent.append(net)
        for f in self.floors:
            if value is None or value >= f:
                self.shadow.setdefault((set_id, f), deque(maxlen=int(self.cfg.get("autoN") or 60))).append(net)

    def floor(self, set_id: str) -> Tuple[float, float]:
        """(floor, the PF its admitted positions made); (0, 0) without a record."""
        best = (0.0, 0.0)
        for f in self.floors:
            rows = self.shadow.get((set_id, f), ())
            if len(rows) >= 20:
                got = _pf_of(rows)
                if got > best[1]:
                    best = (f, got)
        return best

    def ok(self, symbol: str, side: int, set_id: str, hour: int) -> bool:
        if self.last_n and len(self.recent) == self.last_n and _pf_of(list(self.recent)) < float(self.cfg.get("lastPf") or 1.0):
            return False
        if not position_ok(self.past.get((symbol, side), ()), hour, self.cfg):
            return False
        f, got = self.floor(set_id)
        if not f:
            return True
        value = self.value(symbol, side)
        return got >= 1.0 and (value is None or value >= f)


def walk_positions(book: Any, cfg: Dict[str, Any]) -> Tuple[PositionGate, List[Tuple[Any, bool]]]:
    """Every agreed position in entry order with its verdict from what had
    closed before it, and the gate as it stands now."""
    gate = PositionGate(cfg)
    done = list(book.agreed_rows)  # closing order
    seen: Dict[int, Optional[float]] = {}
    out: List[Tuple[Any, bool]] = []
    k = 0

    def feed(row: Any) -> None:
        s = book.sets[row.set_i]
        gate.close(row.symbol, s.side, s.id, row.exit_hour, row.net, seen.get(id(row)))

    for r in sorted(done, key=lambda r: r.entry_hour):
        while k < len(done) and done[k].exit_hour < r.entry_hour:
            feed(done[k])
            k += 1
        s = book.sets[r.set_i]
        seen[id(r)] = gate.value(r.symbol, s.side)
        out.append((r, gate.ok(r.symbol, s.side, s.id, r.entry_hour)))
    for row in done[k:]:
        feed(row)
    return gate, out


def per_hour(rows: Sequence[Any], most: int) -> List[Any]:
    """At most `most` new positions per side in one hour, most agreed first."""
    if most <= 0:
        return list(rows)
    new: Counter = Counter()
    out = []
    for x in sorted(rows, key=lambda x: -x[0].set.score):
        new[x[0].dir] += 1
        if new[x[0].dir] <= most:
            out.append(x)
    return out


def adds_perform(book: Any, cfg: Dict[str, Any]) -> bool:
    """Block adds go live only while the adds the book has made pay."""
    floor = float(cfg.get("minSetPf") or 0)
    n, gain, loss = (list(book.added) + [0, 0.0, 0.0])[:3] if getattr(book, "added", None) else (0, 0.0, 0.0)
    if floor <= 0:
        return True
    return n >= int(cfg.get("setPfN") or 20) and gain >= floor * loss


def by_volume(data: Any, count: int) -> List[str]:
    """Ticker payload -> the crypto USDT perpetuals with the most turnover."""
    rows = []
    for t in data or []:
        try:
            s = str(t["symbol"])
            # NC... are tokenised stocks, FX and metals: they trade sessions
            if s.endswith("-USDT") and not s.startswith("NC") and s != "USDC-USDT":
                rows.append((float(t.get("quoteVolume") or 0), s))
        except Exception:
            continue
    return [s for _, s in sorted(rows, reverse=True)[:count]]


def warm_book(cfg: Dict[str, Any], cost: float, history: Dict[str, List[List[float]]]) -> Tuple[Any, Dict[str, Any]]:
    """Runs in its own process: replay the history into a fresh book."""
    book = hb.HourBook(cfg, cost=cost)
    _, closed = hb.replay(book, history)
    remember(book, closed)
    return book, book.report()


class HourRunner:
    def __init__(self, api: Any, log: Callable[[str], None], market: Callable[..., Dict[str, Any]] = market_get) -> None:
        self.api = api  # the trading host: prices of open positions
        self.market = market
        self.log = log
        self.cfg: Dict[str, Any] = {}
        self.cost = 0.001
        self.days = 365
        self.book: Optional[hb.HourBook] = None
        self.report: Dict[str, Any] = {}
        self.error = ""
        self._warming: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._retry_at = 0.0
        self.prices: Dict[str, float] = {}
        self._prices_at = 0.0
        self._universe: List[str] = []
        self._universe_at = 0.0
        self._io = ThreadPoolExecutor(max_workers=4, thread_name_prefix="core-hour")

    def load(self, overlay: Dict[str, Any], cost: float) -> None:
        cfg = settings(overlay.get("hourSets"))
        days = int(max(60, min(730, float(cfg.get("historyDays") or 365))))
        if (cfg, cost, days) != (self.cfg, self.cost, self.days):
            self.cfg, self.cost, self.days, self.book = cfg, cost, days, None

    @property
    def enabled(self) -> bool:
        return self.cfg.get("enabled", True) is not False  # on unless switched off

    def universe(self, fallback: Sequence[str]) -> List[str]:
        """The rule was measured on the high-turnover coins; on a volatility
        ranked list the same year reads below 1. So it picks its own, daily."""
        count = int(self.cfg.get("symbolCount") or 0)
        if count <= 0:
            return list(dict.fromkeys(list(fallback) + list(self.cfg.get("symbols") or ())))
        if time.time() - self._universe_at > (86_400 if self._universe else 60):
            self._universe_at = time.time()
            got = by_volume(self.market(TICKER, {}).get("data"), count)
            if got:
                self._universe = list(dict.fromkeys(got + list(self.cfg.get("symbols") or ())))
        return self._universe

    def refresh_prices(self, max_age: float = 0.0) -> None:
        """One ticker call prices every coin the scan list does not stream."""
        if max_age and time.time() - self._prices_at < max_age:
            return
        self._prices_at = time.time()
        data = self.api.public(TICKER, {}).get("data") or []
        for t in data:
            try:
                self.prices[str(t["symbol"])] = float(t.get("lastPrice") or 0)
            except Exception:
                continue

    # ------------------------------------------------------------ history
    def fetch(self, symbol: str, hours: int, now_ms: int) -> List[List[float]]:
        rows: Dict[int, List[float]] = {}
        end = now_ms
        while len(rows) < hours:
            r = self.market(KLINES, {"symbol": symbol, "interval": "1h", "limit": min(1440, hours + 2), "endTime": end})
            got = rows_of(r.get("data"), now_ms)
            if not got or all(x[0] in rows for x in got):
                break
            rows.update({x[0]: x for x in got})
            end = got[0][0] * HOUR_MS - 1
        out = [rows[h] for h in sorted(rows)][-hours:]
        # a missing hour is flat at the close before it, as in the replay
        return hb.hourly([[r[0] * HOUR_MS, *r[1:]] for r in out]) if out else []

    def _warm(self, symbols: Sequence[str]) -> None:
        try:
            now = int(time.time() * 1000)
            got = dict(zip(symbols, self._io.map(lambda s: self.fetch(s, self.days * 24, now), symbols)))
            history = {s: rows for s, rows in got.items() if rows}
            if len(history) < max(1, len(symbols) // 2):
                raise RuntimeError(f"history for only {len(history)}/{len(symbols)} symbols")
            cfg, cost = dict(self.cfg), self.cost
            with ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn")) as pool:
                book, report = pool.submit(warm_book, cfg, cost, history).result(timeout=2400)
            with self._lock:
                self.book, self.report, self.error = book, report, ""
            self.log(f"HOUR warm: {len(history)} symbols, {self.days}d, {len(book.sets)} sets")
        except Exception as exc:
            self.error = f"warm: {str(exc)[:180]}"
            self._retry_at = time.time() + 300
            self.log(f"HOUR {self.error}")

    # --------------------------------------------------------------- step
    def due(self, now_ms: int) -> bool:
        return self.book is not None and self.book.hour < now_ms // HOUR_MS - 1 and now_ms % HOUR_MS >= 20_000

    def tick(self, symbols: Sequence[str], now_ms: int) -> List[Tuple[ce.Candidate, float, int]]:
        """Warm up in the background; after each completed hour return the
        (candidate, volume, entry hour) entries due now."""
        if not self.enabled:
            return []
        symbols = self.universe(symbols)
        if not symbols:
            return []
        if self.book is None:
            if (self._warming is None or not self._warming.is_alive()) and time.time() >= self._retry_at:
                self._warming = threading.Thread(target=self._warm, args=(list(symbols),), daemon=True)
                self._warming.start()
            return []
        if not self.due(now_ms):
            return []
        book, last = self.book, now_ms // HOUR_MS - 1
        names = list(dict.fromkeys(list(symbols) + [s for s in list(book.bars) if book.holds(s)]))

        def recent(symbol: str) -> Tuple[str, List[List[float]]]:
            have = book.last.get(symbol, -1)
            need = self.days * 24 if have < 0 else last - have + 2
            return symbol, self.fetch(symbol, max(3, min(need, self.days * 24)), now_ms)

        got = dict(self._io.map(recent, names))
        for symbol, rows in got.items():
            if rows and book.last.get(symbol, -1) < book.hour:  # new or back after a gap
                book.seed(symbol, [r for r in rows if r[0] <= book.hour])
        opened: List[Any] = []
        adds: List[Any] = []
        for hour in range(book.hour + 1, last + 1):
            candles = {s: r[1:] for s, rows in got.items() for r in rows if r[0] == hour}
            if not candles:
                break
            fresh, closed = book.step(hour, candles, enter=set(symbols))
            if hour == last:
                # judged before this hour's closes are known to the record
                opened = gated(book, book.executable(fresh), self.cfg)
                adds = gated(book, book.adds, self.cfg)
            remember(book, closed)
        self.report = book.report()
        if now_ms - (last + 1) * HOUR_MS > ENTRY_WINDOW_MS:
            return []
        least, most = self.limit("minVolume", 1), self.limit("volumeMax", 1)
        out = self.bundles(book, opened, last, least, most)
        if book.block[1] and adds_perform(book, self.cfg):  # the Block adds at this close
            out += self.bundles(book, adds, last, least, most, add=True)
        agreed = len(out)
        if getattr(book, "agree", 0):
            gate = walk_positions(book, self.cfg)[0]
            out = [x for x in out if gate.ok(x[0].symbol, x[0].dir, x[0].set.id.split("|")[1].split("+")[0], last)]
            out = per_hour(out, int(self.cfg.get("maxPerHour") or 0))
        allow = set(self.cfg.get("symbols") or ())
        # the book runs on the whole universe; only the listed coins are traded
        out = [x for x in out if not allow or x[0].symbol in allow]
        # says why an hour opened nothing
        self.log(f"HOUR step: {len(opened)} set orders, {agreed} agreed positions, {len(out)} pass PF/DDT and the hourly limit")
        return out

    def limit(self, key: str, default: int) -> int:
        try:
            return max(1, int(self.cfg.get(key, default)))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def bundles(book: Any, orders: Sequence[Any], hour: int, least: int = 1, most: int = 10**9,
                add: bool = False) -> List[Tuple[ce.Candidate, float, int]]:
        """One position for the orders with the same entry and exits. It opens
        when at least `least` path volumes agree and is at most `most` volumes."""
        groups: Dict[Tuple[str, int, float, int, int], List[Any]] = {}
        for o in orders:
            s = book.sets[o.set_i]
            exits = s.target if getattr(book, "agree", 0) else s.step  # the source joins orders by stop and target
            groups.setdefault((o.symbol, s.side, s.stop, exits, o.entry_hour), []).append(o)
        out = []
        need = getattr(book, "agree", 0)
        for (symbol, side, stop, _, opened), rows in groups.items():
            step = book.sets[rows[0].set_i].step
            agree = sum(o.volume for o in rows)
            if need:  # one volume of what enough chains agree on, and a lane let it open
                s = book.sets[rows[0].set_i]
                key = (symbol, side, s.stop, s.target, opened)
                if agree < need or (book.agree_lanes and not book.agreed.get(key)):
                    continue
                count, agree, most = agree, 1, 1
            elif agree < least:
                continue
            s = book.sets[rows[0].set_i]
            target = s.target / 100 if s.target else book.target[side]
            more = f"+{len(rows) - 1}" if len(rows) > 1 else ""
            vs = ce.ValidSet(
                id=f"hour|{s.id}{more}|{opened}{'|add' if add else ''}", ind=s.pack, lane=60,
                mode="fade" if s.fade else "follow", spec="",
                step=step, tp=0.0 if math.isinf(target) else target, sl=stop / 100, arm=0.0,
                give=0.0 if step else stop / 100, hold_min=max(1, s.hold - (hour - opened)) * 60, score=float(count if need else agree),
                n=0, pf_long=0.0, avg_long=0.0,
            )
            # an add keeps the hour of the order it follows: trail and time exit are that order's
            out.append((ce.Candidate(symbol, side, vs, hour * HOUR_MS), float(min(agree, most)), opened))
        out.sort(key=lambda x: -x[1])
        return out

    def stop_for(self, symbol: str, side: int, entry: float, stop_frac: float, entry_hour: int,
                 filled_hour: int = -1) -> Optional[float]:
        """The trailing stop after the hours completed since the entry candle.
        `filled_hour`: the candle this lot was filled on when that is not the
        entry candle (a Block add shares the stop of the order it follows)."""
        book = self.book
        if book is None or symbol not in book.bars:
            return None
        candles = book.last.get(symbol, -1) - entry_hour
        closes = book.bars[symbol][3]
        if candles < 0 or candles >= len(closes) or (candles == 0 and filled_hour < 0):
            return None
        # moves are measured on the market's candles from the signal close and
        # applied to the fill price, which on a demo venue can sit elsewhere
        ref = closes[-candles - 1]
        level = hb.stop_price(ref, side, stop_frac * 100, book.bars[symbol], candles, book.trail)
        if filled_hour >= 0:
            back = book.last.get(symbol, -1) - filled_hour
            if not 0 <= back < len(closes):
                return None
            return level * (entry / closes[-back - 1])
        return level * (entry / ref)

    def snapshot(self) -> Dict[str, Any]:
        rep = self.report or {}
        return {"enabled": self.enabled, "ready": self.book is not None, "error": self.error,
                "symbols": rep.get("symbols", 0), "sets": rep.get("sets", 0), "hour": rep.get("hour", 0),
                "stages": rep.get("stages", []), "openPaper": rep.get("open", 0),
                "hours": rep.get("hours", 0), "hoursPositive": rep.get("hoursPositive", 0)}
