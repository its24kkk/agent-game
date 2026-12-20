"""Shared, constrained fixture state. No operation may grant clues, unlock doors or alter case truth."""
from __future__ import annotations
import hashlib
import re
from .schema import FixtureState, GMDecision

CONDITIONS = {"original":"原狀","disturbed":"有翻動或移動痕跡","open":"開著","closed":"關閉","marked":"有新記號"}
VERBS = {
    "restore": ("恢復","恢复","復原","复原","原樣","原样","原狀","原状","擺正","摆正","放回原位","歸位","归位","整理","拉平","鋪好","铺好"),
    "clean": ("擦","清理","清潔","清洁","抹去","掩蓋","掩盖"),
    "rearrange": ("移動","移动","搬","挪","翻動","翻动","推到","拉到","調整","调整"),
    "mark": ("記號","记号","標記","标记"),
    "open": ("打開","打开","掀開","掀开","拉開","拉开"),
    "close": ("關上","关上","合上","蓋上","盖上"),
    "inspect": ("檢視","检视","查看","觀察","观察","檢查","检查"),
    "handle": ("觸摸","触摸","摸","拿","按","坐","躺","使用"),
}

def registry(case):
    rows = {}
    for obj in case.investigation_targets:
        rows[obj.id] = {"id":obj.id,"room":obj.room,"name":obj.name,"aliases":[obj.name,*obj.aliases],"description":obj.public_description}
    for room, features in case.environmental_features.items():
        for name in features:
            # Preserve aliases to existing authored fixtures where possible.
            if any(name in x["name"] or name in x["aliases"] for x in rows.values() if x["room"]==room):
                continue
            key = room + "_feature_" + hashlib.sha1(name.encode()).hexdigest()[:10]
            rows[key] = {"id":key,"room":room,"name":name,"aliases":[name],"description":name}
    return rows

def fixture_for(case, room, text):
    if not text: return None
    candidates = []
    for row in registry(case).values():
        if row["room"] != room: continue
        if text == row["id"]: return row
        for a in row["aliases"]:
            if a and a in text: candidates.append((len(a),row))
    return max(candidates,key=lambda x:x[0])[1] if candidates else None

def current(state, target):
    return state.fixtures.get(target, FixtureState())

def local_fixtures(state,case,room,actor="player"):
    return [{"id":r["id"],"name":r["name"],"description":r["description"],
             "condition":state.fixture_observations.get(r["id"],{}).get("condition","尚未確認") if actor=="player" else ("已觀察" if r["id"] in state.npc_fixture_knowledge else "尚未檢視")}
            for r in registry(case).values() if r["room"]==room]

def fallback_decision(state,case,room,target,text):
    row = fixture_for(case,room,target) or fixture_for(case,room,text)
    if not row: return GMDecision(status="clarify",reason="請指定目前房間內可接觸的物件。")
    if re.search(r'(?:搬|挪|移動|移动|推|拉|放)(?:到|至|去)',text):
        from .rules import _room_from_text
        destination=_room_from_text(text,case)
        if destination and destination!=room:
            return GMDecision(status="clarify",reason="目前不支援把這個固定場景物件移到其他房間。")
    operation=next((op for op,words in VERBS.items() if any(w in text for w in words)),None)
    if not operation: return GMDecision(status="clarify",reason="需要說明想如何操作物件。")
    # A vague request must not substitute for a physical escape or protected lock interaction.
    if any(w in text for w in ("逃出","逃離","撬鎖","撬锁","解鎖","解锁","銷毀證據","销毁证据")):
        return GMDecision(status="clarify",reason="需要按專用規則處理這個高風險目標。")
    risky = operation in {"clean","mark"} or any(w in text for w in ("不留痕","偷偷","悄悄","不被發現","不被发现"))
    return GMDecision(status="ready",target=row["id"],operation=operation,skill="stealth" if risky else "dexterity",requires_check=risky,difficulty=11,time_minutes=5 if risky else 2)

def observe_fixture(state, row):
    f=current(state,row["id"])
    state.fixture_observations[row["id"]]={"condition":CONDITIONS[f.condition],"name":row["name"],"room":row["room"]}
    return f"目前{row['name']}：{CONDITIONS[f.condition]}。"

def related(case,target):
    return next((g for g in case.fixture_groups if target in g),[target])

def disturb(state, case, room, target, actor="player"):
    row=fixture_for(case,room,target)
    if not row: return
    for key in related(case,row["id"]):
        f=current(state,key).model_copy(deep=True)
        f.condition="disturbed"; f.trace=min(3,f.trace+1); f.version+=1; f.changed_by=actor; f.last_change=state.elapsed_minutes
        state.fixtures[key]=f
        if actor=="player" and key in registry(case): observe_fixture(state,registry(case)[key])

