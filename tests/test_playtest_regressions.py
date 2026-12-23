from core.bootstrap import build_engine
from core.intent import preview_intent, execute_intent
from core.schema import PlayerAction, GameState

def game(tmp_path, room):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(seed=20)
    s.player_room=room
    s.killer_room="basement"
    s.player_skills.update({k:30 for k in s.player_skills})
    return e,s

def test_receipt_is_fixture_before_evidence(tmp_path):
    e,s=game(tmp_path,"kitchen")
    p=preview_intent(e,s,"查看採購單")
    assert p.draft.steps[0].target=="kitchen_receipts"
    r=execute_intent(e,s,p,[0])
    assert r.results[0].outcome=="executed"
    assert r.state.total_actions==0
    assert r.state.discovered_clues

def test_pizza_not_rescue(tmp_path):
    e,s=game(tmp_path,"hall")
    p=preview_intent(e,s,"撥打披薩店電話")
    assert p.draft.steps[0].target=="landline"
    r=execute_intent(e,s,p,[0]).state
    assert not r.world_flags.get("outside_contact")
    assert not r.world_values.get("rescue_eta_minutes")
    assert r.world_flags.get("phone_connected")
    assert "披薩店" in r.world_values["ordinary_calls"][0]["reply"]

def test_ordinary_search_take_and_save(tmp_path):
    e,s=game(tmp_path,"kitchen")
    p=preview_intent(e,s,"嘗試拿菜刀")
    assert [x.action for x in p.draft.steps]==["search","take"]
    r=execute_intent(e,s,p,[0,1])
    assert "D_kitchen_knife" in r.state.inventory
    restored=GameState.model_validate_json(r.state.model_dump_json())
    assert restored.dynamic_items["D_kitchen_knife"].item_type=="ordinary"
    assert not restored.discovered_clues
    assert e.submit_action(restored,PlayerAction(action="observe",target="D_kitchen_knife")).outcome=="executed"

def test_move_find_requires_destination(tmp_path):
    e,s=game(tmp_path,"hall")
    p=preview_intent(e,s,"去廚房找刀")
    assert [x.action for x in p.draft.steps]==["move","search"]
    assert p.draft.steps[1].required_room=="kitchen"
    r=execute_intent(e,s,p,[1])
    assert not r.results and not r.state.dynamic_items

def test_direct_dialogue_and_social_semantics(tmp_path):
    e,s=game(tmp_path,"hall")
    s.killer_room=s.player_room
    p=preview_intent(e,s,"今天好冷")
    assert p.draft.steps[0].action=="talk"
    assert p.draft.steps[0].text=="今天好冷"
    r=execute_intent(e,s,p,[0])
    assert not r.state.skill_checks
    r=e.submit_action(r.state,PlayerAction(action="talk",text="能不能讓我回去？"))
    assert any(x["skill"]=="persuasion" for x in r.resolution_details)

def test_rescue_event_exact_minute(tmp_path):
    e,s=game(tmp_path,"hall")
    s.world_values["rescue_eta_minutes"]=17
    e._advance_time(s,90)
    assert s.world_flags["rescue_arrived"]
    event=next(x for x in s.events if x.event_type=="rescue_arrived")
    assert s.elapsed_minutes==90 and event.game_minute==17
    # There is a single rescue event even on subsequent advancement.
    e._advance_time(s,90)
    assert len([x for x in s.events if x.event_type=="rescue_arrived"])==1

def test_conflict_is_not_dialogue_followup(tmp_path):
    e,s=game(tmp_path,"hall")
    s.killer_room=s.player_room
    r=e.submit_action(s,PlayerAction(action="talk",text="你好"))
    p=preview_intent(e,r.state,"推倒他")
    assert p.draft.steps[0].approach=="conflict"
    out=execute_intent(e,r.state,p,[0])
    assert any(x["skill"]=="dexterity" for x in out.results[0].resolution_details)
    assert out.state.total_actions==r.state.total_actions+1
    assert not out.state.conversation_session_active

def test_model_proposed_ordinary_item_confirmed_only(tmp_path,monkeypatch):
    from core.intent import IntentDraft,IntentStep
    from core.schema import OrdinaryObjectProposal
    e,s=game(tmp_path,"study")
    monkeypatch.setattr(e.narrator,"interpret",lambda *a: IntentDraft(status="ready",steps=[
        IntentStep(action="search",target="ordinary:書籤",source="找書籤",label="找書籤"),
        IntentStep(action="take",target="ordinary:書籤",source="找書籤並拿起",label="拿書籤")]))
    monkeypatch.setattr(e.narrator,"ordinary_object",lambda *a: OrdinaryObjectProposal(plausible=True))
    p=preview_intent(e,s,"找書籤並拿起")
    assert not s.dynamic_items
    out=execute_intent(e,s,p,[0,1])
    assert len(out.state.dynamic_items)==1 and len(out.state.inventory)==1
    assert not out.state.discovered_clues
    assert out.state.dynamic_items[out.state.inventory[0]].name=="書籤"


def test_no_dynamic_keys_or_unrequested_take(tmp_path,monkeypatch):
    from core.ordinary_objects import proposed_item
    from core.intent import IntentDraft,IntentStep
    e,s=game(tmp_path,"study")
    assert proposed_item("study","ordinary:出口鑰匙",e.case,s) is None
    monkeypatch.setattr(e.narrator,"interpret",lambda *a: IntentDraft(status="ready",steps=[
        IntentStep(action="take",target="ordinary:書籤",source="找書籤",label="拿書籤")]))
    assert preview_intent(e,s,"找書籤").draft.status=="clarify"
