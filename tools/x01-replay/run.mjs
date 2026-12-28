import {readFileSync} from 'node:fs'
import {parse,replay} from './replay.mjs'
// node run.mjs sim_orders.csv micro_events.csv 2026-11-15T17:00Z 504 1008 > report.json
const [core,micro,epoch,lo,hi,slots="8",microCap="4"]=process.argv.slice(2)
if(!epoch?.endsWith('Z')||!Number.isFinite(Date.parse(epoch))) throw Error('UTC epoch required')
const events=parse(readFileSync(core,'utf8'),readFileSync(micro,'utf8'),epoch)
const variants=['maximum','core','rolling','pause','defensive'].map(mode=>{
  const {hours,trades,...stats}=replay(events,+lo,+hi,mode,{slots:+slots,microSlots:+microCap})
  const profiles={}
  for(const t of trades){
    const h=hours[Math.ceil(t.exit/60)-1-Number(lo)]
    if(h.net>=0) continue
    const a=profiles[t.profile]??={orders:0,net:0}
    a.orders++
    a.net+=t.net
  }
  return {...stats,lossHourContributions:profiles,hours:hours.map(h=>({...h,utc:new Date(Date.parse(epoch)+3600000*h.hour).toISOString()}))}
})
const ref=variants[0]
for(const v of variants){
  v.lossToWin=v.hours.filter((h,i)=>h.net>0&&ref.hours[i].net<0).length
  v.lossToIdle=v.hours.filter((h,i)=>!h.count&&ref.hours[i].net<0).length
  v.winToLoss=v.hours.filter((h,i)=>h.net<0&&ref.hours[i].net>0).length
}
console.log(JSON.stringify(variants,null,2))
