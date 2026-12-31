"""Regression cases for independent absolute stops and 10-second execution."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "server/pulse"), str(ROOT / "scripts")]
from x01_gate import decode, aligned
from x01_fill_replay import label_for
from channel_patterns import channels
import screen_book, lane_book, core_lane, signed_lanes
from core_engine import CoreConfig
from block_matrix import BlockMatrix
from relate_matrix import RelateMatrix
import strategy_core as sc


def frame():
    return [dict(t=i * 10, o=100, h=100, l=100, c=100, v=1) for i in range(18)]


class Frames(unittest.TestCase):
    def test_paper_preset(self):
        rows = json.loads((ROOT / "scripts/x01_tp_study.json").read_text())
        profile = json.loads((ROOT / "server/pulse/x01_screen.json").read_text())
        books = screen_book.selected(0.001, {}, profile + rows)
        self.assertEqual(len(set(map(label_for, books))), len(books))
        self.assertTrue({1, 2, 3, 4}.issubset({b["steps"][0] for b in books}))
        signed_lanes.validate({}, books, 18)
        for book in screen_book.selected(0.001, {}, rows):
            windows, floor = signed_lanes.parameters(book, {})
            self.assertIn(45, windows)
            self.assertGreater(floor, 1)

    def test_exact_grid(self):
        specs = [
            sc.ExitSpec(s, 0, "off", 1, stop_bps=b)
            for s in range(1, 5)
            for b in sc.STOP_BPS
        ]
        self.assertEqual(len({s.id for s in specs}), 60)
        for s in specs:
            self.assertEqual(sc.ExitSpec.parse(s.id), s)
            self.assertEqual(s.fracs()[1], s.stop_bps / 10000)
        self.assertEqual(sc.ExitSpec.parse("s1:r0.5:off:h1").fracs()[1], 0.002)
        for bad in [11, 85, True, -1]:
            with self.assertRaises(ValueError):
                sc.ExitSpec(1, 0, "off", 1, stop_bps=bad)

    def test_bars(self):
        for bad in (
            frame()[1:],
            frame()[:-1] + frame()[:1],
            [dict(r, l=101) for r in frame()],
        ):
            with self.assertRaises(ValueError):
                decode(bad, 0, 180)
        a = decode(frame()[::-1], 0, 180)
        with TemporaryDirectory() as d:
            p = Path(d) / "BTC_USDT.npy"
            np.save(p, a)
            m, b = aligned(Path(d), 3)
            self.assertEqual(m["BTC-USDT"].v.tolist(), [6] * 3)
            fast = b["BTC-USDT"]
            spec = sc.ExitSpec(1, 0, "off", 1, stop_bps=15)
            tr = sc.simulate(fast, [5], [1], [spec], frame_seconds=10)
            self.assertEqual((tr[0]["entry_i"], tr[0]["exit_i"]), (6, 11))
            np.save(p, np.delete(a, 5, axis=1))
            with self.assertRaises(ValueError):
                aligned(Path(d), 3)

    def test_signal_to_fill(self):
        rows = frame()
        rows[6].update(l=99.84, h=101)
        with TemporaryDirectory() as d:
            np.save(Path(d) / "ETH_USDT.npy", decode(rows, 0, 180))
            m, b = aligned(Path(d), 3)
            books = screen_book.selected(
                0.001,
                {},
                [
                    dict(
                        config=["channel", "volume-cross:12", 1, 1, 1, 0, 1, "off"],
                        hold=1,
                        stopBps=i,
                        weight=1,
                    )
                    for i in (15, 20)
                ],
            )
            self.assertNotEqual(*map(label_for, books))
            with patch(
                "screen_book.edges", return_value=(np.array([0]), np.array([1]))
            ):
                a, c = [lane_book.entries(m, 0.001, x, execution=b)[0] for x in books]
                self.assertEqual((a["t"], a["exit"]), (60000, 70000))
                self.assertAlmostEqual(a["net"], -0.0025)
                self.assertAlmostEqual(c["net"], 0.001)
                self.assertEqual(core_lane.candidate(a, 0.001).set.sl, 0.0015)
                self.assertEqual("lane|" + a["set"], label_for(books[0]))
                b["ETH-USDT"].v[6] = 0
                self.assertFalse(lane_book.entries(m, 0.001, books[0], execution=b))

    def test_dca_uses_next_traded_frame(self):
        import real_dca

        a = decode(frame(), 0, 180)
        a[4, 6] = a[3, 6] = a[1, 7] = a[3, 7] = 99.9
        b = sc.Bars(*a)
        row = dict(
            t=60000,
            exit=80000,
            side=1,
            step=1,
            ratio=0,
            trail="off",
            hold=1,
            stopBps=20,
            net=-0.001,
        )
        self.assertIsNotNone(real_dca.addon(row, b, 0.001, 10000))
        b.v[7] = 0
        self.assertIsNone(real_dca.addon(row, b, 0.001, 10000))

    def test_causal(self):
        a = decode(frame(), 0, 180)
        a[4] += np.sin(np.arange(18))
        a[2] += 1
        a[3] -= 1
        part = channels(*a[:, :14], 6)
        for k, z in channels(*a, 6).items():
            np.testing.assert_array_equal(part[k], z[:14])
        params = signed_lanes.parameters(
            dict(steps=[1], stageFit=dict(endN=10, additionalEndN=[20, 40])),
            dict(additionalEndN=[30]),
        )
        self.assertEqual(params[0], (10, 20, 40))

    def test_tied_block(self):
        cfg = CoreConfig(block_window=3, block_counts=(1,), block_complete_groups=True)
        for pair in ((-10, 1), (1, -10)):
            rows = [
                (x, "s", str(i), 1, v, x - 1)
                for i, (x, v) in enumerate(zip((2, 2, 4, 6, 8), (*pair, 1, 1, 1)))
            ]
            result = BlockMatrix(cfg, [rows], 1).evaluate(("overall", "*"), 8)
            self.assertEqual(sum(r[2] for r in result), 0)

    def test_relate_minimum_event(self):
        cfg = CoreConfig(relate_samples=10, relate_stride=4)
        rows = [
            (2 * i + 2, "s", "A", 1, v, 2 * i + 1)
            for i, v in enumerate([-1, 2] * 9 + [-1])
        ]
        rows.extend(
            [(40, "s", s, 1, 2, 39) for s in ("A", "B")] + [(42, "s", "A", 1, -1, 41)]
        )
        code, n, bonus = RelateMatrix(BlockMatrix(cfg, [rows], 1)).evaluate(
            ("overall", "*"), 42
        )
        self.assertEqual((code, n), (1, 11))
        self.assertGreater(bonus, 0)


if __name__ == "__main__":
    unittest.main()
