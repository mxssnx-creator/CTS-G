"""One engine clock on a verified local trade_sim replay. No venue access."""
from collections import Counter
import json
from pathlib import Path
import sys
import stage_eval as sim
import replay_cache
from stage_grid import STAGES, StageCount, Evidence


def audit(folder, clock):
    data = folder / 'bars'
    book = sim.make_book()
    names, _, times = sim.load_bars(str(data), 10)
    manifest = replay_cache.fingerprint(data, names, sim.replay_overlay(), sim.PULSE, sim.__file__)
    shadow = replay_cache.load(str(folder/'cache/shadow.pkl.gz'),manifest)
    tapes = sim.Tapes(book,names,times,shadow)
    sim.AutoFloors(book,tapes).apply(book,clock)
    totals = [StageCount() for _ in STAGES]
    reached = Counter()
    validated = Counter()
    post = [Evidence() for _ in STAGES]
    by_profile = Counter()
    capacity = Counter()
    for st in book.by_idx:
        by_profile[st.stage_profile] += 1
        result = sim.grid_at(book,tapes,st,clock)
        for i, count in enumerate(result.counts):
            totals[i].add(count)
            reached[i] += bool(count.evaluated)
            validated[i] += bool(count.qualified)
            if i<len(result.post_evidence):
                post[i] += result.post_evidence[i]
    for name,n in by_profile.items():
        for i, cap in enumerate(book.stage_profiles[name].capacities()):
            capacity[i] += n*cap
    stages = {}
    for i, stage in enumerate(STAGES):
        row = totals[i].report(capacity[i])
        row.update(sets=reached[i],validSets=validated[i],post=post[i].report())
        stages[stage] = row
    return dict(clock=clock,profiles=by_profile,stages=stages)


if __name__ == '__main__':
    print(json.dumps(audit(Path(sys.argv[1]),int(sys.argv[2])),indent=2))
