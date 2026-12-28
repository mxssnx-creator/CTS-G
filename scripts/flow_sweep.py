"""Offline volume, relative close and trend screen on the 80-symbol minute archive."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import numpy as np
import indication_sweep as study
from select_indication_sweep import admission_score


def lag(x, n):
    return np.r_[np.full(n, np.nan), x[:-n]]


def prior_mean(x, n):
    sums = np.r_[0., x.cumsum()[:-1]]
    return (sums - lag(sums, n)) / n


def flows(bars):
    o, h, l, c, volume = bars.T
    location = (c-l) / np.maximum(h-l, 1e-14)
    relative = volume / np.maximum(prior_mean(volume, 30), 1e-14)
    trend = prior_mean(c, 12) - prior_mean(c, 60)
    rules = {}
    for n in (2, 5, 15, 30):
        move = c / lag(c, n) - 1
        for threshold in (.002, .005):
            for activity in (1.2, 2.5):
                active = relative >= activity
                up = active & (move >= threshold)
                down = active & (move <= -threshold)
                for name, buy, sell in (
                    ('drive', up & (location > .8), down & (location < .2)),
                    ('reject', down & (location > .7), up & (location < .3)),
                    ('dip', down & (location > .5) & (trend > 0),
                     up & (location < .5) & (trend < 0)),
                ):
                    rules[f'{name}_{n}_{threshold}_{activity}'] = buy.astype(np.int8) - sell.astype(np.int8)
    return list(rules), np.stack(list(rules.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('feed', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    clocks, market = study.market_from_feed(args.feed, days=45, expected_symbols=80)
    study.GEOMETRIES = tuple(g for g in study.FULL_GEOMETRIES if g.step <= 6)
    with tempfile.TemporaryDirectory() as folder:
        calc = study.kernel(study.compile_kernel(Path(folder)))
        for phase, begin, end in [('development', 4320, 34560), ('holdout', 34560, 64800)]:
            nets = []
            for bars in market.values():
                names, signals = flows(bars)
                if not nets:
                    totals = np.zeros(study._fresh_shape(len(names), 504))
                    pending = np.zeros(totals.shape[:2], np.int32)
                nets.append(np.stack(list(study.screen(calc, bars, signals, begin, end, totals, pending))))
            nets = np.stack(nets)
            rows = []
            for k, g in enumerate(study.GEOMETRIES):
                for i, name in enumerate(names):
                    hourly = totals[k, i]
                    row = dict(name=name, **asdict(g), **study.describe(hourly, pending[k,i], nets[:,k,i]))
                    if phase == 'development':
                        for label, half in zip(('first_pf','second_pf'), np.split(hourly, 2)):
                            gain, loss = half.sum(axis=0)[1:3]
                            row[label] = float(gain/loss) if loss else None
                        row['qualified'] = admission_score(row)[0]
                    rows.append(row)
            result = dict(phase=phase, symbols=list(market), start=study._iso(clocks[begin]),
                          until=study._iso(clocks[end-1]+60000), cost_pct=study.COST_PCT,
                          stress_bp=study.STRESS_BP, results=rows)
            args.out.mkdir(exist_ok=True, parents=True)
            (args.out / f'flow-{phase}.json').write_text(json.dumps(result, allow_nan=False))
            print(phase, len(rows), flush=True)


if __name__ == '__main__':
    main()
