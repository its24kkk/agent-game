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


def test_keywords_never_override_llm_judgment(tmp_path):
    # AI Dungeon / LLM-led contract: even if player text contains a keyword
    # or typo (e.g. "殺" or "報警"), the engine never forces suspicion or
    # relationship stats when the model judges the context cooperative/neutral.
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=2)
    state.player_room = state.killer_room = "hall"
    suspicion_before = state.suspicion
    apply_killer_output(
        state, engine.case, engine.persona,
        KillerOutput(speech="我知道你只是口誤。", dialogue_assessment="cooperative", stat_proposals=[
            StatProposal(stat="trust", delta=2, reason="對方誠懇溝通")]),
        PlayerAction(action="talk", text="你願意親自殺個安排帶我出去嗎？"),
    )
    assert state.suspicion == suspicion_before
    assert state.trust > 20


def test_llm_threatening_assessment_drives_suspicion_consistency(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=3)
    state.player_room = state.killer_room = "hall"
    for _ in range(5):
        apply_killer_output(
            state, engine.case, engine.persona,
            KillerOutput(speech="……", dialogue_assessment="threatening", stat_proposals=[
                StatProposal(stat="respect", delta=-2, reason="被威脅")]),
            PlayerAction(action="talk", text="我會報警抓你，你別逼我。"))
    # Driven by the model's own dialogue_assessment="threatening", not keywords.
    assert state.suspicion >= 20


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
        KillerOutput(speech="冷靜。", dialogue_assessment="threatening", stat_proposals=[
            StatProposal(stat="suspicion", delta=-4, reason="安撫")]),
        PlayerAction(action="talk", text="你就是凶手，我要報警抓你。"))
    assert state.suspicion >= 34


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


