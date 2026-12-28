import {CoreResults} from './core-results.mjs'
import {StageBook} from './progression.mjs'
import {segments,statsTP} from './micro-panel.mjs'
export function scan(files,stageOnly=false){
 const configs=[]
 for(const n of [4,6,8])for(const minBase of [1,1.05,1.2])for(const auto of [false,true])
   configs.push({stageOnly,baseN:n,mainN:n,minBase,minMain:minBase+.05,auto})
 const panel=files.map(csv=>{
  const parts=segments(csv)
  if(parts.length!==1||parts[0].length!==8640)throw Error('missing data')
  return parts[0]
 })
 const start=panel[0][0].t
 if(panel.some(a=>a[0].t!==start))throw Error('unaligned')
 const cut=start+21*86400000
 const ledger=configs.map(config=>({config,base:[],main:[],core:[]}))
 const reference=[]
 for(const a of panel)for(let h=0;h<24;h++){
  const book=new StageBook([1.05,1.05,1.05,1.05])
  const monitors=configs.map(c=>new CoreResults(c))
  for(let i=288+12*h;i+12<=a.length;i+=288){
   const counts=book.open(i)
   const decisions=monitors.map(m=>m.open(i,counts))
   const side=a[i-1].c>a[i-288].o?-1:1
   const row={entry:a[i].t,exit:a[i].t+3600000,v:side*(a[i+11].c/a[i].o-1)-.001,s:a[i].symbol}
   if(counts[3])reference.push(row)
   book.close(i,row.v)
   monitors.forEach((m,k)=>{
     m.close(i,row.v)
     const d=decisions[k]
     if(d.base)ledger[k].base.push(row)
     if(d.main)ledger[k].main.push(row)
     if(d.accepted)ledger[k].core.push(row)
   })
  }
 }
 const split=a=>[statsTP(a.filter(x=>x.entry<cut)),statsTP(a.filter(x=>x.entry>=cut))]
 return {cut,reference:split(reference),profiles:ledger.map(l=>({config:l.config,base:split(l.base),main:split(l.main),core:split(l.core)}))}
}
export function scanBTC(files,stageOnly=false){
 const configs=[]
 for(const n of [4,6,8])for(const minBase of [1,1.05,1.2])for(const auto of [false,true])
   configs.push({stageOnly,baseN:n,mainN:n,minBase,minMain:minBase+.05,auto})
 const a=files.flatMap(csv=>csv.trim().split(/\r?\n/).slice(1).map(line=>{
 const [stamp,o,h,l,c]=line.split(',')
 return {t:Date.parse(stamp.replace(' ','T')+'Z'),o:Number(o),c:Number(c),symbol:'BTCUSDT'}
 }))
 if(a.length!==1440||a.some((b,i)=>b.t!==Date.UTC(2024,0,1)+3600000*i))throw Error('missing bars')
 const panel=[a],cut=a[0].t+42*86400000
 const ledger=configs.map(config=>({config,base:[],main:[],core:[]}))
 const reference=[]
 for(const a of panel)for(let h=0;h<24;h++){
  const book=new StageBook([1.05,1.05,1.05,1.05])
  const monitors=configs.map(c=>new CoreResults(c))
  for(let i=24+h;i<a.length;i+=24){
   const counts=book.open(i)
   const decisions=monitors.map(m=>m.open(i,counts))
   const side=-Math.sign(a[i-1].c-a[i-24].o)
   const row={entry:a[i].t,exit:a[i].t+3600000,v:side*(a[i].c/a[i].o-1)-.001,s:a[i].symbol}
   if(counts[3])reference.push(row)
   book.close(i,row.v)
   monitors.forEach((m,k)=>{
     m.close(i,row.v)
     const d=decisions[k]
     if(d.base)ledger[k].base.push(row)
     if(d.main)ledger[k].main.push(row)
     if(d.accepted)ledger[k].core.push(row)
   })
  }
 }
 const split=a=>[statsTP(a.filter(x=>x.entry<cut)),statsTP(a.filter(x=>x.entry>=cut))]
 return {cut,reference:split(reference),profiles:ledger.map(l=>({config:l.config,base:split(l.base),main:split(l.main),core:split(l.core)}))}
}