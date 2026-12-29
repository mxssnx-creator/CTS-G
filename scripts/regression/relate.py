"""Independent Relate policy, causal lane, persistence, and bounded sizing checks."""
import math
import json
import os
import tempfile
from copy import deepcopy
import common
from relate_engine import RelateBook, clean_configs, policy_key, stop_within_ratio, stats

ID={'config':'micro:trend:tp6:sl.5','symbol':'BTC-USDT','side':'LONG','indication':'trend:major1:minor2',
    'strategy':'base','coordination':'main-real','range':'micro','lane':'pos'}

def config(**patch):
    return {'id':'test','enabled':True,'steps':12,'ratio':.2,'mode':'shared','sources':['config'],
            'lastN':60,'minTrades':60,'minPf':1.05,'maxStack':8.,'maxSlRatio':.5,'trigger':'win',**patch}

def warm(book,identity=ID,n=60,ret=.01):
    for i in range(n):
        d=book.decide(identity,i*2,.003,.01,qualified=True)
        book.close(d,str(identity)+str(i),i*2+1,ret,accepted=True,final=True)

def progression_twelve_steps():
    b=RelateBook([config()]);warm(b)
    levels=[];sizes=[]
    for i in range(15):
        d=b.decide(ID,200+i*2,.003,.01,qualified=True)
        p=next(iter(d['policies'].values()))['parts']['config']
        levels.append(p['level']);sizes.append(d['total'])
        b.close(d,'progress'+str(i),201+i*2,.01,accepted=True,final=True)
    want=[min(12,i+1) for i in range(15)]
    reset=b.decide(ID,240,.003,.01,qualified=True)
    b.close(reset,'loss',241,-.001,accepted=True,final=True)
    d=b.decide(ID,242,.003,.01,qualified=True)
    return levels==want and sizes==sorted(sizes) and max(sizes)<=8 and d['total']==1, f'levels={levels}; capped={max(sizes)}; loss reset={d["total"]}'

def independent_contexts():
    b=RelateBook([config()]);warm(b)
    changed=[]
    for key in ID:
        x={**ID,key:ID[key]+'-other'}
        changed.append(b.decide(x,200,.003,.01,qualified=True)['total'])
    qualified=b.decide(ID,200,.003,.01,qualified=True)['total']
    rejected=b.decide(ID,200,.003,.01,qualified=False)['total']
    return all(v==1 for v in changed) and qualified>1 and rejected==1, f'isolated={len(changed)}; own={qualified}; unqualified={rejected}'

def stop_and_cost_floor():
    b=RelateBook([config()]);warm(b)
    cases=[(.005,.01,1.2),(.005001,.01,1),(.0021,.002,1),(0,.01,1),(.002,0,1),(float('nan'),.01,1)]
    got=[b.decide(ID,200,sl,tp,qualified=True)['total'] for sl,tp,_ in cases]
    return all(abs(g-w)<1e-10 for g,(_,_,w) in zip(got,cases)), str(got)

def partials_unknown_duplicates():
    b=RelateBook([config()]);warm(b,n=59)
    d=b.decide(ID,200,.003,.01,qualified=True)
    a=b.close(d,'parent',201,.01,accepted=True,final=False)
    b.close(d,'rejected',201,.01,accepted=False,final=True)
    mid=b.closed
    accepted=b.close(d,'parent',202,None,accepted=True,final=True)
    duplicate=b.close(d,'parent',203,.99,accepted=True,final=True)
    d2=b.decide(ID,204,.003,.01,qualified=True)
    s=next(iter(d2['policies'].values()))['stats']['config']
    return not a and mid==59 and accepted and not duplicate and b.closed==60 and s['unknown']==0 and s['n']==59 and d2['total']==1, str(s)

def future_and_policy_edit():
    b=RelateBook([config()]);warm(b)
    now=b.decide(ID,30,.003,.01,qualified=True)['total']
    old=b.decide(ID,200,.003,.01,qualified=True)
    b.configure([config(ratio=.4)])
    b.close(old,'old-receipt',201,.01,accepted=True,final=True)
    new=b.decide(ID,202,.003,.01,qualified=True)['total']
    return now==1 and old['total']>1 and new==1, f'future excluded={now}; immutable old={old["total"]}; new policy cold={new}'

def parallel_shared_additive_cap():
    cfgs=[config(id='shared',sources=['config','symbol'],maxStack=2),config(id='additive',mode='additive',sources=['config','symbol'],maxStack=2)]
    b=RelateBook(cfgs);warm(b)
    d=b.decide(ID,200,.003,.01,qualified=True,total_cap=1.3)
    extra=sum(p['extra'] for c in d['policies'].values() for p in c['parts'].values())
    scaled=b.resized(d,1.1)
    actual=sum(p['extra'] for c in scaled['policies'].values() for p in c['parts'].values())
    return abs(d['total']-1.3)<1e-10 and abs(extra-.3)<1e-10 and abs(actual-.1)<1e-10 and len(d['policies'])==2, f'requested={d["total"]}; applied extra={actual}; independent policies={len(d["policies"])}'

def persistence_and_loss_basis():
    with tempfile.TemporaryDirectory() as td:
        p=os.path.join(td,'relate.json');b=RelateBook([config()],p);warm(b)
        d=b.decide(ID,200,.003,.01,qualified=True)
        b.close(d,'tiny-loss',201,-1e-18,accepted=True,final=True)
        b2=RelateBook([config()],p);result=b2.decide(ID,202,.003,.01,qualified=True)
        v=next(iter(result['policies'].values()))['stats']['config']
        return not b2.error and b2.closed==61 and result['total']==1 and v['loss']>0 and not b2.close(d,'tiny-loss',203,.1,accepted=True,final=True), str(v)

def config_bounds():
    bad=[{'ratio':.3},{'steps':16},{'minPf':1},{'maxSlRatio':1.2501},{'lastN':9},{'minTrades':4},{'minTrades':61,'lastN':60},{'maxStack':9},{'sources':['unknown']},{'id':''}]
    n=0
    for patch in bad:
        try:clean_configs([config(**patch)])
        except ValueError:n+=1
    return n==len(bad),f'refused={n}/{len(bad)}'

