from core.bootstrap import build_engine
from core.schema import PlayerAction, KillerOutput
from core.intent import preview_intent, execute_intent
from core.acoustics import hearing
from core.visibility import killer_view


def test_shout_remote_does_not_reveal_location(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(7)
    state.killer_room = 'kitchen'
    captured = []
    def act(s, case, persona, view, action):
        captured.append((view,action))
        return KillerOutput(speech='有事嗎？', speech_volume='loud')
    engine.killer.act = act
    pending = preview_intent(engine,state,'大喊有沒有人')
    assert pending.draft.steps[0].volume == 'loud'
    result = execute_intent(engine,state,pending,[0])
    assert result.results[0].outcome == 'executed'
    assert result.state.total_actions == 1
    view, action = captured[0]
    assert view['trigger'] == 'heard_sound' and view['player_room'] == 'not_currently_visible'
    assert action.target is None and action.text == '有沒有人'
    assert any(e.event_type == 'heard_sound' and e.visible_to_player for e in result.state.events)
    assert not any(e.event_type == 'player_talk' and e.visible_to_killer for e in result.state.events)


def test_whisper_does_not_reach_adjacent_room(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(7)
    state.killer_room = 'hall'
    assert hearing(state,engine.case,'cell','hall','whisper') == 'none'
    engine.killer.act = lambda *a: (_ for _ in ()).throw(AssertionError('not audible'))
    result = engine.submit_action(state,PlayerAction(action='talk',text='有人嗎',volume='whisper'))
    assert result.outcome == 'executed'
    assert result.state.total_actions == 1


def test_badge_carry_observe_stow_and_move(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(7)
    state.killer_room = 'study'
    state.discovered_items.append('I_BADGE')
    result = engine.submit_action(state,PlayerAction(action='take',target='I_BADGE'))
    assert result.outcome == 'executed' and result.state.total_actions == 0
    state = result.state
    p = preview_intent(engine,state,'觀察警徽碎片')
    assert p.draft.steps[0].target == 'I_BADGE'
    r = execute_intent(engine,state,p,[0])
    assert '警徽' in r.results[0].player_message
    assert r.state.total_actions == 0
    p = preview_intent(engine,r.state,'藏起來警徽碎片在自己身上')
    assert p.draft.steps[0].placement == 'concealed'
    r = execute_intent(engine,r.state,p,[0])
    assert r.results[0].outcome == 'executed'
    assert 'I_BADGE' in r.state.inventory and 'I_BADGE' not in r.state.item_locations
    assert r.state.carried_storage['I_BADGE'] == 'concealed'
    assert r.state.total_actions == 0 and r.state.elapsed_minutes == 2
    r = engine.submit_action(r.state,PlayerAction(action='move',target='hall'))
    assert r.state.player_room == 'hall'
    r = engine.submit_action(r.state,PlayerAction(action='observe',target='I_BADGE'))
    assert r.outcome == 'executed'
    assert '警徽' in r.player_message


def test_nonadjacent_route_free_and_partial_on_encounter(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(7)
    state.player_room = 'kitchen'
    state.visited_rooms = ['cell','hall','kitchen']
    state.killer_room = 'hall'
    engine.killer.act = lambda *a: KillerOutput()
    p = preview_intent(engine,state,'走到護理房，然後畫地圖')
    r = execute_intent(engine,state,p,[0,1])
    assert r.encountered and r.state.player_room == 'hall'
    assert r.state.total_actions == 0 and r.state.elapsed_minutes == 2
    assert [x.action for x in r.remaining_steps] == ['move','map']
    r.state.killer_room = 'study'
    r.state.player_room = 'kitchen'
    result = engine.submit_action(r.state,PlayerAction(action='move',target='cell'))
    assert result.state.player_room == 'cell'
    assert result.state.total_actions == 0 and result.state.elapsed_minutes == 6


def test_locked_route_stops_at_door(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(7)
    state.player_room = 'kitchen'
    state.visited_rooms = ['cell','hall','kitchen']
    state.killer_room = 'basement'
    result = engine.submit_action(state,PlayerAction(action='move',target='study'))
    assert result.state.player_room == 'hall'
    assert result.movement_incomplete and '門鎖著' in result.player_message
    assert result.state.total_actions == 0


def test_room_stow_can_retrieve(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(7)
    state.inventory.append('I_BADGE')
    state.item_locations.pop('I_BADGE',None)
    result = engine.submit_action(state,PlayerAction(action='hide',target='I_BADGE',placement='room:床板附近'))
    assert result.state.item_locations['I_BADGE']=='cell'
    assert 'I_BADGE' not in result.state.inventory
    result = engine.submit_action(result.state,PlayerAction(action='take',target='I_BADGE',placement='bag'))
    assert result.state.carried_storage['I_BADGE']=='bag'
    assert 'I_BADGE' not in result.state.hidden_items['cell']
