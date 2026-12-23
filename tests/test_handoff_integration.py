"""Integration-specific tests: preserve current GM mechanics while porting older fixes."""
from core.bootstrap import build_engine
from core.schema import ClueStatus, GameStatus, PlayerAction
from core.rules import evidence_requirements_met, evidence_scores
from core.intent import preview_intent


def test_known_vs_submitted_evidence(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    for c in e.case.clues:
        if c.type.value=="physical":
            s.clue_status[c.id]=ClueStatus.REVEALED
            s.discovered_clues.append(c.id)
    assert evidence_requirements_met(s,e.case,known_only=True)[0]
    assert not evidence_requirements_met(s,e.case)[0]
    assert e.reconstruct(s,e.case.truth.killer_name).outcome=="executed"


def test_valid_wrong_candidate_locks_even_stale_confirmation(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    e.case=e.case.model_copy(update={"suspects":["測試候選人"]})
    s=e.new_game(3)
    s.escape_pending=True
    old=s.model_copy(deep=True)
    r=e.accuse(s,"測試候選人")
    assert r.state.ending_reason=="escaped_wrong_accusation"
    assert r.state.accused_name=="測試候選人"
    retry=e.accuse(old,e.case.truth.killer_name)
    assert retry.outcome=="rejected"
    assert retry.state.ending_reason==r.state.ending_reason
    assert len([x for x in retry.state.events if x.event_type=="final_accusation"])==1


def test_save_selection_and_path_isolation(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    a=e.new_game(7)
    b=e.new_game(8)
    assert e.resume_saved(a.game_id).seed==7
    assert e.resume_saved(b.game_id).seed==8
    assert e.resume_saved("../") is None
    assert e.resume_saved("unknown") is None
    assert e.resume_saved() is not None


def test_web_saved_callback_and_paused_callback(tmp_path, monkeypatch):
    import app
    e=build_engine(runs_dir=tmp_path)
    monkeypatch.setattr(app,"engine",e)
    s=e.new_game(7)
    b=e.new_game(8)
    r=e.submit_action(s,PlayerAction(action="freeform",text="我不想活了"))
    assert r.state.status==GameStatus.PAUSED
    data=app.load_saved_ui(s.game_id)[0]
    assert data["game_id"]==s.game_id and data["status"]=="paused"
    data=app.resume_paused_ui(data)[0]
    assert data["status"]=="ongoing"
    assert e.resume_saved(b.game_id).seed==8
    assert e.resume_saved(s.game_id).status==GameStatus.ONGOING


def test_ambient_normal_sound_and_absent_direct_dialogue(tmp_path):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    s.killer_room="hall"
    r=e.submit_action(s,PlayerAction(action="talk",text="你在嗎？"))
    assert r.outcome=="rejected" and r.state.total_actions==0
    r=e.submit_action(r.state,PlayerAction(action="talk",target="ambient",text="有人嗎？"))
    assert r.outcome=="executed" and r.state.total_actions==1
    assert any(x.event_type=="heard_sound" and x.visible_to_killer for x in r.state.events)


def test_overlong_preview_does_not_invoke_model(tmp_path,monkeypatch):
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    monkeypatch.setattr(e.narrator,"interpret",lambda *a: (_ for _ in ()).throw(AssertionError("model invoked")))
    assert preview_intent(e,s,"x"*1001).draft.status=="clarify"


def test_no_leak_from_invalid_narrator_reference(tmp_path):
    from core.schema import NarratorOutput
    e=build_engine(runs_dir=tmp_path)
    e.narrator.narrate=lambda *a: NarratorOutput(text="不應展示",clue_ids=["hidden_test_reference"])
    s=e.new_game(7)
    r=e.submit_action(s,PlayerAction(action="search"))
    assert not any("hidden_test_reference" in str(x.model_dump()) for x in r.state.events if x.visible_to_player or x.visible_to_killer)
    assert any(x.event_type=="proposal_rejected" for x in r.state.events)
    assert not r.rejected


def test_cli_status_current_room_items_and_no_private_stats(tmp_path,capsys):
    from cli import show_status
    e=build_engine(runs_dir=tmp_path)
    s=e.new_game(7)
    s.discovered_items.append("I_BADGE")
    s.player_room="hall"
    show_status(s,e.case,e)
    out=capsys.readouterr().out
    assert "當前房間可見物品：無" in out
    assert "警惕 " not in out and "認知階段" not in out
