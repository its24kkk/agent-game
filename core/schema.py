from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImmutableModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Slot(str, Enum):
    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"


class GameStatus(str, Enum):
    ONGOING = "ongoing"
    ESCAPED = "escaped"
    DEAD = "dead"
    TIMEOUT = "timeout"
    PAUSED = "paused"


class CognitionStage(str, Enum):
    UNAWARE = "unaware"
    SUSPICIOUS = "suspicious"
    EXPOSED = "exposed"


class ClueType(str, Enum):
    PHYSICAL = "physical"
    INDIRECT = "indirect"
    TESTIMONY = "testimony"


class ClueStatus(str, Enum):
    HIDDEN = "hidden"
    REVEALED = "revealed"
    CARRIED = "carried"
    DESTROYED = "destroyed"


class TruthStatus(str, Enum):
    TRUE = "true"
    FALSE = "false"
    UNVERIFIED = "unverified"


class CaseTruth(ImmutableModel):
    killer_name: str
    killer_persona: str
    past_cases: list[dict[str, Any]] = Field(default_factory=list)
    claim_truth: dict[str, bool] = Field(default_factory=dict)


class MapData(ImmutableModel):
    rooms: dict[str, list[str]]
    locked_doors: list[str] = Field(default_factory=list)


class Clue(ImmutableModel):
    id: str
    room: str
    proves: str
    type: ClueType
    score: int = Field(ge=1, le=5)
    portable: bool = True
    destroyable: bool = False
    description: str
    aliases: list[str] = Field(default_factory=list)
    condition: str = "room_searched"
    discovery_dc: int = Field(default=10, ge=1, le=30)


class Item(ImmutableModel):
    id: str
    name: str
    room: str
    item_type: Literal["key", "defense", "police", "ordinary"] = "ordinary"
    opens: list[str] = Field(default_factory=list)
    description: str = ""
    portable: bool = True
    discovery_dc: int = Field(default=10, ge=1, le=30)


class Interactable(ImmutableModel):
    id: str
    room: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    description: str = ""
    skill: str = "observation"
    difficulty: int = Field(default=12, ge=1, le=30)
    success_flag: str
    success_message: str
    failure_message: str
    time_cost_minutes: int = Field(default=15, ge=1, le=240)
    unlocks_door: str | None = None
    requires_flags: list[str] = Field(default_factory=list)
    repeatable: bool = False
    noisy: bool = False


class EscapeRoute(ImmutableModel):
    """Illustrative route idea only. The engine does not require players to follow it."""
    id: str
    route_type: str
    description: str
    max_actions: int = Field(default=45, ge=1, le=100)
    requirements: dict[str, Any] = Field(default_factory=dict)


class CaseData(ImmutableModel):
    case_id: str
    title: str
    opening: str
    truth: CaseTruth
    map: MapData
    clues: list[Clue]
    items: list[Item]
    conviction_points: dict[str, int]
    fake_identity: dict[str, Any]
    escape_routes: list[EscapeRoute] = Field(default_factory=list)
    interactables: list[Interactable] = Field(default_factory=list)
    # Scene affordances are available materials/features, not pre-scripted escape routes.
    environmental_features: dict[str, list[str]] = Field(default_factory=dict)
    scene_descriptions: dict[str, str] = Field(default_factory=dict)
    public_brief: list[str] = Field(default_factory=list)
    day_transition_texts: dict[str, str] = Field(default_factory=dict)
    max_days: int = 5
    slots: list[Slot] = Field(default_factory=lambda: [Slot.MORNING, Slot.AFTERNOON, Slot.EVENING])


class Persona(ImmutableModel):
    persona_id: str
    display_name: str
    core_desire: str
    sensitive_points: list[str]
    preferred_behaviors: list[str]
    lie_style: str
    initial_stats: dict[str, int]
    stat_multipliers: dict[str, float] = Field(default_factory=dict)
    kill_suspicion_threshold: int = 90
    high_affection_kill_threshold: int = 100
    killer_keys: list[str] = Field(default_factory=list)
    social_boundaries: list[str] = Field(default_factory=list)
    attachment_style: str = "克制，不輕易建立依賴"
    dialogue_style: str = "語氣克制，偏好反問與部分真話，不主動解釋過多"
    private_motives: list[str] = Field(default_factory=list)
    relationship_patterns: list[str] = Field(default_factory=list)


class PlanItem(StrictModel):
    slot: Slot
    objective: str
    intended_action: str = "observe"
    rationale: str = ""


class KillerToolCall(StrictModel):
    tool: Literal[
        "speak",
        "move",
        "lock",
        "unlock",
        "inspect",
        "destroy_evidence",
        "update_plan",
        "attempt_kill",
    ]
    args: dict[str, Any] = Field(default_factory=dict)


class StatProposal(StrictModel):
    stat: Literal["affection", "trust", "respect", "fear", "vigilance", "suspicion"]
    delta: int
    reason: str = ""


class WorldProposal(StrictModel):
    flag: str
    value: bool = True
    reason: str = ""


class KillerOutput(StrictModel):
    thought: str = ""
    speech: str | None = None
    actions: list[KillerToolCall] = Field(default_factory=list)
    stat_proposals: list[StatProposal] = Field(default_factory=list)
    world_proposals: list[WorldProposal] = Field(default_factory=list)
    plan_update: list[PlanItem] | None = None
    claim_tags: list[str] = Field(default_factory=list)


