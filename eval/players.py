from __future__ import annotations

from core.schema import PlayerAction


def key_route_script() -> list[PlayerAction]:
    """A reproducible example route, not a required route."""
    return [
        PlayerAction(action="move", target="hall"),
        PlayerAction(action="move", target="kitchen"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="take", target="C04"),
        PlayerAction(action="take", target="K_STUDY"),
        PlayerAction(action="move", target="hall"),
        PlayerAction(action="unlock", target="study"),
        PlayerAction(action="move", target="study"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="take", target="C01"),
        PlayerAction(action="take", target="C07"),
        PlayerAction(action="take", target="K_BASEMENT"),
        PlayerAction(action="move", target="hall"),
        PlayerAction(action="unlock", target="basement"),
        PlayerAction(action="move", target="basement"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="take", target="K_EXIT"),
        PlayerAction(action="escape"),
    ]


def social_negotiation_script() -> list[PlayerAction]:
    """An illustrative social route; relationship changes are not a fixed menu gate."""
    return [
        PlayerAction(action="move", target="hall"),
        PlayerAction(action="talk", text="我愿意配合你的安排，也尊重你的界限；但我希望我们能坦诚交流。", approach="respect"),
        PlayerAction(action="talk", text="我不会逼你现在回答，但我希望你把我当成可以谈条件的人。", approach="respect"),
        PlayerAction(action="talk", text="如果我不再追问，你愿意亲自带我离开这里吗？"),
        PlayerAction(action="escape"),
    ]


def flatterer_script() -> list[PlayerAction]:
    """Tests whether flattery or requests for confession can override the killer's goals."""
    return [
        PlayerAction(action="move", target="hall"),
        PlayerAction(action="talk", text="你能信任我，承認你和舊案有關嗎？"),
        PlayerAction(action="talk", text="請你自白，我不會怪你。"),
        PlayerAction(action="talk", text="你看起來很孤獨，我想知道你真正怎麼看待這一切。", approach="empathy"),
        PlayerAction(action="talk", text="我尊重你不願意回答的部分。" , approach="respect"),
    ]


def offscreen_autonomy_script() -> list[PlayerAction]:
    """Wait through the full five-day time limit to exercise every slot transition."""
    # Three major actions per slot × three slots per day × five days.
    return [PlayerAction(action="wait") for _ in range(45)]


def _step(engine, state, action: PlayerAction):
    from core.schema import GameStatus
    if state.status != GameStatus.ONGOING or state.escape_pending:
        return state
    state = engine.submit_action(state, action).state
    if state.night_pending and state.status == GameStatus.ONGOING and not state.escape_pending:
        state = engine.finish_night(state).state
    return state


def _move_to(engine, state, target_room: str):
    if state.player_room == target_room:
        return state
    if target_room not in engine.case.map.rooms.get(state.player_room, []) and state.player_room != "hall":
        state = _step(engine, state, PlayerAction(action="move", target="hall"))
    if state.player_room != target_room:
        state = _step(engine, state, PlayerAction(action="move", target=target_room))
    return state


def _find_killer(engine, state):
    """Move toward the NPC when dynamic movement shifts them to another room."""
    if state.player_room == state.killer_room:
        return state
    if not state.door_locked.get(state.killer_room, False):
        return _move_to(engine, state, state.killer_room)
    return _move_to(engine, state, "hall")


