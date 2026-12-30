from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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
    SPECIAL = "special"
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
    direct_reach_min_cm: int | None = Field(default=None, ge=140, le=209)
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
    direct_reach_min_cm: int | None = Field(default=None, ge=140, le=209)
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
    direct_reach_min_cm: int | None = Field(default=None, ge=140, le=209)


class EscapeRoute(ImmutableModel):
    """Illustrative route idea only. The engine does not require players to follow it."""
    id: str
    route_type: str
    description: str
    max_actions: int = Field(default=45, ge=1, le=100)
    requirements: dict[str, Any] = Field(default_factory=dict)


class RoomObservation(ImmutableModel):
    detail: str
    lead: str = ""
    unsuccessful_detail: str
    visible_clue_ids: list[str] = Field(default_factory=list)


class InvestigationTarget(ImmutableModel):
    id: str
    room: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    public_description: str
    detail: str
    lead: str = ""
    unsuccessful_detail: str
    clue_ids: list[str] = Field(default_factory=list)
    item_ids: list[str] = Field(default_factory=list)
    visible_clue_ids: list[str] = Field(default_factory=list)
    visible_item_ids: list[str] = Field(default_factory=list)
    difficulty: int = Field(default=10, ge=1, le=30)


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
    suspects: list[str] = Field(default_factory=list)  # optional case-authored public candidate names
    escape_routes: list[EscapeRoute] = Field(default_factory=list)
    interactables: list[Interactable] = Field(default_factory=list)
    # Scene affordances are available materials/features, not pre-scripted escape routes.
    environmental_features: dict[str, list[str]] = Field(default_factory=dict)
    scene_descriptions: dict[str, str] = Field(default_factory=dict)
    room_observations: dict[str, RoomObservation] = Field(default_factory=dict)
    investigation_targets: list[InvestigationTarget] = Field(default_factory=list)
    fixture_groups: list[list[str]] = Field(default_factory=list)
    public_brief: list[str] = Field(default_factory=list)
    day_transition_texts: dict[str, str] = Field(default_factory=dict)
    npc_background: dict[str, Any] = Field(default_factory=dict)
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
    planned_target: str = ""
    status: Literal["pending","completed","deferred"] = "pending"


