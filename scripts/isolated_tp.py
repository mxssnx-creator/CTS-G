"""Measure each research TP target with independent portfolio capacity."""
import json
import sys
import numpy as np
from admission_exits import CUT
from rolling_target import measure,select
from stage_overlap import collect
from check_age_book import check_selection,check_settlements


def analyze(origin,data):
    result = {}
    for step in range(1,33):
        group = data['exec'][data['exec'][:,2]==step]
        sides = {}
        for label,sign in (('both',0),('long',1),('short',-1)):
            rows = group if sign==0 else group[group[:,3]==sign]
            chosen = select(rows,np.zeros(len(rows)))
            check_selection(rows,chosen)
            if sign==0:
                check_settlements(chosen,measure(chosen,origin,0,2*CUT),1.)
            sides[label] = dict(first=measure(chosen,origin,0),
                                later=measure(chosen,origin,CUT),
                                full=measure(chosen,origin,0,2*CUT))
        result[str(step)] = dict(candidates=len(group),sides=sides)
    return dict(symbols=27,steps=result)


if __name__=='__main__':
    print(json.dumps(analyze(*collect(sys.argv[1])),indent=2))
