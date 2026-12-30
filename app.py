from __future__ import annotations

import sys
import os
import threading
from collections import OrderedDict
from fastapi import FastAPI
from core.developer import install_developer_routes
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import gradio as gr

from core.bootstrap import build_engine
from core.ordinary_objects import all_items
from core.rules import all_clues, available_actions, evidence_requirements_met
from core.intent import ACTION_NAMES, ROOM_NAMES, PendingIntent, IntentDraft, IntentStep, digest, preview_intent, execute_intent, estimated_costs
from core.schema import GameState, PlayerAction, GameStatus, BASE_SKILLS, SKILL_LABELS, HEIGHT_BANDS, PlayerProfile

engine = build_engine()
_CONFIRM_LOCK=threading.RLock()
_CONFIRMED=OrderedDict()
SLOT_NAMES = {"morning": "早上", "afternoon": "中午", "evening": "晚上"}


def _clock_label(state: GameState) -> str:
    minute_of_day = (6 * 60 + state.elapsed_minutes) % (24 * 60)
    hour, minute = divmod(minute_of_day, 60)
    return f"{hour:02d}:{minute:02d}"


def inventory_display(state):
    names = {i.id:i.name for i in all_items(state, engine.case)}
    names.update({c.id:c.description for c in all_clues(state, engine.case)})
    locations = {"hand":"手上","bag":"背包","pocket":"口袋","concealed":"身上隱蔽處"}
    return "、".join(f"{names.get(i,i)}（{locations.get(state.carried_storage.get(i,'hand'),'手上')}）" for i in state.inventory) or "空"


def render(state_data):
    if not state_data:
        return "尚未開始。", ""
    state = GameState.model_validate(state_data)
    remaining = max(0, state.time_limit_minutes - state.elapsed_minutes)
    remaining_hours = remaining // 60
    remaining_minutes = remaining % 60
    lines = [
        f"### 第 {state.day} 天 · {SLOT_NAMES.get(state.slot.value, state.slot.value)} · {_clock_label(state)}",
        f"剩餘時間：**{remaining_hours} 小時 {remaining_minutes} 分鐘**　｜　總行動：**{state.total_actions} 次**",
        f"本時段行動：**{state.actions_in_slot}/{engine.max_actions_per_slot}**　｜　剩餘 **{max(0, engine.max_actions_per_slot - state.actions_in_slot)} 次**",
        f"你的位置：**{ROOM_NAMES.get(state.player_room, state.player_room)}**　｜　{engine.persona.display_name}：**{'在同一房間' if state.killer_room == state.player_room else '目前不在同一房間'}**",
        f"**玩家能力**：{' · '.join(f'{SKILL_LABELS.get(k,k)} +{v}' for k,v in state.player_skills.items())}",
        f"**遊戲紀錄 ID**：`{state.game_id}`",
        f"**人物感知**：{state.observed_actor.get('impression', '尚未觀察對方的神情。') if state.killer_room == state.player_room else '對方目前不在場。'}",
        f"**隨身物品**：{inventory_display(state)}",
        f"**場景**：{engine.case.scene_descriptions.get(state.player_room, '')}",
    ]
    if state.player_profile:
        lines.insert(1, f"**{state.player_profile.name}｜秘密偵探｜{state.player_profile.height_min}–{state.player_profile.height_max} cm**")
    visible_clues = [
        clue for clue in all_clues(state, engine.case)
        if clue.id in state.discovered_clues and state.clue_status[clue.id].value != "destroyed"
    ]
    if engine._is_dialogue_followup(state):
        lines.append(f"對話對象：{state.phone_session.name+'（通話）' if state.phone_session else engine.persona.display_name}｜連續對話：{state.conversation_turns_in_session}/{engine.max_talk_turns_per_session} 輪（本社交場景只計一次主要行動）")
    lines.append(f"**已發現案件線索：{len(visible_clues)}/{len(engine.case.clues)}**")
    lines.extend(f"- {clue.description}" for clue in visible_clues)
    if state.reconstructed_case:
        lines.append("**案件已完成私人還原；下一步是保全證據並離開。**")
    elif evidence_requirements_met(state, engine.case, known_only=True)[0]:
        lines.append("**證據鏈已足夠，可以在案件還原欄確認指認。**")
    found_items = [item for item in all_items(state, engine.case) if item.id in state.discovered_items and state.item_locations.get(item.id) == state.player_room and item.id not in state.inventory]
    if found_items:
        lines.append("**目前場景已發現、尚未取得的物品：** " + "、".join(item.name for item in found_items))
    if state.improvised_resources:
        lines.append(f"臨時製作／取得的工具：{', '.join(state.improvised_resources)}")
    if state.escape_pending:
        lines.append(f"**已找到離開方式：{state.escape_route}。你可以作出指認。**")
    if state.status != GameStatus.ONGOING:
        lines.append(f"**結局：{state.status.value} · {state.ending_reason}**")
    if state.agreements:
        lines.append("**約定紀錄**")
        for pact in state.agreements[-4:]:
            phase={"pending":"待履行","due":"待核驗","fulfilled":"已履行","ready":"待確認","accepted":"已接受","cancelled":"已撤回"}.get(pact["status"],"未定")
            lines.append(f"{phase} · {pact['terms']}")
            for step in pact.get("steps",[]):
                lines.append(("✓ " if "at" in step else "○ ")+step["goal"])
    if state.world_flags.get("killer_offered_exit"):
        lines.append("已獲放行 · 正門"+("仍鎖住" if state.door_locked.get("exit") else "已解鎖"))
    if state.story_threads:
        labels={"turn":"轉折","relationship":"關係","route":"支線","offer":"可選結局"}
        for thread in state.story_threads[-3:]:
            lines.append(f"第 {thread['day']} 天 · {labels.get(thread['level'],'記事')} · {thread['title']}")
    actions = available_actions(state, engine.case)
    action_text = "\n".join(f"- `{a['action']} {a.get('target','')}` — {a['description']}" for a in actions)
    action_text += "\n\n> 最多五天；每天上午、下午、晚上各一個時段，每時段最多三次主要行動。同一對話／電話會話最多八輪，整段只計一次主要行動；掛斷電話或切換行動後結束會話。每晚可私人整理案件並選擇休息或一次額外行動。普通走路每段約 2 分鐘，普通拾取／收放約 1 分鐘，不扣主要行動；搜索、危險行動、大喊及互動仍按規則結算。自由行動可組合場景材料，檢定可能成功或失敗。"
    return "\n\n".join(lines), action_text


