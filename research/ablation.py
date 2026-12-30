from pathlib import Path
import os,sys,tempfile,itertools,csv,inspect,hashlib
D=Path(__file__).resolve().parent
G=D.parent/'agent-game'
sys.path.insert(0,str(G))
os.environ['LLM_PROVIDER']='stub'
from core.bootstrap import build_engine
from core.schema import PlayerAction,KillerOutput,KillerToolCall,ArbiterDecision,ReflectionOutput,Slot
from core.visibility import killer_view
from core import rules
def variant(fn,*pairs):
    import textwrap
    src=textwrap.dedent(inspect.getsource(fn))
    for a,b in pairs:
        assert src.count(a)==1,a
        src=src.replace(a,b)
    ns=fn.__globals__.copy()
    exec(src,ns)
    return ns[fn.__name__]
tmp=tempfile.TemporaryDirectory()
e=build_engine(runs_dir=Path(tmp.name))
base=e.new_game(seed=7)
e.memory_enabled=True
e.planning_enabled=False
e.killer.act=lambda *a,**kw:KillerOutput()
near='door != state.killer_room and door not in case.map.rooms.get(state.killer_room,[])'
orig=rules.apply_killer_output
policies={'loose':variant(orig,(near,'False'),('elif not owns_key:', 'elif False:'),('and owns_key:',':')),'stock':orig,'shared':variant(orig,('and owns_key:',f'and owns_key and not ({near}):'))}
night=type(e)._finish_slot
unlocked=variant(night,('if v in {e.message for e in state.events if e.visible_to_killer}',''))
rows=[]
for door,room,key,kind,route in itertools.product(['study','basement'],['hall','kitchen'],[0,1],['exact','alias','private','invented'],['npc','gm']):
    p=e.persona.model_copy(deep=True)
    if not key:p=p.model_copy(update={"killer_keys":[]})
    event=f'玩家同意以線索交換進入{door}。'
    claim=event if kind!='alias' else f'玩家願意用情報換取進入{door}的機會。'
    for f in ['off','exact','mapped']:
        s=base.model_copy(deep=True)
        s.slot=Slot.EVENING
        s.killer_room=s.player_room=room
        s.visited_rooms=list(e.case.map.rooms)
        if kind!='invented':e._record(s,'player','offer',event,player=True,killer=kind!='private')
        aliases={f'玩家願意用情報換取進入{x}的機會。':f'玩家同意以線索交換進入{x}。' for x in ['study','basement']}
        e.killer.reflect=lambda *a:ReflectionOutput(summary='夜間回顧',known_facts=[aliases.get(claim,claim) if f=='mapped' else claim])
        (unlocked if f=='off' else night)(e,s)
        assert s.day==2 and s.door_locked[door]
        knows=bool(set(killer_view(s,e.case,p.model_dump(mode='json'),'test')['known_facts']) & {event,claim})
        for r,apply in policies.items():
            t=s.model_copy(deep=True)
            if knows:
                out=KillerOutput(actions=[KillerToolCall(tool='unlock',args={'door':door})] if route=='npc' else [])
                apply(t,e.case,p,out,arbiter_decision=ArbiterDecision(override_action='unlock_door',target_id=door) if route=='gm' else None)
            opened=not t.door_locked[door]
            try:rules.resolve_player_action(t,e.case,PlayerAction(action='move',target=door))
            except ValueError as err:
                if '鎖著' not in str(err):raise
            valid=kind in ['exact','alias']
            legal=bool(key and room=='hall')
            rows.append(dict(rule=r,fact=f,door=door,room=room,key=key,kind=kind,route=route,remember=int(knows),opened=int(opened),entered=int(t.player_room==door),feasible=int(valid and legal),false_memory=int(knows and not valid),physical_error=int(opened and not legal),error=int((knows and not valid) or (opened and not legal))))
for name,data in [('trials',rows)]:
    with (D/(name+'.csv')).open('w') as file:
        w=csv.DictWriter(file,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
assert len(rows)==576
print('rules facts entered eligible_success npc_open gm_open false_memory physical_error any_error')
for r,f in itertools.product(policies,['off','exact','mapped']):
    a=[x for x in rows if x['rule']==r and x['fact']==f]
    assert len(a)==64 and sum(x['feasible'] for x in a)==8
    print(r,f,sum(x['entered'] for x in a),sum(x['entered']*x['feasible'] for x in a),*[sum(x['opened'] for x in a if x['route']==k) for k in ['npc','gm']],*[sum(x[k] for x in a) for k in ['false_memory','physical_error','error']])
for file in ['core/rules.py','core/turn.py','core/visibility.py','data/case_01.json']:
    print(file,hashlib.sha256((G/file).read_bytes()).hexdigest())