def test_suspects_are_not_deceased_victims(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    victims = {case.get("victim") for case in engine.case.truth.past_cases}
    assert engine.case.suspects
    assert not (set(engine.case.suspects) & victims)


def test_death_escalation_warns_then_executes_and_respects_defense(tmp_path):
    from core.schema import CognitionStage
    engine = build_engine(runs_dir=tmp_path)
    # Without defense item: warning first, then DEAD on sustained provocation.
    state = engine.new_game(seed=10)
    state.player_room = state.killer_room = "hall"
    state.cognition_stage = CognitionStage.EXPOSED
    state.suspicion = 78
    threat = PlayerAction(action="talk", text="你就是凶手，我要报警抓你。", approach="threat")
    apply_killer_output(state, engine.case, engine.persona, KillerOutput(speech="住口。", dialogue_assessment="threatening"), threat)
    assert state.status == GameStatus.ONGOING
    assert state.conflict_warning_count == 1
    assert any(e.event_type == "conflict_warning" for e in state.events)

    apply_killer_output(state, engine.case, engine.persona, KillerOutput(speech="别逼我。", dialogue_assessment="threatening"), threat)
    assert state.status == GameStatus.DEAD
    assert state.ending_reason == "killer_attempted_kill"

    # With defense item (I_PIN): second escalation grants escape_chance instead of instant death.
    state2 = engine.new_game(seed=11)
    state2.player_room = state2.killer_room = "hall"
    state2.cognition_stage = CognitionStage.EXPOSED
    state2.suspicion = 80
    state2.inventory.append("I_PIN")
    apply_killer_output(state2, engine.case, engine.persona, KillerOutput(speech="住口。", dialogue_assessment="threatening"), threat)
    apply_killer_output(state2, engine.case, engine.persona, KillerOutput(speech="别逼我。", dialogue_assessment="threatening"), threat)
    assert state2.status == GameStatus.ONGOING
    assert state2.escape_chance is True
    assert "I_PIN" not in state2.inventory


def test_llm_provider_tolerates_malformed_proxy_env(monkeypatch):
    from agents.llm import LLMConfig, OpenAICompatibleProvider
    monkeypatch.setenv("NO_PROXY", "bad:port:1]")
    cfg = LLMConfig({"provider": "openai_compatible", "model": "test"})
    provider = OpenAICompatibleProvider(cfg)
    assert provider.client is not None


def test_llm_gateway_budget_downgrade_and_circuit_breaker():
    from agents.llm import LLMConfig, LLMGateway
    from core.schema import NarratorOutput

    cfg = LLMConfig({
        "provider": "openai_compatible",
        "model": "test",
        "max_retries": 0,
        "budget": {
            "soft_token_limit_per_game": 100,
            "hard_token_limit_per_game": 200,
            "max_consecutive_failures": 2,
            "circuit_cooldown_seconds": 60,
        },
    })
    gateway = LLMGateway(cfg)
    calls = []

    class FakeProvider:
        def generate(self, system_prompt, user_prompt, schema):
            calls.append(len(calls) + 1)
            return {"text": "api", "clue_ids": []}, {"total_tokens": 120, "provider": "openai_compatible", "model": "test"}

    gateway.provider = FakeProvider()
    out1 = gateway.generate_json(NarratorOutput, "s", "u", lambda: NarratorOutput(text="stub"), game_id="g1", call_type="killer_act")
    assert out1.text == "api"
    # Soft limit reached (120 >= 100): narrator downgrades to stub, killer_act still calls provider.
    out2 = gateway.generate_json(NarratorOutput, "s", "u", lambda: NarratorOutput(text="stub"), game_id="g1", call_type="narrator")
    assert out2.text == "stub"
    assert len(calls) == 1
    out3 = gateway.generate_json(NarratorOutput, "s", "u", lambda: NarratorOutput(text="stub"), game_id="g1", call_type="killer_act")
    assert out3.text == "api"
    assert len(calls) == 2
    # Hard limit reached (240 >= 200): even killer_act downgrades to stub.
    out4 = gateway.generate_json(NarratorOutput, "s", "u", lambda: NarratorOutput(text="stub"), game_id="g1", call_type="killer_act")
    assert out4.text == "stub"
    assert len(calls) == 2

    # Circuit breaker: 2 consecutive failures open circuit so 3rd call skips provider.
    fail_calls = []

    class FailingProvider:
        def generate(self, system_prompt, user_prompt, schema):
            fail_calls.append(1)
            raise RuntimeError("timeout")

    gateway.provider = FailingProvider()
    gateway.generate_json(NarratorOutput, "s", "u", lambda: NarratorOutput(text="stub"), game_id="g2", call_type="killer_act")
    gateway.generate_json(NarratorOutput, "s", "u", lambda: NarratorOutput(text="stub"), game_id="g2", call_type="killer_act")
    gateway.generate_json(NarratorOutput, "s", "u", lambda: NarratorOutput(text="stub"), game_id="g2", call_type="killer_act")
    assert len(fail_calls) == 2


def test_adaptive_eval_runners_complete_cleanly(tmp_path):
    from eval.players import run_adaptive_key_route, run_adaptive_provoke_route, run_adaptive_social_route
    engine = build_engine(runs_dir=tmp_path)
    key_state = run_adaptive_key_route(engine, seed=1001)
    assert key_state.status == GameStatus.ESCAPED
    assert key_state.ending_reason == "escaped_with_evidence"
    provoke_state = run_adaptive_provoke_route(engine, seed=1002)
    assert provoke_state.status == GameStatus.DEAD
    social_state = run_adaptive_social_route(engine, seed=1003)
    assert social_state.status == GameStatus.ESCAPED


def test_compact_schema_hint_and_static_persona_prefix_cache(tmp_path):
    import json
    from agents.llm import _compact_schema_hint
    from core.visibility import killer_view
    compact = _compact_schema_hint(KillerOutput)
    full = json.dumps(KillerOutput.model_json_schema(), ensure_ascii=False)
    assert "stat_proposals" in compact
    assert len(compact) < len(full) * 0.5

    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=1)
    captured_systems = []
    orig = engine.killer.gateway.generate_json

    def spy(schema, system_prompt, user_prompt, fallback, *, game_id, call_type):
        if call_type == "killer_act":
            captured_systems.append((system_prompt, user_prompt))
        return orig(schema, system_prompt, user_prompt, fallback, game_id=game_id, call_type=call_type)

    engine.killer.gateway.generate_json = spy
    view1 = killer_view(state, engine.case, engine.persona.model_dump(mode="json"), "player_present")
    engine.killer.act(state, engine.case, engine.persona, view1, None)
    state.suspicion += 10
    view2 = killer_view(state, engine.case, engine.persona.model_dump(mode="json"), "player_present")
    engine.killer.act(state, engine.case, engine.persona, view2, None)
    assert len(captured_systems) == 2
    assert captured_systems[0][0] == captured_systems[1][0]  # byte-identical system prompt for prefix cache
    assert "persona" not in json.loads(captured_systems[0][1])["view"]


