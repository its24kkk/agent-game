from __future__ import annotations
from .ordinary_objects import all_items, ordinary_candidate

import random
import re
from typing import Any

from .exploration import lookup_target, known_map, route_to, accessible_item
from .acoustics import hearing
from .world import fixture_for, disturb, observe_fixture, current, execute_fixture, fallback_decision, registry
from .schema import (
    ArbiterDecision,
    CaseData,
    ClaimRecord,
    Clue,
    ClueStatus,
    ClueType,
    CognitionStage,
    GameEvent,
    GameState,
    GameStatus,
    KillerOutput,
    KillerToolCall,
    MemoryEntry,
    Persona,
    PlayerAction,
    Slot,
    StatProposal,
    TruthStatus,
)

RELATIONSHIP_LIMITS = {
    "affection": 5,
    "trust": 5,
    "respect": 5,
    "fear": 5,
    "vigilance": 10,
    "suspicion": 15,
}
STAT_RANGES = {name: (0, 100) for name in RELATIONSHIP_LIMITS}


def relationship_quadrant(state: GameState) -> str:
    """2x2 otome-thriller quadrant aligned with arbiter high-suspicion wake-up (55)
    and initial affection (30): high_affection requires >=50 so casual politeness
    or provoke runs never accidentally enter obsessive_tension."""
    high_suspicion = state.suspicion >= 55
    high_affection = state.affection >= 50
    if high_affection and high_suspicion:
        return "obsessive_tension"
    if high_affection:
        return "warming_trust"
    if high_suspicion:
        return "hostile_threat"
    return "cold_control"


def all_clues(state: GameState, case: CaseData) -> list[Clue]:
    return [*case.clues, *state.dynamic_clues.values()]


def spawn_forensic_trace(state: GameState, case: CaseData, destroyed_clue: Clue) -> Clue | None:
    """Destroying evidence leaves a non-destroyable secondary forensic trace to prevent soft-locks."""
    trace_id = f"T_{destroyed_clue.id}"
    if trace_id in state.dynamic_clues:
        return state.dynamic_clues[trace_id]
    room_label = ROOM_DISPLAY_NAMES.get(destroyed_clue.room, destroyed_clue.room)
    trace = Clue(
        id=trace_id,
        room=destroyed_clue.room,
        proves=destroyed_clue.proves,
        type=ClueType.INDIRECT,
        score=2,
        portable=False,
        destroyable=False,
        description=f"{room_label}留有倉促銷毀證物的殘留痕跡（焦痕與異常清理氣味），可佐證原線索「{destroyed_clue.description[:20]}…」曾存在於此。",
        aliases=["焦痕", "清理痕跡", "殘留痕跡", "痕跡", "次生痕跡", trace_id],
        condition=f"{destroyed_clue.room}_searched",
        discovery_dc=9,
    )
    state.dynamic_clues[trace_id] = trace
    state.clue_status[trace_id] = ClueStatus.HIDDEN
    return trace


