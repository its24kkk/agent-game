from core.bootstrap import build_engine
from core.intent import preview_intent, execute_intent, estimated_costs
from core.schema import GameState, PlayerAction, PhoneReply
from core.visibility import killer_view

def setup(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(seed=20)
    s.player_room="hall"
    s.killer_room="basement"
    s.player_skills["reasoning"]=30
    return e,s

def do(e,s,text):
    p=preview_intent(e,s,text)
    assert p.draft.status=="ready", (text,p.draft)
    execution=execute_intent(e,s,p,list(range(len(p.draft.steps))))
    assert execution.results and all(r.outcome=="executed" for r in execution.results), (text,execution.message)
    return execution.state

def test_exact_burger_replay_and_save(tmp_path):
    e,s=setup(tmp_path)
    s=do(e,s,"撥打漢堡店電話")
    assert s.phone_session.name=="漢堡店店員"
    assert s.conversation_turns_in_session==0 and s.actions_in_slot==1
    assert not s.world_flags.get("outside_contact")
    s=do(e,s,"我要點一個漢堡")
    assert s.phone_session.history[-1]["text"]=="好的。請問是外送還是自取？"
    s=GameState.model_validate_json(s.model_dump_json())
    s=do(e,s,"外送，但我不知道這裡的地址")
    assert "地標" in s.phone_session.history[-1]["text"]
    s=do(e,s,"我和對方說：“我想點一個漢堡。”")
    assert s.conversation_turns_in_session==3
    assert s.actions_in_slot==1 and not s.conversation_history
    assert len([x for x in s.events if x.event_type=="outside_speech"])==4
    assert all(not x.visible_to_killer for x in s.events if x.event_type=="outside_speech")
    assert not s.world_flags.get("rescue_arrived")

def test_phone_hangup_and_move(tmp_path):
    e,s=setup(tmp_path)
    s=do(e,s,"撥打漢堡店電話")
    s=do(e,s,"掛斷電話")
    assert not s.phone_session and len(s.phone_history)==1
    assert not s.conversation_session_active and s.actions_in_slot==1
    s=do(e,s,"撥打披薩店電話")
    s=do(e,s,"去廚房")
    assert not s.phone_session and len(s.phone_history)==2

def test_phone_eight_turns_at_last_action(tmp_path,monkeypatch):
    e,s=setup(tmp_path)
    s.actions_in_slot=2
    monkeypatch.setattr(e.narrator,"phone_reply",lambda *a: PhoneReply(speech="我聽著。"))
    s=do(e,s,"撥打漢堡店電話")
    assert s.slot.value=="morning" and s.actions_in_slot==3
    for i in range(7):
        s=do(e,s,"您好")
        assert s.phone_session and s.actions_in_slot==3
    s=do(e,s,"還在嗎")
    assert s.slot.value=="afternoon" and s.actions_in_slot==0
    assert not s.phone_session and len(s.phone_history[0].history)==17

def test_phone_model_context_is_separate(tmp_path,monkeypatch):
    e,s=setup(tmp_path)
    s=do(e,s,"撥打漢堡店電話")
    s.killer_room=s.player_room
    captured=[]
    def reply(state,contact,text):
        captured.append((contact.name,contact.history.copy(),text))
        return PhoneReply(speech="請問想要什麼餐點？")
    monkeypatch.setattr(e.narrator,"phone_reply",reply)
    s=do(e,s,"我想吃漢堡")
    assert captured[0][0]=="漢堡店店員"
    assert captured[0][2]=="我想吃漢堡"
    view=killer_view(s,e.case,e.persona.model_dump(mode="json"),"scheduled")
    assert "請問想要什麼餐點" not in str(view)
    assert not s.conversation_history
    assert s.phone_session
    s=do(e,s,"對沈遠說：「你今天還好嗎？」")
    assert s.phone_session is None
    assert s.conversation_session_target=="killer"

def test_natural_face_to_face_followups(tmp_path):
    e,s=setup(tmp_path)
    s.killer_room=s.player_room
    s=do(e,s,"今天好冷")
    for message in ["嗯，確實如此","那你平常都做什麼","沒關係，我明白了"]:
        s=do(e,s,message)
    assert s.conversation_turns_in_session==4 and s.total_actions==1
    assert len([x for x in s.conversation_history if x["speaker"]=="player"])==4

def test_phone_repair_is_not_conversation(tmp_path):
    e,s=setup(tmp_path)
    r=e.submit_action(s,PlayerAction(action="interact",target="landline",text="檢查電話線"))
    assert not r.state.phone_session
    assert not r.state.world_flags.get("outside_contact")

def test_auto_provider_with_and_without_key(monkeypatch):
    from agents.llm import LLMConfig
    monkeypatch.delenv("LLM_PROVIDER",raising=False)
    monkeypatch.setenv("LLM_API_KEY","test-local-only")
    assert LLMConfig({"provider":"auto"}).provider=="openai_compatible"
    monkeypatch.setenv("LLM_API_KEY","")
    assert LLMConfig({"provider":"auto"}).provider=="stub"
    monkeypatch.setenv("LLM_PROVIDER","stub")

def test_phone_help_requires_explicit_request_and_agreement(tmp_path,monkeypatch):
    e,s=setup(tmp_path)
    s=do(e,s,"撥打漢堡店電話")
    monkeypatch.setattr(e.narrator,"phone_reply",lambda *a: PhoneReply(speech="好的。",accepts_help=True))
    s=do(e,s,"我要點一個漢堡")
    assert not s.world_flags.get("outside_contact")
    s=do(e,s,"請不要報警")
    assert not s.world_flags.get("outside_contact")
    s=do(e,s,"拜託你幫我報警")
    assert s.world_flags["outside_contact"] and s.world_values["rescue_eta_minutes"]>s.elapsed_minutes
    assert not s.world_flags.get("rescue_arrived")

def test_mode_failure_visible_in_player_panel(tmp_path,monkeypatch):
    import app
    e,s=setup(tmp_path)
    monkeypatch.setattr(app,"engine",e)
    gateway=e.narrator.gateway
    gateway.config.provider="openai_compatible"
    gateway.latest_calls[s.game_id]={"narrator_intent":{"provider":"openai_compatible","fallback":True}}
    assert "API 降級" in app.panel_data(s.model_dump(mode="json"))[0]

def test_phone_provider_payload_only_contact_context(tmp_path,monkeypatch):
    import json
    e,s=setup(tmp_path)
    s=do(e,s,"撥打漢堡店電話")
    captured={}
    def generate(schema,prompt,user,fallback,**kw):
        captured.update(json.loads(user))
        return PhoneReply(speech="想要什麼口味呢？")
    monkeypatch.setattr(e.narrator.gateway,"generate_json",generate)
    reply=e.narrator.phone_reply(s,s.phone_session,"我想點餐")
    assert reply.speech=="想要什麼口味呢？"
    assert set(captured)=={"contact","history","player_utterance"}
    assert captured["contact"]=="漢堡店店員"
