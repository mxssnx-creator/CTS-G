import {readFileSync} from 'node:fs'
import {uniqueStageIds} from './batch.mjs'
import {ExecutionMirror} from './execution.mjs'
import {statsTP} from './micro-panel.mjs'

const cut=42*1440
const all=JSON.parse(readFileSync(process.argv[2])).selected
const groups=new Map()
for(const line of readFileSync(process.argv[3],'utf8').trim().split('\n')){
 const [step,scope,s,t,x,v]=JSON.parse(line)
 const key=JSON.stringify([step,scope,s])
 if(!groups.has(key))groups.set(key,[])
 groups.get(key).push([t,x,v/100])
}
const reports={}
const engines=['unit','axisNet','blockNet3','axisBlockNet3','relate','axisRelate']
const stageNames=['Base','Main','Real','Final']
const results=new Map()
const minimums=[5,10,15,20]
const comparison={}
function sample(scope,sizing,n){
 const key=scope+'/'+sizing
 return (comparison[key]??={})[n]??=([])}

function track(label,name,t,x,v,size=1){
 if(t<cut)return
 const k=label+':'+name
 if(!results.has(k))results.set(k,[])
 results.get(k).push({exit:x*60000,v,size})
}
for(const [key,tape] of groups){
 if(process.env.AUDIT_PROGRESS==='1')console.error(key,tape.length)
 const [step,scope,symbol]=JSON.parse(key)
 const cfg=all[step],label=step+'/'+scope
 const meta={set:cfg.name+'/'+step,symbol,family:cfg.name.split('/')[0],lane:scope,range:'TP'+step,side:cfg.name.split('/')[2]==='1'?'long':'short',mode:'replay'}
 const out=reports[label]??={sets:0,qualifiedSets:0,maxEndPerSet:0}
 out.sets++
 const stages=uniqueStageIds(tape,[1.05,1.05,1.06,1.1])
 stages.forEach((ids,depth)=>ids.forEach(i=>track(label,stageNames[depth],...tape[i])))
 const indices=stages[3]
 if(!indices.length)continue
 for(const sizing of engines){
   for(const n of minimums)sample(scope,sizing,n)
   const mirror=new ExecutionMirror({check:'last8',sizing})
   for(const i of indices){
     const id=i+1,[t,x,v]=tape[i]
     const prior=mirror.core(meta).executed
     const intent=mirror.admit({id,meta,floor:1.1,volume:1,validated:true})
     mirror.settleBatch([{id,net:v}])
     if(mirror.lastExecution?.id===id)track(label,'end/'+sizing,t,x,v,mirror.lastExecution.size)
     if(mirror.lastExecution?.id===id && t>=cut){
       if(Boolean(intent)!==(prior.closed>=20 && prior.pf>=prior.minPF))throw Error('Core mismatch')
       for(const n of minimums)if(prior.closed>=n && prior.pf>=prior.minPF)
         sample(scope,sizing,n).push({exit:x*60000,v,size:mirror.lastExecution.size})
     }
     if(intent){
       track(label,'core/'+sizing,t,x,v,intent.volume)
       mirror.cancelUnfilled(id)
     }
   }
   if(sizing==='unit'){
     const e=mirror.core(meta).executed
     out.maxEndPerSet=Math.max(out.maxEndPerSet,e.closed)
     out.qualifiedSets+=Number(e.qualified)
   }
 }
}
for(const [k,rows] of results){
 const [label,name]=k.split(':')
 const daily=new Map()
 for(const {exit,v,size} of rows){
   const day=Math.floor((exit-1)/86400000)
   daily.set(day,(daily.get(day)??0)+v*size)
 }
 reports[label][name]={...statsTP(rows),positiveDays:[...daily.values()].filter(x=>x>0).length,
                       negativeDays:[...daily.values()].filter(x=>x<0).length}
}
if(process.argv[4]){
 const {writeFileSync}=await import('node:fs')
 for(const byN of Object.values(comparison))for(const n of minimums)byN[n]=statsTP(byN[n])
 writeFileSync(process.argv[4],JSON.stringify(comparison,null,2))
}
console.log(JSON.stringify(reports,null,2))
