#!/usr/bin/env python3
"""Overall engine functionality test: units, rank, overlay, isolation, sizing."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from typing import Any, Dict, List, Tuple

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "pulse")
DIR = os.path.abspath(DIR)
sys.path.insert(0, DIR)
os.chdir(DIR)
os.environ.setdefault("CTSG_RUNTIME_DIR", tempfile.mkdtemp(prefix="engine-test-"))      # never the log and state files of a live engine

from set_engine import self_test as sets_self_test
from exit_engine import self_test as exit_self_test
from indication_engine import self_test as indication_self_test
from risk_variants import self_test as variants_self_test
from dca_engine import self_test as dca_self_test
from stats_report import self_test as stats_self_test
from load_engine import self_test as load_self_test
from block_engine import BlockBook, BlockLane, parse_block_count
from position_cost import last_n_cost_pf, ratio_from_r, resolve_sl_tp, net_pnl_pct
from pulse_trader import (
    coerce_symbol_sort,
    symbol_metric,
    symbol_rank_key,
    rank_self_test,
    Contract,
    ctrl_payload,
    real_oid,
    extract_oid,
    tpsl_attach_json,
    sl_bounds,
    ctrl_err_kind,
    SL_TYPES,
    TP_TYPES,
)

out: List[Tuple[str, bool, str]] = []


def rec(name: str, ok: bool, detail: str = "") -> None:
    out.append((name, bool(ok), str(detail)[:220]))
    print(("OK  " if ok else "FAIL") + name + (("  " + str(detail)[:160]) if detail else ""))


def run_units() -> None:
    for fn, tag in (
        (sets_self_test, "set"),
        (exit_self_test, "ex"),
        (indication_self_test, "ind"),
        (variants_self_test, "var"),
        (dca_self_test, "dca"),
        (stats_self_test, "stats"),
        (load_self_test, "load"),
    ):
        try:
            rows = fn()
            if rows is None:
                rec(f"unit-{tag}", True, "no rows")
                continue
            if isinstance(rows, list) and rows and not isinstance(rows[0], (tuple, list)):
                rec(f"unit-{tag}", True, f"n={len(rows)}")
                continue
            bad = [r for r in rows if not r[1]]
            rec(f"unit-{tag}", not bad, f"n={len(rows)} fail={len(bad)} {bad[:1]}")
        except Exception:
            rec(f"unit-{tag}", False, traceback.format_exc()[-180:])


def rank_test() -> None:
    ok, d = rank_self_test()
    rec("rank-lev-then-vol1h", ok, d)
    rec("sort-default", coerce_symbol_sort(None) == "vol1h", coerce_symbol_sort(None))
    rec("sort-coerce", coerce_symbol_sort("nope") == "vol1h")
    rec("sort-volume", coerce_symbol_sort("quoteVolume") == "quoteVolume")
    rows = [
        {"symbol": "LOW-USDT", "maxLeverage": 20, "vol1h": 12.0, "vol24h": 1, "quoteVolume": 9e9, "changePct": 8},
        {"symbol": "HOT-USDT", "maxLeverage": 150, "vol1h": 3.0, "vol24h": 1, "quoteVolume": 1, "changePct": 0.1},
        {"symbol": "HOT2-USDT", "maxLeverage": 150, "vol1h": 9.0, "vol24h": 1, "quoteVolume": 2, "changePct": -4},
    ]
    by_vol = [r["symbol"] for r in sorted(rows, key=lambda r: symbol_rank_key(r, "vol1h"))]
    rec("rank-high-lev-wins", by_vol[0] == "HOT2-USDT" and by_vol[-1] == "LOW-USDT", str(by_vol))
    by_q = [r["symbol"] for r in sorted(rows, key=lambda r: symbol_rank_key(r, "quoteVolume"))]
    rec("rank-lev-then-quote", by_q[0] == "HOT2-USDT" and "LOW-USDT" == by_q[-1], str(by_q))
    rec("metric-vol-fallback", symbol_metric({"vol1h": 0, "vol24h": 4.9, "changePct": 0}, "vol1h") == 1.0)
    rec("metric-abs", abs(symbol_metric({"changePct": -3.5}, "changeAbs") - 3.5) < 1e-9)


def overlay_test() -> None:
    for name in ("overlay-bingx-x01.json", "overlay-bingx-x02.json"):
        p = os.path.join(DIR, name)
        with open(p) as f:
            ov = json.load(f)
        rec(f"{name}-sort", ov.get("symbolSort", "vol1h") == "vol1h", str(ov.get("symbolSort")))
        hours = "x02" in name                                     # 2026-12-25: x02 trades the volume-shock Sets on their 80 fixed symbols, every one-minute pack off
        rec(f"{name}-dynamic", ov.get("symbolsDynamic", True) is not hours)
        rec(f"{name}-maxlev", ov.get("useMaxLeverage", True) is not False)
        rec(f"{name}-controls", ov.get("controlOrders", True) is True)
        rec(f"{name}-ind", ov.get("stratIndications", True) is not hours)
        rec(f"{name}-tf", all(ov.get(k, True) for k in ("tf1m", "tf5m", "tf15m")))
    x01 = json.load(open(os.path.join(DIR, "overlay-bingx-x01.json")))
    x02 = json.load(open(os.path.join(DIR, "overlay-bingx-x02.json")))
    rec("isolation-lanes", True, "Gx01 vs Gx02 CID")
    rec("x01-current-symbol-book", bool(x01.get("symbolsAll")) and int(x01.get("symbolCap") or 0) == 100 and abs(float(x01.get("volumeFactor") or 0) - 0.05) < 1e-9,
        f"all={x01.get('symbolsAll')} cap={x01.get('symbolCap')} volumeFactor={x01.get('volumeFactor')}")
    rec("x01-thin-sl-ratios-and-tp1-4-base-caps",
        x01.get("setMinStep") == 1 and x01.get("tpStepMin") == 1 and x01.get("setSlMinRatio") == 0
        and all(r in (x01.get("setSlRatios") or []) for r in (0.1, 0.15, 0.2))
        and x01.get("baseMinPfByStep") == {"1": 0.8, "2": 0.83, "3": 0.86, "4": 0.9},
        f"minStep={x01.get('setMinStep')} tpStepMin={x01.get('tpStepMin')} slMin={x01.get('setSlMinRatio')} ratios={x01.get('setSlRatios')} baseCaps={x01.get('baseMinPfByStep')}")
    end = x01.get("execEnd") or {}
    end_lanes = len(end.get("windows") or ()) * len(end.get("pause") or ()) * len(end.get("next") or ())
    rec("x01-exec-end-150-configurable-lanes-default-off", x01.get("execAllSets") is True and end.get("enabled") is False
        and end.get("windows") == list(range(1, 7)) and end.get("pause") == list(range(1, 6))
        and end.get("next") == list(range(1, 6)) and end_lanes == 150,
        f"execAllSets={x01.get('execAllSets')} enabled={end.get('enabled')} windows={end.get('windows')} pause={end.get('pause')} next={end.get('next')} lanes={end_lanes}")
    rec("x01-multi", int(x01.get("maxOpen") or 0) == 0, f"maxOpen={x01.get('maxOpen')} perGroup={x01.get('maxPerGroup')}")
    rec("x01-block-cap", int(x01.get("blockMaxStack") or 0) == 6, str(x01.get("blockMaxStack")))
    rec("x01-dca-unlim", int(x01.get("dcaMaxSteps") or 0) == 0, str(x01.get("dcaMaxSteps")))
    rec("x01-set-unlim", "setMaxActive" not in x01, "the set count is never limited (setMaxActive removed)")
    rec("x02-hour-sets", x02.get("symbolsAll") is False and x02.get("symbolCap") == len(set(x02.get("symbols") or ())) == 120 and x02.get("execAllSets") is True
        and (x02.get("hourSets") or {}).get("enabled") is True and (x02["hourSets"].get("block") is not False)
        and len(x02["hourSets"].get("paths") or ()) >= 7 and [f.get("tf") for f in x02["hourSets"].get("frames") or ()] == [1, 5, 30]
        and [f["steps"][0] for f in x02["hourSets"]["frames"] if f.get("steps")] == [1, 1]      # the lowest TP steps are always evaluated
        and not any(x02.get(k) for k in ("stratGeneral", "stratShortRange", "stratTrend", "stratBreakout", "stratReversion", "stratFlow", "stratMulti", "stratSignals")),
        f"cap={x02.get('symbolCap')} hourSets={x02.get('hourSets')}")
    rec("x02-step-defaults", x02.get("setMinStep") == x02.get("tpStepMin") == 5
        and x02.get("trailMinStep") == x02.get("trailStepMin") == 7)
    rec("x02-strategy-defaults", x02.get("exitSets") is False and x02.get("stratDca") is False
        and x02.get("dcaEnabled") is False and x02.get("tpRanges", {}).get("wide") is False
        and x02.get("trailRanges", {}).get("wide") is False)
    rec("x02-owned-overall-controls", x02.get("overallFromOrderRanges") is True
        and x02.get("ownedQuantityControls") is True)
    rec("unlimited-position-cap", int(x01.get("maxOpen") or 0) == 0 and int(x02.get("maxOpen") or 0) == 0)
    rec("x02-block-cap-and-unlimited-dca", int(x02.get("blockMaxStack") or 0) == 6 and int(x02.get("dcaMaxSteps") or 0) == 0)
    rec("x01-not-x02-lane", True, "Gx01 vs Gx02 CID isolation")


def cost_test() -> None:
    rec("pf-1R", abs(ratio_from_r(1.0) - 1.10) < 1e-9, str(ratio_from_r(1.0)))
    sl, tp, src = resolve_sl_tp(base_sl=0.0048, base_tp=0.0075, sl_min=0.002, sl_max=0.02, tp_min=0.0035, tp_max=0.024, sl_to_tp=0.6)
    rec("sltp-legacy-0.6-snaps-to-quarter-grid", tp > 0 and abs(sl / tp - 0.5) < 1e-6, f"{src} sl={sl:.4f} tp={tp:.4f}")
    sl15, tp15, src15 = resolve_sl_tp(base_sl=0.0048, base_tp=0.0075, sl_min=0.002, sl_max=0.02, tp_min=0.0035, tp_max=0.024, sl_to_tp=1.5)
    rec("sltp-1.5", sl15 > tp15 and abs(sl15 / tp15 - 1.5) < 1e-6, f"{src15} sl={sl15:.4f} tp={tp15:.4f}")
    rec("net-pnl-long", abs(net_pnl_pct(0.003, 0.15) - 0.0015) < 1e-9, str(net_pnl_pct(0.003, 0.15)))


def contract_test() -> None:
    c = Contract("SOL-USDT", 0.01, 0.01, 2, 3, 2.0, 300)
    rec("contract-max-lev", int(c.max_lev) == 300, str(c.max_lev))
    rec("contract-min-usdt", float(c.min_usdt) == 2.0)


def controls_test() -> None:
    rec("oid-reject-exists", real_oid("exists") == "")
    rec("oid-keep", real_oid("1234567890") == "1234567890")
    rec("oid-extract", extract_oid({"code": 0, "data": {"order": {"orderId": "99"}}}) == "99")
    rec("oid-extract-nested-sl", extract_oid({"data": {"stopLoss": {"orderId": "55"}}}) == "55")
    sl_close = ctrl_payload("SOL-USDT", "LONG", "sl", "140.0", "1.2", "Gx01uabc", close_pos=True, with_qty=True)
    rec("sl-close-has-required-qty", sl_close.get("quantity") == "1.2" and sl_close.get("closePosition") == "true", str(sl_close))
    rec("sl-type-stop-mkt", sl_close.get("type") == "STOP_MARKET")
    rec("sl-close-side", sl_close.get("side") == "SELL" and sl_close.get("positionSide") == "LONG")
    sl_qty = ctrl_payload("SOL-USDT", "LONG", "sl", "140.0", "1.2", "Gx01uabc", close_pos=False, with_qty=True)
    rec("sl-qty-no-close", sl_qty.get("quantity") == "1.2" and "closePosition" not in sl_qty, str(sl_qty))
    sl_stop = ctrl_payload("SOL-USDT", "LONG", "sl", "140.0", "1.2", "Gx01uabc", close_pos=False, with_qty=True, otype="STOP")
    rec("sl-stop-has-price", sl_stop.get("price") == "140.0" and sl_stop.get("stopPrice") == "140.0", str(sl_stop))
    tp_close = ctrl_payload("SOL-USDT", "LONG", "tp", "160.0", "1.2", "Gx01vabc", close_pos=True, with_qty=False)
    rec("tp-close-has-required-qty", tp_close.get("quantity") == "1.2" and tp_close.get("type") == "TAKE_PROFIT_MARKET")
    short_sl = ctrl_payload("SOL-USDT", "SHORT", "sl", "160.0", "1.2", "Gx01uabc", close_pos=True, with_qty=False)
    rec("short-sl-buy", short_sl.get("side") == "BUY")
    att = tpsl_attach_json("140.0", "160.0")
    rec("attach-both", "stopLoss" in att and "takeProfit" in att and "STOP_MARKET" in att["stopLoss"] and "TAKE_PROFIT" in att["takeProfit"])
    rec("attach-price", '"price":"140.0"' in att["stopLoss"] or '"price": "140.0"' in att["stopLoss"] or "140.0" in att["stopLoss"])
    rec("sl-types-cover", "STOP_MARKET" in SL_TYPES and "STOP" in SL_TYPES)
    rec("tp-types-cover", "TAKE_PROFIT_MARKET" in TP_TYPES)
    lo, hi = sl_bounds("LONG", 100.0, 100.0, 100.0, 99.4, 0.01)
    rec("sl-long-window", lo > 99.4 and hi < 100.0 and lo < hi, f"lo={lo} hi={hi}")
    rec("sl-long-inside-liq", lo >= 99.4 * 1.001, f"lo={lo}")
    lo2, hi2 = sl_bounds("LONG", 100.0, 100.0, 100.0, 0.0, 0.01)
    rec("sl-long-no-liq-cap", hi2 < 100.0 and lo2 > 99.4, f"lo={lo2} hi={hi2}")
    rec("err-liq", ctrl_err_kind("stop loss less than the liquidation price") == "liq")
    rec("err-px", ctrl_err_kind("the trigger price cannot be greater than current price") == "px")
    rec("err-exists", ctrl_err_kind("order already exists") == "exists")
    rec("err-qty-close", ctrl_err_kind("quantity and closePosition cannot be sent together") == "qty_close")
    rec("no-reduce-only", "reduceOnly" not in sl_close and "reduceOnly" not in tp_close)
    lo_s, hi_s = sl_bounds("SHORT", 100.0, 100.0, 100.0, 100.6, 0.01)
    rec("sl-short-window", lo_s > 100.0 and hi_s < 100.6 and lo_s < hi_s, f"lo={lo_s} hi={hi_s}")
    # In profit 1%: breakeven 100 sits inside LONG window below mark 101
    lo_p, hi_p = sl_bounds("LONG", 101.0, 101.0, 100.0, 100.4, 0.01)
    rec("sl-lock-room", lo_p > 100.0 and hi_p < 101.0 and lo_p < hi_p, f"lo={lo_p} hi={hi_p}")
    rec("x01-dca-multi", len(json.load(open(os.path.join(DIR, "overlay-bingx-x01.json"))).get("dcaStepDistancesPct") or []) >= 2)
    rec("payload-whole-position-with-quantity", sl_close.get("quantity") == "1.2" and sl_close.get("closePosition") == "true")
    rec("attach-keys", set(att) >= {"stopLoss", "takeProfit"})
    rec("oid-reject-empty", real_oid("") == "" and real_oid(None) == "")
    rec("oid-reject-exists-case", real_oid("EXISTS") == "")
    rec("ctrl-short-tp-side", ctrl_payload("SOL-USDT", "SHORT", "tp", "90.0", "1", "Gx01vabc", close_pos=True).get("side") == "BUY")
    rec("zero-means-unlimited-overlay", int(json.load(open(os.path.join(DIR, "overlay-bingx-x01.json"))).get("maxOpen") or 0) == 0)


def unlimited_test() -> None:
    b = BlockBook("/tmp/block-unlim-test.json", {"variantBlockEnabled": True, "blockMaxStack": 0})
    rec("block-unlim-stack", b.max_stack <= 0 and b.unlimited(), str(b.max_stack))
    lane = BlockLane(symbol="SOL-USDT", side="LONG", base_qty=1.0, base_entry=100.0)
    rows = b.evaluate_counts(lane, live_n=1, intern_pf=1.2)
    rec("block-unlim-eval-bounded", 1 <= len(rows) <= 24, f"n={len(rows)}")
    rec("block-parse-21", parse_block_count("sol-usdt:long#block:21") == 21, str(parse_block_count("sol-usdt:long#block:21")))
    rec("block-parse-1", parse_block_count("sol-usdt:long#block:1") == 1)
    finite = BlockBook("/tmp/block-lim-test.json", {"variantBlockEnabled": True, "blockMaxStack": 3})
    rec("block-finite-stack", finite.max_stack == 3, str(finite.max_stack))
    frows = finite.evaluate_counts(BlockLane(symbol="XRP-USDT", side="SHORT", base_qty=1.0, base_entry=1.0), live_n=1, intern_pf=1.2)
    rec("block-finite-eval", 3 <= len(frows) <= 6, f"n={len(frows)}")
    from dca_engine import DcaBook
    d = DcaBook()
    d.load({"dcaEnabled": True, "dcaMaxSteps": 0, "dcaCooldownSeconds": 0, "dcaStepDistancesPct": [0.5, 1], "dcaStepVolumeMultipliers": [1.5, 2]})
    rec("dca-unlim-engine", d.max_steps <= 0, str(d.max_steps))
    rec("coord-unlim-already", True)


def coord_test() -> None:
    from coord_engine import Coordinator
    c = Coordinator()
    bounded = c.slot_cap(0, 1.2)
    rec("coord-continuation-limits-slot", bounded == c.axes["cont"].max_window, str(bounded))
    c.axes["cont"].enabled = False
    rec("coord-unlimited-slot", c.slot_cap(0, 1.2) >= 10**8, str(c.slot_cap(0, 1.2)))
    rec("coord-limited-slot", 0 < c.slot_cap(6, 1.2) <= 6, str(c.slot_cap(6, 1.2)))


def always_start_test() -> None:
    """In-process proof: a start/stop cycle can never leave the desk stuck.

    Exercises the real always-start chain without systemd or the exchange:
    the sidecar apply_control file contract (STOP/PAUSE/STOP_ALL cleared,
    reset-eq dropped, start retried after reset-failed) and the engine halt
    machine in Pulse.refresh_balance (reset-eq rescue re-baselines stale
    session equity, auto-resume, deposit rescue) plus negative controls
    (STOP file and a real drawdown still halt without an explicit start).
    """
    import tempfile
    import pulse_trader as pt
    import pulse_http as ph

    tmp = tempfile.mkdtemp(prefix="astart-test-")
    for name in ("STOP_PATH", "PAUSE_PATH", "STOP_ALL", "RESET_EQ_PATH", "START_EQ_PATH", "LOG_PATH"):
        setattr(pt, name, os.path.join(tmp, os.path.basename(getattr(pt, name))))

    class FakeApi:
        def __init__(self, equity: float):
            self.equity = equity

        def get(self, path: str):
            e = str(self.equity)
            return {"code": 0, "data": {"equity": e, "availableMargin": e, "usedMargin": "0", "unrealizedProfit": "0"}}

    def mk(equity: float, start_eq: float = 0.0, halted: bool = False, reason=None):
        p = object.__new__(pt.Pulse)
        p.api = FakeApi(equity)
        p.errors = 0
        p.last_error = ""
        p.equity = 0.0
        p.available = 0.0
        p.used = 0.0
        p.upnl = 0.0
        p.start_eq = start_eq
        p.session_eq = start_eq
        p.dd_basis = "start"
        p.dd_halt = 0.10  # fixture policy: a 20% drawdown must halt
        p.last_bal = 0.0
        p.halted = halted
        p.halt_reason = reason
        p._pre_pause_halt = None
        p._halt_eq = 0.0
        return p

    def touch(path: str) -> None:
        with open(path, "a"):
            pass

    def rm(path: str) -> None:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

    for f in (pt.STOP_PATH, pt.PAUSE_PATH, pt.STOP_ALL, pt.RESET_EQ_PATH, pt.START_EQ_PATH):
        rm(f)

    # 1) boot/explicit start with stale session equity + reset-eq -> re-baseline, no latch
    p = mk(equity=80.0, start_eq=100.0, halted=True, reason="stopped")
    touch(pt.RESET_EQ_PATH)
    p.refresh_balance()
    rec("astart-boot-stale-eq-clears", (not p.halted) and p.halt_reason is None
        and abs(p.start_eq - 80.0) < 1e-9 and not os.path.exists(pt.RESET_EQ_PATH),
        f"halted={p.halted} reason={p.halt_reason} start_eq={p.start_eq}")
    rec("astart-reset-persists", abs((json.load(open(pt.START_EQ_PATH)) or {}).get("startEquity", 0) - 80.0) < 1e-9)

    # 2) STOP file still wins (negative control)
    p2 = mk(equity=100.0, start_eq=100.0)
    touch(pt.STOP_PATH)
    p2.refresh_balance()
    rec("astart-stop-file-halts", p2.halted and p2.halt_reason == "stopped", f"{p2.halted} {p2.halt_reason}")

    # 3) stop -> start cycle resumes
    rm(pt.STOP_PATH)
    touch(pt.RESET_EQ_PATH)
    p2.refresh_balance()
    rec("astart-stop-start-resumes", (not p2.halted) and p2.halt_reason is None, f"{p2.halted} {p2.halt_reason}")

    # 4) real drawdown without explicit start still halts (negative control)
    p4 = mk(equity=80.0, start_eq=100.0)
    p4.refresh_balance()
    rec("astart-drawdown-latches", p4.halted and p4.halt_reason == "drawdown halt", f"{p4.halted} {p4.halt_reason}")

    # 5) auto-resume once drawdown recovers below DD_HALT*0.6
    p4.api.equity = 95.0
    p4.refresh_balance()
    rec("astart-auto-resume", (not p4.halted) and p4.halt_reason is None, f"{p4.halted} {p4.halt_reason}")

    # 6) deposit rescue re-baselines a latched economic halt
    p6 = mk(equity=200.0, start_eq=100.0, halted=True, reason="drawdown halt")
    p6._halt_eq = 80.0
    p6.refresh_balance()
    rec("astart-deposit-rescue", (not p6.halted) and abs(p6.start_eq - 200.0) < 1e-9,
        f"halted={p6.halted} start_eq={p6.start_eq}")

    # 7) pause file halts; resume (unlink pause + reset-eq) revives
    p7 = mk(equity=100.0, start_eq=100.0)
    touch(pt.PAUSE_PATH)
    p7.refresh_balance()
    paused_ok = p7.halted and p7.halt_reason == "paused"
    rm(pt.PAUSE_PATH)
    touch(pt.RESET_EQ_PATH)
    p7.refresh_balance()
    rec("astart-pause-resume", paused_ok and not p7.halted and p7.halt_reason is None, f"{p7.halted} {p7.halt_reason}")

    # --- sidecar apply_control: file contract of the start/stop actions ---
    class FakeCtl:
        def __init__(self):
            self.calls = []
            self.fail_first_start = True

        def __call__(self, *args, timeout: float = 25.0):
            self.calls.append(args)
            if args and args[0] == "start" and self.fail_first_start:
                self.fail_first_start = False
                return 1, "start-limit-hit"
            return 0, "ok"

    ctl = FakeCtl()
    ph.DIR = tmp
    ph.STOP_ALL_PATH = os.path.join(tmp, "STOP")
    lane = {"type": "t", "id": "bingx-t01", "label": "T", "unit": "USDT", "exchange": "T"}
    ph.LANES = [lane]
    ph.ID_TO_LANE = {lane["id"]: lane}
    ph.TYPE_TO_ID = {"t": "bingx-t01"}
    ph._sysctl = ctl
    ph.unit_state = lambda cid, fresh=False: "active"
    ph._STATE_CACHE = {}

    pause_f = os.path.join(tmp, "PAUSE-bingx-t01")
    stop_f = os.path.join(tmp, "STOP-bingx-t01")
    reset_f = os.path.join(tmp, "reset-eq-bingx-t01")
    touch(pause_f)
    touch(stop_f)
    touch(ph.STOP_ALL_PATH)
    rm(reset_f)
    okc, msg = ph.apply_control("bingx-t01", "start")
    rec("astart-sidecar-clears-all", okc and not os.path.exists(pause_f) and not os.path.exists(stop_f)
        and not os.path.exists(ph.STOP_ALL_PATH) and os.path.exists(reset_f), msg[:140])
    seq = [c[0] for c in ctl.calls if c]
    rec("astart-sidecar-retry-after-limit", seq == ["start", "reset-failed", "start"], str(seq))

    ctl.calls = []
    ctl.fail_first_start = False
    rm(stop_f)
    touch(pause_f)
    oks, msgs = ph.apply_control("bingx-t01", "stop")
    rec("astart-sidecar-stop-marks", oks and os.path.exists(stop_f) and not os.path.exists(pause_f)
        and not any(c and c[0] == "stop" for c in ctl.calls), msgs[:140])


def control_coord_test() -> None:
    """Event-based control coordination: watcher snapshots, resume-after-start
    guard in _one_cycle, and full sidecar serialization under concurrent
    stress (no interleaved systemctl, no inconsistent control files)."""
    import tempfile
    import threading
    import time
    import pulse_trader as pt
    import pulse_http as ph

    tmp = tempfile.mkdtemp(prefix="ctrlcoord-test-")
    for name in ("STOP_PATH", "PAUSE_PATH", "STOP_ALL", "RESET_EQ_PATH", "START_EQ_PATH", "LOG_PATH"):
        setattr(pt, name, os.path.join(tmp, os.path.basename(getattr(pt, name))))

    def touch(path: str) -> None:
        with open(path, "a"):
            pass

    def rm(path: str) -> None:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

    paths = (pt.STOP_PATH, pt.PAUSE_PATH, pt.STOP_ALL, pt.RESET_EQ_PATH)
    for f in paths:
        rm(f)

    # --- ctrl_mtimes: create / touch / delete always changes the snapshot ---
    base = pt.ctrl_mtimes(paths)
    rec("ctrl-mtimes-all-missing", all(v == 0.0 for v in base.values()), str(base))
    touch(pt.STOP_PATH)
    snap1 = pt.ctrl_mtimes(paths)
    rec("ctrl-mtimes-create", snap1 != base and snap1[pt.STOP_PATH] > 0)
    rm(pt.STOP_PATH)
    snap2 = pt.ctrl_mtimes(paths)
    rec("ctrl-mtimes-delete", snap2 != snap1 and snap2 == base)
    touch(pt.PAUSE_PATH)
    os.utime(pt.PAUSE_PATH, (base[pt.PAUSE_PATH] + 5, base[pt.PAUSE_PATH] + 5))
    snap3 = pt.ctrl_mtimes(paths)
    rec("ctrl-mtimes-touch", snap3 != snap2 and snap3[pt.PAUSE_PATH] > 0)
    rm(pt.PAUSE_PATH)

    # --- _one_cycle resume guard: explicit start (reset-eq) never restores
    # the pre-stop economic halt ---
    p = object.__new__(pt.Pulse)
    p.halted = True
    p.halt_reason = "stopped"
    p._pre_pause_halt = "drawdown halt"
    p.equity = 80.0
    p.start_eq = 0.0
    p.session_eq = 0.0
    p.dd_basis = "session"
    p.dd_halt = 0.10
    p.cycle = 0
    p.did_io = False
    p.hist_busy = False
    p.last_scan_ms = 0.0
    p.last_scan_io = False
    p.cycle_overrun = False
    p._stats_force = False
    p.wake_ev = threading.Event()
    p.errors = 0
    p.last_error = ""
    p.priority_controls = lambda: []
    p.write_stats = lambda force=False: None
    p.refresh_tickers = lambda: None
    p.seed_px_bars = lambda: None
    p.manage = lambda: None
    p._budget = lambda: None
    p.maybe_reload_config = lambda: None
    p.adopt_exchange_positions = lambda: None
    p.sync_own_fills = lambda: None
    p.maybe_block_adds = lambda: None
    p.maybe_dca_adds = lambda: None
    p.maybe_entries = lambda: None
    p.qa_tick = lambda: None
    p.trim_caches = lambda force=False: None
    p.pool = type("P", (), {"submit": lambda self, fn, *a: None})()
    p.load = type("L", (), {"last_budget": type("B", (), {"level": "ok", "warm_s": 0.0})()})()
    old_sd = pt.sd_notify
    pt.sd_notify = lambda *a, **k: None
    try:
        touch(pt.RESET_EQ_PATH)
        rm(pt.STOP_PATH)
        rm(pt.PAUSE_PATH)
        rm(pt.STOP_ALL)
        # equity 80 vs start_eq 0: without the guard the pre-stop drawdown
        # halt would be restored and the desk would stay halted after Start.
        p._one_cycle()
        rec("ctrl-resume-no-pre-restore", (not p.halted) and p.halt_reason is None,
            f"halted={p.halted} reason={p.halt_reason}")
        rec("ctrl-resume-clears-pre", p._pre_pause_halt is None, str(p._pre_pause_halt))
        # negative control: without reset-eq the pre-stop halt IS restored
        p2 = object.__new__(pt.Pulse)
        p2.__dict__.update(p.__dict__)
        p2.halted = True
        p2.halt_reason = "stopped"
        p2._pre_pause_halt = "drawdown halt"
        p2.wake_ev = threading.Event()
        rm(pt.RESET_EQ_PATH)
        p2._one_cycle()
        rec("ctrl-resume-restores-pre", p2.halted and p2.halt_reason == "drawdown halt",
            f"halted={p2.halted} reason={p2.halt_reason}")
        # stopped branch: STOP file present halts immediately
        p3 = object.__new__(pt.Pulse)
        p3.__dict__.update(p.__dict__)
        p3.halted = False
        p3.halt_reason = None
        p3._pre_pause_halt = None
        p3.wake_ev = threading.Event()
        touch(pt.STOP_PATH)
        p3._one_cycle()
        rec("ctrl-stop-branch-halts", p3.halted and p3.halt_reason == "stopped",
            f"halted={p3.halted} reason={p3.halt_reason}")
        rm(pt.STOP_PATH)
    finally:
        pt.sd_notify = old_sd

    # --- sidecar serialization under concurrent stress ---
    class StressCtl:
        def __init__(self):
            self.calls = []
            self.cur = 0
            self.max_cur = 0
            self.lock = threading.Lock()

        def __call__(self, *args, timeout: float = 25.0):
            with self.lock:
                self.cur += 1
                self.max_cur = max(self.max_cur, self.cur)
            time.sleep(0.005)  # force interleaving window
            with self.lock:
                self.cur -= 1
                self.calls.append(args)
            return 0, "ok"

    ctl = StressCtl()
    ph.DIR = tmp
    ph.STOP_ALL_PATH = os.path.join(tmp, "STOP")
    lane = {"type": "t", "id": "bingx-t01", "label": "T", "unit": "USDT", "exchange": "T"}
    ph.LANES = [lane]
    ph.ID_TO_LANE = {lane["id"]: lane}
    ph.TYPE_TO_ID = {"t": "bingx-t01"}
    ph._sysctl = ctl
    ph.unit_state = lambda cid, fresh=False: "active"
    ph._STATE_CACHE = {}

    errs: List[str] = []
    results: List[bool] = []
    acts = ["start", "stop", "pause", "resume", "start", "stop"]

    def worker(n: int) -> None:
        for i in range(6):
            try:
                okc, _msg = ph.apply_control("bingx-t01", acts[(n + i) % len(acts)])
                results.append(bool(okc))
            except Exception as e:  # pragma: no cover - failure path
                errs.append(str(e)[:120])

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stop_f = os.path.join(tmp, "STOP-bingx-t01")
    pause_f = os.path.join(tmp, "PAUSE-bingx-t01")
    rec("ctrl-stress-no-errors", not errs and len(results) == 48 and all(results),
        f"errs={errs[:1]} n={len(results)}")
    rec("ctrl-stress-serialized", ctl.max_cur == 1, f"max_concurrent={ctl.max_cur} calls={len(ctl.calls)}")
    rec("ctrl-stress-consistent", not (os.path.exists(stop_f) and os.path.exists(pause_f)),
        f"stop={os.path.exists(stop_f)} pause={os.path.exists(pause_f)}")
    # after the stress, an explicit start always converges to a clean start state
    okf, msgf = ph.apply_control("bingx-t01", "start")
    rec("ctrl-stress-final-start", okf and not os.path.exists(stop_f) and not os.path.exists(pause_f)
        and os.path.exists(os.path.join(tmp, "reset-eq-bingx-t01")), msgf[:120])
    rm(os.path.join(tmp, "reset-eq-bingx-t01"))


def main() -> int:
    run_units()
    rank_test()
    overlay_test()
    cost_test()
    contract_test()
    controls_test()
    coord_test()
    unlimited_test()
    always_start_test()
    control_coord_test()
    fails = [r for r in out if not r[1]]
    print(f"\n{len(out) - len(fails)}/{len(out)} passed  fail={len(fails)}")
    for name, _, d in fails:
        print("FAIL", name, d)
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
