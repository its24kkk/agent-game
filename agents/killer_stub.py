from __future__ import annotations

from .llm import LLMGateway
from core.rules import _contains_any, _normalize, calculate_story_pressure, kill_gate_open
from core.schema import (
    CaseData,
    DailyPlan,
    GameState,
    KillerOutput,
    PlanItem,
    PlayerAction,
    Persona,
    ReflectionOutput,
    Slot,
    StatProposal,
    KillerToolCall,
    WorldProposal,
)


class KillerStub:
    """Offline character simulator. It keeps the project playable without an API.

    Its language understanding is intentionally modest; the interaction contract,
    dialogue memory and relationship state are already open-ended so a real model
    can replace this adapter later without redesigning the game loop.
    """

    def plan(self, state: GameState) -> DailyPlan:
        pressure = calculate_story_pressure(state)
        if pressure >= 75:
            morning = PlanItem(slot=Slot.MORNING, objective="重新評估主角是否已掌握足以暴露身份的資訊", intended_action="observe", rationale="時間與風險都已升高，先確認局勢。")
            afternoon = PlanItem(slot=Slot.AFTERNOON, objective="收緊住宅控制並處理可暴露的痕跡", intended_action="inspect", rationale="避免讓主角在最後階段取得更多主動權。")
            evening = PlanItem(slot=Slot.EVENING, objective="準備轉移或處置尚未被帶走的證據", intended_action="destroy_evidence", rationale="高壓下優先保護身份，但仍需遵守工具規則。")
        elif pressure >= 45:
            morning = PlanItem(slot=Slot.MORNING, objective="觀察主角近期的調查方向與關係變化", intended_action="observe", rationale="局勢已經開始變得難以預測。")
            afternoon = PlanItem(slot=Slot.AFTERNOON, objective="確認住宅內是否出現新的調查痕跡", intended_action="inspect", rationale="維持控制並判斷是否需要調整掩護。")
            evening = PlanItem(slot=Slot.EVENING, objective="保護可能連結舊案的證據", intended_action="destroy_evidence", rationale="只在條件允許時處理可銷毀證物。")
        else:
            morning = PlanItem(slot=Slot.MORNING, objective="觀察主角的狀態與行動意圖", intended_action="observe", rationale="先判斷對方是慌亂、合作還是正在試探。")
            afternoon = PlanItem(slot=Slot.AFTERNOON, objective="確認住宅內是否有新的調查痕跡", intended_action="inspect", rationale="控制局勢，但避免過早暴露敵意。")
            evening = PlanItem(slot=Slot.EVENING, objective="處理可能暴露過往案件的風險", intended_action="destroy_evidence", rationale="若條件允許，優先保護自己的身份。")
        candidates=state.npc_background.get("original_evidence_locations",[])
        if candidates:
            evening.planned_target=candidates[(state.day-1)%len(candidates)]["id"]
        return DailyPlan(items=[morning, afternoon, evening])

    def act(self, state: GameState, case: CaseData, persona: Persona, view: dict,
            player_action: PlayerAction | None = None) -> KillerOutput:
        name = persona.display_name
        trigger = view.get("trigger", "player_present")
        if trigger=="night_start":
            return KillerOutput(mood="tired",speech="很晚了。你先休息吧。" if state.trust<40 else "今天先到這裡吧，想休息就休息。")
        if trigger in {"slot_end","scheduled"}:
            planned_actions = [item.get("intended_action") for item in view.get("current_plan", [])]
            if state.killer_room == state.player_room and state.cognition_stage.value == "exposed" and kill_gate_open(state, persona):
                return KillerOutput(
                    thought="主角已經識破我的身份，繼續維持表面關係不再有意義。",
                    speech="我原本希望你能自己停下來。看來我們都沒有選擇了。",
                    actions=[KillerToolCall(tool="attempt_kill", args={})],
                )
            if "inspect" in planned_actions and state.vigilance >= 70 and state.killer_room == state.player_room:
                return KillerOutput(
                    thought="主角的行為已經引起足夠警覺，現在應該檢查其隨身物品。",
                    speech="你今天似乎一直在留意這棟房子的細節。是在找什麼嗎？",
                    actions=[KillerToolCall(tool="inspect", args={"target": "player"})],
                    stat_proposals=[StatProposal(stat="vigilance", delta=3, reason="主角持續調查")],
                )
            if "destroy_evidence" in planned_actions and state.destroy_count_by_day.get(str(state.day),0)<1:
                for clue in case.clues:
                    targets={p.get("planned_target") for p in view.get("current_plan",[]) if p.get("intended_action")=="destroy_evidence" and p.get("planned_target")}
                    if not clue.destroyable or (targets and clue.id not in targets): continue
                    room=clue.room
                    if room==state.killer_room:
                        if state.clue_status.get(clue.id).value in {"hidden","revealed"}:
                            return KillerOutput(actions=[KillerToolCall(tool="destroy_evidence",args={"clue_id":clue.id})])
                    elif room in case.map.rooms.get(state.killer_room,[]):
                        calls=[]
                        if state.door_locked.get(room):
                            if not any(i.id in persona.killer_keys and room in i.opens for i in case.items): continue
                            calls.append(KillerToolCall(tool="unlock",args={"door":room}))
                        calls.append(KillerToolCall(tool="move",args={"room":room}))
                        return KillerOutput(actions=calls)
            if state.suspicion >= 40 and state.killer_room != state.player_room:
                target = "hall" if state.killer_room != "hall" else "study"
                if target in case.map.rooms.get(state.killer_room, []) and not state.door_locked.get(target, False):
                    return KillerOutput(thought="移動到便於觀察主角的位置。",
                                        actions=[KillerToolCall(tool="move", args={"room": target})])
            return KillerOutput(thought="維持計畫，繼續觀察局勢。")

        if trigger == "player_attempt":
            if player_action and player_action.action in {"take","unlock","search","move"}:
                if state.vigilance>=65 or state.suspicion>=60:
                    return KillerOutput(intervention="block", mood="tense",speech="先停下。",attention="player")
                if state.suspicion>=30 and state.vigilance>=55 and state.trust<45 and not any(e.event_type=="encounter" and "要求你先停下" in e.message and e.day==state.day and e.slot==state.slot for e in state.events[-6:]):
                    return KillerOutput(intervention="ask",speech="你打算做什麼？",attention="player")
            return KillerOutput(attention="player")
        if trigger == "heard_sound":
            # Hearing never grants exact origin or knowledge of another room.
            if player_action and player_action.action == "talk":
                return KillerOutput(thought="聽到有人聲。", speech="怎麼了？", speech_volume="loud")
            return KillerOutput(thought="聽見不明動靜，暫時留意。")
        if view.get("visible_police_items",view.get("visible_player_items")):
            return KillerOutput(
                thought="主角身上出現了與警方有關的物品，必須確認其來源。",
                speech="這件東西，你從哪裡拿到的？",
                actions=[KillerToolCall(tool="inspect", args={"target": "player"})],
                stat_proposals=[
                    StatProposal(stat="suspicion", delta=10, reason="發現疑似警方物品"),
                    StatProposal(stat="vigilance", delta=5, reason="開始密切監視主角"),
                ],
            )

        if player_action and player_action.action == "social":
            if state.fear>=60 or state.suspicion>=65:
                return KillerOutput(contact_response="refuse",mood="tense",speech="先別靠這麼近。")
            if player_action.speech:
                response=self._respond_to_dialogue(state,persona,player_action.model_copy(update={"action":"talk","text":player_action.speech}))
                response.contact_response="accept" if state.affection>=40 and state.trust>=25 else "avoid"
                return response
            return KillerOutput(contact_response="accept" if state.affection>=40 and state.trust>=25 else "avoid",visible_behavior="他略微偏頭，留意你的舉動。")
        if player_action and player_action.action == "talk" and player_action.text:
            return self._respond_to_dialogue(state, persona, player_action)

        if player_action and player_action.action in {"search", "take", "unlock", "interact", "observe"}:
            return KillerOutput(
                thought="主角正在調查住宅，需要留意其行動但不宜立即暴露敵意。",
                speech="你對這裡的東西很感興趣。看來你並不打算安靜地等到天亮。",
                stat_proposals=[
                    StatProposal(stat="suspicion", delta=2, reason="主角持續調查住宅"),
                    StatProposal(stat="vigilance", delta=3, reason="主角持續翻查住宅內部"),
                ],
            )

        return KillerOutput(thought="觀察主角，保持表面上的平靜。")

    def _respond_to_dialogue(self, state: GameState, persona: Persona, action: PlayerAction) -> KillerOutput:
        name = persona.display_name
        text = (action.text or "").strip()
        normalized = _normalize(text)
        approach = action.approach
        proposals: list[StatProposal] = []
        thought = "先判斷對方這句話背後的目的，再決定透露多少。"
        assessment = "neutral"

        if approach in {"empathy", "empathize"} or _contains_any(normalized, ["理解你", "你也很難", "辛苦", "孤單", "害怕", "謝謝你", "我不怪你"]):
            assessment = "cooperative"
            proposals.extend([
                StatProposal(stat="trust", delta=3, reason="玩家表達理解並給予情緒空間"),
                StatProposal(stat="affection", delta=2, reason=f"玩家表達理解，讓{name}感到被看見"),
            ])
            response = "你總是試著先理解別人。這種習慣，有時候會讓人放下戒心。"
        elif approach in {"respect", "boundary"} or _contains_any(normalized, ["尊重", "不勉強", "給你空間", "你可以拒絕", "界限"]):
            assessment = "cooperative"
            proposals.extend([
                StatProposal(stat="respect", delta=4, reason=f"玩家尊重{name}的選擇與界限"),
                StatProposal(stat="trust", delta=2, reason=f"玩家沒有強迫{name}回答"),
            ])
            response = "至少你知道什麼時候該停下來。這比一味追問要好。"
        elif approach in {"flirt", "playful"} or _contains_any(normalized, ["喜歡你", "好看", "迷人", "想你", "靠近你", "親你"]):
            assessment = "cooperative"
            proposals.append(StatProposal(stat="affection", delta=3, reason="玩家以親近和調情方式互動"))
            response = "你倒是很會挑時候說這種話。只是我不確定，你對每個陌生人都這樣嗎？"
        elif approach in {"threat", "pressure"} or (
            not _contains_any(normalized, ["不报警", "不立刻报警", "不会报警", "不報警", "不立刻報警", "不會報警", "不追究"])
            and _contains_any(normalized, ["抓你", "報警", "报警", "殺了", "杀了", "威脅", "威胁", "別逼我", "别逼我"])
        ):
            assessment = "threatening"
            proposals.extend([
                StatProposal(stat="fear", delta=3, reason="玩家以威脅方式施壓"),
                StatProposal(stat="suspicion", delta=10, reason="玩家的威脅顯示其掌握了某些資訊"),
            ])
            thought = "對方正在施壓。不能把恐懼表現出來，但必須重新評估風險。"
            response = "你最好想清楚，威脅一個你還不了解的人，會帶來什麼後果。"
        elif _contains_any(normalized, ["警察", "警方", "凶手", "兇手", "舊案", "旧案", "林知夏", "周聞", "周闻", "證據", "证据", "自白", "承認", "承认"]):
            assessment = "accusatory"
            proposals.extend([
                StatProposal(stat="suspicion", delta=5, reason="玩家直接追問身份與舊案"),
                StatProposal(stat="vigilance", delta=3, reason=f"玩家的問題使{name}提高警覺"),
            ])
            thought = "對方的問題已經接近我的身份。需要避免直接承認，也不能顯得過度防備。"
            response = "你問得很具體。可你似乎還沒有想好，自己真正想得到的是答案，還是某種證明。"
        elif approach in {"deception", "lie"} or _contains_any(normalized, ["我不是警察", "我只是路過", "我沒有調查", "我什麼都不知道"]):
            assessment = "evasive"
            proposals.append(StatProposal(stat="suspicion", delta=2, reason="玩家刻意淡化身份與目的"))
            response = "你不必急著解釋。我會自己判斷哪些話值得相信。"
        elif approach in {"bargain", "negotiate"} or _contains_any(normalized, ["交換", "交易", "條件", "合作", "幫你", "幫我"]):
            assessment = "cooperative"
            proposals.extend([
                StatProposal(stat="respect", delta=2, reason="玩家提出具體交換條件"),
                StatProposal(stat="trust", delta=1, reason="玩家願意以條件而非強迫溝通"),
            ])
            response = "你終於開始談條件了。說說看，你能給我什麼，又希望我付出什麼？"
        else:
            proposals.append(StatProposal(stat="respect", delta=1, reason="玩家保持交流並提出具體問題"))
            previous = next((turn.get("text", "") for turn in reversed(state.conversation_history[:-1]) if turn.get("speaker") == "player"), None)
            if previous and _normalize(previous)==normalized:
                response = "我聽清楚了。你特地再說一遍，是想讓我明白什麼？"
            else:
                response = "我在聽。你可以直接說，不必把每句話都包裝成試探。"

        claim_tags: list[str] = []
        is_escort_request = _contains_any(normalized, ["帶我離開", "帶我出去", "送我出去", "讓我走", "離開這裡"])
        if not is_escort_request and _contains_any(normalized, ["護理師", "护理师", "護士", "护士", "護理工作"]):
            response = "我在這裡負責照看住戶。你可以把這理解成護理工作。"
            claim_tags.append("is_nurse")
        elif not is_escort_request and _contains_any(normalized, ["林知夏", "周聞", "周闻"]):
            response = "我不認識他們。舊案裡有太多名字，你不該把每個名字都和我聯繫起來。"
            claim_tags.append("never_met_past_victims")
        elif not is_escort_request and _contains_any(normalized, ["護理機構", "护理机构", "療養院", "疗养院"]):
            response = "這裡只是私人住宅，不是什麼護理機構。"
            claim_tags.append("house_is_care_facility")

        asks_to_leave = _contains_any(normalized, ["帶我離開", "帶我出去", "送我出去", "讓我走", "離開這裡"])
        world_proposals: list[WorldProposal] = []
        if asks_to_leave:
            score = state.trust + state.respect + state.affection * 0.25 - state.suspicion * 0.7 - state.fear * 0.4
            if state.cognition_stage.value != "exposed" and score >= 55:
                response = "好。我可以帶你出去。但你最好明白，這不代表我已經回答了你所有問題。"
                world_proposals.append(WorldProposal(flag="killer_offered_exit", value=True,
                                                     reason=f"{name}判斷暫時放你離開更符合維持局勢的利益。"))
                proposals.append(StatProposal(stat="trust", delta=1, reason=f"{name}提出暫時合作的安排"))
            else:
                response = "現在還不是時候。我不會在事情沒有弄清楚之前帶你出去。"
                proposals.append(StatProposal(stat="suspicion", delta=2, reason="玩家反覆提出離開要求"))

        return KillerOutput(thought=thought, speech=response, dialogue_assessment=assessment,
                            stat_proposals=proposals, world_proposals=world_proposals, claim_tags=claim_tags)

    def reflect(self, state: GameState) -> ReflectionOutput:
        visible = [event.message for event in state.events if event.visible_to_killer]
        recent = "；".join(visible[-6:])
        conversations = [turn.get("text", "") for turn in state.conversation_history[-8:]]
        conversation_note = "；".join(conversations[-3:])
        return ReflectionOutput(
            summary=f"今日觀察：{recent or '主角暫時沒有留下明確行為線索。'}。對話印象：{conversation_note or '尚未形成明確交流。'}。我需要維持身份掩護，並根據主角的行為調整控制方式。",
            known_facts=visible[-4:],
            next_day_focus="確認主角是否已掌握物證，並判斷目前的關係是否仍有利於維持掩護。",
        )


