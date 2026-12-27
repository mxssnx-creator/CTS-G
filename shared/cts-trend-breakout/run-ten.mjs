import {readFileSync} from 'node:fs'
import {replayTen} from './ten-seconds.mjs'
import {signals,statsTP} from './micro-panel.mjs'
const bars=readFileSync(process.argv[2],'utf8').trim().split(/\r?\n/).map(line=>JSON.parse(line))
if(bars.length<27)throw Error('Insufficient ten-second bars')
const decisions=new Map()
for(const step of [1,2,3,4])for(const ratio of [1,1.5,2])for(const seconds of [300,600,900]){
 const result=replayTen(bars,step,ratio,seconds,h=>{
   // Wait one full bar after the signal to allow for aggregation latency.
   if(h.length<25)return 0
   const t=h.at(-1).t
   if(!decisions.has(t)){
     const prior=h.slice(-25,-1).map(b=>({...b,symbol:b.s}))
     const dirs=new Set(signals([...prior,{symbol:prior[0].s}]).map(x=>x.d))
     decisions.set(t,dirs.size===1?[...dirs][0]:0)
   }
   return decisions.get(t)
 })
 for(const side of [1,-1]){
   const rows=result.rows.filter(x=>x.d===side)
   console.log(JSON.stringify({step,ratio,seconds,side,...statsTP(rows),unresolvedInPair:result.unresolved}))
 }
}