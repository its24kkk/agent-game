"""Isolated developer test runs. Same engine and model, separate storage."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal
from uuid import uuid4
from pydantic import BaseModel, Field, ConfigDict, field_validator

from agents.llm import LLMGateway
from agents.killer_stub import KillerAgent
from agents.narrator import NarratorAgent
from .intent import preview_intent, execute_intent
from .rules import initial_state, apply_killer_output, _update_cognition
from .schema import GameStatus, Slot
from .storage import RunStore
from .turn import GameEngine
from .visibility import killer_view

RELATIONSHIPS = ("affection","trust","respect","fear","vigilance","suspicion")

class LabRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    mode: Literal["narrator","act","plan","reflect","full"]="narrator"
    source_run: str | None = None
    day: int=Field(1,ge=1,le=5)
    slot: Slot=Slot.MORNING
    player_room: str="cell"
    killer_room: str="hall"
    seed: int=Field(7,ge=0,le=2**31-1)
    relationships: dict[str,int]=Field(default_factory=dict)
    text: str=Field("",max_length=1000)
    execute: bool=True
    @field_validator("relationships")
    @classmethod
    def validate_rel(cls,value):
        if any(k not in RELATIONSHIPS or not 0<=v<=100 for k,v in value.items()):
            raise ValueError("關係數值必須為 0–100")
        return value

def test_root(engine):
    return engine.store.root.parent / "runs_dev"

def run_lab(engine, request: LabRequest):
    if request.player_room not in engine.case.map.rooms or request.killer_room not in engine.case.map.rooms:
        raise ValueError("無效房間")
    if request.day>engine.max_days: raise ValueError("日期超過遊戲天數")
    store=RunStore(test_root(engine))
    gateway=LLMGateway(engine.narrator.gateway.config,store)
    test=GameEngine(engine.case,engine.persona,KillerAgent(gateway),NarratorAgent(gateway),store,engine.config)
    source=engine.store.load_latest(request.source_run) if request.source_run else None
    if request.source_run and source is None: raise ValueError("找不到正式存檔")
    state=source.model_copy(deep=True) if source else initial_state(test.case,test.persona,request.seed)
    state.game_id=str(uuid4());state.seed=request.seed
    state.status=GameStatus.ONGOING;state.escape_pending=False;state.ending_reason=None
    state.day=request.day;state.slot=request.slot
    state.elapsed_minutes=((request.day-1)*3+list(Slot).index(request.slot))*test.slot_length_minutes
    state.time_limit_minutes=test.max_days*24*60
    state.npc_next_action_minute=state.elapsed_minutes+test.npc_interval_minutes
    state.player_room=request.player_room;state.killer_room=request.killer_room
    state.actions_in_slot=0;state.night_pending=False;state.night_action_used=False
    state.deferred_actions=[];state.perception_cache={};state.phone_session=None;state.conversation_session_active=False
    state.conversation_turns_in_session=0
    state.conversation_session_day=None;state.conversation_session_slot=None;state.conversation_session_room=None
    if request.player_room not in state.visited_rooms: state.visited_rooms.append(request.player_room)
    if source and (source.day!=state.day or source.slot!=state.slot): state.daily_plan=[]
    for k,v in request.relationships.items(): setattr(state,k,v)
    _update_cognition(state)
    initial=state.model_dump(mode="json")
    store.save_snapshot(state)
    result={}
    if request.mode in {"narrator","full"}:
        pending=preview_intent(test,state,request.text)
        result["proposal"]=pending.model_dump(mode="json")
        if request.execute and pending.draft.status=="ready":
            execution=execute_intent(test,state,pending,list(range(len(pending.draft.steps))))
            state=execution.state
            result["execution"]={"message":execution.message,"results":[r.model_dump(mode="json",exclude={"state"}) for r in execution.results],"remaining_steps":[r.model_dump(mode="json") for r in execution.remaining_steps]}
    elif request.mode=="plan":
        plan=test.killer.plan(state,test.persona)
        result["agent_output"]=plan.model_dump(mode="json")
        if request.execute: state.daily_plan=[p.model_copy(update={"status":"pending"}) for p in plan.items]
    elif request.mode=="reflect":
        result["agent_output"]=test.killer.reflect(state,test.persona).model_dump(mode="json")
    else:
        action=None;trigger="scheduled"
        if request.text:
            pending=preview_intent(test,state,request.text)
            result["proposal"]=pending.model_dump(mode="json")
            if pending.draft.status!="ready": raise ValueError("無法辨識測試輸入")
            # For testing real reactions (including intervention before commit), use
            # the regular turn engine rather than handing private player text to NPC.
            if request.execute:
                execution=execute_intent(test,state,pending,list(range(len(pending.draft.steps))))
                state=execution.state
                result["execution"]={"message":execution.message,"results":[r.model_dump(mode="json",exclude={"state"}) for r in execution.results],"remaining_steps":[r.model_dump(mode="json") for r in execution.remaining_steps]}
            else:
                result["message"]="僅查看行動提案；執行才會呼叫兇手反應。"
        else:
            view=killer_view(state,test.case,test.persona.model_dump(mode="json"),trigger)
            output=test.killer.act(state,test.case,test.persona,view,action)
            result["agent_output"]=output.model_dump(mode="json")
            if request.execute: result["rejected"]=apply_killer_output(state,test.case,test.persona,output,action)
    store.save_snapshot(state)
    final=state.model_dump(mode="json")
    folder=store.run_dir(state.game_id)
    def read_lines(name):
        path=folder/name
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    report={"test_id":state.game_id,"request":request.model_dump(mode="json"),"result":result,
            "changes":{k:{"before":initial[k],"after":v} for k,v in final.items() if v!=initial.get(k) and k not in {"events","skill_checks","killer_action_log"}},
            "checks":final["skill_checks"][len(initial["skill_checks"]):],
            "events":final["events"][len(initial["events"]):],"agents":read_lines("llm_calls.jsonl")}
    (folder/"lab_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    return report
