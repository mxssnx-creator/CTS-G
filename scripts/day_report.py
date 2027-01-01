#!/usr/bin/env python3
"""HTML for the min-PF last-N lanes: Tape, Base, Real, per-target settings, configs left on.

  python3 scripts/day_report.py --grid lanes.npz --out page.html
"""
import argparse
import json
from datetime import datetime, timezone

import numpy as np

import ten_second_grid as g

# Previous published defaults, so this page can show the diff. Orders are the kept
# book from that run (28,201, PF 1.80), before it was cut to 18 configs.
PREV = {
    "0.10%": {"on": 0, "baseN": 30, "basePf": 0.8, "basePause": 0, "baseNext": 1, "realN": 30, "realPf": 1.0, "realPause": 0, "realNext": 1, "orders": 0, "pf": 0, "good": 0, "busy": 0},
    "0.15%": {"on": 1, "baseN": 30, "basePf": 1.0, "basePause": 5, "baseNext": 2, "realN": 20, "realPf": 1.2, "realPause": 12, "realNext": 5, "orders": 985, "pf": 1.294, "good": 3, "busy": 5},
    "0.20%": {"on": 1, "baseN": 30, "basePf": 0.8, "basePause": 12, "baseNext": 5, "realN": 30, "realPf": 1.2, "realPause": 20, "realNext": 6, "orders": 1145, "pf": 1.302, "good": 5, "busy": 7},
    "0.25%": {"on": 1, "baseN": 30, "basePf": 0.8, "basePause": 0, "baseNext": 1, "realN": 20, "realPf": 1.2, "realPause": 5, "realNext": 3, "orders": 750, "pf": 1.295, "good": 5, "busy": 5},
    "0.30%": {"on": 1, "baseN": 30, "basePf": 0.8, "basePause": 12, "baseNext": 5, "realN": 30, "realPf": 1.2, "realPause": 20, "realNext": 6, "orders": 2092, "pf": 1.387, "good": 6, "busy": 6},
    "0.40%": {"on": 1, "baseN": 20, "basePf": 1.0, "basePause": 8, "baseNext": 3, "realN": 15, "realPf": 1.5, "realPause": 15, "realNext": 4, "orders": 306, "pf": 1.518, "good": 3, "busy": 3},
    "0.50%": {"on": 1, "baseN": 30, "basePf": 0.8, "basePause": 8, "baseNext": 3, "realN": 20, "realPf": 1.0, "realPause": 8, "realNext": 4, "orders": 1624, "pf": 1.604, "good": 11, "busy": 17},
    "0.60%": {"on": 1, "baseN": 15, "basePf": 1.0, "basePause": 4, "baseNext": 2, "realN": 12, "realPf": 1.5, "realPause": 8, "realNext": 3, "orders": 413, "pf": 1.942, "good": 3, "busy": 3},
    "0.80%": {"on": 1, "baseN": 50, "basePf": 0.8, "basePause": 10, "baseNext": 4, "realN": 40, "realPf": 1.0, "realPause": 12, "realNext": 8, "orders": 1899, "pf": 1.427, "good": 13, "busy": 20},
    "1.00%": {"on": 1, "baseN": 20, "basePf": 1.0, "basePause": 8, "baseNext": 3, "realN": 15, "realPf": 1.5, "realPause": 15, "realNext": 4, "orders": 1057, "pf": 1.877, "good": 5, "busy": 5},
    "1.20%": {"on": 1, "baseN": 30, "basePf": 0.8, "basePause": 8, "baseNext": 3, "realN": 20, "realPf": 1.0, "realPause": 8, "realNext": 4, "orders": 2607, "pf": 1.257, "good": 13, "busy": 22},
    "1.50%": {"on": 1, "baseN": 30, "basePf": 0.8, "basePause": 12, "baseNext": 5, "realN": 30, "realPf": 1.2, "realPause": 20, "realNext": 6, "orders": 1389, "pf": 2.200, "good": 7, "busy": 7},
    "1.80%": {"on": 1, "baseN": 30, "basePf": 0.8, "basePause": 0, "baseNext": 1, "realN": 20, "realPf": 1.2, "realPause": 5, "realNext": 3, "orders": 2150, "pf": 1.764, "good": 14, "busy": 21},
    "2.00%": {"on": 1, "baseN": 30, "basePf": 0.8, "basePause": 12, "baseNext": 5, "realN": 30, "realPf": 1.2, "realPause": 20, "realNext": 6, "orders": 4989, "pf": 1.859, "good": 12, "busy": 24},
    "2.50%": {"on": 1, "baseN": 30, "basePf": 0.8, "basePause": 0, "baseNext": 1, "realN": 30, "realPf": 1.0, "realPause": 0, "realNext": 1, "orders": 3055, "pf": 2.013, "good": 16, "busy": 23},
    "3.00%": {"on": 1, "baseN": 30, "basePf": 0.8, "basePause": 0, "baseNext": 1, "realN": 30, "realPf": 1.0, "realPause": 0, "realNext": 1, "orders": 2768, "pf": 2.335, "good": 16, "busy": 22},
    "trail": {"on": 1, "baseN": 30, "basePf": 1.0, "basePause": 5, "baseNext": 2, "realN": 20, "realPf": 1.2, "realPause": 12, "realNext": 5, "orders": 972, "pf": 1.702, "good": 7, "busy": 7},
}


