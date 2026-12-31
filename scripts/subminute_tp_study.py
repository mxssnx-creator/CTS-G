#!/usr/bin/env python3
"""Select one causal 10-second TP/SL configuration per step on development data."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from itertools import product
import json
import math
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from subminute_price_action_study import (
    COST_PCT, FEE_RATE, SEEDS, candidate_columns, fill_net, measure, se, signals,
)


NAMES = ('quick-break', 'trend-break', 'quiet-reclaim', 'burst-fade')
HOLDS = (6, 18)
SL_RATIOS = (.25, .45, .65, .85)
DAY = 86400


def target(step, add_cost_through=1):
    return se.target_frac(step / 1000, COST_PCT / 100, step <= add_cost_through) * 100


def stop_ratios(step, add_cost_through=1, micro_grid=False):
    """Use the production ratio precision after quantizing the proposed price stop."""
    tp = target(step, add_cost_through)
    if micro_grid:
        stops = (.05, .1, .15, .2, .25, .3, .4)
    else:
        stops = sorted({min(.8, max(.1, round(ratio * tp / .05) * .05)) for ratio in SL_RATIOS})
    ceiling = math.floor((.8 / tp) * 100 + 1e-9) / 100
    return tuple(sorted({min(round(stop / tp, 2), ceiling) for stop in stops if stop / tp <= 1.25}))


def study_signals(o, h, l, c, volume):
    i = np.arange(60, len(c))
    span = np.maximum(1e-12, h[i] - l[i])
    location = (c[i] - l[i]) / span
    high = sliding_window_view(h, 6).max(axis=1)[i - 6]
    low = sliding_window_view(l, 6).min(axis=1)[i - 6]
    trend = c[i - 1] / c[i - 19] - 1
    tight = high / low - 1 <= .0025
    mean_volume = sliding_window_view(volume, 18).mean(axis=1)[i - 18]
    impulse = c[i - 1] / c[i - 7] - 1
    fast_move = c[i] / c[i - 1] - 1
    volume_confirm = volume[i] >= 1.5 * mean_volume

    def sides(long, short):
        value = np.zeros(len(c), dtype=np.int8)
        value[i] = np.where(long, 1, np.where(short, -1, 0))
        value[volume <= 0] = 0
        return value

    quick_up = tight & volume_confirm & (c[i] > high * 1.0002) & (location >= .65)
    quick_down = tight & volume_confirm & (c[i] < low * .9998) & (location <= .35)
    bank = {
        'quick-break': sides(quick_up, quick_down),
        'trend-break': sides(quick_up & (trend >= .001), quick_down & (trend <= -.001)),
        'quiet-reclaim': sides(
            (np.abs(trend) < .003) & (l[i] < low * .9996) & (c[i] >= low) & (location >= .7),
            (np.abs(trend) < .003) & (h[i] > high * 1.0004) & (c[i] <= high) & (location <= .3),
        ),
        'burst-fade': sides(
            (impulse < -.003) & (fast_move > .0005) & (location >= .6),
            (impulse > .003) & (fast_move < -.0005) & (location <= .4),
        ),
        'shock-reclaim': sides(
            (impulse < -.0035) & (l[i] < low) & (c[i] >= low) & (fast_move > .0006) & (location >= .75),
            (impulse > .0035) & (h[i] > high) & (c[i] <= high) & (fast_move < -.0006) & (location <= .25),
        ),
    }
    bank['prior-wick'] = signals(o, h, l, c, volume)['wick-reclaim-0.0004']
    return bank


def scan_symbol(args):
    path, digest, manifest_begin, manifest_end, begin, until, choices, controls, add_cost_through, stop_floor = args
    body = path.read_bytes()
    if sha256(body).hexdigest() != digest:
        raise ValueError(f'Capture hash mismatch for {path}')
    rows = np.asarray(json.loads(body), dtype=np.float64)
    times = (rows[:, 0].astype(np.int64) // 1000) + 10
    if not len(times) or times[0] != manifest_begin + 10 or times[-1] != manifest_end or not np.all(np.diff(times) == 10):
        raise ValueError(f'Incomplete 10-second coverage for {path}')
    o, h, l, c, volume = rows[:, 1:6].T
    bank = study_signals(o, h, l, c, volume)
    bars = se.BarIndex(rows[:, 1:6].tolist())
    end_index = int(np.searchsorted(times, until, side='right'))
    columns = {}
    result = {}
    for name, step, ratio, hold in choices:
        key = (name, hold)
        if key not in columns:
            seeds = (None, *SEEDS) if controls else (None,)
            columns[key] = [candidate_columns(bank[name], volume, times, begin, until, hold, seed) for seed in seeds]
        state = se.SetState(id='research', pack=name, tf='10s', sl_ratio=ratio, trail_key='', trail_arm=0,
                            trail_give=0, step=step, tp_pct=step / 1000, tp_add_cost=step <= add_cost_through,
                            micro_sl_floor=stop_floor / 100, step_sl_frac=ratio * target(step, add_cost_through) / 100)
        cfg = {'time_bars': hold * 6, 'scratch_bars': 0, 'scratch_min': 1.0, 'cooldown': 0,
               'cost_pct': COST_PCT, 'honor_tp': True}
        ledgers = []
        for directions, entries in columns[key]:
            scan = se.SetLane(state, path.stem).scan_columns(0, end_index, directions, cfg, entries, bars)
            if scan is None:
                raise RuntimeError('CTS native replay kernel unavailable')
            _, exits, _, _, entry_prices, exit_prices, gross_moves = scan
            nets = [fill_net(g, p, q, COST_PCT / 100, FEE_RATE)
                    for p, q, g in zip(entry_prices, exit_prices, gross_moves, strict=True)]
            clocks = [int(times[index]) for index in exits]
            if controls:
                ledgers.append(list(zip(clocks, nets, strict=True)))
            else:
                hourly = [0.0] * ((until - begin) // 3600)
                for clock, net in zip(clocks, nets, strict=True):
                    hourly[(clock - begin - 1) // 3600] += net
                ledgers.append((len(nets), sum(max(0, n) for n in nets), sum(max(0, -n) for n in nets), hourly))
        result[(name, step, ratio, hold)] = ledgers
    return result


def train(aggregate, key, pieces):
    row = aggregate.setdefault(key, [0, 0.0, 0.0, [0.0] * len(pieces[3])])
    for i in range(3):
        row[i] += pieces[i]
    row[3] = [a + b for a, b in zip(row[3], pieces[3], strict=True)]


def training_stats(parts):
    n, gain, loss, hourly = parts
    peak = run = dd = 0.0
    for value in hourly:
        run += value
        peak = max(peak, run)
        dd = max(dd, peak - run)
    return dict(n=n, pf=gain / loss if loss else None, netPct=100 * (gain - loss),
                hourlyDrawdownPct=100 * dd, up=sum(v > 1e-10 for v in hourly), down=sum(v < -1e-10 for v in hourly))


def ranking(stats):
    pf = stats['pf'] if stats['pf'] is not None else (math.inf if stats['netPct'] > 0 else 0)
    return (stats['n'] >= 100, pf >= 1, stats['up'] if pf >= 1 else 0,
            pf, -stats['hourlyDrawdownPct'], stats['n'])


def detail(key, sample, add_cost_through, stop_floor):
    name, step, ratio, hold = key
    tp = target(step, add_cost_through)
    return dict(name=name, step=step, stopRatio=ratio, stopPct=max(stop_floor, ratio * tp),
                tpPct=tp, stopFloorPct=stop_floor, holdMin=hold, **sample)


def run(data, out, max_step, workers, add_cost_through=1, micro_grid=False):
    capture = json.loads((data / 'capture.json').read_text())
    if capture['barSeconds'] != 10 or capture['end'] - capture['start'] != 4 * DAY:
        raise ValueError('This protocol needs one 10-second development day followed by three evaluation days')
    files = sorted(capture['files'].items())
    if not files:
        raise ValueError('No verified market files')
    start, boundary, end = capture['start'], capture['start'] + DAY, capture['end']
    names = (*NAMES, 'prior-wick', 'shock-reclaim') if micro_grid else (*NAMES, 'prior-wick')
    holds = (4, 12, 25) if micro_grid else HOLDS
    stop_floor = .05 if micro_grid else .1
    ratios = {step: stop_ratios(step, add_cost_through, micro_grid) for step in range(1, max_step + 1)}
    candidates = [(name, step, ratio, hold)
                  for name, step, hold in product(names, ratios, holds) for ratio in ratios[step]]
    output = {'symbols': [name.removesuffix('.json') for name, _ in files], 'caseCount': len(candidates),
              'developmentStart': start, 'evaluationStart': boundary, 'end': end, 'feeRate': FEE_RATE,
              'tpAddCostThrough': add_cost_through,
              'archiveSha256': sha256((data / 'capture.json').read_bytes()).hexdigest()}

    def inputs(begin, until, choices, controls):
        return [(data / name, digest, start, end, begin, until, choices, controls, add_cost_through, stop_floor)
                for name, digest in files]

    scored = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for index, result in enumerate(pool.map(scan_symbol, inputs(start, boundary, candidates, False)), 1):
            for key, (sample,) in result.items():
                train(scored, key, sample)
            if index % 20 == 0:
                print(f'Development symbols {index}/{len(files)}', flush=True)
        scored = {key: training_stats(parts) for key, parts in scored.items()}
        selected = [max((key for key in scored if key[1] == step), key=lambda key: ranking(scored[key]))
                    for step in range(1, max_step + 1)]
        tighter = {}
        for key in selected:
            name, step, ratio, hold = key
            lower = max((candidate for candidate in ratios[step] if candidate < ratio), default=ratio)
            tighter[key] = (name, step, lower, hold)
        open_cases = list(dict.fromkeys((*selected, *tighter.values())))
        ledgers = {key: [[], [], [], []] for key in open_cases}
        for index, result in enumerate(pool.map(scan_symbol, inputs(boundary, end, open_cases, True)), 1):
            for key, sample in result.items():
                for aggregate, ledger in zip(ledgers[key], sample, strict=True):
                    aggregate.extend(ledger)
            if index % 20 == 0:
                print(f'Evaluation symbols {index}/{len(files)}', flush=True)
    rows = []
    for key in selected:
        actual, *random = ledgers[key]
        narrow = tighter[key]
        narrower = detail(narrow, {'evaluation': measure(ledgers[narrow][0])}, add_cost_through, stop_floor)
        rows.append(detail(key, {'training': scored[key], 'evaluation': measure(actual),
                                 'matchedRandom': [measure(ledger) for ledger in random], 'tightStop': narrower},
                           add_cost_through, stop_floor))
    output.update(rows=rows, development=[detail(key, stats, add_cost_through, stop_floor) for key, stats in scored.items()])
    out.write_text(json.dumps(output, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--max-step', type=int, default=15, choices=range(1, 16))
    parser.add_argument('--workers', type=int, default=3, choices=range(1, 9))
    parser.add_argument('--tp-add-cost-through', type=int, default=1, choices=range(1, 16))
    parser.add_argument('--micro-grid', action='store_true', help='screen thinner stops and short Micro holds')
    args = parser.parse_args()
    run(args.data, args.out, args.max_step, args.workers, args.tp_add_cost_through, args.micro_grid)


if __name__ == '__main__':
    main()