def test_structured_memory_promise_breach_and_confront_destroy(tmp_path):
    from core.schema import ClueStatus
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=12)
    state.player_room = state.killer_room = "hall"
    # 1. Player makes a cooperation promise; recorded in structured_memories.
    state = engine.submit_action(state, PlayerAction(action="talk", text="我保证不报警，也会配合你的安排。")).state
    assert any(m.kind == "promise" and m.actor == "player" and m.status == "active" for m in state.structured_memories)

    # 2. Player gets caught searching study -> promise marked broken, trust drops.
    state.door_locked["study"] = False
    state.player_room = state.killer_room = "study"
    trust_before = state.trust
    state = engine.submit_action(state, PlayerAction(action="search", target="study")).state
    assert any(m.kind == "promise" and m.status == "broken" for m in state.structured_memories)
    assert state.trust < trust_before

    # 3. Confront with revealed destroyable clue C05 -> exposes lie & triggers proactive destroy at slot end.
    state.clue_status["C05"] = ClueStatus.REVEALED
    if "C05" not in state.discovered_clues:
        state.discovered_clues.append("C05")
    state.player_skills["reasoning"] = 20
    state.player_room = state.killer_room = "hall"
    res = engine.submit_action(state, PlayerAction(action="confront", target="C05", text="我在厨房看到采购记录了")).state
    assert "C05" in res.exposed_clues_to_killer or res.clue_status["C05"] == ClueStatus.DESTROYED
    # Finish slot -> proactive AI destroys exposed uncarried C05.
    engine._finish_slot(res)
    assert res.clue_status["C05"] == ClueStatus.DESTROYED


def test_proactive_relock_under_high_vigilance(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=13)
    state.vigilance = 80
    state.killer_room = "hall"
    state.player_room = "cell"
    state.door_locked["study"] = False
    engine._finish_slot(state)
    assert state.door_locked["study"] is True


def test_difficulty_presets_and_ending_gallery_profile(tmp_path):
    from core.rules import _roll_check, kill_gate_open
    from core.schema import CognitionStage
    engine = build_engine(runs_dir=tmp_path)
    story = engine.new_game(seed=14, difficulty="story")
    hard = engine.new_game(seed=14, difficulty="hardcore")
    c_story = _roll_check(story, "observation", 12, "diff_test")
    c_hard = _roll_check(hard, "observation", 12, "diff_test")
    assert c_story["difficulty"] == 10
    assert c_hard["difficulty"] == 14
    story.cognition_stage = hard.cognition_stage = CognitionStage.EXPOSED
    story.suspicion = hard.suspicion = 70
    assert not kill_gate_open(story, engine.persona)
    assert kill_gate_open(hard, engine.persona)

    # Ending gallery persists across runs in runs/profile.json
    story.escape_pending = True
    engine.accuse(story, engine.case.suspects[0])
    profile = engine.profiles.load()
    assert profile["total_games"] >= 1
    assert "escaped_wrong_accusation" in profile["unlocked_endings"]
    assert "迷雾误判" in engine.profiles.gallery_markdown()


def test_single_wait_still_triggers_scheduled_npc_action(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=7)
    state.killer_room = "study"
    state.elapsed_minutes = engine.npc_interval_minutes - 1
    called = []

    def spy_act(st, case, persona, view, action):
        called.append(view["trigger"])
        return KillerOutput()

    engine.killer.act = spy_act
    engine.submit_action(state, PlayerAction(action="wait"))
    assert "scheduled" in called


def test_exposed_revokes_stale_killer_offered_exit_flag(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=15)
    state.player_room = state.killer_room = "hall"
    state.world_flags["killer_offered_exit"] = True
    state.suspicion = 68
    apply_killer_output(
        state, engine.case, engine.persona,
        KillerOutput(speech="夠了。", dialogue_assessment="threatening"),
        PlayerAction(action="talk", text="你就是凶手，我要報警抓你。", approach="threat"),
    )
    assert state.cognition_stage.value == "exposed"
    assert state.world_flags.get("killer_offered_exit") is False


