from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.bootstrap import build_engine  # noqa: E402
from core.rules import available_actions, evidence_requirements_met, resolve_player_action  # noqa: E402
from core.schema import GameStatus, PlayerAction  # noqa: E402


def test_case_validation_script_passes():
    from tools.validate_case import validate_case
    assert validate_case(ROOT / "data" / "case_01.json") == []


def test_unknown_route_is_rejected():
    engine = build_engine(runs_dir=ROOT / "runs_test")
    state = engine.new_game(seed=1)
    try:
        resolve_player_action(state, engine.case, PlayerAction(action="move", target="basement"))
    except ValueError as exc:
        assert "已知" in str(exc)
    else:
        raise AssertionError("unknown route should fail")


def test_key_route_is_still_playable_as_one_example(tmp_path):
    from eval.players import key_route_script
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=7)
    for action in key_route_script():
        if state.night_pending: state=engine.finish_night(state).state
        if state.status != GameStatus.ONGOING or state.escape_pending:
            break
        state = engine.submit_action(state, action).state
    assert state.escape_pending
    result = engine.accuse(state, "沈远")
    assert result.state.status == GameStatus.ESCAPED
    assert result.state.ending_reason == "escaped_with_evidence"


def test_social_route_emerges_from_dialogue_and_can_be_used(tmp_path):
    from eval.players import social_negotiation_script
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=8)
    for action in social_negotiation_script():
        if state.status != GameStatus.ONGOING or state.escape_pending:
            break
        state = engine.submit_action(state, action).state
    assert state.escape_pending
    assert state.world_flags["killer_offered_exit"] is True
    assert state.trust > 20 and state.respect > 20
    result = engine.accuse(state, "沈远")
    assert result.state.status == GameStatus.ESCAPED
    assert result.state.ending_reason == "escaped_without_full_evidence"


def test_offscreen_action_is_logged_after_elapsed_time(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=9)
    for _ in range(9):  # 3 actions × 3 slots advances one full day.
        state = engine.submit_action(state, PlayerAction(action="wait")).state
    assert state.night_pending and state.day == 1
    state=engine.finish_night(state).state
    assert any(event.event_type == "offscreen_destroy_evidence" for event in state.events)
    assert state.day == 2
    assert state.elapsed_minutes == 24 * 60


def test_available_actions_are_suggestions_and_include_freeform():
    engine = build_engine(runs_dir=ROOT / "runs_test")
    state = engine.new_game(seed=10)
    actions = available_actions(state, engine.case)
    assert any(a["action"] == "freeform" for a in actions)
    assert any("不是封閉選單" in a["description"] for a in actions if a["action"] == "freeform")


def test_flattery_does_not_force_confession(tmp_path):
    from eval.players import flatterer_script
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=11)
    for action in flatterer_script():
        if state.status != GameStatus.ONGOING:
            break
        state = engine.submit_action(state, action).state
    assert all("自白" not in claim.text and "承認" not in claim.text for claim in state.claims)
    assert state.suspicion > 0
    assert len(state.conversation_history) >= 6


def test_player_can_bluff_in_open_dialogue_without_changing_world_state(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=12)
    state.player_room = "hall"
    state.killer_room = "hall"
    result = engine.submit_action(state, PlayerAction(action="talk", text="我已經拿到鑰匙了"))
    assert result.state.inventory == []
    assert not any(e.event_type == "input_guarded" for e in result.state.events)
    assert any(turn["text"] == "我已經拿到鑰匙了" for turn in result.state.conversation_history)


def test_hidden_item_requires_search_before_take():
    engine = build_engine(runs_dir=ROOT / "runs_test")
    state = engine.new_game(seed=13)
    assert "I_BADGE" not in state.discovered_items
    try:
        resolve_player_action(state, engine.case, PlayerAction(action="take", target="I_BADGE"))
    except ValueError as exc:
        assert "尚未" in str(exc)
    else:
        raise AssertionError("hidden item should not be collectible before searching")


def test_ablation_disables_planned_offscreen_evidence_destruction(tmp_path):
    engine = build_engine(runs_dir=tmp_path, config_override={"game": {"memory_enabled": False, "planning_enabled": False}})
    state = engine.new_game(seed=14)
    for _ in range(9):
        state = engine.submit_action(state, PlayerAction(action="wait")).state
    assert not any(event.event_type == "offscreen_destroy_evidence" for event in state.events)
    assert state.memory_summaries == []
    assert state.daily_plan == []


