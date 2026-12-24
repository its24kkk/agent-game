"""Regression tests for the simple fixes from the 2026-12-24 API playtests.

API playtests showed: wrong-accusation ending unreachable with real case
data, affection never moving, social release / death unreachable at API
stat scale, verbatim-repeat farming in stub, and schema fallbacks from
stray model fields.
"""
from agents.llm import _strip_unknown_fields
from core.bootstrap import build_engine
from core.rules import apply_killer_output
from core.schema import GameStatus, KillerOutput, PlayerAction, StatProposal


def _talk(engine, state, text, approach="auto"):
    state.player_room = state.killer_room = "hall"
    return engine.submit_action(
        state, PlayerAction(action="talk", text=text, approach=approach)).state


def test_wrong_accusation_reachable_with_real_case(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    assert engine.case.suspects  # case data must name candidates
    state = engine.new_game(seed=1)
    state.escape_pending = True
    result = engine.accuse(state, engine.case.suspects[0])
    assert result.state.status == GameStatus.ESCAPED
    assert result.state.ending_reason == "escaped_wrong_accusation"


def test_affection_floor_injected_when_model_omits_it(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=2)
    state.player_room = state.killer_room = "hall"
    # Simulate an API reply that proposes nothing at all.
    apply_killer_output(state, engine.case, engine.persona, KillerOutput(speech="嗯。"),
                        PlayerAction(action="talk", text="我理解你，你也很難，辛苦了。"))
    assert state.affection > 30
    assert state.trust > 20


def test_threat_raises_suspicion_at_api_scale(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=3)
    state.player_room = state.killer_room = "hall"
    for _ in range(5):
        apply_killer_output(
            state, engine.case, engine.persona,
            KillerOutput(speech="……", stat_proposals=[
                StatProposal(stat="respect", delta=-2, reason="被威脅")]),
            PlayerAction(action="talk", text="我會報警抓你，你別逼我。"))
    # Repeated threats must escalate suspicion, not only drop respect.
    assert state.suspicion >= 40


def test_verbatim_repeat_gains_decay(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=4)
    line = "我理解你，你也很難，辛苦了。"
    for _ in range(12):
        state = _talk(engine, state, line, approach="empathy")
    # Farming one line for 12 rounds must not max out the relationship.
    assert state.trust < 45
    assert state.affection < 45


def test_escort_offer_when_release_score_met(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=5)
    state.player_room = state.killer_room = "hall"
    state.trust, state.respect, state.affection = 32, 30, 36
    apply_killer_output(state, engine.case, engine.persona, KillerOutput(speech="好。"),
                        PlayerAction(action="talk", text="你願意帶我離開這裡嗎？"))
    assert state.world_flags.get("killer_offered_exit") is True


def test_escort_not_offered_at_initial_stats(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=6)
    state.player_room = state.killer_room = "hall"
    apply_killer_output(state, engine.case, engine.persona, KillerOutput(speech="不行。"),
                        PlayerAction(action="talk", text="帶我離開這裡。"))
    assert not state.world_flags.get("killer_offered_exit")


def test_strip_unknown_fields_from_model_output():
    raw = {"speech": "好", "trigger": "player_present",
           "stat_proposals": [{"stat": "trust", "delta": 1, "reason": "x",
                               "trigger": "talk"}]}
    cleaned = _strip_unknown_fields(KillerOutput, raw)
    output = KillerOutput.model_validate(cleaned)
    assert output.speech == "好"
    assert output.stat_proposals[0].stat == "trust"


def test_negated_report_promise_is_not_a_threat(tmp_path):
    from core.rules import _dialogue_tones
    tones = _dialogue_tones("如果我保证离开后不报警、不追究，你愿意放我走吗？")
    assert "threat" not in tones
    assert "escort" in tones


def test_threat_cannot_lower_suspicion(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=7)
    state.player_room = state.killer_room = "hall"
    state.suspicion = 30
    apply_killer_output(
        state, engine.case, engine.persona,
        KillerOutput(speech="冷静。", stat_proposals=[
            StatProposal(stat="suspicion", delta=-4, reason="安撫")]),
        PlayerAction(action="talk", text="你就是凶手，我要报警抓你。"))
    assert state.suspicion >= 38