def config_wide_source_pools_symbols():
    """Owner 2026-11-25: source `configAll` is the same Set (config id, side, lane) over ALL symbols. Ten closes spread over two symbols qualify it, while the per-symbol
    `config` source of either symbol (5 closes each) does not reach minTrades 10."""
    cfg=config(sources=['config','configAll'],lastN=20,minTrades=10,minPf=1.05,maxStack=2.)
    b=RelateBook([cfg]);a=dict(ID);c=dict(ID,symbol='ETH-USDT')
    for i in range(10):
        ident=a if i%2==0 else c
        d=b.decide(ident,i*2,.003,.01,qualified=True)
        b.close(d,'w%d'%i,i*2+1,.01,accepted=True,final=True)
    d=b.decide(a,100,.003,.01,qualified=True);parts=next(iter(d['policies'].values()))['parts']
    only=RelateBook([config(sources=['config'],lastN=20,minTrades=10)])
    for i in range(10):
        ident=a if i%2==0 else c
        e=only.decide(ident,i*2,.003,.01,qualified=True);only.close(e,'o%d'%i,i*2+1,.01,accepted=True,final=True)
    e=only.decide(a,100,.003,.01,qualified=True)
    return parts['configAll']['level']>0 and parts['config']['level']==0 and e['total']==1.,f"configAll level {parts['configAll']['level']}, per-symbol config level {parts['config']['level']}, config-only total {e['total']}"

def lowered_minimum_and_stop_ceiling():
    """minTrades 10 qualifies at 10 closes and not at 9; maxSlRatio 1.25 admits a stop of 1.2 x TP and refuses 1.3 x TP."""
    def run(n,sl):
        b=RelateBook([config(sources=['config'],lastN=20,minTrades=10,maxSlRatio=1.25)]);warm(b,n=n)
        d=b.decide(ID,500,sl,.01,qualified=True);return next(iter(d['policies'].values()))['parts']['config']['level']
    ok10,ok9=run(10,.003),run(9,.003)
    near,far=run(10,.012),run(10,.013)
    return ok10>0 and ok9==0 and near>0 and far==0,f'level at 10 closes {ok10}, at 9 {ok9}; stop 1.2 x TP {near}, 1.3 x TP {far}'

def default_policy_is_unchanged_by_the_new_source():
    """A policy without configAll builds the same receipt parts and keys as before the source existed."""
    b=RelateBook([config()]);warm(b);d=b.decide(ID,200,.003,.01,qualified=True)
    p=next(iter(d['policies'].values()))
    return set(p['parts'])=={'config'} and p['parts']['config']['level']==1 and d['total']>1,f"sources {sorted(p['parts'])}, level {p['parts']['config']['level']}, total {d['total']}"

def step_relation_pools_symbols_and_packs():
    """Owner 2026-11-25: source `step` is the TP step (any pack, any symbol) per direction and lane. Closes of two different Sets of one step qualify it for a third Set of
    that step; another step or direction stays unqualified; an identity without a step reads as 'none'."""
    cfg=config(sources=['step'],lastN=20,minTrades=10,minPf=1.05,maxStack=2.)
    b=RelateBook([cfg]);s1=dict(ID,step=6);s2=dict(ID,config='other:set',symbol='ETH-USDT',step=6)
    for i in range(10):
        ident=s1 if i%2==0 else s2
        d=b.decide(ident,i*2,.003,.01,qualified=True);b.close(d,'s%d'%i,i*2+1,.01,accepted=True,final=True)
    lvl=lambda ident:next(iter(b.decide(ident,100,.003,.01,qualified=True)['policies'].values()))['parts']['step']['level']
    third=lvl(dict(ID,config='third:set',symbol='SOL-USDT',step=6));other=lvl(dict(ID,step=7));short=lvl(dict(ID,side='SHORT',step=6));none=lvl(dict(ID))
    return third>0 and other==0 and short==0 and none==0,f'same step other Set {third}, other step {other}, other direction {short}, no step {none}'

def unscored_closes_do_not_block_qualification():
    # owner 2026-11-27: downtime / unverified closes carry no return; they used to turn a whole relation 'unknown' and so never qualify.
    b=RelateBook([config(minTrades=20,minPf=1.1,maxLossRun=0,trigger='every')])
    for i in range(44):
        d=b.decide(ID,i*2,.003,.01,qualified=True)
        b.close(d,'u%d'%i,i*2+1,None if i%2 else .01,accepted=True,final=True)
    d=b.decide(ID,100,.003,.01,qualified=True)
    p=next(iter(d['policies'].values()))['parts']['config']
    return p['level']>0 and d['total']>1, str(p)

def loss_in_a_row_cap():
    """maxLossRun k: a source qualifies only while the longest losing streak inside its last-N window is at most k (0 = off). 30 wins, 3 losses in a row, then 6 wins:
    k=3 qualifies, k=2 does not, off qualifies."""
    def level(k):
        b=RelateBook([config(maxLossRun=k,lastN=60,minTrades=10,minPf=1.01)])
        seq=[.02]*30+[-.001]*3+[.02]*6
        for i,r in enumerate(seq):
            d=b.decide(ID,i*2,.003,.01,qualified=True);b.close(d,'g%d'%i,i*2+1,r,accepted=True,final=True)
        return next(iter(b.decide(ID,300,.003,.01,qualified=True)['policies'].values()))['parts']['config']['level']
    st=stats([.1,-.1,-.1,.1,-.1,-.1,-.1,.1])
    return level(3)>0 and level(2)==0 and level(0)>0 and level(12)>0 and st['lossRun']==3,f'k=3 {level(3)}, k=2 {level(2)}, off {level(0)}, k=12 {level(12)}, longest streak of the sample {st["lossRun"]}'

def default_policy_identity_is_unchanged():
    """A policy with maxLossRun 0 hashes exactly like one from before the key existed, so saved receipts and pending intents stay valid; maxLossRun > 0 is a different policy."""
    import hashlib
    c=clean_configs([config()])[0];old={k:v for k,v in c.items() if k not in ('maxLossRun','trigger')}   # neither key existed before; 0 / 'win' hash as absent
    want=c['id']+':'+hashlib.sha256(json.dumps(old,sort_keys=True,separators=(',',':')).encode()).hexdigest()[:20]
    d=clean_configs([config(maxLossRun=2)])[0]
    return policy_key(c)==want and policy_key(d)!=want and c['maxLossRun']==0,f'default {policy_key(c)==want}, loss-run policy differs {policy_key(d)!=want}'

