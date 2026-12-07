"""Offline replay/live lifecycle invariants; no account or network access."""
import os
import sys
import types

from common import ROOT, T0, SMALL, overlay

sys.path.insert(0, os.path.join(ROOT, "scripts"))
import stage_eval as sg
import set_engine as se
from trade_sim import settlement_hours


def realized_hours_do_not_borrow_future_closes():
    rows = [{"t_in": 60, "t": 7200, "net": .03},
            {"t_in": 120, "t": 3600, "net": -.01},
            {"t_in": 3660, "t": 7260, "net": .02}]
    held = [{"t_in": 180, "mark_net": -.5}]
    got = settlement_hours(rows, held, [0, 3600, 7200])
    actual = [(r["orders"], r["opened"], r["net_pct"], r["exec_pf"]) for r in got]
    expected = [(1, 3, -1., 0.), (1, 1, 3., 99.), (1, 0, 2., 99.)]
    return actual == expected, f"exit-hour close/open/net/PF={actual}"


def axis_windows_follow_settlement_order():
    # Entry-ordered paths close at 30, 10, 20. The newest loss must
    # pause Axis, and the last two returns have PF 1/2, not PF 2.
    rows = [(30, -2.0), (10, 2.0), (20, 1.0), (99, 100.0)]
    pause = sg.axis_allows(rows, 30, (0, 1.0, 1), 0)
    window = sg.axis_allows(rows, 30, (2, 1.0, 0), 0)
    before = sg.axis_allows(rows, 20, (2, 1.0, 0), 0)
    return not pause and not window and before, f"pause={pause}, last2={window}, earlier={before}"


def held_positions_consume_axis_slots_until_the_end():
    b = se.SetBook()
    b.load(overlay(**{**SMALL, "stagesEnabled": False, "mainGateEnabled": False,
        "setStepMax": 2, "setSlRatios": [1], "groupGate": False,
        "minPfStepAuto": False, "timeStopS": 21600}))
    st = next(x for x in b.by_idx if x.kind == "base" and x.side in (0, 1))
    st.idx = 0
    b.by_idx, b.packs = [st], [st.pack]
    hour = float(int(T0) // 3600 * 3600)
    names = ["A-USDT", "B-USDT", "C-USDT"]
    bars = {s: [[100., 100., 100., 100., 1.] for _ in range(60)] for s in names}
    times = {s: [int(hour) + i * 60 for i in range(60)] for s in names}
    shadow = {s: (0, {st.pack: [1] * 60}, {st.pack: [.9] * 60}, {}) for s in names}
    saved = sg.gate_metrics, sg.gate_until, sg.axis_judge, se.SetLane.scan
    entries = []
    observed_signal_tapes = []
    native_scan = se.SetLane.scan

    def scan(lane, *args, **kwargs):
        entries.append(lane)
        start, _, _, directions, confidence, _, _, candidates, _ = args
        original = shadow[lane.symbol]
        observed_signal_tapes.append(directions is original[1][st.pack] and confidence is original[2][st.pack]
                                     and tuple(candidates) == (start,))
        return native_scan(lane, *args, **kwargs)

    try:
        sg.gate_metrics = lambda *_: (True, (True, 2., 1, 0, 0), 1, 2.)
        sg.gate_until = lambda *_: float("inf")
        sg.axis_judge = lambda *_: (True, 2., 1.)
        se.SetLane.scan = scan
        coord = types.SimpleNamespace(slot_cap=lambda *a, **kw: 1)
        counts = []
        for include in (False, True):
            entries.clear()
            rows = sg.execute(b, names, bars, times, shadow,
                types.SimpleNamespace(cf=b.cost_pct / 100), [hour],
                refresh_s=0, include_open=include, axis_coord=coord)
            counts.append((len(entries), sum(bool(r.get("open_at_end")) for r in rows)))
    finally:
        sg.gate_metrics, sg.gate_until, sg.axis_judge, se.SetLane.scan = saved
    ok = counts == [(1, 0), (1, 1)] and observed_signal_tapes == [True, True]
    return ok, f"entries/open rows={counts}, reused original single-candidate tapes={observed_signal_tapes}"


def stage_grid_does_not_skip_axis_admission():
    from stage_grid import StageGrid

    b = se.SetBook()
    b.load(overlay(**{**SMALL, "stagesEnabled": False, "mainGateEnabled": False,
        "setStepMax": 2, "setSlRatios": [1], "groupGate": False,
        "minPfStepAuto": False, "timeStopS": 21600}))
    st = next(x for x in b.by_idx if x.kind == "base" and x.side in (0, 1))
    st.idx = 0
    b.by_idx, b.packs = [st], [st.pack]
    b.stage_grid = StageGrid.from_settings({})
    hour = float(int(T0) // 3600 * 3600)
    names = ["A-USDT"]
    bars = {names[0]: [[100., 100., 100., 100., 1.] for _ in range(60)]}
    times = {names[0]: [int(hour) + i * 60 for i in range(60)]}
    shadow = {names[0]: (0, {st.pack: [1] + [0] * 59}, {st.pack: [.9] * 60}, {})}
    saved = sg.gate_metrics, sg.axis_judge, sg.grid_at, se.SetLane.scan
    judged, entered = [], []

    def deny_axis(*args, **kwargs):
        judged.append(args[3].id)
        return False, 0.0, 1.0

    def scan(lane, *args, **kwargs):
        entered.append(lane.symbol)
        return []

    try:
        sg.gate_metrics = lambda *_: (True, (True, 2., 1, 0, 0), 1, 2.)
        sg.axis_judge = deny_axis
        sg.grid_at = lambda *_args, **_kwargs: types.SimpleNamespace(path=())
        se.SetLane.scan = scan
        coord = types.SimpleNamespace(slot_cap=lambda *a, **kw: 1)
        sg.execute(b, names, bars, times, shadow,
            types.SimpleNamespace(cf=b.cost_pct / 100), [hour],
            refresh_s=0, axis_coord=coord)
    finally:
        sg.gate_metrics, sg.axis_judge, sg.grid_at, se.SetLane.scan = saved
    ok = bool(judged) and not entered
    return ok, f"Axis checks={judged}; admitted entries after Axis denial={entered}"


CHECKS = [("replay-runtime." + fn.__name__.replace("_", "-"), fn) for fn in (
    axis_windows_follow_settlement_order, held_positions_consume_axis_slots_until_the_end,
    stage_grid_does_not_skip_axis_admission, realized_hours_do_not_borrow_future_closes)]
