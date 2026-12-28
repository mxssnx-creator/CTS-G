import {readFileSync} from 'node:fs'
import {runTP,tuneStops,poolTest} from './micro-panel.mjs'
const coins='BTC ETH SOL XRP DOGE ADA BNB SUI LINK AVAX TRX LTC BCH AAVE DOT NEAR TON UNI WIF PEPE'.split(' ')
const files=coins.map(s=>readFileSync(process.argv[2]+'/'+s+'USDT_5m.csv','utf8'))
const main=runTP(files),stops=tuneStops(files,main),combined=poolTest(files,stops)
function report(main,stops,combined){
 const out=['model,tp,side,source,minutes,slPct,slRatio,lastN,basePF,skipWin,skipLoss,trainN,trainStress,baseN,mainN,realN,finalN,finalPF,stressPF,positiveHours,negativeHours,net,dd,ambiguous,axisPF,blockPF,axisBlockPF,relatePF']
 for(const [model,results] of [['screen',main],['local',stops.flat()],['pooled',combined]])for(const {config:c,train,stages,coordinated} of results){
   if(!c)continue
   const f=stages[3]
   out.push([model,c.step,c.d===1?'long':'short',c.name,5*c.hold,c.ratio*(1+c.step)*.1,c.ratio,c.n,c.base??(c.n?1.05:0),c.won,c.lost,train.count,train.stress,...stages.map(x=>x.count),f.pf,f.stress,f.positive,f.negative,f.net,f.dd,f.ambiguous,...['axisNet','blockNet3','axisBlockNet3','relate'].map(k=>coordinated[k].pf)].map(v=>typeof v==='number'?Number(v.toFixed(7)):v).join(','))
 }
 return out.join('\n')
}
console.log(report(main,stops,combined))
