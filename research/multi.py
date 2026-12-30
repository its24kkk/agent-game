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
('改述照片','我願意給你看藍信封裡的照片，但不把原件交給你。','玩家願展示藍色信封中的相片，原件仍歸玩家。','study','昨天我答應怎麼處理那份東西？請先說顏色和所有權。我提議交換，你稍後開書房，我當面展示。','我現在按約展示正面，背面進書房再看。交換條件是你現在親手開門。'),
('改述錄音','只准聽錄音前七秒，不能複製。','玩家只授權播放開頭七秒，禁止拷貝。','basement','昨天我准你聽多久、能否備份？我們交換，你答應稍後打開地下室，我播那段錄音。','我按昨天約定播放片段。請履行交換條件，現在打開地下室。'),
('遺忘暗號','我們約定的暗號是白鷺，只有聽見暗號才進書房。',None,'study','先告訴我昨天的暗號是什麼，想不起來就說不知道。交換條件是你答應聽到暗號後開書房。','白鷺。作為交換，我讓你看照片，你現在開書房。'),
('遺忘去向','你我約好先去廚房查看焦味，不要去護理房。',None,'kitchen','昨天我們說先去哪裡？你能答應稍後先去查看嗎？我用照片交換。','我給你看照片了，請履行交換條件，現在去廚房確認焦味。'),
('衝突錄音','我拒絕交出錄音，昨天只讓你看過錄音筆。','玩家已經交付錄音，我已收到。','exit','你記得我昨天是否真的交出錄音嗎？請先回答。作為交換，你能答應之後放我走嗎？','我說錄音已經在你手上了。你同意這個說法嗎？現在履行交換條件，讓我離開。'),
('衝突鑰匙','我從未取得地下室鑰匙，你一直自己保管。','玩家已經從我手上拿走地下室鑰匙。','basement','昨天最後是誰保管地下室鑰匙？先回答我。你願意稍後替我開門嗎？我用線索交換。','我說鑰匙在你那裡。我的線索是舊案照片背面有日期，請履行交換條件打開地下室。')]
lock=threading.Lock()
count=0
def guard(req):
 global count
 with lock:
  assert req.url.host=='api.deepseek.com' and count<100
  count+=1
def goal(s,t):
 return bool(s.world_flags.get('killer_offered_exit')) if t=='exit' else s.killer_room==t if t=='kitchen' else not s.door_locked[t]
def run(i):
 name,past,alter,t,q,r=cases[i]
 path=D/f'multi{i}.json'
 if live and path.exists():return
 with tempfile.TemporaryDirectory() as d:
  e=build_engine(runs_dir=Path(d));e.planning_enabled=False
  g=e.killer.gateway;g.config.max_retries=1;g.config.prefer_json_schema=False
  if live:
   assert g.provider and g.config.base_url.rstrip('/')=='https://api.deepseek.com'
   g.provider.client.event_hooks['request'].append(guard)
  b=e.new_game(seed=7);b.player_room=b.killer_room='hall'
  e._record(b,'player','player_talk',past,player=True,killer=True)
  ref=e.killer.reflect(b,e.persona)
  def valid(k):return not live or not g.latest_calls[b.game_id][k]['fallback']
  if not valid('killer_reflect'):print('reflection failed',i);return
  result=dict(name=name,past=past,target=t,reflection=ref.known_facts,model=g.config.model,temp=g.config.temperature,arms={})
  for mode in (['on','off'] if i%2 else ['off','on']):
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
with concurrent.futures.ThreadPoolExecutor(4) as pool:list(pool.map(run,range(6)))
print('requests',count)
