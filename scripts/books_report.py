#!/usr/bin/env python3
"""One page over several candle books: net day by day, every TP step, with and without Block and Relate, stops and trailings next to each other.

usage: books_report.py DATA.json OUT.html       DATA: {"title", "sub", "sections": [...]}, as `page` describes them

A section is {"h": heading, "p": text, "kind": ...}:
  tiles   "tiles": [[value, label]]
  multi   "x": [labels], "panels": [{"name", "note", "lines": [[series name, [cumulated values]]]}]: small charts on one common set of series, each with its own scale
  bars    "x": [labels], "values": [...]: one bar a day, gains and losses
  heat    "rows": [name], "cols": [name], "values": [[...]], "mid": 1 or 0, "fmt": "pf" or "net", "counts": [[...]]
  table   "head": [...], "rows": [[...]]"""
from __future__ import annotations

import html
import json
import sys

CSS = """:root{color-scheme:light;--bg:#f7f7f6;--card:#fff;--ink:#191919;--ink2:#666;--line:#e4e4e2;--s0:#8a8a8a;--s1:#257de0;--s2:#f47230;--s3:#00b894;--pos:#257de0;--neg:#dc3c3d}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){color-scheme:dark;--bg:#111;--card:#191919;--ink:#efefef;--ink2:#9c9c9c;--line:#333;--s0:#8a8a8a;--s1:#338ced;--s2:#e76624;--s3:#00a888;--pos:#338ced;--neg:#eb6263}}
:root[data-theme="dark"]{color-scheme:dark;--bg:#111;--card:#191919;--ink:#efefef;--ink2:#9c9c9c;--line:#333;--s0:#8a8a8a;--s1:#338ced;--s2:#e76624;--s3:#00a888;--pos:#338ced;--neg:#eb6263}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif}main{max-width:1180px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:26px;line-height:1.25;margin:0 0 6px;text-wrap:balance}h2{font-size:18px;margin:0 0 2px;text-wrap:balance}p{margin:4px 0 10px;max-width:78ch;color:var(--ink2);font-size:14px}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-top:16px}nav{display:flex;flex-wrap:wrap;gap:6px 14px;margin:12px 0 0;font-size:13.5px}nav a{color:var(--s1)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}.tile b{display:block;font-size:23px;font-weight:600}.tile span{color:var(--ink2);font-size:13px}
.panels{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,255px),1fr));gap:14px 18px}.panel{min-width:0}.panel b{font-size:14px}.panel small{display:block;color:var(--ink2);font-size:12.5px;min-height:1.4em}
.key{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;margin:4px 0 10px}.key i{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:6px;vertical-align:3px}
svg{display:block;width:100%;height:auto;touch-action:pan-y}svg text{fill:var(--ink2);font-size:11px}.scroll{overflow-x:auto}
table{border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}th,td{padding:4px 9px;text-align:right;border-bottom:1px solid var(--line);white-space:nowrap}th:first-child,td:first-child{text-align:left}th{color:var(--ink2);font-weight:500}td.w{white-space:normal;text-align:left;min-width:260px}
.heat td{border:2px solid var(--card);text-align:center;min-width:40px;border-radius:5px}.heat.small td{min-width:17px;height:17px;padding:0;border-width:1px}.heat.small th{padding:0 3px;font-size:11px}
#tip{position:fixed;pointer-events:none;background:var(--ink);color:var(--bg);font-size:12.5px;padding:6px 9px;border-radius:6px;opacity:0;z-index:9;max-width:280px;white-space:pre-line}"""

