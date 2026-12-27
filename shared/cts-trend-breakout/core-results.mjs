// Unique, settled net observations per exact source set, never path counts.
export function readPF(rows,n,stress=0){
  if(rows.length<n)return null
  let gain=0,loss=0
  for(let i=rows.length-n;i<rows.length;i++){
    const v=rows[i]-stress
    if(v>0)gain+=v
    else loss-=v
  }
  return loss?gain/loss:gain?Infinity:0
}
export class CoreResults {
  constructor({baseN=12,mainN=8,minBase=1.05,minMain=1.1,auto=false,stageOnly=false}={}){
    if(![baseN,mainN].every(n=>Number.isSafeInteger(n)&&n>=2&&n<=64)||
      ![minBase,minMain].every(f=>Number.isFinite(f)&&f>0))throw Error('Invalid core settings')
    Object.assign(this,{baseN,mainN,minBase,minMain,auto,stageOnly,base:[],main:[],raw:[],pending:new Map()})
  }
  open(id,counts){
    if(this.pending.has(id))throw Error('Duplicate core event')
    const base=counts[0]>0 && (this.stageOnly||readPF(this.raw,this.baseN)>=this.minBase)
    const basePF=readPF(this.base,this.baseN)
    const main=base && counts[1]>0 && basePF>=this.minBase
    const corePF=readPF(this.main,this.mainN)
    // Under stressed trailing results require a higher hurdle, never lower the minimum.
    const floor=this.minMain+(this.auto&&readPF(this.main,this.mainN,.0005)<1?.15:0)
    const accepted=main && corePF>=floor
    this.pending.set(id,{base,main})
    return {base,main,accepted,basePF,corePF,floor}
  }
  close(id,net){
    if(!Number.isFinite(net))throw Error('Invalid net')
    const row=this.pending.get(id)
    if(!row)return false
    this.pending.delete(id)
    for(const a of [this.raw,row.base&&this.base,row.main&&this.main]){
      if(!a)continue
      a.push(net)
      if(a.length>64)a.shift()
    }
    return true
  }
}
// One constant-space lifetime ledger per exact executed lane. No sliding expiry.
export class ExecutedPF {
  #n=0; #gain=0; #loss=0
  add(cash){
    if(!Number.isFinite(cash))throw Error('Invalid execution')
    this.#n++
    this.#gain+=Math.max(0,cash)
    this.#loss+=Math.max(0,-cash)
  }
  read(minPF=1.05){
    if(!Number.isFinite(minPF)||minPF<=1)throw Error('Invalid Executed PF floor')
    const pf=this.#loss?this.#gain/this.#loss:this.#gain?Infinity:null
    return {closed:this.#n,gain:this.#gain,loss:this.#loss,pf,minPF,
      qualified:this.#n>=20 && pf>=minPF}
  }
}
