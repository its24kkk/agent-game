from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def collect_runs(runs_dir: Path) -> pd.DataFrame:
    rows = []
    for run_dir in runs_dir.iterdir():
        if not run_dir.is_dir():
            continue
        snapshots = sorted((run_dir / "snapshots").glob("*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name))
        if not snapshots:
            continue
        state = json.loads(snapshots[-1].read_text(encoding="utf-8"))
        events_path = run_dir / "events.jsonl"
        events = [json.loads(x) for x in events_path.read_text(encoding="utf-8").splitlines() if x.strip()] if events_path.exists() else []
        llm_path = run_dir / "llm_calls.jsonl"
        llm = [json.loads(x) for x in llm_path.read_text(encoding="utf-8").splitlines() if x.strip()] if llm_path.exists() else []
        valid_calls = sum(1 for x in llm if x.get("schema_valid"))
        rows.append({
            "game_id": run_dir.name,
            "group": state.get("experiment_group", "unknown"),
            "memory_enabled": state.get("memory_enabled", True),
            "planning_enabled": state.get("planning_enabled", True),
            "status": state.get("status"),
            "ending_reason": state.get("ending_reason"),
            "actions": state.get("total_actions", 0),
            "affection": state.get("affection", 0),
            "trust": state.get("trust", 0),
            "respect": state.get("respect", 0),
            "fear": state.get("fear", 0),
            "vigilance": state.get("vigilance", 0),
            "suspicion": state.get("suspicion", 0),
            "elapsed_minutes": state.get("elapsed_minutes", 0),
            "conversation_turns": len(state.get("conversation_history", [])),
            "relationship_changes": len(state.get("relationship_history", [])),
            "skill_checks": len(state.get("skill_checks", [])),
            "open_threads": len(state.get("open_threads", [])),
            "offscreen_actions": sum(1 for x in events if x.get("event_type") == "offscreen_destroy_evidence"),
            "rejected_proposals": len(state.get("rejected_proposals", [])),
            "claims": len(state.get("claims", [])),
            "memory_summaries": len(state.get("memory_summaries", [])),
            "daily_plan_items": len(state.get("daily_plan", [])),
            "confession_claims": sum(1 for x in state.get("claims", []) if "自白" in x.get("text", "") or "承認" in x.get("text", "")),
            "llm_calls": len(llm),
            "schema_valid_rate": valid_calls / len(llm) if llm else 1.0,
        })
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs-dir", type=Path, default=Path("runs_eval"), help="要分析的評估日誌目錄")
    args = parser.parse_args()
    runs_dir = args.runs_dir if args.runs_dir.is_absolute() else ROOT / args.runs_dir
    df = collect_runs(runs_dir)
    if df.empty:
        print("沒有可分析的遊戲記錄。")
        return
    out_csv = ROOT / "samples" / "metrics.csv"
    df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    print(df.describe(include="all"))
    summary = df.groupby("group", dropna=False).agg(
        games=("game_id", "count"),
        escape_rate=("status", lambda values: (values == "escaped").mean()),
        avg_offscreen_actions=("offscreen_actions", "mean"),
        avg_memory_summaries=("memory_summaries", "mean"),
        avg_daily_plan_items=("daily_plan_items", "mean"),
    ).reset_index()
    summary_path = ROOT / "samples" / "ablation_comparison.csv"
    summary.to_csv(summary_path, index=False, encoding="utf-8-sig")
    if not summary.empty:
        plt.figure()
        summary.set_index("group")[ ["avg_offscreen_actions", "avg_memory_summaries", "avg_daily_plan_items"] ].plot(kind="bar")
        plt.title("Full Agent vs Ablation")
        plt.ylabel("Average per game")
        plt.tight_layout()
        plt.savefig(ROOT / "samples" / "ablation_comparison.png", dpi=140)
        plt.close()
    print(f"指標表：{out_csv}")
    print(f"消融對照：{summary_path}")

    for metric in ["affection", "trust", "respect", "suspicion", "offscreen_actions", "rejected_proposals"]:
        plt.figure()
        plt.hist(df[metric].dropna())
        plt.title(f"Distribution: {metric}")
        plt.xlabel(metric)
        plt.ylabel("Games")
        plt.tight_layout()
        plt.savefig(ROOT / "samples" / f"{metric}_distribution.png", dpi=140)
        plt.close()


if __name__ == "__main__":
    main()
