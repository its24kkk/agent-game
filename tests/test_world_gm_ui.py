from core.bootstrap import build_engine
from core.schema import PlayerAction,KillerOutput,KillerToolCall,GMDecision,ClueStatus
from core.rules import apply_killer_output
from core.intent import IntentStep,IntentDraft,PendingIntent,digest,execute_intent,preview_intent
from core.world import current,registry,local_fixtures
from core.visibility import killer_view

def test_original_screenshot_exact_step_executes_and_restores(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7);s.killer_room="study"
    s=e.submit_action(s,PlayerAction(action="search",target="cell_bed_gap")).state
    assert current(s,"cell_bedding").condition=="disturbed"
    step=IntentStep(action="interact",target="cell_bedding",text="",source="並且恢復原狀",label="整理床墊與床單，使外觀恢復原狀")
    p=PendingIntent(game_id=s.game_id,state_digest=digest(s),original=step.source,draft=IntentDraft(status="ready",steps=[step]))
    r=execute_intent(e,s,p,[0])
    assert r.results[0].outcome=="executed"
    assert current(r.state,"cell_bedding").condition=="original"
    assert current(r.state,"cell_bed_gap").condition=="original"
    assert current(r.state,"cell_bedding").trace==0
    assert r.state.item_locations.get("I_BADGE")=="cell"

def test_gm_rejects_other_room_and_no_world_mutation(tmp_path):
    e=build_engine(runs_dir=tmp_path);s=e.new_game(7)
    e.narrator.adjudicate=lambda *a: GMDecision(status="ready",target="cell_wall",operation="restore")
    r=e.submit_action(s,PlayerAction(action="interact",target="cell_bedding",text="整理床鋪"))
    assert r.outcome=="rejected" and not r.state.fixtures and r.state.total_actions==0

def test_fixture_observation_invalidates_after_npc_change(tmp_path):
    e=build_engine(runs_dir=tmp_path);s=e.new_game(7)
    s.killer_room="cell"
    s=e.submit_action(s,PlayerAction(action="observe",target="cell_bedding")).state
    assert not apply_killer_output(s,e.case,e.persona,KillerOutput(actions=[KillerToolCall(tool="interact",args={"target":"cell_bedding","operation":"rearrange"})]))
    assert current(s,"cell_bedding").condition=="disturbed"
    r=e.submit_action(s,PlayerAction(action="observe",target="cell_bedding"))
    assert not r.player_message.startswith("先前感知紀錄")
    assert r.state.total_actions==0

def test_npc_cannot_destroy_from_wrong_room_or_see_hidden_traces(tmp_path):
    e=build_engine(runs_dir=tmp_path);s=e.new_game(7)
    s.killer_room="hall"; clue=next(c for c in e.case.clues if c.destroyable and c.room!="hall")
    rejected=apply_killer_output(s,e.case,e.persona,KillerOutput(actions=[KillerToolCall(tool="destroy_evidence",args={"clue_id":clue.id})]))
    assert rejected and s.clue_status[clue.id]!=ClueStatus.DESTROYED
    s=e.submit_action(s,PlayerAction(action="search",target="cell_bed_gap")).state
    s.killer_room="cell"
    view=killer_view(s,e.case,e.persona.model_dump(),"scheduled")
    assert all(f["condition"]=="尚未檢視" for f in view["fixtures"])
    assert not apply_killer_output(s,e.case,e.persona,KillerOutput(actions=[KillerToolCall(tool="inspect",args={"target":"cell_bedding"})]))
    assert any(c["skill"]=="npc_environment" for c in s.skill_checks)

def test_autonomous_scheduled_action_without_player_visible(tmp_path):
    e=build_engine(runs_dir=tmp_path);s=e.new_game(7);s.killer_room="study"
    s.elapsed_minutes=e.npc_interval_minutes-1
    called=[]
    def act(state,case,persona,view,action):
        called.append(view["trigger"])
        return KillerOutput()
    e.killer.act=act
    s=e.submit_action(s,PlayerAction(action="wait")).state
    assert "scheduled" in called

def test_new_ui_views_separate_and_no_hidden_information(tmp_path,monkeypatch):
    import app
    e=build_engine(runs_dir=tmp_path);monkeypatch.setattr(app,"engine",e)
    s=e.new_game(7);s.killer_room="study"
    clock,player,bag,env,person,clues,map_=app.panel_data(s.model_dump(mode="json"))
    assert "●" in clock and "觀察力" in player and bag=="空"
    assert "護理房" in env and "目前不在場" in person and "0" in clues
    assert "書房" not in map_ and "警徽" not in env

def test_reconstruction_requires_theory_ui(tmp_path):
    e=build_engine(runs_dir=tmp_path);s=e.new_game(7)
    for c in e.case.clues:
        s.clue_status[c.id]=ClueStatus.REVEALED;s.discovered_clues.append(c.id)
    assert e.reconstruct(s,e.case.truth.killer_name,"").outcome=="clarify"
    theory="我以 " + " ".join(c.id for c in e.case.clues)+" 作為身分、手法、舊案關聯的證據。"
    r=e.reconstruct(s,e.case.truth.killer_name,theory)
    assert r.state.reconstructed_case and r.state.elapsed_minutes==s.elapsed_minutes

def test_compound_restore_in_offline_intent_and_exact_room_storage(tmp_path):
    e=build_engine(runs_dir=tmp_path);s=e.new_game(7);s.killer_room="study"
    s.discovered_items.append("I_BADGE")
    s=e.submit_action(s,PlayerAction(action="take",target="I_BADGE")).state
    p=preview_intent(e,s,"把警徽碎片放回縫隙，並且恢復原狀")
    assert p.draft.status=="ready" and len(p.draft.steps)==2
    r=execute_intent(e,s,p,[0,1])
    assert len(r.results)==2 and all(x.outcome=="executed" for x in r.results)
    assert r.state.item_placements["I_BADGE"]=="cell_bed_gap"
    assert "I_BADGE" not in r.state.inventory
    assert current(r.state,"cell_bed_gap").condition=="original"

def test_npc_item_transfer_requires_discovery_and_proximity(tmp_path):
    e=build_engine(runs_dir=tmp_path);s=e.new_game(7);s.killer_room="cell"
    def tool(name,target):
        return apply_killer_output(s,e.case,e.persona,KillerOutput(actions=[KillerToolCall(tool=name,args={"item_id":target})]))
    assert tool("take_item","I_BADGE")
    s.npc_known_items.append("I_BADGE")
    assert not tool("take_item","I_BADGE")
    assert "I_BADGE" in s.npc_inventory and "I_BADGE" not in s.item_locations
    s.player_room="hall"
    assert tool("give_item","I_BADGE")
    s.player_room="cell"
    assert not tool("give_item","I_BADGE")
    assert "I_BADGE" in s.inventory and "I_BADGE" not in s.npc_inventory
