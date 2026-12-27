"""15-day selection and independent 12-day replay of 1m short-distance Sets."""

import argparse
import heapq
import json
import math
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from minute_lanes import ROOT, hb, read_month
from position_cost import tp_range_of, sl_floor_frac

DEFAULTS = json.loads((ROOT / "presets/postbase-paper.json").read_text())
SYMBOLS = DEFAULTS["symbols"]
COST = DEFAULTS["roundTripCost"]
FLOOR = DEFAULTS["minPfByRange"]
WINDOWS = DEFAULTS["lastN"]
RATIOS = DEFAULTS["slRatios"]
NAMES = ("Flow reclaim", "Range rejection", "Impulse", "Volume break", "Flow turn", "Impulse fade")
if DEFAULTS["mode"] != "paper" or list(NAMES) != DEFAULTS["signals"] or len(WINDOWS) != 3:
    raise ValueError("Unexpected paper strategy definition")
PERIODS = (("2026-05", 16, 15), ("2026-06", 0, 12))


def signals(rows, start):
    """Emit the next bar index. Only candles up through i are visible."""
    typical = [(r[1] + r[2] + r[3]) / 3 for r in rows]
    flow = [0] + [
        p * rows[j][4] * ((p > typical[j - 1]) - (p < typical[j - 1])) for j, p in enumerate(typical[1:], 1)
    ]
    tr = [0] + [max(r[1], rows[j - 1][3]) - min(r[2], rows[j - 1][3]) for j, r in enumerate(rows[1:], 1)]
    last = [0] * len(NAMES)
    prev = 50
    for i in range(60, len(rows) - 1):
        o, high, low, c, vol = rows[i]
        window = flow[i - 7 : i + 1]
        mfi = 100 * sum(x for x in window if x > 0) / (sum(map(abs, window)) or 1)
        turn = 1 if prev < 20 <= mfi else -1 if prev > 80 >= mfi else 0
        prev = mfi
        if i + 1 < start or not vol:
            continue
        past = rows[i - 20 : i]
        mean = sum(r[4] for r in past) / 20
        if vol <= 1.6 * mean:
            continue
        top, bottom = max(r[1] for r in past), min(r[2] for r in past)
        width = high - low
        if width <= 0 or mean <= 0:
            continue
        atr = sum(tr[i - 14 : i]) / 14
        roc = c - rows[i - 3][3]
        impulse = (1 if roc > 0 else -1) if abs(roc) > 2.5 * atr else 0
        reject = (
            1
            if low < bottom < c and c - low > 0.7 * width
            else -1
            if high > top > c and high - c > 0.7 * width
            else 0
        )
        brk = (1 if c > top else -1 if c < bottom else 0) if vol > 3 * mean else 0
        reclaim = turn if turn * (c - o) > 0 and abs(c - o) > atr * 0.5 else 0
        for k, side in enumerate((reclaim, reject, impulse, brk, turn, -impulse)):
            if side and i >= last[k] + 10:
                last[k] = i
                yield i + 1 - start, k, side


def settle(
    rows,
    entry,
    side,
    tp,
    sl,
    hold=240,
    *,
    cost=COST,
    exit_fee=0.0,
    tp_exit_fee=None,
    stop_exit_fee=None,
    time_exit_fee=None,
):
    tp_exit_fee = exit_fee if tp_exit_fee is None else tp_exit_fee
    stop_exit_fee = exit_fee if stop_exit_fee is None else stop_exit_fee
    time_exit_fee = exit_fee if time_exit_fee is None else time_exit_fee

    def net(gross, fee):
        return gross - (cost + fee * (1 + side * gross))

    price = rows[entry][0]
    end = min(entry + hold - 1, len(rows) - 1)
    for t in range(entry, end + 1):
        o, h, l, c = rows[t][:4]
        adverse, favorable = (l, h) if side > 0 else (h, l)
        gap = side * (o / price - 1)
        if gap >= tp:
            return t, net(tp, tp_exit_fee), "TP"
        if side * (adverse / price - 1) <= -sl:
            return t, net(min(-sl, gap), stop_exit_fee), "SL"
        if side * (favorable / price - 1) >= tp:
            return t, net(tp, tp_exit_fee), "TP"
    reason = "Time" if end == entry + hold - 1 else "End"
    return end, net(side * (c / price - 1), time_exit_fee), reason


def stats(nets):
    g = math.fsum(x for x in nets if x > 0)
    l = -math.fsum(x for x in nets if x < 0)
    return [len(nets), round(g / l, 6) if l else None, round(g - l, 8), sum(x > 0 for x in nets)]


