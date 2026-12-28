// Five UTC-aligned, consecutive closed minutes only. No synthetic short bars.
export function fiveMinutes(a){
 if(a[0]%300000||a.length%30)throw Error('need complete UTC five-minute groups')
 const result=new Float64Array(a.length/5)
 for(let i=0;i<a.length;i+=30){
   let high=-Infinity,low=Infinity,volume=0
   for(let j=i;j<i+30;j+=6){
     if(a[j]!==a[0]+j/6*60000)throw Error('gap')
     high=Math.max(high,a[j+2])
     low=Math.min(low,a[j+3])
     volume+=a[j+5]
   }
   result.set([a[i],a[i+1],high,low,a[i+28],volume],i/5)
 }
 return result
}
export function clock(step,hasTrades=false){
 if(!Number.isInteger(step)||step<1||step>30)throw Error('invalid TP step')
 if(step<=4&&hasTrades)return {signalSeconds:10,execution:'ticks'}
 return {signalSeconds:step>=15?300:60,execution:'OHLC',minuteFallback:step<=4}
}
