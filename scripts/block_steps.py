#!/usr/bin/env python3
"""Block rounds over recorded orders, one rule or one version of the code against another. Block changes volumes, never which orders open, so the orders are made once (scripts/signal_years.py --orders) and every rule is
read on the same ones: at one volume, and with its raises. Results count from the hour after they closed, as in the book.

  python3 scripts/block_steps.py ORDERS.json... [--code OTHER/server/pulse] [--config '{"steps": 3}'] [--rounds '{"relations": ["set"], "counts": {"4": {"on": true, "ratio": 1, "step": true, "maxLevel": 2}}}']

--config: `hourSets.overall` (Block -Overall, every relation x block count); --rounds: `blockRounds` (the classic grid's book, lanes per Set, symbol and direction) over the same orders, one position per Set at a time."""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def told(nets: list, hours: list) -> dict:
    gain, loss = math.fsum(x for x in nets if x > 0), -math.fsum(x for x in nets if x < 0)
    by: dict = {}
    for x, h in zip(nets, hours):
        by[h] = by.get(h, 0.0) + x
    path = peak = fall = 0.0
    for h in sorted(by):
        path += by[h]
        peak = max(peak, path)
        fall = max(fall, peak - path)
    return {"pf": round(gain / loss, 3) if loss else None, "net": round(gain - loss, 2), "drawdown": round(fall, 2), "netPerDrawdown": round((gain - loss) / fall, 2) if fall else None,
            "positiveHours": round(100 * sum(x > 0 for x in by.values()) / max(1, len(by)), 1)}


def overall(hb, rows: list, base: dict, config: dict) -> tuple[list, dict]:
    """The raise of every order, with the procedures of the book itself."""
    groups = {name: {k: v for k, v in x.items() if k not in ("plain", "overall")} for name, x in (base.get("groups") or {}).items()}      # a group that takes no volume procedures is read with them here
    book = hb.HourBook({**base, "groups": groups, "overall": config})
    made, raised, at = [0.0] * len(rows), 0, {}
    entry, exits = sorted(range(len(rows)), key=lambda k: rows[k][0]), sorted(range(len(rows)), key=lambda k: rows[k][1])
    p, rule = 0, None
    for k in entry:
        while p < len(exits) and rows[exits[p]][1] < rows[k][0]:
            j = exits[p]
            p += 1
            i = book.by_id[rows[j][3]]
            rule = book.overall[book.part[i]]
            for level, got in zip(at.pop(j), book._procedures(i, rows[j][2])):
                if level:
                    got.note(rows[j][4] * level, rule[6])
                got.round.push(rows[j][4] * (1 + level * rule[3]) if rule[11] else rows[j][4])
        at[k], made[k] = book._raise(book.by_id[rows[k][3]], rows[k][2])
        raised += made[k] > 0
    return made, {"raised": raised, "lanes": sum(len(x) if isinstance(x, tuple) else 1 for x in book._blocks.values()), "mostVolume": round(1 + max(made, default=0.0), 2)}


def rounds(br, rows: list, config: dict) -> tuple[list, dict]:
    book = br.RoundsBook(cfg=br.config_of({"enabled": True, **config}))
    made, keys = [0.0] * len(rows), {}
    entry, exits = sorted(range(len(rows)), key=lambda k: rows[k][0]), sorted(range(len(rows)), key=lambda k: rows[k][1])
    p = 0
    for k in entry:
        while p < len(exits) and rows[exits[p]][1] < rows[k][0]:
            book.closed(str(exits[p]), rows[exits[p]][4])
            p += 1
        name = rows[k][3]
        pack, side = name.split(":")[:2]
        key = keys.setdefault((name, rows[k][2]), br.keys_of(rows[k][2], 1 if side == "L" else -1, pack, "trail", 0, "pos", name))
        made[k] = book.ask(key)[0] - 1
        book.opened(str(k), key, 1 + made[k])
    return made, {"raised": sum(x > 0 for x in made), "lanes": len(book.groups), "mostVolume": round(1 + max(made, default=0.0), 2)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("orders", nargs="+")
    ap.add_argument("--code", default=os.path.join(HERE, "..", "server", "pulse"))
    ap.add_argument("--config", default="{}")
    ap.add_argument("--rounds")
    ap.add_argument("--book", default=os.path.join(HERE, "..", "server", "pulse", "overlay-bingx-x02.json"), help="the overlay, or its hourSets, whose Sets the orders belong to")
    args = ap.parse_args()
    sys.path.insert(0, os.path.abspath(args.code))
    import block_rounds as br
    import hour_book as hb
    with open(args.book, encoding="utf-8") as f:
        base = json.load(f)
    base = base.get("hourSets", base)
    for path in args.orders:
        with open(path, encoding="utf-8") as f:
            rows = [r for r in json.load(f) if r[5]]
        made, said = rounds(br, rows, json.loads(args.rounds)) if args.rounds else overall(hb, rows, base, json.loads(args.config))
        hours = [r[1] for r in rows]
        print(json.dumps({"orders": os.path.basename(path), "count": len(rows), "plain": told([r[4] * r[5] for r in rows], hours), "block": told([r[4] * r[5] * (1 + m) for r, m in zip(rows, made)], hours), **said}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
