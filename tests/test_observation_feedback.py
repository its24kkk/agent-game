from core.bootstrap import build_engine
from core.intent import preview_intent
from core.schema import ClueStatus, PlayerAction


def test_successful_observation_has_specific_actionable_lead(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=7)
    result = engine.submit_action(state, PlayerAction(action='observe'))
    assert result.resolution_details[0]['outcome'] == 'success'
    assert '床板邊緣有一道不自然的縫隙' in result.narration
    assert '後續調查方向' not in result.narration
    assert '沒有發現新的正式案件線索' in result.narration
    assert '警徽碎片' not in result.narration
    assert result.state.discovered_clues == []
    assert preview_intent(engine, result.state, '我檢查床板縫隙').draft.steps[0].action == 'search'


def test_failed_observation_only_describes_ordinary_surroundings(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=3)
    result = engine.submit_action(state, PlayerAction(action='observe'))
    assert result.resolution_details[0]['outcome'] == 'failure'
    assert '薄床墊' in result.narration
    assert '看起來好像沒有什麼對案件有用的新線索' in result.narration
    assert '後續調查方向' not in result.narration and '警徽' not in result.narration
    assert not result.state.discovered_items and not result.state.discovered_clues
    assert result.state.total_actions == 0


def test_visible_clue_revealed_on_success_and_not_given_to_killer(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=1)
    state.player_room = state.killer_room = 'kitchen'
    result = engine.submit_action(state, PlayerAction(action='observe'))
    assert result.state.clue_status['C05'] == ClueStatus.REVEALED
    assert result.state.discovered_clues == ['C05']
    clue = next(c for c in engine.case.clues if c.id == 'C05')
    assert clue.description in result.narration
    assert all(clue.description not in e.message for e in result.state.events if e.visible_to_killer)
    assert '清理痕迹的具体步骤' not in result.narration


def test_failed_observation_does_not_reveal_visible_clue(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=7)
    state.player_room = 'kitchen'
    result = engine.submit_action(state, PlayerAction(action='observe'))
    assert result.resolution_details[0]['outcome'] == 'critical_failure'
    assert result.state.clue_status['C05'] == ClueStatus.HIDDEN
    assert '采购记录显示' not in result.narration


def test_search_displays_discovered_item_not_just_id(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=7)
    result = engine.submit_action(state, PlayerAction(action='search'))
    assert 'I_BADGE' in result.state.discovered_items
    assert '警徽碎片' in result.narration
    assert '尚未收進背包' in result.narration
    assert 'I_BADGE' not in result.narration


def test_web_clue_sidebar_shows_real_clue_and_count(tmp_path, monkeypatch):
    import app
    engine = build_engine(runs_dir=tmp_path)
    monkeypatch.setattr(app, 'engine', engine)
    state = engine.new_game(seed=1)
    state.player_room = 'kitchen'
    result = engine.submit_action(state, PlayerAction(action='observe'))
    status, _ = app.render(result.state.model_dump(mode='json'))
    assert '已發現案件線索：1/9' in status
    assert next(c.description for c in engine.case.clues if c.id == 'C05') in status
