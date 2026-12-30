"""Regression tests for the x01 signal and hourly replay paths."""

import sys
from pathlib import Path
import numpy as np
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import x01_replay as xr
import screen_book as sb
import indication_lib as lib
from flow_patterns import flow


def candles():
    rng = np.random.default_rng(411)
    c = np.exp(rng.normal(0, 0.01, 2600).cumsum())
    c[1300:1320] *= 1.5
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(c, o) + rng.random(len(c)) * 0.01
    l = np.minimum(c, o) - rng.random(len(c)) * 0.01
    return xr.strategy_core.Bars(
        np.arange(1, 2601) * 60000, o, h, l, c, rng.lognormal(size=len(c))
    )


def test_flow():
    b = candles()
    cols = [getattr(b, k) for k in b.__slots__]
    for n in (6, 12, 24):
        full = flow(*cols, n)
        part = flow(*(x[:1501] for x in cols), n)
        for k, v in full.items():
            assert np.array_equal(part[k], v[:1501])
            assert set(v) <= {0, -1, 1} and not np.any(v[:n])
            assert v.any(), k
    for step in (1, 2, 2.5, 3, 3.5, 4, 10, 55):
        sp = xr.strategy_core.ExitSpec(step, 1.5, "runner", 240)
        assert xr.strategy_core.ExitSpec.parse(sp.id) == sp


def test_prices():
    b = candles()
    rows = list(
        map(list, zip(*(getattr(b, k).tolist() for k in ("o", "h", "l", "c", "v"))))
    )
    for name, lane in [
        ("rsirev_n14_t5", 5),
        ("burstfade_n21_t15", 15),
        ("burstfade_n55_t15", 15),
        ("ker_n55_t5", 5),
    ]:
        v, at = sb.states("TEST", b, "lib", name, lane, {})
        expected = []
        width = lib.rows_for(lane)
        for i in at:
            r = (
                lib.LIB[name](rows[max(0, i - width + 1) : i + 1])
                if i + 1 >= width // 2
                else None
            )
            expected.append(int(np.sign(r[0])) if r else 0)
        np.testing.assert_array_equal(v, expected)


def test_scores():
    r = SimpleNamespace(days=3, entry_pf=1)
    at = 4 * 3600000
    close = lambda t, v: (t, "lane|x", "A", 1, v)
    assert xr.core_lane.prior_hour([], at) == "neutral"
    assert (
        xr.core_lane.prior_hour(
            [close(at - 3600000, 1), close(at, -0.002), close(at + 1, 1)], at
        )
        == "weak"
    )
    assert xr.core_lane.prior_hour([close(at, 0.002)], at) == "strong"
    lane = xr.core_lane.LaneRunner(None, print)
    lane.entry_pf = 1.0
    lane.hour_floors = dict(weak=1.0, neutral=1.15, strong=1.5)
    cand = SimpleNamespace(symbol="A", set=SimpleNamespace(id="lane|x"), bar_ms=at)
    key = cand.symbol, cand.set.id, cand.bar_ms
    for active, closes in [
        ("weak", [close(at, -0.002)]),
        ("neutral", []),
        ("strong", [close(at, 0.002)]),
    ]:
        for regime, minimum in lane.hour_floors.items():
            lane.scores[key] = minimum, (regime,)
            assert lane.eligible_hour(cand, closes) == (active == regime)
            lane.scores[key] = minimum - 0.01, (regime,)
            assert not lane.eligible_hour(cand, closes)
    lane._io.shutdown()
    t = 400000000
    tape = [(t - i, "k", "A", 1, 0.01, t - 100) for i in range(25)]
    entries = [{"t": t, "symbol": "A", "set": "k"}]
    assert len(list(xr.score_entries(entries, tape, t + 1, 0, r))) == 1
    tape[-1] = (t + 1, "k", "A", 1, 1, t - 100)
    assert not list(xr.score_entries(entries, tape, t + 1, 0, r))


if __name__ == "__main__":
    test_flow()
    test_prices()
    test_scores()
    print("Causal signals, OHLCV parity and PF tests passed")
