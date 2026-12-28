import test from 'node:test'
import assert from 'node:assert/strict'
import {CoreResults} from './core-results.mjs'
import {ExecutionPipeline} from './execution.mjs'
import {TenSeconds,replayTen} from './ten-seconds.mjs'

test('core uses prior unique admissions, never final path volume',()=>{
 const monitor=new CoreResults({baseN:2,mainN:2})
 for(let i=0;i<7;i++){
  const d=monitor.open(i,[500,300,0,0])
  assert.equal(d.accepted,i>=6)
  monitor.close(i,.01)
  assert.equal(monitor.close(i,-.01),false)
 }
 assert.equal(monitor.open(7,[1,0,1,1]).accepted,false)
})
test('Core requires 20 executed closes after Final and isolates lanes',()=>{
 const engine=new ExecutionPipeline({check:'reference',sizing:'unit',coreResults:{baseN:2,mainN:2}},null)
 const meta={set:'z',lane:'alpha',side:'long',family:'f',range:'r',symbol:'BTC-USDT',mode:'replay'}
 for(let i=0;i<=42;i++){
   const r=engine.open(meta,1.05)
   if(i<42)assert.equal(r.intent,null)
   else {assert.equal(r.core.executed.closed,20);assert.ok(r.intent)}
   if(r.intent)engine.cancelUnfilled(r.id)
   engine.settleBatch([{id:r.id,net:.01}])
 }
 assert.equal(engine.open({...meta,lane:'b'},1.05).core.executed.qualified,false)
})
test('ten second ordering, missing windows, conservative stop and late rejection',()=>{
 const out=[],s='BTC-USDT',a=new TenSeconds(s,b=>out.push(b))
 const tick=(T,p)=>({T,p,s,q:1})
 a.ingest([tick(1001,90),tick(15000,101),tick(12000,100),tick(20000,100),tick(22000,101),tick(23000,99),tick(40000,100),tick(54000,100)])
 assert.equal(out[0].o,100)
 assert.equal(out[0].c,101)
 assert.ok(out[2].gap)
 for(const step of [1,2,3,4]){
   const r=replayTen(out,step,1,300,()=>1)
   assert.ok(r.rows[0].ambiguous)
   assert.ok(r.rows[0].v<0)
 }
 assert.throws(()=>a.ingest([tick(11000,100)]))
})
import {ExecutionMirror} from './execution.mjs'
test('lifetime includes losses, flat returns and all prior accepted closes, never duplicates',()=>{
 const m=new ExecutionMirror({check:'reference',sizing:'unit'})
 const meta={set:'x',symbol:'S',side:'long',family:'f',range:'r',mode:'replay',lane:'1'}
 for(let id=1;id<=100;id++){
   const intent=m.admit({id,meta,floor:1.05,volume:1,validated:true})
   if(id<=20)assert.equal(intent,null)
   if(id===21)assert.ok(intent)
   if(intent)m.cancelUnfilled(id)
   const row={id,net:id===1?-10:id===2?0:id<=20?1:-.12}
   assert.equal(m.settleBatch([row,row]),1)
 }
 const r=m.core(meta)
 assert.equal(r.executed.closed,100)
 assert.equal(r.executed.qualified,false)
 assert.equal(r.confirmed.closed,0)
 assert.equal(m.core({...meta,lane:'2'}).executed.closed,0)
})
test('Exec End rejects do not train Executed PF and Axis+Relate preserves the end check',()=>{
 const m=new ExecutionMirror({check:'last8',sizing:'axisRelate'})
 const meta={set:'x',symbol:'S',side:'long',family:'f',range:'r',mode:'replay',lane:'1'}
 for(let id=1;id<=29;id++){
   const intent=m.admit({id,meta,floor:1.05,volume:1,validated:true})
   assert.equal(!!intent,id===29)
   m.settleBatch([{id,net:.01}])
 }
 assert.equal(m.core(meta).executed.closed,21)
})

test('trade ordering resolves two-sided bars and preserves conservative tied events',()=>{
 for(const [a,b,positive] of [[21000,22000,true],[21000,21000,false],[22000,21000,false]]){
   const out=[],s='BTC-USDT',series=new TenSeconds(s,x=>out.push(x),true)
   series.ingest([[1,100],[11000,100],[20000,100],[a,101],[b,99],[34000,100]].map(([T,p])=>({T,p,s,q:1})))
   const r=replayTen(out,1,1,300,()=>1).rows[0]
   assert.equal(r.v>0,positive)
   assert.equal(r.ambiguous,a===b)
   assert.equal(r.exit,Math.min(a,b))
 }
})

import {clock,fiveMinutes} from './replay-clock.mjs'
test('clock boundaries and five-minute groups',()=>{
 assert.equal(clock(4,true).execution,'ticks')
 assert.equal(clock(4).minuteFallback,true)
 for(const i of [5,14])assert.equal(clock(i,true).signalSeconds,60)
 assert.equal(clock(15,true).signalSeconds,300)
 const a=[0,1,2,3,4].flatMap(i=>[i*60000,10,12+i,10-i,10+i,1])
 assert.deepEqual([...fiveMinutes(a)],[0,10,16,6,14,5])
 a[6]=240000
 assert.throws(()=>fiveMinutes(a))
})
