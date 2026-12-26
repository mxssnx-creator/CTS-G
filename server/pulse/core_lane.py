"""Live side of the lane book: fetch the coins' candles once a minute, run
lane_book.entries (the same code as the replay) off the main thread and hand
back the entries that are due now."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

import core_engine as ce
import lane_book
import strategy_core as sc

KLINES = "/openApi/swap/v3/quote/klines"
MINUTE = 60_000
FRESH_MS = 2 * MINUTE  # an entry older than this is not chased
PREFIX = "lane|"


class LaneRunner:
    def __init__(self, market: Any, log: Any) -> None:
        self.market, self.log = market, log
        self.enabled = False
        self.books: List[Dict[str, Any]] = list(lane_book.BOOKS)
        self.symbols: List[str] = []
        self.extra: set = set()  # coins with open lane lots, listed or not
        self.days = 4.0
        self.guard_n, self.guard_pf = 30, 1.0
        self.max_stack = 3  # lots per coin and side, over all Sets
        self.cost = lane_book.COST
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
        self.books = (list(lane_book.BOOKS) + (list(lane_book.MICRO_LOW) if cfg.get("micro") else [])
                      + ([lane_book.LIVE_LOW] if cfg.get("low") else []))
        self.symbols = [str(s) for s in cfg.get("symbols") or []]
        self.days = max(1.0, min(10.0, float(cfg.get("days") or 4)))
        self.guard_n = int(cfg.get("guardN", 30))
        self.guard_pf = float(cfg.get("guardPf", 1.0))
        self.max_stack = max(0, int(cfg.get("maxStack", 3)))  # 0 = unlimited
        self.cost = cost

    def _fetch(self, symbol: str) -> None:
        now = int(time.time() * 1000)
        want = int(self.days * 1440)
        have = self.bars.get(symbol)
        start = int(have.t[-1]) if have is not None and len(have) else now - want * MINUTE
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
        a = [rows[k] for k in sorted(rows)]
        if have is None or len(have) == 0:
            self.bars[symbol] = sc.Bars(*(np.array(c) for c in zip(*a[-want:])))
        else:
            self.bars[symbol] = have.append(a, want)

    def _work(self) -> None:
        t0 = time.time()
        try:
            list(self._io.map(self._fetch, list(set(self.symbols) | self.extra)))
            now = int(time.time() * 1000)
            # a coin whose candles stopped arriving is left out of this minute
            listed = set(self.symbols)
            live = {s: b for s, b in self.bars.items()
                    if s in listed and len(b) > 600 and now - int(b.t[-1]) <= 3 * MINUTE}
            due = []
            per_book = [lane_book.entries(live, self.cost, book) for book in self.books]
            # the lanes take turns, so a short margin never leaves one of them out
            for r in [x for turn in zip_longest(*per_book) for x in turn if x is not None]:
                key = (r["symbol"], r["set"])
                if r["net"] is not None or not 0 <= now - r["t"] <= FRESH_MS or self._seen.get(key) == r["t"]:
                    continue
                self._seen[key] = r["t"]
                due.append(candidate(r, self.cost))
            self._due = due
            self.stats.update(coins=len(live), due=len(due), tookS=round(time.time() - t0, 1))
            self._ready = True
        except Exception as exc:
            self.stats["error"] = str(exc)[:160]
            self.log(f"LANE error: {self.stats['error']}")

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

    def paused(self, closes: List[Tuple[int, str, str, int, float]], now_ms: int) -> bool:
        """The live results of the last 24 h read under the guard PF: no new
        entries until they age out."""
        nets = [c[4] for c in closes if c[1].startswith(PREFIX) and c[0] > now_ms - 86_400_000]
        if self.guard_n <= 0 or len(nets) < self.guard_n:
            return False
        nets = nets[-self.guard_n:]
        win, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x <= 0)
        return win < self.guard_pf * loss


def candidate(r: Dict[str, Any], cost: float) -> ce.Candidate:
    stream = r["set"].split("|")[0]
    ind, mode = stream.split("@")[0], stream.rsplit(":", 1)[-1]
    lane = r.get("lane", lane_book.LANE)
    spec = sc.ExitSpec(r["step"], r.get("ratio", lane_book.RATIO), r.get("trail", lane_book.TRAIL), sc.hold_minutes(lane, r["step"]))
    tp, sl, arm, give = spec.fracs(cost)
    vs = ce.ValidSet(id=PREFIX + r["set"], ind=ind, lane=lane, mode=mode, spec=spec.id, step=r["step"], tp=tp,
                     sl=sl, arm=arm, give=give, hold_min=spec.hold_min, score=float(r["step"]), n=0, pf_long=0.0,
                     avg_long=0.0, side=r["side"])
    return ce.Candidate(r["symbol"], r["side"], vs, r["t"])
