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

Frames (owner 2026-12-25: "niedrigste timeframes ... high frequency"). The same rule on candles of `tf` minutes, each frame its own book with its own Sets, distances and holding
time (in candles); `modes` "fade" trades against the shock, a Set of its own. Every "hour" below is a candle's index (its open time over its length).
`steps` (TP steps of 0.1 %, the cost on top) x `slRatios` add Sets with a fixed target and a fixed stop beside the trailing distances (`stops`). On a frame `stopVolumes` gives the trailing
Sets turnover multiples of their own (absent = `volumes`), `stopModes` their own directions (absent = `modes`) and `hold` the hours they may be held (absent = FRAME_HOLD candles).

Pre-test (`pretest`, owner 2026-12-25: "alle nicht performende indications löschen ... über 10 Tage vortesten"). An indication (with its range and direction) whose paper orders of the last
`days` days are under `atLeast` opens nothing; the verdict is made anew every day, so one that recovers is back by itself. Its paper orders go on and every window still reads them.

Auto minimum PF (`groups.<name>.autoPf`, owner 2027-01-01: "auto calc min PF for each coordinations and Source, Symbol, Type and eval by last N 12", "Auto PF nicht benutzen wenn nicht effektiv oder zu wenige
samples, defaults fallback nutzen"). {"last": 12, "by": ["source", "type", "source+type"], "need": 2, "ask": "range", "default": 0}: each relation of an order (`FLOOR_KEYS`) reads the PF of its own last `last`
results that passed every stage, and learns from what followed earlier such readings which of them paid: "least" a lowest minimum PF, "range" that or a highest PF. What it learned holds only when both halves of its newest
`memory` results have `samples` of them, earned, and beat the default by `better`; else the default holds (`default`: a minimum PF, 0 = every order). `need` of the relations must agree, or the order goes on on paper
and teaches on. Nothing is pooled: every relation's group stands alone.

Ranges (owner 2026-12-25: "Short, Medium, Long coordinations in indications und strategies"). `groups.<name>.ranges` {"short": {...}, "medium": {...}, "long": {...}} gives the short, medium and long
configurations of a group windows of their own, never pooled with another range, and, where set, their own `lanes` / `paths`, `stops` and `pretest`; what a range leaves out it takes from its group.
`groups.<name>.together` true (2027-01-01): the three stay types of their own, with their own paths, stops, pre-test and figures, but a window over a coin or a direction reads the results of all three. Apart, the
same paths delivered PF 1.28 instead of 1.42 over three years of 120 coins: a coin that trends does so for every range.
Always on paper (owner: "immer alle config für ALLE bereits bestehenden lanes fortlaufend prozessieren"): `stops` of a group or range are the distances it trades and `paperOnly` names indications that open nothing, `paper` true is the whole book;
their orders still run and every window reads them. Taking such Sets out instead made the windows of the others worse.
Carrying on (`carry`, owner: "bei 0/0/0 alle direkt weiter plus die zusätzlichen", "0/0/0 erst ab stage Real"): the lane {"n": 0} lets every order of a stage go on. `carry` adds to each chain the ones that
do so at Real and later, so these stages hold all Sets of the one before and those their windows made. Base and Main always judge.

Rebound (2027-01-01, docs/verification/ordinary-progress-20270101.md). On 1-minute candles, `rebound` {} trades against a move of 4 or 8 hours of three standard deviations on the first candle that turns, every TP step from
1 to 32, its stop at most 4 targets; an order does not close at its target, its stop follows from there. A group of its own ("rebound" in `groups`), best behind a weak window of its Set (`{"n": 10, "below": 1}`).

Micro (owner 2026-12-25: "Micro ... special calcs, partials, relations"). On a frame, `micro` {"stops": [0.5, 1]} adds candle patterns, breakouts on turnover and false breakouts, followed and faded, as a group
of their own ("micro" in `groups`): short trailing stops, no target, no turnover multiple. A short trail delivers more than a fixed target of the same distance (1-minute candles, 120 coins).
`slMaxByStep` [[6, 4], [12, 2], [100, 1]] is the largest stop ratio per TP step (owner: "as higher the TP steps, as lower the max SL ratio").

Agreement (`agree` N, for an account too small for every volume; absent = every volume). Live opens a position with ONE volume, and only when at least N orders of the parallel chains ask for it. The book
itself, its windows and its figures stay the same. `agreeLanes` are windows over those positions (last N per stop and direction, direction, coin, all), read like every lane; one open lane lets it open. Measured with 140 chains: the more orders agree, the higher the PF of the position counted once.

Parallel paths (owner 2026-12-25: "Pause und Next lanes ... zusätzlich parallel"). A lane may skip `pause` results after a failed window and stay open for `next` results after a
passed one. `paths` adds whole chains next to `lanes`: every path builds its own Main, Real and Exec Sets from the same Base tape, and every path that passes opens an order of
its own (`Order.volume` counts them; they share entry, stop and exit).

Scope (`by` of a lane). A window reads the results of its own Set; `by` lets a stage of a path judge by another configuration scope instead: the symbol, the symbol and direction,
the stop distance and direction ... always only orders of this path's own tape of that stage.

Block rounds (`rounds`). The Exec results of a group (or those of an earlier stage, `from`) form blocks of `n`; a losing block raises the volume of the group's next Exec orders by one more volume, up to `levels`, until
the group's results since then are back at zero. Counted on paper results of one volume, so a raise never feeds itself. Each entry of `rounds` is its own procedure.

Relate (`relate`, of the book or of a group; owner 2026-12-26: "Steigerung von vol by ratio nach jedem einzelnen Verlust, für jede config set unabhängig .. bis Gewinn und net+"). Every
losing Exec order of a Set raises the volume of its next ones by `ratio` more, up to `steps` times; the raise holds until a win brings the Set's results since the first loss, at the volumes
they had, back to zero. `active` = the first losses are counted and not raised. With `auto` a Set follows every ratio of `ratios` on paper and uses the one with the best PF of its own last
`last` orders, none when no ratio beats the plain volume and 1. Nothing but the Set's own closed orders is read; signals, stops and windows do not change.

Block -Overall (`overall`, of the book or of a group; owner 2026-12-26). Every relation (the indication and direction, the type and direction, the symbol with direction and step, all) times every
block count (1 - 12) is a procedure of its own per group of orders: blocks of n closed Exec results in a row, `steps` of them each with more volume than the one before (`_Round`), the last volume held until the group is net positive.
All of them always run on paper. With `auto` a procedure adds volume only while the orders it had raised (on paper too) earned it: the PF of its newest `last` ones. Only the relations in
`raise` add volume; a relation adds the mean over its counts, times `ratio`. Results count at one volume, so a raise never feeds itself.
Only orders that opened teach a procedure, of Block -Overall and of Relate alike: one that a window behind Block keeps on paper is raised for that window and lost nothing. `windows` with `every`, here and in `block.auto`: each
procedure follows several lengths of its own results and judges by the one that earned most, anew after so many results; `weigh`: a raise is worth 2 - 2 / PF of them (1 at PF 2). Auto block sizes: `within`, only so many
candles after the order; `room`, only with so much left to the target; `times`, the volume. A fast rise right after the entry is what the adds of a sudden fall earn on (2026-12-31: PF 6.5 / 6.3 on the first candle, under 1 after a minute).

Bundles (`bundle`, live only): more positions than that on one candle open as fewer (`packed`); every Set, window and figure stays.

Even volumes (`even`, of the book or of a group; owner 2026-12-26: "increase vol ratios of performing configs which have high pf but less orders to equal"). {"by": "signal+stop+side", "last": 100,
"atLeast": 1.1, "most": 2, "days": 30}: a configuration (its scope) whose own last orders read at least that PF and which closed less volume in the last days than the average one opens with
average / own volume times its volume, at most `most`. Volume, not orders, is counted: one order stands for up to 44 paths, and counting orders lowered the PF on four coin groups. Frequent or failing ones stay at one volume, nothing is ever lowered.

Auto lanes at Base (`auto`, of the book or of a group; owner 2026-12-26: "intelligent auto calc system for last N lanes creation additionally and parallely for Pause, Next"). One more path
beside all others: an order only an Auto lane opened is neither raised by Relate, Block -Overall or Even nor judged by them. At its Base stage a grid of windows (scope x length x weak or strong x Pause x Next, 160 of them) follows every order; every day, per group and direction, the `best` windows
whose admitted orders closed in the last `days` days have the highest PF become its Base lanes, of those that reach `atLeast` in both halves of that time with 20 orders or more. `then` are
the stages behind. Every candidate goes on learning, chosen or not; only results of earlier days choose.

One streaming path for the history, the simulator and the engine: `HourBook.step(hour, candles)` first closes and trails the open paper orders on that candle, then decides the
new ones at its close from orders that had closed on EARLIER candles. Pure Python, no clock, no I/O."""
from __future__ import annotations

import math
from collections import deque
from typing import Any, Deque, Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

import signal_sources

PREFIX = "hour-"
WARMUP = 721                     # candles a symbol needs before its first signal
KEEP = 900                       # candles kept per symbol
MEAN_N = 168                     # the turnover mean: the 7 days before the candle
FRAMES = (-10, 1, 3, 5, 15, 30, 60)   # minutes a candle; under 0: seconds ("10s" in the settings)
SIGNALS: Tuple[Tuple[str, int, float], ...] = (
    *(("channel", k, 0.0) for k in (24, 48, 96, 168, 336, 720)),
    *(("boll", k, q) for k in (20, 50, 100, 200) for q in (2.5, 3.0)),
    *(("move", k, q) for k in (1, 3, 6, 24) for q in (2.0, 3.0, 5.0)),
)
RANGES = {"short": (5, 10), "medium": (16, 24), "long": (48, 96)}                  # candles; each indication runs each range as Sets of its own
INDICATIONS: Tuple[Tuple[str, int, float], ...] = (                                # owner 2026-12-25: Direction, Move, Active and the common ones, each range on its own; off unless listed
    *(("direction", k, 1.0) for ks in RANGES.values() for k in ks),
    *(("move", k, 1.5) for ks in RANGES.values() for k in ks),
    *(("active", k, 1.0) for ks in RANGES.values() for k in ks),
    *(("channel", k, 0.0) for k in (5, 10, 16)),
    *(("rsi", k, 70.0) for ks in RANGES.values() for k in ks),
    *(("turn", k, 0.0) for ks in RANGES.values() for k in ks),
)
FOUR = tuple(x + "-x4" for x in ("rsi-reversal", "trend-reversal-reclaim", "trend-reversal-structure", "wick-reject", "range-sweep"))      # the same rule on bars of four candles that end on EVERY candle (on the hour: rolling 4-hour bars). Cut by the clock, the same rule read PF 0.77 to 1.99 depending on the hour of the cut
SOURCES = tuple(x for x in signal_sources.SOURCES if not x.startswith("qh-")) + FOUR      # the Signal sources (qh-: only on quarter hours of shorter candles)
MICRO: Tuple[Tuple[str, int, float], ...] = (("engulf", 2, 0.0), ("inside", 3, 0.0), ("run", 5, 0.0), ("pin", 15, 0.0), ("pin", 60, 0.0), ("burst", 15, 4.0), ("burst", 60, 4.0), ("sweep", 15, 0.0), ("sweep", 60, 0.0),
    ("rsi", 3, 20.0), ("rsi", 7, 20.0), ("rsi", 7, 30.0), ("rsi", 14, 20.0), ("psar", 1, 20.0), ("psar", 5, 20.0), ("adx", 5, 40.0), ("adx", 14, 30.0))      # `micro`
FLASH: Tuple[Tuple[str, int, float], ...] = (("flash", 18, 4.0), ("flash", 48, 5.0))      # `flash`, 10-second candles only: candles the move took, the coin's own move in percent
FLASH_MARKET, FLASH_TURN = 0.02, 0.001      # the majors' move with it, and what they must have turned back over the last three candles, the coin turning with them
FLASH_MAJORS = ("BTC-USDT", "ETH-USDT", "SOL-USDT", "XRP-USDT", "DOGE-USDT", "BNB-USDT", "ADA-USDT", "LINK-USDT", "AVAX-USDT", "SUI-USDT")
FLASH_AGO = range(0, 19, 3)      # the move may be up to three minutes old when it turns
FLASH_REST = 180                 # candles between two signals of one coin and direction
FLASH_HOLD = 1440                # four hours
FLASH_MEAN = 1440                # candles of the turnover mean; the last 30 must have three times as much
FLASH_DAY = 2e6                  # turnover a day a coin needs
SLOW: Tuple[Tuple[str, int, float], ...] = (("slow", 360, 7.0),)      # `flash.slow`: the coin fell this much within an hour, the majors SLOW_MARKET, and both have turned
SLOW_MARKET, SLOW_TURN, SLOW_LAST, SLOW_MEMORY = 0.03, 0.001, 0.0005, 360      # the majors' moves back over three minutes and thirty seconds; the candles its "losing" looks back
AGAIN: Tuple[Tuple[str, int, float], ...] = (("again", 0, 0.0),)      # `flash.again`: the coin turned, went on to a new low, and turns once more
RUSH: Tuple[Tuple[str, int, float], ...] = (("rush", 6, 1.5), ("rush", 18, 2.0))      # `flash.rush`: candles and percent the majors moved, still moving: WITH the move, a short in a crash, a long in a surge
REBOUND: Tuple[Tuple[str, int, float], ...] = (("rebound", 240, 3.0), ("rebound", 480, 3.0))      # `rebound`, 1-minute candles only: candles the move took, how many standard deviations it was
REBOUND_AGO, REBOUND_MEAN, REBOUND_LEAST = (1, 2, 3), 1440, 0.01      # the move ended so many candles ago; the candles the deviation of one is taken over; and the least it moved
RUSH_COIN = 1.5                  # the coin moved so many times as far
AGAIN_UNTIL = 1080               # candles after a turn in which the next one is a second one
FAR_FROM = 10                    # flash TP steps above it are the group "far": nothing they do reaches the smaller ones
FLASH_STOPS = tuple(round(0.15 + 0.05 * k, 2) for k in range(8))      # percent, the cost on top
ALL_SIGNALS = SIGNALS + INDICATIONS + tuple((x, k, 0.0) for x in SOURCES for k in range(3)) + MICRO + (("climax", 60, 30.0),) + FLASH + SLOW + AGAIN + RUSH + REBOUND        # k: short, medium, long
REBOUND_FROM = len(ALL_SIGNALS) - len(REBOUND)
RUSH_FROM = REBOUND_FROM - len(RUSH)
CLIMAX_AT = RUSH_FROM - 1 - len(FLASH) - len(SLOW) - len(AGAIN)
AGAIN_AT = RUSH_FROM - 1
SLOW_AT = AGAIN_AT - 1
FLASH_FROM = CLIMAX_AT + 1
MICRO_FROM = CLIMAX_AT - len(MICRO)
CLIMAX_WINDOWS = (10, 15, 30, 60)      # candles over any of which the price fell
MICRO_MEAN, MICRO_RANGE, MICRO_TURNOVER = 240, 0.002, 2000.0      # candles of the turnover mean; the mean range of the last 15 candles and the turnover per candle a coin needs
KINDS = ("direction", "move", "active", "channel", "rsi", "turn") + SOURCES
STOPS: Dict[float, int] = {3.0: 240, 5.0: 480, 8.0: 720, 12.0: 720}      # trailing stop distance in percent: hours it may be held
TARGET = {1: 1.0, -1: 0.5}       # the outer exit, far beyond the trail: live needs a target order on the venue, so the rule has the same one
VOLUMES = (5.0, 8.0)
LANES: Tuple[Tuple[Tuple[Any, ...], ...], ...] = (((30, 1.0, True),), ((15, 1.0, True),), ((15, 1.0, True),))       # n, bound, below[, pause, next]
FRAME_HOLD = 240                 # candles a Set of a shorter frame may be held
BLOCK = (1.5, 1)                 # the Block add of an Exec order: at so many stop distances in its favour, in volumes of the order
SCOPES = ("set", "symbol", "symbol+side", "symbol+stop+side", "stop+side", "signal+side", "side", "all", "step+side", "exit+side", "signal+stop+side")      # exit: step, stop and fade of a Set
SCOPE_KEYS = {"symbol": lambda s, symbol: symbol, "symbol+side": lambda s, symbol: (symbol, s.side), "symbol+stop+side": lambda s, symbol: (symbol, s.stop, s.side),
              "stop+side": lambda s, symbol: (s.stop, s.side), "signal+side": lambda s, symbol: (s.signal, s.side), "side": lambda s, symbol: s.side, "all": lambda s, symbol: 0,
              "step+side": lambda s, symbol: (s.step, s.fade, s.side), "exit+side": lambda s, symbol: (s.step, s.stop, s.fade, s.side), "signal+stop+side": lambda s, symbol: (s.signal, s.stop, s.side)}
REVERSALS = tuple(x for x in SOURCES if x.endswith(("-reversal", "bounce")) or x.startswith("trend-reversal") or x in ("wick-reject", "range-sweep")) + FOUR
GROUPS = ("shock", "indications", "signals", "reversal", "steps", "micro", "climax", "flash", "slow", "far", "again", "rush", "rebound")                  # each judged on its own: a pooled window never mixes them, and each may have paths of its own ("beside": true = as well as the book's)
CARRY = (0, 1.0, False)          # the lane 0/0/0: no window, every Set and order of the stage goes on
STAGE_NAMES = ("base", "main", "real", "exec", "end")


class HourSet(NamedTuple):
    signal: int
    volume: float
    stop: float                  # percent
    hold: int                    # hours
    side: int
    fade: bool = False           # against the shock
    tf: int = 60
    step: int = 0                # a TP step: its target and stop stand still; 0 = the stop trails
    target: float = 0.0          # percent
    ratio: float = 0.0           # stop in targets; a flash Set: its stop in percent before the cost

    @property
    def group(self) -> int:
        kind = ALL_SIGNALS[self.signal][0]
        return 12 if self.signal >= REBOUND_FROM else 11 if self.signal >= RUSH_FROM else 10 if self.signal == AGAIN_AT else 8 if self.signal == SLOW_AT else (9 if self.step > FAR_FROM else 7) if self.signal >= FLASH_FROM else 6 if self.signal == CLIMAX_AT else 4 if self.step else 5 if self.signal >= MICRO_FROM else 0 if self.signal < len(SIGNALS) else 1 if kind not in SOURCES else 3 if kind in REVERSALS else 2

    @property
    def range(self) -> str:
        """Short, medium or long: the candles its indication looks back ("" for the shock family and the TP steps)."""
        kind, k, _ = ALL_SIGNALS[self.signal]
        if self.step or self.signal < len(SIGNALS) or self.signal >= MICRO_FROM:
            return ""
        return signal_sources.RANGES[k] if kind in SOURCES else next((name for name, ks in RANGES.items() if k <= max(ks)), "long")

    @property
    def pack(self) -> str:
        kind, k, q = ALL_SIGNALS[self.signal]
        if kind in SOURCES:
            kind, k = kind + "-", signal_sources.RANGES[k]
        return (PREFIX if self.tf == 60 else f"m{self.tf}-" if self.tf > 0 else f"s{-self.tf}-") + f"{kind}{k}" + (f"x{q:g}" if q else "") + ("-fade" if self.fade else "")

    @property
    def id(self) -> str:
        return f"{self.pack}:{'L' if self.side > 0 else 'S'}:{label(self.tf)}:v{self.volume:g}:" + (f"st{self.step:g}sl{self.ratio:g}" if self.signal >= FLASH_FROM else f"st{self.step}r{self.ratio:g}" if self.step else f"tr{self.stop:g}")


def label(tf: int) -> str:
    return "1h" if tf == 60 else f"{tf}m" if tf > 0 else f"{-tf}s"


def seconds(tf: int) -> int:
    return tf * 60 if tf > 0 else -tf


def frame_of(raw: Any) -> Any:
    """The frame a setting names: 1, 3 ... 60 or "10s"; None when there is none of that length."""
    raw = -10 if raw == "10s" else raw
    return raw if type(raw) is int and raw in FRAMES else None


class Order:
    __slots__ = ("set_i", "symbol", "entry_hour", "entry", "best", "level", "end", "stage", "add", "add_hour", "levels", "volume", "raised", "ratios", "blocks", "even", "auto", "sizes", "asked", "backs", "judged", "axis", "partial", "brings", "half", "split", "extra", "downs", "low", "high", "size", "may", "goes")

    def __init__(self, set_i: int, symbol: str, hour: int, price: float, stop: float, hold: int, levels: Tuple[int, ...], volume: int) -> None:
        self.set_i, self.symbol, self.entry_hour, self.entry, self.best, self.level, self.end = set_i, symbol, hour, price, 0.0, -stop, hour + hold
        self.stage, self.levels, self.volume = max(0, levels[0]), levels, volume   # stages passed on the first path, on every path, and the volumes: one per path that passed, times the rounds
        self.add_hour = -1
        self.raised, self.ratios = 0.0, None                          # Relate and Block -Overall: how much more than one volume it opens with; and the volumes of every ratio Relate follows
        self.auto = 0                                                 # Auto lanes: which candidates let it in (one bit each)
        self.even: Any = None                                         # Even volumes: the configuration it counts for
        self.blocks: Tuple[int, ...] = ()                             # Block -Overall: the level of every procedure at the entry
        self.add = 0.0                                                # the price of its Block add, 0 = none yet
        self.sizes: List[Tuple[float, int, float]] = []               # Auto block sizes reached so far, smallest first: price, candle, the volume it was made with (0 = followed on paper)
        self.asked: Tuple[float, ...] = ()                            # Auto minimum PF: what every relation read at the entry, on an order all stages let through
        self.backs: Tuple[float, ...] = ()                            # Relate -Overall: what every procedure asked for at the entry
        self.brings: Tuple[float, ...] = ()                           # the same: what it took one volume to bring back with a win
        self.axis: Any = None                                         # Axis: the lanes open at the entry, per relation as bits; None = it teaches none
        self.partial = 0.0                                            # what those that may added to `raised`
        self.half: Tuple[int, ...] = ()                               # `half`: the candles on which its parts left with a gain, one a step
        self.split: Dict[int, int] = {}                               # `half.add`: the Block sizes a part of which left with a gain, and the candle
        self.downs: List[Tuple[float, int, float]] = []               # DCA: as `sizes`, each so far against the order
        self.extra: Dict[int, float] = {}                             # Block -Active: how much of a size's volume came from the losses before it
        self.goes = True                                              # it is on the side most open orders of its group are on
        self.size, self.may = 1.0, True                               # `majority`: the part of its volume it opens with, and whether it may be raised
        self.low, self.high = math.inf, 0.0                           # a candle that stays between these prices changes nothing about it
        self.judged = False                                           # it counts in a window that reads results after Block and Relate, so both work on it, on paper too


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
    volume: int = 0              # the Exec orders it stands for: one per path that passed at the entry
    raised: float = 0.0          # Relate, Block -Overall: this much more than that volume (0.5 = half of it on top)
    sizes: Tuple[Tuple[float, int, float, float], ...] = ()      # Auto block sizes it reached: stop distances, candle, net result per unit, volume (0 = on paper only)
    half: Tuple[int, ...] = ()   # `half`: the candles on which a part of it left with a gain, one a step (`net` holds all of them)
    dca: Tuple[Tuple[float, int, float, float], ...] = ()      # DCA at stage Real, as `sizes`: stop distances against it, candle, result, volume (0 = on paper)
    parts: Tuple[Tuple[int, float, float], ...] = ()      # with `half.add` or Block -Active, per size: the candle its part left on (-1 = none), its result had it stayed whole, the volume the losses before it added


SCALE_I = 1 << 110
SCALE = float(SCALE_I)


class _Lane:
    """One last-N window of one stage's Set: running sums over its newest n closed orders. After a failed window `pause` results are not judged; a passed one holds for `next`."""
    __slots__ = ("n", "bound", "below", "pause", "next", "rows", "open", "left", "up", "down", "after")

    def __init__(self, n: int, bound: float, below: bool, pause: int = 0, next: int = 1, after: bool = False) -> None:
        self.after = after                                            # reads an order with what Block and Relate made of it
        self.n, self.bound, self.below, self.pause, self.next, self.rows, self.open, self.left = n, bound, below, pause, next, deque(), n == 0, 0
        self.up = self.down = 0

    def push(self, net: float) -> None:
        if not self.n:                                                # 0/0/0: everything goes on
            return
        x = int(net * SCALE)                                          # exact sums at any window length: the float of the whole number is the correctly rounded sum, as fsum gives it
        self.rows.append(x)
        if x > 0:
            self.up += x
        else:
            self.down -= x
        if len(self.rows) > self.n:
            x = self.rows.popleft()
            if x > 0:
                self.up -= x
            else:
                self.down += x
        if self.left:
            self.left -= 1
        elif len(self.rows) >= self.n:
            gain = self.up / SCALE_I
            weak = gain < self.bound * (self.down / SCALE_I)
            self.open = weak if self.below else not weak and gain > 0
            self.left = self.next - 1 if self.open else self.pause

    def passes(self) -> bool:
        return self.open


class _Bank:
    """Many windows on one tape at once, each exactly a `_Lane`: the sums are kept once per length and judged once per bound; Pause and Next are the result number a window is judged at again."""
    __slots__ = ("lanes", "rows", "sums", "at", "due", "open")

    def __init__(self, lanes: Tuple[Any, ...]) -> None:
        self.lanes, self.rows, self.at, self.open = lanes, deque(maxlen=lanes[0]), 0, lanes[1]
        self.sums, self.due = [[0, 0] for _ in lanes[2]], {1: lanes[3]}

    @staticmethod
    def plan(lanes: Sequence[Tuple[int, Tuple[Any, ...]]]) -> Tuple[Any, ...]:
        """(bit, window) of every candidate as (longest, always open, per length [(bound, weak, its bits)], all judged, per hold its bits, per rest its bits)."""
        always, every, by, hold, rest = 0, 0, {}, {}, {}
        for j, (n, bound, below, *more) in lanes:
            bit, pause, follow = 1 << j, *((*more, 0, 1)[:2] if more else (0, 1))
            if not n:
                always |= bit
                continue
            every |= bit
            kinds = by.setdefault(n, {})
            kinds[bound, below] = kinds.get((bound, below), 0) | bit
            hold[follow] = hold.get(follow, 0) | bit
            rest[pause + 1] = rest.get(pause + 1, 0) | bit
        return max(by, default=1), always, tuple((n, tuple((*k, bits) for k, bits in kinds.items())) for n, kinds in sorted(by.items())), every, tuple(hold.items()), tuple(rest.items())

    def push(self, net: float) -> None:
        x, rows = int(net * SCALE), self.rows
        have, good, full = len(rows), 0, 0
        self.at += 1
        due = self.due.pop(self.at, 0)
        for total, (n, kinds) in zip(self.sums, self.lanes[2]):
            if x > 0:
                total[0] += x
            else:
                total[1] -= x
            if have >= n:
                old = rows[-n]
                if old > 0:
                    total[0] -= old
                else:
                    total[1] += old
            if have + 1 >= n:
                gain, loss = total[0] / SCALE_I, total[1] / SCALE_I
                for bound, below, bits in kinds:
                    full |= bits
                    weak = gain < bound * loss
                    if weak if below else not weak and gain > 0:
                        good |= bits
        rows.append(x)
        passed, failed, later = due & good, due & full & ~good, self.due
        self.open = self.open & ~failed | passed
        wait = due & ~full                                            # too few results: asked again at the next one
        if wait:
            later[self.at + 1] = later.get(self.at + 1, 0) | wait
        for which, steps in ((passed, self.lanes[4]), (failed, self.lanes[5])):
            for step, bits in steps if which else ():
                if which & bits:
                    later[self.at + step] = later.get(self.at + step, 0) | which & bits


class _Round:
    """One Block procedure of one group (owner 2027-01-01): blocks of n closed Exec results, one after the other: count 4 with 3 steps is 4, 4, 4 = 12 orders. A first block that lost raises the volume of the
    next one by a step; every further block that ends while the lane is not net positive raises it by one more, whatever that block itself brought; at the last step the volume stays. It is back at one volume with
    the result that makes the net since the first block positive, and a new block begins."""
    __slots__ = ("n", "top", "count", "sum", "net", "level")

    def __init__(self, n: int, top: int) -> None:
        self.n, self.top, self.count, self.sum, self.net, self.level = n, top, 0, 0.0, 0.0, 0

    def push(self, net: float) -> None:
        self.sum += net
        self.count += 1
        if self.level:
            self.net += net
            if self.net > 0:                                          # net positive: the volume of one, and a new block
                self.level, self.net, self.sum, self.count = 0, 0.0, 0.0, 0
                return
        if self.count == self.n:
            if self.level:
                self.level = min(self.top, self.level + 1)
            elif self.sum < 0 and self.top:
                self.level, self.net = 1, self.sum
            self.sum, self.count = 0.0, 0


class _Relate:
    """The Relate state of one Set: per ratio the losses since its last recovery and the net since then, and its newest orders as (net, the volume each ratio had for it)."""
    __slots__ = ("rule", "losses", "net", "seen")

    def __init__(self, rule: Tuple[Any, ...]) -> None:
        self.rule, self.losses, self.net, self.seen = rule, [0] * len(rule[1]), [0.0] * len(rule[1]), deque(maxlen=rule[4])

    def volumes(self) -> Tuple[float, ...]:
        """What an order would open with now, per ratio."""
        _, ratios, active, steps, _, _ = self.rule
        return tuple(1.0 + ratio * min(steps, max(0, n - active)) for ratio, n in zip(ratios, self.losses))

    def choose(self) -> int:
        """The ratio this Set uses now, -1 = none."""
        if not self.rule[5]:
            return 0
        if len(self.seen) < RELATE_MIN:
            return -1
        def pf(k: int) -> float:
            rows = [net * (volumes[k] if k >= 0 else 1.0) for net, volumes in self.seen]
            return math.fsum(x for x in rows if x > 0) / max(-math.fsum(x for x in rows if x < 0), 1e-12)
        best = max(range(len(self.rule[1])), key=pf)
        return best if pf(best) > max(1.0, pf(-1)) else -1

    def push(self, net: float, volumes: Tuple[float, ...]) -> None:
        self.seen.append((net, volumes))
        for k, volume in enumerate(volumes):
            if net < 0:
                self.losses[k] += 1
                self.net[k] += net * volume
            elif self.losses[k]:
                self.net[k] += net * volume
                if self.net[k] >= 0:
                    self.losses[k], self.net[k] = 0, 0.0


RELATE_MIN = 5                                                        # orders of its own a Set needs before Auto compares its ratios


class _Overall:
    """One procedure of Block -Overall: its round, and what the orders it had raised brought."""
    __slots__ = ("round", "seen", "skip", "more", "usual", "size", "said", "joint")

    def __init__(self, n: int, levels: int, last: int, skip: int = 0) -> None:
        self.round, self.seen, self.skip, self.size = _Round(n, levels + skip), (), skip, last      # no deque before its first raised order: most lanes never have one
        self.said = 0.0, None                                         # the book's last verdict, good until the next result (a report asks _works)
        self.joint: Optional[_Joint] = None                            # `judge` "count": who says whether it may raise instead of its own results
        self.more, self.usual = 0.0, None          # grow "auto": the volume of its step, and what its processed orders brought with one volume

    @property
    def level(self) -> int:
        """The step it opens with now: the first ones it skips (-Active) are none."""
        return max(0, self.round.level - self.skip)

    def step(self, net: float, weighed: float) -> None:
        """An order of its is processed (grow "auto"): on a new step the volume with which a block of its usual orders earns the open loss."""
        before = self.level
        self.round.push(weighed)
        if not self.level:
            self.more = 0.0
        elif self.level > before:
            earns = self.round.n * math.fsum(x for x in self.usual if x > 0) / len(self.usual)
            self.more = max(self.more, -self.round.net / earns if earns else 0.0)

    def works(self, least: float) -> bool:
        if self.joint is not None:
            return self.joint.works(least)
        if self.said[0] != least:
            self.said = least, self._works(least)
        return self.said[1]

    def _works(self, least: float) -> bool:
        if len(self.seen) < RELATE_MIN:
            return False
        return math.fsum(x for x in self.seen if x > 0) >= least * -math.fsum(x for x in self.seen if x < 0)

    def note(self, net: float, least: float) -> None:
        self._keep(net)

    def _keep(self, net: float) -> None:
        if not self.seen:
            self.seen = deque(maxlen=self.size)
        self.seen.append(net)
        self.said = 0.0, None

    def edge(self) -> float:
        return _edge(self.seen)


def _edge(rows: Iterable[float]) -> float:
    """How much of a raise its results are worth (`weigh`): 1 at PF 2, 0.67 at 1.5, 1.33 at 3, at most 2; nothing at 1 and under."""
    up = down = 0.0
    for x in rows:
        if x > 0:
            up += x
        else:
            down -= x
    return max(0.0, 2.0 * (1.0 - down / up)) if up else 0.0


class _Windowed(_Overall):
    """The same with a window of its own (`windows`, `every`): each length follows on paper what its verdicts let through, and after every so many results the one that earned the most judges on."""
    __slots__ = ("windows", "every", "left", "last", "let")

    def __init__(self, n: int, levels: int, last: int, windows: Tuple[int, ...], every: int, skip: int = 0) -> None:
        super().__init__(n, levels, max(*windows, last), skip)
        self.windows, self.every, self.left, self.last = windows, every, every, last
        self.let = [deque(maxlen=WINDOW_MEMORY) for _ in windows]

    def _passes(self, n: int, least: float) -> bool:
        rows = self.seen
        n = min(n, len(rows))
        if n < RELATE_MIN:
            return False
        up = down = 0.0
        for k in range(1, n + 1):
            x = rows[-k]
            if x > 0:
                up += x
            else:
                down -= x
        return up >= least * down

    def _works(self, least: float) -> bool:
        return self._passes(self.last, least)

    def edge(self) -> float:
        return _edge(list(self.seen)[-self.last:])

    def note(self, net: float, least: float) -> None:
        for n, let in zip(self.windows, self.let):
            let.append(net if self._passes(n, least) else 0.0)
        super().note(net, least)
        self.left -= 1
        if self.left <= 0:
            earned = [math.fsum(let) for let in self.let]
            self.left, self.last = self.every, self.windows[earned.index(max(earned))]


WINDOW_MEMORY = 60                                                    # results of a procedure its window lengths are compared on


def _own(s: "HourSet") -> int:
    """The groups that share their procedures with nobody: what follows all orders, a symbol or an indication keeps them apart. 0 = the groups that go together."""
    return s.group if s.group >= 8 else 0


RELATIONS = {"indication": lambda s, symbol: (s.signal, s.side, _own(s)), "type": lambda s, symbol: (s.group, s.side), "symbol+side+step": lambda s, symbol: (symbol, s.side, s.stop, s.step),
             "overall": lambda s, symbol: _own(s), "set": lambda s, symbol: s}
RELATIONS_ON = ("indication", "type", "symbol+side+step", "overall")      # those that are followed when a setting names none


AUTO_RISK = 40.0


BLOCK_RAISE = ("symbol+side+step",)                                   # whose lanes raise unless the settings say otherwise: the coin, direction, TP step and stop an order belongs to
BLOCK_COUNTS = tuple(range(1, 13))                                    # every block count runs as a lane of its own
STEPS_MOST = 12                                                       # blocks in a row, each with more volume than the one before


def _raises_of(raw: Dict[str, Any], default: int = 2) -> int:
    """`steps` 3 = three blocks in a row at 1, 1 + ratio and 1 + 2 x ratio volumes, the last one held until net positive: how often the volume goes up. `levels` says that number itself (earlier settings)."""
    steps, levels = raw.get("steps"), raw.get("levels")
    return steps - 1 if type(steps) is int and 2 <= steps <= STEPS_MOST else levels if type(levels) is int and 1 <= levels < STEPS_MOST else default


class _Joint:
    """Whether a block count (with its -Active), or an active of Relate, is worth its volume: the raises of all its lanes in one group of orders judged together, every candle with results one sample. `windows`: the
    numbers of samples it chooses from, anew after every `every` of them, by what each would have let through."""
    __slots__ = ("windows", "every", "rows", "let", "now", "sum", "left", "last", "known")

    def __init__(self, windows: Tuple[int, ...], every: int) -> None:
        self.windows, self.every, self.left, self.last = windows, every, every, windows[len(windows) // 2]
        self.rows: deque = deque(maxlen=windows[-1])
        self.let = [deque(maxlen=WINDOW_MEMORY) for _ in windows]
        self.now, self.sum, self.known = None, 0.0, (0.0, None)

    def _passes(self, n: int, least: float) -> bool:
        n = min(n, len(self.rows))
        if n < RELATE_MIN:
            return False
        rows = list(self.rows)[-n:]
        return math.fsum(x for x in rows if x > 0) >= least * -math.fsum(x for x in rows if x < 0)

    def push(self, moment: int, net: float, least: float) -> None:
        if moment != self.now:
            if self.now is not None:
                for n, let in zip(self.windows, self.let):
                    let.append(self.sum if self._passes(n, least) else 0.0)
                self.rows.append(self.sum)
                self.left -= 1
                if self.left <= 0:
                    earned = [math.fsum(let) for let in self.let]
                    self.left, self.last = self.every, self.windows[earned.index(max(earned))]
                self.known = (0.0, None)
            self.now, self.sum = moment, 0.0
        self.sum += net

    def works(self, least: float) -> bool:
        if self.known[0] != least:
            self.known = least, self._passes(self.last, least)
        return self.known[1]


JOINT = (20, 40, 80, 160, 320), 60                                    # samples a joint judgement chooses from, and after how many anew, unless the settings name others


def _joint_of(raw: Dict[str, Any]) -> Optional[Tuple[Tuple[int, ...], int]]:
    """`judge` "count": the lanes of one block count (an active of Relate) in a group of orders are judged together, with `windows` and `every`; absent = every lane by itself."""
    if raw.get("judge") != "count":
        return None
    windows, every = _windows_of(raw)
    return windows or JOINT[0], every if "every" in raw else JOINT[1]


def majority_of(raw: Any) -> Optional[Tuple[float, float, int, bool]]:
    """`majority` {"against": 0.25, "raise": 0.7, "last": 1000, "dca": true} (2027-01-01, for the losing days): what the open orders of a group (shock, indications, ...) say about the next one. One whose side is not the one most of them are
    on opens with `against` of its volume; Block -Overall, Relate and Axis raise only one that goes with the majority and whose coin and side hold at least as many orders of the group as `raise` of its newest `last`
    orders found there (0 = any). Only orders that opened on earlier candles count; which orders open does not change, Block adds keep their volumes, and with `dca` only an
    order that goes with the majority is bought after a fall (the others are followed on paper). None = off."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return None
    real = lambda key, default, low, high: float(raw[key]) if type(raw.get(key)) in (int, float) and low <= raw[key] <= high else default
    return real("against", 0.25, 0.05, 1.0), real("raise", 0.7, 0.0, 0.99), raw["last"] if type(raw.get("last")) is int and 50 <= raw["last"] <= 5000 else 1000, raw.get("dca") is True


def overall_of(raw: Any) -> Optional[Tuple[Any, ...]]:
    """{"relations": [...], "counts": [1, ..., 12], "raise": ["symbol+side+step"], "ratio": 0.5, "steps": 3, "last": 30, "atLeast": 1.0, "auto": true, "windows": [5, 10, 20, 40, 80], "every": 12, "volumes": true, "grow": "auto", "risk": 60, "active": [0, 1, 2], "full": true}
    as (relations, counts, those that raise, ratio, levels, last, least PF, auto, windows, every, weigh, volumes, grow, full, most, actives, risk, joint judgement).
    `grow` "auto": a lane calculates every step itself: the volume with which one more block of its usual orders (what its newest `last` processed ones earned) brings its open loss back, never less than the step before.
    `risk`: an order and what a lane adds to it lose at most so many percent at their stop, so a thin stop may be raised further than a wide one. "auto" always has one (40 when none is named): without it a lane asked for eleven million volumes.
    `active` [0, 1, 2] (-Active): beside every lane one that skips its first so many steps: it opens those with one volume and raises from the next on, with the same number of steps. Each is a lane of its own, with its own way back and its own judgement.  `full`: an order gets the mean of the lanes that raise it now; without it each is a share of all counts. `most`: the volume on top, at most. `grow` 1.5: a step has that many times the volume of the step before.
    `volumes` (2027-01-01): a procedure is back at zero when its orders are with the volume it opened them with; without it every order counts as one volume. `windows`: every procedure picks the length it is judged by itself, anew after `every` results; none = `last` for all. On by default (owner 2026-12-26), with these values; False or {"enabled": false} = off, None. `raise` [] = every relation is only followed."""
    if raw is False or isinstance(raw, dict) and raw.get("enabled") is False:
        return None
    raw = raw if isinstance(raw, dict) else {}
    names = lambda key, default: tuple(x for x in RELATIONS if x in raw[key]) if isinstance(raw.get(key), (list, tuple)) else default
    relations = names("relations", RELATIONS_ON)
    counts = tuple(sorted({n for n in raw["counts"] if type(n) is int and 1 <= n <= 100})) if isinstance(raw.get("counts"), (list, tuple)) else BLOCK_COUNTS
    whole = lambda key, default, low, high: raw[key] if type(raw.get(key)) is int and low <= raw[key] <= high else default
    real = lambda key, default, low, high: float(raw[key]) if type(raw.get(key)) in (int, float) and low <= raw[key] <= high else default
    return (relations, counts, tuple(x for x in names("raise", BLOCK_RAISE) if x in relations), real("ratio", 0.5, 0.05, 3.0), _raises_of(raw), whole("last", 30, 5, 250), real("atLeast", 1.0, 0.5, 5.0),
            raw.get("auto") is not False, *_windows_of(raw), raw.get("weigh") is True, raw.get("volumes") is True, -1.0 if raw.get("grow") == "auto" else real("grow", 0.0, 1.05, 5.0), raw.get("full") is True, real("most", 0.0, 0.05, 50.0),
            tuple(sorted({n for n in raw["active"] if type(n) is int and 0 <= n <= 12})) or (0,) if isinstance(raw.get("active"), (list, tuple)) else (0,), real("risk", AUTO_RISK if raw.get("grow") == "auto" else 0.0, 0.1, 1000.0), _joint_of(raw)) if relations and counts else None


def lane_volume(rule: Tuple[Any, ...], got: "_Overall", stop: float) -> float:
    """What a Block -Overall lane adds to an order with this stop (percent) on the step it is at, in volumes."""
    if not got.level:
        return 0.0
    more = got.more if rule[12] < 0 else rule[12] ** got.level - 1.0
    if rule[16]:
        more = min(more, max(0.0, rule[16] / stop - 1.0))
    return min(more, rule[14]) if rule[14] else more


PARTIES = {"overall": lambda s, symbol: _own(s), "type": lambda s, symbol: (s.group, s.side), "indication": lambda s, symbol: (s.signal, s.side, _own(s)), "symbol": lambda s, symbol: (symbol, s.side, _own(s)),
           "step": lambda s, symbol: (s.step, s.stop, s.side, _own(s)), "set": None}      # whose orders one procedure of the Auto block sizes and of Relate -Overall follows; "set": the Set alone
BLOCK_SIZES = (1.0, 1.5, 2.0, 3.0)                                    # stop distances in favour


class _Moments:
    """What the newest hours brought one procedure. All results of one hour are one: a burst closes dozens of orders at once and says one thing."""
    __slots__ = ("rows", "known")

    def __init__(self, last: int) -> None:
        self.rows: deque = deque(maxlen=last)
        self.known: Optional[bool] = None

    def push(self, moment: int, net: float) -> None:
        rows, self.known = self.rows, None
        if rows and rows[-1][0] == moment:
            rows[-1][1] += net
            rows[-1][2] += 1
        else:
            rows.append([moment, net, 1])

    def works(self, least: float, weak: bool) -> bool:
        """Its gains against its losses: at least that PF, or under it when a weak stretch is asked for. Too few hours = no."""
        if self.known is None:
            means = [total / count for _, total, count in self.rows]
            enough = math.fsum(x for x in means if x > 0) >= least * -math.fsum(x for x in means if x < 0)
            self.known = len(means) >= RELATE_MIN and enough != weak
        return self.known

    def edge(self) -> float:
        return _edge([total / count for _, total, count in self.rows])


class _Chosen(_Moments):
    """The same with a window of its own (`windows`, `every`), chosen as in `_Windowed`, an hour with results being one."""
    __slots__ = ("windows", "every", "left", "last", "let")

    def __init__(self, last: int, windows: Tuple[int, ...], every: int) -> None:
        super().__init__(max(*windows, last) + 1)                     # the hour that is judged beside the longest length before it
        self.windows, self.every, self.left, self.last = windows, every, every, last
        self.let = [deque(maxlen=WINDOW_MEMORY) for _ in windows]

    def _passes(self, means: List[float], n: int, least: float, weak: bool) -> bool:
        means = means[-n:]
        return len(means) >= RELATE_MIN and (math.fsum(x for x in means if x > 0) >= least * -math.fsum(x for x in means if x < 0)) != weak

    def push(self, moment: int, net: float, least: float = 1.0, weak: bool = False) -> None:
        if self.rows and self.rows[-1][0] != moment:                  # the hour before is complete: what each length had let through of it
            means = [total / count for _, total, count in self.rows]
            for n, let in zip(self.windows, self.let):
                let.append(means[-1] if self._passes(means[:-1], n, least, weak) else 0.0)
            self.left -= 1
            if self.left <= 0:
                earned = [math.fsum(let) for let in self.let]
                self.left, self.last = self.every, self.windows[earned.index(max(earned))]
        super().push(moment, net)

    def works(self, least: float, weak: bool) -> bool:
        if self.known is None:
            self.known = self._passes([total / count for _, total, count in self.rows], self.last, least, weak)
        return self.known

    def edge(self) -> float:
        return _edge([total / count for _, total, count in self.rows][-self.last:])


def _windows_of(raw: Dict[str, Any]) -> Tuple[Tuple[int, ...], int]:
    """`windows`, `every`: the lengths a procedure chooses from by itself, and after how many results anew; () = `last` for all."""
    rows = tuple(sorted({n for n in raw["windows"] if type(n) is int and RELATE_MIN <= n <= 500})) if isinstance(raw.get("windows"), (list, tuple)) else ()
    return rows, raw["every"] if type(raw.get("every")) is int and 1 <= raw["every"] <= 500 else 12


def _judge_of(raw: Dict[str, Any], last: int) -> Tuple[Any, ...]:
    """What the Auto evaluations share: "relations", "last" (hours with results), "atLeast" (PF), "ask" "strong" / "weak", "votes" (0 = each relation that works gives its share, n = all of it from n on)."""
    names = tuple(x for x in PARTIES if x in raw["relations"]) if isinstance(raw.get("relations"), (list, tuple)) else ()
    whole = lambda key, default, low, high: raw[key] if type(raw.get(key)) is int and low <= raw[key] <= high else default
    real = lambda key, default, low, high: float(raw[key]) if type(raw.get(key)) in (int, float) and low <= raw[key] <= high else default
    return names or tuple(PARTIES), whole("last", last, RELATE_MIN, 250), real("atLeast", 1.0, 0.1, 10.0), raw.get("ask") != "strong", whole("votes", 0, 0, len(PARTIES))


def sizes_of(raw: Any) -> Optional[Tuple[Any, ...]]:
    """`block` {"auto": {"relations": [...], "last": 50, "atLeast": 1.0, "ask": "weak", "votes": 0}, "sizes": [1, 1.5, 2, 3], "ratio": "stop"} as (sizes in stop distances, volume of each, relations, last, least, weak, votes).
    Every size x relation is a procedure of its own over what that add would have brought every order, made or not. `ratio` "stop": the add risks no more than its order, 1 / (1 + size). None = one fixed add."""
    if not isinstance(raw, dict) or raw.get("enabled") is False or not (raw.get("auto") is True or isinstance(raw.get("auto"), dict)):
        return None
    sizes, share = _numbers(raw.get("sizes"), BLOCK_SIZES, 0.1, 10.0), raw.get("ratio")
    times = float(raw["times"]) if type(raw.get("times")) in (int, float) and 0.1 <= raw["times"] <= 10 else 1.0
    volumes = tuple(times * (float(share) if type(share) in (int, float) and 0.05 <= share <= 10 else 1.0 / (1.0 + x)) for x in sizes)
    return (sizes, volumes, *_judge_of(raw["auto"] if isinstance(raw["auto"], dict) else {}, 50))


DCA_SIZES = (0.25, 0.5)                                               # stop distances against the order


def dca_of(raw: Any) -> Optional[Tuple[Any, ...]]:
    """`dca` {"sizes": [0.25, 0.5], "auto": {"relations": [...], "last": 50, "atLeast": 1.0, "ask": "strong", "votes": 0}, "times": 1} in the form of `sizes_of`; None = off. DCA at stage Real (owner 2027-01-01): an order that passed every stage gets an
    add on the first candle that closes so far against it, which leaves with it at its stop. Never a wider stop, never with less room to it than two costs, and only while the add's own procedures, per size and relation and taught by opened orders alone, read well."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return None
    sizes = _numbers(raw.get("sizes"), DCA_SIZES, 0.05, 0.95)
    times = float(raw["times"]) if type(raw.get("times")) in (int, float) and 0.05 <= raw["times"] <= 5 else 1.0
    names, last, least, _, votes = _judge_of(raw["auto"] if isinstance(raw.get("auto"), dict) else {}, 50)
    return sizes, (times,) * len(sizes), names, last, least, isinstance(raw.get("auto"), dict) and raw["auto"].get("ask") == "weak", votes


def back_of(raw: Any) -> Optional[Tuple[Any, ...]]:
    """`relate` with "relations": Relate -Overall, {"relations": [...], "active": [0, 1, 2], "ratio": "back", "steps": 2, "most": 1, "last": 20, "atLeast": 1.0, "ask": "strong", "votes": 0, "raise": true, "runs": [[0, 2]], "byStop": true, "once": true} as
    (actives, ratio or 0 = back, steps, most, relations, last, least, weak, votes, raises, runs, by stop, once). `once` (2027-01-01): a loss is asked back once. What the orders still running ask for already is not asked for again, and the
    orders that open on one candle share the rest; without it each of them asks for all of it. `runs`, one [from, to] for every active: it raises only a group whose longest run of losses among its
    newest RUN_OF results lies between; the ones that do are then averaged. `byStop`: `most` for a stop up to its target, in proportion less for a wider one, never under one volume. "raise" false: every procedure is followed and judged, none changes a volume. Per relation x active: after its losses the next orders open with more until its net is back at zero. "active" n:
    the first n losses raise nothing. `usual` (2027-01-01): what a win brings back is read from the group's own newest `last` processed winners, not taken as the whole target or stop distance (a trailing order that gives
    parts off early earns far less, so the loss was never asked back in full). `risk`: an order and its raise lose at most so many percent at their stop; a thin stop may be raised further than a wide one. `full`: the mean of the actives
    that ask now; without it one that asks for nothing counts as zero. "back": as much as brings the open deficit back with one target (a trailing order: one stop distance)."""
    if not isinstance(raw, dict) or raw.get("enabled") is False or not isinstance(raw.get("relations"), (list, tuple)):
        return None
    actives = tuple(sorted({n for n in raw["active"] if type(n) is int and 0 <= n <= 12})) if isinstance(raw.get("active"), (list, tuple)) else (raw["active"],) if type(raw.get("active")) is int and 0 <= raw["active"] <= 12 else ()
    whole = lambda key, default, low, high: raw[key] if type(raw.get(key)) is int and low <= raw[key] <= high else default
    real = lambda key, default, low, high: float(raw[key]) if type(raw.get(key)) in (int, float) and low <= raw[key] <= high else default
    names, last, least, weak, votes = _judge_of(raw, 20)
    return actives or (0,), real("ratio", 0.0, 0.05, 3.0), whole("steps", 2, 1, 12), real("most", 1.0, 0.05, 26.0), names, last, least, raw.get("ask") == "weak", votes, raw.get("raise") is not False, _runs_of(raw.get("runs"), len(actives or (0,))), raw.get("byStop") is True, raw.get("once") is True, raw.get("usual") is True, real("risk", 0.0, 0.1, 1000.0), raw.get("full") is True, _joint_of(raw)


RUN_OF = 20                                                   # results of a group its longest run of losses is read from


def _runs_of(raw: Any, count: int) -> Optional[Tuple[Tuple[int, int], ...]]:
    """`runs` as one (from, to) for every active, in the order of the sorted actives; a list that does not fit them is no limit."""
    if not isinstance(raw, (list, tuple)) or len(raw) != count:
        return None
    rows = tuple((x[0], x[1]) for x in raw if isinstance(x, (list, tuple)) and len(x) == 2 and all(type(v) is int for v in x) and 0 <= x[0] <= x[1] <= RUN_OF)
    return rows if len(rows) == count else None


class _Back:
    """One procedure of Relate -Overall: the losses since its net was last at zero, that net with the volume it asked for, and what the raised part brought. `out`: what its running orders bring back if they win."""
    __slots__ = ("losses", "net", "seen", "lost", "out", "wins", "joint")

    def __init__(self, last: int) -> None:
        self.losses, self.net, self.seen, self.lost, self.out = 0, 0.0, _Moments(last), 0, 0.0      # lost: the newest RUN_OF results as bits, 1 = a loss
        self.joint: Optional[_Joint] = None
        self.wins: deque = deque(maxlen=last)                      # what its newest winners brought with one volume

    def longest(self) -> int:
        """The longest run of losses among the newest RUN_OF results."""
        bits, n = self.lost, 0
        while bits:
            bits, n = bits & bits << 1, n + 1
        return n

    def brings(self, reach: float) -> float:
        """What one volume of its next winner brings back: as much as the newest ones did; `reach` while there are too few."""
        return math.fsum(self.wins) / len(self.wins) if len(self.wins) >= RELATE_MIN else reach

    def wants(self, active: int, ratio: float, steps: int, most: float, reach: float, among: int = 1) -> float:
        n, left = self.losses - active, max(0.0, -self.net - self.out)
        if self.out and left < 1e-9:                                   # all of it is asked for: what rounding leaves is no loss, and no say beside the others
            left = 0.0
        return min(most, ratio * min(steps, n) if ratio else left / among / reach) if n > 0 else 0.0

    def push(self, moment: int, net: float, more: float) -> None:
        self.lost = (self.lost << 1 | (net < 0)) & (1 << RUN_OF) - 1
        if net > 0:
            self.wins.append(net)
        if net < 0:
            self.losses += 1
            self.net += net * (1 + more)
        elif self.losses:
            self.net += net * (1 + more)
            if self.net >= 0:
                self.losses, self.net = 0, 0.0
        if more:
            self.seen.push(moment, net * more)


def axis_of(raw: Any) -> Optional[Tuple[Any, ...]]:
    """`axis` {"relations": [...], "raise": [], "last": [1, 2, 3, 4], "next": 3, "pause": 3, "ratio": 0.25, "from": "exec", "judge": 40, "atLeast": 1.2, "proof": 10} as (relations, those that raise, lengths, next, pause, ratio, reads Real, hours,
    least PF, hours of proof); None = off. No relation raises by default: over 18 months and two coin groups a partial lowered the PF, so the lanes are followed and report. Axis at stage Real (owner 2027-01-01: "overwork Axis .. multiple lanes, sets related to base set .. optimal vol ratio for the partials"): of every base Set each length is a Set of its own. It opens once the newest
    so many processed orders of its relation all lost, and stays for `next` results; a lane that does not open is asked again after `pause` more. While it is open an order carries `ratio` more volume for it. Each lane judges itself by what it let through: it adds volume while its
    newest `judge` hours read `atLeast`, and only once it has `proof` of them (0 = it adds until five hours speak against it). `from` "real": the results of every order that reached the last stage teach it, traded or not; "exec": only those that were traded."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return None
    whole = lambda key, default, low, high: raw[key] if type(raw.get(key)) is int and low <= raw[key] <= high else default
    real = lambda key, default, low, high: float(raw[key]) if type(raw.get(key)) in (int, float) and low <= raw[key] <= high else default
    names = lambda key, default: tuple(x for x in PARTIES if x in raw[key]) if isinstance(raw.get(key), (list, tuple)) else default
    lengths = tuple(sorted({n for n in raw["last"] if type(n) is int and 1 <= n <= 20})) if isinstance(raw.get("last"), (list, tuple)) else (1, 2, 3, 4)
    relations = names("relations", tuple(PARTIES))
    return (relations, tuple(x for x in names("raise", ()) if x in relations), lengths, whole("next", 3, 1, 50), whole("pause", 3, 0, 50), real("ratio", 0.25, 0.05, 3.0), raw.get("from") == "real", whole("judge", 40, RELATE_MIN, 250),
            real("atLeast", 1.2, 0.1, 10.0), whole("proof", 10, 0, 250)) if relations and lengths else None


class _Axis:
    """The lanes of one relation's group: how many processed orders lost in a row, which lanes are open, and by the hour what each let through."""
    __slots__ = ("run", "open", "left", "seen")

    def __init__(self, lanes: int, hours: int) -> None:
        self.run, self.open, self.left, self.seen = 0, 0, [0] * lanes, [_Moments(hours) for _ in range(lanes)]

    def working(self, least: float, proof: int) -> int:
        """The open lanes that may add volume, as bits: proven by so many hours of their own, or (0) as long as nothing speaks against them."""
        out, bits = 0, self.open
        while bits:
            bit = bits & -bits
            seen = self.seen[bit.bit_length() - 1]
            if seen.works(least, False) if proof and len(seen.rows) >= proof or not proof and len(seen.rows) >= RELATE_MIN else not proof:
                out |= bit
            bits ^= bit
        return out

    def push(self, moment: int, net: float, let: int, lengths: Tuple[int, ...], follow: int, pause: int) -> None:
        self.run = self.run + 1 if net < 0 else 0
        for k, n in enumerate(lengths):
            bit = 1 << k
            if let & bit:
                self.seen[k].push(moment, net)
            if self.left[k]:
                self.left[k] -= 1
            elif self.run >= n:
                self.open |= bit
                self.left[k] = follow - 1
            else:
                self.open &= ~bit
                self.left[k] = pause


def confirm_of(raw: Any) -> Optional[Tuple[float, float, int, float]]:
    """`confirm` {"from": 0, "to": 0.1, "within": 3, "volume": 1} as (stop distances, stop distances, candles, volumes); None = off. What is traded waits: it opens at the first close, at most so many candles after its signal, that stands so far
    ahead of the signal's close: on its side, and not run away yet. It has a stop of its own; without such a close it never opens. Base to Exec go on judging the signals themselves: judging the confirmed orders read PF 1.33 where
    this reads 1.9 (18 months, 100 coins). The further the close had run, the worse the order: `docs/verification/steady-hours-20270101.md`."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return None
    real = lambda key, default, low, high: float(raw[key]) if type(raw.get(key)) in (int, float) and low <= raw[key] <= high else default
    low = real("from", 0.0, -5.0, 5.0)
    return low, max(low + 0.01, real("to", 0.1, -5.0, 1000.0)), raw["within"] if type(raw.get("within")) is int and 1 <= raw["within"] <= 50 else 3, real("volume", 1.0, 0.05, 10.0)


def half_of(raw: Any) -> Optional[Tuple[Tuple[float, ...], float, float, float]]:
    """`half` {"at": [0.5, 1, 2], "part": 0.2, "add": 0.25, "addPart": 0.5} as (stop distances, the part that leaves at each, stop distances of a Block add from its own price, its part; 0 = adds stay whole); None = off. So much of an order leaves
    with each of these gains, the rest goes on with its own stop (owner 2027-01-01: half out at 2; then, for the negative days, three steps: 69 instead of 62 % positive hours, 50 instead of 46 % positive days on coins no setting had read).
    Orders with a TP step keep their target and are not split. What judges a Block size goes on reading the whole add."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return None
    steps = _numbers(raw["at"] if isinstance(raw.get("at"), (list, tuple)) else [raw.get("at")], (2.0,), 0.1, 20.0)
    share = lambda key, default, most: min(most, float(raw[key]) if type(raw.get(key)) in (int, float) and 0.05 <= raw[key] <= 0.95 else default)
    add = raw.get("add")
    return steps, share("part", 0.5, 0.95 / len(steps)), float(add) if type(add) in (int, float) and 0.1 <= add <= 20 else 0.0, share("addPart", 0.5, 0.95)


def active_of(raw: Any) -> Optional[Tuple[str, int, float, float]]:
    """`block.active` {"by": "indication", "from": 2, "step": 0.25, "most": 2} as (relation, losses, volume a loss, most); None = off. Block -Active, beside the sizes' own judgement: a size whose last adds lost on so many candles in a row in this
    relation is made larger with every further loss, until one wins. Every add an opened order reached counts, made or not."""
    got = raw.get("active") if isinstance(raw, dict) and raw.get("enabled") is not False else None
    if not isinstance(got, dict) or got.get("enabled") is False:
        return None
    real = lambda key, default, low, high: float(got[key]) if type(got.get(key)) in (int, float) and low <= got[key] <= high else default
    return got["by"] if got.get("by") in PARTIES else "indication", got["from"] if type(got.get("from")) is int and 1 <= got["from"] <= 20 else 2, real("step", 0.25, 0.05, 3.0), real("most", 2.0, 0.05, 10.0)


def relate_of(raw: Any) -> Optional[Tuple[Any, ...]]:
    """{"by": "set", "ratios": [0.25, 0.5, 1, 1.5], "active": 0, "steps": 2, "last": 100, "auto": true} as (scope, ratios, active, steps, last, auto); None = off."""
    if not isinstance(raw, dict) or raw.get("enabled") is False or "relations" in raw:
        return None
    ratios = _numbers(raw.get("ratios", [raw["ratio"]] if "ratio" in raw else None), (0.25, 0.5, 1.0, 1.5), 0.05, 3.0)
    whole = lambda key, default, low, high: raw[key] if type(raw.get(key)) is int and low <= raw[key] <= high else default
    return ("set+symbol" if raw.get("by") == "set+symbol" else "set", tuple(ratios), whole("active", 0, 0, 12), whole("steps", 2, 1, 12), whole("last", 100, 5, 250), raw.get("auto") is not False)


class _Even:
    """The orders of one rule: the newest results per configuration, and the volume each closed in the last days (an order stands for all the paths that opened it)."""
    __slots__ = ("rule", "seen", "days", "count", "total")

    def __init__(self, rule: Tuple[Any, ...]) -> None:
        self.rule, self.seen, self.days, self.count, self.total = rule, {}, deque(), {}, 0

    def volume(self, key: Any) -> float:
        _, _, least, most, _ = self.rule
        rows = self.seen.get(key, ())
        if len(rows) < RELATE_MIN or not math.fsum(x for x in rows if x > 0) >= least * -math.fsum(x for x in rows if x < 0):
            return 1.0
        return min(most, max(1.0, self.total / max(1, len(self.count)) / max(1, self.count.get(key, 0))))

    def push(self, key: Any, net: float, volume: int, hour: int, candles: int) -> None:
        self.seen.setdefault(key, deque(maxlen=self.rule[1])).append(net * volume)
        self.days.append((hour, key, volume))
        self.count[key] = self.count.get(key, 0) + volume
        self.total += volume
        while self.days[0][0] < hour - candles:
            _, old, volume = self.days.popleft()
            self.count[old] -= volume
            self.total -= volume
            if not self.count[old]:
                del self.count[old]


def even_of(raw: Any) -> Optional[Tuple[Any, ...]]:
    """(scope, last, least PF, most volumes, days); None = off."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return None
    whole = lambda key, default, low, high: raw[key] if type(raw.get(key)) is int and low <= raw[key] <= high else default
    real = lambda key, default, low, high: float(raw[key]) if type(raw.get(key)) in (int, float) and low <= raw[key] <= high else default
    return raw["by"] if raw.get("by") in SCOPES else "signal+stop+side", whole("last", 100, 5, 1000), real("atLeast", 1.1, 1.0, 10.0), real("most", 2.0, 1.0, 10.0), whole("days", 30, 1, 90)


AUTO_LANES = [{"n": n, "by": by, **kind, **rest} for by in ("symbol", "symbol+side", "signal+side", "side", "stop+side") for n in (5, 10, 20, 40) for kind in ({"below": 1.0}, {"atLeast": 1.2})
              for rest in ({}, {"pause": 12}, {"next": 5}, {"pause": 5, "next": 5})]


def auto_of(raw: Any) -> Optional[Tuple[Any, ...]]:
    """{"days": 30, "best": 1, "atLeast": 1.0, "then": [[{"n": 5, "below": 1, "by": "all"}]], "grid": [windows]} as (path, days, best, least PF); None = off."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return None
    then = raw.get("then", [[{"n": 5, "below": 1.0, "by": "all"}]])
    path = lanes_of([raw["grid"] if isinstance(raw.get("grid"), list) else AUTO_LANES, *(then if isinstance(then, (list, tuple)) else ())], None)
    whole = lambda key, default, low, high: raw[key] if type(raw.get(key)) is int and low <= raw[key] <= high else default
    least = float(raw["atLeast"]) if type(raw.get("atLeast")) in (int, float) and 0.5 <= raw["atLeast"] <= 10 else 1.0
    return (path, whole("days", 30, 2, 180), whole("best", 1, 1, 50), least) if path and path[0] else None


PLACES = {"symbol": lambda k: k[0], "symbol+side": lambda k: k[:2], "symbol+stop+side": lambda k: k[:3], "stop+side": lambda k: k[1:3], "side": lambda k: k[1], "all": lambda k: 0}


def agree_lanes_of(raw: Any) -> Tuple[Tuple[int, float, bool, str], ...]:
    """`agreeLanes` [{"n": 50, "below": 1.0, "by": "stop+side"}, ...]: windows over the positions enough chains agreed on, as (length, bound, asks for a weak result, scope). One open lane is enough."""
    out = []
    for x in raw if isinstance(raw, (list, tuple)) else ():
        if not isinstance(x, dict) or type(x.get("n")) is not int or not 1 <= x["n"] <= 500 or x.get("by", "side") not in PLACES:
            continue
        weak = "below" in x
        bound = x.get("below") if weak else x.get("atLeast")
        if isinstance(bound, (int, float)) and not isinstance(bound, bool) and 0 < bound <= 10:
            out.append((x["n"], float(bound), weak, x.get("by", "side")))
    return tuple(out)


def rounds_of(raw: Any) -> Tuple[Tuple[str, int, int, str], ...]:
    """[{"by": "stop+side", "n": 4, "steps": 3, "from": "main"}, ...] as (scope, block length, highest level, the stage whose results count); unreadable entries are left out."""
    out = []
    for row in raw if isinstance(raw, (list, tuple)) else (raw,):
        if isinstance(row, dict) and row.get("enabled") is not False and row.get("by") in SCOPES and type(row.get("n")) is int and 1 <= row["n"] <= 100:
            out.append((row["by"], row["n"], _raises_of(row, 1), row.get("from") if row.get("from") in STAGE_NAMES[:4] else "exec"))
    return tuple(dict.fromkeys(out))


def lanes_of(raw: Any, default: Any = LANES) -> Tuple[Tuple[Tuple[Any, ...], ...], ...]:
    """[[{"n": 30, "below": 1.0}], [{"n": 15, "below": 1.0, "pause": 2, "next": 4}, {"n": 20, "atLeast": 1.2}], ...]: the lanes of Base, Main, Real (a stage passes when any does). A fourth
    entry is the End window on the Exec Set's own results: only what passes it too is traded. `"after": true` (every stage behind Base): the window reads each order's result with
    its Relate volume and its Block adds. Both work on every order that reaches such a stage, on paper while the window is shut, so it opens again by the same figures."""
    if not isinstance(raw, (list, tuple)):
        return default
    out = []
    for level, stage in enumerate(raw[:4]):
        lanes = []
        for lane in stage if isinstance(stage, (list, tuple)) else (stage,):
            if not isinstance(lane, dict):
                continue
            below = "below" in lane
            n, bound = lane.get("n"), lane.get("below") if below else lane.get("atLeast", 1.0)
            if n == 0 and type(n) is int:
                lanes.append(CARRY)
            elif type(n) is int and 1 <= n <= 20000 and isinstance(bound, (int, float)) and not isinstance(bound, bool) and 0 < bound <= 10:
                pause, follow = lane.get("pause", 0), lane.get("next", 1)
                extra = (pause if type(pause) is int and 0 <= pause <= 50 else 0, follow if type(follow) is int and 1 <= follow <= 50 else 1)
                by = lane.get("by") if lane.get("by") in SCOPES[1:] else None
                after = level > 0 and lane.get("after") is True
                lanes.append((n, float(bound), below) + (extra if extra != (0, 1) or by or after else ()) + ((by or "set",) if by or after else ()) + ((True,) if after else ()))
        if not lanes:
            return default
        out.append(tuple(dict.fromkeys(lanes)))
    return tuple(out) or default


def paths_of(cfg: Dict[str, Any], default: Any = LANES) -> Tuple[Tuple[Tuple[Tuple[Any, ...], ...], ...], ...]:
    """The first chain (`lanes`) and the parallel ones (`paths`), each once; a path that cannot be read is left out, never a silent copy of the default."""
    out = [path for path in (lanes_of(cfg.get("lanes"), default),) if path]
    for raw in cfg.get("paths") if isinstance(cfg.get("paths"), (list, tuple)) else ():
        path = lanes_of(raw, None)
        if path and path not in out:
            out.append(path)
    if cfg.get("carry") is True:                                      # from Real on every order also goes on unjudged, beside the windows of the stage; Base and Main always judge
        for path in tuple(out):
            for skip in range(1, 1 << max(0, len(path) - 2)):
                more = tuple((CARRY,) if k > 1 and skip >> (k - 2) & 1 else stage for k, stage in enumerate(path))
                bare = more
                while bare[-1] == (CARRY,):
                    bare = bare[:-1]
                if more not in out and bare not in out:               # a chain that ends at Main already is the one that carries on
                    out.append(more)
    return tuple(out)


def hold_of(stop: float, tf: int = 60) -> int:
    if tf < 0:
        return FLASH_HOLD
    if tf != 60:
        return FRAME_HOLD
    return STOPS.get(stop) or min(720, int(round(96 * stop)))


def block_of(raw: Any) -> Tuple[float, int]:
    """(stop distances, volumes) of the Block add; absent = the default, false = (0, 0)."""
    if raw is False or isinstance(raw, dict) and raw.get("enabled") is False:
        return 0.0, 0
    cfg = raw if isinstance(raw, dict) else {}
    at, volume = cfg.get("at"), cfg.get("volume")
    return (float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and 0.25 <= at <= 10 else BLOCK[0]), (volume if type(volume) is int and 1 <= volume <= 3 else BLOCK[1])


def indications_of(raw: Any) -> Tuple[int, ...]:
    """{"direction": ["short", "medium"], "rsi": true, ...} or true (everything) as indexes into ALL_SIGNALS; absent = none."""
    rows = {k: True for k in KINDS if k not in FOUR and k != "range-sweep"} if raw is True else raw if isinstance(raw, dict) else {}
    out = []
    for i in range(len(SIGNALS), MICRO_FROM):
        kind, k, _ = ALL_SIGNALS[i]
        want = rows.get(kind)
        names = tuple(RANGES) if want is True else want if isinstance(want, (list, tuple)) else ()
        if signal_sources.RANGES[k] in names if kind in SOURCES else any(k in RANGES[n] for n in names if n in RANGES):
            out.append(i)
    return tuple(out)


def thin_of(kind: str, k: int, q: float, h: Sequence[float], l: Sequence[float], c: Sequence[float]) -> int:
    """RSI, PSAR and ADX with tight settings on the newest candle, each walked over the newest MICRO_MEAN candles from nothing, so replay, engine and a restart read the same.
    rsi: back over q from below = up, back under 100 - q from above = down. psar: it turns, step k %, at most q %. adx: the stronger direction starts or changes while the ADX is over q."""
    c = c[-MICRO_MEAN:]
    if kind == "rsi":
        if c[-1] == c[-2]:
            return 0
        up = down = now = 0.0
        for a, b in zip(c, c[1:]):
            before = now
            up += ((b - a if b > a else 0.0) - up) / k
            down += ((a - b if a > b else 0.0) - down) / k
            now = 100 * up / (up + down) if up + down > 0 else 50.0
        return 1 if before < q <= now else -1 if before > 100 - q >= now else 0
    h, l = h[-MICRO_MEAN:], l[-MICRO_MEAN:]
    if kind == "psar":
        step, most, rising, at, best, speed, d = k / 100, q / 100, True, l[0], h[0], k / 100, 0
        for i in range(1, len(c)):
            at += speed * (best - at)
            d = 0
            if rising:
                at = min(at, l[i - 1], l[max(0, i - 2)])
                if l[i] < at:
                    rising, at, best, speed, d = False, best, l[i], step, -1
                elif h[i] > best:
                    best, speed = h[i], min(most, speed + step)
            else:
                at = max(at, h[i - 1], h[max(0, i - 2)])
                if h[i] > at:
                    rising, at, best, speed, d = True, best, h[i], step, 1
                elif l[i] < best:
                    best, speed = l[i], min(most, speed + step)
        return d
    plus = minus = strength = 0.0
    side = 0
    for i in range(1, len(c)):
        before, u, d = side, h[i] - h[i - 1], l[i - 1] - l[i]
        plus += ((u if u > d and u > 0 else 0.0) - plus) / k
        minus += ((d if d > u and d > 0 else 0.0) - minus) / k
        both = plus + minus
        strength += ((100 * abs(plus - minus) / both if both > 0 else 0.0) - strength) / k
        side = (plus > minus) - (plus < minus) if strength > q else 0
    return side if side != before else 0


def micro_of(raw: Any) -> Tuple[Tuple[float, ...], Tuple[str, ...], Tuple[str, ...], Tuple[float, float, float]]:
    """`micro` {"stops": [0.5, 1], "kinds": [...], "modes": [...], "trail": {...}} as (stop distances, kinds, modes, trail); absent or off = no Sets."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return (), (), (), (0.0, 0.0, 1.0)
    kinds = tuple(dict.fromkeys(x[0] for x in MICRO))
    pick = lambda key, all_: tuple(x for x in all_ if x in raw[key]) if isinstance(raw.get(key), (list, tuple)) else all_
    return _numbers(raw.get("stops"), (0.5, 1.0), 0.3, 5.0), pick("kinds", kinds), pick("modes", ("follow", "fade")), trail_of(raw["trail"] if "trail" in raw else {"from": 1, "tightFrom": 3, "tight": 0.5})


def climax_of(raw: Any) -> Tuple[Tuple[int, ...], Tuple[int, ...], float, float, float]:
    """`climax` {"steps": [1, 2, 3, 4, 5], "trade": [3, 4, 5], "ratio": 16, "fall": 3, "volume": 30} as (TP steps, those that may open orders ([] = none: all on paper), stop in targets, fall in percent, turnover multiple).
    A long after a sell-off: the price fell by `fall` over 10 - 60 candles and the newest one closes up on `volume` times the mean turnover. Absent or off = no Sets."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return (), (), 0.0, 0.0, 0.0
    one = lambda key, default, lo, hi: _numbers([raw.get(key)], (default,), lo, hi)[0]
    steps = tuple(int(x) for x in _numbers(raw.get("steps"), (1, 2, 3, 4, 5), 1, 100))
    return steps, () if raw.get("trade") == [] else tuple(int(x) for x in _numbers(raw.get("trade"), (3, 4, 5), 1, 100)), one("ratio", 16.0, 1.0, 40.0), one("fall", 3.0, 0.5, 30.0), one("volume", 30.0, 2.0, 200.0)


def rebound_of(raw: Any) -> Tuple[Tuple[float, ...], Tuple[float, ...], float, float, float, int]:
    """`rebound` {"steps": [1, 2, 3, ... 32], "trade": [...], "ratio": 4, "most": 2, "give": 2, "hold": 24} as (TP steps, those that may open orders ([] = none: all on paper), stop in targets, the widest stop and the
    distance its stop follows at, both in percent, hours an order may be held). Against a move of 4 or 8 hours of at least three standard deviations, on the first candle that closes beyond the one before it the other
    way. An order does not close at its target: from there on its stop follows the best price, `give` behind it, or its target's distance when that is more. Absent or off = no Sets."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return (), (), 0.0, 0.0, 0.0, 0
    one = lambda key, default, lo, hi: _numbers([raw.get(key)], (default,), lo, hi)[0]
    steps = _numbers(raw.get("steps"), (1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 32), 1, 100)
    return steps, () if raw.get("trade") == [] else _numbers(raw.get("trade"), steps, 1, 100), one("ratio", 4.0, 0.5, 4.0), one("most", 2.0, 0.3, 10.0), one("give", 2.0, 0.1, 10.0), int(one("hold", 24.0, 1, 168))


def flash_of(raw: Any) -> Tuple[Tuple[float, ...], Tuple[float, ...], Tuple[float, ...], Tuple[float, ...], Tuple[float, ...], bool]:
    """`flash` {"steps": [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10], "stops": [0.15, 0.2, ... 0.5], "trade": [4, 5, 6, 8, 10], "tradeFast": [3], "tradeStops": [0.5], "short": false} as (TP steps, stops in percent
    before the cost, the steps that may open orders, those only the three-minute fall may open, the stops that may, whether shorts may). Everything else is judged on paper. A TP step is 0.1 percent, half steps (1.5 = 0.15 percent) count. Steps above 10 are `far`. Absent or off = no Sets."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return (), (), (), (), (), False
    half = lambda x: int(x) if x == int(x) else math.floor(x * 2) / 2
    whole = lambda key, default: tuple(sorted({half(x) for x in _numbers(raw.get(key), default, 1, FAR_FROM)})) if raw.get(key) != [] else ()
    return whole("steps", (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10)), _numbers(raw.get("stops"), FLASH_STOPS, 0.1, 5.0), whole("trade", (4, 5, 6, 8, 10)), whole("tradeFast", (3,)), _numbers(raw.get("tradeStops"), (0.5,), 0.1, 5.0), raw.get("short") is True


def far_stops_of(raw: Any, stops: Sequence[float]) -> Tuple[float, ...]:
    """`flash.far.tradeStops`: those of its stops that may open orders, the others are judged on paper; absent = all."""
    raw = raw.get("far") if isinstance(raw, dict) else None
    return tuple(x for x in _numbers(raw.get("tradeStops") if isinstance(raw, dict) else None, stops, 0.1, 5.0) if x in stops)


def far_of(raw: Any) -> Tuple[Tuple[float, ...], Tuple[float, ...], Tuple[float, ...]]:
    """`flash.far` {"steps": [12, 15, 18, 20, 25, 30, 35, 40], "stops": [0.4, 0.5, 0.75, 1], "trade": [...]} as (TP steps above FAR_FROM, stops in percent before the cost, the steps that may open orders); absent = no such Set."""
    raw = raw.get("far") if isinstance(raw, dict) and raw.get("enabled") is not False else None
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return (), (), ()
    steps = _numbers(raw.get("steps"), (12, 15, 18, 20, 25, 30, 35, 40), FAR_FROM + 1, 100)
    return steps, _numbers(raw.get("stops"), (0.4, 0.5, 0.75, 1.0), 0.1, 5.0), _numbers(raw.get("trade"), steps, FAR_FROM + 1, 100) if raw.get("trade") != [] else ()


def moves_of(raw: Any) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    """How the stop of a flash order moves (2026-12-31), percent after the cost, as (run, lock); zeros = it stands still. `run` {"steps": 10, "give": 0.15, "ratio": 0.5}: an order of a TP step up to there does not close at its target, from there on
    its stop follows the highest price at that distance, or at this share of the target when that is more. `lock` {"above": 10, "from": 0.5, "at": 0.3}: an order of a larger step than `above` that was so far ahead leaves no worse than `at`. Both from the candle after."""
    raw = raw if isinstance(raw, dict) and raw.get("enabled") is not False else {}
    run, lock = (raw[key] if isinstance(raw.get(key), dict) and raw[key].get("enabled") is not False else None for key in ("run", "lock"))
    real = lambda row, key, usual, low, high: float(row[key]) if type(row.get(key)) in (int, float) and low <= row[key] <= high else usual
    start, at = (real(lock, "from", 0.5, 0.05, 20.0), real(lock, "at", 0.3, 0.0, 20.0)) if lock is not None else (0.0, 0.0)
    return ((real(run, "steps", 10.0, 1.0, 100.0), real(run, "give", 0.15, 0.05, 10.0), real(run, "ratio", 0.0, 0.05, 2.0)) if run is not None else (0.0, 0.0, 0.0),
            (real(lock, "above", 10.0, 0.0, 100.0), start, at) if start > at else (0.0, 0.0, 0.0))


def again_of(raw: Any) -> Tuple[Tuple[float, ...], Tuple[float, ...], int, float]:
    """`flash.again` {"steps": [1, 1.5, ... 40], "stops": [0.3, 0.4, 0.5], "gap": 12, "drop": 1.0} as (TP steps, stops in percent before the cost, candles since the last turn, how far the price went under it in percent); absent = no such Set."""
    raw = raw.get("again") if isinstance(raw, dict) and raw.get("enabled") is not False else None
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return (), (), 0, 0.0
    steps = _numbers(raw.get("steps"), (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 15, 18, 20, 25, 30, 35, 40), 1, 100)
    gap, drop = raw.get("gap"), raw.get("drop")
    return steps, _numbers(raw.get("stops"), (0.3, 0.4, 0.5), 0.1, 5.0), gap if type(gap) is int and 1 <= gap < AGAIN_UNTIL else 12, float(drop) if type(drop) in (int, float) and 0.1 <= drop <= 20 else 1.0


def rush_of(raw: Any) -> Tuple[Tuple[float, ...], Tuple[float, ...], Tuple[float, ...], bool]:
    """`flash.rush` {"steps": [5, 10, 15, 20, 25, 30, 40], "stops": [0.3, 0.4, 0.5], "trade": [], "surge": false} as (TP steps, stops in percent before the cost, the steps that may open orders, whether longs in a surge may open too); each step
    runs on from its target, its stop half of it behind; absent = no such Set."""
    raw = raw.get("rush") if isinstance(raw, dict) and raw.get("enabled") is not False else None
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return (), (), (), False
    steps = _numbers(raw.get("steps"), (5, 10, 15, 20, 25, 30, 40), 1, 100)
    return steps, _numbers(raw.get("stops"), (0.3, 0.4, 0.5), 0.1, 5.0), () if raw.get("trade") == [] else _numbers(raw.get("trade"), steps, 1, 100), raw.get("surge") is True


def slow_of(raw: Any) -> Tuple[Tuple[float, ...], bool]:
    """`flash.slow` {"trade": [8, 10], "losing": true} as (the TP steps that may open orders, only while the flash orders closed within the last hour brought a loss together); () = off, no Set is built."""
    raw = raw.get("slow") if isinstance(raw, dict) and raw.get("enabled") is not False else None
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return (), True
    return flash_of({"trade": raw.get("trade", [8, 10])})[2] or (0,), raw.get("losing") is not False


def together_of(raw: Any) -> Tuple[float, int]:
    """`flash` {"together": {"steps": 4, "coins": 3}}: its TP steps up to there open only on a candle at which at least so many coins turn at once, a smaller one is judged on paper; (0, 0) = always."""
    rule = raw.get("together") if isinstance(raw, dict) else None
    if not isinstance(rule, dict) or rule.get("enabled") is False:
        return 0.0, 0
    steps, coins = rule.get("steps", 4), rule.get("coins", 3)
    return (float(steps), coins) if type(steps) in (int, float) and 0 < steps <= 50 and type(coins) is int and 2 <= coins <= 100 else (0.0, 0)


def caps_of(raw: Any) -> Tuple[Tuple[int, float], ...]:
    """`slMaxByStep` [[6, 4], [12, 2], [100, 1]]: up to TP step 6 a stop of at most 4 targets, up to 12 of 2, beyond of 1; absent = every ratio at every step."""
    rows = [x for x in raw if isinstance(x, (list, tuple)) and len(x) == 2 and type(x[0]) is int and 1 <= x[0] <= 100 and isinstance(x[1], (int, float)) and not isinstance(x[1], bool) and 0.25 <= x[1] <= 5] if isinstance(raw, (list, tuple)) else []
    return tuple(sorted((n, float(r)) for n, r in rows))


def ratios_at(step: int, ratios: Sequence[float], caps: Sequence[Tuple[int, float]]) -> Tuple[float, ...]:
    """The stop ratios a TP step runs: those its ceiling allows, else the ceiling itself, so no step is ever without a Set. Beyond the last row its ceiling holds on."""
    if not caps:
        return tuple(ratios)
    top = next((r for n, r in caps if step <= n), caps[-1][1])
    return tuple(r for r in ratios if r <= top) or (top,)


def pretest_of(raw: Any) -> Tuple[int, float]:
    """{"days": 20, "atLeast": 1.0}: an indication (its range and direction) opens orders only while all its paper orders of the last `days` days reach that PF; asked anew every day. (0, 0.0) = off."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return 0, 0.0
    days, bound = raw.get("days"), raw.get("atLeast", 1.0)
    good = type(days) is int and 1 <= days <= 180 and isinstance(bound, (int, float)) and not isinstance(bound, bool) and 0 < bound <= 10
    return (days, float(bound)) if good else (0, 0.0)


FLOORS = (0.0, 0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 3.0)                    # the minimum PFs the Auto one is learned from
FLOOR_KEYS = {"source": lambda s, symbol: (ALL_SIGNALS[s.signal][0], s.fade, s.side), "type": lambda s, symbol: (s.range, s.side), "source+type": lambda s, symbol: (s.signal, s.fade, s.side),
              "symbol": lambda s, symbol: (symbol, s.side), "symbol+source": lambda s, symbol: (symbol, ALL_SIGNALS[s.signal][0], s.fade, s.side), "symbol+type": lambda s, symbol: (symbol, s.range, s.side),
              "side": lambda s, symbol: s.side}


def floor_of(raw: Any) -> Any:
    """`autoPf` as (relations, last, need, range, memory, samples, better, default); None = off."""
    if not isinstance(raw, dict) or raw.get("enabled") is False:
        return None
    whole = lambda key, d, lo, hi: raw[key] if type(raw.get(key)) is int and lo <= raw[key] <= hi else d
    part = lambda key, d, hi: float(raw[key]) if type(raw.get(key)) in (int, float) and 0 <= raw[key] <= hi else d
    by = raw["by"] if isinstance(raw.get("by"), list) else ["source", "type", "source+type"]
    by = tuple(dict.fromkeys(x for x in by if isinstance(x, str) and x in FLOOR_KEYS))
    return (by, whole("last", 12, 3, 250), min(len(by), whole("need", len(by) // 2 + 1, 1, len(FLOOR_KEYS))), raw.get("ask") != "least", whole("memory", 400, 50, 10000), whole("samples", 20, 3, 1000),
            part("better", 0.05, 1.0), part("default", 0.0, 10.0)) if by else None


class _Floor:
    """The Auto minimum PF of one relation's group: which readings of its last n results were followed by results that paid. It alone; another group is never asked."""
    __slots__ = ("rows", "up", "down", "kept", "opens")

    def __init__(self) -> None:
        self.rows, self.up, self.down, self.kept = deque(), 0, 0, deque()
        self.opens: Any = False                                       # which readings let an order through, None = the default, False = to be learned

    def pf(self, n: int) -> float:
        """Of its last n results, -1 = not enough of them yet."""
        return -1.0 if len(self.rows) < n else self.up / self.down if self.down else 99.0 if self.up else 0.0

    def push(self, pf: float, net: float, n: int, memory: int) -> None:
        x = int(net * SCALE)
        if pf >= 0:
            self.kept.append((next(k for k in range(len(FLOORS) - 1, -1, -1) if pf >= FLOORS[k]), net))
            if len(self.kept) > memory:
                self.kept.popleft()
            self.opens = False
        self.rows.append(x)
        self.up, self.down = self.up + max(x, 0), self.down + max(-x, 0)
        if len(self.rows) > n:
            x = self.rows.popleft()
            self.up, self.down = self.up - max(x, 0), self.down - max(-x, 0)

    def lets(self, pf: float, both: bool, samples: int, better: float, default: float) -> bool:
        if pf < 0:
            return True
        if self.opens is False:
            self.opens = floor_range(self.kept, both, samples, better, default)
        return pf >= default if self.opens is None else self.opens[next(k for k in range(len(FLOORS) - 1, -1, -1) if pf >= FLOORS[k])]


def floor_range(kept: Iterable[Tuple[int, float]], both: bool, samples: int, better: float, default: float) -> Optional[Tuple[bool, ...]]:
    """(reading, result after it), oldest first -> the readings that open, None = nothing proven: the default holds. As auto_set_pf.fit: the older and the newer half must each hold `samples` orders
    of the choice and have earned, a short half counts less, and the weaker half must beat what the default made by `better`."""
    kept, n = list(kept), len(FLOORS)
    if len(kept) < 2 * samples:
        return None
    halves = []
    for rows in (kept[:len(kept) // 2], kept[len(kept) // 2:]):
        table = [[0, 0.0, 0.0] for _ in FLOORS]
        for k, net in rows:
            table[k][0] += 1
            table[k][1 if net > 0 else 2] += abs(net)
        halves.append(table)
    def worth(a: int, b: int) -> float:
        out = math.inf
        for table in halves:
            count, gain, loss = (sum(x[k] for x in table[a:b]) for k in range(3))
            if count < samples:
                return 0.0
            pf = min(5.0, gain / loss) if loss > 0 else 5.0 if gain > 0 else 0.0
            out = min(out, (pf - 1) * count / (count + samples))
        return max(0.0, out)
    base = worth(next((k for k in range(n) if FLOORS[k] >= default), n - 1), n)
    spans = [(a, n) for a in range(n)] + ([(0, b) for b in range(1, n)] if both else [])
    best = max(spans, key=lambda span: (worth(*span), span[1] - span[0], -span[0]))
    return tuple(best[0] <= k < best[1] for k in range(n)) if worth(*best) > base * (1 + better) + 1e-12 else None


def four_together(bars: Sequence[Sequence[float]]) -> Tuple[List[float], ...]:
    """Open, high, low, close, turnover of the bars of four candles, the newest one ending on the newest candle; the oldest candles that fill no bar are left out."""
    o, h, l, c, t = bars
    a = len(c) % 4
    part = lambda x: (x[a::4], x[a + 1::4], x[a + 2::4], x[a + 3::4])
    return o[a::4], list(map(max, *part(h))), list(map(min, *part(l))), c[a + 3::4], [math.fsum(x) for x in zip(*part(t))]


def trail_of(raw: Any) -> Tuple[float, float, float]:
    """{"from": 1, "tightFrom": 3, "tight": 0.5} in stop distances: the stop stands still until the order is `from` ahead, then follows at one distance, from `tightFrom` on at `tight`; absent = follows at once."""
    raw = raw if isinstance(raw, dict) else {}
    start, far, tight = (float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and lo <= x <= hi else d
                         for x, lo, hi, d in ((raw.get("from"), 0, 5, 0.0), (raw.get("tightFrom"), 1, 20, 0.0), (raw.get("tight"), 0.1, 1, 1.0)))
    return start, far, tight if far else 1.0


def trail_level(best: float, stop: float, trail: Tuple[float, float, float]) -> float:
    """Where the stop of an order stands that was `best` ahead at most (fractions of the entry price); it never moves back, because `best` never does."""
    start, far, tight = trail
    if best < start * stop:
        return -stop
    return best - stop * (tight if far and best >= far * stop else 1.0)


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
        self.volumes = _numbers(cfg.get("volumes"), VOLUMES, 1.0, 1000.0)
        wide = _numbers(cfg.get("stopVolumes"), self.volumes, 1.0, 1000.0)                                # the trailing Sets' own multiples
        steps = [int(x) for x in _numbers(cfg.get("steps"), (), 1, 100)]
        stops = () if steps and cfg.get("stops") == [] else _numbers(cfg.get("stops"), tuple(STOPS), 0.3, 30.0)
        off = {str(p) for p in cfg.get("signalsOff") or () if isinstance(p, str)} if isinstance(cfg.get("signalsOff"), (list, tuple)) else set()
        self.tf = frame_of(cfg.get("tf")) or 60
        self.sec = seconds(self.tf)
        if self.tf < 0:                                                # the shortest candles run the flash Sets alone: every other rule lost on them
            stops, steps, cfg = (), [], {**cfg, "micro": False, "climax": False}
        self.mean_n = max(MEAN_N, 604800 // self.sec) if self.tf > 0 else FLASH_MEAN      # seven days
        self.keep, self.warmup = max(KEEP, self.mean_n + 30), max(WARMUP, self.mean_n + 1)
        modes = [m for m in ("follow", "fade") if m in cfg["modes"]] if isinstance(cfg.get("modes"), (list, tuple)) else []
        stop_modes = [m for m in ("follow", "fade") if m in cfg["stopModes"]] if isinstance(cfg.get("stopModes"), (list, tuple)) else []
        hours = cfg.get("hold")
        self.hold = hours * 60 // self.tf if 0 < self.tf < 60 and type(hours) is int and 1 <= hours <= 720 else 0       # candles a trailing Set of a frame may be held; 0 = hold_of
        self.paths = paths_of(cfg)
        self.lanes = self.paths[0]
        own = cfg["groups"] if isinstance(cfg.get("groups"), dict) else {}
        part_of = {(name, ""): own[name] if isinstance(own.get(name), dict) else {} for name in GROUPS}       # a group, then each range of it with settings of its own
        for name in GROUPS:
            split = part_of[name, ""].get("ranges")
            for span in RANGES if isinstance(split, dict) else ():
                if isinstance(split.get(span), dict):
                    part_of[name, span] = {**part_of[name, ""], **split[span]}
        self._parts = tuple(part_of)
        self._uses: List[Tuple[int, ...]] = []                         # per group the paths its Sets go: the book's, or the group's own
        for mine_cfg in part_of.values():
            mine = paths_of(mine_cfg, None)
            if mine and mine_cfg.get("beside") is True:               # beside the book's paths instead of in their place
                mine = tuple(dict.fromkeys(paths_of(cfg) + mine))
            self.paths += tuple(p for p in mine if p not in self.paths)
            self._uses.append(tuple(self.paths.index(p) for p in mine or paths_of(cfg)))
        self.auto: List[Any] = [auto_of(x.get("auto", cfg.get("auto"))) for x in part_of.values()]
        for k, rule in enumerate(self.auto):                          # its path beside the others, one for all groups with the same rule
            if rule:
                if rule[0] not in self.paths:
                    self.paths += (rule[0],)
                at_path = self.paths.index(rule[0])
                self.auto[k] = (at_path, *rule[1:])
                self._uses[k] += (at_path,)
        self._auto_paths = {rule[0] for rule in self.auto if rule}
        self._chosen: Dict[Tuple[int, int], int] = {}                 # (group, direction) -> the candidates that are its Base lanes today, one bit each
        self._banks: Dict[Any, _Bank] = {}
        self._plans: Dict[int, List[Tuple[str, Any]]] = {}            # Auto path -> per scope its windows
        for at_path in self._auto_paths:
            by: Dict[str, List[Any]] = {}
            for j, lane in enumerate(self.paths[at_path][0]):
                by.setdefault(lane[5] if len(lane) > 5 else "set", []).append((j, lane[:5]))
            self._plans[at_path] = [(scope, _Bank.plan(rows)) for scope, rows in by.items()]
        self._tried: Dict[Tuple[int, int], deque] = {}                # (group, direction) -> per day [day, gains, losses, orders] of what every candidate let in
        tilt = cfg.get("byTarget")                                    # the size of a fixed target's order: (1 % / its target) to this power, so that the small targets weigh as much as the large ones. Only the size: no window reads it
        self.tilt = float(tilt) if type(tilt) in (int, float) and 0 < tilt <= 1 else 0.0
        self.bundle = cfg["bundle"] if type(cfg.get("bundle")) is int and 10 <= cfg["bundle"] <= 1000 else 0      # live: more positions than this on one candle open as fewer (`packed`); every window and figure of the Sets stays
        self.agree = cfg["agree"] if type(cfg.get("agree")) is int and 0 < cfg["agree"] <= 100000 else 0        # live: one volume for a position at least so many orders agree on, none under it
        self.sizes = None if self.agree else sizes_of(cfg.get("block"))
        auto = cfg["block"].get("auto") if self.sizes else None
        self.size_windows = _windows_of(auto if isinstance(auto, dict) else {})
        self.size_weigh = isinstance(auto, dict) and auto.get("weigh") is True
        rule = cfg["block"] if self.sizes else {}
        self.within = rule["within"] if type(rule.get("within")) is int and 1 <= rule["within"] <= 100000 else 1 << 60      # an add is made, and followed, only so many candles after its order; none = as long as it is open
        self.room = float(rule["room"]) / 100 + self.cost if type(rule.get("room")) in (int, float) and 0 < rule["room"] <= 50 else 0.0      # and only while its target is so far away, percent after the cost
        self.block = (0.0, 0) if self.sizes else block_of(cfg.get("block"))
        self.active = active_of(cfg.get("block")) if self.sizes else None
        self.validated = isinstance(auto, dict) and auto.get("validated") is True      # a Block size learns from opened orders alone, not from those a window behind Block keeps on paper
        self.dca = None if self.agree else dca_of(cfg.get("dca"))
        self.downed = [[0, 0.0, 0.0, 0, 0.0, 0.0, 0.0] for _ in (self.dca or ((),))[0]]      # DCA, as `sized`
        self._losing_adds: Dict[Any, int] = {}                        # Block -Active: (its group, size) -> on how many candles in a row its adds lost
        self.grown = [0, 0.0, 0.0]                                    # the adds it enlarged, and what the volume on top won and lost
        self._sizes: Dict[Any, _Moments] = {}                         # (relation, its group, size) -> its procedure
        self.sized = [[0, 0.0, 0.0, 0, 0.0, 0.0, 0.0] for _ in (self.sizes or ((),))[0]]      # per size: results on paper, gains, losses; made, gains, losses with their volume, that volume
        self.back = None if self.agree else back_of(cfg.get("relate"))
        self._backs: Dict[Any, _Back] = {}                            # (relation, active, its group) -> its procedure
        self.backed = [[0, 0.0, 0.0] for _ in (self.back[4] if self.back else ()) for _ in self.back[0]]      # per relation x active: orders it asked more for, gains and losses of that part
        self.axis = None if self.agree else axis_of(cfg.get("axis"))
        self._axes: Dict[Any, _Axis] = {}                             # (relation, its group) -> its lanes
        self.axed = [[0, 0.0, 0.0] for _ in (self.axis[0] if self.axis else ()) for _ in self.axis[2]]      # per relation x length: orders it let through, their gains and losses at one volume
        self.partial = [0, 0.0, 0.0]                                  # orders that carried a partial of Axis, gains and losses of the partials as opened
        self.agree_lanes = agree_lanes_of(cfg.get("agreeLanes")) if self.agree else ()
        self.agreed: Dict[Tuple[str, int, float, float, int], bool] = {}      # open positions enough orders agree on (symbol, side, stop, target, entry hour) -> a lane let it open
        self._after: Dict[Any, deque] = {}                                    # (lane, scope) -> net of its newest positions, the ones that did not open too
        self.agreements = [0, 0.0, 0.0]                                       # those that opened and closed, with their adds: positions, gains, losses
        self.trail = trail_of(cfg.get("trail"))
        self.confirm = confirm_of(cfg.get("confirm"))
        self._waiting: Dict[str, Dict[int, Tuple[Any, ...]]] = {}     # `confirm`: symbol -> Set -> the signal's candle, its close, volumes, stage, whether the procedures raise it
        self.confirms = [0, 0, 0, 0.0, 0.0]                           # signals that waited, orders they became; of those closed with their adds: number, gains, losses
        self._traded: Dict[str, Dict[int, Order]] = {}                   # `confirm`: the traded orders; the signals' own stay in `_open` and teach the windows
        self.half = half_of(cfg.get("half"))
        self.relate = [None if self.agree else relate_of(x.get("relate", cfg.get("relate"))) for x in part_of.values()]      # a small account opens one volume whatever is raised
        self._related: Dict[Any, _Relate] = {}                        # Set (and symbol) -> its own losses and nothing of any other's
        self.even = [None if self.agree else even_of(x.get("even", cfg.get("even"))) for x in part_of.values()]
        self._even: Dict[int, _Even] = {}                             # per group with a rule: only its own orders are compared with each other
        self.overall = [None if self.agree else overall_of(x.get("overall", cfg.get("overall"))) for x in part_of.values()]
        self.majority = majority_of(cfg.get("majority")) if not self.agree else None
        self._held: Dict[Tuple[Any, ...], int] = {}                   # its open orders: (group, side) and (group, side, symbol) -> how many
        self._found: Dict[int, deque] = {}                            # per group: how many of its coin and side its newest orders found
        self._line: Dict[int, int] = {}                               # per group, this candle: how many an order has to find to be raised
        self._joints: Dict[Tuple[Any, ...], _Joint] = {}
        self._blocks: Dict[Any, Tuple[_Overall, ...]] = {}            # (whose rule, relation, group) -> its procedures, one per block count
        self._shared = ["overall" not in x for x in part_of.values()]      # the book's own rule: one set of procedures for all groups that have none of their own
        self.relating = [0, 0, 0.0, 0.0, 0.0, 0.0]                    # its closed orders, those raised, gains and losses at one volume, gains and losses as opened
        self.floors = [floor_of(x.get("autoPf")) for x in part_of.values()]
        self._floors: Dict[Any, _Floor] = {}                          # (group, relation, its key) -> what it learned
        self.floored = [[0, 0.0, 0.0, 0, 0.0, 0.0] for _ in part_of]      # per group or range: orders it let through and kept on paper, each with gains and losses at one volume
        self.pretest = pretest_of(cfg.get("pretest"))
        self._pretests = [pretest_of(x["pretest"]) if "pretest" in x else self.pretest for x in part_of.values()]
        only = [set(_numbers(x.get("stops"), (), 0.3, 30.0)) for x in part_of.values()]                        # the trailing distances a group or range trades, the others stay on paper; empty = all
        self._paper: Dict[Tuple[int, int, bool], deque] = {}                 # (indication, direction, a TP step's) -> (hour, net) of its paper orders inside the pre-test's days
        self._off: Set[Tuple[int, int, bool]] = set()                        # those that fail it today
        self._day = -1
        exits = [(x, 0, 0.0, 0.0) for x in stops]
        ratios, caps = _numbers(cfg.get("slRatios"), (1.0,), 0.25, 5.0), caps_of(cfg.get("slMaxByStep"))
        tight, kinds, ways, self.micro_trail = micro_of(cfg.get("micro") if self.tf != 60 else None)
        self.micro = frozenset(tight) - set(stops)                    # the distances only the micro Sets use: FRAME_HOLD candles and a trail of their own
        for n in steps:
            goal = round(n * 0.1 + self.cost * 100, 4)                 # the cost is on top: step 1 delivers 0.1 % net
            exits += [(round(max(goal * r, 200 * self.cost), 4), n, goal, r) for r in ratios_at(n, ratios, caps)]
        self.sets: List[HourSet] = [s for i in (*range(len(SIGNALS)), *indications_of(cfg.get("indications"))) for v in sorted({*self.volumes, *wide}) for x, n, goal, r in exits if v in (self.volumes if n else wide)
                                    for side in (1, -1) for mode in (modes if n else stop_modes or modes) or ("follow",)
                                    for s in (HourSet(i, v, x, self.held(x, n), side, mode == "fade", self.tf, n, goal, r),) if s.pack not in off and f"{s.pack}:{s.id.split(':')[1]}" not in off]
        own_volumes = {k: _numbers(x.get("volumes"), (), 0.0, 1000.0) for k, x in enumerate(part_of.values())}      # `groups.<name>.volumes`: turnover multiples of a group or range of its own, 0 = any candle will do
        at = {key: n for n, key in enumerate(part_of)}
        if any(own_volumes.values()):
            mine = lambda s: own_volumes[at.get((GROUPS[s.group], s.range), s.group)] if not s.step else ()
            first = self.sets[0].volume if self.sets else 0.0
            least_of = {}
            for s in self.sets:
                least_of.setdefault(s._replace(volume=first), s)
            kept, self.sets = self.sets, []
            for s in kept:
                if not mine(s):
                    self.sets.append(s)
                elif least_of[s._replace(volume=first)] is s:
                    self.sets += [s._replace(volume=v) for v in mine(s)]
        self.least = min((s.volume for s in self.sets), default=math.inf)
        self.sets += [s for i in range(MICRO_FROM, CLIMAX_AT) if ALL_SIGNALS[i][0] in kinds for x in tight for side in (1, -1) for mode in ways
                      for s in (HourSet(i, 0.0, x, self.held(x), side, mode == "fade", self.tf),) if s.pack not in off and f"{s.pack}:{s.id.split(':')[1]}" not in off]
        after, open_, far, self.fall, self.climax_volume = climax_of(cfg.get("climax") if self.tf != 60 else None)
        for n in after:                                                # a wide stop of its own: `slMaxByStep` is for the turnover Sets
            goal = round(n * 0.1 + self.cost * 100, 4)
            self.sets.append(HourSet(CLIMAX_AT, 0.0, round(max(goal * far, 200 * self.cost), 4), self.held(0.0, n), 1, False, self.tf, n, goal, far))
        back, back_on, far, most, self._give, hours = rebound_of(cfg.get("rebound") if self.tf == 1 else None)
        self._rebound, self._back_hold = list(range(REBOUND_FROM, len(ALL_SIGNALS))) if back else [], hours * 60
        self._beyond: Dict[Tuple[str, int, int], int] = {}             # (symbol, rebound signal, direction) -> the symbol's last candle that closed beyond the one before it after such a move
        for n in back:
            wide = min(most, n * 0.1 * min(far, next((x for at_most, x in caps if n <= at_most), caps[-1][1] if caps else 100.0)))      # `slMaxByStep` holds here too; the cost on top
            self.sets += [HourSet(i, 0.0, round(wide + self.cost * 100, 4), self._back_hold, side, False, self.tf, n, round(n * 0.1 + self.cost * 100, 4), round(wide, 4)) for i in self._rebound for side in (1, -1)]
        falls, limits, going, fast, near, short = flash_of(cfg.get("flash") if self.tf < 0 else None)
        slowly, self._losing = slow_of(cfg.get("flash") if self.tf < 0 else None)
        for i in range(FLASH_FROM, SLOW_AT + 1 if slowly else SLOW_AT):
            for n in falls:
                top = next((x for at_most, x in caps if n <= at_most), caps[-1][1] if caps else 100.0) * n * 0.1      # `slMaxByStep`: the widest stop of a step, the cost not counted
                for x in [v for v in limits if v <= top + 1e-9] or [round(top, 4)]:
                    self.sets += [HourSet(i, 0.0, round(x + self.cost * 100, 4), FLASH_HOLD, side, False, self.tf, n, round(n * 0.1 + self.cost * 100, 4), x) for side in ((1, -1) if i < SLOW_AT else (1,))]
        self._flash = [i for i in range(FLASH_FROM, SLOW_AT) if falls]
        far, wide_stops, far_on = far_of(cfg.get("flash") if self.tf < 0 else None)
        far_stops = far_stops_of(cfg.get("flash"), wide_stops)
        self.sets += [HourSet(i, 0.0, round(x + self.cost * 100, 4), FLASH_HOLD, side, False, self.tf, n, round(n * 0.1 + self.cost * 100, 4), x) for i in self._flash for n in far
                      for x in wide_stops if x <= next((k for at_most, k in caps if n <= at_most), caps[-1][1] if caps else 100.0) * n * 0.1 + 1e-9 for side in (1, -1)]
        twice, twice_stops, self._gap, self._drop = again_of(cfg.get("flash") if self.tf < 0 else None)
        self._twice = bool(twice and falls)                            # its Sets have moves, shares and the cap of the steps they are
        self._turned: Dict[str, Tuple[int, float]] = {}                # symbol -> candle and close of its last turn
        self.sets += [HourSet(AGAIN_AT, 0.0, round(x + self.cost * 100, 4), FLASH_HOLD, 1, False, self.tf, n, round(n * 0.1 + self.cost * 100, 4), x) for n in (twice if falls else ())
                      for x in twice_stops if x <= next((k for at_most, k in caps if n <= at_most), caps[-1][1] if caps else 100.0) * n * 0.1 + 1e-9]
        rush, rush_stops, rush_on, surge = rush_of(cfg.get("flash") if self.tf < 0 else None)
        self._rush = list(range(RUSH_FROM, REBOUND_FROM)) if rush and falls else []
        self.sets += [HourSet(i, 0.0, round(x + self.cost * 100, 4), FLASH_HOLD, side, False, self.tf, n, round(n * 0.1 + self.cost * 100, 4), x) for i in self._rush for n in rush
                      for x in rush_stops if x <= next((k for at_most, k in caps if n <= at_most), caps[-1][1] if caps else 100.0) * n * 0.1 + 1e-9 for side in (1, -1)]
        self._slow = bool(slowly and falls)
        self.together = together_of(cfg.get("flash") if self.tf < 0 else None)
        coins = {k: part.get("coins") for k, name in ((10, "again"), (11, "rush")) for part in ((cfg.get("flash") or {}).get(name),) if isinstance(part, dict)} if isinstance(cfg.get("flash"), dict) else {}
        self._crowd = {k: coins[k] if type(coins.get(k)) is int and 0 <= coins[k] <= 100 else self.together[1] for k in (0, 10, 11)}      # group of its own (0 = the first turns) -> how many coins of it a candle must bring
        self._few: FrozenSet[int] = frozenset()                        # the groups of which this candle brings fewer: judged on paper
        self._lately: deque = deque()                                  # (candle, result with Block and Relate) of the flash orders closed within the last hour
        self._rested: Dict[Tuple[str, int, int], int] = {}             # (symbol, flash signal, direction) -> the candle of its last signal
        self._at: Tuple[int, Dict[str, Any]] = (-1, {})                # the candle being stepped
        self._majors: Dict[Tuple[int, int], float] = {}                # this candle's market moves: (candles, how long ago)
        at = {key: n for n, key in enumerate(part_of)}
        part = lambda s: at.get((GROUPS[s.group], s.range), s.group)
        quiet = {str(p) for p in cfg.get("paperOnly") or () if isinstance(p, str)} if isinstance(cfg.get("paperOnly"), (list, tuple)) else set()
        trade = set(_numbers(cfg.get("tradeSteps"), (), 1, 100))           # the TP steps that may open orders; every other step is judged on paper all the same. Empty = all
        self.paper = [cfg.get("paper") is True or s.group == 11 and (s.step not in rush_on or s.side > 0 and (s.signal > RUSH_FROM or not surge)) or s.group == 9 and (s.step not in far_on or s.ratio not in far_stops or s.side < 0 and not short) or s.group in (7, 8) and (s.step not in (slowly if s.signal == SLOW_AT else going) and not (s.signal == FLASH_FROM and s.step in fast) or s.ratio not in near or s.side < 0 and not short) or s.signal == CLIMAX_AT and s.step not in open_ or s.group == 12 and s.step not in back_on or s.step > 0 and bool(trade) and s.step not in trade or not s.step and bool(only[part(s)]) and s.stop not in only[part(s)] or s.pack in quiet or f"{s.pack}:{s.id.split(':')[1]}" in quiet for s in self.sets]      # judged, never traded
        self.part = [part(s) for s in self.sets]                       # whose lanes, windows and pre-test: its group's or its range's
        self._pool = [s.group if part_of[GROUPS[s.group], ""].get("together") is True else k for s, k in zip(self.sets, self.part)]      # whose results a window over more than one Set reads
        self._bound: Dict[Tuple[int, int, bool], Tuple[int, float]] = {(s.signal, s.side, s.step > 0): self._pretests[k] for s, k in zip(self.sets, self.part) if self._pretests[k][0]}
        self.group = [s.group for s in self.sets]
        self._run, self._lock = moves_of(cfg.get("flash") if self.tf < 0 else None)
        self._moves = [self.move(s.target, s.group) if s.group in (7, 9, 10, 11, 12) else () for s in self.sets]      # percent: (give,) of one that runs on, (from, at) of one that locks, () = its stop stands still
        size = [float(x["size"]) if type(x.get("size")) in (int, float) and 0 < x["size"] <= 5 else 1.0 for x in part_of.values()]      # `groups.<name>.size`: what one volume of a group is worth, its orders and figures with it
        sides = cfg["block"].get("sides") if isinstance(cfg.get("block"), dict) else None      # `block.sides` ["short"]: the Auto sizes of the other side are followed and judged, and add nothing
        self.adding = tuple(side for name, side in (("long", 1), ("short", -1)) if not isinstance(sides, (list, tuple)) or name in sides)
        self._direct = [x.get("direct") in (True, "parts") for x in part_of.values()]      # `groups.<name>.direct`: its orders open at the candle's close, whatever the others are on: no `confirm`, no `majority`
        self._entire = [x.get("direct") is True for x in part_of.values()]      # and leave in one piece, without `half`; "parts" keeps the parts
        self._still = [x.get("plain") is True for x in part_of.values()]      # the same without the adds: `plain` "adds" takes only those away
        self._plain = [x.get("plain") in (True, "adds") for x in part_of.values()]      # `groups.<name>.plain`: neither Relate nor -Overall raises its orders and no Auto block size is added; both go on judging them
        self._share = [self.share(s.target if s.step else 0.0) * size[k] for s, k in zip(self.sets, self.part)]
        self.by_id = {s.id: i for i, s in enumerate(self.sets)}
        self._of: Dict[Tuple[int, int], List[int]] = {}
        for i, s in enumerate(self.sets):
            self._of.setdefault((s.signal, -s.side if s.fade else s.side), []).append(i)
        self._signals = sorted({s.signal for s in self.sets if s.signal < MICRO_FROM})
        self._sourced = [i for i in self._signals if ALL_SIGNALS[i][0] in SOURCES]                     # read together, in one call
        least: Dict[int, float] = {}                                   # signal -> the least turnover one of its Sets asks for
        for s in self.sets:
            least[s.signal] = min(s.volume, least.get(s.signal, math.inf))
        self._least_of = least
        self._least_plain = any(x < 1 and i not in self._sourced for i, x in least.items() if i < MICRO_FROM)
        self._four = [i for i in self._sourced if ALL_SIGNALS[i][0] in FOUR]                             # read on bars of four candles, the newest of which ends now
        self._sourced = [i for i in self._sourced if ALL_SIGNALS[i][0] not in FOUR]
        self._calm = [i for i in self._sourced if least[i] < 1]         # asked on every candle, the others only on one with the turnover
        self._micro = [i for i in range(MICRO_FROM, FLASH_FROM) if any(s.signal == i for s in self.sets)]
        self.hour = -1
        self.bars: Dict[str, Tuple[List[float], ...]] = {}            # symbol -> open, high, low, close, turnover (newest KEEP candles)
        self.count: Dict[str, int] = {}
        self.last: Dict[str, int] = {}                                 # the newest candle's hour per symbol
        self._turn: Dict[str, Tuple[int, int]] = {}                    # symbol -> candle count, the turnover sum before that candle
        self._open: Dict[str, Dict[int, Order]] = {}
        self.rounds = rounds_of(cfg.get("rounds"))
        self._groups: Dict[Any, List[_Lane]] = {}                      # (path, stage, scope key per lane) -> its windows
        self._rounds: Dict[Any, _Round] = {}
        self._scoped = [[tuple(lane[5] if len(lane) > 5 else "set" for lane in stage) for stage in path] for path in self.paths]
        # Paths that begin with the same stages read the same windows there: the first such path keeps them for all, and an order walks each beginning once (140 paths, 1,344 Sets: the same results in half the time).
        first: Dict[Any, int] = {}
        self._same = [[first.setdefault(path[:level + 1], k) for level in range(len(path))] for k, path in enumerate(self.paths)]
        self._trees = [self._tree(uses, 0) for uses in self._uses]
        self._none = (-1,) * len(self.paths)
        # The windows an order is judged by never change with time: they are looked up once per Set (or per symbol and kind of Set) and kept. And paths that begin with the same
        # stages have the same tapes there, but not the last one: an order on paper never gets into it, whatever a longer path beside it says.
        self._fixed: Dict[Tuple[int, int], List[Any]] = {}
        self._kinds: Dict[Tuple[int, int], List[int]] = {}
        self._mine: Dict[Tuple[int, int], Dict[Any, List[_Lane]]] = {}
        for k, path in enumerate(self.paths):
            for level, scopes in enumerate(self._scoped[k]):
                if self._same[k][level] != k or not level and k in self._auto_paths:
                    continue
                if not any(x.startswith("symbol") for x in scopes):
                    self._fixed[k, level] = [None] * len(self.sets)
                elif "set" not in scopes:
                    seen: Dict[Any, int] = {}
                    self._kinds[k, level] = [seen.setdefault((self._pool[i], *(self._key(x, i, "") for x in scopes)), len(seen)) for i in range(len(self.sets))]
                    self._mine[k, level] = {}
        tapes: Dict[Any, int] = {}
        self._tape = [[tapes.setdefault((path[:level], level == len(path)), len(tapes)) for level in range(len(path) + 1)] for path in self.paths]
        self._sums: List[Dict[int, List[float]]] = [{} for _ in self.sets]                 # per tape that holds orders: orders, gains, losses
        self._reached: Dict[Tuple[int, Tuple[int, ...]], Tuple[int, ...]] = {}         # (part, stages passed) -> its tapes
        self._lengths = tuple(len(path) for path in self.paths)
        ends = [min((level for level, stage in enumerate(path) if any(len(lane) > 6 for lane in stage)), default=99) for path in self.paths]
        self._real = [tuple((k, ends[k]) for k in uses if ends[k] < 99) for uses in self._uses]      # per part: the paths with a window after Block and Relate, and its stage
        self._capped: Dict[Tuple[int, ...], Tuple[int, ...]] = {}                      # stages passed -> the same without the last one: an order on paper
        self._volumes: Dict[Tuple[int, ...], Tuple[int, bool]] = {}                    # stages passed -> the paths that let the order out, and whether one of them is no Auto path
        self.adds: List[Order] = []                                   # the orders whose Block add opens at the newest candle's close
        self.sized_adds: List[Tuple[Order, float, float]] = []        # the same of the Auto sizes: order, size, volume
        self.added = [0, 0.0, 0.0]                                    # closed adds, their gains and losses (in volumes of an order)
        self.hours = [0, 0]                                           # hours in which Exec orders closed, and those with a positive sum

    # ---- signals ----------------------------------------------------------------------------------------------------------------
    def held(self, stop: float, fixed: Any = 0, move: Tuple[float, ...] = ()) -> int:
        """Candles a Set may be held; `fixed`: it has a target of its own, `move`: and runs on from there (`rebound`, the only such Sets of a frame of minutes)."""
        if move and self.tf > 0:
            return self._back_hold
        return self.hold if self.hold and not fixed and stop not in self.micro else hold_of(stop, self.tf)

    def own_hours(self, stop: float, fixed: Any = 0, move: Tuple[float, ...] = ()) -> int:
        """The hours a bundle's id carries: 0 = the usual holding time of its distance."""
        if move and self.tf > 0:
            return self._back_hold * self.tf // 60
        return 0 if fixed or stop in self.micro or not self.hold else self.hold * self.tf // 60

    def move(self, target: float, group: int = 7) -> Tuple[float, ...]:
        """How the stop of a flash order with this target (percent, the cost in it) moves: (give,), (from, at) or (); from and at with the cost on top."""
        step, cost = round(target * 10 - self.cost * 1000, 6), self.cost * 100
        if group == 12:
            return (round(max(self._give, step * 0.1), 4),)
        if group == 11:                                                # a rush has no target: it goes as far as it goes
            return (round(max(0.15, step * 0.05), 4),)
        if self._run[1] and 0 < step <= self._run[0]:
            return (round(max(self._run[1], self._run[2] * step * 0.1), 4),)
        return (round(self._lock[1] + cost, 4), round(self._lock[2] + cost, 4)) if self._lock[1] and step > self._lock[0] and self._lock[1] * 10 < step else ()

    def trails(self, stop: float) -> Tuple[float, float, float]:
        return self.micro_trail if stop in self.micro else self.trail

    @staticmethod
    def _direction(signal: int, bars: Tuple[List[float], ...], at: int, sd: Dict[int, float]) -> int:
        """The state of one signal at candle `at` (an index into the kept candles)."""
        kind, k, q = ALL_SIGNALS[signal]
        _, high, low, close, _ = bars
        c = close[at]
        if kind == "channel":
            return 1 if c > max(high[at - k:at]) else -1 if c < min(low[at - k:at]) else 0
        if kind == "boll":
            w = close[at - k + 1:at + 1]
            mean = math.fsum(w) / k
            z = (c - mean) / math.sqrt(max(math.fsum((x - mean) ** 2 for x in w) / k, 1e-18))
        elif kind == "rsi":
            w = close[at - k:at + 1]
            up, down = math.fsum(max(b - a, 0.0) for a, b in zip(w, w[1:])), math.fsum(max(a - b, 0.0) for a, b in zip(w, w[1:]))
            return (1 if up * (100 - q) > down * q else -1 if down * (100 - q) > up * q else 0) if up + down > 0 else 0
        elif kind == "turn":                                           # the momentum over k candles crosses zero
            last, then = close[at - 1], close[at - k]
            return 1 if c > then >= last else -1 if c < then <= last else 0
        else:
            if at not in sd:
                w = close[at - 720:at + 1]
                r = [math.log(b / a) for a, b in zip(w, w[1:])]
                mean = math.fsum(r) / 720
                sd[at] = math.sqrt(max(math.fsum((x - mean) ** 2 for x in r) / 720, 1e-18))
            if kind in ("direction", "active"):
                least = max(0.001 if kind == "direction" else 0.005, q * sd[at] * math.sqrt(k))
                now, before = math.log(c / close[at - k]), math.log(close[at - k] / close[at - 2 * k])
                side = 1 if now > 0 else -1
                if abs(now) < least:
                    return 0
                if kind == "direction":                                # two equal windows in a row, against each other
                    return side if abs(before) >= least and now * before < 0 else 0
                w = close[at - 2 * k:at + 1]                           # active: more movement than the window before, a new extreme, and its newer half agrees
                steps = [b - a for a, b in zip(w, w[1:])]
                tail = steps[-((k + 1) // 2):]
                edge = max(w[:-1]) * 1.0005 if side > 0 else min(w[:-1]) * 0.9995
                lively = math.fsum(map(abs, steps[k:])) >= math.fsum(map(abs, steps[:k]))
                return side if lively and side * (c - edge) > 0 and sum((x > 0) - (x < 0) for x in tail) * side >= 0 else 0
            z = math.log(c / close[at - k]) / (sd[at] * math.sqrt(k))
        return 1 if z > q else -1 if z < -q else 0

    def _climax(self, first: float, c: List[float], turn: List[float]) -> bool:
        """A candle that closes up on the turnover of a sell-off, the price still `fall` percent under a close 10 - 60 candles back."""
        if c[-1] <= first:
            return False
        mean = math.fsum(turn[-MICRO_MEAN:]) / MICRO_MEAN
        return mean > MICRO_TURNOVER and turn[-1] >= self.climax_volume * mean and any(1 - c[-1] / c[-1 - k] >= self.fall / 100 for k in CLIMAX_WINDOWS)

    def _market(self, k: int, ago: int = 0) -> float:
        """The middle one of the majors' moves over the k candles that ended `ago` candles back; 0 while fewer than half of them have candles."""
        got = self._majors.get((k, ago))
        if got is None:
            w = sorted(math.log(c[-1 - ago] / c[-1 - ago - k]) for s in FLASH_MAJORS if s in self._at[1] for c in (self.bars[s][3],) if len(c) > k + ago)
            n = len(w)
            got = self._majors[k, ago] = (w[(n - 1) // 2] + w[n // 2]) / 2 if n * 2 >= len(FLASH_MAJORS) else 0.0
        return got

    def _flashes(self, symbol: str, c: List[float], turn: List[float]) -> List[Tuple[int, int]]:
        """The coin and the majors fell (or rose) together within minutes, on three times the turnover, and both turn on this candle: (signal, direction), against that move."""
        out, back, again = [], c[-1] / c[-4] - 1, False
        side = 1 if back > 0 else -1
        for signal in self._flash if back else ():
            _, k, q = ALL_SIGNALS[signal]
            if min(side * (c[-1 - ago] / c[-1 - ago - k] - 1) for ago in FLASH_AGO) > -q / 100:
                continue
            if side * self._market(3) <= FLASH_TURN or min(side * self._market(k, ago) for ago in FLASH_AGO) > -FLASH_MARKET:
                continue
            mean = math.fsum(turn[-FLASH_MEAN:]) / FLASH_MEAN
            if mean * 86400 / self.sec <= FLASH_DAY or math.fsum(turn[-30:]) < 90 * mean:
                continue
            again = True
            if self._at[0] - self._rested.get((symbol, signal, side), -FLASH_REST) < FLASH_REST:
                continue
            self._rested[symbol, signal, side] = self._at[0]
            out.append((signal, side))
        if self._twice and side > 0 and again:
            now, last = self._at[0], self._turned.get(symbol)
            if out:
                self._turned[symbol] = now, c[-1]
            elif last and self._gap <= now - last[0] < AGAIN_UNTIL and c[-1] < last[1] and min(self.bars[symbol][2][last[0] - now:]) <= last[1] * (1 - self._drop / 100):
                self._turned[symbol] = now, c[-1]
                out.append((AGAIN_AT, 1))
        for signal in self._rush:
            _, k, q = ALL_SIGNALS[signal]
            side = 1 if self._market(k) > 0 else -1
            if side * self._market(k) < q / 100 or side * self._market(3) <= q / 300 or side * self._market(1) <= 0 or side * (c[-1] - c[-2]) <= 0 or side * math.log(c[-1] / c[-1 - k]) < RUSH_COIN * q / 100:
                continue
            if math.fsum(turn[-FLASH_MEAN:]) / FLASH_MEAN * 86400 / self.sec <= FLASH_DAY or self._at[0] - self._rested.get((symbol, signal, side), -FLASH_REST) < FLASH_REST:
                continue
            self._rested[symbol, signal, side] = self._at[0]
            out.append((signal, side))
        if self._slow and back > 0 and self._market(18) > SLOW_TURN and self._market(3) > SLOW_LAST and min(self._market(360, ago) for ago in FLASH_AGO) <= -SLOW_MARKET:
            _, k, q = ALL_SIGNALS[SLOW_AT]
            if min(math.log(c[-1 - ago] / c[-1 - ago - k]) for ago in FLASH_AGO) <= -q / 100 and math.fsum(turn[-FLASH_MEAN:]) / FLASH_MEAN * 86400 / self.sec > FLASH_DAY:
                if self._at[0] - self._rested.get((symbol, SLOW_AT, 1), -FLASH_REST) >= FLASH_REST:
                    self._rested[symbol, SLOW_AT, 1] = self._at[0]
                    out.append((SLOW_AT, 1))
        return out

    def _rebounds(self, symbol: str, bars: Tuple[List[float], ...]) -> List[Tuple[int, int]]:
        """The price ran one way for hours, by `q` standard deviations, and the newest candle is the first to close beyond the one before it the other way: (signal, direction), against the move."""
        _, high, low, c, _ = bars
        side = 1 if c[-1] > high[-2] else -1 if c[-1] < low[-2] else 0
        out, at, one = [], self.count[symbol], 0.0
        for signal in self._rebound if side else ():
            _, k, q = ALL_SIGNALS[signal]
            went = max(-side * math.log(c[-1 - ago] / c[-1 - ago - k]) for ago in REBOUND_AGO)
            if went < REBOUND_LEAST:
                continue
            if not one:
                w = c[-REBOUND_MEAN - 1:]
                one = math.sqrt(math.fsum(math.log(b / a) ** 2 for a, b in zip(w, w[1:])) / REBOUND_MEAN)
            if went <= q * one * math.sqrt(k):
                continue
            if self._beyond.get((symbol, signal, side), 0) != at - 1:
                out.append((signal, side))
            self._beyond[symbol, signal, side] = at
        return out

    def _losing_now(self) -> bool:
        """Whether the flash orders closed within the last hour brought a loss together, Block and Relate counted."""
        rows = self._lately
        while rows and rows[0][0] <= self._at[0] - SLOW_MEMORY:
            rows.popleft()
        return math.fsum(x for _, x in rows) < 0

    def _patterns(self, bars: Tuple[List[float], ...]) -> List[Tuple[int, int]]:
        """The micro indications on the newest candle, as (signal, direction). Only where the coin moves: the last 15 candles range over MICRO_RANGE on average, and it is traded."""
        o, h, l, c, t = (x[-61:] for x in bars)
        falls = [(CLIMAX_AT, 1)] if self._micro[-1] == CLIMAX_AT and self._climax(o[-1], c, bars[4]) else []
        if math.fsum(math.log(a / b) for a, b in zip(h[-15:], l[-15:])) / 15 <= MICRO_RANGE:
            return falls
        mean = math.fsum(bars[4][-MICRO_MEAN:]) / MICRO_MEAN
        if mean <= MICRO_TURNOVER:
            return falls
        out = falls
        body, span, last = c[-1] - o[-1], max(h[-1] - l[-1], 1e-12), c[-2] - o[-2]
        up, down = (h[-1] - max(o[-1], c[-1])) / span, (min(o[-1], c[-1]) - l[-1]) / span                # its wicks
        for signal in self._micro[:-1] if self._micro[-1] == CLIMAX_AT else self._micro:
            kind, k, q = ALL_SIGNALS[signal]
            d = 0
            if kind in ("rsi", "psar", "adx"):
                d = thin_of(kind, k, q, bars[1], bars[2], bars[3])
            elif kind == "engulf":                                       # the candle takes the one before back, half as large again, on twice the turnover
                if t[-1] > 2 * mean and abs(body) > 1.5 * abs(last):
                    d = 1 if body > 0 > last and c[-1] > o[-2] and o[-1] <= c[-2] else -1 if body < 0 < last and c[-1] < o[-2] and o[-1] >= c[-2] else 0
            elif kind == "inside":                                     # out of the candle that held the one before this
                if h[-2] < h[-3] and l[-2] > l[-3]:
                    d = 1 if c[-1] > h[-3] else -1 if c[-1] < l[-3] else 0
            elif kind == "run":                                        # k closes in a row one way
                w = c[-k - 1:]
                d = 1 if all(b > a for a, b in zip(w, w[1:])) else -1 if all(b < a for a, b in zip(w, w[1:])) else 0
            elif kind == "pin":                                        # a long wick at the extreme of k candles: away from it
                d = 1 if down > 0.6 and l[-1] <= min(l[-k:]) else -1 if up > 0.6 and h[-1] >= max(h[-k:]) else 0
            else:
                top, low = max(h[-k - 1:-1]), min(l[-k - 1:-1])
                if kind == "burst":                                    # out of the range of the k candles before, on q times the turnover
                    d = (1 if c[-1] > top else -1 if c[-1] < low else 0) if t[-1] > q * mean else 0
                else:                                                  # sweep: beyond that range and back inside
                    d = -1 if h[-1] > top > c[-1] and up > 0.5 else 1 if l[-1] < low < c[-1] and down > 0.5 else 0
            if d:
                out.append((signal, d))
        return out

    def _turnover(self, symbol: str, turn: List[float]) -> float:
        """The turnover of the mean_n candles before the newest one, carried from candle to candle in whole numbers: the same bits as adding them all up again."""
        n, count = self.mean_n, self.count[symbol]
        at, total = self._turn.get(symbol, (-1, 0))
        if at == count - 1 and len(turn) >= n + 2:
            total += int(turn[-2] * SCALE) - int(turn[-n - 2] * SCALE)
        else:
            total = sum(int(x * SCALE) for x in turn[-n - 1:-1])
        self._turn[symbol] = (count, total)
        return total / SCALE_I

    def _entries(self, symbol: str) -> List[int]:
        """The Sets whose signal starts on the symbol's newest candle."""
        bars, n = self.bars[symbol], self.count[symbol]
        if n <= self.warmup:
            return []
        if self._flash:
            return [i for signal, d in self._flashes(symbol, bars[3], bars[4]) for i in self._of.get((signal, d), ())]
        turn = bars[4]
        mean = self._turnover(symbol, turn) / self.mean_n
        ratio = turn[-1] / mean if mean > 1e-9 else 0.0
        out = [i for signal, d in self._patterns(bars) for i in self._of.get((signal, d), ())] if self._micro else []
        if self._rebound:
            out += [i for signal, d in self._rebounds(symbol, bars) for i in self._of.get((signal, d), ())]
        if ratio <= self.least:
            return out
        at, sd = len(turn) - 1, {}
        names = lambda these: [(ALL_SIGNALS[i][0].removesuffix("-x4"), signal_sources.RANGES[ALL_SIGNALS[i][1]]) for i in these]
        loud = ratio > min((x for x in self._least_of.values() if x >= 1), default=math.inf)
        asked = self._sourced if loud else self._calm
        began = dict(zip(asked, signal_sources.starts(names(asked), *bars))) if asked else {}
        if self._four:
            began.update(zip(self._four, signal_sources.starts(names(self._four), *four_together(bars))))
        for signal in self._signals if loud or self._least_plain else began:
            if signal in began:
                d = began[signal]
            else:
                d = self._direction(signal, bars, at, sd)
                d = d if d and d != self._direction(signal, bars, at - 1, sd) else 0
            if d:
                out += [i for i in self._of.get((signal, d), ()) if ratio > self.sets[i].volume]
        return out

    # ---- stages -----------------------------------------------------------------------------------------------------------------
    def _key(self, scope: str, set_i: int, symbol: str) -> Any:
        return SCOPE_KEYS[scope](self.sets[set_i], symbol) if scope != "set" else set_i

    def _windows(self, path: int, level: int, set_i: int, symbol: str) -> List[_Lane]:
        """The windows this order is judged by at one stage of one path."""
        path = self._same[path][level]
        node = (path, level)
        fixed = self._fixed.get(node)
        if fixed is not None:
            got = fixed[set_i]
            if got is None:
                got = fixed[set_i] = self._find(path, level, set_i, symbol)
            return got
        mine = self._mine.get(node)
        if mine is None or not symbol:
            return self._find(path, level, set_i, symbol)
        kind = (symbol, self._kinds[node][set_i])
        got = mine.get(kind)
        if got is None:
            got = mine[kind] = self._find(path, level, set_i, symbol)
        return got

    def _find(self, path: int, level: int, set_i: int, symbol: str) -> List[_Lane]:
        out = []
        for k, (scope, lane) in enumerate(zip(self._scoped[path][level], self.paths[path][level])):
            key = (path, level, k, set_i if scope == "set" else (self._pool[set_i], self._key(scope, set_i, symbol)))
            got = self._groups.get(key)
            if got is None:
                got = self._groups[key] = _Lane(*lane[:5], after=len(lane) > 6)
            out.append(got)
        return out

    def _candidates(self, path: int, set_i: int, symbol: str) -> List[_Bank]:
        """The windows of an Auto path's Base stage this order is judged by."""
        out = []
        for scope, plan in self._plans[path]:
            key = (path, scope, set_i if scope == "set" else (self.part[set_i], self._key(scope, set_i, symbol)))
            got = self._banks.get(key)
            if got is None:
                got = self._banks[key] = _Bank(plan)
            out.append(got)
        return out

    def _lets_in(self, path: int, set_i: int, symbol: str) -> int:
        """The candidates open for this order, one bit each."""
        out = 0
        for bank in self._candidates(path, set_i, symbol):
            out |= bank.open
        return out

    def _tree(self, paths: Sequence[int], level: int) -> List[Tuple[int, int, Tuple[int, ...], Any]]:
        """The beginnings these paths share, stage by stage: (path that keeps the windows, stage, the paths going through it, what follows)."""
        nodes: Dict[int, List[int]] = {}
        for k in paths:
            if level < len(self.paths[k]):
                nodes.setdefault(self._same[k][level], []).append(k)
        return [(keep, level, tuple(ks), self._tree(ks, level + 1)) for keep, ks in nodes.items()]

    def _levels(self, set_i: int, symbol: str) -> Tuple[int, ...]:
        """`passed` of every path at once."""
        part = self.part[set_i]
        out = list(self._none)
        for k in self._uses[part]:
            out[k] = 0
        todo = list(self._trees[part])
        while todo:
            keep, level, ks, more = todo.pop()
            if not level and keep in self._auto_paths:
                mine = self._chosen.get((part, self.sets[set_i].side), 0)
                if mine and self._lets_in(keep, set_i, symbol) & mine:
                    for k in ks:
                        out[k] = 1
                    todo += more
                continue
            for lane in self._windows(keep, level, set_i, symbol):
                if lane.open:
                    for k in ks:
                        out[k] = level + 1
                    todo += more
                    break
        return tuple(out)

    def passed(self, set_i: int, path: int = 0, symbol: str = "") -> int:
        """How many stages the Set passes now on one path, in order (each judged on that path's own tape of the stage)."""
        if path not in self._uses[self.part[set_i]]:
            return -1                                                  # not a path of its group or range
        done = 0
        for level in range(len(self.paths[path])):
            if not level and path in self._auto_paths:
                if not self._lets_in(path, set_i, symbol) & self._chosen.get((self.part[set_i], self.sets[set_i].side), 0):
                    break
            elif not any(lane.passes() for lane in self._windows(path, level, set_i, symbol)):
                break
            done += 1
        return done

    def _multiple(self, set_i: int, symbol: str) -> int:
        return 1 + sum(got.level for row in self.rounds for got in (self._rounds.get((row, self._key(row[0], set_i, symbol))),) if got is not None)

    def _book(self, row: Closed, levels: Tuple[int, ...]) -> None:
        s = self.sets[row.set_i]
        if (s.signal, s.side, s.step > 0) in self._bound:
            self._paper.setdefault((s.signal, s.side, s.step > 0), deque()).append((row.exit_hour, row.net))
        part, net = self.part[row.set_i], row.net
        whole = net * (1 + row.raised) + math.fsum(x * much for _, _, x, much in row.sizes) + math.fsum(x * much for _, _, x, much in row.dca) + (row.add * self.block[1] if row.add is not None else 0.0) if self._real[part] or self._slow else net
        if self._slow and row.volume and s.group == 7:
            self._lately.append((row.exit_hour, whole * row.volume))
        todo = list(self._trees[part])
        while todo:
            keep, level, ks, more = todo.pop()
            if levels[ks[0]] >= level:                                # the order was one of this stage's: every path through it says the same
                for lane in self._candidates(keep, row.set_i, row.symbol) if not level and keep in self._auto_paths else self._windows(keep, level, row.set_i, row.symbol):
                    lane.push(whole if getattr(lane, "after", False) else net)
                todo += more
        at, size, mine, tapes = 1 if net > 0 else 2, abs(net), self._sums[row.set_i], self._reached.get((part, levels))
        if tapes is None:
            tapes = self._reached[part, levels] = tuple(dict.fromkeys(x for path in self._uses[part] for x in self._tape[path][:levels[path] + 1]))
        for x in tapes:
            t = mine.get(x)
            if t is None:
                t = mine[x] = [0, 0.0, 0.0]
            t[0] += 1
            t[at] += size
        reached = 3 if row.volume else min(2, max(levels))            # "exec" counts what was traded
        for rule in self.rounds:
            if reached >= STAGE_NAMES.index(rule[3]):
                key = (rule, self._key(rule[0], row.set_i, row.symbol))
                got = self._rounds.get(key)
                if got is None:
                    got = self._rounds[key] = _Round(rule[1], rule[2])
                got.push(row.net)

    # ---- one hour ---------------------------------------------------------------------------------------------------------------
    def step(self, hour: int, candles: Dict[str, Sequence[float]], enter: Optional[Set[str]] = None) -> Tuple[List[Order], List[Closed]]:
        """One completed hourly candle of every symbol, [open, high, low, close, volume]. Returns the orders that open at its close and those that closed inside it.
        `enter` limits the entries (a symbol that left the universe only finishes the orders it has)."""
        if hour <= self.hour:
            return [], []
        if hour * self.sec // 86400 != self._day:
            self._day = hour * self.sec // 86400
            self._judge(hour)
        closed: List[Closed] = []
        levels: List[Tuple[int, ...]] = []
        evens: List[Tuple[Any, float, int]] = []
        autos: List[Tuple[int, int, int, float]] = []
        related: List[Tuple[int, str, float, Optional[Tuple[float, ...]], Tuple[int, ...]]] = []
        adds: List[Order] = []
        sized: List[Tuple[Order, float, float]] = []
        backs: List[Tuple[int, str, float, Tuple[float, ...], Tuple[float, ...]]] = []
        axes: List[Tuple[Order, float]] = []
        floors: List[Tuple[int, str, float, Tuple[float, ...], bool]] = []
        taken: List[float] = []                                        # what the parts brought that leave on this candle, in volumes as opened
        names = sorted(candles)
        for symbol in names:
            o, h, l, c, v = (float(x) for x in candles[symbol][:5])
            held = self.bars.setdefault(symbol, ([], [], [], [], []))
            for column, x in zip(held, (o, h, l, c, c * v)):
                column.append(x)
                if len(column) > self.keep + 200:
                    del column[:-self.keep]
            self.count[symbol] = self.count.get(symbol, 0) + 1
            book, real = self._open.get(symbol), self._traded.get(symbol)
            if not book and not real:
                continue
            up, down, first = h, l, o
            for i, row in [*(book or {}).items(), *real.items()] if real else list(book.items()):
                if row.low < down and up < row.high and hour < row.end:
                    continue
                s = self.sets[i]
                e = row.entry
                worst, best = (down / e - 1, up / e - 1) if s.side > 0 else (1 - up / e, 1 - down / e)
                if worst <= row.level:
                    gross, reason = min(row.level, s.side * (first / e - 1)), "sl"
                elif best >= (reach := (s.target if len(self._moves[i]) != 1 else 0) / 100 or self.target[s.side]):
                    gross, reason = reach, "tp"
                elif self._moves[i] and best > row.best and moved(row.level, best, s.target / 100, self._moves[i]) > max(row.level, s.side * (c / e - 1)):
                    gross, reason = s.side * (c / e - 1), "sl"            # the stop this candle made lies beyond its close already: it leaves here, as live, not at the next candle's better open
                elif hour >= row.end:
                    gross, reason = s.side * (c / e - 1), "time"
                else:
                    if best > row.best:
                        row.best = best
                        if s.step and self._moves[i]:
                            row.level = moved(row.level, best, s.target / 100, self._moves[i])
                        elif not s.step:
                            row.level = max(row.level, trail_level(best, s.stop / 100, self.trails(s.stop)))
                    while self.half and len(row.half) < len(self.half[0]) and not s.step and not self._entire[self.part[i]] and not (self.confirm and row.levels and not self._direct[self.part[i]]) and best >= self.half[0][len(row.half)] * s.stop / 100:
                        row.half += (hour,)
                        if row.volume:
                            taken.append(self._part(s, len(row.half) - 1) * row.volume * (1 + row.raised) * self._share[i])
                    if self.half and self.half[2] and row.sizes and not s.step and not self._entire[self.part[i]]:
                        for k, (price, _, much) in enumerate(row.sizes):
                            if k not in row.split and s.side * ((up if s.side > 0 else down) / price - 1) >= self.half[2] * s.stop / 100:
                                row.split[k] = hour
                                if much and row.volume:
                                    taken.append(self._part(s) * much * row.volume * self._share[i])
                    ahead = s.side * (c / e - 1)
                    if self.sizes and (row.volume or row.judged) and len(row.sizes) < len(self.sizes[0]) and ahead > row.level and (enter is None or symbol in enter) and hour - row.entry_hour <= self.within and (not self.room or not s.step or len(self._moves[i]) == 1 or s.target / 100 - ahead >= self.room):
                        while len(row.sizes) < len(self.sizes[0]) and ahead >= self.sizes[0][len(row.sizes)] * s.stop / 100:
                            k = len(row.sizes)
                            much = 0.0 if self._plain[self.part[i]] or s.side not in self.adding else self._sized(i, symbol, k)
                            if self.active and row.volume and not self._plain[self.part[i]] and s.side in self.adding:
                                lost = self._losing_adds.get((self._whose(self.active[0], i, symbol), k), 0)
                                if lost >= self.active[1]:
                                    row.extra[k] = min(self.active[3], self.active[2] * (lost - self.active[1] + 1))
                                    much += row.extra[k]
                            row.sizes.append((c, hour, much))
                            if much and row.volume:
                                sized.append((row, self.sizes[0][k], much))
                    if self.dca and ahead < 0 and (row.volume or row.judged) and len(row.downs) < len(self.dca[0]) and ahead > row.level + 2 * self.cost and (enter is None or symbol in enter):
                        while len(row.downs) < len(self.dca[0]) and -ahead >= self.dca[0][len(row.downs)] * s.stop / 100:
                            k = len(row.downs)
                            much = 0.0 if self._plain[self.part[i]] or self.majority and self.majority[3] and not row.goes else self._sized(i, symbol, -1 - k)
                            row.downs.append((c, hour, much))
                            if much and row.volume:
                                sized.append((row, -self.dca[0][k], much))
                    if (not row.add and self.block[1] and (row.volume or row.judged) and ahead >= self.block[0] * s.stop / 100 and ahead > row.level
                            and (enter is None or symbol in enter)):
                        row.add, row.add_hour = c, hour
                        if row.volume:
                            adds.append(row)
                    # Until a candle reaches its stop or beats its best price (or reaches its target) an order stands still; one that may still get a Block or DCA add, or part with one, is looked at every time. A hair inside, the exact comparison decides there.
                    if not (row.volume or row.judged) or (not self.sizes or len(row.sizes) == len(self.sizes[0]) and (not self.half or not self.half[2] or self._entire[self.part[i]] or len(row.split) == len(row.sizes))) and (not self.dca or len(row.downs) == len(self.dca[0])) and (row.add or not self.block[1]):
                        far, near = min(row.best, reach), 1e-9
                        row.low, row.high = (e * (1 + row.level) * (1 + near), e * (1 + far) * (1 - near)) if s.side > 0 else (e * (1 - far) * (1 + near), e * (1 - row.level) * (1 - near))
                    continue
                if row.levels:
                    del book[i]
                else:
                    del real[i]
                net = gross - self.cost if not row.half else math.fsum(self._part(s, k) for k in range(len(row.half))) + (1 - self.half[1] * len(row.half)) * (gross - self.cost)
                add = s.side * (e * (1 + s.side * gross) / row.add - 1) - self.cost if row.add else None
                sizes = tuple((x, at, s.side * (e * (1 + s.side * gross) / price - 1) - self.cost, much) for x, (price, at, much) in zip(self.sizes[0], row.sizes)) if row.sizes else ()
                parts = tuple((row.split.get(k, -1), x[2], row.extra.get(k, 0.0)) for k, x in enumerate(sizes)) if sizes and (self.active or self.half and self.half[2]) else ()
                if row.split:
                    sizes = tuple((x, at, self._part(s) + (1 - self.half[3]) * whole if k in row.split else whole, much) for k, (x, at, whole, much) in enumerate(sizes))
                closed.append(Closed(i, symbol, row.entry_hour, hour, net, row.stage, reason, add, row.add_hour, row.volume, row.raised,
                                     sizes, row.half,
                                     tuple((x, at, s.side * (e * (1 + s.side * gross) / price - 1) - self.cost, much) for x, (price, at, much) in zip(self.dca[0], row.downs)) if row.downs else (), parts))
                if row.asked:
                    floors.append((i, symbol, net, *row.asked))
                if row.backs:
                    backs.append((i, symbol, net, row.backs, row.brings))
                if row.axis is not None:
                    axes.append((row, net))
                if row.ratios or row.blocks:
                    related.append((i, symbol, net, row.ratios, row.blocks))
                levels.append(row.levels)
                if row.auto:
                    autos.append((self.part[i], s.side, row.auto, net))
                if row.even:
                    evens.append((row.even, net, row.volume))
        busy = {(row.symbol, row.set_i) for row, passed in zip(closed, levels) if passed}
        opened: List[Order] = []
        self._at, self._majors = (hour, candles), {}
        due = [(symbol, self._entries(symbol) if enter is None or symbol in enter else ()) for symbol in names]
        if self.together[1]:
            here = [{g if (g := self.sets[i].group) >= 10 else 0 for i in sets} for _, sets in due if sets]
            self._few = frozenset(k for k, least in self._crowd.items() if sum(k in groups for groups in here) < least)
        for symbol in names if self._waiting else ():
            if enter is None or symbol in enter:
                opened += self._confirmed(symbol, hour)
            else:
                self._waiting.pop(symbol, None)
        for symbol, sets in due:
            self.last[symbol] = hour
            for i in sets:
                book = self._open.setdefault(symbol, {})
                if i in book or (symbol, i) in busy:                  # one position per Set and symbol; the candle that closed one opens none
                    continue
                s = self.sets[i]
                now, volume = self._now(i, symbol)
                rule, asked = self.floors[self.part[i]], ()
                if rule and volume:                                    # every stage lets it through: now its own minimum PF
                    mine = self._floors_of(i, symbol)
                    asked = tuple([got.pf(rule[1]) for got in mine])
                    if sum(got.lets(k, *rule[3:4], *rule[5:]) for got, k in zip(mine, asked)) < rule[2]:
                        now, volume = self._on_paper(now), 0
                row = book[i] = Order(i, symbol, hour, self.bars[symbol][3][-1], s.stop / 100, s.hold, now, volume)
                row.asked = (asked, volume > 0) if asked else ()
                row.judged = any(row.levels[k] >= level for k, level in self._real[self.part[i]])
                own = row.judged or row.volume and self._volume(row.levels)[1]      # opened by an Auto lane alone: beside the procedures, neither raised by them nor teaching them
                if self.auto[self.part[i]] and not self.paper[i]:
                    row.auto = self._lets_in(self.auto[self.part[i]][0], i, symbol)
                wait = self.confirm and not self._direct[self.part[i]]
                if wait and row.volume:                       # every window goes on judging the signal as it came; what is traded waits for the next close
                    if i not in self._traded.get(symbol, ()):
                        self.confirms[0] += i not in self._waiting.get(symbol, ())
                        self._waiting.setdefault(symbol, {}).setdefault(i, (hour, row.entry, row.volume, row.stage, own))
                    row.volume = 0
                if not wait or row.judged:
                    self._dress(row, own)
                opened.append(row)
        if self.back and self.back[12] and opened:
            self._share_back(opened)
        if self.majority:                                              # from the next candle on: nothing that opened here saw another of this candle, or one that left on it
            for row in opened:
                if row.volume:
                    s = self.sets[row.set_i]
                    self._found.setdefault(s.group, deque(maxlen=self.majority[2])).append(self._held.get((s.group, s.side, row.symbol), 0))
            self._hold(((row.set_i, row.symbol) for row in opened if row.volume), 1)
            self._hold(((row.set_i, row.symbol) for row in closed if row.volume), -1)
            self._line = {}
        for row, passed in zip(closed, levels):                       # booked after the entries: a verdict reads only what closed on an earlier candle
            if passed:
                self._book(row, passed)
        for i, symbol, net, asked, real in floors:
            rule, seen = self.floors[self.part[i]], self.floored[self.part[i]]
            for got, k in zip(self._floors_of(i, symbol), asked):
                got.push(k, net, rule[1], rule[4])
            at = 0 if real else 3
            seen[at] += 1
            seen[at + (1 if net > 0 else 2)] += abs(net)
        for i, symbol, net, volumes, blocks in related:
            if volumes:
                self._relates(i, symbol).push(net, volumes)
            if blocks:
                self._learn(i, symbol, blocks, net, hour)
        moment = hour * self.sec // 3600
        for i, symbol, net, asked, brings in backs:
            for k, (got, more, bring) in enumerate(zip(self._back_of(i, symbol), asked, brings)):
                got.push(moment, net, more)
                if more and got.joint is not None:
                    got.joint.push(hour, net * more * self._share[i] / self.sets[i].stop, self.back[6])
                if more and self.back[12]:
                    got.out = max(0.0, got.out - more * bring)
                if more:
                    self.backed[k][0] += 1
                    self.backed[k][1 if net > 0 else 2] += abs(net * more)
        for order, net in axes:
            i, symbol = order.set_i, order.symbol
            for k, (got, let) in enumerate(zip(self._axis_of(i, symbol), order.axis)):
                got.push(moment, net, let, self.axis[2], self.axis[3], self.axis[4])
                for n in range(len(self.axis[2])) if let else ():
                    if let >> n & 1:
                        seen = self.axed[k * len(self.axis[2]) + n]
                        seen[0] += 1
                        seen[1 if net > 0 else 2] += abs(net)
            if order.partial and order.volume:
                self.partial[0] += 1
                self.partial[1 if net > 0 else 2] += abs(net) * order.partial * order.volume * self._share[i]
        lost_adds: Dict[Any, float] = {}
        for row in closed if self.sizes else ():
            for k, (_, _, net, much) in enumerate(row.sizes):
                paid = net
                if row.parts:
                    net = row.parts[k][1]                              # a size is judged by the whole add, whatever part of it left early
                    if self.active and row.volume:
                        key = self._whose(self.active[0], row.set_i, row.symbol), k
                        lost_adds[key] = lost_adds.get(key, 0.0) + net * row.volume / self.sets[row.set_i].stop
                    if row.parts[k][2] and row.volume:
                        self.grown[0] += 1
                        self.grown[1 if paid > 0 else 2] += abs(paid) * row.parts[k][2] * row.volume * self._share[row.set_i]
                for got in self._size_of(row.set_i, row.symbol, k) if row.volume or not self.validated else ():
                    if self.size_windows[0]:
                        got.push(moment, net, self.sizes[4], self.sizes[5])
                    else:
                        got.push(moment, net)
                seen = self.sized[k]
                seen[0] += 1
                seen[1 if net > 0 else 2] += abs(net)
                if much:
                    whole = much * row.volume * self._share[row.set_i]
                    seen[3] += row.volume
                    seen[4 if paid > 0 else 5] += abs(paid) * whole
                    seen[6] += whole
        for row in closed if self.dca else ():
            for k, (_, _, net, much) in enumerate(row.dca if row.volume else ()):      # only what passed every stage teaches
                for got in self._size_of(row.set_i, row.symbol, -1 - k):
                    got.push(moment, net)
                seen, whole = self.downed[k], much * row.volume * self._share[row.set_i]
                seen[0] += 1
                seen[1 if net > 0 else 2] += abs(net)
                if much:
                    seen[3] += row.volume
                    seen[4 if net > 0 else 5] += abs(net) * whole
                    seen[6] += whole
        for key, net in lost_adds.items():
            self._losing_adds[key] = self._losing_adds.get(key, 0) + 1 if net < 0 else 0
        for part, side, mask, net in autos:
            self._try(part, side, mask, net)
        for (part, key), net, volume in evens:
            self._evens(part).push(key, net, volume, hour, self.even[part][4] * 86400 // self.sec)
        for row in closed if related or evens or backs or axes else ():
            if row.volume and (self.back or self.axis or self.relate[self.part[row.set_i]] or self.overall[self.part[row.set_i]] or self.even[self.part[row.set_i]]):
                self.relating[0] += 1
                self.relating[1] += row.raised > 0
                whole = row.volume * self._share[row.set_i]
                self.relating[2 if row.net > 0 else 3] += abs(row.net) * whole
                self.relating[4 if row.net > 0 else 5] += abs(row.net) * whole * (1 + row.raised)
        self._at = (hour, {})                                          # the kept book holds no candle twice
        self.adds, self.sized_adds = adds, sized
        share = self._share                                            # what is opened: every figure in the volumes the trader gets
        more = [self.block[1] * row.add * share[row.set_i] for row in closed if row.add is not None for _ in range(row.volume)] + [net * much * share[row.set_i] for row in closed for _, _, net, much in (*row.sizes, *row.dca) if much for _ in range(row.volume)]
        early = [-self._part(self.sets[row.set_i]) * much * share[row.set_i] * row.volume for row in closed if row.parts for k, (_, _, _, much) in enumerate(row.sizes) if much and 0 <= row.parts[k][0] < hour]
        self.added[0] += len(more)
        self.added[1] += math.fsum(x for x in more if x > 0)
        self.added[2] -= math.fsum(x for x in more if x < 0)
        done = [(row.net - math.fsum(self._part(self.sets[row.set_i], k) for k, at in enumerate(row.half) if at < hour)) * (1 + row.raised) * share[row.set_i] for row in closed for _ in range(row.volume)] + more + taken + early      # a part belongs to the hour it left in
        if self.confirm:
            for row in closed:
                if row.volume and not self._direct[self.part[row.set_i]]:
                    self.confirms[2] += 1
                    for x in (row.net * (1 + row.raised), *(net * much for _, _, net, much in (*row.sizes, *row.dca) if much)):
                        self.confirms[3 if x > 0 else 4] += abs(x) * row.volume * share[row.set_i]
        if done:
            self.hours[0] += 1
            self.hours[1] += math.fsum(done) > 0
        self.hour = hour
        if self.agree:
            self._agree(opened, closed)
        return opened, closed

    def direct_of(self, set_i: int) -> bool:
        return self._direct[self.part[set_i]]

    def entire_of(self, set_i: int) -> bool:
        return self._entire[self.part[set_i]]

    def _part(self, s: HourSet, step: int = -1) -> float:
        """What the part of an order that leaves at this step of `half` brings, or (-1) that of a Block add, in volumes of the whole one."""
        return self.half[3] * (self.half[2] * s.stop / 100 - self.cost) if step < 0 else self.half[1] * (self.half[0][step] * s.stop / 100 - self.cost)

    def _whose(self, relation: str, set_i: int, symbol: str) -> Any:
        return PARTIES[relation](self.sets[set_i], symbol) if PARTIES[relation] else set_i

    def _confirmed(self, symbol: str, hour: int) -> List[Order]:
        """The orders this candle's close confirms, from its price and with a stop of their own. A signal goes when its time is up or its stop was hit."""
        low, high, within, more = self.confirm
        _, top, bottom, closes, _ = self.bars[symbol]
        close, out, rest = closes[-1], [], {}
        for i, got in self._waiting.pop(symbol, {}).items():
            since, price, volume, stage, own = got
            s = self.sets[i]
            ahead = s.side * (close / price - 1)
            if s.side * ((bottom if s.side > 0 else top)[-1] / price - 1) <= -s.stop / 100:
                continue
            if low * s.stop / 100 <= ahead < high * s.stop / 100:
                row = self._traded.setdefault(symbol, {})[i] = Order(i, symbol, hour, close, s.stop / 100, s.hold, (stage,), volume)
                row.levels = ()                                        # it is in no stage's Set: the signal's own order is
                self._dress(row, own)
                row.raised = (1 + row.raised) * more - 1
                self.confirms[1] += 1
                out.append(row)
            elif hour - since < within:
                rest[i] = got
        if rest:
            self._waiting[symbol] = rest
        return out

    def _dress(self, row: Order, own: bool) -> None:
        """What Relate, Block -Overall, Even volumes and Axis make of an order that opens now. `own`: not opened by an Auto lane alone, which stands beside the procedures."""
        i, symbol = row.set_i, row.symbol
        if self.majority:
            self._stands(row)
        if own and self.relate[self.part[i]]:
            mine = self._relates(i, symbol)
            ratios, k = mine.volumes(), mine.choose()
            row.ratios = ratios if row.volume else None
            row.raised = ratios[k] - 1.0 if k >= 0 else 0.0
        if own and self.overall[self.part[i]]:
            blocks, more = self._raise(i, symbol) if row.may else ((0.0,) * len(self._procedures(i, symbol)), 0.0)
            row.blocks = blocks if row.volume else ()         # an order on paper is raised for the windows after Block, and lost nothing: it teaches no procedure
            row.raised += more
        if own and row.volume and self.even[self.part[i]]:
            rule, row.even = self._evens(self.part[i]), (self.part[i], self._key(self.even[self.part[i]][0], i, symbol))
            row.raised += rule.volume(row.even[1]) - 1.0
        if self.axis and (row.volume or self.axis[6] and any(done >= n - 1 for done, n in zip(row.levels, self._lengths))):
            row.axis, row.partial = self._lanes_of(i, symbol)
            row.partial *= row.may
            row.raised += row.partial
        if (row.volume or row.judged) and self.back and not self.back[12]:
            asked, brings, more = self._more(i, symbol)
            if not row.may:
                asked, more = (0.0,) * len(asked), 0.0
            row.backs, row.brings = (asked, brings) if row.volume else ((), ())       # the same: a loss on paper is no deficit to bring back
            row.raised += more
        if self._still[self.part[i]]:
            row.raised = row.partial = 0.0
        row.raised = (1 + row.raised) * row.size - 1 if row.size != 1.0 else row.raised

    def _agree(self, opened: Sequence[Order], closed: Sequence[Closed]) -> None:
        """The positions of a small account: every one enough orders agree on is followed to its end, and one opens when a lane reads the wanted result in the ones that closed before."""
        at = lambda row: (row.symbol, self.sets[row.set_i].side, self.sets[row.set_i].stop, self.sets[row.set_i].target, row.entry_hour)
        for row in closed:
            took = self.agreed.pop(at(row), None) if row.volume else None         # its orders share entry, stop and target, so they close together
            if took is None:
                continue
            for k, (n, _, _, by) in enumerate(self.agree_lanes):
                self._after.setdefault((k, PLACES[by](at(row))), deque(maxlen=n)).append(row.net)
            if took:
                nets = [row.net] + ([row.add] * self.block[1] if row.add is not None else [])
                self.agreements[0] += 1
                self.agreements[1] += sum(x for x in nets if x > 0)
                self.agreements[2] -= sum(x for x in nets if x < 0)
        count: Dict[Tuple[str, int, float, float, int], int] = {}
        for row in opened:
            if row.volume:
                count[at(row)] = count.get(at(row), 0) + row.volume
        for key, n in count.items():
            if n >= self.agree:
                self.agreed[key] = not self.agree_lanes or any(self._reads(k, key) for k in range(len(self.agree_lanes)))

    def _reads(self, k: int, key: Tuple[str, int, float, float, int]) -> bool:
        _, bound, weak, by = self.agree_lanes[k]
        nets = self._after.get((k, PLACES[by](key)), ())
        if not nets:
            return weak
        gain, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
        return gain < bound * loss if weak else gain >= bound * loss

    def _try(self, part: int, side: int, mask: int, net: float) -> None:
        """A closed order counts for every candidate that had let it in."""
        days = self._tried.setdefault((part, side), deque())
        if not days or days[-1][0] != self._day:
            n = len(self.paths[self.auto[part][0]][0])
            days.append((self._day, [0.0] * n, [0.0] * n, [0] * n))
        _, gains, losses, orders = days[-1]
        into, size = gains if net > 0 else losses, abs(net)
        while mask:
            low = mask & -mask
            j = low.bit_length() - 1
            into[j] += size
            orders[j] += 1
            mask ^= low

    def _choose(self) -> None:
        """The Base lanes of the new day, from the days before it."""
        for (part, side), rows in self._tried.items():
            _, span, best, least = self.auto[part]
            while rows and rows[0][0] < self._day - span:
                rows.popleft()
            half, good = self._day - span // 2, []
            for j in range(len(self.paths[self.auto[part][0]][0])):
                early, late = [0.0, 0.0], [0.0, 0.0]
                orders = 0
                for day, gains, losses, count in rows:
                    into = early if day < half else late
                    into[0] += gains[j]
                    into[1] += losses[j]
                    orders += count[j]
                if orders >= 20 and early[0] >= least * early[1] and late[0] >= least * late[1]:
                    good.append((-(early[0] + late[0]) / max(early[1] + late[1], 1e-6), j))
            self._chosen[part, side] = sum(1 << j for _, j in sorted(good)[:best])

    def _judge(self, hour: int) -> None:
        """The pre-test of a new day: gains against losses of every paper order that closed within the days before it, whatever the stages said. Without an order there is nothing to refuse."""
        self._choose()
        self._off = set()
        for key, rows in self._paper.items():
            days, bound = self._bound[key]
            since = hour - days * 86400 // self.sec
            while rows and rows[0][0] < since:
                rows.popleft()
            gain, loss = math.fsum(x for _, x in rows if x > 0), -math.fsum(x for _, x in rows if x < 0)
            if gain < bound * loss:
                self._off.add(key)

    def _volume(self, levels: Tuple[int, ...]) -> Tuple[int, bool]:
        got = self._volumes.get(levels)
        if got is None:
            out = [k for k, (done, n) in enumerate(zip(levels, self._lengths)) if done >= n]
            got = self._volumes[levels] = len(out), any(k not in self._auto_paths for k in out)
        return got

    @property
    def _totals(self) -> List[List[List[List[float]]]]:
        """Per Set, path and stage: orders, gains, losses."""
        none = [0, 0.0, 0.0]
        uses = [frozenset(x) for x in self._uses]
        return [[[mine.get(x, none) if k in uses[part] else none for x in tapes] for k, tapes in enumerate(self._tape)] for mine, part in zip(self._sums, self.part)]

    @property
    def totals(self) -> List[List[List[float]]]:
        return [t[0] for t in self._totals]

    def _now(self, set_i: int, symbol: str) -> Tuple[Tuple[int, ...], int]:
        levels = self._levels(set_i, symbol)
        s = self.sets[set_i]
        if s.signal == SLOW_AT and self._losing and not self._losing_now():
            return tuple(min(done, 0) for done in levels), 0           # another hour than it trades in: only its Base learns from it
        if self.paper[set_i] or self._few and s.step <= self.together[0] and (s.group if s.group >= 10 else 0) in self._few or self._off and (s.signal, s.side, s.step > 0) in self._off:
            return self._on_paper(levels), 0                           # on paper only: every window still learns from it
        volume = self._volume(levels)[0]
        return levels, volume * self._multiple(set_i, symbol) if volume and self.rounds else volume

    def _on_paper(self, levels: Tuple[int, ...]) -> Tuple[int, ...]:
        got = self._capped.get(levels)
        if got is None:
            got = self._capped[levels] = tuple(min(done, n - 1) for done, n in zip(levels, self._lengths))
        return got

    def _floors_of(self, set_i: int, symbol: str) -> List[_Floor]:
        s, out = self.sets[set_i], []
        for name in self.floors[self.part[set_i]][0]:
            key = (s.group, name, FLOOR_KEYS[name](s, symbol))
            got = self._floors.get(key)
            if got is None:
                got = self._floors[key] = _Floor()
            out.append(got)
        return out

    def _evens(self, part: int) -> _Even:
        got = self._even.get(part)
        if got is None:
            got = self._even[part] = _Even(self.even[part])
        return got

    def _joint(self, *key: Any) -> _Joint:
        """The joint judgement of (Block or Relate, group of orders, block count, active); the last of the key is its rule."""
        got = self._joints.get(key[:-1])
        if got is None:
            got = self._joints[key[:-1]] = _Joint(*key[-1])
        return got

    def _stands(self, row: Order) -> None:
        """`majority`: how an order that opens now stands to the open ones of its group."""
        against, share, last, _ = self.majority
        s = self.sets[row.set_i]
        with_it = self._held.get((s.group, s.side), 0) > self._held.get((s.group, -s.side), 0)
        line = self._line.get(s.group)
        if line is None:
            rows = sorted(self._found.get(s.group, ()))
            line = self._line[s.group] = max(1, rows[int(share * (len(rows) - 1))]) if rows and share else 1 if share else 0
        if self._direct[self.part[row.set_i]]:
            return
        row.goes, row.size = with_it, 1.0 if with_it else against
        row.may = with_it and self._held.get((s.group, s.side, row.symbol), 0) >= line

    def _hold(self, rows: Iterable[Tuple[int, str]], more: int) -> None:
        for set_i, symbol in rows:
            s = self.sets[set_i]
            for key in ((s.group, s.side), (s.group, s.side, symbol)):
                n = self._held.get(key, 0) + more
                if n > 0:
                    self._held[key] = n
                else:
                    self._held.pop(key, None)

    def _procedures(self, set_i: int, symbol: str) -> List[_Overall]:
        part, s, out = self.part[set_i], self.sets[set_i], []
        relations, counts, _, _, levels, last, _, _, windows, every, _, _, grow, _, _, actives, _, joint = self.overall[part]
        whose = -1 if self._shared[part] else part
        for name in relations:
            key = (whose, name, RELATIONS[name](s, symbol))
            got = self._blocks.get(key)
            if got is None:
                got = self._blocks[key] = tuple([_Windowed(n, levels, last, windows, every, skip) if windows and not joint else _Overall(n, levels, last, skip) for n in counts for skip in actives])
                if joint:
                    for lane in got:
                        lane.joint = self._joint("block", s.group, lane.round.n, lane.skip, joint)
                if grow < 0:
                    usual: deque = deque(maxlen=last)                  # what the orders of a group brought with one volume is the same for all its lanes
                    for lane in got:
                        lane.usual = usual
            out += got
        return out

    def _learn(self, i: int, symbol: str, blocks: Sequence[float], net: float, hour: int) -> None:
        """Block -Overall: every procedure a closed order belongs to, with the volume it had asked for at the entry."""
        usual = None
        rule = self.overall[self.part[i]]
        for level, got in zip(blocks, self._procedures(i, symbol)):
            if level:
                got.note(net * level, rule[6])
                if got.joint is not None:
                    got.joint.push(hour, net * level * self._share[i] / self.sets[i].stop, rule[6])
            weighed = net * (1 + (level if rule[12] else level * rule[3])) if rule[11] else net
            if rule[12] < 0:
                if got.usual is not usual:                         # one list for all lanes of a group: the order enters it once
                    usual = got.usual
                    usual.append(net)
                got.step(net, weighed)
            else:
                got.round.push(weighed)

    def _raise(self, set_i: int, symbol: str) -> Tuple[Tuple[int, ...], float]:
        """The level of every procedure now, and the volume the ones that may and earned it add."""
        rule = self.overall[self.part[set_i]]
        relations, counts, raising, ratio, _, _, least, auto, _, _, weigh, _, grow, full, _, actives, _, _ = rule
        mine, lanes, stop = self._procedures(set_i, symbol), len(counts) * len(actives), self.sets[set_i].stop
        levels = tuple([lane_volume(rule, got, stop) if grow else got.level for got in mine])
        if not any(levels):
            return levels, 0.0
        at = {name: k * lanes for k, name in enumerate(relations)}
        total, n = 0.0, 0
        for name in raising:
            for k in range(at[name], at[name] + lanes):
                if levels[k] and (not auto or mine[k].works(least)):
                    total += levels[k] * (mine[k].edge() if weigh else 1)
                    n += 1
        return levels, (1 if grow else ratio) * total / ((n if full else lanes) or 1)

    def _size_of(self, set_i: int, symbol: str, size: int) -> List[_Moments]:
        s, out, rule = self.sets[set_i], [], self.sizes if size >= 0 else self.dca      # under 0: the DCA sizes
        for name in rule[2]:
            key = (name, PARTIES[name](s, symbol) if PARTIES[name] else set_i, size)
            got = self._sizes.get(key)
            if got is None:
                got = self._sizes[key] = _Chosen(rule[3], *self.size_windows) if size >= 0 and self.size_windows[0] else _Moments(rule[3])
            out.append(got)
        return out

    def _sized(self, set_i: int, symbol: str, size: int) -> float:
        """The volume a Block add of this size is made with now, 0 = on paper only."""
        _, volumes, names, _, least, weak, votes = self.sizes if size >= 0 else self.dca
        working = [got for got in self._size_of(set_i, symbol, size) if got.works(least, weak)]
        good = len(working)
        worth = math.fsum(got.edge() for got in working) / good if self.size_weigh and good and size >= 0 else 1.0
        return volumes[size if size >= 0 else -1 - size] * worth * (float(good >= votes) if votes else good / len(names))

    def _back_of(self, set_i: int, symbol: str) -> List[_Back]:
        s, out = self.sets[set_i], []
        for name in self.back[4]:
            group = PARTIES[name](s, symbol) if PARTIES[name] else set_i
            for active in self.back[0]:
                got = self._backs.get((name, active, group))
                if got is None:
                    got = self._backs[name, active, group] = _Back(self.back[5])
                    if self.back[16]:
                        got.joint = self._joint("relate", s.group, active, 0, self.back[16])
                out.append(got)
        return out

    def _axis_of(self, set_i: int, symbol: str) -> List[_Axis]:
        s, out = self.sets[set_i], []
        for name in self.axis[0]:
            key = (name, PARTIES[name](s, symbol) if PARTIES[name] else set_i)
            got = self._axes.get(key)
            if got is None:
                got = self._axes[key] = _Axis(len(self.axis[2]), self.axis[7])
            out.append(got)
        return out

    def _lanes_of(self, set_i: int, symbol: str) -> Tuple[Tuple[int, ...], float]:
        """The open Axis lanes of every relation now (bits), and the volume the ones that may and work add, each its partial."""
        names, raising, _, _, _, ratio, _, _, least, proof = self.axis
        mine = self._axis_of(set_i, symbol)
        return tuple(got.open for got in mine), ratio * sum(got.working(least, proof).bit_count() for name, got in zip(names, mine) if got.open and name in raising)

    def _reach(self, set_i: int) -> float:
        """What one volume of this Set brings back with one win: its target, of a trailing order one stop distance."""
        return (self.sets[set_i].step * 0.1 or self.sets[set_i].stop) / 100

    def _share_back(self, opened: Sequence[Order]) -> None:
        """`once`: the orders of one candle ask for the open loss of a procedure together, each for its part of what no running order asks for yet. A paper order reads what it would get and takes nothing."""
        due = [(row, self._back_of(row.set_i, row.symbol)) for row in opened if row.volume or row.judged]
        among: Dict[int, int] = {}
        for row, mine in due:
            for got in mine if row.volume else ():
                among[id(got)] = among.get(id(got), 0) + 1
        plans = [self._more(row.set_i, row.symbol, [among.get(id(got), 1) for got in mine]) for row, mine in due]
        for (row, mine), (asked, brings, more) in zip(due, plans):
            row.raised += 0.0 if self._still[self.part[row.set_i]] or not row.may else more * row.size
            if row.volume:
                row.backs, row.brings = asked, brings
                for got, x, bring in zip(mine, asked, brings):
                    got.out += x * bring

    def _more(self, set_i: int, symbol: str, among: Sequence[int] = ()) -> Tuple[Tuple[float, ...], Tuple[float, ...], float]:
        """What every procedure asks for on top of an order now, what one volume brings back of it, and how much of it is opened: only what the ones that work ask for. `among`: the orders each procedure's loss is shared by."""
        actives, ratio, steps, most, names, _, least, weak, votes, raises, runs, by_stop, _, usual, risk, full, joint = self.back
        s = self.sets[set_i]
        reach, mine = self._reach(set_i), self._back_of(set_i, symbol)
        if by_stop:
            most = min(most, max(1.0, most * min(1.0, reach * 100 / s.stop)))
        if risk:
            most = min(most, max(0.0, risk / s.stop - 1.0))
        brings = tuple(got.brings(reach) for got in mine) if usual else (reach,) * len(mine)
        asked = tuple(got.wants(active, ratio, steps, most, bring, n) for got, active, bring, n in zip(mine, actives * len(names), brings, among or [1] * len(mine)))
        if not raises:
            return asked, brings, 0.0
        good = [x if x and (got.joint.works(least) != weak if joint else got.seen.works(least, weak)) else 0.0 for got, x in zip(mine, asked)]
        width = len(actives)
        if runs:                                                       # an active whose band the group is not in has no say
            fit = [low <= got.longest() <= high for got, (low, high) in zip(mine, runs * len(names))]
            each = [math.fsum(x for x, y in zip(good[k:k + width], fit[k:k + width]) if y) / max(1, sum(x and y > 0 for x, y in zip(fit[k:k + width], good[k:k + width])) if full else sum(fit[k:k + width])) for k in range(0, len(good), width)]
        else:
            each = [math.fsum(good[k:k + width]) / (max(1, sum(x > 0 for x in good[k:k + width])) if full else width) for k in range(0, len(good), width)]
        count = sum(x > 0 for x in each)
        return asked, brings, math.fsum(each) / (count if votes else len(each)) if count >= max(1, votes) else 0.0

    def _relates(self, set_i: int, symbol: str) -> _Relate:
        rule = self.relate[self.part[set_i]]
        key = (set_i, symbol) if rule[0] == "set+symbol" else set_i
        got = self._related.get(key)
        if got is None:
            got = self._related[key] = _Relate(rule)
        return got

    def executable(self, opened: Iterable[Order]) -> List[Order]:
        """The orders live mirrors: opened while every stage of at least one path passed, with one volume for each of them."""
        return [row for row in opened if row.volume]

    def seed(self, symbol: str, rows: Sequence[Sequence[float]]) -> None:
        """The candles before the next step, [hour, open, high, low, close, volume], of a symbol that joins late or missed hours. Its open orders stay."""
        rows = rows[-self.keep:]
        self.bars[symbol] = tuple([float(r[k]) for r in rows] for k in (1, 2, 3, 4)) + ([float(r[4]) * float(r[5]) for r in rows],)
        self.count[symbol] = len(rows)
        self._turn.pop(symbol, None)
        self.last[symbol] = int(rows[-1][0]) if rows else -1

    def share(self, target: float) -> float:
        """What one volume of an order with this target (percent, the cost in it; 0 = a trailing order) is worth in volumes."""
        step = target * 10 - self.cost * 1000
        return (10.0 / step) ** self.tilt if self.tilt and target > 0 and step > 0 else 1.0

    def share_of(self, set_i: int) -> float:
        """`share` of a Set, with the `size` of its group."""
        return self._share[set_i]

    def move_of(self, set_i: int) -> Tuple[float, ...]:
        return self._moves[set_i]

    def holds(self, symbol: str) -> bool:
        return bool(self._open.get(symbol) or self._traded.get(symbol))

    def forget(self, symbol: str) -> None:
        """A symbol left the universe: its open paper orders end without a result and its candles go."""
        for row in [*(self._open.get(symbol) or {}).values(), *(self._traded.get(symbol) or {}).values()] if self.back and self.back[12] else ():
            for got, more, bring in zip(self._back_of(row.set_i, symbol) if row.backs else (), row.backs, row.brings):
                got.out = max(0.0, got.out - more * bring)      # nobody brings that part back any more
        if self.majority:
            self._hold(((row.set_i, symbol) for book in (self._open, self._traded) for row in (book.get(symbol) or {}).values() if row.volume), -1)
        for table in (self.bars, self.count, self.last, self._open, self._turn, self._waiting, self._traded):
            table.pop(symbol, None)

    # ---- figures ----------------------------------------------------------------------------------------------------------------
    def report(self) -> Dict[str, Any]:
        """Per stage: the Sets that hold orders, those passing now, the orders and the PF they delivered (all orders of the stage's Sets, gains over losses)."""
        totals = self._totals
        def spread(lengths: Iterable[int]) -> Dict[str, int]:
            """How many procedures judge by which length now."""
            out: Dict[int, int] = {}
            for n in lengths:
                out[n] = out.get(n, 0) + 1
            return {str(n): out[n] for n in sorted(out)}
        def figures(rows: Iterable[Sequence[float]]) -> Dict[str, Any]:
            rows = [r for r in rows if r[0]]
            gain, loss = math.fsum(r[1] for r in rows), math.fsum(r[2] for r in rows)
            return {"sets": len(rows), "orders": int(sum(r[0] for r in rows)), "pf": round(gain / loss, 3) if loss > 0 else (99.0 if gain > 0 else 0.0)}
        def stages(k: int) -> List[Dict[str, Any]]:
            path, rows = self.paths[k], []
            now = [self.passed(i, k) for i in range(len(self.sets))] if all(x == "set" for level in self._scoped[k] for x in level) else None
            for level in range(len(path) + 1):
                row = {"stage": STAGE_NAMES[level] if level < len(path) else STAGE_NAMES[max(3, level)], **figures(t[k][level] for t in totals)}
                if level < len(path):
                    row["passing"] = sum(mine.bit_count() for (part, _), mine in list(self._chosen.items()) if k in self._uses[part]) if not level and k in self._auto_paths else sum(1 for p in now if p > level) if now is not None else sum(1 for key, lane in list(self._groups.items()) if key[:2] == (self._same[k][level], level) and lane.open and k in self._uses[self.part[key[3]] if type(key[3]) is int else key[3][0]])
                    row["lanes"] = [f"auto: {len(self.paths[k][0])} windows followed, the best of the last days are the lanes"] if not level and k in self._auto_paths else ["0/0/0: every order goes on" if not n else f"last {n} PF {'<' if below else '>='} {bound:g}" + (f", pause {more[0]}, next {more[1]}" if more and tuple(more[:2]) != (0, 1) else "") + (f", per {more[2]}" if len(more) > 2 else "") + (", after Block and Relate" if len(more) > 3 else "") for n, bound, below, *more in path[level]]
                rows.append(row)
            return rows
        out = {"sets": len(self.sets), "symbols": len(self.bars), "hour": self.hour, "tf": self.tf if self.tf > 0 else label(self.tf), "stages": stages(0)}
        if len(self.paths) > 1:
            out["paths"] = [stages(k) for k in range(1, len(self.paths))]
            out["exec"] = figures(t[k][-1] for t in totals for k in range(len(self.paths)))
        if self.rounds:
            out["rounds"] = [{"by": by, "n": n, "levels": top, "from": stage, "raised": sum(1 for (rule, _), got in list(self._rounds.items()) if rule == (by, n, top, stage) and got.level)}
                             for by, n, top, stage in self.rounds]
        if len(set(self.group)) > 1:
            out["groups"] = {}
            for g, name in enumerate(GROUPS):
                spans = [(n, self._parts[n][1]) for n in sorted({p for p, x in zip(self.part, self.group) if x == g})]
                of = lambda parts: [(t, self._uses[p]) for t, p in zip(totals, self.part) if p in parts]
                def table(mine: List[Any]) -> Dict[str, Any]:
                    return {"paths": max(len(uses) for _, uses in mine), "sets": len(mine), "base": figures(t[uses[0]][0] for t, uses in mine),
                            "main": figures(t[k][1] for t, uses in mine for k in uses), "exec": figures(t[k][-1] for t, uses in mine for k in uses)}
                if spans:
                    out["groups"][name] = table(of({n for n, _ in spans}))
                    if any(span for _, span in spans):
                        out["groups"][name]["ranges"] = {span or "other": table(of({n})) for n, span in spans}
        packs: Dict[str, List[List[float]]] = {}
        for s, t in zip(self.sets, totals):
            packs.setdefault(f"{s.pack}:{'L' if s.side > 0 else 'S'}", []).extend(p[-1] for p in t)
        out["packs"] = {k: figures(v) for k, v in packs.items()}
        out["hours"], out["hoursPositive"] = self.hours
        if self.agree:
            out["agree"] = self.agree
            out["agreement"] = {**figures([self.agreements]), "lanes": [f"last {n} {'under' if weak else 'at least'} {bound:g} {by}" for n, bound, weak, by in self.agree_lanes]}
        if self._auto_paths:
            words = lambda n, bound, below, *more: (f"last {n} {'<' if below else '>='} {bound:g}" + "".join(f" {x}" if isinstance(x, str) else f" pause {x}" if at == 0 and x else f" next {x}" if at == 1 and x > 1 else ""
                                                                                                          for at, x in enumerate(more)))
            out["auto"] = {f"{' '.join(filter(None, self._parts[part]))}:{'L' if side > 0 else 'S'}": [words(*self.paths[self.auto[part][0]][0][j]) for j in range(mine.bit_length()) if mine >> j & 1]
                           for (part, side), mine in sorted(self._chosen.items())}
        if any(self.overall):
            rows = [((whose, name, got.round.n, got.skip), got) for (whose, name, _), mine in list(self._blocks.items()) for got in mine]
            out["overall"] = [{"relation": name, "count": n, **({"active": skip} if skip else {}), "groups": len(mine), "raised": sum(1 for x in mine if x.level), "steps": {str(k): sum(1 for x in mine if x.level == k) for k in sorted({x.level for x in mine}) if k}, "working": sum(1 for x in mine if x._works(1.0)), "orders": sum(len(x.seen) for x in mine),
                               "pf": figures([[1, sum(y for y in x.seen if y > 0), -sum(y for y in x.seen if y < 0)] for x in mine])["pf"], "raises": any(rule and name in rule[2] for rule in self.overall),
                               **({"windows": spread(x.last for x in mine)} if all(isinstance(x, _Windowed) for x in mine) else {})}
                              for name, n, skip in dict.fromkeys(key[1:4] for key, _ in rows) for mine in ([x for key, x in rows if key[1:4] == (name, n, skip)],)]
        if self.back or self.axis or any(self.relate) or any(self.overall) or any(self.even):
            n, raised, gain, loss, more, less = self.relating
            pf = lambda a, b: round(a / b, 3) if b > 0 else (99.0 if a > 0 else 0.0)
            now = [(got.volumes(), got.choose()) for got in list(self._related.values())]
            out["relate"] = {"orders": n, "raised": raised, "pfPlain": pf(gain, loss), "pf": pf(more, less), "netPlain": round(100 * (gain - loss), 2), "net": round(100 * (more - less), 2),
                             "sets": len(now), "raisingNow": sum(1 for v, k in now if k >= 0 and v[k] > 1),
                             "even": {" ".join(filter(None, self._parts[part])): {"configs": len(x.seen), "raised": sum(1 for key in list(x.seen) if x.volume(key) > 1)} for part, x in list(self._even.items())},
                             "rules": {" ".join(filter(None, key)): dict(zip(("by", "ratios", "active", "steps", "last", "auto"), rule)) for key, rule in zip(self._parts, self.relate) if rule}}
            if self.back:
                keys = [(name, active) for name in self.back[4] for active in self.back[0]]
                out["relate"]["raises"] = self.back[9]
                out["relate"]["back"] = [{"relation": name, "active": active, "groups": sum(k[:2] == (name, active) for k in list(self._backs)), "raised": n, "pf": pf(gain, loss),
                                          "works": sum(got.seen.works(self.back[6], self.back[7]) for k, got in list(self._backs.items()) if k[:2] == (name, active))} for (name, active), (n, gain, loss) in zip(keys, self.backed)]
        if self.axis:
            pf = lambda a, b: round(a / b, 3) if b > 0 else (99.0 if a > 0 else 0.0)
            rows, width = list(self._axes.items()), len(self.axis[2])
            out["axis"] = {"orders": self.partial[0], "pf": pf(*self.partial[1:]), "net": round(100 * (self.partial[1] - self.partial[2]), 2),
                           "ratio": self.axis[5], "next": self.axis[3], "pause": self.axis[4], "from": "real" if self.axis[6] else "exec",
                           "lanes": [{"relation": name, "last": n, "raises": name in self.axis[1], "groups": len(mine), "open": sum(x.open >> k & 1 for x in mine), "held": sum(1 for x in mine if x.open >> k & 1 and not x.working(*self.axis[8:]) >> k & 1),
                                      "orders": self.axed[r * width + k][0], "pf": pf(*self.axed[r * width + k][1:])} for r, name in enumerate(self.axis[0]) for mine in ([x for key, x in rows if key[0] == name],) for k, n in enumerate(self.axis[2])]}
        if self.sizes:
            whole = [[made, gain, loss] for _, _, _, made, gain, loss, _ in self.sized]
            pf = lambda a, b: round(a / b, 3) if b > 0 else (99.0 if a > 0 else 0.0)
            out["block"] = {"adds": self.added[0], "pf": pf(self.added[1], self.added[2]), "with": pf(self.relating[4] + self.added[1], self.relating[5] + self.added[2]) if self.relating[0] else figures([p[-1] for t in totals for p in t] + [[0.5, self.added[1], self.added[2]]])["pf"],      # both with the volumes they were opened with
                            "sizes": [{"at": x, "ratio": round(v, 3), "followed": n, "pfPaper": pf(a, b), "adds": m[0], "volume": round(row[6], 2), "pf": pf(m[1], m[2]),
                                       **({"windows": spread(got.last for key, got in list(self._sizes.items()) if key[2] == k)} if self.size_windows[0] else {}),
                                       "works": {name: [sum(got.works(self.sizes[4], self.sizes[5]) for key, got in rows), len(rows)] for name in self.sizes[2] for rows in ([(key, got) for key, got in list(self._sizes.items()) if key[0] == name and key[2] == k],)}}
                                      for k, (x, v, row, m) in enumerate(zip(self.sizes[0], self.sizes[1], self.sized, whole)) for n, a, b in (row[:3],)]}
        if self.confirm:
            n, opened, shut, gain, loss = self.confirms
            out["confirm"] = {"signals": n, "opened": opened, "closed": shut, "pf": round(gain / loss, 3) if loss else 99.0 if gain else 0.0}
        if self.dca:
            pf = lambda a, b: round(a / b, 3) if b > 0 else (99.0 if a > 0 else 0.0)
            out["dca"] = {"sizes": [{"at": x, "ratio": round(v, 3), "followed": row[0], "pfPaper": pf(row[1], row[2]), "adds": row[3], "volume": round(row[6], 2), "pf": pf(row[4], row[5]),
                                     "works": {name: [sum(got.works(self.dca[4], self.dca[5]) for got in rows), len(rows)] for name in self.dca[2] for rows in ([got for key, got in list(self._sizes.items()) if key[0] == name and key[2] == -1 - k],)}}
                                    for k, (x, v, row) in enumerate(zip(self.dca[0], self.dca[1], self.downed))]}
        if self.active:
            out["block"]["active"] = {"by": self.active[0], "from": self.active[1], "adds": self.grown[0], "pf": round(self.grown[1] / self.grown[2], 3) if self.grown[2] else 99.0 if self.grown[1] else 0.0}
        if self.block[1]:
            n, gain, loss = self.added
            out["block"] = {"at": self.block[0], "volume": self.block[1], **figures([self.added]), "with": figures([p[-1] for t in totals for p in t] + [[0.5, gain, loss]])["pf"]}
            out["block"]["adds"] = out["block"].pop("orders")
            out["block"].pop("sets")
        if self._bound:
            names = {(s.signal, s.side, s.step > 0): f"{s.pack}:{'L' if s.side > 0 else 'S'}" + (":steps" if s.step else "") for s in self.sets}
            out["pretest"] = {"days": self.pretest[0], "atLeast": self.pretest[1], "configs": len(self._bound), "off": sorted(names[k] for k in self._off)}
            differ = {" ".join(filter(None, key)): {"days": x[0], "atLeast": x[1]} for n, (key, x) in enumerate(zip(self._parts, self._pretests)) if x != self.pretest and n in self.part}
            if differ:
                out["pretest"]["own"] = differ
        if any(self.floors):
            pf = lambda a, b: round(a / b, 3) if b > 0 else (99.0 if a > 0 else 0.0)
            out["autoPf"] = []
            for k in sorted({k for k in self.part if self.floors[k]}):
                rule, seen = self.floors[k], self.floored[k]
                at = {(s.group, name, FLOOR_KEYS[name](s, "")) for s, p in zip(self.sets, self.part) if p == k for name in rule[0] if not name.startswith("symbol")}
                spans = {}
                for name in rule[0]:
                    mine = [got.opens for key, got in list(self._floors.items()) if key[:2] == (GROUPS.index(self._parts[k][0]), name) and (name.startswith("symbol") or key in at) and got.opens is not False]
                    good = [x for x in mine if x]
                    spans[name] = {"groups": len(mine), "default": len(mine) - len(good), "least": [sum(x.index(True) == j for x in good) for j in range(len(FLOORS))], "capped": sum(not x[-1] for x in good)}
                out["autoPf"].append({"group": " ".join(filter(None, self._parts[k])), "last": rule[1], "need": rule[2], "by": list(rule[0]), "ask": "range" if rule[3] else "least", "default": rule[7], "samples": rule[5], "orders": seen[0], "pf": pf(*seen[1:3]),
                                      "paper": seen[3], "pfPaper": pf(*seen[4:6]), "floors": list(FLOORS), "chosen": spans})
        if any(self.paper):
            out["paperOnly"] = sum(self.paper)
        out["open"] = sum(len(b) for b in self._open.values())
        return out


PACKS: Tuple[Tuple[float, ...], ...] = ((1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 15, 18, 20, 25, 30, 35), (2, 3, 5, 8, 12, 18, 25), (3, 5, 10, 15, 25), (3, 6, 10, 20), (3, 8, 18), (4, 12), (8,), ())      # up to which TP step each part of a coin goes, finest first


def packed(rows: Sequence[Tuple[Any, float, float, float]], most: int, cost: float) -> List[Tuple[int, float, Tuple[int, ...]]]:
    """The positions one candle asks for, as at most `most` (owner 2026-12-31: "Bundle positions first"). `rows`: whose they are (coin, direction, entry or Block add), TP step, stop in percent, volume. As (its row, volume,
    the rows it stands for). A fall of the whole market asks for thousands of positions within twenty seconds, a venue takes about seventy; what came too late was lost. The parts of one coin next to each other
    in their TP step go together, in as many parts as still fit: the one with the largest target and the widest stop stands for them, with the volume that loses at its stop what all of them would have lost at theirs. It is one of the
    configured pairs, so no stop is wider than its cap. A trailing position (step 0) stays as it is. No more than one position a coin can be left: then the coins decide."""
    alone = [(k, row[3], (k,)) for k, row in enumerate(rows)]
    if not most or len(rows) <= most:
        return alone
    for cuts in PACKS:
        parts: Dict[Any, List[int]] = {}
        for k, (whose, step, _, _) in enumerate(rows):
            parts.setdefault((whose, sum(step > c for c in cuts)) if step else (whose, -1 - k), []).append(k)
        if len(parts) <= most:
            break
    out = []
    for ks in parts.values():
        lead = max(ks, key=lambda k: (rows[k][1], rows[k][2], -k))
        lost = math.fsum(rows[k][3] * (rows[k][2] + cost * 100) for k in ks)
        out.append((lead, lost / (rows[lead][2] + cost * 100) if len(ks) > 1 else rows[lead][3], tuple(ks)))
    return out


def hourly(rows: Sequence[Sequence[float]], tf: int = 60) -> List[List[float]]:
    """Venue rows [ms, open, high, low, close, volume] as [hour, open, high, low, close, volume], sorted, one per hour; a missing hour is flat at the close before it."""
    by = {int(r[0]) // (1000 * seconds(tf)): r for r in rows if len(r) >= 6 and float(r[4]) > 0}
    out: List[List[float]] = []
    for hour in range(min(by), max(by) + 1) if by else ():
        r = by.get(hour)
        if r is not None:
            out.append([hour, *(float(x) for x in r[1:6])])
        else:
            c = out[-1][4]
            out.append([hour, c, c, c, c, 0.0])
    return out


def moved(level: float, best: float, target: float, move: Tuple[float, ...]) -> float:
    """Where the stop of a flash order stands (fractions of its entry) once its highest price was `best`: `HourBook.move`."""
    if len(move) == 1:
        return max(level, best - move[0] / 100) if best >= target else level
    return max(level, move[1] / 100) if best >= move[0] / 100 else level


def stop_price(entry: float, side: int, stop_pct: float, bars: Tuple[List[float], ...], candles: int, trail: Tuple[float, float, float] = (0.0, 0.0, 1.0)) -> float:
    """Where the rule's stop stands after the newest `candles` completed hours since the entry (the live position's own entry price)."""
    best = 0.0
    if candles > 0 and entry > 0:
        best = max(0.0, max(bars[1][-candles:]) / entry - 1 if side > 0 else 1 - min(bars[2][-candles:]) / entry)
    return entry * (1 + side * trail_level(best, stop_pct / 100, trail))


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
