#!/usr/bin/env python3
"""Take the frozen, per-TP research configurations through the full Stage Grid."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import stage_eval
import subminute_price_action_study as price_action
import subminute_tp_study as study
import trade_sim


ALIASES = {
    'quick-break': 'micro_compression_break',
    'trend-break': 'micro_impulse_retest',
    'quiet-reclaim': 'failed_breakout',
    'burst-fade': 'mean_stretch_revert',
    'prior-wick': 'donchian_break',
}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--study', type=Path, required=True)
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--shorter-windows', action='store_true')
    parser.add_argument('--end-lanes', action='store_true')
    parser.add_argument('--tight-stops', action='store_true', help='use the next tighter screened stop at each step')
    parser.add_argument('--control', action='store_true', help='use the prior wick indication at the selected geometry')
    options, replay = parser.parse_known_args()
    patch = json.loads(options.profile.read_text())
    frozen = json.loads(options.study.read_text())
    rows = [row['tightStop'] for row in frozen['rows']] if options.tight_stops else frozen['rows']
    patch['indicationConfigs'] = []
    patch['slRatiosByStep'] = {}
    patch['slMaxByStep'] = {}
    patch['slPriceFloorByStep'] = {}
    for row in rows:
        step, ratio, hold = row['step'], row['stopRatio'], row['holdMin']
        name = 'prior-wick' if options.control else row['name']
        patch['indicationConfigs'].append(dict(
            label=f'{name} TP{step}', names=[ALIASES[name]], stepMin=step, stepMax=step,
            types=['base'], slRatios=[ratio], holdMinutes=hold,
        ))
        patch['slRatiosByStep'][str(step)] = [ratio]
        patch['slMaxByStep'][str(step)] = max(ratio, .1 / row['tpPct'])
        patch['slPriceFloorByStep'][str(step)] = .10
    code = b''.join(Path(path).read_bytes() for path in (__file__, study.__file__, price_action.__file__))
    patch.update(setMinStep=1, tpStepMin=1, setStepMax=max(row['step'] for row in rows),
                 setPriceDistanceGrid=False, setPriceSlDistances=[], researchSignalHash=sha256(code).hexdigest())
    patch['execEnd']['enabled'] = options.end_lanes
    if not options.shorter_windows:
        patch.pop('stageLastN', None)
    sources = {v: k for k, v in ALIASES.items()}

    def frozen_signals(_symbol, bars, packs, _settings, _base_ts, warm):
        bank = study.study_signals(*np.asarray(bars).T.copy())
        output = {}
        for pack in packs:
            alias = stage_eval.se.source_name(pack[len(stage_eval.se.EXTRA_INDICATOR_PREFIX):])
            value = bank[sources[alias]]
            value[:warm] = 0
            output[pack] = value.tolist()
        return output, {pack: [1.0] * len(bars) for pack in packs}

    stage_eval.symbol_signals = frozen_signals
    sys.argv[1:] = replay + ['--bar-seconds', '10', '--patch', json.dumps(patch)]
    return trade_sim.main()


if __name__ == '__main__':
    raise SystemExit(main())
