from __future__ import annotations

from typing import Any

from .schema import CaseData, GameState
from .rules import calculate_story_pressure


def killer_view(state: GameState, case: CaseData, persona: dict[str, Any], trigger: str) -> dict[str, Any]:
    """Build the killer's partial observation. Never pass the immutable truth table."""
    visible_events = [
        {
            "day": event.day,
            "slot": event.slot.value,
            "actor": event.actor,
            "event_type": event.event_type,
            "message": event.message,
        }
        for event in state.events if event.visible_to_killer
    ][-12:]

    same_room = state.killer_room == state.player_room
    visible_inventory = []
    if same_room:
        for item_id in state.inventory:
            item = next((x for x in case.items if x.id == item_id), None)
            if item and item.item_type == "police":
                visible_inventory.append({"id": item.id, "name": item.name})

    current_plan = [p.model_dump(mode="json") for p in state.daily_plan if p.slot.value == state.slot.value]
    max_days = max(1, state.time_limit_minutes // (24 * 60))
    story_pressure = calculate_story_pressure(state)
    conversation = state.conversation_history[-10:] if same_room else [
        turn for turn in state.conversation_history[-10:]
        if turn.get("room") == state.killer_room
    ]
    return {
        "trigger": trigger,
        "day": state.day,
        "slot": state.slot.value,
        "elapsed_minutes": state.elapsed_minutes,
        "time_remaining_minutes": max(0, state.time_limit_minutes - state.elapsed_minutes),
        "story_pressure": story_pressure,
        "days_remaining": max(0, max_days - state.day),
        "killer_room": state.killer_room,
        "player_room": state.player_room if same_room else "not_currently_visible",
        "player_in_same_room": same_room,
        "adjacent_rooms": case.map.rooms.get(state.killer_room, []),
        "visible_player_items": visible_inventory,
        "relationship_perception": {
            "affection": state.affection,
            "trust": state.trust,
            "respect": state.respect,
            "fear": state.fear,
            "vigilance": state.vigilance,
            "suspicion": state.suspicion,
            "cognition_stage": state.cognition_stage.value,
        },
        "relationship_history": state.relationship_history[-10:],
        "own_world_commitments": {
            key: value for key, value in state.world_flags.items()
            if key in {"killer_offered_exit", "killer_shared_secret", "killer_made_promise"}
        },
        "current_plan": current_plan,
        "memory_summaries": state.memory_summaries[-3:],
        "known_facts": state.known_facts[-10:],
        "recent_conversation": conversation,
        "visible_events": visible_events,
        "persona": {
            "display_name": persona.get("display_name", "對方"),
            "core_desire": persona.get("core_desire", "維持控制並避免暴露"),
            "sensitive_points": persona.get("sensitive_points", []),
            "preferred_behaviors": persona.get("preferred_behaviors", []),
            "lie_style": persona.get("lie_style", "以部分真實信息誤導"),
            "social_boundaries": persona.get("social_boundaries", []),
            "attachment_style": persona.get("attachment_style", "克制"),
            "dialogue_style": persona.get("dialogue_style", "語氣克制"),
            "private_motives": persona.get("private_motives", []),
            "relationship_patterns": persona.get("relationship_patterns", []),
        },
        # Deliberately absent: case.truth, unrevealed clues, hidden items,
        # player menu intent, evaluator state and player-only private notes.
    }


def narrator_view(state: GameState, case: CaseData, action_result: dict[str, Any]) -> dict[str, Any]:
    revealed = []
    for clue in case.clues:
        if clue.id in state.discovered_clues and state.clue_status.get(clue.id, "hidden") != "destroyed":
            revealed.append({"id": clue.id, "description": clue.description})
    public_events = [
        {"actor": e.actor, "event_type": e.event_type, "message": e.message}
        for e in state.events if e.visible_to_player
    ][-10:]
    public_flags = {
        key: value for key, value in state.world_flags.items()
        if key in {"study_window_escape", "cell_window_escape", "kitchen_backdoor_escape", "service_hatch_escape", "front_door_unlocked", "outside_contact", "rescue_arrived", "killer_offered_exit"}
    }
    return {
        "day": state.day,
        "slot": state.slot.value,
        "elapsed_minutes": state.elapsed_minutes,
        "player_room": state.player_room,
        "scene_description": case.scene_descriptions.get(state.player_room, ""),
        "public_brief": case.public_brief,
        "public_events": public_events,
        "revealed_clues": revealed,
        "visible_inventory": state.inventory,
        "improvised_resources": state.improvised_resources,
        "public_world_flags": public_flags,
        "action_result": action_result,
        "fake_identity": case.fake_identity,
        # Deliberately absent: case.truth, killer thought, hidden clues, unrevealed items.
    }


def evaluator_view(state: GameState, case: CaseData) -> dict[str, Any]:
    """Full-information view reserved for offline evaluation and replay analysis."""
    return {
        "state": state.model_dump(mode="json"),
        "truth": case.truth.model_dump(mode="json"),
        "all_clues": [c.model_dump(mode="json") for c in case.clues],
        "all_items": [i.model_dump(mode="json") for i in case.items],
    }
