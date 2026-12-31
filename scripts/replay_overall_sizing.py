#!/usr/bin/env python3
"""Compare existing Block and Relate Overall rules on the same settled Exec parents."""

import argparse
import csv
import json
import math
from pathlib import Path

from relate_study import distances, identity, load
from render_lastn_replay import closed_drawdown, return_stats
from block_rounds import RoundsBook, config_of, keys_of
from relate_engine import RelateBook


def sizes(trades, config, *, block: bool, relate: bool):
    rounds = RoundsBook(cfg=config_of(config["blockRounds"])) if block else None
    relations = RelateBook(config["relateConfigs"]) if relate else None
    cap = float(config["combinedVolumeCap"])
    events = sorted((trade[key], kind, i) for i, trade in enumerate(trades)
                    for kind, key in enumerate(("t_in", "t_out")))
    receipts, weights = {}, [1.0] * len(trades)
    for now, closing, i in events:
        trade = trades[i]
        parent = str(i)
        if closing:
            if rounds:
                rounds.closed(parent, trade["net_pct"])
            if relations:
                relations.close(receipts[i], parent, now, trade["net_pct"], accepted=True, final=True)
            continue
        key = identity(trade)
        if rounds:
            keys = keys_of(trade["symbol"], trade["side"], trade["pack"], trade["kind"],
                           trade["step_bucket"], key["lane"], key["config"])
            weights[i] = min(cap, rounds.ask(keys)[0])
            rounds.opened(parent, keys, weights[i])
        if relations:
            sl, tp = distances(trade)
            receipt = relations.decide(key, now, sl, tp, qualified=True, base=weights[i], total_cap=cap)
            receipts[i] = receipt
            weights[i] = receipt["total"]
    return weights


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("ledgers", type=Path, nargs="+")
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    with args.out.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("ledger", "method", "parents", "raised", "pf", "net_pct", "drawdown_pct", "positive_hours", "negative_hours"))
        for ledger in args.ledgers:
            raw = json.loads(ledger.read_text())
            trades = load([ledger])
            for name, block, relate in (("Fixed", False, False), ("Block Overall", True, False),
                                        ("Relate Overall", False, True), ("Block and Relate Overall", True, True)):
                weights = sizes(trades, config, block=block, relate=relate)
                settled = [{**trade, "sized_net": trade["net_pct"] * w} for trade, w in zip(trades, weights, strict=True)]
                hourly = [0.0] * raw["hours"]
                for trade in settled:
                    hour = math.ceil((trade["t_out"] - raw["start_utc"]) / 3600) - 1
                    hourly[hour] += trade["sized_net"]
                pf, net = return_stats([trade["sized_net"] for trade in settled])
                writer.writerow((ledger.stem, name, len(trades), sum(w > 1 for w in weights), pf, net,
                                 round(closed_drawdown(settled, "sized_net"), 4),
                                 sum(round(h, 3) > 0 for h in hourly), sum(round(h, 3) < 0 for h in hourly)))


if __name__ == "__main__":
    main()
