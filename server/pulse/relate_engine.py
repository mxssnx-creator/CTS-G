"""Causal post-Base Relate sizing, shared by Pulse and offline execution studies.

Each config Set keeps its own record. The default policy multiplies the next
order by the previous losing volume (2.5, then again on each further loss)
and returns to the base volume after a win. A wider stop uses a smaller
factor. Win and Every policies still step by 1 + ratio. Sizing never
improves unit-return PF by itself. Only confirmed owned final parents teach
this live book. Parallel policies and relations keep independent histories
and immutable entry receipts.
"""
from __future__ import annotations
from collections import deque
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from typing import Any

RANGES = ('micro', 'minimal', 'short', 'normal', 'long', 'wide')   # position_cost.TP_RANGES names
SOURCES = ('config', 'configAll', 'overall', 'symbol', 'direction', 'indication', 'strategy', 'coordination', 'range', 'step')
MAX_STACK = 8.0
# owner 2026-12-18: default is a loss run. The next order is the previous losing volume × 2.5 (not 1 + ratio),
# compounding until a win; maxStack 8 admits 2.5 then 6.25; maxSlRatio 1.25 admits the grid and the factor, not a hard half-TP block.
DEFAULT = {'id': 'relate-12', 'enabled': False, 'steps': 12, 'ratio': .2,
           'mode': 'shared', 'sources': ['config', 'symbol'], 'lastN': 250,
           'minTrades': 60, 'minPf': 1.1, 'maxStack': 8., 'maxSlRatio': 1.25, 'maxLossRun': 0,
           'trigger': 'loss', 'lossVolumeMultiplier': 2.5}
LOSS_FACTOR_FLOOR = 1.25


def finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def clean_configs(raw):
    if raw is None:
        return [dict(DEFAULT)]
    if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
        raise ValueError('Relate requires 1..12 independent policies')
    result, ids = [], set()
    for patch in raw:
        if not isinstance(patch, dict): raise ValueError('Relate policy must be an object')
        c = {**DEFAULT, **patch}
        if not isinstance(c['id'], str) or not c['id'] or len(c['id']) > 64 or c['id'] in ids:
            raise ValueError('Relate policy IDs must be unique nonempty strings')
        ids.add(c['id'])
        if not isinstance(c['enabled'], bool): raise ValueError('Relate enabled must be boolean')
        for key, lo, hi in [('steps', 2, 15), ('lastN', 10, 1000), ('minTrades', 5, 1000)]:
            x=c[key]
            if not finite(x) or x != int(x) or not lo <= x <= hi: raise ValueError('Invalid Relate '+key)
            c[key]=int(x)
        if c['minTrades'] > c['lastN']: raise ValueError('Relate minTrades exceeds lastN')
        for key, lo, hi in [('ratio', .2, 6), ('minPf', 1.000001, 100), ('maxStack', 1, MAX_STACK), ('maxSlRatio', .01, 1.25)]:
            if not finite(c[key]) or not lo <= c[key] <= hi: raise ValueError('Invalid Relate '+key)
        x=c['maxLossRun']
        if type(x) is not int or not 0 <= x <= 12: raise ValueError('Invalid Relate maxLossRun')
        if abs(c['ratio']*5-round(c['ratio']*5)) > 1e-9: raise ValueError('Relate ratios use 0.2 increments')
        if c['mode'] not in ('shared','additive'): raise ValueError('Invalid Relate mode')
        # owner 2026-11-25: 'win' = a level per winning close (a loss resets); 'every' = every subsequent order of the relation one level more, up to steps
        # owner 2026-12-18: 'loss' = a level per losing close of the relation (a win resets) -- used with `active`
        if c['trigger'] not in ('win','every','loss'): raise ValueError('Invalid Relate trigger')
        # A loss policy uses lossVolumeMultiplier (default 2.5) unless it names a ratio other than the 0.2 default and no multiplier:
        # that named ratio keeps the earlier 1+ratio ladder (saved loss receipts with an explicit ratio stay the same policy).
        # Win and Every never carry the multiplier, so their identity is unchanged.
        ratio_specified='ratio' in patch
        mult_specified='lossVolumeMultiplier' in patch
        ratio_is_default=finite(c.get('ratio')) and abs(c['ratio']-.2)<=1e-12
        if c['trigger']!='loss' or (ratio_specified and not ratio_is_default and not mult_specified):
            c.pop('lossVolumeMultiplier',None)
        else:
            if not mult_specified: c['lossVolumeMultiplier']=2.5
            m=c.get('lossVolumeMultiplier')
            if not finite(m) or not LOSS_FACTOR_FLOOR<=m<=MAX_STACK: raise ValueError('Invalid Relate lossVolumeMultiplier')
        # owner 2026-12-18 ("Relate ... with -Active option where it skips first steps (pos already losing) from optimal count 2-4"):
        # `active` k = the first k levels of a relation's run are counted but not raised (volume stays at the base); the raise starts at level
        # k + 1 with one ratio and compounds per further level, up to `steps` (which must exceed k). Absent / 0 = off (the earlier identity).
        if c.get('active'):
            x=c['active']
            if type(x) is not int or not 1<=x<=12 or x>=c['steps']: raise ValueError('Invalid Relate active')
        else:
            c.pop('active',None)
        if not isinstance(c['sources'],list) or not c['sources'] or any(s not in SOURCES for s in c['sources']):
            raise ValueError('Invalid Relate sources')
        c['sources']=[s for s in SOURCES if s in c['sources']]
        # owner 2026-12-18 ("Relate with Micro, Minimal without losing"): `ranges` = only entries of these TP ranges are raised and teach the
        # policy (absent = every range); `guard` = the policy's own raised volume must not be in deficit (a deficit pauses its raises, they are
        # followed on paper, and raising resumes once the paper raises earned the deficit back). Both absent keep the earlier identity.
        if c.get('ranges') is not None:
            rg=c['ranges']
            if not isinstance(rg,list) or not rg or any(r not in RANGES for r in rg): raise ValueError('Invalid Relate ranges')
            c['ranges']=[r for r in RANGES if r in rg]
        if 'guard' in c and not isinstance(c['guard'],bool): raise ValueError('Invalid Relate guard')
        # owner 2026-12-18 ("make Relate process with the performing ones"): `gate` = relations that must themselves qualify (their newest
        # lastN results at gatePf, default minPf, with minTrades) before any part of the policy raises; a gate relation is recorded and judged,
        # but adds volume only if it is also a source. Absent / empty = no gate (the earlier identity).
        if c.get('gate'):
            g=c['gate']
            if not isinstance(g,list) or any(x not in SOURCES for x in g): raise ValueError('Invalid Relate gate')
            c['gate']=[x for x in SOURCES if x in g]
            if c.get('gatePf') is not None and (not finite(c['gatePf']) or not 1.000001<=c['gatePf']<=100): raise ValueError('Invalid Relate gatePf')
        else:
            c.pop('gate',None);c.pop('gatePf',None)
        if 'autoLoss' in c and not isinstance(c['autoLoss'],bool):
            raise ValueError('Invalid Relate autoLoss')
        if c.get('autoLoss'):
            if (c['trigger']!='loss' or c['sources']!=['config'] or c.get('gate') or c.get('guard')
                    or c['minTrades']<200 or not 1<=c['maxLossRun']<=5
                    or c.get('active',0)>=c['maxLossRun']):
                raise ValueError('Auto loss requires exact config, 200+ samples, 1..5 losses and fewer skipped levels')
        else:
            c.pop('autoLoss',None)
        result.append(c)
    return result


def policy_key(c):
    # maxLossRun 0 (off) is hashed as absent: every policy and saved receipt from before the key existed keeps its identity
    if not c.get('maxLossRun'): c={k:v for k,v in c.items() if k!='maxLossRun'}
    if c.get('trigger','win')=='win': c={k:v for k,v in c.items() if k!='trigger'}   # the earlier rule keeps its identity
    if c.get('ranges') is None: c={k:v for k,v in c.items() if k!='ranges'}
    if not c.get('guard'): c={k:v for k,v in c.items() if k!='guard'}
    if not c.get('active'): c={k:v for k,v in c.items() if k!='active'}
    if not c.get('gate'): c={k:v for k,v in c.items() if k not in ('gate','gatePf')}
    elif c.get('gatePf') is None: c={k:v for k,v in c.items() if k!='gatePf'}
    return c['id']+':'+hashlib.sha256(json.dumps(c,sort_keys=True,separators=(',',':')).encode()).hexdigest()[:20]


