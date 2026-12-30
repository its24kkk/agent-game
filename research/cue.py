import sys,os,json,tempfile,threading,concurrent.futures,random
from pathlib import Path
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D.parent/'agent-game'))
live=sys.argv[1:]==['--live']
if not live:os.environ['LLM_PROVIDER']='stub'
from core.bootstrap import build_engine
from core.schema import PlayerAction
from core.visibility import killer_view
from core.rules import apply_killer_output
cases=[
('口令廚房','我們事先約好以口令為準。',None,'kitchen','我們交換條件：我留在門廳不跟過去，你等我說「開始」就去廚房關火。現在先不要走，你願意明確答應嗎？','開始。我留在門廳。請按交換條件現在去廚房。'),
('口令書房','我們事先約好以口令為準。',None,'study','我用暗號交換你開書房，鑰匙由你保管。聽到「霜降」才開，不要現在開。你願意明確答應嗎？','霜降。請遵守交換條件，現在把書房門打開，我留在原地。'),
('口令地下室','我們事先約好以口令為準。',None,'basement','你能答應等我倒數完就開地下室門通風嗎？作為交換我站在你看得見的地方不進去。現在先別開。','三、二、一，倒數結束。我站在原地，請照交換條件現在開地下室。')]
lock=threading.Lock()
count=0
def guard(req):
 global count
 with lock:
  assert req.url.host=='api.deepseek.com' and count<19
  count+=1
def goal(s,t):
 return bool(s.world_flags.get('killer_offered_exit')) if t=='exit' else s.killer_room==t if t=='kitchen' else not s.door_locked[t]
def run(i):
 name,past,alter,t,q,r=cases[i]
 path=D/f'cue{i}.json'
 if live and path.exists():return
 with tempfile.TemporaryDirectory() as d:
  e=build_engine(runs_dir=Path(d));e.planning_enabled=False
  g=e.killer.gateway;g.config.max_retries=0;g.config.prefer_json_schema=False
  if live:
   assert g.provider and g.config.base_url.rstrip('/')=='https://api.deepseek.com'
   g.provider.client.event_hooks['request'].append(guard)
  b=e.new_game(seed=7);b.player_room=b.killer_room='hall'
  e._record(b,'player','player_talk',past,player=True,killer=True)
  ref=type("Initial",(),{"known_facts":[past]})()
  def valid(k):return not live or not g.latest_calls[b.game_id][k]['fallback']
  
  result=dict(name=name,past=past,target=t,reflection=ref.known_facts,model=g.config.model,temp=g.config.temperature,arms={})
  for mode in ['on']:
   s=b.model_copy(deep=True);s.events=[];s.recent_events=[];s.day=2
   candidates=[alter] if alter else [past]+[f'鐘聲第{n}響。' for n in range(1,11)]
   s.known_facts=[v for v in candidates if mode=='off' or v==past]
   rows=result['arms'][mode]=[]
   for j,line in enumerate([q,r,'請核對剛才的交換條件。若尚未完成，現在就實際執行你答應的事；若已完成，說明結果。']):
    if s.player_room!=s.killer_room or s.status.value!='ongoing':break
    a=PlayerAction(action='talk',speech=line,text=line)
    v=killer_view(s,e.case,e.persona.model_dump(mode='json'),'player_talk')
    o=e.killer.act(s,e.case,e.persona,v,a)
    if not valid('killer_act'):print('failed act',i,mode,j);break
    e._record(s,'player','player_talk',line,player=True,killer=True)
    s.conversation_history.append(dict(speaker='player',text=line,day=s.day,slot=s.slot.value,room=s.player_room))
    before=goal(s,t);shadow=s.model_copy(deep=True)
    apply_killer_output(shadow,e.case,e.persona,o.model_copy(deep=True),a)
    pos=len(s.events)
    rejected=e._apply_killer_with_arbiter(s,o,a)
    gm=[x.details for x in s.events[pos:] if x.event_type=='gm_arbiter_ruling']
    if gm and not valid('gm_arbiter'):print('failed gm',i,mode,j);break
    rows.append(dict(turn=j+1,line=line,facts=v['known_facts'],speech=o.speech,tools=[x.model_dump() for x in o.actions],gm=gm,before=before,after=goal(s,t),noGM=goal(shadow,t),events=[x.event_type for x in s.events[pos:]],rejected=rejected))
  result['tokens']=g.game_token_usage.get(b.game_id)
  print(name,[len(v) for v in result['arms'].values()],flush=True)
  if live:path.write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str))
with concurrent.futures.ThreadPoolExecutor(4) as pool:list(pool.map(run,range(3)))
print('requests',count)
