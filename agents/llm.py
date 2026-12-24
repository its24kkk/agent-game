from __future__ import annotations

import copy
import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMConfig:
    def __init__(self, raw: dict[str, Any] | None = None) -> None:
        load_dotenv()
        raw = raw or {}
        self.provider = os.getenv("LLM_PROVIDER", raw.get("provider", "stub"))
        self.model = os.getenv("LLM_MODEL", raw.get("model", "small-model"))
        self.base_url = os.getenv("LLM_BASE_URL", raw.get("base_url", "https://api.openai.com/v1"))
        self.api_key = os.getenv("LLM_API_KEY", "")
        if self.provider == "auto":
            self.provider = "openai_compatible" if self.api_key and not self.api_key.startswith("sk-在這裡") else "stub"

        self.timeout_seconds = float(os.getenv("LLM_TIMEOUT_SECONDS", raw.get("timeout_seconds", 20)))
        self.temperature = float(raw.get("temperature", 0.35))
        self.max_retries = int(raw.get("max_retries", 1))
        self.prefer_json_schema = bool(raw.get("prefer_json_schema", True))
        # Provider-specific extra fields merged into the request body,
        # e.g. DeepSeek: {"thinking": {"type": "disabled"}}.
        self.extra_body = dict(raw.get("extra_body") or {})
        budget = raw.get("budget") or {}
        self.soft_token_limit_per_game = int(budget.get("soft_token_limit_per_game", 0))
        self.hard_token_limit_per_game = int(budget.get("hard_token_limit_per_game", 0))
        self.max_consecutive_failures = int(budget.get("max_consecutive_failures", 3))
        self.circuit_cooldown_seconds = float(budget.get("circuit_cooldown_seconds", 60.0))