def render_transcript(state: GameState) -> str:
    rows = []
    for event in state.events:
        if not event.visible_to_player:
            continue
        if event.actor == "player":
            label = (state.player_profile.name if state.player_profile else "你") + ("｜通話" if event.details.get("conversation_target")=="phone" else "｜對話" if event.event_type == "player_talk" and event.details.get("spoken_text") else "｜行動")
        elif event.actor == "killer":
            label = engine.persona.display_name + ("｜對話" if event.event_type == "killer_speech" else "｜行動")
        elif event.actor == "system":
            label = "場景"
        elif event.actor == "narrator":
            label = "旁白"
        elif event.actor == "outside":
            label = event.details.get("contact_name","外界") + ("｜通話" if event.event_type=="outside_speech" else "")
        elif event.actor == "sound":
            label = "聲音"
        else:
            label = event.actor
        message = event.message
        if event.event_type in {"killer_speech","outside_speech"}:
            message = "「" + message.strip("「」“”") + "」"
        elif event.event_type == "player_talk" and event.details.get("spoken_text"):
            message = event.message if "大喊" in event.message or "低聲" in event.message else "「" + event.details["spoken_text"].strip("「」“”") + "」"
        rows.append(f"**第 {event.day} 天 · {SLOT_NAMES.get(event.slot.value, event.slot.value)}｜{label}**  \n{message}")
    return "\n\n---\n\n".join(rows)


def start_game(seed, profile=None, difficulty="normal"):
    state = engine.new_game(seed=int(seed if seed is not None else 7), profile=profile, difficulty=difficulty)
    status, actions = render(state.model_dump(mode="json"))
    brief = "\n".join(f"- {item}" for item in engine.case.public_brief)
    transcript = f"**開場**\n\n{engine.case.opening}\n\n**當前前提**\n\n{brief}\n\n線人提示：至少需要三條關鍵物證，分別證明嫌疑人身分、犯案手法及與舊案的關聯；其他線索可加強證據鏈。\n\n**角色由 AI 驅動；本作包含囚禁與懸疑暴力題材。**"
    return state.model_dump(mode="json"), status, actions, transcript


def do_action(state_data, action_name, target, text, approach):
    if not state_data:
        return state_data, "請先開始遊戲。", "", ""
    state = GameState.model_validate(state_data)
    action = PlayerAction(
        action=action_name,
        target=(target or None),
        text=(text or None),
        approach=approach or "auto",
    )
    result = engine.submit_action(state, action)
    new_state = result.state
    status, actions = render(new_state.model_dump(mode="json"))
    transcript = render_transcript(new_state)
    if result.outcome != "executed":
        transcript += "\n\n**本次操作：** " + result.player_message
    if result.notices:
        transcript += "\n\n" + "\n".join(f"**系統：** {notice}" for notice in result.notices)
    # Internal proposal rejections are not player-facing.
    return new_state.model_dump(mode="json"), status, actions, transcript


def accuse(state_data, name):
    if not state_data:
        return state_data, "請先開始遊戲。", "", ""
    state = GameState.model_validate(state_data)
    result = engine.accuse(state, name)
    status, actions = render(result.state.model_dump(mode="json"))
    transcript = render_transcript(result.state)
    if result.outcome == "rejected":
        transcript += f"\n\n**指認未完成**：{result.player_message}"
    return result.state.model_dump(mode="json"), status, actions, transcript


def preview_action(state_data, text):
    if not state_data:
        return None, "請先開始遊戲。", gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False)
    state = GameState.model_validate(state_data)
    proposal = preview_intent(engine, state, text or "")
    draft = proposal.draft
    engine.store.append_intent_audit(state.game_id, {"type": "preview", "proposal": proposal.model_dump(mode="json")})
    model_status=engine.narrator.gateway.latest_calls.get(state.game_id,{}).get("narrator_intent",{})
    warning="⚠ 目前使用離線 Stub，並非真實模型。" if engine.narrator.gateway.config.provider=="stub" else ("⚠ 旁白 API 本次調用失敗，現在使用離線判定；請查看開發者介面。" if model_status.get("fallback") else "")
    if draft.status != "ready":
        return None, "\n\n".join(x for x in (draft.message,warning) if x), gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False)
    costs = estimated_costs(engine, state, draft.steps)
    choices = []
    rows = ["請確認以下步驟，現在尚未執行。"]
    if warning: rows.append(warning)
    running_cost = state.actions_in_slot
    for i, (step, cost) in enumerate(zip(draft.steps, costs)):
        running_cost += cost
        turn_label = f"本時段第 {running_cost} 次行動" if cost and running_cost <= engine.max_actions_per_slot else ("免費感知／整理，不扣行動" if step.action in {"map","observe","explore","analyze"} else ("延續對話，不再扣行動" if step.action == "talk" else "普通移動／收放，不扣主要行動") if not cost else "跨時段後需重新確認")
        label = f"{i + 1}. {step.label}"
        choices.append((label, str(i)))
        detail = step.text if step.text else next((o.name for o in [*engine.case.investigation_targets, *all_items(state, engine.case)] if o.id == step.target), ROOM_NAMES.get(step.target, step.target))
        if step.action in {"talk","social"} and step.approach!="conflict":
            cost_label=("夜間社交事件" if state.night_pending else "主要行動 1 + 對話 1 輪") if cost else "對話 1 輪（不扣主要行動）"
        elif cost: cost_label="夜間事件 1 次" if state.night_pending else f"主要行動 {cost} 次"
        else: cost_label="免費感知／表情" if step.action in {"observe","presence","express","explore","map","analyze"} else "不扣主要行動（經過時間）"
        choices[-1]=(f"{i+1}. {step.label} · {cost_label}",str(i))
        if step.action=="talk":
            contact=state.phone_session.name if step.target=="phone" and state.phone_session else (engine.persona.display_name if step.target!="ambient" else "自言自語")
            rows.append(f"{i+1}. 對{contact}說：「{step.text}」")
    rows.append(f"全選預計消耗 **{sum(costs)}** 次"+("夜間額外事件" if state.night_pending else "主要行動")+"；實際以逐步裁決為準。")
    if state.night_pending: rows.append("夜間最多一次額外主要事件；普通移動、一般拾取與免費感知不扣該額度。")
    elif state.actions_in_slot+sum(costs)>=engine.max_actions_per_slot: rows.append("注意：即將用完本時段行動；連續社交收尾或跨時段後會暫停剩餘步驟。")
    return proposal.model_dump(mode="json"), "\n\n".join(rows), gr.update(choices=choices, value=[str(i) for i in range(len(choices))], interactive=True), gr.update(interactive=True)


