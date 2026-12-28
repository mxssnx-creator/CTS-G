#!/usr/bin/env python3
"""Serve per-connection stats/config. Lanes run independently; overall aggregates."""
from __future__ import annotations

import hmac
import json
import os
import re
import tempfile
import subprocess
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from position_cost import GATE_MIN_PF_DEFAULT, POSITION_COST_PCT_DEFAULT, last_n_cost_pf
from venues import VENUES
from redis_reads import read_output as redis_read_output, credentials_available

DIR = "/opt/grok-x01-pulse"
STOP_ALL_PATH = os.path.join(DIR, "STOP")
# The sidecar listens on loopback by default. The mutating routes need PULSE_HTTP_TOKEN in X-Pulse-Token: the desk's
# Vite proxy adds it server-side, and a web page cannot read it. Without the token a page could still send a
# text/plain POST to loopback, so the token, not the bind address, is what stops that.
HTTP_HOST = os.environ.get("PULSE_HTTP_HOST", "127.0.0.1")
HTTP_PORT = int(os.environ.get("PULSE_HTTP_PORT", "3015"))
HTTP_TOKEN = os.environ.get("PULSE_HTTP_TOKEN", "")
CORS_ORIGINS = {o.strip() for o in os.environ.get("PULSE_HTTP_CORS_ORIGINS", "").split(",") if o.strip()}
# 0 on hosts without systemd: the unit is not consulted, so "service inactive" never halts the desk. Liveness is
# then the stats-file age check (stats stale after 20 s), which still halts a dead or frozen engine.
HALT_ON_INACTIVE = os.environ.get("PULSE_HALT_ON_INACTIVE", "1") != "0"
MUTATING_PATHS = ("/control.json", "/control", "/config.json", "/config")
CONFIG_LOCK = threading.Lock()   # one config save at a time: load, merge and write as one step

# Display type → redis connection id. Independent processes write stats-{id}.json.
LANES = [
    {"type": "live", "id": "bingx-x01", "label": "Live", "unit": "USDT", "exchange": "BingX"},
    {"type": "vst", "id": "bingx-x02", "label": "VST demo", "unit": "VST", "exchange": "BingX VST"},
]
SLOTS = [
    {"type": "binance", "label": "Binance", "ready": False},
    {"type": "bybit", "label": "Bybit", "ready": False},
    {"type": "pionex", "label": "Pionex", "ready": False},
    {"type": "orangex", "label": "OrangeX", "ready": False},
    {"type": "okx", "label": "OKX", "ready": False},
]
TYPE_TO_ID = {l["type"]: l["id"] for l in LANES}
ID_TO_LANE = {l["id"]: l for l in LANES}


def _extra_lanes() -> list:
    """Bybit, Pionex and OrangeX connections the operator has set up (credential file or an engine stats file in the pulse directory). They are
    their own lanes: selectable and controllable one by one, but never summed into Overall, never started by an Overall
    Start and never revived by the watchdog (a second venue with its own money is started on purpose)."""
    out = []
    for conn, venue in VENUES.items():
        if any(os.path.exists(os.path.join(DIR, f)) for f in (f"cred-{conn}.json", f"stats-{conn}.json")):
            out.append({"type": venue.type, "id": conn, "label": venue.label, "unit": "USDT", "exchange": venue.label})
    return out


EXTRA_LANES = _extra_lanes()
TYPE_TO_ID.update({l["type"]: l["id"] for l in EXTRA_LANES})
ID_TO_LANE.update({l["id"]: l for l in EXTRA_LANES})
for _slot in SLOTS:
    if any(l["type"].startswith(_slot["type"]) for l in EXTRA_LANES):
        _slot["ready"] = True


def _short_err(msg) -> str:
    s = " ".join(str(msg or "").split())
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"please verify our authentication.*", "", s, flags=re.I)
    low = s.lower()
    if "signature" in low:
        return ""
    if "insufficient" in low:
        return ""
    if "cooling" in low or "position not exist" in low:
        return ""
    if "quantity or stopprice" in low or "parameter quantity" in low:
        return ""
    if "order size must be less" in low or "available amount" in low:
        return ""
    if "stop loss price should" in low or "take profit price should" in low:
        return ""
    return s.strip(" ,.")[:120]


DETAIL_KEYS = (
    "coord",
    "pulse",
    "indications",
    "engine",
    "variants",
    "exits",
    "block",
    "dca",
    "api",
    "coverage",
    "klinesTf",
    "tests",
    "signals",
    "prices",
    "regime",
    "cycle",
    "scanMs",
    "rssMb",
    "lastError",
    "activityPerMin",
    "leverage",
    "useMaxLeverage",
    "leverageMap",
    "slPct",
    "tpPct",
    "targetNotional",
    "volumeFactor",
    "sizingVolumeFactor",
    "cts",
    "pfCost",
    "profitFactor",
    "pf",
    "pfNeutral",
    "pfPlus1xCost",
    "pfScale",
)