CHECKS=[('relate.unscored-closes-do-not-block-qualification',unscored_closes_do_not_block_qualification),('relate.step-relation-pools-symbols-and-packs',step_relation_pools_symbols_and_packs),('relate.loss-in-a-row-cap',loss_in_a_row_cap),('relate.default-policy-identity-unchanged',default_policy_identity_is_unchanged),
 ('relate.config-wide-source-pools-symbols',config_wide_source_pools_symbols),('relate.lowered-minimum-and-stop-ceiling',lowered_minimum_and_stop_ceiling),('relate.default-policy-unchanged-by-the-new-source',default_policy_is_unchanged_by_the_new_source),
 ('relate.twelve-step-growth-loss-reset',progression_twelve_steps),('relate.exact-context-isolation',independent_contexts),
 ('relate.effective-stop-cost-floor-half-target',stop_and_cost_floor),('relate.parent-partials-unknown-idempotence',partials_unknown_duplicates),
 ('relate.future-exclusion-immutable-policy',future_and_policy_edit),('relate.parallel-portions-total-cap',parallel_shared_additive_cap),
 ('relate.restart-tiny-loss-preservation',persistence_and_loss_basis),('relate.settings-boundaries',config_bounds)]

def native_entry_close_and_recovery():
    from unittest.mock import patch
    import lanes
    import pulse_trader as pt
    from position_cost import tp_range_of
    b=lanes._book(setMinStep=7,setStepMax=7,setSlRatios=[.25],exitIgnoreTp=False)
    st=next(s for s in b.by_idx if s.pack=='indications' and s.kind=='base')
    ident={'config':st.id,'symbol':lanes.SYM,'side':'LONG','indication':st.pack+':'+st.tf,
           'strategy':st.kind,'coordination':'Main-Real','range':tp_range_of(b.step_bucket(st)),'lane':'pos','step':str(b.step_bucket(st))}
    rb=RelateBook([config(sources=['step'])]);warm(rb,ident)
    rb.configure=lambda _:None
    bars=lanes._scenario_bars('tp',1)
    with patch.object(pt,'RelateBook',lambda *a,**kw:rb):
        _,close,_=lanes.live(b,st,bars,5,1)
    p=lanes.live.pulse
    if not close or not p.closed:return False,'native position did not settle'
    row=p.closed[-1];receipt=row.relate_receipt
    ok=bool(receipt) and receipt['identity']['step']==ident['step'] and receipt['total']>receipt['base'] and rb.closed==61 and not rb.pending
    return ok,f'native close={close}; TP step={receipt.get("identity", {}).get("step")}; volume={receipt.get("total")}; closed parents={rb.closed}; pending={len(rb.pending)}'


def persisted_intent_never_becomes_a_fill():
    with tempfile.TemporaryDirectory() as td:
        p=os.path.join(td,'state.json');b=RelateBook([config()],p);warm(b)
        d=b.decide(ID,200,.003,.01,qualified=True)
        b.reserve('pending',d,.1,{'sl':.003,'tp':.01,'setId':ID['config'],'lane':ID['lane']})
        loaded=RelateBook([config()],p)
        ok=loaded.closed==60 and loaded.pending['pending']['receipt']==d
        loaded.release('pending')
        return ok and not RelateBook([config()],p).pending,'pending ownership persists without inventing a close'

CHECKS += [('relate.native-entry-and-final-close',native_entry_close_and_recovery),('relate.pending-intent-restart',persisted_intent_never_becomes_a_fill)]


def study_uses_effective_distances():
    from relate_study import run

    rows = [dict(t_in=i, t_out=i, symbol='BTC-USDT', side=1, set='tp1', step=1, net_pct=.1, sl_ratio=1.0)
            for i in range(10)]
    policy = config(sources=['step'], trigger='every', minTrades=5, lastN=10, maxSlRatio=1.25)
    nominal = run(rows, policy)
    effective = run([dict(row, sl_distance_pct=.4, tp_distance_pct=.2) for row in rows], policy)
    ok = nominal[:5] == [1.0] * 5 and nominal[5] > 1.0 and effective == [1.0] * 10
    return ok, f'legacy ratio 1.0 can raise to {max(nominal):.2f}; effective ratio 2.0 stays at {max(effective):.2f}'


CHECKS.append(('relate.study-effective-stop-ratio-restricts-raises', study_uses_effective_distances))


def overflow_and_same_time():
    assert stats([1e308,1e308])['state']=='unknown'
    assert stats([1e308,-1e-300])['state']=='unknown'
    b=RelateBook([config()]);warm(b,n=59)
    d=b.decide(ID,200,.003,.01,qualified=True)
    b.close(d,'same-clock',201,.01,accepted=True,final=True)
    assert b.decide(ID,201,.003,.01,qualified=True)['total']==1
    assert b.decide(ID,202,.003,.01,qualified=True)['total']>1
    return True,'overflow fails closed; same-time close is not prior evidence'
CHECKS.append(('relate.numeric-overflow-and-clock',overflow_and_same_time))


def corrupt_state_and_atomic_receipts():
    configs=[config(id='a'),config(id='b')]
    b=RelateBook(configs);warm(b)
    receipt=b.decide(ID,200,.003,.01,qualified=True)
    changed=deepcopy(receipt);list(changed['policies'].values())[-1]['parts']['config']['volume']=-1
    before=deepcopy((b.books,b.seen,b.closed))
    try:b.close(changed,'invalid',201,.01,accepted=True,final=True)
    except ValueError:pass
    else:return False,'invalid late policy accepted'
    assert (b.books,b.seen,b.closed)==before
    with tempfile.TemporaryDirectory() as td:
        path=os.path.join(td,'bad.json')
        valid={'version':1,'books':b.books,'seen':b.seen,'closed':b.closed,'pending':{}}
        mutations=[{'books':[]},{'seen':[]},{'pending':[]},{'closed':-1},
                   {'books':{'bad':{'relation':{'rows':[[1,.1,-1,1]]}}}},
                   {'pending':{'pending':{'receipt':changed,'originQty':1,'protection':{}}}}]
        for mutation in mutations:
            with open(path,'w') as f:json.dump({**valid,**mutation},f)
            restored=RelateBook(configs,path)
            assert restored.error and restored.snapshot()['observations']==0
            assert restored.decide(ID,202,.003,.01,qualified=True)['total']==1
        b.reserve('owned',receipt,1,{})
        receipt['total']=100
        assert b.pending['owned']['receipt']['total']<100
    return True,'6 corrupt snapshots refused; no partial policy mutation; pending receipt copied'