class KillerToolCall(StrictModel):
    tool: Literal[
        "speak",
        "move",
        "lock",
        "unlock",
        "inspect",
        "interact",
        "take_item",
        "drop_item",
        "give_item",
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


class ArbiterDecision(StrictModel):
    approved: bool = True
    override_action: Literal[
        "none",
        "warn_conflict",
        "attempt_kill",
        "grant_exit",
        "deny_exit",
        "deny_destroy",
        "unlock_door",
        "grant_item",
    ] = "none"
    target_id: str = Field(default="", max_length=100)
    override_narration: str = Field(default="", max_length=300)
    consistency_check: Literal["coherent", "hesitant", "contradictory"] = "coherent"
    confidence: Literal["low", "medium", "high"] = "medium"
    suggested_stat_adjustments: list[StatProposal] = Field(default_factory=list)
    reason: str = Field(default="", max_length=300)


class KillerOutput(StrictModel):
    thought: str = ""
    speech: str | None = None
    speech_volume: Literal["whisper","normal","loud"] = "normal"
    visible_behavior: str = ""
    mood: Literal["calm","tense","irritated","pleased","tired","uncertain"] | None = None
    displayed_mood: Literal["calm","tense","irritated","pleased","tired","uncertain"] | None = None
    intervention: Literal["allow","ask","block"] = "allow"
    contact_response: Literal["accept","avoid","refuse","neutral"] = "neutral"
    attention: Literal["player","surroundings","task","elsewhere"] | None = None
    dialogue_assessment: Literal["cooperative","neutral","evasive","accusatory","threatening"] | None = None
    actions: list[KillerToolCall] = Field(default_factory=list)
    stat_proposals: list[StatProposal] = Field(default_factory=list)
    world_proposals: list[WorldProposal] = Field(default_factory=list)
    plan_update: list[PlanItem] | None = None
    claim_tags: list[str] = Field(default_factory=list)


class DailyPlan(StrictModel):
    initial_room: str | None = None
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


class MemoryEntry(StrictModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    kind: Literal["promise", "lie", "secret", "confrontation", "bond_event"]
    actor: Literal["player", "killer"]
    topic: str
    summary: str
    day: int
    slot: Slot
    status: Literal["active", "fulfilled", "broken", "exposed"] = "active"
    evidence_refs: list[str] = Field(default_factory=list)
    weight: int = Field(default=2, ge=1, le=5)


class GameEvent(StrictModel):
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    sequence: int = 0
    game_minute: int = 0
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
        "social",
        "confront",
        "escape",
        "wait",
        "accuse",
        "freeform",
        "interact",
        "observe",
        "use_item",
        "explore",
        "analyze",
        "map",
        "express",
        "presence",
        "hangup",
        "counter",
    ]
    target: str | None = Field(default=None, max_length=200)
    text: str | None = Field(default=None, max_length=1000)
    speech: str | None = Field(default=None, max_length=1000)  # spoken words in a combined social action
    approach: str = "auto"
    volume: Literal["whisper","normal","loud"] = "normal"
    placement: str = ""


BASE_SKILLS = {"observation": 3, "reasoning": 3, "persuasion": 1, "deception": 2, "stealth": 1, "dexterity": 1, "composure": 2}
SKILL_LABELS = {"observation": "觀察力", "reasoning": "邏輯", "persuasion": "說服", "deception": "欺瞞", "stealth": "潛行", "dexterity": "敏捷", "composure": "鎮定"}
HEIGHT_BANDS = [(h, h+9) for h in range(140, 210, 10)]

class PlayerProfile(StrictModel):
    name: str = Field(min_length=1, max_length=30)
    height_min: int
    height_max: int
    allocation: dict[str, int]
    @model_validator(mode="after")
    def validate_creation(self):
        if not self.name.strip() or any(ord(c)<32 for c in self.name):
            raise ValueError("請填寫有效姓名")
        if (self.height_min, self.height_max) not in HEIGHT_BANDS:
            raise ValueError("請選擇有效身高區間")
        if set(self.allocation) != set(BASE_SKILLS) or sum(self.allocation.values()) != 9:
            raise ValueError("必須分配全部 9 點")
        if any(v < 0 or v + BASE_SKILLS[k] > 7 for k,v in self.allocation.items()):
            raise ValueError("額外點數不能為負，單項最終加值最多 +7")
        return self

class ReconstructionReview(StrictModel):
    supported: bool = False
    evidence_ids: list[str] = Field(default_factory=list)
    feedback: str = ""


class OutsideResponse(StrictModel):
    reply: str = ""
    arrival_minutes: int = Field(default=90, ge=45, le=180)


class PhoneReply(StrictModel):
    speech: str = Field(min_length=1, max_length=1000)
    end_call: bool = False
    accepts_help: bool = False


class PhoneConversation(StrictModel):
    contact_id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    room: str
    dialed: str
    history: list[dict[str, str]] = Field(default_factory=list)
    started_minute: int = 0
    ended_minute: int | None = None


class FixtureState(StrictModel):
    condition: Literal["original","disturbed","open","closed","marked"] = "original"
    integrity: Literal["intact","damaged","destroyed"] = "intact"
    powered: bool = False
    enabled: bool = True
    trace: int = Field(default=0, ge=0, le=3)
    version: int = Field(default=0, ge=0)
    changed_by: str = ""
    last_change: int = 0


class GMDecision(StrictModel):
    status: Literal["ready","clarify","rejected"] = "clarify"
    target: str = ""
    operation: Literal["restore","rearrange","clean","mark","open","close","inspect","handle","destroy","damage","repair","activate","deactivate","use"] = "handle"
    skill: Literal["observation","reasoning","dexterity","stealth","composure"] = "dexterity"
    difficulty: int = Field(default=10, ge=5, le=22)
    requires_check: bool = False
    time_minutes: int = Field(default=3, ge=1, le=30)
    reason: str = ""


class OrdinaryObjectProposal(StrictModel):
    plausible: bool = False
    kind: Literal["portable","fixture","device"] = "portable"
    concealed: bool = False
    description: str = Field(default="", max_length=200)
    reason: str = Field(default="", max_length=200)


class WorldFixture(StrictModel):
    id: str
    name: str
    room: str
    kind: Literal["fixture","device"] = "fixture"
    description: str = ""


class GameState(StrictModel):
    story_threads: list[dict[str, Any]] = Field(default_factory=list)
    story_reviews: list[dict[str, Any]] = Field(default_factory=list)
    agreements: list[dict[str, Any]] = Field(default_factory=list)
    story_offer: dict[str, Any] | None = None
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
    fixtures: dict[str, FixtureState] = Field(default_factory=dict)
    item_placements: dict[str, str] = Field(default_factory=dict)
    npc_inventory: list[str] = Field(default_factory=list)
    npc_known_items: list[str] = Field(default_factory=list)
    npc_background: dict[str, Any] = Field(default_factory=dict)
    fixture_observations: dict[str, dict[str, str]] = Field(default_factory=dict)
    npc_fixture_knowledge: dict[str, int] = Field(default_factory=dict)
    npc_next_action_minute: int = 60
    npc_next_day_focus: str = ""
    inventory: list[str] = Field(default_factory=list)
    carried_storage: dict[str, str] = Field(default_factory=dict)
    dropped_clue_locations: dict[str, str] = Field(default_factory=dict)
    dynamic_items: dict[str, Item] = Field(default_factory=dict)
    dynamic_fixtures: dict[str, WorldFixture] = Field(default_factory=dict)
    item_locations: dict[str, str] = Field(default_factory=dict)
    discovered_items: list[str] = Field(default_factory=list)
    hidden_items: dict[str, list[str]] = Field(default_factory=dict)
    clue_status: dict[str, ClueStatus] = Field(default_factory=dict)
    discovered_clues: list[str] = Field(default_factory=list)
    reconstructed_case: bool = False
    reconstructed_suspect: str = ""
    affection: int = 30
    trust: int = 20
    respect: int = 20
    fear: int = 0
    vigilance: int = 50
    suspicion: int = 0
    cognition_stage: CognitionStage = CognitionStage.UNAWARE
    relationship_history: list[dict[str, Any]] = Field(default_factory=list)
    conversation_history: list[dict[str, Any]] = Field(default_factory=list)
    phone_session: PhoneConversation | None = None
    phone_history: list[PhoneConversation] = Field(default_factory=list)
    conversation_session_target: str = "killer"
    conversation_session_active: bool = False
    conversation_session_room: str | None = None
    conversation_session_day: int | None = None
    conversation_session_slot: Slot | None = None
    conversation_turns_in_session: int = 0
    player_profile: PlayerProfile | None = None
    player_skills: dict[str, int] = Field(default_factory=lambda: dict(BASE_SKILLS))
    perception_cache: dict[str, dict[str, Any]] = Field(default_factory=dict)
    deferred_actions: list[dict[str, Any]] = Field(default_factory=list)
    observed_actor: dict[str, str] = Field(default_factory=dict)
    npc_mood: str = "calm"
    npc_displayed_mood: str = "calm"
    npc_behavior_revision: int = 0
    social_proximity: Literal["separate","near","contact"] = "separate"
    night_pending: bool = False
    night_action_used: bool = False
    nightly_reviews: dict[str, dict[str, Any]] = Field(default_factory=dict)
    npc_attention: str = "task"
    skill_checks: list[dict[str, Any]] = Field(default_factory=list)
    world_flags: dict[str, bool] = Field(default_factory=dict)
    world_values: dict[str, Any] = Field(default_factory=dict)
    narrative_edge: int = 0
    improvised_resources: list[str] = Field(default_factory=list)
    open_threads: list[str] = Field(default_factory=list)
    clue_search_attempts: dict[str, int] = Field(default_factory=dict)
    last_player_intent: str | None = None
    plan_history: dict[str, list[PlanItem]] = Field(default_factory=dict)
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
    observed_rooms: list[str] = Field(default_factory=list)
    visited_rooms: list[str] = Field(default_factory=lambda: ["cell"])
    status: GameStatus = GameStatus.ONGOING
    ending_reason: str | None = None
    accused_name: str | None = None
    escape_pending: bool = False
    escape_route: str | None = None
    escape_chance: bool = False
    conflict_warning_count: int = 0
    difficulty: Literal["story", "normal", "hardcore"] = "normal"
    structured_memories: list[MemoryEntry] = Field(default_factory=list)
    exposed_clues_to_killer: list[str] = Field(default_factory=list)
    killer_authorized_doors: dict[str, int] = Field(default_factory=dict)
    dynamic_clues: dict[str, Clue] = Field(default_factory=dict)
    paused_reason: str | None = None


class TurnResult(StrictModel):
    state: GameState
    outcome: Literal["executed", "rejected", "clarify", "paused"] = "executed"
    player_message: str
    narration: str = ""
    encountered: bool = False
    movement_incomplete: bool = False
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
