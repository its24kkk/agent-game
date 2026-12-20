from core.bootstrap import build_engine
from core.schema import GameState, PlayerAction, KillerOutput, KillerToolCall, Slot, GameStatus
from core.intent import IntentDraft, IntentStep, preview_intent, execute_intent, estimated_costs, intent_view
from core.rules import apply_killer_output
from core.visibility import killer_view, narrator_view
from core.world import current


def engine_and_state(tmp_path):
    engine=build_engine(runs_dir=tmp_path,config_override={"llm":{"provider":"stub"}})
    state=engine.new_game(7)
    state.player_room=state.killer_room="kitchen"
    return engine,state


def test_exact_reported_contact_and_speech_with_old_model_output(tmp_path,monkeypatch):
    engine,state=engine_and_state(tmp_path)
    raw='“給我做飯，我要吃烤土司。”我貼到他身上一副撒嬌的樣子'
    monkeypatch.setattr(engine.narrator,"interpret",lambda *a: IntentDraft(status="ready",steps=[
        IntentStep(action="talk",target="killer",source='“給我做飯，我要吃烤土司。”',text="給我做飯，我要吃烤土司。",label="要求做烤吐司"),
        IntentStep(action="interact",target="killer",source="我貼到他身上一副撒嬌的樣子",text="貼近沈遠",label="貼近撒嬌")]))
    monkeypatch.setattr(engine.narrator,"adjudicate",lambda *a: (_ for _ in ()).throw(AssertionError("人物不能交給物件裁決器")))
    received=[]
    def act(st,case,persona,view,action):
        received.append((view,action))
        return KillerOutput(contact_response="avoid",speech="我自己有事。")
    monkeypatch.setattr(engine.killer,"act",act)
    pending=preview_intent(engine,state,raw)
    assert len(pending.draft.steps)==1
    assert pending.draft.steps[0].action=="social"
    assert estimated_costs(engine,state,pending.draft.steps)==[1]
    result=execute_intent(engine,state,pending,[0])
    assert result.results[0].outcome=="executed"
    assert result.state.total_actions==1 and result.state.conversation_turns_in_session==1
    assert len(received)==1 and received[0][1].speech=="給我做飯，我要吃烤土司。"
    assert "貼近" in received[0][1].text and "fixtures" not in received[0][0]
    assert any(e.event_type=="killer_contact" and "避開" in e.message for e in result.state.events)
    assert len([e for e in result.state.events if e.event_type=="player_talk"])==1


def test_offline_contact_and_absent_character(tmp_path):
    engine,state=engine_and_state(tmp_path)
    pending=preview_intent(engine,state,'“給我做飯，我要吃烤土司。”我貼到他身上一副撒嬌的樣子')
    assert pending.draft.status=="ready" and pending.draft.steps[0].action=="social"
    assert pending.draft.steps[0].speech=="給我做飯，我要吃烤土司。"
    state.killer_room="study"
    result=engine.submit_action(state,PlayerAction(action="interact",target="killer",text="貼近沈遠"))
    assert result.outcome=="rejected" and result.state.total_actions==0


def test_eight_social_turns_warning_and_slot_transition(tmp_path,monkeypatch):
    engine,state=engine_and_state(tmp_path)
    state.actions_in_slot=2
    views=[]
    def act(st,case,persona,view,action):
        if action: views.append(view)
        return KillerOutput(speech="嗯。" if action else None)
    monkeypatch.setattr(engine.killer,"act",act)
    for i in range(8):
        action=PlayerAction(action="social",target="killer",text="靠近他") if i%2 else PlayerAction(action="talk",text="早。")
        result=engine.submit_action(state,action)
        assert result.outcome=="executed"
        state=result.state
        if i==6: assert "本次連續社交剩最後一輪。" in result.notices
    assert state.total_actions==1 and state.slot==Slot.AFTERNOON
    assert views[-2]["social_remaining"]==1 and views[-1]["social_remaining"]==0
    assert views[-1]["slot_ending"] is True


