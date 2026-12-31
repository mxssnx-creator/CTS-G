#!/usr/bin/env python3
"""Render comparable trade_sim stage samples and four-hour settlement rows."""

import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
from html import escape
import json
import math
from pathlib import Path


STAGES = ("base", "main", "real", "exec")
BIN_FIELDS = ("profile", "utc_start", "closed", "wins", "losses", "pf", "net_pct",
              "lane_orders", "weighted_pf", "weighted_net_pct", "lane_volume_units")


def utc(epoch, *, seconds=False):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M")


def return_stats(values):
    gain = math.fsum(x for x in values if x > 0)
    loss = math.fsum(-x for x in values if x < 0)
    return (gain / loss if loss else "no losses" if gain else None), round(gain - loss, 6)


def lane_units(trade):
    passing = max(1, len(trade["ends"]))
    return passing, trade.get("lane_volume_units", passing)


def settlement_rows(profile, data):
    start = int(data["start_utc"])
    duration = int(data["end_utc"]) - start
    width = 4 * 3600
    grouped = [[] for _ in range((duration + width - 1) // width)]
    for trade in data["trades"]:
        elapsed = math.ceil(trade["t_out"] - start)
        if 0 < elapsed <= duration:
            grouped[(elapsed - 1) // width].append(trade)
    for index, group in enumerate(grouped):
        nets = [trade["net_pct"] for trade in group]
        weighted = [trade["weighted_net_pct"] for trade in group]
        pf, net = return_stats(nets)
        weighted_pf, weighted_net = return_stats(weighted)
        yield dict(zip(BIN_FIELDS, (
            profile, utc(start + index * width), len(group), sum(n > 0 for n in nets),
            sum(n < 0 for n in nets), pf, net, sum(lane_units(t)[0] for t in group),
            weighted_pf, weighted_net, sum(lane_units(t)[1] for t in group),
        ), strict=True))


def table(headers, rows):
    def cell(value):
        text = "—" if value is None else format(value, ".4f") if isinstance(value, float) else str(value)
        return "<td>" + escape(text) + "</td>"
    head = "".join("<th>" + escape(h) + "</th>" for h in headers)
    body = "".join("<tr>" + "".join(map(cell, row)) + "</tr>" for row in rows)
    return f"<div class=table><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def closed_drawdown(trades, key):
    changes = defaultdict(float)
    for trade in trades:
        changes[trade["t_out"]] += trade[key]
    drawdown = peak = net = 0.0
    for when in sorted(changes):
        net += changes[when]
        peak = max(peak, net)
        drawdown = max(drawdown, peak - net)
    return drawdown


def open_volume_peaks(trades):
    def peak(changes):
        running = maximum = 0.0
        for at in sorted(changes):
            running += changes[at]
            maximum = max(maximum, running)
        return maximum

    all_changes = defaultdict(float)
    positions = defaultdict(lambda: defaultdict(float))
    for trade in trades:
        changes = positions[trade["symbol"], trade["side"]]
        at_open, at_close = trade["t_in"], trade["t_out"]
        multiple = trade["volume_multiple"]
        changes[at_open] += multiple
        changes[at_close] -= multiple
        all_changes[at_open] += multiple
        all_changes[at_close] -= multiple
    return peak(all_changes), max((peak(changes) for changes in positions.values()), default=0.0)


def volume_comparison(profile, data):
    """Reweight the same closed parents to measure concentration from combining lanes."""
    trades = data["trades"]
    if not any(t["ends"] for t in trades):
        return []
    rows = []
    for cap in (1, 2, 4, 8, None):
        scaled = []
        hourly = defaultdict(float)
        lns = 0
        top = 0.0
        for trade in trades:
            lanes, current = lane_units(trade)
            used = min(lanes, cap) if cap is not None else lanes
            multiple = trade["volume_multiple"] * used / current
            lns += used
            top = max(top, multiple)
            net = trade["weighted_net_pct"] * used / current
            scaled.append({**trade, "scaled_net": net, "volume_multiple": multiple})
            hourly[math.ceil((trade["t_out"] - data["start_utc"]) / 3600) - 1] += net
        pf, net = return_stats([trade["scaled_net"] for trade in scaled])
        rows.append((profile, cap if cap is not None else "All", len(trades), lns, pf, net,
                     closed_drawdown(scaled, "scaled_net"), top, *open_volume_peaks(scaled),
                     sum(round(v, 3) > 0 for v in hourly.values()), sum(round(v, 3) < 0 for v in hourly.values())))
    return rows


def write_report(cases, out):
    data = cases[0][1]
    scope = ("start_utc", "end_utc", "symbols")
    if any(any(other[k] != data[k] for k in scope) for _, other in cases):
        raise ValueError("Profiles must cover the same symbols and window")
    out.mkdir(parents=True, exist_ok=True)
    four_hour = [row for profile, data in cases for row in settlement_rows(profile, data)]
    with (out / "four-hour.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=BIN_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(four_hour)
    summary, steps, stages, trades, sizes = [], [], [], [], []
    for profile, data in cases:
        closed = data["settled_hourly"]
        weighted_closed = data["weighted_settled_hourly"]
        row = data["all"]
        volume = data["volume_weighted"]
        passing_units = sum(lane_units(t)[0] for t in data["trades"])
        used_units = sum(lane_units(t)[1] for t in data["trades"])
        summary.append((profile, row["sets"], row["orders"], passing_units, used_units, row["exec_pf"], volume["pf"], row["net_pct"],
                        closed_drawdown(data["trades"], "net_pct"),
                        closed_drawdown(data["trades"], "weighted_net_pct"),
                        *open_volume_peaks(data["trades"]),
                        row["valid_pct"], row["executable_pct"], sum(h["net_pct"] > 0 for h in closed),
                        sum(h["net_pct"] < 0 for h in closed), sum(h["net_pct"] > 0 for h in weighted_closed),
                        sum(h["net_pct"] < 0 for h in weighted_closed), len(closed), len(data["open_at_end"])))
        sizes.extend(volume_comparison(profile, data))
        steps.extend((profile, r["group"], r["sets"], r["valid_pct"], r["orders"], r["exec_pf"], r["net_pct"])
                     for r in data["steps"])
        for r in sorted(data["stage_evaluations"], key=lambda r: (r["dimension"], r["group"], STAGES.index(r["stage"]))):
            if r["dimension"] not in ("all", "step"):
                continue
            all_paper = r["all_paper"]
            post_paper = r["validated_base_paper"] if r["stage"] == "base" else r["post_paper"]
            core = r.get("core_pf", {})
            stages.append((profile, r["group"], r["stage"].title(), int(r["sets"]), int(r["sets_passed"]), int(r["evaluated"]),
                           int(r["samples_full"]), int(r["passed"]), all_paper["orders"],
                           all_paper["pf"], int(r["orders"]), r["selection_pf"],
                           post_paper["orders"], post_paper["pf"], core.get("orders"),
                           "no losses" if core.get("gain") and not core.get("loss") else core.get("pf"), core.get("minPf")))
        for t in data["trades"]:
            subminute = data.get("bar_seconds", 60) < 60
            trades.append((profile, utc(t["t_in"], seconds=subminute), utc(t["t_out"], seconds=subminute), t["symbol"], t["side"],
                           t.get("indication") or t.get("pack"),
                           *(format(t[key], ".15g") if key in t else None for key in ("entry_price", "exit_price")),
                           t["step"], t["sl_ratio"], t.get("tp_distance_pct"), t.get("sl_distance_pct"),
                           t["set"], t["exec_lane_id"] or "",
                           ", ".join(t["ends"]), lane_units(t)[1], t["reason"],
                           t.get("gross_pct"), t.get("modeled_cost_pct"), t["net_pct"], t["volume_multiple"]))
    data = cases[0][1]
    summary_html = table(("Profile", "Sets", "Closed", "Passing units", "Sized units", "Exec PF", "Weighted PF",
                          "Net %", "Closed DD %", "Weighted closed DD %", "Peak gross volume ×", "Peak same-side symbol volume ×", "Base valid %",
                          "Exec eligible %", "Positive hours", "Negative hours", "Weighted positive hours", "Weighted negative hours", "Hours", "Open at end"), summary)
    step_html = table(("Profile", "TP step", "Sets", "Base valid %", "Closed", "Exec PF", "Net %"), steps)
    stages_html = table(("Profile", "TP group", "Stage", "Reached Set-hours", "Passing Set-hours", "Windows",
                         "Full windows", "Passing windows", "All paper orders", "All PF", "Passing-window observations", "Passing-window PF",
                         "Post-stage orders", "Post-stage PF", "Real Core orders", "Real Core PF", "Real Core minimum PF"), stages)
    four_html = table(("Profile", "Start UTC", "Closed", "Wins", "Losses", "PF", "Net %",
                       "Passing units", "Weighted PF", "Weighted net %", "Sized units"),
                      ([row[k] for k in BIN_FIELDS] for row in four_hour))
    trades_html = table(("Profile", "Entry UTC", "Exit UTC", "Symbol", "Side", "Indication", "Entry price", "Exit price",
                         "TP step", "SL ratio", "Target distance %", "Stop distance %",
                         "Set", "Exec path", "End lanes", "Sized units", "Exit reason",
                         "Gross %", "Modeled cost %", "Net %", "Volume multiple"), trades)
    sizes_html = table(("Profile", "Lane size cap", "Closed parents", "Nominal lane units", "Weighted PF",
                        "Weighted net %", "Weighted closed DD %", "Maximum size ×", "Peak gross volume ×", "Peak same-side symbol volume ×",
                        "Positive hours", "Negative hours"), sizes)
    inputs_link = '<p><a href="inputs.json">Replay settings, target and stop distances, and candle hashes</a></p>' if (out / "inputs.json").exists() else ""
    tp_steps = [row["step"] for _, case in cases for row in case.get("configurations", ())
                if row["kind"] != "trail" and row["step"] > 0]
    title = f"CTS-G TP{min(tp_steps)}–{max(tp_steps)} Last N replay" if tp_steps else "CTS-G Last N replay"
    cadence = f"{data['bar_seconds']}-second" if data.get("bar_seconds", 60) != 60 else "one-minute"
    rate = data["config"].get("taker_fee_rate")
    cost = (f"a {rate * 100:.3f}% taker fee on each simulated fill's notional" if rate is not None
            else f"a fixed {data['config']['cost_pct']:.2f}% round-trip paper cost")
    (out / "index.html").write_text(f"""<!doctype html>
<html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>body{{font:15px system-ui;color:#162636;background:#f7f9fa;margin:2rem auto;max-width:95rem;padding:0 1rem}}
p{{max-width:90ch}}.table{{overflow:auto;max-height:34rem;background:white}}table{{border-collapse:collapse;font-variant-numeric:tabular-nums}}
td,th{{border-bottom:1px solid #d5dee4;text-align:left;padding:.5rem .65rem;white-space:nowrap}}th{{position:sticky;top:0;background:#e8eff4}}</style>
<h1>{title}</h1>
<p>{len(data['symbols'])} symbols, {data['hours']} paper trading hours, {utc(data['start_utc'])} through {utc(data['end_utc'])} UTC.
The engine runs on {cadence} candles with {data['data_coverage']['prehistory_hours']:g} hours of prehistory
and {cost}.</p>
<p>{escape(", ".join(data['symbols']))}</p>
{inputs_link}
<h2>Executed results</h2>
<p>Closed drawdown groups simultaneous closes. Volume peaks measure concurrent exposure among settled positions. Weighted figures use nominal lane size and one base position's notional as the unit.</p>{summary_html}
<h2>Execution by TP step</h2>{step_html}
<h2>All, selected and post-stage PF</h2>
<p>These are hourly evidence snapshots. Overlapping windows can count the same paper close more than once.
All PF uses each stage's input. Passing-window PF uses its passing Last N windows. Post-stage PF uses each validated Base close once per Set,
and follows the selected path at Main, Real and Exec. Real Core PF reads each selected Real lane's qualifying window.</p>{stages_html}
<h2>Four-hour settlements</h2>
<p>The exit clock assigns each close to a bucket. Empty buckets have no PF. Passing units count all qualifying lanes, or one when End is off. Sized units show the volume after the optional End limit, before venue size limits.</p>{four_html}
<h2>Nominal sizing comparison</h2>
<p>Each row reweights the same closed parents. The comparison measures size concentration before venue lots and margin limits.</p>
{sizes_html if sizes else "<p>No End lane sizes to compare.</p>"}
<h2>Simulated closes</h2>{trades_html if trades else "<p>No positions closed.</p>"}
</html>""", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", required=True, metavar="PROFILE=JSON")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    cases = []
    for case in args.case:
        profile, path = case.split("=", 1)
        cases.append((profile, json.loads(Path(path).read_text())))
    write_report(cases, args.out)
