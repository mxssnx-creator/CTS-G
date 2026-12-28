"""Apply a frozen earlier TP-30 symbol ranking to a later period."""
import json
import sys
import numpy as np
from stage_overlap import collect
from symbol_screen import test_portfolio
from independent_minutes import WIDE


def validate(folder,ranking):
    _,data=collect(folder)
    # The candidate decision minute may start well after the panel origin.
    # Read the aligned price files to recover that exact clock origin.
    from residual_hour_probe import paths
    origin,bars=paths(folder)
    if sorted(bars)!=[s+'-USDT' for s in WIDE]:
        raise ValueError('Symbol universe differs from frozen ranking')
    names=[row['symbol'] for row in ranking['training']]
    rules={'all':list(WIDE)}
    for n in (3,5,8,12,16,20):
        rules[f'top{n}']=names[:n]
    for threshold in (1.,1.05):
        rules[f'trainPF>{threshold:g}']=[row['symbol'] for row in ranking['training']
                   if row['pf'] is not None and row['pf']>threshold]
    portfolios={}
    for name,symbols in rules.items():
        ids=[WIDE.index(symbol) for symbol in symbols]
        portfolios[name]=test_portfolio(origin,data['exec'],ids)
    return dict(period=str(folder),frozenTraining=ranking['trainingPeriods'],
                frozenTop16=names[:16],portfolios=portfolios)


if __name__=='__main__':
    folder=sys.argv[1]
    ranking=json.load(open(sys.argv[2]))
    print(json.dumps(validate(folder,ranking),indent=2))
