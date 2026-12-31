#!/usr/bin/env python3
"""Screen price-action entries on verified Gate 10-second futures candles."""
import argparse
from array import array
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import sys

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server/pulse'))
import set_engine as se
from stage_eval import fill_net

FEE_RATE = .00075
COST_PCT = .15
STOPS = (.15, .30, .55)
HOLDS = (4, 12, 30)
SCREEN_QUANTITY = 100
SEEDS = (31, 57, 91)


def signals(o, h, l, c, volume):
    n = len(c)
    i = np.arange(60, n)
    candle_range = np.maximum(1e-10, h[i] - l[i])
    high = sliding_window_view(h, 18).max(axis=1)[i - 18]
    low = sliding_window_view(l, 18).min(axis=1)[i - 18]
    close_at_top = (c[i] - l[i]) / candle_range
    shock = c[i - 1] / c[i - 13] - 1
    latest = c[i] / c[i - 1] - 1
    lag = c[i - 3] / c[i - 21] - 1

    def sides(long, short):
        value = np.zeros(n, dtype=np.int8)
        value[i] = np.where(long, 1, np.where(short, -1, 0))
        value[volume <= 0] = 0
        return value

    bank = {}
    for threshold in (.003, .005):
        bank[f'shock-fade-{threshold:g}'] = sides(
            (shock <= -threshold) & (latest >= .0005),
            (shock >= threshold) & (latest <= -.0005),
        )
        bank[f'shock-follow-{threshold:g}'] = sides(
            (shock >= threshold) & (c[i] > high) & (close_at_top >= .7),
            (shock <= -threshold) & (c[i] < low) & (close_at_top <= .3),
        )
        bank[f'impulse-retest-{threshold:g}'] = sides(
            (lag >= threshold) & (c[i - 1] < c[i - 3]) & (latest >= .0005) & (c[i] >= c[i - 3]),
            (lag <= -threshold) & (c[i - 1] > c[i - 3]) & (latest <= -.0005) & (c[i] <= c[i - 3]),
        )
    active = high / low - 1 >= .003
    for sweep in (.0004, .0008):
        bank[f'wick-reclaim-{sweep:g}'] = sides(
            active & (l[i] <= low * (1 - sweep)) & (c[i] >= low) & (close_at_top >= .65) & (c[i] > o[i]),
            active & (h[i] >= high * (1 + sweep)) & (c[i] <= high) & (close_at_top <= .35) & (c[i] < o[i]),
        )
    return bank