def test_dialogue_does_not_repeat_scene_or_move_props(tmp_path,monkeypatch):
    engine,state=engine_and_state(tmp_path)
    output=KillerOutput(speech="自己烤。",actions=[KillerToolCall(tool="interact",args={"target":"kitchen_drawer","operation":"open"})])
    monkeypatch.setattr(engine.killer,"act",lambda *a:output)
    result=engine.submit_action(state,PlayerAction(action="talk",text="我要吃吐司"))
    assert result.outcome=="executed"
    assert result.narration==""
    assert current(result.state,"kitchen_drawer").version==0
    assert result.rejected
    assert not any(e.event_type=="narration" and "採購" in e.message for e in result.state.events)


def test_autonomous_fixture_dedup(tmp_path):
    engine,state=engine_and_state(tmp_path)
    call=KillerOutput(actions=[KillerToolCall(tool="interact",args={"target":"kitchen_drawer","operation":"open"})])
    assert not apply_killer_output(state,engine.case,engine.persona,call)
    version=current(state,"kitchen_drawer").version
    assert apply_killer_output(state,engine.case,engine.persona,call)
    assert current(state,"kitchen_drawer").version==version


def test_night_review_private_and_explicit_day_transition(tmp_path,monkeypatch):
    engine,state=engine_and_state(tmp_path)
    monkeypatch.setattr(engine.killer,"act",lambda *a:KillerOutput())
    state.slot=Slot.EVENING
    state.elapsed_minutes=960
    state.actions_in_slot=2
    state=engine.submit_action(state,PlayerAction(action="wait")).state
    assert state.night_pending and state.day==1 and state.elapsed_minutes==1380
    review=engine.submit_nightly_review(state,"我猜測採購可能與舊案相關。秘密記號ABC")
    state=review.state
    assert review.outcome=="executed" and state.total_actions==1
    assert "秘密記號ABC" not in str(killer_view(state,engine.case,engine.persona.model_dump(),"scheduled"))
    assert "秘密記號ABC" in intent_view(state,engine)["private_review_focus"]
    assert not state.discovered_clues
    assert engine.submit_nightly_review(state,"再次提交").outcome=="rejected"
    state=engine.submit_action(state,PlayerAction(action="wait")).state
    assert state.night_action_used and state.night_pending
    assert engine.submit_action(state,PlayerAction(action="wait")).outcome=="rejected"
    state=engine.finish_night(state).state
    assert state.day==2 and state.elapsed_minutes==1440 and not state.night_pending
    assert not any("有人動過門廳" in e.message for e in state.events)


def test_person_perception_masked_private_and_cached(tmp_path,monkeypatch):
    engine,state=engine_and_state(tmp_path)
    apply_killer_output(state,engine.case,engine.persona,KillerOutput(mood="tense",displayed_mood="calm",visible_behavior="他微微頷首。"))
    monkeypatch.setattr(engine.killer,"act",lambda *a: (_ for _ in ()).throw(AssertionError("免費觀察不可呼叫NPC")))
    from app import render_transcript
    before=render_transcript(state)
    result=engine.submit_action(state,PlayerAction(action="observe",target="killer"))
    assert result.outcome=="executed"
    after=result.state
    assert render_transcript(after)==before
    assert after.total_actions==state.total_actions and after.elapsed_minutes==state.elapsed_minutes
    assert after.npc_mood=="tense" and after.npc_displayed_mood=="calm"
    assert not any(e.visible_to_killer for e in after.events[len(state.events):])
    again=engine.submit_action(after,PlayerAction(action="observe",target="killer"))
    assert len(again.state.skill_checks)==len(after.skill_checks)
    assert again.player_message.startswith("先前感知紀錄")


def test_night_ui_config_and_observer_does_not_write_transcript():
    import app
    from fastapi.testclient import TestClient
    with TestClient(app.create_web_app()) as client:
        cfg=client.get("/config").json()
    assert any(c.get("props",{}).get("elem_id")=="night-panel" for c in cfg["components"])
    assert any(c.get("props",{}).get("value")=="觀察沈遠（免費）" for c in cfg["components"])


def test_accepted_contact_persists_and_leave_resets(tmp_path,monkeypatch):
    engine,state=engine_and_state(tmp_path)
    monkeypatch.setattr(engine.killer,"act",lambda *a:KillerOutput(contact_response="accept"))
    result=engine.submit_action(state,PlayerAction(action="social",target="killer",text="握住沈遠的手"))
    assert result.state.social_proximity=="contact"
    result=engine.submit_action(result.state,PlayerAction(action="move",target="hall"))
    assert result.state.social_proximity=="separate"
