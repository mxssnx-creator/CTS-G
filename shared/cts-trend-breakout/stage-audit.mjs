import { StageBook, stages } from './progression.mjs'

// A tape belongs to exactly one set. Times in UTC milliseconds. Pass warm-up
// events before from. Each close contributes at most once per stage.
export function auditStages(tape, floors, from, until, options={}) {
  if (!Number.isSafeInteger(from)||!Number.isSafeInteger(until)||from>=until) throw Error('Bad interval')
  const book=new StageBook(floors,options.edge,options)
  const rows=stages.map(stage=>({stage,orders:0,gain:0,loss:0,net:0,peak:0,dd:0,hours:new Map()}))
  const pending=new Map(), events=[]
  tape.forEach(({entry,exit,net},i)=>{
    if(!Number.isSafeInteger(entry)||!Number.isSafeInteger(exit)||entry>exit||!Number.isFinite(net)) throw Error('Bad trade')
    if(entry<until) events.push([entry,0,i],[exit,1,i])
  })
  let id=0
  for(const [time,isClose,i] of events.sort((a,b)=>a[0]-b[0]||a[1]-b[1]||a[2]-b[2])){
    if(time>=until) break
    const {entry,net}=tape[i]
    if(!isClose){
      const counts=book.open(++id,1,entry>=from)
      pending.set(i,{id,counts,factor:book.relateFactor(id)})
      continue
    }
    const p=pending.get(i)
    book.close(p.id,net)
    pending.delete(i)
    if(entry<from) continue
    rows.forEach((r,d)=>{
      if(!p.counts[d])return
      const size=d===3?p.factor:1
      if(!size)return
      const v=size*net,h=Math.floor(time/3600000)
      r.orders++
      r.gain+=Math.max(0,v)
      r.loss+=Math.max(0,-v)
      r.net+=v
      r.peak=Math.max(r.peak,r.net)
      r.dd=Math.max(r.dd,r.peak-r.net)
      r.hours.set(h,(r.hours.get(h)??0)+v)
    })
  }
  return rows.map(({hours,...r},i)=>{
    const prior=rows[i-1]
    return {...r,pf:r.loss?r.gain/r.loss:null,
      pfNondecreasing:prior&&prior.loss&&r.loss?r.gain*prior.loss>=prior.gain*r.loss:null,
      positive:[...hours.values()].filter(x=>x>0).length,
      negative:[...hours.values()].filter(x=>x<0).length,hours:Object.fromEntries(hours)}
  })
}
