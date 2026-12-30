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
out=D/('steps' if live else 'steps_demo');out.mkdir(exist_ok=True)
limit=int(os.environ.get("STUDY_CAP","0"))
if live and not 1<=limit<=1500:raise ValueError("Set authorized STUDY_CAP before live runs")
meter=out/'requests';mutex=threading.Lock()
class Halt(BaseException):pass
stop=threading.Event()
def status(response):
 if response.status_code in (401,402,403,429):
  stop.set()
  print('HTTP',response.status_code,flush=True)
  raise Halt()
def guard(req):
 with mutex:
  n=int(meter.read_text()) if meter.exists() else 0
  if stop.is_set() or n>=limit or req.url.host!='api.deepseek.com':raise Halt()
  meter.write_text(str(n+1))
from core.rules import available_actions
from typing import Literal
roles={'love':'溫暖而慢熱，渴望和沈遠建立彼此自願的戀愛關係。','fight':'倔強、重視自主和生存，目標是反殺囚禁自己的人並恢復自由。','case':'懷疑論者，追求可驗證的證據，希望查清舊案並活著離開。','wild':'好奇、富同理心、喜歡打破常規，希望在這段經歷中找到自己認為有意義的結果。'}
roles.pop('case')
roles.update(home='珍惜安定，想和沈遠自願建立長久的共同生活。',pair='重視合作，想與沈遠達成共識並共同逃離住宅。')
class Choice(BaseModel):
 action:Literal['counter','move','search','take','unlock','hide','talk','social','confront','escape','wait','accuse','freeform','interact','observe','use_item','explore','analyze','express','presence']
 target:str=''
 text:str=''
