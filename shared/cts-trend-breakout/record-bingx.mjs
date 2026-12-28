// Node >=22, public linear swap trades only. One file per connection.
import {gunzipSync} from 'node:zlib'
import {TenSeconds} from './ten-seconds.mjs'
const symbol=process.argv[2]
if(!/^[A-Z0-9]+-USDT$/.test(symbol))throw Error('Expected BTC-USDT or another linear symbol')
const stream=new TenSeconds(symbol,b=>console.log(JSON.stringify(b)),true)
const ws=new WebSocket('wss://open-api-swap.bingx.com/swap-market')
ws.binaryType='arraybuffer'
const topic=symbol+'@trade'
ws.onopen=()=>ws.send(JSON.stringify({id:crypto.randomUUID(),reqType:'sub',dataType:topic}))
ws.onmessage=({data})=>{
 const buf=Buffer.from(data)
 const str=(buf[0]===31&&buf[1]===139?gunzipSync(buf):buf).toString('utf8').trim()
 if(str==='Ping'){ws.send('Pong');return}
 const msg=JSON.parse(str)
 if(msg.code!=null&&Number(msg.code)!==0)throw Error('subscription rejected')
 if(msg.dataType===topic)stream.ingest(Array.isArray(msg.data)?msg.data:[msg.data])
}
ws.onclose=()=>{console.error('Disconnected. Start a new independent recording.');process.exitCode=1}