CHECKS.append(('relate.corrupt-state-and-atomic-receipt',corrupt_state_and_atomic_receipts))


def _pending_recovery(side='LONG', changes=None):
    """An owned intent and a position snapshot are separate from its order fill."""
    from types import SimpleNamespace
    import pulse_trader as pt
    from execution_cost import FeeSchedule
    identity = {**ID, 'side': side}
    book = RelateBook([config()])
    warm(book, identity)
    receipt = book.decide(identity, 200, .003, .01, qualified=True)
    cid = pt.TAG + 'o-relate-restart'
    book.reserve(cid, receipt, 1, {'sl': .003, 'tp': .01,
                                'setId': identity['config'], 'lane': identity['lane']})
    pos = pt.Position(identity['symbol'], side, receipt['total'], 99.999, 1000,
                      90, 110, 100)
    order = {'orderId': '11', 'symbol': pos.symbol, 'positionSide': side,
             'side': 'BUY' if side == 'LONG' else 'SELL', 'clientOrderID': cid,
             'executedQty': str(pos.qty), 'origQty': str(pos.qty),
             'avgPrice': '100', 'status': 'FILLED', **(changes or {})}
    pulse = pt.Pulse.__new__(pt.Pulse)
    pulse.relate, pulse.overlay = book, {}
    pulse.contracts = {pos.symbol: SimpleNamespace(maker_fee=.0002, taker_fee=.0005)}
    pulse.fee_schedule = FeeSchedule()
    pulse.api = SimpleNamespace(get=lambda *args: {'code': 0, 'data': {'order': order}})
    pulse.open = {pos.symbol: pos}
    saved = []
    pulse.save_open_book = lambda: saved.append(True) or True
    return pulse, pos, order, saved


def recovered_relate_requires_exact_reported_fill():
    from dataclasses import asdict
    refused = []
    mutations = [{'symbol': 'FOREIGN-USDT'}, {'positionSide': 'SHORT'}, {'side': 'SELL'},
                 {'clientOrderID': 'foreign'}, {'orderId': ''},
                 {'executedQty': None}, {'executedQty': ''}, {'executedQty': 'NaN'},
                 {'executedQty': '0'}, {'executedQty': '999'},
                 {'avgPrice': 'NaN'}, {'avgPrice': 'Infinity'},
                 {'avgPrice': 'invalid'}, {'avgPrice': '0'}]
    for changes in mutations:
        pulse, pos, _row, saved = _pending_recovery(changes=changes)
        before, pending = asdict(pos), deepcopy(pulse.relate.pending)
        try:
            recovered = pulse.recover_relate_intent(pos)
        except (TypeError, ValueError, OverflowError):
            recovered = True  # malformed evidence must return unknown, not abort reconciliation
        refused.append(not recovered and asdict(pos) == before
                       and pulse.relate.pending == pending and not saved)
    for reply in ([], {'code': 0, 'data': ['not-an-order']},
                  {'code': 0, 'data': 'invalid'}, {'code': 0, 'data': {'order': []}}):
        pulse, pos, _row, saved = _pending_recovery()
        pulse.api.get = lambda *args: reply
        before, pending = asdict(pos), deepcopy(pulse.relate.pending)
        try:
            recovered = pulse.recover_relate_intent(pos)
        except (AttributeError, TypeError, ValueError, OverflowError):
            recovered = True
        refused.append(not recovered and asdict(pos) == before
                       and pulse.relate.pending == pending and not saved)
    return all(refused), f'foreign/missing/malformed fill scopes refused without mutation={refused}'


def recovered_relate_fee_evidence_survives_restart():
    from dataclasses import asdict
    import pulse_trader as pt
    results = []
    for side in ('LONG', 'SHORT'):
        for reported_zero in (False, True):
            pulse, pos, order, saved = _pending_recovery(
                side, {'commission': 0} if reported_zero else {})
            recovered = pulse.recover_relate_intent(pos)
            restored = pt.Position(**json.loads(json.dumps(asdict(pos))))
            source = 'reported-fee' if reported_zero else 'exchange-rate-estimate'
            expected_entry_fee = 0 if reported_zero else pos.qty * 100 * .0005
            evidence = (recovered and bool(saved) and not pulse.relate.pending
                        and restored.order_id == '11' and restored.entry == restored.base_entry == 100
                        and restored.notional == restored.qty * 100 and restored.opened_at == 1000
                        and restored.fee_source == source
                        and abs(restored.entry_fee_usdt - expected_entry_fee) < 1e-12
                        and restored.fee_legs.get('11', {}).get('at') == 200)
            exit_order = {**order, 'orderId': '12',
                          'side': 'SELL' if side == 'LONG' else 'BUY'}
            pulse.fill_cost(exit_order, restored.qty, 101, restored.symbol, restored)
            reads = []
            def exact(leg, since):
                reads.append((leg['orderId'], since))
                return .059 if leg['role'] == 'entry' else .061
            promoted = pt.reconcile_position_fees(restored, exact)
            # A reported zero remains zero; rate estimates may become exact once.
            expected_reads = [] if reported_zero else [('11', 200), ('12', 1000)]
            repeat = pt.reconcile_position_fees(restored, lambda *a: (_ for _ in ()).throw(
                AssertionError('complete fees queried again')))
            results.append(evidence and promoted and repeat and reads == expected_reads
                           and restored.fee_source == 'reported-fee'
                           and restored.base_entry_fee_usdt == (0 if reported_zero else .059))
    return all(results), f'long/short rates and reported-zero fees retain exact restart evidence={results}'


CHECKS += [('relate.recovered-intent-requires-exact-fill', recovered_relate_requires_exact_reported_fill),
           ('relate.recovered-intent-retains-fee-evidence', recovered_relate_fee_evidence_survives_restart)]


