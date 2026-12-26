#!/usr/bin/env python3
"""The report's vectorised gates against a trade-by-trade calculation."""
import os
import sys

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "sim"))
import full_report as fr  # noqa: E402

rng = np.random.default_rng(7)
N, NCFG = 6000, 3
key = rng.integers(0, NCFG * 2, N).astype(np.int32)
ent = rng.integers(0, 12000, N).astype(np.int32)
ex = (ent + rng.integers(1, 400, N)).astype(np.int32)
net = (rng.normal(0.0002, 0.004, N)).astype(np.float32)
sym = np.zeros(N, np.int16)
fr.EVAL_FROM, fr.NH = 6000, 100
nv = len(fr.VARIANTS)
cube = np.zeros((nv, NCFG, 2, 4))
fr.gates(cube, np.zeros((nv, 1, 3)), np.zeros((nv, 100, 3)), key, ent, ex, net, sym, False, NCFG)

want = np.zeros(nv)
for i in np.nonzero(ent >= fr.EVAL_FROM)[0]:
    past = [(ex[j], j) for j in range(N) if key[j] == key[i] and ex[j] <= ent[i]]
    v = [float(net[j]) for _, j in sorted(past)]
    pf = lambda a: (sum(x for x in a if x > 0), -sum(x for x in a if x <= 0))
    ok = lambda a, f: (lambda g, l: g > 0 and g >= f * l)(*pf(a))
    long = [float(net[j]) for t, j in sorted(past) if t > max(0, ent[i] - fr.LONG_MIN)]
    lg, ll = pf(long)
    for n in fr.LAST_N:
        for f in fr.LAST_F:
            want[fr.V[f"last {n} PF>={f:g}"]] += len(v) >= min(n, 10) and ok(v[-n:], f)
    lost = bool(v) and v[-1] <= 0
    want[fr.V["lane rule now: last100>=1.27 after loss"]] += len(v) >= 10 and ok(v[-100:], 1.27) and lost
    want[fr.V["lane rule before: last8>=3 + last15>=1.5"]] += len(v) >= 10 and ok(v[-8:], 3.0) and ok(v[-15:], 1.5)
    want[fr.V["Base 1.27"]] += len(v) >= 25 and lg > 1.27 * ll and lg > 0
    want[0] += 1

got = cube[..., 2].sum(axis=(1, 2))
checked = [i for i, n in enumerate(fr.VARIANTS) if want[i] > 0]
bad = [(fr.VARIANTS[i], int(got[i]), int(want[i])) for i in checked if got[i] != want[i]]
print("checked", len(checked), "gates, scored entries", int(want[0]))
print("FAIL" if bad else "PASS", "gates match the trade-by-trade calculation", bad[:5])
# independence: a Set is judged on its own results only
only = key < 2
alone = np.zeros_like(cube)
fr.gates(alone, np.zeros((nv, 1, 3)), np.zeros((nv, 100, 3)), key[only], ent[only], ex[only], net[only], sym[only], False, NCFG)
own = np.array_equal(alone[:, 0], cube[:, 0])
print("PASS" if own else "FAIL", "a Set's gates do not depend on the other Sets and lanes")
ladder = [got[i] for i, v in enumerate(fr.VARIANTS) if v.startswith("ladder")]
narrow = all(a >= b for a, b in zip(ladder, ladder[1:]))
print("PASS" if narrow else "FAIL", "each ladder stage keeps a part of the one before", [int(x) for x in ladder])
bad = bad or not (own and narrow)
sys.exit(1 if bad else 0)
