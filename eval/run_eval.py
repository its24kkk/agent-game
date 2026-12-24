from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.bootstrap import build_engine  # noqa: E402
from core.schema import GameStatus  # noqa: E402
from eval.players import (  # noqa: E402
    flatterer_script,
    key_route_script,
    offscreen_autonomy_script,
    run_adaptive_key_route,
    run_adaptive_provoke_route,
    run_adaptive_social_route,
    social_negotiation_script,
)


def run_script(engine, script, seed: int, accused: str | None = None):
    state = engine.new_game(seed=seed)
    for action in script:
        if state.status != GameStatus.ONGOING or state.escape_pending:
            break
        result = engine.submit_action(state, action)
        state = result.state
        if state.night_pending: state=engine.finish_night(state).state
    if state.escape_pending:
        state = engine.accuse(state, accused or engine.case.truth.killer_name).state
    return state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--mode", choices=["all", "key", "social", "flatterer", "offscreen", "provoke"], default="all")
    parser.add_argument("--adaptive", action="store_true", help="使用狀態感知型動態玩家腳本（適合真實 API 測試）")
    parser.add_argument("--ablation", action="store_true", help="同時跑 memory/planning 關閉的消融組")
    parser.add_argument("--runs-dir", type=Path, default=Path("runs_eval"), help="批次評估日誌目錄，與真人遊玩 runs/ 分開")
    args = parser.parse_args()

    modes = {
        "key": key_route_script,
        "social": social_negotiation_script,
        "flatterer": flatterer_script,
        "offscreen": offscreen_autonomy_script,
    }
    adaptive_runners = {
        "key": run_adaptive_key_route,
        "social": run_adaptive_social_route,
        "provoke": run_adaptive_provoke_route,
    }
    if args.mode == "all":
        selected = list(adaptive_runners) if args.adaptive else list(modes)
    else:
        selected = [args.mode]
    results = []
    runs_dir = args.runs_dir if args.runs_dir.is_absolute() else ROOT / args.runs_dir
    runs_dir.mkdir(parents=True, exist_ok=True)
    groups = [("full", {})]
    if args.ablation:
        groups.append(("ablation_no_memory_no_planning", {"game": {"memory_enabled": False, "planning_enabled": False}}))
    for group_name, override in groups:
        for mode in selected:
            for i in range(args.runs):
                engine = build_engine(config_override=override, runs_dir=runs_dir)
                if args.adaptive and mode in adaptive_runners:
                    state = adaptive_runners[mode](engine, seed=1000 + i)
                elif mode in modes:
                    state = run_script(engine, modes[mode](), seed=1000 + i)
                else:
                    state = adaptive_runners[mode](engine, seed=1000 + i)
                offscreen = sum(1 for event in state.events if event.event_type == "offscreen_destroy_evidence")
                results.append((group_name, mode, state.game_id, state.status.value, state.total_actions,
                                state.elapsed_minutes, state.ending_reason, offscreen,
                                len(state.rejected_proposals), len(state.claims), len(state.memory_summaries),
                                state.affection, state.trust, state.respect, state.fear, state.suspicion,
                                len(state.conversation_history), len(state.skill_checks)))
                print(f"{group_name:30s} {mode:10s} run={i+1} status={state.status.value:8s} actions={state.total_actions:2d} time={state.elapsed_minutes:4d}m offscreen={offscreen} game={state.game_id}")

    out = ROOT / "samples" / "eval_summary.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    import csv
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["group", "player_type", "game_id", "status", "actions", "elapsed_minutes", "ending_reason",
                         "offscreen_actions", "rejected_proposals", "claims", "memory_summaries", "affection", "trust",
                         "respect", "fear", "suspicion", "conversation_turns", "skill_checks"])
        writer.writerows(results)
    print(f"\n評估摘要已寫入：{out}")


if __name__ == "__main__":
    main()
