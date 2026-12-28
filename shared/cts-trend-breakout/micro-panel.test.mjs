import test from 'node:test'
import assert from 'node:assert/strict'
import {bracket,gateTP,pooled,cascade,stopGrid} from './micro-panel.mjs'
test('SL wins ambiguous bars and timeout charges both sides',()=>{
 for(const d of [1,-1]){
   const trade=bracket([{o:100,h:101,l:99,c:100,t:0}],{i:0,d},1,1,1)
   assert.equal(trade.ambiguous,true)
   assert.equal(trade.v,-.003)
   assert.equal(bracket([{o:100,h:100,l:100,c:100,t:0}],{i:0,d},1,1,1).v,-.001)
 }
 assert.equal(stopGrid[2].length,8)
})
test('win and loss skips are symbol local',()=>{
 const rows=[1,-1,1,1,1].map((v,i)=>({s:i===2?'B':'A',v,entry:i,exit:i+1}))
 assert.deepEqual(gateTP(rows,0,1,2).map(x=>x.entry),[0,2,3])
 assert.deepEqual(gateTP(rows,0,0,2).map(x=>x.entry),[0,1,2])
})
test('training cannot see pending closes, lower floors admit only eligible parent paths',()=>{
 const rows=Array.from({length:60},(_,i)=>({s:'A',entry:i,exit:i+1,v:.01}))
 const c={n:4,base:.65,won:0,lost:0}
 assert.deepEqual(cascade(rows,c).map(r=>r[0].entry),[4,8,12,18])
 assert.deepEqual(pooled(rows,c).map(r=>r[0].entry),[4,16,24,36])
 assert.equal(pooled(rows.map((r,i)=>({...r,s:String(i),exit:70})),c)[0].length,0)
 const weak=rows.map((r,i)=>({...r,v:i%2?.008:-.01}))
 assert.equal(cascade(weak,c)[0].length,56)
 assert.equal(cascade(weak,{...c,base:1.05})[0].length,0)
})
