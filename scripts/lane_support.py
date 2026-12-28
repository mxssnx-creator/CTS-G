"""Measure own settled support of each currently valid Exec path."""
import json
from full_lane_check import fixture,sg


def support(rows,grid):
    h = sg.StageHistory(grid,*zip(*rows),1e9,lambda _:1.05)
    t = rows[-1][0]+1
    r = h.evaluate(t,streams=True)
    sizes = []
    supported = []
    def visit(tape,depth,base):
        for w in grid.windows(depth,base):
            if len(tape.ids)<w.need or not tape.passes(w,depth,t):
                continue
            mask,admitted = tape.promotion(w,depth)
            if depth==3:
                sizes.append(mask.bit_count())
                if sizes[-1]>=20:
                    values = [v for i,v in enumerate(tape.values) if mask & (1<<i)]
                    gain = sum(max(v,0) for v in values)
                    loss = sum(max(-v,0) for v in values)
                    supported.append(dict(n=len(values),pf=gain/loss if loss else None))
            else:
                visit(h.child(tape,mask,admitted),depth+1,base if depth else w.long)
    visit(h.root,0,0)
    if len(sizes)!=r.counts[-1].qualified:
        raise ValueError('Exec count mismatch')
    return dict(history=len(rows),selected=list(map(len,r.row_ids)),valid=len(sizes),
                supported=supported,empty=sizes.count(0),maxSamples=max(sizes,default=0),
                atLeast={n:sum(s>=n for s in sizes) for n in (5,10,15,20)})


if __name__=='__main__':
    rows,grid = fixture()
    print(json.dumps([support(rows[-n:],grid) for n in (70,140,210,350)],indent=2))