def shipped_overlays_run_one_independent_policy_per_relation():
    """Owner 2026-11-25 ("Relate fuer jede Relation, Steigerung bis zu 12 Orders, standardmaessig aktiv"): x01 and x02 ship one enabled policy per source,
    12 steps each, every policy with its own history; a winning run of 12 closes in one relation compounds that relation's portion by 1.2 per close up to
    the policy ceiling, a loss resets only that relation, and the total multiple never exceeds MAX_STACK."""
    import json, os
    from relate_engine import RelateBook, SOURCES, MAX_STACK, clean_configs
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "server", "pulse")
    ok, notes = True, []
    for conn in ("x01", "x02"):
        raw = json.load(open(os.path.join(here, f"overlay-bingx-{conn}.json"))).get("relateConfigs")
        if raw is None:   # main ships no Relate policies: only an overlay that does is held to one policy per relation
            notes.append(f"{conn} none shipped")
            continue
        pol = clean_configs(raw)
        per = {p["sources"][0] for p in pol if p["enabled"] and len(p["sources"]) == 1 and p["steps"] == 12}
        ok = ok and per == set(SOURCES)
        notes.append(f"{conn} {len(per)}/{len(SOURCES)}")
    # one relation's winning run raises only that relation's policy; a loss resets it
    pol = [{"id": "a", "enabled": True, "steps": 12, "ratio": .2, "sources": ["symbol"], "lastN": 24, "minTrades": 5, "minPf": 1.2, "maxStack": 8.0, "maxSlRatio": 1.25, "trigger": "win"},
           {"id": "b", "enabled": True, "steps": 12, "ratio": .2, "sources": ["direction"], "lastN": 24, "minTrades": 5, "minPf": 1.2, "maxStack": 8.0, "maxSlRatio": 1.25, "trigger": "win"}]
    b = RelateBook(pol)
    ident = lambda sym, side: {"config": "c", "symbol": sym, "side": side, "indication": "i:1m", "strategy": "base", "coordination": "Main-Real", "range": "short", "step": 5, "lane": "pos"}
    totals = []
    t = 1000.0
    for i in range(16):
        rc = b.decide(ident("A-USDT", "LONG"), t, 0.004, 0.005, qualified=True)
        totals.append(round(rc["total"], 4))
        b.close(rc, f"p{i}", t + 1, 0.01, accepted=True, final=True)
        t += 10
    other = b.decide(ident("B-USDT", "SHORT"), t, 0.004, 0.005, qualified=True)["total"]
    rc = b.decide(ident("A-USDT", "LONG"), t, 0.004, 0.005, qualified=True); b.close(rc, "loss", t + 1, -0.01, accepted=True, final=True)
    after = b.decide(ident("A-USDT", "LONG"), t + 10, 0.004, 0.005, qualified=True)["total"]
    ok = ok and max(totals) <= MAX_STACK + 1e-9 and totals[5] > totals[4] >= 1.0 and totals[-1] > totals[5] and abs(other - 1.0) < 1e-9 and abs(after - 1.0) < 1e-9
    return ok, f"{', '.join(notes)} policies; winning run totals {totals}; other symbol/side {other}; after a loss {after}"


CHECKS.append(('relate.shipped-overlays-run-one-independent-policy-per-relation', shipped_overlays_run_one_independent_policy_per_relation))


def every_trigger_steps_each_subsequent_order_up_to_n():
    """Owner 2026-11-25 ("Relate erhoeht JEDE nachfolgende in spezifischen Relation bis N max mit vol Factor X"): with trigger 'every', every subsequent order of a
    qualified relation is one level more than the order before, whatever that order's result, up to `steps`, each level x (1 + ratio) of the previous volume;
    another relation is untouched; with trigger 'win' a loss resets. An omitted trigger is the loss default (2.5 of the previous loss when ratio is not a
    custom ladder). This base names ratio 1.0, so an explicit loss still uses the 1+ratio ladder. Explicit 'win' still drops the trigger key."""
    from relate_engine import RelateBook, clean_configs, policy_key, DEFAULT
    base = {"id": "e", "enabled": True, "steps": 4, "ratio": 1.0, "sources": ["symbol"], "lastN": 24, "minTrades": 5, "minPf": 1.01, "maxStack": 8.0, "maxSlRatio": 1.25}
    ident = lambda sym: {"config": "c", "symbol": sym, "side": "LONG", "indication": "i:1m", "strategy": "base", "coordination": "Main-Real", "range": "short", "step": 5, "lane": "pos"}

    def run(trigger, nets):
        b = RelateBook([{**base, "trigger": trigger}]); t = 1000.0; out = []
        for i, net in enumerate(nets):
            rc = b.decide(ident("A-USDT"), t, 0.004, 0.005, qualified=True); out.append(round(rc["total"], 4))
            b.close(rc, f"p{i}", t + 1, net, accepted=True, final=True); t += 10
        return out, b.decide(ident("B-USDT"), t, 0.004, 0.005, qualified=True)["total"]
    # five wins qualify the relation (PF no-loss), then mixed results: 'every' keeps stepping through a loss, 'win' resets after it
    nets = [0.02] * 5 + [-0.005, 0.02, -0.005, 0.02, 0.02]
    ev, other = run("every", nets)
    wi, _ = run("win", nets)
    want_ev = [1.0] * 5 + [2.0, 4.0, 8.0, 8.0, 8.0]
    want_wi = [1.0] * 5 + [2.0, 1.0, 2.0, 1.0, 2.0]
    omitted = clean_configs([dict(base)])[0]
    explicit_win = clean_configs([{**base, "trigger": "win"}])[0]
    explicit_loss = clean_configs([{**base, "trigger": "loss"}])[0]
    # ratio 1.0 is a named ladder: the loss default must not replace it with 2.5
    ladder = "lossVolumeMultiplier" not in omitted and "lossVolumeMultiplier" not in explicit_loss and explicit_loss["trigger"] == "loss"
    identity = (omitted["trigger"] == "loss" and policy_key(omitted) == policy_key(explicit_loss)
                and policy_key(explicit_win) != policy_key(omitted) and DEFAULT["trigger"] == "loss" and DEFAULT["lossVolumeMultiplier"] == 2.5)
    ok = ev == want_ev and wi == want_wi and abs(other - 1.0) < 1e-9 and ladder and identity
    return ok, f"every {ev}; win {wi}; other relation {other}; loss default {identity}; legacy ladder kept {ladder}"


CHECKS.append(('relate.every-trigger-steps-each-subsequent-order-up-to-n', every_trigger_steps_each_subsequent_order_up_to_n))


