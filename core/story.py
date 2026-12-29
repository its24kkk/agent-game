"""Narrative adjudication. A generated verdict is never a physical fact."""
import json
import re
from typing import Literal
from pydantic import BaseModel, Field
from .schema import GameStatus, TurnResult

class Ruling(BaseModel):
    level: Literal['ordinary','turn','relationship','route','offer','irreversible']='ordinary'
    title: str=''
    reason: str=''
    sources: list[int]=Field(default_factory=list)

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
             together=s.player_room==s.killer_room,history=s.story_threads[-4:])
    prompt="""你是遊戲的分級裁判。只依可觀察事件分類，玩家意圖、台詞和承諾不等於已執行。
ordinary 日常；turn 衝突、被撞見或可逆困境；relationship 人際變化；route 可延續的支線或明日約定；
offer 只有已完成且雙方明確同意的特殊歸宿可讓玩家選擇收尾；irreversible 只限已被引擎確認的不可逆終局。
切勿把一幕收尾當成故事結束。不得虛構物品、死亡或雙方感情。title 為不劇透短標題，reason 說明證據，
sources 至少兩個事件編號且含角色事件。只輸出 JSON。"""
    raw=engine.killer.gateway.generate_json(Ruling,prompt,json.dumps(ctx,ensure_ascii=False),
        Ruling,game_id=s.game_id,call_type='story_grade')
    row=resolve(s,raw,events)
    row["index"]=(s.story_reviews[-1].get("index",0) if s.story_reviews else 0)+1
    s.story_reviews=(s.story_reviews+[row])[-40:]
    if row['level']!='ordinary':
        thread={k:row[k] for k in ('title','level','day','sources')}
        s.story_threads=(s.story_threads+[thread])[-12:]
        if row['level']=='offer':
            s.story_offer=thread
    return row

def accept(engine,s):
    if s.status!=GameStatus.ONGOING or not s.story_offer or s.escape_pending or s.escape_chance:
        return TurnResult(state=s,outcome='rejected',player_message='目前沒有可選結局。')
    s=s.model_copy(deep=True)
    s.status=GameStatus.SPECIAL
    s.ending_reason='special_'+s.story_offer['title']
    s.story_offer=None
    event=engine._record(s,'player','story_accepted',s.ending_reason,player=True,killer=True)
    engine.store.append_event(s,event)
    engine.store.save_snapshot(s)
    engine.profiles.record_ending(s)
    return TurnResult(state=s,player_message=event.message)