def test_gm_arbiter_reviews_exit_offer_and_high_tension_conflict(tmp_path):
    from core.schema import ArbiterDecision, CognitionStage, WorldProposal
    engine = build_engine(runs_dir=tmp_path)

    # 1. Routine turn does NOT call arbiter (0 extra LLM calls).
    state = engine.new_game(seed=16)
    state.player_room = state.killer_room = "hall"
    arbiter_calls = []
    orig_adj = engine.arbiter.adjudicate

    def spy_adj(st, case, persona, kout, trigger, paction=None):
        arbiter_calls.append(trigger)
        return orig_adj(st, case, persona, kout, trigger, paction)

    engine.arbiter.adjudicate = spy_adj
    engine._apply_killer_with_arbiter(state, KillerOutput(speech="早。"), PlayerAction(action="talk", text="早。"))
    assert arbiter_calls == []

    # 2. Arbiter can deny an OOC exit offer (e.g. killer's thought is hostile/suspicious).
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=False, override_action="deny_exit", reason="內心仍在高度懷疑，直接放行不合邏輯。"
    )
    rejected = engine._apply_killer_with_arbiter(
        state,
        KillerOutput(
            thought="她肯定在騙我，不能放她走。",
            speech="好吧你走吧。",
            world_proposals=[WorldProposal(flag="killer_offered_exit", value=True, reason="突兀放行")],
        ),
        PlayerAction(action="talk", text="帶我出去。"),
    )
    assert not state.world_flags.get("killer_offered_exit")
    assert any("規則裁判 AI 駁回放行" in r.get("reason", "") for r in rejected)

    # 3. Arbiter can escalate high-tension exposed standoff even if killer AI hesitated.
    state2 = engine.new_game(seed=17)
    state2.player_room = state2.killer_room = "hall"
    state2.cognition_stage = CognitionStage.EXPOSED
    state2.suspicion = 80
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=True, override_action="attempt_kill", reason="掩護徹底破產且已多次警告，衝突不可避免。"
    )
    engine._apply_killer_with_arbiter(
        state2,
        KillerOutput(thought="退路已經斷了，不能讓她活著離開。", speech="……", dialogue_assessment="threatening"),
        PlayerAction(action="talk", text="我已經知道一切了。", approach="threat"),
    )
    assert state2.status == GameStatus.DEAD
    assert state2.ending_reason == "killer_attempted_kill"
    assert any(e.event_type == "gm_arbiter_ruling" and not e.visible_to_player for e in state2.events)


def test_gm_arbiter_release_opportunity_deny_destroy_and_stat_nudge(tmp_path):
    from core.schema import ArbiterDecision, ClueStatus, KillerToolCall
    engine = build_engine(runs_dir=tmp_path)

    # 1. evaluate_release_opportunity can grant exit + apply bounded stat adjustment.
    state = engine.new_game(seed=18)
    state.player_room = state.killer_room = "hall"
    state.trust, state.respect, state.affection = 30, 28, 34  # release score >= 55
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=True,
        override_action="grant_exit",
        consistency_check="hesitant",
        confidence="high",
        suggested_stat_adjustments=[StatProposal(stat="trust", delta=5, reason="內心已鬆動")],  # clamped to +3
        reason="內心已傾向放行以維持掩護。",
    )
    engine._apply_killer_with_arbiter(
        state,
        KillerOutput(thought="讓她離開或許更安全。", speech="……好吧。"),
        PlayerAction(action="talk", text="你願意帶我離開這裡嗎？"),
    )
    assert state.world_flags.get("killer_offered_exit") is True
    assert state.trust == 33  # clamped from +5 to +3

    # 2. review_evidence_destruction can deny unjustified destruction.
    state2 = engine.new_game(seed=19)
    state2.killer_room = "kitchen"
    state2.clue_status["C05"] = ClueStatus.REVEALED
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=False, override_action="deny_destroy", consistency_check="contradictory", reason="無風險跡象卻突兀毀證。"
    )
    rejected = engine._apply_killer_with_arbiter(
        state2,
        KillerOutput(thought="沒什麼異常。", actions=[KillerToolCall(tool="destroy_evidence", args={"clue_id": "C05"})]),
        None,
    )
    assert state2.clue_status["C05"] == ClueStatus.REVEALED
    assert any("駁回銷毀證據" in r.get("reason", "") for r in rejected)


def test_gm_arbiter_wakes_at_api_provoke_scale(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=20)
    state.player_room = state.killer_room = "hall"
    state.suspicion = 64
    state.respect = 10
    triggers = []
    orig = engine.arbiter.adjudicate

    def spy(st, case, persona, kout, trigger, paction=None, **kwargs):
        triggers.append(trigger)
        return orig(st, case, persona, kout, trigger, paction, **kwargs)

    engine.arbiter.adjudicate = spy
    threat = PlayerAction(action="talk", text="你就是凶手，我要報警抓你。", approach="threat")
    # 1st hostile turn at suspicion 64 / respect 10 -> wakes arbiter & issues warning.
    engine._apply_killer_with_arbiter(
        state,
        KillerOutput(thought="她已經逼到頭了。", speech="住口。", dialogue_assessment="threatening"),
        threat,
    )
    assert "evaluate_high_tension" in triggers
    assert state.conflict_warning_count == 1
    assert state.status == GameStatus.ONGOING

    # 2nd hostile turn after warning at suspicion >= 65 / respect <= 15 -> escalates to conflict.
    engine._apply_killer_with_arbiter(
        state,
        KillerOutput(thought="沒辦法了，不能再留。", speech="……", dialogue_assessment="threatening"),
        threat,
    )
    assert state.status == GameStatus.DEAD
    assert state.ending_reason == "killer_attempted_kill"


