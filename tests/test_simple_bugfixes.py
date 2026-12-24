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


def test_affection_nudge_injected_when_model_omits_it(tmp_path):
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
    # Repeated threats must escalate suspicion (graduated minimum),
    # not only drop respect. Direct calls bypass conversation history,
    # so no repeat-hostility bonus applies here: 5 rounds x +6.
    assert state.suspicion >= 30


def test_verbatim_repeat_gains_decay(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=4)
    line = "我理解你，你也很難，辛苦了。"
    for _ in range(12):
        state = _talk(engine, state, line, approach="empathy")
    # Farming one line for 12 rounds must not max out the relationship.
    assert state.trust < 45
    assert state.affection < 45


def test_model_proposed_stats_are_not_overridden(tmp_path):
    # Wide band: a proposed 0/negative is the model's call and stands,
    # even for clearly empathetic dialogue. No engine floor rewrites it.
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=8)
    state.player_room = state.killer_room = "hall"
    affection_before, trust_before = state.affection, state.trust
    apply_killer_output(
        state, engine.case, engine.persona,
        KillerOutput(speech="別說了。", stat_proposals=[
            StatProposal(stat="affection", delta=0, reason="無動於衷"),
            StatProposal(stat="trust", delta=-2, reason="覺得是套話")]),
        PlayerAction(action="talk", text="我理解你，你也很難，辛苦了，我陪你。"))
    assert state.affection == affection_before
    assert state.trust < trust_before


def test_suspicion_gradient_accusation_below_threat(tmp_path):
    from core.rules import _suspicion_gradient
    assert _suspicion_gradient({"accusation"}, 0) < _suspicion_gradient({"threat"}, 0)
    assert _suspicion_gradient({"threat"}, 0) < _suspicion_gradient({"threat", "accusation"}, 0)
    assert _suspicion_gradient({"threat"}, 5) <= 10  # capped
    assert _suspicion_gradient({"empathy"}, 3) == 0


def test_escort_engine_fallback_only_at_very_high_score(tmp_path):
    # Mid-range warmth: no auto-offer; release is the model's proposal.
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=9)
    state.player_room = state.killer_room = "hall"
    state.trust, state.respect, state.affection = 28, 27, 34
    apply_killer_output(state, engine.case, engine.persona, KillerOutput(speech="再說吧。"),
                        PlayerAction(action="talk", text="你願意帶我離開這裡嗎？"))
    assert not state.world_flags.get("killer_offered_exit")


def test_escort_offer_when_fallback_score_met(tmp_path):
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


def test_search_reveals_at_most_two_clues_with_hint(tmp_path):
    from core.rules import resolve_player_action
    engine = build_engine(runs_dir=tmp_path)
    # Kitchen/study hold 3+ clues; one search must not dump them all.
    for room in ("kitchen", "study"):
        state = engine.new_game(seed=7)
        state.player_room = room
        state.killer_room = "hall"
        state.player_skills["observation"] = 20  # guarantee success
        result = resolve_player_action(state, engine.case,
                                       PlayerAction(action="search", target=room))
        assert len(result["revealed_clues"]) <= 2
        if len([c for c in engine.case.clues if c.room == room]) > 2:
            assert "沒翻完" in result["message"]


def test_kill_gate_opens_when_exposed_and_suspicion_climbing(tmp_path):
    from core.rules import kill_gate_open
    from core.schema import CognitionStage
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=8)
    state.cognition_stage = CognitionStage.EXPOSED
    state.suspicion = 74
    assert not kill_gate_open(state, engine.persona)
    state.suspicion = 76  # below old 90 threshold, reachable in API play
    assert kill_gate_open(state, engine.persona)