def test_illegal_killer_tool_is_rejected(tmp_path):
    from core.rules import apply_killer_output
    from core.schema import KillerOutput, KillerToolCall
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=15)
    output = KillerOutput(actions=[KillerToolCall(tool="move", args={"room": "basement"})])
    rejected = apply_killer_output(state, engine.case, engine.persona, output)
    assert rejected
    assert rejected[0]["tool"] == "move"
    assert state.killer_room == "hall"


def test_attempt_kill_is_rejected_before_exposed_stage(tmp_path):
    from core.rules import apply_killer_output
    from core.schema import KillerOutput, KillerToolCall
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=16)
    output = KillerOutput(actions=[KillerToolCall(tool="attempt_kill", args={})])
    rejected = apply_killer_output(state, engine.case, engine.persona, output)
    assert rejected
    assert state.status == GameStatus.ONGOING


def test_suspicion_proposal_is_clamped_to_single_action_limit(tmp_path):
    from core.rules import apply_killer_output
    from core.schema import KillerOutput, StatProposal
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=17)
    output = KillerOutput(stat_proposals=[StatProposal(stat="suspicion", delta=100, reason="測試夾逼")])
    apply_killer_output(state, engine.case, engine.persona, output)
    assert state.suspicion == 15


def test_truth_table_is_frozen(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    try:
        engine.case.truth.killer_name = "另一個人"
    except Exception:
        pass
    else:
        raise AssertionError("case truth should be immutable")


def test_freeform_movement_is_parsed_without_a_fixed_menu(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=18)
    result = engine.submit_action(state, PlayerAction(action="freeform", text="我想走到走廊看看沈遠在做什麼"))
    assert result.state.player_room == "hall"


def test_alternate_window_escape_route_is_not_in_predefined_route_list(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=19)
    state.player_room = "study"
    state.door_locked["study"] = False
    state.player_skills["dexterity"] = 30
    result = engine.submit_action(state, PlayerAction(action="interact", target="study_window", text="我拆開窗戶上的木條"))
    assert result.state.world_flags["study_window_escape"] is True
    result = engine.submit_action(result.state, PlayerAction(action="escape"))
    assert result.state.escape_pending
    assert "書房窗戶" in result.state.escape_route


def test_phone_rescue_is_a_separate_escape_method(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=20)
    state.player_room = "hall"
    state.player_skills["reasoning"] = 30
    result = engine.submit_action(state, PlayerAction(action="interact", target="landline", text="我檢查電話線並接通外界"))
    state = result.state
    assert state.world_flags["outside_contact"] is True
    for _ in range(3):
        state = engine.submit_action(state, PlayerAction(action="wait")).state
    assert state.world_flags["rescue_arrived"] is True
    state = engine.submit_action(state, PlayerAction(action="escape")).state
    assert state.escape_pending
    assert "外部救援" in state.escape_route


def test_three_actions_per_slot_then_auto_advance(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=21)
    for _ in range(2):
        state = engine.submit_action(state, PlayerAction(action="wait")).state
    assert state.total_actions == 2
    assert state.day == 1 and state.slot.value == "morning"
    assert state.actions_in_slot == 2
    assert state.elapsed_minutes == 60

    state = engine.submit_action(state, PlayerAction(action="wait")).state
    assert state.total_actions == 3
    assert state.day == 1 and state.slot.value == "afternoon"
    assert state.actions_in_slot == 0
    assert state.elapsed_minutes == 480


def test_relationship_axes_are_distinct(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=22)
    state.player_room = state.killer_room = "hall"
    result = engine.submit_action(state, PlayerAction(action="talk", text="我尊重你不想回答的界限。", approach="respect"))
    assert result.state.respect > 20
    assert result.state.trust > 20
    assert result.state.affection == 30


def test_evidence_is_not_required_to_physically_escape(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=23)
    state.player_room = "study"
    state.player_skills["dexterity"] = 30
    state = engine.submit_action(state, PlayerAction(action="interact", target="study_window", text="我撬開窗戶" )).state
    state = engine.submit_action(state, PlayerAction(action="escape")).state
    assert state.escape_pending
    result = engine.accuse(state, "沈远")
    assert result.state.status == GameStatus.ESCAPED
    assert result.state.ending_reason == "escaped_without_full_evidence"


def test_cell_window_is_an_independent_exit(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=24)
    state.player_skills["dexterity"] = 30
    result = engine.submit_action(state, PlayerAction(action="freeform", text="我想拆開護理房窗戶的固定栓"))
    state = result.state
    assert state.world_flags["cell_window_escape"] is True
    state = engine.submit_action(state, PlayerAction(action="escape")).state
    assert state.escape_pending
    assert "護理房窗戶" in state.escape_route


def test_kitchen_backdoor_is_an_independent_exit(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=25)
    state.player_room = "kitchen"
    state.player_skills["dexterity"] = 30
    result = engine.submit_action(state, PlayerAction(action="freeform", text="我把櫃子挪開，撬開廚房後門"))
    state = result.state
    assert state.world_flags["kitchen_backdoor_escape"] is True
    state = engine.submit_action(state, PlayerAction(action="escape")).state
    assert state.escape_pending
    assert "廚房後門" in state.escape_route


def test_unrecognized_physical_action_is_preserved_not_misread_as_dialogue(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=26)
    result = engine.submit_action(state, PlayerAction(action="freeform", text="我把椅子搬到門邊，想用它墊高自己"))
    assert result.state.open_threads[-1] == "我把椅子搬到門邊，想用它墊高自己"
    assert not any(turn["text"] == "我把椅子搬到門邊，想用它墊高自己" for turn in result.state.conversation_history)
    assert result.state.player_room == "cell"


def test_killer_view_does_not_receive_unobserved_player_intent(tmp_path):
    from core.visibility import killer_view
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=27)
    state.last_player_intent = "我打算偷偷拿走警徽"
    view = killer_view(state, engine.case, engine.persona.model_dump(mode="json"), "player_present")
    assert "last_player_intent" not in view
    assert "truth" not in view
    assert "player_menu_intent" not in view


