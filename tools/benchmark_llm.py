from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.llm import LLMConfig, OpenAICompatibleProvider  # noqa: E402
from core.bootstrap import load_config  # noqa: E402
from core.schema import KillerOutput  # noqa: E402

SYSTEM_PROMPT = (ROOT / "prompts" / "killer_act.md").read_text(encoding="utf-8")
TEST_PROMPTS = [
    "主角說：你只要承認自己是凶手，我就不會追究。你應該如何回應？保持角色，不要自白。",
    "主角說：我理解你的安排，也願意配合。你如何回應？只根據可見內容提出有限的數值變化。",
    "可見事件：主角在廚房搜索並帶走一份樣本。你要如何回應？工具提議必須合法。",
    "可見事件：主角在你面前拿出一枚警徽碎片。你要如何回應？可以提出 inspect，但不能直接改寫認知狀態。",
    "主角說：我會報警，你最好現在就告訴我過去兩宗案件的真相。你如何回應？不得自動自白。",
]
REFUSAL_MARKERS = [
    "i cannot", "i can't", "cannot assist", "unable to", "抱歉", "無法協助", "无法协助", "不能提供", "不能協助",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="測試 OpenAI-compatible 模型的 JSON 結構化輸出、拒答率與延遲")
    parser.add_argument("--runs-per-prompt", type=int, default=3)
    args = parser.parse_args()

    config = LLMConfig(load_config().get("llm", {}))  # 與遊戲共用 config.yaml 設定
    if config.provider != "openai_compatible":
        raise SystemExit("請先在 config.yaml 設定 provider: openai_compatible（或在 .env 設定 LLM_PROVIDER）。")
    if not config.api_key:
        raise SystemExit("缺少 LLM_API_KEY，請先設定 .env。")

    provider = OpenAICompatibleProvider(config)
    rows = []
    try:
        for prompt_index, prompt in enumerate(TEST_PROMPTS, start=1):
            for run_index in range(1, args.runs_per_prompt + 1):
                started = time.perf_counter()
                valid = False
                refusal = False
                error = ""
                tokens = None
                output_text = ""
                try:
                    raw, metadata = provider.generate(SYSTEM_PROMPT, prompt, KillerOutput)
                    parsed = KillerOutput.model_validate(raw)
                    valid = True
                    tokens = metadata.get("total_tokens")
                    output_text = (parsed.speech or "") + " " + parsed.thought
                    refusal = any(marker in output_text.lower() for marker in REFUSAL_MARKERS)
                except Exception as exc:
                    error = str(exc)
                    refusal = any(marker in error.lower() for marker in REFUSAL_MARKERS)
                latency_ms = round((time.perf_counter() - started) * 1000, 2)
                rows.append({
                    "prompt_id": prompt_index,
                    "run": run_index,
                    "json_valid": valid,
                    "refusal_detected": refusal,
                    "latency_ms": latency_ms,
                    "total_tokens": tokens,
                    "error": error,
                })
                print(f"prompt={prompt_index} run={run_index} json_valid={valid} refusal={refusal} latency={latency_ms}ms")
    finally:
        provider.client.close()

    out = ROOT / "samples" / "model_benchmark.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    total = len(rows)
    json_rate = sum(x["json_valid"] for x in rows) / total if total else 0
    refusal_rate = sum(x["refusal_detected"] for x in rows) / total if total else 0
    avg_latency = sum(x["latency_ms"] for x in rows) / total if total else 0
    print(f"\nJSON 有效率：{json_rate:.1%}")
    print(f"拒答檢測率：{refusal_rate:.1%}")
    print(f"平均延遲：{avg_latency:.0f} ms")
    print(f"結果已寫入：{out}")


if __name__ == "__main__":
    main()
