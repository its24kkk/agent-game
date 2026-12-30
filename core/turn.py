from __future__ import annotations

from typing import Any
from threading import RLock

from agents.arbiter import ArbiterAgent
from agents.killer_stub import KillerAgent
from agents.narrator import NarratorAgent
from .rules import (
    SOCIAL_RELEASE_HINT_SCORE,
    _dialogue_tones,
    all_clues,
    apply_killer_output,
    evidence_requirements_met,
    finalize_accusation,
    initial_state,
    kill_gate_open,
    major_action_cost,
    resolve_player_action,
    social_release_score,
    spawn_forensic_trace,
)
from .input_guard import inspect_player_input
from .exploration import known_map
from .schema import CaseData, CognitionStage, GameEvent, GameState, GameStatus, Persona, PlayerAction, Slot, TurnResult, PhoneConversation
from .storage import ProfileStore, RunStore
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
        self.arbiter = ArbiterAgent(killer.gateway)
        self.store = store or RunStore()
        self.profiles = ProfileStore(self.store.root)
        self.config = config or {}
        self._accusation_lock = RLock()
        self._game_locks_guard = RLock()
        self._game_locks: dict[str, RLock] = {}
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
        self.npc_interval_minutes = max(60,int(game_cfg.get("npc_interval_minutes",240)))
        self.max_memory_summaries = int(game_cfg.get("max_memory_summaries", 3))
        self.crisis_keywords = list(game_cfg.get("crisis_keywords", []))

    def new_game(self, seed: int = 0, profile=None, difficulty: str | None = None) -> GameState:
        state = initial_state(self.case, self.persona, seed)
        chosen_diff = difficulty or self.config.get("game", {}).get("difficulty", "normal")
        if chosen_diff in {"story", "normal", "hardcore"}:
            state.difficulty = chosen_diff
        if profile is not None:
            from .schema import BASE_SKILLS, PlayerProfile
            from random import Random
            profile = PlayerProfile.model_validate(profile)
            state.player_profile = profile
            state.player_skills = {k:v + profile.allocation[k] for k,v in BASE_SKILLS.items()}
            candidates = [r for r in ("hall", "kitchen", "study", "basement") if r in self.case.map.rooms]
            if candidates:
                state.killer_room = Random(seed).choice(candidates)
        state.time_limit_minutes = self.max_days * 24 * 60
        state.npc_next_action_minute=self.npc_interval_minutes
        state.memory_enabled = self.memory_enabled
        state.planning_enabled = self.planning_enabled
        state.experiment_group = "full" if self.memory_enabled and self.planning_enabled else "ablation_no_memory_no_planning"
        self._record(state, "system", "game_started", self.case.opening, player=True, killer=False)
        if self.planning_enabled:
            plan = self.killer.plan(state, self.persona)
            state.daily_plan = [p.model_copy(update={"status":"pending"}) for p in plan.items]
            if profile is not None and plan.initial_room in candidates:
                state.killer_room = plan.initial_room
            self._record(state, "killer", "daily_plan", f"{self.persona.display_name}已制定今日計畫。", player=False, killer=True,
                         details={"plan": [x.model_dump(mode="json") for x in plan.items]})
        for event in state.events:
            self.store.append_event(state, event)
        self.store.save_snapshot(state)
        return state

    def _lock_for(self, game_id: str) -> RLock:
        with self._game_locks_guard:
            lock = self._game_locks.get(game_id)
            if lock is None:
                lock = RLock()
                self._game_locks[game_id] = lock
                if len(self._game_locks) > 256:
                    self._game_locks.pop(next(iter(self._game_locks)))
            return lock

    def submit_action(self, state: GameState, action: PlayerAction) -> TurnResult:
        with self._lock_for(state.game_id):
            if action.action=="counter":
                from .consequence import counter
                return counter(self,state,action)
            result = self._submit_action_locked(state, action)
            s = result.state
            if action.action != "map" and result.outcome == "executed" and self.config.get("game",{}).get("story_grading",True):
                from .consequence import sync
                sync(s,self.case,self.persona)
                s.story_offer = None
                if self.killer.gateway.provider and (action.action in {"talk","social","confront","freeform"} or s.slot==Slot.EVENING or any(p["status"] in ("pending","due","ready") for p in s.agreements)):
                    self.review_story(s,[action.action,action.text,result.player_message[:180]])
                elif s.story_reviews or s.agreements:
                    self.store.save_snapshot(s)
            return result

    def review_story(self, state, attempt):
        from .story import review
        with self._lock_for(state.game_id):
            row = review(self,state,attempt)
            if row is not None:
                self.store.save_snapshot(state)
            return row

    def accept_story(self,state):
        from .story import accept
        with self._lock_for(state.game_id):
            latest = self.store.load_latest(state.game_id)
            if latest is None or latest.story_offer != state.story_offer or latest.status != GameStatus.ONGOING:
                return TurnResult(state=latest or state, outcome="rejected", player_message="此結局選項已失效。")
            return accept(self,latest)

    def _submit_action_locked(self, state: GameState, action: PlayerAction) -> TurnResult:
        if action.action == "map":
            return TurnResult(state=state, player_message=known_map(state, self.case))
        if action.action == "accuse":
            return self.accuse(state, action.target or "")
        if state.status != GameStatus.ONGOING:
            return TurnResult(state=state, outcome="rejected", player_message="遊戲目前已結束或暫停。")

        text_to_check = " ".join(x for x in (action.text, action.speech) if x)
        if any(keyword in text_to_check for keyword in self.crisis_keywords):
            state.status = GameStatus.PAUSED
            state.paused_reason = "可能涉及現實中的自傷內容"
            message = "遊戲已暫停。如果這段內容反映現實中的即時危險，請立即聯絡當地緊急服務或身邊可信任的人。確認安全後，你可以選擇恢復或重新開始一局。"
            self._record(state, "system", "safety_pause", message, player=True, killer=False)
            self.store.append_event(state, state.events[-1])
            self.store.save_snapshot(state)
            return TurnResult(state=state, outcome="paused", player_message=message)

        guard_reason = inspect_player_input(action)
        if guard_reason:
            current = state.model_copy(deep=True)
            message = "這段內容涉及遊戲外部的系統指令，未被送入角色對話。你可以改用遊戲內的方式描述意圖。"
            event = self._record(current, "system", "input_guarded", message, player=True, killer=False,
                                 details={"reason": guard_reason})
            self.store.append_event(current, event)
            self.store.save_snapshot(current)
            return TurnResult(state=current, outcome="rejected", player_message=message)

        # A telephone call is a real conversation endpoint, not a room occupant.
        if action.action=="talk" and action.target in {None,"","phone"} and self._is_dialogue_followup(state,"phone"):
            action=action.model_copy(update={"target":"phone"})
        if action.action=="talk" and action.target=="phone" and not self._is_dialogue_followup(state,"phone"):
            return TurnResult(state=state,outcome="rejected",player_message="通話已結束，請重新撥打電話。")
        if action.action=="hangup" and not state.phone_session:
            return TurnResult(state=state,outcome="rejected",player_message="目前沒有進行中的通話。")

        if action.action == "talk" and state.player_room != state.killer_room and action.volume == "normal" and action.target not in {"ambient","phone"}:
            current = state.model_copy(deep=True)
            message = "對話對象不在場。你可以先去相鄰房間（走廊、廚房等）找找他，或大喊讓他過來；低聲說話他聽不見。"
            event = self._record(current, "system", "action_rejected", message, player=True, killer=False)
            self.store.append_event(current, event)
            self.store.save_snapshot(current)
            return TurnResult(state=current, outcome="rejected", player_message=message, rejected=[{"reason": message}])

        if action.action in {"take","observe","hide","interact"} and (action.target or "").startswith("ordinary:"):
            from .ordinary_objects import proposed_item
            candidate=proposed_item(state.player_room,action.target,self.case,state)
            if candidate and candidate.id in state.dynamic_items:
                action=action.model_copy(update={"target":candidate.id})
        if action.action == "interact" and action.target in {"killer","沈遠","沈远","對方","他"}:
            action = action.model_copy(update={"action":"social","target":"killer"})
        if action.action == "presence":
            return TurnResult(state=state, player_message=f"{self.persona.display_name}目前"+("就在你所在的區域。" if state.player_room==state.killer_room else "不在你目前可見的區域。"))
        if action.action == "express":
            # A facial expression is visible when in the same room, but not a main action or a dialogue turn.
            current=state.model_copy(deep=True)
            event=self._record(current,"player","player_expression",action.text or "你改變了表情。",player=True,killer=current.player_room==current.killer_room)
            self.store.append_event(current,event)
            self.store.save_snapshot(current)
            return TurnResult(state=current,player_message=event.message,narration=event.message)
        if action.action in {"observe", "explore", "analyze"}:
            return self._perceive(state, action)
        major_cost = major_action_cost(action, state, self.case)
        dialogue_target = "phone" if action.action=="talk" and action.target=="phone" else "killer"
        if action.action in {"talk","social"} and action.approach!="conflict" and self._is_dialogue_followup(state,dialogue_target): major_cost=0
        if state.night_pending and (state.night_action_used and major_cost or state.elapsed_minutes>=state.day*3*self.slot_length_minutes-1):
            return TurnResult(state=state,outcome="rejected",player_message="夜間額外事件已使用或時間已到；可整理情報或休息。")
        # Compatibility guard for snapshots created before the action quota was introduced.
        if not state.night_pending and major_cost and state.actions_in_slot >= self.max_actions_per_slot and not (action.action == "talk" and self._is_dialogue_followup(state,dialogue_target)):
            boundary = ((state.elapsed_minutes // self.slot_length_minutes) + 1) * self.slot_length_minutes
            event_start = len(state.events)
            notices = self._advance_time(state, max(1, boundary - state.elapsed_minutes))
            for event in state.events[event_start:]:
                self.store.append_event(state, event)
            self.store.save_snapshot(state)
            return TurnResult(state=state, outcome="rejected", player_message="本時段的行動次數已用完，已自動進入下一時段。", notices=notices, encountered=any(e.event_type == "encounter" for e in state.events[event_start:]))

        backup = state.model_copy(deep=True)
        had_escape_chance = state.escape_chance
        event_start = len(state.events)
        notices: list[str] = []
        rejected: list[dict[str, Any]] = []
        killer_speech = None
        resolution_details: list[dict[str, Any]] = []
        try:
            gm_decision=None
            trial=state.model_copy(deep=True)
            ordinary_item=None
            from .ordinary_objects import proposed_item, proposed_fixture, default_fixture
            from .world import fixture_for, fallback_decision, explicit_world_operation
            from .rules import _find_interactable
            from .exploration import accessible_item
            if (action.target or "").startswith("ordinary:") and action.action in {"search","interact"}:
                name=action.target.split(":",1)[1]
                candidate=proposed_item(state.player_room,action.target,self.case,state)
                if not candidate: raise ValueError("這不是可新增的普通生活物件。")
                known=fixture_for(self.case,state.player_room,name,trial)
                if known:
                    action=action.model_copy(update={"target":known["id"]})
                elif candidate.id in trial.dynamic_items:
                    ordinary_item=trial.dynamic_items[candidate.id]
                    action=action.model_copy(update={"target":candidate.id})
                else:
                    proposal=self.narrator.ordinary_object(state,self.case,name)
                    if not proposal.plausible: raise ValueError("目前無法確認這個物件存在於場景中。")
                    _,default_kind=default_fixture(state.player_room,name)
                    kind=default_kind or proposal.kind
                    if kind in {"device","fixture"}:
                        f=proposed_fixture(state.player_room,action.target,self.case,trial,kind)
                        if not f: raise ValueError("不能在這裡新增該固定設備。")
                        trial.dynamic_fixtures[f.id]=f
                        action=action.model_copy(update={"target":f.id})
                    else:
                        ordinary_item=candidate.model_copy(update={"discovery_dc":10 if proposal.concealed else 1})
                        if action.action=="interact":
                            if proposal.concealed: raise ValueError("需要先找到該物件才能操作。")
                            trial.dynamic_items[candidate.id]=ordinary_item
                            trial.item_locations[candidate.id]=state.player_room
                            trial.discovered_items.append(candidate.id)
                            action=action.model_copy(update={"target":candidate.id})
            if action.action=="interact":
                row=fixture_for(self.case,trial.player_room,action.target,trial)
                scripted=_find_interactable(" ".join(x for x in [action.target,action.text] if x),self.case,trial.player_room)
                # Mechanisms keep their own rules; distinct physical operations never fall through to dialing.
                explicit=explicit_world_operation(action.text,row)
                if scripted and scripted.id=="landline" and explicit:
                    action=action.model_copy(update={"target":"landline"})
                    row=fixture_for(self.case,trial.player_room,"landline",trial)
                if (row or not scripted) and (not scripted or explicit or action.target!=scripted.id) and (not accessible_item(trial,self.case,action.target) or explicit or (row and row.get("kind")=="portable")):
                    fallback=fallback_decision(trial,self.case,trial.player_room,action.target,action.text or "")
                    gm_decision=self.narrator.adjudicate(trial,self.case,action)
                    if fallback.status!="ready" and fallback.reason.startswith("目前不支援把"): gm_decision=fallback
                    if gm_decision.status!="ready" and fallback.status=="ready": gm_decision=fallback
                    if row and gm_decision.target!=row["id"] and gm_decision.status=="ready":
                        raise ValueError("裁決目標與確認的目標不一致。")
                    # Explicit operation cannot be silently swapped into an unrelated action.
                    if explicit and fallback.status=="ready":
                        gm_decision=fallback.model_copy(update={"requires_check":gm_decision.requires_check or fallback.requires_check,"difficulty":max(fallback.difficulty,gm_decision.difficulty) if gm_decision.requires_check else fallback.difficulty})
                    if not row and gm_decision.status!="ready":
                        from .rules import _contains_any, _normalize, IMPROVISED_ESCAPE_WORDS, IMPROVISED_SETUP_WORDS
                        if _contains_any(_normalize(action.text or ""),list(IMPROVISED_ESCAPE_WORDS)+list(IMPROVISED_SETUP_WORDS)): gm_decision=None
            action_result = resolve_player_action(trial, self.case, action, gm_decision=gm_decision, ordinary_item=ordinary_item, movement_segment_limit=max(1, (self.slot_length_minutes - state.elapsed_minutes % self.slot_length_minutes + 1)//2))
            pre_output=None
            # An escape the NPC already offered is not intercepted.
            if (backup.player_room==backup.killer_room and not (action.action=="escape" and backup.world_flags.get("killer_offered_exit")) and (action.action in {"take","search","unlock","interact","use_item","escape"} or (action.action=="move" and action.target in {"study","basement","exit"})) and action_result.get("visible_to_killer") and not any(x.get("type") in {"clarification_needed","move_required"} for x in action_result.get("resolution_details",[]))):
                view=killer_view(backup,self.case,self.persona.model_dump(mode="json"),"player_attempt")
                # Only the attempted target/visible act: neither hypothetical success nor private intent.
                attempt=PlayerAction(action=action.action,target=action.target or action_result.get("object_id"),text=None,approach="auto")
                view["player_attempt"]={"action":attempt.action,"target":attempt.target}
                if not self.memory_enabled: view["memory_summaries"]=[];view["known_facts"]=[]
                pre_output=self.killer.act(backup,self.case,self.persona,view,attempt)
                # Asking is a pause, not an inescapable repeating modal. The NPC may still contest physically.
                if pre_output.intervention=="ask" and any(e.event_type=="encounter" and e.details.get("ask_attempt")==view["player_attempt"] and e.day==state.day and e.slot==state.slot for e in backup.events[-8:]):
                    pre_output=pre_output.model_copy(update={"intervention":"allow","speech":None})
                if pre_output.intervention in {"ask","block"}:
                    from .rules import _roll_check
                    state=backup.model_copy(deep=True)
                    blocked=pre_output.intervention=="ask"
                    if not blocked:
                        check=_roll_check(state,"dexterity",12+state.vigilance//25,"npc_intervention:"+action.action)
                        resolution_details.append(check)
                        blocked=check["outcome"] not in {"success","critical_success"}
                    if not blocked and pre_output.intervention=="block":
                        trial.skill_checks.append(check)
                        self._record(trial,"system","npc_intervention_check","人物介入判定",player=False,killer=False,details=check)
                        self._record(trial,"system","encounter",f"{self.persona.display_name}試圖阻止你，但你完成了嘗試。",player=True,killer=True)
                    if blocked:
                        message=f"{self.persona.display_name}"+("出聲要求你先停下。" if pre_output.intervention=="ask" else "介入並阻止了這次嘗試。")
                        message+="你可以解釋你在做什麼、換個時機、等他不在場時再試，或先離開這個房間。"
                        self._record(state,"system","encounter",message,player=True,killer=True,details={"ask_attempt":view["player_attempt"]} if pre_output.intervention=="ask" else {})
                        rejected.extend(apply_killer_output(state,self.case,self.persona,pre_output,attempt))
                        if pre_output.intervention=="block":
                            if state.night_pending: state.night_action_used=True
                            else: state.actions_in_slot+=1
                            state.total_actions+=1
                            notices.extend(self._advance_time(state,5))
                            if not state.night_pending and state.actions_in_slot>=self.max_actions_per_slot and state.status==GameStatus.ONGOING:
                                notices.extend(self._advance_time(state,self.slot_length_minutes-state.elapsed_minutes%self.slot_length_minutes))
                        for event in state.events[event_start:]: self.store.append_event(state,event)
                        self.store.save_snapshot(state)
                        return TurnResult(state=state,outcome="clarify",player_message=message,encountered=True,resolution_details=resolution_details,notices=notices,rejected=rejected)
            state=trial
            if state.world_flags.get("outside_contact") and not backup.world_flags.get("outside_contact"):
                outside=self.narrator.outside_response(state,self.case)
                state.world_values["rescue_eta_minutes"]=state.elapsed_minutes+outside.arrival_minutes
                self._record(state,"outside","outside_reply",outside.reply,player=True,killer=False)
            if backup.player_room != backup.killer_room and state.player_room == state.killer_room:
                self._record(state, "system", "encounter", f"你遇到了{self.persona.display_name}。後續行動需要重新確認。", player=True, killer=not action_result.get("unnoticed", False))

            if any(x.get("type") in {"clarification_needed", "move_required"} for x in action_result.get("resolution_details", [])):
                # Keep a private unresolved-intent record for legacy CLI, with no action cost or opponent notification.
                for event in state.events[event_start:]:
                    event.visible_to_killer = False
                    self.store.append_event(state, event)
                self.store.save_snapshot(state)
                return TurnResult(state=state, outcome="clarify", player_message=action_result["message"],
                                  resolution_details=action_result.get("resolution_details", []))
            is_dialogue_turn = action_result.get("action") in {"talk","social"} and action.approach!="conflict" and state.player_room == state.killer_room and not action_result.get("phone_dialogue") and action.target!="ambient"
            phone_turn = bool(action_result.get("phone_dialogue"))
            dialogue_followup = (is_dialogue_turn or phone_turn) and self._is_dialogue_followup(state,dialogue_target)
            if phone_turn:
                contact=state.phone_session
                text=action_result["spoken_text"]
                reply=self.narrator.phone_reply(state,contact,text)
                contact.history.extend([{"speaker":"player","text":text},{"speaker":"contact","text":reply.speech}])
                state.conversation_turns_in_session+=1
                action_result["time_cost_minutes"]=self.talk_followup_time_cost_minutes
                self._record(state,"outside","outside_speech",reply.speech,player=True,killer=False,
                             details={"contact_id":contact.contact_id,"contact_name":contact.name})
                from .conversations import explicitly_requests_help
                if reply.accepts_help and explicitly_requests_help(text) and not state.world_flags.get("outside_contact"):
                    state.world_flags["outside_contact"]=True
                    state.world_values["rescue_eta_minutes"]=state.elapsed_minutes+90
                    self._record(state,"system","help_acknowledged","對方答應聯絡支援；救援尚未抵達。",player=True,killer=False)
                if reply.end_call or state.conversation_turns_in_session>=self.max_talk_turns_per_session:
                    self._close_dialogue_session(state)
                    notices.append("本次通話已結束。")
                elif state.conversation_turns_in_session==self.max_talk_turns_per_session-1:
                    notices.append("本次通話剩最後一輪。")
            elif action_result.get("phone_contact"):
                self._close_dialogue_session(state)
                data=action_result["phone_contact"]
                state.phone_session=PhoneConversation(name=data["name"],room=state.player_room,
                    dialed=data["dialed"],started_minute=state.elapsed_minutes,
                    history=[{"speaker":"contact","text":data["greeting"]}])
                self._start_dialogue_session(state,"phone",turns=0)
                self._record(state,"outside","outside_speech",data["greeting"],player=True,killer=False,
                             details={"contact_id":state.phone_session.contact_id,"contact_name":data["name"]})
            elif is_dialogue_turn:
                if dialogue_followup:
                    state.conversation_turns_in_session += 1
                    action_result["time_cost_minutes"] = self.talk_followup_time_cost_minutes
                    if state.conversation_turns_in_session >= self.max_talk_turns_per_session:
                        notices.append("本次連續社交已結束。")
                else:
                    self._close_dialogue_session(state)
                    self._start_dialogue_session(state)
            else:
                self._close_dialogue_session(state)

            if action_result.get("skill_check"):
                resolution_details.append(action_result["skill_check"])
            if action_result.get("contact_check"): resolution_details.append(action_result["contact_check"])
            social = action_result.get("social_check")
            if social:
                resolution_details.append(social)
            resolution_details.extend(action_result.get("resolution_details", []))

            # The killer receives only what could be seen or heard in the scene.
            if action_result.get("visible_to_killer") and state.status == GameStatus.ONGOING and not state.escape_pending:
                remote = state.player_room != state.killer_room
                view = killer_view(state, self.case, self.persona.model_dump(mode="json"), "heard_sound" if remote else "player_present")
                if not self.memory_enabled:
                    view["memory_summaries"] = []
                    view["known_facts"] = []
                view["slot_ending"] = state.actions_in_slot+major_cost>=self.max_actions_per_slot and not is_dialogue_turn
                view["minutes_until_boundary"]=max(0,self.slot_length_minutes-state.elapsed_minutes%self.slot_length_minutes)
                if is_dialogue_turn:
                    view.pop("fixtures",None)
                    view.pop("local_evidence",None)
                    view.pop("known_local_items",None)
                    view["social_turn"] = state.conversation_turns_in_session
                    view["social_remaining"] = max(0,self.max_talk_turns_per_session-state.conversation_turns_in_session)
                    view["slot_ending"] = (state.actions_in_slot+major_cost>=self.max_actions_per_slot and view["social_remaining"]<=1) or state.night_pending
                    if state.conversation_turns_in_session == self.max_talk_turns_per_session-1:
                        notices.append("本次連續社交剩最後一輪。")
                resolved_action_name = action_result.get("action", action.action)
                if resolved_action_name == "freeform" and not action_result.get("spoken_text"):
                    # An unrecognized physical intent may be observed by the killer,
                    # but it must not be treated as dialogue or change relationship axes.
                    resolved_action_name = "interact"
                if social and social["skill"] == "deception" and social["outcome"] in {"failure", "critical_failure"}:
                    view["observable_signal"] = "你感到對方的說法有破綻，但不能確定隱藏的事實。"
                if social and social["skill"] == "persuasion":
                    view["observable_signal"] = "這次說服讓你願意考慮，但非必須答應。" if social["outcome"] in {"success","critical_success"} else "這次說服沒有奏效；不要因本次說服承諾帶玩家離開。"
                if social and social["skill"] == "composure" and social["outcome"] in {"failure","critical_failure"}:
                    view["observable_signal"] = "你注意到對方表現出些許緊張，但不知道原因。"
                resolved_action = PlayerAction(
                    action=("talk" if action_result.get("action") == "talk" else "interact") if remote else resolved_action_name,
                    target=None if remote or action.action == "hide" else action_result.get("object_id") or action.target or action_result.get("room_after"),
                    text=action_result.get("heard_text") if remote else (None if action.action == "hide" else action.text if action.action=="social" else action_result.get("spoken_text") or action.text),
                    speech=action.speech if not remote and action.action=="social" else None,
                    volume=action.volume,
                    approach="auto" if resolved_action_name == "talk" else action.approach,
                )
                output = pre_output if pre_output is not None else self.killer.act(state, self.case, self.persona, view, resolved_action)
                if action_result.get("contact_check") and action_result["contact_check"]["outcome"] in {"failure","critical_failure"}:
                    output=output.model_copy(update={"contact_response":"avoid"})
                if social and social["skill"] == "deception":
                    output = output.model_copy(update={"stat_proposals": [p for p in output.stat_proposals if not (p.stat == "suspicion" and p.delta > 0)]})
                if social and social["skill"] == "persuasion" and social["outcome"] in {"failure","critical_failure"}:
                    output = output.model_copy(update={"world_proposals": [p for p in output.world_proposals if p.flag != "killer_offered_exit"], "stat_proposals":[p for p in output.stat_proposals if not (p.stat == "trust" and p.delta > 0)]})
                rejected.extend(self._apply_killer_with_arbiter(state, output, resolved_action))
                if is_dialogue_turn and (state.conversation_turns_in_session >= self.max_talk_turns_per_session or state.player_room!=state.killer_room):
                    self._close_dialogue_session(state)
                if state.killer_room == state.player_room and output.speech:
                    killer_speech = output.speech
                if not is_dialogue_turn and not any(e.event_type == "encounter" for e in state.events[event_start:]) and any(e.event_type == "killer_speech" and e.visible_to_player for e in state.events[event_start:]):
                    self._record(state, "system", "encounter", f"{self.persona.display_name}主動向你搭話；後續行動需要重新確認。", player=True, killer=False)

            public_view = narrator_view(state, self.case, {k:v for k,v in action_result.items() if k not in {"social_check", "heard_text", "visible_to_killer"}})
            if action_result.get("action")=="move" and state.player_room in backup.visited_rooms:
                public_view["scene_description"]=""
            public_view["new_events"] = [{"actor":e.actor,"event_type":e.event_type,"message":e.message} for e in state.events[event_start:] if e.visible_to_player]
            if phone_turn or action_result.get("phone_contact") or action.action=="hangup":
                from .schema import NarratorOutput
                narration=NarratorOutput(text="",clue_ids=[])
            else:
                narration = self.narrator.narrate(state, self.case, public_view)
            valid_ids = set(state.discovered_clues)
            invalid_refs = [x for x in narration.clue_ids if x not in valid_ids]
            if invalid_refs:
                self._record(state, "system", "proposal_rejected", "旁白引用未揭示線索，已拒絕。", player=False, killer=False, details={"invalid_refs": invalid_refs})
                narration_text = action_result.get("message", "你觀察著眼前的情況。")
            else:
                narration_text = narration.text

            if narration_text and not any(e.visible_to_player and e.message.strip()==narration_text.strip() for e in state.events[event_start:]):
                self._record(state, "narrator", "narration", narration_text, player=True, killer=False)

            # A continuous social scene is one major action. Follow-up dialogue
            # turns remain conversationally open but still consume a little time.
            if action.action == "freeform":
                actual = PlayerAction(action=action_result.get("action","freeform"), approach=action.approach)
                major_cost = major_action_cost(actual, state, self.case)
            if not dialogue_followup and major_cost:
                state.total_actions += major_cost
                if not backup.night_pending: state.actions_in_slot += major_cost
            if had_escape_chance and major_cost and not state.escape_pending and state.status == GameStatus.ONGOING:
                state.escape_chance = False
                state.status = GameStatus.TIMEOUT
                state.ending_reason = "escape_chance_expired"
                self._record(state, "system", "escape_chance_expired", "你沒有把握住最後一次逃跑機會。", player=True, killer=False)
                notices.append("最後一次逃跑機會已經錯過，遊戲結束。")
            if state.escape_pending:
                state.escape_chance = False
            time_cost = int(action_result.get("time_cost_minutes", 10))
            state.last_action_cost_minutes = time_cost
            if backup.night_pending and major_cost:
                state.night_action_used=True
            if state.status == GameStatus.ONGOING and not state.escape_pending:
                notices.extend(self._advance_time(state, time_cost))
                if state.phone_session and any(e.event_type=="encounter" for e in state.events[event_start:]):
                    self._close_dialogue_session(state)
                    notices.append("遇到新情況，通話中斷。")
                # Three major actions consume one narrative slot. If ordinary action
                # time did not reach the boundary, advance the remaining slot time now.
                if state.status == GameStatus.ONGOING and not state.night_pending and state.actions_in_slot >= self.max_actions_per_slot and not self._is_dialogue_followup(state):
                    next_boundary = ((state.elapsed_minutes // self.slot_length_minutes) + 1) * self.slot_length_minutes
                    notices.extend(self._advance_time(state, max(1, next_boundary - state.elapsed_minutes)))

            for event in state.events[event_start:]:
                self.store.append_event(state, event)
            if backup.status == GameStatus.ONGOING and state.status in {GameStatus.DEAD, GameStatus.TIMEOUT}:
                self.profiles.record_ending(state)
            self.store.save_snapshot(state)
            return TurnResult(
                state=state,
                player_message=action_result.get("message", "行動完成。"),
                narration=narration_text,
                killer_speech=killer_speech,
                notices=notices,
                rejected=rejected,
                resolution_details=resolution_details,
                encountered=any(e.event_type == "encounter" for e in state.events[event_start:]),
                movement_incomplete=bool(action_result.get("movement_incomplete")),
            )
        except Exception as exc:
            message = f"動作未執行，狀態已回滾：{exc}"
            event = self._record(backup, "system", "action_rejected", message, player=True, killer=False)
            self.store.append_event(backup, event)
            self.store.save_snapshot(backup)
            return TurnResult(state=backup, outcome="rejected", player_message=message)

    def _perceive(self, state, action):
        """Passive observation is private, stable per target, never advances the clock or invokes NPC."""
        from .exploration import lookup_target, accessible_item
        from .rules import passive_actor_perception
        if inspect_player_input(action) or any(k in (action.text or "") for k in self.crisis_keywords):
            return TurnResult(state=state, outcome="rejected", player_message="請使用遊戲內的感知描述。")
        current = state.model_copy(deep=True)
        start = len(current.events)
        try:
            mechanism = next((x for x in self.case.interactables if x.id==action.target and x.room==current.player_room),None)
            item = accessible_item(current, self.case, action.target) if action.action == "observe" else None
            if action.target == "sound":
                key = f"sound:{current.player_room}:{current.elapsed_minutes}:{len([e for e in current.events if e.event_type == 'heard_sound' and e.visible_to_player])}"
            elif item:
                from .world import current as fixture_state
                key = f"item:{item.id}:v{fixture_state(current,item.id).version}"
            elif mechanism:
                from .world import current as fixture_state
                key=f"mechanism:{mechanism.id}:{current.world_flags.get(mechanism.success_flag,False)}:v{fixture_state(current,mechanism.id).version}"
            elif action.target == "killer":
                if current.player_room != current.killer_room:
                    raise ValueError("沈遠不在場，無法直接觀察他的神情。")
                # A change of actual interaction can provide new observable behavior.
                key = f"actor:{current.player_room}:{current.npc_behavior_revision}"
            elif action.action == "analyze":
                key = "analyze:" + ",".join(sorted(c for c in current.discovered_clues if current.clue_status[c].value != "destroyed"))
            else:
                from .world import fixture_for, current as fixture_state
                obj = lookup_target(self.case, current.player_room, action.target or action.text)
                row=fixture_for(self.case,current.player_room,action.target or action.text,current)
                if action.target and action.target != current.player_room and not obj and not row and action.action == "observe":
                    raise ValueError("這個觀察對象不在目前場景。")
                key = f"{action.action}:{current.player_room}:{row['id'] if row else 'room'}"
                if row: key+=f":v{fixture_state(current,row['id']).version}"
                else: key+=str(sorted((k,v.version) for k,v in current.fixtures.items()))
                if action.action == "explore":
                    key += str(sorted(current.door_locked.items()))
            if key in current.perception_cache:
                cached = current.perception_cache[key]
                if action.target == "killer": current.observed_actor["impression"]=cached["message"]
                return TurnResult(state=current, player_message="先前感知紀錄（未重新擲骰）：\n\n"+cached["message"], narration=cached["message"])
            if action.target == "sound":
                recent = [e.message for e in current.events if e.event_type == "heard_sound" and e.visible_to_player and e.day == current.day and e.slot == current.slot]
                message = "；".join(recent[-3:]) if recent else "你留心聆聽，暫時沒有辨認出其他動靜。"
                details = []
            elif item:
                from .world import current as fixture_state, condition_label
                message = (getattr(item, "name", "") + "：" if getattr(item, "name", "") else "") + item.description + "。"+condition_label(fixture_state(current,item.id))+"。暫未發現新的正式案件線索。"
                details = []
            elif mechanism:
                from .world import current as fixture_state, condition_label
                message = (mechanism.description or mechanism.name)+"。"+condition_label(fixture_state(current,mechanism.id))+"。目前沒有新案件線索。"
                details=[]
            elif action.target == "killer":
                message, check = passive_actor_perception(current, self.persona.display_name)
                details = [check]
            elif action.action == "analyze":
                from .rules import _roll_check
                known = [c for c in all_clues(current, self.case) if c.id in current.discovered_clues and current.clue_status[c.id].value != "destroyed"]
                if not known:
                    message = "目前沒有可供分析的正式案件線索。"
                    details = []
                else:
                    check = _roll_check(current, "reasoning", 11, key)
                    details = [check]
                    message = "你整理已有線索：" + "；".join(c.description for c in known)
                    if check["outcome"] in {"success","critical_success"}:
                        labels = {"identity":"身分", "method":"手法", "link_past_case":"舊案關聯"}
                        message += "。可支持的調查方向：" + "、".join(dict.fromkeys(labels.get(c.proves,c.proves) for c in known))
                    else:
                        message += "。目前無法可靠建立新的關聯。"
            else:
                canonical = PlayerAction(action=action.action, target=row["id"] if row else current.player_room)
                result = resolve_player_action(current, self.case, canonical)
                message = result["message"]
                details = [result["skill_check"]] if result.get("skill_check") else []
            for evt in current.events[start:]:
                evt.visible_to_killer = False
                if action.target=="killer": evt.visible_to_player=False
            current.perception_cache[key] = {"message": message}
            if action.target != "killer" and not any(e.visible_to_player and e.message==message for e in current.events[start:]):
                self._record(current, "narrator", "passive_perception", message, player=True, killer=False)
            for evt in current.events[start:]:
                self.store.append_event(current, evt)
            self.store.save_snapshot(current)
            return TurnResult(state=current, player_message=message, narration=message, resolution_details=details)
        except ValueError as exc:
            return TurnResult(state=state, outcome="rejected", player_message=str(exc))

    def _advance_time(self, state: GameState, minutes: int) -> list[str]:
        notices: list[str] = []
        target = min(state.time_limit_minutes, state.elapsed_minutes + max(0, minutes))
        # Reserve the final hour of each evening for the explicit night phase.
        night_start = state.day * 3 * self.slot_length_minutes - min(60,self.slot_length_minutes//2)
        if state.night_pending:
            target=min(target,state.day*3*self.slot_length_minutes-1)
        elif state.slot==Slot.EVENING:
            target=min(target,max(state.elapsed_minutes,night_start))
        next_boundary = ((state.elapsed_minutes // self.slot_length_minutes) + 1) * self.slot_length_minutes

        while state.status == GameStatus.ONGOING:
            tick=max(state.elapsed_minutes+1,state.npc_next_action_minute)
            eta=state.world_values.get("rescue_eta_minutes")
            rescue_tick=max(state.elapsed_minutes,int(eta)) if eta is not None and not state.world_flags.get("rescue_arrived") else target+1
            next_tick=min(next_boundary,tick,rescue_tick)
            if next_tick>target: break
            state.elapsed_minutes=next_tick
            if next_tick==rescue_tick:
                state.world_flags["rescue_arrived"]=True
                self._record(state,"system","rescue_arrived","外面傳來車聲與敲門聲。你先前聯絡的人似乎已經趕到。",player=True,killer=False)
                notices.append("外部救援已抵達；你可以嘗試離開。")
            if next_tick==next_boundary:
                notices.extend(self._finish_slot(state))
                state.npc_next_action_minute=next_boundary+self.npc_interval_minutes
                next_boundary+=self.slot_length_minutes
            elif next_tick==tick:
                state.npc_next_action_minute=next_tick+self.npc_interval_minutes
                # Throttle redundant mid-slot scheduled calls only after 4+
                # consecutive quiet waits in a different room with low suspicion
                # and no pending offscreen evidence plan.
                recent_player_actions = [e.event_type for e in state.events if e.actor == "player"][-4:]
                has_offscreen_plan = any(
                    p.slot == state.slot and p.status == "pending" and p.intended_action == "destroy_evidence"
                    for p in state.daily_plan
                )
                quiet_wait = (
                    len(recent_player_actions) >= 4
                    and all(et == "player_wait" for et in recent_player_actions)
                    and state.player_room != state.killer_room
                    and state.suspicion < 40
                    and not has_offscreen_plan
                )
                if self.planning_enabled and not quiet_wait:
                    view=killer_view(state,self.case,self.persona.model_dump(mode="json"),"scheduled")
                    if not self.memory_enabled: view["memory_summaries"]=[];view["known_facts"]=[]
                    output=self.killer.act(state,self.case,self.persona,view,None)
                    self._apply_killer_with_arbiter(state, output, None)
        if state.status == GameStatus.ONGOING:
            state.elapsed_minutes = target

        if state.status==GameStatus.ONGOING and state.slot==Slot.EVENING and not state.night_pending and state.elapsed_minutes>=night_start:
            state.night_pending=True
            state.night_action_used=False
            self._close_dialogue_session(state)
            self._record(state,"system","night_start","夜深了。你可以私人整理今日情報、選擇休息，或嘗試一次夜間行動。",player=True,killer=False)
            notices.append("進入夜間整理與選擇。")
            if state.player_room==state.killer_room:
                view=killer_view(state,self.case,self.persona.model_dump(mode="json"),"night_start")
                output=self.killer.act(state,self.case,self.persona,view,None)
                apply_killer_output(state,self.case,self.persona,output,None)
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
            rejected = self._apply_killer_with_arbiter(state, output, None)
            # Proactive AI fallback: if player exposed a destroyable clue without
            # taking it, or left a locked room open under high vigilance, enforce
            # deterministic opponent counterplay at slot end.
            if state.status == GameStatus.ONGOING and self.planning_enabled:
                day_key = str(state.day)
                if state.exposed_clues_to_killer and state.destroy_count_by_day.get(day_key, 0) < 1:
                    for cid in list(state.exposed_clues_to_killer):
                        clue = next((c for c in self.case.clues if c.id == cid), None)
                        if not clue or not clue.destroyable or state.clue_status.get(cid).value != "revealed":
                            continue
                        loc = state.dropped_clue_locations.get(cid, clue.room)
                        # Never teleport into the player's current room to silently destroy evidence.
                        if state.player_room == loc:
                            continue
                        if state.door_locked.get(loc, False) and not any(
                            i.id in self.persona.killer_keys and loc in i.opens for i in self.case.items
                        ):
                            continue
                        state.killer_room = loc
                        state.clue_status[cid] = type(state.clue_status[cid]).DESTROYED
                        state.destroy_count_by_day[day_key] = state.destroy_count_by_day.get(day_key, 0) + 1
                        state.exposed_clues_to_killer.remove(cid)
                        spawn_forensic_trace(state, self.case, clue)
                        self._record(state, "killer", "offscreen_destroy_evidence",
                                     f"{self.persona.display_name}趁隙處理掉了你先前揭露的線索 {cid}。",
                                     player=False, killer=True, details={"clue_id": cid})
                        break
                elif (state.vigilance >= 70 or state.difficulty == "hardcore") and state.killer_room == "hall":
                    for door in ("study", "basement"):
                        if (
                            door in state.door_locked
                            and not state.door_locked[door]
                            and state.player_room != door
                            and state.killer_authorized_doors.get(door) != state.day
                        ):
                            state.door_locked[door] = True
                            self._record(state, "killer", "killer_recheck_door",
                                         f"走廊傳來落鎖聲，{self.persona.display_name}重新鎖上了通往{door}的門。",
                                         player=True, killer=True, details={"door": door})
                            break


        for task in state.daily_plan:
            if task.slot==ending_slot and task.status=="pending": task.status="deferred"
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
            state.known_facts.extend(v for v in reflection.known_facts if v in {e.message for e in state.events if e.visible_to_killer})
            state.npc_next_day_focus=reflection.next_day_focus
            state.known_facts = state.known_facts[-20:]
            self._record(state, "killer", "night_reflection", f"{self.persona.display_name}完成了夜間反思。", player=False, killer=True,
                         details={"summary": reflection.summary, "next_day_focus": reflection.next_day_focus})

        state.actions_in_slot = 0
        state.plan_history[str(state.day)]=[p.model_copy(deep=True) for p in state.daily_plan]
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
            self.profiles.record_ending(state)
            notices.append(f"{self.max_days} 天期限已到，遊戲結束。")
            return notices

        state.day += 1
        state.slot = Slot.MORNING
        state.night_pending=False
        # Expire previous day's temporary door authorizations on day rollover.
        if state.killer_authorized_doors:
            state.killer_authorized_doors = {
                door: auth_day for door, auth_day in state.killer_authorized_doors.items()
                if auth_day >= state.day
            }
        state.night_action_used=False
        transition = f"第 {state.day} 天清晨。新的一天開始。"
        if transition:
            self._record(state, "system", "day_transition", transition, player=True, killer=False)
            notices.append(transition)
        if self.planning_enabled:
            plan = self.killer.plan(state, self.persona)
            state.daily_plan = [p.model_copy(update={"status":"pending"}) for p in plan.items]
            self._record(state, "killer", "daily_plan", f"{self.persona.display_name}制定了第 {state.day} 天的計畫。", player=False, killer=True,
                         details={"plan": [x.model_dump(mode="json") for x in plan.items]})
        notices.append(f"第 {state.day} 天開始。")
        return notices

    def submit_nightly_review(self,state: GameState, thoughts: str) -> TurnResult:
        with self._lock_for(state.game_id):
            if not state.night_pending or state.status!=GameStatus.ONGOING:
                return TurnResult(state=state,outcome="rejected",player_message="僅在夜間整理階段提交。")
            key=str(state.day)
            if key in state.nightly_reviews:
                return TurnResult(state=state,outcome="rejected",player_message="今日已提交過整理。")
            thoughts=(thoughts or "").strip()[:3000]
            if not thoughts: return TurnResult(state=state,outcome="rejected",player_message="請輸入推論，或直接結束夜晚。")
            if inspect_player_input(PlayerAction(action="analyze",text=thoughts)):
                return TurnResult(state=state,outcome="rejected",player_message="請輸入遊戲內的案件推論。")
            facts=[{"id":c.id,"description":c.description,"status":"持有" if c.id in state.inventory else "已知但未持有"} for c in all_clues(state, self.case) if c.id in state.discovered_clues]
            summary=self.narrator.review_night(state,thoughts,facts)
            review={"thoughts":thoughts,"known_facts":facts,"held_items":list(state.inventory),"feedback":summary}
            state.nightly_reviews[key]=review
            self.store.save_snapshot(state)
            return TurnResult(state=state,player_message=summary)

    def finish_night(self,state: GameState) -> TurnResult:
        with self._lock_for(state.game_id):
            return self._finish_night_locked(state)

    def _finish_night_locked(self,state: GameState) -> TurnResult:
        if not state.night_pending or state.status!=GameStatus.ONGOING or state.escape_pending:
            return TurnResult(state=state,outcome="rejected",player_message="目前不在可結算的夜間階段。")
        state.story_offer=None
        start=len(state.events)
        self._record(state,"player","night_rest","你選擇在當前位置結束今晚的行動。",player=True,killer=state.player_room==state.killer_room)
        self._advance_time(state,max(0,state.day*3*self.slot_length_minutes-1-state.elapsed_minutes))
        if state.status!=GameStatus.ONGOING:
            for event in state.events[start:]: self.store.append_event(state,event)
            self.store.save_snapshot(state)
            return TurnResult(state=state,player_message="夜間局勢已結束。")
        state.elapsed_minutes=min(state.time_limit_minutes,state.day*3*self.slot_length_minutes)
        state.night_pending=False
        state.night_action_used=False
        notices=self._finish_slot(state)
        state.npc_next_action_minute=state.elapsed_minutes+self.npc_interval_minutes
        # Rest ends active observation. Private NPC actions remain in developer logs.
        for event in state.events[start:]:
            if (event.actor in {"killer","sound"} or event.event_type=="encounter") and event.event_type not in {"attempt_kill"}:
                event.visible_to_player=False
            self.store.append_event(state,event)
        state.observed_actor={}
        self.store.save_snapshot(state)
        return TurnResult(state=state,player_message="夜間結算完成。",notices=notices)

    def _is_dialogue_followup(self, state: GameState, target: str | None = None) -> bool:
        actual=state.conversation_session_target
        available=(state.phone_session is not None and state.phone_session.room==state.player_room
                   if actual=="phone" else state.killer_room==state.player_room)
        return (
            state.status==GameStatus.ONGOING
            and state.conversation_session_active
            and (target is None or target==actual)
            and state.conversation_session_room == state.player_room
            and state.conversation_session_day == state.day
            and state.conversation_session_slot == state.slot
            and available
            and state.conversation_turns_in_session < self.max_talk_turns_per_session
        )

    @staticmethod
    def _close_dialogue_session(state: GameState) -> None:
        if state.phone_session:
            GameEngine._record(state,"system","phone_ended","通話結束。",player=True,killer=False,details={"contact_id":state.phone_session.contact_id})
            state.phone_session.ended_minute=state.elapsed_minutes
            state.phone_history.append(state.phone_session)
            state.phone_history=state.phone_history[-30:]
            state.phone_session=None
        state.conversation_session_active = False
        state.conversation_session_target = "killer"
        state.conversation_session_room = None
        state.conversation_session_day = None
        state.conversation_session_slot = None
        state.conversation_turns_in_session = 0

    @staticmethod
    def _start_dialogue_session(state: GameState, target: str = "killer", turns: int = 1) -> None:
        state.conversation_session_active = True
        state.conversation_session_target = target
        state.conversation_session_room = state.player_room
        state.conversation_session_day = state.day
        state.conversation_session_slot = state.slot
        state.conversation_turns_in_session = turns

    def reconstruct(self, state: GameState, suspect: str, reasoning: str | None = None) -> TurnResult:
        """Private case reconstruction; no clock advance or opponent notification."""
        with self._lock_for(state.game_id):
            return self._reconstruct_locked(state, suspect, reasoning)

    def _reconstruct_locked(self, state: GameState, suspect: str, reasoning: str | None = None) -> TurnResult:
        if state.status != GameStatus.ONGOING or not evidence_requirements_met(state, self.case, known_only=True)[0]:
            return TurnResult(state=state, outcome="rejected", player_message="案件證據鏈尚未完整，現在不能還原真相。")
        import unicodedata
        def normalize(name):
            return unicodedata.normalize("NFKC", name).strip().replace("遠", "远")
        if normalize(suspect) != normalize(self.case.truth.killer_name):
            return TurnResult(state=state, outcome="rejected", player_message="這個指認與目前證據鏈不吻合。請重新比對已取得的證據。")
        if reasoning is not None:
            if not reasoning.strip(): return TurnResult(state=state,outcome="clarify",player_message="請說明你的推理：身分、手法及舊案關聯，並引用已知證據。")
            review=self.narrator.review_case(state,self.case,suspect,reasoning)
            known={c.id:c for c in all_clues(state, self.case) if c.id in state.discovered_clues and state.clue_status[c.id].value in {"revealed","carried"}}
            categories={known[i].proves for i in review.evidence_ids if i in known}
            if not review.supported or any(i not in known for i in review.evidence_ids) or not set(self.case.conviction_points)<=categories:
                return TurnResult(state=state,outcome="clarify",player_message="推理尚需補充："+review.feedback)
        state = state.model_copy(deep=True)
        state.reconstructed_case = True
        state.reconstructed_suspect = suspect.strip()
        labels = {"identity": "身分", "method": "手法", "link_past_case": "與舊案的關聯"}
        lines = ["**案件還原完成。** 目前證據支持你的指認；這份推理尚未對兇手或外界公開。"]
        for point in self.case.conviction_points:
            descriptions = [c.description for c in all_clues(state, self.case) if c.proves == point and c.id in state.discovered_clues and state.clue_status[c.id].value in {"revealed", "carried"}]
            lines.append(f"**{labels.get(point, point)}：** " + "；".join(descriptions))
        lines.append("接下來，優先保全證據並設法脫身。線人仍可能是你與外界聯繫的途徑；請依已勘察的通道、可用通信設備及目前局勢尋找機會。")
        message = "\n\n".join(lines)
        event = self._record(state, "narrator", "private_reconstruction", message, player=True, killer=False)
        self.store.append_event(state, event)
        self.store.save_snapshot(state)
        return TurnResult(state=state, player_message=message)

    def resume(self, state: GameState) -> TurnResult:
        with self._lock_for(state.game_id):
            if state.status != GameStatus.PAUSED:
                return TurnResult(state=state, outcome="rejected", player_message="目前沒有暫停中的遊戲。")
            current = state.model_copy(deep=True)
            current.status = GameStatus.ONGOING
            current.paused_reason = None
            event = self._record(current, "system", "game_resumed", "已確認恢復遊戲。", player=True, killer=False)
            self.store.append_event(current, event)
            self.store.save_snapshot(current)
            return TurnResult(state=current, player_message=event.message)

    def resume_saved(self, game_id: str | None = None) -> GameState | None:
        return self.store.load_latest(game_id)

    def accuse(self, state: GameState, accused_name: str) -> TurnResult:
        # A second confirmation from an older browser state may not rewrite a final result.
        with self._lock_for(state.game_id), self._accusation_lock:
            latest = self.store.load_latest(state.game_id)
            if latest and latest.status == GameStatus.ESCAPED:
                return TurnResult(state=latest, outcome="rejected", player_message="本局已完成指認，結局已鎖定。", rejected=[{"reason": "結局已鎖定"}])
            return self._accuse_once(state, accused_name)

    def _accuse_once(self, state: GameState, accused_name: str) -> TurnResult:
        backup = state.model_copy(deep=True)
        event_start = len(state.events)
        try:
            result = finalize_accusation(state, self.case, accused_name)
            self.profiles.record_ending(state)
            for event in state.events[event_start:]:
                self.store.append_event(state, event)
            self.store.save_snapshot(state)
            evidence_label = "完整" if result.get("evidence_ok") else "不完整"
            return TurnResult(state=state, player_message=result["message"],
                              notices=[f"證據分數：{result['scores']}；證據鏈：{evidence_label}"])
        except Exception as exc:
            message = f"指認未完成：{exc}"
            return TurnResult(state=backup, outcome="rejected", player_message=message, rejected=[{"reason": message}])

    def _apply_killer_with_arbiter(self, state: GameState, output, player_action: PlayerAction | None):
        """Invoke the GM Rule Arbiter only at high-stakes pivotal moments."""
        has_kill = any(a.tool == "attempt_kill" for a in output.actions)
        has_exit = any(w.flag == "killer_offered_exit" and w.value for w in output.world_proposals)
        has_destroy = any(a.tool == "destroy_evidence" for a in output.actions)
        same_room = state.killer_room == state.player_room
        # Preview projected suspicion (including dialogue_assessment consistency floor)
        # so high-tension checks trigger on the exact turn crossing the threshold.
        raw_susp_delta = sum(max(-15, min(15, p.delta)) for p in output.stat_proposals if p.stat == "suspicion")
        if output.dialogue_assessment == "threatening":
            raw_susp_delta = max(raw_susp_delta, 4)
        elif output.dialogue_assessment == "accusatory":
            raw_susp_delta = max(raw_susp_delta, 3)
        proj_susp = max(0, min(100, state.suspicion + raw_susp_delta))
        exposed_or_crossing = state.cognition_stage == CognitionStage.EXPOSED or proj_susp >= 70
        hostile_turn = output.dialogue_assessment in {"threatening", "accusatory"}
        severe_breakdown = state.respect <= 15 and proj_susp >= 55
        high_tension = (
            state.status == GameStatus.ONGOING
            and same_room
            and not has_kill
            and (
                (exposed_or_crossing and (kill_gate_open(state, self.persona) or proj_susp >= 75))
                or (hostile_turn and (proj_susp >= 60 or severe_breakdown))
            )
        )
        spoken = (player_action.speech or player_action.text or "") if player_action and player_action.action in {"talk", "social", "confront"} else ""
        tones = _dialogue_tones(spoken)
        release_opportunity = (
            state.status == GameStatus.ONGOING
            and same_room
            and not has_exit
            and not state.world_flags.get("killer_offered_exit")
            and not exposed_or_crossing
            and "escort" in tones
            and social_release_score(state) >= SOCIAL_RELEASE_HINT_SCORE
        )
        creative_gambit = (
            state.status == GameStatus.ONGOING
            and same_room
            and player_action is not None
            and (
                player_action.action == "confront"
                or (
                    player_action.action in {"talk", "social"}
                    and "bargain" in tones
                    and any(w in spoken for w in ("鑰匙", "钥匙", "開門", "开门", "書房", "书房", "地下室", "照片", "證據", "证据", "條件", "条件", "交換", "交换"))
                )
            )
        )
        # Unified Arbiter Pass: collect all matched triggers in priority order
        # and make strictly ONE arbiter call per turn with full context.
        all_triggers = []
        if has_kill:
            all_triggers.append("review_kill_attempt")
        if has_exit:
            all_triggers.append("review_exit_offer")
        if high_tension:
            all_triggers.append("evaluate_high_tension")
        if release_opportunity:
            all_triggers.append("evaluate_release_opportunity")
        if has_destroy:
            all_triggers.append("review_evidence_destruction")
        if creative_gambit:
            all_triggers.append("evaluate_creative_gambit")

        decision = None
        if all_triggers:
            primary_trigger = all_triggers[0]
            decision = self.arbiter.adjudicate(
                state, self.case, self.persona, output, primary_trigger, player_action,
                all_triggers=all_triggers,
            )
            self._record(
                state,
                "system",
                "gm_arbiter_ruling",
                f"規則裁判（{primary_trigger}）：approved={decision.approved}, override={decision.override_action} — {decision.reason}",
                player=False,
                killer=False,
                details={
                    "trigger": primary_trigger,
                    "trigger_reason": primary_trigger,
                    "all_triggers": all_triggers,
                    **decision.model_dump(mode="json"),
                },
            )
        return apply_killer_output(state, self.case, self.persona, output, player_action, arbiter_decision=decision)

    @staticmethod
    def _record(state: GameState, actor: str, event_type: str, message: str, *, player: bool,
                killer: bool, details: dict[str, Any] | None = None) -> GameEvent:
        event = GameEvent(day=state.day, slot=state.slot, sequence=len(state.events)+1, game_minute=state.elapsed_minutes, actor=actor, event_type=event_type,
                          message=message, details=details or {}, visible_to_player=player,
                          visible_to_killer=killer)
        state.events.append(event)
        state.recent_events.append(message)
        state.recent_events = state.recent_events[-20:]
        return event