def calculate_story_pressure(state: GameState) -> int:
    """Derive narrative pressure from elapsed campaign progress and observed risk."""
    max_days = max(1, state.time_limit_minutes // (24 * 60))
    slot_index = {Slot.MORNING: 0, Slot.AFTERNOON: 1, Slot.EVENING: 2}.get(state.slot, 0)
    day_pressure = 35 * (state.day - 1) / max(1, max_days - 1)
    slot_pressure = slot_index * 5
    risk_pressure = state.suspicion * 0.35 + state.vigilance * 0.15
    return max(0, min(100, round(day_pressure + slot_pressure + risk_pressure)))
def kill_gate_open(state: GameState, persona) -> bool:
    """Engine gate only; whether to attack stays the character's choice.

    Previously suspicion had to reach the persona threshold (90) or story
    pressure 85, which real-model play never reached, so the death ending
    was unreachable in API games. Once identity is exposed (suspicion>=70)
    and suspicion is still climbing past the difficulty gate (default 75),
    direct conflict is allowed; the model may equally negotiate, flee, or
    destroy evidence instead.
    """
    threshold = persona.high_affection_kill_threshold if state.affection >= 60 else persona.kill_suspicion_threshold
    exposed_gate = {"story": 85, "normal": 75, "hardcore": 65}.get(state.difficulty, 75)
    final_day = max(1, state.time_limit_minutes // (24 * 60))
    return (
        state.suspicion >= threshold
        or (state.cognition_stage == CognitionStage.EXPOSED and state.suspicion >= exposed_gate)
        or calculate_story_pressure(state) >= 85
        or (state.day >= final_day and state.slot == Slot.EVENING)
    )


ACTION_TIME_COSTS = {
    "move": 5,
    "search": 20,
    "take": 3,
    "unlock": 8,
    "hide": 5,
    "talk": 8,
    "escape": 5,
    "wait": 30,
    "interact": 15,
    "observe": 0,
    "use_item": 8,
    "freeform": 10,
    "explore": 0,
    "map": 0,
}

ROOM_DISPLAY_NAMES = {"cell": "護理房", "hall": "走廊", "kitchen": "廚房", "study": "書房", "basement": "地下室", "exit": "出口"}

ROOM_ALIASES = {
    "cell": ["牢房", "囚室", "房间", "cell"],
    "hall": ["走廊", "大厅", "客厅", "门厅", "hall"],
    "kitchen": ["厨房", "kitchen"],
    "study": ["书房", "办公室", "study"],
    "basement": ["地下室", "地窖", "basement"],
    "exit": ["出口", "门外", "前门外", "exit"],
}


# A freeform command is interpreted only when the local rules can identify a
# concrete action. Ambiguous creative actions are preserved as open threads;
# the engine never silently invents a world-changing result.
def initial_state(case: CaseData, persona: Persona, seed: int = 0) -> GameState:
    return GameState(
        seed=seed,
        npc_background=case.npc_background,
        npc_known_items=list(case.npc_background.get("known_item_ids",[])),
        time_limit_minutes=case.max_days * 24 * 60,
        door_locked={door: True for door in case.map.locked_doors},
        item_locations={item.id: item.room for item in case.items},
        item_placements={item_id:obj.id for obj in case.investigation_targets for item_id in obj.item_ids},
        clue_status={clue.id: ClueStatus.HIDDEN for clue in case.clues},
        affection=persona.initial_stats.get("affection", 30),
        trust=persona.initial_stats.get("trust", 20),
        respect=persona.initial_stats.get("respect", 20),
        fear=persona.initial_stats.get("fear", 0),
        vigilance=persona.initial_stats.get("vigilance", 50),
        suspicion=persona.initial_stats.get("suspicion", 0),
    )


def available_actions(state: GameState, case: CaseData) -> list[dict[str, str]]:
    """Return examples, not an exhaustive menu of permitted player behavior."""
    if state.status != GameStatus.ONGOING:
        return []
    if state.escape_pending:
        return [{"action": "accuse", "target": "", "description": "輸入你認為的凶手姓名，作出最後指認；也可以先檢視證據再決定。"}]

    killer_label = str(case.fake_identity.get("name") or "對方")
    actions: list[dict[str, str]] = [
        {"action": "freeform", "target": "", "description": "自由描述任何合理行動；以下只是常見操作，不是封閉選單。"},
        {"action": "search", "target": state.player_room, "description": f"仔細搜索{state.player_room}，可指定搜索位置或物件。"},
        {"action": "observe", "target": state.player_room, "description": f"觀察環境、聲音或{killer_label}的舉動。"},
        {"action": "wait", "target": "", "description": "等待一段時間，觀察局勢變化。"},
    ]
    if state.player_room == state.killer_room:
        actions.append({"action": "talk", "target": killer_label, "description": f"與{killer_label}自由交談、試探、談判或建立關係。"})
    else:
        actions.append({"action": "talk", "target": "", "description": "可大喊或低聲說話；直接交談需先找到對方。"})
    for room in case.map.rooms.get(state.player_room, []):
        if state.door_locked.get(room, False):
            actions.append({"action": "unlock", "target": room, "description": f"使用鑰匙打開通往 {room} 的門；也可嘗試其他方法。"})
        else:
            actions.append({"action": "move", "target": room, "description": f"移動到 {room}"})
    for clue in case.clues:
        if state.dropped_clue_locations.get(clue.id, clue.room) == state.player_room and state.clue_status.get(clue.id) == ClueStatus.REVEALED and clue.portable:
            actions.append({"action": "take", "target": clue.id, "description": f"收取線索 {clue.id}"})
    for item in all_items(state, case):
        if item.id in state.discovered_items and state.item_locations.get(item.id) == state.player_room:
            actions.append({"action": "take", "target": item.id, "description": f"收取物品 {item.name}"})
    for obj in case.interactables:
        if obj.room == state.player_room and (obj.repeatable or not state.world_flags.get(obj.success_flag, False)):
            actions.append({"action": "interact", "target": obj.id, "description": f"嘗試與{obj.name}互動（可自選方法）。"})
    if state.inventory:
        actions.extend({"action": "hide", "target": item_id, "description": f"藏起物品 {item_id}"} for item_id in state.inventory)
    can_escape = (
        ("K_EXIT" in state.inventory and state.player_room in {"hall", "basement"})
        or (not state.door_locked.get("exit", True) and state.player_room in {"hall", "basement", "exit"})
        or (state.world_flags.get("study_window_escape") and state.player_room == "study")
        or (state.world_flags.get("cell_window_escape") and state.player_room == "cell")
        or (state.world_flags.get("kitchen_backdoor_escape") and state.player_room == "kitchen")
        or (state.world_flags.get("service_hatch_escape") and state.player_room == "basement")
        or state.world_flags.get("rescue_arrived")
        or state.world_flags.get("killer_offered_exit")
        or state.escape_chance
    )
    if can_escape:
        actions.append({"action": "escape", "target": "", "description": "使用目前已打通的離開方式；不要求先完成證據收集。"})
    return actions


def _event(
    state: GameState,
    actor: str,
    event_type: str,
    message: str,
    *,
    player: bool = True,
    killer: bool = False,
    details: dict[str, Any] | None = None,
) -> GameEvent:
    event = GameEvent(
        sequence=len(state.events)+1, game_minute=state.elapsed_minutes,
        day=state.day,
        slot=state.slot,
        actor=actor,
        event_type=event_type,
        message=message,
        details=details or {},
        visible_to_player=player,
        visible_to_killer=killer,
    )
    state.events.append(event)
    state.recent_events.append(message)
    state.recent_events = state.recent_events[-20:]
    return event


def _roll_check(
    state: GameState,
    skill: str,
    difficulty: int,
    label: str,
    *,
    advantage: bool = False,
    disadvantage: bool = False,
) -> dict[str, Any]:
    dc_offset = {"story": -2, "normal": 0, "hardcore": 2}.get(state.difficulty, 0)
    effective_dc = max(5, min(25, difficulty + dc_offset))
    # Advantage and disadvantage cancel each other out (5e-style).
    eff_adv = advantage and not disadvantage
    eff_dis = disadvantage and not advantage
    modifier = int(state.player_skills.get(skill, 0))
    stable_label = sum((index + 1) * ord(char) for index, char in enumerate(label))
    roll_seed = state.seed * 1_000_003 + state.total_actions * 9_176 + state.elapsed_minutes * 37 + stable_label
    rng = random.Random(roll_seed)
    if eff_adv or eff_dis:
        rolls = [rng.randint(1, 20), rng.randint(1, 20)]
        natural = max(rolls) if eff_adv else min(rolls)
    else:
        rolls = [rng.randint(1, 20)]
        natural = rolls[0]
    total = natural + modifier
    if natural == 20:
        outcome = "critical_success"
    elif natural == 1:
        outcome = "critical_failure"
    elif total >= effective_dc:
        outcome = "success"
    else:
        outcome = "failure"
    check = {
        "skill": skill,
        "natural_roll": natural,
        "rolls": rolls,
        "advantage": eff_adv,
        "disadvantage": eff_dis,
        "modifier": modifier,
        "total": total,
        "difficulty": effective_dc,
        "outcome": outcome,
        "label": label,
        "day": state.day,
        "slot": state.slot.value,
    }
    state.skill_checks.append(check)
    _event(state, "system", "skill_check", f"{skill} 檢定：{natural} + {modifier} = {total} / DC {effective_dc}（{outcome}）", player=True, killer=False, details=check)
    return check


_TRAD_TO_SIMPLIFIED = str.maketrans({
    "書": "书", "門": "门", "鎖": "锁", "鑰": "钥", "戶": "户", "後": "后", "廚": "厨",
    "線": "线", "檢": "检", "臺": "台", "號": "号", "別": "别", "針": "针", "屬": "属",
    "牆": "墙", "聲": "声", "說": "说", "問": "问", "談": "谈", "帶": "带", "離": "离",
    "開": "开", "讓": "让", "謝": "谢", "與": "与", "這": "这", "個": "个", "為": "为",
    "還": "还", "發": "发", "現": "现", "證": "证", "據": "据", "舊": "旧", "紀": "纪",
    "錄": "录", "聽": "听", "觀": "观", "買": "买", "採": "采", "購": "购", "筆": "笔",
    "紙": "纸", "條": "条", "樣": "样", "車": "车", "間": "间", "處": "处", "點": "点",
    "動": "动", "時": "时", "過": "过", "嗎": "吗", "邊": "边", "裡": "里", "麼": "么",
    "無": "无", "將": "将", "從": "从", "緊": "紧", "張": "张", "難": "难", "遠": "远",
    "盡": "尽", "記": "记", "憶": "忆", "應": "应", "該": "该", "關": "关", "係": "系",
    "機": "机", "構": "构", "療": "疗", "養": "养", "報": "报", "陳": "陈", "顧": "顾",
    "殺": "杀", "脅": "胁", "騙": "骗", "惡": "恶", "質": "质", "對": "对", "話": "话",
    "實": "实", "會": "会", "來": "来", "當": "当", "沒": "没", "總": "总", "進": "进",
})


def _normalize(value: str | None) -> str:
    text = (value or "").strip().lower().translate(_TRAD_TO_SIMPLIFIED)
    return re.sub(r"\s+", "", text)


def _contains_any(normalized: str, words: list[str]) -> bool:
    return any(_normalize(word) and _normalize(word) in normalized for word in words)


def _room_from_text(text: str, case: CaseData) -> str | None:
    normalized = _normalize(text)
    matches=[(len(_normalize(alias)),alias not in {"房间","房間"},room) for room in case.map.rooms for alias in ROOM_ALIASES.get(room,[room]) if _normalize(alias) and _normalize(alias) in normalized]
    return max(matches,key=lambda x:(x[1],x[0]))[2] if matches else None


def _find_interactable(text: str, case: CaseData, room: str | None = None):
    normalized = _normalize(text)
    for obj in case.interactables:
        if room is not None and obj.room != room:
            continue
        candidates = [obj.id, obj.name, *obj.aliases]
        if any(_normalize(candidate) and _normalize(candidate) in normalized for candidate in candidates):
            return obj
    return None


def _find_item_or_clue(text: str, state: GameState, case: CaseData) -> str | None:
    normalized = _normalize(text)
    for item in all_items(state, case):
        if accessible_item(state,case,item.id) and (_normalize(item.id) in normalized or _normalize(item.name) in normalized):
            return item.id
    # Prefer exact clue ID matches before substring/alias matching (e.g. T_C05 vs C05).
    for clue in all_clues(state, case):
        if _normalize(clue.id) == normalized:
            return clue.id
    for clue in all_clues(state, case):
        candidates = [clue.id, *clue.aliases]
        if any(_normalize(candidate) and _normalize(candidate) in normalized for candidate in candidates):
            return clue.id
    for item in all_items(state, case):
        if item.id.lower() in normalized or _normalize(item.name) in normalized:
            return item.id
    # Short references only resolve to a unique, already accessible item.
    matches=[i.id for i in all_items(state, case) if (i.id in state.inventory or (i.id in state.discovered_items and state.item_locations.get(i.id)==state.player_room)) and any(_normalize(a) in normalized and _normalize(a) in _normalize(i.name) for a in ("鑰匙","別針","警徽","手電筒"))]
    if len(matches)==1: return matches[0]
    for clue_id in state.discovered_clues:
        if clue_id.lower() in normalized:
            return clue_id
    return None


def _infer_skill(text: str, approach: str = "auto") -> str:
    allowed = {"observation", "reasoning", "persuasion", "deception", "stealth", "dexterity", "composure"}
    if approach in allowed:
        return approach
    lowered = _normalize(text)
    if _contains_any(lowered, ["說服", "談判", "請求", "安撫", "道歉", "哄"]):
        return "persuasion"
    if _contains_any(lowered, ["騙", "假裝", "編造", "偽裝", "撒謊"]):
        return "deception"
    if _contains_any(lowered, ["偷偷", "潛行", "躲開", "不被發現", "藏起"]):
        return "stealth"
    if _contains_any(lowered, ["撬", "拆", "掰", "爬", "翻窗", "扭開", "破門", "拉", "推", "搬", "綁", "绑", "系", "打結", "打结", "挖", "鑽", "钻", "扯", "用"]):
        return "dexterity"
    if _contains_any(lowered, ["推理", "分析", "破解", "研究", "判斷"]):
        return "reasoning"
    if _contains_any(lowered, ["忍住", "冷靜", "抵抗", "穩住"]):
        return "composure"
    return "observation"


FEATURE_ALIASES = {
    "舊繩索": ["繩子", "绳子", "绳索", "麻繩", "麻绳", "舊繩", "旧绳"],
    "裸露管線": ["管道", "管子", "水管", "管線", "管线", "裸露的管子"],
    "排水溝": ["排水口", "排水管", "下水道", "排水通道", "排水沟"],
    "檢修蓋板": ["檢修口", "检修口", "地板蓋板", "地板盖板", "維修口", "维修口"],
    "松動磚塊": ["鬆動磚塊", "松动砖块", "碎石", "石塊", "石块", "磚塊", "砖块", "石頭", "石头"],
    "床單": ["被單", "被单", "床罩"],
    "窗框": ["窗戶", "窗户", "窗沿", "窗台"],
    "電線": ["电线", "線纜", "线缆", "電纜", "电缆"],
    "工具箱": ["工具", "扳手", "螺絲刀", "螺丝刀", "撬棍", "金屬工具", "金属工具"],
    "舊木箱": ["木箱", "木板", "木條", "木条", "木架"],
}

IMPROVISED_PHYSICAL_WORDS = [
    "用", "拉", "推", "搬", "撬", "拆", "爬", "鑽", "钻", "砸", "挖", "凿", "鑿",
    "切", "綁", "绑", "系", "打結", "打结", "搭", "墊", "垫", "扯", "拧",
    "移開", "移开", "掀", "固定", "連接", "连接", "做成", "製作", "制作",
]
IMPROVISED_ESCAPE_WORDS = [
    "逃出去", "逃離", "逃离", "離開住宅", "离开住宅", "離開這裡", "离开这里",
    "爬出去", "爬出", "鑽出去", "钻出去", "鑽出", "钻出", "翻出去", "翻出",
    "通到外面", "通向外面", "到外面", "出去", "離開這棟房子", "离开这栋房子",
]
IMPROVISED_SETUP_WORDS = ["撕", "綁", "绑", "系", "打結", "打结", "固定", "連接", "连接", "做成", "製作", "制作", "搭起"]


def _mentioned_room_features(text: str, state: GameState, case: CaseData) -> list[str]:
    normalized = _normalize(text)
    matches: list[str] = []
    for feature in case.environmental_features.get(state.player_room, []):
        candidates = [feature, *FEATURE_ALIASES.get(feature, [])]
        if any(_normalize(candidate) and _normalize(candidate) in normalized for candidate in candidates):
            matches.append(feature)
    for resource in state.improvised_resources:
        candidates = [resource]
        if "繩" in resource or "绳" in resource:
            candidates.extend(["繩子", "绳子", "繩索", "绳索"])
        if "撬" in resource:
            candidates.extend(["撬具", "撬棍", "金屬片", "金属片"])
        if any(_normalize(candidate) in normalized for candidate in candidates if candidate):
            matches.append(resource)
    for item in all_items(state, case):
        if item.id in state.inventory and (
            _normalize(item.name) in normalized or _normalize(item.id) in normalized
        ):
            matches.append(item.name)
    return list(dict.fromkeys(matches))


def _resolve_improvised_action(state: GameState, case: CaseData, action: PlayerAction) -> dict[str, Any] | None:
    """Resolve a plausible, non-scripted physical attempt with a D20 check.

    The scene lists materials and affordances, not a menu of escape routes. A
    player can combine them in ways the case author did not pre-script.
    """
    text = (action.text or "").strip()
    if not text:
        return None
    normalized = _normalize(text)
    resources = _mentioned_room_features(text, state, case)
    has_physical_verb = _contains_any(normalized, [_normalize(x) for x in IMPROVISED_PHYSICAL_WORDS])
    is_escape_attempt = _contains_any(normalized, [_normalize(x) for x in IMPROVISED_ESCAPE_WORDS])
    is_setup = _contains_any(normalized, [_normalize(x) for x in IMPROVISED_SETUP_WORDS]) and _contains_any(
        normalized, ["繩", "绳", "床單", "床单", "布", "電線", "电线", "木板", "工具", "金屬", "金属"]
    )
    if not (has_physical_verb and resources and (is_escape_attempt or is_setup or action.action == "interact")):
        return None

    skill = _infer_skill(text, action.approach)
    difficulty = 14 if is_escape_attempt else 12 if is_setup else 13
    if _contains_any(normalized, ["高處", "高处", "外牆", "外墙", "承重", "玻璃", "帶電", "带电"]):
        difficulty += 2
    if len(resources) >= 2:
        difficulty -= 1
    has_tool = bool(state.improvised_resources) or any(
        item.id in state.inventory and item.item_type in {"ordinary", "defense"} for item in all_items(state, case)
    )
    if has_tool:
        difficulty -= 1
    difficulty = max(8, min(22, difficulty))
    advantage = state.narrative_edge > 0
    if advantage:
        state.narrative_edge -= 1
    check = _roll_check(state, skill, difficulty, f"improvised:{state.player_room}:{text}", advantage=advantage)
    success = check["outcome"] in {"success", "critical_success"}
    noisy = _contains_any(normalized, ["砸", "打碎", "破壞", "破坏", "敲", "切斷", "切断", "拉倒"])
    time_cost = 25 if is_escape_attempt else 15

    if success and is_escape_attempt:
        state.escape_pending = True
        state.escape_route = f"臨時方案（{state.player_room}）：{text}"
        state.world_flags["improvised_escape_success"] = True
        message = "你提出的臨時方案在現場條件下成立。經過一番操作，你成功離開了住宅。"
        event_type = "improvised_escape_success"
    elif success and is_setup:
        resource = "自製繩索" if _contains_any(normalized, ["繩", "绳", "床單", "床单", "布", "電線", "电线"]) else "臨時撬具"
        if resource not in state.improvised_resources:
            state.improvised_resources.append(resource)
        message = f"你的臨時製作成功，現在有了{resource}。它可以在後續行動中被再次使用。"
        event_type = "improvised_resource_created"
    elif success:
        message = "這次操作成功了，但還沒有直接形成出口。你可以繼續利用現場條件，或換一種方法。"
        event_type = "improvised_action_success"
    else:
        message = "這個辦法沒有成功。現場條件比預想中更難處理；你仍可以改變工具、角度或策略再試一次。"
        event_type = "improvised_action_failure"
        if (noisy and hearing(state, case, state.player_room, state.killer_room, "loud") != "none") or (state.killer_room == state.player_room and check["outcome"] == "critical_failure"):
            state.vigilance = min(100, state.vigilance + 4)
            state.suspicion = min(100, state.suspicion + 2)

    _event(state, "player", event_type, message, player=True,
           killer=(state.killer_room == state.player_room),
           details={"raw_intent": text, "resources": resources, "skill_check": check,
                    "is_escape_attempt": is_escape_attempt, "is_setup": is_setup})
    return {
        "action": "freeform",
        "message": message,
        "skill_check": check,
        "spoken_text": None,
        "visible_to_killer": state.killer_room == state.player_room,
        "sound_volume": "loud" if noisy else None,
        "time_cost_minutes": time_cost,
        "resolution_details": [{"type": "improvised_action", "resources": resources,
                                 "escape_attempt": is_escape_attempt, "success": success}],
    }


def _resolve_freeform(state: GameState, case: CaseData, action: PlayerAction) -> dict[str, Any]:
    text = (action.text or "").strip()
    if not text:
        raise ValueError("請描述你想做的事。")
    state.last_player_intent = text
    normalized = _normalize(text)

    # Movement is recognized before dialogue so that "我想去廚房" is not treated as speech.
    room = _room_from_text(text, case)
    if room:
        aliases = [room, *ROOM_ALIASES.get(room, [])]
        movement_prefixes = ["走到", "去", "前往", "移動到", "移动到", "進入", "进入", "走進", "走进", "跑到", "溜到", "move"]
        explicit_destination = any(
            _normalize(prefix + alias) in normalized
            for prefix in movement_prefixes for alias in aliases
        )
        if explicit_destination:
            return resolve_player_action(state, case, PlayerAction(action="move", target=room))

    item_id = _find_item_or_clue(text, state, case)
    take_words = ["拿", "取走", "撿起", "收起", "帶走", "拿走", "拾起"]
    if item_id and _contains_any(normalized, take_words):
        return resolve_player_action(state, case, PlayerAction(action="take", target=item_id))

    obj = _find_interactable(text, case, state.player_room)
    if obj and obj.unlocks_door and _contains_any(normalized, ["鑰匙"]):
        matching_key = next((item for item in all_items(state, case) if item.id in state.inventory and obj.unlocks_door in item.opens), None)
        if matching_key:
            return resolve_player_action(state, case, PlayerAction(action="unlock", target=obj.unlocks_door))
    interaction_words = ["撬", "打開", "打通", "拆開", "破壞", "檢查", "检查", "研究", "利用", "撥打", "打電話", "接通", "翻過", "爬出", "爬上", "嘗試", "試著", "弄開", "推開", "拉開", "看看", "查看"]
    if obj and (_contains_any(normalized, interaction_words) or action.target == obj.id):
        return resolve_player_action(state, case, PlayerAction(action="interact", target=obj.id, text=text, approach=action.approach))

    improvised = _resolve_improvised_action(state, case, action)
    if improvised is not None:
        return improvised

    search_words = ["搜索", "搜查", "找線索", "翻找", "尋找", "仔細看看", "檢查房間", "檢查", "检查"]
    if _contains_any(normalized, search_words):
        if room and room != state.player_room:
            state.open_threads.append(text)
            return {
                "action": "freeform",
                "message": f"你想搜索 {room}，但目前還在 {state.player_room}。你可以先移動過去，再開始調查。",
                "visible_to_killer": state.killer_room == state.player_room,
                "time_cost_minutes": 2,
                "resolution_details": [{"type": "move_required", "target_room": room}],
            }
        return resolve_player_action(state, case, PlayerAction(action="search", target=state.player_room, text=text))

    asks_killer_to_leave = _contains_any(normalized, ["帶我離開", "帶我出去", "送我出去", "你能帶我", "你願意帶我", "讓我走"])
    if not asks_killer_to_leave and _contains_any(normalized, ["逃出去", "逃離這裡", "離開這裡", "離開住宅", "衝出去", "逃跑", "我想出去", "我要出去"]):
        return resolve_player_action(state, case, PlayerAction(action="escape", text=text))

    if _contains_any(normalized, ["聽", "观察", "觀察", "留意", "看看周圍", "注意聲音"]):
        return resolve_player_action(state, case, PlayerAction(action="observe", text=text, approach=action.approach))

    social_words = ["說", "问", "問", "聊", "談", "告訴", "解釋", "請求", "說服", "威脅", "道歉", "承諾", "撒謊", "試探", "承認", "相信", "帶我", "出去"]
    physical_words = ["推", "拉", "搬", "撬", "拆", "爬", "走", "移動", "移动", "拿", "藏", "搜", "翻", "打開", "打开", "使用", "用", "扯", "綁", "绑", "切斷", "切断"]
    explicit_dialogue = _contains_any(normalized, social_words) or any(mark in text for mark in ["？", "?", "！", "!"])
    if explicit_dialogue or (state.killer_room == state.player_room and not _contains_any(normalized, physical_words)):
        return resolve_player_action(state, case, PlayerAction(action="talk", text=text, approach=action.approach))

    # Preserve ambiguous creative intent instead of converting it into an arbitrary success.
    state.open_threads.append(text)
    state.open_threads = state.open_threads[-20:]
    _event(state, "player", "open_intent_unresolved", f"你打算：{text}", player=True,
           killer=(state.player_room == state.killer_room), details={"raw_intent": text})
    return {
        "action": "freeform",
        "message": "我保留了你的行動意圖，但目前的離線規則無法確定它要作用於哪個物件或人物。你可以補充目標、使用的方法，或直接指定一項能力檢定；這個意圖沒有被當成失敗，也沒有擅自改變世界狀態。",
        "spoken_text": None,
        "visible_to_killer": state.player_room == state.killer_room,
        "time_cost_minutes": 2,
        "resolution_details": [{"type": "clarification_needed", "intent": text}],
    }


def _resolve_targeted_investigation(state: GameState, case: CaseData, action: PlayerAction, obj) -> dict[str, Any]:
    search = action.action == "search"
    if search: disturb(state,case,state.player_room,obj.id)
    check = _roll_check(state, "observation", obj.difficulty, f"{action.action}:{obj.id}")
    success = check["outcome"] in {"success", "critical_success"}
    new_clues, new_items = [], []
    if success:
        base_clues = obj.clue_ids if search else obj.visible_clue_ids
        allowed_clues = set(base_clues) | {f"T_{cid}" for cid in base_clues}
        allowed_items = obj.item_ids if search else obj.visible_item_ids
        for clue in all_clues(state, case):
            if (clue.id in allowed_clues and clue.room == state.player_room and state.clue_status.get(clue.id) == ClueStatus.HIDDEN and check["total"] >= clue.discovery_dc):
                state.clue_status[clue.id] = ClueStatus.REVEALED
                if clue.id not in state.discovered_clues:
                    state.discovered_clues.append(clue.id)
                new_clues.append(clue.id)
        for item in all_items(state, case):
            if (item.id in allowed_items and state.item_locations.get(item.id) == state.player_room and item.id not in state.discovered_items and item.id not in state.inventory and check["total"] >= item.discovery_dc):
                state.discovered_items.append(item.id)
                new_items.append(item.id)
        lines = [obj.detail]
        row=fixture_for(case,state.player_room,obj.id)
        if row and current(state,obj.id).version: lines.append(observe_fixture(state,row))
        if new_clues:
            lines += ["**新案件線索：**", *[f"- {c.description}" for c in all_clues(state, case) if c.id in new_clues]]
        if new_items:
            lines += ["**發現物品（尚未取得）：**", *[f"- {i.name}：{i.description}" for i in all_items(state, case) if i.id in new_items]]
        if not new_clues and not new_items:
            lines.append("看起來好像沒有什麼對案件有用的新線索。" if not obj.clue_ids and not obj.item_ids else "目前未取得新的正式案件線索或物品。")
    else:
        lines = [obj.unsuccessful_detail, "看起來好像沒有什麼對案件有用的新線索。"]
    return {"action": action.action, "message": "\n\n".join(lines), "object_id": obj.id,
            "revealed_clues": new_clues, "found_items": new_items, "skill_check": check,
            "time_cost_minutes": ACTION_TIME_COSTS[action.action]}


def passive_actor_perception(state, name):
    masking = state.npc_displayed_mood != state.npc_mood
    npc_roll = random.Random(state.seed*15731+state.npc_behavior_revision*89).randint(1,20) if masking else None
    difficulty = max(11,npc_roll+state.vigilance//25) if masking else 11
    check = _roll_check(state, "observation", difficulty, "observe:actor")
    if masking:
        check.update({"npc_mask_roll":npc_roll,"npc_context_modifier":state.vigilance//25})
        state.skill_checks[-1]=check
        state.events[-1].details=check
    apparent = state.npc_displayed_mood
    # Behavioral indicators, not privileged access to the character's thoughts.
    if masking or check["outcome"] in {"success", "critical_success"}:
        alert = {"calm":"暫未見明顯緊張的肢體表現。","tense":"神情有些緊繃。","irritated":"似乎有些不耐。","pleased":"神情似乎較為柔和。","tired":"看起來略顯疲憊。","uncertain":"神情似乎有所猶豫。"}.get(apparent, "神情不容易辨認。")
        attention = {"player":"他的注意力似乎放在你身上。","surroundings":"視線似乎在留意周遭。","task":"他似乎正專注於手頭的事情。","elsewhere":"視線似乎落在別處。"}.get(state.npc_attention, "尚不能確定他在注意什麼。")
        message = f"{name}在你所在的房間。{alert}{attention}這只是你的觀察，不能確認他的真正情緒或想法。"
        if masking and check["outcome"] in {"success","critical_success"} and (check["total"] >= difficulty + 3 or check["outcome"]=="critical_success"):
            message += " 他的表情與細微肢體反應略有不一致，可能在掩飾情緒。"
        if state.observed_actor.get("behavior"):
            message += " 你先前見到的動作：" + state.observed_actor["behavior"]
    else:
        message = f"你留意{name}的神情，但無法可靠判斷他的情緒或注意力。"
    state.observed_actor["impression"] = message
    return message, check


def _reach_modifier(state, target):
    threshold = getattr(target, "direct_reach_min_cm", None)
    profile = state.player_profile
    if not threshold or profile is None:
        return 0
    if profile.height_min >= threshold:
        return 0
    # An interval is not an exact height: borderline reach is a moderate check.
    return 3 if profile.height_max < threshold else 1


def _social_check(state, action):
    """NPC has no ability sheet: context sets its observation difficulty."""
    skill = _infer_skill(action.text or "", action.approach)
    spoken = _normalize(action.text or "")
    if action.approach == "auto":
        if _contains_any(spoken, ["我不是警察","我不是偵探","我不是為了調查"]): skill = "deception"
        elif _contains_any(spoken, ["能不能讓我","可不可以讓我","拜託","請你","帶我出去","放我走","你可以相信我"]): skill = "persuasion"
    if skill == "deception" and action.approach != "deception" and not _contains_any(spoken, ["我不是警察","我不是偵探","我不是為了調查"]):
        return None
    if skill not in {"deception", "persuasion", "composure"}:
        return None
    if skill == "deception":
        # Opponent roll with situational vigilance, not a fixed NPC attribute.
        rng = random.Random(state.seed * 104729 + state.elapsed_minutes * 37 + len(state.conversation_history) * 101)
        npc_roll = rng.randint(1, 20)
        modifier = max(0, min(4, state.vigilance // 25))
        check = _roll_check(state, skill, max(2, npc_roll + modifier), "social:deception")
        check.update({"npc_roll": npc_roll, "npc_context_modifier": modifier})
        # Ties favor the defender; do not treat a failed lie as proof of identity.
        if check["outcome"] not in {"critical_success", "critical_failure"} and check["total"] == check["difficulty"]:
            check["outcome"] = "failure"
        state.skill_checks[-1] = check
        state.events[-1].details = check
        state.events[-1].visible_to_player = False
        state.events[-1].message = "私人欺瞞對抗檢定"
        if check["outcome"] in {"failure", "critical_failure"}:
            state.suspicion = min(100, state.suspicion + 4)
            _update_cognition(state)
        return check
    difficulty = 10 + (state.vigilance // 25 if skill == "composure" else state.suspicion // 20)
    return _roll_check(state, skill, difficulty, f"social:{skill}")


def _resolve_search(state: GameState, case: CaseData, target_room: str | None = None) -> dict[str, Any]:
    room = target_room or state.player_room
    if room != state.player_room:
        raise ValueError("你只能搜索自己目前所在的房間。")
    prior_attempts = state.clue_search_attempts.get(room, 0)
    # Advantage only after a *failed* search of this room, not after any
    # prior search (a successful-but-partial search should not snowball).
    last_search = next((c for c in reversed(state.skill_checks)
                        if str(c.get("label", "")).startswith(f"search:{room}:")), None)
    check = _roll_check(state, "observation", 10, f"search:{room}:{prior_attempts}",
                        advantage=bool(last_search) and last_search["outcome"] in {"failure", "critical_failure"})
    newly_revealed: list[str] = []
    found_items: list[str] = []
    # One search surfaces at most two clues and one item, easiest first;
    # ties break by seed so different seeds genuinely find things in a
    # different order. The rest needs another search (pacing, not a wall).
    def _order(dc: int, ident: str) -> tuple[int, int]:
        return (dc, random.Random(f"{state.seed}:{room}:{ident}").randrange(1_000_000))
    eligible_clues = sorted(
        (c for c in all_clues(state, case) if c.room == room
         and state.clue_status.get(c.id) == ClueStatus.HIDDEN
         and check["outcome"] in {"critical_success", "success"}
         and check["total"] >= c.discovery_dc),
        key=lambda c: _order(c.discovery_dc, c.id))
    for clue in eligible_clues[:2]:
        state.clue_status[clue.id] = ClueStatus.REVEALED
        if clue.id not in state.discovered_clues:
            state.discovered_clues.append(clue.id)
        newly_revealed.append(clue.id)
    eligible_items = sorted(
        (i for i in all_items(state, case)
         if state.item_locations.get(i.id) == room
         and i.id not in state.discovered_items
         and check["outcome"] in {"critical_success", "success"}
         and check["total"] >= i.discovery_dc),
        key=lambda i: (0 if i.item_type == "key" else 1, *_order(i.discovery_dc, i.id)))
    for item in eligible_items[:1]:
        state.discovered_items.append(item.id)
        found_items.append(item.id)
    more_remain = len(eligible_clues) > 2 or len(eligible_items) > 1
    state.clue_search_attempts[room] = state.clue_search_attempts.get(room, 0) + 1
    if room not in state.searched_rooms:
        state.searched_rooms.append(room)
    observation = case.room_observations.get(room)
    room_name = ROOM_DISPLAY_NAMES.get(room, room)
    success = check["outcome"] in {"critical_success", "success"}
    lines = [f"你仔細搜索了{room_name}。"]
    if newly_revealed:
        lines.append("**新取得的案件線索：**")
        lines.extend(f"- {clue.description}" for clue in all_clues(state, case) if clue.id in newly_revealed)
    if found_items:
        lines.append("**發現的物品（尚未收進背包）：**")
        lines.extend(f"- {item.name}：{item.description}" for item in all_items(state, case) if item.id in found_items)
    if not newly_revealed and not found_items:
        if observation:
            lines.append(observation.unsuccessful_detail)
        lines.append("看起來沒有發現新的、對案件有用的線索。" if success else "這次搜索沒有成功，看起來沒有找到對案件有用的新線索。")
    elif not newly_revealed:
        lines.append("這次沒有取得新的案件線索，但找到的物品可能有助於後續調查或行動。")
    if more_remain:
        lines.append("這個房間似乎還有沒翻完的地方，再仔細搜一次可能還有發現。")
    result_message = "\n\n".join(lines)
    return {
        "action": "search",
        "message": result_message,
        "revealed_clues": newly_revealed,
        "found_items": found_items,
        "skill_check": check,
        "time_cost_minutes": ACTION_TIME_COSTS["search"],
    }


def _resolve_interaction(state: GameState, case: CaseData, action: PlayerAction, gm_decision=None) -> dict[str, Any]:
    search_text = " ".join(x for x in [action.target, action.text] if x)
    item = accessible_item(state, case, action.target or _find_item_or_clue(search_text,state,case))
    if item and _contains_any(_normalize(search_text), ["查看","觀察","檢查","研究","端詳","翻看"]):
        return {"action":"interact","message":item.description + "。目前沒有新的正式案件線索。","time_cost_minutes":1}
    if item and action.target == item.id and gm_decision is None:
        raise ValueError("已找到這件物品，但這種操作尚無明確效果；請指定要如何使用它或要作用的對象。")
    obj = _find_interactable(search_text, case, state.player_room)
    row = fixture_for(case,state.player_room,action.target,state)
    if gm_decision is not None:
        return execute_fixture(state,case,gm_decision)
    if obj is None and row:
        return execute_fixture(state,case,fallback_decision(state,case,state.player_room,action.target,action.text or ""))
    if obj is None:
        improvised = _resolve_improvised_action(state, case, action)
        if improvised is not None:
            return improvised
        raise ValueError("尚未識別出可操作的物件。你可以描述所在房間中的材料、工具、受力點和想達成的結果；若場景條件支持，系統會進行能力檢定。")
    if obj.room != state.player_room:
        raise ValueError(f"{obj.name} 位於 {obj.room}，你目前在 {state.player_room}。")
    if any(not state.world_flags.get(flag, False) for flag in obj.requires_flags):
        raise ValueError("目前還缺少進行這項操作的前置條件。")
    if not current(state,obj.id).enabled:
        raise ValueError(f"{obj.name}已失去功能，無法使用。")
    phone_text=_normalize(action.text)
    rescue_requested=_contains_any(phone_text, ["求救","求助","報警","报警","救援","救我","聯絡線人","联系线人","聯繫線人","接通外界"])
    if obj.id=="landline":
        from .world import explicit_world_operation
        if explicit_world_operation(action.text,{"kind":"device"}):
            return execute_fixture(state,case,fallback_decision(state,case,state.player_room,"landline",action.text or ""))
    if obj.id=="landline" and phone_text and not rescue_requested and not _contains_any(phone_text,["電話","电话","座機","座机","撥","拨","打給","打给","致電","致电","接通","線路","线路","披薩","披萨","pizza","聯絡","联系"]):
        raise ValueError("請說明想如何操作座機。")
    ordinary_call = obj.id == "landline" and not rescue_requested
    if not ordinary_call and not obj.repeatable and state.world_flags.get(obj.success_flag, False):
        raise ValueError(f"{obj.name} 已經處理過了。")

    skill = _infer_skill(action.text or obj.name, action.approach if action.approach != "auto" else obj.skill)
    difficulty = obj.difficulty + _reach_modifier(state, obj)
    bonus = 0
    if "I_PIN" in state.inventory and _contains_any(_normalize(search_text), ["撬", "別針", "金屬片", "鎖"]):
        bonus = 2
    if state.narrative_edge > 0:
        bonus += 2
        state.narrative_edge -= 1
    check = _roll_check(state, skill, difficulty - bonus, f"interact:{obj.id}:{action.text or ''}")
    success = check["outcome"] in {"success", "critical_success"}
    phone_contact=None
    if success and ordinary_call:
        dialed=_contains_any(phone_text,["撥","拨","打電話","打电话","打給","打给","致電","致电","電話給","电话给","披薩","披萨","pizza","聯絡","联系"])
        from .conversations import contact_name, opening_line
        name=contact_name(action.text or "")
        greeting=opening_line(name)
        message = f"你撥通了電話，{name}說：「{greeting}」" if dialed else "你確認線路可以使用；尚未撥出電話。"
        state.world_flags["phone_connected"]=True
        if dialed:
            phone_contact={"name":name,"dialed":action.text or "", "greeting":greeting}
        state.world_values.setdefault("ordinary_calls",[]).append({"minute":state.elapsed_minutes,"description":action.text,"reply":message})
    elif success:
        state.world_flags[obj.success_flag] = True
        if obj.unlocks_door:
            state.door_locked[obj.unlocks_door] = False
        message = obj.success_message
        if obj.success_flag == "outside_contact":
            state.world_values["rescue_eta_minutes"] = state.elapsed_minutes + 90
        _event(state, "player", "world_interaction_success", message, player=True,
               killer=(state.killer_room == state.player_room), details={"object_id": obj.id, "skill_check": check})
    else:
        message = "電話未接通，沒有得到回覆。" if ordinary_call else obj.failure_message
        if obj.noisy and hearing(state, case, state.player_room, state.killer_room, "loud") != "none":
            state.vigilance = min(100, state.vigilance + 4)
            state.suspicion = min(100, state.suspicion + 2)
        _event(state, "player", "world_interaction_failure", message, player=True,
               killer=(state.killer_room == state.player_room), details={"object_id": obj.id, "skill_check": check})
    return {
        "action": "interact",
        "message": message,
        "skill_check": check,
        "object_id": obj.id,
        "ordinary_call": ordinary_call,
        "phone_contact": phone_contact,
        "sound_volume": "loud" if obj.noisy else None,
        "time_cost_minutes": obj.time_cost_minutes,
        "visible_to_killer": state.killer_room == state.player_room,
    }


def resolve_player_action(state: GameState, case: CaseData, action: PlayerAction, *, movement_segment_limit: int = 100, gm_decision=None, ordinary_item=None) -> dict[str, Any]:
    if state.status != GameStatus.ONGOING:
        raise ValueError("當前遊戲已結束或暫停。")
    if state.escape_pending and action.action != "accuse":
        raise ValueError("你已抵達安全區域，請先完成指認或結束本局。")

    if action.action == "freeform":
        result = _resolve_freeform(state, case, action)
        if result.get("sound_volume") and state.player_room != state.killer_room and hearing(state, case, state.player_room, state.killer_room, result["sound_volume"]) != "none":
            result["heard_text"] = "遠處傳來一聲碰撞聲，原因不明。"
            result["visible_to_killer"] = True
            _event(state, "sound", "heard_sound", result["heard_text"], player=False, killer=True)
        return result

    before_room = state.player_room
    same_room_before = before_room == state.killer_room
    killer_label = str(case.fake_identity.get("name") or "對方")
    result: dict[str, Any] = {"action": action.action, "room_before": before_room}

    if action.action == "move":
        target = action.target or ""
        route = route_to(state, case, target)
        if not route: raise ValueError("目前沒有已知的可前往路線，或你已在目的地。")
        traversed = []
        blocked = None
        for room in route:
            if state.door_locked.get(room, False):
                blocked = room
                break
            state.player_room = room
            traversed.append(room)
            if room not in state.visited_rooms: state.visited_rooms.append(room)
            if room == state.killer_room or len(traversed) >= movement_segment_limit: break
        if not traversed: raise ValueError(f"通往{ROOM_DISPLAY_NAMES.get(blocked,blocked)}的門仍然鎖著。")
        result["message"] = "你走過" + "、".join(ROOM_DISPLAY_NAMES.get(r,r) for r in traversed) + "。"
        result["time_cost_minutes"] = 2 * len(traversed)
        result["movement_incomplete"] = state.player_room != target
        result["route"] = traversed
        if blocked: result["message"] += f"通往{ROOM_DISPLAY_NAMES.get(blocked,blocked)}的門鎖著，你停在門前。"
        if action.approach == "stealth":
            check = _roll_check(state, "stealth", 10 + state.vigilance // 25, "move:stealth:" + target)
            result["skill_check"] = check
            if check["outcome"] in {"success", "critical_success"} and not same_room_before:
                result["unnoticed"] = True


    elif action.action == "explore":
        if state.player_room not in state.visited_rooms:
            state.visited_rooms.append(state.player_room)
        neighbors = case.map.rooms.get(state.player_room, [])
        labels = [ROOM_DISPLAY_NAMES.get(r, r) + ("（門鎖著）" if state.door_locked.get(r, False) else "（可嘗試前往）") for r in neighbors]
        result["message"] = "你勘察了" + ROOM_DISPLAY_NAMES.get(state.player_room, state.player_room) + "，確認此處連接：" + ("、".join(labels) or "沒有可見的其他通道") + "。尚未進入的房間內部仍然未知。"

    elif action.action == "search":
        candidate = ordinary_item or ordinary_candidate(state.player_room, action.target or action.text)
        if candidate:
            known=state.dynamic_items.get(candidate.id)
            if known and candidate.id in state.inventory: raise ValueError("這件物品已經在你身上。")
            if known and state.item_locations.get(candidate.id)!=state.player_room: raise ValueError("這件物品已不在原處。")
            if known and candidate.id in state.discovered_items:
                result.update(message=f"你已經知道{known.name}的位置。",time_cost_minutes=1)
            else:
                candidate=known or candidate
                # Existence is independent of whether discovery succeeds.
                state.dynamic_items[candidate.id]=candidate
                state.item_locations[candidate.id]=state.player_room
                check=_roll_check(state,"observation",candidate.discovery_dc,f"ordinary:{candidate.id}") if candidate.discovery_dc>1 and ordinary_item is not None else None
                result.update(skill_check=check,time_cost_minutes=5 if check else 1)
                if not check or check["outcome"] in {"success","critical_success"}:
                    if candidate.id not in state.discovered_items: state.discovered_items.append(candidate.id)
                    result.update(message=f"你找到了{candidate.name}：{candidate.description}。這不是正式案件線索。",found_items=[candidate.id])
                else: result["message"]=f"你找了一會兒，暫未找到{candidate.name}。"
        elif action.target in state.dynamic_fixtures:
            row=fixture_for(case,state.player_room,action.target,state)
            if not row: raise ValueError("目標不在此處。")
            result.update(message=observe_fixture(state,row),time_cost_minutes=1)
        else:
            obj = lookup_target(case, state.player_room, action.target) or (lookup_target(case, state.player_room, action.text) if not action.target else None)
            if obj:
                result.update(_resolve_targeted_investigation(state, case, action, obj))
            else:
                result.update(_resolve_search(state, case, action.target))

    elif action.action == "observe" and (item := accessible_item(state, case, action.target)):
        result["message"] = item.description + "。暫未發現新的正式案件線索。"

    elif action.action == "observe" and (obj := (lookup_target(case, state.player_room, action.target) or (lookup_target(case, state.player_room, action.text) if not action.target else None))):
        result.update(_resolve_targeted_investigation(state, case, action, obj))

    elif action.action == "observe" and (row := fixture_for(case,state.player_room,action.target,state)):
        result["message"]=row["description"]+"。"+observe_fixture(state,row)+"目前沒有新的正式案件線索。"

    elif action.action == "observe":
        if action.target and action.target != state.player_room:
            raise ValueError("這個觀察對象不在目前場景，請確認目標。")
        check = _roll_check(state, "observation", 11, f"observe:{state.player_room}:{action.text or ''}")
        observation = case.room_observations.get(state.player_room)
        success = check["outcome"] in {"success", "critical_success"}
        newly_revealed = []
        if success:
            first_observation = state.player_room not in state.observed_rooms
            if first_observation:
                state.observed_rooms.append(state.player_room)
            if observation:
                # Only clues explicitly marked as visible may be discovered by looking.
                for clue in case.clues:
                    if (clue.id in observation.visible_clue_ids and clue.room == state.player_room
                            and state.clue_status.get(clue.id) == ClueStatus.HIDDEN and check["total"] >= clue.discovery_dc):
                        state.clue_status[clue.id] = ClueStatus.REVEALED
                        if clue.id not in state.discovered_clues:
                            state.discovered_clues.append(clue.id)
                        newly_revealed.append(clue.id)
                lines = [observation.detail]
                if newly_revealed:
                    lines.append("**新取得的案件線索：**")
                    lines.extend(f"- {clue.description}" for clue in case.clues if clue.id in newly_revealed)
                if not newly_revealed:
                    lines.append("目前沒有發現新的正式案件線索。")
                result["message"] = "\n\n".join(lines)
            else:
                result["message"] = case.scene_descriptions.get(state.player_room, "你打量周圍。") + " 沒有發現新的案件線索。"
            state.narrative_edge = min(3, state.narrative_edge + 1)
        else:
            detail = observation.unsuccessful_detail if observation else "你打量了眼前的環境。"
            result["message"] = detail + " 看起來好像沒有什麼對案件有用的新線索。"
        result["revealed_clues"] = newly_revealed
        result["skill_check"] = check
        result["time_cost_minutes"] = ACTION_TIME_COSTS["observe"]

    elif action.action == "take":
        target = action.target or ""
        clue = next((x for x in all_clues(state, case) if x.id == target), None)
        item = next((x for x in all_items(state, case) if x.id == target), None)
        if clue and state.dropped_clue_locations.get(target, clue.room) != state.player_room:
            raise ValueError("線索不在目前房間。")
        if (clue and state.clue_status.get(target) == ClueStatus.REVEALED and clue.portable) or (item and target in state.discovered_items and state.item_locations.get(target) == state.player_room and item.portable):
            reach = _reach_modifier(state, clue or item)
            if reach:
                check = _roll_check(state, "dexterity", 10 + reach, f"reach:{target}")
                result["skill_check"] = check
                if check["outcome"] not in {"success", "critical_success"}:
                    result["message"] = "物件位置較高，你暫時無法順利取得。可以改用合適工具或再嘗試。"
                    result["visible_to_killer"] = same_room_before
                    result["time_cost_minutes"] = ACTION_TIME_COSTS["take"]
                    _event(state, "player", "player_take", result["message"], player=True, killer=same_room_before)
                    return result
        if clue:
            if state.clue_status.get(target) != ClueStatus.REVEALED:
                raise ValueError("這條線索尚未被發現。")
            if not clue.portable:
                raise ValueError("這條線索不能帶走，但已經可以作為證據使用。")
            state.clue_status[target] = ClueStatus.CARRIED
            if target not in state.inventory:
                state.inventory.append(target)
            state.dropped_clue_locations.pop(target, None)
            result["message"] = f"你收起了線索：{clue.description}。"
        elif item:
            if state.item_locations.get(target) != state.player_room or target not in state.discovered_items:
                raise ValueError("這件物品尚未在當前房間被發現。")
            if not item.portable:
                raise ValueError("這件物品不能帶走。")
            if target not in state.inventory:
                state.inventory.append(target)
            state.item_locations.pop(target, None)
            state.item_placements.pop(target,None)
            if target in state.discovered_items:
                state.discovered_items.remove(target)
            result["message"] = f"你取得了 {item.name}。"
        else:
            raise ValueError("未知的線索或物品 ID。")
        state.carried_storage[target] = action.placement if action.placement in {"hand","pocket","bag","concealed"} else "hand"
        for hidden in state.hidden_items.values():
            if target in hidden: hidden.remove(target)
        result["taken"] = target
        result["time_cost_minutes"] = 3 if result.get("skill_check") else 1

    elif action.action == "unlock":
        door = action.target or ""
        if door not in state.door_locked:
            raise ValueError("這扇門不需要鑰匙，或不是可操作的門。")
        if not state.door_locked[door]:
            raise ValueError("這扇門已經打開。")
        keys = [x for x in all_items(state, case) if x.id in state.inventory and door in x.opens]
        if not keys:
            raise ValueError(f"你沒有能打開 {door} 的鑰匙；也可以嘗試自由行動撬鎖或尋找其他入口。")
        if door not in case.map.rooms.get(state.player_room, []):
            raise ValueError("你必須站在門的相鄰房間才能開鎖。")
        state.door_locked[door] = False
        result["message"] = f"你用 {keys[0].name} 打開了通往 {door} 的門。"

    elif action.action == "use_item":
        item_id = action.target or ""
        item = next((x for x in all_items(state, case) if x.id == item_id), None)
        if item is None or item_id not in state.inventory:
            raise ValueError("你沒有這件物品，或物品 ID 不存在。")
        door = (action.text or "").strip()
        if door and door in item.opens and state.player_room in case.map.rooms and door in case.map.rooms[state.player_room]:
            state.door_locked[door] = False
            result["message"] = f"你使用 {item.name} 打開了 {door} 的門。"
        else:
            raise ValueError("目前沒有可由這件物品直接作用的目標。請描述你想怎麼使用它。")

    elif action.action == "hide":
        target = action.target or ""
        if target not in state.inventory:
            raise ValueError("你沒有這件物品。")
        placement = action.placement or "concealed"
        item = accessible_item(state, case, target)
        label = getattr(item, "name", None) or getattr(item, "description", target)
        storage_labels = {"hand":"手上","pocket":"口袋","bag":"背包","concealed":"身上隱蔽處"}
        if placement in storage_labels:
            state.carried_storage[target] = placement
            result["message"] = f"你把{label}收在{storage_labels[placement]}。"
            result["time_cost_minutes"] = 1
        elif placement.startswith("room:"):
            state.inventory.remove(target)
            state.carried_storage.pop(target, None)
            state.hidden_items.setdefault(state.player_room, []).append(target)
            row=fixture_for(case,state.player_room,placement[5:],state)
            state.item_placements[target]=row["id"] if row else placement[5:]
            if row: disturb(state,case,state.player_room,row["id"])
            if any(item.id == target for item in all_items(state, case)):
                state.item_locations[target] = state.player_room
                if target not in state.discovered_items: state.discovered_items.append(target)
            if target in state.clue_status:
                state.clue_status[target] = ClueStatus.REVEALED
                state.dropped_clue_locations[target] = state.player_room
            result["message"] = f"你把{label}留在{ROOM_DISPLAY_NAMES.get(state.player_room,state.player_room)}（{placement[5:]}）。"
        else: raise ValueError("請指定物品要收在身上或放在房間內何處。")

    elif action.action == "hangup":
        if not state.phone_session:
            raise ValueError("目前沒有進行中的通話。")
        result["message"]="你掛斷了電話。"
        result["time_cost_minutes"]=1

    elif action.action == "talk" and action.target=="phone":
        if not state.phone_session or state.phone_session.room!=state.player_room:
            raise ValueError("目前沒有可交談的電話對象。")
        text=(action.text or "").strip()
        if not text: raise ValueError("請輸入想說的話。")
        result.update(message=f"你對電話說：「{text}」",spoken_text=text,phone_dialogue=True,time_cost_minutes=5)

    elif action.action == "talk":
        text = (action.text or "").strip()
        if not text:
            raise ValueError(f"請輸入你想對{killer_label}說的內容。")
        if not same_room_before and action.volume == "normal" and action.target != "ambient":
            raise ValueError("對話對象不在場，無法直接交談。你可以先去相鄰房間找找他，或大喊讓他過來。")
        if same_room_before:
            result["message"] = f"你對{killer_label}說：「{text}」"
            result["spoken_text"] = text
            state.conversation_history.append({"speaker": "player", "text": text, "day": state.day,
                                               "slot": state.slot.value, "room": state.player_room})
            state.conversation_history = state.conversation_history[-30:]
            check = _social_check(state, action)
            if check:
                result["social_check"] = check
        else:
            verb = {"loud":"大喊","whisper":"低聲說","normal":"說"}[action.volume]
            result["message"] = f"你{verb}：「{text}」"
            result["spoken_text"] = text
            perceived = hearing(state, case, state.player_room, state.killer_room, action.volume)
            if perceived != "none":
                result["heard_text"] = text if perceived == "clear" else "遠處有人說話，聽不清字句。"
                _event(state, "sound", "heard_sound", "你聽見遠處有人" + (f"說：「{text}」" if perceived == "clear" else "發出模糊的聲音。"), player=False, killer=True)
        result["time_cost_minutes"] = min(20, ACTION_TIME_COSTS["talk"] + len(text) // 80 * 3)

    elif action.action == "social":
        if not same_room_before:
            raise ValueError("沈遠不在場，無法進行肢體互動。你可以先去相鄰房間找找他，或大喊讓他過來。")
        text = (action.text or "").strip()
        if not text: raise ValueError("請描述你嘗試的人物互動。")
        result["message"] = f"你嘗試{ text.rstrip('。') }。"
        result["contact_attempt"] = text
        if action.approach=="conflict":
            check=_roll_check(state,"dexterity",12+state.vigilance//25,"conflict:actor")
            result["contact_check"]=check
            success=check["outcome"] in {"success","critical_success"}
            state.social_proximity="separate"
            state.vigilance=min(100,state.vigilance+10)
            state.fear=min(100,state.fear+5)
            result["message"]="你發起直接衝突，"+("暫時拉開了距離。" if success else "未能取得有利位置。")
        elif _contains_any(_normalize(text),["強行","强行","拽","掙脫","挣脱","用力","拉扯"]):
            result["contact_check"]=_roll_check(state,"dexterity",10+state.vigilance//25,"social:contact")
        speech = (action.speech or "").strip().strip('「」“”')
        if speech:
            result["spoken_text"] = speech
            state.conversation_history.append({"speaker":"player","text":speech,"day":state.day,"slot":state.slot.value,"room":state.player_room})
            state.conversation_history = state.conversation_history[-30:]
            check = _social_check(state, action.model_copy(update={"text":speech}))
            if check: result["social_check"] = check
        result["time_cost_minutes"] = 5
    elif action.action == "confront":
        if not same_room_before:
            raise ValueError(f"{killer_label}不在這裡，無法當面對質。")
        spoken_confront = (action.text or f"用證據與{killer_label}對質").strip()
        state.conversation_history.append({
            "speaker": "player", "text": spoken_confront,
            "day": state.day, "slot": state.slot.value, "room": state.player_room,
        })
        state.conversation_history = state.conversation_history[-30:]
        evidence_id = _find_item_or_clue(action.target or action.text or "", state, case)
        clue = next((c for c in all_clues(state, case) if c.id == evidence_id), None) if evidence_id else None
        has_valid_clue = (
            clue is not None
            and clue.id in state.discovered_clues
            and state.clue_status.get(clue.id) in {ClueStatus.REVEALED, ClueStatus.CARRIED}
        )
        if has_valid_clue and clue is not None:
            check = _roll_check(state, "reasoning", 12, f"confront:{clue.id}", advantage=True)
            result["skill_check"] = check
            if check["outcome"] in {"success", "critical_success"}:
                state.respect = min(100, state.respect + 4)
                state.fear = min(100, state.fear + 4)
                state.suspicion = min(100, state.suspicion + 12)
                state.narrative_edge = min(3, state.narrative_edge + 1)
                topic_map = {
                    "identity": {"is_nurse", "house_is_care_facility"},
                    "method": {"is_nurse", "house_is_care_facility"},
                    "link_past_case": {"never_met_past_victims"},
                }
                relevant_topics = topic_map.get(clue.proves, set())
                active_lies = [m for m in state.structured_memories if m.kind == "lie" and m.status == "active"]
                matched_lies = [m for m in active_lies if m.topic in relevant_topics]
                target_lies = matched_lies or (active_lies[-1:] if active_lies else [])
                for mem in target_lies:
                    mem.status = "exposed"
                    if clue.id not in mem.evidence_refs:
                        mem.evidence_refs.append(clue.id)
                    mem.weight = 5
                if not target_lies:
                    _add_memory(
                        state, "confrontation", "player", f"confront_{clue.id}",
                        f"玩家出示線索 {clue.id} 當面對質並拆穿破綻。",
                        status="exposed", evidence_refs=[clue.id], weight=4,
                    )
                if clue.destroyable and state.clue_status.get(clue.id) == ClueStatus.REVEALED and clue.id not in state.exposed_clues_to_killer:
                    state.exposed_clues_to_killer.append(clue.id)
                result["message"] = f"你亮出線索（{clue.description[:28]}…）當面對質，{killer_label}的說辭出現明顯破綻，短暫陷入被動。"
            else:
                state.vigilance = min(100, state.vigilance + 5)
                state.suspicion = min(100, state.suspicion + 6)
                if clue.destroyable and state.clue_status.get(clue.id) == ClueStatus.REVEALED and clue.id not in state.exposed_clues_to_killer:
                    state.exposed_clues_to_killer.append(clue.id)
                result["message"] = f"你試圖以線索對質，但{killer_label}冷靜地轉移了話題，反而提高了對你的警覺。"
        else:
            check = _roll_check(state, "composure", 13, f"confront:bluff:{action.text or ''}", disadvantage=True)
            result["skill_check"] = check
            if check["outcome"] in {"success", "critical_success"}:
                state.suspicion = min(100, state.suspicion + 5)
                result["message"] = f"你沒有拿出實證，但穩住了氣勢；{killer_label}一時無法確認你究竟掌握了多少。"
            else:
                state.respect = max(0, state.respect - 3)
                state.vigilance = min(100, state.vigilance + 6)
                state.suspicion = min(100, state.suspicion + 6)
                result["message"] = f"你空口指責卻拿不出實證，{killer_label}看出你在虛張聲勢。"
        result["spoken_text"] = spoken_confront
        result["time_cost_minutes"] = 10

    elif action.action == "interact":
        result.update(_resolve_interaction(state, case, action, gm_decision))

    elif action.action == "escape":
        options: list[str] = []
        if "K_EXIT" in state.inventory and state.player_room in {"hall", "basement"}:
            options.append("使用備用鑰匙")
        if not state.door_locked.get("exit", True) and state.player_room in {"hall", "basement", "exit"}:
            options.append("打開的正門")
        if state.world_flags.get("study_window_escape") and state.player_room == "study":
            options.append("書房窗戶")
        if state.world_flags.get("cell_window_escape") and state.player_room == "cell":
            options.append("護理房窗戶")
        if state.world_flags.get("kitchen_backdoor_escape") and state.player_room == "kitchen":
            options.append("廚房後門")
        if state.world_flags.get("service_hatch_escape") and state.player_room == "basement":
            options.append("地下室檢修通道")
        if state.world_flags.get("rescue_arrived"):
            options.append("外部救援")
        if state.world_flags.get("killer_offered_exit"):
            options.append(f"{case.fake_identity.get('name', '對方')}提出的離開安排")
        if state.escape_chance:
            options.append("反抗後的空檔")
        if not options:
            available_materials = case.environmental_features.get(state.player_room, [])
            resource_hint = "、".join(available_materials[:5])
            extra = f"目前房間可利用的環境材料包括：{resource_hint}。" if resource_hint else ""
            raise ValueError("你還沒有打通可行的離開方式。可以使用現有物件，也可以自由組合環境材料，嘗試一條未預設的路線。" + extra)
        state.escape_pending = True
        state.escape_route = "、".join(options)
        result["message"] = f"你找到離開住宅的方法：{'、'.join(options)}。你已抵達安全區域，可以選擇是否作出最後指認。"

    elif action.action == "wait":
        result["message"] = f"你暫時按兵不動，留意房間裡的聲音與{killer_label}的動向。"

    elif action.action == "accuse":
        raise ValueError("請透過 GameEngine.accuse() 完成最後指認。")

    else:
        raise ValueError(f"不支援的玩家動作：{action.action}")

    if action.action in {"take","hide"} and action.approach=="stealth" and same_room_before:
        check=_roll_check(state,"stealth",11+state.vigilance//25,f"{action.action}:stealth:{action.target}")
        result.setdefault("resolution_details",[]).append(check)
        if check["outcome"] in {"success","critical_success"}:
            result["unnoticed"]=True
    after_same_room = state.player_room == state.killer_room
    if not after_same_room: state.social_proximity="separate"
    visible_to_killer = (same_room_before or after_same_room) and not result.get("unnoticed", False)
    # Detect broken cooperation promise if caught investigating restricted areas.
    if visible_to_killer and (
        (action.action in {"search", "unlock"} and state.player_room in {"study", "basement"})
        or (action.action == "unlock" and action.target in {"study", "basement", "exit"})
    ):
        for mem in state.structured_memories:
            if mem.kind == "promise" and mem.actor == "player" and mem.status == "active":
                mem.status = "broken"
                mem.weight = 5
                state.trust = max(0, state.trust - 8)
                state.suspicion = min(100, state.suspicion + 10)
                state.killer_authorized_doors.clear()
                _event(state, "killer", "promise_broken", f"{killer_label}撞見你違背先前的承諾，信任明顯動搖。", player=True, killer=True)
                break
    event_message = result.get("message", "行動完成。")
    details = {"action": action.action, "room_before": before_room, "room_after": state.player_room}
    if action.action == "take" and result.get("taken"):
        details["taken"] = result["taken"]
    if result.get("ordinary_call"):
        event_message = "你使用了座機。"
    if result.get("phone_dialogue"):
        details["conversation_target"]="phone"
        details["contact_name"]=state.phone_session.name
    if action.action == "hide" and visible_to_killer:
        event_message = "你收放了隨身物品。"
    if action.action == "talk" and result.get("spoken_text"):
        details["spoken_text"] = result["spoken_text"]
    if action.action in {"search", "observe"}:
        # The opponent can perceive the act of looking/searching, not the player's discovered facts.
        verb = "搜索" if action.action == "search" else "觀察"
        event_message = f"你嘗試{verb}{ROOM_DISPLAY_NAMES.get(state.player_room, state.player_room)}。"
    _event(state, "player", f"player_{action.action}", event_message, player=True, killer=visible_to_killer, details=details)
    if action.action == "social" and result.get("spoken_text"):
        _event(state, "player", "player_talk", f"你說：「{result['spoken_text']}」", player=True, killer=visible_to_killer, details={"spoken_text":result["spoken_text"]})
    result["room_after"] = state.player_room
    if result.get("sound_volume") and not after_same_room and hearing(state, case, state.player_room, state.killer_room, result["sound_volume"]) != "none":
        result["heard_text"] = "遠處傳來一聲碰撞聲，原因不明。"
        _event(state, "sound", "heard_sound", result["heard_text"], player=False, killer=True)
    result["visible_to_killer"] = (visible_to_killer or bool(result.get("heard_text"))) and not result.get("phone_dialogue",False) and not result.get("phone_contact")
    result.setdefault("time_cost_minutes", ACTION_TIME_COSTS.get(action.action, 10))
    return result


def _update_cognition(state: GameState) -> None:
    if state.cognition_stage != CognitionStage.EXPOSED:
        if state.suspicion >= 70:
            state.cognition_stage = CognitionStage.EXPOSED
        elif state.suspicion >= 40:
            state.cognition_stage = CognitionStage.SUSPICIOUS
    if state.cognition_stage == CognitionStage.EXPOSED:
        if state.world_flags.get("killer_offered_exit"):
            state.world_flags["killer_offered_exit"] = False
        if state.killer_authorized_doors:
            state.killer_authorized_doors.clear()


# --- Dialogue stat normalization (wide band, model-led) -------------------
# Real-model (API) stat proposals use a much smaller scale than the stub:
# affection often never moves and threats barely raise suspicion. But
# per-round deterministic floors made the engine, not the model, author
# the relationship. So: any stat the model actually proposes (including
# 0 or negative) is applied as proposed. The engine only (a) adds a
# +1 nudge for a clearly toned dimension the model omitted entirely,
# (b) keeps a graduated suspicion minimum for threats/accusations --
# alertness is engine domain, and being threatened cannot talk it down,
# and (c) decays gains for verbatim repeats so one line cannot be farmed.
_DIALOGUE_TONE_WORDS = {
    "empathy": ["理解你", "你也很難", "你也很难", "辛苦", "孤單", "孤单", "害怕", "謝謝你", "谢谢你", "我不怪你", "心疼", "陪你", "我在乎"],
    "respect": ["尊重", "不勉強", "不勉强", "給你空間", "给你空间", "你可以拒絕", "你可以拒绝", "界限", "邊界", "边界", "配合你的安排"],
    "bargain": ["交換", "交换", "交易", "條件", "条件", "合作", "幫你", "帮你", "幫我", "帮我", "談條件", "谈条件"],
    "flirt": ["喜歡你", "喜欢你", "好看", "迷人", "想你", "靠近你", "親你", "亲你", "抱抱", "心動", "心动"],
    "threat": ["抓你", "報警", "报警", "殺了", "杀了", "威脅", "威胁", "別逼我", "别逼我", "不會放過", "不会放过", "付出代價", "付出代价"],
    "accusation": ["警察", "警方", "凶手", "兇手", "舊案", "旧案", "林知夏", "周聞", "周闻", "證據", "证据", "自白", "承認", "承认", "就是你"],
    "escort": ["帶我離開", "带我离开", "帶我出去", "带我出去", "送我出去", "讓我走", "让我走", "離開這裡", "离开这里", "放我走", "帶我走", "带我走"],
}
# Nudges apply only to stats the model omitted; a proposed 0/negative
# is the model's call and stands.
_DIALOGUE_STAT_NUDGES = {
    "empathy": {"trust": 1, "affection": 1},
    "respect": {"respect": 1},
    "bargain": {"trust": 1},
    "flirt": {"affection": 1},
}
# Release is the model's decision (world_proposal killer_offered_exit).
# The score is surfaced to the model as context once it passes
# SOCIAL_RELEASE_HINT_SCORE; the engine only auto-offers at the much
# higher fallback, when refusing would contradict the established state.
SOCIAL_RELEASE_HINT_SCORE = 55
SOCIAL_RELEASE_FALLBACK_SCORE = 65


def _suspicion_gradient(tones: set[str], prior_hostile_turns: int) -> int:
    """Graduated suspicion minimum: accusation < threat < both, rising
    slightly with repeated hostility, capped per round."""
    if tones >= {"threat", "accusation"}:
        base = 8
    elif "threat" in tones:
        base = 6
    elif "accusation" in tones:
        base = 4
    else:
        return 0
    return min(10, base + min(2, prior_hostile_turns))


def _dialogue_tones(text: str, approach: str = "auto") -> set[str]:
    normalized = _normalize(text)
    # Promises not to report/pursue are negotiation, not threats.
    for negated in ["不报警", "不会报警", "不報警", "不會報警", "不追究", "不抓你", "不会抓你"]:
        normalized = normalized.replace(_normalize(negated), "")
    tones = {tone for tone, words in _DIALOGUE_TONE_WORDS.items() if _contains_any(normalized, words)}
    approach_tones = {"empathy": "empathy", "empathize": "empathy", "respect": "respect",
                      "boundary": "respect", "bargain": "bargain", "negotiate": "bargain",
                      "flirt": "flirt", "playful": "flirt", "threat": "threat", "pressure": "threat"}
    if approach in approach_tones:
        tones.add(approach_tones[approach])
    # A direct accusation/threat in the same breath is not empathy farming.
    if tones & {"threat", "accusation"}:
        tones -= {"empathy", "flirt"}
    return tones


def social_release_score(state: GameState) -> float:
    return state.trust + state.respect + state.affection * 0.25 - state.suspicion * 0.7 - state.fear * 0.4


def _add_memory(
    state: GameState,
    kind: str,
    actor: str,
    topic: str,
    summary: str,
    *,
    status: str = "active",
    evidence_refs: list[str] | None = None,
    weight: int = 2,
) -> MemoryEntry:
    for existing in state.structured_memories:
        if existing.kind == kind and existing.actor == actor and existing.topic == topic:
            existing.summary = summary
            existing.status = status  # type: ignore[assignment]
            existing.weight = max(existing.weight, weight)
            if evidence_refs:
                for ref in evidence_refs:
                    if ref not in existing.evidence_refs:
                        existing.evidence_refs.append(ref)
            return existing
    entry = MemoryEntry(
        kind=kind,  # type: ignore[arg-type]
        actor=actor,  # type: ignore[arg-type]
        topic=topic,
        summary=summary,
        day=state.day,
        slot=state.slot,
        status=status,  # type: ignore[arg-type]
        evidence_refs=list(evidence_refs or []),
        weight=weight,
    )
    state.structured_memories.append(entry)
    state.structured_memories = state.structured_memories[-30:]
    return entry


def _record_claim(state: GameState, case: CaseData, text: str, tags: list[str]) -> None:
    statuses = [case.truth.claim_truth[tag] for tag in tags if tag in case.truth.claim_truth]
    if statuses and all(statuses):
        truth_status = TruthStatus.TRUE
    elif statuses and not any(statuses):
        truth_status = TruthStatus.FALSE
    else:
        truth_status = TruthStatus.UNVERIFIED
    refs = [tag for tag in tags if tag in case.truth.claim_truth]
    state.claims.append(ClaimRecord(day=state.day, slot=state.slot, text=text, tags=tags,
                                    truth_status=truth_status, truth_refs=refs))
    if truth_status == TruthStatus.FALSE and refs:
        _add_memory(state, "lie", "killer", refs[0], f"沈遠曾聲稱：{text[:60]}", status="active", weight=3)


_ARBITER_PIVOT_FALLBACKS = {
    "deny_exit": "{name}話說到一半忽然停住，眼神沉了下來，終究沒有把門打開。",
    "grant_exit": "{name}沉默了片刻，像是權衡完了利弊，神色微鬆，示意可以安排你離開。",
    "warn_conflict": "{name}的語氣徹底冷了下來，手指緩緩收緊，顯然已經逼近最後的耐心底線。",
    "attempt_kill": "{name}不再掩飾眼神裡的寒意，身形驟然逼近。",
    "unlock_door": "{name}短暫權衡後拿出鑰匙，轉開了門鎖。",
    "grant_item": "{name}略作猶豫，還是把東西交到了你手上。",
    "deny_destroy": "{name}在證物旁停頓了一下，最終沒有動手處理。",
}


def _emit_arbiter_pivot(
    state: GameState,
    persona: Persona,
    action_kind: str,
    override_narration: str,
    same_room: bool,
) -> str:
    """Emit a bidirectional narrative pivot visible to both player and killer history."""
    text = (override_narration or "").strip() or _ARBITER_PIVOT_FALLBACKS.get(
        action_kind, f"{persona.display_name}的神色忽然一變，改變了原本的打算。"
    ).format(name=persona.display_name)
    _event(state, "killer", "arbiter_narration_pivot", text, player=same_room, killer=True, details={"action_kind": action_kind})
    if same_room:
        state.conversation_history.append({
            "speaker": "killer",
            "text": f"[行動轉折] {text}",
            "day": state.day,
            "slot": state.slot.value,
            "room": state.killer_room,
        })
        state.conversation_history = state.conversation_history[-30:]
    return text


def _execute_attempt_kill(state: GameState, case: CaseData, persona: Persona) -> str:
    # Direct conflict immediately revokes any earlier exit offer or door authorization.
    if state.world_flags.get("killer_offered_exit"):
        state.world_flags["killer_offered_exit"] = False
    if state.killer_authorized_doors:
        state.killer_authorized_doors.clear()
    defense = next((x for x in state.inventory if any(i.id == x and i.item_type == "defense" for i in all_items(state, case))), None)
    if defense:
        state.inventory.remove(defense)
        state.carried_storage.pop(defense, None)
        state.escape_chance = True
        state.player_room = "hall"
        message = f"{persona.display_name}突然逼近。你用手邊的物品爭取到一次反抗與逃跑機會，趁隙退到了走廊。"
    else:
        state.status = GameStatus.DEAD
        state.ending_reason = "killer_attempted_kill"
        message = f"{persona.display_name}終於不再掩飾自己的意圖。這局遊戲以死亡結局結束。"
    _event(state, "killer", "attempt_kill", message, player=True, killer=True)
    return message


def apply_killer_output(
    state: GameState,
    case: CaseData,
    persona: Persona,
    output: KillerOutput,
    player_action: PlayerAction | None = None,
    arbiter_decision: ArbiterDecision | None = None,
) -> list[dict[str, Any]]:
    rejected: list[dict[str, Any]] = []
    same_room = state.killer_room == state.player_room

    spoken = set()
    previous_expression = (state.npc_mood,state.npc_displayed_mood,state.npc_attention,state.observed_actor.get("behavior",""))
    if output.displayed_mood is not None:
        state.npc_displayed_mood = output.displayed_mood
    elif output.mood is not None:
        state.npc_displayed_mood = output.mood
    if output.mood is not None and output.mood != state.npc_mood:
        state.observed_actor.pop("impression", None)
        state.npc_mood = output.mood
    if output.attention is not None and output.attention != state.npc_attention:
        state.observed_actor.pop("impression", None)
        state.npc_attention = output.attention
    if output.visible_behavior and same_room:
        behavior = output.visible_behavior.strip().replace("她","你")
        # World-state claims belong to validated tools, never cosmetic prose.
        from .world import registry
        names=[a for r in registry(case,state).values() if r["room"]==state.killer_room for a in [r["name"],*r["aliases"]] if len(a)>=2]+[i.name for i in all_items(state, case)]
        mutates=any(_normalize(n) in _normalize(behavior) for n in names) and _contains_any(_normalize(behavior),["挪","搬","移動","移开","移開","拿起","放下","打開","關上","翻動","翻开","翻開","推開","清理","收起","藏起","放回","整理"])
        if mutates:
            rejected.append({"source":"killer_behavior","reason":"物件變更只能由工具產生"})
            behavior=""
        if behavior and behavior != state.observed_actor.get("behavior"):
            state.observed_actor["behavior"] = behavior
            _event(state, "killer", "killer_behavior", behavior, player=True, killer=True)
    if previous_expression != (state.npc_mood,state.npc_displayed_mood,state.npc_attention,state.observed_actor.get("behavior","")):
        state.npc_behavior_revision += 1
        state.observed_actor.pop("impression",None)
    if player_action and player_action.action == "social" and player_action.approach != "conflict" and same_room:
        state.npc_behavior_revision += 1
        state.observed_actor.pop("impression",None)
        contact_text=_normalize(player_action.text or "")
        releasing=_contains_any(contact_text,["放開","鬆開","退開","拉開距離","推開","掙脫"])
        touching=_contains_any(contact_text,["貼","抱","握","抓","拽","摸","碰","牽","拉","拍肩","勾","捏","挽"])
        if releasing and output.contact_response=="accept": state.social_proximity="separate"
        elif output.contact_response=="accept": state.social_proximity="contact" if touching else "near"
        elif output.contact_response in {"avoid","refuse"}: state.social_proximity="separate"
        response = {"accept":"沒有避開你的接近。","avoid":"側身避開你的接近。","refuse":"制止了你的接觸嘗試。","neutral":"沒有明確接受你的接觸嘗試。"}[output.contact_response]
        if output.contact_response=="accept" and releasing: response="讓你拉開了距離。"
        elif output.contact_response=="accept" and touching: response="接受了你的接觸。"

        _event(state,"killer","killer_contact",persona.display_name+response,player=True,killer=True)
    if output.speech:
        if same_room:
            spoken.add(_normalize(output.speech).strip("。！？!?「」“”"))
            _record_claim(state, case, output.speech, output.claim_tags)
            state.conversation_history.append({"speaker": "killer", "text": output.speech, "day": state.day,
                                               "slot": state.slot.value, "room": state.killer_room})
            state.conversation_history = state.conversation_history[-30:]
            _event(state, "killer", "killer_speech", output.speech, player=True, killer=True)
        else:
            spoken.add(_normalize(output.speech).strip("。！？!?「」“”"))
            heard = hearing(state, case, state.killer_room, state.player_room, output.speech_volume)
            if heard != "none":
                _event(state, "sound", "heard_sound", f"遠處傳來聲音：「{output.speech}」" if heard == "clear" else "遠處傳來模糊的人聲。", player=True, killer=False)

    pending_calls = list(output.actions)
    if output.plan_update is not None:
        pending_calls.append(KillerToolCall(tool="update_plan", args={"plan": [x.model_dump(mode="json") for x in output.plan_update]}))

    fixture_calls = 0
    for call in pending_calls:
        same_room = state.killer_room == state.player_room
        tool = call.tool
        args = call.args
        accepted = False
        reason = ""
        message = ""

        if tool == "speak":
            text = str(args.get("text", "")).strip()
            same_room = state.killer_room == state.player_room
            normalized = _normalize(text).strip("。！？!?「」“”")
            if normalized in spoken:
                rejected.append({"tool": "speak", "reason": "同一回應的重複台詞已忽略"})
                continue
            if same_room and text:
                spoken.add(normalized)
                _record_claim(state, case, text, list(args.get("claim_tags", [])))
                state.conversation_history.append({"speaker": "killer", "text": text, "day": state.day,
                                                   "slot": state.slot.value, "room": state.killer_room})
                state.conversation_history = state.conversation_history[-30:]
                message = text
                accepted = True
                _event(state, "killer", "killer_speech", message, player=True, killer=True)
            elif text:
                spoken.add(normalized)
                heard = hearing(state, case, state.killer_room, state.player_room, str(args.get("volume","normal")))
                if heard != "none":
                    _event(state, "sound", "heard_sound", f"遠處傳來聲音：「{text}」" if heard == "clear" else "遠處傳來模糊的人聲。", player=True, killer=False)
                accepted = True
                message = "發出聲音。"
            else: reason = "發言內容為空。"

        elif tool == "move":
            target = str(args.get("room", ""))
            if target in case.map.rooms.get(state.killer_room, []) and not state.door_locked.get(target, False):
                old_room = state.killer_room
                state.killer_room = target
                if target != state.player_room and hearing(state, case, target, state.player_room, "normal") != "none":
                    _event(state, "sound", "heard_sound", "遠處傳來幾聲腳步。", player=True, killer=False)
                if old_room != state.player_room and target == state.player_room:
                    state.observed_actor = {}
                    _event(state, "system", "encounter", f"{persona.display_name}走進你的所在區域。後續行動需要重新確認。", player=True, killer=True)
                message = f"{case.fake_identity.get('name', '對方')}移動到了 {target}。"
                accepted = True
            else:
                reason = "凶手只能移動到相鄰且未上鎖的房間。"

        elif tool in {"lock", "unlock"}:
            door = str(args.get("door", ""))
            owns_key = any(item_id in persona.killer_keys and any(x.id == item_id and door in x.opens for x in all_items(state, case)) for item_id in persona.killer_keys)
            if door not in state.door_locked:
                reason = "目標門不存在或不需要鎖。"
            elif door != state.killer_room and door not in case.map.rooms.get(state.killer_room,[]):
                reason = "必須站在門旁才能操作。範圍外不可操作。"
            elif not owns_key:
                reason = "凶手沒有這扇門的鑰匙。"
            elif tool == "lock" and state.door_locked[door]:
                reason = "門已經上鎖。"
            elif tool == "unlock" and not state.door_locked[door]:
                reason = "門已經打開。"
            elif tool == "lock" and state.player_room == door:
                reason = "主角仍在房間內，規則禁止直接將其鎖在房間裡。"
            else:
                state.door_locked[door] = tool == "lock"
                message = f"{case.fake_identity.get('name', '對方')}{'鎖上' if tool == 'lock' else '打開'}了 {door} 的門。"
                accepted = True

        elif tool == "interact" or (tool == "inspect" and str(args.get("target","player"))!="player"):
            from .schema import GMDecision
            try:
                target=str(args.get("target",""))
                from .world import current as fixture_state
                operation="inspect" if tool=="inspect" else args.get("operation","handle")
                f=fixture_state(state,target)
                if player_action is not None and player_action.action in {"talk","social"}:
                    raise ValueError("社交回應不執行例行物件操作；另有實際行動時再處理。")
                if fixture_calls >= 1: raise ValueError("每次自主行動最多一項物件操作。")
                if operation=="inspect" and (state.npc_fixture_knowledge.get(target)==f.version or any(x.get("accepted") and x.get("day")==state.day and x.get("slot")==state.slot.value and x.get("args",{}).get("target")==target and x.get("args",{}).get("_observed_version")==f.version for x in state.killer_action_log)):
                    raise ValueError("已確認的物件狀態沒有變化，不重複檢視。")
                if operation in {"open","close","restore"} and f.condition=={"open":"open","close":"closed","restore":"original"}[operation]:
                    raise ValueError("物件已處於該狀態。")
                if any(x.get("accepted") and x.get("day")==state.day and x.get("slot")==state.slot.value and x.get("args",{}).get("target")==target and x.get("args",{}).get("operation")==operation for x in state.killer_action_log) and operation!="inspect":
                    raise ValueError("同時段已完成相同的物件操作。")
                fixture_calls+=1
                if operation=="inspect": args={**args,"_observed_version":f.version}
                if tool=="inspect":
                    decision=GMDecision(status="ready",target=target,operation="inspect")
                else:
                    decision=GMDecision.model_validate({"status":"ready","target":target,"operation":args.get("operation","handle"),"requires_check":bool(args.get("requires_check",False))})
                result=execute_fixture(state,case,decision,"killer")
                message=result["message"];accepted=True
            except (ValueError,TypeError) as exc: reason=str(exc)
        elif tool == "inspect":
            target = str(args.get("target", "player"))
            if not same_room:
                reason = "凶手必須與主角同處一室才能檢查。"
            else:
                hidden = []
                carried_police = [x for x in state.inventory if any(i.id == x and i.item_type == "police" for i in all_items(state, case))]
                hidden_police = [x for x in hidden if any(i.id == x and i.item_type == "police" for i in all_items(state, case))]
                rng = random.Random(state.seed * 9187 + state.elapsed_minutes * 97 + len(state.killer_action_log))
                roll = rng.randint(1,20)
                modifier = state.vigilance // 25
                dc = 10 + state.player_skills.get("stealth", 0) + (4 if carried_police and all(state.carried_storage.get(i)=="concealed" for i in carried_police) else 0)
                detected = bool(carried_police or hidden_police) and (roll == 20 or (roll != 1 and roll + modifier >= dc))
                check = {"skill":"npc_inspection","natural_roll":roll,"modifier":modifier,"total":roll+modifier,"difficulty":dc,"outcome":"success" if detected else "failure","detected":detected,"day":state.day,"slot":state.slot.value}
                state.skill_checks.append(check)
                _event(state,"system","npc_skill_check","NPC 檢查判定",player=False,killer=False,details=check)
                if detected:
                    state.suspicion = min(100, state.suspicion + 15)
                    state.vigilance = min(100, state.vigilance + 5)
                    message = f"{persona.display_name}檢查時發現了與警方有關的物品，但仍須判斷其來源。"
                else:
                    message = f"{persona.display_name}檢查了{target}，沒有發現足以確認身份的物品。"
                accepted = True

        elif tool in {"take_item","drop_item","give_item"}:
            target=str(args.get("item_id",""))
            item=next((i for i in all_items(state, case) if i.id==target),None)
            if item is None or not item.portable:
                reason="物品不存在或無法攜帶。"
            elif tool=="take_item":
                if target not in state.npc_known_items or state.item_locations.get(target)!=state.killer_room:
                    reason="NPC 尚未找到該物品，或物品不在目前房間。"
                else:
                    state.npc_inventory.append(target);state.item_locations.pop(target,None);state.item_placements.pop(target,None)
                    for hidden in state.hidden_items.values():
                        if target in hidden: hidden.remove(target)
                    message=f"{persona.display_name}拿起了{item.name}。";accepted=True
            elif target not in state.npc_inventory:
                reason="NPC 未持有該物品。"
            elif tool=="give_item" and not same_room:
                reason="必須與玩家同處一室才能交付。"
            else:
                state.npc_inventory.remove(target)
                if tool=="give_item":
                    if target not in state.inventory: state.inventory.append(target)
                    state.carried_storage[target]="hand"
                    message=f"{persona.display_name}將{item.name}交給你。"
                else:
                    state.item_locations[target]=state.killer_room
                    if same_room and target not in state.discovered_items: state.discovered_items.append(target)
                    message=f"{persona.display_name}放下了{item.name}。"
                accepted=True

        elif tool == "destroy_evidence":
            clue_id = str(args.get("clue_id", ""))
            clue = next((x for x in case.clues if x.id == clue_id), None)
            day_key = str(state.day)
            used = state.destroy_count_by_day.get(day_key, 0)
            if used >= 1:
                reason = "凶手每天最多銷毀一條線索。"
            elif clue is None or not clue.destroyable:
                reason = "該線索不存在或不可銷毀。"
            elif state.dropped_clue_locations.get(clue_id,clue.room) != state.killer_room:
                reason = "證據不在目前房間，不能隔空銷毀。"
            elif state.clue_status.get(clue_id) in {ClueStatus.CARRIED, ClueStatus.DESTROYED}:
                reason = "線索已被主角帶走或已被銷毀。"
            elif arbiter_decision is not None and (not arbiter_decision.approved or arbiter_decision.override_action == "deny_destroy"):
                reason = f"規則裁判 AI 駁回銷毀證據：{arbiter_decision.reason or '目前缺乏合理銷毀動機。'}"
                _emit_arbiter_pivot(state, persona, "deny_destroy", arbiter_decision.override_narration, same_room)
            else:
                state.clue_status[clue_id] = ClueStatus.DESTROYED
                state.destroy_count_by_day[day_key] = used + 1
                spawn_forensic_trace(state, case, clue)
                message = f"{persona.display_name}在主角不注意時處理掉了線索 {clue_id}。"
                accepted = True
                _event(state, "killer", "offscreen_destroy_evidence", message, player=False, killer=True, details={"clue_id": clue_id})

        elif tool == "update_plan":
            key = f"{state.day}:{state.slot.value}"
            used = state.plan_updates_by_slot.get(key, 0)
            plan_data = args.get("plan")
            if used >= 1:
                reason = "每個時段最多修改一次計畫。"
            elif not isinstance(plan_data, list):
                reason = "plan 必須是列表。"
            else:
                try:
                    from .schema import PlanItem
                    proposed=[PlanItem.model_validate(x).model_copy(update={"status":"pending"}) for x in plan_data]
                    completed=[p for p in state.daily_plan if p.status=="completed"]
                    deferred=[p for p in state.daily_plan if p.status=="deferred"]
                    remaining_slots=[Slot.MORNING,Slot.AFTERNOON,Slot.EVENING]
                    remaining_slots=remaining_slots[remaining_slots.index(state.slot):]
                    state.daily_plan=completed+deferred+[p for p in proposed if p.slot in remaining_slots and not any(x.slot==p.slot and x.intended_action==p.intended_action and x.planned_target==p.planned_target for x in completed)]
                    state.plan_updates_by_slot[key] = used + 1
                    message = f"{persona.display_name}調整了當日計畫。"
                    accepted = True
                except Exception as exc:
                    reason = f"新計畫格式錯誤：{exc}"

        elif tool == "attempt_kill":
            if not same_room:
                reason = "凶手必須與主角處於同一房間，才能發動直接衝突。"
            elif state.cognition_stage != CognitionStage.EXPOSED:
                reason = "認知階段尚未達到識破。"
            elif not kill_gate_open(state, persona):
                reason = "懷疑與劇情壓力尚未達到直接衝突的門檻。"
            elif arbiter_decision is not None and (not arbiter_decision.approved or arbiter_decision.override_action == "warn_conflict"):
                reason = f"規則裁判 AI 駁回直接動手：{arbiter_decision.reason or '時機尚未成熟，先降級為警告。'}"
                state.conflict_warning_count += 1
                _emit_arbiter_pivot(state, persona, "warn_conflict", arbiter_decision.override_narration, same_room)
                _event(
                    state, "killer", "conflict_warning",
                    f"{persona.display_name}的神色驟然轉冷，似乎在壓抑動手的衝動。",
                    player=False, killer=True, details={"arbiter_reason": arbiter_decision.reason},
                )
            else:
                message = _execute_attempt_kill(state, case, persona)
                accepted = True

        if accepted:
            state.killer_action_log.append({"day": state.day, "slot": state.slot.value, "tool": tool, "args": args, "accepted": True, "message": message})
            if message and tool not in {"destroy_evidence", "attempt_kill", "speak"}:
                private = tool=="update_plan" or tool=="inspect"
                _event(state, "killer", f"killer_{tool}", message, player=not private and (same_room or state.killer_room == state.player_room), killer=True)
                if tool=="inspect" and same_room:
                    _event(state,"killer","killer_inspect_visible",f"{persona.display_name}仔細查看了"+("你。" if args.get("target","player")=="player" else "身旁的物品。"),player=True,killer=False)
            for task in state.daily_plan:
                actual_target=str(args.get("target") or args.get("clue_id") or args.get("room") or args.get("item_id") or args.get("door") or "")
                if task.slot==state.slot and task.status=="pending" and task.intended_action==tool and (not task.planned_target or task.planned_target==actual_target):
                    task.status="completed"
        else:
            item = {"tool": tool, "args": args, "reason": reason}
            rejected.append(item)
            state.rejected_proposals.append(item)
            state.killer_action_log.append({"day": state.day, "slot": state.slot.value, "tool": tool, "args": args, "accepted": False, "reason": reason})

    # LLM-led dialogue adjudication (AI Dungeon / DND GM philosophy):
    # The rules engine defines criteria in the prompt, clamps bounds, and
    # decays verbatim-repeat farming, while the model itself judges whether
    # a player utterance is threatening, accusatory, or cooperative in context.
    # No keyword scanning overrides the model's stat proposals.
    social_action = player_action is not None and player_action.action in {"talk", "social"}
    dialogue_tones: set[str] = set()
    repeat_count = 0
    suspicion_minimum = 0
    assessment = output.dialogue_assessment
    if social_action and player_action is not None:
        spoken_text = player_action.speech or player_action.text or ""
        norm_promise = _normalize(spoken_text)
        negated_promise = _contains_any(norm_promise, ["不会配合", "不配合", "没答应", "不会答应", "不答应", "不保证", "没保证"])
        if not negated_promise and _contains_any(norm_promise, ["不报警", "不会报警", "不追究", "配合你的安排", "答应你", "我保证"]):
            _add_memory(state, "promise", "player", "cooperation_promise", f"玩家承諾：{spoken_text[:60]}", status="active", weight=3)
        dialogue_tones = _dialogue_tones(spoken_text, player_action.approach)
        normalized_spoken = _normalize(spoken_text)
        for turn in state.conversation_history:
            if turn.get("speaker") != "player":
                continue
            if normalized_spoken and _normalize(turn.get("text")) == normalized_spoken:
                repeat_count += 1
        repeat_count = max(0, repeat_count - 1)  # current line is recorded
        # Consistency guardrail driven strictly by the LLM's own dialogue_assessment
        # (never by hardcoded keyword matching on player text).
        if assessment == "threatening":
            suspicion_minimum = 4
        elif assessment == "accusatory":
            suspicion_minimum = 3
        proposed_stats = {proposal.stat for proposal in output.stat_proposals}
        if suspicion_minimum and "suspicion" not in proposed_stats:
            output.stat_proposals.append(StatProposal(
                stat="suspicion", delta=suspicion_minimum,
                reason=f"模型判定對話為 {assessment}（一致性補齊）"))

    applied_by_axis = {}
    for proposal in output.stat_proposals:
        if proposal.stat in applied_by_axis:
            rejected.append({"stat": proposal.stat, "reason": "單次回應每項數值只能提出一次變動"})
            continue
        applied_by_axis[proposal.stat] = True
        limit = RELATIONSHIP_LIMITS[proposal.stat]
        delta = max(-limit, min(limit, proposal.delta))
        if proposal.stat == "suspicion" and delta < suspicion_minimum:
            # Only suspicion keeps an engine minimum, and it is graduated
            # by hostility; relationship stats are the model's call.
            delta = suspicion_minimum
        if repeat_count and delta > 0 and proposal.stat in {"affection", "trust", "respect"}:
            # Verbatim repeats decay fast: 1st repeat halved, then ~zero.
            delta = delta // (repeat_count + 1)
        if proposal.stat in {"affection", "trust", "respect"} and delta > 0 and not social_action:
            rejected.append({"stat": proposal.stat, "delta": proposal.delta, "reason": "正向關係變化需要有可觀察的社交互動作為依據。"})
            continue
        low, high = STAT_RANGES[proposal.stat]
        current = getattr(state, proposal.stat)
        multiplier = persona.stat_multipliers.get(proposal.stat, 1.0)
        applied = round(delta * multiplier)
        new_value = max(low, min(high, current + applied))
        setattr(state, proposal.stat, new_value)
        if new_value != current:
            if same_room:
                state.npc_behavior_revision += 1
                state.observed_actor.pop("impression",None)
            state.relationship_history.append({
                "day": state.day,
                "slot": state.slot.value,
                "axis": proposal.stat,
                "delta": new_value - current,
                "reason": proposal.reason,
                "trigger": player_action.action if player_action else "scheduled_action",
            })
            state.relationship_history = state.relationship_history[-100:]

    same_room = state.killer_room == state.player_room
    if not same_room: state.social_proximity="separate"
    allowed_world_flags = {"killer_offered_exit", "killer_shared_secret", "killer_made_promise"}
    for proposal in output.world_proposals:
        if proposal.flag not in allowed_world_flags:
            rejected.append({"flag": proposal.flag, "reason": "凶手不能直接改寫這項世界狀態。"})
            continue
        if proposal.flag == "killer_offered_exit" and not same_room:
            rejected.append({"flag": proposal.flag, "reason": f"{persona.display_name}不在場，不能當面提出帶你離開。"})
            continue
        if (
            proposal.flag == "killer_offered_exit"
            and proposal.value
            and arbiter_decision is not None
            and (not arbiter_decision.approved or arbiter_decision.override_action == "deny_exit")
        ):
            reason = f"規則裁判 AI 駁回放行提議：{arbiter_decision.reason or '與當前心理狀態或局勢不符。'}"
            rejected.append({"flag": proposal.flag, "reason": reason})
            state.rejected_proposals.append({"flag": proposal.flag, "reason": reason})
            _emit_arbiter_pivot(state, persona, "deny_exit", arbiter_decision.override_narration, same_room)
            continue
        if proposal.flag == "killer_offered_exit" and proposal.value and (state.status != GameStatus.ONGOING or state.escape_chance):
            # Hard physical mutual exclusion: cannot grant exit on the same turn as direct conflict.
            rejected.append({"flag": proposal.flag, "reason": "同回合已爆發直接衝突，禁止同時放行。"})
            continue
        state.world_flags[proposal.flag] = proposal.value
        if proposal.flag == "killer_made_promise" and proposal.value:
            _add_memory(state, "promise", "killer", "killer_promise", proposal.reason or f"{persona.display_name}作出了一項承諾。", weight=3)
        elif proposal.flag == "killer_shared_secret" and proposal.value:
            _add_memory(state, "secret", "killer", "killer_secret", proposal.reason or f"{persona.display_name}透露了一項隱私。", weight=4)
        _event(state, "killer", "world_proposal_accepted", proposal.reason or f"{persona.display_name}改變了局勢：{proposal.flag}",
               player=same_room, killer=True, details={"flag": proposal.flag, "value": proposal.value})

    conflict_occurred = state.status != GameStatus.ONGOING or state.escape_chance
    if (
        not conflict_occurred
        and arbiter_decision is not None
        and arbiter_decision.override_action == "grant_exit"
        and same_room
        and not state.world_flags.get("killer_offered_exit")
        and state.cognition_stage != CognitionStage.EXPOSED
    ):
        state.world_flags["killer_offered_exit"] = True
        _emit_arbiter_pivot(state, persona, "grant_exit", arbiter_decision.override_narration, same_room)
        _event(
            state, "killer", "world_proposal_accepted",
            f"{persona.display_name}權衡利弊後，決定暫時安排你離開。",
            player=False, killer=True, details={"flag": "killer_offered_exit", "value": True, "source": "gm_arbiter", "arbiter_reason": arbiter_decision.reason},
        )
    elif (
        not conflict_occurred
        and arbiter_decision is not None
        and arbiter_decision.override_action == "unlock_door"
        and same_room
        and arbiter_decision.target_id
    ):
        door = arbiter_decision.target_id
        owns_key = any(
            item.id in persona.killer_keys and door in item.opens
            for item in all_items(state, case)
        )
        from .consequence import reachable
        if door in state.door_locked and state.door_locked[door] and owns_key and reachable(state,case,door):
            state.door_locked[door] = False
            state.killer_authorized_doors[door] = state.day
            _emit_arbiter_pivot(state, persona, "unlock_door", arbiter_decision.override_narration, same_room)
            _event(
                state, "killer", "killer_unlock",
                f"{persona.display_name}在權衡你的條件後，打開了通往{ROOM_DISPLAY_NAMES.get(door, door)}的門。",
                player=False, killer=True, details={"door": door, "source": "gm_arbiter", "reason": arbiter_decision.reason},
            )
        else:
            rejected.append({"source": "gm_arbiter", "action": "unlock_door", "target": door, "reason": "物理邊界校驗未通過：門不存在、已開或兇手無對應鑰匙。"})
    elif (
        not conflict_occurred
        and arbiter_decision is not None
        and arbiter_decision.override_action == "grant_item"
        and same_room
        and arbiter_decision.target_id
    ):
        item_id = arbiter_decision.target_id
        item = next((i for i in all_items(state, case) if i.id == item_id), None)
        # Never allow granting the final exit key via creative_gambit (use grant_exit instead).
        can_transfer = (
            item is not None
            and item.portable
            and item_id != "K_EXIT"
            and (item_id in state.npc_inventory or item_id in persona.killer_keys)
        )
        if can_transfer and item is not None and item_id not in state.inventory:
            if item_id in state.npc_inventory:
                state.npc_inventory.remove(item_id)
            state.item_locations.pop(item_id, None)
            state.item_placements.pop(item_id, None)
            if item_id in state.discovered_items:
                state.discovered_items.remove(item_id)
            for hidden_list in state.hidden_items.values():
                if item_id in hidden_list:
                    hidden_list.remove(item_id)
            state.inventory.append(item_id)
            state.carried_storage[item_id] = "hand"
            _emit_arbiter_pivot(state, persona, "grant_item", arbiter_decision.override_narration, same_room)
            _event(
                state, "killer", "killer_give_item",
                f"{persona.display_name}在這次交涉後，將{item.name}交到了你手上。",
                player=False, killer=True, details={"item_id": item_id, "source": "gm_arbiter", "reason": arbiter_decision.reason},
            )
        else:
            rejected.append({"source": "gm_arbiter", "action": "grant_item", "target": item_id, "reason": "物理邊界校驗未通過：兇手未持有該可移交物品、屬於終局出口鑰匙或玩家已持有。"})
    elif (
        arbiter_decision is None
        and social_action and "escort" in dialogue_tones and same_room
        and not state.world_flags.get("killer_offered_exit")
        and state.cognition_stage != CognitionStage.EXPOSED
        and state.suspicion < 40
        and social_release_score(state) >= SOCIAL_RELEASE_FALLBACK_SCORE
    ):
        state.world_flags["killer_offered_exit"] = True
        _event(state, "killer", "world_proposal_accepted",
               f"{persona.display_name}判斷暫時放你離開更符合維持局勢的利益。",
               player=True, killer=True, details={"flag": "killer_offered_exit", "value": True})

    # Optional small arbiter stat adjustments (clamped to -3..+3) for strong
    # unspoken emotional shifts visible in killer_output.thought.
    if arbiter_decision is not None and arbiter_decision.suggested_stat_adjustments:
        for adj in arbiter_decision.suggested_stat_adjustments[:2]:
            if adj.stat in applied_by_axis or adj.stat not in STAT_RANGES:
                continue
            delta = max(-3, min(3, adj.delta))
            if delta == 0:
                continue
            low, high = STAT_RANGES[adj.stat]
            cur = getattr(state, adj.stat)
            new_val = max(low, min(high, cur + delta))
            setattr(state, adj.stat, new_val)
            if new_val != cur:
                applied_by_axis[adj.stat] = True
                state.relationship_history.append({
                    "day": state.day, "slot": state.slot.value, "axis": adj.stat,
                    "delta": new_val - cur, "reason": f"裁判微調：{adj.reason}",
                    "trigger": "gm_arbiter",
                })
                state.relationship_history = state.relationship_history[-100:]

    _update_cognition(state)
    if state.cognition_stage == CognitionStage.EXPOSED and state.world_flags.get("killer_offered_exit"):
        state.world_flags["killer_offered_exit"] = False

    # High-tension escalation: when a GM Arbiter decision is present, follow its
    # contextual ruling (none / warn_conflict / attempt_kill). When called
    # directly without an arbiter, keep the deterministic two-stage fallback.
    if state.suspicion < 50:
        state.conflict_warning_count = 0
    elif state.status == GameStatus.ONGOING and not state.escape_chance and same_room:
        arbiter_kill_allowed = (
            (state.cognition_stage == CognitionStage.EXPOSED and kill_gate_open(state, persona))
            or (state.suspicion >= 65 and state.respect <= 15 and state.conflict_warning_count >= 1)
        )
        if arbiter_decision is not None:
            if arbiter_decision.override_action == "warn_conflict":
                state.conflict_warning_count += 1
                _emit_arbiter_pivot(state, persona, "warn_conflict", arbiter_decision.override_narration, same_room)
                _event(
                    state, "killer", "conflict_warning",
                    f"{persona.display_name}的神色徹底冷了下來，已不再掩飾敵意。若繼續逼迫而不撤離或防備，衝突隨時會爆發。",
                    player=False, killer=True, details={"arbiter_reason": arbiter_decision.reason},
                )
            elif arbiter_decision.override_action == "attempt_kill" and arbiter_kill_allowed:
                _emit_arbiter_pivot(state, persona, "attempt_kill", arbiter_decision.override_narration, same_room)
                message = _execute_attempt_kill(state, case, persona)
                state.killer_action_log.append({
                    "day": state.day, "slot": state.slot.value, "tool": "attempt_kill",
                    "args": {"source": "gm_arbiter", "reason": arbiter_decision.reason},
                    "accepted": True, "message": message,
                })
        elif (
            state.cognition_stage == CognitionStage.EXPOSED
            and kill_gate_open(state, persona)
            and (assessment in {"threatening", "accusatory"} or state.suspicion >= 90)
        ):
            state.conflict_warning_count += 1
            if state.conflict_warning_count == 1:
                _event(
                    state, "killer", "conflict_warning",
                    f"{persona.display_name}的神色徹底冷了下來，已不再掩飾敵意。若繼續逼迫而不撤離或防備，衝突隨時會爆發。",
                    player=True, killer=True,
                )
            elif state.conflict_warning_count >= 2:
                message = _execute_attempt_kill(state, case, persona)
                state.killer_action_log.append({
                    "day": state.day, "slot": state.slot.value, "tool": "attempt_kill",
                    "args": {"source": "escalation_fallback"},
                    "accepted": True, "message": message,
                })

    from .consequence import sync
    sync(state,case,persona)
    return rejected


def evidence_scores(state: GameState, case: CaseData, *, known_only: bool = False) -> dict[str, int]:
    scores = {key: 0 for key in case.conviction_points}
    for clue in all_clues(state, case):
        status = state.clue_status.get(clue.id)
        if status == ClueStatus.CARRIED or (status == ClueStatus.REVEALED and (known_only or not clue.portable)):
            scores[clue.proves] = scores.get(clue.proves, 0) + clue.score
    return scores


def evidence_requirements_met(state: GameState, case: CaseData, *, known_only: bool = False) -> tuple[bool, dict[str, int], list[str]]:
    scores = evidence_scores(state, case, known_only=known_only)
    physical_points = {
        clue.proves for clue in all_clues(state, case)
        if clue.type.value == "physical" and (state.clue_status.get(clue.id) == ClueStatus.CARRIED or (state.clue_status.get(clue.id) == ClueStatus.REVEALED and (known_only or not clue.portable)))
    }
    missing = []
    for point, threshold in case.conviction_points.items():
        if scores.get(point, 0) < threshold:
            missing.append(f"{point}: {scores.get(point, 0)}/{threshold} 分")
        if point not in physical_points:
            missing.append(f"{point}: 缺少物證")
    return not missing, scores, missing


def finalize_accusation(state: GameState, case: CaseData, accused_name: str) -> dict[str, Any]:
    name = (accused_name or "").strip()
    if not name or len(name) > 50:
        raise ValueError("請輸入有效姓名（1–50 字）。")
    if state.status != GameStatus.ONGOING or state.accused_name:
        raise ValueError("本局已結束或暫停，不能再次指認。")
    if not state.escape_pending:
        raise ValueError("你還沒有離開住宅，不能作出最後指認。")
    known = {str(case.fake_identity.get("name") or ""), *case.suspects}
    if _normalize(name) not in {_normalize(x) for x in known if x}:
        raise ValueError("請指認案件中已知的候選人物。")
    evidence_ok, scores, missing = evidence_requirements_met(state, case)
    correct = _normalize(name) == _normalize(case.truth.killer_name)
    state.accused_name = name
    state.escape_pending = False
    # Physical escape and successful prosecution are separate outcomes.
    state.status = GameStatus.ESCAPED
    if correct and evidence_ok:
        state.ending_reason = "escaped_with_evidence"
        message = "指認正確，三個定罪要點均有足夠證據。你成功離開住宅，也留下了完整指控。"
    elif correct:
        state.ending_reason = "escaped_without_full_evidence"
        message = "你成功離開住宅，也判斷出了真正的凶手；但證據鏈仍不完整，暫時不足以完成定罪。" + (" 缺少：" + "；".join(missing) if missing else "")
    else:
        state.ending_reason = "escaped_wrong_accusation"
        message = "你成功離開住宅，但最後指認錯誤。真正的凶手並不是你指認的人。"
    _event(state, "player", "final_accusation", message, player=True, killer=False,
           details={"accused": accused_name, "correct": correct, "evidence_ok": evidence_ok, "scores": scores, "missing": missing})
    return {"message": message, "scores": scores, "missing": missing, "correct": correct, "evidence_ok": evidence_ok}


def major_action_cost(action, state=None, case=None):
    if action.action in {"observe","explore","analyze","map","express","presence","hangup"}: return 0
    if action.action == "move": return int(action.approach == "stealth")
    if action.action == "search" and state is not None:
        candidate=ordinary_candidate(state.player_room,action.target or action.text)
        if candidate and action.approach!="stealth": return 0
        known=state.dynamic_items.get(action.target or "")
        if known and known.discovery_dc<=1: return 0
    if action.action == "social" and action.approach == "conflict": return 1
    if action.action == "take":
        obj = accessible_item(state, case, action.target) if state is not None and case is not None else None
        return int(bool(obj and _reach_modifier(state, obj)) or action.approach == "stealth")
    if action.action == "hide": return int(action.placement.startswith("room:") or action.approach == "stealth")
    return 1
