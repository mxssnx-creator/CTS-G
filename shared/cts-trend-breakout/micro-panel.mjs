import { Relations } from './execution.mjs'
import { initialRelate, multiplier, settleRelate } from './relate.mjs'
export function segments(csv){
 const parts=[[]]
 let previous
 for(const line of csv.trim().split(/\r?\n/).slice(1)){
  const [symbol,stamp,...values]=line.split(',')
  const t=Date.parse(stamp.replace(' ','T')+'Z')
  const [o,h,l,c,v]=values.map(Number)
  if(!Number.isFinite(t+o+h+l+c+v)||l<=0||v<0||l>Math.min(o,c)||h<Math.max(o,c)||t<=previous)throw Error('invalid candle')
  if(previous && t-previous!==300000)parts.push([])
  parts.at(-1).push({symbol,t,o,h,l,c,v})
  previous=t
 }
 return parts
}
export function signals(a){
 const out=[]
 for(let i=24;i<a.length;i+=3){
  const prev=a[i-1]
  let vol=0,flow=0,pv=0,hi=-Infinity,lo=Infinity
  for(let j=i-21;j<i-1;j++){
   const {v,c,h,l}=a[j]
   vol+=v;pv+=v*(h+l+c)/3
   flow+=v*(2*c-h-l)/(h-l||1)
   hi=Math.max(hi,h);lo=Math.min(lo,l)
  }
  if(!vol)continue
  const impulse=(prev.c-prev.o)/prev.o
  const side=Math.sign(impulse)
  const dev=prev.c*vol/pv-1
  const send=(name,d)=>{if(d)out.push({i,name,d,s:a[i].symbol})}
  if(Math.abs(flow/vol)>.12&&side*flow>0)send('flow',side)
  if(Math.abs(dev)>.003&&dev*side<0)send('vwapReclaim',side)
  if(prev.v>vol/10&&Math.abs(impulse)>.003)send('force',side)
  if(prev.l<lo&&prev.c>lo&&side===1)send('failedBreak',1)
  if(prev.h>hi&&prev.c<hi&&side===-1)send('failedBreak',-1)
 }
 return out
}
export function bracket(a,{i,d},step,ratio,hold){
 const tp=.001*(1+step),sl=tp*ratio,p=a[i].o
 if(i+hold>a.length)return null
 for(let j=i;j<i+hold;j++){
  const b=a[j],bad=d*((d>0?b.l:b.h)/p-1),good=d*((d>0?b.h:b.l)/p-1)
  const gap=d*(b.o/p-1)
  const r=gap<=-sl?gap:gap>=tp?tp:bad<=-sl?-sl:good>=tp?tp:j===i+hold-1?d*(b.c/p-1):null
  if(r!==null)return {entry:a[i].t,exit:b.t+300000,ambiguous:bad<=-sl&&good>=tp&&gap>-sl&&gap<tp,v:r-.001}
 }
}
function passes(h,n,floor){
 if(h.length<n)return false
 let g=0,l=0
 for(let i=h.length-n;i<h.length;i++)h[i]>0?g+=h[i]:l-=h[i]
 return g>0&&g>=floor*l
}
export function tape(panel,config){
 const {step,name,d,hold,ratio}=config
 const rows=[]
 for(const {a,sig} of panel){
  let free=0
  for(const z of sig){
   if(z.name!==name||z.d!==d||a[z.i].t<free)continue
   const r=bracket(a,z,step,ratio,hold)
   if(r){rows.push({...r,s:z.s});free=r.exit}
  }
 }
 return rows.sort((a,b)=>a.entry-b.entry||a.s.localeCompare(b.s))
}
export function gateTP(rows,n,won,lost,level=3){
 const states=new Map(),out=[]
 for(const row of rows){
  if(!states.has(row.s))states.set(row.s,{h:[],left:0})
  const z=states.get(row.s)
  if(z.free>row.entry)throw Error('unsettled history')
  if(z.left)z.left--
  else if(!n||!level||(passes(z.h,n,1.05)&&
    (level<2||passes(z.h,Math.max(3,n/2),1.1))&&
    (level<3||passes(z.h.map(x=>x-.0005),n,1.15)))){
    out.push(row)
    z.left=row.v>0?won:row.v<0?lost:0
  }
  z.free=row.exit
  z.h.push(row.v)
  if(z.h.length>32)z.h.shift()
 }
 return out
}
export function statsTP(rows){
 let g=0,l=0,sg=0,sl=0,eq=0,peak=0,dd=0
 const hours=new Map()
 for(const {exit,v,size=1} of [...rows].sort((a,b)=>a.exit-b.exit)){
  const u=v*size,r=(v-.0005)*size,k=Math.floor((exit-1)/3600000)
  g+=Math.max(0,u);l+=Math.max(0,-u);sg+=Math.max(0,r);sl+=Math.max(0,-r)
  eq+=u;peak=Math.max(peak,eq);dd=Math.max(dd,peak-eq)
  hours.set(k,(hours.get(k)||0)+u)
 }
 const values=[...hours.values()]
 return {ambiguous:rows.filter(r=>r.ambiguous).length,count:rows.length,pf:l?g/l:null,stress:sl?sg/sl:null,positive:values.filter(x=>x>0).length,negative:values.filter(x=>x<0).length,net:eq,dd}
}
export function coordinateTP(rows,cfg){
 const rel=new Relations(),state=new Map(),sets={axisNet:[],blockNet3:[],axisBlockNet3:[],relate:[]}
 const pending=[]
 for(const row of rows){
  while(pending.length&&pending[0].exit<=row.entry){
   const time=pending[0].exit,b=[]
   while(pending.length&&pending[0].exit===time){
    const e=pending.shift()
    b.push({snapshots:e.snapshots,net:e.v})
    state.set(e.s,settleRelate(e.prev,e.prev.losses,e.v))
   }
   rel.settle(b)
  }
  const snapshots=rel.decide({set:JSON.stringify(cfg),symbol:row.s,side:cfg.d>0?'long':'short',family:cfg.name,range:'Micro',mode:'replay'})
  const prev=state.get(row.s)??initialRelate
  for(const name of Object.keys(sets)){
   const size=name==='relate'?multiplier(prev.plan,prev.losses):snapshots[0].factors[name]
   if(size)sets[name].push({...row,size})
  }
  pending.push({...row,snapshots,prev});pending.sort((a,b)=>a.exit-b.exit)
 }
 return Object.fromEntries(Object.entries(sets).map(([k,r])=>[k,statsTP(r)]))
}
export function runTP(files){
 const groups=files.map(csv=>{
  const parts=segments(csv)
  if(parts.length!==1||parts[0].length!==8640)throw Error('missing 5-minute bars')
  return [parts[0].slice(0,4032),parts[0].slice(4032)]
 })
 const [train,test]=[0,1].map(i=>groups.map(g=>{
   if(g.length!==2||g[i].length!==[4032,4608][i]||g[i][0].t!==groups[0][i][0].t)throw Error('unexpected split')
   return {a:g[i],sig:signals(g[i])}
 }))
 const results=[]
 for(const step of [1,2,3,4])for(const d of [1,-1])for(const name of ['flow','vwapReclaim','force','failedBreak']){
  let best=null,tries=0
  for(const hold of [3,6,12,24])for(const ratio of [1,1.5,2]){
   const config={step,d,name,hold,ratio},raw=tape(train,config)
   for(const n of [0,6,12,24])for(const won of [0,1,3])for(const lost of [0,1,3,5]){
    const a=statsTP(gateTP(raw,n,won,lost))
    tries++
    if(a.count<50||!a.pf)continue
    const score=(a.stress>1?1000:0)+a.positive-a.negative+50*(a.pf-1)+100*(a.net-a.dd)
    if(!best||score>best.score)best={config:{...config,n,won,lost},score,train:a}
   }
  }
  if(!best){results.push({step,d,name,tries,disabled:'insufficient samples'});continue}
  const {config:c}=best
  const base=statsTP(tape(test,{...c,hold:24,ratio:1.5}))
  const candidate=tape(test,c)
  const stages=[0,1,2,3].map(k=>statsTP(gateTP(candidate,c.n,c.won,c.lost,k)))
  const final=stages[3]
  const coordinated=coordinateTP(gateTP(candidate,c.n,c.won,c.lost),c)
  const qualified=best.train.stress>1&&final.stress>1&&final.count>=Math.max(50,base.count*.8)&&final.pf>base.pf&&final.positive>=base.positive&&final.dd<=base.dd
  results.push({...best,tries,base,stages,coordinated,qualified})
 }
 return results
}
// Bounds expressed as gross price fractions. TP reward is before round-trip cost.
export const stopGrid=Object.freeze({
 1:[.001,.0015,.002,.003,.004,.006,.008,.01],
 2:[.0015,.002,.003,.0045,.006,.009,.012,.015],
 3:[.002,.003,.004,.006,.008,.012,.016],
 4:[.0025,.00375,.005,.0075,.01,.015,.02]
})
export function cascade(rows,{n,base,won,lost}){
 const sets=new Map(),layers=[[],[],[],[]]
 for(const r of rows){
  if(!sets.has(r.s))sets.set(r.s,{h:[[],[],[],[]],left:0})
  const z=sets.get(r.s)
  if(z.free>r.entry)throw Error('overlap')
  z.free=r.exit
  const pause=z.left>0
  if(pause)z.left--
  for(let i=0;i<4;i++){
   const h=z.h[i],k=[n,4,4,6][i],floor=[base,1,1.05,1.1][i]
   const eligible=h.length===k&&passes(h,k,floor)
   h.push(r.v-(i===3?.0005:0))
   if(h.length>k)h.shift()
   if(!eligible||pause)break
   layers[i].push(r)
   if(!i)z.left=r.v>0?won:r.v<0?lost:0
  }
 }
 return layers
}
export function tuneStops(files,prior){
 const groups=files.map(csv=>segments(csv)[0])
 const [train,test]=[0,1].map(i=>groups.map(g=>{
   const a=i?g.slice(4032):g.slice(0,4032)
   return {a,sig:signals(a)}
 }))
 const results=[]
 for(const old of prior){
  if(!old.config)continue
  const {step,d,name,hold,won,lost}=old.config
  const byFloor=[]
  for(const base of step<=2?[.65,.8,.95,1.05]:[.9,1.05]){
   let best
   for(const sl of stopGrid[step]){
    const ratio=sl/(.001*(1+step))
    const raw=tape(train,{step,d,name,hold,ratio})
    for(const n of [4,8,16]){
     const config={step,d,name,hold,won,lost,sl,ratio,n,base}
     const layers=cascade(raw,config)
     const a=statsTP(layers[3]),b=statsTP(layers[0])
     const score=(a.count>=30?1000:0)+(a.stress>1&&a.count>=30?1000:0)+a.positive-a.negative+100*(a.net-a.dd)+.01*b.count
     if(!best||score>best.score)best={score,config,train:a}
    }
   }
   const c=best.config,raw=tape(test,c),layers=cascade(raw,c)
   byFloor.push({...best,stages:layers.map(statsTP),coordinated:coordinateTP(layers[3],c)})
  }
  results.push(byFloor)
 }
 return results
}
export function pooled(rows,{n,base,won,lost}){
 const histories=[[],[],[],[]],pending=[],layers=[[],[],[],[]],pause=new Map()
 for(const r of rows){
  while(pending.length&&pending[0].r.exit<=r.entry){
   const {r:q,depth}=pending.shift()
   for(let j=0;j<=Math.min(depth,3);j++){
    const h=histories[j]
    h.push(q.v-(j===3?.0005:0))
    if(h.length>64)h.shift()
   }
   if(depth>0)pause.set(q.s,q.v>0?won:q.v<0?lost:0)
  }
  let depth=0
  if(pause.get(r.s)>0)pause.set(r.s,pause.get(r.s)-1)
  else for(let j=0;j<4;j++){
    if(!passes(histories[j],[n,12,8,12][j],[base,1,1.05,1.1][j]))break
    layers[j].push(r)
    depth++
  }
  pending.push({r,depth})
  pending.sort((a,b)=>a.r.exit-b.r.exit||a.r.s.localeCompare(b.r.s))
 }
 return layers
}
export function poolTest(files,prior){
 const panels=files.map(csv=>segments(csv)[0])
 const [train,test]=[0,1].map(i=>panels.map(g=>{
   const a=i?g.slice(4032):g.slice(0,4032)
   return {a,sig:signals(a)}
 }))
 return prior.flat().map(({config})=>{
  const raw=tape(train,config)
  const choices=[12,24,48].map(n=>{
    const c={...config,n},a=statsTP(pooled(raw,c)[3])
    return {config:c,train:a,score:(a.count>=30?1000:0)+a.positive-a.negative+100*(a.net-a.dd)}
  })
  const chosen=choices.sort((a,b)=>b.score-a.score)[0]
  const layers=pooled(tape(test,chosen.config),chosen.config)
  return {...chosen,stages:layers.map(statsTP),coordinated:coordinateTP(layers[3],chosen.config)}
 })
}