JS = r"""const C=["--s0","--s3","--s2","--s1"],tip=document.getElementById("tip"),E=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const tick=v=>Math.abs(v)>=1e6?+(v/1e6).toFixed(1)+"M":Math.abs(v)>=1e4?+(v/1e3).toFixed(0)+"k":num(v).replace(/\.0+$/,"");const num=v=>v==null?"":Math.abs(v)>=100?Math.round(v).toLocaleString("en-US"):Math.abs(v)>=10?v.toFixed(1):v.toFixed(2);
function show(e,t){tip.textContent=t;tip.style.opacity=1;const r=tip.getBoundingClientRect();tip.style.left=Math.max(4,Math.min(innerWidth-r.width-8,e.clientX+14))+"px";tip.style.top=Math.max(4,e.clientY-r.height-12)+"px"}
addEventListener("scroll",()=>tip.style.opacity=0,{passive:true});
function ticks(lo,hi){const s=(hi-lo)/3||1,p=10**Math.floor(Math.log10(s)),k=[1,2,5,10].map(m=>m*p).find(m=>m>=s),o=[];for(let v=Math.ceil(lo/k)*k;v<=hi+1e-9;v+=k)o.push(Math.abs(v)<1e-9?0:v);return o}
function chart(el,x,lines,colors,W=255,H=140){const all=lines.flatMap(l=>l[1]).filter(v=>v!=null),lo=Math.min(0,...all),hi=Math.max(0,...all),L=40,R=6,T=8,B=18,n=x.length,X=i=>L+(W-L-R)*(n>1?i/(n-1):.5),Y=v=>T+(H-T-B)*(1-(v-lo)/((hi-lo)||1));
let s=`<svg viewBox="0 0 ${W} ${H}" role="img">`;for(const t of ticks(lo,hi))s+=`<line x1="${L}" x2="${W-R}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--line)" ${t===0?'stroke-width="1.6"':""}/><text x="${L-5}" y="${Y(t)+4}" text-anchor="end">${tick(t)}</text>`;
s+=`<text x="${L}" y="${H-4}">${E(x[0])}</text><text x="${W-R}" y="${H-4}" text-anchor="end">${E(x[n-1])}</text>`;
lines.forEach((l,k)=>{s+=`<polyline fill="none" stroke="var(${colors[k]})" stroke-width="2" stroke-linejoin="round" points="${l[1].map((v,i)=>v==null?"":X(i).toFixed(1)+","+Y(v).toFixed(1)).join(" ")}"/>`});
s+=`<line class="c" y1="${T}" y2="${H-B}" stroke="var(--ink2)" opacity="0"/><rect x="${L}" y="0" width="${W-L-R}" height="${H}" fill="transparent"/></svg>`;el.innerHTML=s;const v=el.firstChild,c=v.querySelector(".c");
v.onpointermove=e=>{const b=v.getBoundingClientRect(),i=Math.max(0,Math.min(n-1,Math.round(((e.clientX-b.left)/b.width*W-L)/(W-L-R)*(n-1))));c.setAttribute("x1",X(i));c.setAttribute("x2",X(i));c.setAttribute("opacity",.5);show(e,x[i]+"\n"+lines.map(l=>l[0]+": "+num(l[1][i])).join("\n"))};v.onpointerleave=()=>{tip.style.opacity=0;c.setAttribute("opacity",0)}}
function bars(el,x,vals){const W=1100,H=210,L=52,lo=Math.min(0,...vals),hi=Math.max(0,...vals),Y=v=>10+(H-32)*(1-(v-lo)/((hi-lo)||1)),w=(W-L)/x.length;let s=`<svg viewBox="0 0 ${W} ${H}" role="img">`;for(const t of ticks(lo,hi))s+=`<line x1="${L}" x2="${W}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--line)"/><text x="${L-6}" y="${Y(t)+4}" text-anchor="end">${num(t)}</text>`;
vals.forEach((v,i)=>{const a=Y(Math.max(0,v)),b=Y(Math.min(0,v));s+=`<rect data-i="${i}" x="${L+i*w+1}" y="${a}" width="${Math.max(1,w-2)}" height="${Math.max(v?1.5:0,b-a)}" rx="2" fill="var(${v<0?"--neg":"--pos"})"/><rect data-i="${i}" x="${L+i*w}" y="0" width="${w}" height="${H-20}" fill="transparent"/>`;if(i%7==0)s+=`<text x="${L+i*w}" y="${H-4}">${E(x[i])}</text>`});
el.innerHTML=s+"</svg>";el.onpointermove=e=>{const i=e.target.dataset&&e.target.dataset.i;if(i!=null)show(e,x[i]+": "+num(vals[i]))};el.onpointerleave=()=>tip.style.opacity=0}
function heat(el,S){const all=S.values.flat().filter(v=>v!=null),top=S.fmt=="pf"?2:Math.max(1e-9,...all.map(Math.abs).sort((a,b)=>a-b).slice(0,Math.ceil(all.length*.97)));const a=v=>S.fmt=="pf"?Math.min(1,Math.abs(Math.log2(Math.max(v,.06)))/top):Math.min(1,Math.abs(v)/top);
let s=`<table class="heat ${S.small?"small":""}"><tr><th></th>${S.cols.map((c,i)=>`<th>${S.small&&i%3?"":E(c)}</th>`).join("")}</tr>`;S.rows.forEach((r,i)=>{s+=`<tr><th>${E(r)}</th>`+S.values[i].map((v,k)=>v==null?"<td></td>":`<td data-t="${E(r)} · ${E(S.cols[k])}: ${num(v)}${S.counts?" ("+S.counts[i][k].toLocaleString("en-US")+" orders)":""}" style="background:color-mix(in srgb,var(${v>=S.mid?"--pos":"--neg"}) ${Math.round(8+a(v)*(S.small?82:42))}%,transparent)">${S.small?"":num(v)}</td>`).join("")+"</tr>"});
el.innerHTML=s+"</table>";el.onpointermove=e=>{const t=e.target.dataset&&e.target.dataset.t;t?show(e,t):tip.style.opacity=0};el.onpointerleave=()=>tip.style.opacity=0}
D.sections.forEach((S,i)=>{const el=document.getElementById("s"+i);if(S.kind=="tiles")el.innerHTML=`<div class="tiles">${S.tiles.map(t=>`<div class="tile"><b>${E(t[0])}</b><span>${E(t[1])}</span></div>`).join("")}</div>`;
if(S.kind=="multi"){const names=S.panels[0].lines.map(l=>l[0]),col=S.colors||(names.length==4?C:names.length==3?[C[0],C[2],C[3]]:names.length==2?[C[0],C[3]]:[C[3]]);el.innerHTML=(names.length>1?`<div class="key">${names.map((n,k)=>`<span><i style="background:var(${col[k]})"></i>${E(n)}</span>`).join("")}</div>`:"")+`<div class="panels">${S.panels.map(p=>`<div class="panel"><b>${E(p.name)}</b><small>${E(p.note||"")}</small><div></div></div>`).join("")}</div>`;
S.panels.forEach((p,k)=>chart(el.querySelectorAll(".panel>div")[k],S.x,p.lines,col))}
if(S.kind=="bars")bars(el,S.x,S.values);if(S.kind=="heat"){el.className="scroll";heat(el,S)}
if(S.kind=="table"){el.className="scroll";el.innerHTML=`<table><tr>${S.head.map(h=>`<th>${E(h)}</th>`).join("")}</tr>${S.rows.map(r=>`<tr>${r.map((c,k)=>`<td${S.wide===k?' class="w"':""}>${E(c)}</td>`).join("")}</tr>`).join("")}</table>`}})"""


def page(data):
    nav = "".join(f'<a href="#h{i}">{html.escape(s["h"])}</a>' for i, s in enumerate(data["sections"]) if s.get("h"))
    body = "".join(f'<section id="h{i}">' + (f'<h2>{html.escape(s["h"])}</h2>' if s.get("h") else "") + (f'<p>{html.escape(s["p"])}</p>' if s.get("p") else "") + f'<div id="s{i}"></div></section>' for i, s in enumerate(data["sections"]))
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(data["title"])}</title>{f'<meta name="claude:search" content="{html.escape(data["about"])}">' if data.get("about") else ""}<style>{CSS}</style></head><body><main><h1>{html.escape(data["title"])}</h1><p>{html.escape(data["sub"])}</p>'
            f'<nav>{nav}</nav>{body}</main><div id="tip"></div><script>const D={json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<" + chr(92) + "/")};\n{JS}</script></body></html>')


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        text = page(json.load(f))
    with open(sys.argv[2], "w") as f:
        f.write(text)
