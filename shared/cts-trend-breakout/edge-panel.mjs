import {StageBook} from './progression.mjs'
export function edgePanel(csv) {
 const bars=csv.flatMap(s=>s.trim().split(/\r?\n/).slice(1).map(l=>{
   const [stamp,o,h,low,c]=l.split(',')
   return [Date.parse(stamp.replace(' ','T')+'Z'),+o,+c]
 }))
 if(bars.length!==1440||bars.some(([time,o,c],i)=>time!==Date.UTC(2024,0,1)+i*3600000||!(o>0&&c>0))) throw Error('incomplete panel')
 const output=[]
 for(const pause of [true])for(const trend of [1,-1])for(const minSamples of [4,8,12]){
  const floors=[1.05,1.1,1.15,1.2],books=new Map()
  const rows=floors.map(()=>({wins:0,losses:0,gain:0,loss:0,net:0,peak:0,dd:0}))
  for(let i=24;i<bars.length;i++){
   // Each UTC hour trains separately.
   const key=i%24
   if(!books.has(key))books.set(key,new StageBook(floors,{minSamples,minPf:1.05},{pause}))
   const b=books.get(key), counts=b.open(i)
   const v=trend*Math.sign(bars[i-1][2]-bars[i-24][1])*(bars[i][2]/bars[i][1]-1)-.001
   b.close(i,v)
   if(i<24*42)continue
   counts.forEach((n,j)=>{
    if(!n)return
    const r=rows[j]
    r.net+=v
    r.peak=Math.max(r.net,r.peak)
    r.dd=Math.max(r.dd,r.peak-r.net)
    if(v>0){r.wins++;r.gain+=v}else{r.losses++;r.loss-=v}
   })
  }
  output.push({pause,trend,minSamples,floor:floors[3],rows:rows.map(r=>[r.wins,r.losses,r.loss?+(r.gain/r.loss).toFixed(3):null,+r.net.toFixed(5),+r.dd.toFixed(5)])})
 }
 return output
}