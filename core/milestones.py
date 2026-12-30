"""Ordered obligations. A location alone never proves the whole agreement."""
from typing import Literal
from pydantic import BaseModel, Field

class Step(BaseModel):
    kind: Literal['meet','unlock','item','clue','confirm']
    target: str = ''
    goal: str = Field(min_length=1,max_length=120)
    day: int = Field(default=0,ge=0,le=5)

def plan(p,v,s):
    steps=[x.model_dump() for x in v.steps]
    kind={'travel':'meet','unlock':'unlock'}.get(p['effect'])
    if kind and not any(x['kind']==kind and x['target']==p['target'] for x in steps):
        steps.insert(0,dict(kind=kind,target=p['target'],goal='核驗約定地點或門鎖',day=0))
    if not v.settled and (not steps or steps[-1]['kind']!='confirm'):
        steps.append(dict(kind='confirm',target='',goal=p['terms'],day=0))
    p.update(steps=steps,created_at=max(p['sources']),settled=v.settled)

def advance(p,s,case,persona,unlock,proof=()):
    for i,x in enumerate(p['steps']):
        if 'at' in x:continue
        if s.day<x['day']:return False
        kind,t=x['kind'],x['target']
        anchor=p['steps'][i-1]['at'] if i else p['created_at']
        together=s.player_room==s.killer_room
        if kind=='meet':
            ok=together and s.player_room==t
        elif kind=='unlock':
            ok=not s.door_locked.get(t,True)
            if not ok and p['effect']=='unlock' and t==p['target']:
                ok=together and unlock(s,case,persona,t)
        elif kind=='item':
            ok=t in s.inventory
        elif kind=='clue':
            ok=t in s.discovered_clues
        else:
            evidence=[e for e in s.events if e.sequence in proof and e.sequence>anchor
                      and e.visible_to_player and e.visible_to_killer and e.event_type in
                      ('player_talk','player_social','player_confront','killer_speech')]
            if not {'player','killer'}<={e.actor for e in evidence}:return False
            x['evidence']=[e.sequence for e in evidence]
            ok=True
        if not ok:return False
        x.update(at=s.events[-1].sequence,verified_day=s.day)
    return True
