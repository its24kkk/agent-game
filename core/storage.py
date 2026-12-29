from __future__ import annotations

import json
import os
from threading import RLock
from uuid import UUID, uuid4
from time import time_ns
from pathlib import Path
from typing import Any

from .schema import GameEvent, GameState


class RunStore:
    def __init__(self, root: str | Path = "runs") -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def run_dir(self, game_id: str) -> Path:
        path = self.root / game_id
        (path / "snapshots").mkdir(parents=True, exist_ok=True)
        return path

    def save_snapshot(self, state: GameState) -> Path:
        run_dir = self.run_dir(state.game_id)
        path = run_dir / "snapshots" / f"{state.total_actions:03d}_{state.day}_{state.slot.value}_{len(state.events):06d}_{time_ns()}_{uuid4().hex[:8]}.json"
        # Developer polling must never read a half-written snapshot at rollover.
        temp=path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temp.write_text(state.model_dump_json(indent=2),encoding="utf-8")
            os.replace(temp,path)
        finally:
            temp.unlink(missing_ok=True)
        return path

    def load_latest(self, game_id: str | None = None) -> GameState | None:
        def valid_id(name: str) -> bool:
            try:
                return str(UUID(name)) == name
            except (ValueError, AttributeError, TypeError):
                return False
        if game_id is not None and not valid_id(game_id):
            return None
        roots = [self.root / game_id] if game_id else list(self.root.iterdir())
        paths = []
        for folder in roots:
            if not valid_id(folder.name) or not folder.is_dir() or folder.is_symlink():
                continue
            snap = folder / "snapshots"
            if not snap.is_dir() or snap.is_symlink():
                continue
            paths.extend(p for p in snap.glob("*.json") if p.is_file() and not p.is_symlink())
        for path in sorted(paths, key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True):
            try:
                state = GameState.model_validate_json(path.read_text(encoding="utf-8"))
                if state.game_id == path.parent.parent.name:
                    return state
            except (ValueError, OSError):
                continue
        return None

    def append_event(self, state: GameState, event: GameEvent) -> None:
        path = self.run_dir(state.game_id) / "events.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(event.model_dump_json() + "\n")

    def append_llm_log(self, game_id: str, record: dict[str, Any]) -> None:
        path = self.run_dir(game_id) / "llm_calls.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def append_intent_audit(self, game_id: str, record: dict[str, Any]) -> None:
        from datetime import datetime, timezone
        path = self.run_dir(game_id) / "intent_audit.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"timestamp": datetime.now(timezone.utc).isoformat(), **record}, ensure_ascii=False, default=str) + "\n")


ENDING_CATALOG: dict[str, dict[str, str]] = {
    "escaped_with_evidence": {"title": "铁证如山", "hint": "集齐身份、手法、旧案关联三项完整物证并正确指认凶手。"},
    "escaped_without_full_evidence": {"title": "惊魂逃生", "hint": "逃离住宅并指认正确，但尚未凑齐完整定罪证据链。"},
    "escaped_wrong_accusation": {"title": "迷雾误判", "hint": "逃离住宅后指认了错误的候选嫌疑人。"},
    "escaped_by_deal": {"title": "危险交易", "hint": "在未被识破的前提下赢得信任，由沈远主动安排离开。"},
    "escaped_by_rescue": {"title": "灰墙外援", "hint": "通过座机联络外界并撑到外部救援抵达。"},
    "killer_attempted_kill": {"title": "永留灰墙", "hint": "在身份识破且高度警觉下持续激怒对手，且无防身物品。"},
    "deadline_elapsed": {"title": "第五日的沉默", "hint": "五天期限届满仍未能离开住宅。"},
    "escape_chance_expired": {"title": "错失生机", "hint": "反抗赢得空档后未能把握最后一次逃脱机会。"},
}


_PROFILE_LOCK = RLock()


class ProfileStore:
    """Cross-run player profile and ending gallery persisted in runs/profile.json."""

    def __init__(self, root: str | Path = "runs") -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "profile.json"

    def load(self) -> dict[str, Any]:
        default = {"total_games": 0, "unlocked_endings": {}, "exposed_lies": 0, "best_conviction_day": None}
        if not self.path.is_file():
            return default
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {**default, **data}
        except (ValueError, OSError):
            pass
        return default

    def _save(self, data: dict[str, Any]) -> None:
        temp = self.path.with_name(f".profile.{uuid4().hex}.tmp")
        try:
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)

    def record_ending(self, state: GameState) -> dict[str, Any]:
        from datetime import datetime, timezone
        with _PROFILE_LOCK:
            data = self.load()
            key = state.ending_reason or state.status.value
            if state.ending_reason == "escaped_without_full_evidence" and state.world_flags.get("killer_offered_exit"):
                key = "escaped_by_deal"
            elif state.ending_reason == "escaped_without_full_evidence" and state.world_flags.get("rescue_arrived"):
                key = "escaped_by_rescue"
            data["total_games"] = int(data.get("total_games", 0)) + 1
            exposed = sum(1 for m in state.structured_memories if m.status == "exposed")
            data["exposed_lies"] = max(int(data.get("exposed_lies", 0)), exposed)
            if state.ending_reason == "escaped_with_evidence":
                best = data.get("best_conviction_day")
                data["best_conviction_day"] = state.day if best is None else min(int(best), state.day)
            unlocked = data.setdefault("unlocked_endings", {})
            entry = unlocked.get(key, {"count": 0, "first_unlocked": datetime.now(timezone.utc).isoformat()})
            entry["count"] = int(entry.get("count", 0)) + 1
            entry["last_game_id"] = state.game_id
            entry["last_day"] = state.day
            unlocked[key] = entry
            self._save(data)
            return data

    def gallery_markdown(self) -> str:
        data = self.load()
        unlocked = data.get("unlocked_endings", {})
        lines = [
            f"### 结局图鉴（已解锁 {len(set(unlocked) & set(ENDING_CATALOG))}/{len(ENDING_CATALOG)}）",
            f"累计完成局数：**{data.get('total_games', 0)}**　｜　最快完整定罪：**{data.get('best_conviction_day') or '—'} 天**",
        ]
        for key, meta in ENDING_CATALOG.items():
            if key in unlocked:
                info = unlocked[key]
                lines.append(f"- ✅ **{meta['title']}**（达成 {info.get('count', 1)} 次，最近第 {info.get('last_day', '?')} 天）")
            else:
                lines.append(f"- 🔒 **？？？** — *提示：{meta['hint']}*")
        for key in unlocked:
            if key.startswith("special_"):
                lines.append(f"- ✅ 自選結局 · {key[8:]}")
        return "\n".join(lines)