class DailyPlan(StrictModel):
    items: list[PlanItem] = Field(min_length=3, max_length=5)


class ReflectionOutput(StrictModel):
    summary: str = Field(max_length=600)
    known_facts: list[str] = Field(default_factory=list)
    next_day_focus: str = ""

    @field_validator("summary")
    @classmethod
    def keep_summary_compact(cls, value: str) -> str:
        words = value.split()
        if len(words) > 150:
            return " ".join(words[:150])
        return value


class NarratorOutput(StrictModel):
    text: str
    clue_ids: list[str] = Field(default_factory=list)


class ClaimRecord(StrictModel):
    claim_id: str = Field(default_factory=lambda: str(uuid4()))
    day: int
    slot: Slot
    text: str
    tags: list[str] = Field(default_factory=list)
    truth_status: TruthStatus = TruthStatus.UNVERIFIED
    truth_refs: list[str] = Field(default_factory=list)


class GameEvent(StrictModel):
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    day: int
    slot: Slot
    actor: str
    event_type: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    visible_to_player: bool = True
    visible_to_killer: bool = False


class PlayerAction(StrictModel):
    action: Literal[
        "move",
        "search",
        "take",
        "unlock",
        "hide",
        "talk",
        "escape",
        "wait",
        "accuse",
        "freeform",
        "interact",
        "observe",
        "use_item",
    ]
    target: str | None = None
    text: str | None = None
    approach: str = "auto"


class GameState(StrictModel):
    game_id: str = Field(default_factory=lambda: str(uuid4()))
    seed: int = 0
    experiment_group: str = "full"
    memory_enabled: bool = True
    planning_enabled: bool = True
    day: int = 1
    slot: Slot = Slot.MORNING
    elapsed_minutes: int = 0
    time_limit_minutes: int = 7200
    last_action_cost_minutes: int = 0
    actions_in_slot: int = 0  # Counts the three major actions available in the current slot.
    total_actions: int = 0
    player_room: str = "cell"
    killer_room: str = "hall"
    door_locked: dict[str, bool] = Field(default_factory=dict)
    inventory: list[str] = Field(default_factory=list)
    item_locations: dict[str, str] = Field(default_factory=dict)
    discovered_items: list[str] = Field(default_factory=list)
    hidden_items: dict[str, list[str]] = Field(default_factory=dict)
    clue_status: dict[str, ClueStatus] = Field(default_factory=dict)
    discovered_clues: list[str] = Field(default_factory=list)
    affection: int = 30
    trust: int = 20
    respect: int = 20
    fear: int = 0
    vigilance: int = 50
    suspicion: int = 0
    cognition_stage: CognitionStage = CognitionStage.UNAWARE
    relationship_history: list[dict[str, Any]] = Field(default_factory=list)
    conversation_history: list[dict[str, Any]] = Field(default_factory=list)
    conversation_session_active: bool = False
    conversation_session_room: str | None = None
    conversation_session_day: int | None = None
    conversation_session_slot: Slot | None = None
    conversation_turns_in_session: int = 0
    player_skills: dict[str, int] = Field(default_factory=lambda: {
        "observation": 3,
        "reasoning": 3,
        "persuasion": 1,
        "deception": 2,
        "stealth": 1,
        "dexterity": 1,
        "composure": 2,
    })
    skill_checks: list[dict[str, Any]] = Field(default_factory=list)
    world_flags: dict[str, bool] = Field(default_factory=dict)
    world_values: dict[str, Any] = Field(default_factory=dict)
    narrative_edge: int = 0
    improvised_resources: list[str] = Field(default_factory=list)
    open_threads: list[str] = Field(default_factory=list)
    clue_search_attempts: dict[str, int] = Field(default_factory=dict)
    last_player_intent: str | None = None
    daily_plan: list[PlanItem] = Field(default_factory=list)
    memory_summaries: list[str] = Field(default_factory=list)
    known_facts: list[str] = Field(default_factory=list)
    recent_events: list[str] = Field(default_factory=list)
    claims: list[ClaimRecord] = Field(default_factory=list)
    events: list[GameEvent] = Field(default_factory=list)
    rejected_proposals: list[dict[str, Any]] = Field(default_factory=list)
    killer_action_log: list[dict[str, Any]] = Field(default_factory=list)
    destroy_count_by_day: dict[str, int] = Field(default_factory=dict)
    plan_updates_by_slot: dict[str, int] = Field(default_factory=dict)
    searched_rooms: list[str] = Field(default_factory=list)
    status: GameStatus = GameStatus.ONGOING
    ending_reason: str | None = None
    escape_pending: bool = False
    escape_route: str | None = None
    escape_chance: bool = False
    paused_reason: str | None = None


class TurnResult(StrictModel):
    state: GameState
    player_message: str
    narration: str = ""
    killer_speech: str | None = None
    notices: list[str] = Field(default_factory=list)
    rejected: list[dict[str, Any]] = Field(default_factory=list)
    resolution_details: list[dict[str, Any]] = Field(default_factory=list)


def load_case(path: str) -> CaseData:
    import json
    with open(path, "r", encoding="utf-8") as f:
        return CaseData.model_validate(json.load(f))


def load_persona(path: str) -> Persona:
    import json
    with open(path, "r", encoding="utf-8") as f:
        return Persona.model_validate(json.load(f))