def test_gm_arbiter_creative_gambit_unlock_and_grant_item_respects_physics(tmp_path):
    from core.schema import ArbiterDecision
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=21)
    state.player_room = state.killer_room = "hall"
    assert state.door_locked["study"] is True

    # 1. Valid creative bargain: arbiter authorizes unlocking study (killer owns K_STUDY).
    triggers = []

    def spy_unlock(st, case, persona, kout, trigger, paction=None, **kwargs):
        triggers.append(trigger)
        return ArbiterDecision(
            approved=True, override_action="unlock_door", target_id="study",
            consistency_check="coherent", confidence="high", reason="用開書房換取停手符合自保邏輯。",
        )

    engine.arbiter.adjudicate = spy_unlock
    engine._apply_killer_with_arbiter(
        state,
        KillerOutput(thought="既然她願意交換條件，開書房給她看反而能穩住她。", speech="行，我開給你看。", dialogue_assessment="cooperative"),
        PlayerAction(action="talk", text="我們交換條件，你打開書房門，我就不追究過去的事。", approach="bargain"),
    )
    assert "evaluate_creative_gambit" in triggers
    assert state.door_locked["study"] is False

    # 2. Physics guardrail: arbiter cannot hallucinate unlocking a non-existent door or giving unowned item.
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=True, override_action="grant_item", target_id="I_MAGIC_LASER", reason="幻覺測試",
    )
    rejected = engine._apply_killer_with_arbiter(
        state,
        KillerOutput(thought="測試", speech="拿去。"),
        PlayerAction(action="talk", text="我們交換條件，把鑰匙給我。", approach="bargain"),
    )
    assert "I_MAGIC_LASER" not in state.inventory
    assert any("物理邊界校驗未通過" in r.get("reason", "") for r in rejected)

    # 3. Valid grant_item: killer hands over K_BASEMENT (in persona.killer_keys).
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=True, override_action="grant_item", target_id="K_BASEMENT", reason="交易成立，移交鑰匙。",
    )
    engine._apply_killer_with_arbiter(
        state,
        KillerOutput(thought="把地下室鑰匙給她換她閉嘴。", speech="拿去吧。"),
        PlayerAction(action="talk", text="我們交換條件，把地下室鑰匙給我。", approach="bargain"),
    )
    assert "K_BASEMENT" in state.inventory


def test_override_narration_bidirectional_and_written_to_killer_history(tmp_path):
    from core.schema import ArbiterDecision, WorldProposal
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=22)
    state.player_room = state.killer_room = "hall"
    # Even if arbiter returns empty override_narration, literary fallback must populate it.
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=False, override_action="deny_exit", override_narration="", reason="懷疑仍高。",
    )
    engine._apply_killer_with_arbiter(
        state,
        KillerOutput(
            thought="其實我還不信任她。",
            speech="好吧，門開著你走吧。",
            world_proposals=[WorldProposal(flag="killer_offered_exit", value=True, reason="放行")],
        ),
        PlayerAction(action="talk", text="讓我離開吧。"),
    )
    assert not state.world_flags.get("killer_offered_exit")
    pivots = [e for e in state.events if e.event_type == "arbiter_narration_pivot"]
    assert pivots and pivots[-1].message.strip()
    assert pivots[-1].visible_to_player and pivots[-1].visible_to_killer
    assert any("[行動轉折]" in t.get("text", "") for t in state.conversation_history)