def parse_val(v: str):
    v = (v or "").strip()
    if not v:
        return v
    if v[0] in "{[":
        try:
            return json.loads(v)
        except Exception:
            pass
    if v in ("true", "false"):
        return v == "true"
    try:
        if "." in v:
            return float(v)
        return int(v)
    except Exception:
        return v


def qs(path: str) -> dict:
    q = parse_qs(urlparse(path).query)
    return {k: (v[0] if v else "") for k, v in q.items()}


def resolve_conn(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw or raw in ("overall", "all"):
        return "overall"
    if raw in TYPE_TO_ID:
        return TYPE_TO_ID[raw]
    return raw.replace("connection:", "")


def overlay_path(conn: str) -> str:
    p = os.path.join(DIR, f"overlay-{conn}.json")
    if os.path.exists(p):
        return p
    return os.path.join(DIR, "overlay.json")


def cts_path(conn: str) -> str:
    return os.path.join(DIR, f"cts-settings-{conn}.json")


def stats_path(conn: str) -> str:
    return os.path.join(DIR, f"stats-{conn}.json")


def slim_for_ui(st: dict) -> dict:
    """Keep switch/UI payloads small: open book + progress, not 500-tile dumps."""
    out = dict(st or {})
    opens = out.get("open") or []
    open_syms = [p.get("symbol") for p in opens if p.get("symbol")]
    px = out.get("prices") or {}
    if isinstance(px, dict):
        out["prices"] = {s: px[s] for s in open_syms if s in px}
    syms = out.get("symbols") or []
    if isinstance(syms, list):
        out["symbolCount"] = out.get("symbolCount") or len(syms)
        keep = list(dict.fromkeys([*open_syms, *syms]))[:64]
        out["symbols"] = keep
    ind = dict(out.get("indications") or {})
    if ind:
        prim = ind.get("primary") or []
        if isinstance(prim, list) and len(prim) > 12:
            ind = dict(ind)
            ind["primary"] = prim[:12]
            out["indications"] = ind
    block = dict(out.get("block") or {})
    if block:
        lanes = block.get("lanes") or []
        if isinstance(lanes, list) and len(lanes) > 8:
            block = dict(block)
            block["laneCount"] = len(lanes)
            block["lanes"] = lanes[:8]
            out["block"] = block
    if isinstance(out.get("signals"), list):
        out["signals"] = out["signals"][:8]
    closed = out.get("closed") or []
    if isinstance(closed, list) and len(closed) > 80:   # the engine keeps 80; counts and windows need them all
        out["closed"] = closed[:80]
    return out


def _cost_pct_of(st: dict) -> float:
    """The PositionCost (percent) a lane's engine runs with, so PF figures here match the engine's own; the library
    default only when the lane reports none."""
    try:
        c = float(((st or {}).get("pfCost") or {}).get("costPct") or 0)
    except (TypeError, ValueError):
        c = 0.0
    return c if c > 0 else POSITION_COST_PCT_DEFAULT


def _sum_or_none(a: dict, b: dict, key: str):
    """The sum of a field over two lanes, or None when either lane does not report it."""
    if key not in a or key not in b or a.get(key) is None or b.get(key) is None:
        return None
    return round(float(a[key]) + float(b[key]), 4)


def stamp_stats(st: dict, conn: str) -> dict:
    lane = ID_TO_LANE.get(conn) or {}
    out = slim_for_ui(st or {})
    out["connection"] = conn
    out["connType"] = lane.get("type") or out.get("connType") or ("vst" if "x02" in conn else "live")
    out["unit"] = lane.get("unit") or out.get("unit")
    out["exchange"] = lane.get("exchange") or out.get("exchange")
    paused = bool(out.get("paused")) or os.path.exists(os.path.join(DIR, f"PAUSE-{conn}"))
    out["paused"] = paused
    if paused:
        out["halted"] = True
        out["running"] = False
        out["haltReason"] = out.get("haltReason") or "paused"
    # Ground truth: STOP file + systemd state beat a stale stats file, so a
    # stopped/crashed desk never keeps showing its last "running" snapshot.
    stopped = os.path.exists(os.path.join(DIR, f"STOP-{conn}")) or os.path.exists(STOP_ALL_PATH)
    state = unit_state(conn)
    out["svcActive"] = state == "active"
    out["statsAgeS"] = round(stats_age(conn), 1)
    if stopped:
        out["halted"] = True
        out["running"] = False
        out["haltReason"] = "stopped"
    if state != "active":
        out["running"] = False
        out["alive"] = False
        out["stale"] = True
        if not out.get("halted"):
            out["halted"] = True
            out["haltReason"] = "service failed" if state == "failed" else "service inactive"
    elif out["statsAgeS"] > 20:
        # a frozen engine is not running: the desk must not show LIVE for a stats file that stopped moving
        out["stale"] = True
        out["running"] = False
        if not out.get("halted"):
            out["halted"] = True
            out["haltReason"] = "stats stale"
    return out


def _touch(path: str) -> None:
    with open(path, "a"):
        pass


def _unlink(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _sysctl(*args: str, timeout: float = 25.0) -> tuple:
    try:
        p = subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=timeout)
        return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()
    except Exception as e:
        return 99, str(e)[:160]


_STATE_CACHE: dict = {}

# Single global control mutex: every start/stop/pause/resume — from the desk
# UI, the API, or the heal watchdog — is fully serialized, so rapid clicking
# or a heal tick can never interleave file ops and systemctl calls. Clicks
# queue and apply in arrival order; the last click always wins because it
# executes last.
CONTROL_LOCK = threading.Lock()


def unit_state(cid: str, fresh: bool = False) -> str:
    """systemd is-active state, cached briefly — the desk polls several times a second."""
    if not HALT_ON_INACTIVE:
        return "active"
    now = time.time()
    hit = _STATE_CACHE.get(cid)
    if not fresh and hit and now - hit[0] < 3.0:
        return hit[1]
    rc, out = _sysctl("is-active", f"grok-pulse@{cid}", timeout=6)
    state = (out.splitlines() or [""])[0].strip() if out else ""
    if state not in ("active", "inactive", "failed", "activating", "deactivating"):
        state = "failed" if rc not in (0,) and state == "" else (state or "unknown")
    _STATE_CACHE[cid] = (now, state)
    return state


def stats_age(conn: str) -> float:
    try:
        return time.time() - os.path.getmtime(stats_path(conn))
    except Exception:
        return 1e9


def apply_control(conn: str, action: str) -> tuple:
    action = (action or "").lower().strip()
    if action not in ("start", "stop", "pause", "resume"):
        return False, "unknown action"
    if conn not in ("", "overall") and conn not in ID_TO_LANE:
        return False, "unknown conn"
    with CONTROL_LOCK:
        return _apply_control_locked(conn, action)


def _apply_control_locked(conn: str, action: str) -> tuple:
    ids = [l["id"] for l in LANES] if conn in ("", "overall") else [conn]
    notes = []
    all_ok = True
    for cid in ids:
        pause = os.path.join(DIR, f"PAUSE-{cid}")
        stop = os.path.join(DIR, f"STOP-{cid}")
        reset_eq = os.path.join(DIR, f"reset-eq-{cid}")
        unit = f"grok-pulse@{cid}"
        if action == "pause":
            _unlink(stop)
            _touch(pause)
            notes.append(f"{cid} paused state={unit_state(cid, fresh=True)}")
        elif action in ("start", "resume"):
            rc, out = _sysctl("start", unit)
            if rc != 0:
                # start-limit-hit after a crash loop blocks start — reset and retry once.
                _sysctl("reset-failed", unit, timeout=8)
                rc, out = _sysctl("start", unit)
            st = unit_state(cid, fresh=True)
            started = rc == 0 and st == "active"
            all_ok = all_ok and started
            if started:
                # Do not release entry halts or reset equity on a failed start.
                # Active is only service acknowledgement, not exchange readiness;
                # the stats view separately checks the engine's fresh heartbeat.
                _touch(reset_eq)
                _unlink(pause)
                _unlink(stop)
            notes.append(f"{cid} start rc={rc} state={st}" + ("" if rc == 0 else f" {out[:80]}"))
        elif action == "stop":
            _unlink(pause)
            # stop only halts new entries (the STOP file). The process keeps managing open positions, so its local
            # SL, TP, trail and time exits keep running. Killing the service left them unmanaged.
            _touch(stop)
            st = unit_state(cid, fresh=True)
            notes.append(f"{cid} stop (entries halted, exits still managed) state={st}")
    if action in ("start", "resume") and all_ok and os.path.exists(STOP_ALL_PATH):
        # Clearing a global halt for one lane must not resume the other lanes.
        # Materialize their equivalent per-lane halt before removing the global one.
        for lane in LANES + EXTRA_LANES:
            if lane["id"] not in ids:
                _touch(os.path.join(DIR, f"STOP-{lane['id']}"))
        _unlink(STOP_ALL_PATH)
    return all_ok, "; ".join(notes)


def load_json(path: str) -> dict:
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_cts(conn: str) -> dict:
    path = cts_path(conn)
    if os.path.exists(path):
        data = load_json(path)
        if data:
            return data
    key = f"settings:connection_settings:{conn}"
    try:
        output = redis_read_output(["HGETALL", key], 5)
        if output is None:
            return {}
        lines = output.splitlines()
    except Exception:   # a hung or missing redis must not hold the request handler
        return {}
    out = {}
    for i in range(0, len(lines) - 1, 2):
        out[lines[i]] = parse_val(lines[i + 1])
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(out, f)
        os.replace(tmp, path)
    except Exception:
        pass
    return out


def load_overlay(conn: str) -> dict:
    return load_json(overlay_path(conn))


def load_stats(conn: str) -> dict:
    return load_json(stats_path(conn))


def _sets_lane(lane: dict, st: dict) -> dict:
    sets = st.get("sets") or {}
    prog = sets.get("progress") or {}
    return {
        "type": lane["type"],
        "id": lane["id"],
        "label": lane["label"],
        "progress": prog,
        "activeCount": sets.get("activeCount") or 0,
        "setCount": sets.get("setCount") or 0,
        "ready": bool(sets.get("ready") or prog.get("ready")),
        "histFills": sets.get("histFills") or 0,
        "running": bool(st.get("running")),
        "halted": bool(st.get("halted")),
    }


def lane_summary(lane: dict) -> dict:
    st = load_stats(lane["id"])
    gp = sum(c.get("pnl") or 0 for c in (st.get("closed") or []) if (c.get("pnl") or 0) > 0)
    gl = abs(sum(c.get("pnl") or 0 for c in (st.get("closed") or []) if (c.get("pnl") or 0) < 0))
    pf_usdt = (gp / gl) if gl > 0 else (99 if gp > 0 else 0)   # gross, on the USDT pnl field: display only
    # the decision PF is cost-based and needs pnl_pct; rows without it are not guessed (None, not 0)
    cost_rows = [c for c in (st.get("closed") or []) if c.get("pnl_pct") is not None]
    pf = last_n_cost_pf(cost_rows, len(cost_rows) or 1, _cost_pct_of(st))["pf"] if cost_rows else None
    sets = st.get("sets") or {}
    prog = sets.get("progress") or {}
    eng = st.get("engine") or {}
    cov = (st.get("coverage") or {}).get("controls") or {}
    pc = st.get("pfCost") or {}
    stopped = os.path.exists(os.path.join(DIR, f"STOP-{lane['id']}")) or os.path.exists(STOP_ALL_PATH)
    state = unit_state(lane["id"])
    age = stats_age(lane["id"])
    stale = age > 20
    running = bool(st.get("running")) and state == "active" and not stopped and not stale
    halted = bool(st.get("halted")) or stopped or state != "active" or stale
    halt_reason = st.get("haltReason")
    if stopped:
        halt_reason = "stopped"
    elif stale and not halt_reason:
        halt_reason = "stats stale"
    elif state != "active" and not halt_reason:
        halt_reason = "service failed" if state == "failed" else "service inactive"
    return {
        "type": lane["type"],
        "id": lane["id"],
        "label": lane["label"],
        "unit": lane["unit"],
        "exchange": st.get("exchange") or lane["exchange"],
        "mode": st.get("mode"),
        "running": running,
        "halted": halted,
        "haltReason": halt_reason,
        "svcActive": state == "active",
        "statsAgeS": round(age, 1),
        "stale": stale,
        "equity": st.get("equity") or 0,
        "available": st.get("available") or 0,
        # None when the lane does not report margin: the overall view must not turn a missing field into 0
        "usedMargin": st.get("usedMargin"),
        "pnlPct": st.get("pnlPct"),
        "drawdownPct": st.get("drawdownPct"),
        "maxOpen": st.get("maxOpen"),
        "unrealized": st.get("unrealized") or 0,
        "openCount": st.get("openCount") or 0,
        "wins": st.get("wins") or 0,
        "losses": st.get("losses") or 0,
        "sessionPnl": st.get("sessionPnl") or 0,
        "pf": round(pf, 3) if pf is not None else None,
        "pfUsdt": round(pf_usdt, 3),
        "scanMs": st.get("scanMs"),
        "rssMb": st.get("rssMb"),
        "errors": st.get("errors") or 0,
        "alive": bool(st) and state == "active",
        "paused": bool(st.get("paused")) or os.path.exists(os.path.join(DIR, f"PAUSE-{lane['id']}")),
        "progressPct": prog.get("pct"),
        "progressPhase": prog.get("phase"),
        "progressDetail": prog.get("detail"),
        "progressReady": bool(prog.get("ready")),
        "progressSymbol": prog.get("symbol") or "",
        "progressSetId": prog.get("setId") or "",
        "progressSymbolsDone": prog.get("symbolsDone"),
        "progressSymbolsTotal": prog.get("symbolsTotal"),
        "progressSetsDone": prog.get("setsDone"),
        "progressSetsTotal": prog.get("setsTotal"),
        "progressBarsDone": prog.get("barsDone"),
        "progressBarsTotal": prog.get("barsTotal"),
        "progressElapsedMs": prog.get("elapsedMs"),
        "progressLastRunMs": prog.get("lastRunMs"),
        "progressCycle": prog.get("cycle"),
        "progressError": prog.get("error") or "",
        "progressErrors": prog.get("errors") or 0,
        "klinesReady": st.get("klinesReady"),
        "hotMs": eng.get("hotMs") if eng.get("hotMs") is not None else st.get("scanMs"),
        "pfCost": pc.get("pf"),
        "pfDetail": pc or None,   # the lane's own PF block: a lane view must not inherit the overall one
        "costModel": st.get("costModel"),
        "controlsOk": cov.get("ok") or 0,
        "controlsMissing": cov.get("missing") or 0,
        "controlsSecurity": cov.get("security") or 0,
        "symbolCount": st.get("symbolCount") or len(st.get("symbols") or []),
        "lastError": _short_err(st.get("lastError")),
        "trackPrefix": eng.get("trackPrefix"),
        "cycle": st.get("cycle"),
    }


def _pick_detail(lane_defs: list) -> tuple:
    loaded = [(lane, load_stats(lane["id"])) for lane in lane_defs]
    for lane, st in loaded:
        if st and st.get("running") and not st.get("halted"):
            return lane, st
    for lane, st in loaded:
        if st:
            return lane, st
    return lane_defs[0], {}


def merge_exec_stats(stats):
    """Add each connection's fills and returns without mixing cash units."""
    rows = [(st.get("execution") or {}).get("exec") for st in stats]
    rows = [row for row in rows if row]
    if not rows:
        return None
    totals = {key: sum(int(row.get(key) or 0) for row in rows) for key in (
        "orders", "wins", "returnOrders", "unverifiedPositions", "activePositions",
        "activeFilledOrders", "activeControlOrders", "closedFilledOrders",
    )}
    complete = all(not row.get("returnOrders") or ("returnGain" in row and "returnLoss" in row) for row in rows)
    gain = sum(row.get("returnGain", 0.0) for row in rows)
    loss = sum(row.get("returnLoss", 0.0) for row in rows)
    return {**totals, "basis": "net-position-return",
            "pf": round(gain / loss, 4) if complete and loss > 0 else None,
            "noLoss": complete and gain > 0 and loss == 0}


def merge_stage_grids(stats):
    grids = [(st.get("sets") or {}).get("stageGrid") for st in stats]
    grids = [grid for grid in grids if grid]
    if not grids:
        return None
    combined = {}
    for stage in ("base", "main", "real", "exec"):
        rows = [grid.get("stages", {}).get(stage, {}) for grid in grids]
        result = {key: sum(row.get(key, 0) for row in rows) for key in (
            "configured", "evaluated", "sampleFull", "qualified", "negativeShort", "negativeLast", "orders", "gain", "loss",
        )}
        result["samplePct"] = round(100 * result["sampleFull"] / result["evaluated"], 2) if result["evaluated"] else 0
        result["pf"] = round(result["gain"] / result["loss"], 4) if result["loss"] > 0 else None
        combined[stage] = result
    return {"baseSets": sum(grid.get("baseSets", 0) for grid in grids), "stages": combined}


def merge_overall() -> dict:
    lanes = [lane_summary(l) for l in LANES]
    opens = []
    closed = []
    tests = []
    wins = losses = errors = 0
    running_any = False
    stats_by_id = {}
    for lane in LANES:
        st = load_stats(lane["id"])
        stats_by_id[lane["id"]] = st
        if not st:
            continue
        wins += int(st.get("wins") or 0)
        losses += int(st.get("losses") or 0)
        errors += int(st.get("errors") or 0)
        for p in st.get("open") or []:
            q = dict(p)
            q["connection"] = lane["id"]
            q["connType"] = lane["type"]
            q["unit"] = lane["unit"]
            opens.append(q)
        for c in st.get("closed") or []:
            q = dict(c)
            q["connection"] = lane["id"]
            q["connType"] = lane["type"]
            q["unit"] = lane["unit"]
            closed.append(q)
        tests.extend(st.get("tests") or [])
    closed.sort(key=lambda r: r.get("t") or 0, reverse=True)
    # live only when a lane is running, not halted and its stats are fresh: the lane summary already weighs file age
    running_any = any(bool(x.get("running")) and not x.get("halted") and not x.get("stale") for x in lanes)
    live = next((x for x in lanes if x["type"] == "live"), {})
    vst = next((x for x in lanes if x["type"] == "vst"), {})
    wr = (wins / (wins + losses) * 100) if (wins + losses) else 0
    cost_pct = next((_cost_pct_of(stats_by_id[x["id"]]) for x in lanes if x["type"] == "live" and stats_by_id.get(x["id"])),
                    POSITION_COST_PCT_DEFAULT)
    pc = last_n_cost_pf([c for c in reversed(closed) if c.get("pnl_pct") is not None], 15, cost_pct)
    pc["minPf"] = GATE_MIN_PF_DEFAULT
    pc["pass"] = bool(pc["count"] < 8 or pc["pf"] + 1e-9 >= GATE_MIN_PF_DEFAULT)
    detail_lane, detail_st = _pick_detail(LANES)
    sets_lanes = [_sets_lane(l, stats_by_id.get(l["id"]) or {}) for l in LANES]
    sets = dict(detail_st.get("sets") or {})
    sets["lanes"] = sets_lanes
    if grid := merge_stage_grids(stats_by_id.values()):
        sets["stageGrid"] = grid
    out = {
        "running": running_any,
        "mode": "OVERALL",
        "connection": "overall",
        "connType": "overall",
        "unit": "MIXED",
        "exchange": "All",
        "lanes": lanes,
        "slots": SLOTS,
        "equity": live.get("equity") or 0,
        "equityLive": live.get("equity") or 0,
        "equityVst": vst.get("equity") or 0,
        "available": live.get("available") or 0,
        "usedMargin": _sum_or_none(live, vst, "usedMargin"),
        "unrealized": (live.get("unrealized") or 0) + (vst.get("unrealized") or 0),
        "sessionPnl": (live.get("sessionPnl") or 0) + (vst.get("sessionPnl") or 0),
        "sessionPnlLive": live.get("sessionPnl") or 0,
        "sessionPnlVst": vst.get("sessionPnl") or 0,
        # computed from the lanes, or null when a lane does not report the value (never a fake zero)
        "pnlPct": round(100.0 * ((live.get("sessionPnl") or 0) + (vst.get("sessionPnl") or 0))
                        / ((live.get("equity") or 0) + (vst.get("equity") or 0)), 4)
                  if ((live.get("equity") or 0) + (vst.get("equity") or 0)) > 0 else None,
        "drawdownPct": None,
        "wins": wins,
        "losses": losses,
        "winRate": round(wr, 1),
        "openCount": len(opens),
        "maxOpen": None,   # no account-wide cap: each lane has its own
        "open": opens,
        "closed": closed[:80],
        "tests": tests[-24:],
        "errors": errors,
        "halted": not running_any,
        "stale": bool(lanes) and all(bool(x.get("stale")) for x in lanes),
        "paused": any(bool(x.get("paused")) for x in lanes),
        "symbols": sorted({str(p.get("symbol")) for p in opens if p.get("symbol")}),
        "now": __import__("time").time(),
        "pfCost": pc,
        "profitFactor": pc.get("pf"),
        "pf": pc.get("pf"),
        "pfNeutral": 1.0,
        "pfPlus1xCost": 1.1,
        "pfScale": "1.00=neutral · 1.10=+1×PositionCost",
        "detailConn": detail_lane.get("id"),
        "detailType": detail_lane.get("type"),
        "sets": sets,
    }
    if executed := merge_exec_stats(stats_by_id.values()):
        out["execStage"] = executed
    for k in DETAIL_KEYS:
        if k == "tests":
            continue
        if k in ("pfCost", "profitFactor", "pf", "pfNeutral", "pfPlus1xCost", "pfScale"):
            continue
        if detail_st.get(k) is not None:
            out[k] = detail_st.get(k)
    return slim_for_ui(out)


def connections_blob() -> dict:
    base_lanes = [lane_summary(l) for l in LANES]
    lanes = base_lanes + [lane_summary(l) for l in EXTRA_LANES]
    return {
        "selectedDefault": "overall",
        "types": [
            {
                "type": "overall",
                "label": "Overall",
                "blurb": "All desks in parallel",
                "running": any(l["running"] and not l["halted"] for l in base_lanes),
                "openCount": sum(l["openCount"] for l in base_lanes),
                "halted": all(l["halted"] or not l["running"] for l in base_lanes),
                "progressReady": all(bool(l.get("progressReady")) for l in base_lanes) if base_lanes else False,
            },
            *[
                {
                    "type": l["type"],
                    "label": l["label"],
                    "id": l["id"],
                    "unit": l["unit"],
                    "blurb": l["exchange"],
                    "running": l["running"] and not l["halted"],
                    "halted": l["halted"],
                    "paused": l.get("paused"),
                    "equity": l["equity"],
                    "openCount": l["openCount"],
                    "alive": l["alive"],
                    "progressPct": l.get("progressPct"),
                    "progressPhase": l.get("progressPhase"),
                    "progressReady": l.get("progressReady"),
                    "hotMs": l.get("hotMs"),
                    "pfCost": l.get("pfCost"),
                    "controlsOk": l.get("controlsOk"),
                    "controlsMissing": l.get("controlsMissing"),
                    "symbolCount": l.get("symbolCount"),
                    "haltReason": l.get("haltReason"),
                }
                for l in lanes
            ],
        ],
        "slots": SLOTS,
        "lanes": lanes,
    }


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=DIR, **k)

    def log_message(self, fmt, *args):
        msg = fmt % args
        if "GET /stats.json" in msg or "GET /universe.json" in msg or "GET /connections.json" in msg:
            return
        try:
            path = os.path.join(DIR, "http.log")
            with open(path, "a") as f:
                f.write("%s - %s\n" % (self.address_string(), msg))
        except Exception:
            pass

    def _cors(self):
        # no wildcard: only the origins named in PULSE_HTTP_CORS_ORIGINS are echoed back
        origin = (self.headers.get("Origin") or "") if getattr(self, "headers", None) else ""
        if origin and origin in CORS_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Pulse-Token")
        self.send_header("Cache-Control", "no-store")

    def _json(self, obj, code=200):
        blob = json.dumps(obj, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(blob)))
        self._cors()
        self.end_headers()
        try:
            self.wfile.write(blob)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        conn = resolve_conn(qs(self.path).get("conn", ""))
        if path in ("/connections.json", "/connections"):
            self._json(connections_blob())
            return
        if path in ("/results-export.json", "/results-export", "/results-export.md"):
            ext = ".md" if path.endswith(".md") else ".json"
            if conn == "overall":
                live = load_stats("bingx-x01")
                vst = load_stats("bingx-x02")
                blob = {
                    "conn": "overall",
                    "connType": "overall",
                    "live": {
                        "connection": "bingx-x01",
                        "openCount": live.get("openCount") or 0,
                        "equity": live.get("equity"),
                        "pfCost": live.get("pfCost"),
                        "open": live.get("open") or [],
                        "closed": live.get("closed") or [],
                    },
                    "vst": {
                        "connection": "bingx-x02",
                        "openCount": vst.get("openCount") or 0,
                        "equity": vst.get("equity"),
                        "pfCost": vst.get("pfCost"),
                        "open": vst.get("open") or [],
                        "closed": vst.get("closed") or [],
                    },
                }
                raw = json.dumps(blob, separators=(",", ":")).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Disposition", 'attachment; filename="pulse-results-overall.json"')
                self.send_header("Content-Length", str(len(raw)))
                self._cors()
                self.end_headers()
                self.wfile.write(raw)
                return
            cid = conn
            p = os.path.join(DIR, f"results-export-{cid}{ext}")
            if not os.path.exists(p):
                st = load_stats(cid)
                if not st:
                    self._json({"ok": False, "detail": "no export yet"}, 404)
                    return
                raw = json.dumps({
                    "conn": cid,
                    "connType": (ID_TO_LANE.get(cid) or {}).get("type") or ("vst" if "x02" in cid else "live"),
                    "openCount": st.get("openCount") or 0,
                    "equity": st.get("equity"),
                    "pfCost": st.get("pfCost"),
                    "open": st.get("open") or [],
                    "closed": st.get("closed") or [],
                    "sets": st.get("sets"),
                    "block": st.get("block"),
                    "coverage": st.get("coverage"),
                }, separators=(",", ":")).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Disposition", f'attachment; filename="pulse-results-{cid}.json"')
                self.send_header("Content-Length", str(len(raw)))
                self._cors()
                self.end_headers()
                self.wfile.write(raw)
                return
            raw = open(p, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown" if ext == ".md" else "application/json")
            self.send_header("Content-Disposition", f'attachment; filename="pulse-results-{cid}{ext}"')
            self.send_header("Content-Length", str(len(raw)))
            self._cors()
            self.end_headers()
            self.wfile.write(raw)
            return
        if path in ("/config.json", "/config"):
            if conn == "overall":
                self._json({
                    "cts": None,
                    "overlay": None,
                    "conn": "overall",
                    "lanes": [
                        {"type": l["type"], "id": l["id"], "cts": load_cts(l["id"]), "overlay": load_overlay(l["id"])}
                        for l in LANES
                    ],
                })
                return
            self._json({"cts": load_cts(conn), "overlay": load_overlay(conn), "conn": conn})
            return
        if path in ("/stats.json", "/live-stats.json"):
            if conn == "overall":
                self._json(merge_overall())
                return
            st = load_stats(conn)
            if not st:
                self._json(stamp_stats({"running": False, "mode": "OFFLINE", "open": [], "closed": [], "halted": True}, conn))
                return
            self._json(stamp_stats(st, conn))
            return
        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path in MUTATING_PATHS:
            if not HTTP_TOKEN:
                self.close_connection = True
                self._json({"ok": False, "detail": "PULSE_HTTP_TOKEN is not set on the sidecar"}, 403)
                return
            if not _token_ok(self.headers.get("X-Pulse-Token", "")):
                self.close_connection = True
                self._json({"ok": False, "detail": "missing or wrong X-Pulse-Token"}, 403)
                return
        conn = resolve_conn(qs(self.path).get("conn", ""))
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw.decode() or "{}")
        except Exception:
            self.send_error(400, "invalid json")
            return
        if path in ("/control.json", "/control"):
            action = str((body or {}).get("action") or "").lower().strip()
            ok, detail = apply_control(conn or "overall", action)
            self._json({"ok": ok, "detail": detail, "conn": conn or "overall", "action": action}, 200 if ok else 400)
            return
        if path not in ("/config.json", "/config"):
            self.send_error(404)
            return
        if conn == "overall" or not conn:
            self._json({"ok": False, "detail": "pick one connection to save its overlay"}, 400)
            return
        overlay = body.get("overlay") if isinstance(body, dict) else None
        if not isinstance(overlay, dict):
            overlay = body if isinstance(body, dict) else {}
        dest = os.path.join(DIR, f"overlay-{conn}.json")
        with CONFIG_LOCK:
            cur = load_overlay(conn)
            cur.update(overlay)
            fd, tmp = tempfile.mkstemp(dir=DIR, prefix=f".overlay-{conn}.", suffix=".tmp")
            with os.fdopen(fd, "w") as f:
                json.dump(cur, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, dest)
        self._json({"ok": True, "overlay": cur, "conn": conn})


