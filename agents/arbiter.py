from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from .llm import LLMGateway
from core.rules import SOCIAL_RELEASE_FALLBACK_SCORE, calculate_story_pressure, kill_gate_open, relationship_quadrant, social_release_score
from core.visibility import select_memories_for_view
from core.schema import (
    ArbiterDecision,
    CaseData,
    CognitionStage,
    GameState,
    KillerOutput,
    Persona,
    PlayerAction,
)

ArbiterTrigger = Literal[
    "review_exit_offer",
    "evaluate_release_opportunity",
    "review_kill_attempt",
    "evaluate_high_tension",
    "review_evidence_destruction",
    "evaluate_creative_gambit",
]


class ArbiterAgent:
    """Event-driven GM Rule Arbiter for high-stakes NPC decisions.

    Invoked only at pivotal moments (exit offers, release opportunities, kill
    attempts, high-tension standoffs, or evidence destruction), never on routine
    turns. Evaluates whether the killer's internal thought, stats, and memories
    coherently justify the decision.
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
        all_triggers: list[ArbiterTrigger] | None = None,
    ) -> ArbiterDecision:
        prompt_path = Path(__file__).resolve().parents[1] / "prompts" / "gm_arbiter.md"
        system_prompt = prompt_path.read_text(encoding="utf-8")
        triggers = list(all_triggers or [trigger_reason])
        co_triggers = [t for t in triggers if t != trigger_reason]
        unlockable_doors = [
            door for door, locked in state.door_locked.items()
            if locked and any(
                item.id in persona.killer_keys and door in item.opens
                for item in case.items
            )
        ]
        tradable_items = [
            item.id for item in case.items
            if item.id != "K_EXIT"
            and (item.id in state.npc_inventory or item.id in persona.killer_keys)
            and item.id not in state.inventory
            and item.portable
        ]
        payload = {
            "trigger_reason": trigger_reason,
            "primary_trigger": trigger_reason,
            "co_triggers": co_triggers,
            "all_triggers": triggers,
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
                "stat_proposals": [p.model_dump(mode="json") for p in killer_output.stat_proposals],
            },
            "state": {
                "day": state.day,
                "slot": state.slot.value,
                "difficulty": state.difficulty,
                "same_room": state.killer_room == state.player_room,
                "affection": state.affection,
                "trust": state.trust,
                "respect": state.respect,
                "fear": state.fear,
                "vigilance": state.vigilance,
                "suspicion": state.suspicion,
                "relationship_quadrant": relationship_quadrant(state),
                "social_release_score": round(social_release_score(state), 1),
                "cognition_stage": state.cognition_stage.value,
                "story_pressure": calculate_story_pressure(state),
                "conflict_warning_count": state.conflict_warning_count,
                "killer_unlockable_doors": unlockable_doors,
                "killer_tradable_items": tradable_items,
                "has_broken_promise": any(
                    m.kind == "promise" and m.actor == "player" and m.status == "broken"
                    for m in state.structured_memories
                ),
                "exposed_lies_count": sum(1 for m in state.structured_memories if m.status == "exposed"),
            },
            "structured_memories": select_memories_for_view(state.structured_memories),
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
        has_broken_promise = any(
            m.kind == "promise" and m.actor == "player" and m.status == "broken"
            for m in state.structured_memories
        )

        if trigger_reason == "review_exit_offer":
            if state.cognition_stage == CognitionStage.EXPOSED or state.suspicion >= 60:
                return ArbiterDecision(
                    approved=False,
                    override_action="deny_exit",
                    override_narration=f"{persona.display_name}話到嘴邊忽然停住，眼神沉了下來，終究沒有把門打開。",
                    consistency_check="contradictory",
                    confidence="high",
                    reason="身份已暴露或懷疑過高，直接放行不合人設邏輯。",
                )
            if has_broken_promise and state.trust < 35:
                return ArbiterDecision(
                    approved=False,
                    override_action="deny_exit",
                    override_narration=f"{persona.display_name}想起你先前的失信，收回了伸向門鎖的手。",
                    consistency_check="contradictory",
                    confidence="medium",
                    reason="玩家此前已違約且信任未修復，不宜直接放行。",
                )
            return ArbiterDecision(approved=True, override_action="none", consistency_check="coherent", confidence="high", reason="當前局勢下放行提議合理。")

        if trigger_reason == "evaluate_release_opportunity":
            if (
                not has_broken_promise
                and state.cognition_stage != CognitionStage.EXPOSED
                and state.suspicion < 40
                and social_release_score(state) >= SOCIAL_RELEASE_FALLBACK_SCORE
            ):
                return ArbiterDecision(
                    approved=True,
                    override_action="grant_exit",
                    consistency_check="hesitant",
                    confidence="medium",
                    reason="關係與信任已充分建立，暫時放行符合維持掩護的利益。",
                )
            return ArbiterDecision(approved=True, override_action="none", consistency_check="coherent", confidence="medium", reason="條件尚未完全成熟，繼續周旋。")

        if trigger_reason == "review_kill_attempt":
            if state.cognition_stage == CognitionStage.EXPOSED and kill_gate_open(state, persona):
                return ArbiterDecision(approved=True, override_action="none", consistency_check="coherent", confidence="high", reason="已達直接衝突門檻，裁決允許。")
            return ArbiterDecision(
                approved=False,
                override_action="warn_conflict",
                consistency_check="contradictory",
                confidence="high",
                reason="尚未達到直接衝突條件，降級為嚴厲警告。",
            )

        if trigger_reason == "review_evidence_destruction":
            return ArbiterDecision(approved=True, override_action="none", consistency_check="coherent", confidence="medium", reason="依當日風險與計畫允許處置可銷毀證物。")

        if trigger_reason == "evaluate_creative_gambit":
            return ArbiterDecision(approved=True, override_action="none", consistency_check="coherent", confidence="medium", reason="離線模式保留原有互動結果，不額外介入。")

        # evaluate_high_tension
        hostile = killer_output.dialogue_assessment in {"threatening", "accusatory"} or state.suspicion >= 90
        if not hostile:
            return ArbiterDecision(approved=True, override_action="none", consistency_check="coherent", confidence="medium", reason="尚未進一步激化，繼續周旋。")
        if state.conflict_warning_count == 0:
            return ArbiterDecision(approved=True, override_action="warn_conflict", consistency_check="hesitant", confidence="high", reason="高壓臨界，先發出明確衝突警告。")
        if (state.cognition_stage == CognitionStage.EXPOSED and kill_gate_open(state, persona)) or (state.suspicion >= 65 and state.respect <= 15):
            return ArbiterDecision(approved=True, override_action="attempt_kill", consistency_check="hesitant", confidence="high", reason="警告後仍持續逼迫，裁決爆發直接衝突。")
        return ArbiterDecision(approved=True, override_action="warn_conflict", consistency_check="hesitant", confidence="medium", reason="敵意持續升溫，再次發出最後警告。")
