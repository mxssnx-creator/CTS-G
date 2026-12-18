#!/usr/bin/env python3
"""The faster indicator paths (performance 2026-12-17) give bit-identical results to the earlier code, which is kept here as the reference:
the Hull tail against the full weighted-average vectors, and both N-minute aggregations against the per-row generators."""
from pathlib import Path
import math
import random
import sys
import unittest
from operator import mul

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "pulse"))
import indication_extra as ie
import indication_lib as il


def wma_ref(vals, n):
    out = []
    for i in range(len(vals)):
        lo = max(0, i - n + 1)
        w = vals[lo:i + 1]
        out.append(sum(map(mul, range(1, len(w) + 1), w)) / (len(w) * (len(w) + 1) / 2.0))
    return out


def hull_ref(c, n):
    return wma_ref([2 * a - b for a, b in zip(wma_ref(c, max(2, n // 2)), wma_ref(c, n))], max(2, int(math.sqrt(n))))[-3:]


def agg_ref(rows, m):
    if m == 1:
        return [list(r[:5]) for r in rows]
    k, n, out = len(rows) // m, len(rows), []
    for j in range(k):
        hi = n - (k - 1 - j) * m
        blk = rows[hi - m:hi]
        out.append([float(blk[0][0]), max(float(b[1]) for b in blk), min(float(b[2]) for b in blk), float(blk[-1][3]),
                    sum(float(b[4]) for b in blk)])
    return out


def series(rnd, size):
    x, out = 100.0, []
    for _ in range(size):
        x *= 1 + rnd.gauss(0, 0.004)
        out.append(x)
    return out


class IndicatorSpeedups(unittest.TestCase):
    def test_hull_tail_equals_the_full_vectors(self):
        rnd = random.Random(21)
        for _ in range(1500):
            n = rnd.choice((2, 3, 5, 8, 9, 14, 21, 34, 55))
            c = series(rnd, rnd.randint(8, 700))
            self.assertEqual(il._hull_tail(c, n), hull_ref(c, n))

    def test_hull_signal_unchanged(self):
        rnd = random.Random(22)
        for _ in range(300):
            n = rnd.choice((5, 8, 14, 21, 34, 55))
            c = series(rnd, rnd.randint(n + 6, 400))
            rows = [[v, v * 1.002, v * 0.998, v, 10.0] for v in c]
            h = hull_ref([float(r[3]) for r in rows], n)
            atr = il._atr(rows, n)
            s1, s0 = h[-1] - h[-2], h[-2] - h[-3]
            want = None
            if atr > 0 and s1 > 0.05 * atr and s0 <= 0.0:
                want = (1, il._conf(0.6, min(0.2, s1 / atr)))
            elif atr > 0 and s1 < -0.05 * atr and s0 >= 0.0:
                want = (-1, il._conf(0.6, min(0.2, -s1 / atr)))
            self.assertEqual(il.f_hull(rows, n), want if atr > 0 else None)

    def test_aggregations_equal_the_per_row_generators(self):
        rnd = random.Random(23)
        for t in range(400):
            rows = [[100 + rnd.random(), 101 + rnd.random(), 99 + rnd.random(), 100 + rnd.random(), rnd.random() * 1e3]
                    for _ in range(rnd.randint(1, 700))]
            if t % 5 == 0:
                rows = [[int(x) if i % 2 else x for i, x in enumerate(r)] for r in rows]
            for m in (1, 5, 15, 30):
                self.assertEqual(ie._aggregate_rows(rows, m), agg_ref(rows, m))
                il._tls.memo = {}
                self.assertEqual(il._agg(rows, m), agg_ref(rows[-il.rows_for(m):], m))

    def test_extra_aggregation_memo_sees_interior_corrections(self):
        rnd = random.Random(24)
        rows = [[100.0, 101.0, 99.0, 100.0 + rnd.random(), 5.0] for _ in range(300)]
        first = ie._agg(rows, 5)
        rows[100] = [100.0, 140.0, 99.0, 100.0, 5.0]           # an interior correction, same length and newest row
        self.assertEqual(ie._agg(rows, 5), agg_ref(rows, 5))
        self.assertNotEqual(ie._agg(rows, 5), first)


if __name__ == "__main__":
    unittest.main()
