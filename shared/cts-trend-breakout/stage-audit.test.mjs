import test from 'node:test'
import assert from 'node:assert/strict'
import { auditStages } from './stage-audit.mjs'
test('unique orders per stage including warmup and incomplete positions',()=>{
  const tape=Array.from({length:24},(_,i)=>({entry:i,exit:i,net:i===23?-1:2}))
  tape.push({entry:24,exit:25,net:50})
  const result=auditStages(tape,[1,1,1,1],22,25,{relate:true})
  for(const row of result){
    assert.equal(row.orders,2)
    assert.equal(row.pf,2)
    assert.equal(row.dd,1)
    assert.equal(row.positive,1)
  }
})
import { grids, matchGrid } from './progression.mjs'
test('direct histories agree with a disjoint independent reference, including opposite signs', () => {
  let clock=new Map(),run=0
  const blocked = new Map(), armed = new Map()
  const history = [], admitted = new Map()
  for (let i = 0; i < 78; i++) {
    const net = i % 4 === 3 || i % 7 === 0 ? -.01 : .012
    let expected = 0; const want=new Set()
    for (const p of grids[0]) {
      let offset = 0
      const ok = [p.last, p.short, p.long].every(n => {
        if (!n) return true
        const part = history.slice(offset, offset += Math.abs(n)).map(x => x * Math.sign(n))
        if (p.type !== 'Last' && offset === Math.abs(p.last) && n === p.last)
          return part.length === Math.abs(n)
        const g = part.reduce((s, x) => s + Math.max(x, 0), 0)
        const l = part.reduce((s, x) => s + Math.max(-x, 0), 0)
        return part.length === Math.abs(n) && g > l && g >= 1.05 * l
      })
      const actual=history.slice(p.type==='Last'?0:Math.abs(p.last),offset)
      const gain=actual.reduce((v,r)=>v+Math.max(0,r),0)
      const loss=actual.reduce((v,r)=>v+Math.max(0,-r),0)
      if (ok && gain>loss && gain>=1.05*loss) {
        if (p.type !== 'Last') {
          const sign = Math.sign(p.last)
          let run = 0
          while (history[run] * sign > 0) run++
          if (run >= Math.abs(p.last) && armed.get(p.id) !== i-run) {
            armed.set(p.id,i-run)
            if (!blocked.get(p.id)) blocked.set(p.id,p.pause)
          }
          if (blocked.get(p.id)) {
            blocked.set(p.id,blocked.get(p.id)-1)
            if (p.type === 'Pause') continue
          } else if (p.type === 'Next') continue
        }
        expected++; want.add(p.id)
        admitted.set(p.id, [net, ...(admitted.get(p.id) ?? [])].slice(0, 42))
      }
    }
    const ids=new Set()
    clock=matchGrid(grids[0],history.length,j=>history[j],1.05,p=>ids.add(p.id),clock,run)
    assert.equal(ids.size,expected)
    for(const id of ids) assert.ok(want.has(id))
    if(Math.sign(net)!==Math.sign(history[0])) run=i
    history.unshift(net)
  }
})

import {batch} from './batch.mjs'
test('expanded paths emit at most one observed parent at each stage',()=>{
 const rows=Array.from({length:26},(_,i)=>[i*2,i*2+1,.01])
 const observed=[[],[],[],[]]
 const result=batch(rows,[0,0,60],0,1.05,{trace:true,onStage:(d,i)=>observed[d].push(i)})
 for(const ids of observed)assert.equal(ids.length,new Set(ids).size)
 assert.deepEqual(observed[3].sort((a,b)=>a-b),result.indices)
 assert.ok(result.lanes[0].passed>observed[0].length)
})

import {uniqueStageIds} from './batch.mjs'
test('compact stage audit agrees with the full grid on all four sets of source IDs',()=>{
 for(const seed of [0,1,2]){
   const rows=Array.from({length:53},(_,i)=>[i*2,i*2+1,seed&&(i+seed)%7===0?-.006:.004])
   const expected=[[],[],[],[]]
   const reference=batch(rows,[0,20,110],0,1.05,{floorSteps:[0,0,.01,.05],trace:true,
     edge:{minSamples:12,minPf:1.10},onStage:(d,i)=>expected[d].push(i)})
   const actual=uniqueStageIds(rows,[1.05,1.05,1.06,1.10])
   assert.deepEqual(actual,expected.map(ids=>ids.sort((a,b)=>a-b)))
   assert.deepEqual(actual[3],reference.indices)
   assert.ok(actual[3].length>0)
 }
})