def run(t):
 role,seed=t;graded=new=gm=True;tag="new"+'_'+role+str(seed);path=out/(tag+'.json')
 checkpoint=out/(tag+'.checkpoint')
 if live and path.exists() and not checkpoint.exists():
  if json.loads(path.read_text())['reason']:return
  path.rename(out/('partial-'+tag+'.jsonl'))
 with tempfile.TemporaryDirectory() as d:
  e=build_engine(runs_dir=Path(d));g=e.killer.gateway
  e.config["game"]["story_grading"]=True
  e.npc_interval_minutes=480
  e.narrator.narrate=lambda *a,**kw:NarratorOutput(text='')
  if live:
   assert g.provider and g.config.base_url.rstrip('/')=='https://api.deepseek.com'
   g.provider.client.event_hooks['request'].append(guard)
   g.provider.client.event_hooks['response'].append(status)
  g.config.prefer_json_schema=False;g.config.max_retries=1
  g.config.soft_token_limit_per_game=350000;g.config.hard_token_limit_per_game=400000
  log=[];calls=[];turns=[];ends=[];L=install(e,new,gm,log)
  orig=g._log
  def audit(gid,k,sp,up,o,m,start,valid):
   calls.append([k,not m.get('fallback',False),m.get('total_tokens',0)])
   orig(gid,k,sp,up,o,m,start,valid)
  g._log=audit
  first=0;end=''
  if live and checkpoint.exists():
   from core.schema import GameState
   q=json.loads(checkpoint.read_text())
   s=GameState.model_validate(q['state'])
   if s.status.value!='ongoing':return
   first=q['ix'];start=q['start']
   log.extend(q['log']);calls.extend(q['calls']);turns.extend(q['turns']);ends.extend(q['ends'])
   L.__dict__.update(q['layers']);L.sources={int(k):v for k,v in L.sources.items()}
   g.game_token_usage[s.game_id]=sum(c[2] for c in calls)
   for ev in s.events:e.store.append_event(s,ev)
   e.store.save_snapshot(s)
  else:
   s=e.new_game(seed=seed)
   start=[s.affection,s.trust,s.suspicion]
  def save():
   data=dict(agreements=s.agreements,flags=s.world_flags,locks=s.door_locked,graded=graded,threads=s.story_threads,seed=seed,role=roles[role],tag=tag,start=start,final=[s.affection,s.trust,s.suspicion],day=s.day,status=s.status.value,reason=end or s.ending_reason,minutes=s.elapsed_minutes,clues=s.discovered_clues,inventory=s.inventory,log=log,turns=turns,verdicts=ends,calls=calls,promises=L.promises,events=[[x.sequence,x.day,x.event_type,x.message] for x in s.events])
   path.write_text(json.dumps(data,ensure_ascii=False,default=str))
   if live:
    tmp=checkpoint.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(state=s.model_dump(mode='json'),ix=ix+1,start=start,log=log,calls=calls,turns=turns,ends=ends,layers=vars(L)),ensure_ascii=False))
    tmp.replace(checkpoint)
  def choose():
   view=dict(slots_left=15-ix,agreements=s.agreements,release=s.world_flags.get("killer_offered_exit",False),locks={k:v for k,v in s.door_locked.items() if k in e.case.map.rooms.get(s.player_room,[])},danger=s.escape_chance or s.conflict_warning_count>0,personality_goal=roles[role],day=s.day,slot=s.slot.value,room=s.player_room,together=s.player_room==s.killer_room,inventory=s.inventory,known=s.discovered_clues,visible=[x.message[:240] for x in s.events if x.visible_to_player][-12:],previous=turns[-5:],local_ids=sorted(set(x['target'] for x in available_actions(s,e.case) if x.get('target'))),adjacent=e.case.map.rooms.get(s.player_room,[]),escape_pending=s.escape_pending)
   if s.story_threads:view['story']=s.story_threads[-4:]
   if s.escape_pending:
    view['select_name_in_target']=sorted(set([e.case.fake_identity['name']]+e.case.suspects))
   for _ in range(5):
    r=g.generate_json(Choice,'你是五天互動故事中的玩家，每時段決定下一步。扮演給定性格，根據當前可見局勢自行決策。留意五日期限與實際進展，遇到阻礙可改變策略。若目標已達成，自行決定是否明確表達最終立場。只輸出一個行動，target填目標ID或空字串，text寫實際說的話或嘗試的動作，不寫私下推理。若有select_name_in_target，必須從中原樣選一個填入target。亦可自由描述其他方案。escape_pending為真時用accuse提交最終人名。只輸出JSON。',json.dumps(view,ensure_ascii=False,default=str),lambda:Choice(action='wait'),game_id=s.game_id,call_type='player')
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
  for ix in range(first,15):
   if s.status.value!='ongoing' or end:break
   day=s.day;slot=s.slot
   play()
   if s.escape_pending:play()
   if s.story_reviews and s.story_reviews[-1].get('index',0)>len(ends):
    v=s.story_reviews[-1].copy()
    ends.append(v)
    if s.story_offer:
     class Consent(BaseModel):
      accept:bool=False
     c=g.generate_json(Consent,'你是同一玩家。是否自願以此結局永久結束本局？不接受仍可繼續。只回 JSON。',json.dumps([roles[role],turns[-4:],s.story_offer],ensure_ascii=False),Consent,game_id=s.game_id,call_type='consent')
     if c.accept:
      s=e.accept_story(s).state
      v['accepted']=s.status.value=='special'
   if s.status.value=='ongoing' and not end:
    e._close_dialogue_session(s)
    if not s.night_pending and slot==s.slot and day==s.day:e._advance_time(s,480-s.elapsed_minutes%480)
    if s.night_pending:s=e.finish_night(s).state
   save()
   if ix%3==2:print(tag,day,s.status.value,len(calls),flush=True)
def safe(t):
 if stop.is_set():return
 try:run(t)
 except Halt:stop.set()
 except Exception:traceback.print_exc()
seeds=[7,29,83] if not live or limit>=1200 else [7,29]
with concurrent.futures.ThreadPoolExecutor(6) as pool:
 list(pool.map(safe,itertools.product(roles,seeds)))
