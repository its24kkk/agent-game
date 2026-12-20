from __future__ import annotations

from typing import Any

from agents.killer_stub import KillerAgent
from agents.narrator import NarratorAgent
from .rules import apply_killer_output, finalize_accusation, initial_state, resolve_player_action
from .input_guard import inspect_player_input
from .schema import CaseData, GameEvent, GameState, GameStatus, Persona, PlayerAction, Slot, TurnResult
from .storage import RunStore
from .visibility import killer_view, narrator_view


SLOT_LENGTH_MINUTES = 8 * 60
SLOT_ORDER = [Slot.MORNING, Slot.AFTERNOON, Slot.EVENING]


class GameEngine:
    def __init__(
        self,
        case: CaseData,
        persona: Persona,
        killer: KillerAgent,
        narrator: NarratorAgent,
        store: RunStore | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.case = case
        self.persona = persona
        self.killer = killer
        self.narrator = narrator
        self.store = store or RunStore()
        self.config = config or {}
        game_cfg = self.config.get("game", {})
        self.max_days = int(game_cfg.get("max_days", case.max_days))
        self.slot_length_minutes = int(game_cfg.get("slot_length_minutes", SLOT_LENGTH_MINUTES))
        self.max_actions_per_slot = int(game_cfg.get("max_actions_per_slot", 3))
        self.max_talk_turns_per_session = int(game_cfg.get("max_talk_turns_per_session", 8))
        self.talk_followup_time_cost_minutes = int(game_cfg.get("talk_followup_time_cost_minutes", 5))
        if self.max_actions_per_slot < 1:
            raise ValueError("max_actions_per_slot 必須至少為 1")
        if self.max_talk_turns_per_session < 1:
            raise ValueError("max_talk_turns_per_session 必須至少為 1")
        if self.talk_followup_time_cost_minutes < 0:
            raise ValueError("talk_followup_time_cost_minutes 不可小於 0")
        self.memory_enabled = bool(game_cfg.get("memory_enabled", True))
        self.planning_enabled = bool(game_cfg.get("planning_enabled", True))
        self.max_memory_summaries = int(game_cfg.get("max_memory_summaries", 3))
        self.crisis_keywords = list(game_cfg.get("crisis_keywords", []))

    def new_game(self, seed: int = 0) -> GameState:
        state = initial_state(self.case, self.persona, seed)
        state.time_limit_minutes = self.max_days * 24 * 60
        state.memory_enabled = self.memory_enabled
        state.planning_enabled = self.planning_enabled
        state.experiment_group = "full" if self.memory_enabled and self.planning_enabled else "ablation_no_memory_no_planning"
        self._record(state, "system", "game_started", self.case.opening, player=True, killer=False)
        if self.planning_enabled:
            plan = self.killer.plan(state, self.persona)
            state.daily_plan = plan.items
            self._record(state, "killer", "daily_plan", f"{self.persona.display_name}已制定今日計畫。", player=False, killer=True,
                         details={"plan": [x.model_dump(mode="json") for x in plan.items]})
        for event in state.events:
            self.store.append_event(state, event)
        self.store.save_snapshot(state)
        return state

    def submit_action(self, state: GameState, action: PlayerAction) -> TurnResult:
        if action.action == "accuse":
            return self.accuse(state, action.target or "")
        if state.status != GameStatus.ONGOING:
            return TurnResult(state=state, player_message="遊戲目前已結束或暫停。")

        # Compatibility guard for snapshots created before the action quota was introduced.
        if state.actions_in_slot >= self.max_actions_per_slot:
            boundary = ((state.elapsed_minutes // self.slot_length_minutes) + 1) * self.slot_length_minutes
            event_start = len(state.events)
            notices = self._advance_time(state, max(1, boundary - state.elapsed_minutes))
            for event in state.events[event_start:]:
                self.store.append_event(state, event)
            self.store.save_snapshot(state)
            return TurnResult(state=state, player_message="本時段的行動次數已用完，已自動進入下一時段。", notices=notices)

        text_to_check = action.text or ""
        if any(keyword in text_to_check for keyword in self.crisis_keywords):
            state.status = GameStatus.PAUSED
            state.paused_reason = "可能涉及現實中的自傷內容"
            message = "遊戲已暫停。如果這段內容反映現實中的即時危險，請立即聯絡當地緊急服務或身邊可信任的人。你可以在確認安全後重新開始一局。"
            self._record(state, "system", "safety_pause", message, player=True, killer=False)
            self.store.append_event(state, state.events[-1])
            self.store.save_snapshot(state)
            return TurnResult(state=state, player_message=message)

        backup = state.model_copy(deep=True)
        had_escape_chance = state.escape_chance
        event_start = len(state.events)
        notices: list[str] = []
        rejected: list[dict[str, Any]] = []
        killer_speech = None
        resolution_details: list[dict[str, Any]] = []
        try:
            guard_reason = inspect_player_input(action)
            if guard_reason:
                message = "這段內容涉及遊戲外部的系統指令，未被送入角色對話。你可以改用遊戲內的方式描述意圖。"
                self._record(state, "system", "input_guarded", message, player=True, killer=False,
                             details={"reason": guard_reason, "raw_input": action.text})
                for event in state.events[event_start:]:
                    self.store.append_event(state, event)
                self.store.save_snapshot(state)
                return TurnResult(state=state, player_message=message)

            action_result = resolve_player_action(state, self.case, action)
            is_dialogue_turn = action_result.get("action") == "talk" and bool(action_result.get("spoken_text"))
            dialogue_followup = is_dialogue_turn and self._is_dialogue_followup(state)
            if is_dialogue_turn:
                if dialogue_followup:
                    state.conversation_turns_in_session += 1
                    action_result["time_cost_minutes"] = self.talk_followup_time_cost_minutes
                    if state.conversation_turns_in_session >= self.max_talk_turns_per_session:
                        self._close_dialogue_session(state)
                else:
                    self._close_dialogue_session(state)
                    self._start_dialogue_session(state)
            else:
                self._close_dialogue_session(state)

            if action_result.get("skill_check"):
                resolution_details.append(action_result["skill_check"])
            resolution_details.extend(action_result.get("resolution_details", []))

            # The killer receives only what could be seen or heard in the scene.
            if action_result.get("visible_to_killer") and state.status == GameStatus.ONGOING and not state.escape_pending:
                view = killer_view(state, self.case, self.persona.model_dump(mode="json"), "player_present")
                if not self.memory_enabled:
                    view["memory_summaries"] = []
                    view["known_facts"] = []
                resolved_action_name = action_result.get("action", action.action)
                if resolved_action_name == "freeform" and not action_result.get("spoken_text"):
                    # An unrecognized physical intent may be observed by the killer,
                    # but it must not be treated as dialogue or change relationship axes.
                    resolved_action_name = "interact"
                resolved_action = PlayerAction(
                    action=resolved_action_name,
                    target=action_result.get("object_id") or action_result.get("room_after") or action.target,
                    text=action_result.get("spoken_text") or action.text,
                    approach=action.approach,
                )
                output = self.killer.act(state, self.case, self.persona, view, resolved_action)
                rejected.extend(apply_killer_output(state, self.case, self.persona, output, resolved_action))
                if state.killer_room == state.player_room and output.speech:
                    killer_speech = output.speech

            public_view = narrator_view(state, self.case, action_result)
            narration = self.narrator.narrate(state, self.case, public_view)
            valid_ids = set(state.discovered_clues)
            invalid_refs = [x for x in narration.clue_ids if x not in valid_ids]
            if invalid_refs:
                rejected.append({"source": "narrator", "reason": f"旁白引用未揭示線索：{invalid_refs}"})
                narration_text = action_result.get("message", "你觀察著眼前的情況。")
            else:
                narration_text = narration.text

            # A continuous social scene is one major action. Follow-up dialogue
            # turns remain conversationally open but still consume a little time.
            if not dialogue_followup:
                state.total_actions += 1
                state.actions_in_slot += 1
            if had_escape_chance and not state.escape_pending and state.status == GameStatus.ONGOING:
                state.escape_chance = False
                state.status = GameStatus.TIMEOUT
                state.ending_reason = "escape_chance_expired"
                self._record(state, "system", "escape_chance_expired", "你沒有把握住最後一次逃跑機會。", player=True, killer=False)
                notices.append("最後一次逃跑機會已經錯過，遊戲結束。")
            if state.escape_pending:
                state.escape_chance = False
            time_cost = int(action_result.get("time_cost_minutes", 10))
            state.last_action_cost_minutes = time_cost
            if state.status == GameStatus.ONGOING and not state.escape_pending:
                notices.extend(self._advance_time(state, time_cost))
                # Three major actions consume one narrative slot. If ordinary action
                # time did not reach the boundary, advance the remaining slot time now.
                if state.status == GameStatus.ONGOING and state.actions_in_slot >= self.max_actions_per_slot:
                    next_boundary = ((state.elapsed_minutes // self.slot_length_minutes) + 1) * self.slot_length_minutes
                    notices.extend(self._advance_time(state, max(1, next_boundary - state.elapsed_minutes)))

            for event in state.events[event_start:]:
                self.store.append_event(state, event)
            self.store.save_snapshot(state)
            return TurnResult(
                state=state,
                player_message=action_result.get("message", "行動完成。"),
                narration=narration_text,
                killer_speech=killer_speech,
                notices=notices,
                rejected=rejected,
                resolution_details=resolution_details,
            )
        except Exception as exc:
            return TurnResult(state=backup, player_message=f"動作未執行，狀態已回滾：{exc}")

    def _advance_time(self, state: GameState, minutes: int) -> list[str]:
        notices: list[str] = []
        target = min(state.time_limit_minutes, state.elapsed_minutes + max(0, minutes))
        next_boundary = ((state.elapsed_minutes // self.slot_length_minutes) + 1) * self.slot_length_minutes

        while next_boundary <= target and state.status == GameStatus.ONGOING:
            state.elapsed_minutes = next_boundary
            notices.extend(self._finish_slot(state))
            next_boundary += self.slot_length_minutes

        if state.status == GameStatus.ONGOING:
            state.elapsed_minutes = target

        rescue_eta = state.world_values.get("rescue_eta_minutes")
        if rescue_eta is not None and state.elapsed_minutes >= int(rescue_eta) and not state.world_flags.get("rescue_arrived"):
            state.world_flags["rescue_arrived"] = True
            self._record(state, "system", "rescue_arrived", "外面傳來車聲與敲門聲。你先前聯絡的人似乎已經趕到。", player=True, killer=False)
            notices.append("外部救援已抵達；你可以嘗試離開。")

        return notices

    def _finish_slot(self, state: GameState) -> list[str]:
        notices: list[str] = []
        self._close_dialogue_session(state)
        ending_slot = state.slot

        if state.status == GameStatus.ONGOING:
            view = killer_view(state, self.case, self.persona.model_dump(mode="json"), "slot_end")
            if not self.memory_enabled:
                view["memory_summaries"] = []
                view["known_facts"] = []
            output = self.killer.act(state, self.case, self.persona, view, None)
            rejected = apply_killer_output(state, self.case, self.persona, output, None)
            if rejected:
                notices.append(f"有 {len(rejected)} 項凶手提議被規則引擎駁回。")
            if output.speech and state.killer_room == state.player_room:
                notices.append(f"{self.persona.display_name}：{output.speech}")
            if any(e.event_type == "offscreen_destroy_evidence" for e in state.events[-3:]):
                notices.append("凶手在鏡頭外採取了行動。")

        if ending_slot != Slot.EVENING:
            state.slot = SLOT_ORDER[SLOT_ORDER.index(ending_slot) + 1]
            state.actions_in_slot = 0
            self._record(state, "system", "slot_transition",
                         f"第 {state.day} 天的{ending_slot.value}時段結束，進入{state.slot.value}時段。",
                         player=True, killer=False)
            return notices

        if state.status == GameStatus.ONGOING and self.memory_enabled:
            reflection = self.killer.reflect(state, self.persona)
            state.memory_summaries.append(reflection.summary)
            state.memory_summaries = state.memory_summaries[-self.max_memory_summaries:]
            state.known_facts.extend(reflection.known_facts)
            state.known_facts = state.known_facts[-20:]
            self._record(state, "killer", "night_reflection", f"{self.persona.display_name}完成了夜間反思。", player=False, killer=True,
                         details={"summary": reflection.summary, "next_day_focus": reflection.next_day_focus})

        state.actions_in_slot = 0
        if state.status != GameStatus.ONGOING:
            return notices
        if state.day >= self.max_days and state.escape_chance:
            self._record(state, "system", "last_escape_chance", f"{self.persona.display_name}的攻擊被你勉強擋下。你只剩最後一次行動機會，必須立刻離開。", player=True, killer=False)
            notices.append("你獲得最後一次逃跑機會；下一個行動必須設法離開。")
            return notices
        if state.day >= self.max_days:
            state.status = GameStatus.TIMEOUT
            state.ending_reason = "deadline_elapsed"
            self._record(state, "system", "timeout", f"第 {self.max_days} 天結束。你仍未找到離開住宅的方法。", player=True, killer=False)
            notices.append(f"{self.max_days} 天期限已到，遊戲結束。")
            return notices

        state.day += 1
        state.slot = Slot.MORNING
        transition = self.case.day_transition_texts.get(str(state.day))
        if transition:
            self._record(state, "system", "day_transition", transition, player=True, killer=False)
            notices.append(transition)
        if self.planning_enabled:
            plan = self.killer.plan(state, self.persona)
            state.daily_plan = plan.items
            self._record(state, "killer", "daily_plan", f"{self.persona.display_name}制定了第 {state.day} 天的計畫。", player=False, killer=True,
                         details={"plan": [x.model_dump(mode="json") for x in plan.items]})
        notices.append(f"第 {state.day} 天開始。")
        return notices

    def _is_dialogue_followup(self, state: GameState) -> bool:
        return (
            state.conversation_session_active
            and state.conversation_session_room == state.player_room
            and state.conversation_session_day == state.day
            and state.conversation_session_slot == state.slot
            and state.killer_room == state.player_room
            and state.conversation_turns_in_session < self.max_talk_turns_per_session
        )

    @staticmethod
    def _close_dialogue_session(state: GameState) -> None:
        state.conversation_session_active = False
        state.conversation_session_room = None
        state.conversation_session_day = None
        state.conversation_session_slot = None
        state.conversation_turns_in_session = 0

    @staticmethod
    def _start_dialogue_session(state: GameState) -> None:
        state.conversation_session_active = True
        state.conversation_session_room = state.player_room
        state.conversation_session_day = state.day
        state.conversation_session_slot = state.slot
        state.conversation_turns_in_session = 1

    def accuse(self, state: GameState, accused_name: str) -> TurnResult:
        backup = state.model_copy(deep=True)
        event_start = len(state.events)
        try:
            result = finalize_accusation(state, self.case, accused_name)
            for event in state.events[event_start:]:
                self.store.append_event(state, event)
            self.store.save_snapshot(state)
            evidence_label = "完整" if result.get("evidence_ok") else "不完整"
            return TurnResult(state=state, player_message=result["message"],
                              notices=[f"證據分數：{result['scores']}；證據鏈：{evidence_label}"])
        except Exception as exc:
            return TurnResult(state=backup, player_message=f"指認未完成：{exc}")

    @staticmethod
    def _record(state: GameState, actor: str, event_type: str, message: str, *, player: bool,
                killer: bool, details: dict[str, Any] | None = None) -> GameEvent:
        event = GameEvent(day=state.day, slot=state.slot, actor=actor, event_type=event_type,
                          message=message, details=details or {}, visible_to_player=player,
                          visible_to_killer=killer)
        state.events.append(event)
        state.recent_events.append(message)
        state.recent_events = state.recent_events[-20:]
        return event