def selected_cost_summary(state_data, pending_data, selected):
    if not state_data or not pending_data or not selected:
        return ""
    state = GameState.model_validate(state_data)
    pending = PendingIntent.model_validate(pending_data)
    try:
        indices = sorted({int(i) for i in selected})
        if any(i < 0 or i >= len(pending.draft.steps) for i in indices):
            return "選擇無效。"
    except (TypeError, ValueError):
        return "選擇無效。"
    cost = sum(estimated_costs(engine, state, [pending.draft.steps[i] for i in indices]))
    if state.night_pending:
        active_count=cost
        return f"已選 {len(indices)} 個步驟；夜間額外行動{'已使用' if state.night_action_used else '剩 1 次'}。"+("僅一次額外事件可結算；後續主要行動須重新確認。" if active_count>1 else "")
    remaining = max(0, engine.max_actions_per_slot - state.actions_in_slot)
    return f"已選 {len(indices)} 個步驟，預計使用 **{cost}** 次主要行動；本時段剩餘 **{remaining}** 次。" + (" 跨時段會停止剩餘步驟。" if cost > remaining else "")


def preview_and_clear(state_data,text):
    result=preview_action(state_data,text)
    return (*result,gr.update(value="" if result[0] else text))

def confirm_action(state_data,pending_data,selected):
    # Repeated callbacks for an identical confirmed proposal return the same result.
    with _CONFIRM_LOCK:
        key=(digest(GameState.model_validate(state_data)),str(pending_data),tuple(selected or [])) if state_data and pending_data else None
        if key is not None and key in _CONFIRMED: return _CONFIRMED[key]
        result=_confirm_action(state_data,pending_data,selected)
        if key is not None:
            _CONFIRMED[key]=result
            while len(_CONFIRMED)>128: _CONFIRMED.popitem(last=False)
        return result

def _confirm_action(state_data, pending_data, selected):
    if not state_data or not pending_data:
        status, _ = render(state_data)
        state = GameState.model_validate(state_data) if state_data else None
        return state_data, None, status, render_transcript(state) if state else "", "請先提交行動描述。", gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False), gr.update(visible=bool(state and state.escape_pending and state.status == GameStatus.ONGOING))
    state = GameState.model_validate(state_data)
    pending = PendingIntent.model_validate(pending_data)
    try:
        indices = [int(i) for i in (selected or [])]
    except (ValueError, TypeError):
        indices = []
    execution = execute_intent(engine, state, pending, indices)
    engine.store.append_intent_audit(state.game_id, {"type": "confirmation", "selected": indices,
        "proposed_steps": [s.model_dump(mode="json") for s in pending.draft.steps],
        "before": {"day": state.day, "slot": state.slot.value, "actions": state.total_actions},
        "after": {"day": execution.state.day, "slot": execution.state.slot.value, "actions": execution.state.total_actions},
        "results": [r.model_dump(mode="json", exclude={"state"}) for r in execution.results], "message": execution.message, "remaining_steps": [s.model_dump(mode="json") for s in execution.remaining_steps], "encountered": execution.encountered})
    state = execution.state
    if execution.remaining_steps:
        for step in execution.remaining_steps:
            row=step.model_dump(mode="json")
            if row not in state.deferred_actions: state.deferred_actions.append(row)
        engine.store.save_snapshot(state)
    new_data = state.model_dump(mode="json")
    status, _ = render(new_data)
    messages = [f"**{ACTION_NAMES.get(pending.draft.steps[i].action, '行動')}：** {r.player_message}" for i, r in zip(sorted(indices), execution.results) if 0 <= i < len(pending.draft.steps) and not (r.outcome=="executed" and (pending.draft.steps[i].action in {"talk","social","express"} or (pending.draft.steps[i].action=="observe" and pending.draft.steps[i].target=="killer"))) and (r.outcome != 'executed' or r.movement_incomplete or not r.narration or r.player_message.startswith('先前感知紀錄'))]
    for r in execution.results:
        messages.extend(f"**場景：** {notice}" for notice in r.notices)
    messages.append(execution.message)
    return new_data, None, status, render_transcript(state), "\n\n".join(messages), gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False), gr.update(visible=state.escape_pending and state.status == GameStatus.ONGOING)


def cancel_preview(pending_data):
    return (*reset_preview(),gr.update(value=pending_data.get("original","") if pending_data else ""))

def reset_preview():
    return None, "已取消／修改行動。請重新提交描述。", gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False)


def start_ui(seed):
    state, status, _, transcript = start_game(seed)
    return state, None, status, transcript, "請輸入你的第一個行動。", gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False), gr.update(visible=False), ""


def creation_summary(*values):
    try:
        pts = [int(v or 0) for v in values]
        return f"已分配 **{sum(pts)}/9** 點，剩餘 **{9-sum(pts)}** 點。單項最終加值上限 +7。"
    except (TypeError, ValueError):
        return "請輸入整數點數。"


def create_character(seed, name, height, *values):
    difficulty = "normal"
    if len(values) == len(BASE_SKILLS) + 1:
        difficulty = str(values[-1] or "normal")
        values = values[:-1]
    try:
        if any(v is None or v != int(v) for v in values):
            raise ValueError("能力點數必須為整數")
        low, high = map(int, height.split("–"))
        profile = PlayerProfile(name=(name or "").strip(), height_min=low, height_max=high, allocation=dict(zip(BASE_SKILLS, map(int, values))))
    except (ValueError, TypeError, AttributeError) as exc:
        raise gr.Error("角色資料尚未完成：請填寫姓名、身高並恰好分配 9 點（單項最終最多 +7）。") from exc
    state, status, _, transcript = start_game(seed, profile, difficulty=difficulty)
    return state, None, status, transcript, "請輸入你的第一個行動。", gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False), gr.update(visible=False), "", gr.update(visible=False), gr.update(visible=True)