def candidate_columns(dirs, volume, times, begin, until, hold, seed=None):
    active = (times >= begin) & (times < until - hold * 60) & (volume > 0)
    idx = np.flatnonzero(active & (dirs != 0))
    if seed is None or not len(idx):
        return array('b', dirs.tobytes()), array('i', idx.astype('i').tobytes())
    out = np.zeros(len(dirs), dtype=np.int8)
    rng = np.random.default_rng(seed)
    for hour in np.unique(times[idx] // 3600):
        which = idx[times[idx] // 3600 == hour]
        lo = np.searchsorted(times, hour * 3600)
        hi = np.searchsorted(times, (hour + 1) * 3600)
        eligible = np.flatnonzero(active[lo:hi]) + lo
        out[rng.choice(eligible, size=len(which), replace=False)] = dirs[which]
    return array('b', out.tobytes()), array('i', np.flatnonzero(out).astype('i').tobytes())


def scan_symbol(args):
    path, begin, until = args
    raw = json.loads(path.read_bytes())
    times = np.asarray([row[0] // 1000 + 10 for row in raw], dtype=np.int64)
    if not len(times) or not np.all(np.diff(times) == 10) or times[0] > begin + 10 or times[-1] < until:
        raise ValueError(f'{path.name} does not cover the requested window on a continuous 10-second clock')
    bars = [row[1:6] for row in raw]
    o, h, l, c, volume = np.asarray(bars).T.copy()
    signal_bank = signals(o, h, l, c, volume)
    acc = se.BarIndex(bars)
    last = int(np.searchsorted(times, until, side='right'))
    out = {}
    for (name, dirs), hold in product(signal_bank.items(), HOLDS):
        columns = [candidate_columns(dirs, volume, times, begin, until, hold, seed) for seed in (None, *SEEDS)]
        for step, stop in product(range(1, 5), STOPS):
            lines = []
            for ds, candidates in columns:
                st = se.SetState(
                    id='screen', pack=name, tf='10s', sl_ratio=1.0, trail_key='', trail_arm=0, trail_give=0,
                    step=step, tp_pct=step / 1000, price_sl_pct=stop, micro_sl_floor=0, tp_add_cost=step == 1,
                )
                cfg = {'time_bars': hold * 6, 'scratch_bars': 0, 'scratch_min': 1.0,
                       'cooldown': 0, 'cost_pct': COST_PCT, 'honor_tp': True}
                result = se.SetLane(st, path.stem).scan_columns(0, last, ds, cfg, candidates, acc)
                if result is None:
                    raise RuntimeError('CTS native replay kernel unavailable')
                _, exits, _, _, entry_prices, exit_prices, gross_moves = result
                lines.append([
                    (int(times[exit_bar]), fill_net(gross, entry_price, exit_price, COST_PCT / 100, FEE_RATE))
                    for exit_bar, entry_price, exit_price, gross in zip(
                        exits, entry_prices, exit_prices, gross_moves, strict=True
                    )
                ])
            out[(name, step, stop, hold)] = lines
    return out


def measure(ledger):
    gain = sum(x for _, x in ledger if x > 0)
    loss = -sum(x for _, x in ledger if x < 0)
    hours = defaultdict(float)
    at = defaultdict(float)
    for t, x in ledger:
        hours[(t - 1) // 3600] += x
        at[t] += x
    run = top = dd = 0.0
    for t in sorted(at):
        run += at[t]
        top = max(top, run)
        dd = max(dd, top - run)
    return dict(pf=gain / loss if loss else None, netPct=(gain - loss) * 100, drawdownPct=dd * 100, n=len(ledger),
                up=sum(x > 1e-10 for x in hours.values()), down=sum(x < -1e-10 for x in hours.values()))


def run(directory: Path, first_day: int, days: int, save: Path):
    manifest = json.loads((directory / 'capture.json').read_text())
    if manifest.get('barSeconds', manifest.get('bar_seconds')) != 10:
        raise ValueError('The capture must describe 10-second candles')
    files = []
    for name, digest in sorted(manifest['files'].items()):
        file = directory / name
        if sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Capture hash mismatch for {file}')
        files.append(file)
    if not files:
        raise ValueError('No verified candle files in capture')
    start = manifest['start'] + first_day * 86400
    end = start + days * 86400
    if first_day < 0 or days <= 0 or end > manifest['end']:
        raise ValueError('The requested evaluation window is outside the capture')
    joined = {}
    with ProcessPoolExecutor(max_workers=min(len(files), 3)) as pool:
        for result in pool.map(scan_symbol, [(file, start, end) for file in files]):
            for key, ledgers in result.items():
                item = joined.setdefault(key, [[], [], [], []])
                for dest, vals in zip(item, ledgers, strict=True):
                    dest.extend(vals)
    out = []
    for (name, step, stop, hold), lines in joined.items():
        out.append(dict(name=name, step=step, stopPct=stop, holdMin=hold,
                        signal=measure(lines[0]), controls=[measure(ledger) for ledger in lines[1:]]))
    out.sort(key=lambda row: (row['signal']['n'] >= SCREEN_QUANTITY, row['signal']['pf'] or 0), reverse=True)
    payload = dict(bars=10, feeRate=FEE_RATE, start=start, end=end, symbols=[file.stem for file in files],
                   rows=out)
    save.write_text(json.dumps(payload, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True, help='verified archive with capture.json')
    parser.add_argument('--offset-days', type=int, default=0, help='start this many days into the capture')
    parser.add_argument('--days', type=int, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    run(args.data, args.offset_days, args.days, args.out)


if __name__ == '__main__':
    main()