def replay(data, events, side, step, ratio, key, parallel=False):
    """A distinct Set per signal, side, step and ratio. Share across symbols only."""
    tp = step / 1000 + COST
    sl = max(sl_floor_frac(COST * 100), tp * ratio)
    bound = FLOOR[tp_range_of(step)]
    paths = [[hb._Lane(n, bound, False) for n in WINDOWS]]
    if parallel:
        paths.append([hb._Lane(n, bound, False, pause, follow) for n, pause, follow in DEFAULTS["alternatePath"]])
    busy, pending, tapes, trades = {}, [], [[], [], [], []], []

    def flush(before):
        while pending and pending[0][0] < before:
            t, sym, entry, net, reason, levels = heapq.heappop(pending)
            # Update separate child tapes. Count a shared order only once at each depth.
            for lanes, level in zip(paths, levels):
                for lane in lanes[: level + 1]:
                    lane.push(net)
            stage = max(levels)
            for i in range(stage + 1):
                tapes[i].append(net)
            if stage == 3:
                trades.append([entry, t, sym, key, round(net, 10), reason])

    for entry, sym in events:
        if entry <= busy.get(sym, -1):
            continue
        flush(entry)
        levels = tuple(next((i for i, lane in enumerate(lanes) if not lane.open), 3) for lanes in paths)
        t, net, reason = settle(data[sym], entry, side, tp, sl)
        busy[sym] = t
        heapq.heappush(pending, (t, sym, entry, net, reason, levels))
    flush(math.inf)
    return [stats(t) for t in tapes], trades


def period(job):
    folder, (month, offset, days) = job
    start, data, hashes = read_month(folder, month, [s + "USDT" for s in SYMBOLS])
    prior = {}
    if not offset:
        _, prior, more = read_month(folder, {"2026-06": "2026-05", "2026-07": "2026-06"}[month], list(data))
        hashes.update(more)
    events = defaultdict(list)
    for sym, rows in data.items():
        a = offset * 1440
        warm = rows[a - 1440 : a] if a else prior[sym][-1440:]
        data[sym] = rows[a : a + 1440 * days]
        for minute, signal, side in signals(warm + data[sym], len(warm)):
            events[signal, side].append((minute, sym))
    del prior
    return evaluate_period(start + offset * 1440, days, hashes, data, events, NAMES)


def evaluate_period(start, days, hashes, data, events, names, parallel=False):
    configs, trades = [], []
    for signal, side in product(range(len(names)), [1, -1]):
        entries = sorted(events[signal, side])
        for step, ratio in product(DEFAULTS["steps"], RATIOS):
            stages, fills = replay(data, entries, side, step, ratio, len(configs), parallel)
            configs.append([names[signal], side, step, ratio, stages])
            trades.extend(fills)
    return dict(start=start, days=days, files=hashes, configs=configs, trades=sorted(trades), parallel=parallel)


def qualifies(cfg, validation=False):
    _, _, step, _, stages = cfg
    for stage, minimum in zip(stages[1:], DEFAULTS["validationMinimum" if validation else "selectionMinimum"]):
        count, pf, net, _ = stage
        if count < minimum or pf is None or pf < FLOOR[tp_range_of(step)] or net <= 0:
            return False
    return True


def select(configs):
    # Rank by the weakest delivered post-Base PF, then by sample size.
    def score(i):
        stages = configs[i][4]
        return min(s[1] for s in stages[1:]), stages[-1][0]

    chosen, used = [], set()
    for i in sorted((i for i, c in enumerate(configs) if qualifies(c)), key=score, reverse=True):
        name, side, step, ratio, _ = configs[i]
        family = (name, side, tp_range_of(step))
        if family not in used:
            chosen.append(i)
            used.add(family)
    return chosen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--june", action="store_true", help="Second study, June 1–15 with June 16–27 held out")
    parser.add_argument("--july", action="store_true", help="July 1–15 with July 16–27 held out")
    args = parser.parse_args()
    periods = (("2026-06", 0, 15), ("2026-06", 15, 12)) if args.june else PERIODS
    if args.july:
        periods = (("2026-07", 0, 15), ("2026-07", 15, 12))
    with ProcessPoolExecutor(2) as pool:
        train, test = pool.map(period, [(args.data, p) for p in periods])
    chosen = select(train["configs"])
    confirmed = [i for i in chosen if qualifies(test["configs"][i], True)]
    args.out.write_text(
        json.dumps(
            dict(train=train, test=test, chosen=chosen, confirmed=confirmed),
            separators=(",", ":"),
            allow_nan=False,
        )
    )
    print("Selected", chosen, "confirmed", confirmed)


if __name__ == "__main__":
    main()