def load_saved_ui(game_id):
    if not game_id:
        raise gr.Error("此瀏覽器尚無可恢復的遊戲。")
    state = engine.resume_saved(game_id)
    if state is None:
        raise gr.Error("此存檔已不存在或無法讀取。")
    data = state.model_dump(mode="json")
    return data, None, render(data)[0], render_transcript(state), "已恢復存檔。", gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False), gr.update(visible=state.escape_pending and state.status == GameStatus.ONGOING), "", gr.update(visible=False), gr.update(visible=True)


def resume_paused_ui(data):
    if not data:
        raise gr.Error("尚未開始遊戲。")
    result = engine.resume(GameState.model_validate(data))
    state = result.state
    data = state.model_dump(mode="json")
    return data, None, render(data)[0], render_transcript(state), result.player_message, gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False), gr.update(visible=state.escape_pending and state.status == GameStatus.ONGOING)


def free_read(state_data, action, target=None):
    if not state_data:
        raise gr.Error("請先建立角色。")
    result = engine.submit_action(GameState.model_validate(state_data), PlayerAction(action=action, target=target))
    data = result.state.model_dump(mode="json")
    return data, None, render(data)[0], render_transcript(result.state), result.player_message if result.outcome != "executed" or result.player_message.startswith("先前感知紀錄") else "已完成感知。", gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False), gr.update(visible=result.state.escape_pending and result.state.status == GameStatus.ONGOING)


def deferred_ui(state_data):
    state = GameState.model_validate(state_data) if state_data else None
    steps = state.deferred_actions if state and state.status == GameStatus.ONGOING and not state.escape_pending else []
    return gr.update(visible=bool(steps)), gr.update(choices=[(f"{i+1}. {s['label']}", str(i)) for i,s in enumerate(steps)], value=[], interactive=bool(steps))


def resume_deferred(state_data, choices):
    state = GameState.model_validate(state_data)
    ids = sorted({int(i) for i in (choices or []) if str(i).isdigit()})
    if not ids or len(ids)>8 or any(i >= len(state.deferred_actions) for i in ids):
        raise gr.Error("請勾選要重新執行的行動（每批最多 8 個）。")
    all_steps = [IntentStep.model_validate(s) for s in state.deferred_actions]
    selected_steps = [all_steps[i] for i in ids]
    state.deferred_actions = [s.model_dump(mode="json") for i,s in enumerate(all_steps) if i not in ids]
    engine.store.save_snapshot(state)
    pending = PendingIntent(game_id=state.game_id, state_digest=digest(state), original="重新確認未執行行動", draft=IntentDraft(status="ready", steps=selected_steps))
    return confirm_action(state.model_dump(mode="json"), pending.model_dump(mode="json"), [str(i) for i in range(len(selected_steps))])


def discard_deferred(state_data):
    state = GameState.model_validate(state_data)
    state.deferred_actions = []
    engine.store.save_snapshot(state)
    return state.model_dump(mode="json")


def accuse_ui(state_data, name):
    state, status, _, transcript = accuse(state_data, name)
    parsed = GameState.model_validate(state) if state else None
    return state, None, status, transcript, "指認已處理。", gr.update(choices=[], value=[], interactive=False), gr.update(interactive=False), gr.update(visible=bool(parsed and parsed.escape_pending and parsed.status == GameStatus.ONGOING))


def reconstruction_visibility(state_data):
    if not state_data:
        return gr.update(visible=False)
    state = GameState.model_validate(state_data)
    return gr.update(visible=state.status == GameStatus.ONGOING and evidence_requirements_met(state, engine.case, known_only=True)[0])


def reconstruct_ui(state_data, suspect, reasoning=""):
    if not state_data:
        return state_data, "", "", "請先開始遊戲。"
    result = engine.reconstruct(GameState.model_validate(state_data), suspect or "", reasoning or "")
    data = result.state.model_dump(mode="json")
    return data, render(data)[0], render_transcript(result.state), result.player_message


