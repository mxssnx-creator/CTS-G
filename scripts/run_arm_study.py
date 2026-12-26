#!/usr/bin/env python3
"""Run overlay "arms" through trade_sim on two market windows, one after the other, and write one comparison report.

For a machine with more cores than a 4-CPU container: one 48 h window of 12 symbols took over 2.5 h there (the hourly executed pass is
the cost), so a full study is hours of compute. The script is resumable (a finished arm/window result is kept and skipped), runs the arms
one at a time so each gets every core, and judges them by the repository's selection rule (CLAUDE.md, 2026-11-15):

  1. the executed PF must beat the baseline on BOTH windows (development and the second window),
  2. among arms that pass, more executed orders is preferred,
  3. a gain carried by a handful of orders is not shipped (--min-orders, default 100 per window),
  4. every PF is printed next to its order count, the post-Base (effective) PF and the validated share.

The simulator refuses to print numbers when its self-check against the engine fails (exit 1, no result file): such an arm is reported as
"self-check failed", never as a number.

  # 1. two market windows (read-only public data; run them on different days, or take an older and a newer end)
  python3 scripts/fetch_audit_market.py --out data/windowA --hours 192 --symbols BTC,ETH,SOL,XRP,BNB,DOGE,ADA,AVAX,LINK,DOT,BCH,LTC
  python3 scripts/fetch_audit_market.py --out data/windowB --hours 192 --symbols BTC,ETH,SOL,XRP,BNB,DOGE,ADA,AVAX,LINK,DOT,BCH,LTC
  # 2. the study (resumable: run it again after an interruption)
  python3 scripts/run_arm_study.py --window-a data/windowA --window-b data/windowB --out study --last-hours 48
  # a subset of arms, or only the report from finished results
  python3 scripts/run_arm_study.py ... --arms base,ind07 ;  python3 scripts/run_arm_study.py ... --report-only

Nothing here changes an overlay: a winning arm is a patch to apply by hand (and to re-measure on a third window) when the rule is met.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "server" / "pulse" / "overlay-bingx-x01.json"


def arms() -> dict:
    """Arm name -> overlay patch, relative to the shipped x01 overlay. Add arms here; keys must exist in the engine."""
    shipped = json.loads(OVERLAY.read_text())
    ratios = list(shipped.get("setSlRatios", []))
    return {
        "base": {},
        "ind07": {"indMinConfidence": 0.7},                                                    # stricter indication confidence
        "thinsl": {"setSlRatios": sorted({0.1, 0.15, 0.2, *ratios}), "setSlMinRatio": 0.1},    # thin SL ratios next to the shipped list
        "noflow": {"stratFlow": False},                                                        # diagnostic: the flow pack off
        "noreversion": {"stratReversion": False},                                              # diagnostic: the reversion pack off
        "notrend": {"stratTrend": False},                                                      # diagnostic: the trend pack off
    }


def result_path(out: Path, arm: str, window: str) -> Path:
    return out / "results" / f"{arm}_{window}.json"


def run_arm(args, arm: str, patch: dict, window: str, data: Path) -> str:
    """One trade_sim run. Returns "ok", "exists", "selfcheck" or "failed"."""
    target = result_path(args.out, arm, window)
    if target.exists():
        return "exists"
    target.parent.mkdir(parents=True, exist_ok=True)
    (args.out / "cache").mkdir(parents=True, exist_ok=True)
    patch_file = args.out / "patches" / f"{arm}.json"
    patch_file.parent.mkdir(parents=True, exist_ok=True)
    patch_file.write_text(json.dumps(patch))
    log = args.out / "logs" / f"{arm}_{window}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-B", "-u", str(ROOT / "scripts" / "trade_sim.py"),
           "--data", str(data), "--cache", str(args.out / "cache" / f"{arm}_{window}.pkl"),
           "--symbols", str(args.symbols), "--jobs", str(args.jobs), "--last-hours", str(args.last_hours),
           "--eval-every", "3600", "--next", "15,25", "--axis-current", "--out", str(target.with_suffix(""))]
    if patch:
        cmd += ["--patch", str(patch_file)]
    started = time.time()
    with open(log, "w") as fh:
        code = subprocess.call(cmd, stdout=fh, stderr=subprocess.STDOUT, cwd=ROOT)
    took = time.time() - started
    print(f"  {arm:12s} {window}: exit {code} in {took / 60:.0f} min", flush=True)
    if target.exists():
        return "ok"
    text = log.read_text(errors="replace")
    return "selfcheck" if "differs from the engine" in text else "failed"


def read(out: Path, arm: str, window: str):
    path = result_path(out, arm, window)
    if not path.exists():
        return None
    row = json.loads(path.read_text()).get("all", {})
    return {"exec_pf": row.get("exec_pf"), "orders": row.get("orders"), "net": row.get("net_pct"),
            "eff_pf": row.get("eff_pf"), "valid": row.get("valid_pct"), "next50": row.get("next50_pf")}


def fmt(x, nd=3):
    return "n/a" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def report(args, names: list, status: dict) -> str:
    base = {w: read(args.out, "base", w) for w in ("A", "B")}
    lines = [f"# Arm study (last {args.last_hours} h, {args.symbols} symbols)", "",
             "Executed PF / orders, then post-Base (effective) PF and the validated share. Rule: better executed PF than `base` on both windows, "
             f"at least {args.min_orders} orders on each, then more orders preferred.", "",
             "| arm | A exec PF | A orders | A net % | A eff PF | A valid % | B exec PF | B orders | B net % | B eff PF | B valid % | verdict |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    passing = []
    for arm in names:
        cells, ok = [], True
        for w in ("A", "B"):
            r = read(args.out, arm, w)
            if r is None:
                st = status.get((arm, w), "missing")
                cells += [st if st != "ok" else "missing", "", "", "", ""]
                ok = False
                continue
            cells += [fmt(r["exec_pf"]), fmt(r["orders"]), fmt(r["net"], 2), fmt(r["eff_pf"]), fmt(r["valid"], 2)]
            b = base[w]
            if arm != "base":
                if b is None or r["exec_pf"] is None or b["exec_pf"] is None or r["exec_pf"] <= b["exec_pf"] or (r["orders"] or 0) < args.min_orders:
                    ok = False
        if arm == "base":
            verdict = "baseline"
        elif ok:
            verdict = "passes both windows"
            passing.append(arm)
        else:
            verdict = "no"
        lines.append(f"| {arm} | " + " | ".join(cells) + f" | {verdict} |")
    lines += ["", "Passing arms, most executed orders first (a patch to try on a third window before it is shipped): "
              + (", ".join(sorted(passing, key=lambda a: -((read(args.out, a, 'A') or {}).get('orders') or 0) - ((read(args.out, a, 'B') or {}).get('orders') or 0))) or "none"),
              "", "A weighted or in-sample figure is never a reason to ship: read the executed PF next to its order count."]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--window-a", type=Path, required=True, help="market data dir of window A (fetch_audit_market.py output)")
    ap.add_argument("--window-b", type=Path, required=True, help="market data dir of window B")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--last-hours", type=int, default=48)
    ap.add_argument("--symbols", type=int, default=12)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--arms", default="", help="comma list, default every arm; base always runs")
    ap.add_argument("--min-orders", type=int, default=100)
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()
    all_arms = arms()
    wanted = [a for a in (args.arms.split(",") if args.arms else list(all_arms)) if a]
    unknown = [a for a in wanted if a not in all_arms]
    if unknown:
        print("unknown arms:", ", ".join(unknown), "; known:", ", ".join(all_arms))
        return 2
    names = ["base"] + [a for a in wanted if a != "base"]
    status: dict = {}
    if not args.report_only:
        for window, data in (("A", args.window_a), ("B", args.window_b)):
            print(f"window {window}: {data}", flush=True)
            for arm in names:
                status[(arm, window)] = run_arm(args, arm, all_arms[arm], window, data)
    text = report(args, names, status)
    (args.out / "report.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
