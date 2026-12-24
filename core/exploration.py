"""Player-known topology and fixture lookup, separate from the hidden case map."""
from __future__ import annotations
from .ordinary_objects import all_items
import re
from .schema import CaseData, GameState, InvestigationTarget

ROOM_NAMES = {'cell':'護理房','hall':'走廊','kitchen':'廚房','study':'書房','basement':'地下室','exit':'出口'}


def known_rooms(state: GameState, case: CaseData) -> list[str]:
    return list(dict.fromkeys([*state.visited_rooms, state.player_room]))


def known_map(state: GameState, case: CaseData) -> str:
    visited = known_rooms(state, case)
    lines = ['**住宅草圖（只包含已踏入或從已知區域可見的連接）**']
    for room in visited:
        label = ROOM_NAMES.get(room, room) + ('（你在這裡）' if room == state.player_room else '（曾進入）')
        lines.append(label)
        neighbors = case.map.rooms.get(room, [])
        for i, dest in enumerate(neighbors):
            status = '曾進入' if dest in visited else '尚未進入'
            if state.door_locked.get(dest, False): status += '；門鎖著'
            lines.append(('└─ ' if i==len(neighbors)-1 else '├─ ') + ROOM_NAMES.get(dest,dest) + ' · ' + status)
    return '\n\n'.join(lines)


def lookup_target(case: CaseData, room: str, text: str | None) -> InvestigationTarget | None:
    if not text: return None
    norm = lambda value: re.sub(r'\s+', '', value.casefold())
    candidate = norm(text)
    ranked = []
    for obj in case.investigation_targets:
        if obj.room != room: continue
        if candidate == norm(obj.id): return obj
        for name in (obj.name, *obj.aliases):
            key = norm(name)
            if key and key in candidate: ranked.append((len(key), obj))
    return max(ranked,key=lambda p:p[0])[1] if ranked else None


def route_to(state, case, destination):
    from collections import deque
    known = set(known_rooms(state, case))
    def bfs(allow_locked):
        queue = deque([(state.player_room, [])])
        seen = {state.player_room}
        while queue:
            room, path = queue.popleft()
            if room == destination: return path
            if room not in known: continue
            for dest in case.map.rooms.get(room, []):
                if dest not in seen and (allow_locked or not state.door_locked.get(dest, False)):
                    seen.add(dest)
                    queue.append((dest, path + [dest]))
        return None
    return bfs(False) or bfs(True)

def accessible_item(state, case, target):
    for item in all_items(state, case):
        if target == item.id and (item.id in state.inventory or
                (item.id in state.discovered_items and state.item_locations.get(item.id) == state.player_room)):
            return item
    clues = [*case.clues, *getattr(state, "dynamic_clues", {}).values()]
    for clue in clues:
        if target == clue.id and (clue.id in state.inventory or
                (clue.id in state.discovered_clues and state.clue_status[clue.id].value == "revealed"
                 and state.dropped_clue_locations.get(clue.id, clue.room) == state.player_room)):
            return clue
    return None
