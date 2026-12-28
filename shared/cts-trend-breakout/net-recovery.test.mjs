import test from 'node:test'
import assert from 'node:assert/strict'
import { Relations } from './execution.mjs'

test('independent held factors and skipped losses',()=>{
  const r=new Relations()
  const meta={set:'a',symbol:'S',side:'long',family:'f',range:'r',mode:'m'}
  const read=()=>r.decide(meta)[0].factors
  const settle=net=>r.settle([{snapshots:r.decide(meta),net}])
  for(let i=0;i<30;i++) settle(.01)
  assert.equal(read().blockNet5,1.25)
  assert.equal(read().relateActive2,0)
  settle(-.2)
  settle(-.1)
  assert.equal(read().relateActive2,1)
  settle(.01)
  assert.equal(read().blockNet5,1.25)
  assert.equal(r.decide({...meta,set:'b'})[0].factors.blockNet5,1)
  settle(.4)
  assert.ok(read().blockNet5<1.25)
  assert.equal(read().relateActive2,0)
})
