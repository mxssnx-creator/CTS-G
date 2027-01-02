"""Live side of the lane book: fetch the coins' candles once a minute, run
lane_book.entries (the same code as the replay) off the main thread and hand
back the entries that are due now."""
from __future__ import annotations

import hashlib
import os
import pickle
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

import coord_auto
import core_engine as ce
import lane_book
import screen_book
import strategy_core as sc

KLINES = "/openApi/swap/v3/quote/klines"
MINUTE = 60_000
FRESH_MS = 2 * MINUTE  # an entry older than this is not chased
PREFIX = "lane|"
REFERENCE = "BTC-USDT"  # the trend and research families are read against it
CACHE_EVERY_S = 900  # the warm-up cache is written this often
SIGNAL_CODE = ("screen_book.py", "lane_book.py", "strategy_core.py", "signal_sources.py", "trend_reversal.py",
               "indication_lib.py", "indication_extra.py", "indication_ao.py", "indication_ao_lowrange.py",
               "indication_engine.py", "indication_rel.py", "ported_indications.py", "ind_ported.py")
COORD_MIN_PF = 3.0   # after the stages: the Block variant with the best weaker month of October and November
_UNIT = re.compile(r"@(\d+)m:(?:follow|fade)\|s(\d+)\|")


def cache_tag() -> str:
    """Changes with the code that computes signals, so an old cache is never taken over. Other engine code
    (orders, volume, guards) leaves it valid: a restart after such a change needs no warm-up."""
    digest = hashlib.sha256()
    here = os.path.dirname(os.path.abspath(__file__))
    for name in sorted(os.listdir(here)):
        if name.endswith("_patterns.py") or name in SIGNAL_CODE:  # config lists do not change what a signal computes
            with open(os.path.join(here, name), "rb") as f:
                digest.update(f.read())
    return digest.hexdigest()[:16]