def ranges_restrict_raises_and_learning():
    """Owner 2026-12-18 ("make Relate work with Micro, Minimal"): a policy with `ranges` raises and learns only from entries of those TP ranges;
    an entry of another range keeps volume 1 and teaches it nothing; without `ranges` the policy identity is the earlier one."""
    base = {"id": "r", "enabled": True, "steps": 4, "ratio": 1.0, "sources": ["direction"], "lastN": 24, "minTrades": 5, "minPf": 1.01, "maxStack": 8.0, "maxSlRatio": 1.25, "trigger": "win"}
    ident = lambda rg: {"config": "c", "symbol": "A-USDT", "side": "LONG", "indication": "i:1m", "strategy": "base", "coordination": "Exec", "range": rg, "step": 3, "lane": "pos"}
    b = RelateBook([{**base, "ranges": ["micro", "minimal"]}]); t = 1000.0
    for i in range(6):   # six winning short-range closes: they may not qualify a micro raise
        rc = b.decide(ident("short"), t, .003, .005, qualified=True); b.close(rc, f"s{i}", t + 1, .01, accepted=True, final=True); t += 10
    micro_cold = b.decide(ident("micro"), t, .003, .005, qualified=True)["total"]
    for i in range(6):
        rc = b.decide(ident("micro"), t, .003, .005, qualified=True); b.close(rc, f"m{i}", t + 1, .01, accepted=True, final=True); t += 10
    micro_hot = b.decide(ident("micro"), t, .003, .005, qualified=True)["total"]
    short_after = b.decide(ident("short"), t, .003, .005, qualified=True)["total"]
    same_id = policy_key(clean_configs([dict(base)])[0]) == policy_key(clean_configs([{**base, "guard": False}])[0])
    bad = False
    try: clean_configs([{**base, "ranges": ["tiny"]}])
    except ValueError: bad = True
    ok = micro_cold == 1.0 and micro_hot > 1.0 and short_after == 1.0 and same_id and bad
    return ok, f"micro before its own closes {micro_cold}, after {micro_hot}; short entry {short_after}; identity kept {same_id}; unknown range refused {bad}"


CHECKS.append(('relate.ranges-restrict-raises-and-learning', ranges_restrict_raises_and_learning))


def guard_pauses_a_policy_in_deficit_until_paper_earns_it_back():
    """Owner 2026-12-18 ("without losing"): with `guard`, a policy whose funded raises lost (extra volume x unit return summed) raises nothing more;
    the raises it would have made are followed on paper, and once the paper earned the deficit back it raises again. Without `guard` it keeps raising."""
    pol = {"id": "g", "enabled": True, "steps": 4, "ratio": 1.0, "sources": ["symbol"], "lastN": 10, "minTrades": 5, "minPf": 1.01, "maxStack": 8.0, "maxSlRatio": 1.25, "trigger": "every"}
    ident = {"config": "c", "symbol": "A-USDT", "side": "LONG", "indication": "i:1m", "strategy": "base", "coordination": "Exec", "range": "micro", "step": 3, "lane": "pos"}

    def run(guard, nets):
        b = RelateBook([{**pol, "guard": guard}]); t = 1000.0; out = []
        for i, net in enumerate(nets):
            rc = b.decide(ident, t, .003, .005, qualified=True); out.append(round(rc["total"], 3))
            b.close(rc, f"p{i}", t + 1, net, accepted=True, final=True); t += 10
        return out, b
    nets = [.03] * 5 + [-.01, -.01] + [.01] * 6
    g, book = run(True, nets)
    n, _ = run(False, nets)
    # order 6 is raised (x2) and loses 1 point of extra volume: the guard holds every later order at 1 (order 7 would have been x4 and lost
    # 3 more points on paper) until the paper raises of the winning run have earned the deficit back, then it raises again
    paused = g[5] == 2.0 and all(v == 1.0 for v in g[6:11]) and g[-1] > 1.0
    ok = paused and all(v > 1.0 for v in n[5:]) and n[6] == 4.0
    return ok, f"guard {g}; without {n}; ledger {book.guard}"


CHECKS.append(('relate.guard-pauses-a-policy-in-deficit-until-paper-earns-it-back', guard_pauses_a_policy_in_deficit_until_paper_earns_it_back))


def gate_raises_only_while_the_gate_relation_performs():
    """Owner 2026-12-18 ("make Relate process with the performing ones"): with `gate` ["configAll"], a policy raising on its `direction` relation raises
    an entry only while the entry's own config (all symbols) qualifies on its newest results; the gate relation adds no volume of its own; an entry
    of a config that loses stays at volume 1 although its direction qualifies; without `gate` the identity is the earlier one."""
    base = {"id": "gt", "enabled": True, "steps": 4, "ratio": 1.0, "sources": ["direction"], "lastN": 10, "minTrades": 5, "minPf": 1.2, "maxStack": 8.0,
            "maxSlRatio": 1.25, "trigger": "every"}
    ident = lambda cfg, sym: {"config": cfg, "symbol": sym, "side": "LONG", "indication": "i:1m", "strategy": "base", "coordination": "Exec",
                              "range": "micro", "step": 3, "lane": "pos"}
    b = RelateBook([{**base, "gate": ["configAll"]}]); t = 1000.0
    for i in range(8):   # config "good" wins, config "bad" loses: the direction relation (both configs) still qualifies (PF 8 x 1 % / 4 x 0.5 %)
        for cfg, net in (("good", .01), ("bad", -.005)):
            if cfg == "bad" and i % 2: continue
            rc = b.decide(ident(cfg, "A-USDT"), t, .003, .005, qualified=True); b.close(rc, f"{cfg}{i}", t + 1, net, accepted=True, final=True); t += 10
    good = b.decide(ident("good", "B-USDT"), t, .003, .005, qualified=True)
    bad = b.decide(ident("bad", "B-USDT"), t, .003, .005, qualified=True)
    plain = RelateBook([base])
    gate_part = list(good["policies"].values())[0]["parts"].get("configAll", {})
    same_id = policy_key(clean_configs([dict(base)])[0]) == policy_key(clean_configs([{**base, "gate": []}])[0])
    ok = good["total"] > 1.0 and bad["total"] == 1.0 and gate_part.get("extra", 1) == 0 and same_id
    return ok, f"performing config {good['total']}, losing config {bad['total']}; gate part extra {gate_part.get('extra')}; identity kept {same_id}"


CHECKS.append(('relate.gate-raises-only-while-the-gate-relation-performs', gate_raises_only_while_the_gate_relation_performs))


