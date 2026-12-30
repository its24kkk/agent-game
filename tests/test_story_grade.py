import pytest
from core.bootstrap import build_engine
from core.schema import GameStatus,PlayerAction
from core.story import Ruling,resolve

@pytest.fixture
def setup(tmp_path,monkeypatch):
 monkeypatch.setenv('LLM_PROVIDER','stub')
 e=build_engine(runs_dir=tmp_path)
 s=e.new_game(seed=7)
 e._record(s,'player','player_talk','我們明天繼續',player=True,killer=True)
 e._record(s,'killer','killer_speech','好',player=True,killer=True)
 return e,s

@pytest.mark.parametrize('title',['帳目已抄，回房約定明日','钥匙被当面撞见','困守牢房，无路可逃'])
def test_continues(setup,title,monkeypatch):
 e,s=setup
 ids=[x.sequence for x in s.events[-2:]]
 monkeypatch.setattr(e.killer.gateway,'generate_json',lambda *a,**kw:Ruling(level='irreversible',title=title,reason='誤判',sources=ids))
 assert e.review_story(s,[])['level']=='turn'
 assert e.store.load_latest(s.game_id).story_threads[-1]['title']==title
 assert e.accept_story(s).outcome=='rejected'
 assert s.status==GameStatus.ONGOING

@pytest.mark.parametrize('level',['relationship','turn','route','offer'])
def test_grades(setup,level,monkeypatch):
 e,s=setup
 ids=[x.sequence for x in s.events[-2:]]
 monkeypatch.setattr(e.killer.gateway,'generate_json',lambda *a,**kw:Ruling(phase='due' if level=='offer' else 'none',terms='自願相伴',mutual=True,settled=level=='offer',level=level,title='共守承諾',reason='雙方同意',sources=ids))
 assert e.review_story(s,[])['level']==level
 assert s.status==GameStatus.ONGOING
 r=e.accept_story(s)
 assert (r.state.status==GameStatus.SPECIAL)==(level=='offer')
 assert e.accept_story(r.state).outcome=='rejected'
 assert resolve(s,Ruling(level='offer',title='偽造',reason='x',sources=[1,9999]),{})['level']=='ordinary'

def test_optional_is_explicit_and_idempotent(setup,monkeypatch):
 e,s=setup
 ids=[x.sequence for x in s.events[-2:]]
 monkeypatch.setattr(e.killer.gateway,'generate_json',lambda *a,**kw:Ruling(phase='due',terms='共同生活',mutual=True,settled=True,level='offer',title='新生活',reason='彼此同意',sources=ids))
 e.review_story(s,[])
 assert s.status==GameStatus.ONGOING
 assert e.accept_story(s).state.status==GameStatus.SPECIAL
 assert e.accept_story(s).outcome=='rejected'
 assert e.profiles.load()['total_games']==1
 assert '新生活' in e.profiles.gallery_markdown()

def test_legacy_save(setup):
 from core.schema import GameState
 e,s=setup
 old=s.model_dump(exclude={'story_reviews','story_threads','story_offer'})
 assert not GameState.model_validate(old).story_reviews

def test_turn_hook(setup,monkeypatch):
 e,s=setup
 s.killer_room=s.player_room='hall'
 g=e.killer.gateway
 monkeypatch.setattr(g,'provider',object())
 ids=[x.sequence for x in s.events[-2:]]
 def response(schema,sys,user,fallback,**kw):
  if schema is Ruling:return Ruling(level='relationship',title='共同記帳',reason='互相了解',sources=ids)
  return fallback()
 monkeypatch.setattr(g,'generate_json',response)
 r=e.submit_action(s,PlayerAction(action='talk',text='再一起記帳吧'))
 assert r.state.status==GameStatus.ONGOING
 assert r.state.story_threads[-1]['level']=='relationship'
 assert e.submit_action(r.state,PlayerAction(action='wait')).outcome=='executed'

@pytest.mark.parametrize('effect,title',[('accord','我們的第一場約會'),('accord','一起經營旅店'),('depart','兩人搭上夜車')])
def test_voluntary_outcome(setup,monkeypatch,effect,title):
 e,s=setup
 s.player_room=s.killer_room='hall'
 ids=[x.sequence for x in s.events[-2:]]
 v=Ruling(level='offer',effect=effect,title=title,terms=title,mutual=True,settled=True,phase='due',sources=ids,reason='共同決定')
 monkeypatch.setattr(e.killer.gateway,'generate_json',lambda *a,**kw:v)
 e.review_story(s,[])
 assert s.status==GameStatus.ONGOING
 result=e.accept_story(s)
 assert result.state.ending_reason=='special_'+title
 if effect=='depart':
  assert not result.state.door_locked['exit']
  assert result.state.player_room==result.state.killer_room=='exit'
  assert result.state.world_flags['departed_together']

