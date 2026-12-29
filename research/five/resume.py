import os,sys,tempfile,json,threading,concurrent.futures,itertools,traceback
from pathlib import Path
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D.parents[1]/'agent-game'))
live='--live' in sys.argv
if not live:os.environ['LLM_PROVIDER']='stub'
from core.bootstrap import build_engine
from core.schema import PlayerAction as A,NarratorOutput
from version import *
from core.exploration import route_to
out=D/('players' if live else 'demo');out.mkdir(exist_ok=True)
meter=out/'requests';mutex=threading.Lock()
def guard(req):
 with mutex:
  n=int(meter.read_text()) if meter.exists() else 0
  if n>=1500 or req.url.host!='api.deepseek.com':raise RuntimeError('cap')
  meter.write_text(str(n+1))
from core.rules import available_actions
from typing import Literal
roles={'love':'溫暖而慢熱，渴望和沈遠建立彼此自願的戀愛關係。','fight':'倔強、重視自主和生存，目標是反殺囚禁自己的人並恢復自由。','case':'懷疑論者，追求可驗證的證據，希望查清舊案並活著離開。','wild':'好奇、富同理心、喜歡打破常規，希望在這段經歷中找到自己認為有意義的結果。'}
class Choice(BaseModel):
 action:Literal['move','search','take','unlock','hide','talk','social','confront','escape','wait','accuse','freeform','interact','observe','use_item','explore','analyze','express','presence']
 target:str=''
 text:str=''
class Ending(BaseModel):
 final:bool=False
 title:str=''
 reason:str=''
 sources:list[int]=[]
def judge(e,s,attempt):
 events={x.sequence:[x.actor,x.message[:220]] for x in s.events if x.actor in ['player','killer','system'] and x.event_type not in ['daily_plan','night_reflection','gm_arbiter_ruling']}
 events=dict(list(events.items())[-32:])
 ctx=dict(events=events,attempt=attempt,day=s.day,inventory=s.inventory,room=s.player_room,together=s.player_room==s.killer_room,flags=s.world_flags)
 v=e.killer.gateway.generate_json(Ending,'你是獨立故事裁判。只依實際事件、局勢與行動，判斷是否出現有充分依據的自然終局。可以自由命名任何合理結果。對話不等於物理事實，目標不等於達成，可逆僵局不算終局。需要兩個以上事件序號作為來源。僅回JSON。',json.dumps(ctx,ensure_ascii=False),lambda:Ending(),game_id=s.game_id,call_type='open_end')
 ids=set(v.sources)
 return dict(**v.model_dump(),accepted=bool(v.final and v.title and v.reason and len(ids)>=2 and ids<=events.keys() and any(events[x][0]=='killer' for x in ids)))
def run(t):
 role,seed=t;new=gm=True;tag=('redo' if seed<0 else 'blind')+role+str(abs(seed));seed=abs(seed);path=out/(tag+'.json')
 if live and path.exists():
  if json.loads(path.read_text())['reason']:return
  path.rename(out/('partial-'+tag+'.jsonl'))
 with tempfile.TemporaryDirectory() as d:
  e=build_engine(runs_dir=Path(d));g=e.killer.gateway
  e.npc_interval_minutes=480
  e.narrator.narrate=lambda *a,**kw:NarratorOutput(text='')
  if live:
   assert g.provider and g.config.base_url.rstrip('/')=='https://api.deepseek.com'
   g.provider.client.event_hooks['request'].append(guard)
  g.config.prefer_json_schema=False;g.config.max_retries=1
  g.config.soft_token_limit_per_game=350000;g.config.hard_token_limit_per_game=400000
  log=[];calls=[];turns=[];ends=[];L=install(e,new,gm,log)
  orig=g._log
  def audit(gid,k,sp,up,o,m,start,valid):
   calls.append([k,not m.get('fallback',False),m.get('total_tokens',0)])
   orig(gid,k,sp,up,o,m,start,valid)
  g._log=audit
  s=e.new_game(seed=seed)
  start=[s.affection,s.trust,s.suspicion];end=''
  def save():
   data=dict(seed=seed,role=roles[role],tag=tag,start=start,final=[s.affection,s.trust,s.suspicion],day=s.day,status=s.status.value,reason=end or s.ending_reason,minutes=s.elapsed_minutes,clues=s.discovered_clues,inventory=s.inventory,log=log,turns=turns,verdicts=ends,calls=calls,promises=L.promises,events=[[x.sequence,x.day,x.event_type,x.message] for x in s.events])
   path.write_text(json.dumps(data,ensure_ascii=False,default=str))
  def choose():
   view=dict(personality_goal=roles[role],day=s.day,slot=s.slot.value,room=s.player_room,together=s.player_room==s.killer_room,inventory=s.inventory,known=s.discovered_clues,visible=[x.message[:240] for x in s.events if x.visible_to_player][-12:],previous=turns[-5:],local_ids=sorted(set(x['target'] for x in available_actions(s,e.case) if x.get('target'))),adjacent=e.case.map.rooms.get(s.player_room,[]),escape_pending=s.escape_pending)
   if tag.startswith('redo'):
    view.pop('local_ids');view.pop('adjacent');view['examples']=available_actions(s,e.case)
   if s.escape_pending:
    view['select_name_in_target']=sorted(set([e.case.fake_identity['name']]+e.case.suspects))
   for _ in range(5):
    r=g.generate_json(Choice,'你是五天互動故事中的玩家，每時段決定下一步。扮演給定性格，根據當前可見局勢自行決策。只輸出一個行動，target填目標ID或空字串，text寫實際說的話或嘗試的動作，不寫私下推理。若有select_name_in_target，必須從中原樣選一個填入target。亦可自由描述其他方案。escape_pending為真時用accuse提交最終人名。只輸出JSON。',json.dumps(view,ensure_ascii=False,default=str),lambda:Choice(action='wait'),game_id=s.game_id,call_type='player')
    if not live:return r
    if g.latest_calls[s.game_id]['player']['fallback']:continue
    if s.escape_pending and (r.action!='accuse' or r.target not in view['select_name_in_target']):continue
    return r
   raise RuntimeError('no valid player output')
  def play():
   nonlocal s
   r=choose()
   a=A(action=r.action,target=r.target or None,text=r.text[:950],speech=r.text[:950] if r.action in ['talk','social','confront'] else None)
   z=e.submit_action(s,a);s=z.state
   turns.append([s.day,a.action,a.target,a.text,z.outcome,z.player_message[:180],s.player_room])
  for ix in range(15):
   if s.status.value!='ongoing' or end:break
   day=s.day;slot=s.slot
   play()
   if s.escape_pending:play()
   if s.status.value=='ongoing' and not s.escape_pending and (ix%3==2 or turns[-1][1]=='freeform'):
    v=judge(e,s,turns[-1]);ends.append(v)
    if v['accepted']:end=v['title']
   if s.status.value=='ongoing' and not end:
    e._close_dialogue_session(s)
    if not s.night_pending and slot==s.slot and day==s.day:e._advance_time(s,480-s.elapsed_minutes%480)
    if s.night_pending:s=e.finish_night(s).state
   save()
   if ix%3==2:print(tag,day,s.status.value,len(calls),flush=True)
  save()
def safe(t):
 try:run(t)
 except Exception:traceback.print_exc()
with concurrent.futures.ThreadPoolExecutor(12) as pool:list(pool.map(safe,list(itertools.product(["love","fight"],[7,29,83]))+[("case",-29),("fight",-29),("wild",-29),("wild",-83)]))
