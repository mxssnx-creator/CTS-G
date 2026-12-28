// Inputs: one binary per market, little endian float64 rows [UTC ms,O,H,L,C,V].
import {readFileSync,readdirSync} from 'node:fs'
import {ExecutionMirror} from './execution.mjs'
import {readPF} from './core-results.mjs'
import {statsTP} from './micro-panel.mjs'
import {clock,fiveMinutes} from './replay-clock.mjs'
const dir=process.argv[2]
const steps=[...new Set((process.argv[3]??'1,2,3,4').split(',').map(Number))]
if(!steps.length)throw Error('missing TP steps')
const clocks=Object.fromEntries(steps.map(step=>[step,clock(step)]))
const markets=readdirSync(dir).filter(x=>x.endsWith('.bin')).sort()
const totals=new Map()
let start,minutes
for(const file of markets){
 const buf=readFileSync(dir+'/'+file)
 if(!buf.length||buf.length%48)throw Error('partial minute')
 const a=new Float64Array(buf.buffer,buf.byteOffset,buf.byteLength/8)
 start??=a[0];minutes??=a.length/6
 if(a.length!==6*minutes||minutes<28*1440)throw Error('short data')
 for(let j=0;j<a.length;j+=6){
   if(!Number.isFinite(a[j+1]+a[j+2]+a[j+3]+a[j+4]+a[j+5])||a[j+5]<0||a[j]!==start+j/6*60000||!(a[j+3]>0&&a[j+3]<=Math.min(a[j+1],a[j+4])&&a[j+2]>=Math.max(a[j+1],a[j+4])))throw Error('bad minute')
 }
 const coarse=steps.some(step=>step>=15)?fiveMinutes(a):null
 const base=a
 for(const step of steps){
 const stride=clocks[step].signalSeconds/60
 const a=stride===5?coarse:base,nBars=minutes/stride,span=15/stride
 for(const d of [1,-1])for(const hold of [5,15,30]){
  const meta={symbol:file.slice(0,-4),side:d>0?'long':'short',family:'reversal',range:'micro',mode:'fixed',set:'tp'+step,lane:'hold'+hold}
  const strategies=['unit','axisNet','relate','axisRelate'].map(sizing=>{
    const key=[step,hold,sizing].join('/')
    if(!totals.has(key))totals.set(key,{exec:[],core:[],sets:0,qualified:0})
    const t=totals.get(key);t.sets++
    return {t,m:new ExecutionMirror({check:'last8',sizing,coreResults:{minPF:1.05}})}
  })
  const history=[[],[],[],[]]
  const tp=.001*(step+1),sl=tp*1.5
  const duration=hold/stride
  for(let i=span;i+duration<=nBars;i++){
    if(d*(a[6*i-2]/a[6*(i-span)+1]-1)>-.002)continue
    const p=a[6*i+1]
    let j=i,v
    for(;j<i+duration;j++){
      const gap=d*(a[6*j+1]/p-1)
      const low=d*(a[6*j+(d>0?3:2)]/p-1),high=d*(a[6*j+(d>0?2:3)]/p-1)
      v=gap<=-sl?gap:gap>=tp?tp:low<=-sl?-sl:high>=tp?tp:j===i+duration-1?d*(a[6*j+4]/p-1):null
      if(v!==null)break
    }
    v-=.001
    let pass=true
    for(let k=0;k<4;k++){
      const h=history[k],n=[10,6,6,4][k]
      pass=readPF(h,n)>=[1.01,1.05,1.05,1.1][k]
      h.push(v);if(h.length>n)h.shift()
      if(!pass)break
    }
    if(pass)for(const {t,m} of strategies){
      const id=i+1,intent=m.admit({id,meta,floor:1.1,volume:1,validated:true})
      m.settleBatch([{id,net:v}])
      const row=m.lastExecution
      if(row?.id===id&&i>=nBars-28*1440/stride){
        const result={exit:a[6*j]+60000*stride,v,size:row.size}
        t.exec.push(result)
        if(intent)t.core.push(result)
      }
      if(intent)m.cancelUnfilled(id)
    }
    i=j
  }
  for(const {t,m} of strategies)if(m.core(meta).executed.qualified)t.qualified++
 }
}
}
console.log(JSON.stringify({markets,start,minutes,clocks,results:[...totals].map(([key,{sets,qualified,exec,core}])=>({key,sets,qualified,exec:statsTP(exec),core:statsTP(core)}))},null,2))