def _token_ok(sent: str) -> bool:
    return bool(HTTP_TOKEN) and hmac.compare_digest(str(sent or "").encode(), HTTP_TOKEN.encode())


def heal_loop() -> None:
    """Recover enabled, inactive/failed engines only; never override a disabled lane.
    A host without systemd uses heartbeat-only liveness and no service recovery.
    """
    if not HALT_ON_INACTIVE:
        return
    last: dict = {}
    while True:
        try:
            for lane in LANES:
                cid = lane["id"]
                # Same mutex as apply_control: the STOP-file check and the
                # start are atomic against a manual stop/pause click, so the
                # watchdog can never revive a lane the user just stopped.
                with CONTROL_LOCK:
                    if os.path.exists(os.path.join(DIR, f"STOP-{cid}")) or os.path.exists(STOP_ALL_PATH):
                        continue
                    unit = f"grok-pulse@{cid}"
                    rc, enabled = _sysctl("is-enabled", unit, timeout=6)
                    if rc != 0 or enabled.strip() not in ("enabled", "enabled-runtime"):
                        continue  # --no-vst, masked, static or unavailable manager: no automatic start
                    state = unit_state(cid, fresh=True)
                    if state not in ("inactive", "failed"):
                        continue
                    now = time.time()
                    if now - float(last.get(cid, 0) or 0) < 150.0:
                        continue
                    try:
                        if not credentials_available(f"connection:{cid}"):
                            continue  # no confirmed credentials: leave the service alone
                    except Exception:
                        continue
                    last[cid] = now
                    rc, out = _sysctl("reset-failed", unit, timeout=8)
                    if rc == 0:
                        rc, out = _sysctl("start", unit)
                try:
                    with open(os.path.join(DIR, "http.log"), "a") as f:
                        f.write(f"heal {cid} rc={rc} {out[:120]}\n")
                except Exception:
                    pass
        except Exception:
            pass
        time.sleep(20.0)


if __name__ == "__main__":
    os.chdir(DIR)
    threading.Thread(target=heal_loop, name="heal", daemon=True).start()
    ThreadingHTTPServer((HTTP_HOST, HTTP_PORT), Handler).serve_forever()
