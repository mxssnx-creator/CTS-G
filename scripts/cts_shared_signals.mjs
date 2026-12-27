// Evaluate the identical signal definitions shared across the CTS repositories.
import { readFileSync } from 'node:fs'
import { signalProfiles, observeMinute, directionFor } from '../shared/cts-trend-breakout/signals.mjs'

const [start, rows, wanted] = JSON.parse(readFileSync(0,'utf8'))
const profiles = signalProfiles().filter(p => !wanted || wanted.includes(p.id))
const events = Object.fromEntries(profiles.map(p => [p.id, []]))
const state = {}
for (let t=0; t<rows.length-1; t++) {
  const [open,high,low,close,volume] = rows[t]
  observeMinute(state, {timestamp:(start+t)*60000,open,high,low,close,volume})
  if (t<120) continue
  let sum = 0
  for (let j=t-20;j<t;j++) sum+=rows[j][4]
  if (volume<=1.6*sum/20) continue
  for (const profile of profiles) {
    const side=directionFor(state,profile)
    if (side) events[profile.id].push([t+1,side])
  }
}
process.stdout.write(JSON.stringify(events))