class OpenAICompatibleProvider:
    """Small HTTP adapter for providers exposing an OpenAI-compatible chat-completions endpoint."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        try:
            self.client = httpx.Client(timeout=config.timeout_seconds)
        except (ValueError, httpx.InvalidURL):
            # Malformed NO_PROXY / HTTP_PROXY env vars should not crash startup.
            self.client = httpx.Client(timeout=config.timeout_seconds, trust_env=False)

    def generate(self, system_prompt: str, user_prompt: str, schema: type[T]) -> tuple[dict[str, Any], dict[str, Any]]:
        if not self.config.api_key:
            raise RuntimeError("LLM_API_KEY 未設定。")
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {self.config.api_key}", "Content-Type": "application/json"}
        json_schema = schema.model_json_schema()
        if not self.config.prefer_json_schema:
            # JSON mode does not enforce a schema; append a compact field contract
            # (instead of full verbose JSON Schema) to save prompt tokens while
            # keeping the system prompt static for provider prefix caching.
            system_prompt = (
                system_prompt
                + "\n\n输出必须是单个 JSON 对象，仅包含以下字段（不得添加额外字段）：\n"
                + _compact_schema_hint(schema)
            )
        body: dict[str, Any] = {
            "model": self.config.model,
            "temperature": self.config.temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        body.update(self.config.extra_body)
        if self.config.prefer_json_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__.lower(),
                    "strict": True,
                    "schema": _strict_json_schema(schema.model_json_schema()),
                },
            }
        else:
            body["response_format"] = {"type": "json_object"}

        response = self.client.post(url, headers=headers, json=body)
        if response.status_code == 400 and self.config.prefer_json_schema:
            # Some OpenAI-compatible providers support JSON mode but not strict JSON Schema.
            body["response_format"] = {"type": "json_object"}
            body["messages"][0]["content"] = (
                body["messages"][0]["content"]
                + "\n\n输出必须是单个 JSON 对象，仅包含以下字段（不得添加额外字段）：\n"
                + _compact_schema_hint(schema)
            )
            response = self.client.post(url, headers=headers, json=body)
        response.raise_for_status()
        payload = response.json()
        content = payload["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        parsed = json.loads(content)
        usage = payload.get("usage", {})
        meta = {
            "provider": "openai_compatible",
            "model": self.config.model,
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
        }
        return parsed, meta


class LLMGateway:
    _SOFT_DOWNGRADE_CALLS = {"narrator", "killer_plan", "killer_reflect"}

    def __init__(self, config: LLMConfig, store=None) -> None:
        self.config = config
        self.store = store
        self.latest_calls = {}
        self.game_token_usage: dict[str, int] = {}
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0
        if config.provider not in {"stub", "openai_compatible"}:
            raise ValueError(f"不支援的 LLM_PROVIDER：{config.provider}")
        self.provider = OpenAICompatibleProvider(config) if config.provider == "openai_compatible" else None

    def generate_json(
        self,
        schema: type[T],
        system_prompt: str,
        user_prompt: str,
        fallback: Callable[[], T],
        *,
        game_id: str,
        call_type: str,
    ) -> T:
        started = time.perf_counter()
        errors: list[str] = []
        metadata: dict[str, Any] = {"provider": self.config.provider, "model": self.config.model}

        if self.provider is None:
            result = fallback()
            metadata["fallback"] = True
            metadata["reason"] = "stub_provider"
            self._log(game_id, call_type, system_prompt, user_prompt, result.model_dump(mode="json"), metadata, started, True)
            return result

        used_tokens = self.game_token_usage.get(game_id, 0)
        if self.config.hard_token_limit_per_game > 0 and used_tokens >= self.config.hard_token_limit_per_game:
            result = fallback()
            metadata.update({"fallback": True, "reason": "budget_hard_limit", "game_tokens": used_tokens})
            self._log(game_id, call_type, system_prompt, user_prompt, result.model_dump(mode="json"), metadata, started, True)
            return result
        if (
            self.config.soft_token_limit_per_game > 0
            and used_tokens >= self.config.soft_token_limit_per_game
            and call_type in self._SOFT_DOWNGRADE_CALLS
        ):
            result = fallback()
            metadata.update({"fallback": True, "reason": "budget_soft_downgrade", "game_tokens": used_tokens})
            self._log(game_id, call_type, system_prompt, user_prompt, result.model_dump(mode="json"), metadata, started, True)
            return result
        if self._circuit_open_until and time.monotonic() < self._circuit_open_until:
            result = fallback()
            metadata.update({"fallback": True, "reason": "circuit_open"})
            self._log(game_id, call_type, system_prompt, user_prompt, result.model_dump(mode="json"), metadata, started, True)
            return result

        attempts = self.config.max_retries + 1
        for attempt in range(attempts):
            try:
                raw, meta = self.provider.generate(system_prompt, user_prompt, schema)
                # Models sometimes add stray fields (e.g. "trigger" inside
                # stat_proposals); strip unknown keys instead of failing
                # validation and falling back to the stub.
                result = schema.model_validate(_strip_unknown_fields(schema, raw))
                self._consecutive_failures = 0
                self._circuit_open_until = 0.0
                total_tokens = int(meta.get("total_tokens") or 0)
                if total_tokens > 0:
                    self.game_token_usage[game_id] = used_tokens + total_tokens
                    if len(self.game_token_usage) > 256:
                        self.game_token_usage.pop(next(iter(self.game_token_usage)))
                metadata.update(meta)
                metadata["attempt"] = attempt + 1
                self._log(game_id, call_type, system_prompt, user_prompt, result.model_dump(mode="json"), metadata, started, True)
                return result
            except Exception as exc:
                errors.append(str(exc))

        self._consecutive_failures += 1
        if self.config.max_consecutive_failures > 0 and self._consecutive_failures >= self.config.max_consecutive_failures:
            self._circuit_open_until = time.monotonic() + self.config.circuit_cooldown_seconds
        result = fallback()
        metadata.update({"fallback": True, "errors": errors})
        self._log(game_id, call_type, system_prompt, user_prompt, result.model_dump(mode="json"), metadata, started, False)
        return result

    def _log(self, game_id: str, call_type: str, system_prompt: str, user_prompt: str, output: dict[str, Any], meta: dict[str, Any], started: float, valid: bool) -> None:
        # Record mode independently of file storage; never expose secrets or raw errors in player UI.
        self.latest_calls.setdefault(game_id,{})[call_type]={"provider":meta.get("provider"),"model":meta.get("model"),"fallback":bool(meta.get("fallback")), "schema_valid":valid}
        if len(self.latest_calls)>256:
            self.latest_calls.pop(next(iter(self.latest_calls)))
        if self.store is None:
            return
        self.store.append_llm_log(game_id, {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "call_type": call_type,
            "system_prompt_chars": len(system_prompt),
            "user_prompt_chars": len(user_prompt),
            "agent_input": user_prompt,
            "output": output,
            "metadata": meta,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "schema_valid": valid,
        })


def _strip_unknown_fields(schema: type[BaseModel], raw: Any) -> Any:
    """Recursively drop keys the schema does not declare."""
    if not isinstance(raw, dict):
        return raw
    cleaned: dict[str, Any] = {}
    for name, field in schema.model_fields.items():
        if name not in raw:
            continue
        value = raw[name]
        nested = _nested_model(field.annotation)
        if nested is not None and isinstance(value, dict):
            value = _strip_unknown_fields(nested, value)
        elif nested is not None and isinstance(value, list):
            value = [_strip_unknown_fields(nested, item) if isinstance(item, dict) else item
                     for item in value]
        cleaned[name] = value
    return cleaned


def _nested_model(annotation: Any) -> type[BaseModel] | None:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    for arg in getattr(annotation, "__args__", ()) or ():
        found = _nested_model(arg)
        if found is not None:
            return found
    return None


def _compact_schema_hint(schema: type[BaseModel]) -> str:
    """Compact, deterministic field spec for JSON-mode providers (~65% fewer tokens)."""
    def fmt_type(ann: Any) -> str:
        from typing import get_args, get_origin
        origin = get_origin(ann)
        args = get_args(ann)
        if origin is None:
            if isinstance(ann, type) and issubclass(ann, BaseModel):
                inner = ", ".join(f'"{k}": {fmt_type(f.annotation)}' for k, f in ann.model_fields.items())
                return "{" + inner + "}"
            return getattr(ann, "__name__", str(ann))
        origin_name = getattr(origin, "__name__", str(origin))
        if origin_name == "Literal":
            return "|".join(json.dumps(a, ensure_ascii=False) for a in args)
        if origin is list:
            return f"[{fmt_type(args[0])}]" if args else "[]"
        if origin is dict:
            return "{key: val}"
        if str(origin).endswith("Union") or origin_name == "UnionType":
            return "|".join("null" if a is type(None) else fmt_type(a) for a in args)
        return origin_name

    lines = [f'  "{name}": {fmt_type(field.annotation)}' for name, field in schema.model_fields.items()]
    return "{\n" + ",\n".join(lines) + "\n}"


def _strict_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Make Pydantic's schema compatible with strict structured-output requirements."""
    result = copy.deepcopy(schema)

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            node.pop("default", None)
            if isinstance(node.get("properties"), dict):
                node["required"] = list(node["properties"].keys())
                node["additionalProperties"] = False
                for child in node["properties"].values():
                    visit(child)
            for key in ("items", "anyOf", "oneOf", "allOf", "$defs", "definitions"):
                if key in node:
                    visit(node[key])
            # Traverse any nested schema fragments not covered above.
            for key, value in list(node.items()):
                if key not in {"properties", "items", "anyOf", "oneOf", "allOf", "$defs", "definitions"} and isinstance(value, (dict, list)):
                    visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(result)
    return result
