import {readFileSync} from 'node:fs'
import {TenSeconds,replayTen} from './ten-seconds.mjs'
import {signals,statsTP} from './micro-panel.mjs'
const sets=new Map(),coverage=[]
for(const line of readFileSync(process.argv[2],'utf8').trim().split('\n')){
 const trades=JSON.parse(line),s=trades[0].s,parts=[[]]
 const stream=new TenSeconds(s,b=>{
   if(b.gap)parts.push([])
   parts.at(-1).push({...b,symbol:s})
 },true)
 stream.ingest(trades)
 coverage.push({s,first:trades[0].T,last:trades.at(-1).T,ticks:trades.length,windows:parts.map(x=>x.length)})
 for(const part of parts)for(const step of [1,2,3,4]){
   const result=replayTen(part,step,1.5,300,h=>{
     if(h.length<25)return 0
     const dirs=new Set(signals([...h.slice(-25,-1),{symbol:s}]).map(x=>x.d))
     return dirs.size===1?[...dirs][0]:0
   })
   if(!sets.has(step))sets.set(step,{rows:[],unresolved:0})
   const a=sets.get(step)
   a.rows.push(...result.rows)
   if(result.unresolved)a.unresolved++
 }
}
console.log(JSON.stringify({signalSeconds:10,execution:"trade ticks; adverse stop on same millisecond",coverage,results:[...sets].map(([step,a])=>({step,unresolved:a.unresolved,...statsTP(a.rows)}))},null,2))
