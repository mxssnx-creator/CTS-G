import {readFileSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'
import {trails,TrailingStop,TrailSelector} from './trailing.mjs'
import {statsTP} from './micro-panel.mjs'

const [config,source,dir,output]=process.argv.slice(2)
const sets=JSON.parse(readFileSync(config)).selected
const cut=42*1440
const tape=new Map(),prices=new Map()
for(const line of readFileSync(source,'utf8').trim().split('\n')){
 const [step,scope,s,t,x,v]=JSON.parse(line)
 const key=step+'/'+scope
 if(!tape.has(key))tape.set(key,[])
 tape.get(key).push({s,t,x,v:v/100})
}
function candles(s,t,x){
 if(!prices.has(s)){
   if(!/^[A-Z0-9]+-USDT$/.test(s))throw Error('invalid market')
   const buf=readFileSync(join(dir,s+'.bin'))
   prices.set(s,new Float64Array(buf.buffer,buf.byteOffset,buf.byteLength/8))
 }
 const a=prices.get(s),bars=[]
 for(let i=t;i<x;i++){
   const k=i*6
   if(a[k]!==a[0]+i*60000)throw Error('incomplete minute')
   bars.push({timestamp:a[k],open:a[k+1],high:a[k+2],low:a[k+3],close:a[k+4]})
 }
 return bars
}
function score(rows){
 const daily=new Map()
 for(const {x,v} of rows){
   const d=Math.floor((x-1)/1440)
   daily.set(d,(daily.get(d)??0)+v)
 }
 return {...statsTP(rows.map(({x,v})=>({exit:x*60000,v}))),
   positiveDays:[...daily.values()].filter(x=>x>0).length,
   negativeDays:[...daily.values()].filter(x=>x<0).length}
}
const report={},picked=[]
for(const [key,rows] of tape){
 const [step,scope]=key.split('/'), cfg=sets[step]
 const side=cfg.name.split('/')[2]==='1'?'long':'short',d=side==='long'?1:-1
 const lanes=new Map([['off',rows]]),selectors=new Map()
 for(const row of rows){
   const {s,t,x,v}=row,bars=candles(s,t,x),p=bars[0].open
   if(!selectors.has(s))selectors.set(s,new TrailSelector())
   const selector=selectors.get(s),auto=selector.choose(),outcomes={off:v}
   for(const {name} of trails)for(const scale of [.75,1,1.25]){
     const id=name+'@'+scale
     const stop=new TrailingStop(side,p,.001,name,scale)
     let result=row
     for(const [j,bar] of bars.entries()){
       // Original target reached on an opening gap has priority over later intrabar moves.
       if(d*(bar.open/p-1)>=cfg.target)break
       const fill=stop.advance(bar)
       if(fill!==null){
         result={s,t,x:t+j+1,v:d*(fill/p-1)-.001}
         break
       }
     }
     if(!lanes.has(id))lanes.set(id,[])
     lanes.get(id).push(result)
     if(scale===1)outcomes[name]=result.v
   }
   if(!lanes.has('auto'))lanes.set('auto',[])
   lanes.get('auto').push(auto==='off'?row:lanes.get(auto+'@1').at(-1))
   selector.settle(outcomes)
 }
 const baseline=score(rows.filter(x=>x.t<cut))
 let best='off',bestScore=0
 const trials={}
 for(const [id,a] of lanes){
   const train=score(a.filter(x=>x.t<cut))
   const test=score(a.filter(x=>x.t>=cut))
   trials[id]={train,test}
   const merit=train.net-baseline.net+.25*(baseline.dd-train.dd)
   if(train.count>=60&&train.dd<=baseline.dd&&train.net>=baseline.net&&train.stress>=baseline.stress&&
      train.positiveDays>=baseline.positiveDays&&train.negative<=baseline.negative&&merit>bestScore){
     best=id;bestScore=merit
   }
 }
 report[key]={best,off:trials.off.test,selected:trials[best].test,auto:trials.auto.test}
 for(const {s,t,x,v} of lanes.get(best))picked.push(JSON.stringify([+step,scope,s,t,x,v*100]))
}
writeFileSync(output,picked.join('\n')+'\n')
console.log(JSON.stringify(report,null,2))