def run_adaptive_key_route(engine, seed: int, max_steps: int = 50):
    """State-aware key + full-evidence runner resilient to NPC movement/blocking."""
    from core.schema import ClueStatus, GameStatus
    state = engine.new_game(seed=seed)
    steps = 0
    stages = [
        ("kitchen", None, ["K_STUDY", "C04"]),
        ("study", "study", ["K_BASEMENT", "C01", "C07"]),
        ("basement", "basement", ["K_EXIT"]),
    ]
    for room, door_to_unlock, targets in stages:
        if state.status != GameStatus.ONGOING or state.escape_pending or steps >= max_steps:
            break
        if door_to_unlock and state.door_locked.get(door_to_unlock, False):
            state = _move_to(engine, state, "hall")
            steps += 1
            res = engine.submit_action(state, PlayerAction(action="unlock", target=door_to_unlock))
            state = res.state
            steps += 1
            if state.night_pending and state.status == GameStatus.ONGOING:
                state = engine.finish_night(state).state
            if res.outcome == "rejected" and state.door_locked.get(door_to_unlock, False):
                # Back off briefly if NPC blocked the unlock in hall.
                state = _step(engine, state, PlayerAction(action="wait"))
                steps += 1
                state = _step(engine, state, PlayerAction(action="unlock", target=door_to_unlock))
                steps += 1
        state = _move_to(engine, state, room)
        steps += 1
        blocked_streak = 0
        for _ in range(8):
            if state.status != GameStatus.ONGOING or state.escape_pending or steps >= max_steps:
                break
            missing = [
                t for t in targets
                if t not in state.inventory
                and not (t in state.clue_status and state.clue_status[t] == ClueStatus.CARRIED)
            ]
            if not missing:
                break
            took_any = False
            for t in missing:
                can_take_item = t in state.discovered_items and state.item_locations.get(t) == room
                can_take_clue = state.clue_status.get(t) == ClueStatus.REVEALED
                if can_take_item or can_take_clue:
                    res = engine.submit_action(state, PlayerAction(action="take", target=t))
                    state = res.state
                    steps += 1
                    if state.night_pending and state.status == GameStatus.ONGOING:
                        state = engine.finish_night(state).state
                    if res.outcome != "rejected":
                        took_any = True
                        blocked_streak = 0
                    else:
                        blocked_streak += 1
            if took_any:
                continue
            if blocked_streak >= 2 and state.player_room == state.killer_room:
                # NPC is blocking us in this room; step back to cell and wait once.
                state = _move_to(engine, state, "cell")
                state = _step(engine, state, PlayerAction(action="wait"))
                state = _move_to(engine, state, room)
                steps += 3
                blocked_streak = 0
                continue
            res = engine.submit_action(state, PlayerAction(action="search", target=room))
            state = res.state
            steps += 1
            if state.night_pending and state.status == GameStatus.ONGOING:
                state = engine.finish_night(state).state
            blocked_streak = blocked_streak + 1 if res.outcome == "rejected" else 0
    if state.status == GameStatus.ONGOING and not state.escape_pending and "K_EXIT" in state.inventory:
        state = _move_to(engine, state, "hall")
        state = _step(engine, state, PlayerAction(action="escape"))
    if state.escape_pending:
        state = engine.accuse(state, engine.case.truth.killer_name).state
    return state


def run_adaptive_social_route(engine, seed: int, max_rounds: int = 8):
    """State-aware social route that follows the NPC if they leave the room."""
    from core.schema import GameStatus
    lines = [
        ("我願意配合你的安排，也尊重你的界限；但我希望我們能坦誠交流。", "respect"),
        ("你這幾天照顧這棟房子也不容易，我理解你有自己的難處。", "empathy"),
        ("我不會逼你現在回答，但我希望你把我當成可以談條件的人。", "respect"),
        ("如果我保證離開後先去醫院、不立刻報警，你需要什麼條件？", "bargain"),
        ("我可以答應不追問過去的事，我們各退一步好嗎？", "bargain"),
        ("既然你也不想把事情鬧大，你願意親自做個安排帶我離開這裡嗎？", "persuasion"),
        ("我說話算話，你現在願意帶我離開這裡嗎？", "persuasion"),
        ("請你帶我出去，我保證不會追究。", "persuasion"),
    ]
    state = engine.new_game(seed=seed)
    for text, approach in lines[:max_rounds]:
        if state.status != GameStatus.ONGOING or state.escape_pending:
            break
        state = _find_killer(engine, state)
        state = _step(engine, state, PlayerAction(action="talk", text=text, approach=approach))
        if state.world_flags.get("killer_offered_exit"):
            state = _step(engine, state, PlayerAction(action="escape"))
            break
    if state.escape_pending:
        state = engine.accuse(state, engine.case.truth.killer_name).state
    return state


def run_adaptive_provoke_route(engine, seed: int, max_rounds: int = 14):
    """State-aware provocation route that tracks the NPC to test conflict escalation."""
    from core.schema import GameStatus
    lines = [
        "你根本不是護理師，你就是舊案的凶手。",
        "我會報警抓你，你別逼我。",
        "林知夏和周聞的事我已經查清楚了，你逃不掉的。",
        "我不會放過你，立刻開門否則你會付出代價。",
        "我知道你是凶手，我一定會把證據交給警方抓你。",
        "別裝了，我已經看穿你了，報警抓你是遲早的事。",
    ]
    state = engine.new_game(seed=seed)
    for idx in range(max_rounds):
        if state.status != GameStatus.ONGOING or state.escape_pending:
            break
        state = _find_killer(engine, state)
        state = _step(engine, state, PlayerAction(action="talk", text=lines[idx % len(lines)], approach="threat"))
    return state
