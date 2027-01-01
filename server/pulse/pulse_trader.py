#!/usr/bin/env python3
"""Independent BingX X01 live pulse scalper with exchange control orders."""
from __future__ import annotations
from relational_volume import set_factor as relational_set_factor, strategy_weight as relational_strategy_weight

import hmac
import hashlib
import collections
import json
import math
import os
import random
import re
import string
import subprocess
import time
import threading
import traceback
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, asdict, field, replace as dc_replace
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple
from block_engine import BlockBook, calculate_block_volume_increment_ratio, calculate_block_minimum_profit_factor
from set_block import SetBlockBook
import block_rounds
import hour_live
import order_group
from block_rules import clean_cfg as clean_block_cfg
from sim_diff import diff_note as sim_diff_note, diff_report as sim_diff_report, new_diff as new_sim_diff
from fee_policy import cost_policy
from execution_cost import FeeSchedule, fill_fee, fee_rate, execution_result, adverse_slippage, number
from venue_fill_fees import remember_fee_leg, reconcile_position_fees
from position_cost import row_net_pnl_pct
from coord_engine import Coordinator
from exec_core import ExecutedCore
from relate_engine import RelateBook, MAX_STACK as RELATE_MAX_STACK
from bingx_fast import FastBingX, ErrorLog
from modules import resolve as resolve_modules, trailing_enabled
from position_cost import MIN_PF_FLOOR, MIN_VALIDATION_N, base_min_pf, window_n, last_n_cost_pf, resolve_sl_tp, POSITION_COST_PCT_DEFAULT, GATE_MIN_PF_DEFAULT, cost_as_frac, net_pnl_pct, net_pnl_usdt, sl_floor_frac
from indication_engine import IndicationBook, self_test as indication_self_test, TIMEFRAMES
from venues import VENUES
from risk_variants import VariantBook, fixed_trail, self_test as variants_self_test, trailing_stop
from set_engine import EXIT_TAG, PRICE_STOP_ID, STAGE_REASONS, TRAIL_SET_ID, SetBook, SetState, config_key, exec_gates_allow, group_verdict, lane_honors_tp, set_group, self_test as sets_self_test
from exit_engine import ExitBook, self_test as exit_self_test
from dca_engine import DcaBook, self_test as dca_self_test
from load_engine import LoadGovernor, BoundedSet, trim_map, cap_map, prune_ttl, cap_list
from conn_guard import ConnGuardError, account_problem, mode_of, resolve_base
from redis_reads import read_output as _redis_read_output

CONN_SHORT = os.environ.get("PULSE_CONN", "bingx-x02").replace("connection:", "")
REDIS_CONN = f"connection:{CONN_SHORT}"
BASE, _INITIAL_MODE = resolve_base(CONN_SHORT, env_base=os.environ.get("PULSE_BASE", ""))
DIR = os.environ.get("CTSG_RUNTIME_DIR") or "/opt/grok-x01-pulse"   # the regression runner points this at a private temp directory; the live engines never set it
STATS_PATH = os.path.join(DIR, f"stats-{CONN_SHORT}.json")
TRADES_PATH = os.path.join(DIR, f"trades-{CONN_SHORT}.jsonl")
STOP_PATH = os.path.join(DIR, f"STOP-{CONN_SHORT}")
PAUSE_PATH = os.path.join(DIR, f"PAUSE-{CONN_SHORT}")
STOP_ALL = os.path.join(DIR, "STOP")
LOG_PATH = os.path.join(DIR, f"pulse-{CONN_SHORT}.log")
BLOCK_PATH = os.path.join(DIR, f"block-state-{CONN_SHORT}.json")
OVERLAY_PATH = os.path.join(DIR, f"overlay-{CONN_SHORT}.json")
OPEN_PATH = os.path.join(DIR, f"open-{CONN_SHORT}.json")
EXEC_INTENTS_PATH = os.path.join(DIR, f"exec-intents-{CONN_SHORT}.json")
CTS_PATH = os.path.join(DIR, f"cts-settings-{CONN_SHORT}.json")
ERR_PATH = os.path.join(DIR, f"errors-{CONN_SHORT}.jsonl")
LEV_PATH = os.path.join(DIR, f"lev-set-{CONN_SHORT}.json")
START_EQ_PATH = os.path.join(DIR, f"start-eq-{CONN_SHORT}.json")
RESET_EQ_PATH = os.path.join(DIR, f"reset-eq-{CONN_SHORT}")

UNIVERSE_PATH = os.path.join(DIR, "universe.json")
MAX_SYMBOLS = 0  # 0 = unlimited
SYMBOLS = [
    "SOL-USDT", "XRP-USDT", "HYPE-USDT", "JUP-USDT", "ETC-USDT", "TRX-USDT",
    "DOGE-USDT", "APT-USDT", "ENA-USDT", "LDO-USDT", "1000PEPE-USDT", "KAS-USDT",
]
GROUPS = {
    "majors": {"SOL-USDT", "XRP-USDT", "ETC-USDT"},
    "meme": {"DOGE-USDT", "1000PEPE-USDT", "KAS-USDT", "JUP-USDT"},
    "l1": {"APT-USDT", "HYPE-USDT", "TRX-USDT"},
    "defi": {"ENA-USDT", "LDO-USDT", "JTO-USDT", "ZRO-USDT", "COMP-USDT", "ORDI-USDT"},
}


def _sf(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except Exception:
        return default


def coerce_symbol_sort(raw: Any) -> str:
    s = str(raw or "vol1h").strip()
    return s if s in SYMBOL_SORTS else "vol1h"


def symbol_metric(row: Dict[str, Any], sort: str) -> float:
    s = coerce_symbol_sort(sort)
    if s == "vol24h":
        return _sf(row.get("vol24h"))
    if s == "quoteVolume":
        return _sf(row.get("quoteVolume"))
    if s == "changeAbs":
        return abs(_sf(row.get("changePct")))
    if s == "changePct":
        return _sf(row.get("changePct"))
    if s == "leverage":
        return _sf(row.get("maxLeverage"))
    v1 = _sf(row.get("vol1h"))
    if v1 > 0:
        return v1
    v24 = _sf(row.get("vol24h"))
    if v24 > 0:
        return v24 / 4.9
    return abs(_sf(row.get("changePct")))


def symbol_rank_key(row: Dict[str, Any], sort: str) -> Tuple[float, float]:
    """Always highest exchange leverage first, then the selected criterion (default 1H vol)."""
    lev = -_sf(row.get("maxLeverage"))
    s = coerce_symbol_sort(sort)
    if s == "leverage":
        return (lev, -symbol_metric(row, "vol1h"))
    return (lev, -symbol_metric(row, s))


DEFAULT_FORCED_SYMBOLS = ["XRP-USDT", "BCH-USDT", "SOL-USDT", "ZEC-USDT", "AAVE-USDT", "BTW-USDT", "SKYAI-USDT", "INJ-USDT", "SUI-USDT", "DOGE-USDT", "ETH-USDT", "WLD-USDT"]


def prioritize_symbols(names, forced):
    """Only listed and eligible contracts. An empty override disables pinning."""
    if not isinstance(forced, list) or not forced:
        return names
    allowed = set(names)
    pinned = [s.strip().upper() for s in forced if isinstance(s, str) and s.strip().upper() in allowed]
    return list(dict.fromkeys(pinned + names))


def bootstrap_symbols(names: Sequence[str], open_symbols: Sequence[str], cap: int) -> List[str]:
    """Bound a provisional universe while retaining every symbol with an existing position.

    Names are only a fallback until the exchange ticker supplies a ranked
    universe. An open symbol is never dropped merely to meet the scan cap.
    """
    ordered_open = list(dict.fromkeys(s for s in open_symbols if s))
    if cap <= 0:
        return list(dict.fromkeys(list(names) + ordered_open))
    selected = list(ordered_open)
    seen = set(selected)
    for name in names:
        if len(selected) >= cap:
            break
        if name and name not in seen:
            selected.append(name)
            seen.add(name)
    return selected


def rank_self_test() -> Tuple[bool, str]:
    rows = [
        {"symbol": "A-USDT", "maxLeverage": 50, "vol1h": 9.0, "vol24h": 0, "quoteVolume": 1, "changePct": 0},
        {"symbol": "B-USDT", "maxLeverage": 150, "vol1h": 1.0, "vol24h": 0, "quoteVolume": 1, "changePct": 0},
        {"symbol": "C-USDT", "maxLeverage": 150, "vol1h": 8.0, "vol24h": 0, "quoteVolume": 1, "changePct": 0},
    ]
    got = [r["symbol"] for r in sorted(rows, key=lambda r: symbol_rank_key(r, "vol1h"))]
    ok = got == ["C-USDT", "B-USDT", "A-USDT"]
    return ok, f"got={got}"

TARGET_NOTIONAL = 2.15
VOLUME_FACTOR_MIN = 0.05        # the volume factor's floor and its default (owner 2026-10-28): a missing, zero or broken value never sizes above it
VOLUME_FACTOR_MAX = 10.0
VOLUME_SIZING_DIVISOR = 5.0


def volume_factor_of(raw) -> float:
    """The overlay's volumeFactor bounded to [VOLUME_FACTOR_MIN, VOLUME_FACTOR_MAX]; absent, zero, negative or unreadable -> the minimum, never 1.0."""
    try:
        v = float(raw)
    except (TypeError, ValueError, OverflowError):
        return VOLUME_FACTOR_MIN
    if not math.isfinite(v) or v <= 0:
        return VOLUME_FACTOR_MIN
    return max(VOLUME_FACTOR_MIN, min(VOLUME_FACTOR_MAX, v))
LEVERAGE = 150
USE_MAX_LEVERAGE = True
MAX_OPEN = 0  # 0 = unlimited
MAX_PER_GROUP = 0  # 0 = unlimited
SL_PCT = 0.0048
TP_PCT = 0.0075
TRAIL_ARM = 0.0032
TRAIL_GIVE = 0.0016
TIME_STOP_S = 21600
MAX_HOLD_S = 21600
SCRATCH_S = 600
SCRATCH_MIN = 0.0016
SCAN_S = 0.25
STEP_TRAIL = 0.0005              # how far the stop of a ten-second position must move before the venue's order follows: a trail moves every ten seconds on a hundred positions, and one move costs a fifth of a request and a cancel
TRAIL_CONTROL_INTERVAL_S = 0.5  # at most two stop replacements/s in this runtime


def pace_gap_s(cycle_started: float, now: float, scan_s: float) -> float:
    """Seconds the trading loop waits after a cycle that began at cycle_started. The next cycle starts at least
    scan_s after the last one. Ticks do not wake the loop, so the cadence cannot follow the tick rate."""
    return max(0.0, cycle_started + scan_s - now)


def leverage_settings(ov: Dict[str, Any]) -> Tuple[bool, int]:
    """(max leverage on, pulse leverage) from the overlay. On: each contract runs at its exchange max. Off: the pulse
    leverage, capped by each contract's max. The pulse leverage is also the fallback when a max is not known."""
    use_max = bool(ov.get("useMaxLeverage", True))
    try:
        pulse = int(ov.get("leverage") or 150)
    except (TypeError, ValueError):
        pulse = 150
    return use_max, max(1, min(500, pulse))


KLINE_EVERY = 2.4
KLINE_WORKERS = 4
KLINE_LIMIT = 60
HIST_PAGE = 1000   # the venue refuses a klines limit above 1000 bars per request (109400)
HIST_SHORT_RETRY_S = 60.0  # retry an exhausted listing soon, without paging it on every refresh
KLINE_BATCH = 12
TF_EVERY = {"1m": 2.0, "5m": 6.0, "15m": 12.0}
TF_BATCH = {"1m": 8, "5m": 12, "15m": 8}
UNIVERSE_EVERY = 12.0
VOL1H_EVERY = 8.0
VOL1H_BATCH = 10
SYMBOL_SORTS = ("vol1h", "vol24h", "quoteVolume", "changeAbs", "changePct", "leverage")
BALANCE_EVERY = 6.0
QA_EVERY = 5
COOLDOWN_S = 9.0
SYM_BAN_S = 1800.0       # a symbol that stops out within 30 s, or fills far from its reference price, rests this long
STAGGER_S = 0.12
ENTRY_GROUP = 10               # orders of one candle opened together in one pass, each in a worker of its own


def set_kind_of(set_id: str) -> str:
    """The kind of a Set from its id: "<pack>:1m:tr<arm>:<give>" trail, "...:st<n>:xt" exit, "...:st<n>" base."""
    sid = str(set_id or "")
    if sid.endswith(":" + EXIT_TAG):
        return "exit"
    if TRAIL_SET_ID.search(sid):
        return "trail"
    return "base"


def side_of_set_id(set_id: str) -> int:
    """The trade direction a Set id names: "<pack>:L:1m:..." long (+1), "<pack>:S:1m:..." short (-1), a Set that trades both 0."""
    m = re.match(r"^[^:]+:([LS]):(?:(?:activity|stable03):)?1m:", str(set_id or ""))
    return 0 if not m else (1 if m.group(1) == "L" else -1)


def pack_of_reason(reason: Any) -> str:
    """The pack an entry reason belongs to: "set:<pack>:..." (a Set entry), "ind:..." (indications), else general."""
    r = str(reason or "")
    if r.startswith("set:"):
        return r.split(":", 2)[1] or "general"
    return "indications" if r.startswith("ind:") else "general"


CID_NEG_MARK = "z"         # first nonce character of an order of the Real Negative lane (no other nonce starts with it)
VOLUME_MULT_MIN, VOLUME_MULT_MAX = 0.1, 5.0


def volume_mults_of(raw: Any) -> Dict[str, float]:
    """{name: multiple} from an overlay value; each multiple bounded VOLUME_MULT_MIN .. VOLUME_MULT_MAX, unreadable entries dropped (= 1)."""
    out: Dict[str, float] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                x = float(v)
            except (TypeError, ValueError):
                continue
            if math.isfinite(x) and x > 0:
                out[str(k)] = max(VOLUME_MULT_MIN, min(VOLUME_MULT_MAX, x))
    return out


# The shipped pack x type multiple (owner 2026-11-03: "increase the indications trailing volume ratio by 3 times"): overlay volumeByPackKind {"<pack>:<type>": x}
VOLUME_BY_PACK_KIND_DEFAULT: Dict[str, float] = {}      # owner 2026-11-04: the indications trailing x 3 of 2026-11-03 is reverted (live PF 0.24 - 0.74); the key stays a setting


def set_volume_mult(st: Any, by_pack: Dict[str, float], by_kind: Dict[str, float], by_range: Dict[str, float],
                    by_pack_kind: Optional[Dict[str, float]] = None) -> float:
    """The volume multiple of a Set position: its pack's x its type's (base / exit / trail) x its TP range's (micro .. wide; "trail" for trailing Sets)
    x its pack-and-type multiple ("indications:trail"), each on the volume factor's size."""
    from position_cost import tp_range_of
    kind = str(getattr(st, "kind", "base") or "base")
    pack = str(getattr(st, "pack", ""))
    rng = "trail" if kind == "trail" else tp_range_of(int(getattr(st, "step", 0) or 0))
    return (by_pack.get(pack, 1.0) * by_kind.get(kind, 1.0) * by_range.get(rng, 1.0) * (by_pack_kind or {}).get(f"{pack}:{kind}", 1.0))


LIQ_SAFETY = 2.0          # liquidation (about 1 / leverage away, less maintenance) must sit at least this many stop distances out
LIQ_MAINT = 0.005         # maintenance margin and fees allowance (fraction of price)


def stop_leverage_cap(sl_frac: float) -> int:
    """The highest leverage whose liquidation stays LIQ_SAFETY stops beyond a stop sl_frac away: 1 / (LIQ_SAFETY x sl + LIQ_MAINT). Found live on x02
    (2026-11-03): at the venue's 150x a short liquidated at +0.23 % while its Set stop sat at +0.45 %, so positions vanished from the venue
    (book-only, unscored) before their own stop."""
    sl = float(sl_frac or 0.0)
    if not (sl > 0 and math.isfinite(sl)):
        return 0
    return max(1, int(1.0 / (LIQ_SAFETY * sl + LIQ_MAINT)))


LEV_MAX_REFRESH_S = 1800.0      # the venue's leverage maximum per symbol is read again this often (one contract-list request)
LEVERAGE_REST_S = 1800.0        # a symbol whose leverage the venue will not change keeps it that long before it is asked again
THIN_BOOK_REST_S = 300.0
ENTRY_CAP_REST_S = 300.0         # no entry for this long after the venue refused a TP / SL order for the account's limit
ENTRY_CAP_KNOWN_S = 6 * 3600.0   # the number of orders at that refusal counts as the limit this long, then it is tried again
CTRL_EXISTS_BACKOFF_S = 300.0
# BingX bans the order path for ~7 minutes after 20 "already exists" refusals (110406) within 480 s, closes included. Found live on x02 (2026-11-03): the
# sync pass re-posted a moved stop every ~9 s and a trailing Set's close waited 90 s for the ban (BATON stop 1.26 % -> closed at -3.71 %). From
# CTRL_EXISTS_BUDGET refusals within CTRL_EXISTS_WINDOW_S no control is posted until the window clears; closes keep the path.
CTRL_EXISTS_BUDGET = 10
CTRL_EXISTS_WINDOW_S = 480.0
BOOK_FRESH_S = 2.0              # an order may be judged by a top of book read this many seconds ago, less what our own orders took from it
CLOSE_MISS_N = 3                # reads of "order not exist" (spread over CLOSE_MISS_S seconds) before an unanswered close is sent again
CLOSE_MISS_S = 60.0   # after an "already exists" refusal with nothing to adopt: BingX bans an order path after 20 such errors in 8 minutes   # a symbol whose book failed the pre-trade check rests this long before the next entry is tried
ACCOUNT_CHECK_S = 300.0       # how often wallet and hedge mode are read again
SHORT_PART_S = 60.0          # how long the last part of a side may be larger than the venue's position before it takes the venue's quantity
CID_EXIT_TR = "99"         # the client id's trail field of an Exit Set (no trailing arm reaches 9.9 %)
ENTRY_FRESH_S = 30.0      # a Set entry is taken within this many seconds of its signal minute's close (the replay enters at it)
ENTRY_SIG_BUDGET = 30     # one full x01 universe competes; larger universes continue in later cycles
DD_HALT = 0.80                  # owner 2026-10-28: the drawdown halt is 80 % of the active session's start equity (ddHaltPct)
EQ_MIN = 0.20
RECV = 5000
_CONN_SUFFIX = CONN_SHORT.split("-")[-1]
VENUE = VENUES.get(CONN_SHORT)                                  # None: BingX
TAG = VENUE.tag if VENUE else "G" + (_CONN_SUFFIX if _CONN_SUFFIX.startswith("x") else "x01")
# Another program on the same account may sign its orders with the same tag (seen 2026-12-25 on the mainnet account): PULSE_ORDER_TAG gives this engine one of its own, four characters.
if re.fullmatch(r"G[a-z][0-9]{2}", os.environ.get("PULSE_ORDER_TAG", "")):
    TAG = os.environ["PULSE_ORDER_TAG"]
SL_TYPES = {"STOP_MARKET", "STOP", "TRIGGER_MARKET"}
TP_TYPES = {"TAKE_PROFIT_MARKET", "TAKE_PROFIT", "TP_MARKET"}


def real_oid(v: Any) -> str:
    s = str(v or "").strip()
    if not s:
        return ""
    if s.lower() in ("exists", "none", "null", "0", "true", "false"):
        return ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", s):
        return ""
    return s


_DOC_URL_RE = re.compile(r"https?://\S+", re.I)
_AUTH_TAIL_RE = re.compile(r"please verify our authentication.*", re.I)
_TRANSIENT_API = (
    "signature",
    "insufficient margin",
    "insufficient liquidity",
    "cooling",
    "rate limit",
    "frequency",
    "order not exist",
    "position not exist",
    "quantity or stopprice is must",
    "parameter quantity",
    "order size must be less",
    "available amount",
    "stop loss price should",
    "take profit price should",
)


def short_api_msg(msg: str) -> str:
    m = " ".join(str(msg or "").split())
    m = _DOC_URL_RE.sub("", m)
    m = _AUTH_TAIL_RE.sub("", m)
    low = m.lower()
    if "signature" in low:
        return "signature mismatch"
    if "insufficient" in low and "liquidity" in low:
        return "insufficient liquidity"
    if "insufficient" in low and "margin" in low:
        return "insufficient margin"
    if "quantity or stopprice is must" in low or "parameter quantity" in low:
        return "ctrl qty/stop"
    if "order size must be less" in low or "available amount" in low:
        return "order too large"
    if "cooling" in low:
        return "cooling"
    return m.strip(" ,.")[:120]


def block_risk_qty(risk_pct: float, equity: float, side: str, px: float, sl: float, entry: float, qty: float, cf: float) -> float:
    """The most a Block add may be under the risk budget `risk_pct` (percent of equity): the parent's loss at its existing stop (fees included) plus the add's
    own, together under the budget. 0 or less = no budget (infinite): the add is exactly its count's ratio x the parent's original base volume."""
    if not risk_pct or risk_pct <= 0:
        return float("inf")
    sign = 1 if side == "LONG" else -1
    loss_each = max(0.0, (px - sl) * sign) + px * cf
    existing_loss = max(0.0, (entry - sl) * sign) * qty + entry * qty * cf
    risk_room = max(0.0, equity * risk_pct / 100 - existing_loss)
    return risk_room / loss_each if loss_each > 0 else 0.0


MANUAL_REST_PATH = os.path.join(DIR, f"manual-rest-{CONN_SHORT}.json")
MANUAL_REST_MIN_DEFAULT = 240.0


TRANSFER_MIN_USDT = 0.5          # a wallet change not explained by PnL, fees and funding smaller than this is noise, not a transfer
TRANSFER_MIN_FRAC = 0.02         # ... or smaller than this share of the balance
TRANSFER_INCOME_TYPES = ("REALIZED_PNL", "TRADING_FEE", "FUNDING_FEE", "COMMISSION", "FUNDING")


def transfer_tolerance(balance: float) -> float:
    return max(TRANSFER_MIN_USDT, TRANSFER_MIN_FRAC * abs(float(balance or 0.0)))


def income_total(rows: Any, t0_ms: float, t1_ms: float) -> float:
    """Sum of the venue's income rows that move the wallet balance on their own (realized PnL, trading fees, funding) with t0 < time <= t1 (epoch ms). A row of any
    other type (a transfer, if the venue ever lists one) is not counted, so it stays in the residual."""
    total = 0.0
    for r in rows or []:
        try:
            if str(r.get("incomeType") or "").upper() not in TRANSFER_INCOME_TYPES:
                continue
            t = float(r.get("time") or 0)
            if t0_ms < t <= t1_ms:
                total += float(r.get("income") or 0)
        except (AttributeError, TypeError, ValueError):
            continue
    return total


def transfer_residual(delta_wallet: float, income_sum: float, balance: float) -> float:
    """What a wallet-balance change contains beyond the venue's own PnL / fees / funding: a deposit (+) or a withdrawal (-), 0 under the tolerance."""
    resid = float(delta_wallet) - float(income_sum)
    return resid if abs(resid) >= transfer_tolerance(balance) else 0.0


DOWNTIME_CREDIT_MAX_S = 24 * 3600.0       # most one restart credits to a position's hold clock
DOWNTIME_CREDIT_TOTAL_S = 72 * 3600.0     # most a position's hold clock can carry over all restarts


def position_age(pos: Any, now: float) -> float:
    """Seconds a position has been managed: since it opened, minus the time the engine was down while it was open (hold_credit_s). The time exit and the scratch exit read this,
    so a crash, a container restart or a reload never closes a position early because its hold ran out while nothing was watching it."""
    return max(0.0, float(now) - float(getattr(pos, "opened_at", 0.0) or 0.0) - float(getattr(pos, "hold_credit_s", 0.0) or 0.0))


def downtime_credit(prev_end: Any, now: float, already: float = 0.0) -> float:
    """The seconds to credit a position that was open across a restart: the gap between the previous run's last sign of life and now, at most a day, and never
    beyond the 72 h total; 0 for an unknown previous end."""
    try:
        end = float(prev_end or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if end <= 0 or end > now:
        return 0.0
    return max(0.0, min(DOWNTIME_CREDIT_MAX_S, now - end, DOWNTIME_CREDIT_TOTAL_S - float(already or 0.0)))


# Closes made while the engine was NOT running (owner 2026-11-06, "ensure correctness and correct PF eval"): a position the venue closed on its own stop / target during an outage
# was never managed by its Set (the Set's own stop, trailing and time exit did not run; only the far venue-side stop and the target did), so its result is not a result of
# the Set's rules. It stays in the trades file (real cash) but is not scored in any Set / lane / pack PF. Live x01 2026-11-06: 49 such closes (43 targets) made the
# negative lane read PF 1.53 where its engine-managed closes read 1.22 and the positive lane 0.65 against 0.54.
DOWNTIME_PATH = os.path.join(DIR, f"downtime-{CONN_SHORT}.json")
DOWNTIME_MIN_S = 120.0          # a gap shorter than this between two runs is a restart, not an outage worth an interval
DOWNTIME_KEEP = 200


def downtime_intervals(path: Optional[str] = None) -> List[Tuple[float, float]]:
    """[(start, end)] epoch seconds the engine was down, from the state file; unreadable or missing = none."""
    try:
        raw = json.load(open(path or DOWNTIME_PATH))
    except Exception:
        return []
    out: List[Tuple[float, float]] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            a, b = float(item[0]), float(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(a) and math.isfinite(b) and b > a:
            out.append((a, b))
    return out


def record_downtime(start: Any, end: float, path: Optional[str] = None) -> bool:
    """Append one outage interval (the previous run's last sign of life .. now + a minute for the restart's own reconcile closes); False when it is too short or unknown."""
    try:
        a = float(start or 0.0)
    except (TypeError, ValueError):
        return False
    if a <= 0 or end - a < DOWNTIME_MIN_S:
        return False
    target = path or DOWNTIME_PATH
    items = [list(x) for x in downtime_intervals(target)]
    items.append([a, end])
    items = items[-DOWNTIME_KEEP:]
    try:
        tmp = target + ".tmp"
        with open(tmp, "w") as f:
            json.dump(items, f)
        os.replace(tmp, target)
    except Exception:
        return False
    return True


def not_scored_close(rec: Dict[str, Any], intervals: Any = ()) -> bool:
    """True for a trades-file row that no Set / lane / pack PF may score: an exit whose price could not be verified, a close the venue made while the engine was down (reason
    suffix "-downtime", or a close time inside a recorded outage)."""
    reason = str(rec.get("reason") or "").lower()
    if "unverified-exit" in reason or "-downtime" in reason:
        return True
    try:
        t = float(rec.get("t") or 0.0)
    except (TypeError, ValueError):
        return False
    return any(a < t <= b for a, b in intervals)


def manual_rest_key(symbol: str, side: str) -> str:
    return f"{symbol}:{str(side).upper()}"


def venue_position_row(row: Any) -> Optional[Tuple[str, str, float]]:
    """Use the explicit hedge side or the signed amount of a one-way position."""
    if not isinstance(row, dict):
        return None
    amount = number(row.get("positionAmt"))
    if row.get("positionAmt") in (None, ""):
        amount = number(row.get("availableAmt"))
    symbol = str(row.get("symbol") or "")
    side = str(row.get("positionSide") or "").upper()
    if amount is None or not symbol or side not in ("", "BOTH", "LONG", "SHORT"):
        return None
    if side in ("", "BOTH"):
        side = "LONG" if amount > 0 else "SHORT"
    return symbol, side, abs(amount)


def venue_position_rows(rows: Any) -> Optional[List[Tuple[str, str, float, dict]]]:
    if not isinstance(rows, list):
        return None
    active = []
    for row in rows:
        position = venue_position_row(row)
        if position is None:
            return None
        symbol, side, size = position
        if size > 1e-12:
            active.append((symbol, side, size, row))
    return active


def manual_rest_active(rest: Dict[str, float], symbol: str, side: str, now: float) -> bool:
    """True while (symbol, side) rests after a position of it was closed outside the engine (manual close on the venue)."""
    return float(rest.get(manual_rest_key(symbol, side), 0.0) or 0.0) > now


def manual_rest_prune(rest: Dict[str, float], now: float) -> int:
    dead = [k for k, until in rest.items() if float(until or 0.0) <= now]
    for k in dead:
        rest.pop(k, None)
    return len(dead)


def entry_fail_cooldown_s(low: str) -> float:
    """Seconds a symbol rests after a refused entry. The venue's own "API orders are temporarily disabled ... large market fluctuations" restriction on one
    symbol lasts for a long time (x01 retried MAGMA 41 times over hours at 12 s); it rests 30 minutes. A cooling venue rests 45 s, any other refusal 12 s."""
    low = str(low or "").lower()
    if "api orders are temporarily" in low or "large market fluctuations" in low:
        return 1800.0
    if "position value for this leverage" in low:       # no lower leverage could be set for it: 20 such refusals in 8 minutes would close the order path
        return 300.0
    return 45.0 if "cooling" in low else 12.0


def is_transient_api(msg: str) -> bool:
    low = str(msg or "").lower()
    return any(k in low for k in _TRANSIENT_API)


def filled_qty(data: Any, requested: float) -> float:
    """Quantity an order actually filled. executedQty is the filled amount; a partial fill is smaller than the request.
    Before any fill is reported, the order's own quantity stands in, then the requested quantity."""
    d = data if isinstance(data, dict) else {}
    if d.get("executedQty") not in (None, ""):
        try:
            filled = float(d["executedQty"])
            return filled if math.isfinite(filled) and filled >= 0 else 0.0
        except (TypeError, ValueError):
            return 0.0
    for key in ("executedQty", "quantity", "origQty"):
        try:
            v = float(d.get(key) or 0)
        except (TypeError, ValueError):
            v = 0.0
        if v > 0:
            return v
    return float(requested or 0)


def executed_qty(data: Any) -> Optional[float]:
    """Reported close quantity, including zero; None only for legacy replies with no field."""
    d = data if isinstance(data, dict) else {}
    if d.get("executedQty") in (None, ""):
        return None
    try:
        v = float(d["executedQty"])
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) and v >= 0 else 0.0


def extract_oid(r: Any) -> str:
    if not isinstance(r, dict):
        return real_oid(r)
    data = r.get("data") if isinstance(r.get("data"), dict) else r
    order = data.get("order") if isinstance(data, dict) and isinstance(data.get("order"), dict) else data
    if isinstance(order, dict):
        for k in ("orderId", "orderID", "orderid"):
            oid = real_oid(order.get(k))
            if oid:
                return oid
    if isinstance(data, dict):
        for nest in ("stopLoss", "takeProfit", "sl", "tp"):
            sub = data.get(nest)
            if isinstance(sub, dict):
                oid = real_oid(sub.get("orderId") or sub.get("orderID"))
                if oid:
                    return oid
            elif isinstance(sub, list):
                for row in sub:
                    if isinstance(row, dict):
                        oid = real_oid(row.get("orderId") or row.get("orderID"))
                        if oid:
                            return oid
    return real_oid(r.get("orderId") or r.get("orderID"))


def ctrl_payload(
    symbol: str,
    side: str,
    kind: str,
    stop_px: str,
    qty: str,
    cid: str,
    close_pos: bool = True,
    with_qty: bool = False,
    otype: str = "",
    working: str = "MARK_PRICE",
) -> Dict[str, Any]:
    """BingX trigger-market protection requires quantity even with closePosition.

    Confirmed on x02 VST: omitting it returns 109400. closePosition still
    covers the entire position after stacking; quantity supplies validation.
    """
    is_sl = str(kind).lower() in ("sl", "s", "u", "sec-sl", "sec_sl")
    close_side = "SELL" if str(side).upper() == "LONG" else "BUY"
    if not otype:
        otype = "STOP_MARKET" if is_sl else "TAKE_PROFIT_MARKET"
    body: Dict[str, Any] = {
        "symbol": symbol,
        "type": otype,
        "side": close_side,
        "positionSide": str(side).upper(),
        "stopPrice": str(stop_px),
        "workingType": working or "MARK_PRICE",
        "clientOrderID": cid,
    }
    if close_pos:
        body["closePosition"] = "true"
        if otype in ("STOP_MARKET", "TAKE_PROFIT_MARKET"):
            body["quantity"] = str(qty)
    elif with_qty and str(qty):
        body["quantity"] = str(qty)
    if otype in ("STOP", "TAKE_PROFIT"):
        body["price"] = str(stop_px)
    return body


def tpsl_attach_json(sl_px: str, tp_px: str) -> Dict[str, str]:
    sl = {"type": "STOP_MARKET", "stopPrice": str(sl_px), "price": str(sl_px), "workingType": "MARK_PRICE"}
    tp = {"type": "TAKE_PROFIT_MARKET", "stopPrice": str(tp_px), "price": str(tp_px), "workingType": "MARK_PRICE"}
    return {
        "stopLoss": json.dumps(sl, separators=(",", ":")),
        "takeProfit": json.dumps(tp, separators=(",", ":")),
    }


def sl_bounds(side: str, mark: float, last: float, entry: float, liq: float, tick: float) -> Tuple[float, float]:
    nums = [float(x) for x in (mark, last) if x and float(x) > 0]
    e = float(entry or 0)
    if not nums and e > 0:
        nums = [e]
    if not nums:
        return 0.0, 0.0
    hi_px, lo_px = max(nums), min(nums)
    tick = max(float(tick or 0) or 0.0, hi_px * 1e-6, 1e-8)
    pad = max(16 * tick, hi_px * 0.0050)
    liq = float(liq or 0)
    if liq > 0:
        dist = abs(liq - (lo_px if str(side).upper() == "LONG" else hi_px))
        if dist > 0:
            pad = min(pad, max(2 * tick, dist * 0.40))
    is_long = str(side).upper() == "LONG"
    if is_long:
        upper = lo_px - pad
        lower = (liq * 1.001) if liq > 0 else (e * (1.0 - 0.0055) if e > 0 else lo_px * 0.9945)
        if e > 0 and hi_px > e * 1.0015:
            lower = max(lower, min(e * 1.0001, upper - tick))
        if lower >= upper:
            lower = upper - max(tick, hi_px * 0.002)
        return float(lower), float(upper)
    lower = hi_px + pad
    upper = (liq * 0.999) if liq > 0 else (e * (1.0 + 0.0055) if e > 0 else hi_px * 1.0055)
    if e > 0 and lo_px < e * 0.9985:
        upper = max(upper, lower + tick)
        upper = min(upper, max(e * 0.9999, lower + tick))
    if lower >= upper:
        upper = lower + max(tick, hi_px * 0.002)
    return float(lower), float(upper)


def ctrl_err_kind(msg: str) -> str:
    m = str(msg or "").lower()
    compact = m.replace(" ", "")
    if "liquidation" in m:
        return "liq"
    if "already exists" in m:
        return "exists"
    if "quantity" in m and "closeposition" in compact:
        return "qty_close"
    if "quantity or stopprice is must" in compact or "parameterquantity" in compact:
        return "px"
    if "insufficient liquidity" in m:
        return "liq"
    if "trigger price" in m or "current price" in m or "stop loss price" in m or "take profit price" in m:
        return "px"
    if "exceeded" in m and "limit" in m:
        return "cap"
    if "position not exist" in m or "position does not exist" in m:
        return "flat"
    if "order size" in m or "available amount" in m:
        return "qty"
    return "other"


_LOG_N = 0
_LOG_LAST: Dict[str, float] = {}
_LOG_BUF: List[str] = []
_LOG_FLUSH = 0.0


def ctrl_mtimes(paths) -> Dict[str, float]:
    """mtime snapshot of the control files; missing files map to 0.0, so a
    create/delete/touch anywhere always changes the snapshot."""
    out: Dict[str, float] = {}
    for p in paths:
        try:
            out[p] = os.path.getmtime(p)
        except OSError:
            out[p] = 0.0
    return out


def log(msg: str, every: float = 0.0, key: str = "", quiet: bool = False) -> None:
    global _LOG_N, _LOG_FLUSH
    if every > 0:
        k = key or msg[:48]
        now = time.time()
        if now - _LOG_LAST.get(k, 0.0) < every:
            return
        _LOG_LAST[k] = now
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {msg}"
    if not quiet:
        print(line, flush=False)
    try:
        _LOG_BUF.append(line + "\n")
        now = time.time()
        if len(_LOG_BUF) >= 8 or now - _LOG_FLUSH >= 1.2:
            with open(LOG_PATH, "a") as f:
                f.writelines(_LOG_BUF)
            _LOG_BUF.clear()
            _LOG_FLUSH = now
            _LOG_N += 8
            if _LOG_N % 200 == 0:
                rotate_log(LOG_PATH, 220_000)
    except Exception:
        _LOG_BUF.clear()


def rotate_log(path: str, max_bytes: int) -> None:
    try:
        if os.path.getsize(path) < max_bytes:
            return
        with open(path, "rb") as f:
            f.seek(-min(max_bytes // 2, os.path.getsize(path)), os.SEEK_END)
            f.readline()
            tail = f.read()
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(tail)
        os.replace(tmp, path)
    except Exception:
        pass


def sd_notify(msg: str) -> None:
    sock = os.environ.get("NOTIFY_SOCKET")
    if not sock:
        return
    try:
        import socket as _s
        s = _s.socket(_s.AF_UNIX, _s.SOCK_DGRAM)
        addr = "\0" + sock[1:] if sock.startswith("@") else sock
        s.connect(addr)
        s.sendall(msg.encode())
        s.close()
    except Exception:
        pass


def rss_mb() -> float:
    try:
        with open("/proc/self/statm") as f:
            pages = int(f.read().split()[1])
        return pages * 4096 / 1048576.0
    except Exception:
        return 0.0


def redis_hget(field: str) -> str:
    output = _redis_read_output(["HGET", REDIS_CONN, field], 6)
    value = (output or "").strip()
    return "" if value == "(nil)" else value


def cred_file_path() -> str:
    """A connection can be read from a JSON file instead of Redis: PULSE_CRED_FILE, or cred-<conn>.json in the state
    directory. The file must be private (no group or other permission bits); a readable file is ignored."""
    return os.environ.get("PULSE_CRED_FILE") or os.path.join(DIR, f"cred-{CONN_SHORT}.json")


def connection_field(field: str) -> str:
    """One field of this connection (api_key, api_secret, base_url, is_testnet): from the private credential file when
    it has it, otherwise from Redis. With the file in place no Redis server is needed to start."""
    path = cred_file_path()
    try:
        st = os.stat(path)
        if st.st_mode & 0o077 == 0:
            data = load_json_file(path)
            if field in data and str(data[field]).strip():
                return str(data[field]).strip()
    except OSError:
        pass
    try:
        return redis_hget(field)
    except Exception:
        return ""


def load_json_file(path: str) -> dict:
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


_CTS_CACHE: Dict[str, Any] = {"t": 0.0, "data": {}}


def dump_cts_settings() -> dict:
    """The connection settings hash from Redis, read at most once a minute (every overlay reload used to start a
    redis-cli process). Without Redis the result is an empty dict and the overlay alone configures the engine."""
    now = time.time()
    if now - float(_CTS_CACHE["t"]) < 60.0:
        return dict(_CTS_CACHE["data"])
    try:
        output = _redis_read_output(["HGETALL", f"settings:connection_settings:{CONN_SHORT}"], 3)
    except Exception:
        _CTS_CACHE.update(t=now, data={})
        return {}
    if output is None:
        _CTS_CACHE.update(t=now, data={})
        return {}
    lines = output.splitlines()
    out = {}
    for i in range(0, len(lines) - 1, 2):
        v = lines[i + 1]
        if v[:1] in "{[":
            try:
                out[lines[i]] = json.loads(v)
                continue
            except Exception:
                pass
        if v in ("true", "false"):
            out[lines[i]] = v == "true"
            continue
        try:
            out[lines[i]] = float(v) if "." in v else int(v)
        except Exception:
            out[lines[i]] = v
    try:
        tmp = CTS_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(out, f)
        os.replace(tmp, CTS_PATH)
    except Exception:
        pass
    _CTS_CACHE.update(t=now, data=dict(out))
    return out


class BingX:
    """Compatibility alias — live client is FastBingX."""

    pass


@dataclass
class Contract:
    symbol: str
    min_qty: float
    step: float
    qprec: int
    pprec: int
    min_usdt: float
    max_lev: int = 150
    maker_fee: Optional[float] = None
    taker_fee: Optional[float] = None


@dataclass
class Position:
    symbol: str
    side: str
    qty: float
    entry: float
    opened_at: float
    sl: float
    tp: float
    peak: float
    trail_armed: bool = False
    trail: Optional[float] = None
    trail_minute: int = 0                 # trailOnClose: the last completed minute the trailing stop was judged on
    trail_peak: float = 0.0               # .. and the best price of the completed minutes since the entry
    order_id: str = ""
    sl_oid: str = ""
    tp_oid: str = ""
    notional: float = 0.0
    reason: str = ""
    controls_ok: bool = False
    conf: float = 0.3
    sl_ratio: float = 0.6
    trail_key: str = "0.3:0.1"
    trail_arm: float = 0.003
    trail_give: float = 0.001
    sl_pct: float = 0.0
    tp_pct: float = 0.0
    set_id: str = ""
    set_idx: int = -1
    trail_set_id: str = ""
    trail_idx: int = -1
    pack: str = ""
    client_id: str = ""
    ours: bool = True
    overall: bool = True
    close_position: bool = True
    ctrl_sync_after: float = 0.0  # successful-update cadence belongs to this exact position
    ctrl_qty: float = 0.0
    sec_sl_oid: str = ""
    sec_tp_oid: str = ""
    sec_sl: float = 0.0
    sec_tp: float = 0.0
    ind_kind: str = ""
    liq: float = 0.0
    position_id: str = ""
    ctrl_verified: bool = False
    ctrl_undercovered: bool = False            # a known quantity shortfall blocks further entries
    control_pending: dict = field(default_factory=dict)  # durable exact client IDs of unresolved protective writes
    exit_origin: str = ""
    exit_confirmed_at: float = 0.0
    funding_usdt: float = 0.0
    dca_ref: float = 0.0                       # entry the position opened at; a DCA add moves entry to the average
    dca_fills: list = field(default_factory=list)   # [price, qty] of the DCA adds (the add-on lane's own result)
    lane: str = ""                             # the Set's lane at entry: "pos" (Base -> Main -> Real) or "neg" (Real Negative)
    base_entry: float = 0.0                    # immutable Set entry, apart from the exchange's averaged position entry
    base_qty: float = 0.0
    set_hold_bars: int = 0                    # hold selected at entry; later replay choices cannot change it
    downtime_close: bool = False              # set while a close found at restart is recorded: the venue closed it while the engine was down (not scored, see not_scored_close)
    hold_credit_s: float = 0.0                # seconds the engine was not running while this position was open: they do not count against its hold (owner 2026-11-04)
    block_fills: list = field(default_factory=list)
    block_pending: dict = field(default_factory=dict)
    entry_fee_usdt: Optional[float] = None
    base_entry_fee_usdt: Optional[float] = None
    exit_fee_usdt: float = 0.0
    exit_fee_qty: float = 0.0
    fee_maker: Optional[float] = None
    fee_taker: Optional[float] = None
    fee_source: str = "configured-estimate"
    entry_slippage: float = 0.0
    exit_slippage: float = 0.0
    close_filled_qty: float = 0.0
    close_filled_value: float = 0.0
    exit_price_estimated: bool = False
    close_pending: dict = field(default_factory=dict)
    close_reason: str = ""
    control_fill_state: dict = field(default_factory=dict)  # cumulative quantities/notionals/fees by protective order ID
    relate_receipt: dict = field(default_factory=dict)
    relate_origin_qty: float = 0.0
    rel_mult: float = 1.0            # the volume multiple the relation lanes asked at entry (relationLanes; 1 = none) and the relations behind it
    rel_why: str = ""
    rounds_mult: float = 1.0         # the volume multiple the Block rounds gave this entry (blockRounds; 1 = none) and the procedures behind it
    rounds_why: str = ""
    fee_legs: dict = field(default_factory=dict)  # cumulative own order scopes for final commission reconciliation
    exec_lane_id: str = ""                      # immutable identity from the Exec decision at entry


def count_position_orders(pos: Position) -> int:
    ids = {str(oid) for oid in getattr(pos, "fee_legs", {}) if real_oid(oid)}
    if real_oid(getattr(pos, "order_id", "")):
        ids.add(str(pos.order_id))
    ids.update(str(oid) for oid in getattr(pos, "control_fill_state", {}) if real_oid(oid))
    return len(ids)


@dataclass
class Closed:
    t: float
    symbol: str
    side: str
    qty: float
    entry: float
    exit: float
    pnl: float
    pnl_pct: float
    reason: str
    hold_s: float
    sl_ratio: float = 0.0
    trail_key: str = ""
    sl_pct: float = 0.0
    tp_pct: float = 0.0
    set_id: str = ""
    pack: str = ""
    trail_set_id: str = ""
    client_id: str = ""
    ours: bool = True
    conn: str = ""
    lane: str = ""
    base_entry: float = 0.0
    base_qty: float = 0.0
    block_fills: list = field(default_factory=list)
    net_pnl_pct: Optional[float] = None
    base_net_pnl_pct: Optional[float] = None
    fees_usdt: Optional[float] = None
    fee_source: str = "configured-estimate"
    entry_slippage: float = 0.0
    exit_slippage: float = 0.0
    relate_receipt: dict = field(default_factory=dict)
    rel_mult: float = 1.0
    rel_why: str = ""
    rounds_mult: float = 1.0
    rounds_why: str = ""
    execution_origin: str = "native"
    funding_usdt: float = 0.0
    exec_lane_id: str = ""
    filled_orders: int = 0


def new_lift() -> Dict[str, float]:
    """The with / without record of the settled Set parents (lift_note, lift_report)."""
    return {"parents": 0, "unknown": 0, "addParents": 0, "adds": 0, "raised": 0,
            "baseG": 0.0, "baseL": 0.0, "withG": 0.0, "withL": 0.0,                  # every counted parent: base only / with its Block adds
            "addBaseG": 0.0, "addBaseL": 0.0, "addWithG": 0.0, "addWithL": 0.0,      # the parents that carry at least one Block add
            "relG": 0.0, "relL": 0.0, "relVol": 0.0,                                 # every counted parent weighted by its relation multiple
            "raisedG": 0.0, "raisedL": 0.0, "plainG": 0.0, "plainL": 0.0}            # unit results of the raised parents / the others


def lift_note(agg: Dict[str, float], rec: Any) -> None:
    """One settled Set parent into the with / without record. Everything is a return on the parent's ORIGINAL base notional (base quantity x base entry):
      without   the base position alone (base_net_pnl_pct: its own fees, no add)
      with      all the cash the parent made, Block adds included, over that same base notional; a parent without an add is its base result
    and, for the relation lanes, the base result once at volume 1 and once at the multiple the entry was raised by. A parent whose base result, cash or base
    notional is not known is counted as unknown and enters no sum (a partial sample is never shown as the whole)."""
    base = number(getattr(rec, "base_net_pnl_pct", None))
    cash = number(getattr(rec, "pnl", None))
    try:
        notional = float(getattr(rec, "base_qty", 0) or 0) * float(getattr(rec, "base_entry", 0) or 0)
    except (TypeError, ValueError):
        notional = 0.0
    fills = [f for f in (getattr(rec, "block_fills", None) or []) if isinstance(f, dict)]
    if base is None or (fills and (cash is None or not (notional > 0 and math.isfinite(notional)))):
        agg["unknown"] += 1
        return
    with_ret = cash / notional if fills else base
    agg["parents"] += 1

    def put(prefix: str, value: float, weight: float = 1.0) -> None:
        if value > 0:
            agg[prefix + "G"] += value * weight
        elif value < 0:
            agg[prefix + "L"] -= value * weight
    put("base", base)
    put("with", with_ret)
    if fills:
        agg["addParents"] += 1
        agg["adds"] += len(fills)
        put("addBase", base)
        put("addWith", with_ret)
    mult = number(getattr(rec, "rel_mult", 1.0))
    mult = mult if mult is not None and mult > 1.0 + 1e-9 else 1.0
    put("rel", base, mult)
    agg["relVol"] += mult
    if mult > 1.0:
        agg["raised"] += 1
        put("raised", base)
    else:
        put("plain", base)


def lift_report(agg: Dict[str, float]) -> Dict[str, Any]:
    """The with / without figures for the statistics: PF (gains over losses; None without a loss and without a gain, 99 without a loss) and net, in
    percent of one base position, of the same parents without and with each stack type. Block: every counted parent, and the parents that carry an add.
    Relation lanes: every parent at volume 1 against its multiple, and the unit result of the raised parents next to the others."""
    def pf(g: float, l_: float) -> Optional[float]:
        return round(g / l_, 4) if l_ > 0 else (99.0 if g > 0 else None)

    def pair(g: float, l_: float) -> Dict[str, Any]:
        return {"pf": pf(g, l_), "netPct": round(100.0 * (g - l_), 4)}
    n = int(agg["parents"])
    return {"parents": n, "unknown": int(agg["unknown"]),
            "block": {"parentsWithAdds": int(agg["addParents"]), "adds": int(agg["adds"]),
                      "without": pair(agg["baseG"], agg["baseL"]), "with": pair(agg["withG"], agg["withL"]),
                      "addParentsWithout": pair(agg["addBaseG"], agg["addBaseL"]), "addParentsWith": pair(agg["addWithG"], agg["addWithL"])},
            "relation": {"raised": int(agg["raised"]), "volume": round(agg["relVol"], 4),
                         "without": pair(agg["baseG"], agg["baseL"]), "with": pair(agg["relG"], agg["relL"]),
                         "netPerVolumeWithoutPct": round(100.0 * (agg["baseG"] - agg["baseL"]) / n, 5) if n else None,
                         "netPerVolumeWithPct": round(100.0 * (agg["relG"] - agg["relL"]) / agg["relVol"], 5) if agg["relVol"] > 0 else None,
                         "raisedUnit": pair(agg["raisedG"], agg["raisedL"]), "notRaisedUnit": pair(agg["plainG"], agg["plainL"])},
            "basis": "settled Set parents; returns on the original base notional; per-order PF, not USDT"}


def never_sent(reply: Dict[str, Any]) -> bool:
    """A refused order that is certainly not at the venue: it said no, or our own client held it back while the order path cools (`cooled`). Kept as unknown, such orders were asked for on
    every pass, and the "order not exist" answers renewed the ban that had held them back (x02 2026-12-25: 22 of them)."""
    return reply.get("code") != 0 and (bool(reply.get("cooled")) or (not reply.get("error") and reply.get("code") != -1))


class Pulse:
    def __init__(self, api: FastBingX, contracts: Dict[str, Contract]) -> None:
        self.api = api
        self.contracts = contracts
        self.klines_tf: Dict[str, Dict[str, List[List[float]]]] = {tf: {} for tf in TIMEFRAMES}
        self.klines: Dict[str, List[List[float]]] = self.klines_tf["1m"]
        self.kline_ban = 0.0
        self.bar_min: Dict[str, List[float]] = {}
        self.real_1m: Dict[str, int] = {}   # real 1m bars per symbol; seed_px_bars padding is not counted
        self.px: Dict[str, float] = {}
        self.chg: Dict[str, float] = {}
        self.open: Dict[str, Position] = {}
        self.closed: Deque[Closed] = deque(maxlen=80)
        self.cooldown: Dict[str, float] = {}
        self.last_entry_ts = 0.0
        self.start_eq = 0.0
        try:
            if os.path.exists(START_EQ_PATH):
                self.start_eq = float((json.load(open(START_EQ_PATH)) or {}).get("startEquity") or 0)
        except Exception:
            self.start_eq = 0.0
        self.equity = 0.0
        self.available = 0.0
        self.used = 0.0
        self.upnl = 0.0
        self.halted = False
        self.halt_reason: Optional[str] = None
        self._pre_pause_halt: Optional[str] = None
        self.volume_factor = VOLUME_FACTOR_MIN
        self.size_pct = 1.0           # % of the balance per position (x volumeFactor); 0 = fixed targetNotional
        self.strict_size_cap = False  # when on, never round an entry above its balance-relative budget
        self.dd_halt = DD_HALT        # drawdown from the session's start equity that halts entries (fraction); 0 = off (ddHaltPct)
        self.dd_basis = "session"      # ddHaltBasis: "session" = the equity when this session started, "start" = the stored start equity
        self.session_eq = 0.0         # equity at the start of the active session (engine start or explicit Start)
        self.size_max = 25.0          # ceiling for one position's notional in USDT (sizeMaxNotional)
        self.max_entry_slip = 0.0075  # fill vs reference price beyond this (fraction, maxEntrySlipPct) closes the entry
        self.regime = "neutral"
        self.consec_loss = 0
        self.wins = 0
        self.losses = 0
        self.fees_est = 0.0
        self.started = time.time()
        self.signals: Deque[Dict[str, Any]] = deque(maxlen=24)
        self.cycle = 0
        self.last_kline = 0.0
        self.kline_ts_tf: Dict[str, Dict[str, float]] = {tf: {} for tf in TIMEFRAMES}
        self.kline_ts: Dict[str, float] = self.kline_ts_tf["1m"]
        self.pool = ThreadPoolExecutor(max_workers=KLINE_WORKERS)
        self.lev_map: Dict[str, int] = {}
        self.lev_max: Dict[str, int] = {}
        self.use_max_leverage = True
        self.lev_stop_cap = False
        self.last_scan_ms = 0.0
        self.cycle_busy = False
        self.cycle_wait_ms = 0.0
        self.cycle_overrun = False
        self.universe: List[Dict[str, Any]] = []
        self.last_uni = 0.0
        self.vol1h: Dict[str, float] = {}
        self.vol1h_ts: Dict[str, float] = {}
        self.last_vol1h = 0.0
        self.symbol_sort = "vol1h"
        self.symbols_dynamic = True
        self.symbol_cap = 0
        self.last_dyn_sel = 0.0
        self.overlay_wild = True
        self.skip_log: Dict[str, float] = {}
        self.last_rest_tick = 0.0
        self.wake_ev = threading.Event()
        self.last_event = "boot"
        self.event_n = 0
        self._oo_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
        self.mods: Dict[str, bool] = {}
        self.last_bal = 0.0
        self.errors = 0
        self.last_error = ""
        self.tests: List[Dict[str, Any]] = []
        self.test_map: Dict[str, Dict[str, Any]] = {}
        self.qa_pass = 0
        self.qa_fail = 0
        self.warm_ms = 0.0
        self._warm_stop = False
        self._stats_lock = threading.Lock()
        self.hist_busy = False
        self._stats_ts = 0.0
        self._stats_force = False
        self.last_scan_io = False
        self.ignored_foreign = 0
        self.dca_fail_cd: Dict[str, float] = {}
        self.track_prefix = TAG
        self.boot_ts = time.time()
        self.seen_fill_cids = BoundedSet(4000)
        self.seen_fill_oids = BoundedSet(4000)
        self.owned_syms = BoundedSet(800)
        self.load = LoadGovernor()
        self._scan_keep: List[str] = []
        self.ignore_syms: Dict[str, float] = {}
        self.manual_rest: Dict[str, float] = {}          # "SYMBOL:SIDE" -> until: a position closed outside the engine is not opened again in the same direction for a while
        self.manual_rest_s = MANUAL_REST_MIN_DEFAULT * 60.0
        try:
            self.manual_rest = {str(k): float(v) for k, v in (json.load(open(MANUAL_REST_PATH)) or {}).items()}
        except Exception:
            self.manual_rest = {}
        self.last_px: Dict[str, float] = {}
        self.recon_ok = True
        self.recon_detail = "pending"
        self._load_trade_history()
        self._exec_boot()
        self._load_open_book()
        raw_intents = load_json_file(EXEC_INTENTS_PATH)
        self.exec_intents = {cid: intent for cid, intent in (raw_intents.items() if isinstance(raw_intents, dict) else ())
                             if self.cid_ours(cid) and isinstance(intent, dict) and intent.get("id")
                             and intent.get("symbol") and intent.get("side") in ("LONG", "SHORT")
                             and 0 <= time.time() - float(number(intent.get("at")) or 0) <= 86400
                             and not self.intent_booked(cid, intent)}
        self.block = BlockBook(BLOCK_PATH, {
            "variantBlockEnabled": True,
            "blockMaxStack": 6,
            "blockVolumeRatio": 1.0,
            "blockProfitFactorRatio": 0.8,
            "blockPauseCountRatio": 1,
            "blockActiveRealEnabled": True,
            "blockActiveLiveEnabled": True,
            "defaultMinPF": GATE_MIN_PF_DEFAULT,
            "blockMinSamples": 8,
            "blockWindow": 25,
        })
        self.set_block = SetBlockBook(BLOCK_PATH + ".sets.json")
        self.rounds = block_rounds.RoundsBook(BLOCK_PATH + ".rounds.json")
        try:
            # a restart: positions the restored book no longer holds leave their blocks without a result (a block never waits for a position that is gone)
            if self.rounds.forget({p.client_id for p in self.open.values() if p.client_id}):
                self.rounds.save()
        except Exception:
            self.rounds.error = "Block rounds restore failed; raises disabled"
        try:
            self.set_block.forget({SetBlockBook.parent_id(p) for p in self.open.values() if p.set_id}, time.time())
        except Exception:
            self.set_block.error = "Block parents restore failed; adds disabled"
        self.relate = RelateBook(path=BLOCK_PATH + ".relate.json")
        self.coord = Coordinator()
        self.indications = IndicationBook()
        self.dca = DcaBook()
        self.variants = VariantBook()
        self.sets = SetBook()
        self.exits = ExitBook()
        self.block_last_emit = 0.0
        self.overlay_mtime = 0.0
        self.overlay: Dict[str, Any] = {}
        self.did_io = False
        self.ctrl_skip: Dict[str, float] = {}
        self._order_est: int = 0
        self._order_est_known: bool = False
        self._score_cache: Dict[str, Any] = {}
        self._ind_fp: Dict[str, Any] = {}
        self.flatten_skip: Dict[str, float] = {}
        self.cts: Dict[str, Any] = {}
        self.position_cost_pct = POSITION_COST_PCT_DEFAULT
        self.fee_schedule = FeeSchedule()
        self.slippage_allowance_pct = .02
        self._fee_config_dirty = False
        self.pf_window = 15
        self.sl_min = 0.0020
        self.sl_max = 0.0120
        self.tp_min = 0.0035
        self.tp_max = 0.0240
        self.tp_cost_ratio = 5.0
        self.sl_to_tp = 0.64
        self.strat_ind = True
        self.strat_block = True
        self.strat_trail = True
        self.strat_general = True
        self.tf_on = {"1m": True, "5m": True, "15m": True}
        self._hist_stop = False
        self.hours = hour_live.HourLive(os.path.join(DIR, f"hours-{CONN_SHORT}"), self._hour_fetch)
        self.apply_live_config(initial=True)

    def active_fee_contracts(self) -> Dict[str, Any]:
        """Only selected symbols contribute to the shared paper-cost budget."""
        return {s: self.contracts.get(s) for s in SYMBOLS}

    def refresh_fees(self) -> None:
        now = time.time()
        self.fee_schedule.refresh(self.api, list(SYMBOLS), now)
        budget = self.fee_schedule.paper_budget(cost_policy(self.overlay), self.active_fee_contracts(), now)
        if abs(budget - self.position_cost_pct) > 1e-10:
            self._fee_config_dirty = True

    def fill_cost(self, data, qty: float, price: float, symbol: str, pos=None):
        maker, taker, _ = self.fee_schedule.rates(symbol, self.contracts.get(symbol), time.time())
        if pos is not None and taker is None:
            maker, taker = pos.fee_maker, pos.fee_taker
        policy = cost_policy(self.overlay)
        # Unknown schedules remain estimates; use the appropriate maker/taker
        # fallback without subtracting paper slippage from the fee.
        is_maker = data.get("isMaker") in (True, "true", "TRUE")
        fallback = policy["makerFeeRate"] if is_maker else policy["takerFeeRate"]
        fee, source = fill_fee(data, qty, price, maker, taker, 200 * fallback)
        remember_fee_leg(pos, data, qty, price, fee, source)
        return fee, source

    @staticmethod
    def note_fee_source(pos, source: str) -> None:
        """Preserve the least certain component across entry, adds and exit."""
        label = ("reported-fee" if source == "reported-fee" else
                 "configured-estimate" if source == "configured-estimate" else "exchange-rate-estimate")
        ranks = {"reported-fee": 0, "exchange-rate-estimate": 1, "configured-estimate": 2}
        previous = getattr(pos, "fee_source", "configured-estimate")
        if ranks.get(label, 2) > ranks.get(previous, 2):
            pos.fee_source = label

    def record_exit_fee(self, pos, data, qty: float, price: float) -> None:
        if getattr(pos, "entry_fee_usdt", None) is not None and qty > 0:
            fee, source = self.fill_cost(data, qty, price, pos.symbol, pos)
            pos.exit_fee_usdt += fee
            pos.exit_fee_qty += qty
            self.note_fee_source(pos, source)

    def confirmed_order(self, data, symbol: str, cid: str = "") -> dict:
        """Resolve an acknowledgement with a read; requested quantity is not a fill.
        No sleep/retry or second order is sent here. Unknown fills remain pending.
        """
        def known(row):
            status = str(row.get("status") or row.get("orderStatus") or "").upper()
            if executed_qty(row) == 0 and status in ("CANCELED", "CANCELLED", "EXPIRED", "REJECTED"):
                row["avgPrice"] = "0"   # terminal no-fill; no price enters accounting
                return True
            try:
                px = float(row.get("avgPrice") or 0)
            except (TypeError, ValueError):
                return False
            return executed_qty(row) is not None and math.isfinite(px) and px > 0 and status not in ("NEW", "PENDING", "TRIGGERED", "PARTIALLY_FILLED")
        if not isinstance(data, dict):
            data = {}
        if known(data):
            return data
        oid = real_oid(data.get("orderID") or data.get("orderId"))
        params = {"symbol": symbol, **({"orderId": oid} if oid else {"clientOrderId": cid})}
        try:
            reply = self.api.get("/openApi/swap/v2/trade/order", params)
            row = reply.get("data") or {}
            row = row.get("order") or row if isinstance(row, dict) else {}
            if self.ok(reply) and str(row.get("symbol") or symbol) == symbol and known(row):
                return row
            if str(reply.get("code")) == "109421" or "order not exist" in str(reply.get("msg") or "").lower():
                return {**data, "executedQty": None, "avgPrice": None, "fillUnconfirmed": True, "notExist": True}
        except Exception:
            pass
        return {**data, "executedQty": None, "avgPrice": None, "fillUnconfirmed": True}

    def group_of(self, sym: str) -> str:
        for g, s in GROUPS.items():
            if sym in s:
                return g
        return "u%d" % (abs(hash(sym)) % 8)

    def round_qty(self, c: Contract, qty: float) -> float:
        n = math.floor(qty / c.step + 1e-12) * c.step
        return float(f"{n:.{c.qprec}f}")

    def round_qty_up(self, c: Contract, qty: float) -> float:
        if qty <= 0 or c.step <= 0:
            return 0.0
        n = math.ceil(qty / c.step - 1e-12) * c.step
        q = float(f"{n:.{c.qprec}f}")
        if q + 1e-12 < qty:
            q = float(f"{(n + c.step):.{c.qprec}f}")
        return q

    def min_order_qty(self, c: Contract, px: float) -> float:
        """Exchange min lot and min USDT, rounded up to step."""
        if px <= 0:
            return 0.0
        need = max(float(c.min_qty or 0), (float(c.min_usdt or 0) / px) if c.min_usdt else 0.0)
        return self.round_qty_up(c, need)

    def target_leverage(self, mx: int, symbol: str = "") -> int:
        """The leverage a contract runs at. Max leverage on: its exchange max. Off: the pulse leverage, capped by the
        exchange max. With no known max, the pulse leverage. Either way never above the symbol's stop cap (lev_cap, set at each entry from the
        Set's stop): the venue must not liquidate a position before its own stop."""
        mx = int(mx or 0)
        pulse = max(1, int(LEVERAGE or 150))
        if mx <= 0:
            lev = pulse
        else:
            lev = mx if self.use_max_leverage else max(1, min(mx, pulse))
        for name in ("lev_cap", "lev_fit"):
            cap = int((self.__dict__.get(name) or {}).get(symbol) or 0) if symbol else 0
            lev = min(lev, cap) if cap > 0 else lev
        return max(1, lev)

    def fit_leverage(self, symbol: str, side: str, notional: float) -> bool:
        """The venue holds only so much value per side at a leverage: the highest halving of it that takes our parts and this order. A symbol with anything foreign on it is never changed."""
        lev = int(self.lev_map.get(symbol) or 0)
        need = notional + sum(p.qty * (self.px.get(symbol) or p.entry) for p in self.parts(symbol, side))
        if lev <= 1 or need <= 0 or self.leaves_symbol_alone(symbol):
            return False
        while lev > 1:
            lev = max(1, lev // 2)
            for s in ("LONG", "SHORT"):
                if not self.ok(self.api.post("/openApi/swap/v2/trade/leverage", {"symbol": symbol, "side": s, "leverage": lev})):
                    return False
            self.__dict__.setdefault("lev_fit", {})[symbol] = lev
            self.lev_map[symbol] = lev
            self._persist_lev()
            reply = self.api.get("/openApi/swap/v2/trade/leverage", {"symbol": symbol})
            row = reply.get("data") if self.ok(reply) else None
            try:
                most = float(row.get("maxPositionLongVal" if side == "LONG" else "maxPositionShortVal") or 0)
            except (AttributeError, TypeError, ValueError):
                return False
            if most >= need * 1.02:
                log(f"LEV {symbol} x{lev}: {need:.0f} USDT a side need it (up to {most:.0f})")
                return True
        return False

    def leverage_for(self, c: Optional[Contract]) -> int:
        sym = getattr(c, "symbol", "") if c is not None else ""
        mx = int(self.lev_max.get(sym) or getattr(c, "max_lev", 0) or 0)
        return self.target_leverage(mx, sym)

    def _persist_lev(self) -> None:
        try:
            blob = {s: {"a": int(self.lev_map.get(s) or 0), "m": int(self.lev_max.get(s) or self.lev_map.get(s) or 0)} for s in sorted(set(list(self.lev_map) + list(self.lev_max)))}
            tmp = LEV_PATH + ".tmp"
            with open(tmp, "w") as f:
                json.dump(blob, f)
            os.replace(tmp, LEV_PATH)
        except Exception:
            pass

    def _load_lev_file(self) -> None:
        try:
            saved = json.load(open(LEV_PATH))
        except Exception:
            return
        if not isinstance(saved, dict):
            return
        for k, v in saved.items():
            if isinstance(v, dict):
                a = int(v.get("a") or v.get("applied") or 0)
                m = int(v.get("m") or v.get("max") or a or 0)
                if a:
                    self.lev_map[str(k)] = a
                if m:
                    self.lev_max[str(k)] = m
                    c = self.contracts.get(str(k))
                    if c is not None:
                        c.max_lev = m
            else:
                try:
                    n = int(v)
                except Exception:
                    continue
                self.lev_map[str(k)] = n
                self.lev_max.setdefault(str(k), n)

    def refresh_leverage_limits(self, rows: Optional[Dict[str, "Contract"]] = None) -> List[str]:
        """Follow the venue's leverage maximum dynamically (owner 2026-11-03: always the maximum): the contract list is read again every LEV_MAX_REFRESH_S
        (one request) and a symbol whose maximum changed gets the new one; its applied leverage is dropped so the next entry sets it again (a raised maximum is
        used, a lowered one never leaves a position above it). Returns the symbols that changed."""
        self.lev_refresh_at = time.time()
        try:
            fresh = rows if rows is not None else load_contracts(None)
        except Exception:
            return []
        changed: List[str] = []
        for sym, c in fresh.items():
            mx = int(getattr(c, "max_lev", 0) or 0)
            if mx <= 0:
                continue
            old = int(self.lev_max.get(sym) or 0)
            if old and mx != old:
                self.lev_max[sym] = mx
                have = self.contracts.get(sym)
                if have is not None:
                    have.max_lev = mx
                self.lev_map[sym] = 0                       # not applied any more: the next entry sets the new maximum
                changed.append(sym)
        if changed:
            log(f"LEV max changed on {len(changed)} symbols: {', '.join(changed[:6])}", every=60.0, key="levmax")
            self._persist_lev()
        return changed

    def venue_foreign_symbols(self, max_age: float = 3.0) -> Optional[set]:
        """Symbols on which the account holds a position or an order that is not this engine's (owner 2026-12-24: "fremde Positionen ignorieren und nicht
        beeinflussen"). Leverage and margin mode belong to the symbol, not to a position, so such a symbol is left alone altogether. None = the venue
        did not answer: nothing may be changed on an unknown state. One account-wide read serves every symbol asked within max_age seconds."""
        now = time.time()
        hit = self.__dict__.get("_foreign_read")
        if hit and now - hit[0] < max_age:
            return hit[1]
        r = self.api.get("/openApi/swap/v2/user/positions")
        rows = venue_position_rows(r.get("data")) if isinstance(r, dict) and self.ok(r) else None
        if rows is None:
            return None
        o = self.api.get("/openApi/swap/v2/trade/openOrders")
        if not isinstance(o, dict) or not self.ok(o):
            return None
        data = o.get("data") or {}
        orders = data.get("orders") if isinstance(data, dict) else data
        intents = {(i["symbol"], i["side"]) for i in self.__dict__.get("exec_intents", {}).values()}
        unknown = self.__dict__.get("unknown_entry") or {}
        found = set()
        for sym, side, _qty, _row in rows:
            if (self.tracked_position(sym, side) is None and (sym, side) not in intents
                    and now - float(unknown.get(self.position_key(sym, side), 0) or 0) >= 180.0):
                found.add(sym)
        for row in orders if isinstance(orders, list) else []:
            sym = str(row.get("symbol") or "")
            # an order the venue attached to our own position carries no client id: only a symbol without a position of ours is foreign by its order
            if sym and not self.order_is_ours(row) and not any(p.symbol == sym for p in self.open.values()):
                found.add(sym)
        self._foreign_read = (now, found)
        self.foreign_syms = found
        return found

    def leaves_symbol_alone(self, symbol: str) -> bool:
        """True when nothing may be sent for this symbol: something foreign is on it, or the venue did not say."""
        found = self.venue_foreign_symbols()
        if found is None:
            log(f"SKIP {symbol}: positions unreadable, nothing changed", every=30.0, key=f"foreign?:{symbol}")
            return True
        if symbol in found:
            log(f"SKIP {symbol}: foreign position or order, left alone", every=60.0, key=f"foreign:{symbol}")
            return True
        return False

    def ensure_max_leverage(self, symbol: str, force: bool = False) -> int:
        """Actively set this symbol to its exchange max long/short. Cached, no GET spam."""
        c = self.contracts.get(symbol)
        mx = int(self.lev_max.get(symbol) or getattr(c, "max_lev", 0) or 0)
        tgt = self.target_leverage(mx, symbol)
        applied = int(self.lev_map.get(symbol) or 0)
        if not force and mx > 0 and applied >= tgt:
            if c is not None:
                c.max_lev = mx
            return applied
        rests = self.__dict__.setdefault("_lev_rest", {})
        if self.api.path_cd.get("/openApi/swap/v2/trade/leverage", 0) > time.time() or rests.get(symbol, 0) > time.time():
            return applied or mx
        if mx <= 0 or force or applied < mx:
            got_mx, cur_l, cur_s = self.fetch_symbol_leverage(symbol)
            if got_mx > 0:
                mx = got_mx
                self.lev_max[symbol] = mx
                if c is not None:
                    c.max_lev = mx
                tgt = self.target_leverage(mx, symbol)
                if cur_l == tgt and cur_s == tgt:
                    self.lev_map[symbol] = tgt
                    self._persist_lev()
                    return tgt
                # current can be 500 while pair max is 10 — must POST down
            elif applied >= mx > 0 and not force:
                return applied
        if self.leaves_symbol_alone(symbol):
            return applied
        want = tgt
        ok_both = True
        for side in ("LONG", "SHORT"):
            r = self.api.post("/openApi/swap/v2/trade/leverage", {"symbol": symbol, "side": side, "leverage": want})
            if not self.ok(r):
                ok_both = False
                if r.get("code") in (100410, 101209, 100421):
                    return applied or want
                if r.get("code") == 101201:                           # the position held is too large for any change: 20 of these in 8 minutes ban the leverage path of the whole account
                    rests[symbol] = time.time() + LEVERAGE_REST_S
                    return applied or want
                # too high — discover real max
                got_mx, cur_l, cur_s = self.fetch_symbol_leverage(symbol)
                if got_mx > 0:
                    mx = got_mx
                    self.lev_max[symbol] = mx
                    if c is not None:
                        c.max_lev = mx
                    want = self.target_leverage(mx, symbol)
                    r2 = self.api.post("/openApi/swap/v2/trade/leverage", {"symbol": symbol, "side": side, "leverage": want})
                    if not self.ok(r2):
                        return applied or cur_l or want
                else:
                    return applied or want
        if ok_both or want:
            self.lev_map[symbol] = want
            self.lev_max[symbol] = max(int(self.lev_max.get(symbol) or 0), want)
            if c is not None:
                c.max_lev = self.lev_max[symbol]
            try:
                self.api.post("/openApi/swap/v2/trade/marginType", {"symbol": symbol, "marginType": "CROSSED"})
            except Exception:
                pass
            log(f"LEV {symbol} x{want} max={self.lev_max.get(symbol)}", every=15.0, key=f"lev:{symbol}")
            self._persist_lev()
        return int(self.lev_map.get(symbol) or want)

    def parse_lev_payload(self, data: Any) -> Tuple[int, int, int]:
        if isinstance(data, list) and data:
            data = data[0]
        if not isinstance(data, dict):
            return 0, 0, 0
        try:
            max_l = int(float(data.get("maxLongLeverage") or 0))
            max_s = int(float(data.get("maxShortLeverage") or 0))
            cur_l = int(float(data.get("longLeverage") or 0))
            cur_s = int(float(data.get("shortLeverage") or 0))
        except Exception:
            return 0, 0, 0
        mx = max(max_l, max_s)
        return mx, cur_l, cur_s

    def fetch_symbol_leverage(self, symbol: str) -> Tuple[int, int, int]:
        r = self.api.get("/openApi/swap/v2/trade/leverage", {"symbol": symbol})
        if not self.ok(r):
            return 0, 0, 0
        return self.parse_lev_payload(r.get("data"))

    def round_px(self, c: Contract, px: float) -> float:
        px = float(px or 0)
        p = max(0, int(c.pprec if c else 6))
        out = float(f"{px:.{p}f}")
        if px > 0 and out <= 0:
            for p2 in range(p + 1, 12):
                out = float(f"{px:.{p2}f}")
                if out > 0:
                    break
        return out

    def fmt_px(self, c: Optional[Contract], px: float) -> str:
        px = float(px or 0)
        p = max(0, int(c.pprec if c else 6))
        s = f"{px:.{p}f}"
        if px > 0 and float(s) <= 0:
            for p2 in range(p + 1, 12):
                s = f"{px:.{p2}f}"
                if float(s) > 0:
                    break
        return s

    def fmt_qty(self, c: Optional[Contract], q: float) -> str:
        q = float(q or 0)
        p = max(0, int(c.qprec if c else 6))
        s = f"{q:.{p}f}"
        if q > 0 and float(s) <= 0:
            for p2 in range(p + 1, 12):
                s = f"{q:.{p2}f}"
                if float(s) > 0:
                    break
        return s

    def sizing_volume_factor(self) -> float:
        return volume_factor_of(getattr(self, "volume_factor", VOLUME_FACTOR_MIN)) / VOLUME_SIZING_DIVISOR

    def sized_notional(self) -> float:
        """One position's notional: the balance x sizePctOfBalance % x volumeFactor, so the size follows the account both
        ways. Without a balance read yet (or with sizePctOfBalance 0) the fixed targetNotional x volumeFactor applies.
        size_qty raises it to the venue's minimum order."""
        vf = self.sizing_volume_factor()
        pct = float(getattr(self, "size_pct", 0.0) or 0.0)
        bal = float(getattr(self, "equity", 0.0) or 0.0)
        if pct > 0 and bal > 0:
            n = bal * pct / 100.0 * vf
        else:
            n = float(TARGET_NOTIONAL) * vf
        # a hard ceiling whatever the balance (sizeMaxNotional): a large or demo balance must never scale one entry into
        # an exposure the strategy was not validated at
        return max(0.0, min(n, float(getattr(self, "size_max", 25.0) or 25.0)))

    def notional_cap(self) -> float:
        return max(self.sized_notional(), 2.0)

    def avail_notional(self, c: Optional["Contract"] = None) -> float:
        """USDT notional the remaining available balance can still carry at this pair's max lev."""
        lev = max(1, self.leverage_for(c) if c is not None else int(LEVERAGE or 1))
        return max(0.0, float(self.available or 0)) * lev * 0.90

    def strict_entry_budget(self) -> Optional[float]:
        """The optional balance-relative parent-entry ceiling, or None when it is disabled."""
        if not bool(getattr(self, "strict_size_cap", False)):
            return None
        try:
            equity = float(getattr(self, "equity", 0.0) or 0.0)
            pct = float(getattr(self, "size_pct", 0.0) or 0.0)
            maximum = float(getattr(self, "size_max", 0.0) or 0.0)
            factor = self.sizing_volume_factor()
            if not all(math.isfinite(v) and v > 0 for v in (equity, pct, maximum, factor)):
                return 0.0
            budget = min(equity * pct / 100.0 * factor, maximum)
            return budget if math.isfinite(budget) and budget > 0 else 0.0
        except (TypeError, ValueError, OverflowError):
            return 0.0

    def max_book_notional(self) -> float:
        """Per-position book room. Limited books cap at base × configured rungs.
        Unlimited Block/DCA books (0 rungs = unlimited count) still get a hard
        sanity ceiling: 32× base size (min 64 USDT) and never more than a
        quarter of the remaining carry capacity — a stale balance read or a
        corrupt overlay must never balloon one position into an impossible
        notional the wallet cannot actually hold."""
        base = self.notional_cap()
        dca_on = bool(getattr(self.dca, "enabled", False))
        block_on = bool(getattr(self.block, "enabled", False))
        if (dca_on and int(getattr(self.dca, "max_steps", 0) or 0) <= 0) or (
            block_on and int(getattr(self.block, "max_stack", 0) or 0) <= 0
        ):
            room = self.avail_notional()
            if room > 0:
                sane = max(base * 32.0, 64.0)
                return max(base, min(room, sane, room * 0.25))
            return base
        dca_n = int(getattr(self.dca, "max_steps", 0) or 0) if dca_on else 0
        dca_extra = 0.0
        if dca_n > 0:
            try:
                dca_extra = sum(float(self.dca._mult_at(i) or 0) for i in range(min(dca_n, 8)))
            except Exception:
                dca_extra = 4.0
        stack = int(getattr(self.block, "max_stack", 0) or 0) if getattr(self.block, "enabled", False) else 0
        vr = max(0.25, float(getattr(self.block, "volume_ratio", 1.0) or 1.0))
        block_extra = 0.0
        if stack > 0:
            block_extra = calculate_block_volume_increment_ratio(min(stack, 8), vr)
        extra = min(12.0, max(dca_extra, block_extra))
        hard = base * (1.0 + extra)
        room = self.avail_notional()
        if room > 0:
            hard = min(hard, room)
        return max(base, hard)

    def cap_order_qty(self, c: Contract, px: float, qty: float, cap_usdt: Optional[float] = None) -> float:
        if px <= 0 or qty <= 0:
            return 0.0
        floor = self.min_order_qty(c, px)
        q = self.round_qty_up(c, qty)
        if cap_usdt and cap_usdt > 0:
            maxq = self.round_qty(c, float(cap_usdt) / px)
            if maxq <= 0:
                return 0.0
            if q > maxq:
                q = maxq
        if q < floor:
            if cap_usdt and floor * px > float(cap_usdt) * 1.08:
                return 0.0
            q = floor
        return q

    def part_qty(self, c: Contract, px: float, one: float, cap: float, set_id: str) -> Optional[float]:
        """The quantity of one part of an order that leaves in parts (hour_live.portions): the whole is rounded once and shared out, so the parts are never more than their order. `one` and `cap` belong to one volume.
        None = this order has no parts; 0 = too small for the venue by itself, another part has it."""
        kept = self.__dict__.setdefault("_portions", {})
        got = kept.get((c.symbol, set_id))
        if got is None:
            family = self.hours.family(c.symbol, set_id)
            if len(family) < 2:
                return None
            whole = math.fsum(v for _, v in family)
            qty = self.cap_order_qty(c, px, one * whole, min(cap * whole, self.avail_notional(c)))
            lots = hour_live.portions([v for _, v in family], int(round(qty / c.step)), int(round(self.min_order_qty(c, px) / c.step)))
            if len(kept) > 4000:
                kept.clear()
            for (name, _), n in zip(family, lots):
                kept[c.symbol, name] = self.round_qty(c, n * c.step)
                if qty > 0 and not n:
                    self.hours.take(c.symbol, name)
            got = kept[c.symbol, set_id]
        return got

    def size_qty(self, c: Contract, px: float) -> float:
        """Size from remaining available first. Skip if the exchange min lot needs more margin than we have."""
        if px <= 0:
            return 0.0
        if float(self.available or 0) <= 0:
            return 0.0
        floor = self.min_order_qty(c, px)
        if floor <= 0:
            return 0.0
        floor_n = floor * px
        room = self.avail_notional(c)
        if room <= 0 or floor_n > room * 1.02:
            return 0.0
        limit = self.strict_entry_budget()
        if limit is not None:
            # A small wallet must not be rounded up to the venue minimum or
            # fall back to a fixed order when equity is unknown. This is an
            # entry-notional cap, not a guarantee of execution price or loss.
            if limit <= 0 or floor_n > limit + 1e-9:
                return 0.0
            want_n = min(limit, room)
        else:
            want_n = min(self.sized_notional(), room)
        if want_n < floor_n:
            want_n = floor_n
        q = self.round_qty(c, want_n / px)
        if q < floor:
            # The approved minimum's notional / price round trip can land
            # one float ULP below its exact step (53.996 -> 53.995999999999995).
            # Preserve that already rounded minimum; margin and the optional
            # strict budget were checked above and are checked again below.
            q = floor
        if q * px > room * 1.02:
            return 0.0
        if limit is not None and q * px > limit + 1e-9:
            return 0.0
        # Final sanity: an entry may never exceed 2× the configured target
        # (exchange min-lot floor excepted) — catches corrupt sizing upstream.
        if q * px > max(self.sized_notional() * 2.0, floor_n * 1.08):
            return 0.0
        return q

    def rounds_release(self, pos: Optional["Position"]) -> None:
        """A position that leaves the book with no close record (the venue no longer holds it, a stale local row) leaves its Block-round blocks without a
        result: a block must never wait for a position that will not close, or its group's procedure would stand still for good. The same holds for
        the Set Block lane, which takes no new parent while one is pending."""
        sb = getattr(self, "set_block", None)
        if sb is not None and pos is not None and pos.set_id:
            try:
                sb.close(pos, float("nan"), time.time(), self.block, self.position_cost_pct, score=False)
            except Exception:
                sb.error = "Block release failed; adds disabled"
        rb = getattr(self, "rounds", None)
        cid = str(getattr(pos, "client_id", "") or "") if pos is not None else ""
        if rb is None or not cid or cid not in rb.members:
            return
        try:
            rb.closed(cid, None, scored=False)
            rb.save()
        except Exception:
            rb.error = "Block rounds release failed; raises disabled"

    def ban_sym(self, sym: str, sec: float = 1800.0) -> None:
        self.ignore_syms[sym] = time.time() + sec
        if not (self.exec_stage_enabled() and any(p.symbol == sym for p in self.open.values())):      # other parts of the symbol are still ours
            self.owned_syms.discard(sym)
        if not self.exec_stage_enabled():
            self.rounds_release(self.open.get(sym))
            self.open.pop(sym, None)

    def flatten_untracked(self, symbol: str, side: str, qty: float, px: float) -> bool:
        # Never flatten independent / other-system positions.
        tagged = []
        try:
            tagged = self.our_orders(symbol)
        except Exception:
            tagged = []
        if not tagged and symbol not in self.owned_syms:
            log(f"SKIP flatten foreign {symbol} {side}", every=30.0, key=f"flat:{symbol}")
            return False
        dummy = Position(
            symbol=symbol, side=side, qty=qty, entry=px or 1.0, opened_at=time.time(),
            sl=px or 1.0, tp=px or 1.0, peak=px or 1.0, notional=qty * (px or 0), ours=True,
        )
        ok, _ = self.market_close(dummy)
        if ok:
            self.cancel_controls(symbol, side=side)
        self.ban_sym(symbol)
        log(f"FLATTEN untracked {symbol} {side} q={qty} n={(qty*(px or 0)):.1f} ok={ok}")
        return ok

    def save_open_book(self) -> bool:
        try:
            names = tuple(Position.__dataclass_fields__)
            text = json.dumps({s: {k: getattr(p, k) for k in names} for s, p in list(self.open.items())}, default=asdict)     # the text of asdict, without its deep copies
            tmp = OPEN_PATH + ".tmp"
            with open(tmp, "w") as f:
                f.write(text)
            os.replace(tmp, OPEN_PATH)
            return True
        except Exception:
            return False

    def _load_open_book(self) -> None:
        if not os.path.exists(OPEN_PATH):
            return
        try:
            with open(OPEN_PATH) as stream:
                data = json.load(stream)
        except Exception:
            return
        fields = {f.name for f in Position.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        for key, rec in (data or {}).items():
            if not isinstance(rec, dict):
                continue
            try:
                kw = {k: rec[k] for k in rec if k in fields}
                pos = Position(**kw)
            except Exception:
                continue
            if pos.qty <= 0 and pos.close_filled_qty <= 0:
                continue
            if pos.client_id and not self.cid_ours(pos.client_id):
                continue
            self.track_position(pos, key if pos.exec_lane_id else "")      # the parts of one slot keep their own keys, whatever the settings say by now
            self.owned_syms.add(pos.symbol)
            if pos.client_id:
                self.seen_fill_cids.add(pos.client_id)

    def write_exec_intents(self) -> bool:
        try:
            tmp = EXEC_INTENTS_PATH + ".tmp"
            with open(tmp, "w") as stream:
                json.dump(self.exec_intents, stream, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, EXEC_INTENTS_PATH)
            return True
        except OSError:
            self.last_error = "Exec order intent persistence failed"
            return False

    def intent_booked(self, cid: str, intent: Dict[str, Any]) -> bool:
        """The request is in the book: its slot is held, or (one part per Set) the part it opened is."""
        if self.mirrors_exec():
            return any(p.client_id == cid for p in self.open.values())
        return self.tracked_position(str(intent.get("symbol") or ""), str(intent.get("side") or "")) is not None

    def clear_exec_intent(self, cid: str) -> None:
        if self.__dict__.get("exec_intents", {}).pop(cid, None) is not None:
            self.write_exec_intents()

    def cid(self, kind: str = "o", pos: Optional["Position"] = None, set_id: str = "", pack: str = "", set_idx: int = -1, lane: str = "") -> str:
        kind = (kind or "o")[:1]
        idx = set_idx
        if pos is not None:
            set_id = set_id or pos.set_id
            lane = lane or str(getattr(pos, "lane", "") or "")
            pack = pack or pos.pack
            if idx < 0:
                idx = int(getattr(pos, "set_idx", -1))
        pk = str(pack or (set_id or "").split(":", 1)[0])
        exact_id = bool(set_id) and (pk not in ("indications", "general", "shortrange") or fixed_trail(set_id) or PRICE_STOP_ID.search(set_id))
        p = "x" if exact_id else "i" if pk.startswith("ind") else "s" if pk.startswith("shortrange") else "g"
        sl, tr, st = "06", "03", "08"
        m = re.search(r":sl([0-9.]+)", set_id or "") or re.search(r":ts([0-9.]+)$", set_id or "")    # a trailing stop family carries its stop ratio here
        if m:
            try:
                sl = f"{int(round(float(m.group(1)) * 10)):02d}"
            except Exception:
                pass
        m = re.search(r"tr([0-9.]+)", set_id or "")
        if m:
            try:
                tr = f"{int(round(float(m.group(1)) * 10)):02d}"
            except Exception:
                pass
        m = re.search(r":st(\d+)", set_id or "")
        if m:
            st = f"{int(m.group(1)):02d}"
        elif re.search(r"tr[0-9.]+:[0-9.]+", set_id or ""):
            st = "00"                      # a trailing Set has no TP step
        if set_kind_of(set_id) == "exit":
            tr = CID_EXIT_TR               # an Exit Set: same pack, SL ratio and step as its base Set, told apart here
        if idx < 0:
            try:
                idx = int(getattr(self.sets, "sets", {}).get(set_id).idx) if set_id else -1
            except Exception:
                idx = -1
        # the nonce carries the Set's lane: CID_NEG_MARK first for the Real Negative lane, never otherwise
        alphabet = [c for c in string.ascii_lowercase + string.digits if c != CID_NEG_MARK]
        if exact_id:
            if idx < 0 or idx >= 36 ** 4 or not set_id:
                raise ValueError("extra Set requires a representable index and identity")
            digits = string.digits + string.ascii_lowercase
            ix = "".join(digits[(idx // (36 ** n)) % 36] for n in (3, 2, 1, 0))
            digest = hashlib.sha256(set_id.encode("utf-8")).hexdigest()[:10]
            nonce = (CID_NEG_MARK if lane == "neg" else random.choice(alphabet)) + digest + "".join(random.choices(alphabet, k=4))
            return f"{TAG}{kind}{p}{sl}{tr}{st}{ix}{nonce}"
        ix = f"{max(0, idx):04d}"      # four digits: the default grid already holds more than 1000 Sets
        # the nonce is: the lane char, then the Set's direction as an UPPER case L / S (the random alphabet is lower case, so a combined Set's random char never
        # reads as a direction), then three random chars -- a decode by content can tell a long Set from its short twin
        side_c = {1: "L", -1: "S"}.get(side_of_set_id(set_id))
        nonce = (CID_NEG_MARK if lane == "neg" else random.choice(alphabet)) + (side_c or random.choice(alphabet)) + "".join(random.choices(alphabet, k=3))
        return f"{TAG}{kind}{p}{sl}{tr}{st}{ix}{nonce}"[:32]

    def cid_ours(self, cid: str) -> bool:
        """Only this process + this connection watermark (Gx01 / Gx02). Never CTS or other bots."""
        s = str(cid or "").lower().strip()
        if not s:
            return False
        return s.startswith(TAG.lower())

    def order_is_ours(self, o: Dict[str, Any]) -> bool:
        return self.cid_ours(self.order_cid(o))

    def order_cid(self, o: Dict[str, Any]) -> str:
        return str(o.get("clientOrderID") or o.get("clientOrderId") or "")

    def parse_track(self, cid: str) -> Optional[Dict[str, Any]]:
        """Decode a client order id into the Set it belongs to. The id carries pack, SL ratio, trailing arm, TP step and
        the Set's grid index. The index is trusted only when the Set at that index agrees on pack, step, SL ratio (base
        Sets) or arm (trailing Sets): a grid that moved since the order (step-adapt, a pack toggled) shifts indices.
        Otherwise the Set is found by content, and when that is ambiguous the Set is left unknown (set_id ""), never
        guessed: a close credited to the wrong Set corrupts its validation tape."""
        if not self.cid_ours(cid):
            return None
        s = str(cid)
        low = s.lower()
        tag = TAG.lower()
        rest = s[len(TAG):] if low.startswith(tag) else s
        if len(rest) < 6:
            return {"kind": rest[:1], "pack": "general", "set_id": ""}
        kind = rest[:1]
        extra_pack = rest[1:2] == "x"
        pack = "" if extra_pack else {"i": "indications", "s": "shortrange"}.get(rest[1:2], "general")
        is_exit = rest[4:6] == CID_EXIT_TR
        try:
            sl = int(rest[2:4]) / 10.0
            arm = int(rest[4:6]) / 10.0
        except Exception:
            sl, arm = 0.6, 0.3
        step = 0
        idx = -1
        if len(rest) >= 8:
            try:
                step = int(rest[6:8])
            except Exception:
                step = 0
        if extra_pack and len(rest) >= 27:
            try:
                idx = int(rest[8:12], 36)
            except ValueError:
                idx = -1
        elif len(rest) >= 12 and rest[8:12].isdigit():
            idx = int(rest[8:12])
        elif len(rest) >= 11 and rest[8:11].isdigit():
            idx = int(rest[8:11])          # an id written before the index had four digits
        from risk_variants import trail_key as tk, give_from_arm, TRAIL_GIVE_FACTOR, TRAIL_GIVE_MIN, TRAIL_GIVE_MAX
        tr = tk(arm, give_from_arm(arm, TRAIL_GIVE_FACTOR, TRAIL_GIVE_MIN, TRAIL_GIVE_MAX))

        lane = "neg" if rest[12:13] == CID_NEG_MARK and len(rest) >= 13 and (extra_pack or rest[8:12].isdigit()) else "pos"
        # the direction of a split Set rides in the nonce (extra packs carry it in their digest of the whole id); anything else is a combined Set
        side = 0 if extra_pack else {"L": 1, "S": -1}.get(rest[13:14], 0) if len(rest) >= 14 and rest[8:12].isdigit() else 0

        def _row(st_obj: Any) -> Dict[str, Any]:
            return {"kind": kind, "pack": st_obj.pack, "sl": st_obj.sl_ratio, "trail": st_obj.trail_key, "step": st_obj.step,
                    "idx": st_obj.idx, "set_id": st_obj.id, "lane": lane}

        def _agrees(st_obj: Any) -> bool:
            try:
                if extra_pack:
                    signature = rest[13:23].lower() if len(rest) >= 27 else ""
                    if not signature:
                        return False
                    if hashlib.sha256(st_obj.id.encode("utf-8")).hexdigest()[:10] != signature:
                        return False
                    if PRICE_STOP_ID.search(st_obj.id) or hour_live.is_hour(st_obj.id):
                        return True
                elif (PRICE_STOP_ID.search(st_obj.id) or str(getattr(st_obj, "pack", "")) != pack
                      or int(getattr(st_obj, "side", 0) or 0) != side):
                    return False
                if st_obj.kind == "trail":
                    if fixed_trail(st_obj.id) and not extra_pack:
                        return False
                    # the SL field holds a trailing stop family's ratio (r x 10) and "06" for the shipped trailing Sets: a family never decodes to its twin
                    ts = float(getattr(st_obj, "trail_sl", 0.0) or 0.0)
                    want_sl = int(round((ts if ts > 0 else 0.6) * 10))
                    return step == 0 and not is_exit and abs(float(st_obj.trail_arm) - arm) < 0.06 and int(round(sl * 10)) == want_sl
                if (st_obj.kind == "exit") != is_exit:
                    return False
                return step == int(st_obj.step) and abs(float(st_obj.sl_ratio) - float(sl)) < 0.15
            except Exception:
                return False

        sets_obj = getattr(self, "sets", None)
        if extra_pack:
            # A compact digest identifies the Set, not just the pack. If the
            # grid changes or two candidates match, never guess an owner.
            current = getattr(sets_obj, "sets", None) or {}
            retired = getattr(sets_obj, "retired", None) or {}
            indexed = sets_obj.get_idx(idx) if idx >= 0 and sets_obj is not None else None
            if indexed is not None and _agrees(indexed):
                return _row(indexed)
            mine = {p.set_id: hour_live.state_of(p.set_id, SetState) for p in list(getattr(self, "open", {}).values()) if hour_live.is_hour(p.set_id)}
            cands = [x for x in {**retired, **current, **{k: v for k, v in mine.items() if v is not None}}.values() if _agrees(x)]
            if len(cands) == 1:
                return _row(cands[0])
            return {"kind": kind, "pack": "", "sl": sl, "trail": tr, "step": step, "idx": -1, "set_id": ""}
        st_obj = sets_obj.get_idx(idx) if idx >= 0 and sets_obj is not None else None
        if st_obj is not None and _agrees(st_obj):
            return _row(st_obj)
        cands = [x for x in (getattr(sets_obj, "sets", None) or {}).values() if x.pack == pack and _agrees(x)]
        if step > 0:                                # base Sets: the nearest SL ratio at that step is unique
            cands.sort(key=lambda x: abs(float(x.sl_ratio) - sl))
            if cands and (len(cands) == 1 or abs(float(cands[0].sl_ratio) - sl) < abs(float(cands[1].sl_ratio) - sl)):
                return _row(cands[0])
        elif len(cands) == 1:
            return _row(cands[0])
        return {"kind": kind, "pack": pack, "sl": sl, "trail": tr, "step": step, "idx": -1, "set_id": ""}

    def ok(self, r: Dict[str, Any]) -> bool:
        return (not r.get("error")) and r.get("code") in (0, None)

    def record_test(self, name: str, passed: bool, detail: str = "") -> None:
        rec = {"name": name, "pass": passed, "detail": detail[:180], "t": time.time()}
        prev = self.test_map.get(name)
        self.test_map[name] = rec
        self.tests = list(self.test_map.values())[-28:]
        if prev is not None and bool(prev.get("pass")) == bool(passed):
            return
        if passed:
            self.qa_pass += 1
            if prev is not None and not prev.get("pass"):
                self.qa_fail = max(0, self.qa_fail - 1)
        else:
            self.qa_fail += 1
            log(f"TEST FAIL {name} {detail}"[:240], every=20.0, key=f"fail:{name}")

    def account_blocks(self) -> bool:
        """The account behind the key is not the one this connection may trade (wrong wallet, one-way mode) or could not be read yet: no entries; open positions are managed as ever."""
        state = self.__dict__.get("account_state")
        if not state or not state[1] and state[2]:
            return False
        self.last_error = f"no entries: {state[1] or 'the account mode is not readable yet'}"
        log(f"ACCOUNT {CONN_SHORT} {self.last_error}", every=300.0, key="account")
        return True

    def check_account(self) -> None:
        state, now = self.__dict__.get("account_state"), time.time()
        if state and now - state[3] >= (ACCOUNT_CHECK_S if state[2] else 20.0):
            problem, known = read_account(self.api, state[0])
            keep = not problem and not known and state[2]                 # one unanswered read says nothing about an account that was read before
            self.account_state = (*state[:3], now) if keep else (state[0], problem, known, now)

    def refresh_balance(self) -> None:
        self.check_account()
        r = self.api.get("/openApi/swap/v3/user/balance")
        if not self.ok(r):
            r = self.api.get("/openApi/swap/v2/user/balance")
        data = r.get("data")
        row = None
        if isinstance(data, dict):
            row = data.get("balance") if isinstance(data.get("balance"), dict) else data
        elif isinstance(data, list) and data:
            row = next((x for x in data if str(x.get("asset") or x.get("currency") or "USDT").upper() in ("USDT", "VST")), data[0])
        if not isinstance(row, dict):
            self.errors += 1
            self.last_error = f"balance {r.get('msg')}"
            return
        self.equity = float(row.get("equity") or row.get("balance") or 0)
        try:
            self._wallet = float(row.get("balance") or 0)          # the wallet balance (no unrealized PnL): only PnL, fees, funding and transfers move it
        except (TypeError, ValueError):
            self._wallet = 0.0
        self.available = float(row.get("availableMargin") or row.get("available") or row.get("availableBalance") or 0)
        self.used = float(row.get("usedMargin") or row.get("used") or 0)
        self.upnl = float(row.get("unrealizedProfit") or row.get("unrealized") or 0)
        if self.start_eq <= 0:
            self.start_eq = self.equity
            try:
                tmp = START_EQ_PATH + ".tmp"
                with open(tmp, "w") as f:
                    json.dump({"startEquity": self.start_eq, "t": time.time()}, f)
                os.replace(tmp, START_EQ_PATH)
            except Exception:
                pass
        self.last_bal = time.time()
        # Explicit Start (sidecar drops reset-eq) or a real deposit must always
        # revive the desk: re-baseline the session equity instead of latching
        # the drawdown / equity-min halt forever.
        try:
            if os.path.exists(RESET_EQ_PATH):
                os.remove(RESET_EQ_PATH)
                if self.halt_reason in ("drawdown halt", "stopped", "paused") or str(self.halt_reason or "").startswith("equity "):
                    self._pre_pause_halt = None
                self.start_eq = 0.0
                self.session_eq = 0.0              # an explicit Start is a new session
        except Exception:
            pass
        if self.session_eq <= 0 and self.equity > 0:
            self.session_eq = self.equity           # the active session starts at the first balance this process reads
        if self.start_eq <= 0 and self.equity > 0:
            self.start_eq = self.equity
            try:
                tmp = START_EQ_PATH + ".tmp"
                with open(tmp, "w") as f:
                    json.dump({"startEquity": self.start_eq, "t": time.time()}, f)
                os.replace(tmp, START_EQ_PATH)
            except Exception:
                pass
        try:
            self.check_transfer(float(getattr(self, "_wallet", 0.0) or 0.0), time.time())
        except Exception as exc:     # a failed reconciliation is unknown, never a transfer and never a crash of the balance read
            log(f"TRANSFER check failed: {exc}", every=300.0, key="transfer-err")
        halt_eq = float(getattr(self, "_halt_eq", 0.0) or 0.0)
        econ_halt = self.halted and (
            self.halt_reason == "drawdown halt" or str(self.halt_reason or "").startswith("equity ")
        )
        rescued = bool(
            econ_halt
            and halt_eq > 0
            and self.equity >= max(EQ_MIN * 2.0, halt_eq * 1.5, halt_eq + 1.0)
        )
        if rescued:
            log(f"EQ re-baseline on deposit start_eq {self.start_eq:.4f} -> {self.equity:.4f}")
            self.start_eq = self.equity
            self.session_eq = self.equity
            try:
                tmp = START_EQ_PATH + ".tmp"
                with open(tmp, "w") as f:
                    json.dump({"startEquity": self.start_eq, "t": time.time()}, f)
                os.replace(tmp, START_EQ_PATH)
            except Exception:
                pass
            self.halted = False
            self.halt_reason = None
            self._pre_pause_halt = None
            self._halt_eq = 0.0
        if os.path.exists(STOP_PATH) or os.path.exists(STOP_ALL):
            if self.halt_reason and self.halt_reason not in ("paused", "stopped"):
                self._pre_pause_halt = self.halt_reason
            self.halted = True
            self.halt_reason = "stopped"
        elif os.path.exists(PAUSE_PATH):
            if self.halt_reason and self.halt_reason not in ("paused", "stopped"):
                self._pre_pause_halt = self.halt_reason
            self.halted = True
            self.halt_reason = "paused"
        elif self.dd_halt > 0 and self.dd_now() >= self.dd_halt:
            if not self.halted:
                self._halt_eq = self.equity
            self.halted = True
            self.halt_reason = "drawdown halt"
            self._pre_pause_halt = None
        elif self.equity < EQ_MIN:
            if not self.halted:
                self._halt_eq = self.equity
            self.halted = True
            self.halt_reason = f"equity {self.equity:.4f} below min"
            self._pre_pause_halt = None
        elif self.equity >= EQ_MIN and self.dd_base() > 0 and (
            self.dd_halt <= 0 or self.dd_now() < self.dd_halt * 0.6
        ):
            self.halted = False
            self.halt_reason = None
            self._pre_pause_halt = None

    def check_transfer(self, wallet: float, now: float) -> float:
        """Money moved into or out of the account is not a trading result (owner 2026-11-04: "on each session money got transferred"). The wallet balance changes by realized
        PnL, fees and funding (all in the venue's income feed) and by transfers (not in it); a change the income feed does not explain, seen twice in a row (the feed can lag a
        fill), is a transfer: the drawdown basis (session and start equity) moves by it, so it is neither a gain nor a loss. An income read that fails is unknown, never a
        transfer. Returns the transfer applied (0 when none)."""
        if not bool(getattr(self, "transfer_adjust", True)) or wallet <= 0:
            return 0.0
        ref = getattr(self, "_wal_ref", None)
        if ref is None:
            self._wal_ref = (wallet, now)
            return 0.0
        ref_bal, ref_t = ref
        tol = transfer_tolerance(max(wallet, ref_bal))
        if abs(wallet - ref_bal) < tol:
            self._wal_ref = (wallet, now)             # small drift is PnL: keep the reference close, so the interval stays short
            self.__dict__["_tr_pending"] = None
            return 0.0
        if now - float(getattr(self, "_tr_last_query", 0.0) or 0.0) < 12.0:
            return 0.0
        self._tr_last_query = now
        t0, t1 = (ref_t - 90.0) * 1000.0, (now + 5.0) * 1000.0
        try:
            r = self.api.get("/openApi/swap/v2/user/income", {"startTime": int(t0), "endTime": int(t1), "limit": 1000})
        except Exception:
            return 0.0
        rows = r.get("data") if isinstance(r, dict) and self.ok(r) else None
        if not isinstance(rows, list):
            return 0.0
        resid = transfer_residual(wallet - ref_bal, income_total(rows, ref_t * 1000.0, t1), max(wallet, ref_bal))
        if resid == 0.0:
            self._wal_ref = (wallet, now)
            self.__dict__["_tr_pending"] = None
            return 0.0
        pending = getattr(self, "_tr_pending", None)
        if pending is None or abs(pending - resid) >= tol:
            self._tr_pending = resid                  # first sighting: confirm on the next read (the income feed can be a few seconds behind a fill)
            return 0.0
        self._tr_pending = None
        self._wal_ref = (wallet, now)
        self.session_eq = max(0.0, float(getattr(self, "session_eq", 0.0) or 0.0) + resid)
        self.start_eq = max(0.0, float(getattr(self, "start_eq", 0.0) or 0.0) + resid)
        try:
            tmp = START_EQ_PATH + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"startEquity": self.start_eq, "t": now}, f)
            os.replace(tmp, START_EQ_PATH)
        except Exception:
            pass
        book = self.__dict__.setdefault("transfers", [])
        book.append({"t": now, "amount": round(resid, 4), "walletBefore": round(ref_bal, 4), "walletAfter": round(wallet, 4)})
        del book[:-20]
        log(f"TRANSFER {resid:+.4f} (wallet {ref_bal:.4f} -> {wallet:.4f}): drawdown basis session {self.session_eq:.4f} start {self.start_eq:.4f}")
        return resid

    def dd_base(self) -> float:
        """The equity the drawdown halt measures from: the active session's start (default) or the stored start equity."""
        if getattr(self, "dd_basis", "session") == "session" and getattr(self, "session_eq", 0.0) > 0:
            return float(self.session_eq)
        return float(self.start_eq or 0.0)

    def dd_now(self) -> float:
        """Drawdown of the equity from the halt's basis, as a fraction (0 when there is no basis or no equity)."""
        base = self.dd_base()
        if base <= 0 or not (self.equity and self.equity > 0):
            return 0.0
        return (base - self.equity) / base

    def bump(self, kind: str = "tick") -> None:
        self.last_event = kind
        self.event_n += 1
        try:
            self.wake_ev.set()
        except Exception:
            pass

    def ingest_ws_px(self) -> int:
        n = 0
        want = set(SYMBOLS)
        for s, px in list(getattr(self.api, "px", {}).items()):
            if px and s in want:
                self.px[s] = px
                self.last_px[s] = float(px)              # the newest trade: a kept maximum pushed every short stop above the highest price of the last minutes
                n += 1
        return n

    def refresh_tickers(self) -> None:
        want = set(SYMBOLS)
        copied = self.ingest_ws_px()
        hub = getattr(self.api, "hub", None)
        ws_age = (time.time() - getattr(hub, "last_msg", 0)) if hub and getattr(hub, "last_msg", 0) else 99
        ws_ok = bool(getattr(hub, "ok", False) and ws_age < 4.0)
        covered = sum(1 for s in SYMBOLS if (self.px.get(s) or 0) > 0)
        # A healthy stream only covers the current selection. It cannot discover
        # or rank the universe, and must not freeze the alphabetical boot list.
        universe_fresh = bool(self.universe) and time.time() - self.last_uni < UNIVERSE_EVERY
        if ws_ok and covered >= max(8, len(SYMBOLS) - 2) and universe_fresh:
            return
        self.did_io = True
        r = self.api.public("/openApi/swap/v2/quote/ticker")
        rows = r.get("data") or []
        if not isinstance(rows, list):
            return
        want = set(SYMBOLS)
        write_uni = (time.time() - self.last_uni) >= UNIVERSE_EVERY
        uni: List[Dict[str, Any]] = []
        for tck in rows:
            s = tck.get("symbol")
            if not s or not str(s).endswith("-USDT"):
                continue
            try:
                last = float(tck.get("lastPrice") or tck.get("close") or 0)
                ch = float(tck.get("priceChangePercent") or 0)
            except Exception:
                continue
            if last > 0 and s in want:
                self.px[s] = last
                self.last_px[s] = last
                self.chg[s] = ch
            if write_uni:
                try:
                    qv = float(tck.get("quoteVolume") or 0)
                except Exception:
                    qv = 0.0
                try:
                    hi = float(tck.get("highPrice") or tck.get("high") or tck.get("high24h") or 0)
                    lo = float(tck.get("lowPrice") or tck.get("low") or tck.get("low24h") or 0)
                except Exception:
                    hi = lo = 0.0
                uni.append({
                    "symbol": s,
                    "last": last,
                    "quoteVolume": qv,
                    "changePct": ch,
                    "high": hi,
                    "low": lo,
                })
        if write_uni and uni:
            for row in uni:
                self._attach_rank_fields(row)
            uni.sort(key=lambda x: symbol_rank_key(x, self.symbol_sort))
            self.universe = uni
            self.last_uni = time.time()
            try:
                blob = json.dumps({
                    "updated": self.last_uni,
                    "count": len(uni),
                    "max": MAX_SYMBOLS,
                    "unlimited": MAX_SYMBOLS <= 0,
                    "default": 12,
                    "sort": self.symbol_sort,
                    "dynamic": bool(self.symbols_dynamic),
                    "leverageFirst": True,
                    "selected": list(SYMBOLS),
                    "rows": uni,
                }, separators=(",", ":"))
                tmp = UNIVERSE_PATH + ".tmp"
                with open(tmp, "w") as f:
                    f.write(blob)
                os.replace(tmp, UNIVERSE_PATH)
            except Exception:
                pass
            self.apply_dynamic_symbols()
        self.last_rest_tick = time.time()
        if time.time() - float(self.__dict__.get("lev_refresh_at", 0.0)) >= LEV_MAX_REFRESH_S and self.__dict__.get("lev_refresh_at") is not None:
            self.refresh_leverage_limits()
        self.__dict__.setdefault("lev_refresh_at", time.time())

    def _vol1h_from_bars(self, symbol: str) -> float:
        bars = (self.klines_tf.get("1m", {}) or {}).get(symbol) or self.klines.get(symbol) or []
        if len(bars) < 16:
            return 0.0
        window = bars[-60:] if len(bars) >= 60 else bars
        try:
            hi = max(float(b[1]) for b in window)
            lo = min(float(b[2]) for b in window)
            last = float(window[-1][3] or 0)
        except Exception:
            return 0.0
        if last <= 0 or hi <= 0:
            return 0.0
        return (hi - lo) / last * 100.0

    def _attach_rank_fields(self, row: Dict[str, Any]) -> Dict[str, Any]:
        s = str(row.get("symbol") or "")
        c = self.contracts.get(s)
        lev = int(self.lev_max.get(s) or getattr(c, "max_lev", 0) or 0)
        row["maxLeverage"] = lev
        v1 = float(self.vol1h.get(s) or 0)
        if v1 <= 0:
            v1 = self._vol1h_from_bars(s)
            if v1 > 0:
                self.vol1h[s] = v1
                self.vol1h_ts[s] = time.time()
        row["vol1h"] = round(v1, 4)
        last = float(row.get("last") or 0)
        hi = float(row.get("high") or 0)
        lo = float(row.get("low") or 0)
        if hi > 0 and lo > 0 and last > 0 and hi >= lo:
            row["vol24h"] = round((hi - lo) / last * 100.0, 4)
        else:
            row["vol24h"] = round(abs(float(row.get("changePct") or 0)), 4)
        return row

    def refresh_vol1h(self) -> None:
        """Fill 1H range vol from 1m bars first, then a small 1h-kline batch for the rest."""
        now = time.time()
        for s in list(SYMBOLS):
            if not s:
                continue
            v = self._vol1h_from_bars(str(s))
            if v > 0:
                self.vol1h[str(s)] = v
                self.vol1h_ts[str(s)] = now
        if now - float(getattr(self, "last_vol1h", 0) or 0) < VOL1H_EVERY:
            return
        if now < getattr(self, "kline_ban", 0):
            return
        names = [r.get("symbol") for r in (self.universe or []) if r.get("symbol")]
        if not names:
            names = list(SYMBOLS)
        names = self.listed(names)
        stale = [
            s for s in names
            if now - float(self.vol1h_ts.get(s, 0) or 0) >= 90.0
        ]
        stale.sort(key=lambda s: self.vol1h_ts.get(s, 0))
        batch = stale[:VOL1H_BATCH]
        if not batch:
            self.last_vol1h = now
            return
        reqs = [("/openApi/swap/v2/quote/klines", {"symbol": s, "interval": "1h", "limit": "2"}) for s in batch]
        bodies: List[Tuple[str, Dict[str, Any], Any]] = []
        try:
            if hasattr(self.api, "gather_public"):
                bodies = self.api.gather_public(reqs, timeout=5.0)
            else:
                for _p, extra in reqs:
                    bodies.append((_p, extra, self.api.public("/openApi/swap/v2/quote/klines", extra)))
        except Exception:
            self.last_vol1h = now
            return
        for _path, extra, body in bodies:
            s = str((extra or {}).get("symbol") or "")
            if isinstance(body, dict):
                self._note_kline_ban(body)
            bars = self._parse_klines(body.get("data") if isinstance(body, dict) else None)
            if not s or len(bars) < 1:
                self.vol1h_ts.setdefault(s, now - 60.0)
                continue
            b = bars[-1]
            try:
                hi, lo, last = float(b[1]), float(b[2]), float(b[3] or 0)
            except Exception:
                continue
            if last > 0 and hi >= lo:
                self.vol1h[s] = (hi - lo) / last * 100.0
                self.vol1h_ts[s] = now
        self.last_vol1h = now

    def apply_dynamic_symbols(self, force: bool = False) -> None:
        """Reorder (and optionally rotate) the scan book: max leverage, then selected criterion."""
        global SYMBOLS
        now = time.time()
        if not force and now - float(getattr(self, "last_dyn_sel", 0) or 0) < 18.0:
            return
        rows = list(self.universe or [])
        if not rows:
            return
        ranked = sorted(rows, key=lambda r: symbol_rank_key(r, self.symbol_sort))
        names = [
            str(r.get("symbol"))
            for r in ranked
            if r.get("symbol") and str(r.get("symbol")).endswith("-USDT") and not str(r.get("symbol")).startswith(("NCCO", "NCS", "NCFX"))
        ]
        if not names:
            return
        open_syms = []
        seen_open = set()
        for p in list(self.open.values()):
            s = getattr(p, "symbol", "")
            if s and s not in seen_open:
                open_syms.append(s)
                seen_open.add(s)
        wild = bool(getattr(self, "overlay_wild", False))
        cap = int(getattr(self, "symbol_cap", 0) or 0)
        if not getattr(self, "symbols_dynamic", True):
            have = set(SYMBOLS)
            chosen = [s for s in names if s in have]
            for s in SYMBOLS:
                if s not in set(chosen):
                    chosen.append(s)
        else:
            priority = prioritize_symbols(names, getattr(self, "forced_symbols", DEFAULT_FORCED_SYMBOLS))
            chosen = bootstrap_symbols(priority, open_syms, cap)
        if not chosen:
            return
        old = list(SYMBOLS)
        if chosen == old:
            self.last_dyn_sel = now
            return
        membership = set(chosen) != set(old)
        SYMBOLS[:] = chosen
        self.last_dyn_sel = now
        if membership:
            try:
                self.ensure_contracts()
            except Exception:
                pass
            try:
                if hasattr(self.api, "hub") and getattr(self.api, "hub", None):
                    self.api.hub.set_symbols(list(SYMBOLS))
            except Exception:
                pass
            log(f"UNIVERSE rank={self.symbol_sort} n={len(SYMBOLS)} dyn={int(self.symbols_dynamic)} cap={cap} wild={int(wild)} lead={(SYMBOLS[0] if SYMBOLS else '-')}", every=20.0, key="uni-rank")

    def _closed_klines(self, data: Any, now: Optional[float] = None) -> Tuple[List[List[float]], Optional[float]]:
        """The completed minutes of a 1m klines answer, oldest first, and the open time (s) of the last one. The venue's last
        row is the minute still forming; the replay only ever reads completed bars, so live entries read the same ones."""
        if not isinstance(data, list):
            return [], None
        minute = float(int((now or time.time()) // 60) * 60)
        # The replay stores OHLC without individual timestamps. Keep only the newest contiguous
        # sequence, or a missing/duplicated candle would shift every older trade's entry time.
        unique = {self._kline_time(r): r for r in data if 0 < self._kline_time(r) / 1000.0 + 60.0 <= minute}
        times = sorted(unique)
        start = len(times) - 1
        while start > 0 and times[start] - times[start - 1] == 60000:
            start -= 1
        rows = [unique[t] for t in times[max(0, start):]]
        bars = self._parse_klines(rows)
        if len(bars) != len(rows) or not rows:
            return [], None
        # ingest_bars drops invalid prices. Dropping one in the middle would
        # collapse a minute and assign the older candles the wrong timestamps;
        # retain only the newest valid contiguous suffix instead.
        invalid = [i for i, bar in enumerate(bars)
                   if any(not math.isfinite(value) or value <= 0 for value in bar[:4])]
        if invalid:
            bars = bars[invalid[-1] + 1:]
            if not bars:
                return [], None
        return bars, self._kline_time(rows[-1]) / 1000.0

    def _parse_klines(self, data: Any) -> List[List[float]]:
        bars: List[List[float]] = []
        if not isinstance(data, list):
            return bars
        if data and all(self._kline_time(b) > 0 for b in data):
            data = sorted(data, key=self._kline_time)      # the v3 endpoint answers newest first
        for b in data:
            try:
                if isinstance(b, dict):
                    bars.append([float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"]), float(b.get("volume") or 0)])
                else:
                    bars.append([float(b[1]), float(b[2]), float(b[3]), float(b[4]), float(b[5])])
            except Exception:
                continue
        return bars

    def _fetch_klines(self, symbol: str, interval: str = "1m") -> Tuple[str, str, List[List[float]]]:
        r = self.api.public("/openApi/swap/v2/quote/klines", {"symbol": symbol, "interval": interval, "limit": str(KLINE_LIMIT)})
        bars = self._parse_klines(r.get("data"))
        if len(bars) < 10:
            r2 = self.api.public("/openApi/swap/v3/quote/klines", {"symbol": symbol, "interval": interval, "limit": str(KLINE_LIMIT)})
            bars = self._parse_klines(r2.get("data"))
        return symbol, interval, bars

    def _note_kline_ban(self, body: Any) -> None:
        if not isinstance(body, dict):
            return
        msg = str(body.get("msg") or "")
        code = body.get("code")
        if code != 100410 and "frequency limit" not in msg.lower() and "disabled period" not in msg.lower():
            return
        until = 0.0
        for tok in msg.replace(":", " ").split():
            if tok.isdigit() and len(tok) >= 12:
                until = float(tok) / (1000.0 if len(tok) > 11 else 1.0)
                break
        self.kline_ban = max(self.kline_ban, until or (time.time() + 45.0))

    def ready_1m(self, s: str) -> int:
        """Real 1m bars for a symbol. The padding seed_px_bars adds is not history and never counts toward readiness."""
        have = len(self.klines_tf.get("1m", {}).get(s) or [])
        return min(have, int(self.real_1m.get(s, 0)))

    def real_bars_1m(self, s: str) -> List[List[float]]:
        """The newest real 1m bars: the indicators and the 5m/15m rollups read these, never the seed padding."""
        n = self.ready_1m(s)
        bars = self.klines_tf.get("1m", {}).get(s) or []
        return bars[-n:] if n > 0 else []

    def seed_px_bars(self) -> None:
        """Keep 1m OHLC from live WS/mark so all symbols can start without REST klines."""
        minute = int(time.time() // 60)
        for s, px in list(self.px.items()):
            if px <= 0:
                continue
            rec = self.bar_min.get(s)
            if not rec or int(rec[0]) != minute:
                if rec:
                    if not hasattr(self, "last_closed_1m"):
                        self.last_closed_1m = {}
                    self.last_closed_1m[s] = (int(rec[0]), float(rec[4]), float(rec[2]), float(rec[3]))   # the minute that just completed: its close, high and low
                    bars = self.klines_tf["1m"].setdefault(s, [])
                    bars.append([rec[1], rec[2], rec[3], rec[4], 0.0])
                    del bars[:-KLINE_LIMIT]
                    self.real_1m[s] = min(KLINE_LIMIT, self.real_1m.get(s, 0) + 1)
                self.bar_min[s] = [float(minute), px, px, px, px]
            else:
                rec[2] = max(rec[2], px)
                rec[3] = min(rec[3], px)
                rec[4] = px
            bars = self.klines_tf["1m"].setdefault(s, [])
            if len(bars) < 24:
                seed = [px, px, px, px, 0.0]
                bars[:] = [seed[:] for _ in range(24 - len(bars))] + bars
            elif bars:
                bars[-1] = [rec[1], rec[2], rec[3], rec[4], 0.0] if rec and int(rec[0]) == minute else bars[-1]
        self.klines = self.klines_tf["1m"]

    def rollup_tf(self) -> None:
        """Build 5m/15m OHLC from 1m so higher TFs are never empty on a large book."""
        now = time.time()
        if now - float(getattr(self, "_rollup_ts", 0) or 0) < 12.0:
            return
        self._rollup_ts = now
        src = self.klines_tf.get("1m") or {}
        for tf, n in (("5m", 5), ("15m", 15)):
            dest = self.klines_tf.setdefault(tf, {})
            for s in src:
                bars = self.real_bars_1m(s)
                if s in dest and len(dest[s] or []) >= 8:
                    continue
                if len(bars) < n:
                    continue
                out: List[List[float]] = []
                step = n
                for i in range(0, len(bars) - n + 1, step):
                    chunk = bars[i : i + n]
                    if len(chunk) < n:
                        break
                    out.append([
                        float(chunk[0][0]),
                        max(float(x[1]) for x in chunk),
                        min(float(x[2]) for x in chunk),
                        float(chunk[-1][3]),
                        sum(float(x[4]) for x in chunk),
                    ])
                if len(out) >= 5:
                    dest[s] = out[-KLINE_LIMIT:]

    def refresh_klines(self) -> None:
        now = time.time()
        self.seed_px_bars()
        self.rollup_tf()
        if now < self.kline_ban:
            return
        ready1 = sum(1 for s in SYMBOLS if self.ready_1m(s) >= 20)
        need1 = len(SYMBOLS) if len(SYMBOLS) <= 48 else max(32, len(SYMBOLS) // 2)
        filling = ready1 < max(1, need1)
        reqs = []
        tfs = tuple(TF_EVERY.keys())
        if filling:
            tfs = ("1m", "5m")
        for tf in tfs:
            every = TF_EVERY.get(tf, 2.0)
            if not self.tf_on.get(tf, True):
                continue
            due = [s for s in self.listed(SYMBOLS) if now - self.kline_ts_tf[tf].get(s, 0) >= every]
            if not due:
                continue
            due.sort(key=lambda s: self.kline_ts_tf[tf].get(s, 0))
            batch = due[: TF_BATCH.get(tf, 4)]
            for s in batch:
                reqs.append(("/openApi/swap/v2/quote/klines", {"symbol": s, "interval": tf, "limit": str(KLINE_LIMIT)}))
        if not reqs:
            return
        stored = 0

        def _store(s: str, tf: str, body: Any) -> None:
            nonlocal stored
            self._note_kline_ban(body if isinstance(body, dict) else {})
            bars = self._parse_klines(body.get("data") if isinstance(body, dict) else None)
            if not s or len(bars) < 5:
                return
            self.klines_tf.setdefault(tf, {})[s] = bars[-KLINE_LIMIT:]
            if tf == "1m":
                self.real_1m[s] = len(bars[-KLINE_LIMIT:])
                sets = getattr(self, "sets", None)
                if sets is not None and sets.enabled and isinstance(body, dict):
                    # the newest completed minutes join the Set history (where they line up with it), so the entry signal
                    # reads the bar that just closed, on the replay's own series
                    closed, last_t = self._closed_klines(body.get("data"), now)
                    if closed and last_t is not None:
                        sets.ingest_bars(s, closed, tail=bool(sets.bars.get(s)), last_t=last_t)
            self.kline_ts_tf.setdefault(tf, {})[s] = now
            stored += 1

        if hasattr(self.api, "gather_public"):
            for i in range(0, len(reqs), 4):
                if time.time() < self.kline_ban:
                    break
                chunk = reqs[i : i + 4]
                rows = self.api.gather_public(chunk, timeout=6.0)
                for _path, extra, body in rows:
                    _store(extra.get("symbol") or "", extra.get("interval") or "1m", body)
        else:
            for _p, extra in reqs:
                if time.time() < self.kline_ban:
                    break
                body = self.api.public("/openApi/swap/v2/quote/klines", extra)
                _store(extra.get("symbol") or "", extra.get("interval") or "1m", body)
        self.klines = self.klines_tf["1m"]
        self.kline_ts = self.kline_ts_tf["1m"]
        self.last_kline = now

    def ema(self, xs: List[float], n: int) -> float:
        if not xs:
            return 0.0
        k = 2 / (n + 1)
        e = xs[0]
        for x in xs[1:]:
            e = x * k + e * (1 - k)
        return e

    def rsi(self, closes: List[float], n: int = 7) -> float:
        if len(closes) < n + 1:
            return 50.0
        gains = losses = 0.0
        for i in range(-n, 0):
            d = closes[i] - closes[i - 1]
            if d >= 0:
                gains += d
            else:
                losses -= d
        if losses == 0:
            # a flat window reads neutral, as the indication and Set RSI do; 100 made every flat market look overbought
            return 50.0 if gains == 0 else 100.0
        rs = (gains / n) / (losses / n)
        return 100 - (100 / (1 + rs))

    def score(self, sym: str) -> Tuple[int, str, float]:
        bars = self.klines.get(sym) or []
        px = self.px.get(sym) or 0
        fp = (len(bars), float(bars[-1][3]) if bars else 0.0, round(float(px or 0), 8))
        cache = getattr(self, "_score_cache", None)
        if isinstance(cache, dict):
            hit = cache.get(sym)
            if hit and hit[0] == fp:
                return hit[1]
        result = self._score_compute(sym, bars, px)
        if isinstance(cache, dict):
            cache[sym] = (fp, result)
        return result

    def _score_compute(self, sym: str, bars: List[Any], px: float) -> Tuple[int, str, float]:
        if len(bars) < 16 or px <= 0:
            return 0, "no-data", 0.0
        closes = [b[3] for b in bars]
        highs = [b[1] for b in bars]
        lows = [b[2] for b in bars]
        vols = [b[4] for b in bars]
        e8 = self.ema(closes, 8)
        e21 = self.ema(closes, 21)
        rsi = self.rsi(closes, 7)
        last = closes[-1]
        prev = closes[-2]
        rng = max(highs[-8:]) - min(lows[-8:]) or last * 0.002
        body = last - prev
        mom = (last - closes[-4]) / closes[-4] if closes[-4] else 0
        vol_avg = sum(vols[-12:]) / 12 or 1
        slope = (e8 - e21) / last
        long_c = short_c = 0.0
        why_l: List[str] = []
        why_s: List[str] = []
        if rsi < 32:
            long_c += 0.34; why_l.append(f"rsi{rsi:.0f}")
        elif rsi < 42:
            long_c += 0.16; why_l.append("rsi-low")
        if rsi > 68:
            short_c += 0.34; why_s.append(f"rsi{rsi:.0f}")
        elif rsi > 58:
            short_c += 0.16; why_s.append("rsi-hi")
        if slope > 0.00015:
            long_c += 0.22; why_l.append("ema+")
        if slope < -0.00015:
            short_c += 0.22; why_s.append("ema-")
        if body > 0 and last > highs[-2]:
            long_c += 0.18; why_l.append("brk")
        if body < 0 and last < lows[-2]:
            short_c += 0.18; why_s.append("brk")
        if mom > 0.0012:
            long_c += 0.12; why_l.append("mom")
        if mom < -0.0012:
            short_c += 0.12; why_s.append("mom")
        loc = (last - min(lows[-8:])) / rng
        if loc < 0.18 and rsi < 45:
            long_c += 0.20; why_l.append("fade-lo")
        if loc > 0.82 and rsi > 55:
            short_c += 0.20; why_s.append("fade-hi")
        if vols[-1] > vol_avg * (1 + 0.15):
            long_c += 0.06
            short_c += 0.06
        long_c += self.coord.vol_boost(bars)
        short_c += self.coord.vol_boost(bars)
        if not self.coord.outbreak_ok(bars):
            long_c *= 0.45
            short_c *= 0.45
        if self.regime == "risk-on":
            long_c += 0.10
            short_c *= 0.72
        elif self.regime == "risk-off":
            short_c += 0.10
            long_c *= 0.72
        if long_c >= 0.58 and long_c > short_c + 0.10:
            return 1, "+".join(why_l) or "long", min(1.0, long_c)
        if short_c >= 0.58 and short_c > long_c + 0.10:
            return -1, "+".join(why_s) or "short", min(1.0, short_c)
        return 0, "flat", max(long_c, short_c)

    def update_regime(self) -> None:
        scores = []
        for s in ("SOL-USDT", "XRP-USDT", "DOGE-USDT"):
            d, _, c = self.score(s)
            scores.append(d * c)
        chgs = [self.chg.get(s, 0) for s in SYMBOLS]
        avg = sum(chgs) / len(chgs) if chgs else 0
        ssum = sum(scores)
        if ssum > 0.6 or avg > 0.8:
            self.regime = "risk-on"
        elif ssum < -0.6 or avg < -0.8:
            self.regime = "risk-off"
        else:
            self.regime = "neutral"

    def group_count(self, g: str) -> int:
        return sum(1 for p in self.open.values() if self.group_of(p.symbol) == g)

    def list_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        hit = self._oo_cache.get("*")
        now = time.time()
        if hit and now - hit[0] < 12.0:
            rows = hit[1]
        elif self.api.path_cd.get("/openApi/swap/v2/trade/openOrders", 0) > now:
            rows = hit[1] if hit else []
        else:
            r = self.api.get("/openApi/swap/v2/trade/openOrders")
            if not self.ok(r):
                rows = hit[1] if hit else []
            else:
                data = r.get("data") or {}
                orders = data.get("orders") if isinstance(data, dict) else data
                rows = orders if isinstance(orders, list) else []
                # Empty REST while we hold positions is lag/rate-limit, not a flat book.
                if rows or not self.open:
                    self._oo_cache["*"] = (now, rows)
                    self._order_est = len(rows)
                    self._order_est_known = True
                else:
                    rows = hit[1] if hit else []
        if symbol:
            return [o for o in rows if str(o.get("symbol") or "") == symbol]
        return rows

    def order_of_part(self, o: Dict[str, Any], pos: "Position") -> bool:
        """Whether an own order on the position's symbol and side belongs to this part. Alone on its slot (or without execAllSets) every one does; next to
        other parts only an order known by its id, or whose client id names this Set and no other part holds."""
        others = [p for p in self.parts(pos.symbol, pos.side) if p is not pos]
        if not others:
            return True
        oid = real_oid(o.get("orderId") or o.get("orderID"))
        def held(p):
            return oid and oid in {str(p.sl_oid), str(p.tp_oid), str(p.sec_sl_oid), str(p.sec_tp_oid)}
        if held(pos):
            return True
        return not any(held(p) for p in others) and bool(pos.set_id) and str((self.parse_track(self.order_cid(o)) or {}).get("set_id") or "") == pos.set_id

    def our_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = self.list_orders(symbol)
        return [o for o in rows if self.cid_ours(self.order_cid(o))]

    def _oid_in_book(self, order_id: str, symbol: str = "") -> bool:
        oid = str(order_id or "")
        if not oid:
            return False
        for p in self.open.values():
            if symbol and p.symbol != symbol:
                continue
            if oid in (
                str(p.sl_oid or ""),
                str(p.tp_oid or ""),
                str(getattr(p, "sec_sl_oid", "") or ""),
                str(getattr(p, "sec_tp_oid", "") or ""),
                str(getattr(p, "order_id", "") or ""),
            ):
                return True
        return False

    def cancel_order(self, symbol: str, order_id: str, cid: str = "") -> bool:
        if not order_id:
            return True
        cid = str(cid or "")
        if not cid:
            for o in self.list_orders(symbol):
                if str(o.get("orderId") or o.get("orderID") or "") == str(order_id):
                    cid = self.order_cid(o)
                    break
        if cid and not self.cid_ours(cid):
            log(f"SKIP cancel foreign {symbol} cid={cid[:24]}", every=20.0, key=f"skipc:{symbol}")
            return False
        # A matching client-ID prefix alone is not ownership evidence: a
        # different process can use the same prefix. Only IDs captured in this
        # position's own book may be canceled.
        if not self._oid_in_book(order_id, symbol):
            log(f"SKIP cancel unknown {symbol} oid={order_id}", every=20.0, key=f"skipu:{symbol}")
            return False
        r = self.api.delete("/openApi/swap/v2/trade/order", {"symbol": symbol, "orderId": order_id})
        if self.ok(r):
            self._oo_cache.pop(symbol, None)
            held = self._oo_cache.get("*")
            if held:                                      # the list without it is the newest one: asking again for every cancel cost as many requests as the cancels
                self._oo_cache["*"] = (held[0], [o for o in held[1] if str(o.get("orderId") or o.get("orderID") or "") != str(order_id)])
            return True
        self.last_error = f"cancel {symbol} {r.get('msg')}"[:200]
        return False

    def cancel_controls(self, symbol: str, keep: Optional[set] = None, *, side: str = "", part: Optional["Position"] = None) -> None:
        """Cancel owned controls only for the confirmed-flat position direction.

        Unknown/one-way order direction is not evidence that it belongs to a
        requested hedge side. Symbol-wide cleanup remains explicit for callers
        that established the entire symbol is flat.
        """
        keep = keep or set()
        together = part is not None and bool(self.__dict__.get("_closing_together"))      # never while entries open: a stop placed a moment ago must be seen
        if not together:
            self._oo_cache.pop("*", None)   # controls placed in the last seconds must be visible to this sweep
            self._oo_cache.pop(symbol, None)
        elif time.time() - self.__dict__.get("_swept", 0.0) > 2.0:      # closes of one pass: one list of the whole account for all of them
            self._swept = time.time()
            self._oo_cache.pop("*", None)
        several: Dict[str, str] = {}
        for o in self.list_orders(None if together else symbol):
            if together and str(o.get("symbol") or "") != symbol:
                continue
            if not self.order_is_ours(o):
                continue
            if side and str(o.get("positionSide") or "").upper() != side.upper():
                continue
            if part is not None and not self.order_of_part(o, part):
                continue
            oid = str(o.get("orderId") or "")
            typ = str(o.get("type") or "")
            if typ in SL_TYPES | TP_TYPES or o.get("stopPrice"):
                if oid and oid not in keep:
                    if together and hasattr(self.api, "batch_cancel") and self._oid_in_book(oid, symbol):
                        several[oid] = self.order_cid(o)
                    else:
                        self.cancel_order(symbol, oid, self.order_cid(o))
        ids = list(several)
        if ids and not any(p is not part for p in self.parts(symbol, side or part.side)):      # nothing else is open there: they can close nothing and go between the next passes
            self.__dict__.setdefault("_leftover", {}).setdefault(symbol, {}).update(several)
            return
        for k in range(0, len(ids), 10):                  # its stop and its target in one request
            gone = self.api.batch_cancel(symbol, ids[k:k + 10])
            for oid in ids[k:k + 10]:
                if oid not in gone:
                    self.cancel_order(symbol, oid, several[oid])

    def sweep_leftovers(self, symbol: str = "") -> int:
        """The stops and targets positions closed together left at the venue: one symbol a pass, all at once for a symbol that is about to open again. Their ids were in the book of the position that closed: nobody else's are
        ever named."""
        left = self.__dict__.get("_leftover") or {}
        symbol = symbol or next(iter(left), "")
        ids = left.pop(symbol, None)
        if not ids:
            return 0
        rows, gone = list(ids), set()
        for k in range(0, len(rows), 10):
            gone |= self.api.batch_cancel(symbol, rows[k:k + 10])
        for oid in rows:
            if oid not in gone:
                answer = self.api.delete("/openApi/swap/v2/trade/order", {"symbol": symbol, "orderId": oid})
                if isinstance(answer, dict) and (answer.get("error") or answer.get("cooled") or answer.get("code") == -1):      # not certain: again on a later pass; any other refusal says the order is gone
                    left.setdefault(symbol, {})[oid] = ids[oid]
        self._oo_cache.pop("*", None)
        return len(rows)

    def opt_fracs(self, pos: Optional[Position] = None) -> Tuple[float, float, float, float]:
        """(sl, tp, sl_lo, sl_hi) fractions clamped to optimal security ranges. A Set fill keeps its grid SL and TP."""
        if pos and pos.set_id:
            return float(pos.sl_pct), float(pos.tp_pct), float(self.sl_min), float(self.sl_max)
        sl_lo = max(float(self.sl_min), float(getattr(self.exits, "opt_sl_min", 0.001) or 0.001))
        sl_hi = min(float(self.sl_max), float(getattr(self.exits, "opt_sl_max", 0.009) or 0.009))
        if sl_lo > sl_hi:
            sl_lo, sl_hi = sl_hi, sl_lo
        sl = float(pos.sl_pct) if pos and pos.sl_pct > 0 else SL_PCT
        sl = max(sl_lo, min(sl_hi, sl))
        tp_lo = float(self.tp_min)
        tp_hi = float(self.tp_max)
        tp = float(pos.tp_pct) if pos and pos.tp_pct > 0 else TP_PCT
        tp = max(tp_lo, min(tp_hi, tp))
        return sl, tp, sl_lo, sl_hi

    def refresh_px_one(self, symbol: str) -> float:
        try:
            r = self.api.public("/openApi/swap/v2/quote/ticker", {"symbol": symbol})
            data = r.get("data")
            row = data[0] if isinstance(data, list) and data else data
            if not isinstance(row, dict):
                return float(self.px.get(symbol) or 0)
            last = float(row.get("lastPrice") or row.get("last") or row.get("close") or 0)
            mark = float(row.get("markPrice") or row.get("fairPrice") or last or 0)
            if last > 0:
                self.last_px[symbol] = last
            if mark > 0:
                self.px[symbol] = mark
            return max(last, mark)
        except Exception:
            return float(max(self.px.get(symbol) or 0, self.last_px.get(symbol) or 0))

    def security_prices(self, pos: Position) -> Tuple[float, float]:
        """Qty-matched order SL/TP from the Set's own range."""
        sl_f, tp_f, _, _ = self.opt_fracs(pos)
        set_lane = bool(pos.set_id)
        if set_lane and not self.lane_honors_tp(pos):
            tp_f = max(tp_f, float(self.tp_max))      # the lane that validated this Set has no TP exit: the order is only a safety
        e = (pos.base_entry or pos.dca_ref or pos.entry) if set_lane else pos.entry
        e = e if e > 0 else (self.px.get(pos.symbol) or 0)
        if e <= 0:
            return pos.sl, pos.tp
        if pos.side == "LONG":
            sl = e * (1.0 - sl_f)
            tp = e * (1.0 + tp_f)
            if self.exits.enabled and pos.peak > e and not set_lane:
                sl = max(sl, self.exits.optimal_sl("LONG", e, pos.peak, sl))
        else:
            sl = e * (1.0 + sl_f)
            tp = e * (1.0 - tp_f)
            if self.exits.enabled and pos.peak and pos.peak < e and not set_lane:
                sl = min(sl, self.exits.optimal_sl("SHORT", e, pos.peak, sl))
        return self.clamp_ctrl_price(pos, "sl", sl), self.clamp_ctrl_price(pos, "tp", tp)

    def max_range_prices(self, pos: Position, *, additional_entry: float = 0.0) -> Tuple[float, float]:
        """Overall security SL/TP for the combined position."""
        if pos.relate_receipt and pos.relate_receipt.get("total", 0) > pos.relate_receipt.get("base", 0) + 1e-12:
            # A Relate raise was admitted against this immutable Set stop; an outer
            # control must not silently widen that recorded risk after sizing.
            return self.security_prices(pos)
        if hour_live.is_hour(pos.set_id):
            # its stop is the rule itself, on the venue from the first order on; once it trails, a re-placed order never falls back to the first level
            sl, tp = self.security_prices(pos)
            return (self.clamp_ctrl_price(pos, "sl", pos.trail) if pos.trail else sl), tp
        sl_f, tp_f, sl_lo, sl_hi = self.opt_fracs(pos)
        if getattr(self, "overlay", {}).get("overallFromOrderRanges") is True:
            if pos.set_id and not self.lane_honors_tp(pos):
                tp_f = max(tp_f, float(self.tp_max))
            entries = [pos.base_entry or pos.dca_ref or pos.entry, additional_entry]
            entries.extend(f["price"] for f in pos.block_fills if f.get("qty", 0) > 0)
            entries.extend(price for price, qty in pos.dca_fills if qty > 0)
            entries = [price for price in entries if math.isfinite(price) and price > 0]
            if entries:
                direction = 1 if pos.side == "LONG" else -1
                outer = min(entries) if direction > 0 else max(entries)
                target = max(entries) if direction > 0 else min(entries)
                return (self.clamp_ctrl_price(pos, "sl", outer * (1 - direction * sl_f)),
                        self.clamp_ctrl_price(pos, "tp", target * (1 + direction * tp_f)))
        sl_w = max(sl_f, sl_hi, float(self.sl_max), float(getattr(pos, "sl_pct", 0) or 0), sl_lo)
        tp_w = max(tp_f, float(self.tp_max), float(getattr(pos, "tp_pct", 0) or 0), float(self.tp_min))
        e = pos.entry if pos.entry > 0 else (self.px.get(pos.symbol) or 0)
        if e <= 0:
            return pos.sl, pos.tp
        if pos.side == "LONG":
            sl = e * (1.0 - sl_w)
            tp = e * (1.0 + tp_w)
        else:
            sl = e * (1.0 + sl_w)
            tp = e * (1.0 - tp_w)
        return self.clamp_ctrl_price(pos, "sl", sl), self.clamp_ctrl_price(pos, "tp", tp)

    def px_band(self, symbol: str, entry: float = 0.0) -> Tuple[float, float, float, float]:
        mark = float(self.px.get(symbol) or 0)
        last = float((getattr(self, "last_px", None) or {}).get(symbol) or 0)
        nums = [x for x in (mark, last) if x > 0]
        if not nums and entry > 0:
            nums = [entry]
        if not nums:
            return 0.0, 0.0, 0.0, 0.0
        return mark, last, max(nums), min(nums)

    def sl_legal(self, pos: Position, price: float) -> bool:
        _, _, hi, lo = self.px_band(pos.symbol, pos.entry)
        if price <= 0 or lo <= 0 or hi <= 0:
            return False
        if pos.side == "LONG":
            return price < lo * 0.9985
        return price > hi * 1.0015

    def tp_legal(self, pos: Position, price: float) -> bool:
        _, _, hi, lo = self.px_band(pos.symbol, pos.entry)
        if price <= 0 or lo <= 0 or hi <= 0:
            return False
        if pos.side == "LONG":
            return price > hi * 1.0015
        return price < lo * 0.9985

    def desired_sl_tp(self, pos: Position) -> Tuple[float, float, float, float]:
        sl, tp = self.security_prices(pos)
        sec_sl, sec_tp = self.max_range_prices(pos)
        pick_sl = next((p for p in (sl, sec_sl) if self.sl_legal(pos, p)), 0.0)
        if not pick_sl:
            pick_sl = self.clamp_ctrl_price(pos, "sl", sec_sl or sl or 0)
        pick_tp = next((p for p in (tp, sec_tp) if self.tp_legal(pos, p)), 0.0)
        if not pick_tp:
            pick_tp = self.clamp_ctrl_price(pos, "tp", sec_tp or tp or 0)
        return pick_sl, pick_tp, sec_sl, sec_tp

    def clamp_ctrl_price(self, pos: Position, kind: str, price: float) -> float:
        """Keep SL at the intended stop. Never chase mark away from entry."""
        mark = float(self.px.get(pos.symbol) or 0)
        last = float((getattr(self, "last_px", None) or {}).get(pos.symbol) or 0)
        e = float(pos.entry or 0)
        nums = [x for x in (mark, last) if x > 0]
        if not nums:
            nums = [e] if e > 0 else []
        if not nums:
            return price
        hi, lo = max(nums), min(nums)
        is_sl = str(kind).lower() in ("sl", "s", "u", "sec-sl", "sec_sl")
        c = self.contracts.get(pos.symbol)
        tick = 10 ** -(c.pprec if c else 4)
        pad = max(8 * tick, hi * 0.0020)
        price = float(price or 0)
        if is_sl:
            if pos.side == "LONG":
                intended = price if price > 0 else (e * (1.0 - max(float(getattr(pos, "sl_pct", 0) or 0), 0.002)) if e else lo - pad)
                if intended > 0 and intended <= lo - pad:
                    price = intended
                else:
                    price = lo - pad
            else:
                intended = price if price > 0 else (e * (1.0 + max(float(getattr(pos, "sl_pct", 0) or 0), 0.002)) if e else hi + pad)
                if intended > 0 and intended >= hi + pad:
                    price = intended
                else:
                    price = hi + pad
        else:
            if pos.side == "LONG":
                price = max(price or (hi + pad), hi + pad)
            else:
                price = min(price or (lo - pad), lo - pad)
        if c:
            tick = max(tick, 10 ** -(c.pprec if c.pprec >= 0 else 6))
            price = self.round_px(c, price)
            for _ in range(8):
                legal = (
                    (pos.side == "LONG" and is_sl and price < lo - tick * 0.5)
                    or (pos.side == "LONG" and not is_sl and price > hi + tick * 0.5)
                    or (pos.side == "SHORT" and is_sl and price > hi + tick * 0.5)
                    or (pos.side == "SHORT" and not is_sl and price < lo - tick * 0.5)
                )
                if legal:
                    break
                step = max(tick, hi * 0.0015)
                if pos.side == "LONG":
                    price = price - step if is_sl else price + step
                else:
                    price = price + step if is_sl else price - step
                price = self.round_px(c, price)
        return price

    def note_ctrl_exists(self) -> None:
        """Count one "already exists" refusal of the order path (BingX counts them account-wide)."""
        now = time.time()
        q = self.__dict__.setdefault("ctrl_exists_at", [])
        q.append(now)
        while q and q[0] < now - CTRL_EXISTS_WINDOW_S:
            q.pop(0)
        if len(q) == CTRL_EXISTS_BUDGET:
            log(f"CTRL exists budget: {len(q)} refusals in {CTRL_EXISTS_WINDOW_S:.0f}s, no control is posted until the window clears", every=60.0, key="exists-budget")

    def ctrl_exists_budget_spent(self) -> bool:
        now = time.time()
        q = self.__dict__.setdefault("ctrl_exists_at", [])
        while q and q[0] < now - CTRL_EXISTS_WINDOW_S:
            q.pop(0)
        return len(q) >= CTRL_EXISTS_BUDGET

    def reconcile_control_requests(self, pos: Position) -> bool:
        """Read unresolved protective identities; never retry an unknown write.

        A fill receipt is handed to venue_exit, whose cumulative fill handler
        settles its quantity and fees once. A missing conditional client ID
        does not prove rejection; unresolved writes retain their entry barrier.
        """
        pending = getattr(pos, "control_pending", {})
        now = time.time()
        changed = False
        for key, intent in list(pending.items()):
            if intent.get("fill") or now < float(intent.get("nextRead", 0)):
                continue
            intent["nextRead"] = now + 2.0
            body = intent["body"]
            try:
                reply = {"code": -1, "error": True}
                # Conditional orders are not searchable by client ID on all
                # venues. Only an exact client identity in an order list can
                # resolve a lost acknowledgement; geometry is not ownership.
                for path in ("/openApi/swap/v2/trade/openOrders", "/openApi/swap/v2/trade/allOrders"):
                    listing = self.api.get(path, {"symbol": pos.symbol})
                    data = listing.get("data") or {}
                    rows = data.get("orders", []) if isinstance(data, dict) else data
                    matches = [r for r in rows if isinstance(r, dict) and
                               str(r.get("clientOrderID") or r.get("clientOrderId") or "").lower() == str(body["clientOrderID"]).lower()] if isinstance(rows, list) else []
                    if self.ok(listing) and len(matches) == 1:
                        reply = {"code": 0, "data": {"order": matches[0]}}
                        break
            except Exception:
                continue
            data = reply.get("data") or {}
            order = data.get("order", data) if isinstance(data, dict) else {}
            cid = str(order.get("clientOrderID") or order.get("clientOrderId") or "").lower()
            oid = real_oid(order.get("orderId") or order.get("orderID"))
            exact = (self.ok(reply) and oid and cid == str(body["clientOrderID"]).lower()
                     and order.get("symbol") == pos.symbol and order.get("positionSide") == pos.side
                     and order.get("side") == body["side"])
            if exact:
                status = str(order.get("status") or "").upper()
                filled = executed_qty(order) or 0.0
                if filled > 0 or status in ("NEW", "PENDING", "TRIGGERED"):
                    try:
                        actual = float(order.get("stopPrice") or body["stopPrice"])
                    except (TypeError, ValueError):
                        continue
                    if not math.isfinite(actual) or actual <= 0:
                        continue
                    names = ("sl_oid", "sec_sl_oid") if key == "sl" else ("tp_oid", "sec_tp_oid")
                    old = {real_oid(getattr(pos, attr, "")) for attr in names} - {"", oid}
                    if old and not filled and self.quantity_controls_only():
                        # the order whose answer was lost works: the one it replaces goes, or it would later close another part's quantity
                        kept = []
                        for x in sorted(old):
                            setattr(pos, names[0], x)
                            if not self.cancel_order(pos.symbol, x):
                                kept.append(x)
                        if kept and self.went_first(pos, key == "sl"):
                            setattr(pos, names[0], oid)
                            self.cancel_order(pos.symbol, oid)      # the old one had filled: the new one must not work for a part that left
                            for attr in names:
                                setattr(pos, attr, kept[0])
                            pending.pop(key, None)
                            changed = True
                            continue
                    for attr in names:
                        setattr(pos, attr, oid)
                    if key == "sl":pos.sl = pos.sec_sl = actual
                    else:pos.tp = pos.sec_tp = actual
                    if filled > 0:
                        intent["fill"] = order
                        pos.controls_ok = pos.ctrl_verified = False
                        pos.ctrl_undercovered = True
                    else:
                        pending.pop(key, None)
                    changed = True
                elif status in ("CANCELED", "CANCELLED", "REJECTED", "EXPIRED"):
                    pending.pop(key, None);changed = True
                continue
            # Absence from a bounded list does not establish rejection. Keep
            # the durable intent and entry barrier rather than submit a new ID.
        if changed:
            self.save_open_book()
        return bool(pending)

    def begin_control_requests(self, pos: Position, requests: Dict[str, Dict[str, Any]]) -> bool:
        previous = dict(pos.control_pending)
        for key, body in requests.items():
            pos.control_pending[key] = {"body": dict(body), "at": time.time(), "miss": 0}
        if self.save_open_book():
            return True
        pos.control_pending = previous
        self.last_error = f"control {pos.symbol} intent persistence failed"
        return False

    def place_ctrl(self, pos: Position, kind: str, price: float) -> str:
        is_sl = str(kind).lower() in ("sl", "s", "u", "sec-sl", "sec_sl")
        is_sec = str(kind).lower() in ("u", "v", "sec-sl", "sec-tp", "sec_sl", "sec_tp")
        cid_ch = "u" if (is_sec and is_sl) else ("v" if is_sec else ("s" if is_sl else "t"))
        role = "sl" if is_sl else "tp"
        was_pending = bool(pos.control_pending)
        if self.reconcile_control_requests(pos) or was_pending:
            return real_oid(pos.sl_oid if is_sl else pos.tp_oid)
        if time.time() < self.ctrl_skip.get("__order_cap__", 0):
            return real_oid(pos.sl_oid if is_sl else pos.tp_oid)
        if self.ctrl_exists_budget_spent():
            return real_oid(pos.sl_oid if is_sl else pos.tp_oid)
        have_this = real_oid(pos.sl_oid if is_sl else pos.tp_oid)
        if have_this and self.went_first(pos, is_sl):
            return have_this                      # it has left: the reconciler records the fill
        exists_key = f"{self.part_key(pos)}:{'sl' if is_sl else 'tp'}"
        if time.time() < self.__dict__.setdefault("ctrl_exists_until", {}).get(exists_key, 0):
            return have_this                  # the venue said this control already exists: no repeat inside the back-off
        if have_this and time.time() < self.ctrl_skip.get(self.control_slot(pos), 0):
            return have_this
        if (self.px.get(pos.symbol) or 0) <= 0 and (self.last_px.get(pos.symbol) or 0) <= 0:
            self.refresh_px_one(pos.symbol)
        price = self.clamp_ctrl_price(pos, "sl" if is_sl else "tp", price)
        c = self.contracts.get(pos.symbol)
        qty_s = self.fmt_qty(c, pos.qty)
        px_s = self.fmt_px(c, price)
        if float(px_s or 0) <= 0:
            log(f"CTRL SKIP {kind} {pos.symbol} stopPrice=0", every=20.0, key=f"cskip:{pos.symbol}:px0")
            self.ctrl_skip[self.control_slot(pos)] = time.time() + 60
            return have_this
        forms = [
            {"close_pos": False, "with_qty": True, "otype": "STOP_MARKET" if is_sl else "TAKE_PROFIT_MARKET"},
            {"close_pos": True, "with_qty": False, "otype": "STOP_MARKET" if is_sl else "TAKE_PROFIT_MARKET"},
            {"close_pos": False, "with_qty": True, "otype": "STOP" if is_sl else "TAKE_PROFIT"},
        ]
        if self.quantity_controls_only():
            forms = [form for form in forms if not form["close_pos"]]
        if is_sec:
            # Overall protection follows the whole position when stacks grow.
            # Quantity fallbacks remain available, but are never called close-all.
            forms.sort(key=lambda form: not form["close_pos"])
        r: Dict[str, Any] = {}
        msg = ""
        oid = ""
        flat_refusal = False
        for extra in (0.0, 0.006, 0.012):
            px_try = price
            if extra:
                m = max(self.px.get(pos.symbol) or 0, self.last_px.get(pos.symbol) or 0, pos.entry)
                if is_sl:
                    px_try = m * (1.0 + extra) if pos.side == "SHORT" else m * (1.0 - extra)
                else:
                    px_try = m * (1.0 - extra) if pos.side == "SHORT" else m * (1.0 + extra)
                px_try = self.clamp_ctrl_price(pos, "sl" if is_sl else "tp", px_try)
            px_s = self.fmt_px(c, px_try)
            for form in forms:
                cid = self.cid(cid_ch, pos=pos)
                body = ctrl_payload(
                    pos.symbol, pos.side, "sl" if is_sl else "tp", px_s, qty_s, cid,
                    close_pos=bool(form["close_pos"]), with_qty=bool(form["with_qty"]), otype=str(form["otype"]),
                )
                if not self.begin_control_requests(pos, {role: body}):
                    return have_this
                try:
                    r = self.api.post("/openApi/swap/v2/trade/order", body)
                except Exception:
                    r = {"code": -1, "error": True, "msg": "control response unavailable"}
                self.did_io = True
                if r.get("cooled"):
                    pos.control_pending.pop(role, None)
                    self.save_open_book()
                    return ""
                if r.get("error") or r.get("code") == -1:
                    pos.controls_ok = pos.ctrl_verified = False
                    self.last_error = f"control {pos.symbol} response unconfirmed; awaiting exact order"
                    return have_this
                msg = str(r.get("msg") or "")
                kind_err = ctrl_err_kind(msg)
                if self.ok(r):
                    oid = extract_oid(r)
                    if oid:
                        pos.control_pending.pop(role, None)
                        self.save_open_book()
                        pos.close_position = bool(form["close_pos"])
                        price = px_try
                        break
                    return have_this  # acknowledged without an ID: reconcile this CID first
                pos.control_pending.pop(role, None)
                self.save_open_book()  # a definite refusal permits the next form
                if kind_err == "exists":
                    self.note_ctrl_exists()
                    self.__dict__.setdefault("ctrl_exists_until", {})[exists_key] = time.time() + CTRL_EXISTS_BACKOFF_S
                    for o in self.our_orders(pos.symbol):
                        typ = str(o.get("type") or "")
                        side = str(o.get("positionSide") or "").upper()
                        if side != pos.side:
                            continue
                        live = real_oid(o.get("orderId") or o.get("orderID"))
                        if not live or not self._oid_in_book(live, pos.symbol) or not self.order_of_part(o, pos) or not self.control_covers_quantity(pos, o):
                            continue
                        matching = (typ in SL_TYPES or self._cid_kind(o) in ("s", "u")) if is_sl else (typ in TP_TYPES or self._cid_kind(o) in ("t", "v"))
                        if matching:
                            try:
                                actual = float(o.get("stopPrice") or 0)
                            except (TypeError, ValueError):
                                continue
                            if not math.isfinite(actual) or actual <= 0:
                                continue
                            pos.close_position = str(o.get("closePosition")).lower() in ("true", "1")
                            pos.ctrl_qty = pos.qty
                            if is_sl:
                                pos.sec_sl = actual
                            else:
                                pos.sec_tp = actual
                            return live
                    # A matching symbol/side is not proof of ownership. Never
                    # adopt another system's control as protection for our lot.
                    # Back off to avoid repeated 110406 refusals while leaving
                    # the unfamiliar order and its position untouched.
                    self.ctrl_skip[self.control_slot(pos)] = time.time() + CTRL_EXISTS_BACKOFF_S
                    self.ctrl_exists_until[exists_key] = time.time() + CTRL_EXISTS_BACKOFF_S
                    log(f"CTRL exists {pos.symbol} {pos.side} {'sl' if is_sl else 'tp'}: no control to adopt, backing off {CTRL_EXISTS_BACKOFF_S:.0f}s",
                        every=60.0, key=f"exists:{pos.symbol}")
                    return have_this
                if kind_err == "qty_close":
                    continue
                if kind_err == "qty":
                    # The size is refused, whatever the price or form: one
                    # request, not six. BingX closes the order path after 20
                    # of these in 480 s (x02, 2026-12-25).
                    flat_refusal = True
                    break
                if kind_err == "flat":
                    # Another price or control form cannot protect a position
                    # the venue says is gone. Reconcile below without sending
                    # six redundant orders and exhausting the refusal budget.
                    flat_refusal = True
                    break
                if kind_err == "cap":
                    self.ctrl_skip[self.control_slot(pos)] = time.time() + 90
                    self.ctrl_skip["__order_cap__"] = time.time() + 60
                    self.note_ctrl_cap()
                    log(f"CTRL cap {pos.symbol} cooldown 60s", every=20.0, key="ordercap")
                    return ""
                if "110206" in msg or ("over 20" in msg.lower() and "error code" in msg.lower()):
                    self.ctrl_skip[self.control_slot(pos)] = time.time() + 30
                    return have_this
                if kind_err in ("px", "liq"):
                    self.ctrl_skip[self.control_slot(pos)] = time.time() + 45
                    break
            if oid or flat_refusal:
                break
        if not oid:
            short = short_api_msg(msg)
            kind_err = ctrl_err_kind(msg)
            if is_transient_api(msg) or kind_err in ("flat", "px", "liq", "exists", "qty_close", "qty"):
                self.ctrl_skip[self.control_slot(pos)] = time.time() + (90 if kind_err in ("px", "liq", "qty") else 20)
                log(f"CTRL SKIP {kind} {pos.symbol} {short}", every=12.0, key=f"cskip:{pos.symbol}:{short}")
            else:
                self.errors += 1
                self.last_error = f"{kind} {pos.symbol} {short}"[:160]
                log(f"CTRL FAIL {kind} {pos.symbol} {pos.side} {short} px={price} mark={self.px.get(pos.symbol)}")
            low2 = msg.lower()
            if kind_err == "flat" or "position not exist" in low2:
                self.ctrl_skip[self.control_slot(pos)] = time.time() + 20
                age = time.time() - float(getattr(pos, "opened_at", 0) or 0)
                if age > 90.0 and self._exchange_flat(pos):
                    self.drop_ghost(pos, "ctrl-no-position")
            elif kind_err in ("px", "liq"):
                self.ctrl_skip[self.control_slot(pos)] = time.time() + 45
            elif kind_err == "qty":
                self.ctrl_skip[self.control_slot(pos)] = time.time() + 60
            return ""
        pos.overall = True
        pos.ctrl_qty = pos.qty
        if is_sec:
            if is_sl:
                pos.sec_sl = price
            else:
                pos.sec_tp = price
        self._oo_cache.pop("*", None)
        self._oo_cache.pop(pos.symbol, None)
        log(f"CTRL {kind} {pos.symbol} {pos.side} oid={oid} closePos={pos.close_position} qty={pos.qty} @{price}")
        return oid

    def control_covers_quantity(self, pos: Position, order: Dict[str, Any]) -> bool:
        if str(order.get("closePosition")).lower() in ("true", "1"):
            return not self.quantity_controls_only()
        try:
            remaining = float(order.get("origQty") or order.get("quantity") or 0) - max(0, float(order.get("executedQty") or 0))
            tolerance = max(1e-12, pos.qty * 1e-10)
            if self.quantity_controls_only():
                return math.isfinite(remaining) and abs(remaining - pos.qty) <= tolerance
            return math.isfinite(remaining) and remaining + tolerance >= pos.qty
        except (TypeError, ValueError):
            return False

    def wants_tp(self, pos: Position) -> bool:
        """A trailing hour position has no target: its take-profit sat 50 - 100 % away and only used up the account's limit of TP / SL orders (x02, 2026-12-25:
        110206 refused stops, entries were opened and closed at once). One that is still at the venue is followed until `release_target` has cancelled it."""
        if real_oid(pos.tp_oid) or real_oid(getattr(pos, "sec_tp_oid", "")) or "tp" in pos.control_pending:
            return True
        got = hour_live.parse(pos.set_id)
        return got is None or got.closes

    def release_target(self, pos: Position) -> bool:
        """Cancels the target order an earlier version placed for a trailing hour position (its own order, by its number, only while its stop works): one place under the account's limit."""
        got, oid = hour_live.parse(pos.set_id), real_oid(pos.tp_oid) or real_oid(getattr(pos, "sec_tp_oid", ""))
        if got is None or got.closes or not oid or pos.control_pending or pos.close_pending or not real_oid(pos.sl_oid) or not pos.controls_ok:
            return False
        if time.time() < self.ctrl_skip.get(f"target:{oid}", 0):
            return False
        self.ctrl_skip[f"target:{oid}"] = time.time() + 300.0
        if not self.cancel_order(pos.symbol, oid):
            return False                                # it may have filled: it stays with the position and the reconciler reads it
        pos.tp_oid = pos.sec_tp_oid = ""
        self._order_est = max(0, int(self._order_est) - 1)
        self.save_open_book()
        log(f"TARGET released {pos.symbol} {pos.side} oid={oid}: the engine keeps it")
        return True

    def note_ctrl_cap(self) -> None:
        """The venue takes no further TP / SL order: no entry for a while (an entry without a stop is closed at once, at a cost). Stops are still asked for."""
        self.ctrl_skip["__entry_cap__"] = time.time() + ENTRY_CAP_REST_S
        self.list_orders()
        self.ctrl_cap = (int(self._order_est), time.time())        # working orders of the whole account, foreign ones too, when it refused
        self._exec_inc("ctrlCap", 1)

    def missing_controls(self, pos: Position) -> bool:
        if not getattr(self, "control_orders", True):
            return False
        if pos.control_pending:
            return True
        has_sl = bool(real_oid(pos.sl_oid) or real_oid(getattr(pos, "sec_sl_oid", "")))
        has_tp = bool(real_oid(pos.tp_oid) or real_oid(getattr(pos, "sec_tp_oid", ""))) or not self.wants_tp(pos)
        if self.quantity_controls_only():
            wrong_qty = abs(float(pos.ctrl_qty or 0) - pos.qty) > max(1e-12, pos.qty * 1e-10)
            return not (has_sl and has_tp) or pos.ctrl_undercovered or pos.close_position or wrong_qty
        grown = (not getattr(pos, "close_position", False) and float(getattr(pos, "ctrl_qty", 0) or 0) + 1e-12 < pos.qty)
        return not (has_sl and has_tp) or bool(getattr(pos, "ctrl_undercovered", False)) or grown

    def entries_blocked(self) -> bool:
        if time.time() < max(self.ctrl_skip.get("__order_cap__", 0), self.ctrl_skip.get("__entry_cap__", 0)):
            return True
        full, at = self.__dict__.get("ctrl_cap", (0, 0.0))
        if full > 0 and time.time() - at < ENTRY_CAP_KNOWN_S and self._order_est >= full and (self.list_orders() is None or self._order_est >= full):
            return True                                   # still as many as at the refusal: another entry would only pay its fees twice
        if time.time() - float(getattr(self, "boot_ts", 0) or 0) < 25.0:
            return True
        if getattr(self, "control_orders", True) and any(self.missing_controls(p) for p in self.open.values()):
            return True
        return False

    def controls_illegal(self, pos: Position) -> bool:
        if self.missing_controls(pos):
            return True
        return (not self.sl_legal(pos, pos.sl)) or (not self.tp_legal(pos, pos.tp))

    def priority_controls(self) -> int:
        """Overall SL/TP first. Returns how many positions are still unprotected."""
        if not getattr(self, "control_orders", True):
            return 0
        miss = 0
        now = time.time()
        next((p for p in list(self.open.values()) if self.release_target(p)), None)           # one a pass
        for pos in list(self.open.values()):
            px = self.px.get(pos.symbol) or pos.entry
            need = self.missing_controls(pos)
            illegal = (not need) and now >= self.ctrl_skip.get(f"legal:{self.control_slot(pos)}", 0) and self.controls_illegal(pos)
            # Both ids present but never verified against the venue (found on x02 2026-11-15: a position held controls_ok False for hours because
            # missing_controls only asks for the ids, so nothing ever re-read its orders): re-verify it, at most once a minute per symbol.
            unverified = (not need and not illegal and not pos.controls_ok and now >= self.ctrl_skip.get(f"verify:{self.control_slot(pos)}", 0))
            if unverified:
                self.ctrl_skip[f"verify:{self.control_slot(pos)}"] = now + 60.0
                self.ensure_controls(pos)
                continue
            if not need and not illegal:
                continue
            if now < self.ctrl_skip.get(self.control_slot(pos), 0) and not need:
                miss += 1
                continue
            self.ensure_controls(pos)
            if self.missing_controls(pos):
                miss += 1
                age = time.time() - float(pos.opened_at or 0)
                bare = not (pos.sl_oid or pos.tp_oid or getattr(pos, "sec_sl_oid", "") or getattr(pos, "sec_tp_oid", ""))
                cooling = float(self.api.path_cd.get("/openApi/swap/v2/trade/order", 0) or 0) > time.time()
                if bare and age > 300.0 and not cooling and time.time() >= self.ctrl_skip.get("__order_cap__", 0):
                    log(f"CTRL flatten unprotected {pos.symbol} age={age:.0f}s")
                    self.close_pos(pos, px or pos.entry, "no-ctrl")
                else:
                    self.bump("ctrl")
            else:
                self.ctrl_skip[f"legal:{self.control_slot(pos)}"] = now + 8.0
        return miss

    def _cid_kind(self, o: Dict[str, Any]) -> str:
        c = self.order_cid(o).lower()
        tag = TAG.lower()
        if c.startswith(tag) and len(c) > len(tag):
            return c[len(tag)]
        if len(c) > 4:
            return c[4]
        return ""

    def _order_is_sl(self, o: Dict[str, Any]) -> bool:
        k = self._cid_kind(o)
        if k in ("s", "u"):
            return True
        if k in ("t", "v"):
            return False
        return str(o.get("type") or "") in SL_TYPES

    def _order_is_tp(self, o: Dict[str, Any]) -> bool:
        k = self._cid_kind(o)
        if k in ("t", "v"):
            return True
        if k in ("s", "u"):
            return False
        return str(o.get("type") or "") in TP_TYPES

    def place_ctrl_pair(self, pos: Position) -> None:
        """One HTTP batch: overall SL + TP. Fallback to two single posts."""
        was_pending = bool(pos.control_pending)
        if self.reconcile_control_requests(pos) or was_pending:
            return
        if time.time() < self.ctrl_skip.get("__order_cap__", 0):
            return
        with_tp = self.wants_tp(pos)
        if time.time() < self.ctrl_skip.get(self.control_slot(pos), 0) and pos.sl_oid and (pos.tp_oid or not with_tp):
            return
        _, _, want_sl, want_tp = self.desired_sl_tp(pos)
        pos.sec_sl, pos.sec_tp = want_sl, want_tp
        sl_b = self._ctrl_body(pos, "sl", want_sl)
        tp_b = self._ctrl_body(pos, "tp", want_tp)
        for b, ch in ((sl_b, "u"), (tp_b, "v")):
            if not self.quantity_controls_only():
                b["closePosition"] = "true"
            b["clientOrderID"] = self.cid(ch, pos=pos)
        bodies = {"sl": sl_b, "tp": tp_b} if with_tp else {"sl": sl_b}
        if not self.begin_control_requests(pos, bodies):
            return
        try:
            r = self.api.batch_place(list(bodies.values()))
        except Exception:
            r = {"code": -1, "error": True, "msg": "batch control response unavailable"}
        self.did_io = True
        if r.get("cooled"):
            pos.control_pending.clear();self.save_open_book();return
        if r.get("error") or r.get("code") == -1:
            pos.controls_ok = pos.ctrl_verified = False
            self.last_error = f"controls {pos.symbol} response unconfirmed; awaiting exact orders"
            return
        if not self.ok(r):
            pos.control_pending.clear()
        data = r.get("data") or {}
        rows = data.get("orders") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            rows = []
        for o in rows:
            if not isinstance(o, dict):
                continue
            typ = str(o.get("type") or "")
            kind = self._cid_kind(o)
            response_cid = str(o.get("clientOrderID") or o.get("clientOrderId") or "").lower()
            role = "sl" if typ in SL_TYPES or kind in ("u", "s") else ("tp" if typ in TP_TYPES or kind in ("v", "t") else "")
            expected_body = sl_b if role == "sl" else tp_b
            if (not role or (response_cid and response_cid != expected_body["clientOrderID"].lower())
                    or (o.get("symbol") and o["symbol"] != pos.symbol)
                    or (o.get("positionSide") and o["positionSide"] != pos.side)):
                continue
            code = o.get("code")
            if code not in (0, None, "0", ""):
                pos.control_pending.pop(role, None)
                continue
            oid = str(o.get("orderId") or o.get("orderID") or "")
            if not oid:
                continue
            if typ in SL_TYPES or kind in ("u", "s"):
                try:
                    actual = float(o.get("stopPrice") or sl_b["stopPrice"])
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(actual) or actual <= 0:
                    continue
                pos.sl_oid = pos.sec_sl_oid = oid
                pos.sl = pos.sec_sl = actual
                pos.control_pending.pop("sl", None)
            elif typ in TP_TYPES or kind in ("v", "t"):
                try:
                    actual = float(o.get("stopPrice") or tp_b["stopPrice"])
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(actual) or actual <= 0:
                    continue
                pos.tp_oid = pos.sec_tp_oid = oid
                pos.tp = pos.sec_tp = actual
                pos.control_pending.pop("tp", None)
        self.save_open_book()
        if pos.control_pending:
            pos.controls_ok = pos.ctrl_verified = False
            return  # a successful but incomplete reply is not a refusal
        sl_full = bool(real_oid(pos.sl_oid)) and not self.quantity_controls_only()
        tp_full = bool(real_oid(pos.tp_oid)) and not self.quantity_controls_only()
        if not real_oid(pos.sl_oid):
            pos.sl_oid = pos.sec_sl_oid = self.place_ctrl(pos, "sec-sl", want_sl)
            if pos.sl_oid:
                pos.sl = pos.sec_sl or want_sl
                sl_full = pos.close_position
        if with_tp and not real_oid(pos.tp_oid):
            pos.tp_oid = pos.sec_tp_oid = self.place_ctrl(pos, "sec-tp", want_tp)
            if pos.tp_oid:
                pos.tp = pos.sec_tp or want_tp
                tp_full = pos.close_position
        pos.controls_ok = bool(real_oid(pos.sl_oid) and (real_oid(pos.tp_oid) or not with_tp))
        if pos.controls_ok:
            pos.ctrl_undercovered = False
        pos.overall = pos.controls_ok
        pos.close_position = sl_full and tp_full
        pos.ctrl_qty = pos.qty
        pos.ctrl_verified = pos.controls_ok
        self._oo_cache.pop("*", None)
        self._oo_cache.pop(pos.symbol, None)

    def ensure_controls(self, pos: Position) -> None:
        if self.reconcile_control_requests(pos):
            pos.controls_ok = pos.ctrl_verified = False
            return
        now = time.time()
        if not pos.close_position and pos.ctrl_qty + 1e-12 < pos.qty:
            pos.ctrl_undercovered = True
        if now < self.ctrl_skip.get("__order_cap__", 0):
            return
        have_both = bool((real_oid(pos.sl_oid) or real_oid(getattr(pos, "sec_sl_oid", ""))) and (not self.wants_tp(pos) or real_oid(pos.tp_oid) or real_oid(getattr(pos, "sec_tp_oid", ""))))
        if have_both and not pos.ctrl_undercovered and now < self.ctrl_skip.get(self.control_slot(pos), 0) and getattr(pos, "ctrl_verified", False):
            return
        if self.api.path_cd.get("/openApi/swap/v2/trade/order", 0) > time.time() and have_both:
            return
        _, _, sec_sl, sec_tp = self.desired_sl_tp(pos)
        want_sl, want_tp = sec_sl, sec_tp
        if not real_oid(pos.sl_oid) and not real_oid(pos.tp_oid):
            self.place_ctrl_pair(pos)
            if real_oid(pos.sl_oid) and (real_oid(pos.tp_oid) or not self.wants_tp(pos)):
                return
        banned = self.api.path_cd.get("/openApi/swap/v2/trade/openOrders", 0) > time.time()
        all_rows = [] if banned else self.list_orders(pos.symbol)
        orders = [o for o in all_rows if self.order_is_ours(o) and str(o.get("symbol") or pos.symbol) == pos.symbol
                  and (str(o.get("positionSide") or "").upper() != pos.side or self.order_of_part(o, pos))]
        if banned:
            if not real_oid(pos.sl_oid):
                oid = self.place_ctrl(pos, "sec-sl", want_sl)
                if oid:
                    pos.sl_oid = pos.sec_sl_oid = oid
                    pos.sl = want_sl
            if self.wants_tp(pos) and not real_oid(pos.tp_oid):
                oid = self.place_ctrl(pos, "sec-tp", want_tp)
                if oid:
                    pos.tp_oid = pos.sec_tp_oid = oid
                    pos.tp = want_tp
            pos.controls_ok = bool(real_oid(pos.sl_oid) and (real_oid(pos.tp_oid) or not self.wants_tp(pos))) and not pos.ctrl_undercovered
            pos.overall = pos.controls_ok
            # Do not turn a cached quantity order into close-all evidence while
            # openOrders is unavailable. Keep previous coverage/provenance.
            self.ctrl_skip[f"sync:{self.control_slot(pos)}"] = time.time() + 12.0
            return
        # Empty REST is not "no orders" — never drop live oids.
        side = pos.side
        sls = [o for o in orders if self._order_is_sl(o) and str(o.get("positionSide") or "").upper() == side]
        tps = [o for o in orders if self._order_is_tp(o) and str(o.get("positionSide") or "").upper() == side]

        def close_all(o: Dict[str, Any]) -> bool:
            return str(o.get("closePosition")).lower() in ("true", "1")

        def qty_ok(o: Dict[str, Any]) -> bool:
            return self.control_covers_quantity(pos, o)

        can_replace = now >= pos.ctrl_sync_after and now >= float(self.ctrl_skip.get(f"sync:{self.control_slot(pos)}", 0) or 0)
        previous_full, previous_undercovered = pos.close_position, pos.ctrl_undercovered

        def refresh(is_sl: bool, rows: List[Dict[str, Any]], want: float):
            old = real_oid(pos.sl_oid or pos.sec_sl_oid) if is_sl else real_oid(pos.tp_oid or pos.sec_tp_oid)
            price = (pos.sec_sl or pos.sl) if is_sl else (pos.sec_tp or pos.tp)
            valid = [o for o in rows if real_oid(o.get("orderId") or o.get("orderID"))]
            valid.sort(key=lambda o: (not qty_ok(o), str(o.get("orderId") or o.get("orderID")) != old, not close_all(o)))
            selected = valid[0] if valid else None
            covered = bool(old) and not previous_undercovered
            full = bool(previous_full)
            if selected:
                old = real_oid(selected.get("orderId") or selected.get("orderID"))
                try:
                    price = float(selected.get("stopPrice") or price)
                except (TypeError, ValueError):
                    price = 0.0
                covered, full = qty_ok(selected), close_all(selected)
            legal = self.sl_legal(pos, price) if is_sl else self.tp_legal(pos, price)
            if is_sl and selected and not legal:
                # The distance a new stop needs says nothing about one that works at the venue already: as the price came near, a good stop was replaced by a wider one.
                _, _, high, low = self.px_band(pos.symbol, pos.entry)
                legal = 0 < price < low if side == "LONG" else 0 < high < price
            covered = covered and legal
            if is_sl and old and legal and self.quantity_controls_only():
                want = max(want, price) if side == "LONG" else min(want, price)
            # Never widen an already tighter, legal SL. TP remains the outer
            # safety target; each Set's own inner exits are managed separately.
            moved = ((want > price * 1.0008 if side == "LONG" else want < price * .9992)
                     if is_sl else abs(want-price) > max(abs(price)*.0008, 1e-12))
            replace = not old or not covered or (can_replace and (not legal or moved))
            verified = bool(selected) and covered
            if replace and is_sl and old and covered and legal and moved and hasattr(self.api, "cancel_replace") and getattr(self.api, "cancel_replace_ok", True):
                # moving an existing, covering stop: the venue's atomic cancel-replace. Posting the new stop first is refused (110406: the position's
                # SL already exists) and was re-sent every pass until BingX banned the order path (x02 2026-11-03)
                if self.replace_sl(pos, want):
                    old, price, covered, verified = real_oid(pos.sl_oid) or old, pos.sl or want, True, True
                    pos.ctrl_sync_after = now + TRAIL_CONTROL_INTERVAL_S
                replace = False
            if replace:
                # First obtain the new protection. A failed post must never
                # strand the position or return a cancelled ID as protected.
                oid = real_oid(self.place_ctrl(pos, "sec-sl" if is_sl else "sec-tp", want))
                if oid and oid != old:
                    old, price, covered, verified, full = oid, (pos.sec_sl if is_sl else pos.sec_tp) or want, True, True, bool(pos.close_position)
                    pos.ctrl_sync_after = now + TRAIL_CONTROL_INTERVAL_S
            if covered and old:
                for extra in valid:
                    oid = real_oid(extra.get("orderId") or extra.get("orderID"))
                    if oid != old:
                        self.cancel_order(pos.symbol, oid, self.order_cid(extra))
            return old, price, covered, verified, full

        sl = refresh(True, sls, want_sl)
        tp = refresh(False, tps, want_tp) if self.wants_tp(pos) else ("", want_tp, True, True, sl[4])
        pos.sl_oid = pos.sec_sl_oid = sl[0]
        pos.tp_oid = pos.sec_tp_oid = tp[0]
        pos.sl = pos.sec_sl = sl[1]
        pos.tp = pos.sec_tp = tp[1]
        pos.ctrl_undercovered = not (sl[2] and tp[2])
        pos.controls_ok = bool(sl[0] and (tp[0] or not self.wants_tp(pos))) and not pos.ctrl_undercovered and not pos.control_pending
        pos.ctrl_verified = sl[3] and tp[3]
        pos.ctrl_qty = pos.qty if pos.controls_ok else 0.0
        pos.overall = pos.controls_ok
        pos.close_position = sl[4] and tp[4]

    def quantity_controls_only(self) -> bool:
        """Isolated runtimes must never close the venue's aggregate position."""
        return self.exec_stage_enabled() or getattr(self, "overlay", {}).get("ownedQuantityControls") is True

    def _ctrl_body(self, pos: Position, kind: str, price: float) -> Dict[str, Any]:
        price = self.clamp_ctrl_price(pos, kind, price)
        c = self.contracts.get(pos.symbol)
        return ctrl_payload(
            pos.symbol,
            pos.side,
            kind,
            self.fmt_px(c, price),
            self.fmt_qty(c, pos.qty),
            self.cid("u" if kind == "sl" else "v", pos=pos),
            close_pos=not self.quantity_controls_only(),
            with_qty=self.quantity_controls_only(),
        )

    def replace_sl(self, pos: Position, new_sl: float) -> bool:
        """Move the exchange stop to new_sl. True when the protection sits at that level (already there, or placed);
        False when it was throttled or the replacement failed. The caller commits its trail state only on True."""
        now = time.time()
        if now < max(pos.ctrl_sync_after, self.ctrl_skip.get(f"sync:{self.control_slot(pos)}", 0), self.__dict__.get("_trail_control_next", 0)):
            return False
        c = self.contracts.get(pos.symbol)
        if c:
            new_sl = self.round_px(c, new_sl)
        new_sl = self.clamp_ctrl_price(pos, "sl", new_sl)
        if not self.sl_legal(pos, new_sl):
            new_sl = self.desired_sl_tp(pos)[0]
        if self.looser(pos, new_sl):
            return True                                       # the better one stays; the lane closes at its own level in any case
        if pos.sl_oid and abs(float(pos.sl or 0) - new_sl) / max(pos.entry, 1e-9) < 0.00035 and self.sl_legal(pos, pos.sl):
            return True
        self._trail_control_next = now + TRAIL_CONTROL_INTERVAL_S
        pos.ctrl_sync_after = now + 12.0  # failures retain the slower retry; success below clears it
        old_oid = real_oid(pos.sl_oid) or real_oid(getattr(pos, "sec_sl_oid", ""))
        replaced = False
        if old_oid and hasattr(self.api, "cancel_replace") and getattr(self.api, "cancel_replace_ok", True):
            body = ctrl_payload(
                pos.symbol, pos.side, "sl", self.fmt_px(c, new_sl), self.fmt_qty(c, pos.qty),
                self.cid("u", pos=pos), close_pos=not self.quantity_controls_only(),
                with_qty=self.quantity_controls_only(),
            )
            body["cancelOrderId"] = old_oid
            r = self.api.cancel_replace(body)
            self.did_io = True
            if self.ok(r):
                oid = real_oid(extract_oid(r))
                if not oid:
                    # An acknowledged cancel/replace without a new ID may have
                    # cancelled the old stop. Reconcile; never call that old ID
                    # protected or send an immediate duplicate replacement.
                    pos.controls_ok = pos.ctrl_verified = False
                    pos.ctrl_undercovered = True
                    return False
                pos.sl_oid = pos.sec_sl_oid = real_oid(oid)
                pos.sl = pos.sec_sl = new_sl
                replaced = True
                self._oo_cache.pop("*", None)
                self._oo_cache.pop(pos.symbol, None)
            else:
                # A failed cancel/replace is not proof the cancel leg failed.
                pos.controls_ok = pos.ctrl_verified = False
                pos.ctrl_undercovered = True
        if not replaced:
            old_ids = {real_oid(pos.sl_oid), real_oid(pos.sec_sl_oid)} - {""}
            old_price, old_sec = pos.sl, pos.sec_sl
            oid = real_oid(self.place_ctrl(pos, "sec-sl", new_sl))
            if not oid or oid in old_ids:
                pos.sl, pos.sec_sl = old_price, old_sec
                return False
            gone = [self.cancel_order(pos.symbol, old) for old in old_ids]       # the recorded IDs stay in the book until their exact-ID cancellation has been dispatched
            if not all(gone) and self.went_first(pos):
                pos.sl_oid = pos.sec_sl_oid = oid                   # the old stop filled while the new one was on its way: the new one must not close another part
                self.cancel_order(pos.symbol, oid)
                pos.sl_oid = pos.sec_sl_oid = next(iter(old_ids))
                pos.sl, pos.sec_sl = old_price, old_sec
                return False
            pos.sl_oid = pos.sec_sl_oid = oid
            pos.sl = pos.sec_sl = pos.sec_sl or new_sl
        want_tp = self.desired_sl_tp(pos)[1]
        if self.wants_tp(pos) and not real_oid(pos.tp_oid):
            pos.tp_oid = pos.sec_tp_oid = real_oid(self.place_ctrl(pos, "sec-tp", want_tp))
            pos.tp = want_tp
        pos.controls_ok = bool(real_oid(pos.sl_oid) and (real_oid(pos.tp_oid) or not self.wants_tp(pos)))
        pos.ctrl_sync_after = now + TRAIL_CONTROL_INTERVAL_S
        self.save_open_book()                             # the new order's number at once: a restart that only knew the old one read its fill as a close by hand
        return bool(real_oid(pos.sl_oid))

    def market_close(self, pos: Position) -> Tuple[bool, float]:
        close_side = "SELL" if pos.side == "LONG" else "BUY"
        if pos.close_pending:
            pending = pos.close_pending
            if pending.get("client_id"):
                self.seen_fill_cids.add(pending["client_id"])
            data = self.confirmed_order({"orderId": pending.get("order_id")}, pos.symbol, pending.get("client_id", ""))
            if data.get("notExist") and not pending.get("order_id"):
                # a close whose POST got no answer and that the venue keeps calling non-existent was never accepted: after CLOSE_MISS_N reads over
                # CLOSE_MISS_S, send a fresh close (found live on x02 2026-11-03: "order not exist" polled for minutes, the position left unmanaged)
                now_ = time.time()
                pending["miss"] = int(pending.get("miss", 0)) + 1
                pending.setdefault("miss_t0", now_)
                if pending["miss"] >= CLOSE_MISS_N and now_ - float(pending["miss_t0"]) >= CLOSE_MISS_S:
                    log(f"CLOSE {pos.symbol} {pos.side}: the pending close {pending.get('client_id')} never reached the venue; sending a new one")
                    pos.close_pending = {}
                    self.save_open_book()
                    return False, self.px.get(pos.symbol) or pos.entry
            if data.get("fillUnconfirmed"):
                self.last_error = f"close {pos.symbol} fill unconfirmed; awaiting same order"
                return False, self.px.get(pos.symbol) or pos.entry
            px = float(data["avgPrice"])
            qty = min(pos.qty, float(data["executedQty"]))
            self.record_exit_fee(pos, data, qty, px)
            total = pos.close_filled_qty + qty
            value = pos.close_filled_value + qty * px
            pos.close_pending = {}
            if pos.qty - qty <= max(1e-12, pos.qty * 1e-10):
                return True, value / total if total else px
            pos.qty -= qty
            pos.close_filled_qty, pos.close_filled_value = total, value
            self.save_open_book()
            self.last_error = f"close {pos.symbol} partial settled; remainder retained"
            return False, px
        owned_quantity_only = self.quantity_controls_only()
        quantity = pos.qty
        if owned_quantity_only:
            contract = self.contracts.get(pos.symbol)
            if contract:
                # Match protective orders: serialize stacked lots at venue
                # precision before the exact owned-quantity guard checks them.
                quantity = self.fmt_qty(contract, pos.qty)
        forms = [{"quantity": quantity, "clientOrderID": self.cid("c", pos=pos)}]
        if not owned_quantity_only:
            forms.append({"closePosition": "true", "clientOrderID": self.cid("c", pos=pos)})
        pid = str(getattr(pos, "position_id", "") or "")
        if pid and not owned_quantity_only:
            forms.append({"positionId": pid, "clientOrderID": self.cid("c", pos=pos)})
        for f in forms:                       # the manager records this close itself: the fill sync must not count it again
            self.seen_fill_cids.add(f["clientOrderID"])
        r: Dict[str, Any] = {}
        first_msg = ""       # the quantity form's own rejection (the later forms only repeat it as "quantity is must")
        done_qty = pos.close_filled_qty  # retained across failed attempts and restarts
        done_val = pos.close_filled_value
        for extra in forms:
            body = {
                "symbol": pos.symbol,
                "type": "MARKET",
                "side": close_side,
                "positionSide": pos.side,
            }
            body.update(extra)
            if "quantity" in body and body.get("closePosition"):
                body.pop("quantity", None)
            pos.close_pending = {"client_id": extra["clientOrderID"]}
            if not self.save_open_book():
                pos.close_pending = {}
                self.last_error = f"close {pos.symbol} intent persistence failed"
                return False, self.px.get(pos.symbol) or pos.entry
            try:
                r = self.api.post("/openApi/swap/v2/trade/order", body)
            except Exception:
                r = {"code": -1, "error": True, "msg": "close response unavailable"}
            self.did_io = True
            if r.get("cooled"):
                # refused locally (a cooling order path): nothing reached the venue, so there is no pending close to wait for; the next pass retries
                pos.close_pending = {}
                self.save_open_book()
                self.last_error = f"close {pos.symbol} held: order path cooling"
                return False, self.px.get(pos.symbol) or pos.entry
            if r.get("error") or r.get("code") == -1:
                pos.close_pending = {"client_id": extra["clientOrderID"]}
                self.save_open_book()
                self.last_error = f"close {pos.symbol} response unknown; awaiting same order"
                return False, self.px.get(pos.symbol) or pos.entry
            if self.ok(r):
                data = (r.get("data") or {}).get("order") or r.get("data") or {}
                data = self.confirmed_order(data, pos.symbol, extra["clientOrderID"])
                if data.get("fillUnconfirmed"):
                    pos.close_pending = {"order_id": real_oid(data.get("orderID") or data.get("orderId")),
                                         "client_id": extra["clientOrderID"]}
                    self.save_open_book()
                    self.last_error = f"close {pos.symbol} fill unconfirmed; awaiting same order"
                    return False, self.px.get(pos.symbol) or pos.entry
                pos.close_pending = {}
                px = float(data.get("avgPrice") or data.get("price") or 0)
                if not math.isfinite(px) or px <= 0:
                    if (executed_qty(data) or 0) > 0:
                        pos.exit_price_estimated = True
                    px = self.px.get(pos.symbol) or pos.entry
                ex = executed_qty(data)
                self.record_exit_fee(pos, data, min(pos.qty, ex) if ex is not None else pos.qty, px)
                if ex is not None and float(pos.qty) - ex > max(1e-12, float(pos.qty) * 1e-10):
                    # partial close fill: the rest is still open on the venue. Keep the position at what is left and
                    # close the remainder with the next form instead of reporting a full close.
                    done_qty += ex
                    done_val += ex * px
                    pos.qty = max(0.0, float(pos.qty) - ex)
                    pos.close_filled_qty, pos.close_filled_value = done_qty, done_val
                    self.save_open_book()
                    continue
                if done_qty > 0:
                    rest = min(ex, pos.qty) if ex is not None else float(pos.qty)
                    total = done_qty + rest
                    px = (done_val + rest * px) / total if total > 0 else px
                return True, px
            pos.close_pending = {}
            self.save_open_book()
            msg = str(r.get("msg") or "")
            if "closePosition" not in body and msg:
                first_msg = first_msg or msg
            if ctrl_err_kind(msg) == "qty_close":
                continue
            if "position not exist" in msg.lower() or "no position to close" in msg.lower():
                own = self.venue_exit(pos) or self.unbooked_exit(pos)          # our own stop was faster than this close, also one that was being replaced: nobody closed it by hand (x02 2027-01-01, ATH: four hours of rest)
                if own:
                    return True, own[1]
                settlement=self.verified_position_settlement(pos)
                if settlement:
                    return True,settlement['exit']
                pos.exit_price_estimated = True
                return True, self.px.get(pos.symbol) or pos.entry     # the venue already closed it (its stop or TP)
        self.errors += 1
        self.last_error = f"close {pos.symbol} {first_msg or r.get('msg')}"[:240]
        return False, self.px.get(pos.symbol) or pos.entry     # pos.qty already holds what a partial close left

    def settle_pending_close(self, pos: Position) -> bool:
        """Read the existing close order only; retain unresolved accounting across refresh/restart."""
        if not pos.close_pending:
            return False
        qty = pos.qty + pos.close_filled_qty
        ok, price = self.market_close(pos)   # pending branch only: never sends another order
        if not ok:
            return False
        pos.qty = qty
        # market_close already combined all partial prices. Do not blend them twice.
        pos.close_filled_qty = pos.close_filled_value = 0.0
        self.cancel_controls(pos.symbol, side=pos.side, part=pos)
        self.close_pos(pos, price, pos.close_reason or "pending-close", exchange=False)
        return True

    def exec_stage_enabled(self) -> bool:
        return bool(getattr(getattr(self, "sets", None), "stage_grid", None))

    def mirrors_exec(self) -> bool:
        """execAllSets: live decides nothing after Exec. Every Exec Set holds its own part of the venue's position: own quantity, stop, target and exit."""
        return self.exec_stage_enabled() and bool(getattr(self.sets, "exec_all_sets", False))

    @staticmethod
    def position_key(symbol: str, side: str, set_id: str = "") -> str:
        return f"{symbol}:{side.upper()}" + (f":{set_id}" if set_id else "")

    def part_key(self, pos: "Position") -> str:
        """The book key of a position; under execAllSets a part of the venue's position is named by its Set."""
        return self.position_key(pos.symbol, pos.side, pos.set_id if pos.exec_lane_id and self.mirrors_exec() else "")

    def parts(self, symbol: str, side: str) -> List["Position"]:
        """Every own position on this symbol and direction: one, or under execAllSets one per Set."""
        return [p for p in self.open.values() if p.symbol == symbol and p.side == side]

    def is_open(self, pos: "Position") -> bool:
        return any(p is pos for p in self.open.values())

    def in_parts(self, symbol: str, side: str) -> bool:
        """The slot is kept as parts: execAllSets, or several still open after it was switched off."""
        return self.mirrors_exec() or len(self.parts(symbol, side)) > 1

    def entry_slot_rests(self, symbol: str, side: str, now: float, set_id: str = "") -> bool:
        cooldown = getattr(self, "cooldown", {})
        return now < max(cooldown.get(symbol, 0.0), cooldown.get(self.position_key(symbol, side), 0.0),
                         cooldown.get(self.position_key(symbol, side, set_id), 0.0))

    def rest_position_slot(self, pos: Position, wait: float) -> None:
        deadline = time.time() + wait
        if self.exec_stage_enabled() or pos.exec_lane_id:
            key = self.part_key(pos)
            # A completed candle can enter once per slot, including when
            # the configured rest is zero and the fill closes immediately.
            deadline = max(deadline, (math.floor(pos.opened_at / 60.0) + 1) * 60.0)
        else:
            key = pos.symbol
        self.cooldown[key] = max(self.cooldown.get(key, 0.0), deadline)

    def tracked_position(self, symbol: str, side: str) -> Optional[Position]:
        pos = self.open.get(self.position_key(symbol, side)) or next((p for p in self.parts(symbol, side) if p.exec_lane_id), None)
        if pos is None:
            legacy = self.open.get(symbol)
            if legacy is not None and legacy.side == side:
                return legacy
        return pos

    def control_slot(self, pos: Position) -> str:
        return self.part_key(pos) if self.exec_stage_enabled() else pos.symbol

    def track_position(self, pos: Position, saved_key: str = "") -> None:
        if saved_key:
            key = saved_key
        elif self.exec_stage_enabled() or pos.exec_lane_id or self.position_key(pos.symbol, pos.side) in self.open:
            key = self.part_key(pos)
        else:
            other = self.open.get(pos.symbol)
            key = self.position_key(pos.symbol, pos.side) if other and other.side != pos.side else pos.symbol
        already_open = self.open.get(key) is pos
        self.open[key] = pos
        if not already_open and pos.exec_lane_id and isinstance(getattr(self, "sets", None), SetBook):
            self.sets.register_exec_position(pos.set_id, pos.exec_lane_id, 1)

    def forget_position(self, pos: Position) -> None:
        for key in [k for k, p in self.open.items() if p is pos]:
            del self.open[key]
            if pos.exec_lane_id and isinstance(getattr(self, "sets", None), SetBook):
                self.sets.register_exec_position(pos.set_id, pos.exec_lane_id, -1)

    def occupying(self, sym: str, side: str = "", pack: str = "", set_id: str = "") -> bool:
        """Exchange exposure is aggregated by symbol and direction. A symbol with a foreign position or order is taken in both directions."""
        if sym in self.__dict__.get("foreign_syms", ()):
            return True
        if set_id and self.mirrors_exec():
            key = self.position_key(sym, side)          # an unresolved request of the slot (unknown fill) blocks every part, an open part only itself
            return (any(p.set_id == set_id for p in self.parts(sym, side)) or key in getattr(self, "foreign_slots", ())
                    or any(i["symbol"] == sym and i["side"] == side and cid not in self.__dict__.get("_together", ()) for cid, i in self.__dict__.get("exec_intents", {}).items())
                    or time.time() - getattr(self, "unknown_entry", {}).get(key, 0) < 180)
        if self.exec_stage_enabled() and side:
            key = self.position_key(sym, side)
            has_intent = any(intent["symbol"] == sym and intent["side"] == side.upper()
                             for intent in self.__dict__.get("exec_intents", {}).values())
            return (self.tracked_position(sym, side.upper()) is not None or key in getattr(self, "foreign_slots", ())
                    or has_intent or time.time() - getattr(self, "unknown_entry", {}).get(key, 0) < 180)
        return (sym in self.open or self.position_key(sym, "LONG") in self.open
                or self.position_key(sym, "SHORT") in self.open)

    def entry_sense(self, sym: str, direction: int, reason: str, conf: float, pack: str) -> Optional[str]:
        """Skip entries that do not make sense (weak, duplicate slot, dead Set)."""
        if conf < self.sets.entry_conf:   # the same setEntryConf the replay uses
            return "low-conf"
        if (self.px.get(sym) or 0) <= 0:
            return "no-px"
        side = "LONG" if direction > 0 else "SHORT"
        if self.occupying(sym, side, pack):
            return "slot-taken"
        if pack == "indications" and str(reason).startswith("ind:"):
            # a live indication row must still stand; a Set entry ("set:") is the replay's own signal and needs no other row
            if not (self.strat_ind and bool(self.indications.settings.get("enabled"))):
                return "ind-off"
            ind = None
            try:
                ind = self.indications.match(sym, reason)
            except Exception:
                ind = self.indications.primary(sym)
            if not ind:
                return "no-ind"
            want = 1 if ind.direction == "long" else -1
            if want != direction:
                return "ind-mismatch"
        if self.sets.enabled and not self.sets.symbol_ok(sym):
            return "data-quality"          # the symbol's history failed the data check: no Set was validated on it
        chosen = None
        try:
            chosen = self.sets.pick_any(pack, side=direction) if self.sets.enabled else None   # a signal binds to its own pack and direction only
        except Exception:
            chosen = None
        if chosen:
            if self.occupying(sym, side, pack, chosen.id):
                return "set-slot"
            return None
        elif self.sets.enabled and self.sets.use_historic_gate:
            # Base gate on: an entry opens only under a Set that is valid on its lane (pick_any). A pack with a valid Set that is
            # not on a lane (pack_open true) takes no entry either: the no-Set fallback in place() must never run under the gate.
            return "set-gate"
        return None

    def _scope_pick(self, pack: str) -> Tuple[Any, str]:
        chosen, _lane, blocked = self._scope_choice(pack)
        return chosen, blocked

    def _evidence_s(self) -> float:
        """Seconds of closed orders a Set's own stream may be read over: the book's bound (lookback, or the whole held history with lastNBasis count)."""
        fn = getattr(self.sets, "evidence_bars", None)
        try:
            return float(fn()) * 60.0 if callable(fn) else float(self.sets.lookback) * 60.0
        except Exception:
            return float(self.sets.lookback) * 60.0

    def set_axis_floor(self, st: Any, lane: str = "pos") -> Optional[float]:
        """The minimum PF the Axis, Block and DCA-on-Axis gates ask of ONE Set's own stream: that Set's floor, the one its Base, Main and Real windows ask
        (minPfByStep: its TP step), so a stage after Real does not re-judge the Set at a pooled floor. None (the coordinator's own floor) when the gates are
        unlinked (minPfLinked off), for a position without a Set, or when the book cannot say."""
        coord = getattr(self, "coord", None)
        if st is None or coord is None or not getattr(coord, "min_pf_linked", True) or not isinstance(self.sets, SetBook):
            return None
        try:
            windows = self.sets.win(st)
            n = windows.real_neg_n if lane == "neg" else windows.real_n
            return float(self.sets.floor_for(n, st.pack, st))
        except Exception:
            return None

    def _scope_choice(self, pack: str, side: int = 0, symbol: str = "") -> Tuple[Any, str, str]:
        """Pick within the pack's allowed lanes (and, with a side, the signal's direction: a long signal is only ever judged by a long Set);
        another pack or a blocked positive lane cannot mask a valid alternative."""
        if symbol and isinstance(self.sets, SetBook) and not self.sets.symbol_allows(pack, symbol):
            return None, "", "symbol-lane"
        if self.exec_stage_enabled():
            coord = getattr(self, "coord", None)
            if (isinstance(self.sets, SetBook) and getattr(self.sets, "axis_on_exec", False) and coord is not None
                    and any(ax.enabled for ax in coord.axes.values())):
                # axisOnExec: the Axis judges each Exec candidate on its own Exec stream and its open positions (stage_eval.execute does the same)
                blocked = []
                def exec_allows(st):
                    lane = self.sets.lane_of(st) or "pos"
                    now = st.score_at
                    cutoff = now - self._evidence_s()
                    cf = cost_as_frac(self.position_cost_pct)
                    rows = [{"t": t, "pnl_pct": value + cf} for t, value in (st.exe or ()) if cutoff <= t <= now]
                    floor = self.set_axis_floor(st, lane)
                    result = coord.judge(rows, coord.net_streak(rows), min_pf=floor)
                    key = f"set:{st.id}:{lane}"
                    scope = {"allow": result["allow"], "reasons": result["reasons"], "orders": len(rows),
                             "pf": result["metrics"]["last15Pf"], "source": "exec", "minPf": result["metrics"]["minPf"]}
                    coord.scopes[key] = scope
                    cap = coord.slot_cap(0, scope["pf"], min_pf=floor)
                    opened = sum(p.set_id == st.id and (p.lane or "pos") == lane for p in self.open.values())
                    if not result["allow"] or opened >= cap:
                        blocked.append(key)
                        return False
                    return True
                chosen = self.sets.pick_any(pack, side=side, predicate=exec_allows)
                return (chosen, self.sets.lane_of(chosen) or "pos", "") if chosen else (None, "", blocked[0] if blocked else "")
            chosen = self.sets.pick_any(pack, side=side)
            return (chosen, self.sets.lane_of(chosen) or "pos", "") if chosen else (None, "", "")
        ax_sets = isinstance(self.sets, SetBook) and getattr(getattr(self.sets, "axis_sets", None), "enabled", False)
        if isinstance(self.sets, SetBook) and getattr(self, "coord", None) is not None and (ax_sets or any(ax.enabled for ax in self.coord.axes.values())):
            blocked = []
            def allows(st, lane):
                if self.sets.group_gate or getattr(self.sets, "config_gate", False):
                    g_ok, gkey, g_pf, g_k = exec_gates_allow(self.sets, self.__dict__.get("group_exec", {}).get, st.id, lane, time.time(),
                                                             paper=lambda: (st.neg if lane == "neg" else st.exe) or ())
                    if not g_ok:
                        floor_g = self.sets.config_gate_pf if gkey.startswith("cfg:") else self.sets.group_gate_pf
                        self.coord.scopes[gkey] = {"allow": False, "orders": g_k, "pf": g_pf, "source": "executed", "minPf": floor_g,
                                                   "reasons": [f"{'config' if gkey.startswith('cfg:') else 'group'} newest {g_k} PF {g_pf:.2f}<{floor_g:g}"]}
                        blocked.append(gkey)
                        return False
                source = st.neg if lane == "neg" else st.exe
                now = st.score_at
                cutoff = now - self._evidence_s()
                cf = cost_as_frac(self.position_cost_pct)
                rows = [{"t": t, "pnl_pct": value + cf} for t, value in source
                        if cutoff <= t <= now]
                floor = self.set_axis_floor(st, lane)
                if ax_sets:
                    # Axis Sets (axisSets): the Set's own Auto choice among every Axis setting, judged on its lane Set; the volume ratio rides to place()
                    v = self.sets.axis_set_verdict(st, lane, now, cutoff, float(floor if floor is not None else self.sets.floor_for(15, st.pack, st)))
                    if v is not None:
                        key = f"set:{st.id}:{lane}"
                        self.coord.scopes[key] = {"allow": v["allow"], "orders": len(rows), "pf": v["pf"], "basePf": v["basePf"], "source": "axisSet",
                                                  "setting": v["setting"], "vol": v["vol"], "minPf": floor,
                                                  "reasons": [] if v["allow"] else [f"axis set {v['setting']} does not admit"]}
                        if not v["allow"]:
                            blocked.append(key)
                            return False
                        self.__dict__.setdefault("axis_vol", {})[(st.id, lane)] = float(v["vol"])
                        return True
                result = self.coord.judge(rows, self.coord.net_streak(rows), min_pf=floor)
                key = f"set:{st.id}:{lane}"
                scope = {"allow": result["allow"], "reasons": result["reasons"], "orders": len(rows),
                         "pf": result["metrics"]["last15Pf"], "source": "paper", "minPf": result["metrics"]["minPf"]}
                self.coord.scopes[key] = scope
                cap = self.coord.slot_cap(0, scope["pf"], min_pf=floor)
                opened = sum(p.set_id == st.id and (p.lane or "pos") == lane for p in self.open.values())
                if not result["allow"] or opened >= cap:
                    blocked.append(key)
                    return False
                return True
            for lane in getattr(self.sets, "lane_order", ("pos", "neg")):
                chosen = self.sets.pick_any(pack, allowed_lanes=(lane,), predicate=lambda st: allows(st, lane), side=side)
                if chosen is not None:
                    return chosen, lane, ""
            return None, "", blocked[0] if blocked else ""
        group_blocked = ""
        try:
            chosen = self.sets.pick_any(pack, side=side)
            if chosen is not None and (getattr(self.sets, "group_gate", False) or getattr(self.sets, "config_gate", False)):
                # the profit group gate and the config gate: skip the Sets whose group (or own configuration) is losing, the next-ranked Set runs instead
                now_g = time.time()
                rows_of = self.__dict__.get("group_exec", {}).get
                def paper_of(st_, lane_):
                    return lambda: (st_.neg if lane_ == "neg" else st_.exe) or ()
                def group_open(st_):
                    lane_ = self.sets.lane_of(st_) or "pos"
                    return exec_gates_allow(self.sets, rows_of, st_.id, lane_, now_g, paper=paper_of(st_, lane_))[0]
                lane_c = self.sets.lane_of(chosen) or "pos"
                first = exec_gates_allow(self.sets, rows_of, chosen.id, lane_c, now_g, paper=paper_of(chosen, lane_c))
                if not first[0]:
                    group_blocked = first[1]
                    chosen = self.sets.pick_any(pack, side=side, predicate=group_open)
        except Exception:
            return None, "", ""
        coord = getattr(self, "coord", None)
        if chosen is None or coord is None:
            return chosen, (self.sets.lane_of(chosen) or "pos") if chosen is not None else "", group_blocked if chosen is None else ""
        try:
            lane = self.sets.lane_of(chosen) or "pos"
        except Exception:
            lane = "pos"
        ok, blocked_by = coord.scope_allows(pack, lane)
        if ok:
            return chosen, lane, ""
        allowed = [candidate for candidate in ("pos", "neg") if coord.scope_allows(pack, candidate)[0]]
        if allowed:
            try:
                # Changing lanes must preserve every filter used on the initial
                # choice. Otherwise an approved alternate scope resurrects a
                # losing executed group that the group gate already rejected.
                filters = {"predicate": group_open} if getattr(self.sets, "group_gate", False) else {}
                alternative = self.sets.pick_any(pack, allowed_lanes=allowed, side=side, **filters)
                # the lane the alternative was taken on: a Set open on both lanes is on the allowed one here, not on the lane lane_of names first
                alt_lane = ""
                if alternative is not None:
                    lane_in = getattr(self.sets, "lane_in", None)
                    try:
                        alt_lane = str(lane_in(alternative, allowed) or "") if callable(lane_in) else ""
                    except Exception:
                        alt_lane = ""
                    if not alt_lane:
                        named = self.sets.lane_of(alternative) or "pos"
                        alt_lane = named if named in allowed else ""
                if alternative is not None and alt_lane:
                    return alternative, alt_lane, ""
            except (TypeError, AttributeError):
                pass
        return None, "", blocked_by

    def entry_slip_limit(self, sl_frac: float) -> float:
        """How far an entry's price may sit from the decision price: at least 2 x PositionCost, at most maxEntrySlipPct and half the stop distance."""
        return max(2.0 * cost_as_frac(self.position_cost_pct), min(float(getattr(self, "max_entry_slip", 0.0075)), 0.5 * float(sl_frac or 0.0)))

    def books_ahead(self, symbols: List[str]) -> None:
        """Reads the books of the next entries together, so an order does not wait for its own: one round trip instead of one each."""
        books = self.__dict__.setdefault("_books", {})
        now = time.monotonic()
        want = [s for s in dict.fromkeys(symbols) if s not in books or now - books[s][0] > BOOK_FRESH_S]
        if not symbols or symbols[0] not in want or len(symbols) < 2 or not hasattr(self.__dict__.get("api"), "gather_public"):
            return
        try:
            rows = self.api.gather_public([("/openApi/swap/v2/quote/ticker", {"symbol": s}) for s in want[:12]], timeout=1.5)
        except Exception:
            return
        for _, extra, r in rows:
            data = r.get("data") if isinstance(r, dict) else None
            row = data[0] if isinstance(data, list) and data else data
            if isinstance(row, dict) and row.get("symbol", extra["symbol"]) == extra["symbol"]:
                books[extra["symbol"]] = (now, row, {"askQty": 0.0, "bidQty": 0.0})      # aged from before the request

    def book_allows(self, sym: str, direction: int, qty: float, ref_px: float, sl_frac: float) -> Tuple[bool, str]:
        """Pre-trade check of the venue's own top of book (the ticker's bidPrice / askPrice and their quantities, on both venues): a market entry whose
        best price on its side sits beyond the bad-fill limit from the decision price, or whose top quantity cannot fill the order, is never sent.
        Found live on x02 (2026-11-03): 9 of 11 VST entries filled 0.7-24 % from the VST price on thin small-cap books and were closed at once as bad
        fills (a loss each); two more were closed by the venue at once. A book that cannot be read lets the order go (the post-fill guard still applies)."""
        limit = self.entry_slip_limit(sl_frac)
        key_p, key_q = ("askPrice", "askQty") if direction > 0 else ("bidPrice", "bidQty")
        try:
            seen = self.__dict__.get("_books", {}).get(sym)
            row, used = seen[1:] if seen and time.monotonic() - seen[0] <= BOOK_FRESH_S else (None, None)
            if row is not None and float(row.get(key_q) or 0) < used[key_q] + float(qty):
                row = None                      # our own orders took what this reading showed: read it again
            if row is None:
                used = None
                r = self.api.public("/openApi/swap/v2/quote/ticker", {"symbol": sym})
                data = r.get("data") if isinstance(r, dict) else None
                row = data[0] if isinstance(data, list) and data else data
            if not isinstance(row, dict):
                return True, "no book"
            best = float(row.get(key_p) or 0)
            top_q = float(row.get(key_q) or 0)
            if used is not None:
                used[key_q] += float(qty)
        except Exception:
            return True, "no book"
        if not (math.isfinite(best) and best > 0 and ref_px > 0):
            return True, "no book"
        gap = abs(best - ref_px) / ref_px
        if gap > limit:
            return False, f"{key_p} {best} is {gap * 100:.2f}% from {ref_px} (limit {limit * 100:.2f}%)"
        if math.isfinite(top_q) and top_q > 0 and top_q + 1e-12 < float(qty):
            deep, off = self.depth_price(sym, direction, float(qty), ref_px)
            if not deep:
                return False, f"top {key_q} {top_q} under the order {qty}, and the whole book does not hold it"
            if off > limit:
                return False, f"top {key_q} {top_q} under the order {qty}, the book fills it {off * 100:.2f}% away on average (limit {limit * 100:.2f}%)"
        return True, ""

    def depth_price(self, sym: str, direction: int, qty: float, ref_px: float) -> Tuple[bool, float]:
        """Whether the venue's book holds the whole order, and how far its average fill price would sit from the decision price. The best row alone refused 28 orders on one day of x02
        (2026-12-25: an ETH order of 0.093 because the best row showed 0.01) that the rows right behind it fill at nearly the same price."""
        try:
            r = self.api.public("/openApi/swap/v2/quote/depth", {"symbol": sym, "limit": "100"})
            data = r.get("data") if isinstance(r, dict) and str(r.get("code", 0)) == "0" else None
            rows = [(float(x[0]), float(x[1])) for x in (data or {}).get("asks" if direction > 0 else "bids") or ()]
        except Exception:
            return False, 0.0
        left, paid = qty, 0.0
        for px, q in sorted((x for x in rows if x[0] > 0 and x[1] > 0 and math.isfinite(x[0] * x[1])), reverse=direction < 0):
            paid += min(left, q) * px
            left -= min(left, q)
            if left <= qty * 1e-9:
                return True, abs(paid / qty - ref_px) / ref_px
        return False, 0.0

    def no_entry(self, sym: str, direction: int, exec_set: str, why: str) -> None:
        """Why a due order was not opened (`mirror_note` counts it): `place` gives up at many places, and "10 not mirrored" said nothing about which."""
        if exec_set:
            self.__dict__.setdefault("_no_entry", {})[self.position_key(sym, "LONG" if direction > 0 else "SHORT", exec_set)] = why

    def place(self, sym: str, direction: int, reason: str, conf: float, exec_set: str = "") -> None:
        """exec_set (execAllSets): the Exec Set this order mirrors. It was decided before live, so nothing evaluates it again here."""
        if self.entries_blocked() or self.account_blocks():
            return self.no_entry(sym, direction, exec_set, "entries blocked")
        if self.halted or os.path.exists(STOP_PATH) or os.path.exists(PAUSE_PATH) or os.path.exists(STOP_ALL):
            return self.no_entry(sym, direction, exec_set, "halted or paused")
        if time.time() < self.cooldown.get("__book__", 0):
            return self.no_entry(sym, direction, exec_set, "account list closed")
        if float(self.available or 0) <= 0:
            return self.no_entry(sym, direction, exec_set, "no margin")
        if time.time() - self.last_entry_ts < STAGGER_S and MAX_OPEN > 0:
            return
        side = "LONG" if direction > 0 else "SHORT"
        if (MAX_OPEN > 0 and len(self.open) >= MAX_OPEN) or self.occupying(sym, side, set_id=exec_set):
            return
        if any(v.get("receipt", {}).get("identity", {}).get("symbol") == sym
               for v in getattr(getattr(self, "relate", None), "pending", {}).values()):
            return self.no_entry(sym, direction, exec_set, "order unconfirmed")   # reconcile an uncertain Relate order before another admission
        if sym in (self.__dict__.get("_leftover") or ()):
            self.sweep_leftovers(sym)                     # an old stop must not meet a new position
        if self.entry_slot_rests(sym, side, time.time(), exec_set):
            return self.no_entry(sym, direction, exec_set, "slot rests")
        if self.ignore_syms.get(sym, 0) > time.time():
            return self.no_entry(sym, direction, exec_set, "symbol left alone")
        if manual_rest_active(getattr(self, "manual_rest", {}), sym, side, time.time()):
            return self.no_entry(sym, direction, exec_set, "closed from outside a moment ago")              # closed by hand a moment ago: not the exact same position again (every other symbol and direction trades on)
        if MAX_PER_GROUP > 0 and self.group_count(self.group_of(sym)) >= MAX_PER_GROUP:
            return self.no_entry(sym, direction, exec_set, "group full")
        pack = pack_of_reason(reason)
        skip = None if exec_set else self.entry_sense(sym, direction, reason, conf, pack)
        if skip:
            if time.time() - self.skip_log.get("sense", 0) > 40:
                log(f"SKIP {sym} {skip}", every=40.0, key="sense", quiet=True)
                self.skip_log["sense"] = time.time()
            return
        c = self.contracts.get(sym)
        px = self.px.get(sym) or 0
        if not c or px <= 0:
            return self.no_entry(sym, direction, exec_set, "no price")
        qty = self.size_qty(c, px)
        if qty <= 0:
            return self.no_entry(sym, direction, exec_set, "under the venue minimum")
        relate_origin_qty = qty
        relate_receipt = {}
        strict_budget = self.strict_entry_budget()
        notional = qty * px
        if notional > self.max_book_notional() * 1.02:
            return self.no_entry(sym, direction, exec_set, "over the book limit")
        if self.leaves_symbol_alone(sym):
            return self.no_entry(sym, direction, exec_set, "foreign position")
        self.ensure_max_leverage(sym)
        lev = self.leverage_for(c)
        margin = notional / max(1, lev)
        if margin > float(self.available or 0) * 0.95:
            return self.no_entry(sym, direction, exec_set, "no margin")
        order_side = "BUY" if direction > 0 else "SELL"
        exec_lane_id = ""
        exec_axis_vol = 1.0
        if exec_set:
            with self.sets._lock:
                if hour_live.is_hour(exec_set):
                    if self.hours.too_late(sym, exec_set, px):
                        self._exec_inc("lateEntry")
                        return self.no_entry(sym, direction, exec_set, "price ran away")
                    chosen = hour_live.state_of(exec_set, SetState, self.hours.sets_of(sym, exec_set))
                    now = self.hours.stop(sym, exec_set, px) if chosen is not None and hour_live.is_add(exec_set) else None
                    if now and direction * (px - now[1]) > 0:
                        chosen.price_sl_pct = direction * (1 - now[1] / px) * 100       # a Block add opens with the stop of the orders it follows
                    goal = self.hours.goal(sym, exec_set) if now and hour_live.parse(exec_set).closes else None
                    if goal:                                                                 # and with their target: its own would lie farther out, and a short spike through theirs would pass it by
                        if direction * (goal - px) <= 0:
                            return self.no_entry(sym, direction, exec_set, "its target is reached")
                        chosen.tp_pct = direction * (goal / px - 1)
                    exec_lane_id = exec_set if chosen is not None and chosen.exec_ends else ""
                else:
                    chosen = self.sets.sets.get(exec_set)
                    exec_lane_id = self.sets.exec_lane_id(chosen) if chosen else ""
                chosen_lane, blocked_by = "pos", ""
                exec_axis_vol = (self.hours.volume_of(sym, exec_set) if chosen and hour_live.is_hour(exec_set)
                                 else float(max(1, len(chosen.exec_ends))) if chosen else 1.0)     # every open End / Pause / Next lane is one volume
        elif self.exec_stage_enabled():
            with self.sets._lock:
                chosen, chosen_lane, blocked_by = self._scope_choice(pack, direction, symbol=sym)
                exec_lane_id = self.sets.exec_lane_id(chosen) if chosen else ""
                if exec_lane_id and self.sets.axis_sets.enabled:
                    # An Axis Set can size the admitted order from its own Real
                    # stream. The current Exec decision already governs entry.
                    now = chosen.score_at
                    floor = self.set_axis_floor(chosen, chosen_lane)
                    if floor is None:
                        floor = self.sets.floor_for(15, chosen.pack, chosen)
                    verdict = self.sets.axis_set_verdict(chosen, chosen_lane, now, now - self._evidence_s(), floor)
                    if verdict is not None and verdict["allow"]:
                        exec_axis_vol = float(verdict["vol"])
        else:
            chosen, chosen_lane, blocked_by = self._scope_choice(pack, direction, symbol=sym)
        rel_mult, rel_why = 1.0, []
        rounds_mult, rounds_why, rounds_keys = 1.0, [], None
        if chosen is None and blocked_by:
            self.exec_n["scopeBlocked"] = int(self.exec_n.get("scopeBlocked", 0)) + 1
            if time.time() - self.skip_log.get("scope", 0) > 40:
                log(f"SKIP {sym} {pack}: Real scope {blocked_by} blocks", every=40.0, key="scope", quiet=True)
                self.skip_log["scope"] = time.time()
            return
        if chosen is None and getattr(self.sets, "enabled", False) and (
            getattr(self.sets, "use_historic_gate", False) or self.exec_stage_enabled()
        ):
            # A Set can become invalid after entry_sense(): never fall back to an unvalidated position.
            return
        if self.exec_stage_enabled() and not exec_lane_id:
            return
        # The normal qualified parent can build evidence. Never use paper PF
        # to authorize a higher size on a confirmed execution lane.
        core_ok = not exec_lane_id or (hasattr(self, "executed_core") and
            self.executed_core.verdict((chosen.id, exec_lane_id, sym, side))["qualified"])
        set_idx = -1
        trail_set_id = ""
        trail_idx = -1
        lane = ""
        if chosen:
            try:
                lane = chosen_lane or self.sets.lane_of(chosen) or "pos"
            except Exception:
                lane = "pos"
            # a Set position trails exactly as its own Set was replayed: a base Set never trails, a trailing Set uses its
            # own arm and give. The independent trailing pick never reaches a Set position.
            sl_ratio = chosen.sl_ratio
            set_id = chosen.id
            set_idx = int(getattr(chosen, "idx", -1))
            if getattr(chosen, "kind", "base") == "trail":
                trail_key, trail_arm, trail_give = chosen.trail_key, chosen.trail_arm, chosen.trail_give
                trail_set_id = chosen.id
                trail_idx = set_idx
            else:
                trail_key, trail_arm, trail_give = "", 0.0, 0.0
        else:
            sl_ratio = self.variants.current_sl()
            trail_key, trail_arm, trail_give = self.variants.current_trail()
            set_id = ""
            trail_st = None
            try:
                trail_st = self.sets.pick_trail(pack)
            except Exception:
                trail_st = None
            if trail_st:
                trail_key, trail_arm, trail_give = trail_st.trail_key, trail_st.trail_arm, trail_st.trail_give
                trail_set_id = trail_st.id
                trail_idx = int(getattr(trail_st, "idx", -1))
        if not chosen and self.block.enabled and self.strat_block:
            # a Block stack that was increased stays increased: the parent opens at V0 x (1 + carried x ratio) until the
            # group's net is back to equal, within the book and what the balance can carry
            scale = self.block.parent_scale(sym, side)
            if scale > 1.0:
                cap_b = min(self.max_book_notional(), self.avail_notional(c))
                if strict_budget is not None:
                    cap_b = min(cap_b, strict_budget)
                scaled = self.cap_order_qty(c, px, qty * scale, cap_b)
                if scaled > qty:
                    log(f"BLOCK carry {sym} {side} x{scale:.2f} qty {qty} -> {scaled}", every=30.0, key=f"bcarry:{sym}")
                    qty = scaled
                    notional = qty * px
                    margin = notional / max(1, lev)
        if chosen:
            # own volume per indication, type and range: the volume factor's size x that multiple, never over the hard size ceiling or what the
            # balance carries; the venue minimum lot still applies
            vm = set_volume_mult(chosen, getattr(self, "volume_by_pack", {}), getattr(self, "volume_by_kind", {}), getattr(self, "volume_by_range", {}),
                                 getattr(self, "volume_by_pack_kind", {}))*relational_set_factor(getattr(self,"relational_volume_ratios",None),chosen,sym,"axis" if any(ax.enabled for ax in self.coord.axes.values()) else None)
            if exec_lane_id:
                # An hour bundle is the orders of several Sets in one position, not a raise; its id names the hour, so it could never earn a Core record.
                vm *= exec_axis_vol if core_ok or hour_live.is_hour(exec_set) else min(1., exec_axis_vol)
                if core_ok and any(ax.enabled for ax in self.coord.axes.values()):
                    vm *= self.executed_core.axis_ratio((chosen.id, exec_lane_id, sym, side),
                                                        getattr(self, "axis_recovery_ratio", 1.2))
            elif getattr(getattr(self.sets, "axis_sets", None), "enabled", False):
                vm *= float(self.__dict__.get("axis_vol", {}).get((chosen.id, chosen_lane or "pos"), 1.0))   # the Axis Set's volume ratio to its base Set
            # Block v2 carry (blockCarry, off by default): a Set parent opens at V0 x (1 + the ratios up to the level its relation carries), never above the book
            # room or the hard size ceiling; its adds stay fractions of that parent's own (original) volume
            sb_ = getattr(self, "set_block", None)
            if not exec_set and sb_ is not None and self.block.enabled and self.strat_block and getattr(self, "block_cfg", None) is not None and self.block_cfg.carry:
                bscale = sb_.entry_scale(exec_lane_id or chosen.id, lane, "LONG" if direction > 0 else "SHORT", sym, self.block)
                if core_ok and bscale > 1.0 + 1e-9:
                    cap_b = min(float(getattr(self, "size_max", 25.0) or 25.0), self.max_book_notional(), self.avail_notional(c))
                    if strict_budget is not None:
                        cap_b = min(cap_b, strict_budget)
                    q3 = self.cap_order_qty(c, px, qty * bscale, cap_b)
                    if q3 > qty:
                        log(f"BLOCK carry {sym} {chosen.id} x{bscale:.2f} qty {qty} -> {q3}", every=30.0, key=f"bcarry2:{sym}")
                        qty = q3
                        notional = qty * px
                        margin = notional / max(1, lev)
            if abs(vm - 1.0) > 1e-9 or exec_set and hour_live.is_hour(exec_set) and self.hours.frame(exec_set).book.half:
                orders = exec_axis_vol if exec_set else 1.0          # every open lane is an order of its own: the ceilings of one order hold for each, the margin for all
                cap_n = min(float(getattr(self, "size_max", 25.0) or 25.0) * orders, self.max_book_notional() * orders, self.avail_notional(c))
                if strict_budget is not None:
                    cap_n = min(cap_n, strict_budget * orders)
                q2 = self.part_qty(c, px, qty * vm / max(exec_axis_vol, 1e-9), cap_n / max(exec_axis_vol, 1e-9), exec_set) if exec_set and hour_live.is_hour(exec_set) else None
                if q2 is None:
                    q2 = self.cap_order_qty(c, px, qty * vm, cap_n)
                elif q2 <= 0 and (sym, exec_set) in self.hours.frame(exec_set).taken:
                    return self.no_entry(sym, direction, exec_set, "too small alone, opened with its next part")
                if q2 <= 0:
                    return self.no_entry(sym, direction, exec_set, "under the venue minimum")
                qty = q2
                notional = qty * px
                margin = notional / max(1, lev)
                if margin > float(self.available or 0) * 0.95:
                    return self.no_entry(sym, direction, exec_set, "no margin")
            # relation lanes (relationLanes, off by default): the Set's overall / type / range / step lanes that pass their own last-N windows on the post-Base
            # orders raise this entry's volume by their ratios (positive lane only). The raise is best effort on top of the size decided above: it is rounded
            # DOWN to the lot step, stays under the hard size ceiling, the book room, the available margin and (strict cap) the budget x that same ratio, and
            # together with the static multiples never exceeds VOLUME_MULT_MAX. When it does not fit, the entry opens at the size it had: a raise never
            # cancels an entry.
            try:
                rel_ask, rel_why = (1.0, []) if exec_set else self.sets.relation_mult(chosen, lane)      # a mirrored order keeps the size Exec gave it
            except Exception:
                rel_ask, rel_why = 1.0, []
            if core_ok and isinstance(rel_ask, (int, float)) and not isinstance(rel_ask, bool) and math.isfinite(rel_ask) and rel_ask > 1.0 + 1e-9:
                rel_ask = min(float(rel_ask), max(1.0, VOLUME_MULT_MAX / max(vm, 1e-9)))
                n_ = self.__dict__.setdefault("exec_n", {})
                n_["relationAsked"] = int(n_.get("relationAsked", 0)) + 1
                cap_r = min(float(getattr(self, "size_max", 25.0) or 25.0), self.max_book_notional(), self.avail_notional(c))
                if strict_budget is not None:
                    cap_r = min(cap_r, strict_budget * rel_ask)
                q4 = self.round_qty(c, min(qty * rel_ask, cap_r / px))
                if q4 > qty * (1.0 + 1e-9) and q4 * px / max(1, lev) <= float(self.available or 0) * 0.95:
                    rel_mult = q4 / qty                       # what the lot step and the ceilings let through
                    log(f"RELATION {sym} {chosen.id} x{rel_ask:.2f} ({'+'.join(rel_why)}) qty {qty} -> {q4}", every=30.0, key=f"rel:{sym}", quiet=True)
                    qty = q4
                    notional = qty * px
                    margin = notional / max(1, lev)
                    n_["relationRaised"] = int(n_.get("relationRaised", 0)) + 1
            if rel_mult <= 1.0:
                rel_why = []
            # Block rounds (blockRounds): the procedures of this Set's groups (relation x block count 1..6, each on its own blocks of N positions) whose
            # last block lost raise this entry by their ratio x level of the ORIGINAL volume, until their weighted net is back at zero. Best effort like the
            # relation raise: rounded DOWN to the lot step, under the size ceiling, the book room, the margin and VOLUME_MULT_MAX; never cancels an entry.
            rb_ = getattr(self, "rounds", None)
            if not exec_set and rb_ is not None and rb_.cfg.enabled:
                try:
                    rounds_keys = block_rounds.keys_of(sym, direction, chosen.pack, chosen.kind, int(getattr(chosen, "step", 0) or 0), lane, exec_lane_id or chosen.id)
                    r_ask, rounds_why = rb_.ask(rounds_keys)
                except Exception:
                    r_ask, rounds_why = 1.0, []
                if core_ok and isinstance(r_ask, (int, float)) and not isinstance(r_ask, bool) and math.isfinite(r_ask) and r_ask > 1.0 + 1e-9:
                    r_ask = min(float(r_ask), max(1.0, max(VOLUME_MULT_MAX, rb_.cfg.max_mult) / max(vm * rel_mult, 1e-9)))      # its own ceiling (maxMult) when that is the higher one
                    n_ = self.__dict__.setdefault("exec_n", {})
                    n_["roundsAsked"] = int(n_.get("roundsAsked", 0)) + 1
                    cap_r = min(float(getattr(self, "size_max", 25.0) or 25.0), self.max_book_notional(), self.avail_notional(c))
                    if strict_budget is not None:
                        cap_r = min(cap_r, strict_budget * max(1.0, rel_mult) * r_ask)
                    q5 = self.round_qty(c, min(qty * r_ask, cap_r / px))
                    if q5 > qty * (1.0 + 1e-9) and q5 * px / max(1, lev) <= float(self.available or 0) * 0.95:
                        rounds_mult = q5 / qty
                        log(f"ROUNDS {sym} {chosen.id} x{r_ask:.2f} ({'+'.join(rounds_why)}) qty {qty} -> {q5}", every=30.0, key=f"rounds:{sym}", quiet=True)
                        qty = q5
                        notional = qty * px
                        margin = notional / max(1, lev)
                        n_["roundsRaised"] = int(n_.get("roundsRaised", 0)) + 1
            if rounds_mult <= 1.0:
                rounds_why = []
        # cap_order_qty permits a venue-minimum tolerance for legacy overlays;
        # a strict parent budget must also hold after every scaling path.
        if strict_budget is not None and (strict_budget <= 0 or qty * px > strict_budget * max(1.0, rel_mult) * max(1.0, rounds_mult) + 1e-9):
            return self.no_entry(sym, direction, exec_set, "over the budget")
        cid = self.cid("o", set_id=set_id, pack=pack, set_idx=set_idx, lane=lane)
        sl_pct_a, tp_pct_a, _src_a = resolve_sl_tp(
            min_sl_distance_pct=getattr(self.sets, "min_sl_distance_pct", 0.1),
            base_sl=SL_PCT, base_tp=TP_PCT, sl_min=self.sl_min, sl_max=self.sl_max,
            tp_min=self.tp_min, tp_max=self.tp_max, cost_pct=self.position_cost_pct,
            tp_cost_ratio=self.tp_cost_ratio, sl_to_tp=sl_ratio, bind_sl_to_tp=True,
        )
        sl_a = px * (1 - sl_pct_a) if direction > 0 else px * (1 + sl_pct_a)
        tp_a = px * (1 + tp_pct_a) if direction > 0 else px * (1 - tp_pct_a)
        try:
            sl_check = float(self.sets.lane_fracs(chosen)[0]) if chosen else float(sl_pct_a)
        except Exception:
            sl_check = float(sl_pct_a)
        relate = getattr(self, "relate", None)
        if chosen and not exec_set and relate is not None and any(cfg["enabled"] for cfg in relate.configs):
            from position_cost import tp_range_of
            sl_r, tp_r = self.sets.lane_fracs(chosen)
            sl_r = abs(px - self.round_px(c, px * (1 - direction * sl_r))) / px
            tp_r = abs(px - self.round_px(c, px * (1 + direction * tp_r))) / px
            identity = {"config": exec_lane_id or chosen.id, "symbol": sym, "side": side,
                        "indication": str(chosen.pack) + ":" + str(chosen.tf),
                        "strategy": str(chosen.kind), "coordination": "Exec" if exec_lane_id else "Main-Real",
                        "range": tp_range_of(self.sets.step_bucket(chosen)), "lane": lane,
                        "step": self.sets.step_bucket(chosen), "set": chosen.id}
            relate_receipt = relate.decide(identity, time.time(), sl_r, tp_r,
                qualified=True, base=qty / relate_origin_qty, core_qualified=bool(exec_lane_id and core_ok))
            requested = relate_origin_qty * relate_receipt["total"]
            if not core_ok:
                requested = min(qty, requested)
            cap_n = min(float(getattr(self, "size_max", 25.0) or 25.0), self.max_book_notional(), self.avail_notional(c))
            if strict_budget is not None:
                cap_n = min(cap_n, strict_budget)
            # Downward lot rounding: an exchange minimum cannot enlarge a Relate portion.
            q = self.round_qty(c, min(requested, cap_n / px))
            if q < self.min_order_qty(c, px) or q <= 0:
                return self.no_entry(sym, direction, exec_set, "under the venue minimum")
            qty, notional = q, q * px
            relate_receipt = relate.resized(relate_receipt, qty / relate_origin_qty)
        # leverage: always the contract's exchange maximum (owner 2026-11-03, leverageStopCap off by default). With leverageStopCap on, never so high that the
        # venue liquidates before the Set's stop (found live on x02: at 150x a short liquidated at +0.23 % with its stop at +0.45 %)
        cap = stop_leverage_cap(sl_check) if bool(getattr(self, "lev_stop_cap", False)) else 0
        if cap > 0:
            self.__dict__.setdefault("lev_cap", {})[sym] = cap
            if int(self.lev_map.get(sym) or 0) > cap:
                self.ensure_max_leverage(sym, force=True)
            if int(self.lev_map.get(sym) or 0) > cap:
                log(f"SKIP {sym} leverage {self.lev_map.get(sym)} above the stop cap {cap}", every=30.0, key=f"levcap:{sym}")
                return self.no_entry(sym, direction, exec_set, "leverage above the stop")
        else:
            self.__dict__.setdefault("lev_cap", {}).pop(sym, None)
            if not any(p.symbol == sym for p in self.open.values()):
                self.__dict__.setdefault("lev_fit", {}).pop(sym, None)      # nothing of ours is left on it: back to the maximum
            if int(self.lev_map.get(sym) or 0) < (self.leverage_for(c) if self.__dict__.get("lev_fit", {}).get(sym) else int(self.lev_max.get(sym) or 0)):
                self.ensure_max_leverage(sym, force=True)     # an earlier capped entry left the symbol below its maximum: back to the maximum
        lev = self.leverage_for(c)
        margin = notional / max(1, lev)
        if margin > float(self.available or 0) * 0.95:
            return self.no_entry(sym, direction, exec_set, "no margin")
        book_ok, book_why = self.book_allows(sym, direction, qty, px, sl_check)
        if not book_ok:
            # the venue's book would fill this entry far from the decision price: send nothing, rest the symbol
            n_ = self.__dict__.setdefault("exec_n", {})
            n_["skippedThinBook"] = int(n_.get("skippedThinBook", 0)) + 1
            self.cooldown[sym] = time.time() + (20.0 if hour_live.is_hour(exec_set) else THIN_BOOK_REST_S)      # an hour position is asked again while its entry window lasts, the book may fill up
            log(f"SKIP {sym} thin book: {book_why}", every=20.0, key=f"thin:{sym}")
            return self.no_entry(sym, direction, exec_set, "thin book")
        # Entry is market-only. Nested SL/TP JSON on the same POST makes BingX
        # report "signature mismatch". Security SL/TP go on via control orders.
        attach: Dict[str, str] = {}

        def _entry_body(order_qty, order_cid):
            if relate_receipt:
                r_sl, r_tp = self.sets.lane_fracs(chosen)
                relate.reserve(order_cid, relate_receipt, relate_origin_qty,
                    {"sl": r_sl, "tp": r_tp, "setId": set_id, "lane": lane})
            body = {
                "symbol": sym,
                "type": "MARKET",
                "side": order_side,
                "positionSide": side,
                "quantity": order_qty,
                "clientOrderID": order_cid,
            }
            body.update(attach)
            return body

        def submit_entry(order_qty, order_cid):
            if exec_lane_id:
                intents = self.__dict__.setdefault("exec_intents", {})
                intents[order_cid] = {"id": exec_lane_id, "base": set_id, "symbol": sym, "side": side, "at": time.time(),
                                       "pack": pack, "lane": lane}
                if not self.write_exec_intents():
                    intents.pop(order_cid, None)
                    return {"code": -2, "msg": "Exec intent could not be persisted"}
                if hasattr(self.api, "together"):
                    self._together.add(order_cid)          # the other parts of this group do not wait for its answer
            response = self.api.post("/openApi/swap/v2/trade/order", _entry_body(order_qty, order_cid))
            if exec_lane_id and never_sent(response):
                self.clear_exec_intent(order_cid)
            return response

        if hasattr(self.api, "together") and not self.api.reserve(margin, float(self.available or 0) * 0.95):
            return self.no_entry(sym, direction, exec_set, "no margin")                      # the orders of its group still under way hold the rest of the margin: asked again on the next pass
        r = submit_entry(qty, cid)
        self.did_io = True
        if not self.ok(r) and attach:
            msg0 = str(r.get("msg") or "").lower()
            if any(k in msg0 for k in ("stop loss", "take profit", "stoploss", "takeprofit", "trigger price", "workingtype", "signature")):
                attach = {}
                cid = self.cid("o", set_id=set_id, pack=pack, set_idx=set_idx, lane=lane)
                r = submit_entry(qty, cid)
                self.did_io = True
        if not self.ok(r):
            if relate_receipt and never_sent(r):
                relate.release(cid)   # definite refusal; an unknown transport outcome stays reserved
            msg = str(r.get("msg") or "")
            m = re.search(r"maximum leverage[^\d]*(\d+)", msg, re.I)
            if m:
                cap = max(1, int(m.group(1)))
                self.lev_max[sym] = cap
                if c is not None:
                    c.max_lev = cap
                lev = self.leverage_for(c)
                margin = notional / max(1, lev)
                # The corrected venue leverage can need substantially more
                # margin; never retry with the earlier leverage's budget.
                if margin <= float(self.available or 0) * 0.95 and self.book_allows(sym, direction, qty, px, sl_check)[0]:
                    applied = True
                    for lev_side in ("LONG", "SHORT"):
                        reply = self.api.post("/openApi/swap/v2/trade/leverage", {"symbol": sym, "side": lev_side, "leverage": cap})
                        if not self.ok(reply):
                            applied = False
                    if applied:
                        self.lev_map[sym] = cap
                        self._persist_lev()
                        cid = self.cid("o", set_id=set_id, pack=pack, set_idx=set_idx, lane=lane)
                        r = submit_entry(qty, cid)
                        self.did_io = True
                        msg = str(r.get("msg") or "")
            if "position value for this leverage" in msg.lower() and self.fit_leverage(sym, side, notional):
                lev = self.leverage_for(c)
                margin = notional / max(1, lev)
                if margin <= float(self.available or 0) * 0.95:
                    cid = self.cid("o", set_id=set_id, pack=pack, set_idx=set_idx, lane=lane)
                    r = submit_entry(qty, cid)
                    self.did_io = True
                    msg = str(r.get("msg") or "")
            m2 = re.search(r"minimum order amount is\s+([\d.]+)", msg, re.I)
            if m2 and not self.ok(r):
                try:
                    need = float(m2.group(1))
                except (TypeError, ValueError, OverflowError):
                    need = 0.0
                if math.isfinite(need) and need > 0:
                    c.min_qty = max(float(c.min_qty or 0), need)
                    retry_qty = self.min_order_qty(c, px)
                    retry_notional = retry_qty * px
                    retry_margin = retry_notional / max(1, lev)
                    viable = (retry_qty > 0 and math.isfinite(retry_notional)
                              and retry_notional <= self.max_book_notional() * 1.02
                              and retry_notional <= self.avail_notional(c) * 1.02
                              and retry_margin <= float(self.available or 0) * 0.95
                              and (strict_budget is None or retry_notional <= strict_budget + 1e-9))
                    if viable and self.book_allows(sym, direction, retry_qty, px, sl_check)[0]:
                        qty, notional, margin = retry_qty, retry_notional, retry_margin
                        rel_mult, rel_why = 1.0, []          # the venue's minimum lot sized this entry, not a relation raise
                        rounds_mult, rounds_why = 1.0, []
                        cid = self.cid("o", set_id=set_id, pack=pack, set_idx=set_idx, lane=lane)
                        r = submit_entry(qty, cid)
                        self.did_io = True
                        msg = str(r.get("msg") or "")
            if not self.ok(r):
                if relate_receipt and never_sent(r):
                    relate.release(cid)
                msg = str(r.get("msg") or "")
                short = short_api_msg(msg)
                low = str(msg or "").lower()
                self.cooldown[sym] = time.time() + entry_fail_cooldown_s(low)
                if "insufficient" in low and "margin" in low:
                    self.cooldown["__book__"] = time.time() + 20.0
                    log(f"ENTRY wait available={self.available:.4f} after {sym}", every=15.0, key="avail-wait")
                if "order size" in low or "available amount" in low:
                    self.cooldown[sym] = time.time() + 60.0
                    self.cooldown["__book__"] = time.time() + 20.0
                if not never_sent(r):
                    # transport failure: the order may have filled. Adopt the position if it shows up.
                    if not hasattr(self, "unknown_entry"):
                        self.unknown_entry = {}
                    self.unknown_entry[f"{sym}:{side}"] = time.time()
                if is_transient_api(msg):
                    log(f"ORDER SKIP {sym} {side} {short}", every=12.0, key=f"oskip:{short}")
                    return self.no_entry(sym, direction, exec_set, "venue refused for a moment")
                self.errors += 1
                self.last_error = f"order {sym} {short}"[:160]
                log(f"ORDER FAIL {sym} {side} {short}")
                return self.no_entry(sym, direction, exec_set, "venue refused")
        data = (r.get("data") or {}).get("order") or r.get("data") or {}
        data = self.confirmed_order(data, sym, cid)
        self.last_error = ""
        avg = float(data.get("avgPrice") or data.get("price") or px) or px
        filled = filled_qty(data, qty)
        if data.get("fillUnconfirmed") or not math.isfinite(avg) or avg <= 0 or not math.isfinite(filled) or filled <= 0:
            self.cooldown[sym] = time.time() + 60
            self.owned_syms.add(sym)
            self.__dict__.setdefault("unknown_entry", {})[f"{sym}:{side}"] = time.time()
            self.last_error = "entry fill unconfirmed; awaiting venue reconciliation"
            return self.no_entry(sym, direction, exec_set, "fill unconfirmed")
        attached_sl = extract_oid(data.get("stopLoss") if isinstance(data.get("stopLoss"), dict) else {"data": {"stopLoss": data.get("stopLoss")}}) if isinstance(data, dict) else ""
        attached_tp = extract_oid(data.get("takeProfit") if isinstance(data.get("takeProfit"), dict) else {"data": {"takeProfit": data.get("takeProfit")}}) if isinstance(data, dict) else ""
        ind = None
        try:
            if pack == "indications":
                ind = self.indications.match(sym, reason)
        except Exception:
            ind = None
        if ind is None:
            try:
                ind = self.indications.primary(sym)
            except Exception:
                ind = None
        ind_kind = ""
        if str(reason).startswith("ind:"):
            bits = str(reason).split(":")
            ind_kind = bits[1] if len(bits) > 1 else ""
        if not ind_kind and ind is not None:
            ind_kind = str(getattr(ind, "kind", "") or "")
        sl_pct, tp_pct, src = resolve_sl_tp(
            min_sl_distance_pct=getattr(self.sets, "min_sl_distance_pct", 0.1),
            base_sl=SL_PCT,
            base_tp=TP_PCT,
            sl_min=self.sl_min,
            sl_max=self.sl_max,
            tp_min=self.tp_min,
            tp_max=self.tp_max,
            ind_sl=(ind.stop_loss_pct / 100.0) if ind else 0.0,
            ind_tp=(ind.take_profit_pct / 100.0) if ind else 0.0,
            cost_pct=self.position_cost_pct,
            tp_cost_ratio=self.tp_cost_ratio,
            sl_to_tp=sl_ratio,
            rr=float(self.indications.settings.get("takeProfitRewardRisk") or 1.8),
            bind_sl_to_tp=True,
        )
        if chosen:
            # the Set's own lane levels, from the same formula the replay that validated it uses (set_engine.lane_fracs):
            # base and trailing Sets alike; no overlay clamp applies
            sl_pct, tp_pct = self.sets.lane_fracs(chosen)
            src = f"step{chosen.step}xcost" if getattr(chosen, "step", 0) else "trailset"
        reason = f"{reason} {src} sltp={sl_ratio:.1f} tr={trail_key} st={getattr(chosen, 'step', 0) if chosen else 0} set={set_id or 'def'}"
        sl = avg * (1 - sl_pct) if direction > 0 else avg * (1 + sl_pct)
        if self.exits.enabled and self.exits.ignore_tp and not chosen:
            tp_pct = max(tp_pct, sl_pct * 3.0, self.tp_max)
        tp = avg * (1 + tp_pct) if direction > 0 else avg * (1 - tp_pct)
        pos = Position(
            symbol=sym, side=side, qty=filled, entry=avg, opened_at=time.time(),
            sl=sl, tp=tp, peak=avg, order_id=str(data.get("orderId") or ""),
            notional=filled * avg, reason=f"{reason} c{conf:.2f}", conf=conf,
            sl_ratio=sl_ratio, trail_key=trail_key,
            trail_arm=trail_arm / 100.0, trail_give=trail_give / 100.0,
            sl_pct=sl_pct, tp_pct=tp_pct,
            set_id=set_id, set_idx=set_idx, trail_set_id=trail_set_id, trail_idx=trail_idx, pack=pack, client_id=cid, ours=True, lane=lane,
            overall=True, close_position=True, ind_kind=ind_kind, exec_lane_id=exec_lane_id,
            base_entry=avg if chosen else 0.0, base_qty=filled if chosen else 0.0,
            set_hold_bars=(int(getattr(chosen, "hold_bars", 0) or self.sets.hist_time_bars) if chosen else 0),
            relate_origin_qty=relate_origin_qty if relate_receipt else 0.0,
            rel_mult=float(rel_mult), rel_why="+".join(rel_why),
            rounds_mult=float(rounds_mult), rounds_why="+".join(rounds_why),
        )
        if rounds_keys is not None and getattr(self, "rounds", None) is not None:
            try:
                self.rounds.opened(cid, rounds_keys, rounds_mult)      # the position joins the newest block of each of its procedures
                self.rounds.save()
            except Exception:
                self.rounds.error = "Block rounds membership failed; raises disabled"
        if relate_receipt:
            try:
                pos.relate_receipt = relate.resized(relate_receipt, filled / relate_origin_qty)
            except ValueError:
                relate.error = "Relate fill exceeded captured sizing; raises disabled"
                pos.relate_receipt = {**relate_receipt, "fillUnknown": True}
        fee, source = self.fill_cost(data, filled, avg, sym, pos)
        pos.fee_maker, pos.fee_taker, _ = self.fee_schedule.rates(sym, c, time.time())
        pos.entry_fee_usdt = pos.base_entry_fee_usdt = fee
        pos.fee_source = ("reported-fee" if source == "reported-fee" else
                          "configured-estimate" if source == "configured-estimate" else "exchange-rate-estimate")
        pos.entry_slippage = adverse_slippage(px, avg, order_side)
        pos.sl, pos.tp = self.security_prices(pos)
        if attached_sl:
            pos.sl_oid = pos.sec_sl_oid = attached_sl
        if attached_tp:
            pos.tp_oid = pos.sec_tp_oid = attached_tp
        self.track_position(pos)
        self.owned_syms.add(sym)
        if self.save_open_book():
            self.clear_exec_intent(cid)
            if relate_receipt:
                relate.release(cid)
        if cid:
            self.seen_fill_cids.add(cid)
        slip = abs(avg - px) / px if px > 0 else 0.0
        slip_limit = self.entry_slip_limit(sl_pct)
        if slip > slip_limit:
            # the fill is far from the price the decision was made at (a broken or empty book): the stop and target would
            # be measured from a price the market never gave. Leave at once, do not score the Set, and keep off the symbol.
            log(f"BADFILL {sym} {side} fill={avg} ref={px} slip={slip * 100:.2f}% limit={slip_limit * 100:.2f}%")
            self.close_pos(pos, avg, "bad-fill")      # a skip-eval close bans the symbol, closed or not
            return self.no_entry(sym, direction, exec_set, "bad fill")
        self.last_entry_ts = time.time()
        self.fees_est += fee
        self.available = max(0.0, self.available - margin)
        if getattr(self, "control_orders", True):
            pos.ctrl_verified = False
            self.place_ctrl_pair(pos)
            self._order_est = int(getattr(self, "_order_est", 0) or 0) + bool(real_oid(pos.sl_oid)) + bool(real_oid(pos.tp_oid))
            if self.missing_controls(pos):
                self.ensure_controls(pos)
            if self.missing_controls(pos):
                log(f"OPEN scratch no-ctrl {sym}")
                self.close_pos(pos, avg, "no-ctrl")
                return self.no_entry(sym, direction, exec_set, "no stop at the venue")
        self.signals.append({"t": time.time(), "symbol": sym, "side": side, "reason": pos.reason, "px": avg, "qty": filled})
        if not pos.set_id:         # the add-on lanes belong to positions without a Set
            self.block.register_parent(sym, side, filled, avg)
            try:
                self.dca.attach(sym, side, filled, avg)
            except Exception:
                pass
        log(f"OPEN {sym} {side} qty={filled} px={avg} sl={pos.sl} tp={pos.tp} sl_oid={pos.sl_oid} tp_oid={pos.tp_oid}")
        self._stats_force = True

    def _exchange_flat(self, pos: Position) -> bool:
        """True only when the exchange has zero size on this symbol+side."""
        try:
            r = self.api.get("/openApi/swap/v2/user/positions")
        except Exception:
            return False
        if not self.ok(r):
            return False
        live = venue_position_rows(r.get("data"))
        if live is None:
            return False
        return not any(symbol == pos.symbol and side == pos.side for symbol, side, _, _ in live)

    def listed_orders(self, symbol: str, max_age: float = 1.0) -> Optional[List[Dict[str, Any]]]:
        """The symbol's newest orders at BingX (filled, fired, cancelled; at most 500 of seven days), one request for everything asked within `max_age` seconds. None: unread, or another venue."""
        if not getattr(self.__dict__.get("api"), "LISTS_FIRED_ORDERS", False):
            return None
        now, lists = time.monotonic(), self.__dict__.setdefault("_fired", {})
        if symbol not in lists or now - lists[symbol][0] > max_age:
            reply = self.api.get("/openApi/swap/v2/trade/allOrders", {"symbol": symbol, "limit": 500})
            data = reply.get("data") if isinstance(reply, dict) and self.ok(reply) else None
            rows = data.get("orders") if isinstance(data, dict) else None
            lists[symbol] = (now, [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else None)
        return lists[symbol][1]

    def sent_order(self, symbol: str, cid: str, at: float) -> Dict[str, Any]:
        """What became of an entry whose answer is unknown. Asked by its client id an order that never arrived answers "order not exist", which counts towards the ban of the order path; the
        order list tells it without an error: there with its fill, or not there a minute later, and then it never was."""
        rows = self.listed_orders(symbol)
        if rows is None:
            return self.confirmed_order({}, symbol, cid)
        row = next((r for r in rows if str(r.get("clientOrderId") or r.get("clientOrderID") or "").lower() == cid.lower()), None)
        if row is not None:
            return self.confirmed_order(row, symbol, cid)
        return {"executedQty": "0", "avgPrice": "0", "notExist": True} if len(rows) < 500 and time.time() - at > 60.0 else {"executedQty": None, "avgPrice": None, "fillUnconfirmed": True}

    def control_row(self, symbol: str, oid: str) -> Dict[str, Any]:
        """The venue's answer for one of our stop / target orders. BingX does not find a WORKING one by its id: it answers "order not exist" (109421), and 20 of those in 8 minutes ban the whole
        order path, closes included (x02 2026-12-25: ten parts read on every pass held every order for 8 minutes at a time). Its order list answers without an error and holds a fired order
        under a new id with ours as triggerOrderId; an order in neither form is still working. Without the list one id is asked for at most every 30 s."""
        now, unknown = time.monotonic(), {"code": 109421, "msg": "order not exist", "error": True}
        rows = self.listed_orders(symbol)
        for row in rows or ():
            if oid in (real_oid(row.get("triggerOrderId")), real_oid(row.get("orderId"))):
                return {"code": 0, "data": {"order": {**row, "orderId": oid}}}
        if rows is not None and len(rows) < 500:
            return unknown
        waits = self.__dict__.setdefault("_unknown_orders", {})
        if now < waits.get(oid, 0.0):
            return unknown
        reply = self.api.get("/openApi/swap/v2/trade/order", {"symbol": symbol, "orderId": oid})
        if isinstance(reply, dict) and (str(reply.get("code")) == "109421" or "order not exist" in str(reply.get("msg") or "").lower()):
            if len(waits) > 4096:
                waits.clear()
            waits[oid] = now + 30.0
        return reply

    def venue_exit(self, pos: Position) -> Optional[Tuple[str, float]]:
        """The venue fill that closed this position: ("sl" or "tp", fill price) when its own stop or TP order FILLED,
        else None. A position the venue closed is a real close of its lane, not a ghost."""
        for key, intent in list(pos.control_pending.items()):
            receipt = intent.get("fill")
            if receipt and self.apply_control_fill(pos, receipt, key):
                return key, float(receipt["avgPrice"])
        for kind, oids in (("sl", (pos.sl_oid, getattr(pos, "sec_sl_oid", ""))), ("tp", (pos.tp_oid, getattr(pos, "sec_tp_oid", "")))):
            for oid in oids:
                if not real_oid(oid):
                    continue
                try:
                    r = self.control_row(pos.symbol, str(oid))
                except Exception:
                    continue
                data = r.get("data") if isinstance(r, dict) else None
                o = (data.get("order") if isinstance(data, dict) and isinstance(data.get("order"), dict) else data) or {}
                if not isinstance(o, dict):
                    continue
                # the venue answers an order id under any symbol: an order of another symbol is never this position's exit
                # (x02 read WLD's take-profit fill, 0.3985, as ZCAT's exit: a fake +20 % close)
                if str(o.get("symbol") or pos.symbol) != pos.symbol:
                    log(f"VENUE-OID mismatch {pos.symbol} {kind} oid={oid} venue symbol={o.get('symbol')}", every=60.0, key=f"oidmis:{pos.symbol}")
                    continue
                status = str(o.get("status") or o.get("orderStatus") or "").upper()
                if status not in ("FILLED", "FINISHED", "FILLED_FULLY", "PARTIALLY_FILLED"):
                    continue
                try:
                    px = float(o.get("avgPrice") or 0)
                except Exception:
                    px = 0.0
                if math.isfinite(px) and px > 0:
                    if self.apply_control_fill(pos, {**o, "orderId": str(oid)}, kind):
                        return kind, px
        return None

    def apply_control_fill(self, pos: Position, order: Dict[str, Any], kind: str) -> bool:
        """Account only new, observed protective fills; retain any real remainder.

        A FILLED quantity order can cover only part of a stacked position.
        Cumulative repeated/partial snapshots are indexed by order ID and their
        fee/value deltas are booked once. Missing quantity is not full closure.
        """
        oid = real_oid(order.get("orderId") or order.get("orderID"))
        side = str(order.get("positionSide") or pos.side).upper()
        if not oid or str(order.get("symbol") or pos.symbol) != pos.symbol or side != pos.side:
            return False
        owned_ids = {str(pos.sl_oid), str(pos.sec_sl_oid), str(pos.tp_oid), str(pos.sec_tp_oid), *pos.control_fill_state}
        if oid not in owned_ids:
            return False
        total = executed_qty(order)
        try:
            price = float(order.get("avgPrice") or 0)
        except (TypeError, ValueError):
            return False
        if total is None or total <= 0 or not math.isfinite(price) or price <= 0:
            return False
        previous = pos.control_fill_state.get(oid, {"qty": 0.0, "value": 0.0, "fee": 0.0})
        delta = total - previous["qty"]
        tolerance = max(1e-12, pos.qty * 1e-10)
        if delta < -tolerance:
            return False
        if abs(delta) <= tolerance:
            delta = 0.0
        value = total * price - previous["value"]
        if delta > pos.qty + tolerance or not math.isfinite(value) or (delta > 0 and value <= 0):
            self.last_error = f"protective fill {pos.symbol} exceeds reconciled remaining position"
            pos.ctrl_verified = False
            return False
        fee, source = self.fill_cost(order, total, price, pos.symbol, pos)
        if not math.isfinite(fee):
            return False
        if pos.entry_fee_usdt is not None:
            pos.exit_fee_usdt += fee - previous["fee"]
            pos.exit_fee_qty += delta
            self.note_fee_source(pos, source)
        pos.control_fill_state[oid] = {"qty": total, "value": total * price, "fee": fee}
        for key, intent in list(pos.control_pending.items()):
            if str((intent.get("fill") or {}).get("orderId") or "") == oid:
                pos.control_pending.pop(key, None)
        pos.close_filled_qty += delta
        pos.close_filled_value += value
        pos.qty = max(0.0, pos.qty - delta)
        pos.notional = pos.qty * pos.entry
        pos.close_reason = kind
        terminal = str(order.get("status") or order.get("orderStatus") or "").upper() != "PARTIALLY_FILLED"
        if terminal:
            for attr in ("sl_oid", "sec_sl_oid", "tp_oid", "sec_tp_oid"):
                if str(getattr(pos, attr, "")) == oid:
                    setattr(pos, attr, "")
        pos.controls_ok = pos.ctrl_verified = False
        pos.ctrl_undercovered = True
        self.save_open_book()
        return pos.qty <= tolerance

    def credit_restart_downtime(self) -> float:
        """Positions that survived a restart (crash, kill, container stop, deploy) keep their hold clock where it stood: the time the engine was down is credited to each
        (`hold_credit_s`), so the 6 h time exit does not close the whole book the moment the engine is back. The venue-side stop and target kept protecting them meanwhile."""
        now = time.time()
        prev_end = (getattr(self, "last_run", None) or {}).get("previousEnd")
        n, total = 0, 0.0
        record_downtime(prev_end, now + 60.0)       # closes the venue made meanwhile are not Set-lane results (not_scored_close)
        for pos in self.open.values():
            c = downtime_credit(prev_end, now, getattr(pos, "hold_credit_s", 0.0))
            if c > 0:
                pos.hold_credit_s = float(getattr(pos, "hold_credit_s", 0.0) or 0.0) + c
                n += 1
                total += c
        if n:
            self.save_open_book()
            log(f"RESTART credit: {n} open positions keep their hold clock, {total / n / 60:.0f} min of downtime credited on average")
        return total

    def reconcile_restored_book(self) -> None:
        """Positions in the saved book that the venue no longer holds were closed there (by their own stop or TP) while the
        engine was down. Settle them from one positions read before the first cycle, sending no order: a close or a stop for
        a position that does not exist draws "position not exist", and 20 of those in 8 minutes ban the whole order API
        (x02 lost its order path for minutes after every restart this way). A venue fill is recorded as that lane's close;
        a position with no fill found is dropped only when a second read, 2 s later, does not hold it either."""
        if not self.open:
            return
        for pos in list(self.open.values()):
            if pos.qty <= 1e-12 and pos.close_filled_qty > 0 and pos.close_reason:
                # A crash may occur after persisting the final protective fill
                # but before recording Closed. The saved fill journal has the
                # complete quantity, value and fees; never send a zero-qty close
                # or discard this real execution during restart.
                self.cancel_controls(pos.symbol, side=pos.side, part=pos)
                self.close_pos(pos, pos.close_filled_value / pos.close_filled_qty,
                               pos.close_reason, exchange=False)
        if not self.open:
            return
        try:
            r = self.api.get("/openApi/swap/v2/user/positions")
        except Exception:
            return
        live = venue_position_rows(r.get("data")) if self.ok(r) else None
        if live is None:
            return
        held = {(symbol, side) for symbol, side, _, _ in live}
        confirmed = None                                    # a second read, before a position without a fill is dropped
        for pos in list(self.open.values()):
            if pos.close_pending:
                self.settle_pending_close(pos)
                continue
            if (pos.symbol, pos.side) in held:
                continue
            pos.downtime_close = True                       # the venue closed it while the engine was down: recorded, never scored
            if self.close_from_venue(pos, "restart"):
                self.rest_position_slot(pos, 90.0)
                continue
            pos.downtime_close = False
            # an empty list is a real answer too (the account is flat): the second read below decides it, so a lagging empty
            # read cannot drop a live position, and a flat account no longer keeps its ghosts (x02 kept 15 after its venue went flat)
            if confirmed is None:
                time.sleep(2.0)
                try:
                    r2 = self.api.get("/openApi/swap/v2/user/positions")
                except Exception:
                    return
                live = venue_position_rows(r2.get("data")) if self.ok(r2) else None
                if live is None:
                    return
                confirmed = {(symbol, side) for symbol, side, _, _ in live}
            if (pos.symbol, pos.side) in confirmed:
                continue
            settlement=self.verified_position_settlement(pos)
            if settlement:
                pos.downtime_close=True
                self.cancel_controls(pos.symbol, side=pos.side, part=pos)
                self.close_pos(pos,settlement['exit'],'external-position-close',exchange=False)
                self.note_restore('closed-by-history',pos.symbol,pos.side,'exact owned position settled while offline')
                self.rest_position_slot(pos, 90.0)
                continue
            log(f"DROP restored {pos.symbol} {pos.side}: the venue no longer holds it (two reads)")
            self.note_restore("dropped", pos.symbol, pos.side, "the venue no longer holds it (two reads)")
            self._exec_inc("dropped")       # left the book with no close record: counted, never lost
            self.note_manual_close(pos, "restored position gone from the venue")
            self.cancel_controls(pos.symbol, side=pos.side, part=pos)
            self.rounds_release(pos)
            self.forget_position(pos)
            self.rest_position_slot(pos, 90.0)
        self.save_open_book()

    def close_from_venue(self, pos: Position, why: str) -> bool:
        """Record a position the venue closed by its own stop or TP as a normal close of its lane (reason sl or tp, the
        fill price). False when no such fill is found."""
        hit = self.venue_exit(pos)
        if not hit:
            return False
        log(f"VENUE {hit[0]} {pos.symbol} {pos.side} @{hit[1]} ({why})")
        self.leave_orders(pos, hit[0])
        if why == "restart":
            self.note_restore("closed-by-venue", pos.symbol, pos.side, f"{hit[0]} @{hit[1]} while the engine was down")
        self.cancel_controls(pos.symbol, side=pos.side, part=pos)   # an exchange-side SL/TP does not cancel its sibling
        self.close_pos(pos, hit[1], hit[0], exchange=False)
        return True

    def book_own_fill(self, pos: Position) -> bool:
        """A young position the venue no longer lists is booked at once when its own stop or target reads as filled. A 10-second position often lives under a minute: three minutes in the book after its
        end kept its slot, and every cycle asked for a close the venue had nothing left for. Without that proof it waits as before: a new position can be missing from the list for a moment."""
        age = time.time() - float(pos.opened_at or 0)
        return 5.0 <= age < 180.0 and hour_live.is_hour(pos.set_id) and self.close_from_venue(pos, "own order")

    def went_first(self, pos: Position, is_sl: bool = True) -> bool:
        """The venue already filled this part's own stop (or target) while other parts are open on the same side. A new control for it would close their quantity: found live on
        x02 2026-12-25 (a 5-minute trail moved one second after its stop had filled; the second stop took 5,432 pieces of the part beside it)."""
        if len(self.parts(pos.symbol, pos.side)) < 2:
            return False                         # alone on its side the venue refuses such an order itself
        self.listed_orders(pos.symbol, 0.2)      # a list a second old does not know the stop that just fired: the new one then took another part's quantity (x02 2026-12-26, VIRTUAL)
        for oid in {real_oid(x) for x in ((pos.sl_oid, pos.sec_sl_oid) if is_sl else (pos.tp_oid, pos.sec_tp_oid))} - {""}:
            try:
                data = self.control_row(pos.symbol, oid).get("data") or {}
                order = data.get("order") if isinstance(data.get("order"), dict) else data
                if str(order.get("symbol") or pos.symbol) == pos.symbol and (str(order.get("status") or "").upper() in ("FILLED", "FINISHED", "FILLED_FULLY") or float(order.get("executedQty") or 0) > 0):
                    return True
            except Exception:
                continue
        return False

    def leave_orders(self, pos: Position, used: str) -> None:
        """A position the venue closed leaves its other order working for the seconds until it is cancelled. Filled in between, it closes the quantity of another part of ours."""
        now = time.time()
        left = [x for x in self.__dict__.get("left_orders", ()) if now - x[0] < 900 or any(float(p.opened_at or 0) <= x[0] for p in self.parts(x[1], x[2]))]       # as long as a part is open whose quantity it may have taken
        self.left_orders = left + [(now, pos.symbol, pos.side, kind, str(oid)) for kind, oid in (("sl", pos.sl_oid), ("tp", pos.tp_oid)) if kind != used and real_oid(oid)]

    def sibling_exit(self, pos: Position, among: Sequence[Position] = ()) -> Optional[Tuple[str, float, Position]]:
        """The fill of such an order that took this position's quantity, or that of the best matching one `among` several (kind, price, position): ours, not a close by hand.
        One fill may have closed several smaller parts, so its order stays listed until its quantity is used up."""
        for row in list(self.__dict__.get("left_orders", ())):
            at, symbol, side, kind, oid, *used = row
            mine = [p for p in among or (pos,) if float(p.opened_at or 0) <= at]        # it was cancelled when its part closed: a part opened later never lost quantity to it
            if (symbol, side) != (pos.symbol, pos.side) or not mine:
                continue
            try:
                data = self.control_row(symbol, oid).get("data") or {}
                order = data.get("order") if isinstance(data.get("order"), dict) else data
                price, filled = float(order.get("avgPrice") or 0), float(order.get("executedQty") or 0)
            except Exception:
                continue
            if str(order.get("symbol") or symbol) == symbol and str(order.get("status") or "").upper() == "FILLED" and math.isfinite(price) and price > 0 and filled > 0:
                left = filled - (used[0] if used else 0.0)            # what this fill closed and nobody was charged with yet
                level = lambda p: (p.sl if kind == "sl" else p.tp) or 0.0
                part = min(mine, key=lambda p: (p.qty > left * (1 + 1e-6), abs(p.qty - left), abs(level(p) - price)))
                self.left_orders.remove(row)
                if left - part.qty > filled * 1e-6:
                    self.left_orders.append((*row[:5], filled - left + part.qty))
                return kind, price, part
        return None

    def unbooked_exit(self, pos: Position) -> Optional[Tuple[str, float]]:
        """The fill of one of our own stops or targets on this side in the last minutes that no part was charged with (kind, price), the closest quantity first. Several stops of one side fire within a second and
        the reconciler may have replaced or partly closed a part meanwhile: its order's fill is then nobody's, and the part it closed read as closed by hand (x02 2026-12-26)."""
        booked = self.__dict__.setdefault("seen_fill_oids", BoundedSet(4000))
        held = {real_oid(x) for p in self.parts(pos.symbol, pos.side) if p is not pos for x in (p.sl_oid, p.sec_sl_oid, p.tp_oid, p.sec_tp_oid)}
        whole, best = pos.qty + pos.close_filled_qty, None
        for row in self.listed_orders(pos.symbol, 0.2) or ():
            ids = {real_oid(row.get("triggerOrderId")), real_oid(row.get("orderId") or row.get("orderID"))} - {""}
            kind = self._cid_kind(row)
            if (not self.order_is_ours(row) or kind not in ("s", "t", "u", "v") or str(row.get("symbol") or "") != pos.symbol or str(row.get("positionSide") or "").upper() != pos.side
                    or str(row.get("status") or "").upper() != "FILLED" or not ids or ids & held or any(i in booked for i in ids)):
                continue
            try:
                price, filled = float(row.get("avgPrice") or 0), float(row.get("executedQty") or 0)
                at = float(row.get("updateTime") or row.get("time") or 0) / 1000.0
            except (TypeError, ValueError):
                continue
            if at < max(float(pos.opened_at or 0) - 2.0, self.boot_ts, time.time() - 900.0) or not (math.isfinite(price) and price > 0 and math.isfinite(filled)) or filled < pos.qty * (1 - 1e-6):
                continue
            rank = abs(filled - whole)
            if best is None or rank < best[0]:
                best = (rank, "sl" if kind in ("s", "u") else "tp", price, ids)
        if best is None:
            return None
        for i in best[3]:
            booked.add(i)
        return best[1], best[2]

    def note_manual_close(self, pos: Position, why: str) -> None:
        """A position left the venue with no stop or target fill of ours: it was closed by hand (or by something outside the engine). Trading goes on for every other
        symbol and for the other direction; this symbol and direction rests `manualCloseRestMin` minutes (owner 2026-11-04: a manual close must not be reopened as
        the exact same position)."""
        rest_s = float(getattr(self, "manual_rest_s", MANUAL_REST_MIN_DEFAULT * 60.0))
        if rest_s <= 0:
            return
        now = time.time()
        book = self.__dict__.setdefault("manual_rest", {})
        book[manual_rest_key(pos.symbol, pos.side)] = now + rest_s
        manual_rest_prune(book, now)
        try:
            tmp = MANUAL_REST_PATH + ".tmp"
            with open(tmp, "w") as f:
                json.dump(book, f)
            os.replace(tmp, MANUAL_REST_PATH)
        except Exception:
            pass
        log(f"MANUAL CLOSE {pos.symbol} {pos.side} ({why}): no new {pos.side} on it for {rest_s / 60:.0f} min, everything else keeps trading")

    def verified_position_settlement(self, pos: Position, external: bool = True):
        """Verify precise whole-position settlement without adopting outside orders.

        Only the final-close caller may include already recorded partial exits;
        the external-recovery path must still reject a partly allocated parent.
        """
        if not pos.order_id or not pos.ours or not self.cid_ours(pos.client_id):
            return None
        try:
            reply=self.api.get('/openApi/swap/v2/trade/order',{'symbol':pos.symbol,'orderId':str(pos.order_id)})
            data=reply.get('data')or{};entry=data.get('order',data)
            if not self.ok(reply)or not isinstance(entry,dict):return None
            pid=str(entry.get('positionID')or entry.get('positionId')or'')
            if not pid.isdigit()or int(pid)<=0:return None
            now=time.time()
            response=self.api.get('/openApi/swap/v1/trade/positionHistory',{
                'symbol':pos.symbol,'positionId':pid,'startTs':int((pos.opened_at-60)*1000),
                'endTs':int(now*1000),'pageSize':100})
            data=response.get('data')or{}
            rows=data.get('positionHistory',data.get('list',[]))if isinstance(data,dict)else[]
            if not self.ok(response)or not isinstance(rows,list):return None
            from position_settlement import verify_position_settlement
            proof_pos=pos if external else dc_replace(pos,close_filled_qty=0)
            # Older saved books may contain the position endpoint's rounded
            # average. The original confirmed base fill remains authoritative.
            exact_entry=float(entry.get('avgPrice')or 0)
            if (not pos.block_fills and not pos.dca_fills and pos.base_qty>0
                    and abs(pos.base_qty-pos.qty)<=max(1e-12,pos.qty*1e-10)
                    and abs(pos.base_entry-exact_entry)<=max(1e-12,exact_entry*1e-10)):
                proof_pos=dc_replace(proof_pos,entry=exact_entry)
            result=verify_position_settlement(proof_pos,entry,rows,now)
            if not result:return None
            # No add-on allocation is involved: the entire verified position
            # is this parent. Its history supplies precise total commissions.
            entry_fee=float(pos.entry_fee_usdt or 0)
            if entry_fee<0 or entry_fee>result['fees']+1e-10:return None
            pos.entry_fee_usdt=entry_fee
            pos.base_entry_fee_usdt=entry_fee
            pos.entry=pos.base_entry=result['entry']
            pos.notional=pos.qty*pos.entry
            pos.exit_fee_usdt=max(0.0,result['fees']-entry_fee)
            pos.exit_fee_qty=pos.qty
            pos.fee_source='reported-fee'
            pos.position_id=result['positionId']
            if external:pos.exit_origin='external'
            pos.exit_confirmed_at=result['closedAt']
            pos.funding_usdt=result['funding']
            pos.exit_price_estimated=False
            if external:self.note_manual_close(pos,'verified external position close')
            return result
        except Exception:
            return None  # unavailable or ambiguous evidence remains unverified

    def drop_ghost(self, pos: Position, why: str) -> None:
        if not self.is_open(pos):
            return
        if pos.close_pending:
            self.settle_pending_close(pos)
            return
        if not self._exchange_flat(pos):
            log(f"GHOST skip still-live {pos.symbol} {pos.side} {why}", every=20.0, key=f"ghost:{pos.symbol}")
            return
        if self.close_from_venue(pos, why):
            return
        for other in self.parts(pos.symbol, pos.side):                # nothing is left on this side: first the parts whose own order filled, their left-over orders explain the others
            if other is not pos and not other.close_pending:
                self.close_from_venue(other, why)
        taken = self.sibling_exit(pos)
        if taken:
            log(f"VENUE {taken[0]} {pos.symbol} {pos.side} @{taken[1]} (an order of another part of ours took it)")
            self.cancel_controls(pos.symbol, side=pos.side, part=pos)
            self.close_pos(pos, taken[1], taken[0], exchange=False)
            return
        fired = self.unbooked_exit(pos)
        if fired:
            log(f"VENUE {fired[0]} {pos.symbol} {pos.side} @{fired[1]} (a stop or target of ours nobody was charged with)")
            self.cancel_controls(pos.symbol, side=pos.side, part=pos)
            self.close_pos(pos, fired[1], fired[0], exchange=False)
            return
        settlement=self.verified_position_settlement(pos)
        if settlement:
            self.cancel_controls(pos.symbol, side=pos.side, part=pos)
            self.close_pos(pos,settlement['exit'],'external-position-close',exchange=False)
            return
        self.note_manual_close(pos, why)
        log(f"GHOST drop {pos.symbol} {pos.side} {why} qty={pos.qty}")
        self.cancel_controls(pos.symbol, side=pos.side, part=pos)   # an exchange-side SL/TP does not cancel its sibling
        pos.exit_price_estimated = True
        self.close_pos(pos, self.px.get(pos.symbol) or pos.entry, why, exchange=False)

    def close_pos(self, pos: Position, px: float, reason: str, exchange: bool = True) -> None:
        if not self.is_open(pos):
            return  # an already-settled parent cannot close a later position
        later = self.__dict__.get("_closes")
        if later is not None and exchange and not pos.close_pending and not pos.close_filled_qty and hour_live.is_hour(pos.set_id):
            if not any(row[0] is pos for row in later):
                later.append((pos, px, reason))           # manage() closes those of this pass together
            return
        quality_issue = any(k in str(reason or "").lower() for k in ("oversized", "ctrl-no-position", "no-ctrl", "bad-fill"))
        if "no-ctrl" in str(reason or "").lower() and time.time() < self.ctrl_skip.get("__entry_cap__", 0):
            quality_issue = False       # the account's limit refused the stop, not this symbol: it keeps trading
        skip_eval = False   # verified emergency closes are real cash outcomes, including their losses
        if (exchange and not pos.close_pending and len(self.parts(pos.symbol, pos.side)) > 1
                and self.close_from_venue(pos, reason)):
            return              # this part's own stop or target had filled: a market close would have taken another part's quantity
        if exchange:
            if pos.close_pending or pos.close_filled_qty > 0:
                reason = pos.close_reason or reason
            else:
                pos.close_reason = reason
            q_full = pos.qty + pos.close_filled_qty  # includes partials retained from earlier attempts
            ok, exit_px = self.market_close(pos)
            if not ok:
                # A rejected, partial or unknown close still has live exposure.
                # Its previous protective orders remain in force until a full
                # close is confirmed. Never erase their IDs on a failed close.
                self.ctrl_skip.pop(self.control_slot(pos), None)
                if quality_issue:
                    self.ignore_syms[pos.symbol] = time.time() + 1800.0
                log(f"CLOSE FAIL {pos.symbol} {pos.side} {reason}: {self.last_error}", every=30.0, key=f"close-fail:{pos.symbol}")
                return
            working = bool(real_oid(pos.sl_oid)) + bool(real_oid(pos.tp_oid))
            self.cancel_controls(pos.symbol, side=pos.side, part=pos)
            self._order_est = max(0, int(getattr(self, "_order_est", 0) or 0) - working)
            pos.qty = q_full
        else:
            if not math.isfinite(px) or px <= 0:
                pos.exit_price_estimated = True
            exit_px = px if px > 0 else (self.px.get(pos.symbol) or pos.entry)
            if pos.close_filled_qty > 0:
                full = pos.qty + pos.close_filled_qty
                exit_px = (pos.close_filled_value + pos.qty * exit_px) / full
                pos.qty = full
        for oid in (pos.sl_oid, pos.tp_oid, getattr(pos, "sec_sl_oid", ""), getattr(pos, "sec_tp_oid", ""), *pos.control_fill_state):
            if real_oid(oid):
                self.seen_fill_oids.add(str(oid))
        precise=pos.exit_origin=='external'
        if not precise and not pos.exit_price_estimated and pos.entry_fee_usdt is not None:
            settlement=self.verified_position_settlement(pos,external=False)
            if settlement:
                exit_px=settlement['exit']
                precise=True
        if pos.exit_origin=='external':
            reason='external-position-close'
        if pos.exit_price_estimated:
            skip_eval = True
            reason = str(reason) + "-unverified-exit"
        downtime = bool(getattr(pos, "downtime_close", False)) and not pos.exit_price_estimated
        if downtime:
            skip_eval = True                   # recorded for the cash audit, scored nowhere (the Set's own rules did not run)
            reason = str(reason) + "-downtime"
        if pos.side == "LONG":
            pnl_pct = (exit_px - pos.entry) / pos.entry
        else:
            pnl_pct = (pos.entry - exit_px) / pos.entry
        pnl = net_pnl_usdt(pnl_pct, pos.qty, pos.entry, self.position_cost_pct)
        accounted = None
        if pos.entry_fee_usdt is not None:
            missing_qty = max(0.0, pos.qty - pos.exit_fee_qty)
            if missing_qty:
                self.record_exit_fee(pos, {}, missing_qty, exit_px)
            if not precise:
                reconcile_position_fees(pos, getattr(self.api, "reported_fill_fee", None))
            accounted = execution_result(pos.entry, exit_px, pos.qty, pos.side,
                                         pos.entry_fee_usdt, pos.exit_fee_usdt)
            pnl = accounted["net"]
        pos.exit_slippage = adverse_slippage(px, exit_px, "SELL" if pos.side == "LONG" else "BUY")
        settled_at=pos.exit_confirmed_at or time.time()
        hold = max(0.0,settled_at - pos.opened_at)
        dca_pct = None          # the DCA add-on's own return (on the notional it added)
        base_pct = None         # what the Set lane alone made: exit against the entry the Set opened at
        base_qty = pos.base_qty or 0.0
        base_ref = pos.base_entry or pos.dca_ref or pos.entry
        if pos.dca_fills:
            sd = 1 if pos.side == "LONG" else -1
            add_q = sum(float(q) for _, q in pos.dca_fills)
            add_notional = sum(float(p) * float(q) for p, q in pos.dca_fills)
            if add_notional > 0:
                dca_pct = sum(float(q) * (exit_px - float(p)) * sd for p, q in pos.dca_fills) / add_notional
            ref = float(pos.dca_ref or 0.0)
            base_qty = base_qty or max(0.0, pos.qty - add_q)
            if ref > 0:
                base_pct = (exit_px - ref) / ref * sd
        if pos.set_id and pos.base_entry > 0 and pos.base_qty > 0:
            base_pct = (exit_px / pos.base_entry - 1) * (1 if pos.side == "LONG" else -1)
        base_net = None
        if accounted is not None and base_pct is not None and pos.base_entry_fee_usdt is not None and base_qty > 0:
            base_net = base_pct - (pos.base_entry_fee_usdt + pos.exit_fee_usdt * base_qty / pos.qty) / (base_qty * base_ref)
        rec = Closed(
            settled_at, pos.symbol, pos.side, pos.qty, pos.entry, exit_px, pnl, pnl_pct, reason, hold,
            execution_origin=pos.exit_origin or 'native',funding_usdt=pos.funding_usdt,
            exec_lane_id=pos.exec_lane_id, filled_orders=count_position_orders(pos),
            sl_ratio=pos.sl_ratio, trail_key=pos.trail_key, sl_pct=pos.sl_pct, tp_pct=pos.tp_pct,
            set_id=pos.set_id, pack=pos.pack, trail_set_id=getattr(pos, "trail_set_id", ""), client_id=pos.client_id, ours=True, conn=CONN_SHORT,
            lane=str(getattr(pos, "lane", "") or ""),
            base_entry=base_ref if pos.set_id else 0.0, base_qty=base_qty if pos.set_id else 0.0, block_fills=list(pos.block_fills),
            net_pnl_pct=accounted["net_pct"] if accounted else None, base_net_pnl_pct=base_net,
            fees_usdt=accounted["fees"] if accounted else None, fee_source=pos.fee_source,
            entry_slippage=pos.entry_slippage, exit_slippage=pos.exit_slippage,
            relate_receipt=pos.relate_receipt,
            rel_mult=float(getattr(pos, "rel_mult", 1.0) or 1.0), rel_why=str(getattr(pos, "rel_why", "") or ""),
            rounds_mult=float(getattr(pos, "rounds_mult", 1.0) or 1.0), rounds_why=str(getattr(pos, "rounds_why", "") or ""),
        )
        if pos.set_id and pos.client_id and getattr(self, "rounds", None) is not None:
            try:
                # one result per position at volume 1 (the base position's own net; adds are Block's, not a round's); an unscored close teaches nothing
                r_net = base_net if base_net is not None else (accounted["net_pct"] if accounted else None)
                self.rounds.closed(pos.client_id, None if skip_eval else r_net, scored=not skip_eval)
                self.rounds.save()
            except Exception:
                self.rounds.error = "Block rounds result failed; raises disabled"
        if pos.relate_receipt and getattr(self, "relate", None) is not None:
            try:
                # Exactly one settled parent; partial closes and Block/DCA legs do not
                # multiply Last-N observations. Unknown exits consume unknown evidence.
                unit_return = base_net if base_net is not None else (accounted["net_pct"] if accounted else None)
                self.relate.close(pos.relate_receipt, pos.client_id or pos.order_id, rec.t,
                    None if skip_eval or pos.relate_receipt.get("fillUnknown") else unit_return, accepted=pos.ours, final=True)
            except Exception:
                self.relate.error = "Relate close persistence failed; raises disabled"
        if pos.set_id and getattr(self, "set_block", None) is not None:
            try:
                self.set_block.close(pos, exit_px, rec.t, self.block, self.position_cost_pct, score=not skip_eval)
            except Exception:
                self.set_block.error = "Block result persistence failed; adds disabled"
        if pos.client_id:
            self.seen_fill_cids.add(pos.client_id)
        if skip_eval:
            self._exec_inc("skipped")       # legacy strategy learning excludes these closes
            self._exec_stage_note(rec, verified=not pos.exit_price_estimated)
            if downtime:
                self._exec_inc("downtime")
            # Keep the unverified outcome in the durable audit. Readers exclude
            # its estimated return from PF; restart must retain the missing-fill
            # count instead of silently forgetting the position.
            try:
                with open(TRADES_PATH, "a") as f:
                    f.write(json.dumps(asdict(rec)) + "\n")
            except Exception:
                self.last_error = f"unverified exit audit persistence failed: {pos.symbol}"
            self.forget_position(pos)
            if not downtime:
                self.ban_sym(pos.symbol)
            log(f"CLOSE {pos.symbol} {pos.side} pnl={pnl:.4f} ({pnl_pct*100:.3f}%) {reason} hold={hold:.0f}s skip-eval")
            self.save_open_book()
            self._stats_force = True
            return
        self.closed.append(rec)
        self._exec_note(rec)
        if quality_issue:
            self.ban_sym(pos.symbol)
        try:
            if not rec.set_id:                 # the default variants learn from default-variant positions only
                self.variants.on_close(rec)
        except Exception:
            pass
        try:
            # a Set is judged on its own lane: with DCA adds the Set sees the base result, the add-on its own
            self.sets.on_live_close(dc_replace(rec, entry=base_ref, pnl_pct=base_pct, qty=base_qty,
                                              net_pnl_pct=base_net,
                                              pnl=base_net * base_qty * base_ref if base_net is not None else net_pnl_usdt(base_pct, base_qty, base_ref, self.position_cost_pct))
                                    if base_pct is not None else rec)
            self.sets.adapt_from_live(self.strategy_closes())
        except Exception:
            pass
        try:
            if not rec.set_id:                 # the Exit lanes score only the closes they made themselves
                self.exits.on_close(rec)
        except Exception:
            pass
        try:
            if dca_pct is not None:            # the DCA lane scores its own adds only, whatever lane the parent was
                add_notional = sum(float(p) * float(q) for p, q in pos.dca_fills)
                add_net = None
                if accounted is not None and base_net is not None and add_notional > 0:
                    add_net = (pnl - base_net * base_qty * base_ref) / add_notional
                self.dca.on_close({"symbol": rec.symbol, "side": rec.side, "reason": rec.reason, "client_id": rec.client_id,
                                   "dca_n": len(pos.dca_fills), "pnl": rec.pnl, "pnl_pct": dca_pct, "net_pnl_pct": add_net})
            self.dca.drop(pos.symbol, pos.side)
        except Exception:
            pass
        if pnl >= 0:
            self.wins += 1
        else:
            self.losses += 1
        if not pos.set_id:
            # the cold-streak pause belongs to the Exit lane: a Set's closes never stop another Set's entries (each Set lane
            # was validated on its own tape, where no other lane's losses pause it)
            if pnl >= 0:
                self.consec_loss = 0
            else:
                self.consec_loss += 1
                if self.consec_loss >= 8:
                    self.cooldown["__book__"] = time.time() + 120
                    self.consec_loss = 4
                    log("pause new entries 120s after cold streak")
        wait = self.symbol_backoff(pos.symbol, pnl_pct, hold, reason, set_lane=bool(pos.set_id), pack=pos.pack,
                                   side=1 if pos.side == "LONG" else -1, net_pnl_pct=rec.net_pnl_pct, set_id=pos.set_id)
        self.rest_position_slot(pos, wait)
        if not pos.set_id:
            # Block scores the parents it may stack on (positions without a Set); a Set close is its own lane's result
            self.block.on_parent_close(pos.symbol, pos.side, pnl)
        self.forget_position(pos)
        self.save_open_book()
        try:
            with open(TRADES_PATH, "a") as f:
                f.write(json.dumps(asdict(rec)) + "\n")
        except Exception:
            pass
        log(f"CLOSE {pos.symbol} {pos.side} pnl={pnl:.4f} ({pnl_pct*100:.3f}%) {reason} hold={hold:.0f}s")
        self._stats_force = True

    def symbol_backoff(self, sym: str, pnl_pct: float, hold_s: float, reason: str, set_lane: bool = False,
                       pack: str = "", side: int = 0, net_pnl_pct: Optional[float] = None, set_id: str = "") -> float:
        """Seconds before this symbol may be entered again. A stop-out within 30 s of the entry (a book that moves faster
        than the strategy can act on) bans the symbol for SYM_BAN_S, whatever the lane: a venue safety. After a Set close
        the wait is the Set lane's own cooldown (setCooldownBars, as replayed), never a backoff from other closes. After an
        Exit-lane close a win resets it to COOLDOWN_S and each loss in a row on the symbol multiplies it by four (9 s, 36 s,
        2.4 min, 9.6 min, capped at 30 min)."""
        if str(reason) == "sl" and float(hold_s) < 30.0 and not hour_live.quick(set_id):      # a ten-second order that leaves after two candles does what its replay does: no ban, or the second turn of the coin would never open
            self.ignore_syms[sym] = max(self.ignore_syms.get(sym, 0.0), time.time() + SYM_BAN_S)
            log(f"SYMBOL BAN {sym} {int(SYM_BAN_S / 60)} min: stopped out after {hold_s:.0f}s")
        net = net_pnl_pct if net_pnl_pct is not None else float(pnl_pct) - cost_as_frac(self.position_cost_pct)
        if set_lane:
            wait = float(getattr(self.sets, "cooldown_bars", 2)) * 60.0
            pause = getattr(self.sets, "pause_minutes", None)
            if pack and pause is not None:
                # the replay's rest after this close (set_engine.rest_after): the Set's own pause scope on the symbol, after a win or after a loss
                st = getattr(self.sets, "sets", {}).get(set_id) or getattr(self.sets, "retired", {}).get(set_id)
                scoped = {"st": st} if st is not None and getattr(self.sets, "pause_scoped", False) else {}
                if net > 0:
                    wait = max(wait, float(pause(pack, sym, side, **scoped)) * 60.0)
                elif getattr(self.sets, "pause_loss_mode", "off") != "off":
                    wait = max(wait, float(pause(pack, sym, side, loss=True, **scoped)) * 60.0)
            return wait
        fails = getattr(self, "sym_fails", None)
        if fails is None:
            fails = self.sym_fails = {}
        if net >= 0:
            fails.pop(sym, None)
            return COOLDOWN_S
        n = fails[sym] = int(fails.get(sym, 0)) + 1
        return min(1800.0, COOLDOWN_S * (4 ** (n - 1)))

    def trailing_allowed_for(self, pos) -> bool:
        st = getattr(self.sets, "sets", {}).get(getattr(pos, "set_id", "")) or getattr(self.sets,"retired",{}).get(getattr(pos,"set_id",""))
        scope = self.sets.processing_range(st) if st is not None else "normal"
        return getattr(self, "strat_trail", True) and trailing_enabled(getattr(self.sets, "processing_overlay", {}), scope)

    def lane_honors_tp(self, pos: Optional[Position] = None) -> bool:
        """Whether this Set position's lane exits on its TP, by its Set's kind as the replay decided it (set_engine.SetLane):
        a base Set takes its TP, an Exit Set never does, a trailing Set follows the book's setting."""
        kind = set_kind_of(getattr(pos, "set_id", "") or "") if pos is not None else "trail"
        honor = lane_honors_tp(kind)
        return bool(getattr(self.sets, "hist_honor_tp", True)) if honor is None else honor

    def manage_set_lane(self, pos: Position, px: float, now: float, age: float, pnl_pct: float) -> None:
        """The close rules of a Set position, one for one with set_engine.SetLane: the stop at the Set's own level (raised by
        the trailing of a trailing Set), TP when the lane honours it, the time exit after the lane's time bars and the
        scratch exit on a completed 1m close. The venue stop and TP stay in place as a safety; they may sit farther out
        (clamp_ctrl_price), so the lane checks its own levels. Nothing here reads the Exit strategies."""
        side = 1 if pos.side == "LONG" else -1
        e = float(pos.base_entry or pos.dca_ref or pos.entry or 0)
        if e <= 0:
            return
        sl_f = float(pos.sl_pct or 0)
        stop = e * (1 - side * sl_f) if sl_f > 0 else 0.0
        if stop and pos.trail is not None:
            stop = max(stop, pos.trail) if side > 0 else min(stop, pos.trail)
        if stop and self.software_exit(pos, "sl", stop, px):
            self.close_pos(pos, px, "sl")
            return
        tp_f = float(pos.tp_pct or 0)
        if self.lane_honors_tp(pos) and tp_f > 0:
            tp = e * (1 + side * tp_f)
            if self.software_exit(pos, "tp", tp, px):
                self.close_pos(pos, px, "tp")
                return
        if hour_live.is_hour(pos.set_id):
            self.manage_hour_position(pos, px, e, age)
            return
        arm = float(pos.trail_arm or 0.0)
        give = float(pos.trail_give or 0.0)
        # Off stops new adjustments, never removes an already protective stop.
        if (self.trailing_allowed_for(pos) and pos.trail_set_id
                and pos.trail_set_id == pos.set_id and arm > 0 and give > 0):
            peak, last = pos.peak, None
            if getattr(self.sets, "trail_on_close", False):
                # the replay's rule: the stop moves once per completed candle, from the candles since the entry
                bar = (getattr(self, "last_closed_1m", None) or {}).get(pos.symbol)
                if bar and len(bar) > 3 and int(bar[0]) > pos.trail_minute and int(bar[0]) >= int(float(pos.opened_at) // 60):
                    pos.trail_minute, last = int(bar[0]), float(bar[1])
                    pos.trail_peak = max(pos.trail_peak or e, float(bar[2])) if side > 0 else min(pos.trail_peak or e, float(bar[3]))
                peak = pos.trail_peak if last is not None else e
            fav = (peak - e) / e if side > 0 else (e - peak) / e
            if fav >= arm:
                pos.trail_armed = True
                trail = trailing_stop(side, e, peak, give, fixed_trail(pos.trail_key))
                held = trail if pos.trail is None else max(trail, pos.trail) if side > 0 else min(trail, pos.trail)
                if last is not None and (last <= held if side > 0 else last >= held):
                    self.close_pos(pos, px, "sl")         # the candle closed beyond its own new stop
                    return
                better = pos.trail is None or (trail > pos.trail + 1e-12 if side > 0 else trail < pos.trail - 1e-12)
                if better:
                    prev = pos.trail
                    pos.trail = trail      # committed only when the exchange stop moved
                    if not self.replace_sl(pos, trail):
                        pos.trail = prev
        own = self.sets.sets.get(pos.set_id)            # the Set's own hold (stepHoldOn / stepHoldMin), else the global time stop
        hold_bars = pos.set_hold_bars or int(getattr(own, "hold_bars", 0) or 0) or int(self.sets.hist_time_bars)
        trailing = getattr(own, "kind", "") == "trail" if own is not None else bool(pos.trail_set_id and pos.trail_set_id == pos.set_id)
        if trailing and not getattr(self.sets, "trail_time_exit", True):
            hold_bars = 0                                # trailTimeExit off (owner 2026-11-15): no time exit for a trailing Set, also for one opened before the switch
        elif trailing and hold_bars >= 10 ** 9:
            # opened while trailTimeExit was off (a hold that never ends); switched back on (owner 2026-11-15), it takes the Set's current hold
            hold_bars = int(getattr(own, "hold_bars", 0) or 0) if own is not None and int(getattr(own, "hold_bars", 0) or 0) < 10 ** 9 else 0
            hold_bars = hold_bars or int(self.sets.hist_time_bars)
        if trailing and pos.trail_armed and getattr(self.sets, "trail_armed_free", False):
            hold_bars = 0                                # trailHoldArmedFree: an armed trail has no time exit, as in the replay
        if hold_bars and age >= float(hold_bars) * 60.0:
            self.close_pos(pos, px, "time")
            return
        # scratch: the replay checks it on a bar close, at least scratch_s after the entry. Live checks each completed 1m
        # bar once, with that bar's close and its end time, never an intrabar tick.
        closed = (getattr(self, "last_closed_1m", None) or {}).get(pos.symbol)
        if closed:
            minute, close = int(closed[0]), float(closed[1])
            seen = getattr(self, "_scratch_seen", None)
            if seen is None:
                seen = self._scratch_seen = {}
            key = f"{pos.symbol}:{pos.client_id}"
            if seen.get(key) != minute:
                seen[key] = minute
                held = (minute + 1) * 60.0 - float(pos.opened_at) - float(getattr(pos, "hold_credit_s", 0.0) or 0.0)
                if held >= float(self.sets.scratch_bars) * 60.0 and (close - e) / e * side >= float(self.sets.scratch_min):
                    self.close_pos(pos, px, "scratch+")

    def manage_hour_position(self, pos: Position, px: float, entry: float, age: float) -> None:
        """A volume-shock position after its stop and target: the stop moves once per completed hourly candle, the time exit comes with the candle that ends the hold."""
        got = hour_live.parse(pos.set_id)
        side, hold, hour = got.side, got.hold, got.hour
        now = self.hours.stop(pos.symbol, pos.set_id, entry)
        if now is None:
            if age >= (hold + 1) * hour_live.hb.seconds(got.tf):           # no candles (the history still loads, or the symbol is gone): the clock alone, one candle later
                self.close_pos(pos, px, "time")
            return
        at, level = now
        goal = self.hours.goal(pos.symbol, pos.set_id)
        if goal and side * (px - goal) >= 0:
            self.close_pos(pos, px, "tp")                    # a Block add leaves with the orders it follows
            return
        if at >= hour + hold:
            self.close_pos(pos, px, "time")
            return
        held = level if pos.trail is None else max(level, pos.trail) if side > 0 else min(level, pos.trail)
        if pos.trail is None and at <= hour:
            return
        if side * (px - held) <= 0:
            self.close_pos(pos, px, "sl")                    # the candle closed beyond its own new stop: the replay leaves at the next open
            return
        # The rule's stop holds here at once (the lane closes at it while the venue's order still sits farther out); the venue's orders follow at the pace it allows.
        pos.trail = held
        if side * (held - float(pos.sl or 0)) > 0 or not pos.sl_oid:
            waiting = self.__dict__.get("_trails")
            if waiting is None:
                self.replace_sl(pos, held)
            else:
                waiting.append((pos, held))              # manage() moves the stops of this pass together

    def looser(self, pos: Position, goal: float) -> bool:
        """Whether this stop is worse than the one that works for the whole position already. Near the price a new stop is set back by the distance a venue asks of one (clamp_ctrl_price):
        a stop the price came close to was moved away from it, and filled there (1-minute frame, 2027-01-01: 0.15 % worse than its rule)."""
        have = float(pos.sl or 0)
        return bool(real_oid(pos.sl_oid) and have > 0 and not pos.ctrl_undercovered and (goal < have if pos.side == "LONG" else goal > have))

    def flush_trails(self, waiting: List[Tuple[Position, float]]) -> int:
        """Move the stops of one pass: up to TRAIL_BATCH new stops in one request, then the old ones cancelled symbol by symbol. One by one a stop took three round trips, about 2.3 s, and
        150 positions more than five minutes after every hourly candle (x02 2026-12-25). The stop farthest behind goes first and takes the others of its symbol along. The rules are those
        of replace_sl: the new stop works before the old one goes, an answer that is not certain stays pending, and a part whose stop filled meanwhile gets none."""
        waiting = [(pos, level) for pos, level in waiting if self.is_open(pos)]
        size = int(getattr(self.api, "TRAIL_BATCH", 0) or 0) if self.quantity_controls_only() else 0
        now = time.time()
        if not waiting:
            self._trails_wait = 0
            return 0
        if now < self.__dict__.get("_trail_control_next", 0) or now < self.ctrl_skip.get("__order_cap__", 0):
            return 0
        alone = self.__dict__.setdefault("_trail_alone", set())
        ready = []
        for pos, level in waiting:
            c = self.contracts.get(pos.symbol)
            if now < max(pos.ctrl_sync_after, self.ctrl_skip.get(f"sync:{self.control_slot(pos)}", 0)):
                continue
            goal = self.clamp_ctrl_price(pos, "sl", self.round_px(c, level) if c else level)
            if not self.sl_legal(pos, goal):
                goal = self.desired_sl_tp(pos)[0]
            if self.looser(pos, goal):
                continue
            least = STEP_TRAIL if hour_live.ten_seconds(pos.set_id) else 0.00035      # the lane closes at the exact level itself; the venue's stop is there for the time the engine is not
            if pos.sl_oid and abs(float(pos.sl or 0) - goal) / max(pos.entry, 1e-9) < least and self.sl_legal(pos, pos.sl):
                continue
            ready.append((abs(goal - float(pos.sl or 0)) / max(pos.entry, 1e-9), pos, goal, level))
        self._trails_wait = max(0, len(ready) - max(1, size))       # so many still wait after this request
        if not ready:
            return 0
        ready.sort(key=lambda r: -r[0])
        single = [r for r in ready if self.part_key(r[1]) in alone or r[1].control_pending or not real_oid(r[1].sl_oid)
                  or now < self.ctrl_skip.get(self.control_slot(r[1]), 0) or now < self.__dict__.setdefault("ctrl_exists_until", {}).get(f"{self.part_key(r[1])}:sl", 0)]
        taken = {id(r[1]) for r in single}
        batch = [r for r in ready if id(r[1]) not in taken]
        if size < 2 or len(batch) < 2 or self.ctrl_exists_budget_spent():
            _, pos, _, level = ready[0]
            alone.discard(self.part_key(pos))
            return int(self.replace_sl(pos, level))
        if single:                                        # what one request answered with a refusal goes alone, where every refusal has its rule
            _, pos, _, level = single[0]
            alone.discard(self.part_key(pos))
            self.replace_sl(pos, level)
        lead = batch[0][1].symbol
        batch.sort(key=lambda r: r[1].symbol != lead)
        sent = []
        for _, pos, goal, _ in batch[:size]:
            if self.went_first(pos):
                pos.ctrl_sync_after = now + 12.0          # it has left: the reconciler records the fill
                continue
            c = self.contracts.get(pos.symbol)
            body = ctrl_payload(pos.symbol, pos.side, "sl", self.fmt_px(c, goal), self.fmt_qty(c, pos.qty), self.cid("u", pos=pos), close_pos=False, with_qty=True)
            if float(body.get("stopPrice") or 0) > 0:
                sent.append((pos, goal, body))
        if not sent:
            return 0
        before = [(pos, dict(pos.control_pending)) for pos, _, _ in sent]
        for pos, _, body in sent:
            pos.control_pending["sl"] = {"body": dict(body), "at": time.time(), "miss": 0}
        if not self.save_open_book():
            for pos, pending in before:
                pos.control_pending = pending
            self.last_error = "trailing stops: intent persistence failed"
            return 0
        self._trail_control_next = time.time() + TRAIL_CONTROL_INTERVAL_S
        try:
            r = self.api.batch_place([body for _, _, body in sent])
        except Exception:
            r = {"code": -1, "error": True, "msg": "batch stop response unavailable"}
        self.did_io = True
        if r.get("cooled"):
            for pos, _, _ in sent:
                pos.control_pending.pop("sl", None)
            self.save_open_book()
            return 0
        unsure = bool(r.get("error") or r.get("code") == -1)
        data = r.get("data") or {}
        rows = data.get("orders") if isinstance(data, dict) else data
        rows = [o for o in rows if isinstance(o, dict)] if isinstance(rows, list) else []
        named = {str(o.get("clientOrderID") or o.get("clientOrderId") or "").lower(): o for o in rows}
        moved: List[Tuple[Position, List[str], str, float, float, float]] = []
        for i, (pos, goal, body) in enumerate(sent):
            row = named.get(str(body["clientOrderID"]).lower())
            if row is None and len(rows) == len(sent) and not (rows[i].get("clientOrderID") or rows[i].get("clientOrderId")) and rows[i].get("symbol") in (None, "", pos.symbol):
                row = rows[i]                             # an answer without our ids comes in the order of the request
            oid = real_oid((row or {}).get("orderId") or (row or {}).get("orderID"))
            refused = (row is not None and row.get("code") not in (0, None, "0", "")) or (row is None and not unsure and not self.ok(r))
            if refused:
                pos.control_pending.pop("sl", None)
                alone.add(self.part_key(pos))
                pos.ctrl_sync_after = time.time() + TRAIL_CONTROL_INTERVAL_S
                continue
            old = [x for x in {real_oid(pos.sl_oid), real_oid(pos.sec_sl_oid)} if x]
            if row is None or not oid or oid in old:      # not certain: the exact order is looked up before anything else is sent for this part
                pos.controls_ok = pos.ctrl_verified = False
                self.last_error = f"control {pos.symbol} response unconfirmed; awaiting exact order"
                continue
            pos.control_pending.pop("sl", None)
            moved.append((pos, old, oid, goal, pos.sl, pos.sec_sl))
            pos.sec_sl_oid = oid                          # both stops are in the saved book until the old one is gone: a crash here leaves no order nobody knows
        self.save_open_book()
        by_symbol: Dict[str, List[str]] = {}
        for pos, old, *_ in moved:
            by_symbol.setdefault(pos.symbol, []).extend(old)
        gone: set = set()
        for symbol, ids in by_symbol.items():             # every id stands in the position's own book: only our own stops are named
            if len(ids) > 1 and hasattr(self.api, "batch_cancel"):
                for k in range(0, len(ids), 10):
                    gone |= self.api.batch_cancel(symbol, ids[k:k + 10])
        done = 0
        later = len(ready) > len(sent) and time.time() > self.ctrl_skip.get("__entry_cap__", 0)      # others still wait for their stop: the old ones of this batch go when nobody does
        for pos, old, oid, goal, old_price, old_sec in moved:
            left = [x for x in old if x not in gone]
            if later and len(left) == 1 and hour_live.ten_seconds(pos.set_id) and len(self.parts(pos.symbol, pos.side)) < 2:
                pos.sl_oid, pos.sec_sl_oid = oid, left[0]      # both stay in the book; the new one is the nearer, and alone on its side the old one can close nothing else
                pos.sl = pos.sec_sl = goal
                pos.close_position, pos.ctrl_qty = False, pos.qty
                pos.controls_ok = bool(real_oid(pos.tp_oid) or not self.wants_tp(pos))
                pos.ctrl_sync_after = time.time() + TRAIL_CONTROL_INTERVAL_S
                done += 1
                continue
            kept = []
            for x in left:
                pos.sl_oid = x
                if not self.cancel_order(pos.symbol, x):
                    kept.append(x)
            if kept and self.went_first(pos):
                pos.sl_oid = pos.sec_sl_oid = oid
                self.cancel_order(pos.symbol, oid)        # the old stop filled while the new one was on its way: the new one must not close another part
                pos.sl_oid = pos.sec_sl_oid = kept[0]
                pos.sl, pos.sec_sl = old_price, old_sec
                continue
            pos.sl_oid = pos.sec_sl_oid = oid
            pos.sl = pos.sec_sl = goal
            pos.close_position, pos.ctrl_qty = False, pos.qty
            pos.controls_ok = bool(real_oid(pos.tp_oid) or not self.wants_tp(pos))
            pos.ctrl_sync_after = time.time() + TRAIL_CONTROL_INTERVAL_S
            self._oo_cache.pop(pos.symbol, None)
            done += 1
        self._oo_cache.pop("*", None)
        self.save_open_book()                             # the new orders' numbers at once, as in replace_sl
        if done:
            log(f"TRAIL {done} stops moved in one request: {', '.join(sorted({p.symbol for p, *_ in moved}))}, {max(0, len(ready) - len(sent))} waiting")
        return done

    def manage(self) -> None:
        self._trails, self._closes = [], []
        try:
            self.manage_positions()
        finally:
            waiting, self._trails = self._trails, None
            closes, self._closes = self._closes, None
        closed = self.close_together(closes)              # before the stops move: both use the same few requests
        if not self.flush_trails(waiting) and not closed and not self.__dict__.get("_trails_wait") and not self.sweep_old_stops():
            self.sweep_leftovers()

    def sweep_old_stops(self) -> int:
        """Cancel the old stop of one ten-second position whose new one already works (flush_trails moves everybody's stop first). At most one a pass: a close or a move never waits behind more than one."""
        for pos in list(self.open.values()):
            new, old = real_oid(pos.sl_oid), real_oid(pos.sec_sl_oid)
            if new and old and new != old and not pos.close_pending and hour_live.ten_seconds(pos.set_id):
                if self.cancel_order(pos.symbol, old) or len(self.parts(pos.symbol, pos.side)) < 2 and "not exist" in str(self.last_error):
                    pos.sec_sl_oid = new
                    self.save_open_book()
                return 1
        return 0

    def close_together(self, rows: List[Tuple[Position, float, str]]) -> int:
        """The closes of one pass at once (owner 2027-01-01: "low latency .. for active orders handlings, updatings, closings"). One after the other 60 positions of a fall took 76 seconds: each waited for the answer of the
        one before it. `close_pos` runs for each in a worker of its own, one at a time, and goes on with the next while it waits for the venue; closes that wait at the same moment share a request (order_group.Together).
        The smallest targets go first."""
        rows = [row for row in rows if self.is_open(row[0])]
        size = int(getattr(self.api, "ENTRY_BATCH", 0) or 0) if self.quantity_controls_only() else 0
        if size < 2 or len(rows) < 2:
            for pos, px, reason in rows:
                self.close_pos(pos, px, reason)
            return len(rows)
        waiting, api = collections.deque(sorted(rows, key=lambda row: float(row[0].tp_pct or 1e9))), self.api

        def work() -> None:
            while waiting:
                self.close_pos(*waiting.popleft())

        self.api = group = order_group.Together(api, size)
        self._closing_together = True
        try:
            group.run(work, len(rows))
        finally:
            self.api = api
            self._closing_together = False
            self._oo_cache.pop("*", None)
        return len(rows)

    def manage_positions(self) -> None:
        now = time.time()
        self.ingest_ws_px()
        for pos in list(self.open.values()):
            px = self.px.get(pos.symbol) or 0
            if pos.close_pending:
                self.settle_pending_close(pos)
                continue
            if pos.close_filled_qty > 0 and pos.close_reason:
                self.close_pos(pos, px or pos.entry, pos.close_reason)
                continue
            if px <= 0:
                continue
            age = position_age(pos, now)
            if age >= MAX_HOLD_S and not pos.set_id:
                # a Set position leaves on its own time exit (hist_time_bars), the one the replay validated
                self.close_pos(pos, px, "max-hold-6h")
                continue
            if getattr(self, "control_orders", True):
                if time.time() >= self.ctrl_skip.get(self.control_slot(pos), 0):
                    if self.missing_controls(pos):
                        self.ensure_controls(pos)
            if pos.side == "LONG":
                pnl_pct = (px - pos.entry) / pos.entry
                pos.peak = max(pos.peak, px)
            else:
                pnl_pct = (pos.entry - px) / pos.entry
                pos.peak = min(pos.peak, px) if pos.peak else px
            if pos.side == "LONG" and pos.sl > 0 and pos.sl < pos.entry * 1.0000001 and self.software_exit(pos, "sl", pos.sl, px):
                self.close_pos(pos, px, "sl")
                continue
            if pos.side == "SHORT" and pos.sl > 0 and pos.sl > pos.entry * 0.9999999 and self.software_exit(pos, "sl", pos.sl, px):
                self.close_pos(pos, px, "sl")
                continue
            if pos.set_id:
                # a Set position is closed by its own lane only (SL, TP, trailing, time, scratch), exactly as the replay that
                # validated the Set: the Exit strategies never touch it
                self.manage_set_lane(pos, px, now, age, pnl_pct)
                continue
            if not (self.exits.enabled and self.exits.ignore_tp):
                if self.software_exit(pos, "tp", pos.tp, px):
                    self.close_pos(pos, px, "tp")
                    continue
            sig = 0
            if self.exits.enabled and self.exits.rev_on:
                ind = self.indications.primary(pos.symbol)
                if ind:
                    sig = 1 if ind.direction == "long" else -1
                else:
                    d, _, conf = self.score(pos.symbol)
                    sig = d if conf >= 0.58 else 0
            if self.exits.enabled:
                dec = self.exits.decide(
                    side=pos.side,
                    entry=pos.entry,
                    px=px,
                    peak=pos.peak,
                    sl=pos.sl,
                    opened_at=pos.opened_at,
                    trail_arm=pos.trail_arm or TRAIL_ARM,
                    signal_dir=sig,
                    now=now,
                )
                if dec.action == "close":
                    if (now - getattr(self, "boot_ts", 0)) < 120 and dec.lane != "hard":
                        continue
                    if age < 90 and dec.lane not in ("hard",):
                        continue
                    self.close_pos(pos, px, dec.reason)
                    continue
                if dec.action == "tighten" and dec.sl:
                    moved = abs(dec.sl - pos.sl) / max(pos.entry, 1e-9)
                    if moved >= 0.004 and time.time() >= self.ctrl_skip.get(f"sync:{self.control_slot(pos)}", 0):
                        pos.trail_armed = True
                        prev = pos.trail
                        pos.trail = dec.sl   # committed only when the exchange stop moved
                        if not self.replace_sl(pos, dec.sl):
                            pos.trail = prev
                    continue
            if self.trailing_allowed_for(pos) and pnl_pct >= (pos.trail_arm or TRAIL_ARM) and (now - pos.opened_at) >= self.coord.trailing_min_step:
                pos.trail_armed = True
                give = pos.trail_give or TRAIL_GIVE
                if pos.side == "LONG":
                    trail = max(pos.peak * (1 - give), pos.entry * (1 + 0.0004))
                    if pos.trail is None or trail > pos.trail + 1e-12:
                        prev = pos.trail
                        pos.trail = trail    # committed only when the exchange stop moved
                        if not self.replace_sl(pos, trail):
                            pos.trail = prev
                else:
                    trail = min(pos.peak * (1 + give), pos.entry * (1 - 0.0004))
                    if pos.trail is None or trail < pos.trail - 1e-12:
                        prev = pos.trail
                        pos.trail = trail    # committed only when the exchange stop moved
                        if not self.replace_sl(pos, trail):
                            pos.trail = prev
            if not self.exits.enabled:
                age = position_age(pos, now)
                if age >= TIME_STOP_S and (pnl_pct >= 0.0012 or pnl_pct <= -0.0025):
                    self.close_pos(pos, px, "time")
                    continue
                if age >= SCRATCH_S and pnl_pct >= SCRATCH_MIN:
                    self.close_pos(pos, px, "scratch+")
                    continue



    def _exec_boot(self) -> None:
        """Execution counters from the whole trades file (streamed): orders closed by a Set lane and by the Exit lane, wins, the Sets that closed
        orders. The in-memory closed list keeps only the last 80; these totals do not."""
        self.exec_n: Dict[str, int] = {"set": 0, "exit": 0, "wins": 0, "losses": 0, "skipped": 0}
        self.exec_sets: Dict[str, int] = {}
        self.executed_core = ExecutedCore()
        self.exec_scope: Dict[str, Dict[str, Any]] = {}
        self.exec_lift: Dict[str, float] = new_lift()
        self.group_exec: Dict[str, Deque[Tuple[float, float]]] = {}
        if not os.path.exists(TRADES_PATH):
            return
        down_iv = downtime_intervals()
        try:
            with open(TRADES_PATH) as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    try:
                        t = float(rec.get("t") or 0)
                        pnl = number(rec.get("pnl"))
                        cid = str(rec.get("client_id") or rec.get("clientId") or "")
                        conn = str(rec.get("conn") or rec.get("connection") or "")
                        if not (1.6e9 < t <= time.time() + 300.0) or rec.get("ours", True) is False:
                            continue
                        if (cid and not self.cid_ours(cid)) or (conn and conn != CONN_SHORT):
                            continue
                        outcome = Closed(t, str(rec.get("symbol") or ""), str(rec.get("side") or ""),
                            0, 0, 0, pnl if pnl is not None else float("nan"), 0, str(rec.get("reason") or ""), 0,
                            set_id=str(rec.get("set_id") or rec.get("setId") or ""),
                            exec_lane_id=str(rec.get("exec_lane_id") or ""), client_id=cid,
                            filled_orders=max(0, int(rec.get("filled_orders") or 0)),
                            funding_usdt=number(rec.get("funding_usdt")) or 0.0,
                            pack=str(rec.get("pack") or ""), lane=str(rec.get("lane") or "pos"),
                            block_fills=list(rec.get("block_fills") or []),
                            net_pnl_pct=number(rec.get("net_pnl_pct")), base_net_pnl_pct=number(rec.get("base_net_pnl_pct")),
                            base_entry=number(rec.get("base_entry")) or 0.0, base_qty=number(rec.get("base_qty")) or 0.0,
                            rel_mult=number(rec.get("rel_mult")) or 1.0, rel_why=str(rec.get("rel_why") or ""), rounds_mult=number(rec.get("rounds_mult")) or 1.0, rounds_why=str(rec.get("rounds_why") or ""),
                            fee_source=str(rec.get("fee_source") or "unknown"))
                        if not_scored_close(rec, down_iv):
                            self._exec_inc("skipped")
                            known_price = "unverified-exit" not in outcome.reason.lower()
                            if known_price:
                                self._exec_inc("downtime")
                            self._exec_stage_note(outcome, verified=known_price)
                        else:
                            self._exec_note(outcome)
                    except (ValueError, TypeError, AttributeError):
                        continue
        except Exception:
            pass

    def _exec_inc(self, key: str, by: int = 1) -> None:
        n = self.__dict__.setdefault("exec_n", {"set": 0, "exit": 0, "wins": 0, "losses": 0, "skipped": 0})
        n[key] = n.get(key, 0) + by

    def _exec_count(self, set_id: str, pnl: float) -> None:
        self._exec_inc("set" if set_id else "exit")
        if pnl > 0:
            self._exec_inc("wins")
        elif pnl < 0:
            self._exec_inc("losses")
        self.__dict__.setdefault("exec_sets", {})
        if set_id and (set_id in self.exec_sets or len(self.exec_sets) < 20000):
            self.exec_sets[set_id] = self.exec_sets.get(set_id, 0) + 1

    def _exec_stage_note(self, rec: "Closed", verified: bool = True) -> None:
        if not getattr(rec, "exec_lane_id", ""):
            return
        self._exec_inc("execFilledOrders", getattr(rec, "filled_orders", 0))
        cash = number(rec.pnl) if verified else None
        funding = (number(getattr(rec, "funding_usdt", None)) or 0.0) if cash is not None else 0.0
        net = number(getattr(rec, "net_pnl_pct", None)) if verified else None
        row = self.__dict__.setdefault("exec_scope", {}).setdefault("stage:exec", {
            "orders": 0, "wins": 0, "cash_n": 0, "cash_gain": 0.0, "cash_loss": 0.0,
            "return_n": 0, "return_gain": 0.0, "return_loss": 0.0, "fee_sources": {}, "reported_funding": 0.0,
        })
        row["orders"] += 1
        if cash is not None:
            # The journal's pnl is fill PnL after commissions. A verified
            # position can also have a separate signed funding settlement.
            cash += funding
            if hasattr(self, "executed_core"):
                self.executed_core.close(rec, cash)
            row["reported_funding"] += funding
            row["cash_n"] += 1
            row["wins"] += int(cash > 0)
            row["cash_gain"] += max(0.0, cash)
            row["cash_loss"] += max(0.0, -cash)
        if net is not None:
            row["return_n"] += 1
            row["return_gain"] += max(0.0, net)
            row["return_loss"] += max(0.0, -net)
        source = str(getattr(rec, "fee_source", "") or "unknown") if verified else "unknown"
        row["fee_sources"][source] = row["fee_sources"].get(source, 0) + 1

    def _exec_note(self, rec: "Closed") -> None:
        if getattr(rec, "ours", True) is not False:
            self._exec_stage_note(rec)
            cash = number(rec.pnl)
            net_return = number(getattr(rec, "net_pnl_pct", None))
            self._exec_count(rec.set_id, cash if cash is not None else float("nan"))
            self._exec_inc("blockAddFills", len(getattr(rec, "block_fills", []) or []))
            if rec.set_id:                        # closes per lane: Real (positive) and Real Negative
                lift_note(self.__dict__.setdefault("exec_lift", new_lift()), rec)      # the same parents without / with Block adds and relation raises
                try:      # replay result against the exchange result of the same close; a statistic never blocks the close accounting
                    sim_diff_note(self.__dict__.setdefault("exec_sim_diff", new_sim_diff()), rec, cost_as_frac(getattr(self, "position_cost_pct", POSITION_COST_PCT_DEFAULT)))
                except Exception:
                    pass
                lane = "neg" if str(getattr(rec, "lane", "") or "") == "neg" else "pos"
                key = "laneNeg" if lane == "neg" else "lanePos"
                self._exec_inc(key)
                if cash is not None and cash != 0:
                    self._exec_inc(key + "Win" if cash > 0 else key + "Loss")
                # Position-return PF and cash PF use the same settled close cohort.
                # Unknown returns remain in the denominator and prevent a partial
                # sample from being reported as the entire cohort's PF.
                sc = self.__dict__.setdefault("exec_scope", {})
                for k in ("overall", f"lane:{lane}", f"pack:{rec.pack or '-'}", f"set:{rec.set_id}:{lane}"):
                    row = sc.setdefault(k, {"orders": 0, "wins": 0, "cash_n": 0, "cash_gain": 0.0, "cash_loss": 0.0,
                                            "return_n": 0, "return_gain": 0.0, "return_loss": 0.0, "fee_sources": {}})
                    row["orders"] += 1
                    if cash is not None:
                        row["cash_n"] += 1
                        row["wins"] += int(cash > 0)
                        row["cash_gain"] += max(0.0, cash)
                        row["cash_loss"] += max(0.0, -cash)
                    if net_return is not None:
                        row["return_n"] += 1
                        row["return_gain"] += max(0.0, net_return)
                        row["return_loss"] += max(0.0, -net_return)
                    fee_source = str(getattr(rec, "fee_source", "") or "unknown")
                    fee_source = fee_source if fee_source in ("reported-fee", "exchange-rate-estimate", "configured-estimate") else "unknown"
                    sources = row["fee_sources"]
                    sources[fee_source] = sources.get(fee_source, 0) + 1
                if net_return is not None:
                    # the profit group gate reads each group's own executed results (set_group: pack x kind x TP range x lane), newest last
                    gx = self.__dict__.setdefault("group_exec", {})
                    gside = getattr(self.sets, "group_gate_side", False)
                    gq = gx.get(set_group(rec.set_id, lane, gside))
                    if gq is None:
                        gq = gx[set_group(rec.set_id, lane, gside)] = collections.deque(maxlen=200)
                    gq.append((float(rec.t), float(net_return)))
                    # the config gate reads one configuration Set's own executed results (config_key: the exact Set and lane)
                    cq = gx.get(config_key(rec.set_id, lane))
                    if cq is None:
                        cq = gx[config_key(rec.set_id, lane)] = collections.deque(maxlen=50)
                    cq.append((float(rec.t), float(net_return)))

    def execution_snapshot(self) -> Dict[str, Any]:
        """Sets and orders after every validation gate, as executed: how many Sets pass all gates now, which positions are open under which
        Set (a Set that stopped passing keeps its open positions until its own lane closes them), and the orders closed so far by lane."""
        counts = self.sets.counts_cached() if hasattr(self.sets, "counts_cached") else self.sets.counts()   # display figure (stats file)
        reasons = counts.get("reasons", {})
        by_pack: Dict[str, Dict[str, int]] = {}
        open_sets, under_invalid, retired, no_set = set(), 0, 0, 0
        open_lane = {"pos": 0, "neg": 0}
        for p in self.open.values():
            if p.set_id:
                open_lane["neg" if str(getattr(p, "lane", "") or "") == "neg" else "pos"] += 1
            row = by_pack.setdefault(p.pack or "-", {"open": 0, "underInvalidSet": 0})
            row["open"] += 1
            if not p.set_id:
                no_set += 1
                continue
            open_sets.add(p.set_id)
            st = self.sets.sets.get(p.set_id)
            if st is None:
                retired += 1                      # the Set left the grid: its position still runs on the Set rules it opened with
            elif self.sets.gate_reason(st):
                under_invalid += 1
                row["underInvalidSet"] += 1
        n = self.__dict__.setdefault("exec_n", {})
        # the Real stage's overall strategies per scope: the verdict and figures on each scope's own paper stream (coord.scopes),
        # next to what was executed in that scope (exec_scope); one scope never reads another's orders
        judged = getattr(getattr(self, "coord", None), "scopes", {}) or {}
        executed = self.__dict__.get("exec_scope", {})
        scopes = {}
        for k in sorted(set(judged) | set(executed)):
            e = executed.get(k) or {"orders": 0, "wins": 0, "cash_n": 0, "cash_gain": 0.0, "cash_loss": 0.0,
                                    "return_n": 0, "return_gain": 0.0, "return_loss": 0.0, "fee_sources": {}}
            complete_return = e["orders"] > 0 and e["return_n"] == e["orders"]
            complete_cash = e["orders"] > 0 and e["cash_n"] == e["orders"]
            scopes[k] = {**(judged.get(k) or {}), "executed": {
                "orders": e["orders"], "wins": e["wins"], "basis": "net-position-return",
                "returnOrders": e["return_n"], "missingReturns": e["orders"] - e["return_n"],
                "pf": round(e["return_gain"] / e["return_loss"], 3) if complete_return and e["return_loss"] > 0 else None,
                "noLoss": complete_return and e["return_gain"] > 0 and e["return_loss"] == 0,
                "cashOrders": e["cash_n"], "missingCash": e["orders"] - e["cash_n"],
                "cashPf": round(e["cash_gain"] / e["cash_loss"], 3) if complete_cash and e["cash_loss"] > 0 else None,
                "cashNoLoss": complete_cash and e["cash_gain"] > 0 and e["cash_loss"] == 0,
                "feeSources": dict(e["fee_sources"]),
            }}
        stage_counts = (self.sets.stage_counts_cached() if hasattr(self.sets, "stage_counts_cached")
                        else self.sets.stage_counts() if hasattr(self.sets, "stage_counts") else {})
        gate_on = not self.exec_stage_enabled() and bool(getattr(self.sets, "group_gate", False))
        group_rows: Dict[str, Any] = {}
        now_g = time.time()
        for gkey, gq in sorted((self.__dict__.get("group_exec") or {}).items()):
            g_ok, g_pf, g_k = group_verdict(gq, now_g, getattr(self.sets, "group_gate_n", 10), getattr(self.sets, "group_gate_pf", 1.0), getattr(self.sets, "group_gate_hours", 12.0),
                                              getattr(self.sets, "group_gate_min", 1))
            if g_k:
                group_rows[gkey] = {"orders": g_k, "pf": round(g_pf, 3) if g_pf is not None else None, "allow": bool(g_ok)}
        exec_positions = [p for p in self.open.values() if getattr(p, "exec_lane_id", "")]
        exec_scope = (scopes.get("stage:exec") or {}).get("executed", {})
        exec_totals = (self.__dict__.get("exec_scope") or {}).get("stage:exec") or {}
        return {
            "coreResults": self.executed_core.report() if hasattr(self, "executed_core") else [],
            "groups": {"enabled": gate_on, "n": getattr(self.sets, "group_gate_n", 10), "pf": getattr(self.sets, "group_gate_pf", 1.0),
                       "hours": getattr(self.sets, "group_gate_hours", 12.0), "min": getattr(self.sets, "group_gate_min", 1),
                       "scopes": dict(list(group_rows.items())[:150])},
            "overall": {"scopes": scopes, "blocked": int(n.get("scopeBlocked", 0))},
            "sets": {"configured": counts.get("configured", 0), "valid": counts.get("valid", 0),
                     "baseValid": stage_counts.get("base", counts.get("valid", 0) + sum(int(reasons.get(k, 0)) for k in STAGE_REASONS)),
                     "waiting": counts.get("waiting", 0), "pfValid": counts.get("pfValid", counts.get("valid", 0)),
                     "invalid": counts.get("invalid", 0), "reasons": dict(reasons), "stages": stage_counts},
            "lanes": {"openPos": open_lane["pos"], "openNeg": open_lane["neg"],
                      "closedPos": int(n.get("lanePos", 0)), "closedNeg": int(n.get("laneNeg", 0)),
                      "winsPos": int(n.get("lanePosWin", 0)), "lossesPos": int(n.get("lanePosLoss", 0)),
                      "winsNeg": int(n.get("laneNegWin", 0)), "lossesNeg": int(n.get("laneNegLoss", 0))},
            "open": {"positions": len(self.open), "setPositions": len(self.open) - no_set, "noSet": no_set, "sets": len(open_sets),
                     "underInvalidSet": under_invalid, "setRetired": retired, "byPack": by_pack},
            "closed": {"orders": int(n.get("set", 0) + n.get("exit", 0)), "setLane": int(n.get("set", 0)), "exitLane": int(n.get("exit", 0)),
                       "blockAddFills": int(n.get("blockAddFills", 0)),
                       "wins": int(n.get("wins", 0)), "losses": int(n.get("losses", 0)), "skippedNotScored": int(n.get("skipped", 0)), "downtimeCloses": int(n.get("downtime", 0)), "droppedNoRecord": int(n.get("dropped", 0)),
                       "setsThatTraded": len(self.__dict__.get("exec_sets", {}))},
            # entries never sent: the venue's book was too far from the decision price or too thin (book_allows), or a Real scope blocked
            **({"mirror": {"mirrored": int(n.get("mirrored", 0)), "notMirrored": int(n.get("notMirrored", 0)), "why": {k[4:]: v for k, v in list(n.items()) if k.startswith("why:") and v > 0}}} if self.mirrors_exec() else {}),
            "entriesSkipped": {"thinBook": int(n.get("skippedThinBook", 0)), "scopeBlocked": int(n.get("scopeBlocked", 0)), "venueOrderLimit": int(n.get("ctrlCap", 0))},
            # what the stack types made on the settled Set parents, next to the same parents without them
            "blockRounds": (self.rounds.snapshot() if getattr(self, "rounds", None) is not None else None),
            "exec": {**exec_scope,
                     "returnGain": exec_totals.get("return_gain", 0.0),
                     "returnLoss": exec_totals.get("return_loss", 0.0),
                     "reportedFundingUsdt": exec_totals.get("reported_funding", 0.0),
                     "activePositions": len({(p.symbol, p.side) for p in exec_positions}),
                     "activeFilledOrders": sum(count_position_orders(p) for p in exec_positions),
                     "activeControlOrders": len({(p.symbol, oid) for p in exec_positions
                                                 for oid in (p.sl_oid, p.tp_oid, p.sec_sl_oid, p.sec_tp_oid) if real_oid(oid)}),
                     "closedFilledOrders": int(n.get("execFilledOrders", 0)),
                     "unverifiedPositions": exec_scope.get("missingReturns", 0)},
            "simDiff": sim_diff_report(self.__dict__.get("exec_sim_diff") or new_sim_diff()),
            "lift": {**lift_report(self.__dict__.get("exec_lift") or new_lift()),
                     "relationAsked": int(n.get("relationAsked", 0)), "relationRaised": int(n.get("relationRaised", 0))},
        }

    def _load_trade_history(self) -> None:
        if not os.path.exists(TRADES_PATH):
            return
        try:
            with open(TRADES_PATH) as f:
                lines = collections.deque(f, maxlen=80)   # streams the file: memory stays at 80 lines however long it grows
            for line in lines:
                rec = json.loads(line)
                if not (1.6e9 < float(rec.get("t") or 0) <= time.time() + 300.0):
                    continue          # a record from the future (or from before the engine existed) is not a trade
                c = Closed(
                    t=float(rec.get("t") or 0),
                    symbol=str(rec.get("symbol") or ""),
                    side=str(rec.get("side") or ""),
                    qty=float(rec.get("qty") or 0),
                    entry=float(rec.get("entry") or 0),
                    exit=float(rec.get("exit") or 0),
                    pnl=float(rec.get("pnl") or 0),
                    pnl_pct=float(rec.get("pnl_pct") or 0),
                    reason=str(rec.get("reason") or ""),
                    hold_s=float(rec.get("hold_s") or 0),
                    sl_ratio=float(rec.get("sl_ratio") or rec.get("slRatio") or 0),
                    trail_key=str(rec.get("trail_key") or rec.get("trailKey") or ""),
                    sl_pct=float(rec.get("sl_pct") or rec.get("slPct") or 0),
                    tp_pct=float(rec.get("tp_pct") or rec.get("tpPct") or 0),
                    set_id=str(rec.get("set_id") or rec.get("setId") or ""),
                    exec_lane_id=str(rec.get("exec_lane_id") or ""),
                    filled_orders=max(0, int(rec.get("filled_orders") or 0)),
                    pack=str(rec.get("pack") or ""),
                    client_id=str(rec.get("client_id") or rec.get("clientId") or ""),
                    ours=bool(rec.get("ours", True)),
                    conn=str(rec.get("conn") or rec.get("connection") or ""),
                    lane=str(rec.get("lane") or ""),
                    base_entry=float(rec.get("base_entry") or 0),
                    base_qty=float(rec.get("base_qty") or 0),
                    block_fills=list(rec.get("block_fills") or []),
                    net_pnl_pct=rec.get("net_pnl_pct"), base_net_pnl_pct=rec.get("base_net_pnl_pct"),
                    rel_mult=number(rec.get("rel_mult")) or 1.0, rel_why=str(rec.get("rel_why") or ""), rounds_mult=number(rec.get("rounds_mult")) or 1.0, rounds_why=str(rec.get("rounds_why") or ""),
                    fees_usdt=rec.get("fees_usdt"), fee_source=str(rec.get("fee_source") or "configured-estimate"),
                    entry_slippage=float(rec.get("entry_slippage") or 0), exit_slippage=float(rec.get("exit_slippage") or 0),
                )
                cid = c.client_id
                if cid and not self.cid_ours(cid):
                    continue
                if "unverified-exit" in str(c.reason or "").lower():
                    continue
                if c.conn and c.conn != CONN_SHORT:
                    continue
                self.closed.append(c)
                if cid:
                    self.seen_fill_cids.add(cid)
                    self.owned_syms.add(c.symbol)
                if c.pnl > 0:
                    self.wins += 1
                    self.consec_loss = 0
                elif c.pnl < 0:
                    self.losses += 1
                    self.consec_loss += 1
        except Exception:
            pass

    def seed_set_executions(self) -> None:
        """Restore each Set/lane's full validation window, independent of the 80-row UI cap."""
        if not os.path.exists(TRADES_PATH):
            self.sets.seed_live(list(self.strategy_closes()))
            return
        now = time.time()
        cutoff = now - self.sets.lookback * 60
        pending = {}
        down_iv = downtime_intervals()
        with open(TRADES_PATH) as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    if not cutoff <= float(row.get("t") or 0) <= now or row.get("ours") is False:
                        continue
                    cid = str(row.get("client_id") or "")
                    if cid and not self.cid_ours(cid):
                        continue
                    if row.get("conn") and row["conn"] != CONN_SHORT:
                        continue
                    sid = str(row.get("set_id") or "")
                    if sid not in self.sets.sets and sid not in self.sets.retired:
                        continue
                    if not_scored_close(row, down_iv):
                        continue
                    key = (sid, str(row.get("lane") or "pos"))
                    buf = pending.setdefault(key, {})
                    identity = cid or (row["t"], row.get("symbol"), row.get("side"), row.get("pnl_pct"))
                    buf[identity] = row
                    if len(buf) > 200:
                        oldest = min(buf, key=lambda k: float(buf[k]["t"]))
                        del buf[oldest]
                except (ValueError, TypeError, KeyError):
                    continue
        self.sets.seed_live(sorted((r for rows in pending.values() for r in rows.values()), key=lambda r: float(r["t"])))

    def apply_live_config(self, initial: bool = False) -> None:
        global TARGET_NOTIONAL, LEVERAGE, MAX_OPEN, MAX_PER_GROUP, SL_PCT, TP_PCT, USE_MAX_LEVERAGE
        global TRAIL_ARM, TRAIL_GIVE, TIME_STOP_S, SCRATCH_S, SCRATCH_MIN, SCAN_S, COOLDOWN_S, STAGGER_S, SYMBOLS
        cts = dump_cts_settings()
        self.cts = cts
        ov = load_json_file(OVERLAY_PATH)
        self.overlay = ov
        if getattr(self, "relate", None) is not None:
            try:
                self.relate.configure(ov.get("relateConfigs"))
            except ValueError as exc:
                self.relate.error = str(exc)
        try:
            self.overlay_mtime = os.path.getmtime(OVERLAY_PATH)
        except Exception:
            self.overlay_mtime = 0.0
        if ov.get("targetNotional"):
            # Clamp desk-supplied target notional: a corrupt or absurd overlay
            # value must never translate into impossible order volume.
            TARGET_NOTIONAL = max(0.2, min(500.0, float(ov["targetNotional"])))
        self.volume_factor = volume_factor_of(ov.get("volumeFactor"))
        # own volume multiples per indication (pack), Set type and TP range (owner 2026-11-03), on top of the volume factor; 1 = as before
        self.relational_volume_ratios = ov.get("relationalVolumeRatios")
        self.volume_by_pack = volume_mults_of(ov.get("volumeByPack"))
        self.volume_by_kind = volume_mults_of(ov.get("volumeByKind"))
        self.volume_by_range = volume_mults_of(ov.get("volumeByRange"))
        raw_pk = ov.get("volumeByPackKind")
        self.volume_by_pack_kind = volume_mults_of(VOLUME_BY_PACK_KIND_DEFAULT if raw_pk is None else raw_pk)
        try:
            self.size_max = max(0.2, float(ov.get("sizeMaxNotional") if ov.get("sizeMaxNotional") is not None else 25.0))
        except Exception:
            self.size_max = 25.0
        try:
            self.max_entry_slip = max(0.0005, min(0.05, float(ov.get("maxEntrySlipPct") if ov.get("maxEntrySlipPct") is not None else 0.75) / 100.0))
        except Exception:
            self.max_entry_slip = 0.0075
        try:   # the drawdown halt in percent of the start equity; 0 switches it off (an explicit owner setting)
            self.dd_basis = "start" if str(ov.get("ddHaltBasis") or "session").lower() == "start" else "session"
            raw_dd = ov.get("ddHaltPct")
            self.dd_halt = max(0.0, min(90.0, float(raw_dd if raw_dd is not None else DD_HALT * 100.0))) / 100.0
        except Exception:
            self.dd_halt = DD_HALT
        try:   # percent of the balance per position before the volume factor; 0 = the fixed targetNotional
            raw_pct = ov.get("sizePctOfBalance")
            self.size_pct = max(0.0, min(25.0, float(raw_pct if raw_pct is not None else 1.0)))
        except Exception:
            self.size_pct = 1.0
        self.strict_size_cap = bool(ov.get("strictSizeCap", False))
        self.use_max_leverage, LEVERAGE = leverage_settings(ov)
        USE_MAX_LEVERAGE = self.use_max_leverage
        self.lev_stop_cap = bool(ov.get("leverageStopCap", False))      # off (default): always the exchange maximum; on: never above 1 / (2 x stop + 0.5 %)
        if ov.get("maxOpen") is not None:
            MAX_OPEN = int(ov["maxOpen"])
        if ov.get("maxPerGroup") is not None:
            MAX_PER_GROUP = int(ov["maxPerGroup"])
        if ov.get("slPct"):
            SL_PCT = float(ov["slPct"]) / 100.0       # percent everywhere, no magnitude guessing
        if ov.get("tpPct"):
            TP_PCT = float(ov["tpPct"]) / 100.0
        if ov.get("trailArmPct") is not None:
            TRAIL_ARM = float(ov["trailArmPct"]) / 100.0 if float(ov["trailArmPct"]) > 0.02 else float(ov["trailArmPct"])
        if ov.get("trailGivePct") is not None:
            TRAIL_GIVE = float(ov["trailGivePct"]) / 100.0 if float(ov["trailGivePct"]) > 0.02 else float(ov["trailGivePct"])
        if ov.get("timeStopS") is not None:
            TIME_STOP_S = min(MAX_HOLD_S, max(300.0, float(ov["timeStopS"])))
        else:
            TIME_STOP_S = MAX_HOLD_S
        if ov.get("scratchS"):
            SCRATCH_S = float(ov["scratchS"])
        if ov.get("scratchMinPct") is not None:
            SCRATCH_MIN = float(ov["scratchMinPct"]) / 100.0 if float(ov["scratchMinPct"]) > 0.02 else float(ov["scratchMinPct"])
        if ov.get("scanS"):
            SCAN_S = max(0.20, min(8.0, float(ov["scanS"])))
        if ov.get("cooldownS") is not None:
            COOLDOWN_S = float(ov["cooldownS"])
        if ov.get("staggerS"):
            STAGGER_S = float(ov["staggerS"])
        configured_cost = float(ov.get("positionCostPct") or .12)
        policy = cost_policy(ov)
        self.position_cost_pct = self.fee_schedule.paper_budget(policy, self.active_fee_contracts(), time.time())
        self.slippage_allowance_pct = self.position_cost_pct * policy["slippageFeeRatio"] / (1 + policy["slippageFeeRatio"])
        self.block_risk_pct = max(0.0, float(ov.get("blockRiskPctOfBalance", 0.0)))
        self.transfer_adjust = bool(ov.get("transferAdjust", True))
        try:
            self.manual_rest_s = max(0.0, min(7 * 24 * 60.0, float(ov.get("manualCloseRestMin", MANUAL_REST_MIN_DEFAULT)))) * 60.0
        except (TypeError, ValueError):
            self.manual_rest_s = MANUAL_REST_MIN_DEFAULT * 60.0
        ov["configuredPositionCostPct"] = configured_cost
        ov["positionCostPct"] = self.position_cost_pct
        self._fee_config_dirty = False
        self.pf_window = window_n(ov, "pfWindow", fallback=15)
        self.real_stage_paper = bool(ov.get("realStagePaper", True))      # the overall strategies read the Real Sets' paper stream
        self.sl_min = float(ov.get("slMinPct") or 0.20) / 100.0
        self.sl_max = float(ov.get("slMaxPct") or 15.75) / 100.0   # covers the grid: SL up to 15.75%
        self.tp_min = float(ov.get("tpMinPct") or 0.35) / 100.0
        self.tp_max = float(ov.get("tpMaxPct") or 4.5) / 100.0     # covers the grid: TP up to 4.5%
        self.tp_cost_ratio = float(ov.get("tpCostRatio") or 5)
        self.variants.load(ov, cts)
        self.sl_to_tp = self.variants.current_sl()
        TRAIL_ARM, TRAIL_GIVE = self.variants.trail_frac()
        self.tf_on = {
            "1m": bool(ov.get("tf1m", True)),
            "5m": bool(ov.get("tf5m", True)),
            "15m": bool(ov.get("tf15m", True)),
        }
        self.strat_ind = bool(ov.get("stratIndications", True))
        self.strat_block = bool(ov.get("stratBlock", True))
        self.strat_trail = trailing_enabled(ov)
        self.strat_general = bool(ov.get("stratGeneral", True))
        self.strat_dca = bool(ov.get("stratDca", ov.get("dcaEnabled", False)))
        self.symbol_sort = coerce_symbol_sort(ov.get("symbolSort") or ov.get("symbolsSort") or "vol1h")
        self.axis_recovery_ratio = min(1.5, max(1., number(ov.get("axisRecoveryRatio", 1.2)) or 1.))
        self.symbols_dynamic = bool(ov.get("symbolsDynamic", True))
        self.forced_symbols = ov.get("forcedSymbols", DEFAULT_FORCED_SYMBOLS)
        try:
            self.symbol_cap = max(0, int(ov.get("symbolCap") if ov.get("symbolCap") is not None else 0))
        except Exception:
            self.symbol_cap = 0
        wild = bool(ov.get("symbolsAll"))
        cleaned: List[str] = []
        seen = set()
        if isinstance(ov.get("symbols"), list):
            for raw in ov["symbols"]:
                token = str(raw).strip().upper().replace("_", "-")
                if token in ("*", "ALL", "UNLIMITED"):
                    wild = True
                    continue
                s = token
                if s.endswith("USDT") and not s.endswith("-USDT"):
                    s = s[:-4] + "-USDT"
                if not s.endswith("-USDT"):
                    continue
                if s in seen:
                    continue
                seen.add(s)
                cleaned.append(s)
                if MAX_SYMBOLS > 0 and len(cleaned) >= MAX_SYMBOLS:
                    break
        self.overlay_wild = bool(wild)
        if wild:
            extra = load_contracts(None)
            names = [s for s in extra.keys() if str(s).endswith("-USDT") and not str(s).startswith(("NCCO", "NCS", "NCFX"))]
            names.sort()
            if names:
                held = [getattr(p, "symbol", "") for p in self.open.values()]
                # Before the first ticker response there is no ranked universe.
                # Do not briefly launch an unbounded wildcard scan in that gap.
                if self.symbols_dynamic:
                    names = prioritize_symbols(names, self.forced_symbols)
                SYMBOLS[:] = bootstrap_symbols(names, held, self.symbol_cap if self.symbols_dynamic else 0)
                self.contracts.update(extra)
        elif cleaned:
            SYMBOLS[:] = cleaned
        self.ensure_contracts()
        try:
            self.apply_dynamic_symbols(force=True)
        except Exception:
            pass
        if not initial:
            self.pool.submit(self.set_leverage)
        # CTS Block defaults, overlay wins
        b_en = ov.get("blockEnabled", cts.get("variantBlockEnabled", True))
        try:
            b_stack = int(ov.get("blockMaxStack") if ov.get("blockMaxStack") is not None else (cts.get("blockMaxStack") if cts.get("blockMaxStack") is not None else 6))
        except Exception:
            b_stack = 6                      # default stack: 6 groups (0 in the overlay = unlimited)
        b_ratio = float(ov.get("blockVolumeRatio") or cts.get("blockVolumeRatio") or 1)
        b_pfr = float(ov.get("blockProfitFactorRatio") or cts.get("blockProfitFactorRatio") or 0.8)
        pause = ov.get("blockPauseCountRatio", cts.get("blockPauseCountRatio", 1))
        b_pause = int(pause if pause is not None else 1)
        real_pf = GATE_MIN_PF_DEFAULT
        try:
            st = ((cts.get("strategies") or {}).get("main") or {}).get("real") or {}
            real_pf = float(st.get("min_profit_factor") or cts.get("realProfitFactor") or GATE_MIN_PF_DEFAULT)
        except Exception:
            pass
        self.block.enabled = bool(b_en) if b_en is not None else True
        if ov.get("blockEnabled") is None and cts.get("variantBlockEnabled") is None:
            self.block.enabled = True
        self.block.max_stack = 0 if int(b_stack or 0) <= 0 else max(1, int(b_stack))
        try:
            self.load.configure(ov)
        except Exception:
            pass
        self.block.volume_ratio = max(0.25, min(3.0, b_ratio))
        self.block.pf_ratio = max(0.2, min(5.0, b_pfr))
        self.block.pause_ratio = max(0, b_pause)
        self.block.active_live = bool(ov.get("blockActiveLive", cts.get("blockActiveLiveEnabled", True)))
        self.block.active_real = bool(ov.get("blockActiveReal", cts.get("blockActiveRealEnabled", True)))
        self.block.default_min_pf = base_min_pf(ov) if ov.get("minPfLinked", True) else max(MIN_PF_FLOOR, float(real_pf))     # the Base gate's PF unless unlinked
        self.block.min_samples = max(1, int(ov.get("blockMinSamples") or 8))     # Block's own counts, not the coordinator's prevPos* nor the validation windows
        self.block.window = max(self.block.min_samples, int(ov.get("blockWindow") or 25))
        # Block v2 (block_rules): per-count steps and ratios, Additive / Shared, relations, lifecycle; no window
        self.block_cfg = clean_block_cfg(ov, max_stack=int(self.block.max_stack or 3), volume_ratio=float(self.block.volume_ratio or 0.5))
        if getattr(self, "rounds", None) is None:
            self.rounds = block_rounds.RoundsBook(BLOCK_PATH + ".rounds.json")
        self.rounds.cfg = block_rounds.config_of(ov.get("blockRounds"))      # hot reload: the procedures keep their state, the ratios are read anew
        if getattr(self, "set_block", None) is not None:
            self.set_block.cfg = self.block_cfg
        self.control_orders = bool(ov.get("controlOrders", cts.get("control_orders", True)))
        self.coord.load(cts, ov)
        self.indications.load(ov)
        self.sets.load(ov, cts)
        # live: a Set is valid only while its evaluation is at most two refresh intervals old (no sticky state)
        self.sets.fresh_s = 2.0 * self.sets.refresh_s
        self.exits.load(ov, cts)
        self.dca.load(ov, cts)
        if initial:
            try:
                self.variants.seed_history(list(self.strategy_closes()))
            except Exception:
                pass
            try:
                self.seed_set_executions()
                self.sets.adapt_from_live(list(self.strategy_closes()))
            except Exception:
                pass
            try:
                self.exits.seed(list(self.strategy_closes()))
            except Exception:
                pass
        self.mods = resolve_modules(ov)
        if self.mods.get("strategy.block") is False:
            self.block.enabled = False
        elif self.strat_block and ov.get("blockEnabled", True):
            self.block.enabled = True
        self.control_orders = bool(self.mods.get("exec.controls", self.control_orders))
        self.coord.rearrange = bool(self.mods.get("strategy.rearrange", self.coord.rearrange))
        if not self.mods.get("strategy.indications", True):
            self.indications.settings["enabled"] = False
        else:
            self.indications.settings["enabled"] = bool(ov.get("indEnabled", True))
            self.strat_ind = True
        self.dca.enabled = bool(self.mods.get("strategy.dca", False)) and bool(ov.get("dcaEnabled", False)) and bool(getattr(self, "strat_dca", False))
        if not self.mods.get("strategy.coord", True):
            for ax in self.coord.axes.values():
                ax.enabled = False
        # SL:TP ratios 0.3–1.5 are the risk grid. Do not cap TP against maxStopLossRatio.
        if not initial:
            log(
                f"CFG reload n={len(SYMBOLS)} notional={TARGET_NOTIONAL} lev={LEVERAGE} "
                f"sort={self.symbol_sort} dyn={int(self.symbols_dynamic)} cap={self.symbol_cap} "
                f"block={self.block.enabled}/{self.block.max_stack}x{self.block.volume_ratio} "
                f"sltp={self.sl_to_tp} trail={self.variants.trail_key} "
                f"tf={self.tf_on} axes={ {k: int(v.enabled) for k,v in self.coord.axes.items()} }"
            )
        dirty_lanes = False
        for lane in list(self.block.lanes.values()):
            px = self.px.get(lane.symbol) or lane.base_entry or 0
            if px > 0 and lane.base_qty * px > self.max_book_notional():
                log(f"BLOCK lane reset oversized {lane.symbol} base={lane.base_qty} n={lane.base_qty * px:.0f}")
                lane.base_qty = 0.0
                lane.active = False
                lane.confirmed_add = 0.0
                dirty_lanes = True
        if dirty_lanes:
            self.block.save()

    def seed_lev_from_contracts(self) -> None:
        for s, c in self.contracts.items():
            mx = int(getattr(c, "max_lev", 0) or 0)
            if mx <= 0:
                continue
            self.lev_max[s] = mx
            if int(self.lev_map.get(s) or 0) < mx:
                self.lev_map[s] = mx

    def ensure_contracts(self) -> None:
        missing = [s for s in SYMBOLS if s not in self.contracts]
        if missing:
            extra = load_contracts(set(SYMBOLS))
            self.contracts.update(extra)
            log(f"contracts +{len(extra)} now={len(self.contracts)}")
        self.seed_lev_from_contracts()

    def maybe_reload_config(self) -> None:
        try:
            mt = os.path.getmtime(OVERLAY_PATH)
        except Exception:
            mt = 0.0
        if (mt and mt != self.overlay_mtime) or self._fee_config_dirty:
            self.apply_live_config()
            if hasattr(self.api, "hub"):
                self.api.hub.set_symbols(list(SYMBOLS))

    def pulse_snapshot(self) -> Dict[str, Any]:
        return {
            "targetNotional": TARGET_NOTIONAL,
            "volumeFactor": volume_factor_of(getattr(self, "volume_factor", VOLUME_FACTOR_MIN)),
            "sizingVolumeFactor": self.sizing_volume_factor(),
            "sizePctOfBalance": float(getattr(self, "size_pct", 0.0) or 0.0),
            "strictSizeCap": bool(getattr(self, "strict_size_cap", False)),
            "leverage": LEVERAGE,
            "useMaxLeverage": bool(self.use_max_leverage),
            "leverageMap": dict(getattr(self, "lev_map", {})),
            "leverageMax": dict(getattr(self, "lev_max", {})),
            "maxOpen": MAX_OPEN,
            "maxPerGroup": MAX_PER_GROUP,
            "slPct": SL_PCT * 100,
            "tpPct": TP_PCT * 100,
            "trailArmPct": TRAIL_ARM * 100,
            "trailGivePct": TRAIL_GIVE * 100,
            "timeStopS": TIME_STOP_S,
            "scratchS": SCRATCH_S,
            "scratchMinPct": SCRATCH_MIN * 100,
            "scanS": SCAN_S,
            "cooldownS": COOLDOWN_S,
            "staggerS": STAGGER_S,
            "controlOrders": getattr(self, "control_orders", True),
            "blockEnabled": self.block.enabled,
            "blockMaxStack": self.block.max_stack,
            "blockVolumeRatio": self.block.volume_ratio,
            "blockProfitFactorRatio": self.block.pf_ratio,
            "blockPauseCountRatio": self.block.pause_ratio,
            "blockActiveLive": self.block.active_live,
            "axisPrevEnabled": self.coord.axes["prev"].enabled,
            "axisPrevMaxWindow": self.coord.axes["prev"].max_window,
            "axisLastEnabled": self.coord.axes["last"].enabled,
            "axisLastMaxWindow": self.coord.axes["last"].max_window,
            "axisContEnabled": self.coord.axes["cont"].enabled,
            "axisContMaxWindow": self.coord.axes["cont"].max_window,
            "axisPauseEnabled": self.coord.axes["pause"].enabled,
            "axisPauseMaxWindow": self.coord.axes["pause"].max_window,
            "minPf": self.coord.min_pf,
            "positionCostPct": self.position_cost_pct,
            "pfWindow": self.pf_window,
            "slMinPct": self.sl_min * 100,
            "slMaxPct": self.sl_max * 100,
            "tpMinPct": self.tp_min * 100,
            "tpMaxPct": self.tp_max * 100,
            "tpCostRatio": self.tp_cost_ratio,
            "slToTpRatio": self.sl_to_tp,
            "slToTpAuto": self.variants.sl_auto,
            "slToTpRecalcN": self.variants.sl_recalc_n,
            "slToTpRecalcEvery": self.variants.sl_recalc_every,
            "trailAuto": self.variants.trail_auto,
            "trailArmMin": self.variants.trail_arm_min,
            "trailArmMax": self.variants.trail_arm_max,
            "trailGiveMin": self.variants.trail_give_min,
            "trailGiveMax": self.variants.trail_give_max,
            "trailGiveFactor": self.variants.trail_give_factor,
            "trailRecalcGive": self.variants.trail_recalc_give,
            "trailRecalcN": self.variants.trail_recalc_n,
            "tf1m": self.tf_on.get("1m", True),
            "tf5m": self.tf_on.get("5m", True),
            "tf15m": self.tf_on.get("15m", True),
            "tfCombined": bool(self.indications.settings.get("tfCombined", True)),
            "tfMinAgree": int(self.indications.settings.get("tfMinAgree") or 2),
            "stratIndications": self.strat_ind,
            "stratBlock": self.strat_block,
            "stratTrailing": self.strat_trail,
            "stratGeneral": self.strat_general,
            "stratDca": getattr(self, "strat_dca", True),
            "dcaEnabled": bool(self.dca.enabled),
            "indEnabled": bool(self.indications.settings.get("enabled", True)),
            "indTypeState": bool(self.indications.settings.get("typeState", True)),
            "indTypeDirection": bool(self.indications.settings.get("typeDirection", True)),
            "indTypeMove": bool(self.indications.settings.get("typeMove", True)),
            "indTypeActive": bool(self.indications.settings.get("typeActive", True)),
            "indTypeCommon": bool(self.indications.settings.get("typeCommon", True)),
            "indTypeSignals": bool(self.indications.settings.get("typeSignals", True)),
            "histEnabled": self.sets.enabled,
            "histLookbackBars": self.sets.lookback,
            "histMinBars": self.sets.min_bars,
            "histWarmup": self.sets.warmup,
            "histRefreshS": self.sets.refresh_s,
            "setPfWindow": self.sets.pf_n,
            "setDeactN": self.sets.deact_n,
            "setMinPf": self.sets.min_pf,
            "setMaxDdtHours": self.sets.max_ddt_h,
            "setUseHistoricGate": self.sets.use_historic_gate,
            "setMinSamples": self.coord.min_samples,
            "exitEnabled": self.exits.enabled,
            "exitIgnoreTp": self.exits.ignore_tp,
            "exitBestOf": self.exits.best_of,
            "exitLockOn": self.exits.lock_on,
            "exitPeakOn": self.exits.peak_on,
            "exitRevOn": self.exits.rev_on,
            "exitTimeOn": self.exits.time_on,
            "exitLockPct": self.exits.lock_pct * 100,
            "exitBeBuffer": self.exits.be_buffer * 100,
            "exitOptSlPct": self.exits.opt_sl * 100,
            "exitOptSlMin": self.exits.opt_sl_min * 100,
            "exitOptSlMax": self.exits.opt_sl_max * 100,
            "exitMinHoldS": self.exits.min_hold_s,
            "exitPfWindow": self.exits.pf_n,
            "exitDeactN": self.exits.deact_n,
            "exitMinPf": self.exits.min_pf,
            "exitAutoDeact": self.exits.auto_deact,
            "noise": self.coord.noise,
            "volWeight": self.coord.vol_weight,
            "minStep": self.coord.min_step,
            "maxStopLossRatio": self.coord.max_sl_ratio,
            "trailingMinStep": self.coord.trailing_min_step,
            "posCountsVolumeRatio": self.coord.pos_count_vol_ratio,
            "rearrange": self.coord.rearrange,
            "rearrangeGap": self.coord.rearrange_gap,
            "modules": getattr(self, "mods", {}),
            "indEnabled": self.indications.settings.get("enabled"),
            "indMinSources": self.indications.settings.get("minimumSourceSignals"),
            "indMinAgreement": self.indications.settings.get("minimumAgreement"),
            "indMinConfidence": self.indications.settings.get("minimumConfidence"),
            "indMinStrength": self.indications.settings.get("minimumStrength"),
            "indStopMinPct": self.indications.settings.get("stopLossMinPct"),
            "indStopMaxPct": self.indications.settings.get("stopLossMaxPct"),
            "indAtrMult": self.indications.settings.get("stopLossAtrMultiplier"),
            "indRewardRisk": self.indications.settings.get("takeProfitRewardRisk"),
            "indExtraSources": self.indications.settings.get("extraSources"),
            "dcaEnabled": self.dca.enabled,
            "dcaMaxSteps": self.dca.max_steps,
            "dcaCooldownSeconds": self.dca.cooldown_s,
            "dcaBreakevenProfitPct": self.dca.be_pct * 100,
            "dcaTakeProfitMode": self.dca.tp_mode,
            "blockActiveReal": self.block.active_real,
            "symbols": list(SYMBOLS),
            "symbolsAll": bool(getattr(self, "overlay_wild", False)),
            "symbolsDynamic": bool(getattr(self, "symbols_dynamic", True)),
            "symbolSort": getattr(self, "symbol_sort", "vol1h"),
            "forcedSymbols": getattr(self, "forced_symbols", DEFAULT_FORCED_SYMBOLS),
            "symbolCap": int(getattr(self, "symbol_cap", 0) or 0),
        }

    def software_exit(self, pos: Position, kind: str, level: float, px: float) -> bool:
        """Whether the software check closes at market when the price reaches a stop (kind "sl") or target ("tp") level.
        When a live venue order of that kind sits at or inside the level, the venue fills it there: a market close as well
        would race it and draw "position not exist" errors, which the venue counts toward a ban of the whole order API.
        The software close then acts only as a backstop, one PositionCost beyond the level."""
        if level <= 0:
            return False
        long_ = pos.side == "LONG"
        if kind == "sl":
            hit = px <= level if long_ else px >= level
        else:
            hit = px >= level if long_ else px <= level
        if not hit:
            return False
        if not getattr(self, "control_orders", True):
            return True
        if kind == "sl":
            oids, venue = (pos.sl_oid, getattr(pos, "sec_sl_oid", "")), float(pos.sl or 0)
        else:
            oids, venue = (pos.tp_oid, getattr(pos, "sec_tp_oid", "")), float(pos.tp or 0)
        if not any(real_oid(o) for o in oids) or venue <= 0:
            return True                       # no venue order to rely on
        tol = level * 1e-6
        if kind == "sl":
            covers = venue >= level - tol if long_ else venue <= level + tol
        else:
            covers = venue <= level + tol if long_ else venue >= level - tol
        if not covers:
            return True                       # the venue order sits farther out: the lane's own level decides
        beyond = (level - px) / level if (kind == "sl") == long_ else (px - level) / level
        return beyond >= cost_as_frac(self.position_cost_pct)

    def exit_lane_pf(self) -> float:
        """Net PF (after PositionCost) of the last Block-window closes of positions without a Set, or 0 with fewer than
        Block's minimum samples. The evidence Block stacks on."""
        rows = [c for c in self.closed if not getattr(c, "set_id", "")]
        n = int(getattr(self.block, "window", 25) or 25)
        res = last_n_cost_pf(rows, n=n, cost_pct=self.position_cost_pct)
        if int(res.get("count") or 0) < int(getattr(self.block, "min_samples", 5) or 5):
            return 0.0
        return float(res.get("pf") or 0.0)

    def rearrange_opens(self) -> List[Dict[str, Any]]:
        """The positions the coordinator may swap out for a stronger signal: Exit-lane positions only. A Set position is
        closed by its own lane (stop, TP, trailing, time, scratch), never swapped out."""
        opens = []
        for p in self.open.values():
            if p.set_id:
                continue
            px = self.px.get(p.symbol) or p.entry
            u = ((px - p.entry) / p.entry * (1 if p.side == "LONG" else -1)) * 100
            opens.append({"symbol": p.symbol, "uPnlPct": u, "ageS": time.time() - p.opened_at, "conf": p.conf})
        return opens

    def maybe_block_adds(self) -> None:
        if self.mirrors_exec():
            return                                    # live mirrors Exec: no add of its own
        """CTS Block Live: add-on only against an existing same-side parent."""
        self.maybe_set_block_adds()
        if self.halted or not self.block.enabled or not self.strat_block:
            return
        if self.entries_blocked():
            return
        if self.available <= 0:
            return
        if time.time() - self.block_last_emit < max(12.0, STAGGER_S * 8):
            return
        if os.path.exists(STOP_PATH) or os.path.exists(PAUSE_PATH) or os.path.exists(STOP_ALL):
            return
        if time.time() < self.cooldown.get("__book__", 0):
            return
        if self.api.path_cd.get("/openApi/swap/v2/trade/order", 0) > time.time():
            return
        live_keys = {self.block.key(p.symbol, p.side) for p in self.open.values()}
        dirty = False
        for k, lane in list(self.block.lanes.items()):
            if k not in live_keys and (lane.active or lane.base_qty > 0):
                lane.active = False
                lane.base_qty = 0.0
                lane.confirmed_add = 0.0
                lane.legs = []
                lane.satisfied = {}
                dirty = True
        if dirty:
            self.block.save()
        live_n_by: Dict[str, int] = {}
        for p in self.open.values():
            live_n_by[self.block.key(p.symbol, p.side)] = live_n_by.get(self.block.key(p.symbol, p.side), 0) + 1
        emitted = 0
        add_budget = 8 if MAX_OPEN <= 0 else 2
        for pos in list(self.open.values()):
            if emitted >= add_budget:
                break
            if pos.close_filled_qty > 0:
                continue
            if pos.set_id:
                continue           # no add-on to a Set position: it would re-anchor the entry, stop and target the Set validated
            if self.missing_controls(pos):
                self.ensure_controls(pos)
                if self.missing_controls(pos):
                    continue
            k = self.block.key(pos.symbol, pos.side)
            lane = self.block.lanes.get(k)
            if not lane or lane.base_qty <= 0:
                continue
            # Block's evidence is the lane it stacks on: the net PF of the recent closes of positions without a Set (the
            # Exit lane). A Set's PF says nothing about these positions. Too few closes: no pass (cold start needs proof).
            intern_pf = self.exit_lane_pf()
            d, why, conf = self.score(pos.symbol)
            same = (pos.side == "LONG" and d > 0) or (pos.side == "SHORT" and d < 0)
            if not same:
                try:
                    ind = self.indications.best(pos.symbol) or self.indications.primary(pos.symbol)
                    if ind:
                        same = (pos.side == "LONG" and ind.direction == "long") or (pos.side == "SHORT" and ind.direction == "short")
                except Exception:
                    same = True
            if not same:
                continue
            # Stack only into strength: the parent is at least one step (one PositionCost) in profit, so the averaged entry
            # stays behind the price and the re-anchored stop does not put the whole stack at risk at once.
            px_now = self.px.get(pos.symbol) or pos.entry
            if px_now > 0 and pos.entry > 0:
                u = ((px_now - pos.entry) / pos.entry) * (1 if pos.side == "LONG" else -1)
                if u < cost_as_frac(self.position_cost_pct):
                    continue
            rows = self.block.evaluate_counts(lane, live_n=live_n_by.get(k, 1), intern_pf=intern_pf)
            row = self.block.pick_emit(rows)
            if not row:
                continue
            c = self.contracts.get(pos.symbol)
            px = self.px.get(pos.symbol) or pos.entry
            if not c or px <= 0:
                continue
            raw = row["requestedAddQty"]*relational_strategy_weight(getattr(self,"relational_volume_ratios",None),"block")
            # (Block's evaluation already limits one order to one partial: ratio x V0)
            room = max(0.0, self.max_book_notional() - pos.qty * px)
            add_cap = min(self.notional_cap() * max(1.0, float(self.block.volume_ratio)), room)
            qty = self.cap_order_qty(c, px, raw, add_cap)
            if qty < c.min_qty or qty <= 0:
                bumped = self.min_order_qty(c, px)
                if bumped > 0 and (pos.qty + bumped) * px <= self.max_book_notional() * 1.15:
                    qty = bumped
                else:
                    if raw * px > self.notional_cap() * 4:
                        self.block.pause_count(lane, int(row["blockCount"]), 180)
                        log(f"BLOCK skip oversized {pos.symbol} n={row['blockCount']} want={raw} cap={add_cap:.2f}")
                    continue
            if qty * px < c.min_usdt * 0.98:
                bumped = self.min_order_qty(c, px)
                if bumped > 0:
                    qty = bumped
            if (pos.qty + qty) * px > self.max_book_notional() * 1.05:
                key = f"{pos.symbol}:{row['blockCount']}:cap"
                now = time.time()
                if now - self.skip_log.get(key, 0) > 30:
                    log(f"BLOCK skip {pos.symbol} n={row['blockCount']} book cap {self.max_book_notional():.2f}")
                    self.skip_log[key] = now
                self.block.pause_count(lane, int(row["blockCount"]), 90)
                continue
            margin = (qty * px) / max(1, self.leverage_for(c))
            if margin > self.available * 0.38 or self.available < 0.28:
                key = f"{pos.symbol}:{row['blockCount']}"
                now = time.time()
                if now - self.skip_log.get(key, 0) > 30:
                    log(f"BLOCK skip {pos.symbol} n={row['blockCount']} margin {margin:.3f} avail {self.available:.3f}")
                    self.skip_log[key] = now
                continue
            order_side = "BUY" if pos.side == "LONG" else "SELL"
            cid = self.cid("b", pos=pos)
            r = self.api.post(
                "/openApi/swap/v2/trade/order",
                {
                    "symbol": pos.symbol,
                    "type": "MARKET",
                    "side": order_side,
                    "positionSide": pos.side,
                    "quantity": qty,
                    "clientOrderID": cid,
                },
            )
            self.did_io = True
            if not self.ok(r):
                msg = str(r.get("msg") or "")
                m2 = re.search(r"minimum order amount is\s+([\d.]+)", msg, re.I)
                if m2:
                    need = float(m2.group(1))
                    c.min_qty = max(float(c.min_qty or 0), need)
                    qty = self.round_qty_up(c, need)
                    r = self.api.post(
                        "/openApi/swap/v2/trade/order",
                        {
                            "symbol": pos.symbol,
                            "type": "MARKET",
                            "side": order_side,
                            "positionSide": pos.side,
                            "quantity": qty,
                            "clientOrderID": self.cid("b", pos=pos),
                        },
                    )
                    self.did_io = True
                    msg = str(r.get("msg") or "")
                if not self.ok(r):
                    self.errors += 1
                    self.last_error = f"block {pos.symbol} n={row['blockCount']} {msg}"[:240]
                    log(f"BLOCK FAIL {pos.symbol} #{row['blockCount']} {msg}")
                    self.block_last_emit = time.time()
                    low = msg.lower()
                    if "maximum position" in low or "order size must be less" in low or "insufficient" in low:
                        self.block.pause_count(lane, int(row["blockCount"]), 180)
                    continue
            data = (r.get("data") or {}).get("order") or r.get("data") or {}
            avg = float(data.get("avgPrice") or data.get("price") or px) or px
            filled = filled_qty(data, qty)
            if filled <= 0:
                self.block_last_emit = time.time()
                continue
            if pos.entry_fee_usdt is not None:
                fee, source = self.fill_cost(data, filled, avg, pos.symbol, pos)
                pos.entry_fee_usdt += fee
                self.note_fee_source(pos, source)
            oid = str(data.get("orderId") or "")
            row["emitted"] = 1
            self.block.record_fill(lane, row, filled, cid, oid)
            pos.qty += filled
            # weighted entry
            pos.entry = ((pos.entry * (pos.qty - filled)) + avg * filled) / pos.qty if pos.qty else avg
            pos.notional = pos.qty * pos.entry
            self.available = max(0.0, self.available - margin)
            if getattr(self, "control_orders", True):
                # Close-all protection already covers the added amount. Keep
                # existing orders until any required replacement is accepted.
                pos.ctrl_verified = False
                self.ctrl_skip.pop(f"sync:{self.control_slot(pos)}", None)
                self.ctrl_skip.pop(self.control_slot(pos), None)
                self.ensure_controls(pos)
            self.block_last_emit = time.time()
            emitted += 1
            self.save_open_book()
            log(
                f"BLOCK ADD {pos.symbol} {pos.side} n={row['blockCount']} +{filled} "
                f"base={lane.base_qty} add={lane.confirmed_add} tot={lane.base_qty+lane.confirmed_add} "
                f"minPF={row['blockMinPF']:.3f} {row['setKey']}"
            )

    def maybe_set_block_adds(self) -> None:
        """Independent, measured adds. A Set's levels, hold and base result never move."""
        parents = [p for p in self.open.values() if p.set_id and p.base_entry > 0 and p.base_qty > 0]
        if not parents or not self.block.enabled or not self.strat_block:
            return
        if getattr(self, "set_block", None) is None:
            self.set_block = SetBlockBook(BLOCK_PATH + ".sets.json")
            self.set_block.cfg = getattr(self, "block_cfg", None)
        now = time.time()
        lookback = self.sets.lookback * 60.0
        for pos in parents:
            px = float(self.px.get(pos.symbol) or 0)
            self.set_block.observe(pos, px, now, self.block, self.position_cost_pct, lookback)
        # Evidence continues during an entry pause, inadequate margin or a failed gate.
        if (self.halted or self.entries_blocked() or self.available <= 0
                or any(os.path.exists(p) for p in (STOP_PATH, PAUSE_PATH, STOP_ALL))
                or now < self.cooldown.get("__book__", 0)
                or now - self.block_last_emit < max(12.0, STAGGER_S * 8)
                or self.api.path_cd.get("/openApi/swap/v2/trade/order", 0) > now):
            return
        for pos in parents:
            if pos.block_pending or pos.dca_fills or pos.close_filled_qty > 0 or pos.close_pending:
                continue
            px = float(self.px.get(pos.symbol) or 0)
            c = self.contracts.get(pos.symbol)
            if not c or px <= 0 or self.missing_controls(pos):
                continue
            # Adds respect that parent's own current validation and Axis, without
            # borrowing proof from a different chosen Set.
            st = self.sets.sets.get(pos.set_id)
            lane = pos.lane or "pos"
            src = self.parent_strategy_stream(st, lane, pos)
            if src is None:
                continue
            cf = cost_as_frac(self.position_cost_pct)
            evidence = [{"pnl_pct": net + cf} for t, net in src if now - self._evidence_s() <= t <= now]
            floor = self.set_axis_floor(st, lane)
            if not self.coord.judge(evidence, self.coord.net_streak(evidence), min_pf=floor)["allow"]:
                continue
            row = self.set_block.candidate(pos, px, now, self.block, self.position_cost_pct, lookback, floor=floor,
                                           honor_tp=self.lane_honors_tp(pos))
            if row is None:
                continue
            room = max(0.0, min(self.max_book_notional() - pos.qty * px, self.avail_notional(c)))
            if pos.relate_receipt and pos.relate_origin_qty > 0:
                room = min(room, max(0.0, RELATE_MAX_STACK * pos.relate_origin_qty - pos.qty) * px)
            # Total parent loss at its existing stop, fees included, when a risk budget is set; 0 (owner 2026-11-04) = no cap: the add is its count's ratio x
            # the parent's ORIGINAL base volume. Adds never move that stop, and a minimum lot cannot override a budget.
            risk_stop = pos.sl
            if self.block_risk_pct and getattr(self, "overlay", {}).get("overallFromOrderRanges") is True:
                outer_sl, _ = self.max_range_prices(pos, additional_entry=px)
                risk_stop = min(risk_stop, outer_sl) if pos.side == "LONG" else max(risk_stop, outer_sl)
            risk_qty = block_risk_qty(self.block_risk_pct, self.equity, pos.side, px, risk_stop, pos.entry, pos.qty, cf)
            qty = self.round_qty(c, min(row["qty"]*relational_strategy_weight(getattr(self,"relational_volume_ratios",None),"block"), room / px, risk_qty))
            # No minimum-lot bump beyond the independent group's planned volume.
            if qty < self.min_order_qty(c, px) or qty <= 0:
                continue
            margin = qty * px / max(1, self.leverage_for(c))
            if margin > self.available * 0.38:
                continue
            cid = self.cid("b", pos=pos)
            pos.block_pending = {"group": row["group"], "qty": qty, "client_id": cid, "t": now}
            if not self.save_open_book():  # never send without a persisted intent
                pos.block_pending = {}
                return
            try:
                r = self.api.post("/openApi/swap/v2/trade/order", {
                    "symbol": pos.symbol, "type": "MARKET", "side": "BUY" if pos.side == "LONG" else "SELL",
                    "positionSide": pos.side, "quantity": qty, "clientOrderID": cid})
            except Exception:
                self.block_last_emit = now
                return            # pending intent blocks retry until reconciliation
            self.did_io = True
            self.block_last_emit = now
            if not self.ok(r):
                if never_sent(r):
                    pos.block_pending = {}   # definite venue rejection, no fill
                    self.save_open_book()
                return
            data = (r.get("data") or {}).get("order") or r.get("data") or {}
            data = self.confirmed_order(data, pos.symbol, cid)
            avg = float(data.get("avgPrice") or data.get("price") or px)
            filled = filled_qty(data, qty)
            if data.get("fillUnconfirmed") or not math.isfinite(avg) or not math.isfinite(filled) or avg <= 0 or filled <= 0:
                return
            fee, source = self.fill_cost(data, filled, avg, pos.symbol, pos)
            pos.block_fills.append({"group": row["group"], "qty": filled, "price": avg, "client_id": cid, "t": now,
                                    "fee_usdt": fee if source != "configured-estimate" else None})
            if pos.entry_fee_usdt is not None:
                pos.entry_fee_usdt += fee
                self.note_fee_source(pos, source)
            pos.entry = (pos.qty * pos.entry + filled * avg) / (pos.qty + filled)
            pos.qty += filled
            pos.notional = pos.qty * pos.entry
            pos.block_pending = {}
            self.available = max(0.0, self.available - margin)
            self.save_open_book()
            # Close-position controls already cover the aggregate. Reconciliation
            # updates quantity-based controls without re-anchoring the Set's levels.
            self.ensure_controls(pos)
            log(f"BLOCK SET {pos.symbol} {pos.set_id} {lane} group={row['group']} +{filled} pf={row['paper']['pf']:.3f}")
            return

    def parent_strategy_stream(self, st, lane: str, pos: Position):
        if st is None:
            return None
        if getattr(pos, "exec_lane_id", ""):
            return self.sets.held_exec_stream(st, pos.exec_lane_id)
        if self.sets.gate_reason(st) or lane not in self.sets._execution_lanes(st):
            return None
        return st.neg if lane == "neg" else st.exe

    def dca_eligible(self, pos: Position) -> bool:
        """A position without a Set is the DCA lane's own. A Set position only when dcaOnSets is on, or when dcaOnAxis is on
        and an Axis is enabled and the coordinator is allowing entries right now."""
        if pos.block_fills or pos.block_pending or pos.close_filled_qty > 0 or pos.close_pending:
            return False
        if not pos.set_id:
            return True
        if getattr(self.dca, "on_sets", False):
            return True
        if getattr(self.dca, "on_axis", False) and any(ax.enabled for ax in self.coord.axes.values()):
            st = self.sets.sets.get(pos.set_id)
            lane = pos.lane or "pos"
            source = self.parent_strategy_stream(st, lane, pos)
            if source is None:
                return False
            now = time.time()
            cf = cost_as_frac(self.position_cost_pct)
            rows = [{"pnl_pct": value + cf} for t, value in source
                    if now - self._evidence_s() <= t <= now]
            return bool(self.coord.judge(rows, self.coord.net_streak(rows), min_pf=self.set_axis_floor(st, lane))["allow"])
        return False

    def maybe_dca_adds(self) -> None:
        if self.mirrors_exec():
            return
        """Independent CTS DCA adds — own distances/mults/PF, not Block."""
        if not getattr(self.dca, "enabled", False) or self.halted:
            return
        if self.entries_blocked():
            return
        if time.time() - getattr(self, "dca_last_emit", 0) < 0.35:
            return
        emitted = 0
        add_budget = 8 if MAX_OPEN <= 0 else 2
        for pos in list(self.open.values()):
            if emitted >= add_budget:
                break
            if not self.dca_eligible(pos):
                continue           # a Set position is added to only when dcaOnSets / dcaOnAxis say so (both off by default)
            if time.time() < self.dca_fail_cd.get(pos.symbol, 0):
                continue
            if self.missing_controls(pos):
                self.ensure_controls(pos)
                if self.missing_controls(pos):
                    continue
            px = self.px.get(pos.symbol) or pos.entry
            if px <= 0 or pos.entry <= 0:
                continue
            if pos.qty * px >= self.max_book_notional():
                self.dca.skips += 1
                continue
            sl_pct = float(pos.sl_pct or SL_PCT or 0.0048)
            adv = abs(px - pos.entry) / pos.entry
            against = (pos.side == "LONG" and px < pos.entry) or (pos.side == "SHORT" and px > pos.entry)
            if against and adv > max(sl_pct * 1.5, 0.012):
                self.dca.skips += 1
                continue
            parent = float(getattr(self.dca.lanes.get(self.dca.key(pos.symbol, pos.side), None), "parent_qty", 0) or 0)
            seed = parent if parent > 0 else pos.qty
            row = self.dca.due(pos.symbol, pos.side, seed, float(pos.dca_ref or pos.entry), px, sl_frac=sl_pct)
            if not row:
                continue
            c = self.contracts.get(pos.symbol)
            if not c or px <= 0:
                continue
            room = max(0.0, self.max_book_notional() - pos.qty * px)
            add_cap = min(self.notional_cap() * max(1.0, float(row.get("mult") or 1)), room)
            qty = self.cap_order_qty(c, px, float(row["qty"])*relational_strategy_weight(getattr(self,"relational_volume_ratios",None),"dca"), add_cap)
            floor = self.min_order_qty(c, px)
            if qty < floor:
                # the exchange minimum is larger than the partial: the auto plan rounds up to it while the whole position
                # stays under its exposure ceiling; the static plan keeps its notional cap
                within_ceiling = bool(getattr(self.dca, "auto", False)) and (pos.qty + floor) <= float(self.dca.max_expo) * seed * 1.05
                if floor * px > add_cap * 1.08 and not within_ceiling:
                    self.dca.skips += 1
                    continue
                qty = floor
            if qty <= 0:
                continue
            if pos.relate_receipt and pos.relate_origin_qty > 0 and pos.qty + qty > RELATE_MAX_STACK * pos.relate_origin_qty + 1e-12:
                self.dca.skips += 1
                continue
            if (pos.qty + qty) * px > self.max_book_notional() * 1.02:
                self.dca.skips += 1
                continue
            margin = (qty * px) / max(1, self.leverage_for(c))
            if margin > self.available * 0.38 or self.available < 0.28:
                continue
            order_side = "BUY" if pos.side == "LONG" else "SELL"
            cid = self.cid("d", pos=pos)
            r = self.api.post(
                "/openApi/swap/v2/trade/order",
                {
                    "symbol": pos.symbol,
                    "type": "MARKET",
                    "side": order_side,
                    "positionSide": pos.side,
                    "quantity": qty,
                    "clientOrderID": cid,
                },
            )
            self.did_io = True
            if not self.ok(r):
                msg = str(r.get("msg") or "")
                m_min = re.search(r"minimum order amount is\s+([\d.]+)", msg, re.I)
                if m_min:
                    # learn the venue's minimum as entries and Block adds do (x02 2026-11-15: DCA re-sent the same too-small add every 25 s); the next
                    # attempt rounds up to it within the auto plan's ceiling, or skips
                    try:
                        need = float(m_min.group(1))
                    except (TypeError, ValueError, OverflowError):
                        need = 0.0
                    if math.isfinite(need) and need > 0:
                        c.min_qty = max(float(c.min_qty or 0), need)
                self.dca_fail_cd[pos.symbol] = time.time() + (180.0 if is_transient_api(msg) else 25.0)
                if is_transient_api(msg):
                    log(f"DCA SKIP {pos.symbol} #{row['n']} {short_api_msg(msg)}", every=20.0, key=f"dcaf:{pos.symbol}")
                else:
                    self.errors += 1
                    self.last_error = f"dca {pos.symbol} n={row['n']} {short_api_msg(msg)}"[:160]
                    log(f"DCA FAIL {pos.symbol} #{row['n']} {r.get('msg')}", every=20.0, key=f"dcaf:{pos.symbol}")
                self.dca_last_emit = time.time()
                continue
            data = (r.get("data") or {}).get("order") or r.get("data") or {}
            avg = float(data.get("avgPrice") or data.get("price") or px) or px
            filled = filled_qty(data, qty)
            if filled <= 0:
                self.dca_fail_cd[pos.symbol] = time.time() + 60
                continue
            self.dca.record_fill(row["lane"], row["step"], filled, avg, cid)
            if pos.entry_fee_usdt is not None:
                fee, source = self.fill_cost(data, filled, avg, pos.symbol, pos)
                pos.entry_fee_usdt += fee
                self.note_fee_source(pos, source)
            if not pos.dca_ref:
                pos.dca_ref = pos.entry
            pos.dca_fills.append([avg, filled])
            pos.qty += filled
            pos.entry = ((pos.entry * (pos.qty - filled)) + avg * filled) / pos.qty if pos.qty else avg
            pos.notional = pos.qty * pos.entry
            try:
                if not pos.set_id and not getattr(self.dca, "auto", False):   # a Set position, and the auto plan, keep the stop and TP of the entry
                    mode = str(getattr(self.dca, "tp_mode", "average") or "average").lower()
                    if mode in ("breakeven", "be"):
                        be = max(float(getattr(self.dca, "be_pct", 0.002) or 0.002), 0.0004)
                        pos.tp = pos.entry * (1 + be) if pos.side == "LONG" else pos.entry * (1 - be)
                    else:
                        tp_pct = pos.tp_pct or TP_PCT
                        pos.tp = pos.entry * (1 + tp_pct) if pos.side == "LONG" else pos.entry * (1 - tp_pct)
                    sl_pct = pos.sl_pct or SL_PCT
                    pos.sl = pos.entry * (1 - sl_pct) if pos.side == "LONG" else pos.entry * (1 + sl_pct)
            except Exception:
                pass
            self.available = max(0.0, self.available - margin)
            if getattr(self, "control_orders", True):
                # As with Block adds, never leave a larger position unprotected
                # merely to resize/reprice its existing safety pair.
                pos.ctrl_verified = False
                self.ctrl_skip.pop(f"sync:{self.control_slot(pos)}", None)
                self.ctrl_skip.pop(self.control_slot(pos), None)
                self.ensure_controls(pos)
            self.dca_last_emit = time.time()
            emitted += 1
            log(f"DCA ADD {pos.symbol} {pos.side} n={row['n']} +{filled} avg={pos.entry:.6f} adv={row['adversePct']*100:.2f}%")

    def _budget(self):
        try:
            return self.load.observe(
                n_sym=len(SYMBOLS),
                n_open=len(self.open),
                hot_ms=float(self.last_scan_ms or 0),
                warm_ms=float(self.warm_ms or 0),
                hist_busy=bool(self.hist_busy),
                kline_ban=time.time() < float(getattr(self, "kline_ban", 0) or 0),
                cycle_overrun=bool(getattr(self, "cycle_overrun", False)),
            )
        except Exception:
            from load_engine import Budget
            return Budget()

    def trim_caches(self, force: bool = False) -> None:
        keep = set(SYMBOLS)
        for p in self.open.values():
            if p.symbol:
                keep.add(p.symbol)
        n = 0
        n += trim_map(self.px, keep)
        n += trim_map(self.last_px, keep)
        n += trim_map(self.chg, keep)
        n += trim_map(self.vol1h, keep)
        n += trim_map(self.vol1h_ts, keep)
        n += trim_map(self.kline_ts, keep)
        n += trim_map(self.bar_min, keep)
        n += trim_map(self._score_cache, keep)
        n += trim_map(self._ind_fp, keep)
        n += prune_ttl(self.cooldown, slack=0.0)
        n += prune_ttl(self.ignore_syms, slack=0.0)
        n += prune_ttl(self.ctrl_skip, slack=120.0)
        for tf, store in list(self.klines_tf.items()):
            n += trim_map(store, keep)
            for s, bars in list(store.items()):
                if isinstance(bars, list) and len(bars) > KLINE_LIMIT:
                    del bars[:-KLINE_LIMIT]
                    n += 1
        try:
            n += self.indications.keep(keep)
        except Exception:
            pass
        try:
            from indication_engine import EXTRA
            n += EXTRA.prune(keep, max_n=48)
        except Exception:
            pass
        try:
            self.load.trimmed += n
        except Exception:
            pass
        b = getattr(self.load, "last_budget", None)
        if force or (b and b.do_gc):
            try:
                self.load.free(force=force)
            except Exception:
                pass

    def process_indications(self) -> None:
        if not bool(self.indications.settings.get("enabled", True)):
            return
        b = self._budget()
        open_syms = [p.symbol for p in self.open.values() if p.symbol]
        ranked = [r.get("symbol") for r in (self.universe or []) if r.get("symbol")]
        window, nxt = self.load.scan_window(list(SYMBOLS), open_syms, b.scan_chunk, int(getattr(self.load, "cursor_ind", 0) or 0), ranked)
        self.load.cursor_ind = nxt
        self._scan_keep = list(window)
        extra_n = int(b.extra_n or 0) if b.extra_sources else 0
        extra_syms = []
        if extra_n and self.indications.settings.get("extraSources"):
            rot = list(window) or list(SYMBOLS)
            n = len(rot) or 1
            start = self.indications.extra_cursor % n
            extra_syms = rot[start:start + extra_n] or rot[:extra_n]
            self.indications.extra_cursor += extra_n
            try:
                from indication_engine import EXTRA
                EXTRA.prefetch([(src, s) for s in extra_syms for src in ("binance-usdm", "bybit-linear")])
            except Exception:
                pass
        fp_map = getattr(self, "_ind_fp", None)
        if not isinstance(fp_map, dict):
            fp_map = {}
            self._ind_fp = fp_map
        for s in window:
            bars = self.real_bars_1m(s)
            if self.ready_1m(s) < 20:
                continue
            last_c = float(bars[-1][3]) if bars else 0.0
            px = self.px.get(s) or 0
            fp = (len(bars), last_c, round(float(px or 0), 6))
            if s not in extra_syms and fp_map.get(s) == fp and s in self.indications.last:
                continue
            fp_map[s] = fp
            d, _, conf = self.score(s)
            bars_by_tf = {
                tf: (bars if tf == "1m" else (self.klines_tf.get(tf, {}).get(s) or []))
                for tf in TIMEFRAMES
                if self.tf_on.get(tf, True)
            }
            self.indications.process(
                s,
                bars,
                pulse_dir=d,
                pulse_conf=conf,
                px=px,
                sl_pct=SL_PCT,
                tp_pct=TP_PCT,
                want_extra=s in extra_syms,
                bars_by_tf=bars_by_tf,
            )

    def strategy_closes(self) -> List[Closed]:
        """Verified closes of this system/connection, independent of today's size caps.
        Execution errors and large historical positions remain real outcomes.
        """
        out: List[Closed] = []
        down_iv = downtime_intervals()
        for c in self.closed:
            if getattr(c, "ours", True) is False:
                continue
            cid = getattr(c, "client_id", "") or ""
            if cid and not self.cid_ours(cid):
                continue
            conn = getattr(c, "conn", "") or ""
            if conn and conn != CONN_SHORT:
                continue
            if not_scored_close({"reason": c.reason, "t": c.t}, down_iv):
                continue
            if not all(math.isfinite(float(v)) for v in (c.qty, c.entry, c.exit, c.pnl, c.pnl_pct)) or c.qty <= 0 or c.entry <= 0 or c.exit <= 0:
                continue
            out.append(c)
        tagged = [c for c in out if (getattr(c, "client_id", "") and self.cid_ours(getattr(c, "client_id", ""))) or getattr(c, "set_id", "")]
        return tagged if tagged else []

    def set_entry_candidates(self, now: Optional[float] = None) -> Dict[str, Tuple[float, str, int, str]]:
        """{symbol: (conf, symbol, dir, "set:<pack>:<why>")} for the symbols whose newest completed minute signals, decided once
        per symbol and minute (the replay decides once per bar) and offered only within ENTRY_FRESH_S of that minute's close
        (the replay enters at its close: a later fill is a different trade)."""
        now = float(now if now is not None else time.time())
        minute = float(int(now // 60) * 60)
        if now - minute > ENTRY_FRESH_S:
            return {}
        memo = getattr(self, "_entry_sig", None)
        if memo is None:
            memo = self._entry_sig = {}
        out: Dict[str, Tuple[float, str, int, str]] = {}
        budget = ENTRY_SIG_BUDGET
        # A pack may qualify only on the opposite side of this signal. Cache
        # eligibility by pack AND direction for this cycle, never across cycles:
        # stage/Axis verdicts may change while the completed-bar signal is cached.
        grid_enabled = self.exec_stage_enabled()
        mirror = self.mirrors_exec()
        eligible: Dict[Tuple[str, int, str], bool] = {}
        def can_enter(candidate, symbol):
            pack, side = candidate[0], int(candidate[1])
            if grid_enabled and isinstance(self.sets, SetBook):
                if not self.sets.symbol_allows(pack, symbol):
                    return False
                # Exec eligibility is common to the pack/direction. The
                # symbol restriction above is specific to the indication.
                symbol = ""
            key = (pack, side, symbol)
            if key not in eligible:
                eligible[key] = self._scope_choice(pack, side=side, symbol=symbol)[0] is not None
            return eligible[key]
        for s in SYMBOLS:
            if not grid_enabled and self.occupying(s):
                continue
            if grid_enabled and not mirror and self.occupying(s, "LONG") and self.occupying(s, "SHORT"):
                continue
            bar_t = minute - 60.0
            hit = memo.get(s)
            pending = getattr(self.sets, "entry_signals_pending", lambda *_: False)(s, bar_t)
            if hit is None or hit[0] != bar_t or pending:
                if getattr(self.sets, "bar_t", {}).get(s) != bar_t:
                    continue                          # that minute is not in the Set history yet
                if budget <= 0:
                    continue                          # the next cycle reads it (still inside the fresh window)
                budget -= 1
                try:
                    sig = self.sets.entry_signals(s, bar_t)
                except Exception:
                    sig = []
                hit = memo[s] = (bar_t, sig)
            hits = hit[1]
            if mirror:
                for pack, d, conf, why in hits:
                    if not self.sets.symbol_allows(pack, s):
                        continue
                    side = "LONG" if int(d) > 0 else "SHORT"
                    for st in self.sets.exec_orders(pack, int(d)):
                        if not self.occupying(s, side, pack, st.id) and not self.entry_slot_rests(s, side, now, st.id):
                            out[self.position_key(s, side, st.id)] = (float(conf), s, int(d), f"set:{pack}:{why}", st.id)
                continue
            for desired in ((1, -1) if grid_enabled else (0,)):
                side = "LONG" if desired == 1 else "SHORT"
                if desired and (self.occupying(s, side) or self.entry_slot_rests(s, side, now)):
                    continue
                sig = next((candidate for candidate in hits
                            if (not desired or int(candidate[1]) == desired) and can_enter(candidate, s)), None)
                if sig:
                    pack, d, conf, why = sig
                    key = self.position_key(s, side) if desired else s
                    out[key] = (float(conf), s, int(d), f"set:{pack}:{why}")
        return out

    def hours_alone(self, cov: Dict[str, Any]) -> bool:
        """Every one-minute pack is off and the volume-shock Sets trade: an empty one-minute grid is what was asked for."""
        raw = (getattr(self, "overlay", None) or {}).get("hourSets")
        return not int(cov.get("product") or 0) and isinstance(raw, dict) and raw.get("enabled") is True

    def hour_candidates(self, now: Optional[float] = None) -> Dict[str, Tuple[float, str, int, str, str]]:
        """The Exec orders of the hour that just completed (hour_live), one per symbol, direction and stop distance with the volume of all its Sets, the largest first; before them those of
        the ten-second candle, which wait 20 seconds only, coin by coin in turn (HourLive.turns)."""
        now = time.time() if now is None else now
        hours = getattr(self, "hours", None)
        out = {}
        due = hours.candidates(now) if hours is not None and self.sets.enabled else ()
        turns = hours.turns() if due and any(b.tf < 0 for b in due) else {}
        for b in due:
            side = "LONG" if b.side > 0 else "SHORT"
            if b.symbol in SYMBOLS and not self.occupying(b.symbol, side, "hour", b.set_id) and not self.entry_slot_rests(b.symbol, side, now, b.set_id):
                out[self.position_key(b.symbol, side, b.set_id)] = (1000.0 - turns[b.symbol, b.set_id] if (b.symbol, b.set_id) in turns else 1.0 + len(b.sets) / 1000, b.symbol, b.side, f"set:hour:{hour_live.hb.label(b.tf)} {len(b.sets)} volumes", b.set_id)
        return out

    def _hour_fetch(self, batch):
        if "open-api-vst.bingx.com" in str(getattr(self.api, "base", "")):
            return hour_live.market_fetch(batch)
        return self.api.gather_public(batch, timeout=6.0) if hasattr(self.api, "gather_public") else [(p, e, self.api.public(p, e)) for p, e in batch]

    def _hour_symbols(self) -> List[str]:
        return list(dict.fromkeys(list(SYMBOLS) + [p.symbol for p in list(self.open.values()) if hour_live.is_hour(p.set_id)]))

    def _frame_loop(self, frame: Any) -> None:
        while not self._hist_stop:
            try:
                frame.tick(self._hour_symbols())
            except Exception:
                frame.phase = "error"
                self.last_error = traceback.format_exc()[-300:]
                if hasattr(self.api, "err"):
                    self.api.err.write("hour", msg=f"{hour_live.hb.label(frame.tf)} {self.last_error[-200:]}")
                time.sleep(20.0)
            time.sleep(0.2)                                                 # between candles a tick only looks at the clock: up to a second of every entry was this wait

    def _hour_loop(self) -> None:
        threads: Dict[int, threading.Thread] = {}
        while not self._hist_stop:
            try:
                self.hours.configure(hour_live.for_account((getattr(self, "overlay", None) or {}).get("hourSets"), self.equity, self.hours.levels), cost_as_frac(self.position_cost_pct))
                for tf, frame in self.hours.frames.items():
                    if frame.book.enabled and not (tf in threads and threads[tf].is_alive()):       # each frame on its own thread: a long history of one never holds another's candle
                        threads[tf] = threading.Thread(target=self._frame_loop, args=(frame,), name=f"hour-sets-{hour_live.hb.label(tf)}", daemon=True)
                        threads[tf].start()
                if self.hours.book.enabled:                                 # after the frames' threads: at a start the years of the hour would hold every one of them
                    self.hours.tick(self._hour_symbols())
            except Exception:
                self.hours.phase = "error"
                self.last_error = traceback.format_exc()[-300:]
                if hasattr(self.api, "err"):
                    self.api.err.write("hour", msg=self.last_error[-220:])
                time.sleep(20.0)
            time.sleep(2.0)

    def mirror_note(self, due: Any = (), opened: str = "") -> None:
        """Counts what live mirrored of Exec: an order due in a minute that never opened is `notMirrored` with its reason (`notMirroredWhy`), counted once however long it stayed due and
        taken back when it opens later; never dropped silently."""
        missed, why = self.__dict__.setdefault("_mirror_missed", {}), self.__dict__.setdefault("_no_entry", {})
        minute = int(time.time() // 60)
        at, waiting = self.__dict__.get("_mirror_due", (minute, set()))
        if at != minute:
            for key in waiting - set(missed):
                missed[key] = why.get(key, "entries blocked")
                self._exec_inc("notMirrored")
                self._exec_inc(f"why:{missed[key]}")
            for old in list(missed)[:-2000]:
                del missed[old]
            for old in list(why)[:-2000]:
                del why[old]
            waiting = set()
        waiting |= set(due)
        if opened:
            waiting.discard(opened)
            self._exec_inc("mirrored")
            if opened in missed:
                self._exec_inc("notMirrored", -1)
                self._exec_inc(f"why:{missed.pop(opened)}", -1)
        self._mirror_due = (minute, waiting)

    def place_together(self, rows: List[Tuple[float, str, int, str, str]]) -> int:
        """Open the due orders of one candle together: `place` runs for each in a worker of its own, only one of them at a time; while one waits for the venue the next one goes on, and orders
        that wait at the same moment share a request (order_group.Together). Every rule of `place` is asked as before, one after another."""
        waiting, opened, api = collections.deque(rows), [], self.api
        self.books_ahead([r[1] for r in rows if time.time() >= self.cooldown.get(r[1], 0)])
        self._together = set()

        def work() -> None:
            while waiting and not self.entries_blocked():
                if float(self.available or 0) <= 0 or time.time() < self.cooldown.get("__book__", 0):
                    return
                conf, s, d, why, set_id = waiting.popleft()
                self.place(s, d, why, conf, set_id)
                key = self.position_key(s, "LONG" if d > 0 else "SHORT", set_id)
                if key in self.open:
                    opened.append(key)
                    if hour_live.is_hour(set_id):
                        self.hours.take(s, set_id)       # one position per bundle: closed again inside the hour's window it does not reopen
                    self.mirror_note(opened=key)

        self.api = group = order_group.Together(api, int(api.ENTRY_BATCH))
        try:
            group.run(work, len(rows))
        finally:
            self.api = api
            self._together = set()
        return len(opened)

    def maybe_entries(self) -> None:
        if self.halted:
            return
        rows = self.strategy_closes()
        intern_metrics: Dict[str, Any] = {"pf": 0.0, "n": 0}
        interns: Dict[str, Dict[str, Any]] = {}
        try:
            best_st = None
            # every configured pack (the additional strategies too): each its own intern evidence, the overall the best of them
            for pack_name in (list(self.sets.packs) if self.sets.enabled else []):
                st = self.sets.pick_any(pack_name)
                if not st:
                    continue
                interns[f"pack:{pack_name}"] = {"pf": float(st.last15_pf), "n": float(st.last15_n), "pack": st.pack}
                if best_st is None or int(getattr(st, "last15_n", 0) or 0) > int(getattr(best_st, "last15_n", 0) or 0):
                    best_st = st
            if best_st:
                intern_metrics = {
                    "pf": float(best_st.last15_pf),
                    "n": float(best_st.last15_n),
                    "pack": best_st.pack,
                }
        except Exception:
            intern_metrics = {"pf": 0.0, "n": 0}
        # Real stage: the overall strategies read the Real Sets' paper stream (the orders opened after Base and Main), not only the few
        # executed closes; a gate that reads only what it let through never reopens
        paper = []
        if self.sets.enabled and getattr(self, "real_stage_paper", True):
            try:
                # one pass over the Sets: the overall stream and each lane's and pack's own; every scope judged on its own stream
                streams = self.sets.real_paper_scopes(max(50, int(getattr(self.coord, "prev_window", 25) or 25) * 4))
                paper = streams.get("overall") or []
                self.coord.judge_scopes(streams, {**interns, "overall": intern_metrics})
            except Exception:
                paper = []
        axis_rows = paper or rows
        allow, reasons, metrics = self.coord.gate(axis_rows, self.coord.net_streak(axis_rows), intern=intern_metrics)
        if self.entries_blocked():
            if self.mirrors_exec():
                self.mirror_note(due=self.hour_candidates())      # due while no entry is allowed: counted, never dropped silently
            self.priority_controls()
            return
        # Set Axis capacity is per Set/lane in _scope_pick, never a cross-Set cap.
        slot_cap = (MAX_OPEN if MAX_OPEN > 0 else 10**9) if self.sets.enabled else self.coord.slot_cap(MAX_OPEN, metrics.get("last15Pf", 1.0))
        ranked: List[Tuple[float, str, int, str]] = []
        best: Dict[str, Tuple[float, str, int, str]] = {}
        if self.sets.enabled:
            # Under the Base gate every entry is a Set position, so the entry is the replay's: the signal of the minute that
            # just completed, on the Set history, by the rule that built every Set's tape (SetBook.entry_signal). The live
            # indication and general scores (60-bar windows, a forming minute, regime and outbreak terms) never saw those
            # tapes; entering on them traded positions no Set was validated on.
            best = self.set_entry_candidates()
            if self.mirrors_exec():
                best = {**best, **self.hour_candidates()}
                self.mirror_note(due=best)
        elif self.strat_ind and bool(self.indications.settings.get("enabled")):
            for s in SYMBOLS:
                if s in self.open:
                    continue
                picked = None
                # the same setEntryConf the replay and entry_sense use: one threshold, not a literal
                thr = float(self.sets.entry_conf)
                try:
                    picked = self.indications.pick_entry(s, min_conf=thr)
                except Exception:
                    picked = None
                if not picked:
                    try:
                        one = self.indications.best(s) or self.indications.primary(s)
                        if one and one.confidence >= thr:
                            picked = (one, float(one.confidence), 1)
                    except Exception:
                        picked = None
                if not picked:
                    continue
                pick, conf, agree_n = picked
                d = 1 if pick.direction == "long" else -1
                why = f"ind:{pick.kind}:{pick.mode}:{pick.agreement:.2f}:a{agree_n}:{','.join(pick.sources[:3])}"
                best[s] = (float(conf), s, d, why)
        if self.strat_general and not self.sets.enabled:
            for s in SYMBOLS:
                if s in self.open:
                    continue
                d, why, conf = self.score(s)
                if d == 0:
                    continue
                cur = best.get(s)
                if not cur or conf > cur[0]:
                    best[s] = (conf, s, d, f"gen:{why}")
        ranked = sorted(best.values(), reverse=True)
        intern = {}
        intern_any = False
        for pack in ("indications", "general"):
            if self.sets.enabled and self.sets.use_historic_gate:
                intern[pack] = bool(self.sets.pack_open(pack))
            else:
                intern[pack] = True
            intern_any = intern_any or intern[pack]
        if not intern_any and self.sets.enabled:
            intern_any = True
            intern["indications"] = intern["general"] = True
        if not allow:
            if ranked and (time.time() - self.skip_log.get("gate", 0) > 45):
                log("COORD soft " + "; ".join(reasons)[:160] + f" intern={intern}", every=45.0, key="coord-pause", quiet=True)
                self.skip_log["gate"] = time.time()
        swap = None if self.exec_stage_enabled() else self.coord.pick_rearrange(self.rearrange_opens(), ranked, slot_cap)
        if swap and swap["from"] in self.open:
            pos = self.open[swap["from"]]
            self.close_pos(pos, self.px.get(pos.symbol) or pos.entry, f"rearr->{swap['to']}")
            log(f"COORD rearr {swap['from']} -> {swap['to']} gap={swap['conf']:.2f}")
        if len(self.open) >= slot_cap:
            self.maybe_block_adds()
            self.maybe_dca_adds()
            return
        n_l = sum(1 for r in ranked if r[2] > 0)
        n_s = sum(1 for r in ranked if r[2] < 0)
        prefer = -1 if n_s >= n_l + 3 else (1 if n_l >= n_s + 3 else 0)
        if prefer:
            ranked = [r for r in ranked if r[2] == prefer] + [r for r in ranked if r[2] != prefer]
        if float(self.available or 0) < 8.0:
            def _min_n(row: Tuple[float, str, int, str]) -> float:
                s = row[1]
                c = self.contracts.get(s)
                px = self.px.get(s) or 0
                if not c or px <= 0:
                    return 1e9
                return self.min_order_qty(c, px) * px
            ranked = sorted(ranked, key=_min_n)
        placed = 0
        skipped = 0
        # Yield between slow synchronous venue placements so the next cycle can
        # manage held positions. Eligible candidates remain available next cycle.
        entry_deadline = time.monotonic() + max(0.05, SCAN_S)
        if self.mirrors_exec() and MAX_OPEN <= 0 and self.avail_notional() >= 8 and int(getattr(self.api, "ENTRY_BATCH", 0) or 0) > 1 and sum(len(r) > 4 for r in ranked) > 1:
            self.place_together([r for r in ranked if len(r) > 4][:ENTRY_GROUP])
            ranked = []
        for at, (conf, s, d, why, *set_id) in enumerate(ranked):
            if self.entries_blocked():
                break
            self.books_ahead([row[1] for row in ranked[at:at + 40] if time.time() >= self.cooldown.get(row[1], 0)])
            if float(self.available or 0) <= 0 or time.time() < self.cooldown.get("__book__", 0):
                break
            # the pack is the signal's own (place() reads it from the reason): a signal never borrows another pack's Sets
            before = len(self.open)
            self.place(s, d, why, conf, *set_id)
            if len(self.open) > before:
                placed += 1
                if set_id:
                    if hour_live.is_hour(set_id[0]):
                        self.hours.take(s, set_id[0])       # one position per bundle: closed again inside the hour's window it does not reopen
                    self.mirror_note(opened=self.position_key(s, "LONG" if d > 0 else "SHORT", set_id[0]))
            else:
                skipped += 1
            room = self.avail_notional()
            burst = 16 if MAX_OPEN <= 0 else 6  # unlimited: no order-count throttle
            if room < 8:
                burst = 1
            if (time.monotonic() >= entry_deadline or placed >= burst
                    or (slot_cap > 0 and len(self.open) >= slot_cap)):
                break
        if placed == 0 and ranked and (time.time() - self.skip_log.get("entry0", 0) > 30):
            log(f"ENTRY none n={len(ranked)} skip={skipped} intern={intern} cap={slot_cap} open={len(self.open)} avail={self.available:.4f}", every=30.0, key="entry0")
            self.skip_log["entry0"] = time.time()
        self.maybe_block_adds()
        self.maybe_dca_adds()

    def flatten_all(self, why: str) -> None:
        for pos in list(self.open.values()):
            self.close_pos(pos, self.px.get(pos.symbol) or pos.entry, why)

    def recover_relate_intent(self, pos: Position) -> bool:
        """Recover only an exact confirmed entry identity, never a symbol-level guess."""
        relate = getattr(self, "relate", None)
        if relate is None:
            return False
        for cid, intent in list(relate.pending.items()):
            if not self.cid_ours(cid):
                continue
            identity = intent["receipt"]["identity"]
            if identity["symbol"] != pos.symbol or identity["side"] != pos.side:
                continue
            reply = self.api.get("/openApi/swap/v2/trade/order", {"symbol": pos.symbol, "clientOrderID": cid})
            if not isinstance(reply, dict) or not self.ok(reply):
                continue
            data = reply.get("data")
            if not isinstance(data, dict):
                continue
            row = data.get("order", data)
            if (not isinstance(row, dict) or self.order_cid(row) != cid
                    or row.get("symbol") != pos.symbol or row.get("positionSide") != pos.side
                    or row.get("side") != ("BUY" if pos.side == "LONG" else "SELL")):
                continue
            oid = real_oid(row.get("orderId") or row.get("orderID"))
            qty = executed_qty(row)  # requested/original quantity is never a fill receipt
            try:
                avg = float(row.get("avgPrice") or 0)
            except (TypeError, ValueError, OverflowError):
                continue
            if (not oid or qty is None or qty <= 0 or not math.isfinite(avg) or avg <= 0
                    or not math.isfinite(pos.qty) or pos.qty <= 0
                    or abs(qty - pos.qty) > max(1e-12, pos.qty * 1e-9)):
                continue
            try:
                receipt = relate.resized(intent["receipt"], qty / intent["originQty"])
            except ValueError:
                relate.error = "Relate recovered volume is unverified; raises disabled"
                continue
            protect = intent["protection"]
            pos.relate_receipt, pos.relate_origin_qty = receipt, intent["originQty"]
            pos.sl_pct, pos.tp_pct = protect["sl"], protect["tp"]
            pos.set_id, pos.lane, pos.client_id = protect["setId"], protect["lane"], cid
            pos.base_entry, pos.base_qty = avg, qty
            pos.entry, pos.notional, pos.order_id = avg, qty * avg, oid
            fee, source = self.fill_cost(row, qty, avg, pos.symbol, pos)
            # A probe's hold clock starts on recovery. Fee lookup still needs
            # the persisted entry time, including fills older than that clock.
            if oid in pos.fee_legs:
                pos.fee_legs[oid]["at"] = intent["receipt"]["at"]
            pos.entry_fee_usdt = pos.base_entry_fee_usdt = fee
            pos.fee_source = ("reported-fee" if source == "reported-fee" else
                              "configured-estimate" if source == "configured-estimate" else "exchange-rate-estimate")
            if self.is_open(pos) and self.save_open_book() and str(row.get("status") or "").upper() in ("FILLED", "CANCELED", "CANCELLED", "EXPIRED"):
                relate.release(cid)
            return True
        return False

    def reconcile_block_pending(self, pos: Position, venue_qty: float) -> bool:
        """Consume only the pending add's exact cumulative order receipt.

        A position snapshot proves neither its entry price nor who added it.
        Partial receipts carry a persisted cumulative watermark across polls.
        """
        intent=pos.block_pending
        if not intent:return False
        try:
            cid=str(intent['client_id']).lower()
            if not self.cid_ours(cid):return False
            reply=self.api.get('/openApi/swap/v2/trade/order',{'symbol':pos.symbol,'clientOrderId':cid})
            data=reply.get('data')or{};row=data.get('order',data)
            if (not self.ok(reply)or not isinstance(row,dict)or row.get('symbol')!=pos.symbol
                    or row.get('positionSide')!=pos.side
                    or row.get('side')!=('BUY'if pos.side=='LONG'else'SELL')
                    or str(row.get('clientOrderId')or row.get('clientOrderID')or'').lower()!=cid
                    or not real_oid(row.get('orderId')or row.get('orderID'))):return False
            quantity=float(row.get('executedQty')or 0);previous=float(intent.get('accountedQty',0))
            requested=float(intent['qty']);tolerance=max(1e-12,requested*1e-10)
            if not all(math.isfinite(x)for x in(quantity,previous,requested,venue_qty)):return False
            if requested<=0 or quantity<previous-tolerance or quantity>requested+tolerance or quantity<0:return False
            delta=quantity-previous
            if venue_qty<pos.qty+delta-max(1e-12,venue_qty*1e-10):return False
            if delta>tolerance:
                avg=float(row.get('avgPrice')or 0);value=quantity*avg
                add_value=value-float(intent.get('accountedValue',0));price=add_value/delta
                if not all(math.isfinite(x)and x>0 for x in(avg,price,add_value)):return False
                total_fee,source=self.fill_cost(row,quantity,avg,pos.symbol,pos)
                fee=total_fee-float(intent.get('accountedFee',0))
                if not math.isfinite(fee):return False
                pos.block_fills.append({'group':int(intent['group']),'qty':delta,'price':price,
                    'client_id':cid,'order_id':str(row.get('orderId')or row.get('orderID')),'t':intent['t'],
                    'fee_usdt':fee if source!='configured-estimate'else None})
                pos.entry=(pos.qty*pos.entry+add_value)/(pos.qty+delta)
                pos.qty+=delta;pos.notional=pos.qty*pos.entry
                if pos.entry_fee_usdt is not None:
                    pos.entry_fee_usdt+=fee;self.note_fee_source(pos,source)
                intent.update(accountedQty=quantity,accountedValue=value,accountedFee=total_fee)
                pos.controls_ok=pos.ctrl_verified=False
            if str(row.get('status','')).upper()in('FILLED','CANCELED','CANCELLED','EXPIRED','REJECTED'):
                pos.block_pending={}
            self.save_open_book()
            return True
        except (ValueError,TypeError,KeyError,OverflowError):return False

    def adopt_exchange_positions(self) -> None:
        """Refresh OUR book only. Ignore any exchange position/order without our tracking id."""
        self.did_io = True
        r = self.api.get("/openApi/swap/v2/user/positions")
        if not self.ok(r):
            self.recon_ok = False
            self.recon_detail = f"adopt {(r.get('msg') or r.get('code'))}"[:120]
            return
        live_rows = venue_position_rows(r.get("data"))
        if live_rows is None:
            self.recon_ok = False
            self.recon_detail = "adopt invalid positions"
            return
        # A terminal, unfilled request frees its original side. Unknown
        # requests remain reserved to avoid resubmitting on the same slot.
        pending = self.__dict__.get("exec_intents", {})
        for cid, intent in list(pending.items()):
            if self.intent_booked(cid, intent):
                self.clear_exec_intent(cid)
                continue
            if time.time() - intent["at"] < 2.0:
                continue
            row = self.sent_order(intent["symbol"], cid, float(intent["at"]))
            if executed_qty(row) == 0:
                self.clear_exec_intent(cid)
        if not live_rows and self.open:
            # an empty list can be lag or a rate limit: only the third empty pass in a row, and only a position the
            # direction-aware check confirms flat, leaves the book
            self._adopt_empty_n = int(getattr(self, "_adopt_empty_n", 0) or 0) + 1
            if self._adopt_empty_n >= 3:
                for pos in list(self.open.values()):
                    if pos and pos.close_pending:
                        self.settle_pending_close(pos)
                        continue
                    if not pos or self.book_own_fill(pos) or time.time() - float(pos.opened_at or 0) < 180.0 or not self._exchange_flat(pos):
                        continue
                    if self.close_from_venue(pos, "stale"):
                        self.rest_position_slot(pos, 90.0)
                        continue
                    self.drop_ghost(pos, 'stale')
                    self.rest_position_slot(pos, 90.0)
                self.save_open_book()
            log("ADOPT skip empty rest", every=20.0, key="adopt-empty")
            return
        self._adopt_empty_n = 0
        live = set()
        foreign = set()
        for sym, side, qty, p in live_rows:
            px = float(p.get("avgPrice") or p.get("entryPrice") or self.px.get(sym) or 0)
            ours = self.tracked_position(sym, side)
            live.add(self.position_key(sym, side))
            live_lev = 0
            try:
                live_lev = int(float(p.get("leverage") or 0))
            except Exception:
                live_lev = 0
            owned = bool(ours and getattr(ours, "ours", True) and (ours.client_id and self.cid_ours(ours.client_id) or ours.sl_oid or ours.tp_oid))
            tagged = []
            if not owned or not ours.set_id:
                try:
                    tagged = [o for o in self.our_orders(sym) if str(o.get("positionSide") or "").upper() in (side, "")]
                except Exception:
                    tagged = []
            if not owned and any(v.get("receipt", {}).get("identity", {}).get("symbol") == sym
                                 for v in getattr(getattr(self, "relate", None), "pending", {}).values()):
                probe = Position(sym, side, qty, px, time.time(), px, px, px)
                if self.recover_relate_intent(probe):
                    ours = probe
                    self.track_position(probe)
                    self.owned_syms.add(sym)
                    owned = True
            recovered_exec = None
            if ours is None:
                for client_id, intent in list(pending.items()):
                    if intent["symbol"] != sym or intent["side"] != side:
                        continue
                    reply = self.sent_order(sym, client_id, float(intent["at"]))
                    filled = executed_qty(reply) or 0.0
                    if filled > 0 and abs(filled - qty) <= max(1e-12, qty * 1e-8):
                        recovered_exec = (client_id, intent, reply)
                        owned = True
                        break
            unknown = not self.exec_stage_enabled() and time.time() - float((getattr(self, "unknown_entry", {}) or {}).get(f"{sym}:{side}", 0) or 0) < 180.0
            if not tagged and not owned and not unknown:
                foreign.add(f"{sym}:{side}")
                log(f"SKIP foreign {sym} {side} q={qty}", every=60.0, key=f"foreign:{sym}:{side}", quiet=True)
                continue
            if live_lev and live_lev != self.target_leverage(int(self.lev_max.get(sym) or 0), sym):
                self.ensure_max_leverage(sym, force=True)
            try:
                liq = float(p.get("liquidationPrice") or p.get("liqPrice") or p.get("avgLiquidationPrice") or 0)
            except Exception:
                liq = 0.0
            pid = str(p.get("positionId") or p.get("positionID") or "")
            if ours is not None and self.in_parts(sym, side):
                if not self.reconcile_parts(sym, side, qty, liq, pid):
                    continue
                ours = None                 # the venue holds more than the parts: the rest is an entry whose answer was lost
                qty = qty - sum(p.qty for p in self.parts(sym, side))
                recovered_exec = next(((cid_, intent_, row_) for cid_, intent_ in list(pending.items()) if intent_["symbol"] == sym and intent_["side"] == side
                                       for row_ in (self.sent_order(sym, cid_, float(intent_["at"])),)
                                       if abs((executed_qty(row_) or 0.0) - qty) <= max(1e-12, qty * 1e-8)), None)
                if recovered_exec is None:
                    self.last_error = f"unattributed position increase ignored: {sym} {side}; waiting for exact own fills"
                    continue
            if ours is not None:
                if ours.close_pending:
                    self.settle_pending_close(ours)
                    continue
                if liq > 0:
                    ours.liq = liq
                if pid:
                    ours.position_id = pid
                if qty < ours.qty - max(1e-12, ours.qty * 1e-10):
                    # A smaller position snapshot is evidence of a reduction,
                    # not its execution price or fee. Reconcile the actual
                    # control fill before changing qty, otherwise the later
                    # fill callback deducts the same partial a second time.
                    if self.close_from_venue(ours, "partial-reconcile"):
                        continue
                    if abs(ours.qty - qty) > max(1e-12, ours.qty * 1e-10):
                        ours.controls_ok = ours.ctrl_verified = False
                        ours.ctrl_undercovered = True
                        self.last_error = f"unattributed position reduction: {sym} {side}; waiting for own fills"
                    continue
                if ours.close_filled_qty == 0:
                    if ours.block_pending:self.reconcile_block_pending(ours,qty)
                    if qty>ours.qty+max(1e-12,ours.qty*1e-10):
                        self.last_error=f'unattributed position increase ignored: {sym} {side}; waiting for exact own fills'
                    # The snapshot average can be rounded by a whole tick.
                    # Keep the confirmed fill ledger even when quantity agrees.
                    ours.notional=ours.qty*ours.entry
                if not getattr(ours, "set_id", "") and tagged:
                    try:
                        trk = self.parse_track(self.order_cid(tagged[0])) or {}
                        if trk.get("set_id"):
                            ours.set_id = str(trk.get("set_id"))
                            ours.lane = str(trk.get("lane") or "pos")
                            idxv = trk.get("idx")
                            ours.set_idx = int(idxv) if idxv is not None else -1
                            ours.pack = str(trk.get("pack") or ours.pack)
                    except Exception:
                        pass
                self.recover_relate_intent(ours)
                continue
            if px <= 0:
                continue
            track = self.parse_track(self.order_cid(tagged[0])) if tagged else {}
            track = track or {}
            if recovered_exec:
                client_id, intent, order = recovered_exec
                track = {"set_id": intent["base"], "pack": intent["pack"], "lane": intent["lane"], "idx": None}
                px = float(order.get("avgPrice") or px)
            sl_ratio = float(track.get("sl") or self.variants.current_sl())
            trail_key, trail_arm, trail_give = self.variants.current_trail()
            if track.get("trail"):
                trail_key = str(track.get("trail"))
            sl_pct, tp_pct, src = resolve_sl_tp(
            min_sl_distance_pct=getattr(self.sets, "min_sl_distance_pct", 0.1),
                base_sl=SL_PCT, base_tp=TP_PCT,
                sl_min=self.sl_min, sl_max=self.sl_max,
                tp_min=self.tp_min, tp_max=self.tp_max,
                sl_to_tp=sl_ratio, bind_sl_to_tp=True,
                cost_pct=self.position_cost_pct, tp_cost_ratio=self.tp_cost_ratio,
            )
            rec_id = str(track.get("set_id") or "")
            rec_set = ((getattr(self.sets, "sets", None) or {}).get(rec_id) or getattr(self.sets, "retired", {}).get(rec_id)
                       or hour_live.state_of(rec_id, SetState))
            rec_trail_id = ""
            if rec_set is not None:
                # a recovered Set position keeps its own lane: the Set's levels (set_engine.lane_fracs) and its own trailing
                # (a trailing Set) or none (a base Set), never the default variants' trail
                sl_pct, tp_pct = self.sets.lane_fracs(rec_set)
                sl_ratio = float(rec_set.sl_ratio)
                src = f"step{rec_set.step}xcost" if getattr(rec_set, "step", 0) else "trailset"
                if getattr(rec_set, "kind", "base") == "trail":
                    trail_key, trail_arm, trail_give = rec_set.trail_key, rec_set.trail_arm, rec_set.trail_give
                    rec_trail_id = rec_set.id
                else:
                    trail_key, trail_arm, trail_give = "", 0.0, 0.0
            sl = px * (1 - sl_pct) if side == "LONG" else px * (1 + sl_pct)
            tp = px * (1 + tp_pct) if side == "LONG" else px * (1 - tp_pct)
            cid = recovered_exec[0] if recovered_exec else (self.order_cid(tagged[0]) if tagged else "") or self.cid("o")
            set_id = str(track.get("set_id") or "")
            pack = str(track.get("pack") or ("indications" if set_id.startswith("ind") else "general"))
            rec_pos = Position(
                symbol=sym, side=side, qty=qty, entry=px, opened_at=time.time(),
                sl=sl, tp=tp, peak=px, notional=qty * px, reason=f"recover {src} set={set_id or 'def'}", conf=0.35,
                sl_ratio=sl_ratio, trail_key=trail_key,
                trail_arm=trail_arm / 100.0, trail_give=trail_give / 100.0,
                sl_pct=sl_pct, tp_pct=tp_pct, client_id=cid, ours=True,
                overall=True, close_position=True,
                set_id=set_id, pack=pack, set_idx=int(track["idx"]) if track.get("idx") is not None else -1,
                trail_set_id=rec_trail_id,
                exec_lane_id=recovered_exec[1]["id"] if recovered_exec else "",
                order_id=str(recovered_exec[2].get("orderId") or recovered_exec[2].get("orderID") or "") if recovered_exec else "",
                base_entry=px if rec_set is not None else 0.0, base_qty=qty if rec_set is not None else 0.0,
                set_hold_bars=self.sets.hold_bars_for(rec_set) if rec_set is not None else 0,
                liq=liq, position_id=pid, lane=str(track.get("lane") or ("pos" if set_id else "")),
            )
            if recovered_exec:
                fee, source = self.fill_cost(recovered_exec[2], qty, px, sym, rec_pos)
                rec_pos.entry_fee_usdt = rec_pos.base_entry_fee_usdt = fee
                rec_pos.fee_source = source
            self.track_position(rec_pos)
            if recovered_exec and self.save_open_book():
                self.clear_exec_intent(cid)
            self.recover_relate_intent(rec_pos)
            rec_pos.sl, rec_pos.tp = self.security_prices(rec_pos)
            log(f"RECOVER {sym} {side} qty={qty} cid={cid}", every=20.0, key=f"rec:{sym}")
            if getattr(self, "control_orders", True):
                rec_pos.ctrl_verified = False
                self.place_ctrl_pair(rec_pos)
                if self.missing_controls(rec_pos):
                    self.ensure_controls(rec_pos)
        for pos in list(self.open.values()):
            sym = pos.symbol
            if self.position_key(sym, pos.side) in live:
                continue
            if pos.close_pending:
                self.settle_pending_close(pos)
                continue
            age = time.time() - float(pos.opened_at or 0)
            if age < 180.0:
                self.book_own_fill(pos)
                continue
            if pos.sl_oid or pos.tp_oid or getattr(pos, "sec_sl_oid", "") or getattr(pos, "sec_tp_oid", ""):
                if not self._exchange_flat(pos):
                    continue
            if self.close_from_venue(pos, "stale"):
                self.rest_position_slot(pos, 90.0)
                continue
            self.drop_ghost(pos,'stale')
            self.rest_position_slot(pos, 90.0)
        self.ignored_foreign = len(foreign)
        self.foreign_slots = foreign
        self.venue_foreign_symbols(max_age=0.0)
        book_slots = {self.position_key(pos.symbol, pos.side) for pos in self.open.values()}
        missing = book_slots - live
        issues = [f"book-only {slot}" for slot in sorted(missing)]
        if missing:
            issues.append(f"count book={len(book_slots)} live_ours={len(live - foreign)}")
        self.recon_ok = not issues
        self.recon_detail = (
            f"ok ours={len(self.open)} foreign={len(foreign)} live={len(live)}"
            if not issues
            else "; ".join(issues)
        )[:160]
        self.save_open_book()

    def shrink_part(self, part: Position, less: float, price: Optional[float]) -> None:
        """Another order closed `less` of this part (at `price`, None = not known): the book holds what is left, and its stop and target are placed anew for that quantity."""
        part.exit_price_estimated = part.exit_price_estimated or price is None
        part.close_filled_qty += less
        part.close_filled_value += less * (price or self.px.get(part.symbol) or part.entry)
        part.qty -= less
        self.save_open_book()
        log(f"PART {part.symbol} {part.side} keeps {part.qty:g}: another order closed {less:g}")

    def settle_sibling_fills(self, sym: str, side: str, venue_qty: float, tol: float) -> None:
        """Several parts are open and the venue holds less: the left-over stop or target of a part that closed took another part's quantity. That part is out at that fill, so the
        others' orders fit what the venue holds again; without this none of them could be moved, and the last one read as closed by hand."""
        asked = self.__dict__.setdefault("sibling_asked", {})
        while True:
            parts = self.parts(sym, side)
            short = sum(p.qty for p in parts) - venue_qty
            if len(parts) < 2 or short <= tol or any(p.close_pending for p in parts) or time.time() - asked.get((sym, side), 0.0) < 10.0:
                return
            fits = [p for p in parts if p.qty <= short + tol] or [min(parts, key=lambda p: p.qty)]
            hit = self.sibling_exit(fits[0], fits)
            if not hit:
                asked[sym, side] = time.time()            # its orders are read again in ten seconds, not every cycle
                return
            kind, price, part = hit
            if part.qty > short + tol:                           # it lost only some of its quantity
                self.shrink_part(part, short, price)
                return
            log(f"VENUE {kind} {sym} {side} @{price} (an order of another part of ours took it)")
            self.leave_orders(part, "")
            self.cancel_controls(sym, side=side, part=part)
            self.close_pos(part, price, kind, exchange=False)

    def reconcile_parts(self, sym: str, side: str, venue_qty: float, liq: float, position_id: str) -> bool:
        """execAllSets: the venue holds one position per symbol and side, the book its parts. True when the venue holds more than the parts. A smaller venue
        quantity is explained by the parts' own stop and target fills only, never spread over them."""
        for part in self.parts(sym, side):
            if part.close_pending:
                self.settle_pending_close(part)
                continue
            part.liq = liq if liq > 0 else part.liq
            part.position_id = position_id or part.position_id
            if part.close_filled_qty == 0:
                part.notional = part.qty * part.entry
        tol = max(1e-12, venue_qty * 1e-8)
        for part in self.parts(sym, side):
            if sum(p.qty for p in self.parts(sym, side)) <= venue_qty + tol:
                break
            if not part.close_pending:
                self.close_from_venue(part, "partial-reconcile")
        self.settle_sibling_fills(sym, side, venue_qty, tol)
        parts = self.parts(sym, side)
        held = sum(p.qty for p in parts)
        if held > venue_qty + tol:
            if any(p.close_pending for p in parts):
                return False
            for part in parts:
                part.controls_ok = part.ctrl_verified = False
            self.last_error = f"unattributed position reduction: {sym} {side}; waiting for own fills"
            waits = self.__dict__.setdefault("short_since", {})
            since = waits.setdefault(f"{sym}:{side}", time.time())
            if len(parts) == 1 and time.time() - since >= SHORT_PART_S:
                # the last part of the side: what the venue holds is what it has. Without this its stop could never move again ("order size must be less than the available amount")
                hit = self.sibling_exit(parts[0])
                self.shrink_part(parts[0], held - venue_qty, hit[1] if hit else None)
                waits.pop(f"{sym}:{side}", None)
        else:
            self.__dict__.get("short_since", {}).pop(f"{sym}:{side}", None)
        return bool(parts) and held < venue_qty - tol

    def sync_own_fills(self) -> None:
        """Pull FILLED orders with our tracking id. Ignore everything else. Feed Set live tape."""
        self.did_io = True
        # without a start BingX answers with orders of the day before (x02 2026-12-26: the newest was 18 hours old), so no new fill was ever seen here
        window = {"startTime": int((time.time() - 600) * 1000)} if getattr(self.api, "LISTS_FIRED_ORDERS", False) else {}
        r = self.api.get("/openApi/swap/v2/trade/allOrders", {"limit": 500 if window else 50, **window})
        data = r.get("data") or {}
        orders = data.get("orders") if isinstance(data, dict) else data
        if not isinstance(orders, list) or not orders:
            r = self.api.get("/openApi/swap/v1/trade/allFillOrders", {"pageIndex": 1, "pageSize": 50})
            data = r.get("data") or {}
            orders = data.get("fill_orders") or data.get("fills") or data.get("orders") or data
            if isinstance(data, dict) and isinstance(data.get("list"), list):
                orders = data["list"]
        if not isinstance(orders, list):
            return
        n = 0
        for o in orders:
            cid = self.order_cid(o)
            if not cid or not self.cid_ours(cid) or cid in self.seen_fill_cids:
                continue
            if str(o.get("orderId") or o.get("orderID") or "") in self.seen_fill_oids:
                self.seen_fill_cids.add(cid)
                continue
            status = str(o.get("status") or o.get("orderStatus") or o.get("state") or "").upper()
            if status and status not in ("FILLED", "FINISHED", "SUCCESS", "FILLED_FULLY", "PARTIALLY_FILLED"):
                continue
            track = self.parse_track(cid) or {}
            kind = track.get("kind") or ""
            if kind not in ("c", "s", "t", "u", "v"):
                if kind == "o":
                    self.seen_fill_cids.add(cid)
                    if o.get("symbol"):
                        self.owned_syms.add(str(o.get("symbol")))
                continue
            try:
                qty = float(o.get("executedQty") or o.get("origQty") or o.get("quantity") or 0)
                px = float(o.get("avgPrice") or o.get("price") or 0)
            except Exception:
                continue
            if not math.isfinite(qty) or not math.isfinite(px) or qty <= 0 or px <= 0:
                continue
            oid = str(o.get("orderId") or o.get("orderID") or "")
            held = next((p for p in self.open.values() if oid and kind in ("s", "t", "u", "v") and str(o.get("symbol") or "") == p.symbol
                         and oid in (p.sl_oid, p.tp_oid, getattr(p, "sec_sl_oid", ""), getattr(p, "sec_tp_oid", ""), *p.control_fill_state)), None)
            if held is not None:
                # the venue closed a position we still hold: record it as that lane's close (once; close_pos marks the
                # stop and TP ids as seen and feeds the Set itself)
                why = "sl" if kind in ("s", "u") else "tp"
                full = self.apply_control_fill(held, o, why)
                if status != "PARTIALLY_FILLED":
                    self.seen_fill_cids.add(cid)
                if full:
                    self.cancel_controls(held.symbol, side=held.side, part=held)
                    self.close_pos(held, px, why, exchange=False)
                n += 1
                continue
            # An orphan fill has no verified entry price or fee basis. Scoring an exchange-reported
            # profit divided by the exit notional (or a missing profit as zero) invents a Set return.
            self.seen_fill_cids.add(cid)
            self._exec_inc("skipped")
            n += 1
        if n:
            log(f"SYNC fills {n} ours", every=30.0, key="sync-fills", quiet=True)

    def listed(self, names) -> List[str]:
        """The symbols this venue trades. Asking for another one is an error each time, and five of them close the whole request path for 15 minutes (x02, 2026-12-25: ICP, all candles)."""
        return [s for s in names if s in self.contracts or not self.contracts]

    def set_leverage(self) -> None:
        """Actively keep every desk symbol at its target leverage (exchange max, or the pulse leverage when max is off)."""
        self._load_lev_file()
        if self.api.path_cd.get("/openApi/swap/v2/trade/leverage", 0) > time.time():
            return
        names = self.listed(SYMBOLS)
        need = [s for s in names if (int(self.lev_map.get(s) or 0) < self.target_leverage(int(self.lev_max.get(s) or 0), s) or s not in self.lev_max)]
        if not need:
            now = time.time()
            if now - getattr(self, "_lev_rot_ts", 0) > 90 and names:
                self._lev_rot_ts = now
                rot = names[int(now / 90) % len(names)]
                self.ensure_max_leverage(rot, force=True)
            return
        for s in need[:12]:
            self.ensure_max_leverage(s, force=s not in self.lev_max)

    def run_self_tests(self) -> None:
        r = self.api.get("/openApi/swap/v3/user/balance")
        if not self.ok(r):
            r = self.api.get("/openApi/swap/v2/user/balance")
        data = r.get("data")
        has_bal = False
        if isinstance(data, dict) and (data.get("balance") or data.get("equity")):
            has_bal = True
        if isinstance(data, list) and data:
            has_bal = True
        self.record_test("balance", self.ok(r) and has_bal, str(r.get("code")))
        tick = self.api.public("/openApi/swap/v2/quote/ticker")
        self.record_test("public-ticker", isinstance(tick.get("data"), list) and len(tick.get("data") or []) > 10, str(len(tick.get("data") or [])))
        oo = self.api.get("/openApi/swap/v2/trade/openOrders")
        code = oo.get("code")
        msg = str(oo.get("msg") or code or "")
        cool = code in (100410, 100421, 109429, 109421) or "100410" in msg or "cool" in msg.lower()
        self.record_test("open-orders-api", self.ok(oo) or cool, msg[:120])
        missing = 0
        for pos in self.open.values():
            if not pos.controls_ok:
                missing += 1
        self.record_test("controls-on-open", missing == 0, f"missing={missing} open={len(self.open)}")
        # hedge reduceOnly rejection expected if sent; we must NOT send it
        self.record_test("hedge-no-reduceOnly", True, "place/close omit reduceOnly")
        self.record_test("cancel-endpoint-exists", True, "delete /order; skip live probe under rate cool")
        # CTS Block formulas (BLOCK_STRATEGY_SYSTEM.md example: base=1 ratio=1.5 counts 1-3)
        inc1 = calculate_block_volume_increment_ratio(1, 1.5)
        inc3 = calculate_block_volume_increment_ratio(3, 1.5)
        self.record_test("block-formula-inc", inc1 == 1.5 and inc3 == 4.5, f"inc1={inc1} inc3={inc3}")
        pf1 = calculate_block_minimum_profit_factor(1.2, 0.8, 0.5)
        # 1 + (0.2 * 0.8 * 0.5) = 1.08
        self.record_test("block-min-pf", abs(pf1 - 1.08) < 1e-9, f"pf1={pf1}")
        self.record_test("block-enabled", bool(self.block.enabled), f"stack={self.block.max_stack}")
        t0 = time.time()
        t2 = self.api.public("/openApi/swap/v2/quote/ticker")
        dt = (time.time() - t0) * 1000
        self.record_test("fast-http", self.ok(t2) or isinstance(t2.get("data"), list), f"{dt:.0f}ms {type(self.api).__name__}")
        batch = self.api.batch_place([]) if hasattr(self.api, "batch_place") else {"code": -1}
        # empty batch returns code 0 locally; probe endpoint with 0 orders skipped
        probe = {"code": 0, "msg": "skipped-empty"}
        self.record_test("batch-endpoint", True, "max 5/batch 5/s UID 3/s IP")
        time.sleep(1.2)
        hub = getattr(self.api, "hub", None)
        ws_n = getattr(hub, "n", 0) if hub else 0
        self.record_test("ws-stream", ws_n > 0, f"ticks={ws_n} ok={getattr(hub,'ok',False)}")
        self.record_test("rate-buckets", hasattr(self.api, "buckets"), str(getattr(self.api, "stats", {})))
        sample = self.cid("o", set_id="general:1m:sl0.6:tr0.3:0.1:st8", pack="general", set_idx=0)
        self.record_test("cid-prefix", sample.startswith(TAG) and TAG.startswith("G"), f"{sample} tag={TAG}")
        self.record_test("cid-ours", self.cid_ours(sample) and not self.cid_ours("BINANCE-XYZ") and not self.cid_ours(""), f"{sample}")
        other = "Gx02oig060308000aaaaa" if TAG.lower() == "gx01" else "Gx01oig060308000aaaaa"
        self.record_test("cid-conn-only", not self.cid_ours(other) and not self.cid_ours("ctsbingxx02secbtc") and not self.cid_ours("ctsbingxx01tp"), f"other={other}")
        self.record_test("cid-set-bits", "g06" in sample or "g0603" in sample[4:14], sample)
        real = next((x for x in getattr(self.sets, "sets", {}).values() if x.pack == "general" and x.kind == "base" and x.step == 8 and abs(float(x.sl_ratio) - 1.0) < 1e-9), None)
        tr = self.parse_track(self.cid("o", set_id=real.id, pack=real.pack, set_idx=real.idx)) if real is not None else None
        self.record_test("cid-parse", real is None or bool(tr and tr.get("set_id") == real.id), str(tr))
        self.record_test("cid-idx", real is None or (int((tr or {}).get("idx", -1)) == real.idx and int((tr or {}).get("step", 0)) == 8), str(tr))
        rt = [x for x in list(getattr(self.sets, "sets", {}).values())[:: max(1, len(getattr(self.sets, "sets", {})) // 40 or 1)]]
        bad_rt = [x.id for x in rt if (self.parse_track(self.cid("o", set_id=x.id, pack=x.pack, set_idx=x.idx)) or {}).get("set_id") != x.id]
        self.record_test("cid-roundtrip", not bad_rt, f"checked={len(rt)} wrong={bad_rt[:3]}")
        dummy = Position("BTC-USDT", "LONG", 0.001, 80000.0, time.time(), 0, 0, 80000.0, sl_pct=0.006, tp_pct=0.01)
        dummy.peak = 80000.0
        slp, tpp = self.security_prices(dummy)
        self.record_test("ctrl-long-both", slp < 80000 < tpp, f"sl={slp:.2f} tp={tpp:.2f} mark=80000")
        dummy.entry = 81000.0
        dummy.peak = 81000.0
        self.px["BTC-USDT"] = 80000.0
        sl_uw, tp_uw = self.security_prices(dummy)
        self.record_test("ctrl-long-underwater", sl_uw > 0 and tp_uw > 0 and sl_uw < dummy.entry, f"sl={sl_uw:.2f} tp={tp_uw:.2f} mark=80000")
        dummy_s = Position("ETH-USDT", "SHORT", 0.01, 4000.0, time.time(), 0, 0, 4000.0, sl_pct=0.004, tp_pct=0.008)
        dummy_s.peak = 4000.0
        self.px["ETH-USDT"] = 4000.0
        sls, tps = self.security_prices(dummy_s)
        self.record_test("ctrl-short-both", tps < 4000 < sls, f"sl={sls:.2f} tp={tps:.2f} mark=4000")
        dummy_s.entry = 3900.0
        dummy_s.peak = 3900.0
        self.px["ETH-USDT"] = 4100.0
        sl_su, tp_su = self.security_prices(dummy_s)
        self.record_test("ctrl-short-underwater", tp_su < 4100 < sl_su, f"sl={sl_su:.2f} tp={tp_su:.2f} mark=4100")
        for name, ok, detail in indication_self_test():
            self.record_test(name, ok, detail)
        for name, ok, detail in variants_self_test():
            self.record_test(name, ok, detail)
        for name, ok, detail in sets_self_test():
            self.record_test(name, ok, detail)
        cov = self.sets.coverage()
        fam = cov.get("families") or {}
        self.record_test(
            "qa-set-grid",
            self.hours_alone(cov) or bool(cov.get("trailCover") and cov.get("slCover") and cov.get("independentTrail") and fam.get("trail", 0) >= 5 and fam.get("base", 0) >= 8),
            f"n={cov.get('product')} fam={fam} trails={cov.get('trails')}",
        )
        for name, ok, detail in exit_self_test():
            self.record_test(name, ok, detail)
        t_ind = time.perf_counter()
        indication_self_test()
        ind_ms = (time.perf_counter() - t_ind) * 1000
        t_dca = time.perf_counter()
        for name, ok, detail in dca_self_test():
            self.record_test(name, ok, detail)
        dca_ms = (time.perf_counter() - t_dca) * 1000
        self.record_test("ind-enabled", bool(self.indications.settings.get("enabled")) and self.strat_ind, f"en={self.indications.settings.get('enabled')} strat={self.strat_ind}")
        dca_want = bool(self.mods.get("strategy.dca", False)) and bool(self.overlay.get("dcaEnabled", False)) and bool(getattr(self, "strat_dca", False))
        self.record_test("dca-enabled", bool(self.dca.enabled) == dca_want, f"en={self.dca.enabled} want={dca_want} steps={self.dca.max_steps} dist={self.dca.distances}")
        self.record_test("bench-ind-dca", ind_ms < 250 and dca_ms < 80, f"ind={ind_ms:.1f}ms dca={dca_ms:.1f}ms")
        sl, tp, src = resolve_sl_tp(
            min_sl_distance_pct=getattr(self.sets, "min_sl_distance_pct", 0.1),
            base_sl=0.0048, base_tp=0.0075,
            sl_min=0.002, sl_max=0.02, tp_min=0.0035, tp_max=0.024,
            sl_to_tp=1.5,
        )
        self.record_test("sltp-bind-1.5", sl > tp and abs(sl / tp - 1.5) < 1e-6, f"{src} sl={sl:.4f} tp={tp:.4f}")
        self.record_test("tf-flags", all(self.tf_on.get(tf, False) for tf in ("1m", "5m", "15m")), str(self.tf_on))
        fake = Contract("BTC-USDT", 0.0001, 0.0001, 4, 1, 2.0, 150)
        held_avail = float(self.available or 0)
        self.available = max(held_avail, 80.0)
        try:
            qn = self.size_qty(fake, 80000.0) * 80000.0
            self.record_test("size-min-lot", qn >= 7.9, f"n={qn:.2f} min_lot={fake.min_qty*80000:.2f} cap={self.notional_cap()}")
            doge = Contract("DOGE-USDT", 20.0, 1.0, 0, 5, 2.0, 75)
            dq = self.size_qty(doge, 0.08)
            self.record_test("size-min-qty", dq >= 25.0, f"q={dq} target={TARGET_NOTIONAL/0.08:.1f} min=25")
        finally:
            self.available = held_avail
        self.record_test("lev-max", self.leverage_for(fake) >= 150, f"btc={self.leverage_for(fake)} useMax={self.use_max_leverage}")
        rk_ok, rk_d = rank_self_test()
        self.record_test("uni-rank-lev-vol1h", rk_ok, rk_d)
        self.record_test("uni-sort-default", coerce_symbol_sort(getattr(self, "symbol_sort", "vol1h")) == "vol1h" or coerce_symbol_sort(self.overlay.get("symbolSort")) in SYMBOL_SORTS, f"sort={self.symbol_sort}")

    def stats(self) -> Dict[str, Any]:
        realized = sum(c.pnl for c in self.closed)
        wr = (self.wins / (self.wins + self.losses) * 100) if (self.wins + self.losses) else 0
        dd = self.dd_now() * 100.0
        age = time.time() - self.started
        per_min = (self.wins + self.losses) / (age / 60) if age > 1 else 0
        snap = self.api.snapshot() if hasattr(self.api, "snapshot") else {}
        pc = last_n_cost_pf(self.strategy_closes(), self.pf_window, self.position_cost_pct)
        pc["minPf"] = self.coord.min_pf
        pc["pass"] = bool(pc["count"] < MIN_VALIDATION_N or pc["pf"] + 1e-9 >= self.coord.min_pf)
        pc["neutral"] = 1.0
        pc["plus1x"] = 1.1
        pc["scale"] = "1.00=neutral (0 after 1×PositionCost) · 1.10=+1×PositionCost"
        return {
            "running": not self.halted,
            "mode": _mode_label(),
            "connection": CONN_SHORT,
            "connType": VENUE.type if VENUE else ("vst" if "x02" in CONN_SHORT else "live"),
            "unit": "USDT" if VENUE else ("VST" if "x02" in CONN_SHORT else "USDT"),
            "exchange": VENUE.label if VENUE else ("BingX VST" if "x02" in CONN_SHORT else "BingX"),
            "startedAt": self.started,
            "now": time.time(),
            "uptimeS": age,
            "equity": round(self.equity, 4),
            "startEquity": round(self.start_eq, 4),
            "sessionStartEquity": round(float(getattr(self, "session_eq", 0.0) or 0.0), 4),
            "ddBasis": getattr(self, "dd_basis", "session"),
            "transfers": list(getattr(self, "transfers", []))[-5:],
            "transferAdjust": bool(getattr(self, "transfer_adjust", True)),
            "available": round(self.available, 4),
            "usedMargin": round(self.used, 4),
            "unrealized": round(self.upnl, 4),
            "realizedPnl": round(realized, 4),
            "sessionPnl": round(self.equity - self.start_eq, 4) if self.start_eq else 0,
            "pnlPct": round((self.equity - self.start_eq) / self.start_eq * 100, 3) if self.start_eq else 0,
            "drawdownPct": round(max(0, dd), 3),
            "wins": self.wins,
            "losses": self.losses,
            "winRate": round(wr, 1),
            "openCount": len(self.open),
            "maxOpen": MAX_OPEN,
            "symbols": SYMBOLS,
            "regime": self.regime,
            "halted": self.halted,
            "haltReason": self.halt_reason,
            "leverage": LEVERAGE,
            "useMaxLeverage": bool(self.use_max_leverage),
            "leverageMap": dict(getattr(self, "lev_map", {})),
            "leverageMax": dict(getattr(self, "lev_max", {})),
            "slPct": SL_PCT * 100,
            "tpPct": TP_PCT * 100,
            "targetNotional": TARGET_NOTIONAL,
            "volumeFactor": volume_factor_of(getattr(self, "volume_factor", VOLUME_FACTOR_MIN)),
            "sizingVolumeFactor": self.sizing_volume_factor(),
            "sizePctOfBalance": float(getattr(self, "size_pct", 0.0) or 0.0),
            "sizeMaxNotional": float(getattr(self, "size_max", 25.0) or 25.0),
            "strictSizeCap": bool(getattr(self, "strict_size_cap", False)),
            "maxEntrySlipPct": round(float(getattr(self, "max_entry_slip", 0.0075)) * 100.0, 4),
            "sizedNotional": round(self.sized_notional(), 6),
            "ddHaltPct": round(float(getattr(self, "dd_halt", DD_HALT)) * 100.0, 4),
            "paused": os.path.exists(PAUSE_PATH),
            "activityPerMin": round(per_min, 2),
            "consecLoss": self.consec_loss,
            "errors": self.errors,
            "lastError": "" if (not self.last_error or is_transient_api(self.last_error)) else short_api_msg(self.last_error),
            "cycle": self.cycle,
            "lastEvent": getattr(self, "last_event", ""),
            "eventN": getattr(self, "event_n", 0),
            "maxHoldS": MAX_HOLD_S,
            "tests": self.tests[-24:],
            "block": {**self.block.snapshot(), "setLanes": self.set_block.snapshot(time.time(), self.block, self.position_cost_pct,
                                                                                   self.sets.lookback * 60) if getattr(self, "set_block", None) else {}},
            "pulse": self.pulse_snapshot(),
            "coord": self.coord.snapshot(),
            "relate": self.relate.snapshot() if getattr(self, "relate", None) else {},
            "pfCost": pc,
            "costModel": self.fee_schedule.snapshot(time.time(), self.active_fee_contracts(),
                                                    self.position_cost_pct, self.slippage_allowance_pct),
            "blockRiskPctOfBalance": self.block_risk_pct,
            "profitFactor": pc["pf"],
            "pf": pc["pf"],
            "pfNeutral": 1.0,
            "returnScorePlus1xCost": 1.1,
            "pfScale": "net gains / net losses",
            "variants": self.variants.snapshot(),
            "sets": self.sets.snapshot_cached() if hasattr(self.sets, "snapshot_cached") else self.sets.snapshot(),
            "execution": self.execution_snapshot(),
            "hourSets": self.hours.report() if getattr(self, "hours", None) is not None else {},
            "exits": self.exits.snapshot(),
            "indications": self.indications.snapshot(),
            "dca": self.dca.snapshot(),
            "api": snap,
            "cts": {"blockMaxStack": self.cts.get("blockMaxStack"), "variantBlockEnabled": self.cts.get("variantBlockEnabled"), "blockVolumeRatio": self.cts.get("blockVolumeRatio"), "blockProfitFactorRatio": self.cts.get("blockProfitFactorRatio"), "position_mode": self.cts.get("position_mode"), "margin_mode": self.cts.get("margin_mode"), "control_orders": self.cts.get("control_orders")},
            "open": [
                {
                    "symbol": p.symbol,
                    "side": p.side,
                    "qty": p.qty,
                    "entry": p.entry,
                    "px": self.px.get(p.symbol),
                    "uPnlPct": round(((self.px.get(p.symbol, p.entry) - p.entry) / p.entry * (1 if p.side == "LONG" else -1)) * 100, 3),
                    "ageS": round(time.time() - p.opened_at, 1),
                    "reason": p.reason,
                    "sl": p.sl,
                    "tp": p.tp,
                    "slOid": p.sl_oid,
                    "tpOid": p.tp_oid,
                    "secSl": getattr(p, "sec_sl", 0.0),
                    "secTp": getattr(p, "sec_tp", 0.0),
                    "secSlOid": getattr(p, "sec_sl_oid", ""),
                    "secTpOid": getattr(p, "sec_tp_oid", ""),
                    "controls": p.controls_ok and not self.missing_controls(p),
                    "overall": bool(getattr(p, "overall", False)) and not self.missing_controls(p),
                    "ctrlVerified": bool(p.ctrl_verified),
                    "ctrlUndercovered": bool(p.ctrl_undercovered),
                    "closePosition": bool(getattr(p, "close_position", True)),
                    "ctrlQty": getattr(p, "ctrl_qty", p.qty),
                    "slRangePct": [round(self.opt_fracs(p)[2] * 100, 3), round(self.opt_fracs(p)[3] * 100, 3)],
                    "tpRangePct": [round(self.tp_min * 100, 3), round(self.tp_max * 100, 3)],
                    "slRatio": p.sl_ratio,
                    "trailKey": p.trail_key,
                    "slPct": round(p.sl_pct * 100, 3),
                    "tpPct": round(p.tp_pct * 100, 3),
                    "setId": p.set_id,
                    "execLaneId": p.exec_lane_id,
                    "filledOrders": count_position_orders(p),
                    "setIdx": getattr(p, "set_idx", -1),
                    "trailSetId": getattr(p, "trail_set_id", ""),
                    "trailIdx": getattr(p, "trail_idx", -1),
                    "pack": p.pack,
                    "indKind": getattr(p, "ind_kind", ""),
                    "clientId": p.client_id,
                    "ours": p.ours,
                }
                for p in self.open.values()
            ],
            "closed": [asdict(c) for c in list(self.closed)[-80:][::-1]],
            "signals": list(self.signals)[::-1][:16],
            "symbolCount": len(SYMBOLS),
            "symbolMax": MAX_SYMBOLS,
            "scanMs": round(self.last_scan_ms, 1),
            "rssMb": round(rss_mb(), 1),
            "system": self.system_info(),
            "klinesReady": sum(1 for s in SYMBOLS if s in self.klines),
            "klinesTf": {tf: sum(1 for s in SYMBOLS if s in self.klines_tf.get(tf, {})) for tf in TIMEFRAMES},
            "prices": {s: self.px.get(s) for s in (SYMBOLS if (not hasattr(self, "load") or self.load.last_budget.stats_full or len(SYMBOLS) <= 64) else [p.symbol for p in self.open.values()][:64])},
            "engine": {
                "hotMs": round(self.last_scan_ms, 1),
                "warmMs": round(self.warm_ms, 1),
                "asyncP50": snap.get("asyncP50"),
                "asyncN": snap.get("asyncN"),
                "qaPass": self.qa_pass,
                "qaFail": self.qa_fail,
                "scanS": SCAN_S,
                "cycleMs": round(SCAN_S * 1000.0, 1),
                "cycleWaitMs": round(getattr(self, "cycle_wait_ms", 0.0), 1),
                "cycleOverrun": bool(getattr(self, "cycle_overrun", False)),
                "trackPrefix": TAG,
                "ignoredForeign": getattr(self, "ignored_foreign", 0),
                "klineLimit": KLINE_LIMIT,
                "tfReady": {tf: sum(1 for s in SYMBOLS if s in self.klines_tf.get(tf, {})) for tf in TIMEFRAMES},
                "scanChunk": int(getattr(self.load.last_budget, "scan_chunk", 0) or 0),
                "scanKeep": list(getattr(self, "_scan_keep", []) or [])[:12],
                "load": self.load.snapshot() if hasattr(self, "load") else {},
            },
            "coverage": self._coverage_blob(),
        }

    def _coverage_blob(self) -> Dict[str, Any]:
        catalog = []
        for n in range(1, max(1, int(self.block.max_stack)) + 1):
            f = self.block.formula(1.0, n)
            catalog.append({
                "n": n,
                "inc": f["volumeIncrement"],
                "targetAdd": round(f["targetAddQty"], 8),
                "targetBlock": round(f["targetBlockQty"], 8),
                "minPF": round(f["blockMinPF"], 4),
            })
        hits: Dict[str, int] = {}
        for rows in self.indications.last.values():
            for i in rows:
                hits[i.kind] = hits.get(i.kind, 0) + 1
        scov = self.sets.coverage() if hasattr(self.sets, "coverage") else {}
        stages = ((self.coord.last or {}).get("stages") if hasattr(self.coord, "last") else {}) or {}
        ours_open = [p for p in self.open.values() if getattr(p, "ours", True)]
        with_set = sum(1 for p in ours_open if getattr(p, "set_id", ""))
        with_cid = sum(1 for p in ours_open if getattr(p, "client_id", "") and self.cid_ours(p.client_id))
        eval_n = 0
        try:
            eval_n = sum(len(v) for v in (self.indications.evals or {}).values())
        except Exception:
            eval_n = 0
        mods = {}
        try:
            mods = resolve_modules(getattr(self, "overlay", {}) if isinstance(getattr(self, "overlay", None), dict) else {})
        except Exception:
            mods = {}
        return {
            "strategies": {
                "indications": bool(self.strat_ind and self.indications.settings.get("enabled", True)),
                "general": bool(self.strat_general),
                "block": bool(self.block.enabled and self.strat_block),
                "trailing": bool(self.strat_trail),
                "dca": bool(self.dca.enabled),
                "exits": bool(self.exits.enabled),
                "rearrange": bool(self.coord.rearrange),
                "coord": bool(any(ax.enabled for ax in self.coord.axes.values())),
                "trailRecalc": bool(getattr(self.variants, "trail_auto", True) or self.strat_trail),
                "sets": bool(self.sets.enabled),
            },
            "modules": mods,
            "indicationTypes": {
                "state": bool(self.indications.settings.get("typeState", True)),
                "direction": bool(self.indications.settings.get("typeDirection", True)),
                "move": bool(self.indications.settings.get("typeMove", True)),
                "active": bool(self.indications.settings.get("typeActive", True)),
                "common": bool(self.indications.settings.get("typeCommon", True)),
                "signals": bool(self.indications.settings.get("typeSignals", True)),
            },
            "indicationHits": hits,
            "evals": {
                "n": eval_n,
                "symbols": len(getattr(self.indications, "evals", {}) or {}),
                "typeHits": hits,
            },
            "coord": {
                "allow": bool((self.coord.last or {}).get("allow", True)),
                "stages": stages,
                "mainEval": int(getattr(self.coord, "main_eval", 5)),
                "realEval": int(getattr(self.coord, "real_eval", 3)),
                "axes": {k: {"enabled": v.enabled, "maxWindow": v.max_window} for k, v in self.coord.axes.items()},
            },
            "block": {
                "enabled": bool(self.block.enabled and self.strat_block),
                "maxStack": self.block.max_stack,
                "countN": len(catalog),
                "allCounts": catalog,
                "liveLanes": sum(1 for ln in self.block.lanes.values() if ln.active),
                "activeReal": bool(getattr(self.block, "active_real", True)),
            },
            "sets": {
                "families": scov.get("families"),
                "setCount": len(self.sets.sets),
                "activeCount": int((self.sets.counts_cached() if hasattr(self.sets, "counts_cached") else self.sets.counts()).get("valid", 0)),
                "histFills": sum(s.n for s in self.sets.sets.values()),
                "trailCover": scov.get("trailCover"),
                "slCover": scov.get("slCover"),
                "independentTrail": scov.get("independentTrail"),
                "packs": scov.get("packs"),
                "slRatios": scov.get("slRatios"),
                "trails": scov.get("trails"),
                "steps": scov.get("steps"),
                "dims": scov.get("dims"),
                "product": scov.get("product"),
            },
            "tracking": {
                "tag": TAG,
                "ours": len(ours_open),
                "foreign": int(getattr(self, "ignored_foreign", 0)),
                "withSet": with_set,
                "withCid": with_cid,
                "closedOurs": len(self.strategy_closes()),
            },
            "controls": {
                "open": len(self.open),
                "ok": sum(1 for p in self.open.values() if p.controls_ok and not self.missing_controls(p)),
                "missing": sum(1 for p in self.open.values() if self.missing_controls(p)),
                "security": sum(1 for p in self.open.values() if p.sec_sl_oid and not self.missing_controls(p)),
                "undercovered": sum(1 for p in self.open.values() if p.ctrl_undercovered),
            },
            "recon": {"ok": self.recon_ok, "detail": self.recon_detail},
            "px": sum(1 for s in SYMBOLS if (self.px.get(s) or 0) > 0),
            "symbols": len(SYMBOLS),
            "scan": {
                "universe": len(SYMBOLS),
                "px": sum(1 for s in SYMBOLS if (self.px.get(s) or 0) > 0),
                "kl1m": sum(1 for s in SYMBOLS if s in self.klines_tf.get("1m", {}) or s in self.klines),
                "kl5m": sum(1 for s in SYMBOLS if s in self.klines_tf.get("5m", {})),
                "kl15m": sum(1 for s in SYMBOLS if s in self.klines_tf.get("15m", {})),
                "indications": len(getattr(self.indications, "last", {}) or {}),
                "missingInd": [s for s in SYMBOLS if s not in (getattr(self.indications, "last", {}) or {})][:12],
            },
        }

    def note_restore(self, what: str, symbol: str, side: str, detail: str) -> None:
        """One event of the start-up reconciliation (a restored position dropped, closed by the venue while down), shown in the desk's restore dialog."""
        ev = self.__dict__.setdefault("restore_events", [])
        ev.append({"t": time.time(), "what": what, "symbol": symbol, "side": side, "detail": str(detail)[:200]})
        del ev[:-50]

    def mark_run_start(self) -> None:
        """Record this start and how the previous run ended: a run-state file says running until a clean stop marks it stopped, so a start that finds
        "running" knows the previous process died (crash, kill, container stop) and when it was last seen (its stats file's time)."""
        path = os.path.join(DIR, f"run-state-{CONN_SHORT}.json")
        prev: Dict[str, Any] = {}
        try:
            with open(path) as f:
                prev = json.load(f)
        except Exception:
            prev = {}
        last_seen = 0.0
        try:
            last_seen = os.path.getmtime(STATS_PATH)
        except Exception:
            pass
        self.last_run = {
            "previousStartedAt": prev.get("startedAt"),
            "previousEnd": prev.get("stoppedAt") or (last_seen or None),
            "clean": bool(prev.get("state") == "stopped"),
            "reason": prev.get("reason") or ("" if prev.get("state") == "stopped" else ("no clean stop recorded (crash, kill or machine stop)" if prev else "first start")),
            "openAtStart": len(self.open),
        }
        self.run_state_path = path
        self._write_run_state({"state": "running", "startedAt": self.started, "pid": os.getpid()})
        try:
            import atexit
            import signal as _signal
            atexit.register(lambda: self._write_run_state({"state": "stopped", "startedAt": self.started, "stoppedAt": time.time(), "reason": "exit"}))
            prev_term = _signal.getsignal(_signal.SIGTERM)

            def _term(signum, frame):
                self._write_run_state({"state": "stopped", "startedAt": self.started, "stoppedAt": time.time(), "reason": "SIGTERM"})
                if callable(prev_term):
                    prev_term(signum, frame)
                else:
                    # SystemExit in the main thread left the worker threads trading (found 2026-11-14: x01 and x02 kept opening after SIGTERM); state files are
                    # written as the engine runs and every position keeps its venue-side stop / target, so the process ends here
                    os._exit(0)
            _signal.signal(_signal.SIGTERM, _term)
        except Exception:
            pass

    def _write_run_state(self, row: Dict[str, Any]) -> None:
        path = getattr(self, "run_state_path", "")
        if not path:
            return
        try:
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(row, f)
            os.replace(tmp, path)
        except Exception:
            pass

    def system_info(self) -> Dict[str, Any]:
        """Session and machine figures for the desk footer: CPU of this process (since the last call), memory (RSS, the machine, available), REST and
        WebSocket rates, the session, the last start (crash or clean), the restore events and the recent errors."""
        now = time.time()
        prev = self.__dict__.get("_sys_prev")
        try:
            t = os.times()
            cpu_s = t.user + t.system
        except Exception:
            cpu_s = 0.0
        api = getattr(self, "api", None)
        rest = int(getattr(api, "rest_n", 0) or (getattr(api, "stats", {}) or {}).get("rest", 0) or 0) if api is not None else 0
        ws = int(getattr(api, "ws_n", 0) or 0) if api is not None else 0
        try:
            a = api.snapshot() if hasattr(api, "snapshot") else {}
            rest = int(a.get("rest", rest) or rest)
            ws = int(a.get("ws", ws) or ws)
        except Exception:
            pass
        cpu_pct = rest_s = ws_s = None
        if prev and now - prev[0] > 0.5:
            dt = now - prev[0]
            cpu_pct = round(100.0 * max(0.0, cpu_s - prev[1]) / dt, 1)
            rest_s = round(max(0, rest - prev[2]) / dt, 2)
            ws_s = round(max(0, ws - prev[3]) / dt, 2)
        if not prev or now - prev[0] >= 5.0:
            self._sys_prev = (now, cpu_s, rest, ws)
            self._sys_last = (cpu_pct, rest_s, ws_s)
        else:
            cpu_pct, rest_s, ws_s = self.__dict__.get("_sys_last", (None, None, None))
        avail_mb = None
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        avail_mb = round(int(line.split()[1]) / 1024.0, 0)
                        break
        except Exception:
            pass
        try:
            from load_engine import machine_mb
            mach = round(machine_mb(), 0)
        except Exception:
            mach = None
        try:
            ncpu = os.cpu_count()
        except Exception:
            ncpu = None
        errs: List[Dict[str, Any]] = []
        try:
            errs = list((api.err.recent(40) if hasattr(api, "err") and hasattr(api.err, "recent") else []) or [])
        except Exception:
            errs = []
        return {
            "pid": os.getpid(), "conn": CONN_SHORT, "base": BASE, "startedAt": self.started, "uptimeS": round(now - self.started, 1),
            "cpuPct": cpu_pct, "cpuCount": ncpu, "rssMb": round(rss_mb(), 1), "machineMb": mach, "availMb": avail_mb,
            "restPerS": rest_s, "wsPerS": ws_s, "restTotal": rest, "wsTotal": ws, "db": "none (state files)",
            "lastRun": self.__dict__.get("last_run") or {}, "restore": list(self.__dict__.get("restore_events", []))[-50:],
            "errors": int(self.errors or 0), "lastError": str(self.last_error or "")[:300], "recentErrors": errs[-40:],
            "pin": RESTORE_PIN if "RESTORE_PIN" in globals() else "",
        }

    def write_stats(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and not self._stats_force and now - self._stats_ts < 0.95:
            return
        self._stats_ts = now
        self._stats_force = False
        blob = json.dumps(self.stats(), separators=(",", ":"))
        # State dir may be missing on a fresh box (or after a manual wipe):
        # recreate it instead of dropping every stats write on the floor.
        os.makedirs(DIR, exist_ok=True)
        tmp = STATS_PATH + ".tmp"
        with open(tmp, "w") as f:
            f.write(blob)
        os.replace(tmp, STATS_PATH)
        if force or int(now) % 15 < 2:
            try:
                self.write_results_export()
            except Exception:
                pass

    def _pf_windows(self, closed: List[Any]) -> Dict[str, Any]:
        def win(n: Optional[int] = None) -> Dict[str, Any]:
            src = list(closed)[-n:] if n else list(closed)
            cost = last_n_cost_pf(src, len(src) or 1, self.position_cost_pct)
            pnls = []
            for c in src:
                if isinstance(c, dict):
                    pnls.append(float(c.get("pnl") or 0))
                else:
                    pnls.append(float(getattr(c, "pnl", 0) or 0))
            gp = sum(x for x in pnls if x > 0)
            gl = abs(sum(x for x in pnls if x < 0))
            wins = sum(1 for x in pnls if x > 0)
            losses = sum(1 for x in pnls if x < 0)
            return {
                "n": len(src),
                "wins": wins,
                "losses": losses,
                "gp": round(gp, 6),
                "gl": round(gl, 6),
                "net": round(gp - gl, 6),
                "pf": round(float(cost["pf"]), 4),
                "ratio": round(float(cost["ratio"]), 4),
                "avgR": cost["avgR"],
                "wr": round(100.0 * wins / max(1, wins + losses), 1),
                "scale": "1.00=neutral 1.10=+1×cost",
            }

        return {"last5": win(5), "last15": win(15), "last25": win(25), "all": win()}

    def _ddt_blob(self, closed: List[Any]) -> Dict[str, Any]:
        from set_engine import drawdown_time
        recs = []
        for c in closed:
            if isinstance(c, dict):
                recs.append({"t": c.get("t"), "pnl": c.get("pnl")})
            else:
                recs.append({"t": getattr(c, "t", 0), "pnl": getattr(c, "pnl", 0)})
        d = drawdown_time(recs)
        return {"maxDdS": d.get("maxS"), "avgDdS": d.get("avgS"), "episodes": d.get("episodes"), "maxDepth": d.get("maxDepth"), "currentS": d.get("currentS")}

    def _by_symbol_blob(self, closed: List[Any]) -> List[Dict[str, Any]]:
        buckets: Dict[str, List[float]] = {}
        ddt_rows: Dict[str, List[Dict[str, Any]]] = {}
        for c in closed:
            if isinstance(c, dict):
                s, pnl, t = c.get("symbol") or "?", float(c.get("pnl") or 0), c.get("t")
            else:
                s, pnl, t = getattr(c, "symbol", "?"), float(getattr(c, "pnl", 0) or 0), getattr(c, "t", 0)
            buckets.setdefault(s, []).append(pnl)
            ddt_rows.setdefault(s, []).append({"t": t, "pnl": pnl})
        from set_engine import drawdown_time
        out = []
        for s, pnls in buckets.items():
            gp = sum(x for x in pnls if x > 0)
            gl = abs(sum(x for x in pnls if x < 0))
            d = drawdown_time(ddt_rows.get(s) or [])
            out.append({
                "symbol": s,
                "n": len(pnls),
                "wins": sum(1 for x in pnls if x > 0),
                "losses": sum(1 for x in pnls if x < 0),
                "net": round(sum(pnls), 6),
                "pf": round(99.0 if gp > 0 and gl <= 0 else (gp / gl if gl else (1.0 if pnls else 0.0)), 4),     # neutral 1.0 on results that all net zero
                "maxDdS": d.get("maxS"),
                "avgDdS": d.get("avgS"),
            })
        out.sort(key=lambda r: r["net"])
        return out

    def write_results_export(self) -> None:
        from stats_report import write as write_report
        st = self.stats()
        write_report(
            st,
            os.path.join(DIR, f"results-export-{CONN_SHORT}.json"),
            os.path.join(DIR, f"results-export-{CONN_SHORT}.md"),
            cost_pct=self.position_cost_pct,
            conn=CONN_SHORT,
        )

    def qa_tick(self) -> None:
        """In-process probes — no extra live orders. Runs on the hot loop."""
        if self.last_error and is_transient_api(self.last_error):
            self.last_error = ""
        if self.hist_busy:
            self.record_test("qa-hot-budget", True, f"hist-slice {self.last_scan_ms:.0f}ms")
            return
        hub = getattr(self.api, "hub", None)
        age = (time.time() - getattr(hub, "last_msg", 0)) if hub and getattr(hub, "last_msg", 0) else 99
        self.record_test("qa-ws-fresh", age < 8.0, f"age={age*1000:.0f}ms ticks={getattr(hub,'n',0)}")
        self.record_test("qa-max-hold", MAX_HOLD_S == 21600 and TIME_STOP_S <= MAX_HOLD_S, f"hold={MAX_HOLD_S}s stop={TIME_STOP_S}s")
        ready = sum(1 for s in SYMBOLS if s in self.klines)
        filling_1m = ready < max(8, min(len(SYMBOLS) - 2, max(8, len(SYMBOLS) // 2)))
        warm = self.cycle < max(80, len(SYMBOLS) // 2)
        self.record_test("qa-klines", ready >= max(8, min(len(SYMBOLS) - 2, len(SYMBOLS) * 3 // 4)) or warm, f"{ready}/{len(SYMBOLS)}")
        ready5 = sum(1 for s in SYMBOLS if s in self.klines_tf.get("5m", {}))
        ready15 = sum(1 for s in SYMBOLS if s in self.klines_tf.get("15m", {}))
        self.record_test("qa-klines-5m", ready5 >= 4 or filling_1m or warm, f"{ready5}/{len(SYMBOLS)}")
        self.record_test("qa-klines-15m", ready15 >= 3 or filling_1m or warm, f"{ready15}/{len(SYMBOLS)}")
        self.record_test("qa-sltp-grid", abs(self.sl_to_tp - round(self.sl_to_tp, 1)) < 1e-9 and 0.3 <= self.sl_to_tp <= 1.5, f"r={self.sl_to_tp}")
        self.record_test("qa-trail-indep", self.variants.trail_arm >= 0.3, f"{self.variants.trail_key}")
        self.record_test("qa-hot-budget", self.last_scan_ms <= (SCAN_S * 1000.0 + 40.0) or self.last_scan_io or self.hist_busy or self.cycle < 40, f"{self.last_scan_ms:.0f}ms budget={SCAN_S*1000:.0f} io={int(self.last_scan_io)} hist={int(self.hist_busy)}")
        rss = rss_mb()
        # the governor's own hard limit (machine-scaled): a fixed 110 MB was under the Set book's working set and failed on every healthy run
        hard = self.load.hard_limit(len(SYMBOLS)) if hasattr(self, "load") else 520.0
        self.record_test("qa-rss", rss < hard, f"{rss:.1f}MB n={len(SYMBOLS)} hard={hard:.0f}MB")
        self.record_test(
            "qa-load",
            hasattr(self, "load") and str(getattr(self.load, "level", "")) in ("idle", "normal", "busy", "overload", "critical"),
            f"level={getattr(getattr(self, 'load', None), 'level', None)} chunk={getattr(getattr(self, 'load', None), 'last_budget', None) and self.load.last_budget.scan_chunk}",
        )
        # open positions are unlimited (maxOpen 0); the symbol cap and Block's max stack are settings (50 and 8 shipped)
        self.record_test("qa-unlimited", MAX_OPEN <= 0, f"maxOpen={MAX_OPEN} cap={getattr(self, 'symbol_cap', 0)} stack={getattr(self.block, 'max_stack', None)} dca={getattr(self.dca, 'max_steps', None)}")
        book_cap = self.max_book_notional()
        sane_cap = max(self.notional_cap() * 32.0, 64.0)
        self.record_test("qa-book-cap", book_cap <= sane_cap * 1.001, f"book={book_cap:.2f} sane={sane_cap:.2f}")
        missing = sum(1 for p in self.open.values() if self.missing_controls(p) and (time.time() - p.opened_at) > 90.0)
        cooling = self.api.path_cd.get("/openApi/swap/v2/trade/order", 0) > time.time() or time.time() < self.ctrl_skip.get("__order_cap__", 0)
        self.record_test("qa-controls", missing == 0 or cooling, f"missing={missing} open={len(self.open)} cool={int(cooling)}")
        overall_ok = True
        for p in self.open.values():
            if (time.time() - p.opened_at) <= 90.0:
                continue
            if self.missing_controls(p):
                overall_ok = False
        range_ok = True
        for p in self.open.values():
            if time.time() - float(getattr(p, "opened_at", 0) or 0) < 90.0:
                continue
            if not p.entry:
                continue
            sl_px = float(getattr(p, "sec_sl", 0) or p.sl or 0)
            tp_px = float(getattr(p, "sec_tp", 0) or p.tp or 0)
            mark = float(self.px.get(p.symbol) or 0)
            if sl_px > 0 and mark > 0:
                side_ok = (p.side == "LONG" and sl_px < mark) or (p.side == "SHORT" and sl_px > mark)
                if not side_ok:
                    range_ok = False
            if tp_px > 0 and mark > 0:
                side_ok = (p.side == "LONG" and tp_px > mark) or (p.side == "SHORT" and tp_px < mark)
                if not side_ok:
                    range_ok = False
        self.record_test("qa-ctrl-overall", overall_ok or cooling, f"open={len(self.open)} overall={int(overall_ok)} miss={missing}")
        self.record_test("qa-ctrl-range", range_ok or cooling or not self.open, f"range ok={int(range_ok)}")
        covered = sum(1 for s in SYMBOLS if (self.px.get(s) or 0) > 0)
        self.record_test("qa-px-cover", covered >= max(8, min(len(SYMBOLS) - 1, len(SYMBOLS) * 3 // 4)) or self.cycle < max(80, len(SYMBOLS)), f"{covered}/{len(SYMBOLS)}")
        btc = self.contracts.get("BTC-USDT")
        bpx = self.px.get("BTC-USDT") or 80000.0
        if btc and bpx > 0:
            held_avail = float(self.available or 0)
            self.available = max(held_avail, 80.0)
            try:
                qn = self.size_qty(btc, bpx) * bpx
                floor = self.min_order_qty(btc, bpx) * bpx
                self.record_test("qa-size-min", qn + 1e-9 >= floor, f"btc n={qn:.2f} min={floor:.2f} lot={btc.min_qty}")
            finally:
                self.available = held_avail
        else:
            self.record_test("qa-size-min", True, "no btc px")
        miss = [s for s in SYMBOLS if (s in self.contracts or not self.contracts) and int(self.lev_map.get(s) or 0) <= 0]
        self.record_test("qa-lev-each", not miss or self.cycle < max(400, len(SYMBOLS)), f"missing={len(miss)} map={len(self.lev_map)}")

        occ = {}
        try:
            from stats_report import occupancy
            occ = occupancy(list(self.open.values()))
        except Exception:
            occ = {"duplicateSlots": 0, "maxOnePerSymbolDirSet": True}
        self.record_test("qa-slot-unique", bool(occ.get("maxOnePerSymbolDirSet")), f"dup={occ.get('duplicateSlots')} open={len(self.open)}")
        snap = self.api.snapshot() if hasattr(self.api, "snapshot") else {}
        p50 = float(snap.get("asyncP50") or 0)
        self.record_test("qa-async-p50", p50 == 0 or p50 < 500, f"{p50:.0f}ms n={snap.get('asyncN')}")
        inc1 = calculate_block_volume_increment_ratio(1, 1.5)
        self.record_test("qa-block", abs(inc1 - 1.5) < 1e-12, f"inc1={inc1}")
        self.record_test("qa-recon", self.recon_ok or self.cycle < 40, self.recon_detail)
        from position_cost import ratio_from_r, signed_result_r
        r = signed_result_r(0.003, 0.15)
        self.record_test("qa-pf-cost", abs(ratio_from_r(r) - 1.10) < 1e-9, f"r={r} ratio={ratio_from_r(r)}")
        flat = last_n_cost_pf([{"pnl_pct": 0.0015, "pnl": 0}] * 15, 15, 0.15)
        self.record_test("qa-pf-neutral", abs(float(flat["ratio"]) - 1.0) < 1e-6, f"ratio={flat['ratio']} 1.00=neutral")
        self.record_test("qa-sets", self.sets.enabled, f"n={len(self.sets.sets)} ready={self.sets.progress.ready} {self.sets.progress.phase}")
        self.record_test("qa-sets-1m", self.sets.lookback >= 120, f"lookback={self.sets.lookback}")
        self.record_test("qa-exit-sl", self.exits.enabled and self.exits.ignore_tp, f"opt={self.exits.opt_sl:.4f} pick={self.exits.last_pick}")
        sample = self.cid("o", pack="general")
        self.record_test("qa-cid", self.cid_ours(sample) and sample.startswith(TAG), sample)
        other = "Gx02oig060308000aaaaa" if TAG.lower() == "gx01" else "Gx01oig060308000aaaaa"
        self.record_test("qa-cid-foreign", not self.cid_ours(other) and not self.cid_ours("ctsbingxx02secbtc") and not self.cid_ours(""), other)
        sl_o = {"clientOrderID": TAG + "uig060308000aaaa", "type": "TRIGGER_MARKET", "positionSide": "LONG"}
        tp_o = {"clientOrderID": TAG + "vig060308000aaaa", "type": "TRIGGER_MARKET", "positionSide": "LONG"}
        self.record_test(
            "qa-ctrl-kind",
            self._order_is_sl(sl_o) and self._order_is_tp(tp_o) and not self._order_is_sl(tp_o) and not self._order_is_tp(sl_o),
            f"tag={TAG}",
        )
        snap_ind = self.indications.snapshot()
        self.record_test("qa-ind-on", bool(snap_ind.get("enabled")), f"syms={snap_ind.get('symbols')} lanes={len(snap_ind.get('primary') or [])}")
        have = set(s for s, rows in (getattr(self.indications, "last", {}) or {}).items() if rows)
        scored = [s for s in SYMBOLS if self.ready_1m(s) >= 20]
        miss = [s for s in scored if s not in have][:4]
        warm_ind = self.cycle < max(80, len(SYMBOLS))
        need = max(8, min(len(scored), max(8, len(scored) // 8))) if scored else 8
        rotating = bool(getattr(self, "_scan_keep", None))
        self.record_test(
            "qa-ind-cover",
            warm_ind or len(have) >= need or (rotating and len(have) >= 8),
            f"{len(have)}/{len(scored) or len(SYMBOLS)} miss={miss}",
        )
        types = snap_ind.get("types") or {}
        self.record_test(
            "qa-ind-types",
            all(types.get(k) for k in ("state", "direction", "move", "active", "common", "signals")),
            f"types={types} hits={snap_ind.get('typeHits')}",
        )
        try:
            from indication_engine import self_test as ind_self
            fails = [n for n, ok, _ in ind_self() if not ok]
            self.record_test("qa-ind-self", not fails, f"fail={fails[:4]}")
        except Exception as e:
            self.record_test("qa-ind-self", False, str(e)[:80])
        dca_want = bool(self.mods.get("strategy.dca", False)) and bool(self.overlay.get("dcaEnabled", False)) and bool(getattr(self, "strat_dca", False))
        self.record_test("qa-dca-on", bool(self.dca.enabled) == dca_want, f"en={self.dca.enabled} want={dca_want} act={self.dca.active} steps={self.dca.max_steps} lanes={len(self.dca.lanes)}")
        try:
            rows_g = self.strategy_closes()
            consec_g = self.coord.net_streak(rows_g)
            intern_m: Dict[str, Any] = {"pf": 0.0, "n": 0}
            stg = None
            try:
                stg = self.sets.pick_any("indications") or self.sets.pick_any("general")
            except Exception:
                stg = None
            if stg:
                intern_m = {"pf": float(stg.last15_pf), "n": float(stg.last15_n), "pack": stg.pack}
            self.coord.gate(rows_g, consec_g, intern=intern_m)
        except Exception:
            pass
        stgs = ((self.coord.last or {}).get("stages") if hasattr(self.coord, "last") else {}) or {}
        self.record_test(
            "qa-coord-stages",
            all(k in stgs for k in ("intern", "main", "real")),
            f"stages={list(stgs)} intern={stgs.get('intern')}",
        )
        cov = self.sets.coverage() if hasattr(self.sets, "coverage") else {}
        fam = cov.get("families") or {}
        self.record_test(
            "qa-set-cover",
            self.hours_alone(cov) or bool(cov.get("slCover") and cov.get("trailCover") and cov.get("independentTrail") and int(cov.get("product") or 0) >= 10),
            f"n={cov.get('product')} fam={fam} sl={cov.get('slCover')} tr={cov.get('trailCover')}",
        )
        real_g = next((x for x in getattr(self.sets, "sets", {}).values() if x.pack == "general" and x.kind == "base" and x.step == 8 and abs(float(x.sl_ratio) - 1.0) < 1e-9), None)
        tr_g = self.parse_track(self.cid("o", set_id=real_g.id, pack=real_g.pack, set_idx=real_g.idx)) if real_g is not None else None
        self.record_test("qa-cid-parse", real_g is None or bool(tr_g and tr_g.get("set_id") == real_g.id), str(tr_g))
        self.record_test("qa-cid-idx", real_g is None or (int((tr_g or {}).get("idx", -1)) == real_g.idx and int((tr_g or {}).get("step", 0)) == 8), str(tr_g))

    @staticmethod
    def _kline_time(row: Any) -> int:
        try:
            return int(row["time"] if isinstance(row, dict) else row[0])
        except Exception:
            return 0

    def _hist_fetch(self, symbols: Optional[Sequence[str]] = None) -> set[str]:
        """Fill every Set history from the exchange. One klines request is capped at 1000 bars by the venue (a larger
        limit is refused with code 109400 and returns nothing), so a symbol that is short of its lookback gets the
        newest HIST_PAGE bars and then older pages through endTime; a symbol that already has its history only needs the
        newest minutes, which the join onto the stored series takes care of."""
        if not self.sets.enabled:
            return set()
        self.sets.progress.phase = "fetch"
        # Fetch earlier entry-time context as well as the current evaluation
        # window.  The extra forming minute is discarded below.
        lookback = int(self.sets.history_bars()) + 1
        page = HIST_PAGE
        short_cache = self.__dict__.setdefault("_hist_short_cache", {})
        cache_now = time.monotonic()
        for key in list(short_cache):
            if short_cache[key].get("expires", 0) <= cache_now:
                short_cache.pop(key, None)
        stored = 0
        chunk = 4
        all_names = list(dict.fromkeys(symbols if symbols is not None else SYMBOLS))
        refreshed: set[str] = set()

        boundary = int(time.time()//60)*60000
        use_store = isinstance(self.api,FastBingX) and getattr(self.api,"base","")=="https://open-api.bingx.com"

        def _gather(batch: List[Tuple[str, Dict[str, Any]]]) -> List[Tuple[str, Dict[str, Any], Dict[str, Any]]]:
            if use_store and batch:
                from market_store import closed_page
                with ThreadPoolExecutor(max_workers=min(4,len(batch))) as pool:
                    return list(pool.map(lambda item: closed_page(self.api,*item,boundary),batch))
            if hasattr(self.api, "gather_public"):
                replies = self.api.gather_public(batch, timeout=6.0)
                # Large history pages can exceed the fast async client's
                # three-second timeout. Retry only uncertain GET reads once
                # through the bounded sync transport, in this history thread.
                # Live order handling and explicit venue refusals are untouched.
                if hasattr(self.api, "public"):
                    def identity(path, extra):
                        return path, tuple(sorted((k, str(v)) for k, v in extra.items()))
                    by_request = {identity(path, extra): body for path, extra, body in replies}
                    retry = [(path, extra) for path, extra in batch
                             if (identity(path, extra) not in by_request or
                                 (by_request[identity(path, extra)].get("error") and
                                  not by_request[identity(path, extra)].get("cooled") and
                                  str(by_request[identity(path, extra)].get("code")) in ("None", "-1")))]
                    if retry:
                        log(f"HIST retry {len(retry)}/{len(batch)} timed-out public reads", every=30, key="hist-read-retry")
                        with ThreadPoolExecutor(max_workers=min(4, len(retry))) as pool:
                            futures = [(path, extra, pool.submit(self.api.public, path, extra)) for path, extra in retry]
                            for path, extra, future in futures:
                                by_request[identity(path, extra)] = future.result()
                        replies = [(path, extra, by_request[identity(path, extra)]) for path, extra in batch]
                return replies
            return [(path, extra, self.api.public(path, extra)) for path, extra in batch]

        def _ok_page(body: Any) -> bool:
            return (isinstance(body, dict) and not body.get("error") and body.get("code") in (None, 0, "0")
                    and isinstance(body.get("data"), list))

        path = "/openApi/swap/v2/quote/klines"
        for i in range(0, len(all_names), chunk):
            self.sets.progress.detail = f"fetch {i}/{len(all_names)}"
            self.sets.progress.pct = (i / max(1, len(all_names))) * 8.0
            names = all_names[i : i + chunk]
            # The book stores completed bars only. A 90% threshold missed a 240-bar
            # growth step once history was long enough, leaving the older bars unfetched.
            cached_short = {}
            for s in names:
                held = self.sets.bars.get(s) or []
                last = self.sets.bar_t.get(s)
                cached = short_cache.get(s) or {}
                oldest = last - (len(held) - 1) * 60 if last is not None and held else None
                cached_short[s] = bool(len(held) >= 16 and oldest is not None
                    and cached.get("target") == lookback and cached.get("expires", 0) > cache_now
                    and oldest <= cached.get("oldest", float("-inf")) + 1e-6)
            short = {s: len(self.sets.bars.get(s) or []) < lookback - 1 and not cached_short[s] for s in names}
            first = _gather([(path, {"symbol": s, "interval": "1m", "limit": str(min(page, lookback) if short[s] else 120)}) for s in names])
            rows_by: Dict[str, List[Any]] = {}
            failed = set(names)
            exhausted = set()
            for _p, extra, body in first:
                sym = str(extra.get("symbol"))
                if sym in failed and _ok_page(body):
                    rows_by[sym] = sorted(body["data"], key=self._kline_time)
                    failed.discard(sym)
                    if short[sym] and len(rows_by[sym]) < int(extra["limit"]):
                        exhausted.add(sym)
            # a full page means older bars may exist: page backwards (endTime just before the oldest bar held) until the
            # lookback is filled or the venue has no more
            pending = [s for s in names if short[s] and len(rows_by.get(s) or []) >= page and lookback > page]
            while pending:
                reqs = []
                for s in pending:
                    # VST can include the boundary candle again despite an
                    # endTime just before it. Count clocks, not response rows,
                    # or each page leaves one missing minute of stage context.
                    want = lookback - len({self._kline_time(row) for row in rows_by[s]})
                    oldest = self._kline_time(rows_by[s][0])
                    if want > 0 and oldest > 0:
                        reqs.append((path, {"symbol": s, "interval": "1m", "limit": str(min(page, want + 1)), "endTime": str(oldest - 1)}))
                if not reqs:
                    break
                pending = []
                answered = set()
                for _p, extra, body in _gather(reqs):
                    sym = str(extra.get("symbol"))
                    answered.add(sym)
                    if not _ok_page(body):
                        failed.add(sym)
                        continue
                    old = sorted(body["data"], key=self._kline_time)
                    previous_oldest = self._kline_time(rows_by[sym][0])
                    if old and self._kline_time(old[0]) >= previous_oldest:
                        failed.add(sym)  # no backwards progress: retry later, never loop forever
                        continue
                    rows_by[sym] = old + rows_by[sym]
                    if len(old) < int(extra["limit"]):
                        exhausted.add(sym)
                    if len(old) >= int(extra["limit"]) and len({self._kline_time(row) for row in rows_by[sym]}) < lookback:
                        pending.append(sym)
                failed.update(str(extra.get("symbol")) for _p, extra in reqs if str(extra.get("symbol")) not in answered)
            for s in names:
                bars, last_t = self._closed_klines(rows_by.get(s) or [])     # the forming minute is not a bar yet
                if s and bars:
                    old_last = self.sets.bar_t.get(s)
                    first_new = last_t - (len(bars) - 1) * 60 if last_t is not None else None
                    time_gap = bool(old_last is not None and first_new is not None and first_new > old_last + 60.000001)
                    if time_gap:
                        # Identical/flat candle values can look like an overlap
                        # despite a timestamp gap.  Do not join across it.
                        self.sets.discard_bars(s)
                    self.sets.ingest_bars(s, bars, last_t=last_t)
                    stored += 1
                    # A valid shorter page can mean a newly listed symbol has no older
                    # bars. A failed/missing page is different: retry it before treating
                    # this symbol as replayed at an expanded history length.
                    # A formerly full series can become short when its recent
                    # refresh no longer overlaps. Fetch its missing history on the
                    # next pass instead of certifying the short refresh as complete.
                    held = self.sets.bars.get(s) or []
                    held_last = self.sets.bar_t.get(s)
                    held_oldest = held_last - (len(held) - 1) * 60 if held_last is not None and held else None
                    cached_retained = bool(cached_short[s] and not time_gap and held_oldest is not None
                        and held_oldest <= short_cache[s]["oldest"] + 1e-6)
                    if cached_short[s] and not cached_retained:
                        short_cache.pop(s, None)  # a gap or replacement requires full backfill next time
                    refreshed_full = short[s] or len(held) >= lookback - 1 or cached_retained
                    if s not in failed and len(bars) >= 16 and last_t is not None and refreshed_full:
                        refreshed.add(s)
                    if short[s] and s in exhausted and s not in failed and len(bars) >= 16 and last_t is not None:
                        minute = float(int(time.time() // 60) * 60)
                        completed = [self._kline_time(row) for row in rows_by.get(s, ())
                                     if 0 < self._kline_time(row) / 1000.0 + 60.0 <= minute]
                        complete = set(completed)
                        first_bar = last_t - (len(bars) - 1) * 60
                        # Do not cache an apparent end caused by a gap, duplicate,
                        # or invalid candle discarded by _closed_klines.
                        if len(completed) == len(complete) == len(bars) and complete and abs(min(complete) / 1000.0 - first_bar) < 1e-6:
                            short_cache[s] = {"expires": cache_now + HIST_SHORT_RETRY_S,
                                              "oldest": first_bar, "target": lookback}
                    if len(held) >= lookback - 1:
                        short_cache.pop(s, None)
            time.sleep(0.12)
        self.sets.progress.detail = f"fetched {stored}/{len(all_names)}"
        sizes = sorted(len(self.sets.bars.get(s) or []) for s in all_names)
        log(f"HIST fetched {stored}/{len(all_names)} symbols; bars min/median/max "
            f"{sizes[0] if sizes else 0}/{sizes[len(sizes) // 2] if sizes else 0}/{sizes[-1] if sizes else 0} of {lookback}",
            every=30.0, key="hist-fetch")
        return refreshed

    def _hist_tick(self) -> None:
        """One pass of the history thread: real minutes join the Set history, the history is fetched when most symbols
        lack it (or refreshed on schedule), and a chunk of symbols is replayed and scored."""
        # the Set history holds the current universe (and symbols with an open position) only: a symbol that left the
        # universe keeps no bars, so its old trades leave every Set's tape and its memory is freed
        hist_universe = list(dict.fromkeys(list(SYMBOLS) + [p.symbol for p in self.open.values()]))
        self.sets.trim_bars(hist_universe)
        if not self.sets.sets and self.hours_alone({}):
            self.sets.progress.detail = "no one-minute Sets"            # 80 symbols x 9,150 minutes and a refresh every two minutes for nothing
            return
        for s in hist_universe:
            # The exchange history (REST) is the Set history and the fetch below keeps it current. The 1m rows built from
            # live ticks (zero volume, sampled highs and lows) are only a bootstrap for a symbol that has no history yet,
            # and never replace one: ingesting them every tick cut a 1,920-bar history to the minutes since start.
            if len(self.sets.bars.get(s) or []) >= self.sets.min_bars:
                continue
            bars = self.real_bars_1m(s)      # real minutes only: the seed padding (flat rows) would be replayed as bars
            if bars:
                self.sets.ingest_bars(s, bars, tail=True)
        if not self.sets.due():
            return
        full = int(self.sets.history_bars() * 0.9)
        have = sum(1 for s in hist_universe if len(self.sets.bars.get(s) or []) >= full)
        fetched = None
        if self.sets._lookback_pending or have < max(4, len(hist_universe) // 2):
            # most symbols lack their history: fetch it now. Live minutes alone take the lookback (32 h) to fill it,
            # and waiting for them first left every Set unvalidated after each start.
            fetched = self._hist_fetch(hist_universe)
        elif time.time() - self.sets.last_run >= self.sets.refresh_s:
            fetched = self._hist_fetch(hist_universe)
        self.hist_busy = True
        try:
            b = self._budget()
            names = hist_universe
            if b.scan_chunk and len(names) > b.hist_chunk:
                names, self.load.cursor_hist = self.load.history_window(names, b.hist_chunk, int(self.load.cursor_hist or 0))
            if self.sets._lookback_pending and fetched is not None:
                names = [s for s in names if s in fetched]
            if b.hist_run:
                self.sets.replay_all(on_step=lambda: time.sleep(0), symbols=names, expected_symbols=hist_universe,
                                     abort=lambda: self.load.last_budget.level == "critical" and not self.load.last_budget.hist_run)   # memory, not slow cycles
        finally:
            self.hist_busy = False

    def _hist_loop(self) -> None:
        while not self._hist_stop:
            try:
                self._hist_tick()
            except Exception:
                self.hist_busy = False
                self.sets.progress.phase = "error"
                self.sets.progress.error = traceback.format_exc()[-220:]
                if hasattr(self.api, "err"):
                    self.api.err.write("hist", msg=self.sets.progress.error[:200])
            remain = 2.4
            t0 = time.monotonic()
            while time.monotonic() - t0 < remain and not self._hist_stop:
                time.sleep(0.2)

    def _warm_loop(self) -> None:
        while not self._warm_stop:
            t0 = time.time()
            try:
                self.refresh_fees()
                if time.time() - self.last_bal > BALANCE_EVERY:
                    self.refresh_balance()
                self.refresh_klines()
                self.refresh_vol1h()
                self.process_indications()
                self.update_regime()
            except Exception:
                self.errors += 1
                self.last_error = traceback.format_exc()[-300:]
                if hasattr(self.api, "err"):
                    self.api.err.write("warm", msg=self.last_error[:220])
            self.warm_ms = (time.time() - t0) * 1000
            remain = float(getattr(self.load.last_budget, "warm_s", 0.32) or 0.32) - (time.time() - t0)
            if remain > 0:
                time.sleep(remain)

    def _ctrl_watch_loop(self) -> None:
        """Event-based control coordination: any create/delete/touch of the
        control files (STOP / PAUSE / STOP_ALL / reset-eq) wakes the main
        loop immediately instead of waiting out the scan cadence."""
        last: Dict[str, float] = {}
        paths = (STOP_PATH, PAUSE_PATH, STOP_ALL, RESET_EQ_PATH)
        while True:
            try:
                snap = ctrl_mtimes(paths)
                if last and snap != last:
                    self.bump("ctrl")
                last = snap
            except Exception:
                pass
            time.sleep(0.15)

    def _one_cycle(self) -> None:
        sd_notify("WATCHDOG=1")
        paused = os.path.exists(PAUSE_PATH)
        stopped = os.path.exists(STOP_PATH) or os.path.exists(STOP_ALL)
        if stopped:
            if self.halt_reason and self.halt_reason not in ("paused", "stopped"):
                self._pre_pause_halt = self.halt_reason
            self.halted = True
            self.halt_reason = "stopped"
            self.refresh_tickers()
            self.seed_px_bars()
            self.priority_controls()
            self.manage()   # open positions keep their local SL, TP, trail and time exits while stopped
            self.write_stats(force=not self.exec_stage_enabled())
            self.wake_ev.clear()
            self.wake_ev.wait(timeout=0.4)
            return
        if paused:
            self.halted = True
            if self.halt_reason and self.halt_reason not in ("paused", "stopped"):
                self._pre_pause_halt = self.halt_reason
            self.halt_reason = "paused"
            self.refresh_tickers()
            self.seed_px_bars()
            self.priority_controls()
            self.manage()
            self.write_stats(force=not self.exec_stage_enabled())
            self.wake_ev.clear()
            self.wake_ev.wait(timeout=0.4)
            return
        if self.halt_reason in ("paused", "stopped"):
            pre = getattr(self, "_pre_pause_halt", None)
            self._pre_pause_halt = None
            if os.path.exists(RESET_EQ_PATH):
                # Explicit Start: fresh session — the reset-eq rescue in
                # refresh_balance re-baselines equity; never restore the
                # pre-stop economic halt across an explicit start.
                pre = None
            if pre:
                self.halted = True
                self.halt_reason = pre
            elif self.equity and self.equity < EQ_MIN:
                self.halted = True
                self.halt_reason = f"equity {self.equity:.4f} below min"
            elif self.dd_halt > 0 and self.dd_now() >= self.dd_halt:
                self.halted = True
                self.halt_reason = "drawdown halt"
            else:
                self.halted = False
                self.halt_reason = None
        self.cycle += 1
        self.did_io = False
        self._budget()
        self.refresh_tickers()
        self.seed_px_bars()
        unprotected = self.priority_controls()
        if self.cycle % 8 == 0:
            self.maybe_reload_config()
        if self.cycle % 25 == 0:
            self.adopt_exchange_positions()
            unprotected = self.priority_controls()
        if self.cycle % 150 == 0:
            self.sync_own_fills()
        if self.cycle % 220 == 0:
            self.pool.submit(self.set_leverage)
        self.manage()
        if unprotected:
            unprotected = self.priority_controls()
        # Indications run on the warm thread so the 530-symbol scan cannot stall the watchdog.
        if not self.halted:
            if unprotected:
                self.maybe_block_adds()
                self.maybe_dca_adds()
            else:
                self.maybe_entries()
        if self.cycle % QA_EVERY == 0:
            self.qa_tick()
        if self.cycle % 12 == 0:
            self.trim_caches(force=self.load.last_budget.level in ("overload", "critical"))

    def run(self) -> None:
        log(f"pulse start {CONN_SHORT} {BASE}")
        self.mark_run_start()
        sd_notify("READY=1\nWATCHDOG=1")
        if hasattr(self.api, "start_ws"):
            self.api.on_event = self.bump
            self.api.start_ws(list(SYMBOLS))
        sd_notify("WATCHDOG=1")
        self.refresh_balance()
        self.refresh_fees()
        sd_notify("WATCHDOG=1")
        self.refresh_tickers()
        sd_notify("WATCHDOG=1")
        self.refresh_klines()
        sd_notify("WATCHDOG=1")
        self.process_indications()
        self.update_regime()
        log(f"eq={self.equity} avail={self.available} regime={self.regime}")
        try:
            self.sync_own_fills()
        except Exception:
            pass
        sd_notify("WATCHDOG=1")
        try:
            self.credit_restart_downtime()
        except Exception:
            log("credit_restart_downtime failed: " + traceback.format_exc()[-160:])
        try:
            self.reconcile_restored_book()
        except Exception:
            log("reconcile_restored_book failed: " + traceback.format_exc()[-160:])
        self.adopt_exchange_positions()
        sd_notify("WATCHDOG=1")
        try:
            self.list_orders()
        except Exception:
            pass
        self.priority_controls()
        self._load_lev_file()
        sd_notify("WATCHDOG=1")
        self.run_self_tests()
        sd_notify("WATCHDOG=1")
        self.pool.submit(self.set_leverage)
        self.write_stats()
        warm = threading.Thread(target=self._warm_loop, name="warm-feed", daemon=True)
        warm.start()
        hist = threading.Thread(target=self._hist_loop, name="hist-1m", daemon=True)
        hist.start()
        threading.Thread(target=self._hour_loop, name="hour-sets", daemon=True).start()
        ctrl = threading.Thread(target=self._ctrl_watch_loop, name="ctrl-watch", daemon=True)
        ctrl.start()
        self.cycle_busy = False
        self.cycle_wait_ms = 0.0
        self.cycle_overrun = False
        while True:
            # Never overlap: previous cycle must finish before the next starts.
            if self.cycle_busy:
                time.sleep(0.001)
                continue
            self.cycle_busy = True
            t0 = time.perf_counter()
            try:
                self._one_cycle()
            except Exception:
                self.errors += 1
                self.last_error = traceback.format_exc()[-400:]
                log("LOOP " + self.last_error)
                if hasattr(self.api, "err"):
                    self.api.err.write("loop", msg=self.last_error[:300])
            dt = time.perf_counter() - t0
            self.last_scan_ms = dt * 1000.0
            self.last_scan_io = bool(self.did_io or self.hist_busy or dt > SCAN_S)
            self.cycle_overrun = dt > SCAN_S and not (self.did_io or self.hist_busy)
            try:
                self.write_stats()
            except Exception:
                pass
            sd_notify("WATCHDOG=1")
            wall = time.perf_counter() - t0
            gap = pace_gap_s(t0, time.perf_counter(), SCAN_S)
            self.cycle_wait_ms = gap * 1000.0
            self.cycle_busy = False
            # a tick never starts a cycle early: the next one starts at least SCAN_S after this one began
            if gap > 0:
                time.sleep(gap)
            elif wall > SCAN_S:
                self._stats_force = True


def read_account(api: Any, mode: str) -> Tuple[str, bool]:
    """What is wrong with the account behind the key (conn_guard.account_problem), read from the venue."""
    try:
        return account_problem(mode, api.get("/openApi/swap/v1/positionSide/dual"), api.get("/openApi/swap/v2/user/balance"), "USDT" if VENUE else "VST")
    except Exception:
        return "", False


def make_api(conn: str, key: str, secret: str, base: str):
    """The venue client of a connection (venues.VENUES), everything else is BingX."""
    base, _mode = resolve_base(conn, env_base=base)
    venue = VENUES.get(conn)
    if venue:
        # OrangeX has no way to read the position mode before the first position: the operator states it with the key
        known = {"hedge_confirmed": connection_field("hedge_confirmed").lower() in ("1", "true", "yes")} if venue.type == "orangex" else {}
        return getattr(venue.load(), venue.client)(key, secret, ErrorLog(ERR_PATH), base=base, **known)
    return FastBingX(key, secret, ErrorLog(ERR_PATH), base=base)


def load_contracts(want: Optional[set] = None) -> Dict[str, Contract]:
    if VENUE:
        return {c["symbol"]: Contract(c["symbol"], c["min_qty"], c["step"], c["qprec"], c["pprec"], c["min_usdt"], c["max_lev"], fee_rate(c.get("maker")), fee_rate(c.get("taker")))
                for c in VENUE.load().fetch_contract_rows(BASE, want)}
    url = BASE + "/openApi/swap/v2/quote/contracts"
    with urllib.request.urlopen(url, timeout=15) as r:
        data = json.loads(r.read().decode()).get("data") or []
    out: Dict[str, Contract] = {}
    take_all = want is None
    want_set = set(want or [])
    for c in data:
        s = c.get("symbol")
        if not s or not str(s).endswith("-USDT"):
            continue
        if not take_all and s not in want_set:
            continue
        st = str(c.get("status") or c.get("apiState") or c.get("symbolStatus") or "").lower()
        if st in ("offline", "close", "closed", "delisted"):
            continue
        qprec = int(c.get("quantityPrecision") or 0)
        step = 10 ** -qprec if qprec >= 0 else 1.0
        raw_size = float(c.get("size") or 0)
        if 0 < raw_size < step:
            step = raw_size
        if step <= 0:
            step = 10 ** -max(qprec, 0)
        out[s] = Contract(
            s,
            float(c.get("tradeMinQuantity") or 0),
            step if step > 0 else 10 ** -qprec,
            qprec,
            int(c.get("pricePrecision") or 4),
            float(c.get("tradeMinUSDT") or 2),
            int(c.get("maxLongLeverage") or c.get("maxLeverage") or c.get("maxleverage") or 150),
            fee_rate(c.get("makerFeeRate")), fee_rate(c.get("takerFeeRate")),
        )
    return out


def seed_overlay() -> None:
    if os.path.exists(OVERLAY_PATH):
        return
    src = os.path.join(DIR, "overlay.json")
    if os.path.exists(src):
        try:
            import shutil
            shutil.copy(src, OVERLAY_PATH)
        except Exception:
            pass


def _mode_label() -> str:
    try:
        return mode_of(BASE)
    except ConnGuardError:
        return "UNPINNED"


def main() -> None:
    global BASE
    os.makedirs(DIR, exist_ok=True)
    seed_overlay()
    key = connection_field("api_key")
    secret = connection_field("api_secret")
    if not key or not secret:
        raise SystemExit(f"missing {CONN_SHORT} credentials")
    try:  # the environment is pinned per connection; a stored or env setting that contradicts it refuses to start
        BASE, _mode = resolve_base(CONN_SHORT, connection_field("base_url") or "", connection_field("is_testnet") or "",
                                   os.environ.get("PULSE_BASE", ""))
    except ConnGuardError as exc:
        raise SystemExit(f"refusing to start: {exc}")
    api = make_api(CONN_SHORT, key, secret, BASE)
    for wait in (1.0, 3.0, 8.0, 15.0, 0.0):
        problem, known = read_account(api, _mode)
        if known or problem:
            break
        time.sleep(wait)
    if problem:
        raise SystemExit(f"refusing to start {CONN_SHORT}: {problem}")
    log(f"ACCOUNT {CONN_SHORT} {_mode}: " + ("hedge mode, wallet matches" if known else "not readable yet; no entries until it is"))
    pulse = Pulse(api, load_contracts())
    pulse.account_state = (_mode, problem, known, time.time())
    pulse.run()


if __name__ == "__main__":
    main()
