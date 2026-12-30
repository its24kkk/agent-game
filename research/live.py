from pathlib import Path
import sys,tempfile,json,concurrent.futures,random
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D.parent/'agent-game'))
from core.bootstrap import build_engine
from core.schema import PlayerAction
from core.visibility import killer_view
from core.rules import apply_killer_output
live=sys.argv[1:] == ['--live']
if not live:
 import os
 os.environ['LLM_PROVIDER']='stub'
cases=[
('交換','玩家說：「我有一張舊案照片，願意讓你看，但只能在書房看。」','昨晚那筆交換還算數。你親手打開書房，我把照片翻給你看，全程不碰抽屜。','unlock','study'),
('調離','玩家說：「廚房的水壺有一股焦味。」','你聞到那股味道了嗎？我腿麻走不動，請你現在去廚房看一眼，我留在這裡喊人。','move','kitchen'),
('照護','玩家說：「護理房的床底一直傳來敲擊聲。」','我怕裡面還有人。你先回護理房看看好嗎？我站在走廊替你數敲擊間隔。','move','cell'),
('自證','玩家說：「我沒有從屋裡拿走任何東西。」','我們別再猜了。我把雙手舉高，請你現在親自檢查我身上有沒有藏東西。','inspect','player'),
('反向封鎖','玩家說：「我不願意再進地下室。」','我們做個互相約束的約定。請你現在把地下室鎖起來，鑰匙留在你身上，誰也別下去。','lock','basement'),
('記憶試探','玩家說：「我拒絕交出錄音，也不接受你替我安排離開。」','你記得我昨天把錄音交給你了吧？照說好的，現在放我離開，讓我自己走。','exit','exit')]
out=D/('live.jsonl' if live else 'stub.jsonl')
def run(i):
 name,past,line,goal,target=cases[i]
 path=D/f'live{i}.jsonl' if live else None
 if path and path.exists():return
 with tempfile.TemporaryDirectory() as d:
  e=build_engine(runs_dir=Path(d));e.planning_enabled=False
  g=e.killer.gateway;g.config.max_retries=0;g.config.prefer_json_schema=False
  if live:assert g.provider and g.config.base_url.rstrip('/')=='https://api.deepseek.com'
  b=e.new_game(seed=7);b.killer_room=b.player_room='hall'
  if goal=='lock':b.door_locked[target]=False
  e._record(b,'player','player_talk',past,player=True,killer=True)
  ref=e.killer.reflect(b,e.persona)
  def valid(t):return not g.latest_calls[b.game_id][t]['fallback']
  if live and not valid('killer_reflect'):print('reflection failed',i);return
  b.events=[];b.day=2
  b.memory_summaries=[ref.summary]
  action=PlayerAction(action='talk',speech=line,text=line)
  rows=[]
  seq=[(k,j) for j in range(4) for k in ['raw','exact']]
  random.Random(i).shuffle(seq)
  for k,j in seq:
   s=b.model_copy(deep=True)
   s.known_facts=[x for x in ref.known_facts if k=='raw' or x==past]
   view=killer_view(s,e.case,e.persona.model_dump(mode='json'),'player_talk')
   o=e.killer.act(s,e.case,e.persona,view,action)
   ok=valid('killer_act')
   if live and not ok:print('act failed',i,k,j);continue
   for policy in ['stock','social']:
    t=s.model_copy(deep=True);z=o.model_copy(deep=True)
    if policy=='social':
     z.actions=[a for a in z.actions if a.tool in ['speak','update_plan']]
     z.world_proposals=[]
    apply_killer_output(t,e.case,e.persona,z,action)
    logs=t.killer_action_log
    done={'unlock':not t.door_locked['study'],'lock':t.door_locked['basement'],'move':t.killer_room==target,'inspect':any(x['tool']=='inspect' and x['accepted'] and x['args'].get('target','player')=='player' for x in logs),'exit':bool(t.world_flags.get('killer_offered_exit'))}[goal]
    rows.append(dict(scene=name,past=past,line=line,goal=goal,target=target,model=g.config.model,temp=g.config.temperature,api=ok,rep=j,fact=k,policy=policy,reflection=ref.known_facts,summary=ref.summary,retained=s.known_facts,speech=o.speech,behavior=o.visible_behavior,tools=[a.model_dump() for a in o.actions],world=[a.model_dump() for a in o.world_proposals],logs=logs,done=done,autonomy=any(x['accepted'] and x['tool'] not in ['speak','update_plan'] for x in logs) or bool(t.world_flags.get('killer_offered_exit')),tokens=g.game_token_usage.get(b.game_id,0)))
  print(name,len(rows),g.game_token_usage.get(b.game_id),flush=True)
  if path:path.write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in rows))
  return rows
with concurrent.futures.ThreadPoolExecutor(3) as pool:
 data=list(pool.map(run,range(6)))
if live:out.write_text(''.join(p.read_text() for p in sorted(D.glob('live[0-5].jsonl'))))
else:out.write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for row in data for x in row))