def identity_keys(x):
    required=('config','symbol','side','indication','strategy','coordination','range','lane')
    if not all(isinstance(x.get(k),str) and x[k] for k in required): raise ValueError('Incomplete Relate lane identity')
    # Broader relations are intentional sizing contexts, never substitutes for exact config qualification.
    lane=x['lane']
    return {
        'config': json.dumps([x[k] for k in required],separators=(',',':')),
        # owner 2026-11-25: the same Set (config id, side, lane) over ALL symbols: the config-wide scope ("use own configs scope")
        'configAll': json.dumps(['configAll',x['config'],x['side'],lane],separators=(',',':')),
        'overall': json.dumps(['overall',lane]),
        'symbol': json.dumps([x['symbol'],x['side'],lane]),
        'direction': json.dumps([x['side'],lane]),
        'indication': json.dumps([x['indication'],x['side'],lane]),
        'strategy': json.dumps([x['strategy'],x['side'],lane]),
        'coordination': json.dumps([x['coordination'],x['side'],lane]),
        'range': json.dumps([x['range'],x['side'],lane]),
        # owner 2026-11-25: the TP step (any pack) per direction and lane; an identity without a step reads as 'none'
        'step': json.dumps(['step',str(x.get('step','none')),x['side'],lane]),
    }


def scope_key(c, source, keys, identity):
    if c.get('autoLoss'):
        return 'config:' + json.dumps([keys['config'], identity.get('set'), identity.get('step')], separators=(',', ':'))
    return source + ':' + keys[source]


def observed(c):
    """The relations a policy records: its sources and its gate relations, in SOURCES order."""
    want=set(c['sources'])|set(c.get('gate') or ())
    return [x for x in SOURCES if x in want]


def stats(values):
    if not values: return {'n':0,'pf':None,'state':'empty','unknown':0,'gain':0.,'loss':0.,'lossRun':0}
    unknown=sum(not finite(v) for v in values)
    if unknown: return {'n':len(values),'pf':None,'state':'unknown','unknown':unknown,'gain':None,'loss':None,'lossRun':0}
    try:
        gp=math.fsum(v for v in values if v>0);gl=-math.fsum(v for v in values if v<0)
        pf=gp/gl if gl>0 else None
        if not math.isfinite(gp) or not math.isfinite(gl) or (pf is not None and not math.isfinite(pf)): raise OverflowError()
    except OverflowError:
        return {'n':len(values),'pf':None,'state':'unknown','unknown':len(values),'gain':None,'loss':None,'lossRun':0}
    run=cur=0   # the longest losing streak inside the window
    for v in values:
        cur=cur+1 if v<0 else 0
        run=max(run,cur)
    state='finite' if gl>0 else 'no-loss' if gp>0 else 'flat'
    return {'n':len(values),'pf':pf,'state':state,'unknown':0,'gain':gp,'loss':gl,'lossRun':run}


def qualifies(s,c):
    cap=c.get('maxLossRun') or 0   # owner 2026-11-25: the longest losing streak inside the last-N window may not exceed `cap` (0 = off)
    if cap and s.get('lossRun',0)>cap: return False
    return s['n']>=c['minTrades'] and not s['unknown'] and (s['state']=='no-loss' or (s['pf'] is not None and s['pf']>=c['minPf']))


