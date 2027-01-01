#!/usr/bin/env python3
"""One HTML page from scripts/ten_second_grid.py (the newest day first, then other days) and a JSON of the 24-month book: scripts/ten_second_report.py --book book.json --out page.html grid-0.npz grid-1.npz ..."""
import argparse, json, os, sys
from datetime import datetime, timezone
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ten_second_grid as g


def digest(path, full):
    z = np.load(path); K, st, hr, dy = z["key"], z["st"].astype(float), z["hr"].astype(float), z["dy"].astype(float)
    r = lambda x: json.loads(json.dumps(np.round(x, 4).tolist()))
    pf = lambda s: np.round((s[..., 1] + s[..., 4]) / np.maximum(s[..., 2] + s[..., 5], 1e-9), 3)
    out = {"end": datetime.fromtimestamp(int(z["end"]) * 10, timezone.utc).strftime("%Y-%m-%d %H:%M"), "coins": len(z["names"]), "sets": len(K) * len(g.EXITS + g.TRAILS)}
    e = st.sum(0); out["exit"] = {"n": e[..., 0].astype(int).tolist(), "pf": pf(e).tolist(), "gain": r(e[..., 1] + e[..., 4]), "loss": r(e[..., 2] + e[..., 5])}
    d = dy.sum(0); out["stage"] = {"n": d[..., 0].astype(int).tolist(), "gain": r(d[..., 1]), "loss": r(d[..., 2])}
    if full:
        out["hours"] = r(hr.sum(0)); a = st.sum((0, 1)); out["adds"] = a[..., 3].astype(int).tolist(); out["addPf"] = np.round(a[..., 4] / np.maximum(a[..., 5], 1e-9), 3).tolist()
        out["raised"] = a[..., 6].astype(int).tolist(); out["raisePf"] = np.round(a[..., 7] / np.maximum(a[..., 8], 1e-9), 3).tolist(); rows = []
        for f in range(len(g.FRAMES)):
            for k, (kind, a_, b_) in enumerate(g.KINDS):
                for m in (1, -1):
                    for side in (1, -1):
                        i = (K[:, 0] == f) & (K[:, 1] == k) & (K[:, 3] == m) & (K[:, 2] == side); s = st[i].sum((0, 1)); rows.append([f, k, m, side, s[..., 0].astype(int).tolist(), pf(s).tolist()])
        out["kinds"] = rows
    return out