class KillerAgent:
    def __init__(self, gateway: LLMGateway, stub: KillerStub | None = None) -> None:
        self.gateway = gateway
        self.stub = stub or KillerStub()

    @staticmethod
    def _static_persona_block(persona: Persona) -> str:
        import json
        payload = {
            "display_name": persona.display_name,
            "core_desire": persona.core_desire,
            "sensitive_points": persona.sensitive_points,
            "preferred_behaviors": persona.preferred_behaviors,
            "lie_style": persona.lie_style,
            "social_boundaries": persona.social_boundaries,
            "attachment_style": persona.attachment_style,
            "dialogue_style": persona.dialogue_style,
            "private_motives": persona.private_motives,
            "relationship_patterns": persona.relationship_patterns,
        }
        return "\n\n角色固定設定（整局不變）：\n" + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    def plan(self, state: GameState, persona: Persona) -> DailyPlan:
        import json
        system = _read_prompt("killer_plan.md").replace("{{killer_name}}", persona.display_name) + self._static_persona_block(persona)
        pressure = calculate_story_pressure(state)
        max_days = max(1, state.time_limit_minutes // (24 * 60))
        dynamic = {
            "day": f"{state.day}/{max_days}",
            "slot": state.slot.value,
            "story_pressure": pressure,
            "days_remaining": max(0, max_days - state.day),
            "killer_room": state.killer_room,
            "house_background": state.npc_background,
            "yesterday_plan": [p.model_dump(mode="json") for p in state.plan_history.get(str(state.day - 1), [])],
            "memory_summaries": state.memory_summaries[-3:],
            "next_day_focus": state.npc_next_day_focus,
            "known_facts": state.known_facts[-10:],
            "note": "若為開局，可選擇 initial_room（hall/kitchen/study/basement）符合晨間目標，否則 null。",
        }
        user = json.dumps(dynamic, ensure_ascii=False, separators=(",", ":"))
        return self.gateway.generate_json(DailyPlan, system, user, lambda: self.stub.plan(state),
                                          game_id=state.game_id, call_type="killer_plan")

    def act(self, state: GameState, case: CaseData, persona: Persona, view: dict,
            player_action: PlayerAction | None = None) -> KillerOutput:
        import json
        # Keep static persona in system_prompt so provider prefix caching hits across turns.
        system = _read_prompt("killer_act.md").replace("{{killer_name}}", persona.display_name) + self._static_persona_block(persona)
        compact_view = {k: v for k, v in view.items() if k != "persona"}
        user_payload = {
            "view": compact_view,
            "player_input": player_action.model_dump(mode="json") if player_action else None,
        }
        user = json.dumps(user_payload, ensure_ascii=False, separators=(",", ":"))
        return self.gateway.generate_json(KillerOutput, system, user,
                                          lambda: self.stub.act(state, case, persona, view, player_action),
                                          game_id=state.game_id, call_type="killer_act")

    def reflect(self, state: GameState, persona: Persona) -> ReflectionOutput:
        import json
        system = _read_prompt("killer_reflect.md").replace("{{killer_name}}", persona.display_name) + self._static_persona_block(persona)
        visible_events = [event.message for event in state.events if event.visible_to_killer][-12:]
        conversations = [e.message for e in state.events if e.visible_to_killer and e.event_type in {"player_talk","killer_speech","heard_sound"}][-8:]
        user = json.dumps({
            "day": state.day,
            "visible_events": visible_events,
            "recent_conversations": conversations,
            "memory_summaries": state.memory_summaries[-3:],
        }, ensure_ascii=False, separators=(",", ":"))
        return self.gateway.generate_json(ReflectionOutput, system, user, lambda: self.stub.reflect(state),
                                          game_id=state.game_id, call_type="killer_reflect")


def _read_prompt(name: str) -> str:
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "prompts" / name
    return path.read_text(encoding="utf-8")
