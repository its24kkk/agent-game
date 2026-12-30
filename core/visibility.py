from __future__ import annotations
from .ordinary_objects import all_items

from typing import Any

from .schema import CaseData, GameState, MemoryEntry
from .rules import SOCIAL_RELEASE_HINT_SCORE, all_clues, calculate_story_pressure, kill_gate_open, relationship_quadrant, social_release_score


def select_memories_for_view(
    memories: list[MemoryEntry],
    *,
    pinned_cap: int = 6,
    dynamic_cap: int = 4,
) -> list[dict[str, Any]]:
    """Pinned + Dynamic memory selection with strict deduplication by ID.

    Pinned: exposed lies first, then active promises (never evicted by small talk).
    Dynamic: highest-weight recent remaining memories (bond events, secrets, etc.).
    """
    exposed_lies = sorted(
        [m for m in memories if m.status == "exposed"],
        key=lambda x: (x.weight, x.day),
        reverse=True,
    )
    active_promises = sorted(
        [m for m in memories if m.kind == "promise" and m.status == "active"],
        key=lambda x: (x.weight, x.day),
        reverse=True,
    )
    pinned: list[MemoryEntry] = []
    pinned_ids: set[str] = set()
    for entry in [*exposed_lies, *active_promises]:
        if entry.id in pinned_ids:
            continue
        pinned.append(entry)
        pinned_ids.add(entry.id)
        if len(pinned) >= pinned_cap:
            break
    dynamic = sorted(
        [m for m in memories if m.id not in pinned_ids],
        key=lambda x: (x.weight, x.day),
        reverse=True,
    )[:dynamic_cap]
    return [m.model_dump(mode="json") for m in (*pinned, *dynamic)]


def killer_view(state: GameState, case: CaseData, persona: dict[str, Any], trigger: str) -> dict[str, Any]:
    """Build the killer's partial observation. Never pass the immutable truth table."""
    visible_events = [
        {
            "day": event.day,
            "slot": event.slot.value,
            "actor": event.actor,
            "event_type": event.event_type,
            "message": "對方拿起一件物品，未必能辨認內容。" if event.event_type=="player_take" and event.details.get("taken") in {c.id for c in case.clues} else event.message,
            "event_id": event.event_id,
        }
        for event in state.events if event.visible_to_killer
    ][-12:]

    same_room = state.killer_room == state.player_room
    visible_inventory = []
    if same_room:
        for item_id in state.inventory:
            item = next((x for x in all_items(state, case) if x.id == item_id), None)
            if item and state.carried_storage.get(item_id) == "hand":
                visible_inventory.append({"id": item.id, "name": item.name})

    current_plan = [p.model_dump(mode="json") for p in state.daily_plan if p.slot.value == state.slot.value and p.status=="pending"]
    max_days = max(1, state.time_limit_minutes // (24 * 60))
    story_pressure = calculate_story_pressure(state)
    conversation = state.conversation_history[-10:] if same_room else [
        turn for turn in state.conversation_history[-10:]
        if turn.get("room") == state.killer_room
    ]
    from .world import local_fixtures
    return {
        "fixtures":local_fixtures(state,case,state.killer_room,"killer"),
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
        "player_proximity":state.social_proximity if same_room else "separate",
        "adjacent_rooms": case.map.rooms.get(state.killer_room, []),
        "local_doors": {r:state.door_locked.get(r,False) for r in case.map.rooms.get(state.killer_room,[])},
        "own_inventory": [{"id":i.id,"name":i.name} for i in all_items(state, case) if i.id in state.npc_inventory],
        "known_local_items": [{"id":i.id,"name":i.name} for i in all_items(state, case) if i.id in state.npc_known_items and state.item_locations.get(i.id)==state.killer_room],
        "local_evidence": [{"id":c.id,"description":c.description} for c in case.clues if c.room==state.killer_room and c.destroyable and state.clue_status[c.id].value!="destroyed"],
        "own_house_knowledge": state.npc_background,
        "visible_player_items": visible_inventory,
        "visible_police_items": [i for i in visible_inventory if any(x.id==i["id"] and x.item_type=="police" for x in all_items(state, case))],
        "relationship_perception": {
            "affection": state.affection,
            "trust": state.trust,
            "respect": state.respect,
            "fear": state.fear,
            "vigilance": state.vigilance,
            "suspicion": state.suspicion,
            "cognition_stage": state.cognition_stage.value,
            "quadrant": relationship_quadrant(state),
        },
        "relationship_history": state.relationship_history[-10:],
        # Context only, not an instruction: the relationship is warm
        # enough that offering an exit is plausible if it fits the
        # character's interests. The decision stays with the model.
        "exit_offer_plausible": social_release_score(state) >= SOCIAL_RELEASE_HINT_SCORE,
        # Context only, not an instruction: when identity is exposed the
        # character may weigh negotiating, fleeing, destroying evidence,
        # or direct conflict (attempt_kill, engine-gated). Choice is theirs.
        "conflict_gate_open": bool(same_room and state.cognition_stage.value == "exposed"
                                   and kill_gate_open(state, type("P", (), {
                                       "kill_suspicion_threshold": persona.get("kill_suspicion_threshold", 90),
                                       "high_affection_kill_threshold": persona.get("high_affection_kill_threshold", 110)})())),
        "own_world_commitments": {
            key: value for key, value in state.world_flags.items()
            if key in {"killer_offered_exit", "killer_shared_secret", "killer_made_promise"}
        },
        "current_plan": current_plan,
        "own_mood": state.npc_mood,
        "displayed_mood":state.npc_displayed_mood,
        "own_attention": state.npc_attention,
        "memory_summaries": state.memory_summaries[-3:],
        "structured_memories": select_memories_for_view(state.structured_memories),
        "known_facts": state.known_facts[-10:],
        "agreements": state.agreements[-6:],
        "commitment_rule":"五日內依自身動機主動推進或拒絕提議，避免反覆拖延。依序處理約定中尚無 at 的步驟，完成後如實告知對方。若已決定未來，清楚表達立場。未完成須使用工具，未完成前不得聲稱已完成。",
        **({"shared_story_context":[t for t in state.story_threads[-4:] if set(t["sources"]) <= {x.sequence for x in state.events if x.visible_to_killer}]} if state.story_threads else {}),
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
    for clue in all_clues(state, case):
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
    # Current action only; previously known material belongs to information panels.
    if action_result.get("action") in {"talk","social"}:
        return {"day":state.day,"slot":state.slot.value,"player_room":state.player_room,"action_result":action_result}
    return {
        "day": state.day,
        "slot": state.slot.value,
        "elapsed_minutes": state.elapsed_minutes,
        "player_room": state.player_room,
        "player_profile": {"name": state.player_profile.name, "height_range_cm": [state.player_profile.height_min, state.player_profile.height_max]} if state.player_profile else None,
        "scene_description": case.scene_descriptions.get(state.player_room, "") if action_result.get("action")=="move" else "",
        "public_events": [],
        "revealed_clues": [c for c in revealed if c["id"] in action_result.get("revealed_clues",[])],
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
        "all_clues": [c.model_dump(mode="json") for c in all_clues(state, case)],
        "all_items": [i.model_dump(mode="json") for i in all_items(state, case)],
    }
