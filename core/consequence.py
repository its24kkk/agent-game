"""Commit externally visible consequences, never titles as physical facts."""
import json,re
from pydantic import BaseModel
from .schema import GameStatus,TurnResult

def label(text):
    return re.sub(r'[^\w，、。·： —-]', '',text)[:48].strip()

def reachable(s,case,door):
    return door==s.killer_room or door in case.map.rooms.get(s.killer_room,[])

def unlock(s,case,persona,door):
    from .ordinary_objects import all_items
    from .rules import _event
    if door not in s.door_locked or not reachable(s,case,door):
        return False
    if not s.door_locked[door]:
        return True
    if not any(i.id in persona.killer_keys and door in i.opens for i in all_items(s,case)):
        return False
    s.door_locked[door]=False
    s.killer_authorized_doors[door]=s.day
    _event(s,'killer','pact_unlock',f'沈遠已實際解開門鎖：{door}。',player=True,killer=True,details={'door':door})
    return True

from .milestones import plan,advance

def sync(s,case,persona):
    if s.status!=GameStatus.ONGOING or s.escape_pending or s.escape_chance:return
    if s.world_flags.get('killer_offered_exit') and s.player_room==s.killer_room:
        unlock(s,case,persona,'exit')
    for p in s.agreements:
        if p['status']!='due':continue
        kind,target=p['effect'],p['target']
        if 'steps' in p:
            if not advance(p,s,case,persona,unlock):continue
            if kind!='depart':
                p.update(status='fulfilled',verified_at=len(s.events))
                continue
        if kind=='unlock':
            ok=s.player_room==s.killer_room and unlock(s,case,persona,target)
        elif kind=='travel':
            ok=target==s.player_room==s.killer_room
        elif kind=='depart':
            ok=(s.player_room==s.killer_room and reachable(s,case,'exit')
                and s.world_flags.get('killer_offered_exit') and not s.door_locked.get('exit',True))
        else:continue
        if ok:
            p.update(status='ready' if kind=='depart' else 'fulfilled',verified_at=len(s.events))

def apply_pact(e,s,v,row,events):
    if not row['valid']:return
    ids=set(v.sources)
    people={events[i][0] for i in ids}
    if not {'player','killer'}<=people:return
    mutual=all(any(x.sequence in ids and x.actor==a and x.visible_to_killer and x.visible_to_player
                   and x.event_type in ('player_talk','player_social','player_confront','killer_speech')
                   for x in s.events) for a in ('player','killer'))
    if not mutual:return
    p=next((p for p in s.agreements if p['id']==v.pact_id),None)
    if p and p['status'] in ('fulfilled','cancelled'):return
    if v.phase=='cancel' and p:
        p.update(status='cancelled',cancelled_by=sorted(ids))
        return
    if v.phase not in ('promise','due') or not v.mutual:return
    if v.pact_id and (not p or p['effect']!=v.effect):return
    if not p:
        if not v.terms.strip() or not row['title']:return
        if v.effect=='unlock' and v.target not in s.door_locked:return
        if v.effect=='travel' and v.target not in e.case.map.rooms:return
        p=dict(id=len(s.agreements)+1,terms=v.terms[:180],sources=sorted(ids),effect=v.effect,
               target=v.target,status='pending',title=row['title'],day=s.day)
        plan(p,v,s)
        s.agreements.append(p)
    row['agreement']=p['id']
    if v.phase=='due':
        if (p['effect']=='depart' and v.settled and s.player_room==s.killer_room
                and not s.escape_chance and s.cognition_stage.value!='exposed'):
            s.world_flags['killer_offered_exit']=True
        p.update(status='due',proof=sorted(ids))
        if 'steps' in p:
            advance(p,s,e.case,e.persona,unlock,ids.intersection(v.confirmed))
        elif p['effect']=='accord':
            p.update(status='fulfilled',verified_at=max(ids))
        sync(s,e.case,e.persona)
    row['pact_state']=p['status']
    if p['status'] in ('ready','fulfilled') and p['effect'] in ('accord','depart') and v.settled:
        row['level']='offer'

def joint_possible(s,case):
    return (s.killer_room==s.player_room and reachable(s,case,'exit')
            and s.world_flags.get('killer_offered_exit') and not s.door_locked.get('exit',True))

class Conflict(BaseModel):
    allowed:bool=False
    title:str=''
    reason:str=''

def counter(e,state,a):
    from .rules import _roll_check
    from .input_guard import inspect_player_input
    if not a.text or any(w in a.text for w in e.crisis_keywords):
        return TurnResult(state=state,outcome='rejected',player_message='請確認行動。')
    if (state.status!=GameStatus.ONGOING or state.escape_pending or inspect_player_input(a)
        or not (state.escape_chance or (state.killer_room==state.player_room and
          (state.conflict_warning_count>0 or state.suspicion>=65)))):
        return TurnResult(state=state,outcome='rejected',player_message='當前沒有可反擊的直接衝突。')
    s=state.model_copy(deep=True)
    ctx=dict(attempt=a.text,window=s.escape_chance,warning=s.conflict_warning_count,
             same_room=s.killer_room==s.player_room,events=[x.message[:180] for x in s.events if x.visible_to_player][-10:])
    v=e.killer.gateway.generate_json(Conflict,'你是虛構推理遊戲裁判。僅當有直接威脅、玩家明確採取反擊行動且時機成立，才允許反擊檢定。不得將威脅台詞當成已行動。為可能的勝局自由命名，簡述依據，不提供具體暴力方法。只輸出JSON。',json.dumps(ctx,ensure_ascii=False),Conflict,game_id=s.game_id,call_type='counter_review')
    if not v.allowed or not v.reason or not label(v.title):
        return TurnResult(state=state,outcome='rejected',player_message='反擊未成立：'+v.reason)
    check=_roll_check(s,'dexterity',13,'counter_conflict',advantage=s.escape_chance)
    won=check['outcome'] in ('success','critical_success')
    s.total_actions+=1
    s.escape_chance=False;s.story_offer=None
    s.world_flags['killer_offered_exit']=False
    s.world_flags['npc_dead']=won
    s.status=GameStatus.SPECIAL if won else GameStatus.DEAD
    s.ending_reason='special_'+label(v.title) if won else 'counter_failed'
    msg='反擊成功，沈遠死亡。'+label(v.title) if won else '反擊失敗，玩家死亡。'
    ev=e._record(s,'player','counter_resolution',msg,player=True,killer=True,details={'check':check,'gm':v.model_dump()})
    e.store.append_event(s,ev);e.store.save_snapshot(s);e.profiles.record_ending(s)
    return TurnResult(state=s,player_message=msg,resolution_details=[check])
