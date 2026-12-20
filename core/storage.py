from __future__ import annotations

import json
import os
from uuid import uuid4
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
        path = run_dir / "snapshots" / f"{state.total_actions:03d}_{state.day}_{state.slot.value}.json"
        # Developer polling must never read a half-written snapshot at rollover.
        temp=path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temp.write_text(state.model_dump_json(indent=2),encoding="utf-8")
            os.replace(temp,path)
        finally:
            temp.unlink(missing_ok=True)
        return path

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