def test_unified_arbiter_pass_aggregates_multiple_triggers_in_single_call(tmp_path):
    from core.schema import ArbiterDecision
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=23)
    state.player_room = state.killer_room = "hall"
    state.suspicion = 65
    state.respect = 10
    seen = []

    def spy_adj(st, case, persona, kout, trigger, paction=None, all_triggers=None):
        seen.append((trigger, list(all_triggers or [])))
        return ArbiterDecision(approved=True, override_action="warn_conflict", reason="高危對峙優先於交易。")

    engine.arbiter.adjudicate = spy_adj
    engine._apply_killer_with_arbiter(
        state,
        KillerOutput(thought="她拿條件逼我，但我不能退。", speech="別逼我。", dialogue_assessment="threatening"),
        PlayerAction(action="talk", text="我們交換條件，把書房鑰匙給我，否則我報警。", approach="bargain"),
    )
    assert len(seen) == 1
    primary, all_t = seen[0]
    assert primary == "evaluate_high_tension"
    assert "evaluate_high_tension" in all_t and "evaluate_creative_gambit" in all_t
    rulings = [e for e in state.events if e.event_type == "gm_arbiter_ruling"]
    assert rulings and rulings[-1].details["trigger"] == primary
    assert rulings[-1].details["all_triggers"] == all_t


def test_authorized_door_no_same_day_relock_and_revoked_on_rollover_or_exposure(tmp_path):
    from core.schema import ArbiterDecision
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=24)
    state.player_room = state.killer_room = "hall"
    state.vigilance = 80
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=True, override_action="unlock_door", target_id="study", reason="同意暫時開書房。",
    )
    engine._apply_killer_with_arbiter(
        state,
        KillerOutput(thought="給她看一眼書房。", speech="進去吧。", dialogue_assessment="cooperative"),
        PlayerAction(action="talk", text="我們交換條件，你打開書房門。", approach="bargain"),
    )
    assert state.door_locked["study"] is False
    assert state.killer_authorized_doors.get("study") == state.day

    # Same-day slot end under high vigilance: must NOT relock authorized door.
    state.player_room = "cell"
    engine._finish_slot(state)
    assert state.door_locked["study"] is False

    # Exposure immediately clears authorization; next slot end in hall relocks it.
    state.suspicion = 75
    from core.rules import _update_cognition
    _update_cognition(state)
    assert not state.killer_authorized_doors
    state.killer_room = "hall"
    engine.killer.act = lambda *a, **k: KillerOutput()  # keep killer in hall to test relock rule
    engine._finish_slot(state)
    assert state.door_locked["study"] is True


def test_pinned_memories_never_evicted_and_deduplicated(tmp_path):
    from core.schema import MemoryEntry, Slot
    from core.visibility import killer_view
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=25)
    state.structured_memories.append(MemoryEntry(
        id="mem_exposed_lie", kind="lie", actor="killer", topic="is_nurse",
        summary="護理師謊言已被拆穿", day=1, slot=Slot.MORNING, status="exposed", weight=3,
    ))
    state.structured_memories.append(MemoryEntry(
        id="mem_active_promise", kind="promise", actor="player", topic="no_report",
        summary="玩家承諾不報警", day=1, slot=Slot.MORNING, status="active", weight=3,
    ))
    # Flood with 10 high-weight bond events on later days.
    for i in range(10):
        state.structured_memories.append(MemoryEntry(
            id=f"bond_{i}", kind="bond_event", actor="player", topic=f"topic_{i}",
            summary=f"高權重互動 {i}", day=4, slot=Slot.EVENING, status="active", weight=5,
        ))
    view = killer_view(state, engine.case, engine.persona.model_dump(mode="json"), "player_present")
    mems = view["structured_memories"]
    ids = [m["id"] for m in mems]
    assert "mem_exposed_lie" in ids
    assert "mem_active_promise" in ids
    assert len(ids) == len(set(ids))  # strictly deduplicated
    assert len(ids) <= 10


def test_destroyed_evidence_spawns_non_destroyable_forensic_trace(tmp_path):
    from core.schema import ClueStatus
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=26)
    state.clue_status["C05"] = ClueStatus.REVEALED
    state.discovered_clues.append("C05")
    state.exposed_clues_to_killer.append("C05")
    engine._finish_slot(state)
    assert state.clue_status["C05"] == ClueStatus.DESTROYED
    assert "T_C05" in state.dynamic_clues
    trace = state.dynamic_clues["T_C05"]
    assert trace.destroyable is False
    assert trace.room == "kitchen"
    assert state.clue_status["T_C05"] == ClueStatus.HIDDEN

    # Player can discover the forensic trace in kitchen and use it to confront.
    state.player_room = "kitchen"
    state.killer_room = "hall"
    state.player_skills["observation"] = 20
    # Mark other kitchen clues revealed so search surfaces T_C05 cleanly.
    for c in engine.case.clues:
        if c.room == "kitchen" and c.id != "C05":
            state.clue_status[c.id] = ClueStatus.REVEALED
    search_res = engine.submit_action(state, PlayerAction(action="search", target="kitchen")).state
    assert "T_C05" in search_res.discovered_clues
    search_res.player_room = search_res.killer_room = "hall"
    search_res.player_skills["reasoning"] = 20
    confront_res = engine.submit_action(search_res, PlayerAction(action="confront", target="T_C05", text="廚房有焦痕")).state
    assert any(m.status == "exposed" for m in confront_res.structured_memories)