def active_skips_the_first_levels_and_raises_from_level_k_plus_one():
    """Owner 2026-12-18 ("Relate on Micro, Minimal with -Active option where it skips first steps (pos already losing) from optimal count 2-4"):
    `active` k counts the first k levels of a relation's run at the base volume and raises from level k + 1 (one ratio, then compounding per level up
    to `steps`); with trigger 'loss' the levels are the relation's consecutive losing closes (a win resets). active absent / 0 keeps the identity and
    the earlier sizes; active >= steps is refused."""
    from relate_engine import RelateBook, clean_configs, policy_key
    base = {"id": "a", "enabled": True, "steps": 5, "ratio": 1.0, "sources": ["symbol"], "lastN": 40, "minTrades": 5, "minPf": 1.01,
            "maxStack": 8.0, "maxSlRatio": 1.25}
    ident = {"config": "c", "symbol": "A-USDT", "side": "LONG", "indication": "i:1m", "strategy": "base", "coordination": "Main-Real",
             "range": "micro", "step": 3, "lane": "pos"}

    def run(patch, nets):
        b = RelateBook([{**base, **patch}]); t = 1000.0; out = []
        for i, net in enumerate(nets):
            rc = b.decide(ident, t, 0.004, 0.005, qualified=True); out.append(round(rc["total"], 4))
            b.close(rc, f"p{i}", t + 1, net, accepted=True, final=True); t += 10
        return out
    warm = [0.02] * 10
    every = run({"trigger": "every", "active": 2}, warm[:5] + [0.02] * 6)
    every0 = run({"trigger": "every"}, warm[:5] + [0.02] * 6)
    nets = warm + [-0.005, -0.005, -0.005, 0.02, -0.005]
    loss = run({"trigger": "loss", "active": 2}, nets)
    loss0 = run({"trigger": "loss"}, nets)
    # the losing run itself pushes the window PF under the floor (6 x 0.01 against 3 x -0.03): 'loss' qualifies on the record before the run
    deep = run({"trigger": "loss", "active": 2}, [0.01] * 6 + [-0.03, -0.03, -0.03, 0.01])
    want_every = [1.0] * 5 + [1.0, 1.0, 2.0, 4.0, 8.0, 8.0]
    want_every0 = [1.0] * 5 + [2.0, 4.0, 8.0, 8.0, 8.0, 8.0]
    want_loss = [1.0] * 10 + [1.0, 1.0, 1.0, 2.0, 1.0]
    want_loss0 = [1.0] * 10 + [1.0, 2.0, 4.0, 8.0, 1.0]
    same_id = policy_key(clean_configs([dict(base)])[0]) == policy_key(clean_configs([{**base, "active": 0}])[0]) != policy_key(clean_configs([{**base, "active": 2}])[0])
    try:
        clean_configs([{**base, "active": 5}]); refused = False
    except ValueError:
        refused = True
    ok = deep[6:] == [1.0, 1.0, 1.0, 2.0] and every == want_every and every0 == want_every0 and loss == want_loss and loss0 == want_loss0 and same_id and refused
    return ok, f"deep run {deep[6:]}; every+active2 {every[5:]}; every {every0[5:]}; loss+active2 {loss[10:]}; loss {loss0[10:]}; identity {same_id}; active>=steps refused {refused}"


CHECKS.append(('relate.active-skips-the-first-levels-and-raises-from-level-k-plus-one', active_skips_the_first_levels_and_raises_from_level_k_plus_one))


