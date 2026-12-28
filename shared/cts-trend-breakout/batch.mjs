import { grids, originalGrids, matchGrid, stages } from './progression.mjs'

const pf = (gain, loss) => loss ? gain / loss : gain ? Infinity : null


// Offline counterpart of StageBook. The tape is sorted and non-overlapping per side.
// Groups preserve multiplicity across identical admissions. A report never expands
// a path into another order. No future settlement contributes to a decision.
export function batch(tape, fold, cost, floor, policy = {}) {
  const [, from, end] = fold
  if (!(Number.isFinite(floor) && floor >= 1 && Number.isFinite(cost) && cost >= 0))
    throw Error('Invalid cost or floor')
  const { edge, split, trace = false } = policy
  if (edge && (!Number.isSafeInteger(edge.minSamples) || edge.minSamples < 1 ||
      !Number.isFinite(edge.minPf) || edge.minPf < 1)) throw Error('Invalid Edge settings')
  const steps = policy.floorSteps ?? [0, 0, 0, 0]
  if (!Array.isArray(steps) || steps.length !== 4 || steps[0] !== 0 ||
      Array.from(steps).some((v,i) => !Number.isFinite(v) || (i && v < steps[i-1])))
    throw Error('Invalid floor increments')
  const raw = tape.filter(x => x[1] < end)
  const values = raw.map(([entry, exit, gross], i) => {
    if (!Number.isSafeInteger(entry) || !Number.isSafeInteger(exit) || exit < entry ||
      (i && raw[i - 1][1] >= entry) || !Number.isFinite(gross)) throw Error('Invalid directional tape')
    return gross - cost
  })
  const selected = new Set()
  let inputs = new Map([['root', { ids: raw.map((_, i) => i), weight: 1 }]])
  const lanes = []
  for (const [depth, grid] of (policy.pause === false ? originalGrids : grids).entries()) {
    const outputs = new Map()
    // Sum integer path multiplicities first. Apply each measured return once
    // in tape order, matching StageBook without per-lane rounding drift.
    const multiplicity = new Float64Array(raw.length)
    const seen = policy.onStage ? new Uint8Array(raw.length) : null
    let passed = 0, evaluated = 0, gain = 0, loss = 0, validationGain = 0, validationLoss = 0, filtered = 0
    for (const { ids, weight } of inputs.values()) {
      if (!trace && raw[ids.at(-1)]?.[0] < from) continue
      const children = new Map()
      let clock = new Map(), runStart = 0
      let gp = 0, gl = 0
      for (let j = 0; j < ids.length; j++) {
        const id = ids[j], measured = raw[id][0] >= from
        if (measured) evaluated += weight * grid.length
        if (j) {
          const prior = values[ids[j - 1]]
          if (j > 1 && Math.sign(prior) !== Math.sign(values[ids[j-2]])) runStart = j-1
          gp += Math.max(0, prior)
          gl += Math.max(0, -prior)
        }
        // CTS-K-N lifetime gate reads the parent tape, never its own filtered output.
        if (edge && (!edge.depths || edge.depths.includes(depth)) &&
          (j < edge.minSamples || gp <= gl || gp < gl * edge.minPf)) {
          if (measured) filtered += weight * grid.length
          continue
        }
        // Two equal elapsed-time windows, each with a separate minimum sample count.
        if (split && depth === 0) {
          const middle = (fold[0] + raw[id][0]) / 2
          let n = 0, g = 0, l = 0
          while (n < j && raw[ids[n]][1] < middle) {
            const v = values[ids[n++]]
            g += Math.max(0, v)
            l += Math.max(0, -v)
          }
          if (n < 3 || j - n < 3 || g <= l || g < floor * l ||
              gp - g <= gl - l || gp - g < floor * (gl - l)) {
            if (measured) filtered += weight * grid.length
            continue
          }
        }
        clock = matchGrid(grid, j, i => values[ids[j - 1 - i]], Math.max(depth===2?1.000001:1,floor + steps[depth]), (p, g, l) => {
          if (seen && !seen[id]) { seen[id]=1; policy.onStage(depth,id) }
          if (measured) {
            passed += weight
            multiplicity[id] += weight
            validationGain += weight * g
            validationLoss += weight * l
          }
          if (depth === 3) selected.add(id)
          if (depth !== 3 || policy.onLane) {
            if (!children.has(p)) children.set(p, [])
            children.get(p).push(id)
          }
        }, clock, runStart)
      }
      for (const arr of children.values()) {
        if (depth === 3) { policy.onLane(arr, weight); continue }
        const key = arr.join(',')
        if (!outputs.has(key)) outputs.set(key, { ids: arr, weight })
        else outputs.get(key).weight += weight
      }
    }
    for (let id=0; id<multiplicity.length; id++) {
      if (!multiplicity[id]) continue
      gain += multiplicity[id]*Math.max(0,values[id])
      loss += multiplicity[id]*Math.max(0,-values[id])
    }
    lanes.push({ stage: stages[depth], passed, evaluated, filtered, gain, loss, validationGain,
      validationLoss, validationPF: pf(validationGain, validationLoss), settledPF: pf(gain, loss),
      closed: passed, volume: passed })
    inputs = outputs
  }
  let gain = 0, loss = 0, closes = 0, peak = 0, dd = 0
  const indices = [...selected].sort((a, b) => a - b)
  for (const i of indices) {
    if (raw[i][0] < from) continue
    closes++
    gain += Math.max(values[i], 0)
    loss += Math.max(-values[i], 0)
    peak = Math.max(peak, gain - loss)
    dd = Math.max(dd, peak - (gain - loss))
  }
  return { floor, lanes, selected: { closes, gain, loss, dd, pf: pf(gain, loss) },
    ...(trace ? { indices } : {}) }
}

