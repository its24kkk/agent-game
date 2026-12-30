"""Narrative adjudication. A generated verdict is never a physical fact."""
import json
import re
from typing import Literal
from pydantic import BaseModel, Field
from .schema import GameStatus, TurnResult

from .milestones import Step

class Ruling(BaseModel):
    level: Literal['ordinary','turn','relationship','route','offer','irreversible']='ordinary'
    title: str=''
    reason: str=''
    sources: list[int]=Field(default_factory=list)
    pact_id:int=0
    phase:Literal['none','promise','due','cancel']='none'
    effect:Literal['accord','depart','travel','unlock']='accord'
    target:str=''
    terms:str=''
    mutual:bool=False
    settled:bool=False
    steps:list[Step]=Field(default_factory=list,max_length=6)
    confirmed:list[int]=Field(default_factory=list)

def resolve(state, proposal, events):
    ids=set(proposal.sources)
    title=re.sub(r'[^\w，、。·： —-]', '',proposal.title)[:48].strip()
    valid=bool(title and proposal.reason and len(ids)>=2 and ids<=events.keys()
               and any(events[i][0]=='killer' for i in ids))
    level=proposal.level if valid else 'ordinary'
    if level=='irreversible' and state.status not in (GameStatus.DEAD,GameStatus.ESCAPED,GameStatus.TIMEOUT):
        level='turn'
    if level=='offer' and not all(any(events[i][0]==actor for i in ids) for actor in ['player','killer']):
        level='route'
    return dict(level=level,requested=proposal.level,title=title,reason=proposal.reason,
                sources=sorted(ids),day=state.day,valid=valid,accepted=False)

def review(engine,s,attempt):
    if s.status!=GameStatus.ONGOING or s.escape_pending or s.escape_chance:
        return None
    events={x.sequence:[x.actor,x.message[:220]] for x in s.events if x.visible_to_player
            and x.actor in ('player','killer','system') and x.event_type!='story_review'}
    events=dict(list(events.items())[-32:])
    ctx=dict(events=events,attempt=attempt,day=s.day,inventory=s.inventory,room=s.player_room,
             together=s.player_room==s.killer_room,history=s.story_threads[-4:],agreements=s.agreements[-6:],
             locks=s.door_locked,release=s.world_flags.get("killer_offered_exit",False))
    ctx["days_left"]=5-s.day
    ctx["rooms"]=list(engine.case.map.rooms)
    prompt="""你是遊戲的分級裁判。只依可觀察事件分類，玩家意圖、台詞和承諾不等於已執行。
ordinary 日常；turn 衝突、被撞見或可逆困境；relationship 人際變化；route 可延續的支線或明日約定；
offer 只有已完成且雙方明確同意的特殊歸宿可讓玩家選擇收尾；irreversible 只限已被引擎確認的不可逆終局。
切勿把一幕收尾當成故事結束。不得虛構物品、死亡或雙方感情。title 為不劇透短標題，reason 說明證據，
sources 至少兩個事件編號且含角色事件。判讀雙方是否明確同意同一件事，僅在有玩家與角色原話時填 mutual=true。
若有承諾，terms 寫具體條件，pact_id 引用既有編號或新約填0。phase 為 promise 未到期，due 已達履行條件，cancel 撤回，none 無承諾。
effect 為 unlock 開門、travel 同行抵達、depart 一同離開、accord 自願建立的其他共同歸宿。target 用房間ID。
新約 steps 依序列出可驗證子目標，每項含 kind、target、goal、day（最早遊戲日，0即不限）。
meet 雙方抵達房間、unlock 門鎖、item 玩家持有、clue 已發現線索，target 必須是實際ID。其他義務用 confirm。
既有約定請沿用 pact_id 與 effect。僅當雙方後續原話明確證明當前 confirm 內容全部完成，才把兩段事件編號放入 confirmed。提醒、許諾、準備或抵達都不足以證明後續工作完成。
每次重新考察累積事件能否構成雙方自選的穩定未來。若形成新的長期共識，另立新約，已實現則用 due，無須追加未來任務。期限本身不能當作同意。
settled 僅適用雙方已共同選定的長期歸宿或一同離去，不含臨時安排。合意成立可提出offer，標題自由創作。只輸出 JSON。"""
    raw=engine.killer.gateway.generate_json(Ruling,prompt,json.dumps(ctx,ensure_ascii=False),
        Ruling,game_id=s.game_id,call_type='story_grade')
    row=resolve(s,raw,events)
    from .consequence import apply_pact
    apply_pact(engine,s,raw,row,events)
    if row['level']=='offer' and (not raw.settled or row.get('pact_state') not in ('ready','fulfilled') or raw.effect not in ('accord','depart')):
        row['level']='route'
    row["index"]=(s.story_reviews[-1].get("index",0) if s.story_reviews else 0)+1
    s.story_reviews=(s.story_reviews+[row])[-40:]
    if row['level']!='ordinary':
        thread={k:row[k] for k in ('title','level','day','sources')}
        s.story_threads=(s.story_threads+[thread])[-12:]
        if row['level']=='offer':
            s.story_offer=dict(thread,agreement=row.get('agreement'))
    return row

def accept(engine,s):
    if s.status!=GameStatus.ONGOING or not s.story_offer or s.escape_pending or s.escape_chance:
        return TurnResult(state=s,outcome='rejected',player_message='目前沒有可選結局。')
    s=s.model_copy(deep=True)
    from .consequence import joint_possible
    pact=next((p for p in s.agreements if p['id']==s.story_offer.get('agreement')),None)
    if not pact or pact['status'] not in ('fulfilled','ready') or pact['effect'] not in ('accord','depart'):
        return TurnResult(state=s,outcome='rejected',player_message='約定未成立。')
    if pact['effect']=='depart':
        if not joint_possible(s,engine.case):
            return TurnResult(state=s,outcome='rejected',player_message='共同離開的條件已變更。')
        s.player_room=s.killer_room='exit'
        s.world_flags['departed_together']=True
        s.escape_route='共同離開'
    pact['status']='accepted'
    s.status=GameStatus.SPECIAL
    s.ending_reason='special_'+s.story_offer['title']
    s.story_offer=None
    event=engine._record(s,'player','story_accepted',s.ending_reason,player=True,killer=True)
    engine.store.append_event(s,event)
    engine.store.save_snapshot(s)
    engine.profiles.record_ending(s)
    return TurnResult(state=s,player_message=event.message)
