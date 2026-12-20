from __future__ import annotations

import random
import re
from typing import Any

from .schema import (
    CaseData,
    ClaimRecord,
    ClueStatus,
    CognitionStage,
    GameEvent,
    GameState,
    GameStatus,
    KillerOutput,
    KillerToolCall,
    Persona,
    PlayerAction,
    Slot,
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


def calculate_story_pressure(state: GameState) -> int:
    """Derive narrative pressure from elapsed campaign progress and observed risk."""
    max_days = max(1, state.time_limit_minutes // (24 * 60))
    slot_index = {Slot.MORNING: 0, Slot.AFTERNOON: 1, Slot.EVENING: 2}.get(state.slot, 0)
    day_pressure = 35 * (state.day - 1) / max(1, max_days - 1)
    slot_pressure = slot_index * 5
    risk_pressure = state.suspicion * 0.35 + state.vigilance * 0.15
    return max(0, min(100, round(day_pressure + slot_pressure + risk_pressure)))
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
    "observe": 10,
    "use_item": 8,
    "freeform": 10,
}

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
        time_limit_minutes=case.max_days * 24 * 60,
        door_locked={door: True for door in case.map.locked_doors},
        item_locations={item.id: item.room for item in case.items},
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
        {"action": "talk", "target": killer_label, "description": f"與{killer_label}自由交談、試探、談判或建立關係。"},
        {"action": "wait", "target": "", "description": "等待一段時間，觀察局勢變化。"},
    ]
    for room in case.map.rooms.get(state.player_room, []):
        if state.door_locked.get(room, False):
            actions.append({"action": "unlock", "target": room, "description": f"使用鑰匙打開通往 {room} 的門；也可嘗試其他方法。"})
        else:
            actions.append({"action": "move", "target": room, "description": f"移動到 {room}"})
    for clue in case.clues:
        if clue.room == state.player_room and state.clue_status.get(clue.id) == ClueStatus.REVEALED and clue.portable:
            actions.append({"action": "take", "target": clue.id, "description": f"收取線索 {clue.id}"})
    for item in case.items:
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
        or (state.world_flags.get("killer_offered_exit") and state.killer_room == state.player_room)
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


def _roll_check(state: GameState, skill: str, difficulty: int, label: str, *, advantage: bool = False) -> dict[str, Any]:
    modifier = int(state.player_skills.get(skill, 0))
    stable_label = sum((index + 1) * ord(char) for index, char in enumerate(label))
    roll_seed = state.seed * 1_000_003 + state.total_actions * 9_176 + state.elapsed_minutes * 37 + stable_label
    rng = random.Random(roll_seed)
    rolls = [rng.randint(1, 20), rng.randint(1, 20)] if advantage else [rng.randint(1, 20)]
    natural = max(rolls) if advantage else rolls[0]
    total = natural + modifier
    if natural == 20:
        outcome = "critical_success"
    elif natural == 1:
        outcome = "critical_failure"
    elif total >= difficulty:
        outcome = "success"
    else:
        outcome = "failure"
    check = {
        "skill": skill,
        "natural_roll": natural,
        "rolls": rolls,
        "advantage": advantage,
        "modifier": modifier,
        "total": total,
        "difficulty": difficulty,
        "outcome": outcome,
        "label": label,
        "day": state.day,
        "slot": state.slot.value,
    }
    state.skill_checks.append(check)
    _event(state, "system", "skill_check", f"{skill} 檢定：{natural} + {modifier} = {total} / DC {difficulty}（{outcome}）", player=True, killer=False, details=check)
    return check


_TRAD_TO_SIMPLIFIED = str.maketrans({
    "書": "书", "門": "门", "鎖": "锁", "鑰": "钥", "戶": "户", "後": "后", "廚": "厨",
    "線": "线", "檢": "检", "臺": "台", "號": "号", "牆": "墙", "聲": "声", "說": "说",
    "問": "问", "談": "谈", "帶": "带", "離": "离", "開": "开", "讓": "让", "謝": "谢",
    "與": "与", "這": "这", "個": "个", "為": "为", "還": "还", "發": "发", "現": "现",
    "證": "证", "據": "据", "舊": "旧", "紀": "纪", "錄": "录", "聽": "听", "觀": "观",
    "買": "买", "採": "采", "購": "购", "筆": "笔", "紙": "纸", "條": "条", "樣": "样",
    "車": "车", "間": "间", "處": "处", "點": "点", "動": "动", "時": "时", "過": "过",
    "嗎": "吗", "邊": "边", "裡": "里", "說": "说", "個": "个", "這": "这", "麼": "么",
    "無": "无", "將": "将", "從": "从", "聲": "声", "緊": "紧", "張": "张", "難": "难",
    "遠": "远", "沈": "沈", "盡": "尽", "記": "记", "憶": "忆", "應": "应", "該": "该",
    "關": "关", "係": "系", "機": "机", "構": "构", "療": "疗", "養": "养", "號": "号",
})


