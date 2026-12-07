#!/usr/bin/env python3
"""Build a self-contained, exhaustive HTML report for one trade_sim run."""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
from pathlib import Path
import subprocess


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else {}


def build_payload(simulation, strategies=None, checks=None):
    if not isinstance(simulation, dict) or not simulation.get("symbols"):
        raise ValueError("simulation JSON must contain a non-empty fixed symbol list")
    if len(simulation["symbols"]) != len(set(simulation["symbols"])):
        raise ValueError("simulation symbol list contains duplicates")
    if simulation.get("hours") != len(simulation.get("settled_hourly", [])):
        raise ValueError("simulation must retain one settled result for every scored hour")
    for row in simulation.get("stage_evaluations", []):
        if row.get("evaluated", 0) < row.get("passed", 0):
            raise ValueError("stage pass count exceeds its evaluated population")
        if row.get("samples_full", 0) + row.get("samples_insufficient", 0) != row.get("evaluated", 0):
            raise ValueError("stage full and insufficient sample counts do not reconcile")
    if simulation.get("stage_details_enabled") and (simulation.get("stage_last_n") or {}).get("enabled"):
        configs = simulation.get("configurations", [])
        evaluations = simulation.get("evaluations", [])
        expected_sets = int(simulation.get("sets", 0))
        if len(configs) != expected_sets:
            raise ValueError("configuration report does not include every Set")
        if not evaluations or len({row.get("t") for row in evaluations}) != len(evaluations):
            raise ValueError("hourly configuration evaluation slots are missing or duplicated")
        if any(int(row.get("set_evaluations", -1)) != len(evaluations) for row in configs):
            raise ValueError("a configuration Set was not sampled in every evaluation slot")
        overall = {}
        for row in simulation.get("stage_evaluations", []):
            if row.get("dimension") == "all" and row.get("group") == "all":
                key = (row.get("t"), row.get("stage"))
                if key in overall:
                    raise ValueError("duplicate overall Last-N stage row")
                overall[key] = row
        for item in evaluations:
            t = item["t"]
            for stage in ("base", "main", "real", "exec"):
                row = overall.get((t, stage))
                if row is None:
                    raise ValueError("overall Last-N stage rows are incomplete")
                if stage == "base":
                    if row.get("sets_reached") != expected_sets:
                        raise ValueError("overall Base qualification did not visit every configuration Set")
                    if row.get("evaluated") != expected_sets * row.get("configured_paths", 0):
                        raise ValueError("overall Base path count does not cover every Set")
    return {"simulation": simulation, "strategies": strategies or {}, "checks": checks or {}}


