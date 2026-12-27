// Offline only. Input: CTS-G sim_orders.csv and micro_events.csv (UTC).
// Net values use percent points of fixed notional. Eight shared slots.
export const defaults = Object.freeze({mode:'maximum', slots:8, microSlots:4, microWeight:0.25})
export function replay(events, start, end, mode=defaults.mode, limits=defaults) {
  const {slots,microSlots}=limits
  if(!Number.isInteger(slots)||slots<1||slots>32||!Number.isInteger(microSlots)||
     microSlots<0||microSlots>Math.min(16,slots)) throw Error('invalid replay capacity')
  let microOpen=0
  if (!['maximum','rolling','pause','defensive','core'].includes(mode)) throw Error('unknown mode')
  if (!(Number.isInteger(start)&&Number.isInteger(end)&&end>start)) throw Error('invalid hours')
  const hours=Array.from({length:end-start},(_,i)=>({hour:start+i,count:0,net:0,stress:0}))
  const pending=[], open=new Map(), history=new Map(), trades=[]
  let gross=0,loss=0,sg=0,sl=0,eq=0,peak=0,dd=0
  function settle(time) {
    while(pending.length && pending[0].x<=time) {
      const a=pending.shift(), key=a.id
      const h=history.get(key)||[]
      h.push(a.v/a.f-0.05)
      if(h.length>10) h.shift()
      history.set(key,h)
      if(!a.size) continue
      open.delete(a.s)
      if(a.micro) microOpen--
      const hour=hours[Math.ceil(a.x/60)-1-start]
      if(!hour) continue
      const v=a.v*a.size, stress=v-0.05*a.f*a.size
      hour.count++
      hour.net+=v
      hour.stress+=stress
      gross+=Math.max(v,0)
      loss+=Math.max(-v,0)
      sg+=Math.max(stress,0)
      sl+=Math.max(-stress,0)
      eq+=v
      peak=Math.max(peak,eq)
      dd=Math.max(dd,peak-eq)
      trades.push({symbol:a.s,profile:key,entry:a.t,exit:a.x,net:v})
    }
  }
  for(const a of [...events].sort((a,b)=>a.t-b.t||Number(a.micro)-Number(b.micro)||a.s.localeCompare(b.s)||a.id.localeCompare(b.id))) {
    if(!a.s||!a.id||!Number.isInteger(a.t)||!Number.isInteger(a.x)||a.x<=a.t||!Number.isFinite(a.v)||!(a.f>0&&Number.isFinite(a.f))) throw Error('invalid event')
    if(a.t>=end*60) break
    settle(a.t)
    const h=history.get(a.id)||[]
    const strong=h.length===10 && h.reduce((z,v)=>z+(v<0?1.4*v:v),0)>=0
    const prev=hours[Math.floor(a.t/60)-start-1]
    const weak=prev && prev.net<0
    const avoid=(mode==='pause'&&weak)||(mode==='core'&&a.micro)
    const allowed=a.t>=start*60&&!avoid&&!open.has(a.s)&&open.size<slots&&
      (!a.micro||microOpen<microSlots)
    let size=0
    if(allowed) {
      open.set(a.s,a.micro)
      if(a.micro) microOpen++
      size=(a.micro?defaults.microWeight:1)/slots
      if(mode==='rolling'&&!strong) size*=0.25
      if(mode==='defensive'&&weak) size*=0.25
    }
    // Shadow signals update profile history only at their simulated exit.
    pending.push({...a,size})
    pending.sort((a,b)=>a.x-b.x)
  }
  settle(end*60)
  const ratio=(g,l)=>l?g/l:null
  return {mode,slots,microSlots,orders:trades.length,unresolved:open.size,positive:hours.filter(h=>h.net>0).length,
    negative:hours.filter(h=>h.net<0).length,idle:hours.filter(h=>!h.count).length,
    pf:ratio(gross,loss),stressPF:ratio(sg,sl),net:eq,drawdown:dd,hours,trades}
}
export function parse(core,micro,epoch) {
  const lines=s=>s.trim().split(/\r?\n/).slice(1).map(l=>l.split(','))
  const minute=s=>(Date.parse(s.replace(' ','T')+'Z')-Date.parse(epoch))/60000
  const map=new Map()
  for(const [,name,t,x,s,id,,,f,v] of lines(core)) {
    if(!['Axis+Block','Relate'].includes(name)) continue
    const key=[t,s,id].join('|')
    const a=map.get(key)||{t:minute(t),x:minute(x),s,id:'core-'+id,micro:false,v:0,f:0,n:0}
    if(a.x!==minute(x)||a.n&&Math.abs(a.v/a.f-Number(v)/Number(f))>1e-7) throw Error('inconsistent shared signal')
    a.v+=Number(v)
    a.f+=Number(f)
    a.n++
    map.set(key,a)
  }
  const events=[...map.values()].map(a=>({...a,v:a.v/a.n,f:a.f/a.n}))
  for(const [id,t,x,v,s] of lines(micro)) events.push({t:+t,x:+x,v:+v,s,id:'micro-'+id,micro:true,f:1})
  if(!map.size||events.length===map.size) throw Error('missing input')
  return events
}