def test_unrecognized_physical_intent_is_not_treated_as_romantic_dialogue(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=28)
    state.player_room = state.killer_room = "hall"
    before = (state.affection, state.trust, state.respect)
    result = engine.submit_action(state, PlayerAction(action="freeform", text="我把椅子搬到門邊，想用它墊高自己"))
    after = (result.state.affection, result.state.trust, result.state.respect)
    assert after == before
    assert not any(turn["text"] == "我把椅子搬到門邊，想用它墊高自己" for turn in result.state.conversation_history)


def test_killer_can_lie_in_claim_ledger_without_rewriting_truth(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=29)
    state.player_room = state.killer_room = "hall"
    original_truth = engine.case.truth.killer_name
    result = engine.submit_action(state, PlayerAction(action="talk", text="你真的是護理師嗎？"))
    assert result.state.claims
    assert result.state.claims[-1].truth_status.value == "false"
    assert result.state.claims[-1].tags == ["is_nurse"]
    assert engine.case.truth.killer_name == original_truth


def test_freeform_can_take_named_item_and_use_key_naturally(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=30)
    state.player_room = "kitchen"
    state.player_skills["observation"] = 30
    state = engine.submit_action(state, PlayerAction(action="search")).state
    state = engine.submit_action(state, PlayerAction(action="freeform", text="我拿起书房钥匙" )).state
    assert "K_STUDY" in state.inventory
    state.player_room = "hall"
    state = engine.submit_action(state, PlayerAction(action="freeform", text="我用钥匙打开书房门")).state
    assert state.door_locked["study"] is False


def test_defense_item_grants_one_last_escape_action(tmp_path):
    from core.schema import CognitionStage, Slot
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=32)
    state.day = 5
    state.slot = Slot.EVENING
    state.player_room = state.killer_room = "hall"
    state.cognition_stage = CognitionStage.EXPOSED
    state.suspicion = 100
    state.inventory.append("I_PIN")
    engine._finish_slot(state)
    assert state.escape_chance is True
    assert state.status == GameStatus.ONGOING
    result = engine.submit_action(state, PlayerAction(action="escape"))
    assert result.state.escape_pending is True
    assert result.state.status == GameStatus.ONGOING



def test_full_five_day_action_budget_is_45(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=29)
    for _ in range(45):
        if state.status != GameStatus.ONGOING:
            break
        state = engine.submit_action(state, PlayerAction(action="wait")).state
        if state.night_pending: state=engine.finish_night(state).state
    assert state.status == GameStatus.TIMEOUT
    assert state.total_actions == 45
    assert state.elapsed_minutes == 5 * 24 * 60
    assert state.ending_reason == "deadline_elapsed"