def panel_data(data):
    if not data: return ("",)*7
    state=GameState.model_validate(data)
    from core.exploration import known_map
    import html
    remaining=max(0,engine.max_actions_per_slot-state.actions_in_slot)
    dots=" ".join("●" if i<remaining else "○" for i in range(engine.max_actions_per_slot))
    clock=f"**第 {state.day}/{engine.max_days} 天 · {SLOT_NAMES[state.slot.value]} · {_clock_label(state)}**　｜　剩餘行動 {dots}（{remaining}）"
    gateway=engine.narrator.gateway
    modes=gateway.latest_calls.get(state.game_id,{})
    failed=any(v.get("fallback") for v in modes.values() if v.get("provider")!="rules")
    if gateway.config.provider=="stub": clock+="　｜　⚠ 離線 Stub（非真實 AI）"
    elif failed: clock+="　｜　⚠ API 降級：有角色調用失敗"
    elif modes: clock+="　｜　AI "+gateway.config.model
    else: clock+="　｜　AI 待驗證"
    if engine._is_dialogue_followup(state):
        endpoint=state.phone_session.name+"（通話）" if state.phone_session else engine.persona.display_name
        clock+=f"　｜　{endpoint} {state.conversation_turns_in_session}/{engine.max_talk_turns_per_session}"
        if state.conversation_turns_in_session==engine.max_talk_turns_per_session-1: clock+="（最後一輪）"
    if state.night_pending: clock+=f"　｜　夜間整理 · 額外行動{'已使用' if state.night_action_used else '剩 1 次'}"
    elif remaining==1: clock+="　｜　即將進入下一時段"
    if state.status!=GameStatus.ONGOING: clock+="　｜　遊戲結束"
    role=state.player_profile
    player=f"**{role.name if role else '偵探'}**　｜　秘密偵探"+(f"　｜　{role.height_min}–{role.height_max} cm" if role else "")+"\n\n"+"\n".join(f"- {SKILL_LABELS.get(k,k)} +{v}" for k,v in state.player_skills.items())
    bag=inventory_display(state).replace("、","\n\n")
    if state.improvised_resources: bag+="\n\n臨時工具："+"、".join(state.improvised_resources)
    env="**"+ROOM_NAMES.get(state.player_room,state.player_room)+"**\n\n"+engine.case.scene_descriptions.get(state.player_room,"")
    seen=[v for v in state.fixture_observations.values() if v.get("room")==state.player_room]
    if seen: env+="\n\n**最後觀察到的物件狀態**\n"+"\n".join(f"- {v['name']}：{v['condition']}" for v in seen)
    items=[i for i in all_items(state, engine.case) if i.id in state.discovered_items and state.item_locations.get(i.id)==state.player_room]
    if items: env+="\n\n**已發現物品**\n"+"\n".join(f'- <span class="discovered-item">{html.escape(i.name)}</span>' for i in items)
    person=("**沈遠在場。**\n\n"+state.observed_actor.get("impression","尚未觀察神情。")) if state.player_room==state.killer_room else "目前不在場（你可見的區域）。"
    env+="\n\n"+("**沈遠在場。**" if state.player_room==state.killer_room else "目前未見沈遠。")
    if items: env=env.replace("**已發現物品**","**🟠 已發現物品**")
    local_clues=[c for c in all_clues(state, engine.case) if c.id in state.discovered_clues and c.room==state.player_room and c.id not in state.inventory]
    if local_clues: env+="\n\n**🟠 此處已知案件線索**\n"+"\n".join(f"- {c.description}" for c in local_clues)
    if state.player_room==state.killer_room and state.social_proximity!="separate":
        person+="\n\n你目前"+("與沈遠有肢體接觸。" if state.social_proximity=="contact" else "靠近沈遠。")
    evidence=[c for c in all_clues(state, engine.case) if c.id in state.discovered_clues]
    labels = {"destroyed": "已銷毀", "carried": "已持有", "revealed": "已知、未持有", "hidden": "記憶線索"}
    clues=f"**已知案件線索：{len(evidence)}**\n\n"+"\n\n".join(f"- {c.description}（{labels.get(state.clue_status[c.id].value, '已知')}）" for c in evidence)
    if state.discovered_items:
        clues+="\n\n**已發現物品（不一定持有）**\n"+"\n".join(f"- {i.name}：{'持有' if i.id in state.inventory else '未持有'}" for i in all_items(state, engine.case) if i.id in state.discovered_items)
    if state.nightly_reviews:
        clues+="\n\n**夜間私人推論（未驗證）**\n"+"\n\n".join(f"第 {d} 天：{v['thoughts']}\n\n{v.get('feedback','')}" for d,v in state.nightly_reviews.items())
    if state.reconstructed_case: clues+="\n\n已完成私人案件還原。"
    return clock,player,bag,env,person,clues,known_map(state,engine.case)

def observe_person_ui(data,pending_data):
    if not data: return data,pending_data,"請先建立角色。"
    old=GameState.model_validate(data)
    result=engine.submit_action(old,PlayerAction(action="observe",target="killer"))
    if result.outcome!="executed": return data,pending_data,result.player_message
    # A private observation changes no world conditions. Preserve a valid preview.
    if pending_data and pending_data.get("state_digest")==digest(GameState.model_validate(data)):
        pending_data=dict(pending_data,state_digest=digest(result.state))
    return result.state.model_dump(mode="json"),pending_data,panel_data(result.state.model_dump(mode="json"))[4]

def night_controls(data):
    if not data: return gr.update(visible=False),gr.update(visible=False),gr.update(interactive=True),""
    state=GameState.model_validate(data)
    active=state.night_pending and state.status==GameStatus.ONGOING and not state.escape_pending
    submitted=str(state.day) in state.nightly_reviews
    return gr.update(visible=active),gr.update(visible=active),gr.update(interactive=active and not submitted),(state.nightly_reviews[str(state.day)]["feedback"] if submitted else "可提交一次私人推論，也可以跳過。")

def review_night_ui(data,thoughts,pending_data):
    if not data: raise gr.Error("請先建立角色。")
    result=engine.submit_nightly_review(GameState.model_validate(data),thoughts)
    if result.outcome=="executed" and pending_data and pending_data.get("state_digest")==digest(GameState.model_validate(data)):
        pending_data=dict(pending_data,state_digest=digest(result.state))
    return result.state.model_dump(mode="json"),result.player_message,gr.update(value="" if result.outcome=="executed" else thoughts),pending_data

def story_accept_ui(data):
    result=engine.accept_story(GameState.model_validate(data))
    state=result.state
    return state.model_dump(mode="json"),None,render(state.model_dump(mode="json"))[0],render_transcript(state),result.player_message,gr.update(choices=[],value=[],interactive=False),gr.update(interactive=False),gr.update(visible=state.escape_pending)

def end_night_ui(data):
    result=engine.finish_night(GameState.model_validate(data))
    state=result.state
    return state.model_dump(mode="json"),None,render(state.model_dump(mode="json"))[0],render_transcript(state),result.player_message,gr.update(choices=[],value=[],interactive=False),gr.update(interactive=False),gr.update(visible=state.escape_pending)

def show_confirmation(pending):
    return gr.update(visible=bool(pending))

