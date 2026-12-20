"""一鍵檢查 DeepSeek 連線：python tools/check_api.py"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.llm import LLMConfig, OpenAICompatibleProvider  # noqa: E402
from core.bootstrap import load_config  # noqa: E402
from core.schema import NarratorOutput  # noqa: E402


def main() -> None:
    config = LLMConfig(load_config().get("llm", {}))
    print(f"provider={config.provider}  model={config.model}  base_url={config.base_url}")
    if config.provider != "openai_compatible":
        raise SystemExit("✗ config.yaml 的 provider 不是 openai_compatible（或 .env 的 LLM_PROVIDER 把它改成了 stub）。")
    if not config.api_key:
        raise SystemExit("✗ 找不到 LLM_API_KEY：請確認 .env 在 agent-game 資料夾裡，且你是在這個資料夾執行指令。")
    print(f"API Key：已讀到（{config.api_key[:5]}…，共 {len(config.api_key)} 字元）")

    provider = OpenAICompatibleProvider(config)
    started = time.perf_counter()
    try:
        raw, meta = provider.generate(
            "你是悬疑游戏旁白。只输出 JSON。",
            "用一句话描述一间安静的书房，clue_ids 为空列表。",
            NarratorOutput,
        )
        result = NarratorOutput.model_validate(raw)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if "401" in msg:
            msg += "\n→ Key 錯誤或已失效，請到 DeepSeek 後台確認。"
        elif "402" in msg:
            msg += "\n→ 帳戶餘額不足，請到 DeepSeek 後台儲值。"
        elif "timed out" in msg.lower() or "connect" in msg.lower():
            msg += "\n→ 網路連不到 api.deepseek.com，檢查網路或 VPN。"
        raise SystemExit(f"✗ 呼叫失敗：{msg}")
    finally:
        provider.client.close()

    ms = (time.perf_counter() - started) * 1000
    print(f"✓ 連線成功（{ms:.0f} ms，{meta.get('total_tokens')} tokens）")
    print(f"模型回覆：{result.text}")


if __name__ == "__main__":
    main()
