"""Regression checks for the optional pandas-based tick replay."""

import sys
import tempfile
from pathlib import Path
from dataclasses import replace
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import x01_ten_second as replay


def test_frames():
    d = replay.pd.DataFrame(
        dict(transact_time=[0, 9999, 20000], price=[99, 100, 101], quantity=[1, 2, 1])
    )
    b = replay.frames(d, 10)
    assert list(b.c) == [100, 100, 101] and list(b.v) == [3, 0, 1]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "symbol.csv"
        rows = np.array([[i * 1000, 10, 12, 8, 11, 1, 1, 1, 1] for i in range(20)])
        np.savetxt(path, rows, fmt="%d", delimiter=",")
        b = replay.okx_frames(path, 10)
        assert list(b.t) == [0, 10000] and list(b.v) == [10, 10]
        rows[9, -1] = 0
        np.savetxt(path, rows, fmt="%d", delimiter=",")
        with np.testing.assert_raises(ValueError):
            replay.okx_frames(path, 10)


def test_grid():
    specs = [replace(s, hold_min=s.hold_min * 6) for s in replay.GRID]
    assert len(set(s.id for s in specs)) == 252
    b = replay.sc.Bars(np.arange(1442) * 10000, *[np.ones(1442)] * 5)
    trades = replay.sc.simulate(b, np.array([0]), np.array([1]), specs)
    assert len(set(trades["cfg"])) == 252
    for t in trades:
        assert t["entry_i"] == 1 and t["exit_i"] == specs[t["cfg"]].hold_min


if __name__ == "__main__":
    test_frames()
    test_grid()
    print("10s replay checks passed")