GAME_CSS = """
.gradio-container {max-width: 1600px !important; margin: auto;}
/* Let the page grow when the controls need more room; never clip an entire column. */
#play-workspace {display:grid !important; grid-template-columns:minmax(0, 1fr) minmax(0, 2.35fr) minmax(0, 1.1fr); align-items:start; gap:14px; height:auto !important; min-height:0 !important;}
#story-col, #status-col, #notebook-col {box-sizing:border-box; min-width:0 !important; width:100%; min-height:0; border:1px solid var(--border-color-primary); border-radius:9px; padding:10px;}
#story-col {display:flex; flex-direction:column; min-height:max(0px, calc(100dvh - 175px)); overflow:visible !important;}
#story-transcript {flex:0 0 auto !important; height:clamp(220px,48dvh,650px); min-height:220px; overflow-anchor:none; overflow-y:auto; overflow-wrap:anywhere; padding:10px; border-bottom:1px solid var(--border-color-primary);}
#story-transcript hr {margin:11px 0;}
#story-transcript p {margin:5px 0;}
.discovered-item {color:#c46b12;font-weight:600;}
/* The composer stays in normal flow. Only long action lists scroll. */
#composer, #confirm-panel, #deferred-panel {flex:0 0 auto !important; height:auto !important; max-height:none !important; min-height:0; overflow:visible !important;}
#composer, #confirm-panel {gap:8px !important;}
#composer > *, #confirm-panel > * {flex-shrink:0 !important; min-width:0 !important;}
#confirmation-message, #selection-summary {overflow-wrap:anywhere;}
#selected-steps, #deferred-steps {flex:0 0 auto !important; min-height:0; max-height:clamp(150px, 26dvh, 280px); overflow-y:auto; overflow-wrap:anywhere;}
#selected-steps label, #deferred-steps label {min-width:0; white-space:normal; overflow-wrap:anywhere;}
#confirm-buttons, #deferred-buttons {flex-wrap:wrap;}
#confirm-buttons button, #deferred-buttons button {min-width:0 !important; flex:1 1 125px;}
#notebook-col, #status-col {max-height:max(320px, calc(100dvh - 175px)); overflow-y:auto; overflow-wrap:anywhere; position:sticky; top:10px;}
#player-tabs, #info-tabs {height:auto !important; min-height:0; min-width:0;}
#player-tabs [role=tablist], #info-tabs [role=tablist] {flex-wrap:wrap; overflow:visible;}
#private-notebook {box-sizing:border-box; width:100%; min-height:160px; height:32vh; resize:vertical; padding:10px; border:1px solid var(--border-color-primary); border-radius:6px; color:inherit; background:var(--background-fill-secondary);}
#player-status {display:none;}
#clock-bar {padding:4px 8px; min-width:0 !important; overflow-wrap:anywhere;}
#compact-nav {display:none !important;}
@media (max-width: 1100px) {
  #compact-nav {display:block !important; position:sticky; top:0; z-index:5; background:var(--background-fill-primary);}
  #compact-nav .compact-panel-buttons {display:flex; gap:8px; flex-wrap:wrap;}
  #compact-nav button {flex:1 1 120px; padding:10px; border:1px solid var(--border-color-primary); border-radius:6px; color:inherit; background:var(--background-fill-secondary); cursor:pointer;}
  #compact-nav button[aria-expanded=true] {border-color:var(--color-accent); font-weight:600;}
  #play-workspace {grid-template-columns:minmax(0, 1fr);}
  #notebook-col, #status-col {display:none !important; position:static; max-height:42dvh; min-height:0; grid-row:1;}
  #play-workspace[data-side=player] #notebook-col, #play-workspace[data-side=info] #status-col {display:flex !important;}
  #story-col {grid-row:2; min-height:max(0px, calc(100dvh - 230px));}
  #story-transcript {min-height:200px;}
}
@media (max-height: 650px) {
  #story-col {min-height:0;}
  #story-transcript {flex:0 0 auto !important; height:clamp(170px, 40dvh, 270px); min-height:0;}
}
"""
GAME_JS = """() => {
  let activeId = null, boundNote = null, story = null, stick = true, savedTop = 0, storyText = "", restoring = false;
  const update = () => {
    const code = [...document.querySelectorAll('#player-status code')].find(el => /^[0-9a-f-]{36}$/i.test(el.textContent.trim()));
    const id = code ? code.textContent.trim() : null;
    const note = document.getElementById('private-notebook');
    if (note && (id !== activeId || note !== boundNote)) {
      if(id !== activeId){stick=true;savedTop=0;storyText='';}
      activeId = id; boundNote = note;
      try {note.value = id ? (localStorage.getItem('agent-game-notes:'+id) || '') : '';} catch {note.value = '';}
      note.disabled = !id;
      note.oninput = () => {if (activeId) {try {localStorage.setItem('agent-game-notes:'+activeId,note.value);} catch {}}};
    }
    const current = document.getElementById('story-transcript');
    if (current && current !== story) {
      story = current; storyText=null;
      story.addEventListener('scroll', () => {if(restoring)return;if(story.scrollTop===0 && savedTop>0 && story.textContent!==storyText)return;savedTop=story.scrollTop;stick = story.scrollHeight - story.scrollTop - story.clientHeight < 40;});
    }
    if(story && story.textContent!==storyText){
      storyText=story.textContent;const wanted=savedTop, bottom=stick;restoring=true;
      requestAnimationFrame(()=>requestAnimationFrame(()=>{if(story){story.scrollTop=bottom?story.scrollHeight:wanted;savedTop=story.scrollTop;}restoring=false;}));
    }
  };
  // Responsive navigation does not recreate panels or submit a game action.
  document.addEventListener('click', event => {
    const button = event.target.closest('#compact-nav button[data-side]');
    const workspace = document.getElementById('play-workspace');
    if (!button || !workspace) return;
    const side = workspace.dataset.side === button.dataset.side ? '' : button.dataset.side;
    workspace.dataset.side = side;
    document.querySelectorAll('#compact-nav button[data-side]').forEach(el => {
      el.setAttribute('aria-expanded', String(el.dataset.side === side));
    });
  });
  new MutationObserver(update).observe(document.body,{childList:true,subtree:true,characterData:true});
  update();
}"""

def optional_hint(state_data):
    if not state_data: return "請先建立角色。"
    state = GameState.model_validate(state_data)
    known = [c for c in all_clues(state, engine.case) if c.id in state.discovered_clues and state.clue_status[c.id].value != "destroyed"]
    if not known: return "目前尚未取得正式案件線索。只根據目前已知資訊，還無法建立證據鏈。"
    labels = {"identity":"身分", "method":"手法", "link_past_case":"舊案關聯"}
    return "你目前掌握的證據涉及：" + "、".join(dict.fromkeys(labels.get(c.proves,c.proves) for c in known)) + "。這些是已知證據的分類，尚未確認其他推論。"