def execute_fixture(state,case,decision,actor="player"):
    """The same state transitions apply to both actors. The model never writes state."""
    from .rules import _roll_check, _event
    import random
    room=state.player_room if actor=="player" else state.killer_room
    if decision.status!="ready": raise ValueError("目前無法確認這項操作或目標，請補充你想如何操作。" if not decision.reason.startswith("目前不支援把") else decision.reason)
    row=registry(case).get(decision.target)
    if not row or row["room"]!=room: raise ValueError("目標不存在或不在目前位置。")
    name=row["name"]; op=decision.operation
    # Locks, sealed windows and similar case mechanisms are handled by their authored rules.
    if op in {"open","close"} and any(x in name for x in ("窗","門","门","鎖","锁","固定栓")):
        raise ValueError("這個物件的開合涉及住宅機關，須依機關規則處理。")
    if op=="rearrange" and any(x in name for x in ("牆","墙","窗框","固定栓","排水口","管線","管线")):
        raise ValueError("這是固定結構，不能直接搬動。")
    f=current(state,decision.target).model_copy(deep=True)
    check=None
    if actor=="player" and decision.requires_check:
        check=_roll_check(state,decision.skill,decision.difficulty,"fixture:"+decision.target+":"+op)
    elif actor=="killer" and (decision.requires_check or op=="inspect"):
        roll=random.Random(state.seed*9173+state.elapsed_minutes*101+len(state.killer_action_log)).randint(1,20)
        dc=10+(3-f.trace)*2 if op=="inspect" else decision.difficulty
        modifier=state.vigilance//25
        check={"skill":"npc_environment","natural_roll":roll,"modifier":modifier,"total":roll+modifier,"difficulty":dc,"outcome":"success" if roll==20 or (roll!=1 and roll+modifier>=dc) else "failure"}
        state.skill_checks.append(check)
        _event(state,"system","npc_skill_check","人物環境檢定",player=False,killer=False,details=check)
    success=check is None or check["outcome"] in {"success","critical_success"}
    who="你" if actor=="player" else str(case.fake_identity.get("name","對方"))
    if op=="inspect":
        if actor=="killer":
            if success:
                state.npc_fixture_knowledge[decision.target]=f.version
                message=f"{who}查看了{name}。" + ("發現有異常痕跡，但不知道是誰所為。" if f.trace else "沒有發現明顯異常。")
                if f.trace: state.vigilance=min(100,state.vigilance+2)
                found=[i for i in case.items if state.item_locations.get(i.id)==room and state.item_placements.get(i.id) in related(case,decision.target)]
                if found:
                    for i in found:
                        if i.id not in state.npc_known_items: state.npc_known_items.append(i.id)
                    message+=" 發現物品："+"、".join(i.name for i in found)+"。"
                    if any(i.item_type=="police" for i in found): state.suspicion=min(100,state.suspicion+4)
            else: message=f"{who}查看了{name}，沒有察覺明顯異常。"
        else:
            message=observe_fixture(state,row) if success else f"你暫時無法確認{name}的細節。"
    elif success:
        if op=="restore": f.condition="original";f.trace=max(0,f.trace-1)
        elif op=="clean": f.trace=max(0,f.trace-2)
        elif op=="rearrange": f.condition="disturbed";f.trace=min(3,f.trace+1)
        elif op=="mark": f.condition="marked";f.trace=min(3,f.trace+1)
        elif op=="open": f.condition="open";f.trace=min(3,f.trace+1)
        elif op=="close": f.condition="closed";f.trace=min(3,f.trace+1)
        f.version+=1;f.changed_by=actor;f.last_change=state.elapsed_minutes
        state.fixtures[decision.target]=f
        if op=="restore":
            for key in related(case,decision.target):
                if key==decision.target: continue
                other=current(state,key).model_copy(deep=True)
                other.condition="original";other.trace=max(0,other.trace-1);other.version+=1;other.changed_by=actor;other.last_change=state.elapsed_minutes
                state.fixtures[key]=other
                if actor=="player" and key in registry(case): observe_fixture(state,registry(case)[key])
        message=f"{who}{ {'restore':'整理並恢復了','clean':'清理了','rearrange':'重新擺放了','mark':'在上面留下記號：','open':'打開了','close':'關上了','handle':'操作了'}[op]}{name}。"
        if actor=="player": observe_fixture(state,row)
    else:
        message=f"{who}嘗試操作{name}，但未能達成目的。"
        f.trace=min(3,f.trace+1);f.version+=1;f.last_change=state.elapsed_minutes;f.changed_by=actor;state.fixtures[decision.target]=f
    return {"action":"interact","message":message,"object_id":decision.target,"skill_check":check,"time_cost_minutes":decision.time_minutes,"world_operation":op}