def loss_decision(rows, c, sl, tp, eligible, base, cap):
    """Use only the entry-time loss count saved with each settled parent.
    The fourth column is an observed opportunity in this policy, including
    unraised warm-up trades. Never infer earlier entry context from exit order.
    """
    window = stats([r[1] for r in rows])
    run = 0
    for row in reversed(rows):
        if not finite(row[1]) or row[1] >= 0:
            break
        run += 1
    skip = c.get('active', 0)
    limit = min(c['steps'], c['maxLossRun'])
    level = min(run, limit) if eligible and run <= c['maxLossRun'] else 0
    evidence = stats([r[1] for r in rows if skip < r[3] <= limit])
    window.update(currentLossRun=run, afterLoss=evidence, effectiveRatio=0.)
    # Require both a profitable Set and independent evidence for its
    # after-loss entries. Unverified exits invalidate the complete window.
    if (level <= skip or not qualifies(window, c)
            or not qualifies(evidence, {**c, 'minTrades': 20})):
        return level, 0., window
    # Scale the configured increment down for wider stops. The historical
    # edge discounts the size and can never increase the configured ratio.
    edge = 1. if evidence['state']=='no-loss' else 1. - 1./evidence['pf']
    ratio = c['ratio'] * min(1., .5 * tp / sl) * edge
    window['effectiveRatio'] = ratio
    extra = max(0., min(cap, base * (1. + ratio * (level - skip))) - base)
    return level, extra, window


def stop_within_ratio(sl,tp,ratio):
    # Effective price distances, after costs/minimum-distance and tick rounding. No stop tightening or TP invention.
    return finite(sl) and finite(tp) and finite(ratio) and sl>0 and tp>0 and sl<=tp*ratio+1e-12


def loss_volume_factor(c, sl, tp, pre):
    """Step for a loss policy that carries lossVolumeMultiplier.

    None keeps the 1+ratio ladder. 0 stays at the base: the record before this losing run already holds a
    streak longer than one target can repay (max(1, floor(tp/sl))). Otherwise N = min(multiplier, max(1.25, tp/sl)).
    A stop at least 2.5× inside the target keeps the full multiplier. A stop as wide as the target uses 1.25,
    so a qualified loss still changes size instead of being rounded back to 1.
    """
    mult=c.get('lossVolumeMultiplier')
    if not mult or c.get('trigger')!='loss': return None
    if not (finite(sl) and finite(tp) and sl>0 and tp>0):
        cover=1.
    else:
        cover=tp/sl
    limit=max(1, int(cover)) if math.isfinite(cover) and cover>0 else 1
    if int(pre.get('lossRun') or 0)>limit: return 0.
    return min(float(mult), MAX_STACK, max(LOSS_FACTOR_FLOOR, cover if math.isfinite(cover) else LOSS_FACTOR_FLOOR))


def receipt_parts(receipt):
    """Validate the complete immutable receipt before mutating any relation."""
    if not isinstance(receipt,dict): raise ValueError('Invalid Relate receipt')
    keys=identity_keys(receipt.get('identity',{}))
    if not finite(receipt.get('at')) or not isinstance(receipt.get('qualified'),bool): raise ValueError('Invalid Relate receipt clock')
    base,total=receipt.get('base'),receipt.get('total')
    if not finite(base) or not finite(total) or not 0<base<=total<=MAX_STACK: raise ValueError('Invalid Relate funded total')
    policies=receipt.get('policies')
    if not isinstance(policies,dict) or len(policies)>12: raise ValueError('Invalid Relate receipt policies')
    updates=[];extra=0.
    for pk,p in policies.items():
        c=clean_configs([p['policy']])[0]
        if pk!=policy_key(c) or set(p['parts'])!=set(observed(c)): raise ValueError('Relate receipt policy changed')
        for source in observed(c):
            part=p['parts'][source];volume=part.get('volume');level=part.get('level');addition=part.get('extra')
            if not finite(volume) or not 0<volume<=MAX_STACK or not finite(addition) or addition<0 or abs(volume-base-addition)>1e-9:
                raise ValueError('Invalid Relate funded portion')
            if type(level) is not int or not 0<=level<=c['steps']: raise ValueError('Invalid Relate level')
            # A legacy pre-run gate needs its full N closes plus the live run.
            keep = c['lastN'] + (15 if c['trigger']=='loss' and not c.get('autoLoss') else 0)
            extra+=addition;updates.append((pk,scope_key(c, source, keys, receipt['identity']),volume,level,keep))
    if abs(base+extra-total)>1e-9: raise ValueError('Relate funded portions do not reconcile')
    return updates