def loss_multiplier_sizes_the_next_order_after_a_loss():
    """Default Relate: the next order of a config Set is the previous losing volume × 2.5, then × 2.5 again, capped at the stack.
    A win returns the following order to the base. The factor follows that Set's stop (tp/sl): full 2.5 when the target covers at least 2.5
    stops, 2.0 at cover 2, 1.25 when the stop equals the target. A pre-run losing streak longer than the stop can repay is not raised.
    Another Set is untouched. A named ratio other than 0.2 keeps the 1+ratio ladder. Live quantity is origin quantity × the receipt total.
    """
    import importlib.util
    import subprocess
    import sys
    from relate_engine import RelateBook, clean_configs, policy_key, DEFAULT

    def series(book, cfg, nets, sl, tp, tag):
        ident = {**ID, 'config': cfg}
        out = []
        t = 1000.0
        last = None
        for i, net in enumerate(nets):
            last = book.decide(ident, t, sl, tp, qualified=True)
            out.append(last['total'])
            book.close(last, '%s-%d' % (tag, i), t + 1, net, accepted=True, final=True)
            t += 10
        last = book.decide(ident, t, sl, tp, qualified=True)
        out.append(last['total'])
        return out, last

    bare = {'id': 'L', 'enabled': True, 'sources': ['config'], 'minTrades': 5, 'lastN': 40, 'minPf': 1.01, 'steps': 12, 'mode': 'shared'}
    book = RelateBook([dict(bare)])
    tight, raised = series(book, 'set-a', [.02] * 5 + [-.01] * 3 + [.02], .004, .01, 'a')
    other, _ = series(book, 'set-b', [.02] * 8, .004, .01, 'b')
    wide, _ = series(RelateBook([dict(bare)]), 'set-c', [.02] * 5 + [-.01] * 2 + [.02], .01, .01, 'c')
    cover2, _ = series(RelateBook([dict(bare)]), 'set-d', [.02] * 5 + [-.01] * 2 + [.02], .005, .01, 'd')
    blocked, _ = series(RelateBook([dict(bare)]), 'set-e', [.02] * 5 + [-.01] * 3, .013, .01, 'e')
    short, _ = series(RelateBook([dict(bare)]), 'set-f', [.02] * 4 + [-.01] * 3, .004, .01, 'f')
    streak, _ = series(RelateBook([dict(bare)]), 'set-g', [.02] * 8 + [-.01] * 3 + [.02] * 2 + [-.01], .004, .01, 'g')
    healthy, _ = series(RelateBook([dict(bare)]), 'set-h', [.02] * 8 + [.02] * 2 + [-.01], .004, .01, 'h')
    capped, _ = series(RelateBook([dict(bare)]), 'set-i', [.02] * 5 + [-.01] * 12, .004, .01, 'i')
    reset, _ = series(RelateBook([dict(bare)]), 'set-j', [.02] * 5 + [-.01, -.01, .02, -.01, -.01], .004, .01, 'j')
    active, _ = series(RelateBook([{**bare, 'id': 'act', 'sources': ['symbol'], 'steps': 6, 'active': 2}]), 'set-k', [.02] * 5 + [-.01] * 5, .004, .01, 'k')
    legacy_book = RelateBook([{'id': 'leg', 'enabled': True, 'trigger': 'loss', 'ratio': 1.0, 'sources': ['config'],
                               'minTrades': 5, 'lastN': 20, 'minPf': 1.01, 'maxStack': 8, 'maxSlRatio': 1.25}])
    legacy, _ = series(legacy_book, 'set-a', [.02] * 5 + [-.01] * 3, .004, .01, 'L')
    cold = RelateBook()
    dflt = clean_configs(None)[0]
    named = clean_configs([{'id': 'x', 'trigger': 'loss', 'ratio': 1.0}])[0]
    upgraded = clean_configs([{'id': 'x', 'trigger': 'loss', 'ratio': .2}])[0]
    custom = clean_configs([{'id': 'x', 'trigger': 'loss', 'ratio': 1.0, 'lossVolumeMultiplier': 2.0}])[0]
    win = clean_configs([{'id': 'x', 'trigger': 'win', 'lossVolumeMultiplier': 2.5}])[0]
    same_sets = policy_key(clean_configs([{'id': 'x'}])[0]) == policy_key(clean_configs([{'id': 'x', 'trigger': 'loss'}])[0])
    win_differs = policy_key(win) != policy_key(clean_configs([{'id': 'x'}])[0])
    refused = False
    try:
        clean_configs([{'id': 'x', 'trigger': 'loss', 'lossVolumeMultiplier': 9}])
    except ValueError:
        refused = True
    origin = .4
    # The 2.5 receipt is the order after the first recorded loss (index 6 of the tight series).
    qty = origin * tight[6]
    rows = []
    clock = 1_000_000

    def add(cfg, net, sl_ratio):
        nonlocal clock
        rows.append({'t_in': clock, 't_out': clock + 5, 'symbol': 'BTC-USDT', 'side': 1, 'net_pct': net,
                     'exec_lane_id': cfg, 'set': cfg, 'pack': 'indications', 'kind': 'base',
                     'tp_range': 'micro', 'lane': 'pos', 'step': 10, 'sl_ratio': sl_ratio})
        clock += 10
    for net in [.02] * 5 + [-.01] * 3 + [.02, .02]:
        add('set-a', net, .4)
    for net in [.02] * 12:
        add('set-b', net, .4)
    for net in [.02] * 5 + [-.01, -.01]:
        add('set-c', net, 1.0)
    study_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'relate_study.py'))
    spec = importlib.util.spec_from_file_location('relate_study_loss', study_path)
    study = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(study)
    pol = {'id': 's', 'enabled': True, 'sources': ['config'], 'minTrades': 5, 'lastN': 40, 'minPf': 1.01, 'steps': 12, 'mode': 'shared'}
    mult = study.run(rows, pol)
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, 'trades.json')
        out = os.path.join(td, 'out.json')
        json.dump({'trades': rows}, open(src, 'w'))
        proc = subprocess.run([sys.executable, '-B', study_path, src, '--policy', json.dumps(pol), '--out', out],
                              capture_output=True, text=True)
        reported = json.load(open(out)) if proc.returncode == 0 and os.path.exists(out) else {}
    sim_ok = proc.returncode == 0 and reported.get('results', [{}])[0].get('all', {}).get('max_mult', 0) >= 6.25
    near = lambda xs, ys: len(xs) == len(ys) and all(abs(a - b) < 1e-9 for a, b in zip(xs, ys))
    ok = (
        near(tight, [1, 1, 1, 1, 1, 1, 2.5, 6.25, 8, 1])
        and all(abs(v - 1) < 1e-9 for v in other)
        and near(wide, [1, 1, 1, 1, 1, 1, 1.25, 1.5625, 1])
        and near(cover2, [1, 1, 1, 1, 1, 1, 2, 4, 1])
        and all(abs(v - 1) < 1e-9 for v in blocked)
        and all(abs(v - 1) < 1e-9 for v in short)
        and abs(streak[-1] - 1) < 1e-9 and max(streak) > 2
        and abs(healthy[-2] - 1) < 1e-9 and abs(healthy[-1] - 2.5) < 1e-9
        and near(capped[:8], [1, 1, 1, 1, 1, 1, 2.5, 6.25]) and all(abs(v - 8) < 1e-9 for v in capped[8:])
        and near(reset, [1, 1, 1, 1, 1, 1, 2.5, 6.25, 1, 2.5, 6.25])
        and near(active, [1, 1, 1, 1, 1, 1, 1, 1, 2.5, 6.25, 8])
        and near(legacy, [1, 1, 1, 1, 1, 1, 2, 4, 8])
        and cold.decide(ID, 1, .004, .01, qualified=True)['total'] == 1
        and dflt['trigger'] == 'loss' and dflt['lossVolumeMultiplier'] == 2.5 and dflt['maxStack'] == 8 and dflt['maxSlRatio'] == 1.25 and dflt['enabled'] is False
        and DEFAULT['trigger'] == 'loss'
        and 'lossVolumeMultiplier' not in named and upgraded['lossVolumeMultiplier'] == 2.5 and custom['lossVolumeMultiplier'] == 2.0
        and 'lossVolumeMultiplier' not in win and same_sets and win_differs and refused
        and abs(qty - 1.0) < 1e-9 and abs(raised['total'] - 1) < 1e-9
        and near(mult[:10], [1, 1, 1, 1, 1, 1, 2.5, 6.25, 8, 1])
        and all(abs(v - 1) < 1e-9 for v in mult[10:22])
        and near(mult[22:], [1, 1, 1, 1, 1, 1, 1.25])
        and sim_ok
    )
    return ok, ('tight %s; other max %s; wide %s; cover2 %s; blocked %s; short %s; streak tail %s; healthy tail %s; cap %s; reset %s; active %s; legacy %s; qty %s; study %s; cli %s'
                % (tight, max(other), wide, cover2, blocked[-3:], short[-3:], streak[-3:], healthy[-3:], capped[5:], reset, active, legacy, qty, [round(v, 4) for v in mult], proc.stderr[-240:] if not sim_ok else reported.get('results', [{}])[0].get('all', {}).get('max_mult')))


CHECKS.append(('relate.loss-multiplier-sizes-the-next-order-after-a-loss', loss_multiplier_sizes_the_next_order_after_a_loss))
