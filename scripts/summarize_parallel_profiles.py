"""Reconcile profile/target checks against profile totals and a primary-only control."""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import stage_eval


def summarize(run, control, dest):
    book = stage_eval.make_book()
    counts = Counter((s.stage_profile, s.kind, book.step_bucket(s)) for s in book.by_idx)
    data = json.loads(Path(run).read_text())
    old = json.loads(Path(control).read_text())
    for key in ('symbols','start_utc','end_utc'):
        if data[key] != old[key]:
            raise ValueError(f'Control mismatch: {key}')
    fields = ('evaluated','samples_full','passed')
    def signature(rows, dimension, group):
        return sorted((r['t'], r['stage'], *(r[k] for k in fields), round(r['gain'],9), round(r['loss'],9))
                      for r in rows if r['dimension']==dimension and r['group']==group)
    baseline = signature(old['stage_evaluations'],'all','all')
    if not baseline or baseline != signature(data['stage_evaluations'],'profile','primary'):
        raise ValueError('Primary stage counts or PF components changed')
    print(len(baseline),'matching stage rows')
    totals, detail = Counter(), Counter()
    for r in data['stage_evaluations']:
        if r['dimension']=='profileStep':
            name, kind, n = r['group'].split('/')
            key = name,kind,int(n)
            if key not in counts:
                raise ValueError(key)
            for k in fields:
                detail[key,r['stage'],k] += r[k]
        elif r['dimension']=='profile':
            for k in fields:
                totals[r['group'],r['stage'],k] += r[k]
    stages = ('base','main','real','exec')
    for profile in book.stage_profiles:
        for stage in stages:
            for k in fields:
                v = totals[profile,stage,k]
                if v != sum(detail[key,stage,k] for key in counts if key[0]==profile):
                    raise ValueError((profile,stage,k))
            print(profile,stage,*(totals[profile,stage,k] for k in fields))
    with Path(dest).open('w',newline='') as f:
        out = csv.writer(f,lineterminator='\n')
        out.writerow(['profile','kind','tp_or_arm_step','sets',*(s+'_'+k for s in stages for k in fields)])
        for key in sorted(counts):
            out.writerow([*key,counts[key],*(detail[key,s,k] for s in stages for k in fields)])


if __name__ == '__main__':
    summarize(*sys.argv[1:])