def test_concurrent_submit_action_serialized_per_game_id(tmp_path):
    import threading
    import time
    engine = build_engine(runs_dir=tmp_path)
    state = engine.new_game(seed=27)
    active = 0
    max_overlap = 0
    guard = threading.Lock()
    orig_locked = engine._submit_action_locked

    def slow_locked(st, act):
        nonlocal active, max_overlap
        with guard:
            active += 1
            max_overlap = max(max_overlap, active)
        time.sleep(0.05)
        try:
            return orig_locked(st, act)
        finally:
            with guard:
                active -= 1

    engine._submit_action_locked = slow_locked
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(engine.submit_action(state.model_copy(deep=True), PlayerAction(action="wait")))),
        threading.Thread(target=lambda: results.append(engine.submit_action(state.model_copy(deep=True), PlayerAction(action="wait")))),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 2
    assert max_overlap == 1  # strictly serialized by per-game_id lock


def test_offscreen_deny_destroy_no_player_leak_and_dynamic_clue_views_and_quadrant(tmp_path):
    from core.intent import intent_view
    from core.rules import relationship_quadrant
    from core.schema import ArbiterDecision, ClueStatus, KillerToolCall
    from core.visibility import narrator_view

    engine = build_engine(runs_dir=tmp_path)
    # 1. Offscreen deny_destroy must NEVER leak to player events or conversation_history.
    state = engine.new_game(seed=28)
    state.player_room = "cell"
    state.killer_room = "kitchen"
    state.clue_status["C05"] = ClueStatus.REVEALED
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=False, override_action="deny_destroy", override_narration="沈遠停住了銷毀的手。", reason="動機不足。",
    )
    engine._apply_killer_with_arbiter(
        state,
        KillerOutput(thought="要不要處理採購單。", actions=[KillerToolCall(tool="destroy_evidence", args={"clue_id": "C05"})]),
        None,
    )
    pivots = [e for e in state.events if e.event_type == "arbiter_narration_pivot"]
    assert pivots and pivots[-1].visible_to_player is False and pivots[-1].visible_to_killer is True
    assert not any("[行動轉折]" in t.get("text", "") for t in state.conversation_history)

    # 2. Dynamic forensic trace T_C05 is surfaced in narrator_view, intent_view, and survives JSON reload.
    state.exposed_clues_to_killer.append("C05")
    engine._finish_slot(state)
    state.clue_status["T_C05"] = ClueStatus.REVEALED
    state.discovered_clues.append("T_C05")
    reloaded = type(state).model_validate_json(state.model_dump_json())
    assert "T_C05" in reloaded.dynamic_clues
    assert any(c["id"] == "T_C05" for c in narrator_view(reloaded, engine.case, {"action": "search", "revealed_clues": ["T_C05"]})["revealed_clues"])
    assert any(c["id"] == "T_C05" for c in intent_view(reloaded, engine)["clues"])

    # 3. Quadrant high-affection threshold (>=50) does not falsely trigger obsessive_tension at initial 30..45.
    state.affection = 42
    state.suspicion = 65
    assert relationship_quadrant(state) == "hostile_threat"
    state.affection = 52
    assert relationship_quadrant(state) == "obsessive_tension"


