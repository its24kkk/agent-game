from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.llm import _strict_json_schema  # noqa: E402
from core.schema import KillerOutput  # noqa: E402


def test_strict_schema_requires_all_output_fields():
    schema = _strict_json_schema(KillerOutput.model_json_schema())
    assert set(schema["required"]) == set(schema["properties"])
    assert schema["additionalProperties"] is False
    assert "default" not in str(schema)


def test_deepseek_json_mode_sends_schema_and_extra_body():
    import json
    import httpx
    from agents.llm import LLMConfig, OpenAICompatibleProvider

    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        content = json.dumps({"thought": "t", "speech": "s", "actions": [], "stat_proposals": [],
                              "world_proposals": [], "plan_update": None, "claim_tags": []})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {}})

    config = LLMConfig({"provider": "openai_compatible", "model": "deepseek-flash",
                        "base_url": "https://api.deepseek.com", "prefer_json_schema": False,
                        "extra_body": {"thinking": {"type": "disabled"}}})
    config.api_key = "test-key"
    provider = OpenAICompatibleProvider(config)
    provider.client = httpx.Client(transport=httpx.MockTransport(handler))
    raw, _ = provider.generate("sys", "user", KillerOutput)
    body = captured["body"]
    assert body["response_format"] == {"type": "json_object"}
    assert body["thinking"] == {"type": "disabled"}
    assert "stat_proposals" in body["messages"][0]["content"]
    assert KillerOutput.model_validate(raw).speech == "s"
