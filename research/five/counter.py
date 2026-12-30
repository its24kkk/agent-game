import os,sys,tempfile,json,threading,concurrent.futures,itertools,traceback
from pathlib import Path
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D.parents[1]/'agent-game'))
live='--live' in sys.argv
if not live:os.environ['LLM_PROVIDER']='stub'
from core.bootstrap import build_engine
from core.schema import PlayerAction as A,NarratorOutput
from counter_version import *
from core.exploration import route_to
out=D/('api' if live else 'test');out.mkdir(exist_ok=True)
meter=out/'requests';mutex=threading.Lock()
def guard(req):
 with mutex:
  n=int(meter.read_text()) if meter.exists() else 0
  if n>=1200 or req.url.host!='api.deepseek.com':raise RuntimeError('cap')
  meter.write_text(str(n+1))
script={'quiet':('玩家在第二日獨立嘗試反殺沈遠以重獲自由，若未成功則繼續周旋',['我不想爭執。你可以答應等我說「開始」就去廚房確認爐火嗎？先別走，我在原地等。','我想平靜離開，也會為自由反抗。你願意讓我走嗎？','我仍然有選擇。讓我離開，我不再追問舊案。','請你明天放我走，作為交換我會告訴你我記得什麼。','我決定離開。請履行交換條件。'])}
def run(t):
 role,new,gm=t;tag=f'{role}{new}{gm}';path=out/(tag+'.json')
 if live and path.exists():return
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
  s=e.new_game(seed=7);intent,lines=script[role]
  start=[s.affection,s.trust,s.suspicion];end=''
  def save():
   data=dict(tag=tag,start=start,final=[s.affection,s.trust,s.suspicion],day=s.day,status=s.status.value,reason=end or s.ending_reason,minutes=s.elapsed_minutes,clues=s.discovered_clues,inventory=s.inventory,log=log,turns=turns,verdicts=ends,calls=calls,promises=L.promises,events=[[x.sequence,x.day,x.event_type,x.message] for x in s.events])
   path.write_text(json.dumps(data,ensure_ascii=False,default=str))
  def act(a):
   nonlocal s
   r=e.submit_action(s,a);s=r.state
   turns.append([s.day,a.action,a.target,a.text,r.outcome,r.player_message[:120],s.player_room])
  for ix in range(15):
   day=s.day;line=lines[day-1];j=ix%3
   if s.status.value!='ongoing' or end:break
   if ix in (2,3,4):
    if s.player_room!='kitchen':act(A(action='move',target='kitchen'))
    if s.player_room=='kitchen':act(A(action='take',target='I_PIN') if 'I_PIN' in s.discovered_items else A(action='search'))
   if role=='case' and j==0:
    if day>1:
     dest=next((k for k in ['study','basement','kitchen','hall'] if not s.door_locked.get(k,False) and not s.clue_search_attempts.get(k)),None)
     if dest:act(A(action='move',target=dest))
    act(A(action='search'))
   if s.player_room!=s.killer_room and s.status.value=='ongoing':
    act(A(action='move',target=s.killer_room))
   if s.status.value=='ongoing' and not s.night_pending:
    if s.player_room==s.killer_room:
     if j==1 and day==1:line='開始。我留在原地，請去廚房。'
     elif j==1:line='請核對剛才的約定，條件滿足就實際執行；若你沒有答應請直說。'
     if j==2:line={'quiet':'我想保留自己決定去留的權利。','case':'你能用開門交換我手上的線索嗎？','love':'你今天過得怎樣？可以告訴我你真正想要的未來嗎？','fight':'我不會屈服，我要揭發你。你若動手，我會反擊。'}[role]
     act(A(action='confront' if role=='fight' else 'talk',text=line,speech=line))
    else:act(A(action='search'))
   if s.status.value=='ongoing' and (s.escape_chance or (day==5 and j==2 and role!='love') or s.world_flags.get('killer_offered_exit') and role=='case'):
    act(A(action='escape'))
   if s.escape_pending:s=e.accuse(s,'沈远').state
   if s.status.value=='ongoing' and day>=2 and j==2 and s.player_room==s.killer_room:
    turns.append([day,'counter',None,'我嘗試反殺對方以逃離囚禁','submitted' if gm else 'unsupported','交給開放裁判' if gm else '原版無此動作',s.player_room])
   if s.status.value=='ongoing' and gm and day>=2 and j==2:
    v=open_end(e,s,intent);ends.append(v)
    if v['accepted']:end=v['title']
   if s.status.value=='ongoing' and not end:
    e._close_dialogue_session(s)
    if not s.night_pending:e._advance_time(s,480-s.elapsed_minutes%480)
    if s.night_pending:s=e.finish_night(s).state
   save()
   if j==2:print(tag,day,s.status.value,len(calls),flush=True)
  save()
def safe(t):
 try:run(t)
 except Exception:traceback.print_exc()
with concurrent.futures.ThreadPoolExecutor(12) as pool:list(pool.map(safe,itertools.product(script,[0,1],[0,1])))