// Unique-source audit only. The full batch above retains path multiplicities.
// Under an identical edge at every stage, at least minSamples prior parents
// must exist before a child can consume its first input. Discard shorter
// histories after counting their current stage and merge identical child tapes.
export function uniqueStageIds(tape,floors,minSamples=12,minPf=1.1){
  if(!Number.isSafeInteger(minSamples)||minSamples<12||!Number.isFinite(minPf)||minPf<1||
    floors.length!==4||!floors.every(x=>Number.isFinite(x)&&x>=1))throw Error('invalid audit policy')
  const net=tape.map(([t,x,v],i)=>{
    if(!Number.isSafeInteger(t)||!Number.isSafeInteger(x)||t>x||!Number.isFinite(v)||
       (i&&t<=tape[i-1][1]))throw Error('invalid non-overlapping parent')
    return v
  })
  const seen=grids.map(()=>new Set()),done=grids.map(()=>new Set())
  function visit(depth,ids){
    if(ids.length<=minSamples)return
    const signature=ids.join(',')
    if(done[depth].has(signature))return
    if(done[depth].size<50000)done[depth].add(signature)
    const children=new Map()
    let clock=new Map(),run=0,g=0,l=0
    for(let j=1;j<ids.length;j++){
      const prior=net[ids[j-1]]
      if(j>1&&Math.sign(prior)!==Math.sign(net[ids[j-2]]))run=j-1
      g+=Math.max(0,prior);l+=Math.max(0,-prior)
      if(j<minSamples||g<=l||g<minPf*l)continue
      const id=ids[j]
      if(depth===3&&seen[depth].has(id))continue
      clock=matchGrid(grids[depth],j,i=>net[ids[j-1-i]],floors[depth],p=>{
        seen[depth].add(id)
        if(depth===3)return
        let child=children.get(p)
        if(!child){
          if(ids.length-j<=minSamples)return
          child=[];children.set(p,child)
        }
        child.push(id)
      },clock,run)
    }
    for(const child of children.values())visit(depth+1,child)
  }
  visit(0,net.map((_,i)=>i))
  return seen.map(s=>[...s].sort((a,b)=>a-b))
}
