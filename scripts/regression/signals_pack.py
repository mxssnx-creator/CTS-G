"""Signals as Set-engine packs (owner 2026-11-14): every (source, range, timeframe) of signal_sources is its own pack sig-<source>-<range>-t<tf> that runs the
same Sets, stage chain, last-N windows and lanes as every other pack."""
from common import SMALL, T0, overlay, synth_bars  # noqa: F401  (common sets sys.path)
import signal_packs as sp
import signal_sources as ss
import set_engine as se


def _rows_ms(bars, close_last):
    """[t_ms, o, h, l, c, v] rows of 1m bars whose last bar closes at close_last (seconds)."""
    n = len(bars)
    return [(int(round((close_last - 60.0 * (n - k)) * 1000.0)),) + tuple(float(x) for x in b) for k, b in enumerate(bars)]


def the_signal_is_the_sources_onset_on_its_own_window():
    """On every 1m bar the pack's signal equals signal_sources.onsets of the same 1m rows the pack reads (its window), at the bar that completes a timeframe bar,
    and nothing on the bars in between, for every supported source, range and timeframe on a synthetic walk."""
    bars = synth_bars(7, 900, drift=0.0002, vol=0.003)
    close0 = float(int(T0 // 1800) * 1800)                  # the first bar closes on a 30-minute boundary
    bad, fired = [], 0
    for src in ss.SOURCES:
        for rng in ss.RANGES:
            for tf in ss.TIMEFRAMES:
                pk = sp.pack_name(src, rng, tf)
                w = sp.window_minutes(pk)
                for i in range(1, len(bars), 3 if tf == 1 else 1):
                    close = close0 + 60.0 * i
                    got = sp.signal(bars, i, close, pk)
                    lo = max(0, i + 1 - w)
                    want = ss.onsets(_rows_ms(bars[lo:i + 1], close), src, rng, tf).get(int(round(close * 1000.0)), 0)
                    if got[0] != want:
                        bad.append((pk, i, got[0], want))
                    fired += bool(got[0])
    return not bad and fired > 50, f"{fired} signals over {sp.MAX_PACKS} packs, mismatches {len(bad)} {bad[:3]}"


def the_signal_never_reads_a_later_bar():
    """Appending bars after bar i (even absurd ones) never changes the signal at i."""
    bars = synth_bars(11, 700, vol=0.004)
    close0 = float(int(T0 // 1800) * 1800)
    later = bars + [[b[3], b[3] * 3, b[3] * 0.3, b[3] * 2, 9e9] for b in bars[-5:]]
    bad = []
    for pk in (sp.pack_name("ema-cross", "short", 5), sp.pack_name("donchian", "medium", 15), sp.pack_name("rsi-reversal", "short", 1)):
        for i in range(1, len(bars)):
            if sp.signal(bars, i, close0 + 60.0 * i, pk) != sp.signal(later, i, close0 + 60.0 * i, pk):
                bad.append((pk, i))
    return not bad, f"changed by later bars: {bad[:3]}"


def every_signal_pack_is_its_own_set_grid_at_the_signals_floor():
    """stratSignals + signalConfigs: each (source, range, timeframe) is one pack with its entry's step range, SL ratios and types; its Sets ask minPfSignals;
    an unknown source is dropped and listed; off = no Signals pack."""
    cfg = [{"sources": ["ema-cross", "donchian", "nope"], "ranges": ["short"], "timeframes": [5, 15], "stepMin": 6, "stepMax": 9, "slRatios": [0.5, 1.0],
            "types": ["base", "trail"]}]
    b = se.SetBook()
    b.load(overlay(**{**SMALL, "stratSignals": True, "signalConfigs": cfg, "stratIndications": False, "stratGeneral": False}))
    sig = [p for p in b.packs if p.startswith(sp.PREFIX)]
    sets = [st for st in b.by_idx if st.pack in sig]
    steps = {st.step for st in sets if st.kind == "base"}
    ratios = {round(st.sl_ratio, 2) for st in sets if st.kind == "base"}
    kinds = {st.kind for st in sets}
    floors = {b.floor_for(20, st.pack, st) for st in sets}
    off = se.SetBook()
    off.load(overlay(**{**SMALL, "stratSignals": False, "signalConfigs": cfg}))
    dropped = [d["name"] for d in b.signal_report["dropped"]]
    ok = (sorted(sig) == sorted(sp.pack_name(s, "short", tf) for s in ("ema-cross", "donchian") for tf in (5, 15)) and steps == {6, 7, 8, 9}
          and ratios == {0.5, 1.0} and kinds <= {"base", "trail"} and "exit" not in kinds and floors == {b.signal_min_pf} and b.signal_min_pf >= 2.2
          and any("nope" in d for d in dropped) and not any(p.startswith(sp.PREFIX) for p in off.packs) and all(se.is_signal_pack(p) for p in sig))
    return ok, f"packs {sig}; steps {sorted(steps)}; ratios {sorted(ratios)}; kinds {sorted(kinds)}; floors {sorted(floors)}; dropped {dropped}"


def a_signal_pack_reads_only_its_own_source():
    """The replay's signals of one Signals pack are identical whether it runs alone or next to every other pack (indications, general, the other Signals packs)."""
    bars = synth_bars(5, 1200, drift=0.0003, vol=0.003)
    base_ts = float(int(T0 // 1800) * 1800)
    pk = sp.pack_name("macd-cross", "short", 5)
    others = ["indications", "general"] + [sp.pack_name(s, "medium", 15) for s in ("ema-trend", "obv-trend")]
    b = se.SetBook()
    b.load(overlay(**SMALL))
    settings = dict(b.ind_settings)
    alone = se.pack_signals(bars, [pk], settings, base_ts, 50)[pk]
    mixed = se.pack_signals(bars, [pk] + others, settings, base_ts, 50)[pk]
    fired = sum(1 for x in alone if x[0])
    return alone == mixed and fired > 0, f"{fired} signals of {pk}; identical next to {len(others)} other packs: {alone == mixed}"


def blocks_equal_completed_bars():
    """The fast aggregation (signal_packs._blocks, slices) gives exactly signal_sources.completed_bars on contiguous minutes, for every timeframe and start phase."""
    bars = synth_bars(13, 400, vol=0.003)
    bad = []
    for start in range(0, 31):
        close = float(int(T0 // 1800) * 1800) + 60.0 * (399 + start)
        rows = _rows_ms(bars, close)
        for tf in (5, 15, 30):
            if sp._blocks(rows, tf) != ss.completed_bars(rows, tf):
                bad.append((start, tf))
    return not bad, f"phases x timeframes differing: {bad[:5]}"


def the_signal_memo_keeps_only_signalling_packs_and_answers_the_same():
    """Memory (2026-11-14): a memo row keeps only the packs that signalled on that bar; a pass answered from the memo equals a pass computed bar by bar, for
    every pack, and the rows are smaller than the pack list."""
    bars = synth_bars(17, 900, drift=0.0003, vol=0.003)
    base_ts = float(int(T0 // 1800) * 1800)
    b = se.SetBook()
    b.load(overlay(**{**SMALL, "stratTrend": True, "stratReversion": True}))
    packs = list(b.packs) + [sp.pack_name("ema-cross", "short", 5), sp.pack_name("rsi-reversal", "short", 1)]
    settings = dict(b.ind_settings)
    plain = se.pack_signals(bars, packs, settings, base_ts, 120)
    cache = {}
    first = se.pack_signals(bars, packs, settings, base_ts, 120, cache=cache, salt=3)
    again = se.pack_signals(bars, packs, settings, base_ts, 120, cache=cache, salt=3)
    width = sum(len(v) for v in cache.values()) / max(1, len(cache))
    no_empty = all(v != se._NO_SIGNAL for row in cache.values() for v in row.values())
    ok = plain == first == again and width < len(packs) and no_empty and any(cache.values())
    return ok, f"identical {plain == first == again}; {width:.2f} of {len(packs)} packs per memo row; empty entries kept: {not no_empty}"


def the_signal_memo_preserves_utc_alignment():
    """Equal OHLCV under another UTC close phase is not the same input. Warm,
    saved/restored and worker-backed memos must match a cold causal calculation."""
    import os
    import pickle
    import tempfile
    import signal_pool
    bars = synth_bars(17, 420, drift=0.0003, vol=0.003)
    packs = [sp.pack_name("ema-cross", "short", 5)]
    base = float(int(T0 // 1800) * 1800)
    cache = {}
    first = se.pack_signals(bars, packs, {}, base, 40, cache=cache, salt=3)
    want = se.pack_signals(bars, packs, {}, base + 60, 40)
    shifted = sum(x != y for x, y in zip(first[packs[0]], want[packs[0]]))
    try:
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "memo.bin")
            se.save_signal_cache(path, 3, {"A": cache})
            restored = se.load_signal_cache(path, 3)["A"]
            warm = se.pack_signals(bars, packs, {}, base + 60, 40, cache=restored, salt=3)
            worker = se.pack_signals(bars, packs, {}, base + 60, 40, cache=cache, salt=3, workers=2)
            # An unchanged timestamp/window remains a cache hit; the fix does
            # not discard memoization just to make the cold comparison pass.
            real = se.bar_signal
            def unexpected(*args, **kwargs):
                raise AssertionError("unchanged UTC window was recomputed")
            se.bar_signal = unexpected
            try:
                again = se.pack_signals(bars, packs, {}, base + 60, 40, cache=cache, salt=3)
            finally:
                se.bar_signal = real
            with open(path, "wb") as stream:
                pickle.dump({"v": 1, "salt": 3, "symbols": {"A": cache}}, stream)
            old = se.load_signal_cache(path, 3)
    finally:
        signal_pool.shutdown()
    ok = shifted > 0 and want == warm == worker == again and old == {}
    return ok, f"different UTC phase changes {shifted} onsets; cold/warm/restored/worker equal {want == warm == worker == again}; old memo rejected {old == {}}"


def slow_timeframes_read_two_warm_ups():
    """Slow legacy Signals retain two warm-ups. Finite-window reversal Signals require the current and previous states."""
    short = []
    for src in ss.SOURCES:
        for rng in ss.RANGES:
            for tf in ss.TIMEFRAMES:
                pk = sp.pack_name(src, rng, tf)
                warmup = ss.warmup_bars(src, rng)
                actual = sp.window_minutes(pk)
                if src in ss.REVERSAL_SOURCES:
                    if actual != (warmup + 1) * tf:
                        short.append(pk)
                elif actual < (2 * warmup + 2) * tf:
                    short.append(pk)
    return not short, f"packs outside their completed-bar warm-up contract: {short[:5]}"


def the_long_range_is_slower_and_asked_for_by_name():
    """Owner 2026-12-18 "Short, Medium, Long for Signals": every source has a long range whose warm-up is longer than its medium one; an entry without "ranges"
    still expands to short + medium only (the shipped grids are unchanged), an entry naming "long" gets its own long packs."""
    slower = all(ss.warmup_bars(s, "long") > ss.warmup_bars(s, "medium") > 0 for s in ss.SOURCES)
    plain = sp.expand([{"sources": ["ema-cross"], "timeframes": [1]}], 2, 12, float, [1.0])["packs"]
    named = sp.expand([{"sources": ["ema-cross"], "ranges": ["long"], "timeframes": [1]}], 2, 12, float, [1.0])["packs"]
    bars = synth_bars(5, 900, drift=0.0003, vol=0.003)
    closes = [b[3] for b in bars]
    differ = ss.states(closes, "ema-cross", "long") != ss.states(closes, "ema-cross", "medium")
    ok = slower and plain == ["sig-ema-cross-short-t1", "sig-ema-cross-medium-t1"] and named == ["sig-ema-cross-long-t1"] and differ
    return ok, f"long slower={slower} plain={plain} named={named} states differ={differ}"


def signal_floors_by_range_and_type():
    """minPfSignalsBy: a Signals Set asks the floor of its source range and Set type ({range: PF} or {range: {kind | "*": PF}}), bounded to
    [MIN_PF_FLOOR, 5]; a range without an entry keeps minPfSignals; other packs never read it."""
    cfg = [{"sources": ["ema-cross"], "ranges": ["short", "medium", "long"], "timeframes": [1], "stepMin": 2, "stepMax": 4, "types": ["base", "trail"]}]
    b = se.SetBook()
    b.load(overlay(stratSignals=True, minPfStepAuto=False, signalConfigs=cfg, minPfSignalsBy={"short": 1.3, "long": {"trail": 1.1, "*": 1.6}, "medium": {"trail": 0.2}}))
    got = {}
    for st in b.by_idx:
        if st.pack.startswith("sig-"):
            got.setdefault((st.pack.split("-")[-2], st.kind), b.floor_of(st))
    lowest = se.pf_floor(0.2)
    want = {("short", "base"): (1.3, "signals-range"), ("short", "trail"): (1.3, "signals-range"), ("long", "base"): (1.6, "signals-range"),
            ("long", "trail"): (1.1, "signals-range"), ("medium", "trail"): (lowest, "signals-range"), ("medium", "base"): (b.signal_min_pf, "signals")}
    other = [b.floor_of(st) for st in b.by_idx if not st.pack.startswith("sig-")][:3]
    # a reload that changes only these floors must re-evaluate: the signature has to move, and only with the floors
    sig = []
    for by in (None, {"short": 1.3}, {"short": 1.4}, {"short": {"trail": 1.4}}, {"short": {"trail": 1.4}}):
        x = se.SetBook()
        x.load(overlay(stratSignals=True, minPfStepAuto=False, signalConfigs=cfg, **({"minPfSignalsBy": by} if by else {})))
        sig.append(x._evaluation_config)
    moves = len(set(sig)) == 4 and sig[3] == sig[4]
    ok = got == want and all(src != "signals-range" for _f, src in other) and moves
    return ok, f"floors={got} other={other} signature moves with the floors={moves}"


def signal_entries_hold_their_own_time_exits():
    """A Signals entry's holdMinutes is its base / Exit Sets' max hold and trailTimeExit false leaves its trailing Sets without a time exit; Sets of an entry
    without those keys keep the engine's holds."""
    cfg = [{"label": "own", "sources": ["ema-cross"], "ranges": ["short"], "timeframes": [1], "stepMin": 2, "stepMax": 4, "types": ["base", "exit", "trail"],
            "holdMinutes": 45, "trailTimeExit": False},
           {"label": "plain", "sources": ["macd-cross"], "ranges": ["short"], "timeframes": [1], "stepMin": 2, "stepMax": 4, "types": ["base", "exit", "trail"]}]
    b = se.SetBook()
    b.load(overlay(stratSignals=True, trailTimeExit=True, exitSetHoldBars=0, signalConfigs=cfg))
    got = {}
    for st in b.by_idx:
        if st.pack.startswith("sig-"):
            got.setdefault((st.pack.split("-")[1], st.kind), b.hold_bars_for(st))
    never = se.HOLD_NEVER
    ok = (got.get(("ema", "base")) == 45 and got.get(("ema", "exit")) == 45 and got.get(("ema", "trail")) == never
          and got.get(("macd", "base")) == 0 and got.get(("macd", "trail")) not in (never, 45) and b.configured_hold_max >= 45)
    return ok, f"holds={got} configured_hold_max={b.configured_hold_max}"


def the_researched_sources_fire_on_their_pattern():
    """Owner 2026-12-18 (CTS-H, arXiv 2607.09426): act-breakout / conf-breakout fire on a channel break (with activity / with the slow trend), trend-eff on
    an efficient move with its trend, qh-fade / qh-follow only on the bar that opens a quarter hour (fade against, follow with its body); a flat series fires nothing."""
    T = 1791460800000                                           # a quarter-hour boundary
    n = 120
    flat = [100.0 + 0.05 * ((i * 7) % 5 - 2) for i in range(n)]
    def cols(c, vol=None, spike=None):
        o = [c[0]] + c[:-1]
        h = [max(a, b) + 0.02 for a, b in zip(o, c)]
        lo = [min(a, b) - 0.02 for a, b in zip(o, c)]
        v = list(vol or [10.0] * len(c))
        if spike is not None:
            v[spike] = 60.0
        return h, lo, v, o
    up = flat[:100] + [100.0 + 0.4 * k for k in range(1, 21)]     # a steady climb out of the range
    res = {}
    for src in ("act-breakout", "conf-breakout", "trend-eff"):
        h, lo, v, o = cols(up, vol=[10.0] * 100 + [40.0] * 20)
        st = ss.states(up, src, "short", h, lo, v, o, [T + 60000 * i for i in range(n)])
        res[src] = (max(st[100:]), min(st))
        h, lo, v, o = cols(flat)
        res[src + ":flat"] = any(ss.states(flat, src, "short", h, lo, v, o, [T + 60000 * i for i in range(n)]))
    jump = list(flat)
    for k in (60, 67):                                           # minute 60 opens a quarter hour (T + 60 min), minute 67 does not
        jump[k] = jump[k - 1] + 1.5
        for j in range(k + 1, n):
            jump[j] += 1.5
    h, lo, v, o = cols(jump)
    v[60] = v[67] = 60.0
    times = [T + 60000 * i for i in range(n)]
    fade = ss.states(jump, "qh-fade", "short", h, lo, v, o, times)
    follow = ss.states(jump, "qh-follow", "short", h, lo, v, o, times)
    ok = (res["act-breakout"][0] == 1 and res["conf-breakout"][0] == 1 and res["trend-eff"][0] == 1
          and not any(res[k] for k in res if k.endswith(":flat"))
          and fade[60] == -1 and follow[60] == 1 and fade[59] == 0 and fade[65] == -1 and fade[66] == 0 and fade[67] == 0 and follow[67] == 0)
    # minute 67's move (same size and volume) is not at a boundary: no event; with the clock shifted by one minute minute 60 is not either
    no_off_boundary = ss.states(jump[:66] + jump[66:], "qh-fade", "short", h, lo, v, o, [t + 60000 for t in times])
    ok = ok and no_off_boundary[60] == 0
    return ok, f"{res}; fade@59/60/67={fade[59]}/{fade[60]}/{fade[67]} follow@60={follow[60]}; shifted clock fade@60={no_off_boundary[60]}"


CHECKS = [
    ("signals-pack.the-researched-sources-fire-on-their-pattern", the_researched_sources_fire_on_their_pattern),
    ("signals-pack.the-long-range-is-slower-and-asked-for-by-name", the_long_range_is_slower_and_asked_for_by_name),
    ("signals-pack.signal-floors-by-range-and-type", signal_floors_by_range_and_type),
    ("signals-pack.signal-entries-hold-their-own-time-exits", signal_entries_hold_their_own_time_exits),
    ("signals-pack.the-signal-memo-preserves-utc-alignment", the_signal_memo_preserves_utc_alignment),
    ("signals-pack.slow-timeframes-read-two-warm-ups", slow_timeframes_read_two_warm_ups),
    ("signals-pack.the-signal-memo-keeps-only-signalling-packs-and-answers-the-same", the_signal_memo_keeps_only_signalling_packs_and_answers_the_same),
    ("signals-pack.blocks-equal-completed-bars", blocks_equal_completed_bars),
    ("signals-pack.the-signal-is-the-sources-onset-on-its-own-window", the_signal_is_the_sources_onset_on_its_own_window),
    ("signals-pack.the-signal-never-reads-a-later-bar", the_signal_never_reads_a_later_bar),
    ("signals-pack.every-signal-pack-is-its-own-set-grid-at-the-signals-floor", every_signal_pack_is_its_own_set_grid_at_the_signals_floor),
    ("signals-pack.a-signal-pack-reads-only-its-own-source", a_signal_pack_reads_only_its_own_source),
]
