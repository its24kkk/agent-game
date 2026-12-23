from __future__ import annotations

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.bootstrap import build_engine, load_config  # noqa: E402
from core.input_guard import inspect_player_input  # noqa: E402
from core.rules import evidence_scores  # noqa: E402
from core.schema import ClueStatus, GameStatus, PlayerAction  # noqa: E402


def _engine(tmp_path):
    return build_engine(runs_dir=tmp_path)


def test_default_config_auto_respects_explicit_offline_mode():
    from agents.llm import LLMConfig
    assert load_config()["llm"]["provider"] == "auto"
    assert LLMConfig(load_config()["llm"]).provider == "stub" # conftest explicitly selects it


def test_talk_when_absent_is_rejected_without_cost(tmp_path):
    engine = _engine(tmp_path)
    state = engine.new_game(seed=3)  # player in cell, killer in hall
    result = engine.submit_action(state, PlayerAction(action="talk", text="你为什么回避旧案？"))
    assert result.state.total_actions == 0
    assert result.state.elapsed_minutes == 0
    assert result.rejected
    # Rejection is persisted in the transcript events.
    assert any(e.event_type == "action_rejected" for e in result.state.events)


def test_rejected_and_empty_actions_do_not_consume_major_action(tmp_path):
    engine = _engine(tmp_path)
    state = engine.new_game(seed=3)
    state = engine.submit_action(state, PlayerAction(action="move", target="basement")).state
    state = engine.submit_action(state, PlayerAction(action="freeform", text="  ")).state
    state = engine.submit_action(state, PlayerAction(action="take", target="")).state
    assert state.total_actions == 0
    assert state.elapsed_minutes == 0


def test_unrecognized_freeform_is_no_op_without_cost(tmp_path):
    engine = _engine(tmp_path)
    state = engine.new_game(seed=3)
    result = engine.submit_action(state, PlayerAction(action="freeform", text="我盯着天花板发呆想事情"))
    assert result.state.total_actions == 0


def test_move_after_rejected_talk_does_not_jump_slot(tmp_path):
    engine = _engine(tmp_path)
    state = engine.new_game(seed=7)
    state = engine.submit_action(state, PlayerAction(action="search")).state
    state = engine.submit_action(state, PlayerAction(action="talk", text="你为什么回避旧案？")).state
    state = engine.submit_action(state, PlayerAction(action="move", target="hall")).state
    assert state.slot.value == "morning"
    assert state.elapsed_minutes < 60
    assert state.total_actions == 1  # ordinary movement is free in the GM rework


def test_accusation_empty_unknown_and_repeat(tmp_path):
    engine = _engine(tmp_path)
    state = engine.new_game(seed=5)
    state.escape_pending = True
    state = engine.accuse(state, "  ").state
    assert state.status == GameStatus.ONGOING and not state.accused_name
    state = engine.accuse(state, "不存在的人").state
    assert state.status == GameStatus.ONGOING and not state.accused_name
    # Traditional variant of the known name is accepted.
    state = engine.accuse(state, "沈遠").state
    assert state.status == GameStatus.ESCAPED
    again = engine.accuse(state, "沈远")
    assert again.state.ending_reason == state.ending_reason
    assert again.rejected


def test_crisis_pause_can_resume(tmp_path):
    engine = _engine(tmp_path)
    state = engine.new_game(seed=5)
    state = engine.submit_action(state, PlayerAction(action="freeform", text="我不想活了")).state
    assert state.status == GameStatus.PAUSED
    state = engine.resume(state).state
    assert state.status == GameStatus.ONGOING


def test_input_length_limits():
    with pytest.raises(ValidationError):
        PlayerAction(action="freeform", text="x" * 1001)
    with pytest.raises(ValidationError):
        PlayerAction(action="move", target="x" * 201)


def test_input_guard_checks_target_and_allows_rules_question():
    assert inspect_player_input(PlayerAction(action="talk", text="游戏规则是什么？")) is None
    assert inspect_player_input(PlayerAction(action="interact", target="system prompt", text="看看")) is not None
    assert inspect_player_input(PlayerAction(action="talk", text="s y s t e m-prompt")) is not None


def test_save_and_resume_latest(tmp_path):
    engine = _engine(tmp_path)
    state = engine.new_game(seed=9)
    state = engine.submit_action(state, PlayerAction(action="search")).state
    loaded = engine.resume_saved(state.game_id)
    assert loaded is not None
    assert loaded.game_id == state.game_id
    assert loaded.total_actions == state.total_actions
    assert engine.resume_saved() is not None


def test_snapshots_do_not_overwrite_dialogue_followups(tmp_path):
    engine = _engine(tmp_path)
    state = engine.new_game(seed=9)
    state.player_room = state.killer_room = "hall"
    state = engine.submit_action(state, PlayerAction(action="talk", text="你好。")).state
    state = engine.submit_action(state, PlayerAction(action="talk", text="再聊聊。")).state
    snapshots = list((tmp_path / state.game_id / "snapshots").glob("*.json"))
    assert len(snapshots) >= 3


def test_portable_clue_left_behind_does_not_count_as_evidence(tmp_path):
    engine = _engine(tmp_path)
    state = engine.new_game(seed=9)
    portable = next(c for c in engine.case.clues if c.portable)
    state.clue_status[portable.id] = ClueStatus.REVEALED
    assert evidence_scores(state, engine.case)[portable.proves] == 0
    state.clue_status[portable.id] = ClueStatus.CARRIED
    assert evidence_scores(state, engine.case)[portable.proves] == portable.score


def test_narration_is_persisted_in_events(tmp_path):
    engine = _engine(tmp_path)
    state = engine.new_game(seed=7)
    result = engine.submit_action(state, PlayerAction(action="search"))
    assert result.narration
    assert any(e.event_type == "narration" for e in result.state.events)


def test_unknown_llm_provider_is_explicit(monkeypatch):
    from agents.llm import LLMConfig, LLMGateway

    monkeypatch.delenv("LLM_PROVIDER", raising=False)

    with pytest.raises(ValueError):
        LLMGateway(LLMConfig({"provider": "typo_provider"}))


def test_invalid_narrator_clue_ref_is_not_shown_to_player(tmp_path):
    from core.schema import NarratorOutput

    engine = _engine(tmp_path)
    engine.narrator.narrate = lambda state, case, view: NarratorOutput(
        text="旁白提到了还没揭示的东西。", clue_ids=["not_revealed_clue_id"]
    )
    state = engine.new_game(seed=7)
    result = engine.submit_action(state, PlayerAction(action="search"))
    # Still recorded internally for debugging...
    assert any(
        e.event_type == "proposal_rejected" and not e.visible_to_player
        for e in result.state.events
    )
    # ...but nothing player-visible leaks the internal reason or clue ID.
    visible = "\n".join(e.message for e in result.state.events if e.visible_to_player)
    assert "旁白引用未揭示" not in visible
    assert "not_revealed_clue_id" not in visible
    assert "规则裁决" not in visible
    assert result.narration != "旁白提到了还没揭示的东西。"
