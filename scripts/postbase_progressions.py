"""Paper-only sizing comparison. All variants see the same pre-entry information."""

import heapq
from collections import Counter, defaultdict, deque
from itertools import groupby

from postbase_study import FLOOR, tp_range_of
import axis_sets
import block_rounds

LABELS = ("Fixed", "Axis", "Block 0.05", "Block 0.10", "Auto Block", "Axis + Auto Block")


def book(ratio):
    return block_rounds.RoundsBook(
        cfg=block_rounds.config_of(
            {
                "enabled": True,
                "auto": True,
                "relations": ["set", "symbol", "type", "step"],
                "autoN": 30,
                "autoMin": 15,
                "autoPf": 1.15,
                "autoRatio": ratio,
                "maxMult": 1.25,
                "counts": {str(n): {"step": True, "maxLevel": 2, "pause": 1} for n in block_rounds.COUNTS},
            }
        )
    )


def choose_ratio(past):
    """Only raise when weighted PF and net improve without increasing drawdown."""
    if len(past) < 20:
        return 0

    def score(i):
        xs = [x[i] for x in past]
        high = total = draw = 0.0
        for x in xs:
            total += x
            high = max(high, total)
            draw = max(draw, high - total)
        return axis_sets.pf(xs) or 0, total, draw

    base = score(0)
    candidates = [(score(i), i) for i in (1, 2)]
    return (
        max(
            (
                (p, net, -draw, -i)
                for (p, net, draw), i in candidates
                if p > max(1.0, base[0]) and net > max(0, base[1]) and draw <= base[2] + 1e-12
            ),
            default=(0, 0, 0, 0),
        )[-1]
        * -1
    )


def compare(period, axis_floor=None):
    """Shadow every Exec position, apply each alternative to the guarded entries only."""
    books = [book(0.05), book(0.10)]
    axis = axis_sets.config_of(
        {
            "enabled": True,
            "n": 30,
            "minN": 15,
            "margin": 1.05,
            "combos": True,
            "vol": "floor",
            "vmin": 0.5,
            "vmax": 1.25,
            "strict": True,
        }
    )
    eligible = {(a, sym, i) for a, _, sym, i, *_ in period["guard"]["trades"]}
    history = defaultdict(lambda: deque(maxlen=200))
    past = defaultdict(lambda: deque(maxlen=30))
    keys, pending, ledger = {}, [], []
    selected, raised = Counter(), Counter()

    def flush(t):
        while pending and pending[0][0] < t:
            end, sym, i, entry, net, m1, m2 = heapq.heappop(pending)
            history[i].append((end, entry, net))
            past[i].append((net, net * m1, net * m2))
            for procedure in books:
                procedure.closed((entry, sym, i), net)

    for t, orders in groupby(period["trades"], key=lambda r: r[0]):
        flush(t)
        for row in sorted(orders, key=lambda x: (x[2], x[3])):
            entry, end, sym, i, net, _ = row
            identity = (entry, sym, i)
            name, side, step, _, _ = period["configs"][i]
            if (i, sym) not in keys:
                # The paper Set index includes the full configured path and
                # hold. Matching signal/side/TP/SL can still be sibling Sets.
                keys[i, sym] = block_rounds.keys_of(
                    sym, side, name, "base", step, "exec", f"paper-set:{i}"
                )
            mult, why = [1.0], []
            for procedure in books:
                factor, reasons = procedure.ask(keys[i, sym])
                procedure.opened(identity, keys[i, sym], factor)
                mult.append(factor)
                why.append(reasons)
            if identity in eligible:
                exits, entries, nets = zip(*history[i]) if history[i] else ((), (), ())
                required = axis_floor(step) if axis_floor else FLOOR[tp_range_of(step)]
                result = axis_sets.choose(exits, entries, nets, required, axis)
                volume = result["vol"] if result["allow"] and len(nets) >= axis.min_n else 0
                k = choose_ratio(past[i])
                selected[k] += 1
                for reason in set(why[0] + why[1]):
                    raised[reason.split(":")[0]] += 1
                ledger.append(
                    [
                        *row,
                        [1, volume, mult[1], mult[2], mult[k], min(1.25, volume * mult[k])],
                        result["setting"],
                        k,
                        why,
                    ]
                )
            heapq.heappush(pending, (end, sym, i, entry, net, *mult[1:]))
    flush(float("inf"))
    details = []
    for ratio, procedure in zip((0.05, 0.10), books):
        summary = defaultdict(Counter)
        for gid, group in procedure.groups.items():
            relation, _, _, n = gid.split("\t")
            summary[relation, int(n)].update({k: group[k] for k in ("blocks", "lost", "raises", "recovered")})
            summary[relation, int(n)]["open"] += int(group["level"] > 0)
        details.extend([ratio, r, n, dict(v)] for (r, n), v in sorted(summary.items()))
    return dict(labels=LABELS, ledger=ledger, procedures=details, selected=selected, raised=raised)