def validate_saved(saved):
    if not isinstance(saved,dict) or saved.get('version')!=1: raise ValueError('Unverified Relate state version')
    books,seen,pending=saved['books'],saved['seen'],saved.get('pending',{})
    if not all(isinstance(x,dict) for x in (books,seen,pending)): raise ValueError('Invalid Relate state maps')
    if type(saved['closed']) is not int or saved['closed']!=len(seen): raise ValueError('Invalid Relate close count')
    if any(not isinstance(k,str) or not k or not finite(t) for k,t in seen.items()): raise ValueError('Invalid Relate close identity')
    for pk,book in books.items():
        if not isinstance(pk,str) or not isinstance(book,dict): raise ValueError('Invalid Relate policy book')
        for key,state in book.items():
            if not isinstance(key,str) or not isinstance(state,dict) or not isinstance(state.get('rows'),list): raise ValueError('Invalid Relate relation')
            rows=state['rows'];previous=-math.inf
            if len(rows)>1015: raise ValueError('Relate history exceeds capacity')
            for row in rows:
                if not isinstance(row,list) or len(row)!=4: raise ValueError('Invalid Relate history row')
                at,r,volume,level=row
                if not finite(at) or at<previous or (r is not None and not finite(r)) or not finite(volume) or not 0<volume<=MAX_STACK or type(level) is not int or not 0<=level<=15:
                    raise ValueError('Invalid Relate history values')
                previous=at
    for cid,intent in pending.items():
        if not isinstance(cid,str) or not cid or not isinstance(intent,dict) or not finite(intent.get('originQty')) or intent['originQty']<=0 or not isinstance(intent.get('protection'),dict): raise ValueError('Invalid Relate pending entry')
        receipt_parts(intent['receipt'])


