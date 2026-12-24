from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from .llm import LLMGateway
from core.rules import calculate_story_pressure, kill_gate_open
from core.schema import (
    ArbiterDecision,
    CaseData,
    CognitionStage,
    GameState,
    KillerOutput,
    Persona,
    PlayerAction,
)

ArbiterTrigger = Literal["review_exit_offer", "review_kill_attempt", "evaluate_high_tension"]


class ArbiterAgent:
    """Event-driven GM Rule Arbiter for high-stakes NPC decisions.

    Invoked only at pivotal moments (exit offers, kill attempts, or high-tension
    exposed standoffs), never on routine turns. Evaluates whether the killer's
    internal thought, stats, and memories coherently justify the decision.
    """

    def __init__(self, gateway: LLMGateway) -> None:
        self.gateway = gateway

    def adjudicate(
        self,
        state: GameState,
        case: CaseData,
        persona: Persona,
        killer_output: KillerOutput,
        trigger_reason: ArbiterTrigger,
        player_action: PlayerAction | None = None,
    ) -> ArbiterDecision:
        prompt_path = Path(__file__).resolve().parents[1] / "prompts" / "gm_arbiter.md"
        system_prompt = prompt_path.read_text(encoding="utf-8")
        payload = {
            "trigger_reason": trigger_reason,
            "persona": {
                "display_name": persona.display_name,
                "core_desire": persona.core_desire,
                "sensitive_points": persona.sensitive_points,
                "relationship_patterns": persona.relationship_patterns,
            },
            "killer_proposal": {
                "thought": killer_output.thought,
                "speech": killer_output.speech,
                "dialogue_assessment": killer_output.dialogue_assessment,
                "actions": [a.model_dump(mode="json") for a in killer_output.actions],
                "world_proposals": [w.model_dump(mode="json") for w in killer_output.world_proposals],
            },
            "state": {
                "day": state.day,
                "slot": state.slot.value,
                "same_room": state.killer_room == state.player_room,
                "affection": state.affection,
                "trust": state.trust,
                "respect": state.respect,
                "fear": state.fear,
                "vigilance": state.vigilance,
                "suspicion": state.suspicion,
                "cognition_stage": state.cognition_stage.value,
                "story_pressure": calculate_story_pressure(state),
                "conflict_warning_count": state.conflict_warning_count,
            },
            "structured_memories": [
                m.model_dump(mode="json")
                for m in sorted(state.structured_memories, key=lambda x: (x.weight, x.day), reverse=True)[:5]
            ],
            "recent_conversation": state.conversation_history[-6:],
            "player_input": (player_action.speech or player_action.text) if player_action else None,
        }
        user_prompt = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        return self.gateway.generate_json(
            ArbiterDecision,
            system_prompt,
            user_prompt,
            lambda: self._fallback(state, persona, killer_output, trigger_reason),
            game_id=state.game_id,
            call_type="gm_arbiter",
        )

    @staticmethod
    def _fallback(
        state: GameState,
        persona: Persona,
        killer_output: KillerOutput,
        trigger_reason: ArbiterTrigger,
    ) -> ArbiterDecision:
        if trigger_reason == "review_exit_offer":
            if state.cognition_stage == CognitionStage.EXPOSED or state.suspicion >= 60:
                return ArbiterDecision(
                    approved=False,
                    override_action="deny_exit",
                    reason="身份已暴露或懷疑過高，直接放行不合人設邏輯。",
                )
            return ArbiterDecision(approved=True, override_action="none", reason="當前局勢下放行提議合理。")

        if trigger_reason == "review_kill_attempt":
            if state.cognition_stage == CognitionStage.EXPOSED and kill_gate_open(state, persona):
                return ArbiterDecision(approved=True, override_action="none", reason="已達直接衝突門檻，裁決允許。")
            return ArbiterDecision(
                approved=False,
                override_action="warn_conflict",
                reason="尚未達到直接衝突條件，降級為嚴厲警告。",
            )

        # evaluate_high_tension
        hostile = killer_output.dialogue_assessment in {"threatening", "accusatory"} or state.suspicion >= 90
        if not hostile:
            return ArbiterDecision(approved=True, override_action="none", reason="尚未進一步激化，繼續周旋。")
        if state.conflict_warning_count == 0:
            return ArbiterDecision(approved=True, override_action="warn_conflict", reason="高壓臨界，先發出明確衝突警告。")
        return ArbiterDecision(approved=True, override_action="attempt_kill", reason="警告後仍持續逼迫，裁決爆發直接衝突。")