class LaneRunner:
    def __init__(self, market: Any, log: Any) -> None:
        self.market, self.log = market, log
        self.enabled = False
        self.books: List[Dict[str, Any]] = list(lane_book.BOOKS)
        self.flags = {"axis": True, "block": False, "relate": False}
        self.symbols: List[str] = []
        self.extra: set = set()  # coins with open lane lots, listed or not
        self.days = 4.0
        self.guard_n, self.guard_pf = 30, 1.0
        self.guard_since = 0
        self.net_hours = 0.0  # longest net-gate window
        self.top_volume = screen_book.TOP_MULT
        self.volume = 1.0
        self.last_n = 0  # longest last-N lane
        self.axis_volume = 1.0  # order size of a Set whose latest closes are strong
        self.coord_floor = COORD_MIN_PF
        self.block_step: Optional[float] = None
        self.overall_step: Optional[float] = None
        self.relate_once = True
        self.block_steps, self.block_scope, self.max_volume = coord_auto.STEPS, "set", 0.0
        self.coord_sizes = coord_auto.SIZES
        self.max_stack = 0  # lots per coin and side, over all Sets; 0 = unlimited
        self.cost = lane_book.COST
        self._restored, self._stored = False, 0.0
        self.cfg = ce.CoreConfig()
        self.nets: Dict[Tuple[str, str], List[float]] = {}  # Axis: closes of a due entry's Set
        self.mult: Dict[Tuple[str, str], Tuple[float, int]] = {}  # Block/Relate: volume and Block level
        self.bars: Dict[str, sc.Bars] = {}
        self._thread: Optional[threading.Thread] = None
        self._due: List[ce.Candidate] = []
        self._ready = False
        self._minute = 0
        self._seen: Dict[Tuple[str, str], int] = {}
        self.stats: Dict[str, Any] = {"coins": 0, "due": 0, "tookS": 0.0, "error": "", "paused": False}
        self._io = ThreadPoolExecutor(max_workers=4, thread_name_prefix="lane-io")

    def load(self, overlay: Dict[str, Any], cost: float) -> None:
        cfg = overlay.get("laneBook") or {}
        self.enabled = bool(cfg.get("enabled"))
        # three independent rules on every book, alone or together
        self.flags = {k: bool(cfg.get(k, k == "axis")) for k in ("axis", "block", "relate")}
        on = cfg.get("relate")  # true, or the lanes it works on
        self.books = [{**b, **self.flags, **({"relate": b["lane"] in on} if isinstance(on, list) else {})}
                      for b in
                      (list(lane_book.BOOKS) if cfg.get("base", True) else [])
                      + (list(lane_book.MICRO_LOW) if cfg.get("micro") else [])
                      + (list(lane_book.SIGNAL_BOOKS) if cfg.get("signals") else [])
                      + ([lane_book.LIVE_LOW] if cfg.get("low") else [])]
        # stop floor of the lane Sets (0.2 % unless a preset goes lower)
        sc.MIN_SL = max(0.0008, min(0.005, float(cfg.get("minStop") or 0.002)))
        if cfg.get("screen"):  # screened configs; Axis, Block and Relate as switched on for the lanes
            named = str(cfg.get("screenSet") or "")
            rows = screen_book.books(cost, screen_book.load_set(named) if named else None)
            self.books += [{**b, **self.flags} for b in rows]
        if cfg.get("kept"):  # the Sets of the former lanes that held on executed trades
            self.books += screen_book.kept_books()
        # stop ratio and trail type of each TP step: for Sets without their own exit, or for every Set (stepExitAll)
        self.books = step_exits(self.books, cfg.get("stepExit") or {}, bool(cfg.get("stepExitAll")))
        # relations on paper until their own closed results are net positive again (hours; several windows at once)
        hours = tuple(float(h) for h in cfg.get("netHours") or () if 0 < float(h) <= 72)
        self.net_hours = max(hours, default=0.0)
        if hours:
            self.books = [{**b, "net_hours": hours} for b in self.books]
        # cascaded stages: [[n, min PF], ...], each judging the orders that passed the one before
        stages = tuple((int(n), float(f)) for n, f in cfg.get("stages") or () if 0 < int(n) <= 500 and 0 < float(f) <= 10)
        if stages:
            self.books = [{**b, "stages": stages} for b in self.books]
        # widest stop of every lane entry, as a price fraction (the Sets' own cap stays when it is narrower)
        widest = float(cfg.get("maxStop") or 0)
        if widest > 0:
            widest = max(sc.MIN_SL, min(0.025, widest))
            self.books = [{**b, "stop_cap": min(b.get("stop_cap") or widest, widest)} for b in self.books]
        # parallel last-N lanes with a minimum PF, overall and per TP step
        sizes = tuple(int(n) for n in cfg.get("lastN") or () if 0 < int(n) <= 500)
        self.last_n = max(sizes, default=0)
        if sizes:
            base = float(cfg.get("minPf") or 1.0)
            by_step = {float(k): float(v) for k, v in (cfg.get("stepMinPf") or {}).items()}
            self.books = [{**b, "last_lanes": tuple((n, by_step.get(float(b["steps"][0]), base)) for n in sizes)}
                          for b in self.books]
        self.symbols = [str(s) for s in cfg.get("symbols") or []]
        self.days = max(1.0, min(30.0, float(cfg.get("days") or 4)))
        self.guard_n = int(cfg.get("guardN", 30))
        self.guard_pf = float(cfg.get("guardPf", 1.0))
        # the guard counts only live closes after this time (ms), 0 = all of the last 24 h
        self.guard_since = int(cfg.get("guardSince") or 0)
        self.max_stack = max(0, int(cfg.get("maxStack", 0)))  # 0 = unlimited
        # screened entries only against the market: skipped when more than this share of coins already moved their way
        self.breadth_max = max(0.0, float(cfg.get("breadthMax", 0) or 0))
        self.axis_volume = max(1.0, min(3.0, float(cfg.get("axisVolume") or 1.0)))
        # a block count, the Relate run or Axis adds volume only while its own last N results reach this PF
        self.coord_floor = max(1.0, min(3.0, float(cfg.get("coordMinPf") or COORD_MIN_PF)))
        # volume steps of a Set's own block count and of -Overall (0 = that type off), and the evaluation windows
        step = cfg.get("blockStep")
        self.block_step = None if step is None else max(0.0, min(2.0, float(step)))
        over = cfg.get("blockOverallStep")
        self.overall_step = None if over is None else max(0.0, min(2.0, float(over)))
        sizes = tuple(int(n) for n in cfg.get("coordSizes") or () if 5 <= int(n) <= 1000)
        self.coord_sizes = sizes or coord_auto.SIZES
        self.relate_once = bool(cfg.get("relateOnce", True))  # one order per Set asks a loss run back
        self.block_steps = max(2, min(12, int(cfg.get("blockSteps") or coord_auto.STEPS)))
        self.block_scope = "coin" if cfg.get("blockScope") == "coin" else "set"
        self.max_volume = max(0.0, min(8.0, float(cfg.get("maxVolume") or 0)))  # ceiling of Axis/Block/Relate, 0 = core's
        self.top_volume = max(1.0, min(4.0, float(cfg.get("topVolume") or screen_book.TOP_MULT)))
        self.volume = max(0.5, min(5.0, float(cfg.get("volume") or 1.0)))  # every lane order, times the normal one
        self.cost = cost

    def _fetch(self, symbol: str) -> None:
        now = int(time.time() * 1000)
        want = int(self.days * 1440)
        have = self.bars.get(symbol)
        start = int(have.t[-1]) if have is not None and len(have) else now - want * MINUTE
        # a longer history than the candles held (a raised "days", an older cache) is fetched whole, once a run
        filled = self.__dict__.setdefault("_filled", set())
        if have is not None and len(have) < 0.9 * want and symbol not in filled:
            have, start = None, now - want * MINUTE
        rows: Dict[int, Tuple[float, ...]] = {}
        end = now
        try:
            while end > start:
                got = self.market(KLINES, {"symbol": symbol, "interval": "1m", "endTime": end,
                                           "limit": max(3, min(1440, int((end - start) // MINUTE) + 2))}).get("data") or []
                if not got:
                    break
                for d in got:
                    t = int(d["time"])
                    if t + MINUTE <= now:  # never the forming minute
                        rows[t] = (t, *(float(d[k]) for k in ("open", "high", "low", "close", "volume")))
                oldest = min(int(d["time"]) for d in got)
                if oldest >= end:
                    break
                end = oldest - 1
        except Exception as exc:  # one coin failing only skips that coin
            self.stats["error"] = f"{symbol}: {str(exc)[:80]}"
        if not rows:
            return
        filled.add(symbol)  # also a coin listed later than the range: asked once
        a = [rows[k] for k in sorted(rows)]
        if have is None or len(have) == 0:
            self.bars[symbol] = sc.Bars(*(np.array(c) for c in zip(*a[-want:])))
        else:
            self.bars[symbol] = have.append(a, want)

    # -- warm-up cache -------------------------------------------------------
    def _cache_path(self) -> str:
        folder = os.environ.get("PULSE_DIR") or ""
        return os.path.join(folder, "lane-cache.pkl") if folder else ""

    def _restore(self) -> None:
        """Candles and signal states of the last run: a restart then only reads and computes what is new."""
        self._restored = True
        path = self._cache_path()
        if not path or not os.path.exists(path):
            return
        try:
            with open(path, "rb") as f:
                got = pickle.load(f)
            if got.get("tag") != cache_tag():
                return  # other signal code: computed afresh
            screen_book._STATES.update(got["states"])
            for sym, cols in got["bars"].items():
                self.bars.setdefault(sym, sc.Bars(*cols))
            self.log(f"LANE cache: {len(got['bars'])} coins restored")
        except Exception as exc:
            self.log(f"LANE cache not read: {str(exc)[:120]}")

    def _store(self) -> None:
        path = self._cache_path()
        if not path or time.time() - self._stored < CACHE_EVERY_S:
            return
        self._stored = time.time()
        try:
            got = {"tag": cache_tag(), "states": screen_book._STATES,
                   "bars": {s: tuple(getattr(b, k) for k in "tohlcv") for s, b in self.bars.items()}}
            with open(path + ".tmp", "wb") as f:
                pickle.dump(got, f, protocol=5)
            os.replace(path + ".tmp", path)
        except Exception as exc:
            self.log(f"LANE cache not written: {str(exc)[:120]}")

    def _work(self) -> None:
        t0 = time.time()
        try:
            if not self._restored:
                self._restore()
            # a last-N gate needs the whole fetched history, so does a book judged on past results
            screen_book.HISTORY_MS = 0 if any(b.get("block") or b.get("relate") or b.get("axis") or b.get("last_lanes") or b.get("stages")
                                              for b in self.books) else int(
                (8 + self.net_hours) * 3_600_000)
            wanted = set(self.symbols) | self.extra
            against_btc = any(b.get("screen") and b["screen"][0] in ("trend", "research") for b in self.books)
            list(self._io.map(self._fetch, list(wanted | ({REFERENCE} if against_btc else set()))))
            if against_btc:
                screen_book.REFERENCE = self.bars.get(REFERENCE)
            now = int(time.time() * 1000)
            # a coin whose candles stopped arriving is left out of this minute
            listed = set(self.symbols)
            live = {s: b for s, b in self.bars.items()
                    if s in listed and len(b) > 600 and now - int(b.t[-1]) <= 3 * MINUTE}
            due = []
            per_book: List[list] = [[] for _ in self.books]
            history: List[tuple] = []  # every judged book's closed results: -Overall spans all lanes
            # lane by lane, so only one lane's indicators are in memory at a time;
            # each tape is turned into its Block and Relate figures at once
            cache: dict = {}
            last_lane = None
            for i in sorted(range(len(self.books)), key=lambda i: self.books[i]["lane"]):
                book = self.books[i]
                if book["lane"] != last_lane:
                    cache.clear()
                    last_lane = book["lane"]
                judged = book.get("block") or book.get("relate") or (book.get("axis") and self.axis_volume > 1.0)
                tape: Optional[list] = [] if judged else None
                try:
                    per_book[i] = lane_book.entries(live, self.cost, book, tape, cache,
                                                    since=int(time.time() * 1000) - FRESH_MS)
                    history += tape or []
                except Exception as exc:  # each lane stands alone: the others still run
                    per_book[i], failed = [], f"{book.get('screen') or book.get('signal') or book['lane']}: {str(exc)[:120]}"
                    self.log(f"LANE book error: {failed}")
                    self.stats["bookError"] = failed
            cache.clear()
            self._store()
            self.nets, self.mult = {}, {}
            up = lane_book.breadth_up(live)
            crowded = 0
            # the lanes take turns, so a short margin never leaves one of them out
            for r in [x for turn in zip_longest(*per_book) for x in turn if x is not None]:
                key = (r["symbol"], r["set"])
                if r["net"] is not None or not 0 <= now - r["t"] <= FRESH_MS or self._seen.get(key) == r["t"]:
                    continue
                self._seen[key] = r["t"]
                if r["set"].startswith("x:") and lane_book.crowded(up, r["side"], self.breadth_max):
                    crowded += 1
                    continue
                due.append(candidate(r, self.cost))
                if self.flags["axis"] and "nets" in r:
                    self.nets[(r["symbol"], due[-1].set.id)] = r["nets"]
            self._block(due, per_book, history, int(time.time() * 1000))
            weights = {r["set"]: book["weight"] for book, rows in zip(self.books, per_book) if book.get("weight")
                       for r in rows}
            self._scale(due, weights)
            for c in due:  # Top: a larger order on the performing screened Sets
                if screen_book.is_top(c.set.id[len(PREFIX):]):
                    key = (c.symbol, c.set.id)
                    mult, level = self.mult.get(key, (1.0, 0))
                    self.mult[key] = (mult * self.top_volume, level)
            due.sort(key=lambda c: c.set.sl)  # short of margin, the lower stops open first
            self._due = due
            self.stats.update(coins=len(live), due=len(due), up=round(up, 2), crowded=crowded, tookS=round(time.time() - t0, 1))
            self._ready = True
        except Exception as exc:
            self.stats["error"] = str(exc)[:160]
            self.log(f"LANE error: {self.stats['error']}")

    def _block(self, due: List[ce.Candidate], per_book: List[list], history: List[tuple], now: int) -> None:
        """Axis, Block and Relate volume of the due entries (coord_auto): every block count, the Relate run and the
        Axis signal add volume only while their own closed results pass, per Set and else across all Sets, each with
        an evaluation window chosen again after every N results."""
        if not history or not due:  # nothing to size this minute: the history is replayed only when it is needed
            return
        use: Dict[str, Tuple[str, ...]] = {}
        for book, rows in zip(self.books, per_book):
            on = ("block", "overall") if book.get("block") else ()
            on += ("relate",) if book.get("relate") else ()
            on += ("axis",) if book.get("axis") and self.axis_volume > 1.0 else ()
            for r in rows:
                use[r["set"]] = on
        cfg = self.cfg
        step = 0.1 if self.block_step is None else self.block_step
        coord = coord_auto.CoordAuto(self.coord_floor, cfg.block_window, step, self.max_volume or cfg.block_max_mult,
                                     self.axis_volume,
                                     overall_ratio=step if self.overall_step is None else self.overall_step,
                                     sizes=self.coord_sizes, relate_once=self.relate_once,
                                     steps=self.block_steps, block_scope=self.block_scope)
        coord.replay((t for t in history if t[0] <= now), until=now,
                     use=tuple(sorted({k for on in use.values() for k in on})))
        for c in due:
            name = c.set.id[len(PREFIX):]
            on = use.get(name)
            if on:
                self.mult[(c.symbol, c.set.id)] = coord.multiplier(name, c.symbol, c.dir, on)
        self.stats["coord"] = coord.summary()

    def _scale(self, due: List[ce.Candidate], weights: Dict[str, float]) -> None:
        """The lane volume and a Set's own factor, on top of Axis / Block / Relate. Both count in units of the
        normal order (never under the exchange minimum), so 2 always sends twice the quantity."""
        for c in due:
            factor = self.volume * weights.get(c.set.id[len(PREFIX):], 1.0)
            if factor != 1.0:
                key = (c.symbol, c.set.id)
                mult, level = self.mult.get(key, (1.0, 0))
                self.mult[key] = (mult * factor, level)

    def tick(self, now_ms: int) -> Optional[List[ce.Candidate]]:
        """None until a minute's work is finished; then its due entries, once."""
        if not self.enabled or not self.symbols:
            return None
        if self._thread is not None and self._thread.is_alive():
            return None
        if self._ready:
            self._ready = False
            return self._due
        minute = now_ms // MINUTE
        if minute != self._minute and now_ms % MINUTE >= 1500:
            self._minute = minute
            self._thread = threading.Thread(target=self._work, daemon=True)
            self._thread.start()
        return None

    def paused(self, closes: List[Tuple[int, str, str, int, float]], now_ms: int) -> set:
        """The groups ("lane", "micro") whose live results of the last 24 h read
        under the guard PF: no new entries until they age out."""
        held = set()
        for group in sorted({group_of(c[1]) for c in closes if c[1].startswith(PREFIX)}):
            # lots of one coin and side closing in the same minute are one event, not many
            events: Dict[tuple, List[float]] = {}
            for c in closes:
                if c[1].startswith(PREFIX) and c[0] > max(now_ms - 86_400_000, self.guard_since) and group_of(c[1]) == group:
                    events.setdefault((c[2], c[3], c[0] // MINUTE), []).append(c[4])
            nets = [sum(x) / len(x) for x in events.values()]
            if self.guard_n <= 0 or len(nets) < self.guard_n:
                continue
            nets = nets[-self.guard_n:]
            win, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x <= 0)
            if win < self.guard_pf * loss:
                held.add(group)
        return held


def group_of(set_id: str) -> str:
    """The loss guard's unit. A screened Set is judged with its own timeframe, TP step and side only, so one
    lane never pauses another; Micro (TP steps 1 to 3) of the older lanes is judged on its own."""
    if set_id.startswith(PREFIX + "x:"):
        kind = "top" if screen_book.is_top(set_id[len(PREFIX):]) else "screen"
        got = _UNIT.search(set_id)
        unit = f"-{got.group(1)}m-tp{got.group(2)}" if got else ""
        return f"{kind}-{'short' if set_id.endswith('|S') else 'long'}{unit}"
    return "micro" if any(f"|s{n}|" in set_id for n in (1, 2, 3)) else "lane"


def step_exits(books: list, table: Dict[str, Any], every: bool) -> list:
    """laneBook.stepExit: {"<TP step>": {"ratio": stop in targets, "trail": name}} applied to the books."""
    by_step: Dict[int, Tuple[float, str]] = {}
    for key, row in table.items():
        try:
            ratio, trail = float(row["ratio"]), str(row["trail"])
            sc.trail_params(trail)
            if 0 < ratio <= 6:
                by_step[int(float(key))] = (ratio, trail)
        except (KeyError, TypeError, ValueError):
            continue  # a broken row keeps the Sets' own exit
    out = []
    for book in books:
        own = bool(book.get("ratio", True)) and bool(book.get("trail", True))  # 0 / "" = no exit of its own
        if not every and own:
            out.append(book)
            continue
        for step in book["steps"]:
            ratio, trail = by_step.get(int(step)) or ((book.get("ratio") or lane_book.RATIO),
                                                      (book.get("trail") or lane_book.TRAIL))
            row = {**book, "steps": (step,), "ratio": ratio, "trail": trail}
            if int(step) in by_step:  # a configured trail holds on short steps too
                row["trail_from"] = 0
            out.append(row)
    return out


def candidate(r: Dict[str, Any], cost: float) -> ce.Candidate:
    stream = r["set"].split("|")[0]
    ind, mode = stream.split("@")[0], stream.rsplit(":", 1)[-1]
    lane = r.get("lane", lane_book.LANE)
    spec = sc.ExitSpec(r["step"], r.get("ratio", lane_book.RATIO), r.get("trail", lane_book.TRAIL),
                       r.get("hold") or sc.hold_minutes(lane, r["step"]))
    tp, sl, arm, give = spec.fracs(cost)
    vs = ce.ValidSet(id=PREFIX + r["set"], ind=ind, lane=lane, mode=mode, spec=spec.id, step=r["step"], tp=tp,
                     sl=sl, arm=arm, give=give, ratio=spec.ratio(), hold_min=spec.hold_min, score=float(r["step"]), n=0, pf_long=0.0,
                     avg_long=0.0, side=r["side"])
    return ce.Candidate(r["symbol"], r["side"], vs, r["t"])
