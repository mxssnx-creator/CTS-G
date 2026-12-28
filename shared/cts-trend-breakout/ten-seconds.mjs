// One aggregator per symbol and connection. First and unfinished windows are discarded.
export class TenSeconds {
 constructor(symbol,emit,keepTicks=false){
  this.keepTicks=keepTicks
  this.symbol=symbol
  this.emit=emit
  this.max=0
  this.windows=new Map()
  this.first=null
  this.previous=null
 }
 ingest(data){
  const events=[...data].sort((a,b)=>a.T-b.T)
  for(const {s,T,p,q} of events){
   const price=Number(p),qty=Number(q)
   if(s!==this.symbol||!Number.isSafeInteger(T)||T<=0||!(price>0&&qty>0&&Number.isFinite(price+qty)))throw Error('invalid trade')
   const t=Math.floor(T/10000)*10000
   if(t+10000<=this.max-3000)throw Error('late trade, discard recording')
   this.max=Math.max(this.max,T)
   if(this.first===null)this.first=t
   if(t<=this.first)continue
   if(!this.windows.has(t))this.windows.set(t,{t,s,o:price,h:price,l:price,c:price,v:0,first:T,last:T,count:0})
   const b=this.windows.get(t)
   if(this.keepTicks)(b.ticks??=[]).push([T,price])
   if(T<b.first){b.o=price;b.first=T}
   if(T>=b.last){b.c=price;b.last=T}
   b.h=Math.max(b.h,price)
   b.l=Math.min(b.l,price)
   b.v+=qty
   b.count++
  }
  for(const t of [...this.windows.keys()].sort((a,b)=>a-b)){
   if(t+10000>this.max-3000)break
   const gap=this.previous!==null&&t!==this.previous+10000
   this.windows.get(t).ticks?.sort((a,b)=>a[0]-b[0])
   this.emit({...this.windows.get(t),gap})
   this.previous=t
   this.windows.delete(t)
  }
 }
}
export function replayTen(bars,step,ratio,holdSeconds,sideAt){
 if(![1,2,3,4].includes(step)||!Number.isFinite(ratio)||ratio<=0||!Number.isSafeInteger(holdSeconds)||holdSeconds<300||holdSeconds%10)throw Error('invalid bracket')
 const rows=[]
 let history=[],position=null,previous=null
 for(const b of bars){
   if(!Number.isSafeInteger(b.t)||b.t%10000||!b.s||![b.o,b.h,b.l,b.c].every(x=>Number.isFinite(x)&&x>0)||b.l>Math.min(b.o,b.c)||b.h<Math.max(b.o,b.c))throw Error('invalid bar')
   if(previous&&(b.s!==previous.s||b.t<=previous.t))throw Error('mixed or unordered bars')
   if(b.gap||previous&&b.t!==previous.t+10000){
     if(position)throw Error('gap during position')
     history=[]
   }
   previous=b
   if(!position&&history.length){
     const d=sideAt(history.slice())
     if(![-1,0,1].includes(d))throw Error('invalid side')
     if(d)position={entry:b.t,d,p:b.o}
   }
   if(position){
     const {entry,p,d}=position,tp=(step+1)*.001,sl=tp*ratio
     const gap=d*(b.o/p-1),bad=d*((d>0?b.l:b.h)/p-1),good=d*((d>0?b.h:b.l)/p-1)
     let ret=gap<=-sl?gap:gap>=tp?tp:bad<=-sl?-sl:good>=tp?tp:b.t+10000-entry>=holdSeconds*1000?d*(b.c/p-1):null
     let ambiguous=gap>-sl&&gap<tp&&bad<=-sl&&good>=tp,exit=b.t+10000
     if(b.ticks && (good>=tp||bad<=-sl)){
       let hit=false,prev=b.t
       if(b.ticks.length!==b.count)throw Error('incomplete ticks')
       for(let i=0;i<b.ticks.length;){
         const stamp=b.ticks[i][0]
         if(!Number.isSafeInteger(stamp)||stamp<prev||stamp>=b.t+10000)throw Error('unordered ticks')
         prev=stamp
         let stop=null,take=false
         do{
           const price=b.ticks[i++][1]
           if(!Number.isFinite(price)||price<b.l||price>b.h)throw Error('bad tick')
           const r=d*(price/p-1)
           if(r<=-sl)stop=Math.min(stop??0,r)
           if(r>=tp)take=true
         }while(i<b.ticks.length&&b.ticks[i][0]===stamp)
         if(stop!==null||take){
           ambiguous=stop!==null&&take
           ret=stop??tp
           exit=stamp
           hit=true
           break
         }
       }
       if(!hit)throw Error('ticks disagree with bar')
     }
     if(ret!==null){
       rows.push({s:b.s,d,entry,exit,v:ret-.001,ambiguous})
       position=null
     }
   }
   history.push(b)
   if(history.length>128)history.shift()
 }
 return {rows,unresolved:Boolean(position)}
}