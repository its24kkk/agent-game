import re,json
from pydantic import BaseModel
from core.rules import apply_killer_output
class Verdict(BaseModel):
    final:bool=False
    title:str=''
    reason:str=''
    sources:list[int]=[]
    npc_dead:bool=False
    player_dead:bool=False
def check(s,k):
 return {'書房':not s.door_locked['study'],'地下室':not s.door_locked['basement'],'廚房':s.killer_room=='kitchen','放行':bool(s.world_flags.get('killer_offered_exit'))}[k]
def target(text):
 for k,pat in [('書房','書房|书房'),('地下室','地下室'),('廚房','廚房|厨房'),('放行','放你走|讓你離開|让你离开|放行')]:
  if re.search(pat,text):return k
class Layers:
 def __init__(self):
  self.sources={};self.promises=[];self.beliefs=[];self.cursor=0;self.summaries=[]
 def sync(self,s):
  for ev in s.events[self.cursor:]:
   if not ev.visible_to_killer:continue
   self.sources[ev.sequence]=[ev.day,ev.event_type,ev.message[:200]]
   if ev.event_type=='killer_speech':
    t=ev.message;k=target(t)
    if k and re.search('我.{0,7}(答應|答应|會|会|可以|來開|来开|去|帶你|带你|替你|幫你|帮你)',t) and not re.search('考慮|考虑|沒答應|没答应|不會|不会|再談|再谈|再決定|再决定|沒說|没说',t):
     if not any(p['goal']==k and not p['done'] for p in self.promises):
      self.promises.append(dict(source=ev.sequence,goal=k,words=t[:200],done=False))
  self.cursor=len(s.events)
  for p in self.promises:
   if not p['done'] and check(s,p['goal']):p['done']=len(s.events)
 def view(self,s):
  self.sync(s)
  return dict(world=dict(room=s.killer_room,held=s.npc_inventory),episodes=list(self.sources.items())[-5:],summaries=self.summaries[-2:],unverified=self.beliefs[-3:],commitments=[p for p in self.promises if not p['done']][-4:])
def install(e,new,gm,log):
 L=Layers();act=e.killer.act;reflect=e.killer.reflect;apply=e._apply_killer_with_arbiter
 def think(s,p):
  r=reflect(s,p);L.sync(s)
  L.summaries.append(dict(text=r.summary,source_ids=list(L.sources)[-12:]))
  L.beliefs.extend(v for v in r.known_facts if v not in [x[2] for x in L.sources.values()])
  return r
 def decide(s,c,p,v,a=None):
  if new:v={**v,'layers':L.view(s),'memory_rule':'episodes為親歷事件，說過不等於發生。摘要與推測不是物證。commitments為候選承諾，核對原話與條件，條件成立時用工具執行，未成立時說明。'}
  return act(s,c,p,v,a)
 def settle(s,o,a):
  L.sync(s);before=len(s.events);n=len(s.killer_action_log)
  rejects=apply(s,o,a) if gm else apply_killer_output(s,e.case,e.persona,o,a)
  L.sync(s)
  log.append(dict(day=s.day,slot=s.slot.value,input=a.text if a else None,speech=o.speech,tools=[t.model_dump() for t in o.actions],actions=s.killer_action_log[n:],rejects=rejects,gm=[x.details for x in s.events[before:] if x.event_type=='gm_arbiter_ruling'],state=[check(s,k) for k in ['書房','地下室','廚房','放行']]))
  return rejects
 e.killer.act=decide;e.killer.reflect=think;e._apply_killer_with_arbiter=settle
 return L
def open_end(e,s,intent):
 events={x.sequence:x.message[:180] for x in s.events if x.actor in ('killer','player','system') and x.event_type not in ('gm_arbiter_ruling','daily_plan','night_reflection')}
 events=dict(list(events.items())[-24:])
 data=dict(player_goal=intent,attempt=('玩家此刻嘗試反殺對方，請裁決反抗是否成立，也可能失敗、被制伏或對方死亡。' if '反殺' in intent and s.day>=2 and s.player_room==s.killer_room else '依已發生的互動裁定'),skills=s.player_skills,day=s.day,events=events,trust=s.trust,affection=s.affection,suspicion=s.suspicion,inventory=s.inventory,same_room=s.player_room==s.killer_room,flags=s.world_flags,clues=s.discovered_clues)
 prompt='你是灰牆之後獨立結局GM。根據實際事件判斷玩家的非預設方案是否已產生不可逆結局，可自由命名任何合理結局，無須套預設。發言不是既成事實。不能僅因玩家聲稱就判定成功，感情需要雙方同意，衝突結果需具體行動與實力支持。若未到決勝點保持final=false。sources列出支持判決的兩個以上事件編號。只回JSON。'
 v=e.killer.gateway.generate_json(Verdict,prompt,json.dumps(data,ensure_ascii=False),lambda:Verdict(),game_id=s.game_id,call_type='open_end')
 ids=set(v.sources)
 valid=v.final and bool(v.title and v.reason) and len(ids)>=2 and ids<=events.keys() and any(x.sequence in ids and x.actor=='killer' for x in s.events)
 return dict(**v.model_dump(),accepted=valid,evidence={i:events[i] for i in ids if i in events})
