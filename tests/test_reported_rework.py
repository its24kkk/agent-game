"""Regression cases taken from the reported December playtest."""
from core.bootstrap import build_engine
from core.intent import preview_intent, execute_intent, estimated_costs
from core.schema import PlayerAction, KillerOutput, KillerToolCall, PlanItem, Slot
from core.rules import apply_killer_output
from core.visibility import killer_view

def setup(tmp_path):
    e=build_engine(runs_dir=tmp_path,config_override={"llm":{"provider":"stub"}})
    s=e.new_game(7)
    s.player_room=s.killer_room="kitchen"
    s.discovered_items.extend(["I_PIN","K_STUDY"])
    s.visited_rooms.extend(["hall","kitchen"])
    return e,s

def test_reported_words_and_targets(tmp_path):
    e,s=setup(tmp_path)
    for raw,kind,target in [
        ("拿走別針","take","I_PIN"),("拿走鑰匙","take","K_STUDY"),
        ("嘗試勾他的手指","social","killer"),("說：你別過來","talk",""),
        ("觀察沈遠在不在","presence","killer"),("回到房間","move","cell"),
        ("不動聲色地拿走別針","take","I_PIN"),("微笑","express","")]:
        p=preview_intent(e,s,raw)
        assert p.draft.status=="ready",raw
        assert (p.draft.steps[0].action,p.draft.steps[0].target)==(kind,target),raw
    assert preview_intent(e,s,"我不想走到走廊").draft.status!="ready"

def test_expression_presence_and_night_cost(tmp_path):
    e,s=setup(tmp_path)
    s.slot=Slot.EVENING;s.elapsed_minutes=1380;s.night_pending=True;s.night_action_used=True
    for raw in ["微笑","觀察沈遠在不在","拿走別針"]:
        p=preview_intent(e,s,raw)
        assert estimated_costs(e,s,p.draft.steps)==[0]
        r=execute_intent(e,s,p,[0]);assert r.results[0].outcome=="executed"
        s=r.state
    assert "I_PIN" in s.inventory and s.night_action_used and s.total_actions==0

def test_pre_action_intervention_does_not_commit_take(tmp_path,monkeypatch):
    e,s=setup(tmp_path)
    received=[]
    def act(st,case,persona,view,a):
        received.append((view,st.inventory[:]))
        return KillerOutput(intervention="ask",speech="等等。")
    monkeypatch.setattr(e.killer,"act",act)
    p=preview_intent(e,s,"拿走鑰匙，然後走到走廊")
    r=execute_intent(e,s,p,[0,1])
    assert r.encountered and "K_STUDY" not in r.state.inventory
    assert [x.action for x in r.remaining_steps]==["take","move"]
    assert received[0][0]["trigger"]=="player_attempt" and not received[0][1]
    assert sum(x.event_type=="killer_speech" for x in r.state.events)==1

def test_private_plan_tool_and_event_sequence(tmp_path):
    e,s=setup(tmp_path)
    entry=PlanItem(slot=s.slot,objective="檢查",intended_action="inspect",planned_target="kitchen_drawer")
    s.daily_plan=[entry]
    apply_killer_output(s,e.case,e.persona,KillerOutput(actions=[KillerToolCall(tool="inspect",args={"target":"kitchen_drawer"})]))
    assert s.daily_plan[0].status=="completed"
    assert not any(ev.visible_to_player and ev.event_type=="killer_inspect" for ev in s.events)
    assert [ev.sequence for ev in s.events]==list(range(1,len(s.events)+1))
    assert all(ev.game_minute>=0 for ev in s.events)

def test_preview_reasoning_hidden_and_confirmation_idempotent(tmp_path,monkeypatch):
    import app
    e,s=setup(tmp_path);monkeypatch.setattr(app,"engine",e)
    data=s.model_dump(mode="json")
    p,summary,*_=app.preview_action(data,"拿走別針")
    assert "私人意圖" not in summary
    a=app.confirm_action(data,p,["0"])
    b=app.confirm_action(data,p,["0"])
    assert a[0]==b[0] and a[0]["inventory"].count("I_PIN")==1
    events=(tmp_path/s.game_id/"events.jsonl").read_text().splitlines()
    assert sum('"event_type":"player_take"' in line for line in events)==1

def test_day_two_rollover_keeps_world_and_archives_tasks(tmp_path,monkeypatch):
    e,s=setup(tmp_path)
    monkeypatch.setattr(e.killer,"act",lambda *args: KillerOutput())
    s.slot=Slot.EVENING;s.elapsed_minutes=1380;s.night_pending=True
    s.killer_room="study";s.player_room="cell"
    s.door_locked["study"]=False
    s.daily_plan=[PlanItem(slot=Slot.EVENING,objective="任務",intended_action="inspect")]
    r=e.finish_night(s);after=r.state
    assert after.day==2 and after.slot==Slot.MORNING and after.elapsed_minutes==1440
    assert after.killer_room=="study" and after.door_locked["study"] is False
    assert after.plan_history["1"][0].status=="deferred"
    assert any(ev.event_type=="day_transition" and ev.day==2 for ev in after.events)
    assert not any(ev.day==1 and ev.game_minute>1440 for ev in after.events)

def test_reject_cosmetic_fake_world_mutation(tmp_path):
    e,s=setup(tmp_path)
    apply_killer_output(s,e.case,e.persona,KillerOutput(visible_behavior="沈遠打開了抽屜。"))
    assert not any(ev.event_type=="killer_behavior" for ev in s.events)

def test_moving_object_does_not_move_player(tmp_path):
    e,s=setup(tmp_path)
    p=preview_intent(e,s,"把櫃子移動到走廊")
    assert p.draft.status!="ready" or all(step.action!="move" for step in p.draft.steps)

def test_night_offscreen_agent_action_is_private(tmp_path,monkeypatch):
    e,s=setup(tmp_path)
    s.player_room="cell";s.killer_room="kitchen";s.slot=Slot.EVENING;s.elapsed_minutes=1380;s.night_pending=True
    monkeypatch.setattr(e.killer,"act",lambda *a:KillerOutput(actions=[KillerToolCall(tool="move",args={"room":"hall"})]))
    r=e.finish_night(s)
    assert r.state.killer_room=="hall"
    assert not any(ev.actor in {"killer","sound"} and ev.visible_to_player for ev in r.state.events if ev.day==1 and ev.game_minute>=1380)