with gr.Blocks(title="灰牆之後｜開放式 AI 推理乙遊") as demo:
    gr.Markdown("# 灰牆之後")
    game_state = gr.State(None)
    pending_state = gr.State(None)
    browser_save = gr.BrowserState(None, storage_key="agent_game_play_id_v1", secret=os.getenv("AGENT_GAME_BROWSER_SECRET") or None)
    with gr.Group(visible=True) as setup_panel:
        gr.Markdown("## 建立你的偵探")
        name = gr.Textbox(label="角色姓名", max_lines=1)
        height = gr.Dropdown(choices=[f"{a}–{b}" for a,b in HEIGHT_BANDS], label="身高區間（cm）", value=None)
        points = []
        for key, base in BASE_SKILLS.items():
            points.append(gr.Slider(0, 7-base, value=0, step=1, label=f"{SKILL_LABELS[key]}（基礎 +{base}，額外點數）"))
        budget = gr.Markdown(creation_summary(*([0]*7)))
        difficulty_choice = gr.Dropdown(
            choices=[("劇情模式（檢定 -2，寬鬆）", "story"), ("標準模式（推薦）", "normal"), ("硬核模式（檢定 +2，主動重鎖）", "hardcore")],
            value="normal",
            label="遊戲難度",
        )
        seed = gr.Number(value=7, precision=0, label="隨機種子（測試用）")
        start = gr.Button("確認角色並進入遊戲", variant="primary", interactive=False)
        load_saved = gr.Button("繼續此瀏覽器的遊戲")
    with gr.Group(visible=False) as play_panel:
        with gr.Row():
            clock_bar=gr.Markdown("",elem_id="clock-bar",scale=4)
            new_game=gr.Button("重新建立角色",scale=1)
        status_box=gr.Markdown("尚未開始。",elem_id="player-status")
        resume_paused = gr.Button("確認安全，恢復遊戲", visible=False)
        gr.HTML('<nav class="compact-panel-buttons" aria-label="遊戲側欄"><button type="button" data-side="player" aria-controls="notebook-col" aria-expanded="false">角色／背包／筆記</button><button type="button" data-side="info" aria-controls="status-col" aria-expanded="false">環境／人物／證據／地圖</button></nav>', elem_id="compact-nav")
        with gr.Row(elem_id="play-workspace"):
            with gr.Column(scale=2,min_width=0,elem_id="notebook-col"):
                with gr.Tabs(elem_id="player-tabs"):
                    with gr.Tab("角色"):
                        player_panel=gr.Markdown("")
                    with gr.Tab("背包"):
                        bag_panel=gr.Markdown("")
                    with gr.Tab("筆記"):
                        gr.HTML('<label for="private-notebook">腦內筆記本（僅存於本瀏覽器）</label><textarea id="private-notebook" placeholder="記下你的想法、疑點與推論…" disabled></textarea>')
                    with gr.Tab("圖鑑"):
                        gallery_panel=gr.Markdown(engine.profiles.gallery_markdown())
            with gr.Column(scale=5,min_width=0,elem_id="story-col"):
                transcript=gr.Markdown("尚未開始。",elem_id="story-transcript")
                with gr.Group(elem_id="composer"):
                    intent=gr.Textbox(label="你的行動與話語",placeholder="輸入動作、話語或想觀察的事物…",lines=2,max_lines=4)
                    submit=gr.Button("交給旁白判讀",variant="primary")
                    confirmation=gr.Markdown("",elem_id="confirmation-message")
                    with gr.Group(visible=False,elem_id="confirm-panel") as confirm_panel:
                        selected=gr.CheckboxGroup(choices=[],label="勾選要執行的步驟",interactive=False,elem_id="selected-steps")
                        selection_summary=gr.Markdown(elem_id="selection-summary")
                        with gr.Row(elem_id="confirm-buttons"):
                            confirm=gr.Button("確認執行",variant="primary",interactive=False)
                            cancel=gr.Button("取消／修改")
                    story_accept_button=gr.Button("接受特殊結局",visible=False)
                    with gr.Group(visible=False,elem_id="night-panel") as night_panel:
                        gr.Markdown("**夜間階段**　可進行一次額外主要事件；普通移動、平常收放及感知不扣事件額度，或在當前位置休息。案件整理在證據欄，不耗回合。")
                        finish_night_button=gr.Button("原地休息／結束夜晚",variant="primary")
                    with gr.Accordion("尚未執行的行動",open=False,visible=False,elem_id="deferred-panel") as deferred_panel:
                        deferred_choices=gr.CheckboxGroup(choices=[],label="重新勾選後才執行",elem_id="deferred-steps")
                        with gr.Row(elem_id="deferred-buttons"):
                            resume=gr.Button("繼續所選行動",variant="primary")
                            discard=gr.Button("清除")
            with gr.Column(scale=2,min_width=0,elem_id="status-col"):
                with gr.Tabs(elem_id="info-tabs"):
                    with gr.Tab("環境"):
                        environment_panel=gr.Markdown("")
                    with gr.Tab("人物"):
                        person_panel=gr.Markdown("")
                        observe_npc=gr.Button("觀察沈遠（免費）")
                    with gr.Tab("證據"):
                        evidence_panel=gr.Markdown("")
                        analyze_notes=gr.Button("分析已知證據（免費）")
                        with gr.Group(visible=False) as night_review_panel:
                            night_thoughts=gr.Textbox(label="今日私人案件推論（只有旁白可讀）",lines=3,max_lines=6)
                            night_review_button=gr.Button("提交今日整理")
                            night_review_result=gr.Markdown()
                        hint_button=gr.Button("請求提示（免費）")
                        hint_result=gr.Markdown()
                        with gr.Group(visible=False) as reconstruction_panel:
                            suspect=gr.Textbox(label="嫌疑人")
                            reasoning=gr.Textbox(label="你的案件推理與證據關聯",lines=3)
                            reconstruct_button=gr.Button("確認推理")
                            reconstruction_result=gr.Markdown()
                        with gr.Group(visible=False) as accusation_panel:
                            accused=gr.Textbox(label="最終指認姓名")
                            accuse_button=gr.Button("遞交指認")
                    with gr.Tab("地圖"):
                        map_panel=gr.Markdown("")
    panel_outputs=[clock_bar,player_panel,bag_panel,environment_panel,person_panel,evidence_panel,map_panel]
    preview_outputs = [pending_state, confirmation, selected, confirm]
    exec_outputs = [game_state, pending_state, status_box, transcript, confirmation, selected, confirm, accusation_panel]
    game_state.change(lambda d: gr.update(visible=bool(d and d.get("story_offer") and d.get("status")=="ongoing" and not d.get("escape_pending") and not d.get("escape_chance")),value="接受並結束本局 · "+((d or {}).get("story_offer") or {}).get("title","")),inputs=[game_state],outputs=[story_accept_button])
    story_accept_button.click(story_accept_ui,inputs=[game_state],outputs=exec_outputs,trigger_mode="once",concurrency_id="game_mutations")
    game_state.change(panel_data, inputs=[game_state], outputs=panel_outputs)
    game_state.change(lambda _: engine.profiles.gallery_markdown(), inputs=[game_state], outputs=[gallery_panel])
    game_state.change(lambda data: gr.update(visible=bool(data and data.get("status") == "paused")), inputs=[game_state], outputs=[resume_paused])
    game_state.change(night_controls,inputs=[game_state],outputs=[night_panel,night_review_panel,night_review_button,night_review_result])
    night_review_button.click(review_night_ui,inputs=[game_state,night_thoughts,pending_state],outputs=[game_state,night_review_result,night_thoughts,pending_state])
    finish_night_button.click(end_night_ui,inputs=[game_state],outputs=exec_outputs,trigger_mode="once",concurrency_id="game_mutations").then(reconstruction_visibility,inputs=[game_state],outputs=[reconstruction_panel]).then(deferred_ui,inputs=[game_state],outputs=[deferred_panel,deferred_choices])
    pending_state.change(show_confirmation, inputs=[pending_state], outputs=[confirm_panel])
    def creation_ready(name_value, height_value, *values):
        valid = bool((name_value or "").strip() and height_value and sum(values)==9 and all(0 <= int(v) <= 7-base for v,base in zip(values,BASE_SKILLS.values())))
        return creation_summary(*values), gr.update(interactive=valid)
    for component in [name, height, *points]:
        component.change(creation_ready, inputs=[name, height, *points], outputs=[budget, start])
    start.click(create_character, inputs=[seed, name, height, *points, difficulty_choice], outputs=[*exec_outputs, intent, setup_panel, play_panel]).then(lambda data: data["game_id"], inputs=[game_state], outputs=[browser_save]).then(reconstruction_visibility, inputs=[game_state], outputs=[reconstruction_panel]).then(deferred_ui, inputs=[game_state], outputs=[deferred_panel, deferred_choices])
    load_saved.click(load_saved_ui, inputs=[browser_save], outputs=[*exec_outputs, intent, setup_panel, play_panel], trigger_mode="once", concurrency_id="game_mutations").then(reconstruction_visibility, inputs=[game_state], outputs=[reconstruction_panel]).then(deferred_ui, inputs=[game_state], outputs=[deferred_panel, deferred_choices])
    resume_paused.click(resume_paused_ui, inputs=[game_state], outputs=exec_outputs, trigger_mode="once", concurrency_id="game_mutations").then(reconstruction_visibility, inputs=[game_state], outputs=[reconstruction_panel]).then(deferred_ui, inputs=[game_state], outputs=[deferred_panel, deferred_choices])
    new_game.click(lambda: (gr.update(visible=True), gr.update(visible=False), ""), outputs=[setup_panel, play_panel, hint_result])
    submit.click(preview_and_clear, inputs=[game_state, intent], outputs=[*preview_outputs,intent],trigger_mode="once",concurrency_id="game_mutations").then(selected_cost_summary, inputs=[game_state, pending_state, selected], outputs=selection_summary)
    selected.change(selected_cost_summary, inputs=[game_state, pending_state, selected], outputs=selection_summary)
    intent.input(reset_preview, outputs=preview_outputs)
    cancel.click(cancel_preview, inputs=[pending_state],outputs=[*preview_outputs,intent])
    confirm.click(confirm_action, inputs=[game_state, pending_state, selected], outputs=exec_outputs,trigger_mode="once",concurrency_id="game_mutations").then(reconstruction_visibility, inputs=[game_state], outputs=[reconstruction_panel]).then(deferred_ui, inputs=[game_state], outputs=[deferred_panel, deferred_choices])
    resume.click(resume_deferred, inputs=[game_state, deferred_choices], outputs=exec_outputs,trigger_mode="once",concurrency_id="game_mutations").then(reconstruction_visibility, inputs=[game_state], outputs=[reconstruction_panel]).then(deferred_ui, inputs=[game_state], outputs=[deferred_panel, deferred_choices])
    discard.click(discard_deferred, inputs=[game_state], outputs=[game_state]).then(deferred_ui, inputs=[game_state], outputs=[deferred_panel, deferred_choices])
    accuse_button.click(accuse_ui, inputs=[game_state, accused], outputs=exec_outputs, trigger_mode="once", concurrency_id="game_mutations").then(reconstruction_visibility, inputs=[game_state], outputs=[reconstruction_panel]).then(deferred_ui, inputs=[game_state], outputs=[deferred_panel, deferred_choices])
    observe_npc.click(observe_person_ui,inputs=[game_state,pending_state],outputs=[game_state,pending_state,person_panel])
    analyze_notes.click(lambda data: free_read(data, "analyze"), inputs=[game_state], outputs=exec_outputs)
    hint_button.click(optional_hint, inputs=[game_state], outputs=[hint_result])
    reconstruct_button.click(reconstruct_ui, inputs=[game_state, suspect, reasoning], outputs=[game_state, status_box, transcript, reconstruction_result])


def create_web_app():
    web = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    config = engine.narrator.gateway.config
    install_developer_routes(web, engine.store, provider=config.provider, model=config.model, engine=engine)
    return gr.mount_gradio_app(web, demo, path="/", css=GAME_CSS, js=GAME_JS, blocked_paths=[str(engine.store.root.resolve()), str(engine.store.root.parent / "runs_dev"), str(ROOT / ".env"), str(ROOT / "data"), str(ROOT / "prompts"), str(ROOT / ".git")])

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(create_web_app(), host="127.0.0.1", port=int(os.getenv("GRADIO_SERVER_PORT", "7860")))
