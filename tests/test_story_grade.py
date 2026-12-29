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
 monkeypatch.setattr(e.killer.gateway,'generate_json',lambda *a,**kw:Ruling(level=level,title='共守承諾',reason='雙方同意',sources=ids))
 assert e.review_story(s,[])['level']==level
 assert s.status==GameStatus.ONGOING
 r=e.accept_story(s)
 assert (r.state.status==GameStatus.SPECIAL)==(level=='offer')
 assert e.accept_story(r.state).outcome=='rejected'
 assert resolve(s,Ruling(level='offer',title='偽造',reason='x',sources=[1,9999]),{})['level']=='ordinary'

def test_optional_is_explicit_and_idempotent(setup,monkeypatch):
 e,s=setup
 ids=[x.sequence for x in s.events[-2:]]
 monkeypatch.setattr(e.killer.gateway,'generate_json',lambda *a,**kw:Ruling(level='offer',title='新生活',reason='彼此同意',sources=ids))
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
