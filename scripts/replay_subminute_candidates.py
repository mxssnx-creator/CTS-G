#!/usr/bin/env python3
"""Replay the two shortlisted Gate 10-second TP4 signals through the Stage Grid."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import subminute_price_action_study as study
import stage_eval
import trade_sim


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, required=True, help='replay-only overlay')
    parser.add_argument('--end-lanes', action='store_true')
    this, replay = parser.parse_known_args()
    patch = json.loads(this.profile.read_text())
    # Reuse the existing Set and provenance plumbing. Only this process
    # replaces the signals associated with these two indication keys.
    named = {'failed_breakout': 'wick-reclaim-0.0004', 'mean_stretch_revert': 'shock-fade-0.005'}
    patch['indicationConfigs'] = [dict(label=f'Screen: {src}', names=[alias], stepMin=4, stepMax=4,
                                      types=['base'], slRatios=[1.25], holdMinutes=30)
                                  for alias, src in named.items()]
    code = Path(__file__).read_bytes() + Path(study.__file__).read_bytes()
    patch.update(setMinStep=4, setStepMax=4, tpStepMin=4, setPriceDistanceGrid=True,
                 setPriceSlDistances=[0.55], researchSignalHash=sha256(code).hexdigest())
    patch['execEnd']['enabled'] = this.end_lanes

    def study_signals(_symbol, bars, packs, _settings, _base_ts, warm):
        bank = study.signals(*np.asarray(bars).T.copy())
        directions = {}
        for pack in packs:
            part = stage_eval.se.source_name(pack[len(stage_eval.se.EXTRA_INDICATOR_PREFIX):])
            value = bank[named[part]]
            value[:warm] = 0
            directions[pack] = value.tolist()
        return directions, {pack: [1.0] * len(bars) for pack in packs}

    stage_eval.symbol_signals = study_signals
    sys.argv[1:] = replay + ['--bar-seconds', '10', '--patch', json.dumps(patch)]
    return trade_sim.main()

if __name__ == '__main__':
    raise SystemExit(main())