def _pf(gain, loss):
    if loss > 0:
        return float(gain / loss)
    return 99.0 if gain > 0 else 0.0


def pack(grid):
    z = np.load(grid)
    cfg = z["cfg_stage"].astype(np.float64)
    ex = z["cfg_exit"].astype(np.float64)
    hour = z["cfg_hour"].astype(np.float64)
    minute = z["cfg_min"].astype(np.float64)
    real = cfg[:, 2]
    # The optimizer already dropped configs under the step minimum. Do not cut again
    # for a single red hour: that was what left the book too small.
    on = (real[:, 0] >= 40) & (real[:, 1] > 0) & ((real[:, 2] <= 0) | (real[:, 1] >= real[:, 2]))
    pf_on = (real[:, 0] >= 200) & (real[:, 1] >= real[:, 2]) & (real[:, 1] > 0)
    if on.any():
        rule = "opt"
    else:
        on = np.zeros(len(real), bool)
        rule = "none"

    def cut(a, nd=4):
        return np.round(np.asarray(a, np.float64), nd).tolist()

    def book(mask):
        return {
            "stage": cut(cfg[mask].sum(0)),
            "exit": cut(ex[mask].sum(0)),
            "hour": cut(hour[mask].sum(0)),
            "minute": cut(minute[mask].sum(0), 5),
        }

    presets = np.asarray(z["presets"], np.float64)
    choice = np.asarray(z["choice"], np.int32)
    step_on = np.asarray(z["step_on"], np.int32)
    sweep = np.asarray(z["sweep"], np.float64)
    sh = np.asarray(z["sweep_hour"], np.float64)
    picked = np.asarray(z["picked"], np.float64) if "picked" in z.files else None
    picked_hour = np.asarray(z["picked_hour"], np.float64) if "picked_hour" in z.files else None
    meta = np.asarray(z["meta"], np.float64) if "meta" in z.files else None
    avg = np.asarray(z["avg"], np.float64) if "avg" in z.files else None
    trials = np.asarray(z["trials"], np.float64) if "trials" in z.files else None
    trial_count = np.zeros(len(step_on), np.int32)
    by_step = {s: [] for s in range(len(step_on))}
    if trials is not None and len(trials):
        for row in trials:
            s = int(row[0])
            trial_count[s] += 1
            by_step[s].append(row)

    def trial_for(s):
        rows = by_step.get(s, [])
        if not rows:
            return []

        def success(r):
            return (r[6] / r[7]) if r[7] else 0.0

        def ident(r):
            return (int(r[1]), int(r[2]), round(float(r[3]), 2), int(r[13]) if len(r) > 13 else 0)

        def emit(r):
            return {
                "k": int(r[1]), "minN": int(r[2]), "floor": round(float(r[3]), 2),
                "orders": int(round(r[4])), "pf": round(float(r[5]), 3),
                "good": int(r[6]), "busy": int(r[7]), "ddt": int(r[8]),
                "conc": round(float(r[9]), 2), "cv": round(float(r[10]), 2),
                "net": round(float(r[11]), 2), "used": int(r[12]),
                "clean": int(r[13]) if len(r) > 13 else 0,
            }

        picked_rows = []
        seen = set()

        def add(r):
            key = ident(r)
            if key in seen:
                return
            seen.add(key)
            picked_rows.append(r)

        for r in rows:
            if int(r[12]):
                add(r)
        decent = [r for r in rows if success(r) >= 0.5]
        if decent:
            add(max(decent, key=lambda r: r[4]))
            wide = [r for r in decent if r[4] >= 1000]
            if wide:
                add(min(wide, key=lambda r: (r[9], -r[4])))
        for r in sorted(rows, key=lambda r: (success(r), r[4]), reverse=True):
            if len(picked_rows) >= 10:
                break
            add(r)
        picked_rows.sort(key=lambda r: (int(r[12]), success(r), r[4]), reverse=True)
        return [emit(r) for r in picked_rows[:12]]

    shown = ex.sum(0)
    steps = []
    for s, t in enumerate(list(g.TPS) + [None]):
        k = int(choice[s])
        pr = presets[k]
        if picked is None:
            n_, gain, loss, wins = sweep[k, s]
            hour_src = sh[k, s]
        else:
            n_, gain, loss, wins = picked[s]
            hour_src = picked_hour[s]
        busy = good = 0
        for h in range(24):
            hn, hg, hl, _hw = hour_src[h]
            if hn < 30:
                continue
            busy += 1
            if hg - hl > 0 and _pf(hg, hl) >= 1:
                good += 1
        if t is None:
            stops = [tr[0] for tr in g.TRAILS]
            idxs = list(range(len(g.EXITS), len(g.EXITS) + len(g.TRAILS)))
            name = "trail"
        else:
            stops = [ss for tt, ss in g.EXITS if tt == t]
            idxs = [i for i, (tt, _ss) in enumerate(g.EXITS) if tt == t]
            name = f"{t / 10:.2f}%"
        best_stop = None
        best_key = None
        for i, ss in zip(idxs, stops):
            en, eg, el, _ew = shown[i]
            if en < 30:
                continue
            key = (_pf(eg, el), float(en))
            if best_key is None or key > best_key:
                best_key = key
                best_stop = float(ss)
        steps.append({
            "name": name,
            "on": int(step_on[s]),
            "stopMin": float(min(stops)) if stops else None,
            "stopMax": float(max(stops)) if stops else None,
            "stop": best_stop,
            "baseN": int(pr[0]), "basePf": float(pr[1]), "basePause": int(pr[2]), "baseNext": int(pr[3]),
            "realN": int(pr[4]), "realPf": float(pr[5]), "realPause": int(pr[6]), "realNext": int(pr[7]),
            "orders": int(round(n_)), "g": float(gain), "l": float(loss),
            "net": float(gain - loss), "busy": int(busy), "good": int(good),
            "minN": int(meta[s, 0]) if meta is not None else 200,
            "floor": float(meta[s, 1]) if meta is not None else float(pr[5]),
            "ddt": float(meta[s, 2]) if meta is not None else None,
            "success": float(meta[s, 3]) if meta is not None else (good / busy if busy else 0),
            "conc": float(meta[s, 6]) if meta is not None else None,
            "cv": float(meta[s, 7]) if meta is not None else None,
            "clean": int(meta[s, 8]) if meta is not None and meta.shape[1] > 8 else 0,
            "avg": None if avg is None else {
                "baseN": round(float(avg[s, 0]), 1), "basePf": round(float(avg[s, 1]), 2),
                "basePause": round(float(avg[s, 2]), 1), "baseNext": round(float(avg[s, 3]), 1),
                "realN": round(float(avg[s, 4]), 1), "realPf": round(float(avg[s, 5]), 2),
                "realPause": round(float(avg[s, 6]), 1), "realNext": round(float(avg[s, 7]), 1),
                "minN": round(float(avg[s, 8]), 1), "floor": round(float(avg[s, 9]), 2),
            },
            "prev": PREV.get(name),
            "trials": trial_for(s) if trials is not None else [],
            "tested": int(trial_count[s]) if trial_count is not None else 0,
        })
    bounds = {
        "baseN": [int(presets[:, 0].min()), int(presets[:, 0].max())],
        "basePf": [float(presets[:, 1].min()), float(presets[:, 1].max())],
        "pause": [int(min(presets[:, 2].min(), presets[:, 6].min())), int(max(presets[:, 2].max(), presets[:, 6].max()))],
        "next": [int(min(presets[:, 3].min(), presets[:, 7].min())), int(max(presets[:, 3].max(), presets[:, 7].max()))],
        "realN": [int(presets[:, 4].min()), int(presets[:, 4].max())],
        "realPf": [float(presets[:, 5].min()), float(presets[:, 5].max())],
    }
    end = datetime.fromtimestamp(int(z["end"]) * 10, timezone.utc)
    start = datetime.fromtimestamp(int(z["end"]) * 10 - 86400, timezone.utc)
    exits = [[float(t), float(s), 0, 0, 0] for t, s in g.EXITS] + [[0, float(s), float(a), float(b), 1] for s, a, b in g.TRAILS]
    return {
        "end": end.strftime("%Y-%m-%d %H:%M"),
        "start": start.strftime("%Y-%m-%d %H:%M"),
        "startHour": start.hour,
        "coins": int(len(z["names"])),
        "configs": int(cfg.shape[0]),
        "onCount": int(on.sum()),
        "pfOn": int(pf_on.sum()),
        "onRule": rule,
        "sets": int(cfg.shape[0] * ex.shape[1]),
        "indications": int(len(g.KINDS)),
        "frames": [10, 30, 60, 300],
        "kinds": [[a, b, c] for a, b, c in g.KINDS],
        "exits": exits,
        "tps": list(g.TPS),
        "sls": list(g.SLS),
        "on": on.astype(int).tolist(),
        "cn": real[:, 0].round().astype(int).tolist(),
        "cg": cut(real[:, 1]),
        "cl": cut(real[:, 2]),
        "cw": real[:, 3].round().astype(int).tolist(),
        "books": {"on": book(on) if on.any() else book(np.ones(len(on), bool)), "all": book(np.ones(len(on), bool))},
        "cost": g.COST,
        "steps": steps,
        "bounds": bounds,
        "presets": [[int(r[0]), float(r[1]), int(r[2]), int(r[3]), int(r[4]), float(r[5]), int(r[6]), int(r[7])] for r in presets],
    }