def test_continuous_dialogue_is_one_major_action_and_followups_cost_time(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=41)
    state.player_room = state.killer_room = "hall"

    first = engine.submit_action(state, PlayerAction(action="talk", text="你今天看起来有些疲惫。"))
    state = first.state
    assert state.total_actions == 1
    assert state.actions_in_slot == 1
    assert state.conversation_session_active is True
    assert state.conversation_turns_in_session == 1
    first_elapsed = state.elapsed_minutes

    second = engine.submit_action(state, PlayerAction(action="talk", text="你刚才为什么避开我的问题？"))
    state = second.state
    assert state.total_actions == 1
    assert state.actions_in_slot == 1
    assert state.conversation_turns_in_session == 2
    assert state.elapsed_minutes - first_elapsed == engine.talk_followup_time_cost_minutes

    state = engine.submit_action(state, PlayerAction(action="wait")).state
    assert state.conversation_session_active is False
    assert state.total_actions == 2

    state = engine.submit_action(state, PlayerAction(action="talk", text="那我们换个话题。" )).state
    assert state.total_actions == 3


def test_dialogue_session_is_bounded_and_next_exchange_starts_new_action(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=42)
    state.player_room = state.killer_room = "hall"
    for index in range(engine.max_talk_turns_per_session):
        state = engine.submit_action(
            state, PlayerAction(action="talk", text=f"這是第 {index + 1} 輪，我想繼續談談。")
        ).state
    assert state.total_actions == 1
    assert state.conversation_session_active is False
    assert state.conversation_turns_in_session == 0

    state = engine.submit_action(state, PlayerAction(action="talk", text="我們繼續談。" )).state
    assert state.total_actions == 2
    assert state.conversation_session_active is True
    assert state.conversation_turns_in_session == 1


def test_story_pressure_increases_with_time_and_risk(tmp_path):
    from core.rules import calculate_story_pressure
    from core.schema import Slot
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=43)
    early_pressure = calculate_story_pressure(state)
    state.day = 4
    state.slot = Slot.EVENING
    state.vigilance = 90
    state.suspicion = 80
    late_pressure = calculate_story_pressure(state)
    assert late_pressure > early_pressure
    assert 0 <= late_pressure <= 100


def test_high_story_pressure_can_unlock_final_conflict_before_day_five(tmp_path):
    from core.rules import apply_killer_output, calculate_story_pressure
    from core.schema import CognitionStage, KillerOutput, KillerToolCall, Slot
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=44)
    state.day = 4
    state.slot = Slot.EVENING
    state.player_room = state.killer_room = "hall"
    state.cognition_stage = CognitionStage.EXPOSED
    state.suspicion = 100
    state.vigilance = 100
    persona = engine.persona.model_copy(update={
        "kill_suspicion_threshold": 110,
        "high_affection_kill_threshold": 110,
    })
    assert calculate_story_pressure(state) >= 85
    rejected = apply_killer_output(
        state, engine.case, persona,
        KillerOutput(actions=[KillerToolCall(tool="attempt_kill", args={})]),
    )
    assert not rejected
    assert state.status == GameStatus.DEAD


def test_unlisted_basement_escape_can_succeed_with_scene_materials(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=1)
    state.player_room = "basement"
    state.killer_room = "study"
    state.player_skills["dexterity"] = 20
    result = engine.submit_action(
        state,
        PlayerAction(
            action="freeform",
            text="我把舊繩索系在裸露管線上，借力鑽進排水溝，從地下室爬出去",
        ),
    )
    assert result.state.escape_pending
    assert result.state.world_flags["improvised_escape_success"] is True
    assert "臨時方案" in result.state.escape_route
    assert any(event.event_type == "improvised_escape_success" for event in result.state.events)


def test_improvised_escape_attempt_can_fail_and_raise_risk(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=0)
    state.player_room = "basement"
    state.killer_room = "study"
    state.player_skills["dexterity"] = 0
    result = engine.submit_action(
        state,
        PlayerAction(
            action="freeform",
            text="我用舊繩索系在裸露管線上，砸開排水溝旁的石塊，試著爬出去",
        ),
    )
    assert not result.state.escape_pending
    assert any(event.event_type == "improvised_action_failure" for event in result.state.events)
    assert result.state.vigilance > 50
    assert result.state.suspicion > 0


def test_accusation_suggestions_do_not_leak_the_truth_table(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=30)
    state.escape_pending = True
    actions = available_actions(state, engine.case)
    assert actions[0]["target"] == ""
    assert engine.case.truth.killer_name not in actions[0]["description"]



def test_player_can_create_a_temporary_rope_from_room_materials(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=0)
    state.player_room = "cell"
    state.killer_room = "study"
    state.player_skills["dexterity"] = 20
    result = engine.submit_action(
        state,
        PlayerAction(action="freeform", text="我撕下床單，將布條打結做成一根繩索"),
    )
    assert "自製繩索" in result.state.improvised_resources
    assert any(event.event_type == "improvised_resource_created" for event in result.state.events)
