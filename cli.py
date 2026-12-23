from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from core.bootstrap import build_engine  # noqa: E402
from core.ordinary_objects import all_items
from core.rules import available_actions, ROOM_DISPLAY_NAMES  # noqa: E402
from core.schema import GameStatus, PlayerAction  # noqa: E402

HELP = """
可用命令（只是常用操作，不是封閉選單）：
  actions                         查看當前場景的操作提示
  do <自然語言描述>                自由描述任何行動，例如「我想撬開書房窗戶」
  move <room>                     移動到相鄰房間
  search                          仔細搜索當前房間
  take <CLUE_OR_ITEM_ID>           收取已發現的線索或物品
  unlock <room>                   使用鑰匙開門
  interact <object> <方法>          與場景物件互動，例如 interact study_window 我用工具拆木條
  use <ITEM_ID> <door>             使用物品打開門
  hide <CLUE_OR_ITEM_ID>           藏起物品
  talk <文字>                     與當前凶手角色自由對話；可以撒謊、談判、試探或調情
  escape                          嘗試使用目前已打通的任一離開方式
  accuse <姓名>                   離開住宅後作出最後指認
  status                          查看公開狀態
  help                            顯示說明
  say <文字>                      對環境正常音量說話（不指定對象）
  shout <文字>                    跨房間大喊
  whisper <文字>                  低聲說話
  resume                          確認安全後恢復暫停中的遊戲
  quit                            結束

故事最長五天，每天分上午、下午、晚上三個時段；每個時段最多三次主要行動，共最多 45 次。連續對話在同一社交場景中最多八輪，算作一次主要行動；離開對話或切換到其他行動後，下一次交談會重新消耗行動。
"""


def show_status(state, case, engine):
    remaining = max(0, state.time_limit_minutes - state.elapsed_minutes)
    print(f"\n第 {state.day} 天｜{state.slot.value}｜已過 {state.elapsed_minutes // 60} 小時 {state.elapsed_minutes % 60} 分｜剩餘 {remaining // 60} 小時 {remaining % 60} 分")
    print(f"位置：{ROOM_DISPLAY_NAMES.get(state.player_room, state.player_room)}｜已行動 {state.total_actions} 次")
    print(f"場景：{case.scene_descriptions.get(state.player_room, '')}")
    print(f"本時段行動：{state.actions_in_slot}/{engine.max_actions_per_slot}｜剩餘 {max(0, engine.max_actions_per_slot - state.actions_in_slot)} 次")
    if state.conversation_session_active:
        print(f"連續對話：{state.conversation_turns_in_session}/{engine.max_talk_turns_per_session} 輪（只計一次主要行動）")
    print(f"{engine.persona.display_name}：" + (state.observed_actor.get("impression", "尚未觀察神情。") if state.player_room==state.killer_room else "目前不在場。"))
    names = {i.id:i.name for i in all_items(state, case)}
    names.update({c.id:c.description for c in case.clues})
    print(f"背包：{', '.join(names.get(i, '隨身物品') for i in state.inventory) or '空'}")
    if state.improvised_resources:
        print(f"臨時工具：{', '.join(state.improvised_resources)}")
    discovered = [x for x in state.discovered_clues if state.clue_status[x].value != "destroyed"]
    visible_items = [i.name for i in all_items(state, case) if i.id in state.discovered_items and i.id not in state.inventory and state.item_locations.get(i.id) == state.player_room]
    print(f"已發現線索：{len(discovered)} 條")
    for clue in case.clues:
        if clue.id in discovered: print(f"  - {clue.description}")
    print(f"當前房間可見物品：{', '.join(visible_items) or '無'}")
    if state.escape_pending:
        print("已找到離開方式；可以指認。")
    print("常見操作提示：")
    for item in available_actions(state, case):
        print(f"  {item['action']} {item.get('target','')}: {item['description']}")


def parse_action(line: str) -> PlayerAction | None:
    command, _, rest = line.strip().partition(" ")
    rest = rest.strip()
    if command in {"help", "actions", "status", "quit", ""}:
        return None
    if command == "do":
        return PlayerAction(action="freeform", text=rest)
    if command in {"talk", "say", "shout", "whisper"}:
        return PlayerAction(action="talk", text=rest, target="ambient" if command == "say" else None, volume={"talk":"normal", "say":"normal", "shout":"loud", "whisper":"whisper"}[command])
    if command == "accuse":
        return PlayerAction(action="accuse", target=rest)
    if command in {"move", "take", "unlock", "hide"}:
        return PlayerAction(action=command, target=rest)
    if command == "interact":
        target, _, description = rest.partition(" ")
        return PlayerAction(action="interact", target=target, text=description)
    if command == "use":
        item, _, door = rest.partition(" ")
        return PlayerAction(action="use_item", target=item, text=door)
    if command in {"search", "escape", "wait", "observe"}:
        return PlayerAction(action=command)
    raise ValueError("未知命令。輸入 help 查看常用操作。")


def main() -> None:
    parser = argparse.ArgumentParser(description="AI 推理乙遊智能體 - CLI")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--resume", metavar="GAME_ID", help="恢復指定本機存檔（遊戲紀錄 ID）")
    args = parser.parse_args()

    engine = build_engine()
    state = engine.resume_saved(args.resume) if args.resume else engine.new_game(seed=args.seed)
    if state is None:
        parser.error("找不到有效存檔。請確認遊戲紀錄 ID。")
    print("\n=== 灰牆之後 ===")
    print("角色由 AI 驅動；本作包含囚禁與懸疑暴力題材。")
    print(engine.case.opening)
    print(HELP)
    show_status(state, engine.case, engine)

    while state.status in {GameStatus.ONGOING, GameStatus.PAUSED}:
        try:
            line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已退出。")
            break
        if line == "quit":
            break
        if line == "help":
            print(HELP)
            continue
        if line in {"status", "actions"}:
            show_status(state, engine.case, engine)
            continue
        if state.status == GameStatus.PAUSED:
            if line == "resume":
                result = engine.resume(state)
                state = result.state
                print(result.player_message)
                continue
            print("遊戲已暫停。確認安全後可輸入 resume，或 quit 離開。")
            continue
        try:
            if line == "休息" and state.night_pending:
                result=engine.finish_night(state)
                state=result.state
                print("\n".join([result.player_message,*result.notices]))
                continue
            if line.startswith("案件整理 ") and state.night_pending:
                result=engine.submit_nightly_review(state,line.split(" ",1)[1])
                state=result.state
                print(result.player_message)
                continue
            action = parse_action(line)
            if action is None:
                continue
            result = engine.submit_action(state, action)
            state = result.state
            print(f"\n{result.player_message}")
            if result.killer_speech:
                print(f"{engine.persona.display_name}：{result.killer_speech}")
            if result.narration:
                print(f"旁白：{result.narration}")
            for notice in result.notices:
                print(f"[場景] {notice}")
            # Internal model rejection diagnostics stay in developer logs.
            show_status(state, engine.case, engine)
        except Exception as exc:
            print(f"動作錯誤：{exc}")

    if state.status != GameStatus.ONGOING:
        print(f"\n=== 結局：{state.status.value} ===")
        print(f"原因：{state.ending_reason}")
    print(f"本局記錄：runs/{state.game_id}/")


if __name__ == "__main__":
    main()