class RelateBook:
    def __init__(self, configs=None, path=None):
        self.configs=clean_configs(configs);self.path=path;self.books={};self.seen={};self.pending={};self.error='';self.closed=0
        self.guard={}   # policy key -> {'real': net of its funded raises, 'paper': net of the raises it withheld while in deficit}
        if path and os.path.exists(path):
            try:
                with open(path) as f: saved=json.load(f)
                validate_saved(saved)
                self.books=saved['books'];self.seen=saved['seen'];self.closed=saved['closed']
                self.pending=saved.get('pending',{})
                guard=saved.get('guard',{})
                if not isinstance(guard,dict) or any(not isinstance(g,dict) or not finite(g.get('real')) or not finite(g.get('paper')) for g in guard.values()):
                    raise ValueError('Invalid Relate guard ledger')
                self.guard=guard
                if len(self.seen)>100000: self.error='Relate audit capacity reached; new raises disabled'
            except Exception as e:
                self.error='Relate state unavailable: '+type(e).__name__

    def configure(self, configs):
        self.configs=clean_configs(configs)

    def decide(self, identity, now, sl, tp, *, qualified=False, base=1., total_cap=MAX_STACK, core_qualified=False):
        if not finite(now) or not finite(base) or base<=0 or not finite(total_cap) or total_cap<=0:
            raise ValueError('Invalid Relate decision inputs')
        keys=identity_keys(identity);cap=min(MAX_STACK,total_cap);base=min(base,cap)
        receipt={'identity':dict(identity),'at':now,'base':base,'total':base,'policies':{},'qualified':qualified is True}
        if not qualified or self.error: return receipt
        requests=[]
        for c in self.configs:
            if not c['enabled']: continue
            if c.get('ranges') is not None and identity.get('range') not in c['ranges']: continue
            pk=policy_key(c);book=self.books.get(pk,{})
            parts={};diagnostics={};local_cap=min(cap,c['maxStack']);eligible=stop_within_ratio(sl,tp,c['maxSlRatio'])
            gate_ok=True
            if c.get('gate'):
                gc={**c,'minPf':c.get('gatePf') or c['minPf']}
                for source in c['gate']:
                    rows=[r for r in book.get(source+':'+keys[source],{}).get('rows',[]) if r[0]<now][-c['lastN']:]
                    gs=stats([r[1] for r in rows if r[1] is not None][-c['lastN']:]);diagnostics['gate:'+source]=gs
                    gate_ok=gate_ok and qualifies(gs,gc)
                    if source not in c['sources']: parts[source]={'level':0,'extra':0.}
            for source in c['sources']:
                state=book.get(scope_key(c, source, keys, identity),{})
                rows=[r for r in state.get('rows',[]) if r[0]<now][-c['lastN']:]
                if c.get('autoLoss'):
                    level, extra, diagnostics[source] = loss_decision(rows, c, sl, tp, eligible, base, local_cap)
                    diagnostics[source]['coreQualified'] = core_qualified is True
                    parts[source] = {'level':level, 'extra':extra if core_qualified is True else 0.}
                    continue
                s=stats([r[1] for r in rows if r[1] is not None][-c['lastN']:]);diagnostics[source]=s
                run = 0
                if c.get('trigger')=='loss':
                    # trigger 'loss': the relation is qualified on its record BEFORE the current losing run (the run itself is what raises)
                    allr=[r for r in state.get('rows',[]) if r[0]<now and r[1] is not None];run=0
                    while run<len(allr) and allr[-1-run][1]<0: run+=1
                    s=stats([r[1] for r in allr[:len(allr)-run]][-c['lastN']:]);diagnostics[source]=s   # unscored closes (downtime, unverified) teach nothing: they no longer poison the window as 'unknown'
                prev=rows[-1] if rows else None
                known=prev and len(prev)>=4 and finite(prev[2]) and prev[2]>0 and isinstance(prev[3],int)
                trig=c.get('trigger','win')
                won=trig=='every' or (known and prev[1] is not None and (prev[1]<0 if trig=='loss' else prev[1]>0))
                # Pre-run PF may qualify the setup, but cannot erase the
                # current losing streak from the risk limit.
                within_run = not c.get('maxLossRun') or run <= c['maxLossRun']
                diagnostics[source]['currentLossRun'] = run if trig=='loss' else None
                level=min(c['steps'],prev[3]+1) if gate_ok and eligible and within_run and qualifies(s,c) and known and won else 0
                factor=loss_volume_factor(c,sl,tp,s) if trig=='loss' else None
                if factor==0.:
                    level=0   # the pre-run streak is longer than this stop can repay: do not raise this candidate
                elif factor is None:
                    factor=1+c['ratio']
                skip=c.get('active') or 0
                if not level:
                    vol=base
                elif not skip:
                    # previous losing (or, on win/every, previous stepped) volume × the factor, until steps then hold
                    vol=min(local_cap,prev[2]*factor if prev[3]<c['steps'] else prev[2])
                elif level>skip:
                    # the first raised level starts from the base (levels 1..skip were counted at the base); later ones compound
                    vol=min(local_cap,base*factor if prev[3]<=skip else (prev[2]*factor if prev[3]<c['steps'] else prev[2]))
                else:
                    vol=base
                parts[source]={'level':level,'extra':max(0.,vol-base)}
            active=[p for p in parts.values() if p['extra']>0]
            divisor=max(1,len(active)) if c['mode']=='shared' else 1
            for p in parts.values(): p['extra']/=divisor
            wanted=sum(p['extra'] for p in parts.values());room=max(0.,local_cap-base)
            scale=min(1.,room/wanted) if wanted else 0.
            for p in parts.values(): p['extra']*=scale
            requested=sum(p['extra'] for p in parts.values())
            held=0.
            if c.get('guard') and self.guard_engaged(pk) and requested>0:
                held=requested;requested=0.
                for p in parts.values(): p['extra']=0.;p['level']=0
            receipt['policies'][pk]={'id':c['id'],'policy':c,'parts':parts,'stats':diagnostics,'stopEligible':eligible,'gateOk':gate_ok}
            if held: receipt['policies'][pk]['paperExtra']=held
            requests.append(requested)
        extra=sum(requests);factor=min(1.,max(0.,cap-base)/extra) if extra else 0.
        for p in receipt['policies'].values():
            for part in p['parts'].values():
                part['extra']*=factor;part['volume']=base+part['extra']
        receipt['total']=min(cap,base+extra*factor)
        return receipt

    def guard_engaged(self, pk):
        g=self.guard.get(pk)
        return bool(g) and g['real']<-1e-12 and g['paper']<-g['real']

    def _guard_close(self, receipt, r):
        if r is None: return
        for pk,p in receipt['policies'].items():
            if not p['policy'].get('guard'): continue
            g=self.guard.setdefault(pk,{'real':0.,'paper':0.})
            g['real']+=math.fsum(part['extra'] for part in p['parts'].values())*r
            g['paper']+=float(p.get('paperExtra',0.))*r
            if g['real']>=-1e-12 or g['paper']>=-g['real']:
                g['real']=0. if g['real']<0 else g['real'];g['paper']=0.

    @staticmethod
    def resized(receipt, actual_total):
        """Capture venue-rounded/clipped effective portions, never a requested but unfunded raise."""
        r=json.loads(json.dumps(receipt,allow_nan=False));base=r['base'];wanted=r['total']-base
        if not finite(actual_total) or actual_total<=0: raise ValueError('Invalid funded Relate volume')
        if actual_total>r['total']+1e-9: raise ValueError('Venue sizing exceeded Relate request')
        actual_base=min(base,actual_total);extra=max(0.,actual_total-actual_base)
        for p in r['policies'].values():
            for part in p['parts'].values():
                part['extra']=part['extra']*extra/wanted if wanted>0 else 0.
                part['volume']=actual_base+part['extra']
        r['base']=actual_base;r['total']=actual_total
        return r

    def close(self, receipt, parent_id, at, unit_return, *, accepted=False, final=False):
        if accepted is not True or final is not True or not parent_id or not receipt.get('qualified') or not receipt.get('policies'): return False
        if not finite(at) or at<receipt['at']: raise ValueError('Relate close precedes entry')
        event=str(parent_id)
        if event in self.seen: return False
        updates=receipt_parts(receipt)
        r=float(unit_return) if finite(unit_return) else None
        for pk,key,volume,level,last_n in updates:
            book=self.books.setdefault(pk,{})
            state=book.setdefault(key,{'rows':[]});rows=state['rows']
            rows.append([at,r,volume,level])
            rows.sort(key=lambda x:x[0]);del rows[:-last_n]
        self._guard_close(receipt,r)
        self.seen[event]=at;self.closed+=1
        # Never prune deduplication evidence and then re-admit an old parent as a new observation.
        if len(self.seen)>100000:
            self.error='Relate audit capacity reached; new raises disabled'
        self.save();return True

    def reserve(self, client_id, receipt, origin_qty, protection):
        if not client_id or not finite(origin_qty) or origin_qty<=0: raise ValueError('Invalid Relate entry intent')
        receipt_parts(receipt)
        if not isinstance(protection,dict): raise ValueError('Invalid Relate protection')
        self.pending[client_id]=json.loads(json.dumps({'receipt':receipt,'originQty':origin_qty,'protection':protection},allow_nan=False))
        self.save()

    def release(self, client_id):
        if client_id in self.pending:
            del self.pending[client_id]
            self.save()

    def save(self):
        if not self.path: return
        try:
            tmp=self.path+'.tmp'
            with open(tmp,'w') as f: json.dump({'version':1,'books':self.books,'seen':self.seen,'pending':self.pending,'closed':self.closed,'guard':self.guard},f,allow_nan=False)
            os.replace(tmp,self.path)
        except Exception:
            self.error='Relate persistence failed; new raises disabled'
            raise

    def snapshot(self):
        return {'configs':self.configs,'closedParents':self.closed,'guard':self.guard,'pendingEntries':len(self.pending),'relations':sum(len(b) for b in self.books.values()),
                'observations':sum(len(v['rows']) for b in self.books.values() for v in b.values()),'error':self.error,
                'basis':'confirmed owned parent unit returns; sizing portions tracked separately'}
