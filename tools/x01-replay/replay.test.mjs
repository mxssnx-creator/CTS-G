import {replay,parse} from './replay.mjs'
function check(ok){if(!ok) throw Error('replay regression')}
const ev=(s,t,x,v,micro=false)=>({s,t,x,v,micro,id:'p',f:1})
const rows=[ev('a',0,60,-1),ev('a',1,22,10),ev('a',60,90,2),ev('b',120,180,-1)]
const r=replay(rows,0,3)
check(r.orders===3&&r.net===0&&r.pf===1&&r.negative===2&&r.drawdown===0.125)
check(replay(rows,0,3,'pause').orders===2)
check(replay(rows,0,3,'defensive').net===-0.1875)
check(replay(Array.from({length:12},(_,i)=>ev(String(i),0,1,1,true)),0,1).orders===4)
check(replay(Array.from({length:12},(_,i)=>ev(String(i),0,1,1)),0,1).orders===8)
check(replay([ev('a',0,61,1)],0,1).unresolved===1)
const c='header\na,Relate,2026-01-01 00:00,2026-01-01 00:15,A,1,5,0,1,1\nb,Axis+Block,2026-01-01 00:00,2026-01-01 00:15,A,1,5,0,1.5,1.5'
const data=parse(c,'header\n2,0,5,1,B,2,test','2026-01-01T00:00Z')
check(data.length===2&&replay(data,0,1).net===1.5/8)
check(replay(data,0,1,'rolling').net===1.5/32)

const limits={slots:32,microSlots:16}
const wide=Array.from({length:48},(_,i)=>ev(String(i),0,1,1,i<32))
check(replay(wide,0,1,'maximum',limits).orders===32)
check(replay(wide.filter(a=>a.micro),0,1,'maximum',limits).orders===16)
check(replay(wide,0,1,'maximum',limits).net===.625)
check(replay(wide.concat(wide.map(a=>({...a,t:1,x:2}))),0,1,'maximum',limits).orders===64)