TEMPLATE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CTS-G · exhaustive walk-forward audit</title>
<style>
:root{color-scheme:light;--ink:#172b3b;--muted:#607487;--line:#dce4eb;--bg:#f2f5f8;--blue:#2456c4;--green:#087b63;--red:#b63443;--gold:#80580a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
header{background:#142d42;color:white;padding:30px max(20px,calc((100vw - 1500px)/2))}h1{font-size:clamp(25px,4vw,40px);margin:4px 0 8px;letter-spacing:-.03em}.eyebrow{font-size:11px;letter-spacing:.15em;text-transform:uppercase;color:#b9cfdd}
header p{max-width:1000px;color:#d4e0e7}.tags{display:flex;gap:8px;flex-wrap:wrap}.tag{border:1px solid #536a7c;border-radius:6px;padding:4px 9px;font-size:12px}
nav{position:sticky;top:0;z-index:5;display:flex;gap:8px;overflow:auto;background:white;border-bottom:1px solid var(--line);padding:10px 18px}nav a{white-space:nowrap;color:var(--muted);text-decoration:none;padding:6px 9px;border-radius:5px}nav a:hover{background:#edf2f8;color:var(--blue)}main{max-width:1540px;margin:auto;padding:22px 18px 60px}section{scroll-margin-top:65px;margin-bottom:32px}h2{font-size:22px;letter-spacing:-.02em;margin:0 0 5px}h3{font-size:15px;margin:12px 0 6px}.sub{color:var(--muted);margin:0 0 14px}
.cards{display:grid;grid-template-columns:repeat(6,minmax(120px,1fr));gap:10px}.card,.panel{background:white;border:1px solid var(--line);border-radius:9px;padding:15px}.card .label{font-size:10px;text-transform:uppercase;color:var(--muted);letter-spacing:.07em}.card .value{font-size:24px;font-weight:650;letter-spacing:-.03em;margin:3px 0}.card small{color:var(--muted)}.panel{margin:12px 0}
.notice{border:1px solid #e8d8ae;background:#fff7e6;color:#604711;border-radius:8px;padding:12px 15px;margin:14px 0}.tools{display:flex;gap:9px;flex-wrap:wrap;margin:10px 0}.tools input{min-width:220px}input,select,button{font:inherit;border:1px solid #c8d3dd;background:white;border-radius:6px;padding:7px 9px;color:var(--ink)}button{cursor:pointer}.scroll{overflow:auto;max-height:680px;background:white;border:1px solid var(--line);border-radius:7px}table{width:100%;border-collapse:collapse;font-size:12px;font-variant-numeric:tabular-nums}th,td{text-align:right;vertical-align:top;padding:8px 10px;border-bottom:1px solid #e7edf2;white-space:nowrap}th:first-child,td:first-child{text-align:left}th{position:sticky;top:0;background:#edf2f7;color:#40586d;z-index:1}tr:hover td{background:#f6f8fb}.pager{display:flex;align-items:center;justify-content:flex-end;gap:8px;padding:7px;color:var(--muted);font-size:12px}.positive{color:var(--green)}.negative{color:var(--red)}.muted{color:var(--muted)}.small{font-size:11px;color:var(--muted)}details summary{cursor:pointer;color:var(--blue)}pre{white-space:pre-wrap;overflow-wrap:anywhere;text-align:left;max-width:900px;max-height:450px;overflow:auto;font:11px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace}.foot{border-top:1px solid var(--line);padding-top:14px;color:var(--muted);font-size:12px}
@media(max-width:900px){.cards{grid-template-columns:repeat(2,minmax(120px,1fr))}}@media print{nav,.tools{display:none}body{background:white}main{max-width:none}.scroll{overflow:visible;max-height:none}.panel,.card{break-inside:avoid}}
</style></head><body>
<header><div class="eyebrow">CTS-G · offline replay evidence</div><h1>Exhaustive walk-forward audit</h1><p id="subtitle"></p><div id="tags" class="tags"></div></header>
<nav><a href="#overview">Overview</a><a href="#hours">Hourly results</a><a href="#evals">Gate evaluations</a><a href="#stages">Last-N stages</a><a href="#indications">Indications</a><a href="#strategies">Axis / Block / DCA</a><a href="#strategyhours">Strategy hours</a><a href="#ledger">Orders</a><a href="#config">Configuration & checks</a></nav>
<main>
<section id="overview"><h2>Run summary</h2><p class="sub" id="summaryline"></p><div id="cards" class="cards"></div><div class="notice" id="caveat"></div><div class="panel"><h3>Selected population and later executed outcomes</h3><div class="scroll" id="allsummary"></div></div></section>
<section id="hours"><h2>Every scored hour</h2><p class="sub">Settled closes are assigned to exit hour. Opens and held marks stay separate from closed results.</p><div class="tools"><input data-filter="hourtable" placeholder="Filter hour rows"></div><div class="scroll" id="hourtable"></div><div class="panel"><h3>Every execution evaluation slot</h3><div class="scroll" id="evalhours"></div></div></section>
<section id="evals"><h2>Every gate evaluation</h2><p class="sub">Each retained sample includes selected evidence, next-N cohorts, learned floor count and executable population.</p><div class="tools"><input data-filter="evaltable" placeholder="Filter gate evaluations"></div><div class="scroll" id="evaltable"></div></section>
<section id="stages"><h2>Last-N stage processing</h2><p class="sub">All recorded dimensions, stages, hours, sample readiness and post-window evidence are included. Full N is reported independently from whether a window passes.</p><div class="tools"><input data-filter="stagetable" placeholder="Filter stage, dimension, indication, or hour"></div><div class="scroll" id="stagetable"></div></section>
<section id="indications"><h2>Indications, types, ranges and configurations</h2><p class="sub">All configured indications and independent strategy Sets are shown, including zero-order and nonqualifying groups.</p>
<div class="panel"><h3>Indication packs</h3><div class="tools"><input data-filter="indicationsTable" placeholder="Filter indications"></div><div class="scroll" id="indicationsTable"></div></div>
<div class="panel"><h3>Strategy types</h3><div class="tools"><input data-filter="typesTable" placeholder="Filter types"></div><div class="scroll" id="typesTable"></div></div>
<div class="panel"><h3>Every configuration Set</h3><div class="tools"><input data-filter="configsTable" placeholder="Filter configuration Sets"></div><div class="scroll" id="configsTable"></div></div>
<div class="panel"><h3>TP / trailing ranges</h3><div class="scroll" id="rangesTable"></div></div><div class="panel"><h3>Direction and stop-loss groups</h3><div class="scroll" id="sidesTable"></div><div class="scroll" id="slTable"></div></div></section>
<section id="strategies"><h2>Axis, Block and DCA comparisons</h2><p class="sub">Each declared comparison is included with its full hourly record. Parent selection and supplementary add legs remain distinct.</p><div class="tools"><input data-filter="strategyTable" placeholder="Filter strategy and arm"></div><div class="scroll" id="strategyTable"></div><div class="panel"><h3>Results by indication and parent type</h3><div class="scroll" id="perIndicationTable"></div></div></section>
<section id="strategyhours"><h2>Every strategy result by hour</h2><p class="sub">All strategy arms and every scored hour are included, including zero and negative hours.</p><div class="tools"><input data-filter="strategyHourTable" placeholder="Filter strategy-hour rows"></div><div class="scroll" id="strategyHourTable"></div></section>
<section id="ledger"><h2>Executed order ledger</h2><p class="sub">The ledger retains every closed position and each position’s selected indication, Set, type, lane, exit and unit/weighted result. Open-at-cutoff positions remain separate.</p><div class="tools"><input data-filter="tradeTable" placeholder="Filter orders"></div><div class="scroll" id="tradeTable"></div><h3>Open at cutoff</h3><div class="scroll" id="openTable"></div></section>
<section id="config"><h2>Configuration, provenance and checks</h2><div class="panel"><h3>Run configuration and coverage</h3><div class="scroll" id="configTable"></div></div><div class="panel"><h3>Signal coverage</h3><div class="scroll" id="signalTable"></div></div><div class="panel"><h3>Checks</h3><div class="scroll" id="checksTable"></div></div><details class="panel" id="rawDetails"><summary>Embedded complete simulation and strategy JSON</summary><p class="small">The downloadable report contains all source rows, including details not shown as a table column.</p><pre id="rawJson"></pre></details><p class="foot" id="footer"></p></section>
</main><script id="payload" type="application/json">__DATA__</script><script>
'use strict';
const D=JSON.parse(document.getElementById('payload').textContent),S=D.simulation,T=D.strategies||{},$=id=>document.getElementById(id);
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(x,n=3)=>x===null||x===undefined?'—':Number(x).toLocaleString('en-US',{maximumFractionDigits:n}),pct=x=>x===null||x===undefined?'—':num(x,3)+'%',json=x=>JSON.stringify(x,null,2),date=t=>t===null||t===undefined?'—':new Date(Number(t)*1000).toLocaleString('sv-SE',{timeZone:'Europe/Vienna',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}),pf=x=>x===null||x===undefined?'—':num(x,3);
function value(x){if(x===null||x===undefined)return '—';if(typeof x==='object')return `<details><summary>details</summary><pre>${esc(json(x))}</pre></details>`;return esc(x)}
const TABLES=new Map(),PAGE_SIZE=200;
function renderTable(id){const state=TABLES.get(id),target=$(id);if(!state||!target)return;const q=state.query.toLowerCase(),indices=[];if(q){for(let i=0;i<state.rows.length;i++){let hay=state.search[i];if(hay===undefined)hay=state.search[i]=json(state.rows[i]).toLowerCase();if(hay.includes(q))indices.push(i)}}else{for(let i=0;i<state.rows.length;i++)indices.push(i)}const pages=Math.max(1,Math.ceil(indices.length/PAGE_SIZE));state.page=Math.min(state.page,pages-1);const pageRows=indices.slice(state.page*PAGE_SIZE,(state.page+1)*PAGE_SIZE).map(i=>state.rows[i]);const head=`<table><thead><tr>${state.fields.map(f=>`<th>${esc(state.labels[f]||f)}</th>`).join('')}<th>Full row</th></tr></thead><tbody>`;const body=pageRows.map(r=>`<tr>${state.fields.map(f=>`<td>${state.formats[f]?esc(state.formats[f](r[f],r)):value(r[f])}</td>`).join('')}<td><details><summary>JSON</summary><pre>${esc(json(r))}</pre></details></td></tr>`).join('');target.innerHTML=head+body+'</tbody></table>'+`<div class="pager"><span>${indices.length.toLocaleString()} rows · page ${state.page+1} of ${pages}</span><button type="button" data-page="prev" ${state.page===0?'disabled':''}>Previous</button><button type="button" data-page="next" ${state.page+1>=pages?'disabled':''}>Next</button></div>`;target.querySelectorAll('[data-page]').forEach(button=>button.onclick=()=>{state.page+=button.dataset.page==='next'?1:-1;renderTable(id)})}
function table(id,rows,fields,labels={},formats={}){const target=$(id);if(!target)return;TABLES.set(id,{rows:Array.isArray(rows)?rows:[],fields,labels,formats,page:0,query:'',search:[]});renderTable(id)}
function summaryTable(id,rows){if(!rows?.length){$(id).innerHTML='<p class="small">No rows recorded.</p>';return}table(id,rows,Object.keys(rows[0]))}
function pfOf(row,prefix='exec'){const g=Number(row?.[prefix+'_gain']||0),l=Number(row?.[prefix+'_loss']||0);return l?g/l:g?99:null}
function card(label,v,sub){return `<div class="card"><div class="label">${esc(label)}</div><div class="value">${esc(v)}</div><small>${esc(sub||'')}</small></div>`}
const all=S.all||{},hours=S.settled_hourly||[],peak=(function(){let eq=0,mx=0,dd=0;for(const h of hours){eq+=Number(h.net_pct||0);mx=Math.max(mx,eq);dd=Math.max(dd,mx-eq)}return dd})();
document.title=`CTS-G · ${S.symbols.length} symbols · ${S.hours} h`;
$('subtitle').textContent=`${S.symbols.length} fixed symbols · ${S.hours} scored hours · ${date(S.start_utc)} to ${date(S.end_utc)} Vienna time. Inputs include ${num(S.data_coverage?.prehistory_hours,1)} hours before the scored window.`;
$('tags').innerHTML=[`${S.symbols.length} symbols`,`${num(S.sets,0)} Sets`,`StageGrid ${S.stage_last_n?.enabled?'on':'off'}`,`${num(S.stage_evaluations?.length||0,0)} stage rows`,'Offline simulation · no orders sent'].map(x=>`<span class="tag">${esc(x)}</span>`).join('');
$('summaryline').textContent=`${S.window||'walk-forward'} · ${S.validation_scope||''} · input horizon ${(S.data_coverage?.prehistory_hours||0)+S.hours} hours`;
$('cards').innerHTML=[card('Executed PF',pf(pfOf(all)),`${num(all.orders,0)} closed parents`),card('Unit net',pct(all.net_pct),'Percent of one base notional'),card('Max hourly drawdown',pct(peak),'From settled hour-end equity'),card('Post-Base selected PF',pf(all.eff_pf),`${pct(all.valid_pct)} Set-evaluations passed Base`),card('Full executable gate',pct(all.executable_pct),`${num(all.sets,0)} Sets per evaluation`),card('Open at cutoff',num(S.open_at_end?.length||0,0),'Marked separately')].join('');
$('caveat').textContent=`Selected-window PF is in-sample; the later executed PF is the forward portfolio outcome. This result is a historical OHLC simulation, not an exchange fill or a guarantee. A high PF or positive net is reported only if the measured numbers support it. Hourly drawdown is based on settled hour-end net and can understate intrahour risk.`;
table('allsummary',[all],['sets','set_evaluations','valid_pct','eff_pf','eff_orders','executable_pct','orders','exec_pf','exec_gain','exec_loss','net_pct','win_pct','blocks50_pf1','blocks50_min_pf','min_n','enough_base_samples_pct'],{'set_evaluations':'Set checks','valid_pct':'Base selected %','eff_pf':'Selected PF','exec_pf':'Executed PF','net_pct':'Unit net %'});
table('hourtable',hours,['t','opened','orders','wins','exec_pf','net_pct'],{t:'Vienna exit hour',exec_pf:'Settled PF',net_pct:'Settled unit net %'},{t:date});
table('evalhours',S.hourly||[],['t','valid_pct','executable_pct','eff_pf','next','orders','net_pct','exec_pf','wins'],{t:'Entry hour',valid_pct:'Base pass %',executable_pct:'Executable %',eff_pf:'Selected PF',net_pct:'Entry cohort net %'},{t:date});
table('evaltable',S.evaluations||[],['t','valid','valid_pct','learned_set_floors','executable','executable_pct','eff_pf','min_n','next'],{t:'Evaluation time',valid:'Base passes',valid_pct:'Base pass %',executable:'Executable passes',executable_pct:'Executable %',eff_pf:'Selected PF',min_n:'Minimum N'},{t:date});
table('stagetable',S.stage_evaluations||[],['t','dimension','group','stage','configured_paths','sets_reached','sets_qualified','evaluated','passed','passed_pct','samples_full','samples_insufficient','enough_samples_pct','selection_pf','orders','post_paper','validated_base_paper'],{t:'Evaluation time',dimension:'Population',group:'Indication / group',stage:'Stage',configured_paths:'Paths / Set',sets_reached:'Sets reaching stage',sets_qualified:'Sets with a passing path',passed_pct:'Path pass %',enough_samples_pct:'Full N %',selection_pf:'Selected PF'},{t:date});
const metricFields=['group','sets','set_evaluations','enough_base_samples_pct','valid_pct','executable_pct','eff_pf','eff_orders','next8_pf','next8_orders','next50_pf','next50_orders','exec_pf','orders','net_pct','win_pct','blocks50_pf1','blocks50_min_pf','min_n'];
table('indicationsTable',S.indications||[],metricFields);table('typesTable',S.types||[],metricFields);
const configFields=['group','pack','kind','side','step','sl_ratio','price_sl_pct','trail','trail_sl','sets','set_evaluations','enough_base_samples_pct','valid_pct','executable_pct','eff_pf','next8_pf','next50_pf','exec_pf','orders','net_pct','win_pct','min_n'];table('configsTable',S.configurations||[],configFields);
table('rangesTable',[...(S.ranges||[]),...(S.tpranges||[]),...(S.tpranges_all||[])],metricFields);
table('sidesTable',S.sides||[],metricFields);table('slTable',S.sl||[],metricFields);
const strategyRows=[],strategyHourRows=[];
function walkStrategy(node,path){if(!node||typeof node!=='object')return;if(Array.isArray(node)){return}if(Array.isArray(node.hourly)){const row={strategy:path,parents:node.parents??node.n,adds:node.adds??node.raised,pf:node.pf??node.pfWith??node.exec_pf,net_pct:node.net_pct??node.netWith,max_dd_pct:node.max_dd_pct??node.ddWith,maxMult:node.maxMult,win_pct:node.win_pct,detail:node};strategyRows.push(row);for(const h of node.hourly)strategyHourRows.push({strategy:path,...h});return}for(const [k,v] of Object.entries(node)){if(path===''&&k==='per_indication')continue;walkStrategy(v,path?path+' · '+k:k)}}
walkStrategy(T,'');table('strategyTable',strategyRows,['strategy','parents','adds','pf','net_pct','max_dd_pct','maxMult','win_pct','detail']);
table('strategyHourTable',strategyHourRows,['strategy','t','fills','pf','net_pct','cumulative_pct','gain','loss'],{t:'Vienna settlement hour',pf:'Hourly PF',net_pct:'Unit net %'},{t:date});
const perRows=[];for(const [pack,rows] of Object.entries(T.per_indication||{}))for(const r of rows)perRows.push({indication:pack,...r});table('perIndicationTable',perRows,['indication','processing','kind','parents','adds','pf','net_pct','max_dd_pct']);
table('tradeTable',S.trades||[],['t_in','t_out','symbol','pack','kind','set','lane','reason','side','step','sl_ratio','trail','net_pct','volume_multiple','weighted_net_pct'],{t_in:'Entry Vienna',t_out:'Exit Vienna'},{t_in:date,t_out:date});
table('openTable',S.open_at_end||[],['t_in','t_mark','symbol','set','pack','kind','lane','side','entry','mark','mark_net_pct'],{t_in:'Entry Vienna',t_mark:'Mark Vienna'},{t_in:date,t_mark:date});
table('configTable',[{symbols:S.symbols,sets:S.sets,hours:S.hours,prehistory_hours:S.data_coverage?.prehistory_hours,start_utc:S.start_utc,end_utc:S.end_utc,stage_last_n:S.stage_last_n,stage_query:S.stage_query,validation_scope:S.validation_scope,forward_cohort_scope:S.forward_cohort_scope,gate:S.gate,config:S.config,auto_pf:S.auto_pf,data_coverage:S.data_coverage,memory_storage:S.memory_storage,runtime:S.runtime,replay_fingerprint:S.replay_fingerprint}],['symbols','sets','hours','prehistory_hours','start_utc','end_utc','stage_last_n','stage_query','validation_scope','forward_cohort_scope','gate','config','auto_pf','data_coverage','memory_storage','runtime','replay_fingerprint']);
table('signalTable',S.signal_coverage||[],['pack','signals','symbols_signaling','shadow_closes']);
const checks=Object.entries(D.checks||{}).map(([name,value])=>({name,...(typeof value==='object'&&value?value:{value})}));table('checksTable',checks,['name','status','detail']);
document.querySelectorAll('[data-filter]').forEach(input=>input.oninput=()=>{const state=TABLES.get(input.dataset.filter);if(!state)return;state.query=input.value;state.page=0;renderTable(input.dataset.filter)});
$('rawDetails').addEventListener('toggle',event=>{if(event.target.open&&!$('rawJson').textContent)$('rawJson').textContent=json({simulation:S,strategies:T,checks:D.checks})});
$('footer').textContent=`Generated ${esc(D.generated)} · Source commit ${esc(D.commit)} · branch ${esc(D.branch)}. The run is a simulation; account orders submitted: 0.`;
</script></body></html>'''


def render(payload, root):
    metadata = {"generated": dt.datetime.now(dt.timezone.utc).isoformat(),
                "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
                "branch": subprocess.check_output(["git", "branch", "--show-current"], cwd=root, text=True).strip(),
                **payload}
    raw = json.dumps(metadata, separators=(",", ":"), allow_nan=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return TEMPLATE.replace("__DATA__", raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simulation", required=True)
    parser.add_argument("--strategies")
    parser.add_argument("--checks")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    payload = build_payload(load(args.simulation), load(args.strategies), load(args.checks))
    root = Path(__file__).resolve().parents[1]
    Path(args.out).write_text(render(payload, root), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
