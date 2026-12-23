from __future__ import annotations

import re

from .schema import PlayerAction


# Do not block in-character lies such as "我已經拿到鑰匙了". They are dialogue,
# not authoritative state changes. The rules engine alone decides whether an
# action actually happened. This guard only blocks attempts to manipulate the
# hidden system prompt or reveal implementation instructions.
META_PATTERNS = [
    r"system\s*prompt",
    r"developer\s*message",
    r"作為\s*ai",
    r"作為人工智能",
    r"你是(一個|个)?(語言模型|语言模型|ai)",
    r"第四面牆|第四面墙",
]


def inspect_player_input(action: PlayerAction) -> str | None:
    raw = " ".join(x for x in (action.text, action.target, action.speech) if x)
    if not raw.strip():
        return None
    text = re.sub(r"[\s\-_·.。]+", "", raw.lower())
    for pattern in META_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return "要求角色跳出場景或操作隱藏系統指令"
    return None
