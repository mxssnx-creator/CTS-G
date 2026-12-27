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
      if (ok) {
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
