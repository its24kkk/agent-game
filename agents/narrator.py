from __future__ import annotations

from .llm import LLMGateway
from core.schema import CaseData, GameState, NarratorOutput


class NarratorAgent:
    def __init__(self, gateway: LLMGateway) -> None:
        self.gateway = gateway

    def narrate(self, state: GameState, case: CaseData, view: dict) -> NarratorOutput:
        from pathlib import Path
        prompt = (Path(__file__).resolve().parents[1] / "prompts" / "narrator.md").read_text(encoding="utf-8")
        result = view.get("action_result", {})
        message = result.get("message", "場景暫時安靜下來。")
        clue_ids = result.get("revealed_clues", [])
        scene = view.get("scene_description", "")
        check = result.get("skill_check")
        if check:
            check_line = (
                f"這次檢定骰點 {check.get('rolls', [check['natural_roll']])}，取值 {check['natural_roll']} + {check['modifier']} = {check['total']}，"
                f"難度 {check['difficulty']}，結果為 {check['outcome']}。"
            )
        else:
            check_line = ""
        scene_line = scene.split("。", 1)[0] + "。" if scene else ""
        fallback = lambda: NarratorOutput(
            text=" ".join(part for part in [message, check_line, scene_line, "你仍可以選擇其他合理做法。"] if part),
            clue_ids=clue_ids,
        )
        return self.gateway.generate_json(
            NarratorOutput,
            prompt,
            f"只根據以下公開資料敘述，不得增加新事實：\n{view}",
            fallback,
            game_id=state.game_id,
            call_type="narrator",
        )