PAGE = r"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>10-second simulation, 24 hours, 100 symbols</title>
<meta name="claude:search" content="Trading simulation report on 10-second candles: a 24-month book before and after, and one day of every indication on 100 symbols. Charts and tables of the profit factor per TP step, stop, stage, trailing exit, Axis, Block and Relate, with filters.">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{color-scheme:light;--bg:#f7f7f6;--card:#fff;--ink:#191919;--ink2:#666;--line:#e4e4e2;--s1:#257de0;--s2:#f47230;--s3:#00b894;--pos:#257de0;--neg:#dc3c3d;--mid:#efefef;--good:#0aac23}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){color-scheme:dark;--bg:#111;--card:#191919;--ink:#efefef;--ink2:#9c9c9c;--line:#333;--s1:#338ced;--s2:#e76624;--s3:#00a888;--pos:#338ced;--neg:#eb6263;--mid:#383838}}
:root[data-theme="dark"]{color-scheme:dark;--bg:#111;--card:#191919;--ink:#efefef;--ink2:#9c9c9c;--line:#333;--s1:#338ced;--s2:#e76624;--s3:#00a888;--pos:#338ced;--neg:#eb6263;--mid:#383838}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif}main{max-width:1120px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:26px;line-height:1.25;margin:0 0 6px;text-wrap:balance}h2{font-size:18px;margin:0 0 2px}p{margin:4px 0 10px;max-width:75ch}.sub{color:var(--ink2);font-size:13.5px}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-top:16px}.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-top:16px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}.tile b{display:block;font-size:24px;font-weight:600}.tile span{color:var(--ink2);font-size:13px}
.bar{position:sticky;top:env(safe-area-inset-top,0);z-index:3;background:var(--bg);padding:10px 0;display:flex;flex-wrap:wrap;gap:10px}label{font-size:13px;color:var(--ink2)}select{display:block;font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:7px;padding:5px 8px;max-width:100%}
.scroll{overflow-x:auto}svg{display:block;width:100%;height:auto}svg text{fill:var(--ink2);font-size:12px}svg .v{fill:var(--ink)}svg .halo,svg text.v{paint-order:stroke;stroke:var(--card);stroke-width:4px;stroke-linejoin:round}.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,440px),1fr));gap:16px}.grid2 section{min-width:0}
table{border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}th,td{padding:4px 9px;text-align:right;border-bottom:1px solid var(--line);white-space:nowrap}th:first-child,td:first-child{text-align:left}th{color:var(--ink2);font-weight:500}
.heat td{border:2px solid var(--card);text-align:center;min-width:46px;border-radius:5px}.key{display:flex;flex-wrap:wrap;gap:14px;font-size:13px;margin:6px 0}.key i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:5px;vertical-align:-1px}
#tip{position:fixed;pointer-events:none;background:var(--ink);color:var(--bg);font-size:12.5px;padding:6px 9px;border-radius:6px;opacity:0;z-index:9;max-width:260px;white-space:pre-line}details{margin-top:10px}summary{cursor:pointer;color:var(--ink2);font-size:13px}code{font-size:12.5px;overflow-wrap:anywhere}
</style></head><body>
<main><h1 id="h"></h1><p class="sub" id="s"></p><div class="tiles" id="tiles"></div>
<section><h2>The 24-month book: what trades by default</h2><p class="sub">Buying the turn of a sudden market-wide fall, 188 coins, January 2025 to December 2026, run through the engine. The rules were chosen on this period.</p><div class="scroll" id="cmp"></div>
<div class="grid2" style="margin-top:14px"><div><b>PF after all stages, per TP step</b><div id="bstep"></div></div><div><b>Net by trading day, added up</b><div id="bday"></div></div></div><details><summary>Table: TP step, stop, year</summary><div class="scroll" id="btab"></div></details></section>
<div class="bar"><label>Main stage<select id="chain"><option value="0">strong: last 20 at PF 0.8 or more</option><option value="1">weak: last 20 under PF 1</option></select></label><label>Strategy before Real<select id="form"></select></label><label>TP steps<select id="tps"><option value="all">all TP steps</option><option value="low">0.10 - 0.30 %</option><option value="mid">0.40 - 1.00 %</option><option value="far">1.20 - 3.00 %</option><option value="trail">trailing exits</option></select></label></div>
<div class="grid2"><section><h2>Every stage raises the PF</h2><p class="sub">All indications together, gains over losses of the orders of the last 24 hours.</p><div id="stage"></div></section>
<section><h2>Net of every hour</h2><p class="sub" id="hs"></p><div id="hour"></div></section></div>
<section><h2>PF per TP step</h2><p class="sub">From every order on paper to the orders Real lets through.</p><div id="step"></div></section>
<section><h2>TP step and stop after Real</h2><p class="sub">PF of the chosen strategy. Blue is above 1, red below. Stop in percent before the cost; blank: the stop is over the cap.</p><div class="scroll" id="heat"></div></section>
<section><h2>Axis, Block and Relate side by side</h2><p class="sub">Each form runs its own chain to Real on the same orders.</p><div class="scroll" id="forms"></div></section>
<section><h2>Trailing exits</h2><p class="sub">Stop, the gain at which trailing starts, and the distance it follows.</p><div class="scroll" id="trail"></div></section>
<section><h2>Every indication</h2><p class="sub">PF after Real over all exits, per candle length. "With" trades in the signal's direction, "against" the other way. Groups under 500 orders are blank.</p><div class="scroll" id="kinds"></div></section>
<section><h2>The same grid on other days</h2><p class="sub">PF after Real per TP step. A setting is only worth trading when it holds on most days; the winners of the newest day did not. So these indications stay on paper.</p><div class="scroll" id="days"></div></section>
<section><h2>Default settings</h2><div class="scroll" id="conf"></div></section></main><div id="tip"></div>
<script>
const D=__DATA__,$=i=>document.getElementById(i),d0=D.days[0],X=D.exits,F=D.forms,tip=$("tip"),f2=x=>x==null||!isFinite(x)?"":x.toFixed(2),nf=x=>x.toLocaleString("en-US"),kf=x=>x>=1e6?(x/1e6).toFixed(1)+"M":x>=1e4?(x/1e3).toFixed(0)+"K":nf(x);
document.addEventListener("pointermove",e=>{const t=e.target.closest?.("[data-t]");if(!t){tip.style.opacity=0;return}tip.textContent=t.dataset.t;tip.style.opacity=1;tip.style.left=Math.max(4,Math.min(innerWidth-tip.offsetWidth-8,e.clientX+12))+"px";tip.style.top=Math.max(4,e.clientY-tip.offsetHeight-10)+"px"});
const col=p=>{const x=Math.max(-1,Math.min(1,Math.log2(Math.max(p,.05))));return `color-mix(in oklab,var(${x>0?"--pos":"--neg"}) ${Math.round(Math.abs(x)*62)}%,var(--mid))`};
const cell=(p,n,t)=>n<(t?.min??1)?"<td></td>":`<td style="background:${col(p)}" data-t="${t.t}\nPF ${f2(p)}, ${nf(n)} orders">${f2(p)}</td>`;
const nice=m=>{const p=10**Math.floor(Math.log10(m));return [1,2,2.5,5,10].map(x=>x*p).find(x=>m/x<=5)};
function frame(w,h,lo,hi,l,fmt){const y=v=>h-26-(v-lo)/(hi-lo)*(h-44),s=nice(hi-lo);let o="";for(let v=Math.ceil(lo/s)*s;v<=hi+1e-9;v+=s)o+=`<line x1="${l}" x2="${w-6}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${l-6}" y="${y(v)+4}" text-anchor="end">${fmt(Math.abs(v)<s*1e-6?0:v)}</text>`;return [y,o]}
const refl=(y,w,l)=>`<line x1="${l}" x2="${w-6}" y1="${y(1)}" y2="${y(1)}" stroke="var(--ink2)" stroke-width="1.5" stroke-dasharray="6 4"/><text x="${w-8}" y="${y(1)-5}" text-anchor="end" class="v halo">PF 1</text>`;
function bar(x,y0,y1,w,c,t){const up=y1<y0,h=Math.abs(y0-y1),r=Math.min(4,h,w/2),a=up?-1:1;return `<path data-t="${t}" fill="${c}" d="M${x},${y0}v${a*(h-r)}q0,${a*r} ${r},${a*r}h${w-2*r}q${r},0 ${r},${-a*r}v${-a*(h-r)}z"/>`}
function columns(el,rows,o={}){const w=o.w||520,h=o.h||230,l=46,v=rows.map(r=>r.v),hi=Math.max(...v,o.ref?1.1:0)*1.12,lo=Math.min(0,...v)*1.12,[y,g]=frame(w,h,lo,hi||1,l,o.fmt||(x=>+x.toFixed(2))),b=(w-l-8)/rows.length,k=Math.min(24,b-2);
el.innerHTML=`<svg viewBox="0 0 ${w} ${h}" role="img">${g}${rows.map((r,i)=>bar(l+b*i+(b-k)/2,y(0),y(r.v),k,r.v<0?"var(--neg)":r.c||"var(--s1)",r.t)+(o.lab?`<text class="v" x="${l+b*i+b/2}" y="${y(Math.max(r.v,0))-5}" text-anchor="middle">${o.lab(r.v)}</text>`:"")+(i%(o.every||1)?"":`<text x="${l+b*i+b/2}" y="${h-8}" text-anchor="middle">${r.n}</text>`)).join("")}${o.ref?refl(y,w,l):""}</svg>`}
function lines(el,xs,ss,o={}){const w=1040,h=o.h||270,l=46,all=ss.flatMap(s=>s.v),hi=Math.max(...all,1)*1.08,[y,g]=frame(w,h,0,hi,l,x=>+x.toFixed(2)),b=(w-l-70)/(xs.length-1),x=i=>l+12+b*i;
el.innerHTML=`<div class="key">${ss.map((s,i)=>`<span><i style="background:var(--s${i+1})"></i>${s.n}</span>`).join("")}</div><div class="scroll"><svg style="min-width:640px" viewBox="0 0 ${w} ${h}" role="img">${g}${refl(y,w,l)}${ss.map((s,k)=>`<polyline fill="none" stroke="var(--s${k+1})" stroke-width="2" stroke-linejoin="round" points="${s.v.map((v,i)=>x(i)+","+y(v)).join(" ")}"/>`+s.v.map((v,i)=>`<circle cx="${x(i)}" cy="${y(v)}" r="4.5" fill="var(--s${k+1})" stroke="var(--card)" stroke-width="2"/>`).join("")).join("")}${xs.map((n,i)=>`<text x="${x(i)}" y="${h-8}" text-anchor="middle">${n}</text><rect x="${x(i)-b/2}" y="0" width="${b}" height="${h}" fill="transparent" data-t="TP ${n} %\n${ss.map(s=>s.n+": "+f2(s.v[i])).join("\n")}"/>`).join("")}</svg></div>`}
const inSel=(e,s)=>s==="all"||(e[2]?s==="trail":s==="low"?e[0]<=3:s==="mid"?e[0]>3&&e[0]<=10:s==="far"&&e[0]>10),sum=(a,f)=>a.reduce((s,x)=>s+f(x),0);
const tp=t=>(t/10).toFixed(2);
function draw(){const c=+$("chain").value,v=+$("form").value,sel=$("tps").value,I=X.map((e,i)=>i).filter(i=>inSel(X[i],sel)),E=d0.exit,q=(I,v)=>sum(I,i=>E.gain[i][c][v])/Math.max(sum(I,i=>E.loss[i][c][v]),1e-9),S=d0.stage,sg=k=>sum(I,i=>S.gain[i][k][c])/sum(I,i=>S.loss[i][k][c]),sn=k=>sum(I,i=>S.n[i][k][c]);
columns($("stage"),[["All orders",sg(0),sn(0)],["Base",sg(1),sn(1)],["Main",sg(2),sn(2)],["Real",q(I,0),sum(I,i=>E.n[i][c][0])],[F[v]==="plain"?"Real again":"Real + form",q(I,v),sum(I,i=>E.n[i][c][v])]].slice(0,v?5:4).map(r=>({n:r[0],v:r[1],t:`${r[0]}\nPF ${f2(r[1])}\n${nf(r[2])} orders`})),{ref:1,lab:f2});
const H=[...Array(24).keys()].map(h=>sum(I,i=>d0.hours[i][c][v][h])),good=H.filter(x=>x>0).length;$("hs").textContent=`${good} of 24 hours positive (${Math.round(good/.24)} %). Sum of the Sets' results by closing hour, in order volumes; the last bar ends at ${d0.end} UTC.`;
const h1=+d0.end.slice(11,13);columns($("hour"),H.map((x,i)=>{const a=(h1+i)%24;return {n:String(a).padStart(2,"0"),v:x,t:`${String(a).padStart(2,"0")}:${d0.end.slice(14)} + 1 h\nnet ${x.toFixed(1)}`}}),{every:3,fmt:x=>kf(x)});
const T=D.tps,by=(t,f)=>{const J=X.map((e,i)=>i).filter(i=>!X[i][2]&&X[i][0]===t);return f(J)};lines($("step"),T.map(tp),[{n:"All orders on paper",v:T.map(t=>by(t,J=>sum(J,i=>S.gain[i][0][c])/sum(J,i=>S.loss[i][0][c])))},{n:"After Real, no strategy",v:T.map(t=>by(t,J=>q(J,0)))},{n:"After Real, "+(v?F[v]:"Block + Relate"),v:T.map(t=>by(t,J=>q(J,v||8)))}]);
$("heat").innerHTML=`<table class="heat"><tr><th>TP % \\ SL %</th>${D.sls.map(s=>`<th>${s.toFixed(2)}</th>`).join("")}<th>all</th><th>orders</th></tr>${T.map(t=>`<tr><th>${tp(t)}</th>${D.sls.map(s=>{const i=X.findIndex(e=>!e[2]&&e[0]===t&&e[1]===s);return i<0?"<td></td>":cell(E.pf[i][c][v],E.n[i][c][v],{t:`TP ${tp(t)} %, SL ${s} %`,min:50})}).join("")}${by(t,J=>cell(q(J,v),sum(J,i=>E.n[i][c][v]),{t:"TP "+tp(t)+" %, all stops"})+`<td>${kf(sum(J,i=>E.n[i][c][v]))}</td>`)}</tr>`).join("")}</table>`;
$("forms").innerHTML=`<table><tr><th>Strategy</th><th>Orders</th><th>PF</th><th>PF 0.10-0.30</th><th>PF 0.40-1.00</th><th>PF 1.20-3.00</th><th>PF trailing</th><th>Positive hours</th><th>Block adds</th><th>their PF</th><th>raised by Relate</th><th>their PF</th></tr>${F.map((n,k)=>{const J=I,hh=[...Array(24).keys()].filter(h=>sum(J,i=>d0.hours[i][c][k][h])>0).length,z=s=>f2(q(X.map((e,i)=>i).filter(i=>inSel(X[i],s)),k));return `<tr><td>${n==="plain"?"none":n}</td><td>${nf(sum(J,i=>E.n[i][c][k]))}</td><td><b>${f2(q(J,k))}</b></td><td>${z("low")}</td><td>${z("mid")}</td><td>${z("far")}</td><td>${z("trail")}</td><td>${hh} / 24</td><td>${d0.adds[c][k]?nf(d0.adds[c][k]):""}</td><td>${d0.adds[c][k]?f2(d0.addPf[c][k]):""}</td><td>${d0.raised[c][k]?nf(d0.raised[c][k]):""}</td><td>${d0.raised[c][k]?f2(d0.raisePf[c][k]):""}</td></tr>`}).join("")}</table><p class="sub">Orders, PF and hours follow the TP filter; adds and raises count all exits.</p>`;
$("trail").innerHTML=`<table class="heat"><tr><th>Stop / from / behind, %</th>${F.map(n=>`<th>${n==="plain"?"none":n}</th>`).join("")}<th>orders</th></tr>${X.map((e,i)=>e[2]?`<tr><th>${e[1]} / ${e[2]} / ${e[3]}</th>${F.map((n,k)=>cell(E.pf[i][c][k],E.n[i][c][k],{t:n})).join("")}<td>${kf(E.n[i][c][0])}</td></tr>`:"").join("")}</table>`;
const nm=D.kinds.map(k=>k[0]+" "+k[1]+(k[2]?" / "+k[2]:"")),hd=[];for(const m of [1,-1])for(const s of [1,-1])for(let f=0;f<D.frames.length;f++)hd.push([f,m,s]);const ix={};d0.kinds.forEach(r=>ix[r.slice(0,4).join()]=r);
$("kinds").innerHTML=`<table class="heat"><tr><th></th>${[["with, long"],["with, short"],["against, long"],["against, short"]].map(x=>`<th colspan="${D.frames.length}" style="text-align:center">${x}</th>`).join("")}</tr><tr><th>Indication</th>${hd.map(x=>`<th>${D.frames[x[0]]<6?D.frames[x[0]]*10+" s":D.frames[x[0]]/6+" m"}</th>`).join("")}</tr>${nm.map((n,k)=>`<tr><th>${n}</th>${hd.map(x=>{const r=ix[[x[0],k,x[1],x[2]].join()];return cell(r[5][c][v],r[4][c][v],{t:n,min:500})}).join("")}</tr>`).join("")}</table>`;
const dp=(d,J)=>[sum(J,i=>d.exit.gain[i][c][v])/Math.max(sum(J,i=>d.exit.loss[i][c][v]),1e-9),sum(J,i=>d.exit.n[i][c][v])];
$("days").innerHTML=`<table class="heat"><tr><th>TP %</th>${D.days.map(d=>`<th>${d.end.slice(5,10)}</th>`).join("")}<th>all days</th><th>days over 1</th></tr>${T.map(t=>by(t,J=>{const r=D.days.map(d=>dp(d,J)),a=sum(D.days,d=>sum(J,i=>d.exit.gain[i][c][v]))/sum(D.days,d=>sum(J,i=>d.exit.loss[i][c][v]));return `<tr><th>${tp(t)}</th>${r.map((x,i)=>cell(x[0],x[1],{t:"TP "+tp(t)+" %, day to "+D.days[i].end,min:200})).join("")}${cell(a,sum(r,x=>x[1]),{t:"all days"})}<td>${r.filter(x=>x[0]>1).length} / ${r.length}</td></tr>`})).join("")}<tr><th>trailing</th>${(J=>D.days.map(d=>cell(...dp(d,J),{t:"trailing, day to "+d.end})).join("")+cell(sum(D.days,d=>sum(J,i=>d.exit.gain[i][c][v]))/sum(D.days,d=>sum(J,i=>d.exit.loss[i][c][v])),1e9,{t:"all days"})+`<td>${D.days.filter(d=>dp(d,J)[0]>1).length} / ${D.days.length}</td>`)(X.map((e,i)=>i).filter(i=>X[i][2]))}</tr></table>`}
F.forEach((n,i)=>$("form").add(new Option(n==="plain"?"none":n,i)));$("form").value=8;for(const i of ["chain","form","tps"])$(i).addEventListener("change",draw);
const B=D.book,pc=x=>(100*x).toFixed(1)+" %";$("h").textContent=D.title;$("s").textContent=D.sub;$("tiles").innerHTML=D.tiles.map(t=>`<div class="tile"><b>${t[0]}</b><span>${t[1]}</span></div>`).join("");
$("cmp").innerHTML=`<table><tr><th></th>${B.runs.map(r=>`<th>${r.name}</th>`).join("")}</tr>${[["PF after all stages",r=>f2(r.pf)],["PF 2025 / 2026",r=>f2(r.y25)+" / "+f2(r.y26)],["Orders",r=>nf(r.orders)],["Block adds, their PF",r=>nf(r.adds)+", "+f2(r.addPf)],["Raised by Relate or Block -Overall, their PF",r=>nf(r.raised)+", "+f2(r.raisePf)],["Positive hours",r=>pc(r.pos)+" of "+r.hours],["Positive days",r=>pc(r.posd)+" of "+r.days],["Net / largest drawdown",r=>(r.net/r.dd).toFixed(1)],...(B.runs[0].live?[["PF without the three best days",r=>f2(r.no3)],["Live estimate: PF",r=>f2(r.live.pf)],["Live estimate: PF 2025 / 2026",r=>f2(r.live.y25)+" / "+f2(r.live.y26)],["Live estimate: positions",r=>nf(r.live.positions)],["Live estimate: positive hours",r=>pc(r.live.pos)+" of "+r.live.hours],["Live estimate: without the three best days",r=>f2(r.live.no3)]]:[])].map(x=>`<tr><td>${x[0]}</td>${B.runs.map(r=>`<td>${x[1](r)}</td>`).join("")}</tr>`).join("")}</table>`;
const L=B.runs[B.runs.length-1];columns($("bstep"),L.steps.map(s=>({n:tp(s[0]),v:s[2],t:`TP ${tp(s[0])} %\nPF ${f2(s[2])} (2025 ${f2(s[3])}, 2026 ${f2(s[4])})\n${nf(s[1])} orders`})),{ref:1,h:250,every:2});
(()=>{const w=520,h=250,l=46,ps=B.runs.map(r=>r.cum),n=Math.max(...ps.map(p=>p.length)),hi=Math.max(...ps.flat())*1.05,lo=Math.min(0,...ps.flat()),[y,g]=frame(w,h,lo,hi,l,kf),all=B.dayNames,x=i=>l+(w-l-10)*i/(all.length-1);$("bday").innerHTML=`<div class="key">${B.runs.map((r,k)=>`<span><i style="background:var(--s${k+1})"></i>${r.name}</span>`).join("")}</div><svg viewBox="0 0 ${w} ${h}" role="img">${g}${ps.map((p,k)=>`<polyline fill="none" stroke="var(--s${k+1})" stroke-width="2" points="${p.map((v,i)=>x(i)+","+y(v)).join(" ")}"/>`).join("")}${[0,all.length>>1,all.length-1].map((i,k)=>`<text x="${x(i)}" y="${h-8}" text-anchor="${["start","middle","end"][k]}">${all[i]}</text>`).join("")}${all.map((d,i)=>`<rect x="${x(i)-3}" y="0" width="6" height="${h}" fill="transparent" data-t="${d}\n${B.runs.map((r,k)=>r.name+": "+kf(Math.round(ps[k][i]))).join("\n")}"/>`).join("")}</svg>`})();
$("btab").innerHTML=`<table><tr><th>TP %</th><th>Orders</th><th>PF</th><th>2025</th><th>2026</th></tr>${L.steps.map(s=>`<tr><td>${tp(s[0])}</td><td>${nf(s[1])}</td><td>${f2(s[2])}</td><td>${f2(s[3])}</td><td>${f2(s[4])}</td></tr>`).join("")}<tr><th>SL %</th><th></th><th></th><th></th><th></th></tr>${L.stops.map(s=>`<tr><td>${s[0].toFixed(2)}</td><td>${nf(s[1])}</td><td>${f2(s[2])}</td><td>${f2(s[3])}</td><td>${f2(s[4])}</td></tr>`).join("")}</table>`;
$("conf").innerHTML=`<table>${D.conf.map(r=>`<tr><td>${r[0]}</td><td style="text-align:left;white-space:normal">${r[1]}</td></tr>`).join("")}</table>`;draw();
</script></body></html>"""


def main():
    p = argparse.ArgumentParser(description=__doc__); p.add_argument("--book", required=True); p.add_argument("--out", required=True); p.add_argument("grids", nargs="+"); a = p.parse_args(); book = json.load(open(a.book)); days = [digest(x, not i) for i, x in enumerate(a.grids)]
    data = {"days": days, "exits": [[t, s] for t, s in g.EXITS] + [[0, *t] for t in g.TRAILS], "tps": g.TPS, "sls": g.SLS, "kinds": g.KINDS, "frames": g.FRAMES, "forms": g.AXES, "book": book["book"], **{k: book[k] for k in ("title", "sub", "tiles", "conf")}}
    open(a.out, "w").write(PAGE.replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("NaN", "null").replace("</", "<\\/")))
    print(a.out, os.path.getsize(a.out) // 1024, "KB")


if __name__ == "__main__":
    main()
