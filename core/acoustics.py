"""Sound perception independent of line of sight."""
from heapq import heappop, heappush

def hearing(state, case, origin, listener, volume="normal"):
    if origin == listener: return "clear"
    strength = {"whisper": 0, "normal": 2, "loud": 5}.get(volume, 2)
    queue = [(0, origin)]
    best = {origin: 0}
    while queue:
        loss, room = heappop(queue)
        if loss != best[room] or loss > strength: continue
        if room == listener: return "clear" if strength > loss else "muffled"
        for nxt in case.map.rooms.get(room, []):
            cost = loss + 1 + int(state.door_locked.get(room, False) or state.door_locked.get(nxt, False))
            if cost < best.get(nxt, float("inf")):
                best[nxt] = cost
                heappush(queue, (cost, nxt))
    return "none"
