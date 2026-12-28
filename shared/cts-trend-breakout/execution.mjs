import {ExecutedPF} from './core-results.mjs'
import { initialRelate, multiplier, settleRelate } from './relate.mjs'
import { trails, TrailSelector } from './trailing.mjs'
import { SettledPolicy, methods } from './settled.mjs'
import { StageBook } from './progression.mjs'

// Feed each closed, cost-inclusive result once. Every gate sees the entire
// eligible shadow tape so rejecting one order never freezes later qualification.
export const windows = Object.freeze([8, 12, 16, 20, 24, 25, 32])
export const checks = Object.freeze(['reference', ...windows.map(n => 'last' + n),
  'both', 'persistent', 'stress', 'robust', 'auto', 'recovery'])
const push = (a, v, n = 64) => { a.push(v); if (a.length > n) a.shift() }
const total = a => a.reduce((x, y) => x + y, 0)
function stats(a, n, floor, haircut = 0, trim = false) {
  if (a.length < n) return false
  let g = 0, l = 0, best = 0
  for (let i = a.length - n; i < a.length; i++) {
    const x = a[i] - haircut
    if (x > 0) { g += x; best = Math.max(best, x) }
    else l -= x
  }
  if (trim) g -= best
  return g > l && g >= floor * l
}
const gate = (a, floor) => {
  const out = { reference: true }
  for (const n of windows) out['last' + n] = stats(a, n, floor)
  out.both = out.last12 && out.last24
  out.persistent = out.last12 && stats(a.slice(0, -6), 6, floor) && stats(a, 6, floor)
  out.stress = stats(a, 12, floor, .0005)
  out.robust = stats(a, 12, floor, .0005, true) && stats(a, 24, floor, .0005)
  return out
}