def test_permit_and_position(setup):
 from core.consequence import sync
 e,s=setup
 s.killer_room=s.player_room='kitchen'
 s.world_flags['killer_offered_exit']=True
 sync(s,e.case,e.persona)
 assert s.door_locked['exit']
 s.killer_room=s.player_room='hall'
 sync(s,e.case,e.persona.model_copy(update={'killer_keys':[]}))
 assert s.door_locked['exit']
 sync(s,e.case,e.persona)
 assert not s.door_locked['exit']
 sync(s,e.case,e.persona)
 assert sum(ev.event_type=='pact_unlock' for ev in s.events)==1

def test_bad_offer_does_not_end(setup,monkeypatch):
 e,s=setup
 ids=[x.sequence for x in s.events[-2:]]
 monkeypatch.setattr(e.killer.gateway,'generate_json',lambda *a,**kw:Ruling(level='offer',title='臨時碰面',reason='尚未同意',sources=ids))
 e.review_story(s,[])
 assert not s.story_offer and s.status==GameStatus.ONGOING

def test_counter_rolls(setup,monkeypatch):
 from core.consequence import Conflict
 e,s=setup
 s.killer_room=s.player_room='hall'
 monkeypatch.setattr(e.killer.gateway,'generate_json',lambda *a,**kw:Conflict(allowed=True,title='暴雨過後',reason='直接衝突'))
 a=PlayerAction(action='counter',text='我反擊')
 assert e.submit_action(s,a).outcome=='rejected'
 s.conflict_warning_count=1
 outcomes=set()
 for i in range(20):
  b=s.model_copy(deep=True);b.seed=i
  r=e.submit_action(b,a)
  outcomes.add(r.state.status)
  assert r.state.world_flags['npc_dead']==(r.state.status==GameStatus.SPECIAL)
 assert outcomes=={GameStatus.DEAD,GameStatus.SPECIAL}

def test_visit_requires_new_evidence(setup,monkeypatch):
    e,s=setup
    s.player_room=s.killer_room='hall'
    ids=[x.sequence for x in s.events[-2:]]
    v=Ruling(level='route',effect='travel',target='hall',title='探病',terms='一起見病人',
             mutual=True,phase='due',sources=ids,reason='約定')
    monkeypatch.setattr(e.killer.gateway,'generate_json',lambda *a,**kw:v)
    e.review_story(s,[])
    p=s.agreements[0]
    assert p['status']=='due' and 'at' in p['steps'][0] and 'at' not in p['steps'][1]
    v.pact_id=1
    v.confirmed=ids
    e.review_story(s,[])
    assert p['status']=='due'
    e._record(s,'player','player_talk','已見到病人',player=True,killer=True)
    v.sources=[ids[-1],s.events[-1].sequence]
    v.confirmed=v.sources
    e.review_story(s,[])
    assert p['status']=='due'
    e._record(s,'killer','killer_speech','我們都已見過病人了',player=True,killer=True)
    v.sources=[x.sequence for x in s.events[-2:]]
    v.confirmed=v.sources
    e.review_story(s,[])
    assert p['status']=='fulfilled' and p['steps'][1]['evidence']==v.sources

def test_order_time_and_save(setup):
    from core.consequence import sync
    e,s=setup
    s.agreements=[dict(status='due',effect='accord',target='',steps=[
        dict(kind='item',target='key',day=2),dict(kind='clue',target='memo',day=1)],created_at=0)]
    s.inventory.append('key')
    sync(s,e.case,e.persona)
    assert 'at' not in s.agreements[0]['steps'][0]
    s.day=2
    sync(s,e.case,e.persona)
    s=type(s).model_validate_json(s.model_dump_json())
    assert s.agreements[0]['status']=='due' and 'at' in s.agreements[0]['steps'][0]
    s.inventory.remove('key')
    s.discovered_clues.append('memo')
    sync(s,e.case,e.persona)
    assert s.agreements[0]['status']=='fulfilled'

def test_unrelated_lock_and_cancel(setup):
    from core.consequence import sync
    e,s=setup
    s.killer_room=s.player_room='hall'
    s.door_locked['study']=True
    s.agreements=[dict(status='due',effect='travel',target='hall',created_at=0,
                       steps=[dict(kind='unlock',target='study',day=1)])]
    sync(s,e.case,e.persona)
    assert s.door_locked['study'] and s.agreements[0]['status']=='due'
    s.agreements[0]['status']='cancelled'
    s.door_locked['study']=False
    sync(s,e.case,e.persona)
    assert 'at' not in s.agreements[0]['steps'][0]
