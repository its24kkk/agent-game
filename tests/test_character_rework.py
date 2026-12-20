from pathlib import Path
import json
import pytest
from core.bootstrap import build_engine
from core.intent import preview_intent, execute_intent, estimated_costs
from core.rules import apply_killer_output, _reach_modifier
from core.schema import BASE_SKILLS, PlayerProfile, PlayerAction, KillerOutput, KillerToolCall, ClueStatus


def profile(height=160):
    return PlayerProfile(name="K", height_min=height, height_max=height+9,
                         allocation={"observation":2,"reasoning":2,"persuasion":1,"deception":2,"stealth":1,"dexterity":1,"composure":0})


def test_character_creation_and_starting_positions(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    p=profile()
    s=e.new_game(7,profile=p)
    assert s.player_profile.name=="K" and sum(s.player_skills.values())==22
    assert s.player_skills['observation']==5
    assert len({e.new_game(seed,profile=p).killer_room for seed in range(6)})>1
    for bad in ({**p.model_dump(),"allocation":dict.fromkeys(BASE_SKILLS,0)},
                {**p.model_dump(),"height_min":1},
                {**p.model_dump(),"name":"  "},
                {**p.model_dump(),"allocation":dict(BASE_SKILLS,observation=-1)}):
        with pytest.raises(ValueError):
            PlayerProfile.model_validate(bad)


def test_duplicate_dialogue_record_once(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    s.killer_room=s.player_room
    output=KillerOutput(speech="你好。",visible_behavior="他抬起視線。",mood="tense",attention="player",
        actions=[KillerToolCall(tool="speak",args={"text":"你好。"})])
    apply_killer_output(s,e.case,e.persona,output)
    assert len([x for x in s.events if x.event_type=="killer_speech"])==1
    assert len(s.conversation_history)==1 and len(s.claims)==1
    assert any(x.event_type=="killer_behavior" for x in s.events)
    assert s.npc_mood=="tense"


def test_encounter_pauses_exact_sequence_and_deferred_ui(tmp_path, monkeypatch):
    import app
    e=build_engine(runs_dir=tmp_path)
    monkeypatch.setattr(app,'engine',e)
    s=e.new_game(7)
    p=preview_intent(e,s,"走出護理房，在房子裡走動，然後畫一個房子的構造圖")
    r=execute_intent(e,s,p,[0,1,2])
    assert r.encountered and len(r.results)==1 and r.state.total_actions==0
    assert [x.action for x in r.remaining_steps]==["explore","map"]
    result=app.confirm_action(s.model_dump(mode="json"),p.model_dump(mode="json"),["0","1","2"])
    assert len(result[0]["deferred_actions"])==2
    group, checkbox=app.deferred_ui(result[0])
    assert group["visible"] and checkbox["value"]==[]
    # A new ordinary interaction does not drop the deferred list.
    data=result[0]
    pending,*_=app.preview_action(data,"我說「你好」")
    result=app.confirm_action(data,pending,["0"])
    assert len(result[0]["deferred_actions"])==2
    resumed=app.resume_deferred(result[0],["1"])
    assert len(resumed[0]["deferred_actions"])==1
    assert "住宅草圖" in resumed[4]


def test_npc_moves_into_room_interrupts(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    s.actions_in_slot=2
    s.total_actions=2
    s.killer_room="hall"
    e.killer.act=lambda *a,**k: KillerOutput(actions=[KillerToolCall(tool="move",args={"room":"cell"})])
    p=preview_intent(e,s,"等待，然後畫住宅地圖")
    r=execute_intent(e,s,p,[0,1])
    assert r.encountered and len(r.results)==1 and r.remaining_steps[0].action=="map"


def test_free_look_cached_no_npc_calls(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    s.killer_room=s.player_room
    s.actions_in_slot=3
    e.killer.act=lambda *a,**k: pytest.fail("passive observation calls NPC")
    p=preview_intent(e,s,"觀察沈遠的情緒")
    assert p.draft.steps[0].target=="killer" and estimated_costs(e,s,p.draft.steps)==[0]
    r=e.submit_action(s,p.draft.steps[0].player_action())
    again=e.submit_action(r.state,p.draft.steps[0].player_action())
    assert r.state.elapsed_minutes==again.state.elapsed_minutes==0
    assert again.state.actions_in_slot==3 and len(r.state.skill_checks)==len(again.state.skill_checks)==1
    assert "先前感知紀錄" in again.player_message
    assert all(not x.visible_to_killer for x in r.state.events[len(s.events):])


def test_social_deception_roll_private_and_no_npc_sheet(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7,profile=profile())
    s.killer_room=s.player_room
    seen=[]
    def act(state,case,persona,view,action):
        seen.append((view,action))
        return KillerOutput(speech="嗯。")
    e.killer.act=act
    p=preview_intent(e,s,"我說謊，告訴他我不是警察")
    assert p.draft.steps[0].approach=="deception"
    r=e.submit_action(s,p.draft.steps[0].player_action())
    check=r.resolution_details[0]
    assert check["skill"]=="deception" and "npc_roll" in check and check["modifier"]==4
    assert seen[0][1].approach=="auto" and seen[0][1].text=="我不是警察"
    assert "player_skills" not in seen[0][0]
    assert not [x for x in r.state.events if x.event_type=="skill_check" and x.visible_to_killer]


def test_authored_height_changes_reach(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    low=e.new_game(7,profile=profile(150))
    tall=e.new_game(7,profile=profile(180))
    window=next(x for x in e.case.interactables if x.id=="study_window")
    assert _reach_modifier(low,window)==3 and _reach_modifier(tall,window)==0
    for s in (low,tall):
        s.player_room="study"
        s.killer_room="hall"
    a=e.submit_action(low,PlayerAction(action="interact",target="study_window"))
    b=e.submit_action(tall,PlayerAction(action="interact",target="study_window"))
    assert a.resolution_details[0]["difficulty"]==b.resolution_details[0]["difficulty"]+3


def test_role_label_quotes(tmp_path, monkeypatch):
    import app
    e=build_engine(runs_dir=tmp_path)
    monkeypatch.setattr(app,'engine',e)
    s=e.new_game(7)
    s.killer_room=s.player_room
    e.killer.act=lambda *a,**k: KillerOutput(speech="早。",visible_behavior="他看向你。")
    r=e.submit_action(s,PlayerAction(action="talk",text="你好"))
    t=app.render_transcript(r.state)
    assert "｜對話" in t and "「你好」" in t and "「早。」" in t and "｜行動" in t and "他看向你。" in t


def test_actual_web_character_creation(tmp_path, monkeypatch):
    import app
    e=build_engine(runs_dir=tmp_path)
    monkeypatch.setattr(app,'engine',e)
    with pytest.raises(Exception):
        app.create_character(7,"K","160–169",0,0,0,0,0,0,0)
    assert not list(tmp_path.iterdir())
    r=app.create_character(7,"K","160–169",2,2,1,2,1,1,0)
    assert r[0]["player_profile"]["name"]=="K"
    assert not r[-2]["visible"] and r[-1]["visible"]


def test_hidden_inventory_not_omniscient_and_inspection_roll(tmp_path):
    from core.visibility import killer_view
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    s.killer_room=s.player_room
    s.inventory.append("I_BADGE")
    v=killer_view(s,e.case,e.persona.model_dump(),"player_present")
    assert v["visible_player_items"]==[]
    apply_killer_output(s,e.case,e.persona,KillerOutput(actions=[KillerToolCall(tool="inspect",args={"target":"player"})]))
    assert any(c["skill"]=="npc_inspection" for c in s.skill_checks)
    assert any(ev.event_type=="npc_skill_check" and not ev.visible_to_player and not ev.visible_to_killer for ev in s.events)