export class EndCheck {
  #history = []
  #trials = new Map()
  #floor
  #paused = true
  #funded = []
  #recovery = []
  constructor(floor) {
    if (!Number.isFinite(floor) || floor < 1) throw Error('Invalid PF floor')
    this.#floor = floor
  }
  decide() {
    const enabled = gate(this.#history, this.#floor)
    enabled.recovery = !this.#paused && enabled.last12
    let winner = null, best = -Infinity
    for (const [key, a] of this.#trials) {
      if (!enabled[key] || key === 'reference' || !stats(a, 8, this.#floor)) continue
      // Choose only on settled shadow trades, penalizing the largest single gain.
      const score = total(a) - Math.max(0, ...a)
      if (score > 0 && score > best) { best = score; winner = key }
    }
    return Object.freeze({ ...enabled, auto: winner !== null, winner })
  }
  settle(net, decision) {
    if (!Number.isFinite(net)) throw Error('Missing close')
    if (this.#paused) {
      push(this.#recovery, net, 12)
      if (stats(this.#recovery, 12, Math.max(1.2, this.#floor), .0005)) {
        this.#paused = false
        this.#funded = []
      }
    } else if (decision.recovery) {
      push(this.#funded, net, 8)
      if (this.#funded.length >= 4 && !stats(this.#funded, this.#funded.length, 1)) {
        this.#paused = true
        this.#recovery = []
      }
    }
    for (const k of checks) {
      if (k === 'auto' || k === 'recovery' || !decision[k]) continue
      if (!this.#trials.has(k)) this.#trials.set(k, [])
      push(this.#trials.get(k), net, 24)
    }
    push(this.#history, net)
  }
}

export const scopes = ['set', 'symbol', 'family', 'range', 'direction']
function keys({ set, symbol, family, range, side, mode, lane = "default" }) {
  const fields = [set, symbol, family, range, side, mode, lane]
  if (!fields.every(x => typeof x === 'string' && x.length) ||
      !['long', 'short'].includes(side)) throw Error('Incomplete relation')
  return [fields, [symbol], [family], [range], []].map((p, i) =>
    JSON.stringify([mode, side, scopes[i], ...p]))
}

function relation() {
  return { history: [], steps: Array.from({ length: 6 }, () => []),
    cycles: new Map(), trials: new Map(), streak: 0, equity: 0, peak: 0 }
}

function factors(r) {
  const a = r.history, recent = a.slice(-12)
  const out = { unit: 1 }
  for (const n of [4, 8, 12])
    out['axis' + n] = a.at(-1) < 0 && stats(a, n, 1.2) ? .1 : 0
  let level = 0
  for (let n = 1; n <= 6; n++) {
    if (a.length >= n && total(a.slice(-n)) > 0) level++
    // A positive recent PF is required before any increase.
    out['block' + n] = stats(a, 8, 1.1) ? 1 + .1 * level : 1
  }
  const bucket = r.steps[r.streak]
  out.relate = r.streak && stats(bucket, 6, 1.1) && stats(bucket.slice(0, -6), 6, 1.1)
    ? 1 + .1 * r.streak : 1
  const downside = Math.sqrt(total(recent.map(x => Math.min(0, x) ** 2)) / Math.max(1, recent.length))
  const dd = r.peak - r.equity
  out.reserve = Math.max(.25, Math.min(1, .002 / Math.max(.002, downside)) / (1 + dd / .01))
  out.blend = Math.min(1.5, (out.block6 * out.relate + out.axis4) * out.reserve)
  let score = 0
  out.auto = out.reserve
  for (const [k, trials] of r.trials) {
    if (!out[k] || trials.length < 12 || !stats(trials, 12, 1.05)) continue
    const excess = total(trials) - Math.max(0, ...trials)
    if (excess > score) { score = excess; out.auto = out[k] }
  }
  // Keep the validated entry. Only release more of the original budget
  // on prior evidence. Never multiply allocations across relation scopes.
  const stable = stats(a, 12, 1.05, .0002, true)
  const recovery = out.axis4 && (out.axis8 || out.axis12)
  out.axisReserve = out.reserve * (recovery ? 1 : stable ? .75 : .35)
  let support = 0
  for (let n = 1; n <= 6; n++) {
    // Each count compares two disjoint complete blocks of its own width.
    const ok = stats(a, n, 1.05) && stats(a.slice(0, -n), n, 1.05)
    if (ok) support++
    out['blockReserve' + n] = out.reserve * (stable && ok ? 1 : ok ? .65 : .35)
  }
  out.dcaReserve = out.reserve * (stable && support >= 3 ? 1 : stable ? .5 : .2)
  out.balanced = (out.axisReserve + out.blockReserve3 + out.dcaReserve) / 3
  // Independent shadow budgets. Retain the entry factor through partial recovery.
  const held = (name, value) => {
    out[name] = Math.min(1.5, Math.max(value, r.cycles.get(name)?.factor ?? 0))
  }
  const reliable = [8, 12, 24].filter(n => stats(a,n,1.15,.0002,true)).length
  held('axisNet', stable && recovery ? 1 + .05 * reliable : 1)
  for (let count = 1; count <= 5; count++) {
    let steps = 0
    for (let j = 0; j < 5; j++) {
      const end = a.length - j * count
      if (end < count || !stats(a.slice(end-count,end),count,1.05)) break
      steps++
    }
    const increase = reliable >= 2 ? steps * .05 : 0
    held('blockNet'+count, 1 + increase)
    held('axisBlockNet'+count, 1 + (stable && recovery ? increase + .05 * reliable : 0))
  }
  for (let skip=0; skip<=5; skip++) {
    const name='relateActive'+skip
    const losses=r.cycles.get(name)?.losses ?? 0
    held(name, losses < skip ? 0 : 1 + (reliable >= 2 ? .05*Math.min(5,losses-skip) : 0))
  }
  return Object.freeze(out)
}

// Each scope receives one equal-weight shadow result per simultaneous close.
// Orders at the same timestamp are decided before that timestamp's settlements.
export class Relations {
  #states = new Map()
  decide(meta) {
    return keys(meta).map((key, i) => {
      if (!this.#states.has(key)) this.#states.set(key, relation())
      const r = this.#states.get(key)
      return Object.freeze({ key, scope: scopes[i], step: r.streak, factors: factors(r) })
    })
  }
  settle(closes) {
    const byKey = new Map()
    for (const { snapshots, net } of closes) {
      if (!Number.isFinite(net)) throw Error('Invalid settlement')
      for (const snapshot of snapshots) {
        if (!this.#states.has(snapshot.key)) throw Error('Unknown relation')
        if (!byKey.has(snapshot.key)) byKey.set(snapshot.key, [])
        byKey.get(snapshot.key).push({ snapshot, net })
      }
    }
    for (const [key, events] of byKey) {
      const r = this.#states.get(key)
      const net = total(events.map(x => x.net)) / events.length
      const trials = new Map(), steps = new Map()
      for (const { snapshot, net: x } of events) {
        if (!steps.has(snapshot.step)) steps.set(snapshot.step, [])
        steps.get(snapshot.step).push(x)
        for (const [k, size] of Object.entries(snapshot.factors)) {
          if (/Net|^relateActive/.test(k) || k === 'auto' || k.includes('Reserve') || k === 'balanced' || !size) continue
          if (!trials.has(k)) trials.set(k, [])
          trials.get(k).push(x * size)
        }
      }
      for (const name of Object.keys(events[0].snapshot.factors)) {
        if (!/Net|^relateActive/.test(name)) continue
        const cycle = r.cycles.get(name) ?? { balance:0, factor:0, losses:0 }
        let change=0, high=0
        for (const {snapshot,net:x} of events) {
          const size=snapshot.factors[name]
          high=Math.max(high,size)
          change+=x*size
        }
        // Skipped Active opportunities train the trigger but never repay a deficit.
        cycle.balance += change/events.length
        if (cycle.balance>0 || (!high && net>0 && cycle.balance===0)) r.cycles.delete(name)
        else if (change<0 || (!high && net<0) || r.cycles.has(name)) {
          cycle.losses+=Number(high ? change<0 : net<0)
          cycle.factor=Math.max(cycle.factor,high)
          r.cycles.set(name,cycle)
        }
      }
      for (const [step, a] of steps) push(r.steps[step], total(a) / a.length, 12)
      for (const [k, a] of trials) {
        if (!r.trials.has(k)) r.trials.set(k, [])
        push(r.trials.get(k), total(a) / a.length, 24)
      }
      push(r.history, net)
      r.streak = net < 0 ? Math.min(5, r.streak + 1) : 0
      r.equity += net
      r.peak = Math.max(r.peak, r.equity)
    }
  }
}

// An adapter may feed venue executions here. A partial is never a Last-N close.
// All fills are expressed as positive base quantity and quote-currency fees.
export class FillBook {
  #orders = new Map()
  #watermark = 0
  open(id, side) {
    if (!Number.isSafeInteger(id) || id < 1 || !['long', 'short'].includes(side)) throw Error('Invalid position')
    if (id <= this.#watermark) return false
    this.#watermark = id
    this.#orders.set(id, { side, ids: new Set(), qty: 0, basis: 0, invested: 0, pnl: 0, fees: 0 })
    return true
  }
  fill(id, { fillId, qty, price, fee, reduce = false }) {
    const p = this.#orders.get(id)
    if (!p || p.ids.has(fillId)) return null
    if (!fillId || ![qty, price, fee, qty * price].every(Number.isFinite) || qty <= 0 ||
        price <= 0 || typeof reduce !== 'boolean') throw Error('Invalid fill')
    const tolerance = Number.EPSILON * 8 * Math.max(p.qty, qty)
    if (reduce && qty > p.qty + tolerance) throw Error('Overfill')
    p.ids.add(fillId)
    p.fees += fee
    if (!reduce) {
      p.qty += qty
      p.basis += qty * price
      p.invested += qty * price
      return null
    }
    const average = p.basis / p.qty
    const size = Math.min(qty, p.qty)
    p.pnl += (p.side === 'long' ? 1 : -1) * size * (price - average)
    p.qty -= size
    p.basis = p.qty * average
    if (p.qty > tolerance) return null
    this.#orders.delete(id)
    return { id, fills: p.ids.size, notional: p.invested, net: (p.pnl - p.fees) / p.invested }
  }
  cancelUnfilled(id) {
    const p = this.#orders.get(id)
    if (!p || p.ids.size) return false
    return this.#orders.delete(id)
  }
  get active() { return this.#orders.size }
}

// Caller supplies the already validated 12/24 Exec decision. Create a separate
// instance per account and cost model. Shadow results, modeled executions and
// venue-confirmed fills have separate counters. Never infer a live fill.
export class ExecutionMirror {
  #sets = new Map()
  #relation = new Relations()
  #open = new Map()
  #lastId = -1
  #venue=new Map()
  #book = new FillBook()
  #flow = { validated: 0, rejected: 0, intents: 0, cancelled: 0, confirmed: 0 }
  #scores = { shadow: [0, 0, 0], executed: [0, 0, 0], live: [0, 0, 0] }
  #policy
  constructor({ check, scope = 'set', sizing = 'reserve', settled = 'reference', coreResults = {} }) {
    if (!methods.includes(settled) || !checks.includes(check) || !scopes.includes(scope) ||
      (sizing!=='axisRelate' && !Object.hasOwn(factors(relation()), sizing)))
      throw Error('Unknown policy')
    const minimum=coreResults?.minPF??1.05
    new ExecutedPF().read(minimum)
    this.#policy = { check, scope, sizing, settled, minimum, enforce:coreResults!==false }
  }
  admit({ id, meta, floor, volume, validated, context = null, relateFactor = 1 }) {
    if (validated !== true) return null
    if (!Number.isSafeInteger(id) || id < 1 || !(Number.isFinite(volume) && volume > 0))
      throw Error('Invalid entry')
    if (id <= this.#lastId) return null
    const key = keys(meta)[0]
    if (!this.#sets.has(key)) this.#sets.set(key, { floor, model:new ExecutedPF(), venue:new ExecutedPF(), gate: new EndCheck(floor), performance: new SettledPolicy(floor), relate: initialRelate })
    const state = this.#sets.get(key)
    if (floor !== state.floor) throw Error('Use a new set after a floor change')
    const snapshots = ['unit','relate'].includes(this.#policy.sizing) ? [] : this.#relation.decide(meta)
    const { check, scope, sizing, settled } = this.#policy
    const performance = state.performance
    const snapshot = performance.decide(context)
    const decision = state.gate.decide()
    const axis=snapshots[0]?.factors.axisNet
    const factor = sizing==='unit' ? 1 : sizing==='axisRelate' ? Math.min(2,axis*multiplier(state.relate.plan,state.relate.losses))
      : sizing === 'relate' ? multiplier(state.relate.plan, state.relate.losses)
      : snapshots.find(s => s.scope === scope).factors[sizing]
    if (!Number.isFinite(relateFactor) || relateFactor < 0 || relateFactor > 2) throw Error('Invalid Relate size')
    const size = volume * factor * snapshot[settled] * relateFactor
    if (!Number.isFinite(size)) throw Error('Invalid size')
    const accepted = decision[check] && size > 0
    this.#lastId = id
    this.#open.set(id, { state, entryFactor: factor, step: state.relate.losses, snapshots, gate: state.gate, decision, accepted, size, performance, snapshot })
    this.#flow.validated++
    if (!accepted || (this.#policy.enforce && !state.model.read(this.#policy.minimum).qualified)) { this.#flow.rejected++; return null }
    this.#flow.intents++
    this.#book.open(id, meta.side)
    this.#venue.set(id,state.venue)
    return Object.freeze({ id, symbol: meta.symbol, side: meta.side, volume: size, check, scope, sizing, settled })
  }
  #score(name, cash) {
    const s = this.#scores[name]
    s[0]++
    s[1] += Math.max(0, cash)
    s[2] += Math.max(0, -cash)
  }
  settleBatch(closes) {
    const seen = new Set()
    const batch = []
    for (const { id, net } of closes) {
      const row = this.#open.get(id)
      if (!row || seen.has(id)) continue
      if (!Number.isFinite(net) || !Number.isFinite(net * row.size)) throw Error('Invalid return')
      seen.add(id)
      batch.push({ ...row, id, net })
    }
    this.#relation.settle(batch)
    for (const { id, gate, net, decision, size, accepted, performance, snapshot, state, step, entryFactor } of batch) {
      if (['relate','axisRelate'].includes(this.#policy.sizing)) state.relate = settleRelate(state.relate,step,net,entryFactor)
      performance.settle(snapshot, net)
      gate.settle(net, decision)
      this.#score('shadow', net)
      if (accepted) {
        state.model.add(net*size)
        this.lastExecution=Object.freeze({id,size})
        this.#score('executed', net * size)
      }
      this.#open.delete(id)
    }
    return batch.length
  }
  venueFill(id, fill) {
    const result = this.#book.fill(id, fill)
    if (result) {
      this.#venue.get(id).add(result.net*result.notional)
      this.#venue.delete(id)
      this.#flow.confirmed++
      this.#score('live', result.net * result.notional)
    }
    return result
  }
  cancelUnfilled(id) {
    if (!this.#book.cancelUnfilled(id)) return false
    this.#venue.delete(id)
    this.#flow.cancelled++
    return true
  }
  core(meta) {
    const state=this.#sets.get(keys(meta)[0])
    const read=ledger=>(ledger??new ExecutedPF()).read(this.#policy.minimum)
    return {executed:read(state?.model),confirmed:read(state?.venue)}
  }
  flow() { return { ...this.#flow, outstanding: this.#book.active } }
  report() {
    return Object.fromEntries(Object.entries(this.#scores).map(([k, [closed, gain, loss]]) =>
      [k, { closed, gain, loss, pf: loss ? gain / loss : gain ? Infinity : null }]))
  }
}

// One pipeline per account, mode and fee scenario. Supply chronological raw
// entries and every shadow close, including rejected or externally unfilled ones.
export class ExecutionPipeline {
  #books = new Map()
  #positions = new Map()
  #mirror
  #id = 0
  #edge
  #steps
  #pause
  #relate
  #trail
  constructor(policy, edge = { minSamples: 12, minPf: 1.1 }) {
    const steps = policy.floorSteps ?? [0, 0, 0, 0]
    if (!Array.isArray(steps) || steps.length !== 4 || steps[0] !== 0 ||
        Array.from(steps).some((v,i) => !Number.isFinite(v) || (i && v < steps[i-1])))
      throw Error('Expected four nondecreasing floor increments starting at zero')
    this.#pause = policy.pause !== false
    this.#steps = [...steps]
    this.#relate = policy.sizing === 'relate' || policy.relate === true
    this.#trail = policy.trailing ?? 'off'
    if (!['off','auto',...trails.map(p=>p.name)].includes(this.#trail)) throw Error('Unknown trailing mode')
    this.#mirror = new ExecutionMirror(policy.sizing === 'relate' ? {...policy, sizing:'unit'} : policy)
    this.#edge = edge && { ...edge }
  }
  open(meta, floor, volume = 1, context = null) {
    const key = keys(meta)[0]
    if (!(Number.isFinite(volume) && volume > 0 && volume <= Number.MAX_VALUE / 2))
      throw Error('Invalid volume')
    if (!this.#books.has(key)) this.#books.set(key,
      { floor, book: new StageBook(this.#steps.map(step => floor + step), this.#edge, { relate: this.#relate, pause: this.#pause }), selector: new TrailSelector() })
    const state = this.#books.get(key)
    if (state.floor !== floor) throw Error('Use a new set after a floor change')
    const id = ++this.#id
    const counts = state.book.open(id)
    const admitted=counts[3]>0
    const relateFactor=state.book.relateFactor(id)
    const trailing = this.#trail === 'auto' ? state.selector.choose() : this.#trail
    this.#positions.set(id, { state, trailing, admitted })
    const intent = this.#mirror.admit({ id, meta, floor: floor + this.#steps[3], volume, context, relateFactor, validated: admitted })
    return { id, counts, core:this.#mirror.core(meta), relateFactor, trailing, intent: intent && Object.freeze({
      ...intent, relateFactor, trailing, sizing: this.#relate ? 'relate+' + intent.sizing : intent.sizing }) }
  }
  settleBatch(closes) {
    if (closes.some(x => !Number.isFinite(x.net))) throw Error('Invalid return')
    const resolved = closes.map(({id,net,trailingReturns}) => {
      const row = this.#positions.get(id)
      if (!row?.admitted || this.#trail === 'off') return {id,net,original:net}
      const names = this.#trail === 'auto' ? trails.map(p=>p.name) : [this.#trail]
      if (!names.every(name=>Number.isFinite(trailingReturns?.[name])))
        throw Error('Missing trailing shadow returns')
      const results = {...trailingReturns, off:net}
      return {id,net:results[row.trailing],original:net,results}
    })
    const qualified = this.#mirror.settleBatch(resolved)
    for (const { id, net, original, results } of resolved) {
      const row = this.#positions.get(id)
      if (!row) continue
      if (results && this.#trail === 'auto') row.state.selector.settle(results)
      row.state.book.close(id, original, net)
      this.#positions.delete(id)
    }
    return qualified
  }
  venueFill(id, fill) { return this.#mirror.venueFill(id, fill) }
  cancelUnfilled(id) { return this.#mirror.cancelUnfilled(id) }
  report(meta) {
    return { core:this.#mirror.core(meta), stages: this.#books.get(keys(meta)[0])?.book.report() ?? null,
      account: this.#mirror.report(), flow: this.#mirror.flow(), openShadow: this.#positions.size }
  }
}
