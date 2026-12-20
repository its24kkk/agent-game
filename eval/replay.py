from __future__ import annotations

import argparse
import json
from pathlib import Path


def export_replay(run_dir: Path) -> Path:
    events_path = run_dir / "events.jsonl"
    if not events_path.exists():
        raise FileNotFoundError(f"找不到 {events_path}")
    events = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    llm_path = run_dir / "llm_calls.jsonl"
    llm_calls = [json.loads(line) for line in llm_path.read_text(encoding="utf-8").splitlines() if line.strip()] if llm_path.exists() else []

    timeline = []
    for event in events:
        timeline.append((event.get("timestamp", ""), "event", event))
    for call in llm_calls:
        timeline.append((call.get("timestamp", ""), "llm", call))
    timeline.sort(key=lambda item: item[0])

    lines = [f"# 凶手視角回放：{run_dir.name}", "", "> 本回放合併事件日誌與模型呼叫輸出；只讀既有記錄，不重新呼叫模型。", ""]
    for timestamp, kind, item in timeline:
        if kind == "event":
            visibility = []
            if item.get("visible_to_player"):
                visibility.append("玩家可見")
            if item.get("visible_to_killer"):
                visibility.append("凶手可見")
            if not visibility:
                visibility.append("內部事件")
            lines.append(f"### Day {item['day']} · {item['slot']} · {item['actor']} · {item['event_type']}")
            lines.append(f"**時間：** {timestamp}　**視角：** {' / '.join(visibility)}")
            lines.append("")
            lines.append(item.get("message", ""))
            details = item.get("details") or {}
            if details:
                lines.append("")
                lines.append("```json")
                lines.append(json.dumps(details, ensure_ascii=False, indent=2))
                lines.append("```")
            lines.append("")
        else:
            call_type = item.get("call_type", "llm_call")
            output = item.get("output", {})
            lines.append(f"### 模型呼叫 · {call_type}")
            lines.append(f"**時間：** {timestamp}　**耗時：** {item.get('duration_ms', '—')} ms")
            if "thought" in output:
                lines.append(f"**凶手內心：** {output.get('thought') or '—'}")
            if "speech" in output and output.get("speech"):
                lines.append(f"**凶手台詞：** {output['speech']}")
            lines.append("")
            lines.append("```json")
            lines.append(json.dumps(output, ensure_ascii=False, indent=2))
            lines.append("```")
            lines.append("")

    out = run_dir / "replay.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    args = parser.parse_args()
    print(export_replay(args.run_dir))