def test_p0_and_p1_snapshot_audit_fixes(tmp_path):
    from core.intent import preview_intent
    from core.schema import ArbiterDecision, ClueStatus, MemoryEntry, Slot

    engine = build_engine(runs_dir=tmp_path)

    # 1. Traditional Chinese accusation of red-herring suspects ("陳默", "顧衡") works.
    for trad_name in ("陳默", "顧衡"):
        s = engine.new_game(seed=30)
        s.escape_pending = True
        r = engine.accuse(s, trad_name)
        assert r.state.status == GameStatus.ESCAPED
        assert r.state.ending_reason == "escaped_wrong_accusation"

    # 2. No 4th-wall "（裁判：" leak in player-visible events & no duplicate player event on grant_exit.
    s2 = engine.new_game(seed=31)
    s2.player_room = s2.killer_room = "hall"
    s2.trust, s2.respect, s2.affection = 30, 28, 34
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=True, override_action="grant_exit",
        override_narration="沈遠微頓片刻，終究鬆口示意可以帶你離開。", reason="內部審核理由",
    )
    start_idx = len(s2.events)
    engine._apply_killer_with_arbiter(
        s2, KillerOutput(thought="放行。", speech="……"),
        PlayerAction(action="talk", text="你願意帶我離開這裡嗎？"),
    )
    player_evts = [e for e in s2.events[start_idx:] if e.visible_to_player]
    assert all("（裁判：" not in e.message for e in player_evts)
    assert sum(1 for e in player_evts if e.event_type in {"arbiter_narration_pivot", "world_proposal_accepted"}) == 1

    # 3. Natural-language confront reachable via preview_intent, logs to conversation_history,
    #    and only exposes matching topic lie (not unrelated lies).
    s3 = engine.new_game(seed=32)
    s3.player_room = s3.killer_room = "hall"
    s3.clue_status["C05"] = ClueStatus.REVEALED
    s3.discovered_clues.append("C05")
    s3.structured_memories.extend([
        MemoryEntry(id="lie_nurse", kind="lie", actor="killer", topic="is_nurse", summary="自稱護理師", day=1, slot=Slot.MORNING, status="active", weight=3),
        MemoryEntry(id="lie_victims", kind="lie", actor="killer", topic="never_met_past_victims", summary="不認識受害者", day=1, slot=Slot.MORNING, status="active", weight=3),
    ])
    draft = preview_intent(engine, s3, "我拿出採購單質問沈遠").draft
    assert draft.status == "ready" and draft.steps[0].action == "confront" and draft.steps[0].target == "C05"
    s3.player_skills["reasoning"] = 20
    s3 = engine.submit_action(s3, draft.steps[0].player_action()).state
    assert any("採購單" in t.get("text", "") for t in s3.conversation_history if t.get("speaker") == "player")
    by_id = {m.id: m.status for m in s3.structured_memories}
    assert by_id["lie_nurse"] == "exposed"
    assert by_id["lie_victims"] == "active"  # unrelated lie NOT exposed

    # 4. Offscreen destroy does NOT teleport into player's room; once player leaves,
    #    targeted search on kitchen_receipts discovers T_C05 and observe T_C05 succeeds.
    s4 = engine.new_game(seed=33)
    s4.player_room = "kitchen"
    s4.killer_room = "hall"
    s4.clue_status["C05"] = ClueStatus.REVEALED
    s4.discovered_clues.append("C05")
    s4.exposed_clues_to_killer.append("C05")
    engine._finish_slot(s4)
    assert s4.clue_status["C05"] == ClueStatus.REVEALED  # player was in kitchen -> not teleport-destroyed
    s4.player_room = "cell"
    engine._finish_slot(s4)
    assert s4.clue_status["C05"] == ClueStatus.DESTROYED
    assert "T_C05" in s4.dynamic_clues
    s4.player_room = "kitchen"
    s4.killer_room = "hall"
    s4.player_skills["observation"] = 20
    s4 = engine.submit_action(s4, PlayerAction(action="search", target="kitchen_receipts")).state
    assert "T_C05" in s4.discovered_clues
    obs = engine.submit_action(s4, PlayerAction(action="observe", target="T_C05"))
    assert obs.outcome == "executed"

    # 5. grant_item blocks K_EXIT & negated promise is not recorded as active promise.
    s5 = engine.new_game(seed=34)
    s5.player_room = s5.killer_room = "hall"
    engine.arbiter.adjudicate = lambda *a, **k: ArbiterDecision(
        approved=True, override_action="grant_item", target_id="K_EXIT", reason="測試越權",
    )
    rej = engine._apply_killer_with_arbiter(
        s5, KillerOutput(thought="給她。", speech="拿去。"),
        PlayerAction(action="talk", text="我們交換條件，把鑰匙給我。", approach="bargain"),
    )
    assert "K_EXIT" not in s5.inventory and rej
    apply_killer_output(
        s5, engine.case, engine.persona, KillerOutput(speech="隨你。"),
        PlayerAction(action="talk", text="我不會配合你的安排，也沒答應你什麼。"),
    )
    assert not any(m.kind == "promise" and m.actor == "player" for m in s5.structured_memories)