PAGE = r"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>__TITLE__</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{color-scheme:dark;--bg:#0e1116;--card:#161b22;--ink:#e7ecf3;--mut:#93a0b5;--line:#2a3342;--pos:#3dd68c;--neg:#ff6b6b;--acc:#7aa2ff;--mid:#243044}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14.5px/1.45 ui-sans-serif,system-ui,sans-serif}
main{max-width:1180px;margin:0 auto;padding:22px 14px 80px}h1{font-size:26px;margin:0 0 6px;letter-spacing:-.02em}h2{font-size:17px;margin:0 0 4px}
p{margin:4px 0 10px}.mut{color:var(--mut)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(148px,1fr));gap:10px;margin:14px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 12px}.tile b{display:block;font-size:22px;font-variant-numeric:tabular-nums}.tile span{color:var(--mut);font-size:12px}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;margin-top:12px}
.bar{position:sticky;top:0;z-index:4;background:color-mix(in oklab,var(--bg) 92%,transparent);backdrop-filter:blur(8px);display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:8px 0}
button{background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:999px;padding:7px 12px;font:inherit;cursor:pointer}
button.on{background:var(--acc);color:#0b1220;border-color:transparent;font-weight:650}
table{border-collapse:collapse;width:100%;font-size:12.5px;font-variant-numeric:tabular-nums}th,td{padding:5px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}th:first-child,td:first-child{text-align:left}
th{color:var(--mut);font-weight:550;position:sticky;top:46px;background:var(--card)}.good{color:var(--pos)}.bad{color:var(--neg)}
.scroll{overflow:auto;max-width:100%}svg{width:100%;height:auto;display:block}svg text{fill:var(--mut);font-size:11px}
.note{border-left:3px solid var(--acc);padding:2px 0 2px 10px;color:var(--mut);font-size:13px}
.heat td{text-align:center;border-radius:4px;min-width:46px}.off{color:var(--mut);opacity:.72}
#tip{position:fixed;z-index:9;pointer-events:none;background:#0b0e13;color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:6px 8px;font-size:12px;opacity:0;white-space:pre-line;max-width:280px}
</style></head><body><main>
<h1 id="h"></h1>
<p class="mut" id="sub"></p>
<div class="tiles" id="tiles"></div>
<p class="note" id="note"></p>
<div class="bar">
<button type="button" id="bOn" class="on">Configs left on</button>
<button type="button" id="bAll">Every config</button>
</div>
<section><h2>Stages</h2><p class="mut">Share of orders that get through each gate, their win ratio and profit factor. Eval success is the share of the tape that Real books. One order is one position. A step under its own Real minimum is not booked.</p><div class="scroll"><table id="stages"></table></div></section>
<section><h2>Settings for each target</h2><p class="mut" id="setNote"></p><div class="scroll"><table id="settings"></table></div></section>
<section><h2>Best-three average, the new center</h2><p class="mut" id="avgNote"></p><div class="scroll"><table id="avgs"></table></div></section>
<section><h2>Diff from the last defaults</h2><p class="mut" id="diffNote"></p><div class="scroll"><table id="diffs"></table></div></section>
<section><h2>Tests behind each target</h2><p class="mut" id="trialNote"></p><div id="trials"></div></section>
<section><h2>Equity of the booked results</h2><p class="mut" id="eqs"></p><div id="eq"></div></section>
<section><h2>Every hour</h2><p class="mut" id="hourNote">Real results by the hour they closed, UTC. Win ratio, profit factor, the equity after that hour, and how far it sits under its peak.</p><div class="scroll"><table id="hours"></table></div></section>
<section><h2>Target and stop after Real</h2><p class="mut">Profit factor of the booked result. A blank cell has fewer than 30 orders, or the stop is outside the cap. A dim target is off because it missed its Real minimum.</p><div class="scroll" id="heat"></div></section>
<section><h2>Trailing stops after Real</h2><div class="scroll"><table id="trails"></table></div></section>
<section><h2>Indication configs</h2><p class="mut" id="kindNote"></p><div class="scroll" id="kinds"></div></section>
</main><div id="tip"></div>
<script>
const D=__DATA__;
const $=id=>document.getElementById(id);
const f2=x=>x==null||!isFinite(x)?"–":Number(x).toFixed(2);
const nf=x=>Math.round(x).toLocaleString("en-US");
const pfOf=(g,l)=>l>0?g/l:(g>0?Infinity:null);
const tip=$("tip");
addEventListener("pointermove",e=>{const t=e.target.closest?.("[data-t]");if(!t){tip.style.opacity=0;return}tip.textContent=t.dataset.t;tip.style.opacity=1;tip.style.left=Math.min(innerWidth-Math.max(tip.offsetWidth,160)-8,e.clientX+12)+"px";tip.style.top=Math.max(8,e.clientY-40)+"px"});
let book="on";
if(!D.onCount) book="all";
function stats(row){const n=row[0],g=row[1],l=row[2],w=row[3];return {n,g,l,w,pf:pfOf(g,l),net:g-l}}
function hourStats(row){const n=row[0],w=row[1],g=row[2],l=row[3];return {n,g,l,w,pf:pfOf(g,l),net:g-l}}
function equityOf(min){let y=0,peak=0,maxdd=0,cur=0,maxdt=0;const ys=[];for(const x of min){y+=x;if(y>=peak-1e-9){peak=y;cur=0}else{cur++;if(cur>maxdt)maxdt=cur}const dd=peak-y;if(dd>maxdd)maxdd=dd;ys.push(y)}return {ys,maxdd,maxdt,end:y,peak}}
const col=p=>{if(p==null||!isFinite(p))return "transparent";const x=Math.max(-1,Math.min(1,Math.log2(Math.max(p,.05))));return `color-mix(in oklab,${x>=0?"var(--pos)":"var(--neg)"} ${Math.round(Math.abs(x)*55)}%,var(--mid))`};
const X=D.exits;
const flab=s=>s<60?s+"s":(s/60)+"m";
function cfgAt(f,k,dir,mode){return ((f*D.kinds.length+k)*2+dir)*2+mode}
const ruleText=D.onRule==="opt"
  ?"configs whose own Real book cleared that target's minimum profit factor, on at least 40 orders. Hours are judged on the book as a whole, not by deleting every config that had one red hour"
  :"no config cleared its Real minimum, so nothing was booked";
function draw(){
  const B=D.books[book];
  const tape=stats(B.stage[0]), base=stats(B.stage[1]), real=stats(B.stage[2]);
  const eq=equityOf(B.minute);
  const wr=o=>o.n?100*o.w/o.n:null;
  const pct=(a,b)=>b?100*a/b:null;
  const live=book==="on";
  $("bOn").className=live?"on":""; $("bAll").className=live?"":"on";
  $("h").textContent="10-second trade simulation · "+D.coins+" symbols · 24 hours";
  $("sub").textContent="Gate.io USDT futures, "+D.start+" → "+D.end+" UTC. "+D.indications+" indications on 10s, 30s, 1m and 5m, each with and against the signal, long and short. "+nf(D.sets)+" sets. Cost "+(D.cost*100).toFixed(2)+"% once. No Axis, Block, Relate or DCA.";
  const tiles=[
    ["Symbols",D.coins,"USDT perps by 24h turnover"],
    ["Configs on",D.onCount+" / "+D.configs,ruleText],
    ["Sets in this view",nf((live?D.onCount:D.configs)*X.length), live?"only the configs left on":"every indication config"],
    ["Tape orders",nf(tape.n),"PF "+f2(tape.pf)+" · win "+f2(wr(tape))+"%"],
    ["Base passed",f2(pct(base.n,tape.n))+"%",nf(base.n)+" orders · PF "+f2(base.pf)],
    ["Real booked",f2(pct(real.n,tape.n))+"%","eval success · "+nf(real.n)+" orders"],
    ["Real PF",f2(real.pf),"win "+f2(wr(real))+"% · net "+real.net.toFixed(1)],
    ["Max drawdown",eq.maxdd.toFixed(1),"sum of set results, from the peak"],
    ["Max DDT",(eq.maxdt/60).toFixed(2)+" h","longest time under the peak"]
  ];
  $("tiles").innerHTML=tiles.map(t=>`<div class="tile"><b>${t[1]}</b><span>${t[0]}</span><span style="display:block">${t[2]}</span></div>`).join("");
  const b=D.bounds;
  $("note").textContent="Each exit and side has its own Base lane and its own Real lane. A lane starts shut. It waits until it holds N closes, then opens only when that window's profit factor is at least its minimum — a gain with no loss passes, and an exact tie with the minimum passes. After a pass it stays open for Next closes without judging again. After a fail it records the next Pause closes but does not judge them. Real learns only from orders that already passed Base. For each target the search tries several windows, minimum profit factors from that window's own minimum up through 1.50, sample sizes of 30, 60, 100, 160 and 200 orders, and both every config that clears the floor and the stricter set that also has no red busy hour. Drawdown length is penalized past 8, 12 and 18 hours, and a book still under water after 24 hours is not booked. A target stays on only when at least half its busy hours finished green and the book is not a short streak. The row in Settings is the single test that was booked. The best-three average is the mean of the three strongest tests that were allowed, and it is the new center for the next pass. The orders shown are from the booked test, not from that average, unless the two match. Search ranges: base N "+b.baseN[0]+"–"+b.baseN[1]+", base PF "+b.basePf[0]+"–"+b.basePf[1]+", Real N "+b.realN[0]+"–"+b.realN[1]+", Real PF "+b.realPf[0]+"–"+b.realPf[1]+", Pause "+b.pause[0]+"–"+b.pause[1]+", Next "+b.next[0]+"–"+b.next[1]+". "+ruleText+". Chosen on this same day, not on a later day. The sums add every set, so one coin is in many sets at once. A stop fills at the named distance and then pays the cost once. A target is reached only after price has also moved the cost. No Axis, Block, Relate or DCA.";
  const row=(name,o,rule)=>`<tr><td>${name}</td><td>${nf(o.n)}</td><td>${f2(pct(o.n,tape.n))}%</td><td>${f2(wr(o))}%</td><td class="${o.pf>=1?'good':'bad'}">${f2(o.pf)}</td><td class="${o.net>=0?'good':'bad'}">${o.net.toFixed(1)}</td><td>${rule}</td></tr>`;
  $("stages").innerHTML=`<tr><th>Stage</th><th>Orders / positions</th><th>of tape</th><th>Win ratio</th><th>PF</th><th>Net</th><th>Rule</th></tr>`
    +row("Tape",tape,"every fill, no gate")
    +row("Base",base,"last N of this exit and side, PF at least that step's base minimum")
    +row("Real",real,"same exit and side after Base, only configs that cleared that target's minimum");
  const rng=(a,b)=>a==null?"–":Number(a).toFixed(2)+"–"+Number(b).toFixed(2);
  const pctH=s=>s.busy?Math.round(100*s.good/s.busy)+"%":"–";
  $("setNote").textContent="Stop min and max are the stops allowed for that target. Stop default is the stop with the best Real profit factor and at least 30 booked orders. Min samples is how many of its own orders a config needed before it could be kept. Floor is the minimum profit factor those configs had to clear. Max DDT is the longest run of hours under the peak, on the hourly equity of that target. Hours are busy when they have at least 30 orders.";
  $("settings").innerHTML=`<tr><th>Target</th><th></th><th>Stop min–max</th><th>Stop default</th><th>Base N</th><th>Base PF</th><th>Pause</th><th>Next</th><th>Real N</th><th>Real PF</th><th>Pause</th><th>Next</th><th>Min samples</th><th>Floor</th><th>Configs</th><th>Orders</th><th>PF</th><th>Hours</th><th>Max DDT</th><th>Top hour</th></tr>`
    +D.steps.map(s=>{const p=pfOf(s.g,s.l);return `<tr class="${s.on?"":"off"}"><td>${s.name}</td><td class="${s.on?'good':'bad'}">${s.on?"ON":"off"}</td><td>${rng(s.stopMin,s.stopMax)}</td><td>${s.stop==null?"–":Number(s.stop).toFixed(2)}</td><td>${s.baseN}</td><td>${s.basePf.toFixed(2)}</td><td>${s.basePause}</td><td>${s.baseNext}</td><td>${s.realN}</td><td>${s.realPf.toFixed(2)}</td><td>${s.realPause}</td><td>${s.realNext}</td><td>${s.minN||"–"}</td><td>${s.floor?s.floor.toFixed(2):"–"}</td><td>${s.clean?"hour-clean":"all clear"}</td><td>${nf(s.orders)}</td><td class="${s.orders?(p>=(s.floor||1)?'good':'bad'):''}">${s.orders?f2(p):"–"}</td><td>${s.good}/${s.busy} · ${pctH(s)}</td><td>${s.ddt==null?"–":s.ddt+" h"}</td><td>${s.conc==null?"–":Math.round(s.conc*100)+"%"}</td></tr>`}).join("");
  $("avgNote").textContent="Mean of the three strongest tests for that target: window length, minimum profit factor, Pause, Next, sample size and floor. This is the new center. The booked orders use the single winning test in Settings, which can sit next to this average rather than on it.";
  $("avgs").innerHTML=`<tr><th>Target</th><th>Base N</th><th>Base PF</th><th>Pause</th><th>Next</th><th>Real N</th><th>Real PF</th><th>Pause</th><th>Next</th><th>Min samples</th><th>Floor</th></tr>`
    +D.steps.map(s=>{const a=s.avg;if(!a)return "";return `<tr class="${s.on?"":"off"}"><td>${s.name}</td><td>${a.baseN}</td><td>${a.basePf.toFixed(2)}</td><td>${a.basePause}</td><td>${a.baseNext}</td><td>${a.realN}</td><td>${a.realPf.toFixed(2)}</td><td>${a.realPause}</td><td>${a.realNext}</td><td>${a.minN}</td><td>${a.floor.toFixed(2)}</td></tr>`}).join("");
  const dlt=(a,b,dig)=>a==null||b==null?"–":((a-b)>=0?"+":"")+ (dig!=null?(a-b).toFixed(dig):(a-b));
  $("diffNote").textContent="Against the last published defaults. That run kept 28,201 Real orders at PF 1.80, then cut configs with one red hour down to 6,893 orders at PF 1.50, and 11 of 24 busy hours still finished down. A plus on orders is a larger book. Hour % is the share of busy hours that finished up.";
  $("diffs").innerHTML=`<tr><th>Target</th><th>Was</th><th>Now</th><th>Δ orders</th><th>PF was</th><th>PF now</th><th>Δ PF</th><th>Hours was</th><th>Hours now</th><th>Δ real PF</th><th>Δ Real N</th><th>Δ pause</th><th>Δ next</th></tr>`
    +D.steps.map(s=>{const p=s.prev;if(!p)return "";const now=pfOf(s.g,s.l);const wasH=p.busy?Math.round(100*p.good/p.busy)+"%":"–";return `<tr class="${s.on?"":"off"}"><td>${s.name}</td><td>${p.on?"ON":"off"}</td><td class="${s.on?'good':'bad'}">${s.on?"ON":"off"}</td><td class="${s.orders-p.orders>=0?'good':'bad'}">${dlt(s.orders,p.orders,0)}</td><td>${p.orders?f2(p.pf):"–"}</td><td>${s.orders?f2(now):"–"}</td><td>${s.orders&&p.orders?dlt(now,p.pf,2):"–"}</td><td>${p.good}/${p.busy} · ${wasH}</td><td>${s.good}/${s.busy} · ${pctH(s)}</td><td>${dlt(s.realPf,p.realPf,2)}</td><td>${dlt(s.realN,p.realN,0)}</td><td>${dlt(s.realPause,p.realPause,0)}</td><td>${dlt(s.realNext,p.realNext,0)}</td></tr>`}).join("");
  const tested=D.steps.reduce((a,s)=>a+(s.tested||0),0);
  $("trialNote").textContent=tested+" tests. Each row is one lane, one minimum profit factor and one sample size. Configs are either every config above the floor, or the hour-clean subset whose own busy hours all finished up. The marked row is the one that was booked. Real N / PF and Pause / Next are that lane. Max DDT is hours under the peak. Top hour is that hour's share of the profit. CV is how uneven the order counts are across hours (lower is more even). A book under 50% green hours is shown if it cleared its profit-factor floor, but it is not booked.";
  $("trials").innerHTML=D.steps.map(s=>{const rows=(s.trials||[]).map(t=>{const pr=D.presets[t.k]||[];return `<tr class="${t.used?"on":""}"><td>${t.used?"used":""}</td><td>${t.clean?"hour-clean":"all clear"}</td><td>${pr.length?pr[4]+" / "+Number(pr[5]).toFixed(2):""}</td><td>${pr.length?pr[6]+" / "+pr[7]:""}</td><td>${t.minN}</td><td>${t.floor.toFixed(2)}</td><td>${nf(t.orders)}</td><td class="${t.pf>=t.floor?'good':'bad'}">${t.pf.toFixed(2)}</td><td>${t.good}/${t.busy}</td><td>${t.busy?Math.round(100*t.good/t.busy)+"%":"–"}</td><td>${t.ddt} h</td><td>${Math.round(t.conc*100)}%</td><td>${t.cv.toFixed(2)}</td><td class="${t.net>=0?'good':'bad'}">${t.net.toFixed(1)}</td></tr>`}).join("");return `<h3 style="margin:14px 0 4px;font-size:14px">${s.name} · ${s.tested||0} tested${s.on?"":" · off"}</h3><div class="scroll"><table><tr><th></th><th>Configs</th><th>Real N / PF</th><th>Pause / Next</th><th>Min samples</th><th>Floor</th><th>Orders</th><th>PF</th><th>Hours</th><th>Hour %</th><th>Max DDT</th><th>Top hour</th><th>CV</th><th>Net</th></tr>${rows||"<tr><td colspan='14'>no test cleared the minimum</td></tr>"}</table></div>`}).join("");
  const ys=eq.ys,w=1040,h=280,l=52,lo=Math.min(0,...ys),hi=Math.max(1,...ys),y=v=>h-28-(v-lo)/(hi-lo||1)*(h-48),x=i=>l+(w-l-12)*i/Math.max(1,ys.length-1);
  let path="";const step=Math.max(1,Math.floor(ys.length/700));
  ys.forEach((v,i)=>{if(i%step&&i<ys.length-1)return;path+=`${x(i).toFixed(1)},${y(v).toFixed(1)} `;});
  $("eq").innerHTML=`<svg viewBox="0 0 ${w} ${h}" role="img"><line x1="${l}" x2="${w-8}" y1="${y(0)}" y2="${y(0)}" stroke="var(--line)"/><polyline fill="none" stroke="var(--acc)" stroke-width="2" points="${path}"/>${[0,6,12,18,24].map(hh=>`<text x="${x(hh*60)}" y="${h-8}">${String((D.startHour+hh)%24).padStart(2,"0")}</text>`).join("")}<text x="6" y="${y(hi)+4}">${hi.toFixed(0)}</text><text x="6" y="${y(lo)+4}">${lo.toFixed(0)}</text></svg>`;
  $("eqs").textContent=`Ends at ${eq.end.toFixed(1)}. Peak ${eq.peak.toFixed(1)}. Peak-to-trough ${eq.maxdd.toFixed(1)}. Longest drawdown ${(eq.maxdt/60).toFixed(2)} h (${eq.maxdt} minutes under the peak). The line adds every set Real booked in this view.`;
  let yb=0,pk=0,green=0,busyH=0;const hours=B.hour.map((row,hh)=>{const o=hourStats(row);yb+=o.net;pk=Math.max(pk,yb);if(o.n>=30){busyH++;if(o.net>0&&o.pf>=1)green++}return {...o,hh,yb,dd:pk-yb}});
  const dayN=real.n||1;
  $("hourNote").textContent=`Real results by the hour they closed, UTC. ${green} of ${busyH} busy hours (30 or more orders) finished up at PF at least 1. Hours are not edited to force that; a red hour is a red hour.`;
  $("hours").innerHTML=`<tr><th>Hour UTC</th><th>Orders</th><th>Wins</th><th>Win ratio</th><th>PF</th><th>Net</th><th>Equity</th><th>Drawdown</th><th>of day's orders</th></tr>`
    +hours.map(o=>{const hr=(D.startHour+o.hh)%24;return `<tr><td>${String(hr).padStart(2,"0")}:00</td><td>${nf(o.n)}</td><td>${nf(o.w)}</td><td>${o.n?f2(100*o.w/o.n)+"%":"–"}</td><td class="${o.n?(o.pf>=1?'good':'bad'):''}">${o.n?f2(o.pf):"–"}</td><td class="${o.net>=0?'good':'bad'}">${o.net.toFixed(2)}</td><td>${o.yb.toFixed(1)}</td><td class="${o.dd>0.05?'bad':''}">${o.dd.toFixed(1)}</td><td>${f2(100*o.n/dayN)}%</td></tr>`}).join("")
    +`<tr><td>24 hours</td><td>${nf(real.n)}</td><td>${nf(real.w)}</td><td>${f2(wr(real))}%</td><td class="${real.pf>=1?'good':'bad'}">${f2(real.pf)}</td><td class="${real.net>=0?'good':'bad'}">${real.net.toFixed(1)}</td><td></td><td></td><td>100%</td></tr>`;
  const byTp=t=>X.map((e,i)=>[e,i]).filter(([e])=>!e[4]&&e[0]===t);
  const cell=(i)=>{if(i<0)return "<td></td>";const o=stats(B.exit[i]);if(o.n<30)return `<td data-t="${nf(o.n)} orders"></td>`;return `<td style="background:${col(o.pf)}" data-t="PF ${f2(o.pf)}\n${nf(o.n)} orders\nwin ${f2(100*o.w/o.n)}%\nnet ${o.net.toFixed(1)}">${f2(o.pf)}</td>`};
  $("heat").innerHTML=`<table class="heat"><tr><th>TP % \\ SL %</th>${D.sls.map(s=>`<th>${s.toFixed(2)}</th>`).join("")}<th>all</th><th>orders</th><th>win %</th></tr>`
    +D.tps.map((t,si)=>{const J=byTp(t);const all=J.reduce((a,[,i])=>{const o=stats(B.exit[i]);a.n+=o.n;a.g+=o.g;a.l+=o.l;a.w+=o.w;return a},{n:0,g:0,l:0,w:0});all.pf=pfOf(all.g,all.l);const off=!D.steps[si].on;return `<tr class="${off?"off":""}"><th>${(t/10).toFixed(2)}${off?" off":""}</th>${D.sls.map(s=>{const hit=X.findIndex(e=>!e[4]&&e[0]===t&&e[1]===s);return cell(hit)}).join("")}<td style="background:${col(all.pf)}">${all.n?f2(all.pf):""}</td><td>${nf(all.n)}</td><td>${all.n?f2(100*all.w/all.n)+"%":"–"}</td></tr>`}).join("")+`</table>`;
  const trails=X.map((e,i)=>[e,i]).filter(([e])=>e[4]);
  $("trails").innerHTML=`<tr><th>Stop %</th><th>Arms at %</th><th>Follows %</th><th>Orders</th><th>Win ratio</th><th>PF</th><th>Net</th></tr>`
    +trails.map(([e,i])=>{const o=stats(B.exit[i]);return `<tr><td>${e[1].toFixed(2)}</td><td>${e[2].toFixed(2)}</td><td>${e[3].toFixed(2)}</td><td>${nf(o.n)}</td><td>${o.n?f2(100*o.w/o.n)+"%":"–"}</td><td class="${o.n?(o.pf>=1?'good':'bad'):''}">${o.n?f2(o.pf):"–"}</td><td class="${o.net>=0?'good':'bad'}">${o.net.toFixed(1)}</td></tr>`}).join("");
  const heads=[];for(const mode of [0,1])for(const sideName of ["long","short"])for(let f=0;f<4;f++)heads.push([f,mode,sideName]);
  const nm=D.kinds.map(k=>k[0]+" "+k[1]+(k[2]?"/"+k[2]:""));
  const whyOf=(keep,n,p)=>keep?"ON":n<40?"off, too few Real orders":p!=null&&p<1?"off, under the minimum PF":"off, not in the kept book";
  const kindCell=(k,f,mode,side)=>{
    const dir=mode===0?(side==="long"?0:1):(side==="long"?1:0);
    const i=cfgAt(f,k,dir,mode);const n=D.cn[i],g=D.cg[i],l=D.cl[i],w=D.cw[i],p=pfOf(g,l),keep=D.on[i];
    const label=nm[k]+" · "+flab(D.frames[f])+" · "+(mode?"against ":"with ")+side;
    if(!n)return `<td class="off" data-t="${label}\nno Real orders\noff">·</td>`;
    return `<td class="${keep?"":"off"}" style="${keep?"background:"+col(p):""}" data-t="${label}\n${whyOf(keep,n,p)}\nPF ${f2(p)}\n${nf(n)} orders\nwin ${f2(100*w/n)}%">${f2(p)}</td>`;
  };
  $("kindNote").textContent=D.onCount+" of "+D.configs+" configs stay on. "+ruleText+". A dim cell was switched off. The lanes still saw its closes. "+D.pfOn+" of the configs on also have at least 200 Real orders.";
  $("kinds").innerHTML=`<table class="heat"><tr><th>Indication</th><th>on</th>${["with long","with short","against long","against short"].map(t=>`<th colspan="4">${t}</th>`).join("")}</tr><tr><th></th><th></th>${heads.map(h=>`<th>${flab(D.frames[h[0]])}</th>`).join("")}</tr>`
    +nm.map((name,k)=>{let kept=0;for(let f=0;f<4;f++)for(const mode of [0,1])for(const dir of [0,1])if(D.on[cfgAt(f,k,dir,mode)])kept++;return `<tr><th>${name}</th><td>${kept}</td>${heads.map(h=>kindCell(k,h[0],h[1],h[2])).join("")}</tr>`}).join("")+`</table>`;
}
$("bOn").onclick=()=>{book=D.onCount?"on":"all";draw()};
$("bAll").onclick=()=>{book="all";draw()};
draw();
</script></body></html>"""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--grid", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    data = pack(a.grid)
    title = f"10-second simulation, 24 hours, {data['coins']} symbols"
    html = PAGE.replace("__TITLE__", title).replace("__DATA__", json.dumps(data, separators=(",", ":")))
    with open(a.out, "w") as fh:
        fh.write(html)
    print(a.out, data["coins"], "symbols", data["onCount"], "of", data["configs"], "on", data["onRule"], "pf-on", data["pfOn"])


if __name__ == "__main__":
    main()
