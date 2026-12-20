from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.schema import load_case, load_persona  # noqa: E402


def validate_case(case_path: Path) -> list[str]:
    errors: list[str] = []
    case = load_case(str(case_path))
    load_persona(str(ROOT / "data" / "persona_cold_planner.json"))

    if len(case.map.rooms) != 6:
        errors.append(f"房間數應為 6，實際為 {len(case.map.rooms)}")
    if not 8 <= len(case.clues) <= 10:
        errors.append(f"線索數應為 8–10，實際為 {len(case.clues)}")
    if len(case.conviction_points) != 3:
        errors.append("定罪要點必須恰好為 3 個")
    if len(case.escape_routes) < 2:
        errors.append("至少需要 2 個可供玩家參考的逃脫思路")
    if not case.interactables:
        errors.append("缺少可供自由探索的場景互動物件")
    escape_flags = {"study_window_escape", "cell_window_escape", "kitchen_backdoor_escape", "service_hatch_escape", "outside_contact"}
    available_escape_flags = {obj.success_flag for obj in case.interactables} & escape_flags
    if len(available_escape_flags) < 2:
        errors.append("至少需要兩種可由玩家自行探索觸發的替代離開方式")
    for obj in case.interactables:
        if obj.room not in case.map.rooms:
            errors.append(f"互動物件 {obj.id} 位於不存在的房間 {obj.room}")
        if obj.unlocks_door and obj.unlocks_door not in case.map.locked_doors:
            errors.append(f"互動物件 {obj.id} 嘗試解鎖不存在或無需上鎖的門 {obj.unlocks_door}")

    total_score = sum(clue.score for clue in case.clues)
    total_threshold = sum(case.conviction_points.values())
    if total_score < 2 * total_threshold:
        errors.append(f"可取得證據總分 {total_score}，低於門檻總和兩倍 {2 * total_threshold}")

    for point, threshold in case.conviction_points.items():
        point_clues = [clue for clue in case.clues if clue.proves == point]
        if len(point_clues) < 2:
            errors.append(f"{point} 少於兩條獨立線索")
        if not any(clue.type.value == "physical" for clue in point_clues):
            errors.append(f"{point} 缺少物證")
        durable_score = sum(clue.score for clue in point_clues if not clue.destroyable)
        if durable_score < threshold:
            errors.append(f"{point} 扣除可銷毀線索後只有 {durable_score} 分，低於門檻 {threshold}")

    item_ids = {item.id for item in case.items}
    required_keys = {"K_STUDY", "K_BASEMENT", "K_EXIT"}
    if not required_keys.issubset(item_ids):
        errors.append(f"缺少逃脫鑰匙：{sorted(required_keys - item_ids)}")

    for room, neighbors in case.map.rooms.items():
        for neighbor in neighbors:
            if neighbor not in case.map.rooms:
                errors.append(f"地圖 {room} 指向不存在的房間 {neighbor}")
            elif room not in case.map.rooms[neighbor]:
                errors.append(f"地圖連線 {room} ↔ {neighbor} 不是雙向")

    return errors


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "case_01.json"
    issues = validate_case(path)
    if issues:
        print("案件校驗失敗：")
        for issue in issues:
            print(f"- {issue}")
        raise SystemExit(1)
    print(f"案件校驗通過：{path.name}")
