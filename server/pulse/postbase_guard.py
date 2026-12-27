"""Forward-only paper entry rules over each Set's settled post-Exec stream."""

from collections import Counter, defaultdict, deque
import math

import auto_set_pf
import exec_lanes
from hour_book import _Lane


def pf(values):
    gain = math.fsum(x for x in values if x > 0)
    loss = -math.fsum(x for x in values if x < 0)
    return gain / loss if loss else math.inf if gain else 0.0


class AdaptiveEnds:
    """Track parallel End windows. Update each threshold only for future judgments."""

    def __init__(self, step, minimum, rules):
        self.minimum = max(minimum, auto_set_pf.ratio_floor(step * 0.1, rules["pfRatio"]))
        self.lanes = exec_lanes.config_of(rules)
        self.windows = [_Lane(w, self.minimum, False, p, n) for w, p, n in self.lanes]
        self.own = [deque(maxlen=w) for w, _, _ in self.lanes]
        self.training = {w: deque(maxlen=200) for w, _, _ in self.lanes}
        self.reference = {lane.n: lane for lane in self.windows}
        self.floors = dict.fromkeys(self.training, self.minimum)
        self.fits = 0
        self.observed = Counter()

    def snapshot(self):
        """Freeze the votes and PF readings used for an entry until its eventual exit."""
        # A failed own-PF check blocks execution only. The shadow stream
        # must still learn when its underlying End window votes to enter.
        shadow = tuple(i for i, lane in enumerate(self.windows) if lane.open)
        votes = tuple(i for i in shadow if not self.own[i] or pf(self.own[i]) >= self.windows[i].bound)
        readings = {
            w: (lane.gain / lane.loss if lane.loss else math.inf if lane.gain else 0.0)
            for w, lane in self.reference.items()
            if len(lane.rows) == w
        }
        return votes, readings, shadow

    def settle(self, snapshot, net):
        _, readings, shadow = snapshot
        for i in shadow:
            self.own[i].append(net)
        for w, at_entry in readings.items():
            samples = self.training[w]
            samples.append((at_entry, net))
            self.observed[w] += 1
            if len(samples) >= 20 and self.observed[w] % 10 == 0:
                choices = [self.minimum + x for x in (0.05, 0.15, 0.3, 0.5)]
                learned = auto_set_pf.fit(samples, 20, self.minimum, choices, 0.05, 0.6)
                self.floors[w] = learned or self.minimum
                self.fits += 1
        for lane in self.windows:
            if not lane.left:
                lane.bound = self.floors[lane.n]
            lane.push(net)


class Portfolio:
    """A paper account. A lane can withdraw its vote without starving its evidence."""

    def __init__(self, rules):
        self.rules = rules
        self.positions = set()
        self.closed = defaultdict(lambda: deque(maxlen=rules["overallN"]))
        self.pause_until = 0
        self.losses = 0
        self.counts = Counter()

    def consider(self, minute, symbol, group, votes, floor):
        past = self.closed[group]
        if not votes:
            reason = "lanes"
        elif len(past) < past.maxlen or pf(past) < floor:
            reason = "overall"
        elif minute < self.pause_until:
            reason = "pause"
        elif symbol in self.positions or len(self.positions) >= self.rules["maxOpen"]:
            reason = "exposure"
        else:
            reason = "accepted"
            self.positions.add(symbol)
        self.counts[reason] += 1
        return reason == "accepted"

    def settle(self, minute, symbol, group, net, accepted):
        self.closed[group].append(net)
        if accepted:
            self.positions.remove(symbol)
            self.losses = self.losses + 1 if net < 0 else 0
            if self.losses >= self.rules["lossLimit"]:
                self.pause_until = minute + 1 + self.rules["pauseMinutes"]
                self.losses = 0
