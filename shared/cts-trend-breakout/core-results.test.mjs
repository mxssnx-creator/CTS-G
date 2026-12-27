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
test('core can qualify before Final while a new lane starts cold',()=>{
 const engine=new ExecutionPipeline({check:'reference',sizing:'unit',coreResults:{baseN:2,mainN:2}},null)
 const meta={set:'z',lane:'alpha',side:'long',family:'f',range:'r',symbol:'BTC-USDT',mode:'replay'}
 for(let i=0;i<=14;i++){
   const r=engine.open(meta,1.05)
   if(i===14){assert.equal(r.counts[3],0);assert.ok(r.intent)}
   if(r.intent)engine.cancelUnfilled(r.id)
   engine.settleBatch([{id:r.id,net:.01}])
 }
 assert.equal(engine.open({...meta,lane:'b'},1.05).core.accepted,false)
})
test('ten second ordering, missing windows, conservative stop and late rejection',()=>{
 const out=[],s='BTC-USDT',a=new TenSeconds(s,b=>out.push(b))
 const tick=(T,p)=>({T,p,s,q:1})
 a.ingest([tick(1001,90),tick(15000,101),tick(12000,100),tick(20000,100),tick(22000,101),tick(23000,99),tick(40000,100),tick(54000,100)])
 assert.equal(out[0].o,100)
 assert.equal(out[0].c,101)
 assert.ok(out[2].gap)
 for(const step of [1,2,3,4]){
   const r=replayTen(out,step,1,60,()=>1)
   assert.ok(r.rows[0].ambiguous)
   assert.ok(r.rows[0].v<0)
 }
 assert.throws(()=>a.ingest([tick(11000,100)]))
})