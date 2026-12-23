import json
from fastapi import FastAPI
from fastapi.testclient import TestClient
from core.bootstrap import build_engine
from core.developer import install_developer_routes
from core.intent import preview_intent, execute_intent, estimated_costs, digest
from core.schema import PlayerAction


def test_exact_fixture_input_returns_actual_item(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    p=preview_intent(e,s,'觀察不自然縫隙')
    assert p.draft.steps[0].target == 'cell_bed_gap'
    result=execute_intent(e,s,p,[0])
    assert '警徽碎片' in result.results[0].narration
    assert 'I_BADGE' in result.state.discovered_items
    assert 'I_BADGE' not in result.state.inventory
    assert result.state.total_actions == 0


def test_exact_fixture_failure_does_not_reveal(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(3)
    p=preview_intent(e,s,'觀察不自然縫隙')
    result=execute_intent(e,s,p,[0])
    assert '沒有什麼對案件有用' in result.results[0].narration
    assert '警徽' not in result.results[0].narration
    assert not result.state.discovered_items


def test_exact_compound_walk_map_and_cost(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    s.killer_room='kitchen'
    p=preview_intent(e,s,'走出護理房，在房子裡走動，然後畫一個房子的構造圖')
    assert [x.action for x in p.draft.steps] == ['move','explore','map']
    assert estimated_costs(e,s,p.draft.steps) == [0,0,0]
    result=execute_intent(e,s,p,[0,1,2])
    assert result.state.total_actions == 0
    assert result.state.player_room == 'hall'
    assert result.state.visited_rooms == ['cell','hall']
    assert '書房 · 尚未進入' in result.results[-1].player_message
    assert '警徽' not in result.results[-1].player_message
    before=digest(result.state)
    assert digest(e.submit_action(result.state,PlayerAction(action='map')).state)==before


def test_partial_unknown_suffix(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    p=preview_intent(e,s,'走出護理房，然後整理一下衣領')
    assert p.draft.status=='ready'
    assert len(p.draft.steps)==1
    assert '尚未理解' in p.draft.message


def test_remote_target_not_permitted(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    result=e.submit_action(s,PlayerAction(action='observe',target='kitchen'))
    assert result.outcome == 'rejected'
    assert result.state.total_actions == 0


def test_developer_all_routes_auth_and_no_secret(tmp_path, monkeypatch):
    monkeypatch.setenv('DEVELOPER_USERNAME','Developer')
    monkeypatch.setenv('DEVELOPER_PASSWORD','test-only')
    monkeypatch.setenv('LLM_API_KEY','fake-api-secret')
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    e.store.append_intent_audit(s.game_id,{'type':'test','message':'fake-api-secret test-only'})
    web=FastAPI()
    install_developer_routes(web,e.store)
    c=TestClient(web)
    endpoints=['/developer','/developer/api/runs',f'/developer/api/runs/{s.game_id}']
    for route in endpoints:
        assert c.get(route).status_code==401
        assert c.get(route,auth=('Developer','wrong')).status_code==401
        response=c.get(route,auth=('Developer','test-only'))
        assert response.status_code==200
        assert 'fake-api-secret' not in response.text and 'test-only' not in response.text
        assert response.headers['cache-control']=='no-store'
    data=c.get(endpoints[-1],auth=('Developer','test-only')).json()
    assert data['state']['game_id']==s.game_id
    assert data['agents'][0]['call_type']=='killer_plan'
    assert data['audit'][0]['message']=='[redacted] [redacted]'
    assert c.get('/developer/api/runs/not-a-uuid',auth=('Developer','test-only')).status_code==404
    monkeypatch.delenv('DEVELOPER_PASSWORD')
    assert c.get('/developer',auth=('Developer','test-only')).status_code==503


def test_private_reconstruction_requires_evidence_and_costs_no_turn(tmp_path):
    from core.schema import ClueStatus
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    assert e.reconstruct(s,'沈遠').outcome=='rejected'
    for clue in e.case.clues:
        if clue.type.value=='physical':
            s.clue_status[clue.id]=ClueStatus.REVEALED
            s.discovered_clues.append(clue.id)
    r=e.reconstruct(s,e.case.truth.killer_name)
    assert r.outcome=='executed'
    assert r.state.reconstructed_case
    assert r.state.total_actions==s.total_actions
    assert r.state.elapsed_minutes==s.elapsed_minutes
    assert not r.state.events[-1].visible_to_killer
    assert r.state.status==s.status
    assert e.reconstruct(s,'其他人').outcome=='rejected'


def test_dialogue_started_on_last_action_can_continue_eight_rounds(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    s.player_room=s.killer_room='hall'
    s.actions_in_slot=2
    s.total_actions=2
    original_slot=s.slot
    for n in range(8):
        result=e.submit_action(s,PlayerAction(action='talk',text='你好，我想聊聊。'))
        assert result.outcome=='executed'
        s=result.state
        if n<7:
            assert s.slot==original_slot
            assert s.actions_in_slot==3
            assert s.conversation_turns_in_session==n+1
    assert s.total_actions==3
    assert s.slot!=original_slot


def test_map_can_be_drawn_after_slot_boundary(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    s.actions_in_slot=2
    s.total_actions=2
    s.elapsed_minutes=e.slot_length_minutes-2
    s.killer_room="kitchen"
    p=preview_intent(e,s,'走出護理房，在房子裡走動，然後畫一個房子的構造圖')
    result=execute_intent(e,s,p,[0,1,2])
    assert result.state.total_actions==2
    assert result.state.slot != s.slot
    assert len(result.results)==3
    assert '住宅草圖' in result.results[-1].player_message


def test_developer_check_timeline_is_independent_and_preserves_order(tmp_path, monkeypatch):
    from core.developer import skill_check_timeline
    from core.rules import _roll_check, _event

    monkeypatch.setenv("DEVELOPER_USERNAME", "Developer")
    monkeypatch.setenv("DEVELOPER_PASSWORD", "test-only")
    e = build_engine(runs_dir=tmp_path)
    s = e.new_game(7)
    assert skill_check_timeline(s.model_dump(mode="json")) == []
    first = _roll_check(s, "observation", 12, "search:test")
    # Preserve two identical rolls as distinct checks; do not double-count events.
    _roll_check(s, "observation", 12, "search:test")
    s.elapsed_minutes = 25
    npc = {"skill": "npc_environment", "natural_roll": 7, "modifier": 2,
           "total": 9, "difficulty": 12, "outcome": "failure"}
    s.skill_checks.append(npc)
    _event(s, "system", "npc_skill_check", "人物環境檢定", player=False, killer=False, details=npc)
    e.store.save_snapshot(s)

    web = FastAPI()
    install_developer_routes(web, e.store)
    client = TestClient(web)
    auth = ("Developer", "test-only")
    page = client.get("/developer", auth=auth)
    assert page.status_code == 200
    assert 'id="checks"' in page.text and '檢定紀錄 · 骰點與難度' in page.text
    endpoint = f"/developer/api/runs/{s.game_id}"
    assert client.get(endpoint).status_code == 401
    checks = client.get(endpoint, auth=auth).json()["checks"]
    assert [r["number"] for r in checks] == [1, 2, 3]
    assert checks[0]["check"] == first
    assert checks[0]["event_sequence"] < checks[1]["event_sequence"]
    assert checks[2]["actor"] == "npc"
    assert checks[2]["day"] == s.day
    assert checks[2]["slot"] == s.slot.value
    assert checks[2]["game_minute"] == 25
    assert checks[2]["check"] == npc
