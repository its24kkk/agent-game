from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import gradio as gr

from core.bootstrap import build_engine
from core.rules import available_actions
from core.schema import GameState, PlayerAction, GameStatus

engine = build_engine()


def _clock_label(state: GameState) -> str:
    minute_of_day = (6 * 60 + state.elapsed_minutes) % (24 * 60)
    hour, minute = divmod(minute_of_day, 60)
    return f"{hour:02d}:{minute:02d}"


def render(state_data):
    if not state_data:
        return "尚未開始。", ""
    state = GameState.model_validate(state_data)
    remaining = max(0, state.time_limit_minutes - state.elapsed_minutes)
    remaining_hours = remaining // 60
    remaining_minutes = remaining % 60
    lines = [
        f"### 第 {state.day} 天 · {state.slot.value} · {_clock_label(state)}",
        f"剩餘時間：**{remaining_hours} 小時 {remaining_minutes} 分鐘**　｜　總行動：**{state.total_actions} 次**",
        f"本時段行動：**{state.actions_in_slot}/{engine.max_actions_per_slot}**　｜　剩餘 **{max(0, engine.max_actions_per_slot - state.actions_in_slot)} 次**",
        f"你的位置：**{state.player_room}**　｜　{engine.persona.display_name}：**{'在同一房間' if state.killer_room == state.player_room else '目前不在同一房間'}**",
        f"{engine.persona.display_name}對你的感知：好感 **{state.affection}** · 信任 **{state.trust}** · 尊重 **{state.respect}** · 恐懼 **{state.fear}**",
        f"風險：警惕 **{state.vigilance}** · 懷疑 **{state.suspicion}** · 認知階段 **{state.cognition_stage.value}**",
        f"背包：{', '.join(state.inventory) or '空'}",
        f"**場景**：{engine.case.scene_descriptions.get(state.player_room, '')}",
    ]
    visible_clues = [
        clue.id for clue in engine.case.clues
        if clue.id in state.discovered_clues and state.clue_status[clue.id].value != "destroyed"
    ]
    if state.conversation_session_active:
        lines.append(f"連續對話：{state.conversation_turns_in_session}/{engine.max_talk_turns_per_session} 輪（本社交場景只計一次主要行動）")
    lines.append(f"已發現線索：{', '.join(visible_clues) or '尚無'}")
    if state.improvised_resources:
        lines.append(f"臨時製作／取得的工具：{', '.join(state.improvised_resources)}")
    active_flags = [key for key, value in state.world_flags.items() if value]
    if active_flags:
        lines.append(f"已觸發的場景變化：{', '.join(active_flags)}")
    if state.escape_pending:
        lines.append(f"**已找到離開方式：{state.escape_route}。你可以作出指認。**")
    if state.status != GameStatus.ONGOING:
        lines.append(f"**結局：{state.status.value} · {state.ending_reason}**")
    actions = available_actions(state, engine.case)
    action_text = "\n".join(f"- `{a['action']} {a.get('target','')}` — {a['description']}" for a in actions)
    action_text += "\n\n> 最多五天；每天上午、下午、晚上各一個時段，每時段最多三次主要行動。與沈遠在同一場景連續交談最多八輪，整段對話只計一次主要行動；切換到其他行動或離開場景後，下一次交談重新計算。自由行動可組合場景材料，檢定可能成功或失敗。"
    return "\n\n".join(lines), action_text


def render_transcript(state: GameState) -> str:
    rows = []
    for event in state.events:
        if not event.visible_to_player:
            continue
        if event.actor == "player":
            label = "你"
        elif event.actor == "killer":
            label = engine.persona.display_name
        elif event.actor == "system":
            label = "場景"
        else:
            label = event.actor
        rows.append(f"**第 {event.day} 天 · {event.slot.value}｜{label}**  \n{event.message}")
    if state.skill_checks:
        last = state.skill_checks[-1]
        rows.append(f"**檢定結果**  \n{last['skill']}：{last['natural_roll']} + {last['modifier']} = {last['total']}，DC {last['difficulty']}（{last['outcome']}）")
    return "\n\n---\n\n".join(rows[-35:])


def start_game(seed):
    state = engine.new_game(seed=int(seed or 7))
    status, actions = render(state.model_dump(mode="json"))
    brief = "\n".join(f"- {item}" for item in engine.case.public_brief)
    transcript = f"**開場**\n\n{engine.case.opening}\n\n**當前前提**\n\n{brief}\n\n**角色由 AI 驅動；本作包含囚禁與懸疑暴力題材。**"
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
    if result.notices:
        transcript += "\n\n" + "\n".join(f"**系統：** {notice}" for notice in result.notices)
    if result.rejected:
        transcript += "\n\n" + "\n".join(f"**規則裁決：** {item}" for item in result.rejected)
    return new_state.model_dump(mode="json"), status, actions, transcript


def accuse(state_data, name):
    if not state_data:
        return state_data, "請先開始遊戲。", "", ""
    state = GameState.model_validate(state_data)
    result = engine.accuse(state, name)
    status, actions = render(result.state.model_dump(mode="json"))
    transcript = render_transcript(result.state) + f"\n\n**結局**\n\n{result.player_message}"
    return result.state.model_dump(mode="json"), status, actions, transcript


with gr.Blocks(title="灰牆之後｜開放式 AI 推理乙遊") as demo:
    gr.Markdown(
        "# 灰牆之後\n"
        "一場有時間壓力、部分可觀察資訊與自主對手的互動推理遊戲。\n\n"
        "**每個時段最多三次主要行動。你可以自由描述行動、對話和逃脫方案；環境材料可以自由組合，未預設的方案也會進行檢定。**"
    )
    game_state = gr.State(None)
    with gr.Row():
        seed = gr.Number(value=7, precision=0, label="隨機種子")
        start = gr.Button("開始新遊戲", variant="primary")
    status_box = gr.Markdown("尚未開始。")
    action_box = gr.Markdown()

    gr.Markdown("### 你的行動")
    with gr.Row():
        action_name = gr.Dropdown(
            choices=["freeform", "talk", "move", "search", "take", "unlock", "interact", "observe", "use_item", "hide", "escape", "wait"],
            value="freeform",
            label="行動類型（自由行動可不選具體類型）",
        )
        approach = gr.Dropdown(
            choices=["auto", "observation", "reasoning", "persuasion", "deception", "stealth", "dexterity", "composure", "empathy", "respect", "flirt", "threat", "bargain"],
            value="auto",
            label="方法／互動方式（可留空自動判斷）",
        )
    with gr.Row():
        target = gr.Textbox(label="目標（可選）", placeholder="例如：書房門、窗戶、座機、C04")
        intent = gr.Textbox(label=f"自由描述你要做的事／對{engine.persona.display_name}說的話", placeholder="例如：我把地下室的舊繩索系在裸露管線上，試著沿排水溝爬出去。")
    submit = gr.Button("執行", variant="primary")

    gr.Markdown("### 最後指認")
    with gr.Row():
        accused = gr.Textbox(value="", label="指認姓名", placeholder="輸入你認為的凶手姓名")
        accuse_button = gr.Button("完成指認")
    transcript = gr.Markdown()

    start.click(start_game, inputs=[seed], outputs=[game_state, status_box, action_box, transcript])
    submit.click(do_action, inputs=[game_state, action_name, target, intent, approach], outputs=[game_state, status_box, action_box, transcript])
    accuse_button.click(accuse, inputs=[game_state, accused], outputs=[game_state, status_box, action_box, transcript])


if __name__ == "__main__":
    demo.launch()