def _normalize(value: str | None) -> str:
    text = (value or "").strip().lower().translate(_TRAD_TO_SIMPLIFIED)
    return re.sub(r"\s+", "", text)


def _contains_any(normalized: str, words: list[str]) -> bool:
    return any(_normalize(word) and _normalize(word) in normalized for word in words)


def _room_from_text(text: str, case: CaseData) -> str | None:
    normalized = _normalize(text)
    for room in case.map.rooms:
        for alias in ROOM_ALIASES.get(room, [room]):
            if _normalize(alias) and _normalize(alias) in normalized:
                return room
    return None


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
    for clue in case.clues:
        candidates = [clue.id, *clue.aliases]
        if any(_normalize(candidate) and _normalize(candidate) in normalized for candidate in candidates):
            return clue.id
    for item in case.items:
        if item.id.lower() in normalized or _normalize(item.name) in normalized:
            return item.id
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
    for item in case.items:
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
        item.id in state.inventory and item.item_type in {"ordinary", "defense"} for item in case.items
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
        if noisy or check["outcome"] == "critical_failure":
            state.vigilance = min(100, state.vigilance + 4)
            state.suspicion = min(100, state.suspicion + 2)

    _event(state, "player", event_type, message, player=True,
           killer=(state.killer_room == state.player_room or noisy),
           details={"raw_intent": text, "resources": resources, "skill_check": check,
                    "is_escape_attempt": is_escape_attempt, "is_setup": is_setup})
    return {
        "action": "freeform",
        "message": message,
        "skill_check": check,
        "spoken_text": None,
        "visible_to_killer": state.killer_room == state.player_room or noisy,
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
        matching_key = next((item for item in case.items if item.id in state.inventory and obj.unlocks_door in item.opens), None)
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


def _resolve_search(state: GameState, case: CaseData, target_room: str | None = None) -> dict[str, Any]:
    room = target_room or state.player_room
    if room != state.player_room:
        raise ValueError("你只能搜索自己目前所在的房間。")
    prior_attempts = state.clue_search_attempts.get(room, 0)
    # Re-examining a room after a failed search grants DND-style advantage.
    check = _roll_check(state, "observation", 10, f"search:{room}:{prior_attempts}", advantage=prior_attempts > 0)
    newly_revealed: list[str] = []
    found_items: list[str] = []
    for clue in case.clues:
        if clue.room != room or state.clue_status.get(clue.id) != ClueStatus.HIDDEN:
            continue
        if check["outcome"] in {"critical_success", "success"} and check["total"] >= clue.discovery_dc:
            state.clue_status[clue.id] = ClueStatus.REVEALED
            if clue.id not in state.discovered_clues:
                state.discovered_clues.append(clue.id)
            newly_revealed.append(clue.id)
    for item in case.items:
        if state.item_locations.get(item.id) != room or item.id in state.discovered_items:
            continue
        if check["outcome"] in {"critical_success", "success"} and check["total"] >= item.discovery_dc:
            state.discovered_items.append(item.id)
            found_items.append(item.id)
    state.clue_search_attempts[room] = state.clue_search_attempts.get(room, 0) + 1
    if room not in state.searched_rooms:
        state.searched_rooms.append(room)
    result_message = f"你搜索了 {room}。"
    if newly_revealed:
        result_message += f"發現線索：{', '.join(newly_revealed)}。"
    if found_items:
        result_message += f"發現物品：{', '.join(found_items)}。"
    if not newly_revealed and not found_items:
        result_message += "暫時沒有找到新東西；你可以換一種方法，或稍後再回來檢查。"
    return {
        "action": "search",
        "message": result_message,
        "revealed_clues": newly_revealed,
        "found_items": found_items,
        "skill_check": check,
        "time_cost_minutes": ACTION_TIME_COSTS["search"],
    }


def _resolve_interaction(state: GameState, case: CaseData, action: PlayerAction) -> dict[str, Any]:
    search_text = " ".join(x for x in [action.target, action.text] if x)
    obj = _find_interactable(search_text, case, state.player_room)
    if obj is None:
        improvised = _resolve_improvised_action(state, case, action)
        if improvised is not None:
            return improvised
        raise ValueError("尚未識別出可操作的物件。你可以描述所在房間中的材料、工具、受力點和想達成的結果；若場景條件支持，系統會進行能力檢定。")
    if obj.room != state.player_room:
        raise ValueError(f"{obj.name} 位於 {obj.room}，你目前在 {state.player_room}。")
    if any(not state.world_flags.get(flag, False) for flag in obj.requires_flags):
        raise ValueError("目前還缺少進行這項操作的前置條件。")
    if not obj.repeatable and state.world_flags.get(obj.success_flag, False):
        raise ValueError(f"{obj.name} 已經處理過了。")

    skill = _infer_skill(action.text or obj.name, action.approach if action.approach != "auto" else obj.skill)
    difficulty = obj.difficulty
    bonus = 0
    if "I_PIN" in state.inventory and _contains_any(_normalize(search_text), ["撬", "別針", "金屬片", "鎖"]):
        bonus = 2
    if state.narrative_edge > 0:
        bonus += 2
        state.narrative_edge -= 1
    check = _roll_check(state, skill, difficulty - bonus, f"interact:{obj.id}:{action.text or ''}")
    success = check["outcome"] in {"success", "critical_success"}
    if success:
        state.world_flags[obj.success_flag] = True
        if obj.unlocks_door:
            state.door_locked[obj.unlocks_door] = False
        message = obj.success_message
        if obj.success_flag == "outside_contact":
            state.world_values["rescue_eta_minutes"] = state.elapsed_minutes + 90
        _event(state, "player", "world_interaction_success", message, player=True,
               killer=(state.killer_room == state.player_room), details={"object_id": obj.id, "skill_check": check})
    else:
        message = obj.failure_message
        if obj.noisy:
            state.vigilance = min(100, state.vigilance + 4)
            state.suspicion = min(100, state.suspicion + 2)
        _event(state, "player", "world_interaction_failure", message, player=True,
               killer=(state.killer_room == state.player_room), details={"object_id": obj.id, "skill_check": check})
    return {
        "action": "interact",
        "message": message,
        "skill_check": check,
        "object_id": obj.id,
        "time_cost_minutes": obj.time_cost_minutes,
        "visible_to_killer": state.killer_room == state.player_room,
    }


def resolve_player_action(state: GameState, case: CaseData, action: PlayerAction) -> dict[str, Any]:
    if state.status != GameStatus.ONGOING:
        raise ValueError("當前遊戲已結束或暫停。")
    if state.escape_pending and action.action != "accuse":
        raise ValueError("你已抵達安全區域，請先完成指認或結束本局。")

    if action.action == "freeform":
        return _resolve_freeform(state, case, action)

    before_room = state.player_room
    same_room_before = before_room == state.killer_room
    killer_label = str(case.fake_identity.get("name") or "對方")
    result: dict[str, Any] = {"action": action.action, "room_before": before_room}

    if action.action == "move":
        target = action.target or ""
        if target not in case.map.rooms.get(state.player_room, []):
            raise ValueError("目的地不是相鄰房間。你也可以描述其他移動方式，交由自由行動判定。")
        if state.door_locked.get(target, False):
            raise ValueError(f"通往 {target} 的門仍然鎖著；你可以找鑰匙，或嘗試撬鎖、拆鎖等其他方法。")
        state.player_room = target
        result["message"] = f"你移動到了 {target}。"

    elif action.action == "search":
        result.update(_resolve_search(state, case, action.target))

    elif action.action == "observe":
        check = _roll_check(state, "observation", 11, f"observe:{state.player_room}:{action.text or ''}")
        if check["outcome"] in {"success", "critical_success"}:
            if state.killer_room == state.player_room:
                result["message"] = f"你留意到{killer_label}在回答某些問題前會先確認你的表情，像是在判斷你究竟知道多少。"
                state.open_threads.append(f"{killer_label}會觀察玩家反應後再回答")
            else:
                result["message"] = f"你仔細觀察了{state.player_room}，注意到一些先前忽略的細節。"
                state.narrative_edge = min(3, state.narrative_edge + 1)
        else:
            result["message"] = "你試著觀察周圍，但目前沒有捕捉到足以確認的新細節。"
        result["skill_check"] = check
        result["time_cost_minutes"] = ACTION_TIME_COSTS["observe"]

    elif action.action == "take":
        target = action.target or ""
        clue = next((x for x in case.clues if x.id == target), None)
        item = next((x for x in case.items if x.id == target), None)
        if clue:
            if state.clue_status.get(target) != ClueStatus.REVEALED:
                raise ValueError("這條線索尚未被發現。")
            if not clue.portable:
                raise ValueError("這條線索不能帶走，但已經可以作為證據使用。")
            state.clue_status[target] = ClueStatus.CARRIED
            if target not in state.inventory:
                state.inventory.append(target)
            result["message"] = f"你收起了線索 {target}。"
        elif item:
            if state.item_locations.get(target) != state.player_room or target not in state.discovered_items:
                raise ValueError("這件物品尚未在當前房間被發現。")
            if not item.portable:
                raise ValueError("這件物品不能帶走。")
            if target not in state.inventory:
                state.inventory.append(target)
            state.item_locations.pop(target, None)
            if target in state.discovered_items:
                state.discovered_items.remove(target)
            result["message"] = f"你取得了 {item.name}。"
        else:
            raise ValueError("未知的線索或物品 ID。")
        result["taken"] = target

    elif action.action == "unlock":
        door = action.target or ""
        if door not in state.door_locked:
            raise ValueError("這扇門不需要鑰匙，或不是可操作的門。")
        if not state.door_locked[door]:
            raise ValueError("這扇門已經打開。")
        keys = [x for x in case.items if x.id in state.inventory and door in x.opens]
        if not keys:
            raise ValueError(f"你沒有能打開 {door} 的鑰匙；也可以嘗試自由行動撬鎖或尋找其他入口。")
        if door not in case.map.rooms.get(state.player_room, []):
            raise ValueError("你必須站在門的相鄰房間才能開鎖。")
        state.door_locked[door] = False
        result["message"] = f"你用 {keys[0].name} 打開了通往 {door} 的門。"

    elif action.action == "use_item":
        item_id = action.target or ""
        item = next((x for x in case.items if x.id == item_id), None)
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
        state.inventory.remove(target)
        state.hidden_items.setdefault(state.player_room, []).append(target)
        if any(item.id == target for item in case.items):
            state.item_locations[target] = state.player_room
            if target not in state.discovered_items:
                state.discovered_items.append(target)
        if target in state.clue_status:
            state.clue_status[target] = ClueStatus.REVEALED
        result["message"] = f"你把 {target} 藏在 {state.player_room}。"

    elif action.action == "talk":
        text = (action.text or "").strip()
        if not text:
            raise ValueError(f"請輸入你想對{killer_label}說的內容。")
        if same_room_before:
            result["message"] = f"你對{killer_label}說：「{text}」"
            result["spoken_text"] = text
            state.conversation_history.append({"speaker": "player", "text": text, "day": state.day,
                                               "slot": state.slot.value, "room": state.player_room})
            state.conversation_history = state.conversation_history[-30:]
        else:
            result["message"] = f"你在房間裡低聲說了幾句，{killer_label}沒有聽見。"
            result["spoken_text"] = None
        result["time_cost_minutes"] = min(20, ACTION_TIME_COSTS["talk"] + len(text) // 80 * 3)

    elif action.action == "interact":
        result.update(_resolve_interaction(state, case, action))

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
        if state.world_flags.get("killer_offered_exit") and state.killer_room == state.player_room:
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

    after_same_room = state.player_room == state.killer_room
    visible_to_killer = same_room_before or after_same_room
    event_message = result.get("message", "行動完成。")
    details = {"action": action.action, "room_before": before_room, "room_after": state.player_room}
    if action.action == "talk" and result.get("spoken_text"):
        details["spoken_text"] = result["spoken_text"]
    _event(state, "player", f"player_{action.action}", event_message, player=True, killer=visible_to_killer, details=details)
    result["room_after"] = state.player_room
    result["visible_to_killer"] = visible_to_killer
    result.setdefault("time_cost_minutes", ACTION_TIME_COSTS.get(action.action, 10))
    return result


def _update_cognition(state: GameState) -> None:
    if state.cognition_stage == CognitionStage.EXPOSED:
        return
    if state.suspicion >= 70:
        state.cognition_stage = CognitionStage.EXPOSED
    elif state.suspicion >= 40:
        state.cognition_stage = CognitionStage.SUSPICIOUS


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


def apply_killer_output(
    state: GameState,
    case: CaseData,
    persona: Persona,
    output: KillerOutput,
    player_action: PlayerAction | None = None,
) -> list[dict[str, Any]]:
    rejected: list[dict[str, Any]] = []
    same_room = state.killer_room == state.player_room

    if output.speech:
        if same_room:
            _record_claim(state, case, output.speech, output.claim_tags)
            state.conversation_history.append({"speaker": "killer", "text": output.speech, "day": state.day,
                                               "slot": state.slot.value, "room": state.killer_room})
            state.conversation_history = state.conversation_history[-30:]
            _event(state, "killer", "killer_speech", output.speech, player=True, killer=True)
        else:
            rejected.append({"tool": "speak", "reason": "凶手不在主角所在房間，不能直接對話。"})

    pending_calls = list(output.actions)
    if output.plan_update is not None:
        pending_calls.append(KillerToolCall(tool="update_plan", args={"plan": [x.model_dump(mode="json") for x in output.plan_update]}))

    for call in pending_calls:
        tool = call.tool
        args = call.args
        accepted = False
        reason = ""
        message = ""

        if tool == "speak":
            text = str(args.get("text", "")).strip()
            if same_room and text:
                _record_claim(state, case, text, list(args.get("claim_tags", [])))
                state.conversation_history.append({"speaker": "killer", "text": text, "day": state.day,
                                                   "slot": state.slot.value, "room": state.killer_room})
                state.conversation_history = state.conversation_history[-30:]
                message = text
                accepted = True
                _event(state, "killer", "killer_speech", message, player=True, killer=True)
            else:
                reason = "凶手不在場或發言內容為空。"

        elif tool == "move":
            target = str(args.get("room", ""))
            if target in case.map.rooms.get(state.killer_room, []) and not state.door_locked.get(target, False):
                state.killer_room = target
                message = f"{case.fake_identity.get('name', '對方')}移動到了 {target}。"
                accepted = True
            else:
                reason = "凶手只能移動到相鄰且未上鎖的房間。"

        elif tool in {"lock", "unlock"}:
            door = str(args.get("door", ""))
            owns_key = any(item_id in persona.killer_keys and any(x.id == item_id and door in x.opens for x in case.items) for item_id in persona.killer_keys)
            if door not in state.door_locked:
                reason = "目標門不存在或不需要鎖。"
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

        elif tool == "inspect":
            target = str(args.get("target", "player"))
            if not same_room:
                reason = "凶手必須與主角同處一室才能檢查。"
            else:
                hidden = state.hidden_items.get(state.player_room, [])
                visible_police_items = [x for x in state.inventory if any(i.id == x and i.item_type == "police" for i in case.items)]
                hidden_police_items = [x for x in hidden if any(i.id == x and i.item_type == "police" for i in case.items)]
                if visible_police_items or hidden_police_items:
                    state.suspicion = min(100, state.suspicion + 15)
                    state.vigilance = min(100, state.vigilance + 5)
                    state.cognition_stage = CognitionStage.EXPOSED
                    message = f"{persona.display_name}發現了與警方有關的物品，對你的身份徹底起疑。"
                else:
                    message = f"{persona.display_name}檢查了{target}，沒有發現足以確認身份的物品。"
                accepted = True

        elif tool == "destroy_evidence":
            clue_id = str(args.get("clue_id", ""))
            clue = next((x for x in case.clues if x.id == clue_id), None)
            day_key = str(state.day)
            used = state.destroy_count_by_day.get(day_key, 0)
            if used >= 1:
                reason = "凶手每天最多銷毀一條線索。"
            elif clue is None or not clue.destroyable:
                reason = "該線索不存在或不可銷毀。"
            elif state.clue_status.get(clue_id) in {ClueStatus.CARRIED, ClueStatus.DESTROYED}:
                reason = "線索已被主角帶走或已被銷毀。"
            else:
                state.clue_status[clue_id] = ClueStatus.DESTROYED
                state.destroy_count_by_day[day_key] = used + 1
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
                    state.daily_plan = [PlanItem.model_validate(x) for x in plan_data]
                    state.plan_updates_by_slot[key] = used + 1
                    message = f"{persona.display_name}調整了當日計畫。"
                    accepted = True
                except Exception as exc:
                    reason = f"新計畫格式錯誤：{exc}"

        elif tool == "attempt_kill":
            threshold = persona.high_affection_kill_threshold if state.affection >= 60 else persona.kill_suspicion_threshold
            final_day = max(1, state.time_limit_minutes // (24 * 60))
            allowed_time = (state.day >= final_day and state.slot == Slot.EVENING) or calculate_story_pressure(state) >= 85
            if not same_room:
                reason = "凶手必須與主角處於同一房間，才能發動直接衝突。"
            elif state.cognition_stage != CognitionStage.EXPOSED:
                reason = "認知階段尚未達到識破。"
            elif state.suspicion < threshold and not allowed_time:
                reason = f"懷疑值未達動手門檻 {threshold}，且劇情壓力尚未達到提前升級門檻，且尚未到最後一天晚上。"
            else:
                defense = next((x for x in state.inventory if any(i.id == x and i.item_type == "defense" for i in case.items)), None)
                if defense:
                    state.inventory.remove(defense)
                    state.escape_chance = True
                    state.player_room = "hall"
                    message = f"{persona.display_name}突然逼近。你用手邊的物品爭取到一次反抗與逃跑機會，趁隙退到了走廊。"
                else:
                    state.status = GameStatus.DEAD
                    state.ending_reason = "killer_attempted_kill"
                    message = f"{persona.display_name}終於不再掩飾自己的意圖。這局遊戲以死亡結局結束。"
                accepted = True
                _event(state, "killer", "attempt_kill", message, player=True, killer=True)

        if accepted:
            state.killer_action_log.append({"day": state.day, "slot": state.slot.value, "tool": tool, "args": args, "accepted": True, "message": message})
            if message and tool not in {"destroy_evidence", "attempt_kill", "speak"}:
                _event(state, "killer", f"killer_{tool}", message, player=same_room, killer=True)
        else:
            item = {"tool": tool, "args": args, "reason": reason}
            rejected.append(item)
            state.rejected_proposals.append(item)
            state.killer_action_log.append({"day": state.day, "slot": state.slot.value, "tool": tool, "args": args, "accepted": False, "reason": reason})

    for proposal in output.stat_proposals:
        limit = RELATIONSHIP_LIMITS[proposal.stat]
        delta = max(-limit, min(limit, proposal.delta))
        social_action = player_action is not None and player_action.action == "talk"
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
            state.relationship_history.append({
                "day": state.day,
                "slot": state.slot.value,
                "axis": proposal.stat,
                "delta": new_value - current,
                "reason": proposal.reason,
                "trigger": player_action.action if player_action else "scheduled_action",
            })
            state.relationship_history = state.relationship_history[-100:]

    allowed_world_flags = {"killer_offered_exit", "killer_shared_secret", "killer_made_promise"}
    for proposal in output.world_proposals:
        if proposal.flag not in allowed_world_flags:
            rejected.append({"flag": proposal.flag, "reason": "凶手不能直接改寫這項世界狀態。"})
            continue
        if proposal.flag == "killer_offered_exit" and not same_room:
            rejected.append({"flag": proposal.flag, "reason": f"{persona.display_name}不在場，不能當面提出帶你離開。"})
            continue
        state.world_flags[proposal.flag] = proposal.value
        _event(state, "killer", "world_proposal_accepted", proposal.reason or f"{persona.display_name}改變了局勢：{proposal.flag}",
               player=same_room, killer=True, details={"flag": proposal.flag, "value": proposal.value})

    _update_cognition(state)
    return rejected


def evidence_scores(state: GameState, case: CaseData) -> dict[str, int]:
    scores = {key: 0 for key in case.conviction_points}
    for clue in case.clues:
        status = state.clue_status.get(clue.id)
        if status in {ClueStatus.REVEALED, ClueStatus.CARRIED}:
            scores[clue.proves] = scores.get(clue.proves, 0) + clue.score
    return scores


def evidence_requirements_met(state: GameState, case: CaseData) -> tuple[bool, dict[str, int], list[str]]:
    scores = evidence_scores(state, case)
    physical_points = {
        clue.proves for clue in case.clues
        if clue.type.value == "physical" and state.clue_status.get(clue.id) in {ClueStatus.REVEALED, ClueStatus.CARRIED}
    }
    missing = []
    for point, threshold in case.conviction_points.items():
        if scores.get(point, 0) < threshold:
            missing.append(f"{point}: {scores.get(point, 0)}/{threshold} 分")
        if point not in physical_points:
            missing.append(f"{point}: 缺少物證")
    return not missing, scores, missing


def finalize_accusation(state: GameState, case: CaseData, accused_name: str) -> dict[str, Any]:
    if not state.escape_pending:
        raise ValueError("你還沒有離開住宅，不能作出最後指認。")
    evidence_ok, scores, missing = evidence_requirements_met(state, case)
    correct = accused_name.strip() == case.truth.killer_name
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
